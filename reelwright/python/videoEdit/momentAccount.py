"""inspectMoment: one moment held still and taken apart, for a question that a stretch does not answer. A question names a
recipe, which chooses the few frames that tell its explanations apart and says why those."""
import cv2
import numpy

from videoEdit import earAccount, earMeasures, eyeAccount, eyeCuts, eyeFindings, eyeMeasures, eyePictures, eyeThings
from videoEdit.drawing import Pen, captioned, headed, ink, kept, quiet, ramp, series, tiled, turned
from videoEdit.evidence import Line, answered, clock, seconds
from videoEdit.exactTime import formatTime
from videoEdit.eyeFindings import directionOf, placeOf
from videoEdit.modelRunner import whatIsMissing
from videoEdit.perceivedMedia import Kept
from videoEdit.projectFiles import ProjectError

# question: what it shows, and what tells one explanation from another.
questions = {
  "what": "the frame, what is in it and what draws the eye, what moves there, and what sounds",
  "hitch": "whether a movement hitches here: consecutive frames with the way the picture goes into each",
  "seam": "whether a patch, a mask's edge or a paint-out shows in a region: the frames on which the region's rim and its inside go most apart",
  "jump": "whether a thing in a region (a title, a face) jumps: where it lies on every frame, and the frames of its greatest steps",
  "cut": "how the cut nearest to the moment meets a viewer: the frames either side with where the eye is likely to be, and the movement into and out of it",
  "sound": "what sounds here, taken apart"}
reach = 1.0


def regionOf(subject, region):
  """A region in percent of the picture, from [left, top, right, bottom] in percent."""
  if region is None:
    return None
  if len(region) != 4 or any(isinstance(side, bool) or not isinstance(side, (int, float)) for side in region):
    raise ProjectError("region is [left, top, right, bottom] in percent of the picture, such as [40, 70, 60, 90]")
  left, top, right, bottom = region
  if not (0 <= left < right <= 100 and 0 <= top < bottom <= 100) or right - left < 2 or bottom - top < 2:
    raise ProjectError(f"a region lies inside the picture, 0 to 100 percent, and is 2 percent wide and high at least, got {region}")
  return tuple(float(side) for side in region)


def inspectMoment(subject, time, question, region):
  """The answer of the tool inspectMoment."""
  if question not in questions:
    raise ProjectError(f"question is one of {list(questions)}, got {question!r:.40}")
  region = regionOf(subject, region)
  if question in ("seam", "jump") and region is None:
    raise ProjectError(f"the question {question} is about a place: give region, [left, top, right, bottom] in percent of the picture")
  if region is not None and question in ("hitch", "cut", "sound"):
    raise ProjectError(f"region goes with the questions what, seam and jump, not with {question}")
  if not 0 <= time < subject.duration:
    raise ProjectError(f"the time {formatTime(time)} is outside {subject.name}, which runs from 0 to {formatTime(subject.duration)}")
  if question == "sound":
    return soundMoment(subject, time)
  if not subject.hasPicture:
    raise ProjectError(f"{subject.name} is sound without a picture; the question sound takes it apart")
  frame = subject.frameAt(time)
  return {"what": whatMoment, "hitch": hitchMoment, "seam": seamMoment, "jump": jumpMoment, "cut": cutMoment}[question](subject, frame, region)


def told(subject, frame, lines, pictures, limits, used, findings=()):
  return answered(subject, "moment", lines, list(findings), pictures, limits, {name: eyeAccount.ways.get(name) or earAccount.ways[name] for name in used},
    stretch={"at": seconds(subject.timeOf(frame)), "frame": frame, "state": subject.stateOf(frame, frame + 1)})


def soundMoment(subject, time):
  begin, stop = max(0.0, float(time) - 1.5), min(float(subject.duration), float(time) + 1.5)
  from fractions import Fraction
  return earAccount.listen(subject, Fraction(str(round(begin, 2))), min(subject.duration, Fraction(str(round(stop, 2)))), "moment")


def around(subject, frame, frames):
  return max(0, frame - frames), min(subject.count, frame + frames + 1)


def whatMoment(subject, frame, region):
  """The frame as it is, with what a model finds in it and what is likely to draw the eye; close up where a region is
  named; and in words what moves and sounds."""
  held, pen = Kept(subject.tools), Pen(subject.tools)
  first, end = around(subject, frame, max(4, int(float(subject.frameRate) / 2)))
  measures = eyeMeasures.measured(subject, held, first, end)
  size = subject.scaled(1280)
  pixels = subject.pictures([frame], size)[frame]
  asks = whatIsMissing(subject.tools) is None
  things = eyeThings.thingsOn(subject, held, [frame])[frame] if asks else []
  texts = eyeThings.textOn(subject, held, [frame])[frame] if asks else []
  place = frame - first
  moving = eyeCuts.movingOver(measures, max(1, place - 2), min(len(measures), place + 3))
  pull = eyeThings.pullOf(pixels, moving, things, [box for _, _, box in texts])
  x, y, share = eyeThings.drawnTo(pull)
  lines = [Line(f"frame {frame} at {clock(subject.timeOf(frame))}: " + (eyeThings.described(things) or ("nobody that was found" if asks else "no model asked what is in it")), 8.0),
    Line(f"the eye is likely drawn to {placeOf((x - 5, y - 5, x + 5, y + 5))} ({x:.0f}% across, {y:.0f}% down, {100 * share:.0f}% of the pull): a rule of thumb", 6.0)]
  if things and (people := [one for one in things if one.name == "person"]):
    near = eyeThings.depthOn(subject, held, [frame])[frame]
    order = sorted(people, key=lambda one: -eyeThings.nearnessOf(near, one.box))
    if len(order) > 1:
      lines.append(Line("nearest first: the person at " + ", then at ".join(placeOf(one.box) for one in order), 4.0))
  lines += [Line(f"text at {placeOf(box)} reads \"{text}\" (read with {sure:.2f}), contrast {eyeThings.contrastOf(pixels, box):.1f}:1", 5.0) for text, sure, box in texts]
  shot = next(one for one in eyeFindings.shotsOf(measures) if one.first <= frame < one.end)
  camera = eyeFindings.cameraOf(measures, shot, float(subject.frameRate))
  lines.append(Line(f"round it {eyeAccount.cameraWords(camera, float(subject.frameRate))}; " + ("; ".join(eyeAccount.moverWords(mover, {frame: things})
    for mover in eyeFindings.moversOf(measures, shot, float(subject.frameRate), 3) if not mover["laidOver"]) or "nothing else moves"), 5.5))
  marked = turned(pixels)
  for thing in things:
    left, top, right, bottom = (int(side * size[axis % 2] / 100) for axis, side in enumerate(thing.box))
    colour = series[1] if thing.name == "human face" else series[0]
    cv2.rectangle(marked, (left, top), (right, bottom), colour, 2)
    pen.onPlate(marked, f"{thing.name.removeprefix('human ')} {thing.sureness:.2f}", left, max(0, top - 18), colour, 13)
  cv2.circle(marked, (int(x * size[0] / 100), int(y * size[1] / 100)), 18, series[3], 3, cv2.LINE_AA)
  heat = cv2.resize(ramp(pull / pull.max()), size, interpolation=cv2.INTER_CUBIC)
  tiles = [captioned(pen, marked, ["boxes: what was found; yellow ring: where the eye is likely to be"], [quiet]),
    captioned(pen, cv2.addWeighted(turned(pixels), 0.45, heat, 0.6, 0), ["what draws the eye: lighter draws more"], [quiet])]
  if region is not None:
    whole = subject.pictures([frame], subject.size)[frame]
    left, top, right, bottom = (int(side * subject.size[axis % 2] / 100) for axis, side in enumerate(region))
    part = turned(whole[top:bottom, left:right])
    times = max(1, min(8, size[0] // max(1, part.shape[1])))
    tiles.append(captioned(pen, cv2.resize(part, None, fx=times, fy=times, interpolation=cv2.INTER_NEAREST), [f"the region at {times} times its own pixels"], [quiet]))
  picture = headed(pen, tiled(tiles, 2), f"frame {frame} of {subject.name}")
  pictures = [{"file": kept(subject.context, subject, f"moment-{frame:06d}", picture), "shows": "the frame, what is in it and what draws the eye", "frames": [frame]}]
  if frame > 0:
    pictures.append(eyePictures.flowPicture(subject.context, subject, max(shot.first, frame - 2), min(shot.end - 1, frame + 1), f"flow-{frame:06d}"))
  return told(subject, frame, lines, pictures, "one frame looked at, movement over half a second either side; where the eye goes is a rule of thumb, held against no recording of eyes",
    ["flow", *(["found", "read"] if asks else [])])


def hitchMoment(subject, frame, _):
  """Seven frames in a row with how far the picture goes into each, about the step that breaks the motion most."""
  held, pen, rate = Kept(subject.tools), Pen(subject.tools), float(subject.frameRate)
  first, end = around(subject, frame, int(rate))
  measures = eyeMeasures.measured(subject, held, first, end)
  shot = next(one for one in eyeFindings.shotsOf(measures) if one.first <= frame < one.end)
  part = measures.over(shot.first, shot.end)
  cadence = eyeFindings.cadenceOf(measures, shot, [(frame, frame + 1, (0, 0, 100, 100)) for frame in subject.seams()])
  hitches = eyeFindings.hitchesOf(measures, shot, cadence)
  activity = eyeCuts.activityOf(part, [shot])
  places = range(1, len(part))
  usual = float(numpy.median(activity[1:])) if len(part) > 1 else 0.0
  near = [place for place in places if abs(place + shot.first - frame) <= rate / 2] or list(places)
  worst = max(near, key=lambda place: abs(activity[place] - usual), default=0) + shot.first
  marks = sorted(sum(hitches.values(), []))
  if marks:
    worst = min(marks, key=lambda one: abs(one - frame))
  frames = [one for one in range(worst - 3, worst + 4) if shot.first <= one < shot.end]
  pictures = subject.pictures(frames, eyePictures.tileSize(subject, 300))
  tiles = [captioned(pen, turned(pictures[one]), [eyePictures.stamp(subject, one), f"goes {activity[one - shot.first]:.2f}%" + (" <" if one == worst else "")], [ink, series[3] if one == worst else quiet])
    for one in frames]
  sheet = headed(pen, tiled(tiles, 4), "into each frame the picture goes this far (percent of the width, the mean over the picture)", [f"the usual step here is {usual:.2f}%"])
  named = {"late": "a frame is shown twice and the next leaps to catch up", "doubled": "a frame is shown twice", "missing": "a frame seems to be missing"}
  lines = [Line(f"round frame {frame} the picture usually goes {usual:.2f}% of the width a frame; {eyeAccount.cadenceWords(cadence, rate)}", 8.0)]
  lines += [Line(f"at frame {', '.join(map(str, places_))}: {named[name]}", 7.0) for name, places_ in hitches.items() if places_]
  if not marks:
    lines.append(Line("no doubled or missing frame was found in an even motion here; " + ("held drawings are how the shot is made, not a hitch" if cadence["kind"] in ("steps", "changes") else
      "the frames of the step least like the others are shown"), 6.0))
  lines += eyeAccount.frameLines(eyeAccount.Sight(subject, held, measures.over(max(first, worst - 8), min(end, worst + 9)), [shot], [], None, None, []))
  return told(subject, frame, lines, [{"file": kept(subject.context, subject, f"hitch-{worst:06d}", sheet), "shows": "seven frames in a row about the step that differs most",
    "why": "a repeated frame looks the same as the one before; a missing one goes twice as far", "frames": frames},
    eyePictures.timeSlice(subject.context, subject, measures, shot, f"slice-{worst:06d}")], "every frame a second either side measured; a hitch in a motion that is itself uneven is not told apart", ["flow"])


def seamMoment(subject, frame, region):
  """Whether a region gives itself away: how its rim and inside go against what is round it, and the frames on which they
  go most apart, close up."""
  rate = float(subject.frameRate)
  first, end = around(subject, frame, int(rate))
  size = subject.scaled(960)
  box = [int(side * size[axis % 2] / 100) for axis, side in enumerate(region)]
  wide, high = box[2] - box[0], box[3] - box[1]
  outer = [max(0, box[0] - wide // 2), max(0, box[1] - high // 2), min(size[0], box[2] + wide // 2), min(size[1], box[3] + high // 2)]
  inside = numpy.zeros((size[1], size[0]), bool)
  inside[box[1]:box[3], box[0]:box[2]] = True
  round_ = numpy.zeros_like(inside)
  round_[outer[1]:outer[3], outer[0]:outer[2]] = True
  round_ &= ~inside
  rows, before = [], None
  for one, pixels in subject.pixels(first, end, size):
    level = pixels.astype(numpy.float32).mean(2)
    grain = level - cv2.GaussianBlur(level, (0, 0), 1.5)
    rim = [level[box[1]:box[3], max(0, box[0] - 3):box[0]], level[box[1]:box[3], box[0]:box[0] + 3]]
    step = max((abs(float(one_.mean() - other.mean())) for one_, other in (rim, [level[box[1]:box[3], box[2] - 3:box[2]], level[box[1]:box[3], box[2]:box[2] + 3]],
      [level[max(0, box[1] - 3):box[1], box[0]:box[2]], level[box[1]:box[1] + 3, box[0]:box[2]]]) if one_.size and other.size), default=0.0)
    change = (0.0, 0.0) if before is None else (float(numpy.abs(level - before)[inside].mean()), float(numpy.abs(level - before)[round_].mean()))
    rows.append((one, step, float(level[inside].mean() - level[round_].mean()), float(grain[inside].std()), float(grain[round_].std()), *change))
    before = level
  table = numpy.array(rows)
  apart = numpy.abs(table[1:, 5] - table[1:, 6]) if len(table) > 1 else numpy.zeros(1)
  still = float(numpy.median(table[1:, 5])) if len(table) > 1 else 0.0
  moves = float(numpy.median(table[1:, 6])) if len(table) > 1 else 0.0
  worst = int(table[1:][int(apart.argmax())][0]) if len(table) > 1 else frame
  steepest = int(table[int(table[:, 1].argmax())][0])
  grainInside, grainRound = float(numpy.median(table[:, 3])), float(numpy.median(table[:, 4]))
  parts = [f"over a second either side its edge is a step of {numpy.median(table[:, 1]):.1f} levels as a rule and {table[:, 1].max():.1f} at most (frame {steepest})",
    f"inside it changes by {still:.1f} levels a frame, round it by {moves:.1f}", f"its fine detail is {grainInside:.1f} levels strong, round it {grainRound:.1f}"]
  verdicts = []
  if moves > 0.8 and still < 0.4 * moves:
    verdicts.append("it stands still while what is round it moves: that is what gives a held patch away")
  if grainRound > 0.6 and (grainInside < 0.6 * grainRound or grainInside > 1.7 * grainRound):
    verdicts.append(f"it is {'smoother' if grainInside < grainRound else 'rougher'} than what is round it")
  if float(apart.max()) > 4 and float(apart.max()) > 4 * float(numpy.median(apart)) + 1:
    verdicts.append(f"at frame {worst} it changes otherwise than what is round it, all at once")
  if not verdicts:
    verdicts.append("nothing in edge, grain or change sets it apart from what is round it by these measures; whether it is seen is still for an eye")
  shown = sorted({frame, worst, steepest})
  places = [{"box": tuple(100 * side / size[axis % 2] for axis, side in enumerate(outer)), "frames": [one for one in range(where - 1, where + 2) if 0 <= one < subject.count],
    "notes": ["before", why, "after"][-min(3, sum(0 <= one < subject.count for one in range(where - 1, where + 2))):]} for where, why in
    ((one, "asked for" if one == frame else "changes most apart" if one == worst else "steepest edge") for one in shown)]
  picture = eyePictures.closeUps(subject.context, subject, places, f"seam-{frame:06d}", "the region with what is round it, close up")
  return told(subject, frame, [Line("; ".join(parts), 7.0), *(Line(verdict, 8.0) for verdict in verdicts)], [{**picture, "why": "the frames on which the region and what is round it go most apart"}],
    f"{len(table)} frames measured in the region and half its size round it", ["flow"])


def jumpMoment(subject, frame, region):
  """Where the thing in a region lies on every frame, by its own pattern, and its greatest steps."""
  rate = float(subject.frameRate)
  first, end = around(subject, frame, int(1.5 * rate))
  size = subject.scaled(1280)
  box = [int(side * size[axis % 2] / 100) for axis, side in enumerate(region)]
  middle = subject.pictures([frame], size)[frame]
  pattern = cv2.cvtColor(middle, cv2.COLOR_RGB2GRAY)[box[1]:box[3], box[0]:box[2]]
  if float(pattern.std()) < 4:
    raise ProjectError("the region holds nothing to follow on that frame: it is as good as one level")
  spare = max(24, size[0] // 12)
  path = []
  for one, pixels in subject.pixels(first, end, size):
    left, top = max(0, box[0] - spare), max(0, box[1] - spare)
    window = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)[top:box[3] + spare, left:box[2] + spare]
    found = cv2.matchTemplate(window, pattern, cv2.TM_CCOEFF_NORMED)
    _, sure, _, (x, y) = cv2.minMaxLoc(found)
    fine = lambda line, at: 0.0 if not 0 < at < len(line) - 1 or (bend := float(line[at - 1] - 2 * line[at] + line[at + 1])) == 0 else 0.5 * float(line[at - 1] - line[at + 1]) / bend
    path.append((one, (left + x + fine(found[y], x) - box[0]) * 100 / size[0], (top + y + fine(found[:, x], y) - box[1]) * 100 / size[0], sure))
  table = numpy.array(path)
  there = table[:, 3] > 0.6
  run = numpy.flatnonzero(there)
  steps = [(int(table[b][0]), float(numpy.hypot(*(table[b][1:3] - table[a][1:3])))) for a, b in zip(run, run[1:]) if b == a + 1]
  usual = float(numpy.median([step for _, step in steps])) if steps else 0.0
  leaps = [(one, step) for one, step in steps if step > max(0.12, 4 * usual)]
  lines = [Line(f"what is in the region is found again on {there.sum()} of {len(table)} frames ({int(table[run[0]][0])} to {int(table[run[-1]][0])}); it usually goes {usual:.3f}% of the width a frame", 8.0)]
  lines += [Line(f"at frame {one} it jumps by {step:.2f}% of the width", 7.5) for one, step in leaps[:8]]
  if not leaps:
    lines.append(Line("it makes no jump: no step is more than four times its usual one and an eighth of a percent of the width", 7.0))
  net = table[run[-1]][1:3] - table[run[0]][1:3]
  lines.append(Line(f"in all it goes {numpy.hypot(*net):.2f}% of the width" + (f" {directionOf(*net)}" if numpy.hypot(*net) > 0.1 else ""), 5.0))
  shown = [one for one, _ in sorted(leaps, key=lambda one: -one[1])[:3]] or [frame]
  outer = tuple(numpy.clip([region[0] - 4, region[1] - 6, region[2] + 4, region[3] + 6], 0, 100))
  places = [{"box": outer, "frames": [near for near in range(one - 2, one + 2) if 0 <= near < subject.count], "notes": [("the jump" if near == one and leaps else "asked for" if near == one else "before" if near < one else "after")
    for near in range(one - 2, one + 2) if 0 <= near < subject.count]} for one in sorted(shown)]
  picture = eyePictures.closeUps(subject.context, subject, places, f"jump-{frame:06d}", "the region about its greatest steps")
  return told(subject, frame, lines, [{**picture, "why": "the frames just before and on each jump" if leaps else "no jump to show: the frame asked for"}],
    f"{len(table)} frames searched up to {100 * spare / size[0]:.0f}% of the width round the region; a thing that turns, grows or changes its look is lost, not followed", ["flow"])


def cutMoment(subject, frame, _):
  """The cut nearest to a moment: three frames either side with where the eye is likely to be, and its line of words."""
  rate = float(subject.frameRate)
  first, end = around(subject, frame, int(2 * rate))
  seen = eyeAccount.sight(subject, first, end, whatIsMissing(subject.tools) is None, withSlides=False)
  if not seen.cuts:
    raise ProjectError(f"no change of picture was found within two seconds of frame {frame}")
  cut = min(seen.cuts, key=lambda one: abs(one["frame"] - frame))
  pen = Pen(subject.tools)
  number = next(place for place, shot in enumerate(seen.shots) if shot.first == cut["frame"])
  before, after = seen.shots[number - 1], seen.shots[number]
  span = int(rate / 4)
  frames = [*(one for one in (before.clearEnd - 1 - 2 * span, before.clearEnd - 1 - span, before.clearEnd - 1) if one >= before.first),
    *(one for one in (after.clearFirst, after.clearFirst + span, after.clearFirst + 2 * span) if one < after.end)]
  size = eyePictures.tileSize(subject, 400)
  pictures, tiles = subject.pictures(frames, size), []
  for one in frames:
    tile = turned(pictures[one])
    x, y = cut["eyeFrom"] if one < cut["frame"] else cut["eyeTo"]
    centre = (int(x * size[0] / 100), int(y * size[1] / 100))
    cv2.circle(tile, centre, 14, series[3], 2, cv2.LINE_AA)
    way = cut["ways"][0 if one < cut["frame"] else 1]
    if numpy.hypot(*way) * rate > eyeCuts.leastWay:
      goal = (int(centre[0] + way[0] * rate / 2 * size[0] / 100), int(centre[1] + way[1] * rate / 2 * size[0] / 100))
      cv2.arrowedLine(tile, centre, goal, series[1], 3, cv2.LINE_AA, tipLength=0.25)
    tiles.append(captioned(pen, tile, [eyePictures.stamp(subject, one), "before" if one < cut["frame"] else "after"], [ink, quiet]))
  sheet = headed(pen, tiled(tiles, 3), f"the {cut['how']} at frame {cut['frame']}", ["yellow ring: where the eye is likely to be at the cut; orange arrow: the way things go there in half a second"])
  lines = [Line(f"the {cut['how']} at frame {cut['frame']} ({clock(subject.timeOf(cut['frame']))}): {eyeCuts.cutWords(cut)}", 8.0),
    Line("before it: " + eyeAccount.shotLines(seen, before, seen.told[number - 1])[0].text, 5.0), Line("after it: " + eyeAccount.shotLines(seen, after, seen.told[number])[0].text, 5.0)]
  if cut["same"]:
    lines.append(Line(f"both sides show the same things: {cut['same'][0]} corners found in both, the size times {cut['same'][1]:.2f}, moved by {cut['same'][2]:.0f}% of the width", 6.0))
  lines.append(Line("the two people keep their sides" if cut["swapped"] and not cut["swapped"][0] else "whether the camera crosses the line between people cannot be told here" if not cut["swapped"]
    else "the two people seem to have changed sides", 4.5))
  if subject.hasSound:
    heard = earMeasures.heardBy(subject, Kept(subject.tools))
    onsets = earMeasures.onsetsIn(heard.onset.sum(1), 0.3, 0.08) / earMeasures.stepsASecond
    at = float(subject.timeOf(cut["frame"]))
    if len(onsets):
      away = at - float(onsets[numpy.abs(onsets - at).argmin()])
      lines.append(Line(f"the nearest strong onset of the sound lies {abs(away) * 1000:.0f} ms {'before' if away > 0 else 'after'} it", 5.5))
  return told(subject, cut["frame"], lines, [{"file": kept(subject.context, subject, f"cut-{cut['frame']:06d}", sheet), "shows": "three frames either side of the cut, a quarter of a second apart",
    "frames": frames, "why": "movement joins or breaks over a cut, which one frame on each side cannot show"}], "movement over eight frames either side; where the eye goes is a rule of thumb",
    ["flow", "corners", *(["found"] if seen.things is not None else [])], eyeAccount.cutFindings(cut))
