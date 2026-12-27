"""compareVersions: two versions of a cut, two takes, or before and after an effect, told as what changed to the eye and to
the ear.

Two things that run the same length are held against each other moment by moment; of two that do not, the shots of the
one are found in the other by their pictures, so that a shot left out, added, moved or made longer is told as that and
not as a change of everything after it."""
import cv2
import numpy

from videoEdit import earAccount, eyeAccount, eyeCuts, eyeFindings, eyePictures
from videoEdit.drawing import Pen, blank, captioned, headed, ink, kept, quiet, ramp, series, stacked, tiled, turned
from videoEdit.earMeasures import bands, stepsASecond
from videoEdit.earParts import bandLevels
from videoEdit.earPictures import Axis
from videoEdit.evidence import Line, answered, clock
from videoEdit.eyeFindings import placeOf
from videoEdit.eyeMeasures import alikeness, gridColumns, gridRows
from videoEdit.modelRunner import whatIsMissing
from videoEdit.projectFiles import ProjectError

# Two shots are the same one where their small pictures are at least this alike in their middles.
sameShot = 0.86
# What an encoder alone changes: levels a place differs by, as a mean over the picture.
leastDifference = 0.6


def compareVersions(one, other, start, end):
  """The answer of the tool compareVersions: other against one."""
  if one.hasPicture != other.hasPicture and not (one.hasSound and other.hasSound):
    raise ProjectError(f"{one.name} and {other.name} have nothing in common: the one has only pictures and the other only sound")
  asks = whatIsMissing(one.tools) is None
  lines, pictures, findings, changed, used = [], [], [], [], ["flow"] if one.hasPicture and other.hasPicture else []
  if one.hasPicture and other.hasPicture:
    seen = [eyeAccount.sight(subject, *subject.stretch(start, end), asks, withSlides=False) for subject in (one, other)]
    told, shown = eyeChanges(*seen)
    lines += told
    pictures += shown
    changed += differencesOf(*(eyeAccount.eyeFindingsOf(sight) for sight in seen))
    used += ["found", "read", "remakes"] if asks else []
  if one.hasSound and other.hasSound:
    heard = [earAccount.hearing(subject, asks) for subject in (one, other)]
    begin, stop = float(start or 0), float(end if end is not None else min(one.duration, other.duration))
    told, shown = earChanges(*heard, begin, stop)
    lines += told
    pictures += shown
    changed += differencesOf(*(earAccount.earFindingsOf(ear, begin, stop) for ear in heard))
    used += ["levels", "faults", "music", *(["parts", "words"] if asks else [])]
  elif one.hasSound != other.hasSound:
    lines.append(Line(f"to the ear: {(one if one.hasSound else other).name} has sound, {(other if one.hasSound else one).name} has none", 8.0))
  lines += [Line(text, importance) for text, importance in changed]
  return answered(other, "whole", lines, findings, pictures, "the two are held against each other by measure: that one has fewer findings than the other does not make it the better one; "
    "which one serves the piece is for a viewer", {name: eyeAccount.ways.get(name) or earAccount.ways[name] for name in used}, limit=9000, against=one.name)


def differencesOf(before, after):
  """[(text, importance)] of the findings one version has and the other has not: a finding is the same when it is of one
  kind and lies within half a second."""
  place = lambda finding: finding.first / 24 if finding.first is not None else finding.start or 0
  same = lambda a, b: a.found == b.found and abs(place(a) - place(b)) < 0.5
  worth = lambda findings: [finding for finding in findings if finding.isA == "act"]
  gone = [finding for finding in worth(before) if not any(same(finding, other) for other in after)]
  new = [finding for finding in worth(after) if not any(same(finding, other) for other in before)]
  told = [(f"new in the second: {finding.text}", 5.0 + finding.weight / 40) for finding in sorted(new, key=lambda one: -one.weight)[:6]]
  return told + [(f"gone from the first: {finding.text}", 4.5 + finding.weight / 40) for finding in sorted(gone, key=lambda one: -one.weight)[:6]]


def middleOf(sight, shot):
  return sight.measures["small"][(shot.clearFirst + shot.clearEnd) // 2 - sight.measures.first]


def pairedShots(one, other):
  """[(shot number of the one or None, of the other or None)]: which shot of the one is which of the other, by the
  longest run of like shots that keep their order, and after that those that moved. Two that are cut at nearly all
  the same moments are one cut in two shapes or two looks, and are paired as they stand."""
  starts = [[sight.length(sight.measures.first, shot.first + 1) for shot in sight.shots] for sight in (one, other)]
  together = [(a, b) for a, start in enumerate(starts[0]) for b, begins in enumerate(starts[1]) if abs(start - begins) < 0.1]
  if len(together) >= 0.8 * max(map(len, starts)) and len({a for a, _ in together}) == len({b for _, b in together}) == len(together):
    alone = [[place for place in range(len(held)) if place not in {pair[side] for pair in together}] for side, held in enumerate(starts)]
    return together, [], *alone
  likes = numpy.array([[max(alikeness(middleOf(one, a), middleOf(other, b)), 0) for b in other.shots] for a in one.shots])
  rows, columns = likes.shape
  best = numpy.zeros((rows + 1, columns + 1))
  for a in range(rows):
    for b in range(columns):
      best[a + 1, b + 1] = max(best[a, b + 1], best[a + 1, b], best[a, b] + (likes[a, b] if likes[a, b] >= sameShot else -1))
  pairs, a, b = [], rows, columns
  while a and b:
    if likes[a - 1, b - 1] >= sameShot and best[a, b] == best[a - 1, b - 1] + likes[a - 1, b - 1]:
      pairs.append((a - 1, b - 1))
      a, b = a - 1, b - 1
    elif best[a, b] == best[a - 1, b]:
      a -= 1
    else:
      b -= 1
  pairs = pairs[::-1]
  freeA, freeB = [place for place in range(rows) if place not in {pair[0] for pair in pairs}], [place for place in range(columns) if place not in {pair[1] for pair in pairs}]
  moved = []
  for a in freeA[:]:
    match = max(freeB, key=lambda b: likes[a, b], default=None)
    if match is not None and likes[a, match] >= sameShot:
      moved.append((a, match))
      freeA.remove(a)
      freeB.remove(match)
  return pairs, moved, freeA, freeB


def eyeChanges(one, other):
  """(lines, pictures) of what is another to the eye."""
  lines, pictures = [], []
  at = lambda sight, frame: float(sight.subject.timeOf(frame)) if frame < sight.subject.count else float(sight.subject.duration)
  lengths = [at(sight, sight.measures.end) - at(sight, sight.measures.first) for sight in (one, other)]
  lines.append(Line(f"to the eye: {one.subject.name} runs {lengths[0]:.2f} s in {len(one.shots)} shots, {other.subject.name} {lengths[1]:.2f} s in {len(other.shots)}", 9.0))
  pairs, moved, left, added = pairedShots(one, other)
  if len(one.shots) > 1 or len(other.shots) > 1:
    for a in left:
      lines.append(Line(f"shot {one.shots[a].name} of the first ({clock(at(one, one.shots[a].first))}, {at(one, one.shots[a].end) - at(one, one.shots[a].first):.2f} s) is not in the second", 7.5))
    for b in added:
      lines.append(Line(f"shot {other.shots[b].name} of the second ({clock(at(other, other.shots[b].first))}, {at(other, other.shots[b].end) - at(other, other.shots[b].first):.2f} s) is not in the first", 7.5))
    for a, b in moved:
      lines.append(Line(f"shot {one.shots[a].name} of the first is shot {other.shots[b].name} of the second: it has moved", 7.2))
  worst = []
  for a, b in pairs or ([(0, 0)] if len(one.shots) == len(other.shots) == 1 else []):
    told, difference = shotChanges(one, other, a, b, at)
    if told:
      lines.append(Line(f"shot {one.shots[a].name}" + (f" (shot {other.shots[b].name} of the second)" if one.shots[a].name != other.shots[b].name else "") + ": " + "; ".join(told), 5.5 + min(1.5, difference / 10)))
    worst.append((difference, a, b))
  if not lines[1:]:
    lines.append(Line("no difference to the eye was measured beyond what an encoder makes", 8.0))
  shown = sorted(sorted(worst, reverse=True)[:4], key=lambda pair: pair[1])
  if shown:
    pictures.append(besidePicture(one, other, [(a, b) for _, a, b in shown]))
  return lines, pictures


def shotChanges(one, other, a, b, at):
  """([what is another in a shot that both have], how far the two pictures differ in levels)."""
  first, second = one.shots[a], other.shots[b]
  mine, theirs = one.measures.over(first.clearFirst, first.clearEnd), other.measures.over(second.clearFirst, second.clearEnd)
  told = []
  lengths = [at(sight, shot.end) - at(sight, shot.first) for sight, shot in ((one, first), (other, second))]
  if abs(lengths[1] - lengths[0]) > 0.6 / one.rate:
    told.append(f"{abs(lengths[1] - lengths[0]):.2f} s {'longer' if lengths[1] > lengths[0] else 'shorter'}")
  starts = at(one, first.first) - at(one, one.measures.first), at(other, second.first) - at(other, other.measures.first)
  if a and abs(starts[1] - starts[0]) > 0.6 / one.rate:
    told.append(f"starts {abs(starts[1] - starts[0]):.2f} s {'later' if starts[1] > starts[0] else 'earlier'}")
  middle = lambda part, name: float(numpy.median(part[name]))
  brighter, redder, yellower = (middle(theirs, name) - middle(mine, name) for name in ("lightness", "green", "yellow"))
  if abs(brighter) >= 1.5:
    told.append(f"{'brighter' if brighter > 0 else 'darker'} by {abs(brighter):.0f} of 100")
  if numpy.hypot(redder, yellower) >= 2:
    ways = [name for name, size in (("redder" if redder > 0 else "greener", redder), ("yellower" if yellower > 0 else "bluer", yellower)) if abs(size) >= 1.2]
    told.append(f"{' and '.join(ways)} by {numpy.hypot(redder, yellower):.0f}")
  sharp = middle(theirs, "sharpness") / max(0.1, middle(mine, "sharpness"))
  if sharp > 1.18 or sharp < 0.85:
    told.append(f"{'sharper or grainier' if sharp > 1 else 'softer'} (fine detail times {sharp:.2f})")
  spread = [float(part["lightnessGrid"].std((1, 2)).mean()) for part in (mine, theirs)]
  if abs(spread[1] - spread[0]) > 1.5 and abs(spread[1] / max(0.1, spread[0]) - 1) > 0.1:
    told.append(f"{'more' if spread[1] > spread[0] else 'less'} contrast ({spread[0]:.0f} to {spread[1]:.0f})")
  for name, words in (("camera", eyeAccount.cameraWords), ("cadence", eyeAccount.cadenceWords)):
    said = [words(sight.told[place][name], sight.rate) for sight, place in ((one, a), (other, b))]
    plain = [[move["kind"] for move in sight.told[place]["camera"]["moves"] if move["size"] > 1.5] + [bool(sight.told[place]["camera"]["shake"])] if name == "camera" else
      (sight.told[place]["cadence"]["kind"], sight.told[place]["cadence"].get("every")) for sight, place in ((one, a), (other, b))]
    if plain[0] != plain[1]:
      told.append(f"was: {said[0]}; now: {said[1]}")
  if one.subject.size[0] * other.subject.size[1] != one.subject.size[1] * other.subject.size[0]:
    # Frames of two shapes hold other parts of the scene: place against place says nothing.
    return told, 0.0
  common = min(len(mine), len(theirs))
  grids = [numpy.stack([part[f"{name}Grid"][:common] for name in ("lightness", "green", "yellow")], -1) for part in (mine, theirs)]
  apart = numpy.linalg.norm(grids[1] - grids[0], axis=-1)
  whole = float(apart.mean())
  local = apart.mean(0) - float(numpy.median(apart))
  if local.max() > 4 and (local > 0.4 * local.max()).mean() < 0.35:
    told.append(f"the picture differs most at {placeOf(eyeFindings.cellBox(local > 0.4 * local.max()))}")
  elif whole > leastDifference and not told:
    told.append(f"the picture differs a little everywhere ({whole:.1f} levels)")
  return told, whole


def besidePicture(one, other, pairs):
  """The shots that differ most: the first version, the second, and where and how much they differ, a row each."""
  pen, rows = Pen(one.subject.tools), []
  sizes = [eyePictures.tileSize(sight.subject, 420 if sight.subject.size[0] >= sight.subject.size[1] else 200) for sight in (one, other)]
  for a, b in pairs:
    first, second = one.shots[a], other.shots[b]
    grids = [sight.measures.over(shot.clearFirst, shot.clearEnd)["lightnessGrid"] for sight, shot in ((one, first), (other, second))]
    common = min(len(grid) for grid in grids)
    place = int(numpy.abs(grids[0][:common] - grids[1][:common]).mean((1, 2)).argmax()) if common else 0
    frames = first.clearFirst + place, second.clearFirst + place
    pictures = one.subject.pictures([frames[0]], sizes[0])[frames[0]], other.subject.pictures([frames[1]], sizes[1])[frames[1]]
    beside = []
    if sizes[0] == sizes[1]:
      apart = numpy.abs(pictures[0].astype(numpy.float32) - pictures[1]).max(2)
      beside = [captioned(pen, ramp(apart / max(16.0, float(apart.max()))), [f"their difference, up to {apart.max():.0f} levels"], [quiet])]
    rows.append(tiled([captioned(pen, turned(pictures[0]), [f"first, shot {first.name}, {eyePictures.stamp(one.subject, frames[0])}"], [quiet]),
      captioned(pen, turned(pictures[1]), [f"second, shot {second.name}, {eyePictures.stamp(other.subject, frames[1])}"], [quiet]), *beside], 3))
  sheet = headed(pen, stacked(rows), "the shots that differ most, on the frame they differ most")
  return {"file": kept(other.subject.context, other.subject, f"against-{one.subject.name}".replace(" ", "-"), sheet), "shows": "first, second and their difference",
    "why": "the shots whose pictures lie farthest apart"}


def earChanges(one, other, begin, stop):
  """(lines, pictures) of what is another to the ear."""
  lines = [Line(f"to the ear: the first is {earAccount.loudnessWords(one)}; the second {earAccount.loudnessWords(other)}", 8.8)]
  if one.heard.loudness is None or other.heard.loudness is None:
    return lines, []
  low, high = int(begin * stepsASecond), int(stop * stepsASecond)
  gain = other.heard.loudness - one.heard.loudness
  balances = [bandLevels(ear.heard, low, high) for ear in (one, other)]
  apart = balances[1] - balances[0] - gain
  apart = apart - float(numpy.median(apart[1:6]))
  told = [f"{'more' if size > 0 else 'less'} {name} ({low_} to {high_} Hz, {size:+.0f} dB)" for (name, low_, high_), size in zip(bands, apart) if abs(size) >= 2]
  lines.append(Line("with both brought to one loudness the second has " + ("; ".join(told) if told else "the same balance of low and high within 2 dB"), 7.0))
  wide = [float(numpy.median(ear.heard.alike[low:high][ear.heard.momentary[low:high] > -50])) if (ear.heard.momentary[low:high] > -50).any() else 1.0 for ear in (one, other)]
  if abs(wide[1] - wide[0]) > 0.12:
    lines.append(Line(f"the second is {'narrower' if wide[1] > wide[0] else 'wider'} (likeness of the sides {wide[0]:.2f} to {wide[1]:.2f})", 5.0))
  if abs(other.heard.loudnessRange - one.heard.loudnessRange) >= 2:
    lines.append(Line(f"its loud and quiet parts lie {other.heard.loudnessRange:.0f} LU apart, against {one.heard.loudnessRange:.0f}", 5.0))
  if one.parts is not None and other.parts is not None:
    moved = []
    for name in ("voice", "drums", "bass", "other"):
      levels = [earAccount.levelIn(ear.part(name).level, begin, stop) for ear in (one, other)]
      if max(levels) > -45 and abs(levels[1] - levels[0] - gain) >= 1.5:
        moved.append(f"{earAccount.partWords[name]} {levels[1] - levels[0] - gain:+.0f} dB")
    if moved:
      lines.append(Line("against the rest of the mix: " + ", ".join(moved), 6.6))
    clear = [ear.audibility()[int(begin * 10):int(stop * 10)] for ear in (one, other)]
    sung = [ear.part("voice").momentary[low:high:10][:len(part)] > -42 for ear, part in zip((one, other), clear)]
    shares = [float(part[:len(there)][there].mean()) if there.any() else None for part, there in zip(clear, sung)]
    if None not in shares and abs(shares[1] - shares[0]) > 0.05:
      lines.append(Line(f"the voice stands clear of the rest by {100 * shares[1]:.0f}%, against {100 * shares[0]:.0f}%: {'easier' if shares[1] > shares[0] else 'harder'} to understand", 6.8))
  common = min(len(one.heard), len(other.heard), high)
  apartInTime = other.heard.momentary[low:common] - one.heard.momentary[low:common] - gain
  loud = (one.heard.momentary[low:common] > -50) | (other.heard.momentary[low:common] > -50)
  runs = [run for run in eyeFindings.runs((numpy.abs(apartInTime) > 4) & loud, low, leastLength=stepsASecond // 2, bridge=stepsASecond // 2)][:5]
  if abs(float(one.subject.duration - other.subject.duration)) < 0.5:
    lines += [Line(f"from {clock(start / stepsASecond)} to {clock(end / stepsASecond)} the second is {abs(float(numpy.median(apartInTime[start - low:end - low]))):.0f} dB "
      f"{'louder' if numpy.median(apartInTime[start - low:end - low]) > 0 else 'quieter'} than its general level would have it", 6.2) for start, end in runs]
  return lines, [loudnessPicture(one, other, begin, stop, balances, gain)]


def loudnessPicture(one, other, begin, stop, balances, gain):
  pen = Pen(one.subject.tools)
  axis = Axis(pen, begin, stop)
  lanes = [axis.times()]
  for name, ear, colour in (("first", one, series[0]), ("second", other, series[1])):
    lanes.append(axis.labelled(axis.filled(ear.heard.momentary, stepsASecond, -50, 0, colour, 70), name, "-50 to 0 LUFS"))
  left, cell = 150, 190
  table = blank(left + cell * len(bands), 80)
  for place, (name, low, high) in enumerate(bands):
    pen.write(table, name, left + place * cell, 2, ink, 13)
    for row, (levels, colour, lift) in enumerate(((balances[0], series[0], gain), (balances[1], series[1], 0.0))):
      size = int(numpy.clip((levels[place] + lift - balances[1].max() + 45) / 45, 0, 1) * (cell - 60))
      cv2.rectangle(table, (left + place * cell, 22 + row * 26), (left + place * cell + max(1, size), 42 + row * 26), colour, -1)
      pen.write(table, f"{levels[place] + lift - balances[1].max():.0f}", left + place * cell + size + 5, 24 + row * 26, quiet, 12)
  pen.write(table, "first", 6, 24, ink, 13)
  pen.write(table, "second", 6, 50, ink, 13)
  sheet = headed(pen, stacked([*lanes, table]), "the two sounds", ["above their loudness over time, below their balance with both brought to one loudness"])
  return {"file": kept(other.subject.context, other.subject, f"heard-against-{one.subject.name}".replace(" ", "-"), sheet), "shows": "loudness over time and balance of both",
    "why": "a change of level shows above, a change of tone below"}
