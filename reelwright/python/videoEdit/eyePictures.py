"""Pictures that hold a stretch of time in one still, made for an eye that sees no motion: the frames that matter with
random ones among them, a movement laid over itself, one line of the picture over all frames, the way everything goes as
arrows, where and when the picture changes, and a sudden change close up."""
import cv2
import numpy

from videoEdit import drawing
from videoEdit.drawing import Pen, blank, captioned, faint, headed, ink, kept, quiet, ramp, series, stacked, tiled, turned
from videoEdit.eyeFindings import placeOf, surrounding
from videoEdit.eyeMeasures import Follower, cameraOf, gridColumns, gridRows
from videoEdit.exactTime import formatMilliseconds
from videoEdit.perceivedMedia import grey

sheetTileWidth = 320


def tileSize(subject, width):
  return width, max(2, 2 * round(subject.size[1] * width / subject.size[0] / 2))


def stamp(subject, frame):
  return f"f{frame} {formatMilliseconds(subject.timeOf(frame))}s"


def chosenFrames(measures, shots, sudden, most):
  """[(frame, why)] of the frames worth looking at: a middle of each shot, the strongest sudden changes, the greatest
  movement, the darkest and brightest, and random frames, a fifth of all, drawn evenly from the rest of the stretch by a
  seed of its own, so that what no measure looks for can show. In order of time."""
  chosen = {}

  def take(frame, why):
    frame = int(min(measures.end - 1, max(measures.first, frame)))
    if all(abs(frame - other) > 1 for other in chosen):
      chosen[frame] = why
  random = numpy.random.default_rng(measures.first * 7919 + measures.end)
  wild = max(1, most // 5)
  for part in range(wild):
    low = measures.first + part * len(measures) // wild
    high = measures.first + (part + 1) * len(measures) // wild
    take(int(random.integers(low, max(low + 1, high))), "random")
  for change in sudden[:max(2, most // 5)]:
    take(change["frame"], f"sudden change, {placeOf(change['box']).removeprefix('the ')}")
  if len(shots) <= most - len(chosen):
    for shot in shots:
      take((shot.first + shot.end) // 2, f"middle of shot {shot.name}")
  else:
    for place in numpy.linspace(0, len(shots) - 1, max(1, most - len(chosen))).round().astype(int):
      take((shots[place].first + shots[place].end) // 2, f"middle of shot {shots[place].name}")
  starts = {shot.first for shot in shots}
  change = measures["change"].copy()
  for start in starts:
    change[max(0, start - measures.first - 1):start - measures.first + 2] = 0
  around = surrounding(change, 12, 0.8) if len(change) > 3 else change
  for frame, why in ((int(change.argmax()), "most movement"), (int((change / (around + 0.5)).argmax()), "movement least like that around it"),
      (int(measures["lightness"].argmin()), "darkest"), (int(measures["lightness"].argmax()), "brightest"),
      (int(measures["sharpness"].argmin()), "softest"), (0, "first"), (len(measures) - 1, "last")):
    if len(chosen) < most:
      take(frame + measures.first, why)
  return sorted(chosen.items())


def framesSheet(context, subject, chosen, name, title, columns=4, marks=None):
  """The frames chosen, each with its frame, its time and why it is there; marks draws boxes on a frame's tile."""
  pen, size = Pen(context.tools), tileSize(subject, sheetTileWidth)
  pictures = subject.pictures([frame for frame, _ in chosen], size)
  tiles = []
  for frame, why in chosen:
    tile = turned(pictures[frame])
    for box, text, colour in (marks or {}).get(frame, ()):
      left, top, right, bottom = (int(side * size[place % 2] / 100) for place, side in enumerate(box))
      cv2.rectangle(tile, (left, top), (max(left + 1, right - 1), max(top + 1, bottom - 1)), colour, 2)
      if text:
        pen.onPlate(tile, text, left, top - 18 if top > 20 else top, colour, 13)
    tiles.append(captioned(pen, tile, [stamp(subject, frame), why], [ink, quiet]))
  sheet = headed(pen, tiled(tiles, min(columns, len(tiles))), title)
  return {"file": kept(context, subject, name, sheet), "shows": title, "frames": [frame for frame, _ in chosen]}


def onionSkin(context, subject, shot, movers, name):
  """A movement in one still: the picture as it mostly is over the shot, the moving things laid on it as they are on
  eight frames, tinted from blue at the first to orange at the last, and the way the largest of them went."""
  pen = Pen(context.tools)
  size = tileSize(subject, min(960, subject.size[0] // 2 * 2))
  steps = min(8, shot.frames)
  frames = sorted({shot.first + place * (shot.frames - 1) // max(1, steps - 1) for place in range(steps)})
  pictures = subject.pictures(frames, size)
  stack = numpy.stack([pictures[frame] for frame in frames]).astype(numpy.float32)
  usual = numpy.median(stack, 0)
  sheet = usual * 0.8
  early, late = numpy.array(series[0], numpy.float32)[::-1], numpy.array(series[1], numpy.float32)[::-1]
  for place, frame in enumerate(frames):
    away = numpy.abs(stack[place] - usual).max(2)
    cover = cv2.GaussianBlur(numpy.clip((away - 14) / 30, 0, 1), (0, 0), 1.5)[..., None]
    way = place / max(1, len(frames) - 1)
    tint = early * (1 - way) + late * way
    sheet = sheet * (1 - cover * 0.6) + (0.6 * stack[place] + 0.4 * tint) * cover * 0.6
  picture = turned(numpy.clip(sheet, 0, 255).astype(numpy.uint8))
  for number, mover in enumerate(mover for mover in movers[:3] if not mover["laidOver"]):
    middle = lambda box: ((box[0] + box[2]) * size[0] / 200, (box[1] + box[3]) * size[1] / 200)
    start = numpy.array(middle(mover["startsAt"]))
    end = start + numpy.array([mover["toX"], mover["toY"]]) * size[0] / 100
    if numpy.hypot(*(end - start)) > 12:
      cv2.arrowedLine(picture, tuple(int(side) for side in start), tuple(int(side) for side in end), ink, 2, cv2.LINE_AA, tipLength=0.12)
      pen.onPlate(picture, f"{mover['net']:.0f}% of the width", *(end + 6), ink)
  sheet = headed(pen, picture, f"onion skin of frames {shot.first} to {shot.end - 1}", [
    f"what differs from the usual picture on frames {', '.join(map(str, frames))}: blue the first, orange the last; an arrow is how far "
    "what moves most went"])
  return {"file": kept(context, subject, name, sheet), "shows": f"one movement in one still, frames {shot.first} to {shot.end - 1}", "frames": frames}


def timeSlice(context, subject, measures, shot, name, line=None, down=None):
  """One line of the picture over every frame of a shot, a frame a row (or, for a line that runs down, a column): an even
  movement is a straight slant, a stop a line along time, a repeated frame a step, a jump a break. The line is where
  most moves, unless its place is given in percent."""
  pen = Pen(context.tools)
  part = measures.over(shot.first, shot.end)
  moves = numpy.hypot(part["moveXGrid"] + part["panX"][:, None, None], part["moveYGrid"] + part["panY"][:, None, None])[1:]
  moved = moves.mean(0) if len(moves) else numpy.zeros((gridRows, gridColumns))
  if down is None:
    across = float(numpy.abs(part["moveXGrid"] + part["panX"][:, None, None]).mean())
    downwards = float(numpy.abs(part["moveYGrid"] + part["panY"][:, None, None]).mean())
    down = downwards > 1.2 * across
  if line is None:
    along = moved.mean(0) if down else moved.mean(1)
    line = 100 * (int(along.argmax()) + 0.5) / len(along)
  size = tileSize(subject, min(960, subject.size[0] // 2 * 2))
  stripes, at = [], int(line * (size[0] if down else size[1]) / 100)
  for _, pixels in subject.pixels(shot.first, shot.end, size):
    stripes.append((pixels[:, at] if down else pixels[at]).copy())
  thick = max(1, min(12, 700 // len(stripes)))
  woven = numpy.repeat(numpy.stack(stripes, 1 if down else 0), thick, 1 if down else 0)
  picture = turned(woven)
  whole = turned(subject.pictures([(shot.first + shot.end) // 2], size)[(shot.first + shot.end) // 2])
  cv2.line(whole, (at, 0) if down else (0, at), (at, size[1]) if down else (size[0], at), drawing.warning, 2)
  gutter = 74
  if down:
    band = blank(picture.shape[1], 22)
    for frame in range(shot.first, shot.end, max(1, round(100 / thick / 5) * 5)):
      x = (frame - shot.first) * thick
      pen.write(band, f"f{frame}", x, 3, quiet, 13)
    sheet = tiled([whole, numpy.vstack([picture, band])], 2) if picture.shape[1] + whole.shape[1] <= drawing.mostSide + 400 else stacked([whole, numpy.vstack([picture, band])])
  else:
    band = blank(gutter, picture.shape[0])
    for frame in range(shot.first, shot.end, max(1, round(30 / thick / 4) * 4)):
      pen.write(band, f"f{frame}", 4, (frame - shot.first) * thick, quiet, 13)
    sheet = stacked([numpy.hstack([blank(gutter, whole.shape[0]), whole]), numpy.hstack([band, picture])])
  notes = [f"the yellow line of the picture on frames {shot.first} to {shot.end - 1}, time running {'right' if down else 'down'}, a frame "
    f"{thick} pixel{'s' if thick > 1 else ''} thick", "even movement slants straight; a stop runs along time; steps are repeated drawings; a break is a jump"]
  return {"file": kept(context, subject, name, headed(pen, sheet, "time slice", notes)), "shows": "one line of the picture over all frames of the stretch",
    "frames": [shot.first, shot.end - 1]}


def flowPicture(context, subject, first, last, name):
  """Which way everything goes from one frame to another as arrows on the later one: what the camera does in grey, what
  moves otherwise in orange, with a scale."""
  pen, size = Pen(context.tools), tileSize(subject, min(960, subject.size[0] // 2 * 2))
  small = subject.scaled(480)
  pictures, shown = subject.pictures([first, last], small), subject.pictures([last], size)[last]
  follower = Follower(small)
  back, believed = follower.between(grey(pictures[first]), grey(pictures[last]))
  camera, (share, _, _) = cameraOf(follower, back, believed)
  picture = (turned(shown) * 0.55).astype(numpy.uint8)
  scale, times = size[0] / small[0], 1.0
  step = max(12, small[0] // 32)
  longest = float(numpy.quantile(numpy.hypot(back[..., 0], back[..., 1])[believed], 0.98)) if believed.any() else 0
  if longest > 0:
    times = max(1.0, min(8.0, step * 0.9 / longest))
  for y in range(step // 2, small[1], step):
    for x in range(step // 2, small[0], step):
      near = believed[max(0, y - step // 3):y + step // 3, max(0, x - step // 3):x + step // 3]
      if near.mean() < 0.15:
        continue
      way = numpy.median(back[max(0, y - step // 3):y + step // 3, max(0, x - step // 3):x + step // 3][near], 0)
      expected = numpy.zeros(2)
      if camera is not None:
        here = numpy.array([x - (small[0] - 1) / 2, y - (small[1] - 1) / 2])
        expected = camera[:, :2] @ here + camera[:, 2] - here
      own = float(numpy.hypot(*(way - expected))) > 0.6
      if numpy.hypot(*way) < 0.3 and not own:
        continue
      tail = (int((x + way[0] * times) * scale), int((y + way[1] * times) * scale))
      cv2.arrowedLine(picture, tail, (int(x * scale), int(y * scale)), series[1] if own else quiet, 2 if own else 1, cv2.LINE_AA, tipLength=0.35)
  notes = [f"an arrow is {times:.1f} times the way gone between the two frames; orange goes its own way, grey goes with the camera "
    f"({100 * share:.0f}% of what could be followed); no arrow: nothing to follow, or still"]
  return {"file": kept(context, subject, name, headed(pen, picture, f"movement from frame {first} to frame {last}", notes)),
    "shows": f"the way everything goes from frame {first} to {last}", "frames": [first, last]}


def changeMap(context, subject, measures, shot, name):
  """Where and when a shot changes: over its middle frame, how much each place changes in all beyond the camera's move;
  under it, the same place across and time down."""
  pen, size = Pen(context.tools), tileSize(subject, min(960, subject.size[0] // 2 * 2))
  part = measures.over(shot.clearFirst, shot.clearEnd)["changeGrid"][1:]
  middle = (shot.first + shot.end) // 2
  picture = turned(subject.pictures([middle], size)[middle])
  total = part.mean(0) if len(part) else numpy.zeros((gridRows, gridColumns))
  most = max(1.0, float(total.max()))
  heat = cv2.resize(ramp(total / most), size, interpolation=cv2.INTER_NEAREST)
  dim = cv2.cvtColor(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
  over = cv2.addWeighted(dim, 0.45, heat, 0.75, 0)
  columns = part.max(1) if len(part) else numpy.zeros((1, gridColumns))
  top = max(1.0, float(columns.max()))
  thick = max(2, min(10, 420 // max(1, len(columns))))
  rows = cv2.resize(ramp(columns / top), (size[0], len(columns) * thick), interpolation=cv2.INTER_NEAREST)
  for frame in range(0, len(columns), max(1, round(24 / thick / 4) * 4)):
    pen.onPlate(rows, f"f{shot.clearFirst + 1 + frame}", 2, frame * thick, ink, 12)
  key = blank(size[0], 22)
  key[4:18, 8:208] = ramp(numpy.linspace(0, 1, 200))[None]
  pen.write(key, f"none to {most:.0f} levels a frame above, to {top:.0f} below", 216, 3, quiet, 13)
  sheet = headed(pen, stacked([over, key, rows]), f"where frames {shot.first} to {shot.end - 1} change",
    ["above: how much each place changes beyond the camera's move; below: the same places across, time running down"])
  return {"file": kept(context, subject, name, sheet), "shows": "where, and when, the picture changes beyond the camera's move",
    "frames": [shot.first, shot.end - 1]}


def closeUps(context, subject, places, name, title):
  """Places close up in time, a row each: places are {"box", "frames": the frames shown, "notes": a word under each}."""
  pen, size, rows = Pen(context.tools), subject.scaled(1920), []
  for place in places:
    left, top, right, bottom = place["box"]
    wide = min(size[0], max(size[0] * 0.16, (right - left) / 100 * size[0] * 1.6, (bottom - top) / 100 * size[1] * 1.6 * 16 / 9))
    high = min(wide * 9 / 16, size[1])
    x0 = int(min(max(0, (left + right) / 200 * size[0] - wide / 2), size[0] - wide))
    y0 = int(min(max(0, (top + bottom) / 200 * size[1] - high / 2), size[1] - high))
    pictures, tiles = subject.pictures(place["frames"], size), []
    for frame, note in zip(place["frames"], place["notes"]):
      part = cv2.resize(turned(pictures[frame])[y0:y0 + int(high), x0:x0 + int(wide)], (256, 144), interpolation=cv2.INTER_AREA if wide > 256 else cv2.INTER_CUBIC)
      tiles.append(captioned(pen, part, [f"{stamp(subject, frame)} {note}"], [quiet if note in ("before", "after") else ink]))
    rows.append(tiled(tiles, len(tiles)))
  notes = [f"row {number}: {placeOf(place['box'])}" for number, place in enumerate(places, 1)]
  return {"file": kept(context, subject, name, headed(pen, stacked(rows), title, notes)), "shows": title,
    "frames": [frame for place in places for frame in place["frames"]][:20]}


def roundSudden(subject, change):
  """What closeUps shows of a sudden change: two frames either side of it."""
  frames = [frame for frame in range(change["frame"] - 2, change["frame"] + 3) if 0 <= frame < subject.count]
  return {"box": change["box"], "frames": frames,
    "notes": ["before" if frame < change["frame"] else "the change" if frame == change["frame"] else "after" for frame in frames]}


def acrossRemake(remake):
  """What closeUps shows of a remake: five frames from before it to its end."""
  frames = sorted({int(place) for place in numpy.linspace(remake["before"], max(remake["until"], remake["before"] + 4), 5).round()})
  return {"box": remake["box"], "frames": frames, "notes": ["before", *["on the way"] * (len(frames) - 2), "after"]}


def alongSlide(one):
  """What closeUps shows of a part that is moved: five frames over its way."""
  frames = sorted({int(place) for place in numpy.linspace(one["first"], one["last"], 5).round()})
  return {"box": one["box"], "frames": frames, "notes": ["before", *["on the way"] * (len(frames) - 2), "after"]}
