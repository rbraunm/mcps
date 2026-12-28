"""Answers about a project's things, short unless the whole is asked for."""
import numpy

from artwork import models
from artwork.curves import DrawingError
from artwork.edits import reach, splitAddress
from artwork.library import kinds
from artwork.studio import nameOf


def overview(library, edit, like):
  """How many things of each kind there are, and those whose name holds like with a line each; of a kind of at most few things all, without like."""
  held = library.model("styles.json")
  names = {"styles": list(held.styles), "pens": list(held.pens), "palettes": list(held.palettes), "parts": library.names("parts"),
    **{kind: library.names(kind) for kind in kinds}}
  found = {kind: [name for name in there if like.lower() in name.lower()] if like else there if len(there) <= fewThings else None for kind, there in names.items()}
  said = lambda kind, name: held.styles[name].colour if kind == "styles" else "" if kind in ("pens", "palettes") else thingLine(library, kind, name)
  return {"edit": edit, "counts": {kind: len(there) for kind, there in names.items() if there},
    **{kind: {name: said(kind, name) for name in there} for kind, there in found.items() if there},
    **({} if like else {"notListed": f"{', '.join(kind for kind, there in found.items() if there is None)}: more than {fewThings} each; name them with like, a part of their names"}
      if any(there is None for there in found.values()) else {})}


def thingLine(library, kind, name):
  if kind == "parts":
    part = library.part(name)
    return line(part.about, f"{len(part.marks)} marks", f"controls {', '.join(part.controls)}" if part.controls else "",
      f"places {', '.join(library.placedIn(name))}" if library.placedIn(name) else "")
  thing = library.model(f"{kind}/{name}.json")
  return line(getattr(thing, "about", ""), f"of {thing.part}" if kind == "poses" else "")


fewThings = 40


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


def landscapeOutline(landscape):
  return {"about": landscape.about, "frame": landscape.frame, "wind": models.stated(landscape.wind), "palette": {name: colour if
    isinstance(colour, str) else f"wash of {len(colour.rows)} rows" for name, colour in landscape.palette.items()}, "parts":
    {part.id: line(part.about, f"depth {part.depth}", *(f"{mark.id}: {mark.kind} {getattr(mark, 'colour', '')}".strip() + (" hidden" if
    mark.hidden else "") for mark in part.marks)) for part in landscape.parts}}


def markLine(mark):
  if mark.kind == "part":
    return f"{mark.id}: part {mark.part} at {mark.at}"
  where = {"stroke": "along", "fill": "within"}.get(mark.kind)
  return line(f"{mark.id}: {mark.kind} {' '.join(getattr(mark, where)) if where else mark.media[:12]}", mark.style or
    ("unpainted" if where else ""), f"clip {' '.join(mark.clip)}" if mark.clip else "", f"weight {mark.weight:g}"
    if mark.kind == "stroke" and mark.weight != 1 else "", f"when {mark.when}" if mark.when else "")


def colourAt(library, name, place):
  """The colour of a reference about a place in units: the middle one of five by five pixels."""
  reference = library.reference(name)
  try:
    across, down = (int(float(value) * reference.pixelsPerUnit + origin) for value, origin in zip(place.split(","),
      reference.origin, strict=True))
  except ValueError:
    raise DrawingError(f"a colour is asked for as references.{name}@x,y in units, got {place!r}") from None
  width, height = reference.size
  if not 0 <= across < width or not 0 <= down < height:
    raise DrawingError(f"{place} lies outside the reference {name}")
  picture = library.mediaPicture(reference.media)[max(down - 2, 0):down + 3, max(across - 2, 0):across + 3, :3]
  return "#" + "".join(f"{round(float(value) * 255):02x}" for value in numpy.median(picture.reshape(-1, 3), axis=0))


def readAddress(library, dependencies, address, whole):
  if address.startswith("references.") and "@" in address:
    return colourAt(library, *address.removeprefix("references.").split("@", 1))
  path, steps = splitAddress(address)
  model = library.model(path)
  if steps:
    return reach(model.model_dump(mode="json"), steps, address)
  if path.startswith("parts/") and not whole:
    users = [nameOf(user) for user in dependencies.usersOf(path)]
    return {**outline(model), **({"placedIn": users} if users else {})}
  if path.startswith("landscapes/") and not whole:
    return landscapeOutline(model)
  return models.stated(model)
