"""What is in the picture, by models that are asked only on chosen frames: people, faces and other things named in words
with where they are, lines of text read back with their contrast and how long they stand, what lies in front of what, and
what an eye is likely drawn to. What a model said of a frame is kept by the content of that frame."""
import dataclasses
import difflib
import math

import cv2
import numpy
from scipy import ndimage

from videoEdit.eyeFindings import placeOf
from videoEdit.eyeMeasures import gridColumns, gridRows
from videoEdit.modelRunner import models, runner
from videoEdit.perceivedMedia import draftWidth

thingRule, textRule, runRule, depthRule = 1, 2, 1, 1
usualThings = ("person", "human face", "mouth", "hand")
# The least a detector's own number is for a thing to be told; on drawn footage people came at 0.4 to 0.85.
leastSureness = 0.35
# A face is seen in lettering and in leaves up to 0.45.
leastFace = 0.48
textStride = 0.5
# What was answered of these many pictures is kept before the next are asked about.
picturesAtOnce = 24
# Reading speed for a grown reader who also looks at the picture: 17 characters a second, and never under 5/6 s, as
# subtitles are made.
charactersASecond, shortestReading = 17.0, 0.83
leastContrast = 4.5


@dataclasses.dataclass
class Thing:
  name: str
  sureness: float
  box: tuple

  @property
  def height(self):
    return self.box[3] - self.box[1]

  @property
  def middle(self):
    return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2


@dataclasses.dataclass
class TextRun:
  """A line of text that stands from frame first to end - 1, its box in percent of the picture, the recognizer's
  sureness, and the least contrast of its letters with what is next to them over the frames looked at."""
  text: str
  first: int
  end: int
  box: tuple
  sureness: float
  contrast: float


def overlap(one, other):
  wide = min(one[2], other[2]) - max(one[0], other[0])
  high = min(one[3], other[3]) - max(one[1], other[1])
  if wide <= 0 or high <= 0:
    return 0.0
  area = lambda box: (box[2] - box[0]) * (box[3] - box[1])
  return wide * high / (area(one) + area(other) - wide * high)


def frameByFrame(subject, kept, frames, job, described, ask):
  """{frame: what a model said of it}, asking the model only for frames whose content it has not been asked about."""
  key = lambda frame: {"job": job, "model": models[job]["revision"], **described, **subject.keyOf(frame, frame + 1)}
  missing = [frame for frame in frames if not kept.has("things", key(frame))]
  for place in range(0, len(missing), picturesAtOnce):
    part = missing[place:place + picturesAtOnce]
    pictures = subject.pictures(part, subject.scaled(draftWidth))
    for frame, said in zip(part, ask([pictures[frame] for frame in part])):
      kept.get("things", key(frame), lambda: ({}, said))
  return {frame: kept.get("things", key(frame), None)[1] for frame in frames}


def thingsOn(subject, kept, frames, names=usualThings):
  """{frame: [Thing]} of the things named, the surest first, one box a thing."""
  names = list(names)
  said = frameByFrame(subject, kept, frames, "detect", {"names": names, "rule": thingRule},
    lambda pictures: runner.run(subject.tools, "detect", pictures=pictures, descriptions=names, least=0.3))
  found = {}
  for frame, told in said.items():
    chosen = []
    for name, sureness, *box in sorted(told, key=lambda one: -one[1]):
      box = tuple(100 * side for side in box)
      if sureness >= (leastFace if name == "human face" else leastSureness) and all(other.name != name or overlap(box, other.box) < 0.5 for other in chosen):
        chosen.append(Thing(name, sureness, box))
    found[frame] = chosen
  return found


def alikeTexts(one, other):
  plain = lambda text: "".join(letter for letter in text.lower() if letter.isalnum())
  one, other = plain(one), plain(other)
  return 1.0 if one == other else difflib.SequenceMatcher(None, one, other).ratio()


def textOn(subject, kept, frames):
  """{frame: [(text, sureness, box in percent)]} of the lines of text a recognizer reads on frames."""
  said = frameByFrame(subject, kept, frames, "read", {"rule": textRule},
    lambda pictures: runner.run(subject.tools, "read", pictures=pictures))
  return {frame: [(text, sureness, tuple(100 * side for side in box)) for text, sureness, *box in lines
    if sureness > 0.6 and sum(letter.isalnum() for letter in text) > 1] for frame, lines in said.items()}


def contrastOf(pixels, box):
  """The contrast of the letters inside a box with what stands next to them, as the guideline for the web counts it: from
  1, none, to 21, black on white. The box is parted in two levels; the letters are the part that has less of its rim."""
  height, width = pixels.shape[:2]
  left, right = int(box[0] * width / 100), max(int(box[0] * width / 100) + 2, int(box[2] * width / 100))
  top, bottom = int(box[1] * height / 100), max(int(box[1] * height / 100) + 2, int(box[3] * height / 100))
  part = pixels[top:bottom, left:right].astype(numpy.float32) / 255
  light = numpy.where(part <= 0.04045, part / 12.92, ((part + 0.055) / 1.055) ** 2.4) @ numpy.array([0.2126, 0.7152, 0.0722], numpy.float32)
  level = numpy.clip(numpy.sqrt(light) * 255, 0, 255).astype(numpy.uint8)
  _, bright = cv2.threshold(level, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
  rim = numpy.concatenate([bright[0], bright[-1], bright[:, 0], bright[:, -1]])
  letters = bright.astype(bool) if rim.mean() < 0.5 else ~bright.astype(bool)
  near = cv2.dilate(letters.astype(numpy.uint8), numpy.ones((5, 5), numpy.uint8)).astype(bool) & ~letters
  if letters.sum() < 8 or near.sum() < 8:
    return 1.0
  one, other = float(numpy.median(light[letters])), float(numpy.median(light[near]))
  return (max(one, other) + 0.05) / (min(one, other) + 0.05)


def edgesOf(pixels, box):
  height, width = pixels.shape[:2]
  part = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)[int(box[1] * height / 100):int(math.ceil(box[3] * height / 100)),
    int(box[0] * width / 100):int(math.ceil(box[2] * width / 100))].astype(numpy.float32)
  return part - cv2.GaussianBlur(part, (0, 0), 3)


def textRuns(subject, kept, first, end):
  """[TextRun] of the texts between two frames, found once for one content."""
  def make():
    return {}, [[run.text, int(run.first) - first, int(run.end) - first, [float(side) for side in run.box], float(run.sureness), float(run.contrast)] for run in textsRead(subject, kept, first, end)]
  _, told = kept.get("texts", {"rule": [textRule, runRule], "model": models["read"]["revision"], **subject.keyOf(first, end)}, make)
  return [TextRun(text, begin + first, stop + first, tuple(box), sureness, contrast) for text, begin, stop, box, sureness, contrast in told]


def textsRead(subject, kept, first, end):
  """[TextRun] of the lines of text between two frames. Frames half a second apart are read; a line read alike and in one
  place on several is one run, and the frame it comes and the frame it goes are found by holding its letters' pattern
  against the frames between."""
  stride = max(1, round(float(subject.frameRate) * textStride))
  frames = sorted({*range(first, end, stride), end - 1})
  read = textOn(subject, kept, frames)
  open_, runs = [], []
  for place, frame in enumerate(frames):
    lines, still = read[frame], []
    for run in open_:
      match = max((line for line in lines if overlap(line[2], run["box"]) > 0.35), key=lambda line: alikeTexts(line[0], run["text"]),
        default=None)
      if match is not None and alikeTexts(match[0], run["text"]) > 0.8:
        lines = [line for line in lines if line is not match]
        run["last"], run["seen"] = place, [*run["seen"], match]
        if match[1] > run["sureness"]:
          run.update(text=match[0], sureness=match[1])
        still.append(run)
      else:
        runs.append(run)
    still += [{"text": text, "sureness": sureness, "box": box, "from": place, "last": place, "seen": [(text, sureness, box)]}
      for text, sureness, box in lines]
    open_ = still
  # A pattern of leaves or lace is now and then read as a letter or two, once and doubtfully.
  runs = [run for run in runs + open_ if run["sureness"] > 0.85 or len(run["seen"]) > 1 and run["sureness"] > 0.7]
  size, found = subject.scaled(draftWidth), []
  for run in runs:
    low = frames[run["from"] - 1] + 1 if run["from"] > 0 else frames[run["from"]]
    high = frames[run["last"] + 1] if run["last"] + 1 < len(frames) else frames[run["last"]] + 1
    middle = frames[(run["from"] + run["last"]) // 2]
    around = {frame: edgesOf(pixels, run["box"]) for frame, pixels in subject.pixels(low, frames[run["from"]] + 1, size)}
    around.update((frame, edgesOf(pixels, run["box"])) for frame, pixels in subject.pixels(frames[run["last"]], high, size))
    pictures = subject.pictures({frames[run["from"]], middle, frames[run["last"]]}, size)
    pattern = edgesOf(pictures[middle], run["box"])
    power = float((pattern ** 2).sum())
    # The share of the letters' pattern that stands on a frame: 1 where the text is all there, and as much less as it
    # is faded; half of it counts as there.
    there = lambda frame: float((around[frame] * pattern).sum()) / max(power, 1e-6) > 0.35
    begin, stop = frames[run["from"]], frames[run["last"]]
    while begin > low and there(begin - 1):
      begin -= 1
    while stop + 1 < high and there(stop + 1):
      stop += 1
    # The contrast is that of the text at its full strength, not of its fading in: of three frames well inside it.
    inside = subject.pictures({begin + (stop - begin) * share // 10 for share in (3, 5, 7)}, size)
    found.append(TextRun(run["text"], begin, stop + 1, run["box"], run["sureness"], min(contrastOf(pixels, run["box"]) for pixels in inside.values())))
  # A line that fades in is now and then read as a scrap of itself first: a short run on the line of a longer one.
  whole = [run for run in found if not any(other is not run and other.end - other.first > 3 * (run.end - run.first) and other.first <= run.end and other.end >= run.first
    and min(run.box[3], other.box[3]) - max(run.box[1], other.box[1]) > 0.5 * (run.box[3] - run.box[1]) for other in found)]
  return joinedLines(sorted(whole, key=lambda run: (run.box[1], run.first)))


def joinedLines(runs):
  """Lines that stand under each other over the same frames are one text: it is read, and has to stand, as a whole."""
  joined = []
  for run in runs:
    height = run.box[3] - run.box[1]
    above = next((other for other in joined if abs(other.first - run.first) <= 2 and abs(other.end - run.end) <= 2 and -0.5 * height < run.box[1] - other.box[3] < height
      and min(run.box[2], other.box[2]) - max(run.box[0], other.box[0]) > 0.5 * min(run.box[2] - run.box[0], other.box[2] - other.box[0])), None)
    if above is None:
      joined.append(run)
      continue
    box = (min(above.box[0], run.box[0]), above.box[1], max(above.box[2], run.box[2]), run.box[3])
    joined[joined.index(above)] = TextRun(f"{above.text} {run.text}", min(above.first, run.first), max(above.end, run.end), box, min(above.sureness, run.sureness),
      min(above.contrast, run.contrast))
  return sorted(joined, key=lambda run: (run.first, run.box[1]))


def readingTime(text):
  """How many seconds a line needs to be read."""
  return max(shortestReading, len(text) / charactersASecond)


def depthOn(subject, kept, frames):
  """{frame: [72, 128] of how near each place is, 0 the farthest and 1 the nearest of its picture}."""
  found = {}
  for frame in frames:
    def make():
      pictures = subject.pictures([frame], subject.scaled(draftWidth))
      return {"near": runner.run(subject.tools, "depth", pictures=[pictures[frame]])[0].astype(numpy.float16)}, {}
    found[frame] = kept.get("depth", {"rule": depthRule, "model": models["depth"]["revision"], **subject.keyOf(frame, frame + 1)},
      make)[0]["near"].astype(numpy.float32)
  return found


def nearnessOf(near, box):
  """How near the middle of a box is, 0 to 1."""
  height, width = near.shape
  wide, high = (box[2] - box[0]) * 0.25, (box[3] - box[1]) * 0.25
  part = near[int((box[1] + high) * height / 100):max(1, int(math.ceil((box[3] - high) * height / 100))),
    int((box[0] + wide) * width / 100):max(1, int(math.ceil((box[2] - wide) * width / 100)))]
  return float(numpy.median(part)) if part.size else 0.0


def pullOf(pixels, moving, things=(), texts=()):
  """[gridRows, gridColumns] of how much each place is likely to draw the eye, adding up to 1: what stands out in light
  and colour from what is round it, what moves, faces most of all, people, text, and the middle a little. A sum of rules of
  thumb, held against no recording of eyes."""
  small = cv2.resize(cv2.cvtColor(pixels.astype(numpy.float32) / 255, cv2.COLOR_RGB2LAB), (gridColumns * 4, gridRows * 4), interpolation=cv2.INTER_AREA)
  apart = sum(numpy.linalg.norm(cv2.GaussianBlur(small, (0, 0), narrow) - cv2.GaussianBlur(small, (0, 0), wide), axis=2)
    for narrow, wide in ((1, 6), (2, 12), (4, 24)))
  pull = cv2.resize(apart, (gridColumns, gridRows), interpolation=cv2.INTER_AREA)
  pull = pull / max(float(pull.max()), 6.0)
  if moving is not None:
    pull = pull + 1.2 * numpy.minimum(1, moving / 0.6)
  rows, columns = numpy.mgrid[0:gridRows, 0:gridColumns]
  x, y = (columns + 0.5) * 100 / gridColumns, (rows + 0.5) * 100 / gridRows

  def hump(box, weight):
    middleX, middleY = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    wide, high = max(4.0, (box[2] - box[0]) / 2.2), max(5.0, (box[3] - box[1]) / 2.2)
    return weight * numpy.exp(-0.5 * (((x - middleX) / wide) ** 2 + ((y - middleY) / high) ** 2))
  for thing in things:
    pull = pull + hump(thing.box, {"human face": 2.0, "person": 0.5}.get(thing.name, 0.0))
  for box in texts:
    pull = pull + hump(box, 1.0)
  pull = pull * (0.6 + 0.4 * numpy.exp(-0.5 * (((x - 50) / 30) ** 2 + ((y - 50) / 32) ** 2)))
  pull = ndimage.gaussian_filter(pull, 1.0)
  return pull / pull.sum()


def drawnTo(pull):
  """(x, y in percent of the place that draws most, the share of the pull within an eighth of the width of it)."""
  row, column = numpy.unravel_index(int(pull.argmax()), pull.shape)
  rows, columns = numpy.mgrid[0:gridRows, 0:gridColumns]
  near = numpy.hypot((columns - column) / gridColumns, (rows - row) / gridRows * 9 / 16) < 0.125
  share = float(pull[near].sum())
  x = float((pull * near * (columns + 0.5)).sum() / share) * 100 / gridColumns
  y = float((pull * near * (rows + 0.5)).sum() / share) * 100 / gridRows
  return x, y, share


def described(things):
  """What a frame holds, in words: people with their place and size, then faces, then the rest counted."""
  people = [thing for thing in things if thing.name == "person"]
  faces = [thing for thing in things if thing.name == "human face"]
  parts = []
  if people:
    parts.append(f"{len(people)} {'person' if len(people) == 1 else 'people'}: " + ", ".join(
      f"{placeOf(one.box).removeprefix('the ')} ({one.height:.0f}% of the height)" for one in sorted(people, key=lambda one: one.box[0])))
  if faces:
    parts.append(f"{len(faces)} face{'s' if len(faces) != 1 else ''}" + ("" if people else ": " + ", ".join(placeOf(one.box) for one in faces)))
  others = {}
  for thing in things:
    if thing.name not in ("person", "human face", "mouth", "hand"):
      others.setdefault(thing.name, []).append(thing)
  parts += [f"{name} at {', '.join(placeOf(one.box) for one in ones[:3])}" for name, ones in others.items()]
  return "; ".join(parts)

