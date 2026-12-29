"""A project of drawings: a folder of small files with its history, and the ways to change it."""
import contextlib
import json
import os

import cv2
import numpy
from projectHistory import Depended, History, Project
from projectHistory.jsonChanges import differences, missing

from artwork import models
from artwork.curves import DrawingError
from artwork.dependencies import Dependencies
from artwork.edits import Draft, Put, calledIn, momentIn, splitAddress
from artwork.library import Library, filePatterns, kept, markerFile, projectFormat, stylesFile
from artwork.raster import groundCleared, pictureIn

longestList = 12
# What the members of a list go by, as they do in an address.
identities = "id", calledIn, momentIn
longestValue = 70


def createProject(folder):
  if not os.path.isabs(folder):
    raise DrawingError(f"a project folder is given by its full path, got {folder!r}")
  if os.path.exists(os.path.join(folder, markerFile)):
    raise DrawingError(f"{folder} is a project already")
  try:
    os.makedirs(folder, exist_ok=True)
  except OSError as error:
    raise DrawingError(f"the folder {folder} cannot be made: {error.strerror}") from error
  # A checkout that wrote other line ends would read as every file changed by hand.
  with open(os.path.join(folder, ".gitattributes"), "x", newline="\n", encoding="ascii") as file:
    file.write("*.json text eol=lf\n*.png binary\n")
  for name, value in ((stylesFile, {}), (markerFile, {"format": projectFormat})):
    with open(os.path.join(folder, name), "xb") as file:
      file.write(models.writeJSON(value))


opened = {}


def openProject(folder):
  """A project stays open in this process once it was asked for: what is known of its files is not read again."""
  if not os.path.isabs(folder) or not os.path.isfile(os.path.join(folder, markerFile)):
    raise DrawingError(f"{folder} is not a project: it holds no {markerFile}; createProject makes one")
  key = os.path.normcase(os.path.realpath(folder))
  if key not in opened:
    opened[key] = Studio(folder)
  return opened[key]


def short(value):
  if value is missing:
    return "nothing"
  text = json.dumps(value, ensure_ascii=False)
  return text if len(text) <= longestValue else text[:longestValue - 3] + "..."


def shortList(members):
  members = list(members)
  return members if len(members) <= longestList else [*members[:longestList], f"and {len(members) - longestList} more"]


def nameOf(path):
  folder, _, name = path.partition("/")
  if not name:
    return path.removesuffix(".json")
  return name[:-5] if folder == "parts" else f"{folder}.{name[:-5]}"


def told(found):
  """Differences as {thing: [place before -> after]}."""
  result = {}
  for path, places in found.items():
    lines = [f"{place or 'whole'}: {short(before)} -> {short(after)}" if before is not missing and after is not missing
      else f"{place or 'whole'} {'made' if before is missing else 'removed'}" for place, before, after in places]
    result[nameOf(path)] = shortList(lines)
  return result


def differentMarks(before, after):
  """Which marks are painted otherwise, by comparing the shapes themselves."""
  def looks(shapes, library):
    return {shape.mark: (shape.kind, library.looks(shape) if shape.style else shape.media, shape.opacity,
      shape.soft, [ring.round(3).tobytes() for area in ([shape.rings], shape.inside, shape.outside) for ring in
      [numpy.concatenate([part.reshape(-1, 2) for part in rings]) if rings else numpy.zeros(0) for rings in area]])
      for shape in shapes}
  old, new = (looks(*side) for side in (before, after))
  changed = [mark for mark in new if mark in old and old[mark] != new[mark]]
  return {"changed": changed, "new": [mark for mark in new if mark not in old], "gone": [mark for mark in old
    if mark not in new], "unchanged": len(new) - len(changed) - sum(1 for mark in new if mark not in old)}


class Studio:
  def __init__(self, folder):
    self.folder, self.dependencies = folder, Dependencies()
    self.history = History(Project(folder, filePatterns, "inkwright", models.writeJSON, identities,
      lambda changes, standing: self.dependencies.check(changes, standing, folder)))

  @contextlib.contextmanager
  def reading(self):
    """The project's things as they stand, while it is held, for one who only reads and paints them: what names what is not worked out,
    which in a large project is most of the wait of a process that opens it."""
    with self.history.held() as standing:
      yield Library(standing, self.folder)

  @contextlib.contextmanager
  def library(self):
    """The project's things as they stand, while it is held."""
    with self.reading() as library:
      self.dependencies.refresh(library)
      yield library

  def edit(self, reason, changes, dryRun=False, expected=None, look=()):
    """Makes the changes in their order as one entry of the history, or none of them. look names what is to be shown
    of it: the state before and after come back with that read."""
    with self.history.editing(expected) as standing:
      before = Library(standing, self.folder)
      draft = Draft(before, lambda folder: openProject(folder).library())
      for index, change in enumerate(changes):
        try:
          draft.make(change)
        except DrawingError as error:
          raise DrawingError(f"change {index + 1} ({change.do}): {error}; nothing was changed") from error
      try:
        made = draft.changes()
        if not made:
          raise DrawingError("the changes leave everything as it is")
        self.dependencies.check(made, standing, self.folder)
      except (Depended, DrawingError) as error:
        raise DrawingError(f"{error}; nothing was changed") from error
      after = Library(standing, self.folder, made)
      report = self.reported(made, before, after)
      for library in (before, after):
        things = [name for name in look[0] if library.version(fileOf(name)) is not None] if look else []
        library.sealed(things, look[1] if look else [])
      if not dryRun:
        report = {"edit": standing.apply(made, reason), **report}
    if draft.told:
      report["fits"] = draft.told
    if draft.carried:
      report["alsoInKeys"] = shortList(draft.carried)
    if draft.left:
      report["notInKeys"] = shortList(draft.left)
    return report, before, after

  def reported(self, made, before, after):
    found, drawn = {}, {}
    for path, content in made.items():
      old = models.stated(before.model(path)) if before.version(path) is not None else missing
      found[path] = differences(old, missing if content is None else json.loads(content), identities)
      if path.startswith(("parts/", "sheets/")) and missing is not old and content is not None:
        name = nameOf(path)
        marks = differentMarks(*((library.shapes(name, [], {}, 0.1), library) for library in (before, after)))
        drawn[name] = {key: shortList(value) if isinstance(value, list) else value for key, value in marks.items() if
          value}
        users = [nameOf(user) for user in self.dependencies.usersOf(path)]
        if users:
          drawn[name]["placedIn"] = shortList(users)
    return {"changes": told(found), **({"marks": drawn} if drawn else {})}

  def importReference(self, name, file, crop, origin, pixelsPerUnit, about, reason, clear=False, part=None):
    """Copies a picture, or a part of one, into the project's media folder and records it as a reference. clear takes
    the plain ground it stands on away; part makes a part of that name which shows it where it lies."""
    if not os.path.isabs(file):
      raise DrawingError(f"a picture is given by its full path, got {file!r}")
    picture = pictureIn(file, cv2.IMREAD_COLOR)
    height, width = picture.shape[:2]
    left, top, across, down = crop or (0, 0, width, height)
    if left < 0 or top < 0 or across < 1 or down < 1 or left + across > width or top + down > height:
      raise DrawingError(f"the crop {crop} does not lie inside the picture, which is {width} by {height}")
    cropped = picture[top:top + down, left:left + across]
    media = self.keepPicture(groundCleared(cropped) if clear else cropped)
    reference = {"media": media, "size": [across, down], "origin": origin, "pixelsPerUnit": pixelsPerUnit, "about": about}
    shown = {"about": about, "marks": [{"id": "picture", "kind": "paint", "media": media, "at": f"{(across / 2 - origin[0]) / pixelsPerUnit:g},"
      f"{(down / 2 - origin[1]) / pixelsPerUnit:g}", "unitsPerPixel": 1 / pixelsPerUnit}]}
    return self.edit(reason, [Put(do="put", at=f"references.{name}", value=reference), *([Put(do="put", at=part, value=shown)] if part else [])])[0]

  def keepPicture(self, picture):
    return kept(self.folder, cv2.imencode(".png", picture)[1].tobytes(), ".png")


def fileOf(name):
  return splitAddress(name)[0]


def thingFile(address):
  """The file of a whole thing, for the history."""
  path, steps = splitAddress(address)
  if steps and path != stylesFile:
    raise DrawingError(f"the history takes back whole things or whole edits; {address} lies inside {nameOf(path)}")
  return path
