"""Edges of light on the columns of a shot: a band of a light's colour along what a column shows, where that ends toward the light."""
import dataclasses

import numpy

from artwork.painting import painted


@dataclasses.dataclass(frozen=True)
class EdgeOfLight:
  """An edge of light in the pixels of a picture: at is its light's place, or toward the way to a light without one; reach
  and soft say how it fades with its light, width how far in from the outline it lies."""
  colour: numpy.ndarray
  strength: float
  at: tuple | None
  toward: tuple | None
  reach: float
  soft: float
  width: float


def edged(picture, edges):
  """A column's picture with its edges of light on it: where the column is there and, a width nearer the light, is not."""
  alpha = picture[..., 3]
  there = numpy.argwhere(alpha > 0)
  if not len(there):
    return picture
  (top, left), (bottom, right) = there.min(axis=0), there.max(axis=0) + 1
  down, across = numpy.mgrid[top:bottom, left:right].astype(numpy.float32)
  region = picture[top:bottom, left:right]
  for edge in edges:
    if edge.at is None:
      wayAcross, wayDown = numpy.array(edge.toward) / numpy.hypot(*edge.toward)
      share = 1.0
    else:
      away = numpy.maximum(numpy.hypot(edge.at[0] - across, edge.at[1] - down), 1e-6)
      wayAcross, wayDown = (edge.at[0] - across) / away, (edge.at[1] - down) / away
      share = ((1 - away / edge.reach) / edge.soft).clip(0, 1)
      share = share * share * (3 - 2 * share)
    nearerAcross = numpy.rint(across + wayAcross * edge.width).astype(int)
    nearerDown = numpy.rint(down + wayDown * edge.width).astype(int)
    within = (nearerAcross >= 0) & (nearerAcross < alpha.shape[1]) & (nearerDown >= 0) & (nearerDown < alpha.shape[0])
    beyond = numpy.where(within, alpha[nearerDown.clip(0, alpha.shape[0] - 1), nearerAcross.clip(0, alpha.shape[1] - 1)], 0)
    lit = ((1 - beyond) * share * edge.strength)[..., None]
    region[..., :3] = region[..., :3] * (1 - lit) + edge.colour * region[..., 3:] * lit
  return picture


def columnsPicture(library, state, window, only=None, ground=None):
  """The columns of a frame, or only some, over one another, on a ground or clear. One with an edge of light is painted by
  itself, so that the edge lies along what it alone shows."""
  tolerance = 0.05 / window.scale
  shown = [column for column, _ in state.columns if only is None or column.id in only]
  if not any(column.edges for column in shown):
    return painted(state.shapes(tolerance, only), library, window, ground)
  pictures, run = [painted([], library, window, ground)], []
  for column in shown:
    if column.edges:
      pictures += [painted(state.shapes(tolerance, run), library, window)] if run else []
      pictures.append(edged(painted(state.shapes(tolerance, [column.id]), library, window), state.edgesOf(column, window)))
      run = []
    else:
      run.append(column.id)
  pictures += [painted(state.shapes(tolerance, run), library, window)] if run else []
  whole = pictures[0]
  for picture in pictures[1:]:
    whole = whole * (1 - picture[..., 3:]) + picture
  return whole
