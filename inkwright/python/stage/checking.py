"""Whether a stage can be played as far as its project knows: who is in it, his poses, whom and what its words name."""
from artwork.curves import DrawingError
from people.posing import bodyIn, builtAs
from people.solving import facings
from stage.model import bodyPlaces, everyone, everyoneMissing, requireLook
from stage.shots import momentsOf, readCues, stageOf

markPlaces = ("chest", "head", "eyes", "facing")


def builtPerson(library, name):
  person = library.person(name)
  return person if person.built is None else builtAs(person, builtPerson(library, person.built))


def checkStage(library, name, model):
  where = f"stages/{name}.json"
  stage, around = stageOf(model.root, momentsOf(readCues(library.folder).shots.get(name)), where)
  if library.version(f"people/{everyone}.json") is None:
    raise DrawingError(f"{where}: {everyoneMissing}")
  called = [one.called for one in stage.people]
  if len(set(called)) != len(called):
    raise DrawingError(f"{where}: two people have the same name: give one of them an id")
  known = library.person(everyone)
  for one in stage.people:
    person, first = builtPerson(library, one.who), min(one.does, key=lambda does: does.at)
    for who in [one.who, *(each.who for each in one.becomes)]:
      requireLook(who, builtPerson(library, who))
    for pose in dict.fromkeys(["stand"] * (first.at > 0 or first.pose is None) + [does.pose for does in one.does if does.pose]):
      bodyIn(person, known, one.who, pose)
  strangers = sorted(set(around.heads) - set(called))
  if strangers:
    raise DrawingError(f"{where}: heads: {', '.join(strangers)} is not in this shot; there are {', '.join(called)}")
  things = {thing.id or thing.what for thing in around.things}
  hasPlace = around.place is not None or bool(around.places)
  for field, said in wordsOf(stage, around):
    owner, _, part = said.partition("+")[0].partition(".")
    if field.endswith(".faces"):
      if said not in facings and owner not in called:
        raise DrawingError(f"{where}: {field} is {said!r}, which is neither {', '.join(facings)} nor somebody here: {', '.join(called)}")
    elif owner in called or owner in things:
      places = bodyPlaces if owner in called else markPlaces
      if part and part not in places:
        raise DrawingError(f"{where}: {field} is {said!r}; of {owner} there are {', '.join(places)}")
    elif not hasPlace:
      # With a place the word may name one of its marks, which only the playing knows.
      raise DrawingError(f"{where}: {field} is {said!r}, and there is no {owner} here; there are {', '.join([*called, *sorted(things)])}")


def wordsOf(stage, around):
  """Every word that names somebody or a place of the stage, and where it stands."""
  for one in stage.people:
    if isinstance(one.faces, str):
      yield f"people.{one.called}.faces", one.faces
    for does in one.does:
      at = f"people.{one.called}.does.@{does.at:g}"
      yield from ((f"{at}.{field}", value) for field, value in (("faces", does.faces), ("looks", does.looks)) if isinstance(value, str))
      yield from ((f"{at}.hands.{side}", value) for side, value in (does.hands or {}).items() if isinstance(value, str))
  for key in stage.eye:
    for name in [key.on] if isinstance(key.on, str) else key.on if isinstance(key.on, list) else []:
      yield f"eye.@{key.at:g}.on", name
  for thing in [*stage.things, *around.things]:
    for field in ("at", "to", "flies"):
      if isinstance(value := getattr(thing, field, None), str):
        yield f"things.{thing.id or thing.what}.{field}", value
