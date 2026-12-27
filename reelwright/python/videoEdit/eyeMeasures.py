"""What changes from each frame to the next, measured on every frame: the camera's move apart from what moves inside
the picture, and what no movement explains.

The frames are looked at with their longer side at eyeSide pixels. Between every two frames the way each pixel went is
found by OpenCV's DIS optical flow, forwards and backwards; a pixel is believed where the two agree and the picture has
something to hold on to there (its gradient). The camera's move is the one similarity (a move, a turn, a scale)
that most of the believed pixels follow, found by RANSAC and then fitted to them in the least squares sense: what the
largest thing that moves as one does, which is the camera unless a thing fills the picture. The numbers are of the
picture's content: panX above 0 is content going right, so a camera that pans left.

What is kept per frame, each about the step from the frame before into it (nothing for the first frame of a content):
numbers (see `numbers`), and over a grid of gridRows by gridColumns cells: `moveX`, `moveY` (the way what is seen in
the cell went, less the camera's move, in shares of the picture's width), `believed` (the share of the cell that could
be followed), `change` (the mean distance of the cell's pixels from the frame before moved as the camera went, in
levels), `raw` (the same without the camera's move), `unexplained` (the same from the frame before moved as
every pixel went, a pixel counting only as far as nothing within unexplainedReach pixels of it matches), `lightness`,
`green` and `yellow` (CIE L*, a*, b*); and `small`, the frame as thumbnailSize grey levels."""
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy

from videoEdit.perceivedMedia import grey

measureRule = 5
eyeSide = 480
gridRows, gridColumns = 18, 32
unexplainedReach = 2
thumbnailSize = (48, 27)
numbers = ("panX", "panY", "zoom", "roll", "cameraShare", "cameraReach", "cameraError", "rawChange", "change",
  "unexplained", "lightness", "green", "yellow", "sharpness", "dark", "bright", "colourApart", "layoutAlike", "believed",
  "luminance")
grids = ("moveX", "moveY", "believed", "change", "raw", "unexplained", "lightness", "green", "yellow")
# A pixel is followed where the flow there and back ends within this many pixels of where it started.
returnReach = 0.8
# The least size of the brightness gradient (levels a pixel, over a Sobel mask) that gives the flow something to hold.
leastGradient = 2.0
ransacReach = 0.6
leastPoints = 24
emptyDeviation = 1.5
chunksAtATime = 4
# The light a grey level stands for, 0 to 1 (the sRGB curve).
linearLevels = numpy.array([level / 3294.6 if level <= 10 else ((level / 255 + 0.055) / 1.055) ** 2.4 for level in range(256)],
  dtype=numpy.float32)


def cells(values, weights=None):
  """The mean of a picture-sized plane over each cell of the grid; weighted by a second plane where one is given."""
  size = (gridColumns, gridRows)
  if weights is None:
    return cv2.resize(values.astype(numpy.float32), size, interpolation=cv2.INTER_AREA)
  share = cv2.resize(weights.astype(numpy.float32), size, interpolation=cv2.INTER_AREA)
  held = cv2.resize((values * weights).astype(numpy.float32), size, interpolation=cv2.INTER_AREA)
  return numpy.where(share > 0.02, held / numpy.maximum(share, 1e-6), 0)


def gradientOf(level):
  across, down = cv2.Sobel(level, cv2.CV_32F, 1, 0, ksize=3) / 8, cv2.Sobel(level, cv2.CV_32F, 0, 1, ksize=3) / 8
  return numpy.hypot(across, down)


class Follower:
  """Follows every pixel from one frame into the next."""

  def __init__(self, size):
    self.flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    self.flow.setFinestScale(0 if max(size) <= 320 else 1)
    self.flow.setGradientDescentIterations(16)
    # The refinement costs four times the search and moved a known pan's flow by a hundredth of a pixel.
    self.flow.setVariationalRefinementIterations(0)
    self.columns, self.rows = numpy.meshgrid(numpy.arange(size[0], dtype=numpy.float32), numpy.arange(size[1], dtype=numpy.float32))
    self.aside, self.below = self.columns - (size[0] - 1) / 2, self.rows - (size[1] - 1) / 2

  def between(self, earlier, later):
    """(for every pixel of the later frame, where it was in the earlier one less where it is; which of them are
    believed)."""
    back = self.flow.calc(later, earlier, None)
    there = self.flow.calc(earlier, later, None)
    mapX, mapY = self.columns + back[..., 0], self.rows + back[..., 1]
    returned = cv2.remap(there, mapX, mapY, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(1e3, 1e3))
    apart = numpy.hypot(back[..., 0] + returned[..., 0], back[..., 1] + returned[..., 1])
    reach = returnReach + 0.05 * numpy.hypot(back[..., 0], back[..., 1])
    return back, (apart < reach) & (gradientOf(later) > leastGradient)

  def moved(self, picture, back):
    return cv2.remap(picture, self.columns + back[..., 0], self.rows + back[..., 1], cv2.INTER_LINEAR,
      borderMode=cv2.BORDER_REPLICATE)


def cameraOf(follower, back, believed):
  """The similarity from the later frame's places to the earlier frame's that most believed pixels follow, as the
  2 by 3 matrix about the picture's middle, with (the share of believed pixels that follow it, the share of the
  picture's outer cells holding some that do, the root mean square of their distance from it in pixels); None where
  too few pixels can be followed."""
  height, width = believed.shape
  step = 3
  rows, columns = numpy.nonzero(believed[::step, ::step])
  if len(rows) < leastPoints:
    return None, (0.0, 0.0, 0.0)
  rows, columns = rows * step, columns * step
  middle = numpy.array([(width - 1) / 2, (height - 1) / 2], dtype=numpy.float64)
  here = numpy.stack([columns, rows], 1).astype(numpy.float64) - middle
  there = here + back[rows, columns]
  usual = float(numpy.median(numpy.hypot(*back[rows, columns].T)))
  reach = ransacReach + 0.03 * usual
  cv2.setRNGSeed(1)
  matrix, inside = cv2.estimateAffinePartial2D(here, there, method=cv2.RANSAC, ransacReprojThreshold=reach, maxIters=500,
    confidence=0.995, refineIters=0)
  if matrix is None:
    return None, (0.0, 0.0, 0.0)
  inside = inside.ravel().astype(bool)
  for _ in range(3):
    if inside.sum() < leastPoints:
      return None, (0.0, 0.0, 0.0)
    matrix = similarity(here[inside], there[inside])
    apart = numpy.hypot(*(here @ matrix[:, :2].T + matrix[:, 2] - there).T)
    inside = apart < reach
  if inside.sum() < leastPoints:
    return None, (0.0, 0.0, 0.0)
  outer = numpy.zeros((6, 8), dtype=bool)
  outer[(rows[inside] * 6 // height), (columns[inside] * 8 // width)] = True
  rim = numpy.ones((6, 8), dtype=bool)
  rim[1:-1, 1:-1] = False
  return matrix, (float(inside.mean()), float(outer[rim].mean()), float(numpy.sqrt(numpy.mean(apart[inside] ** 2))))


def similarity(here, there):
  """The move, turn and scale that brings points to others best in the least squares sense, as a 2 by 3 matrix."""
  fromMiddle, toMiddle = here.mean(0), there.mean(0)
  p, q = here - fromMiddle, there - toMiddle
  spread = (p ** 2).sum()
  a = (p * q).sum() / spread
  b = (p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]).sum() / spread
  turn = numpy.array([[a, -b], [b, a]])
  return numpy.hstack([turn, (toMiddle - turn @ fromMiddle)[:, None]])


def coloursOf(pixels):
  return cv2.cvtColor(pixels.astype(numpy.float32) / 255, cv2.COLOR_RGB2LAB)


def histogramOf(pixels):
  found = cv2.calcHist([cv2.cvtColor(pixels, cv2.COLOR_RGB2HSV)], [0, 1, 2], None, [12, 6, 6], [0, 180, 0, 256, 0, 256])
  return found.ravel() / max(1.0, found.sum())


def nearestMatch(level, warped):
  """How far each pixel's level lies outside the range of levels the warped picture has within unexplainedReach pixels
  of it: 0 for a pixel that a small slip of the flow, or an edge a little sharper, would explain."""
  kernel = numpy.ones((2 * unexplainedReach + 1,) * 2, numpy.uint8)
  low, high = cv2.erode(warped, kernel), cv2.dilate(warped, kernel)
  return numpy.maximum(0, numpy.maximum(low - level, level - high))


def alikeness(first, second):
  """The correlation of two small pictures: 1 for the same picture at any brightness and contrast. A picture with
  nothing in it (black, white, a flat colour) is like another such, and unlike every picture with something in it."""
  flat = [float(picture.std()) < emptyDeviation for picture in (first, second)]
  if any(flat):
    return 1.0 if all(flat) else 0.0
  first, second = first - first.mean(), second - second.mean()
  return float((first * second).sum() / numpy.sqrt((first ** 2).sum() * (second ** 2).sum()))


class FrameMeasurer:
  """Measures frames handed over in order, each against the one before."""

  def __init__(self, size):
    self.size, self.follower, self.before = size, Follower(size), None

  def taken(self, pixels):
    level = grey(pixels)
    return {"level": level, "colours": coloursOf(pixels), "histogram": histogramOf(pixels),
      "small": cv2.resize(level, thumbnailSize, interpolation=cv2.INTER_AREA).astype(numpy.float32)}

  def step(self, pixels):
    """(the numbers, the grids) of a frame."""
    now, before = self.taken(pixels), self.before
    self.before = now
    level, colours = now["level"], now["colours"]
    width = self.size[0]
    held = {name: 0.0 for name in numbers}
    planes = {name: numpy.zeros((gridRows, gridColumns), numpy.float32) for name in grids}
    held.update(lightness=float(colours[..., 0].mean()), green=float(colours[..., 1].mean()), yellow=float(colours[..., 2].mean()),
      sharpness=float(cv2.Laplacian(cv2.GaussianBlur(level, (3, 3), 0), cv2.CV_32F).std()), dark=float((level < 20).mean()),
      bright=float((level > 235).mean()), luminance=float(linearLevels[level].mean()), layoutAlike=1.0)
    for place, name in enumerate(("lightness", "green", "yellow")):
      planes[name] = cells(colours[..., place])
    if before is None:
      return held, planes
    back, believed = self.follower.between(before["level"], level)
    camera, (share, reach, error) = cameraOf(self.follower, back, believed)
    earlier, here = before["level"].astype(numpy.float32), level.astype(numpy.float32)
    held.update(cameraShare=share, cameraReach=reach, cameraError=error / width, believed=float(believed.mean()),
      colourApart=float(0.5 * numpy.abs(now["histogram"] - before["histogram"]).sum()),
      layoutAlike=alikeness(now["small"], before["small"]))
    raw = numpy.abs(here - earlier)
    cameraBack = numpy.zeros_like(back)
    if camera is not None:
      x, y = self.follower.aside, self.follower.below
      cameraBack = cv2.transform(numpy.dstack([x, y]), camera) - numpy.dstack([x, y])
      scale = float(numpy.hypot(camera[0, 0], camera[1, 0]))
      held.update(panX=-float(camera[0, 2]) / width, panY=-float(camera[1, 2]) / width, zoom=float(-numpy.log(scale)),
        roll=-float(numpy.degrees(numpy.arctan2(camera[1, 0], camera[0, 0]))))
    withCamera = numpy.abs(here - self.follower.moved(earlier, cameraBack))
    warped = self.follower.moved(earlier, back)
    left = nearestMatch(here, warped)
    planes.update(change=cells(withCamera), raw=cells(raw), unexplained=cells(left), believed=cells(believed),
      moveX=cells(-(back[..., 0] - cameraBack[..., 0]) / width, believed), moveY=cells(-(back[..., 1] - cameraBack[..., 1]) / width, believed))
    held.update(rawChange=float(raw.mean()), change=float(withCamera.mean()), unexplained=float(left.mean()))
    return held, planes

  @property
  def small(self):
    return self.before["small"]


class EyeMeasures:
  """The measures of a stretch of a subject's frames: every number as an array over the frames, every grid as
  [frame, row, column]; frame k of them is the subject's frame first + k."""

  def __init__(self, subject, first, end, held):
    self.subject, self.first, self.end, self.held = subject, first, end, held

  def __getitem__(self, name):
    return self.held[name]

  def __len__(self):
    return self.end - self.first

  def over(self, first, end):
    return EyeMeasures(self.subject, first, end, {name: values[first - self.first:end - self.first] for name, values in self.held.items()})


def measured(subject, kept, first, end):
  """The EyeMeasures of a subject's frames first to end - 1, a kept file per chunk of them."""
  size = subject.scaled(eyeSide)

  def chunk(place):
    begin, stop = place
    lead = max(0, begin - 1)

    def make():
      measurer, rows, planes, smalls = FrameMeasurer(size), [], [], []
      for frame, pixels in subject.pixels(lead, stop, size):
        numbersHere, gridsHere = measurer.step(pixels)
        if frame >= begin:
          rows.append([numbersHere[name] for name in numbers])
          planes.append([gridsHere[name] for name in grids])
          smalls.append(numpy.round(measurer.small).astype(numpy.uint8))
      rows, planes = numpy.array(rows, dtype=numpy.float64), numpy.array(planes, dtype=numpy.float32)
      return {**{f"number{place}": rows[:, place] for place in range(len(numbers))},
        **{f"grid{place}": planes[:, place].astype(numpy.float16) for place in range(len(grids))}, "small": numpy.array(smalls)}, {}
    held, _ = kept.get("eye", {"rule": measureRule, "opencv": cv2.__version__, "ffmpeg": subject.tools.version,
      "size": list(size), "from": begin - lead, **subject.keyOf(lead, stop)}, make)
    return {"small": held["small"].astype(numpy.float32), **{name: held[f"number{place}"] for place, name in enumerate(numbers)},
      **{f"{name}Grid": held[f"grid{place}"].astype(numpy.float32) for place, name in enumerate(grids)}}
  with ThreadPoolExecutor(max_workers=chunksAtATime) as pool:
    parts = list(pool.map(chunk, subject.chunks(first, end)))
  whole = {name: numpy.concatenate([part[name] for part in parts]) for name in parts[0]}
  begin = subject.chunks(first, end)[0][0]
  return EyeMeasures(subject, begin, begin + len(whole["panX"]), whole).over(first, end)
