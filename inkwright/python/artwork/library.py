"""The files of a project as the things they hold, and the check that all of them stand together."""
import functools
import hashlib
import math
import os
import re

import cv2
import numpy
from pydantic import ValidationError

from artwork import models
from artwork.curves import DrawingError
from artwork.evaluation import evaluated
from artwork.models import problemsOf
from artwork.raster import pictureIn, softened
from landscapes.recipes import Landscape
from people.model import Person
from stage.model import everyone
from stage.shots import StageFile

markerFile, stylesFile = "inkwright.json", "styles.json"
# The two names of a palette that are no styles: what white becomes in its light and on its dark side.
lightName, shadeName = "light", "shade"
# A colour as bright as lightAbove stands wholly in the light, one as dark as darkBelow wholly on the dark side.
lightAbove, darkBelow = 0.7, 0.25
# How dark against its light colours the darkest shade of a drawing is drawn.
drawnDark = 1 / 3
kinds = {"poses": models.Pose, "sheets": models.Sheet, "shots": models.Shot, "references": models.Reference,
  "characters": models.Character, "landscapes": Landscape, "fires": models.Fire, "people": Person, "stages": StageFile}
filePatterns = (markerFile, stylesFile, "parts/*.json", *(f"{folder}/*.json" for folder in kinds))
projectFormat = 1
mediaFolder = "media"
mediaName = re.compile(r"\A[0-9a-f]{64}\.png\Z")
checkTolerance = 0.5
mostModels = 50000


def tonesIn(palette, name):
  """What white becomes in the light of a palette and on its dark side, if it says so: both or neither."""
  if (lightName in palette) != (shadeName in palette):
    raise DrawingError(f"the palette {name} has one of {lightName} and {shadeName}; a light has both")
  return (palette[lightName], palette[shadeName]) if lightName in palette else ()


def lit(own, light, shade):
  """A flat colour in a light, all three as numbers from 0 to 1: a light colour takes the colour of the light, a dark one that of the dark side, those between
  a share of each. What is drawn or painted dark is its own dark side already, so the shade darkens it only by what it is darker than that."""
  share = min(max((float(numpy.max(own)) - darkBelow) / (lightAbove - darkBelow), 0.0), 1.0)
  return own * (share * light + (1 - share) * numpy.minimum(shade / drawnDark, 1))


def inLight(colour, light, shade):
  own, bright, dark = (numpy.array([int(text[place:place + 2], 16) / 255 for place in (1, 3, 5)]) for text in (colour, light, shade))
  return "#%02x%02x%02x" % tuple(int(round(value * 255)) for value in lit(own, bright, dark))


def modelOf(path):
  folder, separator, _ = path.partition("/")
  if not separator:
    return {markerFile: models.Marker, stylesFile: models.Styles}[path]
  return models.Part if folder == "parts" else kinds[folder]


def parsed(path, content):
  try:
    return modelOf(path).model_validate_json(content)
  except ValidationError as error:
    raise DrawingError(f"{path}: {problemsOf(error)}") from error


def namedBy(model):
  """What a thing names: the styles, parts and poses that have to be there for it."""
  if isinstance(model, models.Pose):
    return {f"parts/{model.part}.json", *(f"parts/{part}.json" for part in model.swap.values())}
  if isinstance(model, models.Shot):
    drawings = [drawing for column in model.columns for drawing in column.drawings]
    return {*(f"fires/{drawing.fire}.json" for drawing in drawings if drawing.fire), *(f"parts/{drawing.part}.json" for drawing in
      drawings if drawing.part), *(f"poses/{pose}.json" for drawing in
      drawings for pose in drawing.poses), *(f"parts/{part}.json" for drawing in drawings for part in
      drawing.swap.values()), *(f"parts/{swap.part}.json" for column in model.columns for swaps in column.swaps.values()
      for swap in swaps if swap.part), *(f"palettes.{column.palette}" for column in model.columns if column.palette),
      *(f"styles.{column.toward}" for column in model.columns if column.toward),
      *(f"characters/{character}.json" for character in model.cast), *([f"styles.{model.ground}"] if model.ground else []),
      *([f"landscapes/{model.landscape.of}.json"] if model.landscape else [])}
  if isinstance(model, models.Fire):
    return {*(f"styles.{tone}" for tone in model.tones), *([f"parts/{model.of}.json"] if model.of else [])}
  if isinstance(model, Landscape):
    return {f"references/{name}.json" for name in model.references()}
  if isinstance(model, Person):
    return {f"people/{model.built}.json"} if model.built else set()
  if isinstance(model, StageFile):
    return {f"people/{name}.json" for name in {everyone, *model.whoIsIn()}}
  if not isinstance(model, (models.Part, models.Sheet)):
    return set()
  named = {f"styles.{style}" for mark in model.marks for style in (mark.style, mark.toward) if style}
  named |= {f"pens.{mark.pen}" for mark in model.marks if mark.kind == "stroke" and mark.pen}
  for mark in model.marks:
    if mark.kind == "part":
      named |= {f"parts/{mark.part}.json", *([f"palettes.{mark.palette}"] if mark.palette else []),
        *(f"poses/{pose}.json" for pose in mark.poses), *(f"parts/{part}.json" for part
        in mark.swap.values())}
  if isinstance(model, models.Sheet) and model.ground:
    named.add(f"styles.{model.ground}")
  return named


@functools.lru_cache(maxsize=16)
def readMedia(path):
  picture = pictureIn(path, cv2.IMREAD_UNCHANGED)
  if picture.dtype != numpy.uint8 or picture.ndim != 3:
    raise DrawingError(f"{path} is not a colour PNG of eight bits a channel")
  colours = picture[..., 2::-1].astype(numpy.float32) / 255
  alpha = picture[..., 3:].astype(numpy.float32) / 255 if picture.shape[2] == 4 else numpy.ones_like(colours[..., :1])
  return numpy.concatenate([colours * alpha, alpha], axis=2)


@functools.lru_cache(maxsize=16)
def softMedia(path, soft):
  picture = readMedia(path)
  room = math.ceil(soft * 2)
  wide = numpy.pad(picture, ((room, room), (room, room), (0, 0)), mode="edge")
  return numpy.stack([softened(wide[..., channel].copy(), soft / 2) for channel in range(4)], axis=2)[room:-room,
    room:-room].copy()


class Library:
  """The things of one state of a project: what its files hold, each read once when it is first asked for, with a
  draft's changes, {path: bytes or None}, laid over them."""
  models = {}

  def __init__(self, view, folder, changes=None):
    self.view, self.folder, self.changes, self.held = view, folder, changes or {}, {}

  def names(self, folder):
    paths = {path for path in self.view.names() if path.startswith(folder + "/") and path not in self.changes}
    paths.update(path for path, content in self.changes.items() if content is not None and path.startswith(folder + "/"))
    return [path[len(folder) + 1:-5] for path in sorted(paths)]

  def version(self, path):
    if path in self.changes:
      content = self.changes[path]
      return None if content is None else hashlib.sha256(content).hexdigest()
    return self.view.version(path)

  def model(self, path, what=None):
    if path not in self.held:
      if self.view is None:
        raise DrawingError(f"{path} was not read while the project was held")
      version = self.version(path)
      if version is None:
        raise DrawingError(f"there is no {what or path.removesuffix('.json')}")
      if (path, version) not in Library.models:
        content = self.changes[path] if path in self.changes else self.view.read(path)
        if len(Library.models) > mostModels:
          Library.models.clear()
        Library.models[path, version] = parsed(path, content)
      self.held[path] = Library.models[path, version]
    return self.held[path]

  def sealed(self, names, poses, closes=True):
    """The library with these parts and sheets and all they need read, which goes on without the project."""
    self.model(stylesFile)
    for pose in poses:
      self.sealed(self.pose(pose).swap.values(), [], False)
    for name in names:
      if name.startswith("references."):
        self.reference(name.removeprefix("references."))
        continue
      if name.startswith("sheets."):
        self.sheet(name.removeprefix("sheets."))
      if name.startswith("fires."):
        self.sealedFire(name.removeprefix("fires."))
        continue
      if name.startswith("landscapes."):
        self.sealedLandscape(name.removeprefix("landscapes."))
        continue
      if name.startswith("shots."):
        shot = self.shot(name.removeprefix("shots."))
        columns = shot.columns
        if shot.landscape:
          self.sealedLandscape(shot.landscape.of)
        drawings = [drawing for column in columns for drawing in column.drawings]
        for fire in {drawing.fire for drawing in drawings if drawing.fire}:
          self.sealedFire(fire)
        self.sealed({*(drawing.part for drawing in drawings if drawing.part), *(part for drawing in drawings for part in
          drawing.swap.values()), *(swap.part for column in columns for swaps in column.swaps.values() for swap in swaps if
          swap.part)}, {pose for drawing in drawings for pose in drawing.poses}, False)
        continue
      for placed in [name, *self.placedIn(name)]:
        for mark in self.part(placed).marks:
          if mark.kind == "part" and (mark.poses or mark.swap):
            self.sealed(mark.swap.values(), mark.poses, False)
    if closes:
      self.view = None
    return self

  def laidOver(self, changes):
    """What this library has read, with changes, {path: bytes}, laid over it: it goes on without the project."""
    over = Library(None, self.folder, changes)
    over.held = {**self.held, **{path: parsed(path, content) for path, content in changes.items()}}
    return over

  def sealedFire(self, name):
    if self.fire(name).of:
      self.sealed([self.fire(name).of], [], False)

  def sealedLandscape(self, name):
    for reference in self.landscape(name).references():
      self.reference(reference)

  def part(self, name):
    """A part, or a sheet, which is a part of placed things alone, by the name sheets.<name>."""
    if name.startswith("sheets."):
      return models.Part(marks=self.sheet(name.removeprefix("sheets.")).marks)
    return self.model(f"parts/{name}.json", f"part {name}")

  def sheet(self, name):
    return self.model(f"sheets/{name}.json", f"sheet {name}")

  def pose(self, name):
    return self.model(f"poses/{name}.json", f"pose {name}")

  def shot(self, name):
    return self.model(f"shots/{name}.json", f"shot {name}")

  def character(self, name):
    return self.model(f"characters/{name}.json", f"character {name}")

  def fire(self, name):
    return self.model(f"fires/{name}.json", f"fire {name}")

  def person(self, name):
    return self.model(f"people/{name}.json", f"person {name}")

  def landscape(self, name):
    return self.model(f"landscapes/{name}.json", f"landscape {name}")

  def reference(self, name):
    return self.model(f"references/{name}.json", f"reference {name}")

  def style(self, name, palette=None, columnPalette=None):
    """A style, in the colour a palette gives it if it names it, and else in the palette's light and shade if it has them. The
    palette of its column or panel is the light it stands in, and comes over the palette that is its own."""
    held = self.model(stylesFile)
    if name not in held.styles:
      raise DrawingError(f"there is no style {name}; the styles are {', '.join(held.styles) or 'none yet'}")
    style = held.styles[name]
    for given in (palette, columnPalette):
      if given is None:
        continue
      if given not in held.palettes:
        raise DrawingError(f"there is no palette {given}; the palettes are {', '.join(held.palettes) or 'none yet'}")
      if name in held.palettes[given]:
        style = style.model_copy(update={"colour": held.palettes[given][name]})
      elif tonesIn(held.palettes[given], given):
        style = style.model_copy(update={"colour": inLight(style.colour, *tonesIn(held.palettes[given], given))})
    return style

  def looks(self, shape):
    """The style of a shape, in the colour it has on its way toward another: its mark's way first, then its column's."""
    style = self.style(shape.style, shape.palette, shape.columnPalette)
    for toward, passed in ((shape.toward, shape.passed), (shape.columnToward, shape.columnPassed)):
      if toward is not None and passed != 0:
        ends = [[int(end.colour[place:place + 2], 16) for place in (1, 3, 5)] for end in (style, self.style(toward, shape.palette, shape.columnPalette))]
        style = style.model_copy(update={"colour": "#" + "".join(f"{round(first + (last - first) * passed):02x}" for first, last
          in zip(*ends))})
    return style

  def pen(self, name):
    pens = self.model(stylesFile).pens
    if name not in pens:
      raise DrawingError(f"there is no pen {name}; the pens are {', '.join(pens) or 'none yet'}")
    return pens[name]

  def mediaPath(self, media):
    path = os.path.join(self.folder, mediaFolder, media)
    if not mediaName.match(media) or not os.path.isfile(path):
      raise DrawingError(f"the media folder holds no picture {media}")
    return path

  def outlinesOf(self, layer):
    """The outlines of a layer of a landscape's drawn mark: its own, or those it had taken from a reference."""
    return layer.outlines if layer.taken is None else readOutlines(self.keptPath(layer.taken))

  def keptPath(self, name):
    path = os.path.join(self.folder, mediaFolder, name)
    if not os.path.isfile(path):
      raise DrawingError(f"the media folder holds no outlines {name}")
    return path

  def mediaPicture(self, media, soft=0):
    """A picture's colours multiplied by their alpha; soft spreads it over that many of its own pixels."""
    return softMedia(self.mediaPath(media), round(soft, 2)) if soft else readMedia(self.mediaPath(media))

  def mediaSize(self, media):
    height, width = self.mediaPicture(media).shape[:2]
    return width, height

  def shapes(self, name, poses, settings, tolerance, swaps=None):
    return evaluated(self, name, poses, settings, tolerance, swaps).shapes()

  def placedIn(self, name):
    """The parts that a part or a sheet places, those they place too, each once."""
    found, waiting = [], [name]
    while waiting:
      for mark in self.part(waiting.pop()).marks:
        if mark.kind == "part" and mark.part not in found:
          found.append(mark.part)
          waiting.append(mark.part)
    return found


@functools.lru_cache(maxsize=256)
def readOutlines(path):
  """One outline to a line."""
  with open(path, encoding="utf-8") as file:
    return file.read().splitlines()


def kept(folder, content, ending):
  """Puts content into a project's media folder under the name it gives itself, which it returns."""
  name = f"{hashlib.sha256(content).hexdigest()}{ending}"
  path = os.path.join(folder, mediaFolder, name)
  if not os.path.exists(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".partial", "wb") as file:
      file.write(content)
    os.replace(path + ".partial", path)
  return name


def pathOf(name):
  return f"sheets/{name.removeprefix('sheets.')}.json" if name.startswith("sheets.") else f"parts/{name}.json"


def checkDrawn(library, name):
  """Works the part out at rest and at each end and key of each control, which finds whatever is not there."""
  part = library.part(name)
  if name in library.placedIn(name):
    raise DrawingError(f"{name} places itself, by {', '.join(library.placedIn(name))}")
  styles = {style for mark in part.marks for style in (mark.style, mark.toward) if style}
  for style in styles:
    library.style(style)
  for palette in {mark.palette for mark in part.marks if mark.kind == "part" and mark.palette}:
    library.style(next(iter(library.model(stylesFile).styles)), palette)
  for control, stated in part.controls.items():
    for at, key in stated.keys.items():
      try:
        place = float(at)
      except ValueError:
        raise DrawingError(f"{name}'s control {control} has a key at {at!r}, which is not a number") from None
      if not stated.least <= place <= stated.most or place == stated.rest:
        raise DrawingError(f"{name}'s control {control} has a key at {at}: keys lie within {stated.least:g} to "
          f"{stated.most:g} and not at rest, {stated.rest:g}")
      for address in key:
        checkAddress(library, name, part, address)
  for control, stated in part.controls.items():
    if not stated.least <= stated.rest <= stated.most:
      raise DrawingError(f"{name}'s control {control} rests at {stated.rest:g}, outside {stated.least:g} to "
        f"{stated.most:g}")
  evaluated(library, name, [], {}, checkTolerance).check()


drivenFields = {"ellipse": ("at", "width", "height", "turn"), "blade": ("at", "turn", "length", "bend", "late", "taperLate",
  "rootWidth", "pointWidth", "pointLength", "pointRoundness", "tipSide"), "band": ("widths",), "beside": ("by",),
  "between": ("share",), "stroke": ("widths", "weight", "opacity", "soft", "passed"),
  "fill": ("opacity", "soft", "passed"),
  "paint": ("at", "opacity"), "part": ("at", "scale", "stretch", "turn", "opacity")}


def checkAddress(library, name, part, address):
  """Whether a control's key names something of the part that a control can drive."""
  kind, _, rest = address.partition(".")
  thing, _, field = rest.partition(".")
  marks = {mark.id: mark for mark in part.marks}
  if kind == "points" and thing in part.points and not field:
    return
  if kind == "paths" and thing in part.paths and (field == "knots" or field.startswith("knots.")):
    spots = {models.parseKnot(text).name for text in part.paths[thing].knots} - {None}
    if field == "knots" or field[6:] in spots or field[6:].isdigit() and int(field[6:]) < len(part.paths[thing].knots):
      return
  if kind == "constructions" and thing in part.constructions and field in drivenFields[part.constructions[thing].kind]:
    return
  if kind == "marks" and thing in marks:
    if field in drivenFields[marks[thing].kind]:
      return
    if marks[thing].kind == "part" and field.startswith("set.") and field[4:] in library.part(marks[thing].part).controls:
      return
  raise DrawingError(f"a control of {name} drives {address}, which is not there or is not a thing a control can drive")
