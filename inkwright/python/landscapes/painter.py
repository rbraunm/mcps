"""A landscape as pictures: what its file says made into shapes once, then painted for any frame and camera."""
import dataclasses
import math

import cv2
import numpy
from scipy.interpolate import PchipInterpolator

from artwork.curves import DrawingError
from landscapes import paintRaster
from landscapes.fits import fittedTo
from landscapes.rules import Builder, rgbOf
from landscapes.shapes import Camera, graded, placed

washSide = 33


@dataclasses.dataclass
class Frame:
  """The shapes of one frame in pixels, as paintRaster takes them."""
  points: numpy.ndarray
  starts: numpy.ndarray
  boxes: numpy.ndarray
  colours: numpy.ndarray
  backs: numpy.ndarray
  planes: numpy.ndarray
  washes: numpy.ndarray
  washMix: numpy.ndarray
  washBoxes: numpy.ndarray
  fields: numpy.ndarray
  paperTone: numpy.ndarray
  brushTone: numpy.ndarray
  brushTurns: numpy.ndarray
  brushSizes: numpy.ndarray
  clips: numpy.ndarray
  paperSize: float = 1.0

  def smaller(self, run, times):
    """A run of consecutive shapes alone, as they are in a picture so many times smaller."""
    first, last = run[0], run[-1] + 1
    begin, end = self.starts[first], self.starts[last]
    own = {name: getattr(self, name)[first:last] for name in ("colours", "washes", "washMix", "paperTone", "brushTone",
      "brushTurns", "brushSizes", "clips")}
    return dataclasses.replace(self, points=self.points[begin:end] / times, starts=self.starts[first:last + 1] - begin,
      boxes=self.boxes[first:last] / times, backs=self.backs[first:last] * [times, times, 1, times, times, 1], **own)


class Painter:
  def __init__(self, landscape, library=None):
    self.landscape = landscape
    built = Builder(landscape, lambda mark, outline: fittedTo(library, mark, outline))
    self.shapes, self.middle, self.clipOutlines = built.shapes.finished(), built.middle, built.clipOutlines
    washes = [landscape.palette[name] for name, _ in built.washes]
    self.washBoxes = numpy.array([wash.box for wash in washes], float).reshape(-1, 4)
    self.fields = numpy.array([field if grade is None else graded(field, grade) for field, (_, grade) in
      zip(map(washField, washes), built.washes)], numpy.float32).reshape(-1, washSide, washSide, 3)
    ends = numpy.flatnonzero(numpy.diff(self.shapes.groups)) + 1
    self.runs = numpy.split(numpy.arange(len(self.shapes)), ends)

  def runsOf(self, parts, magnification):
    """The runs of some parts, or of all, drawn for a magnification, each with its group."""
    known = [part.id for part in self.landscape.parts]
    if parts is not None and set(parts) - set(known):
      raise DrawingError(f"the landscape has no part {', '.join(sorted(set(parts) - set(known)))}; it has {', '.join(known)}")
    groups = [(run, self.shapes.groupList[self.shapes.groups[run[0]]]) for run in self.runs]
    return [(run, group) for run, group in groups if (parts is None or group.part in parts) and (group.magnified is None or
      group.magnified[0] <= magnification < group.magnified[1])]

  def frame(self, number, camera, scale, offset, rate, size):
    shapes, wind = self.shapes, self.landscape.wind
    count = len(shapes)
    points, boxes = numpy.empty_like(shapes.points), numpy.empty((count, 4))
    colours, backs = numpy.empty((count, 4)), numpy.empty((count, 6))
    paper = paintRaster.paperTexture()
    stated = (camera.aside, camera.rise, camera.forward, self.middle[0] if camera.x is None else camera.x, self.middle[1] if
      camera.y is None else camera.y, camera.zoom, math.radians(camera.turn))

    def place(first):
      placed(shapes.points, shapes.starts, shapes.lifts, shapes.leafLifts, shapes.roots, shapes.swings, shapes.lags,
        shapes.leafRoots, shapes.leafSwings, shapes.phases, shapes.steps, shapes.drifts, shapes.blinks, shapes.flickers, shapes.stirs, shapes.planesOfDepth, shapes.colours,
        shapes.sheens, shapes.sheenShare, self.middle, stated, number, float(rate), (wind.strength, float(wind.speed),
        float(wind.gustLength)), paper, first, min(first + 4000, count), points, colours, boxes, backs, scale, offset)
    list(paintRaster.pool.map(place, range(0, count, 4000)))
    return Frame(points, shapes.starts, boxes, colours, backs, self.clipPlanes(number, stated, scale, offset, rate, size), shapes.washes, shapes.washMix,
      self.washBoxes, self.fields, shapes.paperTone, shapes.brushTone, shapes.brushTurns, shapes.brushSizes, shapes.clips)

  def clipPlanes(self, number, camera, scale, offset, rate, size):
    planes = numpy.zeros((max(1, len(self.clipOutlines)), size[1], size[0]), numpy.float32)
    aside, rise, forward, lookX, lookY, zoom, turn = camera
    turning = numpy.array([[math.cos(turn), math.sin(turn)], [-math.sin(turn), math.cos(turn)]])

    def fill(clip):
      outlines, depth, drift = self.clipOutlines[clip]
      for outline in outlines:
        near = (depth[0] + outline @ depth[1:])[:, None]
        points = (outline + numpy.array(drift) * number / rate - self.middle - near * [aside, rise]) / (1 - forward * near)
        points = (points + self.middle - [lookX, lookY]) * zoom
        paintRaster.fillCover(points @ turning * scale + offset, planes[clip])
    list(paintRaster.pool.map(fill, range(len(self.clipOutlines))))
    return planes

  def painted(self, window, number=0, camera=Camera(), rate=24, parts=None, soft=None, magnification=1.0):
    """What a window of the frame shows, as colours multiplied by their alpha: all parts or some. soft (a part, how
    softly) puts the parts up to that one out of focus; magnification is how many times larger the picture is taken than
    it was painted: its paper is not, and things drawn for that size stand in for others."""
    size, scale = window.pixels(), window.scale
    offset = (self.middle - window.origin) * scale
    shapes = self.frame(number, camera, scale, offset, rate, size)
    shapes.paperSize = 1 / magnification
    canvas = numpy.zeros((size[1], size[0], 4), numpy.float32)
    order = [part.id for part in self.landscape.parts]
    if soft and soft[0] not in order:
      raise DrawingError(f"the landscape has no part {soft[0]}; it has {', '.join(order)}")
    blurred = soft is None
    for run, group in self.runsOf(parts, magnification):
      if not blurred and order.index(group.part) > order.index(soft[0]):
        canvas, blurred = softly(canvas, soft[1] * scale), True
      softness = group.soft * scale * camera.zoom
      if softness < 0.3 and not group.light and group.opacity == 1:
        paintRaster.paintOver(canvas, shapes, run)
      else:
        self.layGroup(canvas, shapes, run, group, softness)
    return canvas if blurred else softly(canvas, soft[1] * scale)

  @staticmethod
  def layGroup(canvas, shapes, run, group, soft):
    """Shapes painted by themselves and then laid as one: softly, partly, or as light added to what is there."""
    reach = math.ceil(soft * 1.8) + 2
    left, top = (max(0, math.floor(shapes.boxes[run, side].min()) - reach) for side in (0, 1))
    right, bottom = (min(canvas.shape[1 - side], math.ceil(shapes.boxes[run, side + 2].max()) + reach) for side in (0, 1))
    if left >= right or top >= bottom:
      return
    window = numpy.s_[top:bottom, left:right]
    # What is spread widely loses nothing by being painted on a smaller picture.
    times = max(1, int(soft / 5))
    small = numpy.zeros((-(-canvas.shape[0] // times), -(-canvas.shape[1] // times), 4), numpy.float32)
    paintRaster.paintOver(small, shapes.smaller(run, times), numpy.arange(len(run)))
    if soft >= 0.3:
      small = cv2.GaussianBlur(small, (0, 0), soft / 2 / times, borderType=cv2.BORDER_REPLICATE)
    if times > 1:
      shift = (1 / times - 1) / 2
      small = cv2.warpAffine(small, numpy.array([[1 / times, 0, shift + left / times], [0, 1 / times, shift + top / times]]),
        (right - left, bottom - top), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    else:
      small = small[window]
    plane = numpy.zeros((0, 0), numpy.float32) if group.clip < 0 else shapes.planes[group.clip][window]
    paintRaster.layOver(canvas[window], small, plane, group.opacity, group.light)


def softly(canvas, deviation):
  return cv2.GaussianBlur(canvas, (0, 0), deviation, borderType=cv2.BORDER_REPLICATE)


def washField(wash):
  """A wash as a field of colours that run smoothly into one another."""
  rows = numpy.array([[rgbOf(colour) for colour in row] for row in wash.rows], numpy.float32)
  height, width = rows.shape[:2]
  return smoothAcross(smoothAcross(rows, height).transpose(1, 0, 2), width).transpose(1, 0, 2)


def smoothAcross(rows, count):
  """Values between rows by a curve through them that never passes beyond its neighbours."""
  return PchipInterpolator(numpy.linspace(0, 1, count), rows, axis=0)(numpy.linspace(0, 1, washSide))


painters, mostPainters = [], 6


def painterOf(library, name):
  """The painter of a landscape, its shapes worked out once for as long as it is among the ones last asked for."""
  landscape = library.landscape(name)
  held = next((painter for painter in painters if painter.landscape is landscape), None) or Painter(landscape, library)
  painters[:] = [held, *(painter for painter in painters if painter is not held)][:mostPainters]
  return held
