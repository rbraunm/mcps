"""What names what in a project, kept in memory as its files change, and the check of an edit: the changed things
themselves, and those that name them where a change took something away."""
from projectHistory import Depended

from artwork import models
from artwork.curves import DrawingError
from artwork.evaluation import checkSwaps, settingsOf
from artwork.exposure import checkShot
from artwork.library import Library, checkDrawn, namedBy, projectFormat, stylesFile
from landscapes.recipes import Landscape
from people.model import Person
from stage.checking import builtPerson, checkStage
from stage.shots import StageFile


def offered(path, model):
  """What others may ask of a thing by name: while a change keeps all of it, they stand."""
  if isinstance(model, models.Styles):
    return {*(f"styles.{name}" for name in model.styles), *(f"pens.{name}" for name in model.pens),
      *(f"palettes.{name}" for name in model.palettes)}
  if isinstance(model, models.Part):
    return {*((name, control.least, control.most) for name, control in model.controls.items()), *model.points,
      *model.constructions, *(mark.id for mark in model.marks if mark.kind == "part")}
  if isinstance(model, Person):
    return {pose.id for pose in model.poses}
  return {(model.part, *model.set)} if isinstance(model, models.Pose) else set()


class Dependencies:
  def __init__(self):
    self.mark, self.names, self.users = None, {}, {}

  def refresh(self, library):
    """Takes in what changed since this was last asked, everything the first time."""
    changed, self.mark = library.view.changedSince(self.mark)
    if changed is None:
      self.names, self.users = {}, {}
      changed = list(library.view.names())
    for path in changed:
      for named in self.names.pop(path, ()):
        self.users[named].discard(path)
      if library.version(path) is None:
        continue
      try:
        self.names[path] = namedBy(library.model(path))
      except DrawingError:
        # A file broken by hand names nothing until it is mended; whatever is asked of it says what is wrong.
        continue
      for named in self.names[path]:
        self.users.setdefault(named, set()).add(path)

  def usersOf(self, path):
    """Every file that names a thing, itself or by way of others."""
    found, waiting = set(), [path]
    while waiting:
      for user in self.users.get(waiting.pop(), ()):
        if user not in found:
          found.add(user)
          waiting.append(user)
    return sorted(found)

  def check(self, changes, standing, folder):
    before, after = Library(standing, folder), Library(standing, folder, changes)
    self.refresh(before)
    atRisk = {}
    for path, content in changes.items():
      if content is not None:
        self.checkOne(after, path, path)
      old = offered(path, before.model(path)) if before.version(path) is not None else set()
      gone = old - offered(path, after.model(path)) if content is not None else old
      lost = gone if path == stylesFile else {path} if gone or content is None else set()
      for named in lost:
        for user in self.usersOf(named):
          atRisk[user] = path
    for user, path in atRisk.items():
      if changes.get(user, b"") is not None:
        self.checkOne(after, user, path)

  def checkOne(self, library, path, because):
    try:
      model = library.model(path)
      if isinstance(model, models.Marker) and model.format != projectFormat:
        raise DrawingError(f"the project is of format {model.format}, and this server reads and writes format "
          f"{projectFormat} alone")
      if isinstance(model, models.Part):
        checkDrawn(library, path[6:-5])
      elif isinstance(model, models.Sheet):
        if model.ground:
          library.style(model.ground)
        checkDrawn(library, f"sheets.{path[7:-5]}")
      elif isinstance(model, models.Shot):
        checkShot(library, path[6:-5], model)
      elif isinstance(model, models.Fire):
        for tone in model.tones:
          library.style(tone)
        if model.of:
          library.part(model.of)
      elif isinstance(model, models.Pose):
        settingsOf(library, model.part, [path[6:-5]], {})
        checkSwaps(library, model.part, model.swap)
      elif isinstance(model, models.Reference):
        library.mediaPath(model.media)
      elif isinstance(model, Person):
        builtPerson(library, path[7:-5])
      elif isinstance(model, StageFile):
        checkStage(library, path[7:-5], model)
      elif isinstance(model, Landscape):
        for layer in (layer for part in model.parts for mark in part.marks if mark.kind == "drawn" for layer in mark.layers):
          library.outlinesOf(layer)
    except DrawingError as error:
      message = str(error)
      raise Depended(message if message.startswith(path) else f"{path}: {message}", [path]) from error
