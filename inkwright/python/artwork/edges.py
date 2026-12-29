"""What the lights of a shot's landscape do to its columns: an edge of a light's colour along what a column shows, where that ends
toward the light, and the shadow the column throws on the ground away from it."""
import dataclasses

import cv2
import numpy

from artwork import raster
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


@dataclasses.dataclass(frozen=True)
class ShadowOnGround:
  """A column's shadow in the pixels of a picture: feet is the row it stands on, across and down how far a pixel of the
  column lies from there for each row it stands above it."""
  feet: float
  across: float
  down: float
  opacity: float
  soft: float


def shadowOf(picture, shadow):
  """The shadow of a column's picture: dark where the column, laid down from its feet, lies."""
  height, width = picture.shape[:2]
  laid = cv2.warpAffine(numpy.ascontiguousarray(picture[..., 3]), numpy.float32([[1, -shadow.across, shadow.across * shadow.feet], [0, -shadow.down,
    (1 + shadow.down) * shadow.feet]]), (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
  thrown = numpy.zeros_like(picture)
  thrown[..., 3] = (raster.softened(laid, shadow.soft) if shadow.soft > 0.3 else laid) * shadow.opacity
  return thrown


# How many widths toward its light an edge looks for the column itself standing in the light's way.
shadedWithin = 8


def edged(picture, edges):
  """A column's picture with its edges of light on it: where the column is there and, nearer the light, is not; what of
  itself stands in the light's way within a few widths keeps the edge off."""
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
    beyond = numpy.zeros_like(across)
    for widths in range(1, shadedWithin + 1):
      nearerAcross = numpy.rint(across + wayAcross * edge.width * widths).astype(int)
      nearerDown = numpy.rint(down + wayDown * edge.width * widths).astype(int)
      within = (nearerAcross >= 0) & (nearerAcross < alpha.shape[1]) & (nearerDown >= 0) & (nearerDown < alpha.shape[0])
      beyond = numpy.maximum(beyond, numpy.where(within, alpha[nearerDown.clip(0, alpha.shape[0] - 1), nearerAcross.clip(0, alpha.shape[1] - 1)], 0))
    lit = ((1 - beyond) * share * edge.strength)[..., None]
    region[..., :3] = region[..., :3] * (1 - lit) + edge.colour * region[..., 3:] * lit
  return picture


def columnsPicture(library, state, window, only=None, ground=None):
  """The columns of a frame, or only some, over one another, on a ground or clear. One with an edge of light is painted by
  itself, so that the edge lies along what it alone shows; so is one that throws a shadow, which lies under it."""
  tolerance = 0.05 / window.scale
  shown = [(index, column) for index, (column, _) in enumerate(state.columns) if only is None or column.id in only]
  if not any(column.edges or column.shadows for _, column in shown):
    return painted(state.shapes(tolerance, only), library, window, ground)
  pictures, run = [painted([], library, window, ground)], []
  for index, column in shown:
    if column.edges or column.shadows:
      pictures += [painted(state.shapes(tolerance, run), library, window)] if run else []
      own = painted(state.shapes(tolerance, [column.id]), library, window)
      pictures += [shadowOf(own, shadow) for shadow in state.shadowsOf(index, window)]
      pictures.append(edged(own, state.edgesOf(column, window)))
      run = []
    else:
      run.append(column.id)
  pictures += [painted(state.shapes(tolerance, run), library, window)] if run else []
  whole = pictures[0]
  for picture in pictures[1:]:
    whole = whole * (1 - picture[..., 3:]) + picture
  return whole
