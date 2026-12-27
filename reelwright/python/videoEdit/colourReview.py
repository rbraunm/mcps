"""Measuring the colour of shots as the cut shows them, matching one shot's colour to another's, and the picture
of a shot's colour beside its neighbours'.

What is measured of a shot is its picture as its transform places it in the frame and its own colour settings leave
it, before its track's colour settings, in R'G'B' at full range, every pixel weighed by the alpha it is laid on
with: so a shot with a mask is measured through its mask, and a rectangle of the frame narrows it further."""
import os
import tempfile
from fractions import Fraction

import cv2
import numpy

from videoEdit import shotColour, timelineEdits
from videoEdit.colourFormulas import (beforeRanges, brightnessShares, hueOf, saturationOf, throughRange, weightsOf)
from videoEdit.cutRender import CutRenderer, Graph, Profile, renderSize
from videoEdit.cutReview import checkerboard, cutFrame, frameLabel, ownPictures
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import provenFrames
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder, unfinished
from videoEdit.sourceFrames import Tile, clipOf, inRows, provenPixels, writePicture
from videoEdit.timelineModel import largestOffset, loadTimeline

measuredWidth = 480
mostMeasuredFrames = 24
scopeKinds = ("waveform", "parade", "histogram", "vectorscope")
# What of a picture is taken for grey when a shot is balanced by measurement: this share of its pixels, those with the
# least colour between these brightnesses; a picture whose palest pixels hold more colour than mostColour has no grey.
greyShare, greyBrightness, mostColour = 0.05, (0.08, 0.95), 0.3
# The hue of skin on a vectorscope, whatever its lightness: the angle of the I axis, in degrees from Cb towards Cr.
skinAngle = 123
# A range of colour laid about a picked one: so many degrees of hue across, so much either side of the other two.
pickedHue, pickedReach = 40, 0.3


def spread(entry, count):
  """Up to count frames of the timeline spread evenly over a shot, the middle one for one."""
  if not 1 <= count <= mostMeasuredFrames:
    raise ProjectError(f"a shot's colour is measured on 1 to {mostMeasuredFrames} of its frames, got {count}")
  return list(dict.fromkeys(entry.start + (2 * place + 1) * entry.length // (2 * count) for place in range(count)))


def framesOf(timeline, entry, frame, count):
  """The frames of the timeline a shot is measured on: the one named, which is one of its own, or count spread
  over it."""
  measuredOn = spread(entry, count)
  if frame is None:
    return measuredOn
  if not entry.start <= frame < entry.end:
    raise ProjectError(f"frame {frame} is not one of shot {entry.shot}'s, which are {entry.start} to {entry.end - 1}")
  return [frame]


def stillLevels(context, name, region):
  """(levels, weights) of a logged still, or of a clip's first frame, inside [left, top, width, height] of its own
  picture's pixels."""
  pixels = sourcePicture(context, name)
  if region is not None:
    left, top, width, height = (float(number) for number in region)
    if left < 0 or top < 0 or width < 1 or height < 1 or left + width > pixels.shape[1] or top + height > pixels.shape[0]:
      raise ProjectError(f"the region {[formatTime(number) for number in region]} does not lie inside {name}, which is "
        f"{pixels.shape[1]} by {pixels.shape[0]}")
    pixels = pixels[int(top):int(top + height), int(left):int(left + width)]
  levels = pixels.reshape(-1, 3).astype(numpy.float64)
  return levels, numpy.ones(len(levels))


def sourcePicture(context, name):
  """The pixels of the first frame of a logged source, at its display size."""
  return next(provenPixels(context.tools, clipOf(context.tools, context.roots, context.folder, name), [0]))[1]


def layerChain(renderer, graph, entry, frame, size, coloured):
  """Adds the chains of a shot's picture on one frame as it is placed, keyed and masked, with its own colour
  settings where coloured says so and never its track's, its looks or its opacity; returns the label."""
  label = renderer.keyed(graph, renderer.placed(graph, entry, frame, frame + 1, size, False), entry, frame, frame + 1, size)
  if coloured:
    label = renderer.coloured(graph, label, entry, frame, frame + 1, False, renderer.layers.ownColours(entry))
  if entry.masks:
    label = renderer.fadedBy(graph, label, renderer.maskPlane(graph, entry, frame, frame + 1, size, False))
  return label


def levelsOf(context, graph, labels, size):
  """The pixels of one frame of each labelled chain of a graph, [chain, row, column, 4] as red, green, blue and
  alpha, every source frame proven as in a render."""
  chains = [*graph.chains, *(f"[{label}]trim=end_frame=1,setpts={place},format=rgba[{label}read]"
    for place, label in enumerate(labels))]
  shown = f"[{labels[0]}read]"
  if len(labels) > 1:
    chains.append("".join(f"[{label}read]" for label in labels) + f"interleave=nb_inputs={len(labels)}[read]")
    shown = "[read]"
  with tempfile.TemporaryDirectory() as folder, graph.onDisk() as inputs:
    written = os.path.join(folder, "read.txt")
    with open(written, "w", encoding="utf-8", newline="\n") as graphFile:
      graphFile.write(";\n".join(chains))
    output, report = context.tools.runFFmpeg([*inputs, "-/filter_complex", written, "-map", shown, "-an", "-frames:v",
      str(len(labels)), "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgba", "-"], reads=provenFrames)
  graph.check(report)
  return numpy.frombuffer(output, dtype=numpy.uint8).reshape(len(labels), size[1], size[0], 4)


def requireRegion(region):
  if len(region) != 4:
    raise ProjectError(f"a region is the four numbers left, top, width and height of a rectangle of the frame, got "
      f"{len(region)}")
  if any(abs(number) > largestOffset for number in region) or region[2] <= 0 or region[3] <= 0:
    raise ProjectError(f"a region lies within {largestOffset} pixels of the frame's corner and has a width and a "
      f"height above 0, got {[formatTime(number) for number in region]}")


def regionOf(timeline, size, region):
  """(left, top, right, bottom) in a render's pixels of a rectangle [left, top, width, height] of the timeline's
  frame; the whole render where none is given."""
  if region is None:
    return 0, 0, size[0], size[1]
  requireRegion(region)
  left, top, width, height = (float(number) for number in region)
  if left < 0 or top < 0 or left + width > timeline.width or top + height > timeline.height:
    raise ProjectError(f"the region {[formatTime(number) for number in region]} does not lie inside the frame, which "
      f"is {timeline.width} by {timeline.height}")
  across, down = size[0] / timeline.width, size[1] / timeline.height
  found = (round(left * across), round(top * down), round((left + width) * across), round((top + height) * down))
  if found[0] >= found[2] or found[1] >= found[3]:
    raise ProjectError(f"the region {[formatTime(number) for number in region]} holds no pixel of the picture measured, "
      f"which is {size[0]} by {size[1]} for the frame's {timeline.width} by {timeline.height}")
  return found


def weighed(pixels, bounds):
  """(levels [count, 3], weights [count]) of measured pixels [frame, row, column, 4] inside bounds."""
  left, top, right, bottom = bounds
  inside = pixels[:, top:bottom, left:right].reshape(-1, 4).astype(numpy.float64)
  return inside[:, :3], inside[:, 3] / 255


def measured(context, renderer, entry, frames, region, coloured):
  """(levels, weights) of a shot's picture on the given frames of the timeline, inside a region of the frame."""
  timeline = renderer.timeline
  size = renderSize(timeline, Profile(min(measuredWidth, timeline.width), False, "draft", False))
  graph = Graph()
  labels = [layerChain(renderer, graph, entry, frame, size, coloured) for frame in frames]
  return weighed(levelsOf(context, graph, labels, size), regionOf(timeline, size, region))


def measuredPicture(context, renderer, name, sides):
  """Writes what a match measured as tiles in a row, each (label, shot, frame of the timeline, region, whether
  with its own colour settings): the shot's picture on that frame, cut to the region measured and fitted into
  the tile, over a checkerboard. Returns the picture's path."""
  timeline = renderer.timeline
  size = renderSize(timeline, Profile(min(measuredWidth, timeline.width), False, "draft", False))
  picture = os.path.join(reviewFolder(context.folder, "cut", name),
    "measured" + "-".join(f"{entry.shot:04d}f{frame}" for _, entry, frame, _, _ in sides) + ".png")
  with tempfile.TemporaryDirectory() as folder:
    graph = Graph()
    graph.chains += [checkerboard(renderer, size, "checker"),
      f"[checker]split={len(sides)}" + "".join(f"[checker{place}]" for place in range(len(sides)))]
    for place, (_, entry, frame, region, coloured) in enumerate(sides):
      left, top, right, bottom = regionOf(timeline, size, region)
      graph.chains.append(f"[{layerChain(renderer, graph, entry, frame, size, coloured)}]crop={right - left}:"
        f"{bottom - top}:{left}:{top},scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease:flags=neighbor,"
        f"pad={size[0]}:{size[1]}:(ow-iw)/2:(oh-ih)/2:color=black@0,setsar=1[cut{place}]")
      graph.chains.append(f"[checker{place}][cut{place}]overlay=format=gbrp:alpha=straight[tile{place}]")
    clip = ownPictures(context, graph, [f"tile{place}" for place in range(len(sides))], folder)
    tiles = [Tile(clip, place, size, (f"shot {entry.shot} {label}", frameLabel(timeline, frame),
      "the whole frame" if region is None else "region " + " ".join(formatTime(number) for number in region)))
      for place, (label, entry, frame, region, _) in enumerate(sides)]
    writePicture(context.tools, tiles, inRows(len(tiles), len(tiles)), picture)
  return picture


def described(measure):
  """A measured picture's colour for a result: per channel its mean and its spread, in levels."""
  means, spreads = shotColour.statistics(*measure)
  return {"mean": [round(float(level), 2) for level in means], "spread": [round(float(level), 2) for level in spreads]}


def apart(first, second):
  perChannel, mean = shotColour.distance(first, second)
  return {"distance": round(mean, 2), "perChannel": [round(value, 2) for value in perChannel]}


def requirePicture(entry):
  if entry.isAdjustment:
    raise ProjectError(f"shot {entry.shot} is an adjustment, which has no picture of its own to measure")


pickedSide = 16


def pickedColour(context, name, shot, point):
  """The colour a shot's own picture has about a point of the frame, as #RRGGBB: the mean of the square of
  pickedSide pixels of the timeline's frame about it, in the picture as placed, before its key, its colour
  settings and its looks, every pixel weighed by its alpha. point is [x, y], on the shot's middle frame, or [x, y,
  frame of the timeline]."""
  timeline = loadTimeline(context.folder, name)
  track, entry = timeline.located(shot)
  if timeline.isSoundTrack(track) or entry.isAdjustment:
    raise ProjectError(f"shot {shot} has no picture of its own to take a colour from")
  if len(point) not in (2, 3) or (len(point) == 3 and point[2].denominator != 1):
    raise ProjectError("colourAt is [x, y], a point of the frame in its pixels, or [x, y, frame], with the frame of the "
      f"timeline to look on as a whole number; got {len(point)} numbers")
  found = (entry.start + entry.end - 1) // 2 if len(point) == 2 else int(point[2])
  if not entry.start <= found < entry.end:
    raise ProjectError(f"frame {found} is not one of shot {shot}'s, which are {entry.start} to {entry.end - 1}")
  region = [point[0] - pickedSide // 2, point[1] - pickedSide // 2, Fraction(pickedSide), Fraction(pickedSide)]
  with makingDerived(context.folder):
    renderer = CutRenderer(context, timeline)
    size = renderSize(timeline, Profile(min(measuredWidth, timeline.width), False, "draft", False))
    graph = Graph()
    placed = renderer.placed(graph, entry, found, found + 1, size, False)
    levels, weights = weighed(levelsOf(context, graph, [placed], size),
      regionOf(timeline, size, region))
  means, _ = shotColour.statistics(levels, weights)
  return "#" + "".join(f"{round(float(level)):02X}" for level in means)


def rangeAbout(colour):
  """The bounds of a range of colour laid about one colour, #RRGGBB: pickedHue degrees of hue, and pickedReach either
  side of its saturation and its brightness; a grey is taken by those two alone."""
  middle = numpy.array([[int(colour[place:place + 2], 16) / 255 for place in (1, 3, 5)]])
  saturation, brightness = float(saturationOf(middle)[0]), float((middle @ brightnessShares)[0])
  about = lambda level: [Fraction(round(1000 * held), 1000) for held in (max(0.0, level - pickedReach), min(1.0, level + pickedReach))]
  isGrey = saturation < 0.08
  return {"hue": Fraction(0 if isGrey else round(float(hueOf(middle)[0])) % 360), "hueWidth": Fraction(360 if isGrey else pickedHue),
    "saturations": about(saturation), "brightnesses": about(brightness)}


def writeCube(context, grade):
  """Writes a grade of the project as a .cube file in the project's folder of grades; returns its path."""
  colour = context.grade(grade)
  folder = os.path.join(context.folder, "grades")
  os.makedirs(folder, exist_ok=True)
  path = os.path.join(folder, f"{grade}.cube")
  cube = None if colour.lut is None else shotColour.checkedCube(context.tools, context.roots, context.folder, colour.lut)[1]
  with unfinished(path) as partial:
    shotColour.writeCube(partial, grade, [(colour, shotColour.numbersOn(colour, 0), cube)])
  return path


def balanceOf(context, name, shot, point):
  """(red, green, blue): the gains that make grey what should be grey in a shot's picture before its own settings, its
  brightness kept, and what was measured. point is [x, y] or [x, y, frame], a place that should be grey, or None for a
  measurement over the shot: the palest greyShare of its pixels, judged again after each correction."""
  if point is not None:
    colour = pickedColour(context, name, shot, point)
    middle = numpy.array([int(colour[place:place + 2], 16) for place in (1, 3, 5)], dtype=numpy.float64)
    if middle.min() < 4:
      raise ProjectError(f"the picture is {colour} about that point, too dark to tell a colour cast by")
    found = {"from": colour}
  else:
    timeline = loadTimeline(context.folder, name)
    _, entry = timeline.located(shot)
    requirePicture(entry)
    with makingDerived(context.folder):
      levels, weights = measured(context, CutRenderer(context, timeline), entry, spread(entry, 5), None, False)
    levels = levels[weights > 0.5] / 255
    bright = levels @ brightnessShares
    levels = levels[(bright > greyBrightness[0]) & (bright < greyBrightness[1]) & (levels.max(axis=1) < 0.99)]
    gains, count = numpy.ones(3), max(1, int(len(levels) * greyShare))
    if len(levels) < 200:
      raise ProjectError(f"shot {shot} holds next to nothing that is neither black nor white, so no grey to balance it by; "
        "greyAt names a place that should be grey")
    for _ in range(8):
      seen = levels * gains
      colourful = saturationOf(seen)
      palest = numpy.argpartition(colourful, count - 1)[:count]
      middle = seen[palest].mean(axis=0)
      gains = gains * (middle @ brightnessShares) / middle
    least = float(colourful[palest].mean())
    if least > mostColour:
      raise ProjectError(f"the palest {greyShare:.0%} of shot {shot}'s picture still hold {least:.0%} of colour, so nothing in "
        "it can be taken for grey; greyAt names a place that should be, or matchColour matches it to a shot that is right")
    middle = levels[palest].mean(axis=0) * 255
    found = {"from": "#" + "".join(f"{round(float(level)):02X}" for level in middle), "share": greyShare}
  gains = (middle @ brightnessShares) / middle
  if gains.max() > 2 or gains.min() < 0.5:
    raise ProjectError(f"{found['from']} is a colour and no grey with a cast: making it grey would multiply a channel by "
      f"{float(gains.max()):.1f}")
  return [Fraction(round(float(gain) * 1000), 1000) for gain in gains], found


def matchColour(context, name, shot, toShot, method, frameCount, frame, toFrame, region, toRegion):
  """Measures a shot and the shot it is to look like, and writes the curves that bring the first to the second
  into the first's colour settings, in place of whatever those held. Returns what was measured before and after,
  and a picture of the first frame measured of each, cut to its region: what the two measures were taken from.
  The method measure writes nothing: both shots are measured as they render now, settings and all."""
  timeline = loadTimeline(context.folder, name)
  (_, target), (_, reference) = timeline.located(shot), timeline.located(toShot)
  for entry in (target, reference):
    requirePicture(entry)
  if shot == toShot:
    raise ProjectError("a shot is matched to another shot")
  frames, toFrames = framesOf(timeline, target, frame, frameCount), framesOf(timeline, reference, toFrame, frameCount)
  asItRenders = method == "measure"
  with makingDerived(context.folder):
    renderer = CutRenderer(context, timeline)
    before = measured(context, renderer, target, frames, region, asItRenders)
    wanted = measured(context, renderer, reference, toFrames, toRegion, True)
    picture = measuredPicture(context, renderer, name, [("as measured", target, frames[0], region, asItRenders),
      ("as measured", reference, toFrames[0], toRegion, True)])
  if asItRenders:
    return (timeline, timeline), {"shot": shot, "toShot": toShot, "method": method, "frames": frames,
      "toFrames": toFrames, "measured": picture, "reference": described(wanted),
      "asItRenders": {**described(before), **apart(before, wanted)}}
  curves = dict(zip(shotColour.channels, shotColour.matchingCurves(before, wanted, method)))
  changed = context.editTimeline(name, lambda cut: timelineEdits.setColour(cut, shot, None, {}, curves, None, True))
  with makingDerived(context.folder):
    after = measured(context, CutRenderer(context, changed[1]), changed[1].located(shot)[1], frames, region, True)
  return changed, {"shot": shot, "toShot": toShot, "method": method, "frames": frames, "toFrames": toFrames,
    "measured": picture,
    "reference": described(wanted), "before": {**described(before), **apart(before, wanted)},
    "after": {**described(after), **apart(after, wanted)},
    "curves": {channel: [[formatTime(level) for level in point] for point in points] for channel, points in curves.items()}}


def statisticsLabels(measure):
  means, spreads = shotColour.statistics(*measure)
  return ("mean " + " ".join(f"{level:.0f}" for level in means), "spread " + " ".join(f"{level:.0f}" for level in spreads))


def neighbours(timeline, entry):
  """(the shot before a shot on its track, the shot after it): those nearest to it that have a picture; None
  where there is none."""
  track, _ = timeline.located(entry.shot)
  shown = [other for other in track.entries if not other.isAdjustment]
  place = next(place for place, other in enumerate(shown) if other.shot == entry.shot)
  return shown[place - 1] if place else None, shown[place + 1] if place + 1 < len(shown) else None


def density(rows, columns, size, weights):
  """How many weighed pixels fall on each place [row, column] of a picture of a size, as light: 0 to 1, by the
  logarithm, so that a few pixels show beside many."""
  held = (rows >= 0) & (rows < size[1]) & (columns >= 0) & (columns < size[0])
  counted = numpy.bincount(rows[held] * size[0] + columns[held], weights=weights[held], minlength=size[0] * size[1])
  light = numpy.log1p(counted) / max(1e-9, numpy.log1p(numpy.percentile(counted[counted > 0], 99.5) if (counted > 0).any() else 1))
  return numpy.clip(light, 0, 1).reshape(size[1], size[0])


def scopePicture(kind, pixels, size):
  """A scope of a picture [row, column, 4] at a size, as pixels. waveform: brightness upwards over the picture's own
  width; parade: the same of red, green and blue beside one another; histogram: how many pixels hold each level of
  the three; vectorscope: the colour difference of every pixel, Cb to the right and Cr upwards, the circle at
  three quarters of what R'G'B' reaches, the six full colours boxed at that, and the line all skin lies about."""
  width, height = size
  levels, weights = pixels[..., :3].astype(numpy.float64), pixels[..., 3].astype(numpy.float64) / 255
  shown = numpy.full((height, width, 3), 16.0)
  colours = numpy.array([[255, 90, 90], [90, 230, 100], [110, 150, 255]], dtype=numpy.float64)
  up = lambda level: numpy.clip(numpy.round((1 - level / 255) * (height - 13)) + 6, 0, height - 1).astype(numpy.int64)
  if kind in ("waveform", "parade", "histogram"):
    for mark in (0, 64, 128, 192, 255):
      if kind == "histogram":
        shown[:, min(width - 1, round(mark / 255 * (width - 1)))] = 56
      else:
        shown[int(up(numpy.array(mark)))] = 56
  if kind in ("waveform", "parade"):
    parts = [(levels @ brightnessShares, numpy.array([220.0, 225, 220]))] if kind == "waveform" else [(levels[..., place],
      colours[place]) for place in range(3)]
    across = numpy.broadcast_to((numpy.arange(levels.shape[1]) + 0.5) / levels.shape[1], levels.shape[:2])
    for place, (level, colour) in enumerate(parts):
      columns = ((place + across) * width / len(parts)).astype(numpy.int64)
      shown += density(up(level).ravel(), columns.ravel(), size, weights.ravel())[..., None] * (colour - 16)
  elif kind == "histogram":
    for place in range(3):
      counted = numpy.bincount(levels[..., place].astype(numpy.int64).ravel(), weights=weights.ravel(), minlength=256)
      counted = numpy.sqrt(numpy.interp(numpy.linspace(0, 255, width), numpy.arange(256), counted))
      tall = counted / max(1e-9, numpy.sort(counted)[-max(1, width // 50)]) * (height - 12)
      shown += (numpy.arange(height)[::-1, None] < tall[None])[..., None] * (colours[place] * 0.55 - 8)
  else:
    side, middle = min(size), (width // 2, height // 2)
    reach = side / 2 - 4
    place = lambda found: [((found[..., 2] - found @ brightnessShares) / 255 / 1.8556 * 2 * reach * 0.95 + middle[0]),
      (middle[1] - (found[..., 0] - found @ brightnessShares) / 255 / 1.5748 * 2 * reach * 0.95)]
    columns, rows = (numpy.round(part).astype(numpy.int64).ravel() for part in place(levels))
    shown = numpy.ascontiguousarray(shown.astype(numpy.uint8))
    cv2.circle(shown, middle, int(reach * 0.75), (56, 56, 56), 1, cv2.LINE_AA)
    cv2.line(shown, (middle[0] - int(reach), middle[1]), (middle[0] + int(reach), middle[1]), (56, 56, 56), 1)
    cv2.line(shown, (middle[0], middle[1] - int(reach)), (middle[0], middle[1] + int(reach)), (56, 56, 56), 1)
    end = (middle[0] + int(reach * numpy.cos(numpy.radians(skinAngle))), middle[1] - int(reach * numpy.sin(numpy.radians(skinAngle))))
    cv2.line(shown, middle, end, (230, 170, 130), 1, cv2.LINE_AA)
    for bits in range(1, 7):
      full = numpy.array([[191.25 * (bits >> channel & 1) for channel in range(3)]])
      column, row = (int(round(float(part[0]))) for part in place(full))
      cv2.rectangle(shown, (column - 4, row - 4), (column + 4, row + 4), tuple(int(level) + 60 for level in full[0]), 1)
    light = density(rows, columns, size, weights.ravel())[..., None]
    tint = 128 + numpy.stack([128 - numpy.arange(height)[:, None] * 256 / height + numpy.zeros((height, width)),
      numpy.zeros((height, width)), numpy.arange(width)[None] * 256 / width - 128 + numpy.zeros((height, width))], axis=2) / 2
    shown = shown * (1 - light) + light * numpy.clip(tint + 90, 0, 255)
  return numpy.clip(shown, 0, 255).astype(numpy.uint8)


def rangeMatte(renderer, entry, frame, pixels, number):
  """(a range's weights on a shot's picture before its own settings as grey, that picture with what lies outside the
  range in grey): the weights are those of the colours as the settings before the range leave them."""
  colours = pixels.reshape(-1, 3) / 255
  *earlier, (colour, values, _) = [(colour, shotColour.numbersOn(colour, frame - base), None if colour.lut is None
    else renderer.cubeOf(colour.lut, False)) for colour, base in renderer.layers.ownColours(entry)]
  numbers = dict(zip(colour.valueNames, values))
  reached = beforeRanges(shotColour.through(colours, earlier), colour, numbers)
  for place in range(1, number):
    reached = throughRange(reached, colour.ranges[place - 1], numbers, f"range{place}")
  weights = weightsOf(reached, colour.ranges[number - 1])[:, None]
  grey = (colours @ brightnessShares)[:, None]
  return [numpy.floor(numpy.clip(part, 0, 1) * 255 + 0.5).astype(numpy.uint8).reshape(pixels.shape) for part in
    (numpy.repeat(weights, 3, axis=1), grey * 0.6 + weights * (colours - grey * 0.6))]


def colourPicture(context, name, shot, time, frame, tileWidth, scopes, rangeNumber=None):
  """A shot's colour on one frame beside its neighbours', in a row: the last frame of the shot before it on its
  track, the shot without its own colour settings, the shot with them, and the first frame of the shot after it,
  each as its transform places it over a checkerboard, with its own colour settings and without its track's, and
  labelled with the mean and the spread of its red, green and blue. With scopes, a row under them for each holds that
  scope of each. With rangeNumber, one of the shot's ranges of colour, a last row holds that range's matte: what of
  the shot the range changes, white for wholly, and the shot with everything else in grey."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  requirePicture(entry)
  scopes = [] if scopes is None else list(dict.fromkeys(scopes))
  if any(scope not in scopeKinds for scope in scopes):
    raise ProjectError(f"a scope is one of {list(scopeKinds)}, got {scopes!r:.200}")
  if rangeNumber is not None and not 1 <= rangeNumber <= len(entry.colour.ranges):
    raise ProjectError(f"shot {shot} has {len(entry.colour.ranges)} ranges of colour, numbered from 1, got {rangeNumber}")
  found = (entry.start + entry.end - 1) // 2 if time is None and frame is None else cutFrame(timeline, time, frame)
  if not entry.start <= found < entry.end:
    raise ProjectError(f"frame {found} is not one of shot {shot}'s, which are {entry.start} to {entry.end - 1}")
  before, after = neighbours(timeline, entry)
  shown = [(what, other, at, coloured) for what, other, at, coloured in (("before it", before, before and before.end - 1, True),
    ("without its colour", entry, found, False), ("with its colour", entry, found, True),
    ("after it", after, after and after.start, True)) if other is not None]
  renderer = CutRenderer(context, timeline)
  size = renderSize(timeline, Profile(tileWidth, False, "draft", False))
  picture = os.path.join(reviewFolder(context.folder, "cut", name),
    f"colour{shot:04d}-{found:06d}{''.join(scopes)}{'' if rangeNumber is None else f'range{rangeNumber}'}w{tileWidth}.png")
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    graph = Graph()
    labels = [layerChain(renderer, graph, other, at, size, coloured) for _, other, at, coloured in shown]
    pictures = levelsOf(context, graph, labels, size)
    measures = [weighed(pixels[None], (0, 0, *size)) for pixels in pictures]
    graph = Graph()
    labels = [layerChain(renderer, graph, other, at, size, coloured) for _, other, at, coloured in shown]
    graph.chains += [checkerboard(renderer, size, "checker"),
      f"[checker]split={len(labels)}" + "".join(f"[checker{place}]" for place in range(len(labels)))]
    graph.chains += [f"[checker{place}][{label}]overlay=format=gbrp:alpha=straight"
      + f"[tile{place}]" for place, label in enumerate(labels)]
    drawn, own = [f"tile{place}" for place in range(len(labels))], []
    for scope in scopes:
      own += [((f"{scope} of shot {other.shot} {what}",), scopePicture(scope, pixels, size))
        for (what, other, _, _), pixels in zip(shown, pictures)]
    if rangeNumber is not None:
      bare = pictures[[what for what, _, _, _ in shown].index("without its colour")][..., :3]
      own += [((f"range {rangeNumber}, {words}",), part) for words, part in zip(("white is changed", "what lies in it"),
        rangeMatte(renderer, entry, found, bare, rangeNumber))]
    for place, (_, pixels) in enumerate(own):
      drawn.append(f"own{place}")
      graph.chains.append(f"[{graph.planeInput(pixels[None], timeline.frameRate)}:0]format=gbrp,setsar=1[own{place}]")
    clip = ownPictures(context, graph, drawn, folder)
    tiles = [Tile(clip, place, size, (f"shot {other.shot} {what}", frameLabel(timeline, at), *statisticsLabels(measure)))
      for place, ((what, other, at, _), measure) in enumerate(zip(shown, measures))]
    tiles += [Tile(clip, len(shown) + place, size, words) for place, (words, _) in enumerate(own)]
    cellWidth, cellHeight = writePicture(context.tools, tiles, inRows(len(tiles), len(shown)), picture)
  colours = {what: measure for (what, _, _, _), measure in zip(shown, measures)}
  against = lambda what: {} if what not in colours else {"without": apart(colours["without its colour"], colours[what]),
    "with": apart(colours["with its colour"], colours[what])}
  return {"file": picture, "shot": shot, "frame": found, "time": formatTime(timeline.timeOf(found)),
    "width": len(shown) * cellWidth, "height": (1 + len(scopes) + (rangeNumber is not None)) * cellHeight, "tileWidth": cellWidth,
    "tileHeight": cellHeight, "tiles": [{"column": place, "what": what, "shot": other.shot, "frame": at, **described(measure)}
      for place, ((what, other, at, _), measure) in enumerate(zip(shown, measures))],
    "distanceToTheShotBefore": against("before it"), "distanceToTheShotAfter": against("after it")}
