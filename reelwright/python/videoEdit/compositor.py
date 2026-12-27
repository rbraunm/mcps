"""How a piece of the cut becomes the passes of a scene of the engine (engine.py): every layer's picture placed in the
frame, taken through its key, its colour settings, its looks, its masks and its opacity, and laid on what is below.

What an image is. Red, green and blue as they are shown (R'G'B', 0 to 1 and beyond), premultiplied by the alpha
beside them, in single precision. A source's stored levels become that by the matrix and range the colour rule gives
(sourceColour.py), and nothing is rounded again until the picture leaves the engine, in the format its encoder takes, dithered.

Which space an operation runs in belongs to the operation:
  as shown   opacity, masks and coverage, dissolves, dips and wipes, titles, the named blend modes, colour settings,
             sharpening, keys, vignette and grain
  as light   what light does: blur, glow and the resampling of a picture that a transform moves, turns or scales, where
             the project, or the layer over it, states `light` linear; with `display` these too run on what is
             shown, as everything did before there was a choice. A level x is the light x ^ 2.2.

A scene is also what a piece is known by. Its key in the cache is the hash of the passes, of every number in them and of
what each stream was made from, together with what the engine is and the card it runs on.
Nothing is listed apart by hand: what is not in the scene cannot change a pixel. A stream stands in it
by a description that decides its frames, and its arguments are made only when the scene is run."""
import math

import numpy

from videoEdit import cutOutputs, drawings, effectPasses, imageWeights, keyframes, shotCleaning, shotColour, shotLooks, shotMasks, shotTitles, sourceColour, titleShapes, vectorPaths
from videoEdit.blendModes import blendModes, normal
from videoEdit.cutLayers import Change, rounded
from videoEdit.effectPasses import ofFrames
from videoEdit.projectFiles import ProjectError

dipLevels = {"dipToBlack": 0.0, "dipToWhite": 1.0}
wipeWays = {"wipeRight": 3, "wipeLeft": 4, "wipeDown": 5, "wipeUp": 6, "lumaWipe": 7}
# A blur is worked out on every step-th place, the step being at most this share of its deviation.
stepShare = 3
# The formats of stored pixels the engine takes as they are: (kind, how many times the chroma is smaller across and
# down, whether alpha follows, how many bits a sample has). Any other is brought to the nearest of them that holds its levels.
planar = {f"yuv{alpha}{sub}p": (0, across, down, alpha == "a") for alpha in ("", "a", "j") for sub, across, down in
  (("420", 2, 2), ("422", 2, 1), ("444", 1, 1))}
packed = {"gbrp": (1, 1, 1, False), "gbrap": (1, 1, 1, True), "gray": (2, 1, 1, False), "rgb24": (3, 1, 1, False), "rgba": (3, 1, 1, True)}
takenAsStored = {**{name: (*held, 8) for name, held in {**planar, **packed}.items()},
  **{f"{name}{bits}le": (*held, bits) for bits in (9, 10, 12, 14, 16) for name, held in {**planar, **packed}.items() if name[:4] != "yuvj" and held[0] != 3},
  "rgb48le": (3, 1, 1, False, 16), "rgba64le": (3, 1, 1, True, 16)}
repackedAs = {"nv12": "yuv420p", "nv21": "yuv420p", "yuyv422": "yuv422p", "uyvy422": "yuv422p", "yvyu422": "yuv422p", "p010le": "yuv420p10le", "p210le": "yuv422p10le",
  "p012le": "yuv420p12le", "p016le": "yuv420p16le"}
# The shares of red and blue in the brightness of each matrix.
matrixShares = {"bt709": (0.2126, 0.0722), "smpte170m": (0.299, 0.114), "bt470bg": (0.299, 0.114), "fcc": (0.30, 0.11),
  "smpte240m": (0.212, 0.087), "bt2020nc": (0.2627, 0.0593)}


def over(worked, at):
  """What worked(first, end) gives for a run of the timeline's frames, on the frames of the list at."""
  low = min(at)
  found = worked(low, max(at) + 1)
  return [found[frame - low] for frame in at]


def handedAs(tools, pixelFormat):
  """The format a source's frames are handed to the engine in."""
  if pixelFormat in takenAsStored:
    return pixelFormat
  if pixelFormat in repackedAs:
    return repackedAs[pixelFormat]
  held = tools.pixelFormat(pixelFormat)
  if held.bits > 8:
    if held.isRGB or held.isGrey:
      return "rgba64le" if held.holdsAlpha else "rgb48le" if held.isRGB else "gray16le"
    return "yuva444p16le" if held.holdsAlpha else "yuv444p16le"
  if held.isRGB or held.isGrey:
    return "rgba" if held.holdsAlpha else "rgb24" if held.isRGB else "gray"
  return "yuva444p" if held.holdsAlpha else "yuv444p"


def bytesOf(pixelFormat, size):
  """How many bytes a frame of a format has, and how its planes lie: (all, [the sample where each starts], the chroma's size)."""
  kind, across, down, hasAlpha, bits = takenAsStored[pixelFormat]
  whole, chroma, wide = size[0] * size[1], (-(-size[0] // across), -(-size[1] // down)), 1 if bits == 8 else 2
  if kind == 3:
    return wide * whole * (4 if hasAlpha else 3), [0, 0, 0, -1], chroma
  if kind == 2:
    return wide * whole, [0, 0, 0, -1], chroma
  if kind == 1:
    # Planar R'G'B' is stored green, blue, red.
    return wide * whole * (4 if hasAlpha else 3), [2 * whole, 0, whole, 3 * whole if hasAlpha else -1], chroma
  part = chroma[0] * chroma[1]
  return wide * (whole + 2 * part + (whole if hasAlpha else 0)), [0, whole, whole + part, whole + 2 * part if hasAlpha else -1], chroma


class Compositor:
  """The layers of one timeline as passes. source(entry, at) says how a shot's clip is read and proven (cutRender.py);
  inner(entry) gives the compositor of the timeline a shot shows, text(output) that of an output's titles."""

  def __init__(self, renderer):
    self.renderer, self.context, self.timeline, self.layers = renderer, renderer.context, renderer.timeline, renderer.layers
    self.tools, self.effects = renderer.tools, effectPasses.EffectPasses(self)

  def isLinear(self, entry):
    """Whether what light does to a shot's picture is worked out in light: as the shot states, or its track, or the
    project."""
    return self.context.lightOf(self.layers.trackOf[entry.shot], entry) == "linear"

  # Pictures

  def unpacked(self, scene, stored, pixelFormat, size, colour, rotation=0, mirrored=False):
    """Adds the pass that turns raw frames of a size into an upright image."""
    kind, across, down, hasAlpha, bits = takenAsStored[pixelFormat]
    _, planes, chroma = bytesOf(pixelFormat, size)
    matrix, pixelRange = colour
    finer, most = 2 ** (bits - 8), 2 ** bits - 1
    levels, terms = [0, most, 224 * finer if pixelRange == "tv" else most, most], [0, 0, 0, 0]
    if kind == 0:
      red, blue = matrixShares[matrix]
      green = 1 - red - blue
      levels[:2] = [16 * finer, 235 * finer] if pixelRange == "tv" else [0, most]
      terms = [2 * (1 - red), 2 * (1 - blue) * blue / green, 2 * (1 - red) * red / green, 2 * (1 - blue)]
    upright = size[::-1] if rotation in (90, 270) else size
    return scene.run("unpack", upright, {"bytesIn": stored}, stored=size, size=upright, planes=planes, chroma=[*chroma, across, down],
      kind=[kind, bits, 4 if hasAlpha else 3, mirrored], turn=[rotation // 90], levels=levels, matrix=terms)

  def weighed(self, scene, image, tables, size, down, linear=False):
    first, weights = tables
    return scene.run("weigh", size, {"a": image, "table": scene.held(weights), "lists": scene.held(first)}, **{"from": image.size},
      size=size, how=[down, weights.shape[1], linear])

  def scaled(self, scene, image, size, part, linear=False, kernel="bicubic"):
    """A part (left, top, width, height) of an image scaled to a size."""
    left, top, width, height = part
    if (width, left) != (image.size[0], 0) or size[0] != image.size[0]:
      image = self.weighed(scene, image, imageWeights.scaling(image.size[0], size[0], kernel, left, width), (width, image.size[1]),
        False, linear)
    if (height, top) != (image.size[1], 0) or size[1] != image.size[1]:
      image = self.weighed(scene, image, imageWeights.scaling(image.size[1], size[1], kernel, top, height), (width, height), True, linear)
    return image

  def picturePart(self, scene, entry, at, size, part, linear=False):
    """A part (left, top, width, height) of what a shot shows on the timeline's frames at, scaled to a size."""
    facts = self.layers.shown(entry)
    if facts.fill is not None:
      return self.colour(scene, [level / 255 for level in shotTitles.levelsOf(facts.fill)], part[2:])
    if facts.title is not None:
      return self.titled(scene, entry, facts.title, at, size[0] / self.timeline.width, part)
    if facts.drawing is not None:
      perPixel = size[0] / self.timeline.width
      return vectorPaths.drawn(scene, drawings.framesOf(facts.drawing, [frame - entry.start for frame in at], perPixel, part[:2]), part[2:])
    if facts.inner is not None:
      image = self.nested(scene, entry, at, size)
      return self.scaled(scene, image, size, part, linear)
    video, stream = facts.source.measured.video, self.renderer.sourceStream(entry, at)
    stored = scene.stream(bytesOf(stream.pixelFormat, (video.width, video.height))[0], stream, every=not facts.isStill)
    image = self.unpacked(scene, stored, stream.pixelFormat, (video.width, video.height), stream.colour, video.rotation, video.mirrored)
    return self.scaled(scene, image, size, part, linear)

  def titled(self, scene, entry, title, at, perPixel, part):
    """A title on the timeline's frames at (titleShapes.py): its box, over it the shadow, over that the letters."""
    drawing = titleShapes.Drawing(self.renderer.titleFace(entry, False).path, title, entry.length, self.timeline.frameRate, perPixel, part[:2])
    boxes, shadows, letters = zip(*(drawing.on(frame - entry.start) for frame in at))
    drawn = lambda shapes: vectorPaths.drawn(scene, shapes[:1] if all(own is shapes[0] for own in shapes) else shapes, part[2:])
    made = drawn(letters)
    if any(shadows):
      values = [titleShapes.numbersOn(title, frame - entry.start) for frame in at]
      shadow = drawn(shadows)
      if keyframes.levelsOf(title.shadowBlur) != [0]:
        shadow = self.softened(scene, shadow, [max(0.01, own["shadowBlur"] * perPixel) for own in values])
      shadow = self.combined(scene, self.black(scene, part[2:], 0), shadow, 0, ofFrames([[own["shadowOpacity"]] for own in values]))
      made = self.laidOn(scene, shadow, made, normal)
    return self.laidOn(scene, drawn(boxes), made, normal) if any(boxes) else made

  def nested(self, scene, entry, at, size):
    """The timeline a shot shows, composited on the frames it shows of it. A piece ends where that timeline's own pieces
    do, so all of them lie in one."""
    inner = self.renderer.inner(entry)
    with self.renderer.showing(entry):
      frames = over(lambda first, end: self.layers.framesShown(entry, first, end), at)
      pieces = inner.stretchPieces(min(frames), max(frames) + 1)
      if len(pieces) != 1:
        raise ProjectError(f"frames {min(at)} to {max(at)} of shot {entry.shot} show more than one piece of the timeline it shows")
      return inner.compositor.stack(scene, pieces[0], frames, self.renderer.innerSize(entry, size))

  def placed(self, scene, entry, at, size):
    """A shot's picture as its transform places it in the frame, before its key, its colour and its opacity."""
    if self.layers.shown(entry).isAdjustment:
      raise ProjectError(f"shot {entry.shot} is an adjustment, which has no picture of its own to place")
    layout, linear = self.layers.layout(entry, size), self.isLinear(entry)
    bends = any(effect.space == "picture" for effect in self.layers.effects(entry))
    if bends or self.layers.space.isFree(entry):
      image = self.stood(scene, entry, at, size, linear)
    elif self.layers.isTransformed(entry):
      placements = over(lambda first, end: self.layers.placements(entry, first, end), at)
      part = layout.taken(placements)
      image = self.picturePart(scene, entry, at, layout.picture, part, linear)
      image = self.resampled(scene, image, layout, placements, part, linear)
    else:
      width, height, left, top = layout.placed
      # Only scaled, by levels: exactly as where ffmpeg alone makes a plain piece of it.
      image = self.picturePart(scene, entry, at, (width, height), (0, 0, width, height))
      if (width, height, left, top) != (*size, 0, 0):
        image = self.set(scene, image, size, left, top)
    facts = self.layers.shown(entry)
    gains = None if facts.source is None or facts.isStill else shotCleaning.gains(self.context, entry.activeTake.source,
      over(lambda first, end: self.layers.framesShown(entry, first, end), at), shotCleaning.cleansOf(self.layers.looks(entry)))
    return image if gains is None else self.combined(scene, image, image, 10, ofFrames([[gain] for gain in gains]))

  def laidFlat(self, scene, entry, at, perPixel, canvas, linear=False):
    """A shot's picture fitted into the frame as it lies there untransformed, the frame being drawn at a size."""
    width, height, left, top = self.layers.shown(entry).box
    size, corner = (max(1, round(width * perPixel)), max(1, round(height * perPixel))), (round(left * perPixel), round(top * perPixel))
    image = self.picturePart(scene, entry, at, size, (0, 0, *size), linear)
    return image if (*size, *corner) == (*canvas, 0, 0) else self.set(scene, image, canvas, *corner)

  def stood(self, scene, entry, at, size, linear):
    """A shot's picture bent in its own space and placed by its transform, what it is linked to, its depth and the camera
    (sceneSpace.py): drawn once at the largest it is shown, over a shutter's moments, and out of focus by its distance."""
    space, timeline = self.layers.space, self.timeline
    box, drawn = self.layers.shown(entry).box, size[0] / timeline.width
    grown = drawn * space.scale(entry)
    canvas = (max(2, round(timeline.width * grown)), max(2, round(timeline.height * grown)))
    picture = (max(1, round(box[0] * grown)), max(1, round(box[1] * grown)))
    corner = (round(box[2] * grown), round(box[3] * grown))
    screen = numpy.diag([size[0] / timeline.width, size[1] / timeline.height, 1.0])
    shrunk = numpy.diag([timeline.width / canvas[0], timeline.height / canvas[1], 1.0])
    matrices = [[effectPasses.inverse(screen @ space.placed(entry, moment)[0] @ shrunk) for moment in space.moments(entry, frame)] for frame in at]
    bends = any(effect.space == "picture" for effect in self.layers.effects(entry))
    left = [[float(keyframes.valueAt(entry.value(name), frame - entry.start)) * grown for name in ("cropLeft", "cropTop", "cropRight",
      "cropBottom")] for frame in at]
    kept = [[corner[0] + cut[0], corner[0] + picture[0] - 1 - cut[2], corner[1] + cut[1], corner[1] + picture[1] - 1 - cut[3]]
      if cut[0] + cut[2] < picture[0] and cut[1] + cut[3] < picture[1] else [1e6, -1e6, 1e6, -1e6] for cut in left]
    if bends:
      image = self.laidFlat(scene, entry, at, grown, canvas, linear)
      image = self.effects.applied(scene, image, entry, at, grown, "picture", (0, 0), linear)
      part = (0, 0, *canvas)
      # What a bend carries beyond the picture's own edge still shows, unless it was cropped.
      kept = [own if any(cut) else [0, canvas[0] - 1, 0, canvas[1] - 1] for own, cut in zip(kept, left)]
    else:
      part = self.reached(matrices, size, (*corner, *picture))
      if part is None:
        return self.black(scene, size, 0)
      image = self.picturePart(scene, entry, at, picture, (part[0] - corner[0], part[1] - corner[1], part[2], part[3]))
    if any(mask.space == "picture" and mask.shape != "matte" for mask in entry.masks):
      image = self.combined(scene, image, self.maskPlane(scene, entry, at, (part[2], part[3]), "picture", grown, part[:2]), 7)
    image = self.laidBy(scene, image, matrices, size, ofFrames(kept), linear, part[:2])
    blurs = [space.blur(entry, frame) * drawn for frame in at]
    return self.effects.disc(scene, image, blurs) if entry.depth is not None and timeline.camera is not None and any(
      keyframes.levelsOf(timeline.camera.aperture)) else image

  def reached(self, matrices, size, picture):
    """The part (left, top, width, height) of a picture lying at (left, top, width, height) that a frame of a size takes
    pixels from by matrices that bring its places back, or None where it takes none."""
    corners = numpy.array([[0, 0, 1], [size[0], 0, 1], [0, size[1], 1], [*size, 1]], dtype=float).T
    low, high = numpy.array([numpy.inf] * 2), numpy.array([-numpy.inf] * 2)
    for matrix in (matrix for moments in matrices for matrix in moments):
      x, y, w = matrix @ corners
      if (w <= 1e-6).any():
        return picture
      low, high = numpy.minimum(low, [(x / w).min(), (y / w).min()]), numpy.maximum(high, [(x / w).max(), (y / w).max()])
    left, top = max(picture[0], math.floor(low[0]) - 2), max(picture[1], math.floor(low[1]) - 2)
    right, bottom = min(picture[0] + picture[2], math.ceil(high[0]) + 2), min(picture[1] + picture[3], math.ceil(high[1]) + 2)
    return None if left >= right or top >= bottom else (left, top, right - left, bottom - top)

  def laidBy(self, scene, image, matrices, size, kept, linear, corner=(0, 0)):
    """An image placed by matrices that bring every place of the frame back to it, a frame's being meaned."""
    rows = numpy.zeros((len(matrices), len(matrices[0]), 12), dtype=numpy.float32)
    for frame, moments in enumerate(matrices):
      for moment, matrix in enumerate(moments):
        rows[frame, moment, [0, 1, 2, 4, 5, 6, 8, 9, 10]] = numpy.asarray(matrix).ravel()
    return scene.run("place", size, {"a": image, "table": scene.changing(rows if (rows != rows[0]).any() else rows[:1])}, **{"from": image.size},
      size=size, how=[linear, *corner, rows.shape[1]], kept=kept)

  def untrailed(self, scene, entry, at, size):
    """A layer's picture as finished gives it to its trails, on other frames: placed, keyed, coloured and looked at."""
    image = self.placed(scene, entry, at, size)
    return self.looked(scene, self.coloured(scene, self.keyed(scene, image, entry, at), entry, at), entry, at)

  def resampled(self, scene, image, layout, placements, part, linear):
    """An image that is a part of a layout's scaled picture as the transforms place it, one a frame."""
    rows = numpy.zeros((len(placements), 12), dtype=numpy.float32)
    kept = []
    for row, values in zip(rows, placements):
      perColumn, perRow, column, line, *bounds = (float(number) for number in layout.sampling(values))
      downColumn, downRow = (float(factor * other) for factor, other in zip(layout.downFactors, (perRow, perColumn)))
      # The layout counts pixels by their number; the engine by where their middles lie, in the whole scaled picture
      # whichever part of it is at hand, so that a frame is the same whichever part its piece takes.
      row[:3] = perColumn, perRow, column - (perColumn + perRow) / 2 + 0.5
      row[4:7] = downColumn, downRow, line - (downColumn + downRow) / 2 + 0.5
      row[10] = 1
      kept.append(bounds)
    return scene.run("place", layout.size, {"a": image, "table": scene.changing(rows if len(set(placements)) > 1 else rows[:1])},
      **{"from": image.size}, size=layout.size, how=[linear, part[0], part[1], 1], kept=ofFrames(kept))

  def set(self, scene, image, size, left, top):
    """An image set on whole pixels into a transparent frame."""
    matrix = numpy.zeros((1, 12), dtype=numpy.float32)
    matrix[0, [0, 5, 10]], matrix[0, 2], matrix[0, 6] = 1, -left, -top
    return scene.run("place", size, {"a": image, "table": scene.held(matrix)}, **{"from": image.size}, size=size, how=[0, 0, 0, 1],
      kept=[0, image.size[0] - 1, 0, image.size[1] - 1])

  # Planes and small steps

  def colour(self, scene, levels, size):
    return scene.run("plane", size, {}, size=size, how=[9], numbers=levels)

  def black(self, scene, size, alpha=1):
    if not alpha:
      return scene.run("plane", size, {}, size=size, how=[8], numbers=[0])
    return self.colour(scene, [0, 0, 0], size)

  def combined(self, scene, one, two, how, numbers=(0,), light=0, plane=None):
    return scene.run("combine", one.size, {"a": one, "b": two, **({} if plane is None else {"c": plane})}, size=one.size,
      how=[how, light], numbers=numbers)

  def blurred(self, scene, image, deviations, linear):
    """An image blurred, in light where that is meant, by a deviation a frame: brought to light once, blurred, and back."""
    if not linear:
      return self.softened(scene, image, deviations)
    soft = self.softened(scene, self.combined(scene, image, image, 11), deviations)
    return self.combined(scene, soft, soft, 12)

  def softened(self, scene, image, deviations):
    """An image blurred by a deviation a frame, in its own pixels. A wide blur is worked out on every so many places alone
    and spread out again between them; how many follows from its own frame's deviation and no other's, so that a frame is
    the same whichever frames are made with it."""
    steps, whole = [max(1, int(deviation / stepShare)) for deviation in deviations], image.size
    across, down = ([-(-side // step) for step in steps] for side in whole)
    numbers, each = ofFrames([[deviation] for deviation in deviations]), lambda ones, others: ofFrames(list(zip(ones, others)))
    ways = lambda isDown: ofFrames([(isDown, step) for step in steps])
    image = scene.run("gauss", (max(across), whole[1]), {"a": image}, **{"from": whole}, size=each(across, [whole[1]] * len(across)),
      how=ways(0), numbers=numbers)
    image = scene.run("gauss", (max(across), max(down)), {"a": image}, **{"from": each(across, [whole[1]] * len(across))},
      size=each(across, down), how=ways(1), numbers=numbers)
    if max(steps) == 1:
      return image
    image = self.spread(scene, image, steps, whole[0], each(across, down), (whole[0], max(down)), each([whole[0]] * len(down), down), 0)
    return self.spread(scene, image, steps, whole[1], each([whole[0]] * len(down), down), whole, whole, 1)

  def spread(self, scene, image, steps, count, taken, size, given, isDown):
    """An image that holds every so many places of count along one way brought back to all of them: taken and given are
    its size and the size put out, on every frame or for all of them."""
    tables = {step: imageWeights.spreading(count, step, -(-count // step)) for step in set(steps)}
    taps = max(weights.shape[1] for _, weights in tables.values())
    tables = {step: (first, numpy.pad(weights, ((0, 0), (0, taps - weights.shape[1])))) for step, (first, weights) in tables.items()}
    held = lambda part: scene.changing([tables[step][part] for step in (steps if len(tables) > 1 else steps[:1])])
    return scene.run("weigh", size, {"a": image, "table": held(1), "lists": held(0)}, **{"from": taken}, size=given,
      how=[isDown, taps, 0])

  # What is done to a layer

  def keyed(self, scene, image, entry, at):
    """A layer's picture without what its shot's key and its track's key take away."""
    if not self.layers.isKeyed(entry):
      return image
    for look, base in self.layers.looks(entry):
      key = look.key
      if key is not None:
        numbers = [shotLooks.over(key, name, min(at) - base, max(at) + 1 - base) for name in ("tolerance", "softness", "despill")]
        rows = [[column[frame - min(at)] for column in numbers] for frame in at]
        spill = 0 if not any(keyframes.levelsOf(key.despill)) else 1 if shotLooks.spilling(key.colour) == "green" else 2
        image = scene.run("key", image.size, {"a": image}, size=image.size, how=[key.kind == "luma", spill],
          colour=shotLooks.keyColour(key.colour), numbers=ofFrames(rows))
    return image

  def coloured(self, scene, image, entry, at, colours=None):
    """A layer's picture through the colour settings given, each with the frame its keyframes count from: its grade's,
    its own and its track's where none are."""
    for colour, base in self.layers.colours(entry) if colours is None else colours:
      if not shotColour.isNeutral(colour):
        rows = [shotColour.numbersOn(colour, frame - base) for frame in at]
        image = shotColour.gradedImage(scene, image, colour, rows if len(set(rows)) > 1 else rows[:1],
          None if colour.lut is None else self.renderer.cubeOf(colour.lut, False))
    return image

  def looked(self, scene, image, entry, at):
    """A layer's picture through its looks, its shot's and then its track's (shotLooks.py states what each does)."""
    across, linear = image.size[0] / self.timeline.width, self.isLinear(entry)
    for look, base in self.layers.looks(entry):
      numbers = lambda part, name: [shotLooks.over(part, name, min(at) - base, max(at) + 1 - base)[frame - min(at)] for frame in at]
      # Asked of all the shot's keyframes and not of the piece's frames, which are not to differ by what they are made with.
      isOn = lambda part, name: any(keyframes.levelsOf(getattr(part, name)))
      rows = lambda part, *names: ofFrames(list(zip(*(numbers(part, name) for name in names))))
      if isOn(look, "blur"):
        image = self.blurred(scene, image, [level * across for level in numbers(look, "blur")], linear)
      if isOn(look, "sharpen"):
        soft = self.blurred(scene, image, [float(shotLooks.sharpenRadius * self.timeline.height) * across] * len(at), False)
        image = self.combined(scene, image, soft, 2, rows(look, "sharpen"))
      if look.glow is not None and isOn(look.glow, "strength"):
        bright = self.combined(scene, image, image, 3, rows(look.glow, "strength", "threshold"), linear)
        # What is bright is light already where light is meant, so its blur sums it as it is.
        bright = self.blurred(scene, bright, [level * across for level in numbers(look.glow, "radius")], False)
        image = self.combined(scene, image, bright, 6 if linear else 4 if look.glow.blend == "screen" else 5)
      if look.vignette is not None and isOn(look.vignette, "amount"):
        plane = scene.run("plane", image.size, {}, size=image.size, how=[2], numbers=rows(look.vignette, "amount", "radius", "softness"))
        image = self.combined(scene, image, plane, 9)
      if look.grain is not None and isOn(look.grain, "amount"):
        image = self.effects.grained(scene, image, at, numbers(look.grain, "amount"), look.grain.size, look.grain.seed)
    return image

  def effected(self, scene, image, entry, at):
    """A layer's picture through the effects that work on it as it lies in the frame."""
    return self.effects.applied(scene, image, entry, at, image.size[0] / self.timeline.width, "frame", (0, 0), self.isLinear(entry))

  def masked(self, scene, image, entry, at):
    """A layer's picture where its masks leave it; those that go with a picture that stands in space were applied to it
    there."""
    stands = self.layers.space.isFree(entry) or any(effect.space == "picture" for effect in self.layers.effects(entry))
    if not entry.masks or (stands and all(mask.space == "picture" for mask in entry.masks)):
      return image
    return self.combined(scene, image, self.maskPlane(scene, entry, at, image.size, "frame" if stands else None), 7)

  def maskPlane(self, scene, entry, at, size, space=None, grown=None, corner=(0, 0)):
    """What a shot's masks leave, one after another; of a space alone, and in a picture grown so many times whose top left
    lies at a corner, where those are given."""
    left = None
    for mask in entry.masks:
      if space is not None and (mask.space or "frame") != space:
        continue
      first, combine = left is None, {"add": 0, "subtract": 1, "intersect": 2}[mask.combine]
      shape = {"size": size, "first": [first], "across": [0], "down": [0], "box": [0], "more": [1, 0, 1]}
      bound = {} if first else {"a": left}
      if mask.shape == "matte":
        matte = self.matte(scene, mask, at, size)
        left = scene.run("shape", size, {**bound, "b": matte}, **shape, how=[3, combine, mask.inverted])
        continue
      values = over(lambda low, end: shotMasks.valuesOn(mask, low - entry.start, end - entry.start), at)
      maps = over(lambda low, end: self.layers.maskMaps(entry, mask, low, end, size), at) if grown is None else [
        (1 / grown, 0.0, (corner[0] + 0.5) / grown, 0.0, 1 / grown, (corner[1] + 0.5) / grown)] * len(at)
      pixels = [math.sqrt(abs(a * e - b * d)) for a, b, _, d, e, _ in maps]
      shape.update(across=ofFrames([own[:3] for own in maps]), down=ofFrames([own[3:] for own in maps]))
      kind, sides = {"rectangle": 0, "ellipse": 1, "outline": 2}[mask.shape], 0
      if mask.shape == "outline":
        corners = [shotMasks.outlineOf(points, mask.curved) for _, points in values]
        lines = numpy.array([[(*start, *end) for start, end in zip(own, own[1:] + own[:1])] for own in corners], dtype=numpy.float32)
        sides, bound = lines.shape[1], {**bound, "table": scene.changing(lines if (lines != lines[0]).any() else lines[:1])}
        shape["more"] = ofFrames([[1, 0, max(feather, pixel)] for (feather, _), pixel in zip(values, pixels)])
      else:
        turned = [(math.cos(math.radians(own[5])), math.sin(math.radians(own[5]))) for own in values]
        shape["box"] = ofFrames([[own[1], own[2], own[3] / 2, own[4] / 2] for own in values])
        shape["more"] = ofFrames([[*turn, max(own[0], pixel)] for turn, own, pixel in zip(turned, values, pixels)])
      left = scene.run("shape", size, bound, **shape, how=[kind, combine, mask.inverted, sides])
    return left

  def matte(self, scene, mask, at, size):
    """A matte's plane: the alpha of the shot it names as that shot's transform places it in the frame, or its brightness
    times that alpha; nothing where the shot does not lie."""
    matte = self.layers.matteOf(mask, min(at), max(at) + 1)
    if matte is None:
      return scene.run("plane", size, {}, size=size, how=[8], numbers=[0])
    return scene.run("plane", size, {"a": self.placed(scene, matte, at, size)}, size=size, how=[mask.matteChannel == "brightness"], numbers=[0])

  def finished(self, scene, image, entry, at):
    """A layer's placed picture through its key, its colour settings, its looks, its masks and its opacity."""
    image = self.looked(scene, self.coloured(scene, self.keyed(scene, image, entry, at), entry, at), entry, at)
    image = self.effected(scene, image, entry, at)
    image = self.masked(scene, image, entry, at)
    opacities = over(lambda first, end: self.layers.opacities(entry, first, end), at)
    if all(opacity == 1 for opacity in opacities):
      return image
    clear = scene.run("plane", image.size, {}, size=image.size, how=[8], numbers=ofFrames([[float(opacity)] for opacity in opacities]))
    return self.combined(scene, image, clear, 7)

  def layer(self, scene, entry, at, size):
    return self.finished(scene, self.placed(scene, entry, at, size), entry, at)

  # The stack

  def laidOn(self, scene, stack, image, blend):
    return scene.run("blend", stack.size, {"a": stack, "b": image}, size=stack.size, how=[0 if blend == normal else blendModes.index(blend)])

  def changed(self, scene, stack, change, at):
    """A transition over a stack: the stack with the outgoing shot on it going over into the stack with the incoming."""
    outgoing, incoming = (self.laidOn(scene, stack, self.layer(scene, entry, at, stack.size), self.layers.blend(entry))
      for entry in change.entries)
    transition, progress = change.transition, [float(share) for share in over(lambda first, end: self.layers.progress(change, first,
      end), at)]
    if transition.kind == "crossfade":
      return self.combined(scene, outgoing, incoming, 0, ofFrames([[share] for share in progress]))
    if transition.kind in dipLevels:
      colour = self.colour(scene, [dipLevels[transition.kind]] * 3, stack.size)
      dipped = self.combined(scene, outgoing, colour, 0, ofFrames([[min(1, 2 * share)] for share in progress]))
      return self.combined(scene, dipped, incoming, 0, ofFrames([[max(0, 2 * share - 1)] for share in progress]))
    order = {}
    if transition.kind == "lumaWipe":
      video, stream = self.context.source(transition.pattern).measured.video, self.renderer.patternStream(change, at)
      stored = scene.stream(bytesOf(stream.pixelFormat, (video.width, video.height))[0], stream, every=False)
      pattern = self.unpacked(scene, stored, stream.pixelFormat, (video.width, video.height), stream.colour, video.rotation, video.mirrored)
      order = {"b": self.scaled(scene, pattern, stack.size, (0, 0, *stack.size))}
    plane = scene.run("plane", stack.size, order, size=stack.size, how=[wipeWays[transition.kind]],
      numbers=ofFrames([[share, float(transition.softness)] for share in progress]))
    return self.combined(scene, outgoing, incoming, 1, plane=plane)

  def stack(self, scene, piece, at, size, stack=None):
    """The layers of a piece laid from the bottom onto black, or onto a stack that is given, on the timeline's frames at."""
    stack = self.black(scene, size) if stack is None else stack
    for layer in piece.layers:
      if isinstance(layer, Change):
        stack = self.changed(scene, stack, layer, at)
      elif self.layers.shown(layer).isAdjustment:
        stack = self.laidOn(scene, stack, self.finished(scene, stack, layer, at), self.layers.blend(layer))
      else:
        stack = self.laidOn(scene, stack, self.layer(scene, layer, at, size), self.layers.blend(layer))
    return stack

  def framed(self, scene, image, layout, placements, output):
    """An output's frame taken out of the timeline's composite: the composite scaled to the size it has in the output at
    the piece's largest zoom, and the frame cut out of it, on whole pixels where the framing stays over the piece and
    resampled where it moves, over black."""
    picture, moves = tuple(layout.picture), len(set(placements)) > 1
    if moves:
      part = layout.taken(placements)
      image = self.resampled(scene, self.scaled(scene, image, picture, part, kernel=output.scaler), layout, placements, part, False)
    else:
      sampled = layout.sampling(placements[0])
      left, top = rounded(sampled[2]), rounded(sampled[3])
      image = self.set(scene, self.scaled(scene, image, picture, (0, 0, *picture), kernel=output.scaler), layout.size, -left, -top)
    return self.laidOn(scene, self.black(scene, layout.size), image, normal)

  def stored(self, scene, image, pixelFormat):
    """Adds the passes that turn a finished frame into the bytes of the planar format an encoder takes, in the matrix of its
    size at limited range, dithered: the colour brought to the size it is stored at by the scaler's weights."""
    (width, height), (_, across, down, _, bits) = image.size, takenAsStored[pixelFormat]
    chroma = width // across, height // down
    red, blue = matrixShares[sourceColour.outputColour(width, height)[0]]
    small = self.scaled(scene, image, chroma, (0, 0, *chroma))
    count = bytesOf(pixelFormat, image.size)[0]
    return scene.bytesOf("store", count, (2048, -(-count // 8192)), {"a": image, "b": small}, size=image.size, chroma=chroma,
      shares=[red, blue, 0.5 / (1 - blue), 0.5 / (1 - red)], how=[bits])

  def picture(self, scene, piece, size, output=None, at=None):
    """The composite of a piece, or of the frames at of it, at a size: the timeline's own frame, or that of one of its outputs."""
    at = list(range(piece.first, piece.end)) if at is None else at
    if output is None:
      return self.stack(scene, piece, at, size)
    layout, placements, inner = self.renderer.framing(at, output, size)
    text = self.renderer.text(output)
    shown, titles = cutOutputs.parted(piece, text.timeline, output)
    return text.compositor.stack(scene, titles, at, size, self.framed(scene, self.stack(scene, shown, at, inner), layout, placements,
      output))

