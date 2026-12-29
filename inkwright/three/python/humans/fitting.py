import numpy
from . import drawnFace, faceMoves, landmarks

restraint = 0.02
# Rows that end up on the eyeball or the skin, wherever their depth says.
seen = {name: (1.0, 0.0, 1.0) for name in ("eyeUpper", "eyeLower", "browUpper", "browLower")}
skullShare = 0.4
eyeShare = 2.0


def fit(who, shared, measured):
  """The head slider values that bring a person's drawn head closest to the points measured on drawings of them, and per point how far off it stays, in half eye distances. A large rest means that a slider is missing."""
  drawn = drawnFace.readHead(who.drawnHead)
  unit = drawn["unit"]
  undrawn = [shared.head(shared.macroHead(base, race)).places for base, race in ((who.base, who.race), (drawn["base"], drawn["race"]))]
  ownBuild = {recipe[0][0]: (undrawn[0][index] - undrawn[1][index]) / unit for index, recipe in enumerate(shared.anchors.recipes) if len(recipe) == 1}
  names = [name for name in measured if name in drawn["points"]]
  if len(names) != len(measured):
    raise KeyError(f"the measured points {sorted(set(measured) - set(names))} are not points of the drawn head")
  targets, columns, weights = [], [], []
  moves = {slider: faceMoves.moveOf(slider, drawn["points"]) for slider in faceMoves.moves}
  for name in names:
    plain = numpy.atleast_2d(drawn["points"][name] + ownBuild.get(name, 0.0))
    wanted = numpy.atleast_2d(numpy.array(measured[name], dtype=float))
    share = skullShare if landmarks.names.get(name) == "skull" else eyeShare if name in ("eyeUpper", "eyeLower") else 1.0
    weights.append((numpy.array(seen.get(name, (1.0, 1.0, 1.0))) * share * numpy.ones((len(plain), 1)) / numpy.sqrt(len(plain))).ravel())
    targets.append((wanted - plain).ravel())
    columns.append(numpy.stack([numpy.atleast_2d(moves[slider].get(name, numpy.zeros_like(plain))).ravel() for slider in faceMoves.moves], axis=1))
  target, matrix, weight = numpy.concatenate(targets), numpy.concatenate(columns), numpy.concatenate(weights)
  values = bounded(matrix * weight[:, None], target * weight)
  rest = target - matrix @ values
  rests, start = {}, 0
  for name, wanted in zip(names, targets):
    part = rest[start:start + len(wanted)].reshape(-1, 3) * numpy.array(seen.get(name, (1.0, 1.0, 1.0)))
    rests[name] = part[numpy.abs(part).max(axis=1).argmax()]
    start += len(wanted)
  return dict(zip(faceMoves.moves, values)), rests


def bounded(matrix, target):
  """The least squares answer within the sliders' reach, held slightly toward 0."""
  count = matrix.shape[1]
  values = numpy.zeros(count)
  free = numpy.ones(count, dtype=bool)
  while True:
    left = target - matrix[:, ~free] @ values[~free]
    own = matrix[:, free]
    values[free] = numpy.linalg.solve(own.T @ own + restraint ** 2 * numpy.eye(own.shape[1]), own.T @ left)
    beyond = numpy.abs(values) > faceMoves.reach
    if not beyond.any():
      return values
    values[beyond] = numpy.sign(values[beyond]) * faceMoves.reach
    free &= ~beyond
