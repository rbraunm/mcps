"""One person on his way to be another: every number between the two, what cannot be between changes at half."""
import numpy
from pydantic import BaseModel

from artwork.models import colourPattern


def mixed(first, second, share):
  """Between two values of the same kind."""
  if share <= 0 or first == second:
    return first
  if share >= 1:
    return second
  if isinstance(first, BaseModel) and type(first) is type(second):
    return first.model_copy(update={name: mixed(getattr(first, name), getattr(second, name), share) for name in type(first).model_fields})
  if isinstance(first, bool) or isinstance(second, bool) or first is None or second is None:
    return first if share < 0.5 else second
  if isinstance(first, (int, float)) and isinstance(second, (int, float)):
    return first + (second - first) * share
  if isinstance(first, str) and isinstance(second, str) and colourPattern.match(first) and colourPattern.match(second):
    ends = (numpy.array([int(text[start:start + 2], 16) for start in (1, 3, 5)]) for text in (first, second))
    return "#" + "".join(f"{round(value):02x}" for value in mixedNumbers(*ends, share))
  if isinstance(first, (list, tuple)) and isinstance(second, (list, tuple)):
    if len(first) == len(second):
      return type(first)(mixed(one, other, share) for one, other in zip(first, second))
    if isProfile(first) and isProfile(second):
      return profiled(first, second, share)
  return first if share < 0.5 else second


def isProfile(rows):
  return bool(rows) and all(isinstance(row, (list, tuple)) and all(isinstance(value, (int, float)) for value in row) for row in rows)


def mixedNumbers(first, second, share):
  return first + (second - first) * share


def profiled(first, second, share):
  """Two profiles that are told at different places along the way."""
  one, other = numpy.array(first, float), numpy.array(second, float)
  places = numpy.unique(numpy.concatenate([one[:, 0], other[:, 0]]))
  at = lambda rows: numpy.column_stack([numpy.interp(places, rows[:, 0], rows[:, column]) for column in range(1, rows.shape[1])])
  return [(float(place), *map(float, row)) for place, row in zip(places, mixedNumbers(at(one), at(other), share))]


def become(first, second, share):
  """The person between two; the new colour of his hair comes from the roots, his poses and what is drawn of him stay his own."""
  person = mixed(first, second, share)
  look = person.look
  if 0 < share < 1 and first.look.hair and second.look.hair:
    root, end = min(1, share * 1.7), max(0, share * 1.7 - 0.7)
    ends = [each.look.hair.tips or each.look.hair.colour for each in (first, second)]
    look = look.model_copy(update={"hair": look.hair.model_copy(update={"colour": mixed(first.look.hair.colour, second.look.hair.colour, root), "tips": mixed(*ends, end)})})
  return person.model_copy(update={"look": look, "about": first.about, "poses": first.poses, "drawn": first.drawn, "hung": first.hung})
