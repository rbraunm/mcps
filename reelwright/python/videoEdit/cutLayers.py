"""The layers of a cut: what of each shot reaches the screen on each frame, and where its picture lies.

Tracks are layers from the bottom. On a frame, the layers are the shots that cover it, and the stack starts from
opaque black. A layer's alpha on a pixel is its picture's own alpha there (255 inside a picture without an alpha
channel, 0 outside the picture) times its opacity level, the product divided by 255 and rounded down. Its opacity
level on a frame is its track's opacity times its own, times 255, rounded to the nearest whole number. The stack
with the layer on it is, per pixel and per channel of R'G'B' at full range in 8 bits,
round((below * (255 - alpha) + blended * alpha) / 255), blended being the layer's own level for the blend mode
normal and the blend mode's formula of the level below and the layer's for any other.

A layer hides everything below it on a frame when it is laid on with normal, its opacity level is 255, its source
has no alpha channel and its picture covers every pixel of the frame. What is hidden is not rendered, so the pieces
of a render are bounded wherever the layers that reach the screen change.

The picture of a shot is its source's, fitted inside the frame and centred. A shot whose transform keyframes all
hold the values of no transform is placed so, on whole pixels. Any other shot is resampled: its source is scaled
once to the size the fitted picture has at the largest of the shot's scale keyframes, and every pixel of the frame
then takes the bilinear mean of the four pixels of that picture around the point the transform maps the pixel's
centre back to. Beyond an edge of the picture, or of what crop leaves of it, the colour at the edge goes on and the
alpha falls to 0 over one pixel of that picture."""
import dataclasses
import math
from fractions import Fraction

from videoEdit import keyframes
from videoEdit.blendModes import normal
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceFrames import displaySize
from videoEdit.timelineModel import cropSides

opaque = 255
transformValues = ("positionX", "positionY", "scale", "rotation", "anchorX", "anchorY", *cropSides)
noTransform = tuple(Fraction(1 if name == "scale" else 0) for name in transformValues)
# The picture of a shot at its largest scale is scaled to in one step and held in memory once per frame.
largestPictureSide = 16384
# By how much of a pixel a picture turned by other than quarter turns has to reach past the frame's corners to
# count as covering them: its place is worked out in binary fractions there.
turnedMargin = 1e-6
quarterTurns = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}
nowhere = -1e9


def rounded(value):
  """A fraction rounded to the nearest whole number, a half upwards."""
  return math.floor(value + Fraction(1, 2))


def fittedBox(video, size):
  """(width, height, left, top) of a source's picture scaled to fit inside a frame, keeping its shape, centred;
  width and height even, as the frame's are, so that the centre falls between whole pixels."""
  displayWidth, displayHeight = displaySize(video)
  scale = min(Fraction(size[0], displayWidth), Fraction(size[1], displayHeight))
  width, height = (min(limit, max(2, 2 * round(length * scale / 2))) for length, limit in
    ((displayWidth, size[0]), (displayHeight, size[1])))
  return width, height, (size[0] - width) // 2, (size[1] - height) // 2


@dataclasses.dataclass(frozen=True)
class Layout:
  """Where a shot's picture lies in a render of one size. box is its fitted picture in the timeline's frame
  (width, height, left, top); ratio the render's pixels per pixel of the timeline, across and down; picture the
  size the source is scaled to for resampling."""
  frame: tuple
  size: tuple
  box: tuple
  largestScale: Fraction

  @property
  def ratio(self):
    return Fraction(self.size[0], self.frame[0]), Fraction(self.size[1], self.frame[1])

  @property
  def placed(self):
    """(width, height, left, top) of the untransformed picture in the render, on whole pixels."""
    (across, down), (width, height, left, top) = self.ratio, self.box
    edges = [rounded(edge) for edge in (left * across, (left + width) * across, top * down, (top + height) * down)]
    return max(1, edges[1] - edges[0]), max(1, edges[3] - edges[2]), edges[0], edges[2]

  @property
  def picture(self):
    return tuple(max(1, rounded(side * ratio * self.largestScale)) for side, ratio in zip(self.box, self.ratio))

  @property
  def perPixel(self):
    """How many pixels of the resampled picture one pixel of the fitted picture in the timeline's frame is."""
    return tuple(Fraction(side, fitted) for side, fitted in zip(self.picture, self.box))

  @property
  def downFactors(self):
    """(what the picture's row moves by per column of the render for each unit its column moves per row, the same
    the other way round): the two numbers by which a turn's four factors follow from two of them."""
    (across, down), (perColumn, perRow) = self.ratio, self.perPixel
    return -(perRow * down) / (perColumn * across), (perRow * across) / (perColumn * down)

  def sampling(self, values):
    """(columnPerColumn, columnPerRow, column0, row0, lowColumn, highColumn, lowRow, highRow): pixel (X, Y) of the
    render takes the resampled picture at column columnPerColumn * X + columnPerRow * Y + column0 and at row
    downFactors[0] * columnPerRow * X + downFactors[1] * columnPerColumn * Y + row0, both held between the low and
    high that crop leaves. Exact fractions for a picture turned by whole quarter turns or not at all."""
    positionX, positionY, scale, rotation, anchorX, anchorY, cropLeft, cropTop, cropRight, cropBottom = values
    (across, down), (perColumn, perRow) = self.ratio, self.perPixel
    width, height, left, top = self.box
    if rotation % 360 in quarterTurns:
      cosine, sine = (Fraction(part) for part in quarterTurns[rotation % 360])
    else:
      cosine, sine, scale = math.cos(math.radians(rotation)), math.sin(math.radians(rotation)), float(scale)
    pivot = (Fraction(self.frame[0], 2) + anchorX, Fraction(self.frame[1], 2) + anchorY)
    fromPivot = (1 / (2 * across) - pivot[0] - positionX, 1 / (2 * down) - pivot[1] - positionY)
    column0 = perColumn * (pivot[0] - left + (cosine * fromPivot[0] + sine * fromPivot[1]) / scale) - Fraction(1, 2)
    row0 = perRow * (pivot[1] - top + (-sine * fromPivot[0] + cosine * fromPivot[1]) / scale) - Fraction(1, 2)
    kept = [cropLeft * perColumn, self.picture[0] - 1 - cropRight * perColumn, cropTop * perRow,
      self.picture[1] - 1 - cropBottom * perRow]
    if kept[0] > kept[1] or kept[2] > kept[3]:
      kept = [nowhere] * 4
    return (perColumn * cosine / (scale * across), perColumn * sine / (scale * down), column0, row0, *kept)

  def corners(self, sampled, points):
    """Where the resampled picture is taken for pixels of the render, each (column, row)."""
    columnPerColumn, columnPerRow, column0, row0 = sampled[:4]
    perColumn, perRow = self.downFactors
    return [(columnPerColumn * x + columnPerRow * y + column0,
      perColumn * columnPerRow * x + perRow * columnPerColumn * y + row0) for x, y in points]


def frameCorners(size):
  return [(x, y) for x in (0, size[0] - 1) for y in (0, size[1] - 1)]


def coversFrame(layout, values):
  """Whether a resampled picture is opaque on every pixel of the frame: the frame's four corner pixels take it
  from inside what crop leaves of it."""
  sampled = layout.sampling(values)
  margin = 0 if values[3] % 360 in quarterTurns else turnedMargin
  return all(sampled[4] + margin <= column <= sampled[5] - margin and sampled[6] + margin <= row <= sampled[7] - margin
    for column, row in layout.corners(sampled, frameCorners(layout.size)))


def outsideFrame(layout, values):
  """Whether a resampled picture leaves every pixel of the frame untouched, to within a pixel: the part of it that
  has any alpha and the frame, each a four-sided shape with straight sides, lie apart along a side of one of
  them."""
  sampled = layout.sampling(values)
  if sampled[4] == nowhere:
    return True
  taken = layout.corners(sampled, frameCorners(layout.size))
  lows, highs = (sampled[4] - 1, sampled[6] - 1), (sampled[5] + 1, sampled[7] + 1)
  if any(max(point[axis] for point in taken) <= lows[axis] or min(point[axis] for point in taken) >= highs[axis]
      for axis in (0, 1)):
    return True
  columnPerColumn, columnPerRow, column0, row0 = sampled[:4]
  rowPerColumn, rowPerRow = (factor * other for factor, other in zip(layout.downFactors, (columnPerRow, columnPerColumn)))
  across = columnPerColumn * rowPerRow - columnPerRow * rowPerColumn
  shown = [((rowPerRow * (column - column0) - columnPerRow * (row - row0)) / across,
    (-rowPerColumn * (column - column0) + columnPerColumn * (row - row0)) / across)
    for column in (lows[0], highs[0]) for row in (lows[1], highs[1])]
  return any(max(point[axis] for point in shown) <= 0 or min(point[axis] for point in shown) >= layout.size[axis] - 1
    for axis in (0, 1))


@dataclasses.dataclass(frozen=True)
class LayerFacts:
  """What a shot's active take puts on the screen: its library entry, the source time on the shot's first frame,
  and its picture's fitted box in the timeline's frame; or the problem that keeps it from showing."""
  source: object
  start: Fraction
  box: tuple
  hasAlpha: bool
  problem: str | None

  @property
  def isStill(self):
    return self.source.kind == "still"


@dataclasses.dataclass(frozen=True, eq=False)
class Piece:
  """Frames first to end - 1 of the timeline, over which the same layers reach the screen: entries from the
  bottom, none for a stretch that stays black."""
  first: int
  end: int
  layers: tuple

  @property
  def frames(self):
    return self.end - self.first

  @property
  def shots(self):
    return [entry.shot for entry in self.layers]


def cutsBetween(pieces):
  """The cuts among pieces in order, each (piece before, piece after): where a layer that reaches the screen starts
  or one that reached it ends. A piece that ends only because a layer above came to hide what is below it, or
  ceased to, ends on no cut: the picture goes on."""
  return [(earlier, later) for earlier, later in zip(pieces, pieces[1:])
    if any(entry.end == later.first for entry in earlier.layers) or any(entry.start == later.first for entry in later.layers)]


def runsOf(values, first):
  """[(first frame, frame after the last, value)] of a list of one value a frame, from frame first on."""
  runs = []
  for offset, value in enumerate(values):
    if runs and runs[-1][2] == value:
      runs[-1] = (runs[-1][0], first + offset + 1, value)
    else:
      runs.append((first + offset, first + offset + 1, value))
  return runs


class Layers:
  """The layers of one timeline as one tool call sees them."""

  def __init__(self, context, timeline):
    self.context = context
    self.timeline = timeline
    self.trackOf = {entry.shot: track for track in timeline.tracks for entry in track.entries}
    self.known = {}

  def facts(self, entry):
    if entry.shot not in self.known:
      take = entry.activeTake
      try:
        start = self.context.requireFits(self.timeline, entry, take)
        source = self.context.source(take.source)
        video = source.measured.video
        box = fittedBox(video, (self.timeline.width, self.timeline.height))
        largest = self.largestScale(entry)
        if self.isTransformed(entry) and max(box[0], box[1]) * largest > largestPictureSide:
          raise ProjectError(f"shot {entry.shot} scaled by {formatTime(largest)} is a picture of "
            f"{rounded(box[0] * largest)} by {rounded(box[1] * largest)} pixels; the largest handled is "
            f"{largestPictureSide} a side")
        self.known[entry.shot] = LayerFacts(source, start, box, self.context.tools.pixelFormat(video.pixelFormat)[2],
          None)
      except (ProjectError, MediaError) as error:
        self.known[entry.shot] = LayerFacts(None, None, None, False, str(error))
    return self.known[entry.shot]

  def shown(self, entry):
    """The facts of a shot that is to be rendered; its problem stops the tool."""
    facts = self.facts(entry)
    if facts.problem is not None:
      raise ProjectError(facts.problem)
    return facts

  def blend(self, entry):
    return self.timeline.blendOf(self.trackOf[entry.shot], entry)

  def levels(self, entry, first, end):
    """The opacity level, 0 to 255, of a shot on each of the timeline's frames first to end - 1."""
    track = self.trackOf[entry.shot]
    return [rounded(opaque * ofTrack * ofShot) for ofTrack, ofShot in zip(keyframes.valuesOver(track.opacity, first, end),
      keyframes.valuesOver(entry.opacity, first - entry.start, end - entry.start))]

  def isTransformed(self, entry):
    """Whether a shot is resampled: any of its transform keyframes holds another value than no transform has."""
    return any(level != identity for name, identity in zip(transformValues, noTransform)
      for level in keyframes.levelsOf(entry.value(name)))

  def largestScale(self, entry):
    return max(keyframes.levelsOf(entry.value("scale")))

  def placements(self, entry, first, end):
    """The ten values of a shot's transform on each of the timeline's frames first to end - 1."""
    curves = [keyframes.valuesOver(entry.value(name), first - entry.start, end - entry.start) for name in transformValues]
    return list(zip(*curves))

  def layout(self, entry, size):
    return Layout((self.timeline.width, self.timeline.height), size, self.facts(entry).box, self.largestScale(entry))

  def ownLayout(self, entry):
    return self.layout(entry, (self.timeline.width, self.timeline.height))

  def covering(self, entry, first, end):
    """Per frame first to end - 1, whether a shot hides everything below it there."""
    facts = self.facts(entry)
    if facts.problem is not None or facts.hasAlpha or self.blend(entry) != normal:
      return [False] * (end - first)
    full = [level == opaque for level in self.levels(entry, first, end)]
    if not self.isTransformed(entry):
      whole = facts.box == (self.timeline.width, self.timeline.height, 0, 0)
      return [whole and level for level in full]
    layout, coverage = self.ownLayout(entry), {}
    covers = lambda values: coverage.setdefault(values, coversFrame(layout, values))
    return [level and covers(values) for level, values in zip(full, self.placements(entry, first, end))]

  def outside(self, entry, first, end):
    """Per frame first to end - 1, whether a shot's picture lies wholly outside the frame there."""
    if self.facts(entry).problem is not None or not self.isTransformed(entry):
      return [False] * (end - first)
    layout, found = self.ownLayout(entry), {}
    return [found.setdefault(values, outsideFrame(layout, values)) for values in self.placements(entry, first, end)]

  def pieces(self, first, end):
    """The stretch from frame first up to, not including, frame end, cut into pieces."""
    timeline = self.timeline
    edges = sorted({first, end} | {edge for entry in timeline.entries for edge in (entry.start, entry.end)
      if first < edge < end})
    # Per track from the bottom, its entries and how many of them end at or before the edge the walk has reached.
    walked = [[track.entries, 0] for track in timeline.tracks]
    pieces = []
    for start, stop in zip(edges, edges[1:]):
      present = []
      for track in walked:
        entries = track[0]
        while track[1] < len(entries) and entries[track[1]].end <= start:
          track[1] += 1
        if track[1] < len(entries) and entries[track[1]].start <= start:
          present.append(entries[track[1]])
      # The lowest layer that reaches the screen on each frame: the topmost one that hides what is below it.
      lowest = [0] * (stop - start)
      for place, entry in enumerate(present[1:], 1):
        lowest = [place if covers else below for covers, below in zip(self.covering(entry, start, stop), lowest)]
      for runFirst, runEnd, place in runsOf(lowest, start):
        layers = tuple(present[place:])
        if pieces and len(pieces[-1].layers) == len(layers) and all(
            was is now for was, now in zip(pieces[-1].layers, layers)):
          pieces[-1] = Piece(pieces[-1].first, runEnd, layers)
        else:
          pieces.append(Piece(runFirst, runEnd, layers))
    return pieces
