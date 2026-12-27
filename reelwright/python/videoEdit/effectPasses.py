"""The effects of layerEffects.py as passes of the engine. An effect is given the layer's image, how many of the image's
pixels one of the timeline's frame's is, and its own numbers on each frame; what it gives back is the image so changed."""
import math
from fractions import Fraction

import numpy

from videoEdit import keyframes, pinnedMesh
from videoEdit.blendModes import normal
from videoEdit.layerPictures import taken
from videoEdit.projectFiles import ProjectError


def ofFrames(rows):
  """Numbers a frame as the engine takes them: one row where all are alike."""
  rows = numpy.asarray(rows, dtype=numpy.float64)
  return rows[0] if (rows == rows[0]).all() else rows


bends = {"displace": 0, "turbulence": 1, "wave": 2, "twirl": 3, "bulge": 4, "lens": 5, "aberration": 6}
# How much brighter than its share of the surroundings a light is taken to be, so that a narrow one lights as well.
lightGain = 16.0
# How far, in levels of 255, the kernel `film` sends the middle tones at the amount 1.
filmDeviation = 0.055 * 255
# How wide, in shares of the frame's height, what lies round a hole is spread into it, one over another.
fillShares = (0.25, 0.08, 0.025, 0.008, 0.003)
mostSmeared, raySteps, longRaySteps = 512, 96, 64


class EffectPasses:
  def __init__(self, compositor):
    self.compositor, self.meshes, self.lighting = compositor, {}, []

  def applied(self, scene, image, entry, at, perPixel, space, corner=(0, 0), linear=False):
    """An image through the effects of a shot and of its track that work in a space, in their order."""
    layers = self.compositor.layers
    for effects, base in ((entry.effects, entry.start), (layers.trackOf[entry.shot].effects, 0)):
      for effect in effects:
        if effect.space == space:
          numbers = {name: [float(keyframes.valueAt(value, frame - base)) for frame in at] for name, value in effect.values.items()}
          image = getattr(self, effect.kind)(scene, image, effect, numbers, entry, at, perPixel, corner, linear)
    return image

  # The parts effects are made of

  def lit(self, scene, image):
    return self.compositor.combined(scene, image, image, 11)

  def shown(self, scene, image):
    return self.compositor.combined(scene, image, image, 12)

  def bright(self, scene, image, strengths, thresholds):
    """The light a picture's bright parts give off."""
    return self.compositor.combined(scene, image, image, 3, ofFrames(list(zip(strengths, thresholds))), 1)

  def warped(self, scene, image, kind, linear, centre=(0, 0, 0, 0), more=(0, 0, 0, 0), map=None, seed=0, edges="mirror"):
    bound = {"a": image, **({} if map is None else {"b": map})}
    return scene.run("warp", image.size, bound, size=image.size, how=[bends[kind], linear + 2 * (edges == "empty"), 0, seed], centre=centre, more=more)

  def through(self, scene, light, how, numbers, steps=0, sums=None):
    """Light through the kernel of lenses."""
    bound = {"a": light, **({} if sums is None else {"b": sums})}
    extent = (8, -(-light.size[1] // 8)) if how == 0 else None
    return scene.run("lens", light.size, bound, extent, size=light.size, how=[how, steps], numbers=numbers)

  # Light

  def softness(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    spread = self.compositor.blurred(scene, image, [level * perPixel for level in numbers["radius"]], linear)
    return self.compositor.combined(scene, image, spread, 15, ofFrames([[level] for level in numbers["amount"]]), linear)

  def halation(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    given = self.bright(scene, image, numbers["amount"], numbers["threshold"])
    given = self.compositor.softened(scene, given, [level * perPixel for level in numbers["radius"]])
    tint = [(int(effect.options["colour"][place:place + 2], 16) / 255) ** 2.2 for place in (1, 3, 5)]
    return self.compositor.combined(scene, image, given, 13, tint)

  def aberration(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    return self.warped(scene, image, "aberration", linear, ofFrames([[0, 0, 0, level * perPixel] for level in numbers["amount"]]))

  def celGrain(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    return self.filmGrain(scene, image, effect, numbers, entry, at, perPixel, corner, linear, 1)

  def filmGrain(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear, even=0):
    return scene.run("film", image.size, {"a": image}, size=image.size, frame=ofFrames([[frame, effect.options["seed"]] for frame in at]),
      numbers=ofFrames([[amount, size * perPixel, colour, even] for amount, size, colour in zip(numbers["amount"], numbers["size"], numbers["colour"])]))

  def grained(self, scene, image, at, deviations, size, seed):
    """An image with the grain of a look: its deviation in levels of 255, clumps of a size in pixels of the timeline's frame."""
    perPixel = image.size[0] / self.compositor.timeline.width
    return scene.run("film", image.size, {"a": image}, size=image.size, frame=ofFrames([[frame, seed] for frame in at]),
      numbers=ofFrames([[deviation / filmDeviation, 2 * float(size) * perPixel, 0, 0] for deviation in deviations]))

  def lightFrom(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    number = effect.options["shot"]
    if number in self.lighting:
      raise ProjectError(f"shot {entry.shot} takes light from shot {number}, which takes it from shot {entry.shot} again")
    shot = self.compositor.timeline.located(number)[1]
    self.lighting.append(entry.shot)
    try:
      giving = self.compositor.layer(scene, shot, [min(max(frame, shot.start), shot.end - 1) for frame in at], image.size)
    finally:
      self.lighting.remove(entry.shot)
    given = self.bright(scene, giving, [lightGain if shot.start <= frame < shot.end else 0.0 for frame in at], numbers["threshold"])
    fallen = self.compositor.softened(scene, given, [max(0.01, level * perPixel) for level in numbers["reach"]])
    return scene.run("glance", image.size, {"a": image, "b": fallen}, size=image.size, numbers=ofFrames([[amount, rim, width * perPixel] for amount, rim,
      width in zip(numbers["amount"], numbers["rim"], numbers["rimWidth"])]))

  def trails(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    made = image
    first = self.compositor.layers.span(entry)[0]
    for back in range(1, effect.options["count"] + 1):
      earlier = [max(first, frame - back * effect.options["every"]) for frame in at]
      shares = [level ** back if frame - back * effect.options["every"] >= first else 0.0 for level, frame in zip(numbers["strength"], at)]
      made = self.compositor.combined(scene, made, self.compositor.untrailed(scene, entry, earlier, image.size), 14, ofFrames([[share]
        for share in shares]))
    return made

  def defocus(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    return self.disc(scene, image, [level * perPixel for level in numbers["radius"]])

  def disc(self, scene, image, radii):
    """An image out of focus by a radius a frame, in its own pixels, always worked out on light."""
    light = self.lit(scene, image)
    return self.shown(scene, self.through(scene, light, 1, ofFrames([[radius] for radius in radii]), sums=self.through(scene, light, 0, [0])))

  def motionStreak(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    rows = ofFrames([[length * perPixel, math.radians(angle)] for length, angle in zip(numbers["length"], numbers["angle"])])
    how = ofFrames([[2, min(mostSmeared, 2 + math.ceil(length * perPixel))] for length in numbers["length"]])
    light = self.lit(scene, image)
    return self.shown(scene, scene.run("lens", light.size, {"a": light}, size=light.size, how=how, numbers=rows))

  def rays(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    given = self.bright(scene, image, numbers["amount"], numbers["threshold"])
    if effect.options["from"] == "bright":
      few = max(1, round(self.compositor.timeline.height * perPixel / 270))
      rows = ofFrames([[reach * self.compositor.timeline.height * perPixel, math.radians(angle), math.radians(spread)] for reach, angle, spread in
        zip(numbers["reach"], numbers["angle"], numbers["spread"])])
      given = self.compositor.softened(scene, given, [few * 0.8] * len(at))
      small = scene.run("lens", tuple(-(-side // few) for side in image.size), {"a": given}, size=image.size,
        how=[4, longRaySteps, few, effect.options["seed"]], numbers=rows)
      return self.compositor.combined(scene, image, scene.run("lens", image.size, {"a": small}, size=image.size, how=[5, 0, few], numbers=[0]), 6)
    rows = ofFrames([[x * perPixel - corner[0], y * perPixel - corner[1], reach] for x, y, reach in zip(numbers["centreX"], numbers["centreY"],
      numbers["reach"])])
    return self.compositor.combined(scene, image, self.through(scene, given, 3, rows, raySteps), 6)

  # Bends

  def displace(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    more = ofFrames([[across * perPixel, down * perPixel, size * perPixel, evolution] for across, down, size, evolution in
      zip(numbers["across"], numbers["down"], numbers["size"], numbers["evolution"])])
    if effect.options["map"] is None:
      return self.warped(scene, image, "turbulence", linear, more=more, seed=effect.options["seed"], edges=effect.options["edges"])
    shot = self.compositor.timeline.located(effect.options["map"])[1]
    return self.warped(scene, image, "displace", linear, more=more, map=self.compositor.placed(scene, shot, [min(max(frame, shot.start),
      shot.end - 1) for frame in at], image.size), edges=effect.options["edges"])

  def wave(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    return self.warped(scene, image, "wave", linear, ofFrames([[0, 0, 0, level * perPixel] for level in numbers["amount"]]),
      ofFrames([[length * perPixel, phase, math.radians(angle), 0] for length, phase, angle in zip(numbers["length"], numbers["phase"],
      numbers["angle"])]), edges=effect.options["edges"])

  def about(self, numbers, amounts, perPixel, corner):
    return ofFrames([[x * perPixel - corner[0], y * perPixel - corner[1], radius * perPixel, amount] for x, y, radius, amount in
      zip(numbers["centreX"], numbers["centreY"], numbers["radius"], amounts)])

  def twirl(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    return self.warped(scene, image, "twirl", linear, self.about(numbers, [math.radians(angle) for angle in numbers["angle"]], perPixel, corner), edges=effect.options["edges"])

  def bulge(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    return self.warped(scene, image, "bulge", linear, self.about(numbers, numbers["amount"], perPixel, corner), edges=effect.options["edges"])

  def lens(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    return self.warped(scene, image, "lens", linear, ofFrames([[0, 0, 0, amount] for amount in numbers["amount"]]), edges=effect.options["edges"])

  def pins(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    mesh, names = self.meshOf(entry), effect.pins
    rows = [tuple(tuple(numbers[f"pin{pin}.{axis}"][place] for axis in ("x", "y", "toX", "toY")) for pin in names) for place in range(len(at))]
    drawn = {row: mesh.drawn(row, float(Fraction(effect.options["stiffness"])), perPixel) for row in dict.fromkeys(rows)}
    lists = {row: pinnedMesh.tiled(triangles, image.size) for row, triangles in drawn.items()}
    evened = lambda parts: [numpy.concatenate([part, numpy.zeros(max(other.size for other in parts) - part.size, part.dtype)]) for part in parts]
    rows = rows if len(drawn) > 1 else rows[:1]
    return scene.run("mesh", image.size, {"a": image, "table": scene.changing(evened([drawn[row].ravel() for row in rows])),
      "lists": scene.changing(evened([lists[row][0] for row in rows]))}, size=image.size, tiles=[lists[rows[0]][1], pinnedMesh.tilePixels], how=[linear])

  def behind(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    front = self.compositor.timeline.located(effect.options["shot"])[1]
    if not any(mask.space == "picture" and mask.shape != "matte" for mask in front.masks):
      raise ProjectError(f"shot {entry.shot} is painted over behind shot {front.shot}, which has no mask in the space picture that cuts a part out")
    grown = [level * perPixel for level in numbers["grow"]]
    covered = self.compositor.maskPlane(scene, front, at, image.size, "picture", perPixel, corner)
    # The hole reaches a little further than the part, whose soft edge would else be seen round it.
    covered = self.compositor.combined(scene, self.compositor.softened(scene, covered, [max(0.01, level) for level in grown]), covered, 16, (0.12,))
    left = self.compositor.combined(scene, image, self.compositor.combined(scene, covered, covered, 17), 7)
    made = None
    for share in fillShares:
      known = self.compositor.softened(scene, left, [share * image.size[1]] * len(at))
      known = self.compositor.combined(scene, known, known, 16, (1e-6 if made is None else 0.25,))
      made = known if made is None else self.compositor.laidOn(scene, made, known, normal)
    return self.compositor.laidOn(scene, made, left, normal)

  def meshOf(self, entry):
    """The mesh of a shot's own picture, a clip's as its first frame has it."""
    if entry.shot not in self.meshes:
      timeline = self.compositor.timeline
      down = pinnedMesh.squaresDown * pinnedMesh.squarePixels
      size = (round(timeline.width * down / timeline.height), down)
      picture = taken(self.compositor.tools, [lambda scene: self.compositor.laidFlat(scene, entry, [entry.start], down / timeline.height, size)])[0]
      self.meshes[entry.shot] = pinnedMesh.Mesh(picture, (timeline.width, timeline.height))
    return self.meshes[entry.shot]

  def corners(self, scene, image, effect, numbers, entry, at, perPixel, corner, linear):
    width, height = image.size
    frame = self.compositor.timeline.width * perPixel, self.compositor.timeline.height * perPixel
    names = ("topLeft", "topRight", "bottomRight", "bottomLeft")
    start = numpy.array([[0, 0], [frame[0], 0], frame, [0, frame[1]]]) - corner
    matrices = []
    for place in range(len(at)):
      end = numpy.array([[numbers[f"{name}X"][place], numbers[f"{name}Y"][place]] for name in names]) * perPixel - corner
      matrices.append([inverse(quadrilateral(start, end))])
    return self.compositor.laidBy(scene, image, matrices, (width, height), (0, width - 1, 0, height - 1), linear)


def quadrilateral(start, end):
  """The matrix that carries four points to four others."""
  rows, sides = [], []
  for (x, y), (u, v) in zip(start, end):
    rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
    sides += [u, v]
  try:
    found = numpy.linalg.solve(numpy.array(rows, dtype=float), numpy.array(sides, dtype=float))
  except numpy.linalg.LinAlgError:
    raise ProjectError(f"four corners pinned to {[[round(float(level), 1) for level in point] for point in end]} make no picture: three of "
      "them lie on a line") from None
  return numpy.append(found, 1).reshape(3, 3)


def inverse(matrix):
  """A matrix taken back, or one that brings every pixel from nowhere where it cannot be."""
  if abs(numpy.linalg.det(matrix)) < 1e-12:
    return numpy.array([[0, 0, -1e5], [0, 0, -1e5], [0, 0, 1.0]])
  return numpy.linalg.inv(matrix)
