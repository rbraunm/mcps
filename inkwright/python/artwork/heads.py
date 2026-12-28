"""A head drawn from a picture: its hair, skin, shadow and ink as shapes, and its eyes, brows, mouth and whatever else moves taken off
the skin and drawn as parts of their own, so that one head has many faces. A face is a pose of it: lids, look, brows, another mouth."""
import itertools
import json
import math
import os
from typing import Annotated, Literal

import cv2
import numpy
from pydantic import Field
from scipy.interpolate import RBFInterpolator

from artwork import models
from artwork.curves import DrawingError
from artwork.evaluation import evaluated
from artwork.painting import Window, asBytes, painted
from artwork.pictures import Panel, boundsOf, referencePicture
from artwork.taking import Taken, Tone, View, colourAt, enlarged, knotTexts, labOf, nearestIn, outlinesOf, placed
from landscapes.outlines import curvedThrough

mostRise = 50
# From the middle between the eyes to the middle of the mouth, as a share of a head's length, and how far the joint of the neck lies below and behind the eyes.
eyesToMouth, eyesToNeck, eyesAhead = 0.337, 0.4, 0.4
smallHead, fewestShared = 200, 8
# From the middle of the skull, in head lengths: so far the hair lies firm on it, and from there on it is wholly loose.
firmTo, looseFrom = 0.45, 0.85
sides = {"own": 0, "left": 1, "right": 2, "below": 3, "above": 4}
lookNow, unlit = 240, -1
Line = Annotated[str, Field(min_length=3)]


class Face(models.Strict):
  """A face of a head: poses of it, controls set, and the name under which it is handed over."""
  name: models.Name | None = None
  poses: list[models.Name] = []
  set: dict[models.Name, models.Finite] = {}


class HeadTone(Tone):
  """within names the features a tone is of alone, as the white is of the eyes; without it the tone is of the head and of none of them."""
  within: list[models.Name] = []


class DrawnEye(models.Strict):
  """An eye off the skin: off is an outline round all that is of it; upper and lower are its lids as lines from its outer to its inner corner
  or the other way, alike; iris is the middle of its iris and size how wide that is."""
  off: Line
  upper: Line | None = None
  lower: Line | None = None
  iris: models.Place | None = None
  size: models.Size | None = None


class DrawnBrow(models.Strict):
  """A brow off the skin; shapes are its outlines, all of as many places, which the control brows goes through."""
  off: Line
  shapes: list[Line] = []


class DrawnShadow(models.Strict):
  """The shadow of a light from one side: outlines of where it lies on the skin, less what is without; keeps says that the picture's own stays."""
  within: Annotated[list[Line], Field(min_length=1)]
  without: list[Line] = []
  keeps: bool = False


class DrawHead(models.Strict):
  """Draws a head from a reference, as a part whose faces are poses. Lengths and places are those of the reference. window holds the head, keep is an outline
  of what of it is drawn, neck and collar with it. ground, ink and tones say by colours or places what is what; one tone is skin, one may be shade.
  middle lies between the eyes, mouth is the middle of the mouth, where its line would lie if it were shut, side which way he looks, 0 at us and 90 to the right, rise how many degrees we stand above
  his eyes, tilt how far the head leans clockwise as drawn; collar names the tones that are cloth and what of his clothes each is. eyes, brows and loose, which is the mouth, tears or a lock, each by its outline, are taken off the skin. shadows are those of other lights than the picture's.
  waves names the tones that go with the wind, the hair's, and ink where the hair is all black. points names places that
  another head has too, crown, chin, corners of eyes: by them one head goes over into the other."""
  do: Literal["head"]
  at: models.Name
  reference: models.Name
  window: tuple[models.Finite, models.Finite, models.Size, models.Size]
  keep: Line
  ground: Annotated[list[str], Field(min_length=1)]
  ink: Annotated[list[str], Field(min_length=1)]
  tones: Annotated[list[HeadTone], Field(min_length=1)]
  middle: models.Place
  mouth: models.Place
  side: models.Finite
  rise: models.Finite = 0
  tilt: models.Finite = 0
  collar: dict[models.Name, models.Garment] = {}
  eyes: dict[models.Name, DrawnEye] = {}
  brows: dict[models.Name, DrawnBrow] = {}
  loose: dict[models.Name, list[Line]] = {}
  shadows: dict[Literal["left", "right", "below", "above"], DrawnShadow] = {}
  waves: list[models.Name] = []
  points: dict[models.Name, models.Place] = {}
  detail: models.Size = 0.22
  least: models.Size = 0.7


class Mapped:
  """The window of a picture as one tone for each pixel, enlarged: 0 is ink, -1 the ground."""

  def __init__(self, picture, reference, change):
    self.reference, self.change = reference, change
    left, top, width, height = change.window
    corners = reference.pixelsOf(numpy.array([[left, top], [left + width, top + height]]))
    self.low = numpy.floor(corners[0]).astype(int).clip(0, None)
    high = numpy.minimum(numpy.ceil(corners[1]).astype(int), reference.size)
    if (high - self.low).min() < 16:
      raise DrawingError(f"{change.at}: the window lies outside the reference {change.reference}")
    self.isSmall = (high - self.low).max() < smallHead
    coloursOf = lambda texts: [labOf([int(text[place:place + 2], 16) / 255 for place in (1, 3, 5)])[0] if text.startswith("#") else colourAt(picture, reference.pixelsOf(placed(text)))
      for text in texts]
    view = View(picture, self.low, high, None)
    self.names = ["ink", *(tone.id for tone in change.tones)]
    if "skin" not in self.names or "ink" in self.names[1:] or len(set(self.names)) < len(self.names):
      raise DrawingError(f"{change.at}: each tone has a name of its own, one is skin and none ink; these are {', '.join(self.names[1:])}")
    colours = [coloursOf(change.ink), *(coloursOf(tone.like) for tone in change.tones), coloursOf(change.ground)]
    if any(not found for found in colours):
      raise DrawingError(f"{change.at}: a tone of a head says its colours in like")
    self.shape = view.within.shape
    self.features = {**{name: self.areaOf([eye.off]) for name, eye in change.eyes.items()}, **{name: self.areaOf([brow.off]) for name, brow in change.brows.items()},
      **{name: self.areaOf(outlines) for name, outlines in change.loose.items()}}
    self.tones = self.toned(view, colours)
    self.colours = [self.colourOf(view, index, colours[index]) for index in range(len(self.names))]

  def pixels(self, points):
    return (self.reference.pixelsOf(points) - self.low) * enlarged

  def areaOf(self, outlines):
    mask = numpy.zeros(self.shape, numpy.uint8)
    for outline in outlines:
      cv2.fillPoly(mask, [numpy.round(self.pixels(curvedThrough(outline, True, False, 1e9)) * 16).astype(numpy.int32)], 1, shift=4)
    return mask > 0

  def index(self, name):
    return self.names.index(name)

  def toned(self, view, colours):
    away = numpy.stack([view.awayFrom(found) for found in colours])
    inFeature = {name: area for name, area in self.features.items()}
    anywhere = numpy.any(list(inFeature.values()), axis=0) if inFeature else numpy.zeros(self.shape, bool)
    for index, tone in enumerate(self.change.tones):
      if unknown := set(tone.within) - set(inFeature):
        raise DrawingError(f"{self.change.at}: the tone {tone.id} is within {', '.join(sorted(unknown))}, and its features are {', '.join(inFeature) or 'none'}")
      if tone.within:
        away[index + 1][~numpy.any([inFeature[name] for name in tone.within], axis=0)] = numpy.inf
    # A tone of the features alone stands in for its like of the head, white for pale hair, so that an eye has no hair in it.
    ground = len(colours) - 1
    tones = cv2.medianBlur(away.argmin(axis=0).astype(numpy.uint8), 7 if self.isSmall else 9).astype(int)
    tones[self.inkOf(view, tones, anywhere, ground)] = 0
    tones = self.settled(tones, anywhere)
    tones[~self.areaOf([self.change.keep])] = ground
    count, pieces, facts, _ = cv2.connectedComponentsWithStats((tones != ground).astype(numpy.uint8))
    if count < 2:
      raise DrawingError(f"{self.change.at}: all that is kept is of the ground's colours")
    tones[pieces != 1 + facts[1:, 4].argmax()] = -1
    # Ground that the head closes in is ink.
    enclosed, count = cv2.connectedComponents((tones == ground).astype(numpy.uint8))[::-1]
    rim = set(numpy.unique(numpy.concatenate([enclosed[0], enclosed[-1], enclosed[:, 0], enclosed[:, -1]])))
    outside = numpy.isin(enclosed, [piece for piece in range(1, count) if piece in rim or (pieces[enclosed == piece] != 1 + facts[1:, 4].argmax()).any() and (enclosed == piece).sum() > 180 * enlarged ** 2])
    tones[(tones == ground) & ~outside] = 0
    tones[tones == ground] = -1
    return tones

  def inkOf(self, view, tones, anywhere, ground):
    """Lines: what is thin and darker than what lies on both sides of it."""
    light = cv2.GaussianBlur(view.lab[..., 0], (0, 0), 1.2)
    reach = round(enlarged * (2.6 if self.isSmall else 5))
    dip = cv2.morphologyEx(light, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1)))
    own = numpy.isin(tones, [index + 1 for index, tone in enumerate(self.change.tones) if tone.within])
    return (dip > (13 if self.isSmall else 15)) & (light < 62) & (tones != ground) & ~own

  def settled(self, tones, anywhere):
    """What is of a tone only because the picture is soft where two others meet goes to its neighbour; specks of ink go too."""
    loose, unit = numpy.zeros(self.shape, bool), enlarged ** 2
    for index in range(len(self.names)):
      if index == self.index("skin"):
        continue
      own = (tones == index).astype(numpy.uint8)
      _, pieces, facts, _ = cv2.connectedComponentsWithStats(own)
      if index == 0:
        kept = [piece for piece in range(1, len(facts)) if facts[piece, 4] >= (4 if self.isSmall else 5) * unit]
      else:
        size = enlarged + 1 if self.isSmall else 2 * enlarged - 1
        core = cv2.morphologyEx(own, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
        least = (9 if self.isSmall else 26) * unit if not self.change.tones[index - 1].within else unit
        kept = [piece for piece in numpy.unique(pieces[core > 0]) if piece and facts[piece, 4] > least]
      loose |= (own > 0) & ~numpy.isin(pieces, kept)
    return tones if not loose.any() else tones[nearestIn(~loose)]

  def colourOf(self, view, index, colours):
    near = (self.tones == index) & (view.awayFrom(colours) < 9)
    middle = numpy.median(view.lab[near], axis=0) if near.sum() > 40 else colours[0]
    rgb = cv2.cvtColor(numpy.asarray(middle, numpy.float32).reshape(1, 1, 3), cv2.COLOR_LAB2RGB)[0, 0].clip(0, 1)
    return "#" + "".join(f"{round(float(value) * 255):02x}" for value in rgb)

  def bare(self):
    """The tones without the features: skin and shadow as they are beside them."""
    if not self.features:
      return self.tones
    off = numpy.any(list(self.features.values()), axis=0)
    skin = numpy.isin(self.tones, [self.index(name) for name in ("skin", "shade") if name in self.names]).astype(numpy.uint8)
    known = cv2.erode(skin & ~cv2.dilate(off.astype(numpy.uint8), numpy.ones((5, 5), numpy.uint8)), numpy.ones((5, 5), numpy.uint8)) > 0
    if not known.any():
      raise DrawingError(f"{self.change.at}: there is no skin beside its features")
    result = self.tones.copy()
    filled = cv2.medianBlur(self.tones[nearestIn(known)].astype(numpy.uint8), 25)
    result[off & (self.tones >= 0)] = filled[off & (self.tones >= 0)]
    return result

  def shapesOf(self, mask):
    """Smooth closed shapes of an area, in the reference's units."""
    even = cv2.GaussianBlur(mask.astype(numpy.float32), (0, 0), 1.5) > 0.5
    digits = 2 if self.reference.pixelsPerUnit < 4 else 3
    return [Taken(numpy.round(self.reference.unitsOf(places / enlarged + self.low), digits), corners) for places, corners in
      outlinesOf(even, self.change.detail * enlarged, self.change.least * enlarged ** 2)]


class Making:
  """The parts, styles and what is to be told of a head as it is made."""

  def __init__(self, change, mapped, styles):
    self.change, self.mapped, self.styles, self.parts, self.told = change, mapped, styles, {}, []
    for name, colour in zip(mapped.names, mapped.colours):
      styles.setdefault(self.styleOf(name), colour)

  def styleOf(self, tone):
    return next((known.style for known in self.change.tones if known.id == tone and known.style), None) or f"{self.change.at}{tone[0].upper()}{tone[1:]}"

  def nameOf(self, feature, rest=""):
    return f"{self.change.at}{feature[0].upper()}{feature[1:]}{rest}"

  def filled(self, part, name, mask, style):
    shapes = self.mapped.shapesOf(mask)
    for index, shape in enumerate(shapes):
      piece = name if index == 0 else f"{name}{index + 1}"
      part["paths"][piece] = {"knots": knotTexts(shape), "closed": True}
      part["marks"].append({"id": piece, "kind": "fill", "within": [piece], "style": style})
    return len(shapes)

  def head(self):
    change, mapped = self.change, self.mapped
    bare, count = mapped.bare(), len(mapped.names)
    head = {"about": f"a head seen from {change.side:g}", "paths": {}, "points": {**change.points, "middle": change.middle, "mouth": change.mouth}, "controls": {}, "marks": []}
    skins = [mapped.index(name) for name in ("skin", "shade") if name in mapped.names]
    self.filled(head, "ink", bare >= 0, self.styleOf("ink"))
    # Each tone goes on a little under the ink beside it, and the skin goes on under its shadow.
    wide = lambda mask: cv2.dilate(mask.astype(numpy.uint8), numpy.ones((2, 2), numpy.uint8)) > 0
    self.filled(head, "skin", wide(numpy.isin(bare, skins)), self.styleOf("skin"))
    for index in range(1, count):
      if index not in skins:
        self.filled(head, mapped.names[index], wide(bare == index), self.styleOf(mapped.names[index]))
    self.shadows(head, bare, skins, wide)
    controls = {name: {"rest": 0, "least": least, "most": 1, "keys": {}} for name, least in (("lids", 0), ("lookX", -1), ("lookY", -1))}
    for name, eye in change.eyes.items():
      own = self.feature(name, bare)
      if eye.upper is not None:
        self.parts[self.nameOf(name)] = self.eye(eye)
      self.place(head, name, self.nameOf(name) if eye.upper is not None else own)
      for control, steps in (("lids", (1,)), ("lookX", (-1, 1)), ("lookY", (-1, 1))) if eye.upper is not None else ():
        for step in steps:
          controls[control]["keys"].setdefault(str(step), {})[f"marks.{name}.set.{control}"] = step
    for name, brow in change.brows.items():
      own = self.feature(name, bare)
      if brow.shapes:
        self.parts[self.nameOf(name)] = self.brow(brow)
        if len(brow.shapes) > 1:
          most = len(brow.shapes) - 1
          controls.setdefault("brows", {"rest": 0, "least": 0, "most": most, "keys": {}})["keys"].setdefault(str(most), {})[f"marks.{name}.set.brows"] = most
      self.place(head, name, self.nameOf(name) if brow.shapes else own)
    for name in change.loose:
      self.place(head, name, self.feature(name, bare))
    head["controls"] |= {name: control for name, control in controls.items() if control["keys"]}
    self.parts[change.at] = head
    self.told.append(f"{change.at}: {len(head['paths'])} shapes of {sum(len(path['knots']) for path in head['paths'].values())} knots, and the parts " + ", ".join(name for name in self.parts if name != change.at))

  def place(self, head, name, part):
    head["marks"].append({"id": name, "kind": "part", "part": part})

  def shadows(self, head, bare, skins, wide):
    """The shadow for each light is a part of its own, and the control light says which is there; below 0 there is none."""
    change, mapped, on = self.change, self.mapped, numpy.isin(bare, skins)
    own = bare == mapped.index("shade") if "shade" in mapped.names else numpy.zeros(bare.shape, bool)
    lights = {"own": own}
    for side, shadow in change.shadows.items():
      lies = mapped.areaOf(shadow.within)
      lights[side] = on & ((lies & ~mapped.areaOf(shadow.without) if shadow.without else lies) | (own if shadow.keeps else False))
    if not any(mask.any() for mask in lights.values()):
      return
    if "shade" not in mapped.names:
      raise DrawingError(f"{change.at}: its shadows need the colour of a tone shade")
    head["controls"]["light"] = {"rest": 0, "least": unlit, "most": max(sides.values()), "keys": {}}
    for side, mask in lights.items():
      if mask.any():
        part = {"about": "the picture's own shadow" if side == "own" else f"its shadow in a light from {side}", "paths": {}, "marks": []}
        self.filled(part, "shade", wide(mask), self.styleOf("shade"))
        self.parts[self.nameOf("shadow", side.capitalize())] = part
        head["marks"].append({"id": f"shadow{side.capitalize()}", "kind": "part", "part": self.nameOf("shadow", side.capitalize()), "when": {"light": [sides[side] - 0.5, sides[side] + 0.5]}})

  def feature(self, name, bare):
    """What the picture has of a feature, as it lies there."""
    mapped = self.mapped
    changed = mapped.features[name] & (mapped.tones != bare) & (mapped.tones >= 0)
    part = {"about": f"{name}, as the picture has it", "paths": {}, "marks": []}
    self.filled(part, "ink", cv2.morphologyEx(changed.astype(numpy.uint8), cv2.MORPH_CLOSE, numpy.ones((3, 3), numpy.uint8)) > 0, self.styleOf("ink"))
    for index in range(1, len(mapped.names)):
      if (changed & (mapped.tones == index)).any():
        self.filled(part, mapped.names[index], changed & (mapped.tones == index), self.styleOf(mapped.names[index]))
    self.parts[self.nameOf(name, "Own")] = part
    return self.nameOf(name, "Own")

  def eye(self, eye):
    if eye.lower is None or eye.iris is None or eye.size is None:
      raise DrawingError(f"{self.change.at}: an eye with an upper lid needs lower, iris and size")
    missing = [name for name in ("white", "iris") if name not in self.mapped.names]
    if missing:
      raise DrawingError(f"{self.change.at}: a drawn eye needs the colour of {' and '.join(missing)} as a tone")
    ink, upper, lower = self.styleOf("ink"), curvedThrough(eye.upper, False, True, 0.1), curvedThrough(eye.lower, False, True, 0.1)
    count, wide = 7, eye.size * 0.21
    at = lambda line, shares: numpy.stack([numpy.interp(shares, numpy.linspace(0, 1, len(line)), line[:, axis]) for axis in (0, 1)], axis=1)
    shares = numpy.linspace(0, 1, count)
    open_, under = at(upper, shares), at(lower, shares)
    words = lambda points: [f"{x:.2f},{y:.2f}" for x, y in points]
    crease = lambda share, up: words((at(upper, numpy.linspace(0.12, 0.88, 5)) * share + at(lower, numpy.linspace(0.12, 0.88, 5)) * (1 - share)) - (0, up))
    middle = placed(eye.iris)
    round_ = lambda x, y, size: {"kind": "ellipse", "at": f"{middle[0] + x * eye.size / 2:.2f},{middle[1] + y * eye.size / 2:.2f}", "width": size * eye.size, "height": size * eye.size}
    circles = {"rim": round_(0, 0, 1), "iris": round_(0, 0, 0.86), "pupil": round_(0, 0, 0.42), "glint": round_(-0.35, -0.35, 0.2)}
    moved = lambda axis, step: {f"constructions.{name}.at": ",".join(f"{float(value) + (step * eye.size * 0.45 if index == axis else 0):.2f}" for index, value in enumerate(circle["at"].split(",")))
      for name, circle in circles.items()}
    isOpen, taper = {"lids": [0, 0.93]}, lambda width, end: [[0, width * end], [0.12, width * 0.62], [0.3, width * 0.95], [0.5, width], [0.7, width * 0.95], [0.88, width * 0.62], [1, width * end]]
    return {"about": "an eye: lids closes it, lookX and lookY turn it to the picture's right and down",
      "paths": {"upper": {"knots": words(open_)}, "lower": {"knots": words(under)}, "crease": {"knots": crease(0.95, wide * 0.4)}}, "constructions": circles,
      "controls": {"lids": {"rest": 0, "least": 0, "most": 1, "keys": {"1": {"paths.upper.knots": words(under + (0, 0.03 * eye.size))}}},
        "lookX": {"rest": 0, "least": -1, "most": 1, "keys": {"-1": moved(0, -1), "1": moved(0, 1)}}, "lookY": {"rest": 0, "least": -1, "most": 1, "keys": {"-1": moved(1, -1), "1": moved(1, 1)}}},
      "marks": [{"id": "white", "kind": "fill", "within": ["upper", "-lower"], "style": self.styleOf("white"), "when": isOpen},
        *({"id": name, "kind": "fill", "within": [name], "style": style, "clip": ["white"], "when": isOpen} for name, style in (("rim", ink), ("iris", self.styleOf("iris")), ("pupil", ink), ("glint", self.styleOf("white")))),
        {"id": "lowerLid", "kind": "stroke", "along": ["lower[0.1..0.85]"], "widths": taper(wide * 0.4, 0.35), "style": ink, "when": isOpen},
        {"id": "upperLid", "kind": "stroke", "along": ["upper"], "widths": taper(wide * 1.45, 0.25), "style": ink},
        {"id": "crease", "kind": "stroke", "along": ["crease"], "widths": taper(wide * 0.35, 0.35), "style": ink, "when": {"lids": [0.25, 1]}}]}

  def brow(self, brow):
    lines = [outline.split() for outline in brow.shapes]
    if len({len(line) for line in lines}) > 1:
      raise DrawingError(f"{self.change.at}: the shapes of a brow have {', '.join(str(len(line)) for line in lines)} places, and need as many each")
    most = len(lines) - 1
    return {"about": "a brow", "paths": {"brow": {"knots": lines[0], "closed": True}}, "marks": [{"id": "brow", "kind": "fill", "within": ["brow"], "style": self.styleOf("ink")}],
      **({"controls": {"brows": {"rest": 0, "least": 0, "most": most, "keys": {str(index): {"paths.brow.knots": line} for index, line in enumerate(lines) if index}}}} if most else {})}


def headFrom(library, change):
  """({name: part}, {style: colour}, what is to be told) of a head."""
  if abs(change.rise) > mostRise:
    raise DrawingError(f"{change.at}: a head is drawn from up to {mostRise} degrees above or below, not {change.rise:g}")
  if shared := (set(change.eyes) & set(change.brows)) | (set(change.eyes) | set(change.brows)) & set(change.loose):
    raise DrawingError(f"{change.at}: two features have the name {', '.join(sorted(shared))}")
  if unknown := set(change.collar) - {tone.id for tone in change.tones}:
    raise DrawingError(f"{change.at}: cloth of its collar is a tone; not {', '.join(sorted(unknown))}")
  if unknown := set(change.waves) - {"ink", *(tone.id for tone in change.tones)}:
    raise DrawingError(f"{change.at}: what waves is a tone or ink; not {', '.join(sorted(unknown))}")
  reference = library.reference(change.reference)
  making = Making(change, Mapped(library.mediaPicture(reference.media), reference, change), {})
  making.head()
  for name, part in making.parts.items():
    part["drawnFrom"] = {"reference": change.reference, "window": change.window}
  making.parts[change.at]["seen"] = {name: getattr(change, name) for name in ("side", "rise", "tilt", "collar", "waves")}
  return making.parts, making.styles, making.told


def headFacts(library, name):
  """(neck, how many units make a head) of a drawn head."""
  part = library.part(name)
  if part.seen is None:
    raise DrawingError(f"{name} is no head drawn by the change head: it does not say from where it is seen")
  middle, mouth = placed(part.points["middle"]), placed(part.points["mouth"])
  side, rise, tilt = (math.radians(value) for value in (part.seen.side, part.seen.rise, part.seen.tilt))
  long = float(numpy.hypot(*(mouth - middle))) / (eyesToMouth * math.cos(rise))
  aside, down = -math.sin(side) * eyesAhead, eyesToNeck * math.cos(rise) - math.cos(side) * eyesAhead * math.sin(rise)
  return middle + long * numpy.array([aside * math.cos(tilt) - down * math.sin(tilt), aside * math.sin(tilt) + down * math.cos(tilt)]), long


def lightOf(library, name, poses, settings):
  return round(evaluated(library, name, poses, settings, 1).settings.get("light", 0))


def forStage(library, name, poses, settings, tall):
  """A face as a stage has it: ({"": its picture without shadow, " shadow": its shadow in white, " loose": what of it goes with the wind}, what is told of it,
  the points of the head as pixels of the picture)."""
  neck, long = headFacts(library, name)
  part, light = library.part(name), lightOf(library, name, poses, settings)
  if light < 0:
    raise DrawingError(f"{name}: a face is handed over in a light, own or from a side, and its control light stands at {light}")
  side = next(side for side, number in sides.items() if number == light)
  if f"shadow{side.capitalize()}" not in {mark.id for mark in part.marks} and (side != "own" or "light" in part.controls):
    there = [mark.id.removeprefix("shadow").lower() for mark in part.marks if mark.id.startswith("shadow")]
    raise DrawingError(f"{name} has no shadow for a light from {side}; there are {', '.join(there) or 'none'}")
  bounds = boundsOf(library.shapes(name, poses, settings, 0.5))
  scale = tall / long
  window = Window(*bounds, scale)
  shapes = library.shapes(name, poses, settings, 0.05 / scale)
  isShadow = lambda shape: shape.mark.startswith("shadow")
  picture = asBytes(painted([shape for shape in shapes if not isShadow(shape)], library, window))
  # What lies over the shadow, an eye or a lock, stays out of it.
  mask = numpy.zeros(picture.shape[:2], numpy.float32)
  uppermost = numpy.zeros(picture.shape[:2], numpy.uint8)
  waving, ink, firm, shadow = 1, 2, 3, 4
  kindOf = lambda shape: shadow if isShadow(shape) else ink if shape.mark == "ink" else waving if shape.mark in part.seen.waves else firm
  for kind, together in itertools.groupby(shapes, kindOf):
    cover = painted(list(together), library, window)[..., 3]
    mask = mask * (1 - cover) + (cover if kind == shadow else 0)
    uppermost[cover > 0.5] = min(kind, firm)
  pictures = {"": picture, " shadow": (mask * 255 + 0.5).astype(numpy.uint8)}
  if part.seen.waves:
    # Black hair and the ink between locks wave as what is nearest to them; from the skull outwards the hair is the looser.
    awayFrom = lambda kind: cv2.distanceTransform((uppermost != kind).astype(numpy.uint8), cv2.DIST_L2, 5) if (uppermost == kind).any() else numpy.full(mask.shape, numpy.inf)
    waves = (uppermost == waving) | (uppermost == ink) & (awayFrom(firm) > (0.03 * tall if "ink" in part.seen.waves else awayFrom(waving)))
    middle = (placed(part.points["middle"]) - bounds[:2]) * scale - numpy.array([math.sin(math.radians(part.seen.side)) * 0.25, 0.12]) * tall
    rows, columns = numpy.indices(mask.shape)
    loose = ((numpy.hypot(columns - middle[0], rows - middle[1]) / tall - firmTo) / (looseFrom - firmTo)).clip(0, 1) * waves
    pictures[" loose"] = (loose * 255 + 0.5).astype(numpy.uint8)
  told = {"about": part.about, "neck": [float(value) for value in (neck - bounds[:2]) * scale], "perHead": round(tall, 1), "side": part.seen.side, "rise": part.seen.rise, "tilt": part.seen.tilt, **({"collar": {library.style(mark.style).colour: part.seen.collar[mark.id] for mark in part.marks if mark.id in part.seen.collar}} if part.seen.collar else {}), **({"lightFrom": side} if side != "own" else {})}
  return pictures, told, {point: (placed(at) - bounds[:2]) * scale for point, at in part.points.items()}


def written(pictures, told, who, into, called):
  os.makedirs(into, exist_ok=True)
  names = {"": "picture", " shadow": "shadow", " loose": "loose"}
  for ending, image in pictures.items():
    cv2.imencode(".png", image if ending else cv2.cvtColor(image, cv2.COLOR_RGBA2BGRA))[1].tofile(os.path.join(into, f"{called}{ending}.png"))
  told = {"about": told["about"], "who": who, **{names[ending]: f"{called}{ending}.png" for ending in pictures}} | told
  with open(os.path.join(into, f"{called}.json"), "w", encoding="utf-8") as file:
    json.dump(told, file, ensure_ascii=False, indent=1)
  return os.path.join(into, f"{called}.json")


def handedOver(library, name, poses, settings, who, into, tall, called):
  """Writes a face of a head for a stage."""
  pictures, told, _ = forStage(library, name, poses, settings, tall)
  return written(pictures, told | {"neck": [round(value, 1) for value in told["neck"]]}, who, into, called)


def handedOverBetween(library, first, second, count, who, into, tall, called):
  """Writes the faces between two poses of two heads: what the points of both heads name moves over from one to the other, their colours change, and
  the second comes over the first in tongues from the crown down, so that every line is of one of them and none is double."""
  poses = [library.pose(name) for name in (first, second)]
  faces = [forStage(library, pose.part, [name], {}, tall) for name, pose in zip((first, second), poses)]
  points = [{name: at - numpy.array(told["neck"]) for name, at in own.items()} for _, told, own in faces]
  shared = sorted(set(points[0]) & set(points[1]))
  if len(shared) < fewestShared:
    raise DrawingError(f"{poses[0].part} and {poses[1].part} share the points {', '.join(shared)}; a change over needs {fewestShared}, the crown among them")
  if "crown" not in shared:
    raise DrawingError(f"{poses[0].part} and {poses[1].part} share no point crown, from where the change comes down")
  places = [numpy.array([[0.0, 0.0], *(own[name] for name in shared)]) for own in points]
  corners = [numpy.array([-numpy.array(told["neck"]), numpy.array(pictures[""].shape[1::-1]) - told["neck"]]) for pictures, told, _ in faces]
  low, high = numpy.floor(numpy.min(corners, axis=(0, 1)) - 0.05 * tall), numpy.ceil(numpy.max(corners, axis=(0, 1)) + 0.05 * tall)
  width, height = (high - low).astype(int)
  coarse = 8
  rows, columns = numpy.mgrid[0:height // coarse + 2, 0:width // coarse + 2].astype(float)
  grid = numpy.stack([columns.ravel(), rows.ravel()], axis=1) * coarse + low
  tones = [{mark.id: colourOf(library.style(mark.style).colour) for mark in library.part(pose.part).marks if mark.kind == "fill" and mark.id not in library.part(pose.part).seen.collar} for pose, (_, told, _) in zip(poses, faces)]
  cloth = [set(library.part(pose.part).seen.collar) for pose in poses]
  alike = [name for name in tones[0] if name in tones[1] and name not in cloth[0] | cloth[1]]
  files = []
  for number in range(1, count + 1):
    share = number / (count + 1)
    between = places[0] * (1 - share) + places[1] * share
    laid = []
    for index, ((pictures, told, _), own) in enumerate(zip(faces, places)):
      way = RBFInterpolator(between, own - between, smoothing=0.001 * tall, kernel="thin_plate_spline")(grid).reshape(*rows.shape, 2)
      # Beyond the points the surface would run away; there the way is no longer than it is at one of them.
      most = numpy.abs(own - between).max(0) * 1.3
      way = cv2.resize(way.clip(-most, most).astype(numpy.float32), None, fx=coarse, fy=coarse, interpolation=cv2.INTER_LINEAR)[:height, :width]
      down, across = numpy.mgrid[0:height, 0:width].astype(numpy.float32)
      where = numpy.dstack([across + way[..., 0] + low[0] + told["neck"][0], down + way[..., 1] + low[1] + told["neck"][1]]).astype(numpy.float32)
      drawn = {ending: cv2.remap(covered(image) if not ending else image.astype(numpy.float32) / 255, where, None, cv2.INTER_LINEAR) for ending, image in pictures.items()}
      colours = drawn[""][..., :3] / numpy.maximum(drawn[""][..., 3:], 1e-4)
      near, moved = numpy.full((height, width), 0.12, numpy.float32), numpy.zeros_like(colours)
      for name, tone in tones[index].items():
        off = numpy.abs(colours - tone).max(2)
        moved[off < near] = (tones[1 - index][name] - tone) * (share if index == 0 else 1 - share) if name in alike else 0
        near = numpy.minimum(near, off)
      colours += moved
      drawn[""] = numpy.dstack([colours.clip(0, 1) * drawn[""][..., 3:], drawn[""][..., 3]])
      laid.append(drawn)
    crown = between[1 + shared.index("crown")] - low
    away, around = numpy.hypot(across - crown[0], down - crown[1]) / tall, numpy.arctan2(down - crown[1], across - crown[0])
    tongues = 0.1 * numpy.abs((around * 5 / math.pi + 0.3 * numpy.sin(7 * away)) % 2 - 1) + 0.05 * numpy.abs((around * 13 / math.pi) % 2 - 1)
    present = numpy.maximum(laid[0][""][..., 3], laid[1][""][..., 3]) > 0.5
    front = away + tongues
    edge = numpy.quantile(front[present], share)
    later = ((edge - front) * tall / 2 + 0.5).clip(0, 1)[..., None].astype(numpy.float32)
    mixed = {}
    for ending in faces[0][0]:
      if ending in laid[1]:
        parts = [drawn[ending].reshape(height, width, -1) for drawn in laid]
        mixed[ending] = parts[0] * (1 - later) + parts[1] * later
    # Ends of locks that hang on nothing any more go.
    found, pieces, sizes, _ = cv2.connectedComponentsWithStats((mixed[""][..., 3] > 0.3).astype(numpy.uint8), connectivity=8)
    small = [piece for piece in range(1, found) if sizes[piece, cv2.CC_STAT_AREA] < 0.02 * tall * tall]
    mixed[""] = mixed[""] * (cv2.dilate(numpy.isin(pieces, small).astype(numpy.uint8), numpy.ones((5, 5), numpy.uint8)) == 0)[..., None]
    picture = numpy.dstack([mixed[""][..., :3] / numpy.maximum(mixed[""][..., 3:], 1e-4), mixed[""][..., 3]])
    pictures = {ending: ((picture if not ending else image[..., 0]).clip(0, 1) * 255 + 0.5).astype(numpy.uint8) for ending, image in mixed.items()}
    told = {name: float(faces[0][1][name] * (1 - share) + faces[1][1][name] * share) for name in ("side", "rise", "tilt")}
    collar = faces[0][1].get("collar", {}) | faces[1][1].get("collar", {})
    files.append(written(pictures, {"about": f"{first} on its way to {second}, {share:.2f}", "neck": [round(float(value), 1) for value in -low], "perHead": round(tall, 1), **told,
      **({"collar": collar} if collar else {})}, who, into, f"{called}{number}"))
  return files


def colourOf(text):
  return numpy.array([int(text[place:place + 2], 16) / 255 for place in (1, 3, 5)], numpy.float32)


def covered(picture):
  """Colours times their cover, so that nothing of what is clear is mixed in."""
  picture = picture.astype(numpy.float32) / 255
  return numpy.dstack([picture[..., :3] * picture[..., 3:], picture[..., 3]])


def shown(library, name, faces, large):
  """The faces of a head large in a row after the picture it came from, and small below them, as they are seen in a film."""
  part = library.part(name)
  headFacts(library, name)
  reference, window = library.reference(part.drawnFrom.reference), part.drawnFrom.window
  scale = large / max(window[2:])
  view = Window(*window, scale)
  onGrey = lambda picture: picture[..., :3] + numpy.array([0.55, 0.56, 0.6], numpy.float32) * (1 - picture[..., 3:])
  pictures = [referencePicture(reference, library, view)[..., :3], *(onGrey(painted(library.shapes(name, poses, settings, 0.05 / scale), library, view)) for poses, settings in faces)]
  tall = max(picture.shape[0] for picture in pictures)
  # In a film 240 wide a face near fills about two thirds of the height.
  share = lookNow * 9 / 16 * 0.8 / tall
  small = [cv2.resize(picture, None, fx=share, fy=share, interpolation=cv2.INTER_AREA) for picture in pictures]
  room = lambda picture, height, width: cv2.copyMakeBorder(picture, 0, height - picture.shape[0], 0, width - picture.shape[1], cv2.BORDER_CONSTANT, value=(1, 1, 1))
  wide = max(picture.shape[1] for picture in pictures) + 8
  rows = [numpy.hstack([room(picture, max(each.shape[0] for each in row) + 8, wide) for picture in row]) for row in (pictures, small)]
  return (numpy.vstack(rows)[..., :3] * 255 + 0.5).clip(0, 255).astype(numpy.uint8)
