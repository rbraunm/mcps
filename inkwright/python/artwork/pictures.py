"""Pictures to judge by: things of a project and references side by side, in the same window at the same size."""
import math
import os
import time
from typing import Annotated, Literal

import cv2
import numpy
from pydantic import Field

from artwork import models
from artwork.curves import DrawingError, parseKnot
from artwork.edges import columnsPicture
from artwork.evaluation import evaluated, upright
from artwork.exposure import FrameState
from artwork.fire import fireShapes
from artwork.library import Library
from artwork.painting import Window, asBytes, painted
from landscapes.backdrops import withLandscape
from landscapes.painter import painterOf

reviewFolder = "review"
paper, labelInk, gridInk = (1.0, 1.0, 1.0), (40, 40, 40), (0.1, 0.45, 0.9)
labelRows, gap = 18, 6
# Of a head on its sheet, in head lengths: how wide and high its panel is, and how far its joint to the neck lies from the panel's left and top; and how many level lines cross a row of heads.
headPanel, levelLines = (1.6, 1.4, 0.8, 1.05), 14
margin = 0.06
lineInk, knotInk, landmarkInk = (220, 30, 30), (0, 90, 220), (0, 140, 60)


class Panel(models.Strict):
  """One picture: a part, sheets.<name>, references.<name>, landscapes.<name>, a drawing of fires.<name> or a frame of shots.<name>, in a window of units."""
  of: str
  set: dict[models.Name, models.Finite] = {}
  poses: list[models.Name] = []
  palette: models.Name | None = None
  swap: dict[models.MarkPath, models.Name] = {}
  edit: int | str | None = None
  window: tuple[models.Finite, models.Finite, models.Size, models.Size] | None = None
  width: Annotated[int, Field(ge=16, le=4000)] | None = None
  view: Literal["plain", "lines", "silhouette", "grey", "mirror"] = "plain"
  frame: int | None = None
  over: str | None = None
  how: Literal["mix", "difference", "under"] = "mix"
  grid: models.Size | None = None
  ground: models.Colour | None = None
  label: str | None = None


def boundsOf(shapes):
  corners = [ring.reshape(-1, 2) for shape in shapes for ring in shape.rings]
  if not corners:
    raise DrawingError("nothing is drawn there")
  points = numpy.concatenate(corners)
  low, high = points.min(0), points.max(0)
  room = margin * float((high - low).max())
  return low[0] - room, low[1] - room, high[0] - low[0] + 2 * room, high[1] - low[1] + 2 * room


def windowOf(panel, library):
  if panel.window:
    return panel.window
  if panel.of.startswith("references."):
    reference = library.reference(panel.of.removeprefix("references."))
    return (*(-place / reference.pixelsPerUnit for place in reference.origin),
      *(length / reference.pixelsPerUnit for length in reference.size))
  if panel.of.startswith("landscapes."):
    return library.landscape(panel.of.removeprefix("landscapes.")).frame
  if panel.of.startswith("sheets."):
    return library.sheet(panel.of.removeprefix("sheets.")).frame
  if panel.of.startswith("shots."):
    return library.shot(panel.of.removeprefix("shots.")).frame
  if panel.of.startswith("fires."):
    fire = panel.of.removeprefix("fires.")
    return boundsOf([shape for number in range(0, library.fire(fire).cycle, 2) for shape in fireAt(library, fire, number, 0.2)])
  return boundsOf(library.shapes(panel.of, panel.poses, panel.set, 0.5))


def referencePicture(reference, library, window):
  picture = library.mediaPicture(reference.media)
  scale, size = window.scale / reference.pixelsPerUnit, window.pixels()
  small = min(scale, 1.0)
  if small < 1:
    # Shrinking takes every pixel in: the picture is first brought down to near the size it is shown at.
    picture = cv2.resize(picture, None, fx=small, fy=small, interpolation=cv2.INTER_AREA)
  # Where the corners of the shown window lie in the picture, both measured at the middles of pixels.
  shown = numpy.array([[0.5, 0.5], [size[0] - 0.5, 0.5], [0.5, size[1] - 0.5]])
  there = reference.pixelsOf(shown / window.scale + window.origin) * small - 0.5
  matrix = cv2.getAffineTransform((shown - 0.5).astype(numpy.float32), there.astype(numpy.float32))
  return cv2.warpAffine(picture, matrix, size, flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
    borderMode=cv2.BORDER_CONSTANT, borderValue=(1, 1, 1, 1)).clip(0, 1)[..., :3]


def onPaper(picture, ground=None):
  behind = [int(ground[place:place + 2], 16) / 255 for place in (1, 3, 5)] if ground else paper
  return picture[..., :3] + (1 - picture[..., 3:]) * numpy.array(behind, numpy.float32)


def shapesOf(panel, library, tolerance):
  shapes = shapesAsStated(panel, library, tolerance)
  return [shape.lit(panel.palette) for shape in shapes] if panel.palette else shapes


def shapesAsStated(panel, library, tolerance):
  if panel.of.startswith("shots."):
    return FrameState(library, library.shot(panel.of.removeprefix("shots.")), panel.frame or 0).shapes(tolerance)
  if panel.of.startswith("fires."):
    return fireAt(library, panel.of.removeprefix("fires."), panel.frame or 0, tolerance)
  if panel.frame is not None:
    raise DrawingError(f"{panel.of} is no shot and has no frames")
  return library.shapes(panel.of, panel.poses, panel.set, tolerance, panel.swap)


def fireAt(library, name, number, tolerance):
  return fireShapes(library, name, {}, number, 1.0, lambda seconds: upright, tolerance, "")


def groundOf(of, library):
  kind, _, name = of.partition(".")
  return library.sheet(name).ground if kind == "sheets" else library.shot(name).ground if kind == "shots" else None


def framePicture(library, shot, state, window, ground):
  if shot.landscape is None:
    return columnsPicture(library, state, window, None, ground)
  return withLandscape(library, shot, state, window, lambda columns: columnsPicture(library, state, window, columns))


def drawnPicture(panel, library, window):
  if panel.of.startswith("landscapes."):
    landscape = library.landscape(panel.of.removeprefix("landscapes."))
    return onPaper(painterOf(library, panel.of.removeprefix("landscapes.")).painted(window, panel.frame or 0,
      magnification=max(1.0, windowOf(Panel(of=panel.of), library)[2] / window.width)), panel.ground)
  if panel.of.startswith("shots.") and panel.view == "plain":
    shot = library.shot(panel.of.removeprefix("shots."))
    return onPaper(framePicture(library, shot, FrameState(library, shot, panel.frame or 0), window, shot.ground), panel.ground)
  if panel.of.startswith("references."):
    return referencePicture(library.reference(panel.of.removeprefix("references.")), library, window)
  if panel.view == "lines":
    return linesPicture(panel, library, window, numpy.ones((*window.pixels()[::-1], 3), numpy.float32))
  picture = painted(shapesOf(panel, library, 0.05 / window.scale), library, window, groundOf(panel.of, library))
  if panel.view == "silhouette":
    return 1 - numpy.repeat(picture[..., 3:], 3, axis=2)
  return onPaper(picture, panel.ground)


def linesPicture(panel, library, window, under):
  """The lines a drawing is made of, with their knots, the named ones named, and its landmarks, laid over a picture."""
  picture = (under * 255 + 0.5).astype(numpy.uint8).copy()
  evaluation = evaluated(library, panel.of, panel.poses, panel.set, 0.05 / window.scale)
  part = evaluation.part

  def pixel(place):
    return tuple(int(round(value)) for value in (numpy.asarray(place) - window.origin) * window.scale)
  names = [*part.paths, *(f"{name}{'.' + own if own else ''}" for name in part.constructions for own in
    evaluation.constructed(name)[0])]
  for name in names:
    points = ((evaluation.line(name).points - window.origin) * window.scale * 16).round().astype(numpy.int32)
    cv2.polylines(picture, [points], False, lineInk, 1, cv2.LINE_AA, 4)
  for name, path in part.paths.items():
    for index, text in enumerate(path.knots):
      knot = parseKnot(text)
      if knot.name or len(path.knots) < 40:
        spot = evaluation.resolve(knot.place)
        cv2.circle(picture, pixel(spot), 2, knotInk, -1, cv2.LINE_AA)
        cv2.putText(picture, knot.name or str(index), (pixel(spot)[0] + 3, pixel(spot)[1] - 3), cv2.FONT_HERSHEY_SIMPLEX,
          0.33, knotInk, 1, cv2.LINE_AA)
    line = evaluation.line(name)
    cv2.putText(picture, name, pixel(line.at(0.5)), cv2.FONT_HERSHEY_SIMPLEX, 0.42, lineInk, 1, cv2.LINE_AA)
  for name in part.points:
    cv2.drawMarker(picture, pixel(evaluation.landmark(name)), landmarkInk, cv2.MARKER_CROSS, 9, 1)
    cv2.putText(picture, name, (pixel(evaluation.landmark(name))[0] + 5, pixel(evaluation.landmark(name))[1] + 11),
      cv2.FONT_HERSHEY_SIMPLEX, 0.38, landmarkInk, 1, cv2.LINE_AA)
  return picture.astype(numpy.float32) / 255


def gridOver(picture, window, step):
  """Lines at whole steps of the units, each named at the edge."""
  picture = (picture * 255 + 0.5).astype(numpy.uint8).copy()
  ink = tuple(int(value * 255) for value in gridInk)
  for axis, (low, length) in enumerate(((window.left, window.width), (window.top, window.height))):
    for index in range(math.ceil(low / step), math.floor((low + length) / step) + 1):
      place = int(round((index * step - low) * window.scale))
      across = picture[:, max(place, 0):place + 1] if axis == 0 else picture[max(place, 0):place + 1]
      across[:] = (across * 0.6 + numpy.array(ink) * 0.4).astype(numpy.uint8)
      spot = (place + 2, 10) if axis == 0 else (1, place - 2)
      cv2.putText(picture, f"{index * step:g}", spot, cv2.FONT_HERSHEY_SIMPLEX, 0.36, ink, 1, cv2.LINE_AA)
  return picture.astype(numpy.float32) / 255


def panelPicture(panel, library, shared, width):
  left, top, across, down = panel.window or shared or windowOf(panel, library)
  window = Window(left, top, across, down, (panel.width or width) / across)
  picture = drawnPicture(panel, library, window)
  if panel.over:
    under = drawnPicture(Panel(of=panel.over), library, window)
    if panel.view == "lines":
      picture = linesPicture(panel, library, window, under * 0.6 + 0.4)
    elif panel.how == "mix":
      picture = (picture + under) / 2
    elif panel.how == "difference":
      picture = 1 - numpy.abs(picture - under)
    else:
      drawn = painted(shapesOf(panel, library, 0.05 / window.scale), library, window)
      picture = drawn[..., :3] + (1 - drawn[..., 3:]) * under
  if panel.view == "grey":
    picture = numpy.repeat((picture @ numpy.array([0.299, 0.587, 0.114], numpy.float32))[..., None], 3, axis=2)
  if panel.view == "mirror":
    picture = picture[:, ::-1].copy()
  if panel.grid:
    picture = gridOver(picture, window, panel.grid)
  return picture, window


def labelOf(panel):
  setting = " ".join([*panel.swap.values(), *([f"frame {panel.frame}"] if panel.frame is not None else []), *panel.poses, *(f"{name}={value:g}" for name, value in panel.set.items())])
  return panel.label or " ".join(filter(None, [panel.of, setting, f"at {panel.edit}" if panel.edit is not None else "",
    panel.view if panel.view != "plain" else "", f"over {panel.over}" if panel.over else ""]))


def neededBy(panels):
  """The things and poses that panels show."""
  return ([name for panel in panels for name in (panel.of, panel.over, *panel.swap.values()) if name], [pose for panel in panels for pose in
    panel.poses])


def makePicture(studio, panels, columns, width, window):
  """Lays the panels out in rows and writes one PNG into the review folder."""
  sides = []
  for panel in panels:
    if panel.edit is None:
      with studio.library() as library:
        sides.append(library.sealed(*neededBy([panel])))
    else:
      with studio.history.past(panel.edit) as past:
        sides.append(Library(past, studio.folder).sealed(*neededBy([panel])))
  return laidOut(studio, panels, sides, columns, width, window)


def makeComparison(studio, before, after, panels, width):
  """Each panel before an edit and after it, in one window, side by side."""
  pairs, sides = [], []
  for panel in panels:
    window = panel.window or windowOf(panel, after)
    for name, library in (("before", before), ("after", after)):
      pairs.append(panel.model_copy(update={"window": window, "label": f"{name}: {labelOf(panel)}"}))
      sides.append(library)
  return laidOut(studio, pairs, sides, 2 if len(panels) > 2 else 2 * len(panels), width, None)


def laidOut(studio, panels, sides, columns, width, window):
  cells, shown = [], []
  for panel, library in zip(panels, sides):
    picture, where = panelPicture(panel, library, window, width)
    cell = numpy.full((picture.shape[0] + labelRows, picture.shape[1], 3), 255, numpy.uint8)
    cell[labelRows:] = (picture.clip(0, 1) * 255 + 0.5).astype(numpy.uint8)
    cv2.putText(cell, labelOf(panel), (2, 13), cv2.FONT_HERSHEY_SIMPLEX, 0.42, labelInk, 1, cv2.LINE_AA)
    cells.append(cell)
    shown.append({"of": labelOf(panel), "window": [round(value, 2) for value in (where.left, where.top, where.width,
      where.height)], "pixelsPerUnit": round(where.scale, 3)})
  rows = [cells[start:start + columns] for start in range(0, len(cells), columns)]
  whole = numpy.full((sum(max(cell.shape[0] for cell in row) + gap for row in rows),
    max(sum(cell.shape[1] + gap for cell in row) for row in rows), 3), 200, numpy.uint8)
  top = 0
  for row in rows:
    left = 0
    for cell in row:
      whole[top:top + cell.shape[0], left:left + cell.shape[1]] = cell
      left += cell.shape[1] + gap
    top += max(cell.shape[0] for cell in row) + gap
  return writePNG(studio.folder, whole[:-gap, :-gap], "review"), shown


def headsOf(studio, who, width):
  """The heads of somebody's sheet in one row, each as large as the others and joined to the neck at one place of its panel, with level lines across the row: the
  same man has eyes, nose, mouth and chin on the same lines in every view that is seen from the same height."""
  with studio.library() as library:
    heads = [part for part in library.person(who).drawn if part.shows == "head"]
  if not heads:
    raise DrawingError(f"{who} has no drawn head on his sheet (people.{who}.drawn)")
  reach = lambda head, wide, high, left, above: (head.joint[0] - left * head.unitsPerHead, head.joint[1] - above * head.unitsPerHead, wide * head.unitsPerHead, high * head.unitsPerHead)
  panels = [Panel(of=head.part, set=head.set, palette=head.palette, window=reach(head, *headPanel), label=f"{head.part}: looks {head.faces:g}, seen from {head.rise:g} above")
    for head in heads]
  path = makePicture(studio, panels, len(panels), width // len(panels), None)[0]
  picture = cv2.imdecode(numpy.fromfile(path, numpy.uint8), cv2.IMREAD_COLOR)
  for line in range(1, levelLines):
    row = labelRows + round((picture.shape[0] - labelRows) * line / levelLines)
    picture[row] = picture[row] // 2 + numpy.array([120, 90, 30], numpy.uint8)
  return [writePNG(studio.folder, picture[..., ::-1], "heads")]


def besideOf(studio, of, frame, aims, width):
  """A thing at the size it is shown, the same as it was when it was last kept, and what it is aimed at side by side: a picture each, and the point it was kept at.
  Of somebody, people.<who>, the heads of his sheet on one level."""
  if of.startswith("people."):
    return headsOf(studio, of.removeprefix("people."), width), None
  kept = studio.history.kept(of)
  with studio.library() as library:
    window = windowOf(Panel(of=of), library)
  shown = lambda label, edit: makePicture(studio, [Panel(of=of, frame=frame, edit=edit, window=window, label=label)], 1, width, None)[0]
  pictures = [shown(f"new: {of}", None)]
  if kept is not None:
    pictures.append(shown(f"kept: {of} at {kept}", kept))
  if aims:
    pictures.append(makePicture(studio, [Panel(of=f"references.{name.removeprefix('references.')}") for name in aims], len(aims), width // len(aims), None)[0])
  return pictures, kept


def writePNG(folder, picture, name):
  os.makedirs(os.path.join(folder, reviewFolder), exist_ok=True)
  path = os.path.join(folder, reviewFolder, f"{name}-{time.time_ns() // 1_000_000}.png")
  colours = picture[..., 2::-1] if picture.shape[2] == 3 else picture[..., [2, 1, 0, 3]]
  content = cv2.imencode(".png", colours)[1]
  with open(path, "xb") as file:
    file.write(content.tobytes())
  return path


def exportPicture(studio, of, poses, settings, width, clear):
  """The drawing alone at a size, for use elsewhere; clear leaves what is not drawn transparent."""
  with studio.library() as library:
    library.sealed([of], poses)
  left, top, across, down = windowOf(Panel(of=of, poses=poses, set=settings), library)
  window = Window(left, top, across, down, width / across)
  ground = None if clear else groundOf(of, library)
  return writePNG(studio.folder, asBytes(painted(library.shapes(of, poses, settings, 0.05 / window.scale), library, window,
    ground)), of.replace(".", "-"))

