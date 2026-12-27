"""A drawing held against the picture it was drawn from, enlarged, region by region, with what an eye should look at there:
hints, no judgement. What was looked at is remembered by its content, so that what never was can be told."""
import hashlib
import json
import math
import os

import cv2
import numpy

from artwork.curves import DrawingError
from artwork.painting import Window
from artwork.pictures import Panel, drawnPicture, labelInk, labelRows, referencePicture, windowOf, writePNG

checkedFile = os.path.join("cache", "closeUps.json")
measuredAt, cellPixels = 2, 26
clearStep, hardShare = 14.0, 0.42
sideWidth, markInk = 940, (255, 255, 255)


def digestOf(model):
  return hashlib.sha256(json.dumps(model.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()[:20]


def drawnThings(library, of):
  """{address: (its source, its digest)} of everything in a thing that was drawn from a reference."""
  if of.startswith("landscapes."):
    return {f"{of}.parts.{part.id}.marks.{mark.id}": (mark.drawnFrom, digestOf(mark)) for part in library.landscape(of[11:]).parts if not
      part.hidden for mark in part.marks if mark.drawnFrom and not mark.hidden}
  if of.startswith("shots."):
    shot = library.shot(of[6:])
    shown = {part for column in shot.columns for drawing in column.drawings for part in (drawing.part, *drawing.swap.values()) if part}
    shown |= {swap.part for column in shot.columns for swaps in column.swaps.values() for swap in swaps if swap.part}
    found = drawnThings(library, f"landscapes.{shot.landscape.of}") if shot.landscape else {}
  else:
    shown, found = {of}, {}
  for name in sorted({placed for part in shown for placed in (part, *library.placedIn(part))}):
    part = library.part(name)
    if part.drawnFrom:
      found[name] = part.drawnFrom, digestOf(part)
  return found


def checkedOnes(folder):
  path = os.path.join(folder, checkedFile)
  if not os.path.exists(path):
    return {}
  with open(path, encoding="utf-8") as file:
    return json.load(file)


def remember(folder, things):
  path = os.path.join(folder, checkedFile)
  os.makedirs(os.path.dirname(path), exist_ok=True)
  held = {**checkedOnes(folder), **things}
  with open(path + ".partial", "w", encoding="utf-8", newline="\n") as file:
    json.dump(held, file, indent=1)
  os.replace(path + ".partial", path)


def uncheckedIn(folder, library, of):
  """What of a thing was drawn from a reference and never, as it is now, held against it close up."""
  known = checkedOnes(folder)
  return [address for address, (_, digest) in drawnThings(library, of).items() if known.get(address) != digest]


def closeUp(studio, library, of, names, reference, times, window, frame, most, skip):
  """(the picture of the regions, what is to be said of each)."""
  things = drawnThings(library, of)
  regions = regionsOf(library, of, things, names, reference, times, window)
  if not regions[skip:]:
    raise DrawingError(f"there are {len(regions)} regions, and {skip} were to be left out")
  panel, looked = Panel(of=of, frame=frame if of.startswith(("shots.", "landscapes.")) else None), []
  for name, source, box in regions:
    looked.append((name, box, *compared(panel, library, library.reference(source), box, times)))
  if not names and window is None:
    looked.sort(key=lambda entry: -entry[4])
  shown = looked[skip:skip + most]
  rows = []
  for name, box, concept, drawing, _, hints, spots in shown:
    label = f"{name}  {', '.join(f'{value:.0f}' for value in box)}"
    rows.append(sideBySide(concept, drawing, label, spots))
  remember(studio.folder, {address: digest for address, (source, digest) in things.items() if any(name == address or covers(box, source.window)
    for name, box, *_ in shown)})
  told = [{"region": name, "window": [round(value, 1) for value in box], "look": hints} for name, box, _, _, _, hints, _ in shown]
  rest = [f"{name} {[round(value) for value in box]}: {len(hints)} hints" for name, box, _, _, _, hints, _ in looked if not any(box is seen[1] for
    seen in shown)]
  return writePNG(studio.folder, numpy.vstack(rows), "closeUp"), told, rest


def covers(box, window):
  return box[0] <= window[0] and box[1] <= window[1] and box[0] + box[2] >= window[0] + window[2] and box[1] + box[3] >= window[1] + window[3]


def regionsOf(library, of, things, names, reference, times, window):
  """[(name, reference, window)]: the named things, a window, or the whole picture in pieces."""
  if names:
    found = []
    for name in names:
      own = [address for address in things if address == name or address.startswith(f"{of}.parts.{name}.") or address == f"{of}.parts.{name}"]
      if not own:
        raise DrawingError(f"{name} was not drawn from a reference, or is not in {of}; there are {', '.join(things) or 'none'}")
      found += [(address, things[address][0].reference, roomy(things[address][0].window)) for address in own]
    return found
  if reference is None:
    used = [source.reference for source, _ in things.values()]
    if not used:
      raise DrawingError(f"nothing in {of} says from which reference it was drawn: name one")
    reference = max(set(used), key=used.count)
  if window is not None:
    return [("window", reference, tuple(window))]
  left, top, width, height = windowOf(Panel(of=f"references.{reference}"), library)
  across = sideWidth / (times * library.reference(reference).pixelsPerUnit)
  columns = max(1, round(width / across))
  wide, tall = width / columns, width / columns * 0.62
  rows = max(1, round(height / tall))
  return [(f"piece {row * columns + column + 1}", reference, (left + column * wide, top + row * height / rows, wide, height / rows))
    for row in range(rows) for column in range(columns)]


def roomy(window):
  left, top, width, height = window
  room = 0.06 * max(width, height)
  return left - room, top - room, width + 2 * room, height + 2 * room


def compared(panel, library, reference, box, times):
  """The two pictures of a region, how much there is to look at, the hints, and their places in the picture."""
  scale = min(times * reference.pixelsPerUnit, sideWidth / box[2])
  shown = Window(*box, scale)
  concept, drawing = referencePicture(reference, library, shown), drawnPicture(panel, library, shown)[..., :3]
  measured = Window(*box, measuredAt * reference.pixelsPerUnit)
  labs = [cv2.cvtColor(picture.astype(numpy.float32).clip(0, 1), cv2.COLOR_RGB2LAB) for picture in (referencePicture(reference, library, measured),
    drawnPicture(panel, library, measured)[..., :3])]
  hints, spots, weight = hintsOf(*labs, box, measured.scale, reference.pixelsPerUnit)
  return concept, drawing, weight, hints, [((x - box[0]) * scale, (y - box[1]) * scale) for x, y in spots]


def stepsOf(lab, reach):
  """How far the colour goes from one side of each pixel to the other, over a reach."""
  low = cv2.GaussianBlur(lab, (0, 0), 0.6)
  across = numpy.abs(cv2.copyMakeBorder(low, 0, 0, 0, 2 * reach, cv2.BORDER_REPLICATE)[:, 2 * reach:] - low)
  down = numpy.abs(cv2.copyMakeBorder(low, 0, 2 * reach, 0, 0, cv2.BORDER_REPLICATE)[2 * reach:] - low)
  across, down = (numpy.sqrt((step ** 2).sum(axis=2)) for step in (across, down))
  return numpy.maximum(numpy.roll(across, reach, axis=1), numpy.roll(down, reach, axis=0))


def tonesOf(lab):
  """The colours that cover a fair part of a picture, told apart by a clear step."""
  small = cv2.GaussianBlur(lab, (0, 0), 1.5)[::3, ::3].reshape(-1, 3)
  bins, counts = numpy.unique(numpy.round(small / 6).astype(int), axis=0, return_counts=True)
  tones = []
  for place in numpy.argsort(-counts):
    if counts[place] < 0.004 * len(small):
      break
    if all(numpy.linalg.norm((bins[place] - tone) * 6) > clearStep for tone, _ in tones):
      tones.append((bins[place], place))
  shares = [((numpy.linalg.norm(small - tone * 6, axis=1)) < clearStep * 0.8).mean() for tone, _ in tones]
  return sum(share > 0.02 for share in shares)


def hintsOf(concept, drawing, box, scale, pixelsPerUnit):
  hints, spots, weight = [], [], 0.0
  wideConcept, wideDrawing = (stepsOf(lab, 4) for lab in (concept, drawing))
  nearConcept, nearDrawing = (stepsOf(lab, 1) for lab in (concept, drawing))
  edges, drawn = (ridges(near, wide) for near, wide in ((nearConcept, wideConcept), (nearDrawing, wideDrawing)))
  cell = cellPixels * measuredAt
  rows, columns = math.ceil(concept.shape[0] / cell), math.ceil(concept.shape[1] / cell)

  def overCells(values, where):
    total = numpy.zeros((rows, columns))
    count = numpy.zeros((rows, columns))
    down, across = numpy.nonzero(where)
    numpy.add.at(total, (down // cell, across // cell), values[down, across])
    numpy.add.at(count, (down // cell, across // cell), 1)
    return total / numpy.maximum(count, 1), count

  def tell(strength, words, most=2):
    nonlocal weight
    for place in numpy.argsort(-strength.ravel())[:most]:
      row, column = divmod(int(place), columns)
      if strength[row, column] <= 0:
        break
      spot = box[0] + (column + 0.5) * cell / scale, box[1] + (row + 0.5) * cell / scale
      spots.append(spot)
      weight += float(min(strength[row, column], 3))
      hints.append(f"{len(spots)} at {spot[0]:.0f},{spot[1]:.0f}: {words(row, column)}")
  far = cv2.distanceTransform((~drawn).astype(numpy.uint8), cv2.DIST_L2, 5)
  back = cv2.distanceTransform((~edges).astype(numpy.uint8), cv2.DIST_L2, 5)
  off, count = overCells(numpy.minimum(far, 5 * cell), edges)
  strays, others = overCells(numpy.minimum(back, 5 * cell), drawn)
  enough = 0.35 * cell
  unit = pixelsPerUnit * measuredAt
  tell(numpy.where((count > enough) & (off > 3) & (off < cell / 2), off / 3, 0), lambda row, column:
    f"the outline is off by about {off[row, column] / unit:.1f} units")
  tell(numpy.where((count > enough) & ((off >= cell / 2) | (others < 0.35 * count)), count / (others + enough), 0), lambda row, column:
    "the concept has drawing here that is missing")
  tell(numpy.where((others > enough) & (others > 2.2 * count) & (strays > 3), others / (count + enough), 0), lambda row, column:
    "more drawn here than the concept has: it is calm")
  beside = edges & (far <= 3)
  hardness = [cv2.dilate(numpy.where(wide > clearStep, near / numpy.maximum(wide, 1), 0).astype(numpy.float32), numpy.ones((7, 7))) for near, wide in
    ((nearConcept, wideConcept), (nearDrawing, wideDrawing))]
  hard, _ = overCells(hardness[0], beside)
  soft, many = overCells(hardness[1], beside)
  tell(numpy.where((many > enough) & (hard > hardShare) & (soft < 0.62 * hard), hard / numpy.maximum(soft, 0.05), 0), lambda row, column:
    "soft where the concept has a hard edge")
  tones = [tonesOf(lab) for lab in (concept, drawing)]
  if abs(tones[0] - tones[1]) >= max(2, 0.3 * tones[0]):
    hints.append(f"the concept has about {tones[0]} tones here, the drawing {tones[1]}")
    weight += 1
  shift, sure = cv2.phaseCorrelate(edges.astype(numpy.float64), drawn.astype(numpy.float64), cv2.createHanningWindow(edges.shape[::-1], cv2.CV_64F))
  if sure > 0.15 and 1.5 < math.hypot(*shift) < cell:
    hints.append(f"the whole lies {shift[0] / unit:+.1f},{shift[1] / unit:+.1f} units from the concept")
    weight += 2
  return hints, spots, weight


def ridges(near, wide):
  """Where edges run: the crests of the steps, one pixel or two across."""
  crest = (near >= cv2.dilate(near, numpy.ones((1, 5)))) | (near >= cv2.dilate(near, numpy.ones((5, 1))))
  return crest & (wide > clearStep) & (near > 0.22 * wide)


def sideBySide(concept, drawing, label, spots):
  height = concept.shape[0]
  row = numpy.full((height + labelRows + 6, 2 * sideWidth + 8, 3), 255, numpy.uint8)
  for left, picture in ((0, concept), (sideWidth + 8, drawing)):
    row[labelRows:labelRows + height, left:left + picture.shape[1]] = (picture.clip(0, 1) * 255 + 0.5).astype(numpy.uint8)
  cv2.putText(row, f"{label}   concept | drawing", (2, 13), cv2.FONT_HERSHEY_SIMPLEX, 0.42, labelInk, 1, cv2.LINE_AA)
  for index, (x, y) in enumerate(spots):
    place = int(sideWidth + 8 + x), int(labelRows + y)
    cv2.circle(row, place, 9, (0, 0, 0), -1, cv2.LINE_AA)
    cv2.putText(row, str(index + 1), (place[0] - (4 if index < 9 else 8), place[1] + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.38, markInk, 1, cv2.LINE_AA)
  return row
