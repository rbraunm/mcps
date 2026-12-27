"""Where a shot's picture lies when more than its own transform decides it: a shot it is linked to, a depth and a tilt in
front of a camera, a shutter that is open while things move.

A shot's own transform moves its picture in the timeline's frame (cutLayers.py). A parent is another shot whose transform
then moves that whole plane, and its parent after it, so a hand linked to an arm goes where the arm goes. A shot with a
depth stands that many pixels behind the frame's plane (before it, below 0) and may be tilted about its anchor; the camera
looks at the plane from as far away as the frame is wide. At rest it sees everything exactly as it lies in the frame, near
or far, so a painting parted into layers looks as it was painted until the camera moves: then what is near moves more.

Everything is a 3 by 3 matrix that carries a point of the untransformed frame to a point of the frame as shown; the engine
takes its inverse. The order of the layers stays that of the tracks, whatever their depths."""
import math
from fractions import Fraction
from typing import Self

import numpy
from pydantic import model_validator

from videoEdit import keyframes
from videoEdit.keyframes import Animated, levelsOf
from videoEdit.projectFiles import ProjectError
from videoEdit.strictModel import StrictModel

# How many moments of an open shutter are meaned.
shutterMoments = 32
nearest = 1 / 64
# On how many steps through a shot it is looked up how large its picture is shown.
scaleSamples = 48


class Numbers(StrictModel):
  """Keyframed numbers by their names."""

  @property
  def valueNames(self):
    return tuple(type(self).model_fields)

  def value(self, name):
    if name not in self.valueNames:
      raise ProjectError(f"the values are {list(self.valueNames)}, got {name[:60]!r}")
    return getattr(self, name)

  def setValue(self, name, keyframes):
    self.value(name)
    setattr(self, name, keyframes)


class Depth(Numbers):
  """How far behind the frame's plane a shot stands, in pixels of the frame, and the degrees it is tilted: tiltX over its
  horizontal axis, its top going away, tiltY over its vertical one, its right side going away."""
  away: Animated
  tiltX: Animated
  tiltY: Animated

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    if any(not -65536 <= level <= 1048576 for level in levelsOf(self.away)):
      raise ValueError("a depth is from -65536 to 1048576 pixels behind the frame's plane")
    return self


class Camera(Numbers):
  """Where the camera stands and looks, counted from its rest: moved by x, y and forwards by z pixels, turned by pan (to
  the right), tilt (upwards) and roll (clockwise) degrees, its lens zoom times as long, sharp at the depth focus, and
  blurring what lies far from there to discs of up to aperture pixels."""
  x: Animated
  y: Animated
  z: Animated
  pan: Animated
  tilt: Animated
  roll: Animated
  zoom: Animated
  focus: Animated
  aperture: Animated

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    if any(not Fraction(1, 64) <= level <= 64 for level in levelsOf(self.zoom)):
      raise ValueError("a camera's zoom is from 1/64 to 64")
    if any(not 0 <= level <= 256 for level in levelsOf(self.aperture)):
      raise ValueError("a camera's aperture is from 0 to 256 pixels")
    return self


def cameraAtRest(**given):
  return Camera(**{name: given.get(name, Fraction(1 if name == "zoom" else 0)) for name in Camera.model_fields})


def flatDepth(**given):
  return Depth(**{name: given.get(name, Fraction(0)) for name in Depth.model_fields})


def turn(degrees):
  return math.cos(math.radians(degrees)), math.sin(math.radians(degrees))


def moved(numbers, size):
  """The matrix of a transform (position, scale, rotation, anchor) in a frame of a size, and the point its anchor goes to."""
  positionX, positionY, scale, rotation, anchorX, anchorY = (float(number) for number in numbers[:6])
  cosine, sine = turn(rotation)
  x, y = size[0] / 2 + anchorX, size[1] / 2 + anchorY
  a, b = scale * cosine, scale * sine
  return numpy.array([[a, -b, x + positionX - a * x + b * y], [b, a, y + positionY - b * x - a * y], [0, 0, 1]]), (x, y)


class Space:
  """The places of a timeline's shots on any moment of it, as the layers of cutLayers.py read them."""

  def __init__(self, layers):
    self.layers, self.timeline = layers, layers.timeline
    self.size = (layers.timeline.width, layers.timeline.height)
    self.scales = {}

  def isFree(self, entry):
    """Whether more than its own transform decides where a shot lies."""
    return entry.parent is not None or entry.depth is not None or keyframes.levelsOf(entry.shutter) != [0]

  def own(self, entry, frame):
    from videoEdit.cutLayers import transformValues
    return [keyframes.valueAt(entry.value(name), frame - entry.start) for name in transformValues[:6]]

  def flat(self, entry, frame, seen=()):
    """The matrix of a shot's transform and its parents'."""
    if entry.shot in seen:
      raise ProjectError(f"shot {entry.shot} is linked to itself through shots {list(seen)}")
    matrix, _ = moved(self.own(entry, frame), self.size)
    if entry.parent is not None:
      matrix = self.flat(self.timeline.located(entry.parent)[1], frame, (*seen, entry.shot)) @ matrix
    return matrix

  def placed(self, entry, frame):
    """(the matrix from the untransformed frame to the frame as shown on a moment of the timeline, the distance of the
    shot's anchor from the camera over that at rest of the frame's plane, the camera's numbers there or None)."""
    matrix = self.flat(entry, frame)
    if entry.depth is None:
      return matrix, 1.0, None
    away, tiltX, tiltY = (float(keyframes.valueAt(entry.depth.value(name), frame - entry.start)) for name in entry.depth.valueNames)
    camera = self.timeline.camera
    x, y, z, pan, tilt, roll, zoom, focus, aperture = (0, 0, 0, 0, 0, 0, 1, 0, 0) if camera is None else (
      float(keyframes.valueAt(camera.value(name), frame)) for name in camera.valueNames)
    wide, middle = float(self.size[0]), numpy.array([self.size[0] / 2, self.size[1] / 2])
    anchor = matrix @ [self.size[0] / 2 + float(keyframes.valueAt(entry.value("anchorX"), frame - entry.start)),
      self.size[1] / 2 + float(keyframes.valueAt(entry.value("anchorY"), frame - entry.start)), 1]
    grown = (wide + away) / wide
    if grown <= nearest:
      raise ProjectError(f"shot {entry.shot} stands {-away:g} pixels before the frame's plane, where the camera is or behind it: it "
        f"looks from {self.size[0]} pixels away")
    (cx, sx), (cy, sy) = turn(tiltX), turn(tiltY)
    across, down = grown * numpy.array([cy, 0, sy]), grown * numpy.array([-sx * sy, cx, -sx * cy])
    start = numpy.array([*((anchor[:2] - middle) * grown), away]) - across * anchor[0] - down * anchor[1]
    (cp, sp), (ct, st), (cr, sr) = turn(pan), turn(tilt), turn(roll)
    right = numpy.array([[cp, 0, -sp], [0, 1, 0], [sp, 0, cp]])
    up = numpy.array([[1, 0, 0], [0, ct, st], [0, -st, ct]])
    rolled = numpy.array([[cr, sr, 0], [-sr, cr, 0], [0, 0, 1]])
    seen = rolled @ up @ right @ numpy.stack([across, down, start - numpy.array([x, y, z - wide])], axis=1)
    lens = numpy.array([[wide * zoom, 0, middle[0]], [0, wide * zoom, middle[1]], [0, 0, 1]])
    distance = float((seen @ [anchor[0], anchor[1], 1])[2])
    return lens @ seen @ matrix, distance / wide, (focus - z, aperture)

  def blur(self, entry, frame):
    """The radius of the disc a shot is out of focus by, in pixels of the frame."""
    _, distance, seen = self.placed(entry, frame)
    if seen is None or seen[1] == 0 or distance <= 0:
      return 0.0
    return min(256.0, seen[1] * abs(distance - 1 - seen[0] / self.size[0]) / distance)

  def moments(self, entry, frame):
    """The moments a frame's shutter is open for: the frame's own time where it is shut at once, else shutterMoments
    spread over the share of a frame it stays open, about that time."""
    open = keyframes.valueAt(entry.shutter, frame - entry.start)
    if keyframes.levelsOf(entry.shutter) == [0]:
      return [Fraction(frame)]
    return [frame + open * (Fraction(2 * moment + 1, 2 * shutterMoments) - Fraction(1, 2)) for moment in range(shutterMoments)]

  def unpainted(self, first, end):
    """[(first frame, last frame, the edges of the frame, the shot that ends there)]: where shots stand in depth and no picture
    that is whole covers the frame, so that the camera looks past what is painted."""
    from videoEdit.cutLayers import runsOf
    found = []
    for frame in range(first, end):
      there = [entry for track in self.timeline.tracks for entry in track.entries if entry.start <= frame < entry.end]
      if not any(entry.depth is not None for entry in there):
        found.append(None)
        continue
      short = None
      for entry in there:
        facts = self.layers.shown(entry)
        if facts.isAdjustment or facts.hasAlpha or entry.masks or self.layers.blend(entry) != "normal" or keyframes.valueAt(entry.opacity, frame - entry.start) != 1:
          continue
        width, height, left, top = facts.box
        back = numpy.linalg.inv(self.placed(entry, frame)[0]) @ numpy.array([[0, self.size[0], 0, self.size[0]], [0, 0, self.size[1], self.size[1]], [1, 1, 1, 1]])
        x, y = back[0] / back[2], back[1] / back[2]
        isIn = (back[2] > 0) & (x > left - 1) & (x < left + width + 1) & (y > top - 1) & (y < top + height + 1)
        if isIn.all():
          short = None
          break
        short = short or (tuple(side for side, corners in (("left", (0, 2)), ("right", (1, 3)), ("top", (0, 1)), ("bottom", (2, 3))) if not isIn[list(corners)].any())
          or ("a corner",), entry.shot)
      found.append(short)
    return [(start, stop - 1, *held) for start, stop, held in runsOf(found, first) if held is not None]

  def scale(self, entry):
    """How many times larger than it lies in the frame a shot's picture is drawn before it is placed: as large as any of
    its frames shows it, at most 8 times and at least once."""
    if entry.shot not in self.scales:
      box = self.layers.shown(entry).box
      corners = [(box[2] + box[0] * across, box[3] + box[1] * down) for across in (0, 0.5, 1) for down in (0, 0.5, 1)]
      largest = 1.0
      first, end = self.layers.span(entry)
      for frame in sorted({first + (end - 1 - first) * place // scaleSamples for place in range(scaleSamples + 1)}):
        matrix = self.placed(entry, frame)[0]
        for x, y in corners:
          u, v, w = matrix @ [x, y, 1]
          if w > nearest:
            slopes = (matrix[:2, :2] - numpy.outer([u / w, v / w], matrix[2, :2])) / w
            largest = max(largest, math.sqrt(abs(numpy.linalg.det(slopes))))
      self.scales[entry.shot] = min(8.0, math.ceil(largest * 64) / 64)
    return self.scales[entry.shot]
