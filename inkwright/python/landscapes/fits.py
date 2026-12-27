"""The strokes fitted for a mark, worked out once: kept in the project's cache folder by all that decides them."""
import hashlib
import json
import os

import cv2
import numpy

from artwork.curves import DrawingError
from landscapes import fittedStrokes

cacheFolder = "cache"
fitVersion = 1


def fittedTo(library, mark, outline):
  """(points, radii, colours, the colour of the whole) of a fitted mark, in the landscape's units."""
  if library is None:
    raise DrawingError(f"{mark.id} is fitted to a reference, and this landscape is painted without its project")
  reference = library.reference(mark.reference)
  said = [fitVersion, reference.media, reference.model_dump(mode="json"), mark.outline, mark.curved, mark.coarse, mark.fine, mark.care, mark.seed]
  path = os.path.join(library.folder, cacheFolder, hashlib.sha256(json.dumps(said).encode()).hexdigest()[:32] + ".npz")
  if not os.path.exists(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + f".{os.getpid()}", "wb") as file:
      numpy.savez_compressed(file, *(part.astype(numpy.float32) for part in worked(library, reference, mark, outline)))
    os.replace(path + f".{os.getpid()}", path)
  with numpy.load(path) as held:
    return tuple(held[f"arr_{index}"].astype(float) for index in range(4))


def worked(library, reference, mark, outline):
  picture = library.mediaPicture(reference.media)[..., :3]
  height, width = picture.shape[:2]
  there = reference.pixelsOf(outline)
  low = numpy.maximum(numpy.floor(there.min(axis=0)).astype(int) - 2, 0)
  high = numpy.minimum(numpy.ceil(there.max(axis=0)).astype(int) + 2, [width, height])
  if (high - low).min() < 8:
    raise DrawingError(f"{mark.id}: its outline lies outside the reference {mark.reference}")
  piece = numpy.ascontiguousarray(picture[low[1]:high[1], low[0]:high[0]])
  inside = numpy.zeros(piece.shape[:2], numpy.uint8)
  cv2.fillPoly(inside, [numpy.round((there - low) * 16).astype(numpy.int32)], 1, shift=4)
  units = reference.pixelsPerUnit
  points, radii, colours = fittedStrokes.fittedStrokes(piece, inside > 0, mark.coarse * units, mark.fine * units, mark.care, mark.seed)
  return reference.unitsOf(points.reshape(-1, 2) + low).reshape(points.shape), radii / units, colours, piece[inside > 0].mean(axis=0)
