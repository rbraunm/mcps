"""The layers of a cut: what of each shot reaches the screen on each frame, and where its picture lies.

Tracks are layers from the bottom. On a frame, the layers are the shots that cover it, and the stack starts from
opaque black. A layer's alpha on a pixel is its picture's own alpha there (1 inside a picture without an alpha channel,
0 outside the picture) times its opacity, which on a frame is its track's times its own. The stack with the layer on it
is, per pixel and per channel, below * (1 - alpha) + blended * alpha, blended being the layer's own level for the blend
mode normal and the blend mode's formula of the level below and the layer's for any other (compositor.py).

A layer hides everything below it on a frame when it is laid on with normal, its opacity is 1, every pixel
of its source is opaque (as the whole decode at logging found it) and its picture covers every pixel of the frame.
What is hidden is not rendered, so the pieces of a render are bounded wherever the layers that reach the screen
change.

The picture of a shot is its source's, fitted inside the frame and centred. A shot whose transform keyframes all
hold the values of no transform is placed so, on whole pixels. Any other shot is resampled: its source is scaled
once to the size the fitted picture has at the largest of the shot's scale keyframes, and every pixel of the frame
then takes the bilinear mean of the four pixels of that picture around the point the transform maps the pixel's
centre back to. Beyond an edge of the picture, or of what crop leaves of it, the colour at the edge goes on and the
alpha falls to 0 over one pixel of that picture.

A transition is a layer of its own on the frames it lies on: the stack below with the outgoing shot laid on it and
the same stack with the incoming shot laid on it, mixed pixel by pixel by how far the transition has gone.
Layers above are laid on the result. On the transition's frames each of its two shots is shown beyond its own
frames by its handle: its source going on at its speed, or its edge frame held.

Of the scaled picture only the part the frames of a piece take pixels from is made: what a frame costs follows what it
shows, not how large the whole picture is.

A piece also ends where a layer's source turns round in time (a speed that changes sign), so that within a piece
every layer goes through its source one way; and a layer that goes backwards is cut into pieces short enough for
its frames to be held in memory while their order is turned round.

A shot with masks (shotMasks.py) shows where they leave it: their levels are multiplied into its alpha once it is
placed, so it hides nothing below it. A shot that is the matte of another is drawn for that shot's frames whether
or not it reaches the screen itself, and a shot whose masks change from frame to frame is cut into pieces like one
whose transform moves.

A shot that is keyed, by its own look or its track's (shotLooks.py), hides nothing below it either, and a shot
whose look changes from frame to frame, as every grain does, is cut into pieces likewise."""
import bisect
import dataclasses
import functools
import math
from fractions import Fraction

from videoEdit import keyframes, shotColour, shotLooks, shotMasks, shotTime, shotTitles
from videoEdit.blendModes import normal
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError
from videoEdit.sceneSpace import Space
from videoEdit.timelineModel import cropSides, standing

transformValues = ("positionX", "positionY", "scale", "rotation", "anchorX", "anchorY", *cropSides)
noTransform = tuple(Fraction(1 if name == "scale" else 0) for name in transformValues)
# The picture of a shot at its largest scale is scaled to in one step and held in memory once per frame.
largestPictureSide = 16384
# By how much of a pixel a picture turned by other than quarter turns has to reach past the frame's corners to
# count as covering them: its place is worked out in binary fractions there.
turnedMargin = 1e-6
quarterTurns = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}
nowhere = -1e9
# The effects under which a picture that fills the frame no longer covers all of it.
uncovering = ("displace", "wave", "twirl", "bulge", "lens", "corners", "pins", "trails")
# The frames of a layer that plays backwards are held in memory, as decoded, while their order is turned round: at
# most this many bytes of them a piece, at four bytes a pixel.
reversedBytes = 1 << 29
# A shot whose transform changes is cut into pieces of at most this many frames, counted from its first, so
# that a change of one of its keyframes renders the frames about it again and not the whole shot.
placedFrames = 96
# Such a piece is also cut where the part of the scaled picture the frame takes pixels from has grown or shrunk
# to this many times its area at the piece's start: the whole piece is resampled from the part its frames take
# between them, so a piece that zooms far would cost on every frame what its widest frame costs.
takenGrowth = 2


def rounded(value):
  """A fraction rounded to the nearest whole number, a half upwards."""
  return math.floor(value + Fraction(1, 2))


def fittedBox(shown, size):
  """(width, height, left, top) of a picture of a display size scaled to fit inside a frame, keeping its shape,
  centred; width and height even, as the frame's are, so that the centre falls between whole pixels."""
  displayWidth, displayHeight = shown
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

  @functools.cached_property
  def ratio(self):
    return Fraction(self.size[0], self.frame[0]), Fraction(self.size[1], self.frame[1])

  @functools.cached_property
  def placed(self):
    """(width, height, left, top) of the untransformed picture in the render, on whole pixels."""
    (across, down), (width, height, left, top) = self.ratio, self.box
    edges = [rounded(edge) for edge in (left * across, (left + width) * across, top * down, (top + height) * down)]
    return max(1, edges[1] - edges[0]), max(1, edges[3] - edges[2]), edges[0], edges[2]

  @functools.cached_property
  def picture(self):
    return tuple(max(1, rounded(side * ratio * self.largestScale)) for side, ratio in zip(self.box, self.ratio))

  @functools.cached_property
  def perPixel(self):
    """How many pixels of the resampled picture one pixel of the fitted picture in the timeline's frame is."""
    return tuple(Fraction(side, fitted) for side, fitted in zip(self.picture, self.box))

  @functools.cached_property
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

  def taken(self, placements):
    """(left, top, width, height) of the part of the resampled picture that a render's pixels are taken from on the
    frames of a piece. Every pixel's place lies between the places of the frame's four corner pixels; a pixel takes
    the mean of the pixels either side of its place; and one pixel more either way allows for the 256th of a pixel
    a place is kept to. Held inside the picture, and at least a pixel of it."""
    points = [point for values in dict.fromkeys(placements)
      for point in self.corners(self.sampling(values), frameCorners(self.size))]
    bounds = []
    for axis, side in enumerate(self.picture):
      low = min(max(math.floor(min(point[axis] for point in points)) - 1, 0), side - 1)
      bounds.append((low, max(min(math.ceil(max(point[axis] for point in points)) + 2, side), low + 1)))
    return bounds[0][0], bounds[1][0], bounds[0][1] - bounds[0][0], bounds[1][1] - bounds[1][0]

  def corners(self, sampled, points):
    """Where the resampled picture is taken for pixels of the render, each (column, row)."""
    columnPerColumn, columnPerRow, column0, row0 = sampled[:4]
    perColumn, perRow = self.downFactors
    return [(columnPerColumn * x + columnPerRow * y + column0,
      perColumn * columnPerRow * x + perRow * columnPerColumn * y + row0) for x, y in points]


# Where a shot whose transform moves is cut is worked out from the part taken on every one of its frames, for the
# whole timeline, by every call that looks at the cut: what was worked out once in a server's life is kept.
@functools.lru_cache(maxsize=65536)
def takenOn(layout, values):
  """Layout.taken for one frame's values."""
  return layout.taken((values,))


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


def betweenPixels(layout, values):
  """Whether a resampled picture reaches no pixel of the frame though it lies in it: no pixel's centre is taken
  from inside the picture or from the one pixel around it over which its alpha falls to 0. A picture scaled to
  under a pixel across, or cropped to a sliver, falls between the centres of the frame's pixels, and by the rule
  that a pixel takes the picture at its centre it then draws nothing. Row by row of the frame, the columns whose
  centres are taken from inside are those between two bounds, and the question is whether a whole number lies
  between them."""
  sampled = layout.sampling(values)
  if sampled[4] == nowhere:
    return False
  columnPerColumn, columnPerRow, column0, row0 = sampled[:4]
  rowPerColumn, rowPerRow = (factor * other for factor, other in zip(layout.downFactors, (columnPerRow, columnPerColumn)))
  inside = ((columnPerColumn, columnPerRow, column0, sampled[4] - 1, sampled[5] + 1),
    (rowPerColumn, rowPerRow, row0, sampled[6] - 1, sampled[7] + 1))
  across = columnPerColumn * rowPerRow - columnPerRow * rowPerColumn
  # The rows of the frame the picture's four corners, with the pixel around it, lie between.
  rows = [(-rowPerColumn * (column - column0) + columnPerColumn * (row - row0)) / across
    for column in (inside[0][3], inside[0][4]) for row in (inside[1][3], inside[1][4])]
  first, last = max(0, math.floor(min(rows))), min(layout.size[1] - 1, math.ceil(max(rows)))
  for y in sorted(range(first, last + 1), key=lambda row: abs(2 * row - first - last)):
    low, high = -1, layout.size[0]
    for perColumn, perRow, start, lowest, highest in inside:
      taken = perRow * y + start
      if perColumn == 0:
        if not lowest < taken < highest:
          low, high = 0, 0
      else:
        bounds = sorted(((lowest - taken) / perColumn, (highest - taken) / perColumn))
        low, high = max(low, bounds[0]), min(high, bounds[1])
    if math.floor(low) + 1 < high:
      return False
  return True


@dataclasses.dataclass(frozen=True)
class LayerFacts:
  """What a shot's active take puts on the screen: its library entry, or the timeline it shows where it shows
  one, or its title as it is laid out in the timeline's frame; the source time on the shot's first frame, and its
  picture's fitted box in the timeline's frame; or the problem that keeps it from showing."""
  source: object
  inner: object
  start: Fraction
  box: tuple
  hasAlpha: bool
  problem: str | None
  title: object = None
  fill: str | None = None
  drawing: object = None

  @property
  def isStill(self):
    return self.source is not None and self.source.kind == "still"

  @property
  def isAdjustment(self):
    """Whether the shot has no picture of its own and works on the frame below it."""
    return (self.source is None and self.inner is None and self.title is None and self.fill is None and self.drawing is None
      and self.problem is None)

  @property
  def pixels(self):
    """(width, height) of the frames the take's source is decoded or composited as."""
    return (self.inner.width, self.inner.height) if self.source is None else (self.source.measured.video.width,
      self.source.measured.video.height)


@dataclasses.dataclass(frozen=True, eq=False)
class Change:
  """A transition as a layer: the frames over which one shot of a track gives way to the next, both being shown."""
  outgoing: object
  incoming: object

  @property
  def transition(self):
    return self.incoming.transition

  @property
  def cut(self):
    return self.incoming.start

  @property
  def first(self):
    return self.cut - self.transition.before

  @property
  def end(self):
    return self.cut + self.transition.after

  @property
  def entries(self):
    return (self.outgoing, self.incoming)


def entriesOf(layer):
  """The shots of a layer of a piece: the shot itself, or the two of a transition, the outgoing one first."""
  return layer.entries if isinstance(layer, Change) else (layer,)


@dataclasses.dataclass(frozen=True, eq=False)
class Piece:
  """Frames first to end - 1 of the timeline, over which the same layers reach the screen, from the bottom: each a
  shot or a transition between two shots of a track; none for a stretch that stays black."""
  first: int
  end: int
  layers: tuple

  @property
  def frames(self):
    return self.end - self.first

  @property
  def entries(self):
    return [entry for layer in self.layers for entry in entriesOf(layer)]

  @property
  def shots(self):
    return [entry.shot for entry in self.entries]

  @property
  def names(self):
    """What each layer is called where a frame is labelled: its shot's number, or 3>4 for a transition. Where slots of a film's plan are among
    the layers, those alone, each by its name and what stands in it, as 6.4 layout: that is what notes are given against."""
    slots = [f"{entry.plan.name} {standing(entry)}" for layer in self.layers for entry in entriesOf(layer) if entry.plan is not None]
    return slots or [">".join(str(entry.shot) for entry in entriesOf(layer)) for layer in self.layers]


def shownStretches(pieces):
  """Pieces with those joined that follow one another and have the same layers: a shot is cut into several pieces
  where its transform moves, its time turns round or a transition's handle ends, and to whoever looks at the cut
  those are one stretch of it."""
  joined = []
  for piece in pieces:
    if joined and joined[-1].end == piece.first and len(joined[-1].layers) == len(piece.layers) and all(
        was is now for was, now in zip(joined[-1].layers, piece.layers)):
      joined[-1] = Piece(joined[-1].first, piece.end, piece.layers)
    else:
      joined.append(piece)
  return joined


@dataclasses.dataclass(frozen=True)
class Cut:
  """A cut: the frame it is on, the shots on screen on the frame before it and on it, from the bottom, and the
  transitions that lie about it. A transition whose cut it is counts before it as its outgoing shot alone and from
  it on as its incoming shot alone."""
  frame: int
  before: list
  after: list
  changes: list


def cutsAmong(pieces):
  """The cuts among the pieces of a whole cut, in order: every frame on which a layer that reaches the screen
  starts or one that reached it ends, and the cut of every transition that reaches the screen, which is the frame
  its incoming shot starts on. A piece that ends only because a layer above came to hide what is below it, or
  ceased to, or because a transition's frames begin or end, or because a layer's source turns round, ends on no
  cut: the picture goes on."""
  found = {}
  for earlier, later in zip(pieces, pieces[1:]):
    arriving = [layer.incoming for layer in earlier.layers if isinstance(layer, Change)]
    departing = [layer.outgoing for layer in later.layers if isinstance(layer, Change)]
    if any(not isinstance(layer, Change) and layer.end == later.first and all(layer is not other for other in departing)
        for layer in earlier.layers) or any(not isinstance(layer, Change) and layer.start == later.first
        and all(layer is not other for other in arriving) for layer in later.layers):
      found.setdefault(later.first, [])
  for piece in pieces:
    for layer in piece.layers:
      if isinstance(layer, Change) and all(layer is not other for other in found.setdefault(layer.cut, [])):
        found[layer.cut].append(layer)
  firsts = [piece.first for piece in pieces]
  shotsOn = lambda frame, cut, side: [entry.shot for layer in pieces[bisect.bisect_right(firsts, frame) - 1].layers
    for entry in ((layer.entries[side],) if isinstance(layer, Change) and layer.cut == cut else entriesOf(layer))]
  return [Cut(frame, shotsOn(frame - 1, frame, 0), shotsOn(frame, frame, 1), changes)
    for frame, changes in sorted(found.items())]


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
    self.reaches = {}
    self.inners = {}
    self.space = Space(self)

  def facts(self, entry):
    if entry.shot not in self.known:
      take = entry.activeTake
      try:
        start = self.context.requireFits(self.timeline, entry, take)
        whole = (self.timeline.width, self.timeline.height)
        box = fittedBox(self.context.shownSize(take), whole) if take.showsMedia else (*whole, 0, 0)
        if take.isAdjustment:
          self.known[entry.shot] = LayerFacts(None, None, start, box, False, None)
        elif take.isFill:
          self.known[entry.shot] = LayerFacts(None, None, start, box, False, None, fill=take.fill)
        elif take.drawing is not None:
          self.known[entry.shot] = LayerFacts(None, None, start, box, True, None, drawing=take.drawing)
        elif take.isTitle:
          # A title's picture is the timeline's frame, transparent wherever nothing is drawn.
          self.known[entry.shot] = LayerFacts(None, None, start, box, True, None,
            self.context.laidOutTitle(self.timeline, take.title))
        elif take.timeline is not None:
          self.known[entry.shot] = LayerFacts(None, self.context.timeline(take.timeline), start, box, False, None)
        else:
          source = self.context.source(take.source)
          self.known[entry.shot] = LayerFacts(source, None, start, box, not source.measured.video.opaque, None)
      except (ProjectError, MediaError) as error:
        self.known[entry.shot] = LayerFacts(None, None, None, None, False, str(error))
    return self.known[entry.shot]

  def shown(self, entry):
    """The facts of a shot that is to be rendered; its problem stops the tool."""
    facts = self.facts(entry)
    if facts.problem is not None:
      raise ProjectError(facts.problem)
    return facts

  def blend(self, entry):
    return self.timeline.blendOf(self.trackOf[entry.shot], entry)

  def reach(self, entry):
    """Timeline.reach of a shot, worked out once."""
    if entry.shot not in self.reaches:
      self.reaches[entry.shot] = self.timeline.reach(entry)
    return self.reaches[entry.shot]

  def span(self, entry):
    """(first frame, frame after the last) of the timeline on which a shot is shown, its own and those the
    transitions at its ends show of it beyond them."""
    before, after, _, _ = self.reach(entry)
    return entry.start - before, entry.end + after

  def times(self, entry, first, end):
    """The source time a shot shows on each of the timeline's frames first to end - 1: by its speed on its own
    frames and on those a transition shows of it beyond them, and standing on its edge frame's where the
    transition holds that frame."""
    _, _, heldBefore, heldAfter = self.reach(entry)
    # A shot on twos or threes holds each of its pictures for so many frames, whatever moves it in the frame.
    held = lambda frame: entry.start + (frame - entry.start) // entry.step * entry.step
    frames = [max(frame, entry.start) if heldBefore else frame for frame in range(first, end)]
    frames = [min(frame, entry.end - 1) if heldAfter else frame for frame in frames]
    frames = [held(frame) for frame in frames]
    offsets = shotTime.offsets(entry.speed, min(frames) - entry.start, max(frames) + 1 - entry.start,
      self.timeline.frameRate)
    start = self.shown(entry).start
    return [start + offsets[frame - min(frames)] for frame in frames]

  def framesShown(self, entry, first, end):
    """The frame of its source a shot shows on each of the timeline's frames first to end - 1."""
    return [self.context.frameOf(entry.activeTake, time) for time in self.times(entry, first, end)]

  def mostReversed(self, entry):
    """How many frames of a shot that plays backwards one piece holds."""
    width, height = self.shown(entry).pixels
    return max(1, reversedBytes // (4 * width * height))

  def matteOf(self, mask, first, end):
    """The shot a matte names, where it lies on the timeline's frames first to end - 1; None where it does not: off
    its own frames a matte is empty. The frames are a piece's or lie within one, and a piece ends where any shot
    does."""
    entry = self.timeline.located(mask.matteShot)[1]
    if entry.end <= first or entry.start >= end:
      return None
    if not entry.start <= first < end <= entry.end:
      raise ProjectError(f"frames {first} to {end - 1} lie across an end of shot {entry.shot}, a matte: a matte is "
        "drawn a piece at a time")
    return entry

  def drawnWith(self, entries, first, end):
    """Shots with the shots that are their mattes on the timeline's frames first to end - 1: all that is drawn to
    show them."""
    mattes = [self.matteOf(mask, first, end) for entry in entries for mask in entry.masks if mask.shape == "matte"]
    return [*entries, *(matte for matte in mattes if matte is not None)]

  def maskMaps(self, entry, mask, first, end, size):
    """Per frame first to end - 1 of the timeline, where the centres of a render's pixels lie in a drawn mask's own
    pixels, (a, b, c, d, e, f) as shotMasks.lineOf takes them: in the frame for a mask that stays there, and for one that moves with its
    shot where the shot's transform takes that pixel of the frame from."""
    layout = self.layout(entry, size)
    across, down = (float(ratio) for ratio in layout.ratio)
    plain = (1 / across, 0.0, 0.5 / across, 0.0, 1 / down, 0.5 / down)
    if mask.space == "frame" or not self.isTransformed(entry):
      return [plain] * (end - first)
    (perColumn, perRow), (rowPerColumn, rowPerRow), (_, _, left, top) = layout.perPixel, layout.downFactors, layout.box
    found = {}
    for values in dict.fromkeys(self.placements(entry, first, end)):
      columnPerColumn, columnPerRow, column0, row0 = layout.sampling(values)[:4]
      found[values] = tuple(float(number) for number in (columnPerColumn / perColumn, columnPerRow / perColumn,
        left + (column0 + Fraction(1, 2)) / perColumn, rowPerColumn * columnPerRow / perRow,
        rowPerRow * columnPerColumn / perRow, top + (row0 + Fraction(1, 2)) / perRow))
    return [found[values] for values in self.placements(entry, first, end)]

  def maskLine(self, entry, mask, frame, size):
    """Which pixels of a render of a size, [row, column], lie on a drawn mask's own line on a frame of the timeline."""
    values, = shotMasks.valuesOn(mask, frame - entry.start, frame + 1 - entry.start)
    return shotMasks.lineOf(mask, values, self.maskMaps(entry, mask, frame, frame + 1, size)[0], size)

  def colours(self, entry):
    """The colour settings that apply to a shot's picture, in their order, each with the frame its keyframes
    count from: the shot's own, then its track's, each after the grade it names."""
    return [*self.ownColours(entry), *self.withGrade(self.trackOf[entry.shot].colour, 0)]

  def ownColours(self, entry):
    return self.withGrade(entry.colour, entry.start)

  def withGrade(self, colour, base):
    return [*([] if colour.grade is None else [(self.context.grade(colour.grade), 0)]), (colour, base)]

  def coloursMove(self, entry, first, end):
    """Whether the numbers of a shot's colour settings change over the timeline's frames first to end - 1."""
    return any(shotColour.changes(colour, first - base, end - base) for colour, base in self.colours(entry))

  def looks(self, entry):
    """The looks that apply to a shot's picture, in their order, each with the frame its keyframes count from:
    the shot's own, then its track's."""
    return [(entry.look, entry.start), (self.trackOf[entry.shot].look, 0)]

  def looksMove(self, entry, first, end):
    """Whether what a shot's looks do changes over the timeline's frames first to end - 1."""
    return any(shotLooks.changes(look, first - base, end - base) for look, base in self.looks(entry)
      if not shotLooks.isNeutral(look))

  def effects(self, entry):
    """The effects on a shot's picture, in their order: its own, then its track's."""
    return [*entry.effects, *self.trackOf[entry.shot].effects]

  def changesByItself(self, entry, first, end):
    """Whether what lies between a shot's source and the stack changes over the timeline's frames first to end - 1 by its
    effects, its place in space, its motion as a text or its drawing's values."""
    if self.space.isFree(entry) or entry.activeTake.drawing is not None and any(keyframes.isKeyed(value) or keyframes.isDriven(value)
        for value in map(entry.activeTake.drawing.value, entry.activeTake.drawing.valueNames)):
      return True
    if entry.title is not None and entry.title.motion is not None or any(effect.kind in ("filmGrain", "celGrain") for effect in self.effects(entry)):
      return True
    return any(len(set(keyframes.valuesOver(value, first - base, end - base))) > 1 for effects, base in (
      (entry.effects, entry.start), (self.trackOf[entry.shot].effects, 0)) for effect in effects for value in effect.values.values())

  def isKeyed(self, entry):
    """Whether a key takes part of a shot's picture away: its own, or its track's."""
    return not entry.isAdjustment and any(look.key is not None for look, _ in self.looks(entry))

  def titleMoves(self, entry, first, end):
    """Whether the own numbers of the title a shot shows change over the timeline's frames first to end - 1."""
    title = self.facts(entry).title
    return title is not None and shotTitles.changes(title, first - entry.start, end - entry.start)

  def masksMove(self, entry, first, end):
    """Whether a shot's drawn masks change over the timeline's frames first to end - 1."""
    return any(len(set(shotMasks.valuesOn(mask, first - entry.start, end - entry.start))) > 1
      for mask in entry.masks if mask.shape != "matte")

  def innerPieceOf(self, entry, frame):
    """The place, among the pieces of the timeline a shot shows, of the one a frame of that timeline lies in."""
    if entry.shot not in self.inners:
      inner = self.facts(entry).inner
      self.inners[entry.shot] = [piece.first for piece in Layers(self.context, inner).pieces(0, inner.length)]
    return bisect.bisect_right(self.inners[entry.shot], frame)

  def turnsWithin(self, piece):
    """The frames inside a piece on which it is cut for its layers' sake: where a layer's source turns round, every
    so many frames of a layer that goes backwards, every so many frames of a shot whose transform moves, every so
    many of a shot whose masks, colour settings, look or title change, and where a timeline a shot shows goes from one
    of its own pieces to the next. A layer that cannot be shown cuts
    nothing; a still has no time. The shots that are mattes of the piece's are drawn with it and cut it likewise."""
    cuts = set()
    for entry in piece.entries:
      if self.masksMove(entry, piece.first, piece.end) or self.coloursMove(entry, piece.first, piece.end) or (
          self.titleMoves(entry, piece.first, piece.end)) or self.looksMove(entry, piece.first, piece.end) or (
          self.changesByItself(entry, piece.first, piece.end)):
        cuts.update(range(entry.start + (piece.first - entry.start) // shotMasks.maskedFrames * shotMasks.maskedFrames
          + shotMasks.maskedFrames, piece.end, shotMasks.maskedFrames))
    for entry in self.drawnWith(piece.entries, piece.first, piece.end):
      facts = self.facts(entry)
      if facts.problem is not None:
        continue
      if self.isTransformed(entry) and len(set(self.placements(entry, piece.first, piece.end))) > 1:
        cuts.update(frame for frame in self.movedCuts(entry, piece.first, piece.end) if piece.first < frame < piece.end)
      if facts.inner is not None:
        # The timeline a shot shows is composited in the shot's own piece, so a piece lies within one of that timeline's.
        shown = [self.innerPieceOf(entry, frame) for frame in self.framesShown(entry, piece.first, piece.end)]
        cuts.update(runFirst for runFirst, _, _ in runsOf(shown, piece.first)[1:])
      if facts.isStill or facts.isAdjustment or not any(level < 0 for level in keyframes.levelsOf(entry.speed)):
        continue
      times = self.times(entry, piece.first, piece.end)
      bounds = [0, *shotTime.turns(times), piece.frames]
      cuts.update(piece.first + place for place in bounds[1:-1])
      for runFirst, runEnd in zip(bounds, bounds[1:]):
        if shotTime.direction(times[runFirst:runEnd]) < 0:
          cuts.update(range(piece.first + runFirst + self.mostReversed(entry), piece.first + runEnd,
            self.mostReversed(entry)))
    return sorted(cut for cut in cuts if piece.first < cut < piece.end)

  def movedCuts(self, entry, first, end):
    """The frames, among the timeline's frames first to end - 1, on which a shot whose transform moves is cut:
    every placedFrames frames counted from its first, and within those wherever the part of its picture that the
    frame takes pixels from has grown or shrunk takenGrowth times since the cut before. Both are counted from the
    shot's own frames, so the cuts fall on the same frames whatever stretch of the cut is rendered."""
    layout, cuts = self.ownLayout(entry), []
    runs = range((first - entry.start) // placedFrames * placedFrames + entry.start, end, placedFrames)
    for runFirst in runs:
      cuts.append(runFirst)
      area = None
      for frame, values in enumerate(self.placements(entry, runFirst, min(end, runFirst + placedFrames)), runFirst):
        _, _, width, height = takenOn(layout, values)
        if area is not None and not area < takenGrowth * width * height < takenGrowth * takenGrowth * area:
          cuts.append(frame)
          area = None
        area = width * height if area is None else area
    return cuts

  def opacities(self, entry, first, end):
    """The opacity of a shot, 0 to 1, on each of the timeline's frames first to end - 1: its track's times its own."""
    return [ofTrack * ofShot for ofTrack, ofShot in zip(keyframes.valuesOver(self.trackOf[entry.shot].opacity, first, end),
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
    if facts.problem is not None or facts.hasAlpha or self.blend(entry) != normal or entry.masks or facts.isAdjustment or (
        self.isKeyed(entry)) or self.space.isFree(entry) or any(effect.kind in uncovering for effect in self.effects(entry)):
      return [False] * (end - first)
    full = [opacity == 1 for opacity in self.opacities(entry, first, end)]
    if not self.isTransformed(entry):
      whole = facts.box == (self.timeline.width, self.timeline.height, 0, 0)
      return [whole and level for level in full]
    layout, coverage = self.ownLayout(entry), {}
    covers = lambda values: coverage[values] if values in coverage else coverage.setdefault(values,
      coversFrame(layout, values))
    return [level and covers(values) for level, values in zip(full, self.placements(entry, first, end))]

  def hiding(self, layer, first, end):
    """Per frame first to end - 1, whether a layer hides everything below it there: a shot that does, or a
    transition between two shots that both do."""
    covered = [self.covering(entry, first, end) for entry in entriesOf(layer)]
    return [all(covers) for covers in zip(*covered)]

  def outside(self, entry, first, end):
    """Per frame first to end - 1, whether a shot's picture lies wholly outside the frame there."""
    return self.placedSo(entry, first, end, outsideFrame)

  def between(self, entry, first, end):
    """Per frame first to end - 1, whether a shot's picture falls between the centres of the frame's pixels
    there and so reaches none."""
    return self.placedSo(entry, first, end, betweenPixels)

  def placedSo(self, entry, first, end, holds):
    """Per frame first to end - 1, whether something holds of where a resampled shot's picture lies there."""
    if self.facts(entry).problem is not None or not self.isTransformed(entry):
      return [False] * (end - first)
    layout, found = self.ownLayout(entry), {}
    return [found[values] if values in found else found.setdefault(values, holds(layout, values))
      for values in self.placements(entry, first, end)]

  def progress(self, change, first, end):
    """How far a transition has gone on each of the timeline's frames first to end - 1, above 0 and below 1: frame
    j of its n frames, counted from 0, lies at (j + 1) / (n + 1) of the way, eased by its easing; the frame before
    it is all outgoing and the frame after it all incoming."""
    transition = change.transition
    return [keyframes.easings[transition.easing](Fraction(frame - change.first + 1, transition.frames + 1))
      for frame in range(first, end)]

  @functools.cached_property
  def laid(self):
    """Per track from the bottom, what lies on it, in order, each (first frame, frame after the last, layer): a
    transition on its frames, and a shot on the frames of its own that no transition lies on."""
    tracks = []
    for track in self.timeline.tracks:
      spans = []
      for place, entry in enumerate(track.entries):
        into = entry.transition
        following = track.entries[place + 1] if place + 1 < len(track.entries) else None
        out = following.transition if following is not None else None
        if into is not None:
          change = Change(track.entries[place - 1], entry)
          spans.append((change.first, change.end, change))
        own = (entry.start + (into.after if into else 0), entry.end - (out.before if out else 0))
        if own[0] < own[1]:
          spans.append((*own, entry))
      tracks.append(spans)
    return tracks

  def pieces(self, first, end):
    """The stretch from frame first up to, not including, frame end, cut into pieces."""
    edges = sorted({first, end} | {edge for spans in self.laid for start, stop, _ in spans for edge in (start, stop)
      if first < edge < end})
    # Per track from the bottom, what lies on it and how much of that ends at or before the edge the walk has
    # reached.
    walked = [[spans, 0] for spans in self.laid]
    pieces = []
    for start, stop in zip(edges, edges[1:]):
      present = []
      for track in walked:
        spans = track[0]
        while track[1] < len(spans) and spans[track[1]][1] <= start:
          track[1] += 1
        if track[1] < len(spans) and spans[track[1]][0] <= start:
          present.append(spans[track[1]][2])
      # The lowest layer that reaches the screen on each frame: the topmost one that hides what is below it.
      lowest = [0] * (stop - start)
      for place, layer in enumerate(present[1:], 1):
        lowest = [place if covers else below for covers, below in zip(self.hiding(layer, start, stop), lowest)]
      for runFirst, runEnd, place in runsOf(lowest, start):
        layers = tuple(present[place:])
        if pieces and len(pieces[-1].layers) == len(layers) and all(
            was is now for was, now in zip(pieces[-1].layers, layers)):
          pieces[-1] = Piece(pieces[-1].first, runEnd, layers)
        else:
          pieces.append(Piece(runFirst, runEnd, layers))
    whole = []
    for piece in pieces:
      bounds = [piece.first, *self.turnsWithin(piece), piece.end]
      whole += [Piece(start, stop, piece.layers) for start, stop in zip(bounds, bounds[1:])]
    return whole