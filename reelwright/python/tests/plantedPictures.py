"""Moving pictures whose every movement and every fault is known: a painted ground seen by a camera on a stated path,
figures on stated paths over it, drawn anew on stated frames, and faults planted on stated frames."""
import cv2
import numpy

from videoEdit.eyeMeasures import EyeMeasures, FrameMeasurer, grids, numbers

size = (480, 270)
rate = 24
worldSize = (1500, 1000)


def painted(seed, width=worldSize[0], height=worldSize[1], low=30, high=225, shapes=160):
  """A painting: soft washes of colour under round, sharp shapes of flat colour."""
  random = numpy.random.default_rng(seed)
  picture = numpy.zeros((height, width, 3), numpy.float32)
  for step, share in ((90, 0.6), (30, 0.4)):
    coarse = random.uniform(low, high, (height // step + 2, width // step + 2, 3)).astype(numpy.float32)
    picture += share * cv2.resize(coarse, (width, height), interpolation=cv2.INTER_CUBIC)
  for _ in range(shapes * width * height // (worldSize[0] * worldSize[1])):
    colour = [float(level) for level in random.uniform(low, high, 3)]
    cv2.circle(picture, (int(random.integers(0, width)), int(random.integers(0, height))), int(random.integers(5, 34)), colour, -1,
      cv2.LINE_AA)
  return numpy.clip(picture, 0, 255)


def seen(world, x=0.0, y=0.0, zoom=1.0, roll=0.0, frameSize=size):
  """The world as a camera sees it whose middle lies x, y from the world's, turned clockwise by roll degrees."""
  turn = cv2.getRotationMatrix2D((0, 0), roll, zoom)[:, :2]
  middle = numpy.array([world.shape[1] / 2 + x, world.shape[0] / 2 + y])
  matrix = numpy.hstack([turn, (numpy.array(frameSize) / 2 - 0.5 - turn @ middle)[:, None]])
  return cv2.warpAffine(world, matrix, frameSize, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


class Figure:
  """A painted figure of a size, laid on a frame with its middle at a place."""

  def __init__(self, seed, width, height, low=20, high=250):
    self.picture = painted(seed, width, height, low, high, shapes=12000)
    self.cover = numpy.zeros((height, width), numpy.float32)
    cv2.ellipse(self.cover, (width // 2, height // 2), (width // 2 - 2, height // 2 - 2), 0, 0, 360, 1.0, -1, cv2.LINE_AA)

  def laid(self, frame, x, y, angle=0.0, share=1.0):
    height, width = self.cover.shape
    matrix = cv2.getRotationMatrix2D((width / 2 - 0.5, height / 2 - 0.5), angle, 1.0)
    matrix[:, 2] += [x - width / 2 + 0.5, y - height / 2 + 0.5]
    frameSize = (frame.shape[1], frame.shape[0])
    cover = cv2.warpAffine(self.cover, matrix, frameSize, flags=cv2.INTER_LINEAR)[..., None] * share
    picture = cv2.warpAffine(self.picture, matrix, frameSize, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return frame * (1 - cover) + picture * cover


def finished(frames, noise=0.0, seed=5):
  """Frames as 8 bits, with an even noise of a deviation in levels where one is given."""
  random = numpy.random.default_rng(seed)
  return [numpy.clip(numpy.round(frame + (random.normal(0, noise, frame.shape) if noise else 0)), 0, 255).astype(numpy.uint8)
    for frame in frames]


def measuresOf(frames):
  """The EyeMeasures of frames, by the measurer itself, without a file between."""
  measurer = FrameMeasurer((frames[0].shape[1], frames[0].shape[0]))
  rows, planes, smalls = [], [], []
  for frame in frames:
    row, plane = measurer.step(frame)
    rows.append(row)
    planes.append(plane)
    smalls.append(measurer.small)
  held = {name: numpy.array([row[name] for row in rows]) for name in numbers}
  held.update({f"{name}Grid": numpy.array([plane[name] for plane in planes]) for name in grids}, small=numpy.array(smalls))
  return EyeMeasures(None, 0, len(frames), held)
