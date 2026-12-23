"""Clips whose every pixel is known: a marked square on a known path, a marked plane under a known motion, a
picture that jitters by known amounts, a shape of known outline. Each is written without loss (FFV1, R'G'B'), so
what a decode gives is what was drawn."""
import math
import os
import tempfile

import cv2
import numpy

from syntheticMedia import runFFmpeg

frameSize = (240, 160)
squareSide = 32


def blocks(seed, across, down, side, low, high):
  """A picture of square blocks of random grey levels from low to high: an edge both ways every side pixels."""
  levels = numpy.random.default_rng(seed).integers(low, high, (down, across), dtype=numpy.uint8)
  return numpy.repeat(numpy.repeat(levels, side, axis=0), side, axis=1)


def ground(seed=7):
  """The still background of every clip: dim blocks, [height, width] of grey."""
  return blocks(seed, frameSize[0] // 8, frameSize[1] // 8, 8, 30, 70)


def laidOver(under, mark, matrix):
  """A background with a mark laid over it where an affine matrix [2, 3] puts the mark's own pixels (centres half
  a pixel in), bilinear, so a place between pixels is drawn as one."""
  size = (under.shape[1], under.shape[0])
  # OpenCV counts a pixel's centre as a whole number: the half pixel goes in before the matrix and comes off after.
  moved = matrix.astype(numpy.float64).copy()
  moved[:, 2] += matrix[:, :2] @ numpy.array([0.5, 0.5]) - 0.5
  shown = cv2.warpAffine(mark.astype(numpy.float32), moved, size, flags=cv2.INTER_LINEAR)
  cover = cv2.warpAffine(numpy.ones(mark.shape, dtype=numpy.float32), moved, size, flags=cv2.INTER_LINEAR)
  return numpy.clip(numpy.round(under * (1 - cover) + shown), 0, 255).astype(numpy.uint8)


def squarePath(frame):
  """Where the middle of the marked square lies on a frame of the square's clip, in the picture's pixels."""
  return 50 + 2.25 * frame, 70 + 24 * math.sin(frame / 7)


def squareFrames(count, goneFrom=None):
  """Frames of the marked square on its path; from goneFrom on the square is not there."""
  mark = blocks(11, 8, 8, squareSide // 8, 90, 250)
  frames = []
  for frame in range(count):
    x, y = squarePath(frame)
    matrix = numpy.array([[1, 0, x - squareSide / 2], [0, 1, y - squareSide / 2]])
    frames.append(ground() if goneFrom is not None and frame >= goneFrom else laidOver(ground(), mark, matrix))
  return frames


planeSide = 80
planeStart = ((60, 30), (140, 30), (140, 110), (60, 110))


def planeMotion(frame):
  """(scale, turn in degrees clockwise on the screen, move) of the marked plane on a frame, about its middle."""
  return 1 + 0.004 * frame, 0.5 * frame, (1.5 * frame, 0.5 * frame)


def planeCorners(frame):
  scale, turn, move = planeMotion(frame)
  cosine, sine = math.cos(math.radians(turn)), math.sin(math.radians(turn))
  return [(100 + move[0] + scale * (cosine * (x - 100) - sine * (y - 70)), 70 + move[1] + scale * (sine * (x - 100) + cosine * (y - 70)))
    for x, y in planeStart]


def planeFrames(count):
  mark = blocks(13, 10, 10, planeSide // 10, 90, 250)
  frames = []
  for frame in range(count):
    scale, turn, move = planeMotion(frame)
    cosine, sine = scale * math.cos(math.radians(turn)), scale * math.sin(math.radians(turn))
    # The mark's own pixel (u, v) lies at start corner + (u, v) before the motion about (100, 70).
    left, top = planeStart[0][0] - 100, planeStart[0][1] - 70
    matrix = numpy.array([[cosine, -sine, 100 + move[0] + cosine * left - sine * top],
      [sine, cosine, 70 + move[1] + sine * left + cosine * top]])
    frames.append(laidOver(ground(), mark, matrix))
  return frames


def writeClip(path, frames, frameRate="24"):
  """Writes grey frames [height, width] as a clip without loss."""
  colour = numpy.stack([numpy.stack([frame] * 3, axis=-1) for frame in frames])
  runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{colour.shape[2]}x{colour.shape[1]}", "-r", frameRate, "-i", "-",
    "-c:v", "ffv1", "-pix_fmt", "gbrp", path], colour.tobytes())
  return path


def movingProject(holder, **clips):
  """Writes the named clips, {name: frames}, into the media folder of a project folder."""
  os.makedirs(os.path.join(holder, "media"), exist_ok=True)
  return {name: writeClip(os.path.join(holder, "media", f"{name}.mkv"), frames) for name, frames in clips.items()}


jitterSize = (320, 240)


def jitterOffsets(count, reach=3.0, seed=5):
  """How far, across and down, the picture of each frame of the jittering clip lies from where it rests: frame 0
  at rest, the others anywhere within reach pixels, between pixels."""
  offsets = numpy.random.default_rng(seed).uniform(-reach, reach, (count, 2))
  offsets[0] = 0
  return offsets


def jitterFrames(count, reach=3.0, seed=5):
  """Frames of one still scene, blocks of two sizes laid on one another, that jumps about by jitterOffsets."""
  across, down = jitterSize[0] + 32, jitterSize[1] + 32
  scene = (blocks(21, across // 16 + 1, down // 16 + 1, 16, 40, 200)[:down, :across].astype(numpy.float32) * 0.7
    + blocks(22, across // 4 + 1, down // 4 + 1, 4, 0, 70)[:down, :across])
  frames = []
  for x, y in jitterOffsets(count, reach, seed):
    matrix = numpy.array([[1, 0, x - 16], [0, 1, y - 16]], dtype=numpy.float64)
    frames.append(numpy.clip(numpy.round(cv2.warpAffine(scene, matrix, jitterSize, flags=cv2.INTER_LINEAR)), 0, 255).astype(numpy.uint8))
  return frames


def writeCameraClip(path, frames, frameRate="24"):
  """Writes grey frames as a camera's file has them: H.264 in yuv420p, close to what was drawn and not it."""
  with tempfile.TemporaryDirectory() as folder:
    runFFmpeg(["-i", writeClip(os.path.join(folder, "drawn.mkv"), frames, frameRate), "-c:v", "libx264", "-pix_fmt",
      "yuv420p", "-crf", "10", "-g", "12", path])
  return path
