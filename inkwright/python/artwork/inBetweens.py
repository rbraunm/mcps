"""A drawing between two others, as a drawing of its own: lines of one name pass from one to the other knot by knot, held
together where the artist gave knots of both the same name; what only one of them has comes from the nearer."""
import numpy

from artwork.curves import DrawingError, parseKnot, parsePlace

placeFields, blendedFields = ("at",), ("scale", "stretch", "turn", "unitsPerPixel", "weight", "opacity", "soft")


def written(place):
  return f"{round(float(place[0]), 2) + 0:g},{round(float(place[1]), 2) + 0:g}"


def mixed(first, second, share):
  return first * (1 - share) + second * share


class Course:
  """A path's knots with where along its line each stands, from the first shared knot round if it is closed."""

  def __init__(self, evaluation, name):
    self.path, self.line = evaluation.part.paths[name], evaluation.line(name)
    self.knots = [parseKnot(text) for text in self.path.knots]
    places = [evaluation.resolve(knot.place) for knot in self.knots]
    self.stands = []
    for index, place in enumerate(places):
      after = self.stands[-1] if self.stands else 0.0
      near = numpy.hypot(*(self.line.points - place).T)
      near[self.line.shares < after] = numpy.inf
      self.stands.append(0.0 if index == 0 else float(self.line.shares[int(near.argmin())]))
    if not self.path.closed:
      self.stands[-1] = 1.0
    self.named = {knot.name: stand for knot, stand in zip(self.knots, self.stands) if knot.name}

  def at(self, stand):
    return self.line.at(stand % 1.0 if stand != 1.0 or self.path.closed else 1.0)

  def between(self, start, end):
    """The knots strictly between two places, as shares of the way with name and whether each is a corner."""
    found = []
    for knot, stand in zip(self.knots, self.stands):
      for turn in (0, 1) if self.path.closed else (0,):
        if start + 1e-6 < stand + turn < end - 1e-6:
          found.append(((stand + turn - start) / (end - start), knot.name, knot.corner, knot is self.knots[0]))
    return sorted(found, key=lambda knot: knot[0])


def pathBetween(first, second, share):
  if first.path.closed != second.path.closed:
    raise DrawingError("one is closed and the other open")
  shared = [knot.name for knot in first.knots if knot.name in second.named]
  order = [second.named[name] for name in shared]
  closed = first.path.closed
  if closed and shared:
    turnAt = order.index(min(order))
    if order[turnAt:] + order[:turnAt] != sorted(order):
      raise DrawingError(f"the knots they share do not follow one another in the same order: {', '.join(shared)}")
    order = [stand if index >= turnAt else stand - 1 for index, stand in enumerate(order)]
  elif order != sorted(order):
    raise DrawingError(f"the knots they share do not follow one another in the same order: {', '.join(shared)}")
  stops = list(zip([first.named[name] for name in shared], order, shared))
  if closed:
    stops = stops or [(0.0, 0.0, None)]
    stops.append((stops[0][0] + 1, stops[0][1] + 1, None))
  else:
    if not stops or stops[0][0] > 0 or stops[0][1] > 0:
      stops.insert(0, (0.0, 0.0, first.knots[0].name))
    if stops[-1][0] < 1 or stops[-1][1] < 1:
      stops.append((1.0, 1.0, first.knots[-1].name))
  corners = {knot.name: knot.corner for course in ((first, second) if share > 0.5 else (second, first))
    for knot in course.knots if knot.name}
  knots = []
  for (a, b, name), (nextA, nextB, _) in zip(stops, stops[1:]):
    place = mixed(first.at(a), second.at(b), share)
    begin = (first if share < 0.5 else second).stands[0] == (a if share < 0.5 else b) % 1
    knots.append((name, place, corners.get(name, not closed and not knots), begin))
    # The marks come from the nearer of the two and may name its knots.
    for way, own, corner, isFirst in first.between(a, nextA) if share < 0.5 else second.between(b, nextB):
      knots.append((own, mixed(first.at(a + way * (nextA - a)), second.at(b + way * (nextB - b)), share), corner, isFirst))
  if not closed:
    knots.append((stops[-1][2], mixed(first.at(1.0), second.at(1.0), share), True, False))
  if closed:
    # It begins where the nearer one does, so that a piece of it between two names runs the same way as there.
    begins = next(index for index, (_, _, _, isFirst) in enumerate(knots) if isFirst)
    knots = knots[begins:] + knots[:begins]
  texts = [f"{name}={written(place)}" if name else written(place) for name, place, *_ in knots]
  return {"knots": [text + ("!" if corner else "") for text, (_, _, corner, _) in zip(texts, knots)], "closed": closed, "tension": mixed(first.path.tension,
    second.path.tension, share)}


def partBetween(first, second, share):
  """The part at a share of the way between two evaluated ones, as its file would hold it."""
  near, far = (first, second) if share < 0.5 else (second, first)
  part = near.part.model_dump(mode="json")
  part["controls"], part["about"] = {}, f"between {first.partName} and {second.partName}, at {share:g}"
  for name in part["points"]:
    if name in far.part.points:
      part["points"][name] = written(mixed(first.landmark(name), second.landmark(name), share))
  for name in part["paths"]:
    if name in far.part.paths:
      try:
        part["paths"][name] = pathBetween(Course(first, name), Course(second, name), share)
      except DrawingError as error:
        raise DrawingError(f"the path {name} of {first.partName} and {second.partName}: {error}") from error
  others = {mark.id: mark for mark in far.part.marks}
  for mark in part["marks"]:
    other = others.get(mark["id"])
    if other is None or other.kind != mark["kind"] or mark["kind"] == "part" and other.part != mark["part"]:
      continue
    blend(mark, other.model_dump(mode="json"), near, far, share if near is first else 1 - share)
  for name, made in part["constructions"].items():
    other = far.part.constructions.get(name)
    if other is not None and other.kind == made["kind"]:
      blend(made, other.model_dump(mode="json"), near, far, share if near is first else 1 - share)
  return part


def blend(mine, other, near, far, share):
  for field in mine:
    if field in placeFields:
      place = parsePlace(mine[field])
      if place.line is None:
        mine[field] = written(mixed(near.resolve(place), far.resolve(parsePlace(other[field])), share))
    elif field in blendedFields or "kind" in mine and mine["kind"] in ("ellipse", "blade") and isinstance(mine[field],
        (int, float)) and not isinstance(mine[field], bool):
      mine[field] = mixed(mine[field], other[field], share)
    elif field == "widths" and len(mine[field]) == len(other[field]):
      mine[field] = [[mixed(a, c, share), mixed(b, d, share)] for (a, b), (c, d) in zip(mine[field], other[field])]
    elif field == "set":
      mine[field] = {name: mixed(value, other[field].get(name, value), share) for name, value in mine[field].items()}
