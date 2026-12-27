"""Answers about a project's things, short unless the whole is asked for."""
from artwork import models
from artwork.edits import reach, splitAddress
from artwork.library import kinds
from artwork.studio import nameOf


def overview(library, edit):
  parts = {name: library.part(name) for name in library.names("parts")}
  return {"edit": edit, "styles": {name: style.colour for name, style in
    library.model("styles.json").styles.items()},
    "parts": {name: line(part.about, f"{len(part.marks)} marks", f"controls {', '.join(part.controls)}" if part.controls
      else "", f"places {', '.join(library.placedIn(name))}" if library.placedIn(name) else "") for name, part in
      parts.items()},
    **{kind: {name: line(getattr(thing := library.model(f"{kind}/{name}.json"), "about"),
      f"of {thing.part}" if kind == "poses" else "") for name in library.names(kind)} for kind in kinds
      if library.names(kind)}}


def line(*pieces):
  return "; ".join(filter(None, pieces))


def outline(part):
  """A part by its names: what a change to it would be addressed to."""
  result = {"about": part.about, "controls": {name: line(f"{control.least:g}..{control.most:g}, rest {control.rest:g}",
    f"keys {', '.join(control.keys)}" if control.keys else "", control.about) for name, control in
    part.controls.items()}, "points": part.points, "paths": {name: f"{len(path.knots)} knots" + (", closed" if path.closed
    else "") + (f": {', '.join(named)}" if (named := [text.partition("=")[0] for text in path.knots if "=" in text])
    else "") for name, path in part.paths.items()}, "constructions": {name: models.stated(made) for name, made in
    part.constructions.items()}, "marks": [markLine(mark) for mark in part.marks]}
  return {key: value for key, value in result.items() if value}


def markLine(mark):
  if mark.kind == "part":
    return f"{mark.id}: part {mark.part} at {mark.at}"
  where = {"stroke": "along", "fill": "within"}.get(mark.kind)
  return line(f"{mark.id}: {mark.kind} {' '.join(getattr(mark, where)) if where else mark.media[:12]}", mark.style or
    ("unpainted" if where else ""), f"clip {' '.join(mark.clip)}" if mark.clip else "", f"weight {mark.weight:g}"
    if mark.kind == "stroke" and mark.weight != 1 else "", f"when {mark.when}" if mark.when else "")


def readAddress(library, dependencies, address, whole):
  path, steps = splitAddress(address)
  model = library.model(path)
  if steps:
    return reach(model.model_dump(mode="json"), steps, address)
  if path.startswith("parts/") and not whole:
    users = [nameOf(user) for user in dependencies.usersOf(path)]
    return {**outline(model), **({"placedIn": users} if users else {})}
  return models.stated(model)
