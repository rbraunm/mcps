"""An exposure sheet worked out: what every column shows on a frame, and where."""
import bisect
import dataclasses
import math

import numpy

from artwork.curves import DrawingError
from artwork.edges import EdgeOfLight, ShadowOnGround
from artwork.evaluation import checkSwaps, combined, evaluated, moved, placedAt, placing, settingsOf, swapsOf, upright
from artwork.fire import fireShapes
from artwork.library import stylesFile
from landscapes.rules import rgbOf
from landscapes.shapes import Camera, Shining

curves = {"even": (0, 0, 1, 1), "ease": (0.42, 0, 0.58, 1), "in": (0.42, 0, 1, 1), "out": (0, 0, 0.58, 1)}
tracings = 3
placeMoves = ("x", "y", "scale", "stretch", "turn", "opacity", "left", "passed")
trailed = (-0.12, -0.3, -0.6)


def curved(curve, way):
  """The height of a Bezier curve from 0,0 to 1,1 where its breadth is the way gone."""
  x1, y1, x2, y2 = curve

  def at(first, second, share):
    rest = 1 - share
    return 3 * rest * rest * share * first + 3 * rest * share * share * second + share ** 3
  low, high = 0.0, 1.0
  for _ in range(40):
    middle = (low + high) / 2
    low, high = (middle, high) if at(x1, x2, middle) < way else (low, middle)
  return at(y1, y2, (low + high) / 2)


def keysAbout(keys, frame):
  """The two keys a frame lies between and how far it has gone from the first to the second: before the first key and after the last, that key twice."""
  after = bisect.bisect_right([key.frame for key in keys], frame)
  if after == 0 or after == len(keys):
    return keys[0 if after == 0 else -1], keys[0 if after == 0 else -1], 0.0
  first, second = keys[after - 1], keys[after]
  if first.way == "hold":
    return first, first, 0.0
  way = (frame - first.frame) / (second.frame - first.frame)
  return first, second, curved(curves.get(first.way, first.way) if isinstance(first.way, str) else first.way, way)


def valueAt(keys, frame):
  """A move's value on a frame: before its first key the first, after its last the last."""
  first, second, gone = keysAbout(keys, frame)
  return first.value + (second.value - first.value) * gone


def colourAt(colour, frame):
  """A light's colour on a frame: the one it has, or the one its keys have come to."""
  if isinstance(colour, str):
    return rgbOf(colour)
  first, second, gone = keysAbout(colour, frame)
  return rgbOf(first.value) + (rgbOf(second.value) - rgbOf(first.value)) * gone


def matrixBy(column, moves):
  """Where a column's moves put it, turned and scaled about its pivot."""
  place = [moves.get("x", column.pivot[0]), moves.get("y", column.pivot[1])]
  return combined(placing(place, moves.get("scale", 1.0), moves.get("stretch", 1.0), moves.get("turn", 0.0), column.flip),
    numpy.array([[1.0, 0, -column.pivot[0]], [0, 1.0, -column.pivot[1]]]))


def drawingAt(column, frame):
  after = bisect.bisect_right([drawing.frame for drawing in column.drawings], frame)
  return column.drawings[after - 1] if after else None


class ColumnState:
  """A column on one frame: what it shows, at which setting, by which matrix. Two frames of equal states look alike."""

  def __init__(self, library, column, frame, rate):
    self.drawing = drawingAt(column, frame)
    self.key = None
    if self.drawing is not None and self.drawing.fire is not None:
      self.burn(library, column, frame, rate)
    if self.drawing is None or self.drawing.part is None:
      return
    looked = frame - (frame - self.drawing.frame) % column.on
    moves = {name: valueAt(keys, looked) for name, keys in column.moves.items()}
    controls = library.part(self.drawing.part).controls
    settings = settingsOf(library, self.drawing.part, self.drawing.poses, self.drawing.set)
    for name, value in moves.items():
      control = name.removeprefix("set.")
      if name.startswith("set.") and control in controls:
        settings[control] = min(max(value, controls[control].least), controls[control].most)
    self.settings, self.opacity, self.passed = settings, moves.get("opacity", 1.0), moves.get("passed", 0.0)
    self.swaps = {**swapsOf(library, self.drawing.poses), **self.drawing.swap}
    for mark, swaps in column.swaps.items():
      now = [swap for swap in swaps if swap.frame <= frame]
      if now and now[-1].part and placedAt(library, self.drawing.part, mark)[1] is None:
        self.swaps[mark] = now[-1].part
    self.tracing = frame // column.redrawn % tracings if column.redrawn else 0
    self.matrix = matrixBy(column, moves)
    self.key = (column.id, self.drawing.part, tuple(sorted(settings.items())), tuple(sorted(self.swaps.items())),
      self.tracing, self.opacity, self.passed, column.palette, tuple(self.matrix.ravel().round(6)))
    self.palette = column.palette

  def burn(self, library, column, frame, rate):
    """A fire lies in the shot as its column moves it, and what has risen from it stays where it was then."""
    since = frame - self.drawing.frame
    self.number, looked = since // column.on, frame - since % column.on
    self.left = min(max(valueAt(column.moves["left"], looked), 0.0), 1.0) if "left" in column.moves else 1.0
    self.opacity = valueAt(column.moves["opacity"], looked) if "opacity" in column.moves else 1.0
    self.passed = valueAt(column.moves["passed"], looked) if "passed" in column.moves else 0.0
    self.where = lambda seconds: matrixBy(column, {name: valueAt(keys, max(looked + seconds * rate, self.drawing.frame)) for name,
      keys in column.moves.items()})
    self.matrix, self.palette = upright, column.palette
    self.key = (column.id, "fire", self.drawing.fire, self.number % library.fire(self.drawing.fire).cycle, self.left, self.opacity,
      self.passed, column.palette, tuple(value for seconds in (0, *trailed) for value in self.where(seconds).ravel().round(6)))

  def shapes(self, library, columnID, tolerance, matrix):
    """Its shapes, laid by a matrix: its own, or that with the camera's."""
    if self.drawing.fire is not None:
      shapes = [dataclasses.replace(shape, rings=[moved(matrix, ring) for ring in shape.rings], matrix=matrix) for shape in
        fireShapes(library, self.drawing.fire, self.drawing.set, self.number, self.left, self.where, tolerance, f"{columnID}/")]
      return [shape.lit(self.palette) for shape in shapes] if self.palette else shapes
    evaluation = evaluated(library, self.drawing.part, [], self.settings, tolerance, self.swaps, self.tracing)
    shapes = evaluation.shapes(matrix, f"{columnID}/")
    return [shape.lit(self.palette) for shape in shapes] if self.palette else shapes


def cameraAt(shot, frame):
  """The matrix that brings what the camera sees into the shot's frame."""
  left, top, width, height = shot.frame
  middle = numpy.array([left + width / 2, top + height / 2])
  seen = {name: valueAt(shot.camera[name], frame) if name in shot.camera else standing for name, standing in
    (("x", middle[0]), ("y", middle[1]), ("zoom", 1.0), ("turn", 0.0))}
  if seen["zoom"] <= 0:
    raise DrawingError(f"the camera's zoom is over 0, got {seen['zoom']:g} at frame {frame}")
  return combined(placing(middle, seen["zoom"], 1, -seen["turn"], False), numpy.array([[1.0, 0, -seen["x"]], [0, 1.0,
    -seen["y"]]]))


def standingAt(shot, frame):
  """The camera before the shot's landscape."""
  return Camera(**{name: valueAt(keys, frame) for name, keys in shot.camera.items()})


def breathOf(light, frame, rate):
  held = frame // 2 * 2 / rate
  return 1 + light.flicker * 0.5 * (math.sin(held * 21) * 0.5 + math.sin(held * 34 + 1.7) * 0.5 - 0.4)


def shiningOf(light, frame, rate):
  placed = {} if light.x is None else {"at": (valueAt(light.x, frame), valueAt(light.y, frame)), "reach": valueAt(light.reach, frame)}
  return Shining(tuple(light.of), colourAt(light.colour, frame) * max(valueAt(light.amount, frame), 0) * breathOf(light, frame, rate), soft=light.soft, flat=light.flat,
    depth=light.depth, steps=light.steps, name=light.id, **placed)


class FrameState:
  """All of a shot on one frame."""

  def __init__(self, library, shot, frame):
    if not 0 <= frame < shot.length:
      raise DrawingError(f"the shot has the frames 0 to {shot.length - 1}, not {frame}")
    self.library, self.camera, self.number, self.rate = library, cameraAt(shot, frame), frame, shot.rate
    self.columns = [(column, ColumnState(library, column, frame, shot.rate)) for column in shot.columns]
    self.key = tuple(state.key for _, state in self.columns), tuple(self.camera.ravel().round(6))
    if shot.landscape is not None:
      # The wind and the clouds of a landscape go on from frame to frame.
      self.key, self.standing = (*self.key, frame), standingAt(shot, frame)
      self.magnification, self.during = standingAt(shot, 0).zoom, shot.landscape.during
      self.lights = [shiningOf(light, frame, shot.rate) for light in shot.landscape.lights]
      self.named = {light.id: light for light in shot.landscape.lights if light.id}
      landscape = library.landscape(shot.landscape.of)
      self.waiting = {part.id for part in landscape.parts if part.waits}
      left, top, width, height = landscape.frame
      self.eye = numpy.array([left + width / 2, top + height / 2] if landscape.eye is None else landscape.eye.at)

  def partsThere(self, parts):
    """Those of some parts of the landscape that are there on this frame."""
    def isThere(part):
      first, last = self.during.get(part, (0, 0 if part in self.waiting else None))
      return first <= self.number and (last is None or self.number < last)
    return [part for part in parts if isThere(part)]

  def standsAt(self, depth):
    """Where a camera that moves through the landscape finds what stands at a depth."""
    if depth is None:
      return numpy.eye(2, 3)
    near = 1 / depth
    size = 1 / (1 - self.standing.forward * near)
    shift = self.eye - (self.eye + numpy.array([self.standing.aside, self.standing.rise]) * near) * size
    return numpy.array([[size, 0, shift[0]], [0, size, shift[1]]])

  def matrixOf(self, index):
    """What lays a column into the shot's frame as the camera sees it, or None if it shows nothing."""
    column, state = self.columns[index]
    return None if state.key is None else combined(self.camera, combined(self.standsAt(column.depth), state.matrix))

  def lightAt(self, name, window):
    """A light of the landscape on this frame, in the pixels of a window: how strong it is, from 0 to 1, and its place and reach if it has them."""
    light = self.named[name]
    strength = min(max(valueAt(light.amount, self.number), 0) * breathOf(light, self.number, self.rate), 1)
    if light.x is None:
      return light, strength, None, 0.0
    seen = combined(self.camera, self.standsAt(light.depth)) @ [valueAt(light.x, self.number), valueAt(light.y, self.number), 1]
    return light, strength, tuple((seen - window.origin) * window.scale), valueAt(light.reach, self.number) * self.zoom * window.scale

  @property
  def zoom(self):
    return float(numpy.hypot(*self.camera[:, 0]))

  def edgesOf(self, column, window):
    """The edges of light a column has on this frame, in the pixels of a window."""
    edges = []
    for edge in column.edges:
      light, strength, at, reach = self.lightAt(edge.light, window)
      edges.append(EdgeOfLight(colourAt(light.colour, self.number), strength, at, edge.toward, reach, light.soft, max(edge.width * self.zoom * window.scale, 1)))
    return edges

  def shadowsOf(self, index, window):
    """The shadows a column throws on this frame, in the pixels of a window."""
    column, shadows = self.columns[index][0], []
    feet = (self.matrixOf(index) @ [*column.pivot, 1] - window.origin) * window.scale
    for shadow in column.shadows:
      _, strength, at, _ = self.lightAt(shadow.light, window)
      aside = -shadow.toward[0] / math.hypot(*shadow.toward) if at is None else (feet[0] - at[0]) / max(math.hypot(feet[0] - at[0], feet[1] - at[1]), 1e-6)
      shadows.append(ShadowOnGround(float(feet[1]), shadow.long * aside, shadow.down, shadow.dark * strength, shadow.soft * self.zoom * window.scale))
    return shadows

  def shapes(self, tolerance, only=None):
    """The shapes of all columns, or of only some."""
    shapes = []
    for index, (column, state) in enumerate(self.columns):
      if state.key is not None and (only is None or column.id in only):
        seen = [shape if state.opacity == 1 else shape.faded(state.opacity) for shape in state.shapes(self.library,
          column.id, tolerance, self.matrixOf(index))]
        shapes += seen if state.passed == 0 else [shape.onItsColumnsWay(column.toward, state.passed) for shape in seen]
    return shapes


def checkCast(library, name, shot):
  """That everything a shot shows of a character is of the version its cast names."""
  shown = {part for column in shot.columns for drawing in column.drawings for part in (drawing.part, *drawing.swap.values())
    if part} | {swap.part for column in shot.columns for swaps in column.swaps.values() for swap in swaps if swap.part}
  shown |= {placed for part in shown for placed in library.placedIn(part)}
  for character, version in shot.cast.items():
    versions = library.character(character).versions
    if version not in versions:
      raise DrawingError(f"{character} has no version {version}; there are {', '.join(versions)}")
    wrong = sorted(shown & set(versions[version].never))
    if wrong:
      raise DrawingError(f"{name} shows {', '.join(wrong)}, never seen on {character} in {version}")
  for part in sorted(shown):
    character, _, version = (library.part(part).version or ".").partition(".")
    if character in shot.cast and shot.cast[character] != version:
      raise DrawingError(f"{name} shows {part}, which is {character} in {version}, and has him in "
        f"{shot.cast[character]}")
  return shown


def unseenOf(library, name):
  """What the versions in a shot's cast always have on them and the shot does not show."""
  shot = library.shot(name)
  shown = checkCast(library, name, shot)
  return [f"{part} of {character}" for character, version in shot.cast.items() for part in
    library.character(character).versions[version].always if part not in shown]


def checkShot(library, name, shot):
  checkCast(library, name, shot)
  if len({column.id for column in shot.columns}) != len(shot.columns):
    raise DrawingError(f"the shot {name} has two columns of one id")
  if shot.ground:
    library.style(shot.ground)
  if shot.landscape is None:
    needing = [*(way for way in ("aside", "rise", "forward") if way in shot.camera), *(f"the depth of {column.id}" for column in
      shot.columns if column.depth is not None), *(f"what {column.id} is behind" for column in shot.columns if column.behind)]
    if needing:
      raise DrawingError(f"{name} has no landscape, which {', '.join(needing)} would be of")
  else:
    parts = [part.id for part in library.landscape(shot.landscape.of).parts]
    absent = [part for part in (*shot.landscape.front, *(shot.landscape.soft or ())[:1], *shot.landscape.during, *(column.behind for column in shot.columns if
      column.behind)) if part not in parts]
    if absent:
      raise DrawingError(f"{name}: the landscape {shot.landscape.of} has no part {', '.join(absent)}; it has {', '.join(parts)}")
  moves = [("the camera", way, keys) for way, keys in shot.camera.items()]
  for index, light in enumerate(shot.landscape.lights if shot.landscape else []):
    moves += [(f"the light {index + 1}", way, keys) for way in ("amount", "x", "y", "reach") if (keys := getattr(light, way)) is not None]
  named = {light.id: light for light in shot.landscape.lights if light.id} if shot.landscape else {}
  for column in shot.columns:
    if column.palette:
      library.style(next(iter(library.model(stylesFile).styles)), column.palette)
    for what, given in (("edge", column.edges), ("shadow", column.shadows)):
      for one in given:
        if one.light not in named:
          raise DrawingError(f"the column {column.id} of {name} has {'an' if what == 'edge' else 'a'} {what} of the light {one.light}; the lights of its landscape that "
            f"have a name are {', '.join(named) or 'none'}")
        if (named[one.light].x is None) != (one.toward is not None):
          raise DrawingError(f"the column {column.id} of {name}: the light {one.light} " + (f"has no place, so its {what} says toward where it comes from"
            if one.toward is None else f"has a place, which says where it comes from; its {what} has no toward"))
    frames = [drawing.frame for drawing in column.drawings]
    if frames != sorted(set(frames)) or frames[-1] >= shot.length:
      raise DrawingError(f"the column {column.id} of {name}: its drawings follow one another within the shot's "
        f"{shot.length} frames, got {frames}")
    parts = [drawing.part for drawing in column.drawings if drawing.part]
    for drawing in column.drawings:
      if drawing.part:
        settingsOf(library, drawing.part, drawing.poses, drawing.set)
        checkSwaps(library, drawing.part, drawing.swap)
    for mark, swaps in column.swaps.items():
      frames = [swap.frame for swap in swaps]
      if frames != sorted(set(frames)):
        raise DrawingError(f"the column {column.id} of {name}: the drawings swapped in for {mark} follow one another, got "
          f"frames {frames}")
      if all(placedAt(library, part, mark)[1] for part in parts):
        raise DrawingError(f"the column {column.id} of {name} swaps {mark}, which none of its parts places")
      for swap in swaps:
        if swap.part:
          library.part(swap.part)
    for move, keys in column.moves.items():
      control = move.removeprefix("set.")
      if move not in placeMoves and not (move.startswith("set.") and any(control in library.part(part).controls for part
          in parts)):
        raise DrawingError(f"the column {column.id} of {name} moves {move}, which is neither {', '.join(placeMoves)} nor "
          "set.<control> of one of its parts")
      moves.append((f"the column {column.id}", move, keys))
    if "passed" in column.moves:
      if column.toward is None:
        raise DrawingError(f"the column {column.id} of {name} moves passed, and names no style toward which its colours pass")
      beyond = [key.value for key in column.moves["passed"] if not 0 <= key.value <= 1]
      if beyond:
        raise DrawingError(f"the column {column.id} of {name} has passed {beyond[0]:g} of the way to {column.toward}, which is from 0 to 1")
    if column.toward is not None:
      library.style(column.toward)
  for owner, move, keys in moves:
    frames = [key.frame for key in keys]
    if frames != sorted(set(frames)):
      raise DrawingError(f"{owner} of {name}: the keys of {move} follow one another, got frames {frames}")
