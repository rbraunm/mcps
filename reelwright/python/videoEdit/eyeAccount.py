"""What happens to the eye over a stretch, told from coarse to fine: the answer of the tool watch, and what of the
picture is worth pointing at as Findings, which the review and the comparison use as well."""
import dataclasses

import numpy

from videoEdit import eyeCuts, eyeFindings, eyeMeasures, eyePictures, eyeRemakes, eyeSlides, eyeThings
from videoEdit.drawing import series, warning
from videoEdit.evidence import Finding, Line, act, answered, certain, clock, expected, fact, likely, seconds, taste, toLookAt
from videoEdit.eyeFindings import directionOf, placeOf
from videoEdit.modelRunner import modelOf, requireModels, whatIsMissing
from videoEdit.perceivedMedia import Kept
from videoEdit.projectFiles import ProjectError

details = ("whole", "close", "moment")
longestMoment = 3
# An answer tells this many shots one by one; the cursor goes on from there.
shotsAtOnce = 12
mostNames, longestName = 12, 60
ways = {
  "flow": "OpenCV DIS optical flow between every two frames, 480 pixels wide; tried on drawn pictures moved by known amounts",
  "slides": f"parts that go as one piece, found every {eyeSlides.slideStep:.2f} s and held against their first look; told of two drawn puppets, and of no walking figure on nine drawn clips",
  "corners": "corners matched across the cut (OpenCV SIFT)",
  "light": "mean light of 576 places on every frame, flashes counted as the web's guideline counts them",
  "remakes": f"{modelOf('liken')} every {eyeRemakes.remakeStep} s, carried along the movement; tried on generated drawn clips",
  "read": f"{modelOf('read')} every {eyeThings.textStride} s; tried on titles over drawn pictures",
  "found": f"{modelOf('detect')} near the start, middle and end of each shot; its people and faces were looked at on drawn footage, not counted against a truth",
  "faces": f"{modelOf('liken')} on the people {modelOf('detect')} found; not calibrated"}


@dataclasses.dataclass
class Sight:
  """What was measured of a stretch, once a call: its measures, its shots, what each shot does, the things and the text
  models found (None where the models are not there), and its cuts."""
  subject: object
  kept: object
  measures: object
  shots: list
  told: list
  things: dict | None
  texts: list | None
  cuts: list

  @property
  def rate(self):
    return float(self.subject.frameRate)

  @property
  def sudden(self):
    return sorted((change for told in self.told for change in told["sudden"]), key=lambda change: -change["strength"])

  def length(self, first, end):
    return float(self.subject.endOf(end - 1) - self.subject.timeOf(first))


def framesToLookAt(shot, rate):
  """The frames of a shot a model is asked about: near its start and its end, and between them one every two
  seconds, at least one."""
  first, last = shot.clearFirst + min(2, (shot.clearEnd - shot.clearFirst) // 4), max(shot.clearFirst, shot.clearEnd - 3)
  between = max(1, int(round((last - first) / (2 * rate))))
  return sorted({first, last, *(first + (last - first) * place // (2 * between) for place in range(1, 2 * between, 2))})


def sight(subject, first, end, withModels, names=(), withSlides=True):
  """The Sight of a subject's frames first to end - 1."""
  kept = Kept(subject.tools)
  measures = eyeMeasures.measured(subject, kept, first, end)
  shots, rate = eyeFindings.shotsOf(measures), float(subject.frameRate)
  texts = eyeThings.textRuns(subject, kept, first, end) if withModels else None
  # Half a second round the time a line stands it fades in and out.
  told, laid = [], [(frame, frame + 1, (0, 0, 100, 100)) for frame in subject.seams()] + [(run.first - 12, run.end + 12, run.box) for run in texts or ()]
  for place, shot in enumerate(shots):
    shot.name = subject.numberOf(place, shot.first, shot.end)
  for shot in shots:
    cadence = eyeFindings.cadenceOf(measures, shot, laid)
    hitches = eyeFindings.hitchesOf(measures, shot, cadence)
    told.append({"hitches": hitches, "camera": eyeFindings.cameraOf(measures, shot, rate, sum(hitches.values(), [])),
      "cadence": cadence, "movers": eyeFindings.moversOf(measures, shot, rate),
      "sudden": eyeFindings.suddenChanges(measures, shot), "light": eyeFindings.lightOf(measures, shot, rate),
      "wobble": eyeFindings.wobbleOf(measures, shot), "remakes": [],
      "slides": eyeSlides.slidesOf(subject, kept, shot) if withSlides else []})
  things = None
  if withModels:
    looked = {frame for shot in shots for frame in framesToLookAt(shot, rate)}
    looked |= {frame for before, after in zip(shots, shots[1:]) for frame in eyeCuts.cutFrames(before, after)}
    things = eyeThings.thingsOn(subject, kept, sorted(looked), (*eyeThings.usualThings, *names))
    for one in told:
      one["sudden"] = [change for change in one["sudden"] if not isTextComingOrGoing(change, texts)]
    for shot, one in zip(shots, told):
      one["remakes"] = [remake for remake in eyeRemakes.remakesOf(subject, kept, shot) if not isTextComingOrGoing(remake, texts) and not isLightOverAll(remake, measures)]
  return Sight(subject, kept, measures, shots, told, things, texts, eyeCuts.cutsOf(subject, measures, shots, things, texts))


def isTextComingOrGoing(change, texts):
  """Whether a sudden change is a line of text that comes or goes, which its run already tells."""
  return any(eyeThings.overlap(change["box"], run.box) > 0.05 and min(
    max(change.get("before", change["frame"]) - run.first, run.first - change["frame"]), max(change.get("before", change["frame"]) - run.end, run.end - change["frame"])) <= 6
    for run in texts)


def isLightOverAll(remake, measures):
  """Whether a remake is the whole picture going to white, to black or to another light."""
  left, top, right, bottom = remake["box"]
  level = measures["lightness"]
  change = abs(float(level[remake["until"] - measures.first] - level[remake["before"] - measures.first]))
  return right - left > 60 and bottom - top > 60 and change > 8


def moveWords(move):
  """One move of the camera, in words; the content goes the other way than the camera."""
  size = f"{move['size']:.0f}" if move["size"] >= 9.5 else f"{move['size']:.1f}"
  if move["kind"] == "pan":
    return f"{'pans' if move['size'] >= 5 else 'drifts'} {directionOf(-move['total'][0], -move['total'][1])} {size}% of the width"
  if move["kind"] == "zoom":
    return f"{'pushes in' if move['total'] > 0 else 'pulls out'} {size}%"
  return f"rolls {'counter-clockwise' if move['total'] > 0 else 'clockwise'} {size} degrees"


def cameraWords(camera, rate):
  if camera["known"] is None:
    return "the camera cannot be told (too little to hold on to, or too short)"
  moves = []
  for kind in ("pan", "zoom", "roll"):
    ones = [move for move in camera["moves"] if move["kind"] == kind]
    if len(ones) > 3:
      sizes = [move["size"] for move in ones]
      moves.append(f"{ {'pan': 'goes to and fro', 'zoom': 'goes in and out', 'roll': 'rocks'}[kind]} {len(ones)} times by {min(sizes):.1f} to {max(sizes):.1f}"
        f"{' degrees' if kind == 'roll' else '%'} (frames {ones[0]['first']} to {ones[-1]['last']})")
    else:
      moves += [f"{moveWords(move)} ({move['goes']}, {move['speed']:.1f}{' degrees' if kind == 'roll' else '%'}/s, frames {move['first']} to {move['last']})" for move in ones]
  # Over a ground with nothing to hold on to, a figure that fills the middle is all there is to follow.
  what = "the camera " if camera["reach"] >= leastReach or not moves else "what fills the picture (or the camera: the picture's rim holds nothing to tell them apart by) "
  told = what + (" and ".join(moves) if moves else "stands still")
  if camera["shake"]:
    shake = camera["shake"]
    told += f"; it shakes by {shake['size']:.2f}% of the width" + (f" and {shake['turn']:.2f} degrees" if shake["turn"] > 0.05 else "") + f", some {shake['rate']:.0f} times a second"
  if 0 < len(camera["reversals"]) <= 3:
    told += f"; it turns round at frame {', '.join(map(str, camera['reversals']))}"
  if camera["known"] < 0.6:
    told += f" (doubtful: only {100 * camera['known']:.0f}% of what could be followed agrees)"
  return told


def cadenceWords(cadence, rate):
  """On which frames there is a new drawing, in words."""
  kind = cadence["kind"]
  if kind == "still":
    whole = cadence["whole"]
    return "nothing in it moves by itself" if whole != "tooShort" and whole["kind"] != "still" else "a still picture"
  if kind == "steps":
    name = {2: "on twos", 3: "on threes", 4: "on fours"}.get(cadence["every"], f"on every {cadence['every']}th frame")
    if holds := cadence.get("holds"):
      return f"drawn {name}, some drawings held for {', '.join(map(str, holds[:5]))} frames"
    return f"drawn {name} ({rate / cadence['every']:.0f} new pictures a second" + (")" if cadence["share"] > 0.95 else f", {100 * cadence['share']:.0f}% of the time)")
  if kind == "changes":
    name = lambda every: "on every frame" if every == 1 else {2: "on twos", 3: "on threes", 4: "on fours"}.get(every, f"on every {every}th frame")
    return "drawn " + ", then ".join(f"{name(one['every'])} from frame {one['first']}" for one in cadence["stretches"][:4])
  if cadence.get("layers"):
    return f"drawn in layers, one on {('', '', 'twos', 'threes', 'fours')[cadence['layers'][0]]} and one on {('', '', 'twos', 'threes', 'fours')[cadence['layers'][1]]}"
  if kind in ("uneven", "varied"):
    gaps = sorted(((length, count) for length, count in enumerate(cadence["gaps"]) if count), key=lambda one: -one[1])
    said = ", ".join(f"{count} times after {length}" for length, count in gaps[:4]) + " frames"
    return f"new pictures come unevenly, one every {cadence['period']:.2f} frames: {said}" if kind == "uneven" else f"each drawing stands as long as it does: a new one {said}"
  return "a new picture on every frame" if kind == "everyFrame" else "too short to tell its cadence"


def nameOf(mover, things):
  """What a mover is called: the thing a detector found where it is, or something."""
  fits = [(eyeThings.overlap(mover["over"], thing.box) + 0.5 * eyeThings.overlap(mover["startsAt"], thing.box), thing.name)
    for frame, found in things.items() if mover["first"] <= frame <= mover["last"] for thing in found if thing.name not in ("mouth", "hand")]
  share, name = max(fits, default=(0, None))
  return f"the {name.removeprefix('human ')}" if share > 0.3 else "something"


def slideWords(one):
  """How far a part went, in words."""
  way = float(numpy.hypot(one["right"], one["down"]))
  parts = [f"it goes {directionOf(one['right'], one['down'])} {way:.1f}% of the width"] if way >= 0.5 else []
  if abs(one["scale"]) >= 1:
    parts.append(f"{'grows' if one['scale'] > 0 else 'shrinks'} by {abs(one['scale']):.0f}%")
  if abs(one["turn"]) >= 0.7:
    parts.append(f"turns by {abs(one['turn']):.1f} degrees")
  return " and ".join(parts)


def moverWords(mover, things):
  size = f"{mover['area']:.0f}% of the picture" if mover["area"] >= 1 else "small"
  goesSomewhere = mover["net"] > 0.45 * mover["path"] and mover["net"] >= 1
  way = f"goes {directionOf(mover['toX'], mover['toY'])} {mover['net']:.0f}% of the width" if goesSomewhere \
    else f"moves about its place ({mover['path']:.0f}% of the width in all)"
  return (f"{nameOf(mover, things)} at {placeOf(mover['startsAt'])} ({size}) {way}, {mover['goes']}, fastest {mover['topSpeed']:.0f}%/s at frame "
    f"{mover['topFrame']} (frames {mover['first']} to {mover['last']})")


def lightWords(light):
  start, end = light["lightness"]
  parts = []
  if abs(end - start) >= 6:
    parts.append(f"it gets {'brighter' if end > start else 'darker'}, {start:.0f} to {end:.0f} of 100")
  redder, bluer = light["green"][1] - light["green"][0], light["yellow"][1] - light["yellow"][0]
  if numpy.hypot(redder, bluer) >= 5:
    ways = [name for name, size in (("redder" if redder > 0 else "greener", redder), ("yellower" if bluer > 0 else "bluer", bluer)) if abs(size) >= 3]
    parts.append(f"the colour drifts {' and '.join(ways)} by {numpy.hypot(redder, bluer):.0f}")
  if light["pulse"]:
    parts.append(f"the light pulses {light['pulse']['rate']:.1f} times a second by {light['pulse']['size']:.1f} of 100")
  if light["jumps"]:
    parts.append(f"the light jumps at frame {', '.join(map(str, light['jumps'][:5]))}")
  return "; ".join(parts)


def shotLines(seen, shot, told):
  """The lines that tell one shot."""
  subject, rate = seen.subject, seen.rate
  entrance = "" if shot.enters in ("start", "cut") else f", comes in by a {shot.enters}"
  exit_ = f", goes out by a {shot.leaves}" if shot.leaves else ""
  lines = [Line(f"shot {shot.name}, {clock(subject.timeOf(shot.first))} to {clock(subject.endOf(shot.end - 1))} ({seen.length(shot.first, shot.end):.2f} s, frames "
    f"{shot.first} up to {shot.end}){entrance}{exit_}: {cameraWords(told['camera'], rate)}; {cadenceWords(told['cadence'], rate)}", 5.0)]
  things = {frame: found for frame, found in (seen.things or {}).items() if shot.first <= frame < shot.end}
  if things:
    middle = min(things, key=lambda frame: abs(frame - (shot.first + shot.end) // 2))
    counts = [sum(one.name == "person" for one in found) for found in things.values()]
    lines.append(Line(f"  holds {eyeThings.described(things[middle]) or 'nobody that was found'}" + (
      f"; people counted from {min(counts)} to {max(counts)} over it" if min(counts) != max(counts) else ""), 4.0))
  moving = [mover for mover in told["movers"] if not mover["laidOver"]]
  lines += [Line("  " + moverWords(mover, things), 3.5 - 0.7 * place) for place, mover in enumerate(moving[:4])]
  for run in seen.texts or ():
    if run.first < shot.end and run.end > shot.first and (run.first >= shot.first or shot is seen.shots[0]):
      lines.append(Line(f"  text at {placeOf(run.box)} reads \"{run.text}\", stands {seen.length(run.first, run.end):.1f} s (reading takes about "
        f"{eyeThings.readingTime(run.text):.1f}), contrast {run.contrast:.0f}:1", 3.2))
  if light := lightWords(told["light"]):
    lines.append(Line(f"  {light}", 2.5))
  if told["sudden"]:
    strongest = told["sudden"][0]
    lines.append(Line(f"  {len(told['sudden'])} sudden change{'s' if len(told['sudden']) > 1 else ''} no movement explains, the strongest at frame "
      f"{strongest['frame']}, {placeOf(strongest['box'])}", 2.8))
  for remake in told["remakes"][:3]:
    lines.append(Line(f"  something at {placeOf(remake['box'])} becomes something else between frames {remake['before']} and {remake['until']} "
      f"(strength {remake['strength']:.1f})", 3.0 + min(1.0, remake["strength"] / 10)))
  return lines


leastReach = 0.3
hitchTexts = {"late": "the frame before is shown again and the motion then leaps to catch up",
  "doubled": "the frame before is shown again in the middle of a motion",
  "missing": "the motion leaps twice as far as round it: a frame seems to be missing"}


def shotFindings(seen, shot, told):
  rate, whole = seen.rate, {"first": shot.first, "end": shot.end}
  point = lambda **more: Finding(**{"method": "flow", "sureness": "measured", **more})
  camera, cadence, light = told["camera"], told["cadence"], told["light"]
  for name, frames in told["hitches"].items():
    if frames:
      yield point(found=f"{name}Frame", text=f"{hitchTexts[name]} (frame {', '.join(map(str, frames[:8]))})", weight=60 + len(frames), first=frames[0],
        end=frames[-1] + 1, isA=act, kind=likely, sureness="likely, in a motion that is even round it", shownBy=tuple(frames[:4]))
  if cadence["kind"] == "uneven":
    yield point(found="unevenDrawings", text=f"in shot {shot.name} {cadenceWords(cadence, rate)}: even pictures played at another speed than their own, which stutter",
      weight=55 + 20 * (1 - cadence["share"]), isA=act, kind=likely, sureness="the cadence is measured; whether it disturbs is for a viewer",
      shownBy=tuple(cadence["drawings"][:4]), **whole)
  elif cadence["kind"] in ("steps", "changes", "varied"):
    yield point(found="heldDrawings", text=f"in shot {shot.name} {cadenceWords(cadence, rate).replace('drawn', 'it is drawn', 1)}: held drawings, not a stutter", weight=4, isA=expected, **whole)
  passing = {change["frame"]: (change, stands) for change in told["sudden"] if (stands := eyeFindings.betweenDrawings(seen.measures, shot, cadence, change))}
  for change, stands in passing.values():
    yield point(found="passingDrawing", text=f"at {placeOf(change['box'])} a drawing of its own stands for {stands} frames between two others: a stretch, "
      "a smear or a wind-up, as drawn animation has them", weight=15, first=change["frame"], end=change["frame"] + stands, region=change["box"], isA=fact,
      sureness="by how short it stands; a flash of a frame or two looks the same", shownBy=(change["frame"],))
  for one in told["slides"]:
    yield point(found="oneDrawingMoved", text=f"the part at {placeOf(one['box'])} is one drawing that is moved, not drawn anew: {slideWords(one)}, in {one['positions']} places over "
      f"{(one['last'] - one['first']) / rate:.1f} s. On a figure that is the look of cut-out animation", weight=24 + min(30.0, 3 * eyeSlides.wayOf(one)), first=one["first"], end=one["last"] + 1,
      region=one["box"], isA=act, kind=toLookAt, method="slides", sureness=f"measured: its lines lie on its first look by {one['same']:.2f} to the end; a cloud, a cart or a held pose "
      "that is meant to glide looks the same", shownBy=(one["first"], one["last"]))
  for change in told["sudden"]:
    if change["strength"] >= 2.5 and change["frame"] not in passing:
      yield point(found="suddenChange", text=f"something at {placeOf(change['box'])} is there, gone or another from one frame to the next, by no movement",
        weight=20 + min(40, change["strength"]), first=change["frame"], end=change["frame"] + 1, region=change["box"], isA=act, kind=toLookAt,
        sureness=f"a candidate of strength {change['strength']:.0f}: a flash, or a thing meant to pop up, looks the same",
        shownBy=tuple(frame for frame in (change["frame"] - 1, change["frame"], change["frame"] + 1) if frame < seen.subject.count))
  for remake in told["remakes"]:
    if any(remake["before"] < change["frame"] <= remake["until"] and eyeThings.overlap(change["box"], remake["box"]) > 0.05 for change, _ in passing.values()):
      continue
    yield point(found="becomesAnother", text=f"something at {placeOf(remake['box'])} becomes something else between frames {remake['before']} and {remake['until']}, "
      "without a cut", weight=22 + min(45, 3 * remake["strength"]), first=remake["before"], end=remake["until"] + 1, region=remake["box"], isA=act, kind=toLookAt,
      method="remakes", sureness=f"a candidate of strength {remake['strength']:.1f}: a change that is meant, or a thing uncovered, looks the same",
      shownBy=(remake["before"], remake["frame"], remake["until"]))
  if camera["shake"]:
    yield point(found="shake", text=f"in shot {shot.name} the camera shakes by {camera['shake']['size']:.2f}% of the width", weight=20 + 30 * min(1, camera["shake"]["size"]), **whole)
  for move in camera["moves"]:
    if move["uneven"] > 0.25 and move["size"] > 2 and move["last"] - move["first"] > 10 and not camera["shake"] and camera["reach"] >= leastReach:
      yield point(found="unevenMove", text=f"the camera's {move['kind']} in shot {shot.name} goes unevenly: its steps stray by {100 * move['uneven']:.0f}% of their mean",
        weight=30 + 20 * min(1, move["uneven"]), first=move["first"], end=move["last"] + 1, isA=act, kind=likely)
  if light["pulse"] and light["pulse"]["size"] >= leastPulse:
    yield point(found="pulse", text=f"the light of shot {shot.name} goes up and down {light['pulse']['rate']:.1f} times a second by {light['pulse']['size']:.1f} of 100",
      weight=25 + min(30, 4 * light["pulse"]["size"]), isA=act, kind=likely, **whole)
  wobble = told["wobble"]
  if wobble and wobble["size"] > leastSwim:
    yield point(found="swimming", text=f"what stands still in shot {shot.name} swims by {wobble['size']:.2f}% of the width from frame to frame",
      weight=30 + 100 * min(0.3, wobble["size"]), region=wobble["worst"], isA=act, kind=likely, **whole)


# What stands still lay within 0.04 percent of the width of its place on clean clips with grain.
leastSwim = 0.08
# Of 100: a glow that is drawn flickers by half a step and is meant to.
leastPulse = 1.0


def textFindings(seen, run):
  stands, need = seen.length(run.first, run.end), eyeThings.readingTime(run.text)
  point = lambda **more: Finding(first=run.first, end=run.end, region=run.box, isA=act, kind=likely, method="read",
    sureness=f"read with {run.sureness:.2f}", shownBy=((run.first + run.end) // 2,), **more)
  if stands < 0.85 * need and run.first > seen.measures.first and run.end < seen.measures.end:
    yield point(found="shortText", text=f"\"{run.text}\" stands {stands:.1f} s and takes about {need:.1f} s to read", weight=40 + 20 * (1 - stands / need))
  if run.contrast < eyeThings.leastContrast:
    yield point(found="faintText", text=f"\"{run.text}\" has a contrast of only {run.contrast:.1f}:1 with what is round its letters on its worst frame "
      f"({eyeThings.leastContrast} is the usual least)", weight=45)


def cutFindings(cut):
  common = {"first": cut["frame"], "end": cut["frame"] + 1, "shownBy": cut["looked"], "isA": act}
  if cut["jumpCut"]:
    yield Finding(found="jumpCut", text=f"at frame {cut['frame']} both sides show one thing from nearly one place (size times {cut['same'][1]:.2f}, moved "
      f"{cut['same'][2]:.0f}% of the width)", weight=35, kind=taste, method="corners", sureness="measured", **common)
  if cut["swapped"] and cut["swapped"][0]:
    yield Finding(found="changedSides", text=f"at frame {cut['frame']} the two people seem to have changed sides: the camera may have crossed the line between them",
      weight=38, kind=toLookAt, method="faces", sureness="a candidate", **common)


def eyeFindingsOf(seen):
  """What of a stretch is worth pointing at, as Findings."""
  found = [finding for shot, told in zip(seen.shots, seen.told) for finding in shotFindings(seen, shot, told)]
  for first, last, flashes in eyeFindings.flashesOf(seen.measures, seen.shots, seen.rate):
    found.append(Finding(found="harmfulFlashing", text=f"the picture flashes {flashes:.0f} times within a second: more than 3 can harm people with photosensitive epilepsy",
      weight=95, first=first, end=last + 1, isA=act, kind=certain, method="light", sureness="measured"))
  found += [finding for run in seen.texts or () for finding in textFindings(seen, run)]
  return found + [finding for cut in seen.cuts for finding in cutFindings(cut)]


def paceWords(seen):
  lengths = [seen.length(shot.first, shot.end) for shot in seen.shots]
  if len(lengths) < 3:
    return f"{len(lengths)} shot{'s' if len(lengths) > 1 else ''}"
  thirds = [float(numpy.mean(part)) for part in numpy.array_split(lengths, 3)]
  trend = "quickens" if thirds[2] < 0.7 * thirds[0] else "slows" if thirds[2] > 1.4 * thirds[0] else "keeps about even"
  return (f"{len(lengths)} shots of {min(lengths):.1f} to {max(lengths):.1f} s, {numpy.median(lengths):.1f} s the middle one; the cutting {trend} "
    f"({thirds[0]:.1f}, {thirds[1]:.1f} and {thirds[2]:.1f} s a shot in its three thirds)")


def limitsOf(seen):
  size = seen.subject.scaled(eyeMeasures.eyeSide)
  models = f"no model asked, so no people, faces or text ({whatIsMissing(seen.subject.tools)})" if seen.things is None else \
    f"people and things on {len(seen.things)} frames, text every {eyeThings.textStride} s"
  return f"movement on all {len(seen.measures)} frames at {size[0]} by {size[1]}; {models}; not judged: whether it feels right, what a face expresses, what is meant"


def requireAsked(subject, first, stop, detail, names):
  """The names of what to look for, tidied, after every reason to refuse the question."""
  if detail not in details:
    raise ProjectError(f"detail is one of {list(details)}, got {detail!r:.40}")
  if len(names) > mostNames or any(not isinstance(name, str) or not name.strip() or len(name) > longestName or "." in name for name in names):
    raise ProjectError(f"lookFor holds up to {mostNames} things, each in a few words such as \"a red car\", without a full stop")
  if detail == "moment" and subject.endOf(stop - 1) - subject.timeOf(first) > longestMoment:
    raise ProjectError(f"the detail moment tells at most {longestMoment} seconds, frame by frame; give start and end nearer to each other, or ask for close")
  if names:
    requireModels(subject.tools, "looking for things named in words")
  return tuple(name.strip().lower() for name in names)


def watch(subject, start, end, detail, names=(), cursor=None):
  """The answer of the tool watch."""
  first, stop = subject.stretch(cursor if cursor is not None else start, end)
  names = requireAsked(subject, first, stop, detail, names)
  seen = sight(subject, first, stop, whatIsMissing(subject.tools) is None, names, detail != "whole")
  span = f"{clock(subject.timeOf(first))} to {clock(subject.endOf(stop - 1))}"
  shots, following = list(zip(seen.shots, seen.told)), None
  if detail == "close" and len(shots) > shotsAtOnce:
    following = seconds(subject.timeOf(shots[shotsAtOnce][0].first))
    shots = shots[:shotsAtOnce]
  lines = [Line(f"{span}: {paceWords(seen)}", 9.0)]
  for shot, told in shots:
    whole = shotLines(seen, shot, told)
    if detail == "whole":
      lines += [dataclasses.replace(whole[0], importance=4.0 + min(1.0, shot.frames / 200)),
        *(dataclasses.replace(line, importance=line.importance * 0.6) for line in whole[1:3])]
      continue
    lines += whole
    lines += [Line(f"  the {cut['how']} at frame {cut['frame']}: {eyeCuts.cutWords(cut)}", 3.0) for cut in seen.cuts if cut["frame"] == shot.end]
  if detail == "moment":
    lines += frameLines(seen)
  return answered(subject, detail, lines, eyeFindingsOf(seen), watchPictures(seen, shots, detail, span, f"{first:06d}-{stop:06d}"), limitsOf(seen),
    {name: ways[name] for name in ("flow", *(("slides",) if any(told["slides"] for told in seen.told) else ()), *(() if seen.things is None else ("found", "read", "remakes")))}, cursor=following,
    stretch={"start": seconds(subject.timeOf(first)), "endExclusive": seconds(subject.endOf(stop - 1)), "frames": {"start": first, "endExclusive": stop}})


def marksOf(seen):
  """{frame: [(box, text, colour)]} of what is drawn on a sheet's tiles: people and things, faces, sudden changes."""
  marks = {frame: [(thing.box, thing.name.removeprefix("human "), series[1] if thing.name == "human face" else series[0]) for thing in found
    if thing.name not in ("mouth", "hand")] for frame, found in (seen.things or {}).items()}
  for change in seen.sudden[:6]:
    marks.setdefault(change["frame"], []).append((change["box"], "?", warning))
  return marks


def watchPictures(seen, shots, detail, span, tag):
  context, subject = seen.subject.context, seen.subject
  chosen = eyePictures.chosenFrames(seen.measures, seen.shots, seen.sudden, {"whole": 16, "close": 12, "moment": 8}[detail])
  pictures = [{**eyePictures.framesSheet(context, subject, chosen, f"watch-{detail}-{tag}", f"{subject.name}, {span}: the frames that matter, and random ones",
    marks=marksOf(seen)), "why": "each tile says why it was chosen; boxes: blue people and things, orange faces, yellow a sudden change"}]
  if detail != "whole" or len(seen.shots) == 1:
    shot, told = max(shots, key=lambda one: (sum(mover["weight"] for mover in one[1]["movers"]), one[0].frames))
    if shot.frames >= 4:
      named = f"{shot.first:06d}-{shot.end:06d}"
      pictures += [{**eyePictures.onionSkin(context, subject, shot, told["movers"], f"onion-{named}"), "why": "the shot in which most moves"},
        {**eyePictures.timeSlice(context, subject, seen.measures, shot, f"slice-{named}"), "why": "shows evenness, holds and jumps of that movement"},
        {**eyePictures.changeMap(context, subject, seen.measures, shot, f"change-{named}"), "why": "shows where and when it changes"}]
  strongest = [change for change in seen.sudden if change["strength"] >= 2.5][:4]
  if strongest:
    pictures.append({**eyePictures.closeUps(context, subject, [eyePictures.roundSudden(subject, change) for change in strongest], f"sudden-{tag}",
      "the strongest sudden changes, close up"), "why": "to tell a fault from a thing meant to appear"})
  slid = sorted((one for told in seen.told for one in told["slides"]), key=lambda one: -eyeSlides.wayOf(one))[:4]
  if slid:
    pictures.append({**eyePictures.closeUps(context, subject, [eyePictures.alongSlide(one) for one in slid], f"slid-{tag}",
      "one drawing moved, close up: the place stays, the drawing goes through it"), "why": "to tell a part that is only moved from one that is drawn anew"})
  remade = sorted((remake for told in seen.told for remake in told["remakes"]), key=lambda one: -one["strength"])[:5]
  if remade:
    pictures.append({**eyePictures.closeUps(context, subject, [eyePictures.acrossRemake(remake) for remake in remade], f"remade-{tag}",
      "what becomes something else, close up"), "why": "to tell a melting shape from a change that is meant"})
  return pictures


def frameLines(seen):
  """A line a frame of what the step into it does, for a moment."""
  measures, subject = seen.measures, seen.subject
  lines = [Line("into each frame: the camera's move right/down in % of the width, size in %, roll in degrees; change beyond it and unexplained, in levels; light", 6.0)]
  for place in range(1 if measures.first == 0 else 0, len(measures)):
    lines.append(Line(f"  f{measures.first + place} {seconds(subject.timeOf(measures.first + place))}: {-measures['panX'][place] * 100:+.2f}/{-measures['panY'][place] * 100:+.2f} "
      f"{measures['zoom'][place] * 100:+.2f}% {-measures['roll'][place]:+.2f}; {measures['change'][place]:.1f}, {measures['unexplained'][place]:.1f}; {measures['lightness'][place]:.0f}",
      1.0 + min(1.5, float(measures["unexplained"][place]))))
  return lines
