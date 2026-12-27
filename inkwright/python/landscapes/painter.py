"""A landscape as pictures: what its file says made into shapes once, then painted for any frame and camera."""
import concurrent.futures
import dataclasses
import math

import cv2
import numpy
from scipy.interpolate import PchipInterpolator

from artwork.curves import DrawingError
from landscapes import paintRaster
from landscapes.rules import Builder, rgbOf
from landscapes.shapes import Camera, placed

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


class Painter:
  def __init__(self, landscape):
    self.landscape = landscape
    built = Builder(landscape)
    self.shapes, self.middle, self.clipOutlines = built.shapes.finished(), built.middle, built.clipOutlines
    washes = [landscape.palette[name] for name in built.washNames]
    self.washBoxes = numpy.array([wash.box for wash in washes], float).reshape(-1, 4)
    self.fields = numpy.array([washField(wash) for wash in washes], numpy.float32).reshape(-1, washSide, washSide, 3)
    ends = numpy.flatnonzero(numpy.diff(self.shapes.groups)) + 1
    self.runs = numpy.split(numpy.arange(len(self.shapes)), ends)

  def frame(self, number, camera, scale, rate, size):
    shapes, wind = self.shapes, self.landscape.wind
    count = len(shapes)
    points, boxes = numpy.empty_like(shapes.points), numpy.empty((count, 4))
    colours, backs = numpy.empty((count, 4)), numpy.empty((count, 6))
    paper = paintRaster.paperTexture()
    stated = (camera.aside, camera.rise, camera.forward, camera.zoom, math.radians(camera.turn))

    def place(first):
      placed(shapes.points, shapes.starts, shapes.lifts, shapes.leafLifts, shapes.roots, shapes.swings, shapes.lags,
        shapes.leafRoots, shapes.leafSwings, shapes.phases, shapes.steps, shapes.drifts, shapes.planesOfDepth, shapes.colours,
        shapes.sheens, shapes.sheenShare, self.middle, stated, number, float(rate), (wind.strength, float(wind.speed),
        float(wind.gustLength)), paper, first, min(first + 4000, count), points, colours, boxes, backs, scale)
    with concurrent.futures.ThreadPoolExecutor(paintRaster.threads) as pool:
      list(pool.map(place, range(0, count, 4000)))
    return Frame(points, shapes.starts, boxes, colours, backs, self.clipPlanes(number, stated, scale, rate, size), shapes.washes, shapes.washMix,
      self.washBoxes, self.fields, shapes.paperTone, shapes.brushTone, shapes.brushTurns, shapes.brushSizes, shapes.clips)

  def clipPlanes(self, number, camera, scale, rate, size):
    planes = numpy.zeros((max(1, len(self.clipOutlines)), size[1], size[0]), numpy.float32)
    aside, rise, forward, zoom, turn = camera
    turning = numpy.array([[math.cos(turn), math.sin(turn)], [-math.sin(turn), math.cos(turn)]])

    def fill(clip):
      outlines, depth, drift = self.clipOutlines[clip]
      for outline in outlines:
        near = (depth[0] + outline @ depth[1:])[:, None]
        points = (outline + numpy.array(drift) * number / rate - self.middle - near * [aside, rise]) * zoom / (1 - forward * near)
        paintRaster.fillCover((points @ turning + self.middle) * scale, planes[clip])
    with concurrent.futures.ThreadPoolExecutor(paintRaster.threads) as pool:
      list(pool.map(fill, range(len(self.clipOutlines))))
    return planes

  def painted(self, number=0, camera=Camera(), width=1920, rate=24):
    """The frame as colours multiplied by their alpha."""
    left, top, across, down = self.landscape.frame
    if (left, top) != (0, 0):
      raise DrawingError("the frame of a landscape begins at 0, 0")
    scale = width / across
    size = width, round(down * scale)
    shapes = self.frame(number, camera, scale, rate, size)
    canvas = numpy.zeros((size[1], size[0], 4), numpy.float32)
    for run in self.runs:
      group = self.shapes.groupList[self.shapes.groups[run[0]]]
      soft = group.soft * scale * camera.zoom
      if soft < 0.3 and not group.light and group.opacity == 1:
        paintRaster.paintOver(canvas, shapes, run)
        continue
      layer = numpy.zeros_like(canvas)
      paintRaster.paintOver(layer, shapes, run)
      if soft >= 0.3:
        layer = cv2.GaussianBlur(layer, (0, 0), soft / 2, borderType=cv2.BORDER_REPLICATE)
      layer *= group.opacity
      canvas = canvas + layer * [1, 1, 1, 0] if group.light else canvas * (1 - layer[..., 3:]) + layer
      canvas = canvas.astype(numpy.float32)
    return canvas


def washField(wash):
  """A wash as a field of colours that run smoothly into one another."""
  rows = numpy.array([[rgbOf(colour) for colour in row] for row in wash.rows], numpy.float32)
  height, width = rows.shape[:2]
  return smoothAcross(smoothAcross(rows, height).transpose(1, 0, 2), width).transpose(1, 0, 2)


def smoothAcross(rows, count):
  """Values between rows by a curve through them that never passes beyond its neighbours."""
  return PchipInterpolator(numpy.linspace(0, 1, count), rows, axis=0)(numpy.linspace(0, 1, washSide))


def asBytes(canvas):
  return (canvas[..., :3] * 255 + 0.5).clip(0, 255).astype(numpy.uint8)
