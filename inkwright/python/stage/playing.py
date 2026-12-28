"""Stages played: the people in their place with the things round them, frame by frame, every shot a small film on twos."""
import dataclasses
import json
import math
import os

import cv2
import numpy

from artwork import studio
from artwork.crew import crew
from artwork.curves import DrawingError
from artwork.library import lightName, shadeName, stylesFile, tonesIn
from artwork.movies import encoded
from people.solving import unit
from stage import figures, things
from stage.burning import Burning, tones
from stage.changing import coveredBy, cracked, flownApart, peopleStyled, requireSpot, sceneApart, stepsOf, styled
from stage.growing import grown
from stage.hanging import Sheet, headParts, beforeHim, farthestOff, fitting, hang, litOn, posesOf, readDrawing, refuseWrongSide, seenFrom, sheetDrawing, withoutHeads, wornBy
from stage.model import Somewhere, everyone
from stage.painted import heldPart
from stage.scenery import Scene, View, fillFaces, rgbOf, triangles, viewed
from stage.shots import Hung, Lit, hungAt, marksOf, readCues, readPlace, readStage, stageNames
from stage.staging import Played, eased, heldIn, parts as bodyParts

rate, step = 24, 2
# From how many degrees up or down on a head is told of.
raisedFrom = 25
# Putting a shot together costs more than a picture of it, so a process gets some at once.
together = 16
farthest, marksOnGround, tooNearFrom = 3000, 420, 4
refusals = DrawingError, KeyError, ValueError, numpy.linalg.LinAlgError
shadowColour = "#0a0a12"
layoutWord = "LAYOUT"
# What of somebody stays a solid in space when his body is drawn as a figure.
stillSolid = ("neck", "collar", "shirtCollar", "sword")
plainSky = "#26335c", "#8fa3c4"


def tonesOf(folder, lights):
  """Of each light its colour, how dark it is where it does not fall, and the colour of that dark at its brightest: its own, or those of the palette it names."""
  named = {light.palette for light in lights} - {None}
  if named:
    with studio.openProject(folder).library() as library:
      palettes = library.model(stylesFile).palettes
    for name in sorted(named):
      if name not in palettes or not tonesIn(palettes[name], name):
        raise DrawingError(f"a light names the palette {name}, and the project has no palette of that name with a {lightName} and a {shadeName}; it has {', '.join(palettes) or 'none yet'}")
  told = []
  for light in lights:
    if light.palette is None:
      told.append((rgbOf(light.colour), light.dark, numpy.ones(3)))
    else:
      lit, shade = (rgbOf(tone) for tone in tonesIn(palettes[light.palette], light.palette))
      told.append((lit, 1 - float(shade.max()), shade / max(float(shade.max()), 1e-3)))
  return told


class Shot:
  def __init__(self, folder, places, name, sung, version="stages"):
    self.name = name
    stage, self.round = readStage(folder, version, name, sung)
    self.places = [(at, readPlace(places, place)) for at, place in ([(0, self.round.place)] if self.round.place else []) + self.round.places]
    if not self.places or self.places[0][0] > 0:
      self.places.insert(0, (0, None))
    for part in {layer.part for _, place in self.places if place for told in place.painted for layer in told.layers}:
      heldPart(folder, part)
    self.length, self.grounds = stage.length, {}
    marks = marksOf({name: spot for _, place in self.places if place for name, spot in place.marks.items()})
    known = {thing.id or thing.what for thing in self.round.things} | {name.split(".")[0] for name in marks}
    for key in stage.eye:
      # One place looked at stands in the middle of the picture; who has a body hangs from his head.
      if isinstance(key.on, str) and key.on in known and key.on not in {one.called for one in stage.people}:
        key.on = f"{key.on}.chest"
    self.played = Played(folder, stage, marks, self.round.heads)
    kinds = {"a part of the place": [part for _, place in self.places if place for part in [*place.parts, *(layer.name for told in place.painted for layer in told.layers)]], "one of the people": list(self.played.somebodies),
      "a thing on the stage": [thing.id or thing.what for thing in [*self.round.things, *stage.things]]}
    self.steps, self.aparts, self.cracks = stepsOf(self.round.goes, kinds, next(iter(self.played.somebodies), ""))
    for each in self.steps:
      requireSpot(each.comes)
    # While it is a list, what covers drawn heads is put into it.
    self.covers = None
    self.folder, strangers = folder, sorted(set(self.round.heads) - set(self.played.somebodies))
    if strangers:
      raise DrawingError(f"heads: {', '.join(strangers)} is not in this shot; there are {', '.join(self.played.somebodies)}")
    for keys in self.round.heads.values():
      for key in keys:
        if key.drawing is not None:
          readDrawing(folder, key.drawing)
    self.lights = self.round.lights or [Lit(**{"from": stage.light.from_}, colour=stage.light.colour, dark=stage.light.dark, palette=stage.light.palette, reach=stage.light.reach, lamp=stage.light.lamp)]
    self.tones = tonesOf(folder, self.lights)
    self.sheets = None
    # Whose body is drawn as a figure, the drawn hands of everyone, and why who is not: by what he wears, or by where the eye stood when it was tried.
    self.hands = [part for part in heldIn(folder, everyone).drawn if part.shows != "head"]
    self.plain = {name: f"wears {', '.join(lacks)}, which a figure does not draw yet" for name, person in self.played.people.items() for lacks in [figures.lacking(person.look)] if lacks}

  def lightAt(self, frame):
    """The direction, the colour and the darkness of the light, and the colour of its dark side at its brightest."""
    told = None
    for light, (colour, dark, shade) in zip(self.lights, self.tones):
      now = numpy.array([*unit(numpy.array(light.from_, float)), *colour, dark, *shade])
      if told is None:
        told = now
      elif frame >= light.at:
        share = eased(min((frame - light.at + 1) / light.over, 1.0), "steady")
        told = told * (1 - share) + now * share
    return told[:3], told[3:6], float(told[6]), told[7:]


  def seen(self, frame):
    """The solids of the people, all places, and the eye."""
    solids, spots = self.played.scene(frame)
    return solids, *self.placed(frame, spots)

  def placed(self, frame, spots=None):
    """All places and the eye, for which nobody's solids are needed."""
    spots = self.played.posed(frame)[1] if spots is None else spots
    for thing in self.round.things:
      at = things.placeOf(thing, self.played, spots, frame)
      middle = at if thing.to is None else (at + self.played.spot(thing.to, spots)) / 2
      spots |= marksOf({thing.id or thing.what: middle})
    return spots, self.played.eyeAt(frame, 16 / 9, spots)

  def inPicture(self, name, spots, eye):
    """How large somebody's head is against the height of the picture, or nothing where his eyes are not in it."""
    (x, y, away), = eye.seen(spots[f"{name}.eyes"], 16, 9)
    return eye.focal(1) / max(away, 0.1) * self.played.people[name].look.face.size if away > 0.4 and -1 < x < 17 and -1 < y < 10 else None

  def sheeted(self):
    """Whose head hangs from his sheet through this slot, {name: Sheet}: who is seen, wherever he is seen, from the side one of his drawn heads is drawn
    from, and whose every face that head has a pose for. Of who has drawn heads and is not, why not is kept as misfits."""
    if self.sheets is None:
      self.sheets, self.misfits, seen = {}, [], {}
      for frame in range(0, self.length, step):
        spots, eye = self.placed(frame)
        for name in self.played.somebodies:
          if self.inPicture(name, spots, eye):
            seen.setdefault(name, []).append(seenFrom(eye, spots, name)[:2])
      for name, sides in seen.items():
        heads = [part for part in self.played.people[name].drawn if part.shows == "head"]
        if not heads:
          continue
        head, mirrored, off = fitting(heads, sides)
        poses, absent = posesOf(head, self.played.keys[name])
        ranges = " and ".join(f"{min(values):.0f} to {max(values):.0f}" for values in zip(*sides))
        if off > farthestOff:
          self.misfits.append(f"{name} is seen up to {off:.0f} degrees off the side his nearest drawn head {head.part} is drawn from ({head.faces:g} and {head.rise:g}): "
            f"through the slot he looks {ranges} above; the head of his sheet does not hang here")
        elif absent:
          self.misfits.append(f"{name}'s drawn head {head.part} has no pose for {', '.join(absent)} (says and standIns of people.{self.played.somebodies[name].who}.drawn); it does not hang here")
        else:
          self.sheets[name] = Sheet(head, mirrored, poses)
    return self.sheets

  def figuresAt(self, frame, eye, light, width, height, names):
    """Of those named, who can be drawn as a figure on this frame: his picture at its place in one of the stage, colours by their alpha, and how far off he is.
    Who cannot, as when the eye stands nearer than a part of him, is kept in plain with the reason."""
    told, posed = {}, self.played.posed(frame)[0] if names else {}
    for name in names:
      body, place, *_ = posed[name]
      person, root = self.played.personAt(name, frame), numpy.asarray(place, float)
      try:
        matrix, far = figures.placing(eye, root, body, person, width, height)
        value, styles = figures.figureOf(body, person, person.look, name, self.hands, root, eye, light[0], float(numpy.hypot(*matrix[0, :2])) * person.headLength * 1920 / width)
        told[name] = figures.painting(self.folder, value, styles, self.paletteAt(frame), light[1:], matrix, width, height), far
      except DrawingError as error:
        self.plain[name] = f"cannot be drawn as a figure at frame {frame}: {error}"
    return told

  def paletteAt(self, frame):
    """The palette the light of a frame names for drawn heads."""
    return ([None] + [light.palette for light in self.lights if light.at <= frame])[-1]

  def poolsAt(self, frame, spots, eye):
    """How far the light of a frame reaches over the place, its lamp if it has one, and where the people in the picture are, or what the eye looks at: (reach, lamp, people)."""
    light = [light for light in self.lights if light.at <= frame][-1]
    people = [spots[f"{name}.chest"] for name in self.played.somebodies if self.inPicture(name, spots, eye)]
    lamp = None if light.lamp is None else self.played.spot(light.lamp if isinstance(light.lamp, str) else list(light.lamp), spots)
    return light.reach, lamp, numpy.mean(people, axis=0) if people else eye.target

  def picture(self, frame, width):
    """The picture of a frame in eight bits, red first."""
    height, style, waiting = round(width * 9 / 32) * 2, {}, []
    for change in self.steps:
      share = change.share(frame)
      if share >= 1 and not waiting:
        style |= {name: change.style for name in change.names}
      elif share > 0:
        waiting.append((change, share))
    seen = self.seen(frame)
    picture = self.staged(seen, frame, width, height, style)
    for change, share in waiting:
      # What is on its way is painted as it was and as it will be, and laid together as far as it has come.
      style = style | {name: change.style for name in change.names}
      spot = None
      if "." in change.comes:
        (x, y, _), = seen[2].seen(self.played.spot(change.comes, seen[1]), width, height)
        spot = x / width, y / height
      covered = coveredBy(change.comes, share, height, width, frame, spot)
      picture = picture * (1 - covered) + self.staged(self.seen(frame), frame, width, height, style) * covered
    for flood in self.round.floods:
      if flood.at <= frame:
        share = eased(min((frame - flood.at + step) / max(flood.over, step), 1.0), "steady")
        plain = picture if flood is self.round.floods[0] else plain
        over = picture if flood is self.round.floods[0] else over
        over = over * (1 - share) + (rgbOf(flood.colour) * flood.much + plain * (1 - flood.much)) * share
        picture = over
    return (picture * 255 + 0.5).clip(0, 255).astype(numpy.uint8)

  def staged(self, seen, frame, width, height, style):
    (solids, spots, eye), (toward, colour, dark, hue) = seen, self.lightAt(frame)
    flying = [(names, fromBelow, (frame - at + step) / max(over, step)) for names, fromBelow, at, over in self.aparts if at <= frame < at + over]
    people = {name: (share, fromBelow, spots[f"{name}.hips"]) for names, fromBelow, share in flying for name in names if name in self.played.somebodies}
    if style or people:
      peopleStyled(solids, self.played, style, people)
    order = list(self.played.somebodies)
    bodies = {name: solids.cornersOf(index * len(bodyParts), (index + 1) * len(bodyParts)) for index, name in enumerate(order) if style.get(name) != "gone" and name not in people}
    sheets = {name: sheet for name, sheet in self.sheeted().items() if style.get(name) != "gone" and name not in people and self.inPicture(name, spots, eye)}
    hung = {name: keys for name, keys in self.round.heads.items() if name not in sheets and style.get(name) != "gone" and name not in people and any(key.drawing for key, _ in hungAt(keys, frame))}
    if hung or sheets:
      drawings = {name: [key.drawing for key, _ in hungAt(keys, frame)] for name, keys in hung.items()}
      withoutHeads(solids, order, [*sheets, *(name for name, held in drawings.items() if all(held))], [*(name for name, sheet in sheets.items() if sheet.head.collar),
        *(name for name, held in drawings.items() if any(one and readDrawing(self.folder, one)[0].collar for one in held))])
    figured = self.figuresAt(frame, eye, (toward, colour, hue * (1 - dark)), width, height, [name for name in order if self.hands and name not in self.plain and style.get(name) is None and name not in people])
    # The solids of who is drawn as a figure are left out, but for his head, his neck and his collar, which a figure does not draw, and the sword at his hip.
    unseen = {order.index(name) * len(bodyParts) + number for name in figured for number, part in enumerate(bodyParts) if number not in headParts and part not in stillSolid}
    pictured, away = solids.picture(eye, width, height, toward, colour * 255, dark, hue, unseen)
    # The farthest first, so that whoever stands before another covers him.
    drawn = {}
    for name in sorted({*hung, *sheets, *figured}, key=lambda name: -numpy.linalg.norm(spots[f"{name}.neck"] - eye.position)):
      if name in figured:
        pictured, away = figures.laid(pictured, away, *figured[name])
      if name not in hung and name not in sheets:
        continue
      look = self.played.personAt(name, frame).look
      worn, unit = wornBy(look), eye.focal(height) / max(0.3, float(numpy.linalg.norm(spots[f"{name}.neck"] - eye.position)))
      if name in sheets:
        sheet = sheets[name]
        pose, trembles = sheet.at(frame)
        hanging = [(*sheetDrawing(self.folder, name, sheet.head, pose, self.paletteAt(frame) or sheet.head.palette, unit * look.face.size), Hung(mirrored=sheet.mirrored, trembles=trembles), 1.0, True, sheet.head.collar)]
      else:
        for key, _ in hungAt(hung[name], frame):
          if key.drawing is not None:
            refuseWrongSide(self.folder, name, key, eye, spots, frame)
        hanging = [(told, layers, key, share, False, bool(told.collar)) for key, share in hungAt(hung[name], frame) if key.drawing is not None for told, layers in [readDrawing(self.folder, key.drawing, worn)]]
      pictured, away, lies, shown = hang(name, hanging, frame, eye, spots, pictured, away, beforeHim(solids, order, name, eye, width, height), colour, dark, hue, style.get(name),
        self.played.stage.wind, litOn(solids, order, name, eye, pictured, away, worn, unit), look.face.size)
      drawn[name] = lies, shown
    place = [held for at, held in self.places if at <= frame][-1]
    states = tuple(([names for at, names in self.round.states if at <= frame] or [[]])[-1])
    scene = self.ground(place, states, style, [(names, share) for names, _, share in flying])
    for told in place.painted if place else ():
      if (not told.only or set(told.only) & set(states)) and not set(told.without) & set(states):
        scene.painted = told, self.folder, style
    scene.back, scene.frame = (self.round.back, len(scene.colours) + 1), frame
    shade = scene.colour(shadowColour, inked=False, flat=True)
    for one in self.played.somebodies:
      if len(bodies.get(one, ())):
        shadow(scene, bodies[one], float(spots[f"{one}.feet"][1]), toward, shade)
    scene.eye, scene.strings = eye, list(solids.strings)
    numbers = {}
    for thing in self.round.things:
      name = thing.id or thing.what
      scene.style = style.get(name)
      if scene.style != "gone":
        before, counts = len(scene.colours), (len(scene.balls), len(scene.corners))
        things.lay(scene, thing, self.played, spots, frame)
        numbers[name] = range(before, len(scene.colours))
        for share in (share for names, _, share in flying if name in names and counts != (len(scene.balls), len(scene.corners))):
          sceneApart(scene, counts, share, (thing.length or thing.size or 1) * 5)
    view = View(eye.position, eye.matrix * numpy.array([[1], [-1], [1]]), eye.focal(1), (0.5 + eye.aside, 0.5))
    picture, owners = viewed(scene, view, width, height, (toward, colour, dark, hue, self.poolsAt(frame, spots, eye)), [rgbOf(held) for held in plainSky], 160 if place is None else None, pictured, away)
    if self.covers is not None:
      self.covers += [(name, frame, *coverOf(lies, shown, owners, numbers)) for name, (lies, shown) in drawn.items() if lies.any()]
    for names, at, over in self.cracks:
      if at <= frame:
        picture = cracked(picture, numpy.isin(owners, [number for name in names for number in numbers.get(name, ()) if not scene.shining[number]]), min((frame - at + step) / max(over, step), 1.0))
    return picture

  def ground(self, place, states, style, flying):
    """What of the place is there, in its colours or in those of its style."""
    if place is None:
      return plainGround()
    if (id(place), states) not in self.grounds:
      self.grounds[id(place), states] = facesOf(place, states)
    held, looks = self.grounds[id(place), states], tuple(sorted((name, told or "") for name, told in style.items()))
    if not flying and (id(place), states, looks) in self.grounds:
      return self.grounds[id(place), states, looks].copied()
    scene, numbers = Scene(), {}
    for names, share in flying:
      moved = [each for each in held if each[0] in names]
      if moved:
        whole = numpy.concatenate([each[4] for each in moved])
        middle = whole.mean((0, 1))
        reach = float(numpy.percentile(numpy.linalg.norm((whole.mean(1) - middle)[:, [0, 2]], axis=1), 90)) * 1.6
        held = [(*each[:4], flownApart(each[4], middle, reach, share), False) if each[0] in names else each for each in held]
    for part, colour, far, veil, corners, isLined in held:
      told = style.get(part)
      if told == "gone":
        continue
      if veil is not None:
        scene.veils.append((corners.reshape(-1, 9), styled(rgbOf(place.colours[colour])[None], told)[0], veil))
        continue
      if (colour, told, isLined, far) not in numbers:
        plain = rgbOf(place.colours[colour])
        numbers[colour, told, isLined, far] = scene.colour("#ffffff", True, False) if told == "light" else scene.colour(styled(plain[None], told)[0], inked=False, flat=True, lined=isLined and told is None,
          brushed=not far and told is None)
      (scene.far if far else scene.corners).append(numpy.column_stack([corners.reshape(-1, 9), numpy.full(len(corners), numbers[colour, told, isLined, far])]))
    for name, part in place.parts.items():
      if part.fires and style.get(name) not in ("gone", "black") and not (part.only and not set(part.only) & set(states) or set(part.without) & set(states)):
        for told in part.fires:
          for x, y, z, _, size in ((*stand, 0, 1)[:5] if len(stand) == 3 else (*stand, 1)[:5] for stand in part.stands or [[0, 0, 0]]):
            spot = numpy.array(told.at, float) * size + (x, y, z)
            colours = things.coloursOf(told.colours and [place.colours[colour] for colour in told.colours] or tones)
            scene.fires.append(Burning(spot, spot, told.thick * size, told.high * size, colours, None, told.wick, leans=told.leans, seed=told.seed + round(x + 3 * z) % 50))
      if part.gradient and style.get(name) != "gone" and not (part.only and not set(part.only) & set(states) or set(part.without) & set(states)):
        scene.sky = [numpy.radians([above for above, _ in part.gradient]), styled(numpy.array([rgbOf(place.colours[colour]) for _, colour in part.gradient]), style.get(name))]
    if not flying:
      self.grounds[id(place), states, looks] = scene
    return scene.copied()

  def tooNear(self):
    """Parts of the place that stand so near before the eye that they fill a good part of the picture as one flat patch: on which frame most, and how much."""
    found, light = {}, numpy.array([0.0, 0, 1])
    for frame in range(0, self.length, 6):
      place = [held for at, held in self.places if at <= frame][-1]
      if place is None:
        continue
      states, eye = tuple(([names for at, names in self.round.states if at <= frame] or [[]])[-1]), self.seen(frame)[2]
      if (id(place), states) not in self.grounds:
        self.grounds[id(place), states] = facesOf(place, states)
      parts, gone = {}, {name for change in self.steps if change.style == "gone" and change.share(frame) >= 1 for name in change.names}
      for part, _, far, veil, corners, _ in self.grounds[id(place), states]:
        if not far and veil is None and part not in gone:
          near = corners[(numpy.linalg.norm(corners - eye.position, axis=2).min(1) < 40)]
          if len(near):
            parts.setdefault(part, []).append(near)
      rows = eye.matrix * numpy.array([[1], [-1], [1]])
      for part, held in parts.items():
        corners = (numpy.concatenate(held) - eye.position) @ rows.T
        owners, depths = numpy.zeros((45, 80), numpy.int32), numpy.full((45, 80), 1e12, numpy.float32)
        fillFaces(corners, numpy.ones(len(corners), numpy.int32), eye.focal(45), numpy.array([80 * (0.5 + eye.aside), 22.5]), owners, depths, numpy.zeros((45, 80), numpy.float32), light, 0.3)
        share = float((depths < tooNearFrom).mean())
        if share > max(0.1, found.get(part, (0, 0))[0]):
          found[part] = share, frame
    return [f"{part} of the place stands right before the eye at frame {frame} and fills {share:.0%} of the picture: move it, or the eye" for part, (share, frame) in found.items()]

  def eyeMoves(self):
    """How far the eye goes from each drawing to the next: how far what it looked at and what lies round that shift, in picture heights."""
    eyes, told = [self.seen(frame)[2] for frame in range(0, self.length, step)], []
    for before, now in zip(eyes, eyes[1:]):
      away = max(2.0, float(numpy.linalg.norm(before.position - before.target)))
      spread = math.tan(math.radians(before.spread) / 2) * away * 0.6
      spots = before.position + before.matrix[2] * away + numpy.array([before.matrix[0] * x * spread + before.matrix[1] * y * spread for x in (-1, 1) for y in (-1, 1)])
      told.append(round(float(numpy.linalg.norm((now.seen(spots, 16, 9) - before.seen(spots, 16, 9))[:, :2], axis=1).mean()) / 9, 4))
    return told

  def headsSeen(self):
    """For drawing heads: of everybody whose head is a sixth of the picture high or more, on which frames, how large, and which way he looks in it, from how
    far above he is seen and how far he leans, from the least to the most."""
    told = {}
    for frame in range(0, self.length, 2 * step):
      spots, eye = self.placed(frame)
      for name in self.played.somebodies:
        large = self.inPicture(name, spots, eye)
        if large and large > 1 / 6:
          told.setdefault(name, []).append((frame, *seenFrom(eye, spots, name), large))
    ranges = lambda rows, column, digits: [round(pick(row[column] for row in rows), digits) for pick in (min, max)]
    return {name: {"frames": [rows[0][0], rows[-1][0]], "side": ranges(rows, 1, None), "rise": ranges(rows, 2, None), "lean": ranges(rows, 3, None), "large": ranges(rows, 4, 2),
      "head": self.sheeted()[name].head.part if name in self.sheeted() else "a picture" if name in self.round.heads else "his own in space"} for name, rows in told.items()}

  def facesSeen(self, frame):
    """Where across the picture each face is, as a share of its width, and how far he looks to its right, from -1 to 1; only who is in it."""
    solids, spots, eye = self.seen(frame)
    bodies, found = self.played.bodies(frame), {}
    for name in self.played.somebodies:
      (x, y, away), = eye.seen(spots[f"{name}.eyes"], 16, 9)
      if away > 0.4 and -1 < x < 17 and -1 < y < 10:
        found[name] = x / 16, float(eye.matrix[0] @ (bodies[name][0].frames["chest"][0] * (1, -1, 1)))
    return found


def plainGround():
  """Where there is no place yet, a ground with marks on it, by which one sees how the eye goes."""
  scene, ground = Scene(), rgbOf("#4a5240")
  scene.face([[-farthest, 0, -farthest], [farthest, 0, -farthest], [farthest, 0, farthest], [-farthest, 0, farthest]], scene.colour(ground, inked=False))
  shades = [scene.colour(ground * share, inked=False) for share in (0.84, 1.12)]
  chance = numpy.random.default_rng(7)
  for number, (x, z, wide, deep) in enumerate(chance.normal(0, 1, (marksOnGround, 4)) * (26, 26, 0.5, 0.25)):
    scene.face([[x - wide, 0.015, z], [x, 0.015, z - deep], [x + wide, 0.015, z], [x, 0.015, z + deep]], shades[number % 2])
  return scene


grownPlaces = {}


def facesOf(place, states):
  """The faces of a place in a state, worked out once in a process: a place read again without a change is the same one (readPlace)."""
  if (id(place), states) not in grownPlaces:
    grownPlaces[id(place), states] = workedFaces(place, states)
  return grownPlaces[id(place), states]


def workedFaces(place, states):
  """The faces of a place in a state: part, colour, whether they go with the eye, how much they cover as a veil, triangles, whether lines are drawn round them."""
  told = []
  for name, part in place.parts.items():
    if part.only and not set(part.only) & set(states) or set(part.without) & set(states):
      continue
    shapes = {colour: numpy.concatenate([triangles(numpy.array([word.split(",") for word in face.split()], float)) for face in faces]) for colour, faces in part.faces.items() if faces}
    growing = grown(part)
    for x, y, z, turn, size in ((*stand, 0, 1)[:5] if len(stand) == 3 else (*stand, 1)[:5] for stand in part.stands or [[0, 0, 0]]):
      angle = math.radians(turn)
      matrix = numpy.array([[math.cos(angle), 0, math.sin(angle)], [0, 1, 0], [-math.sin(angle), 0, math.cos(angle)]]) * size
      told += [(name, colour, part.far, part.veil, corners @ matrix.T + (x, y, z), not part.far) for colour, corners in shapes.items()]
      told += [(name, colour, kind == "sky", part.veil, corners if kind == "sky" else corners @ matrix.T + (x, y, z), kind == "peaks") for colour, kind, corners in growing]
  return told


def shadow(scene, corners, level, toward, number):
  """The shadow that solid triangles throw on the ground, drawn out away from the light, but no farther than by the height of what throws it."""
  way = -toward * (1, 0, 1) / max(0.35, float(toward[1]))
  way = way * min(1.0, 0.9 / max(numpy.linalg.norm(way), 1e-6))
  high = (corners[..., 1:2] - level).clip(0, None)
  # Once more from a little higher: what lies flat on the ground still has a dark edge there.
  thrown = numpy.concatenate([corners + way * high, corners + way * (high + 0.45)])
  thrown[..., 1] = level + 0.12
  scene.corners.append(numpy.column_stack([thrown.reshape(-1, 9), numpy.full(len(thrown), number)]))


@dataclasses.dataclass(frozen=True)
class Asked:
  """Frames of a shot to be painted one after another, or without any what is to be told of the whole shot."""
  name: str
  frames: tuple = ()
  width: int = 0


class Shots:
  """All stages of a folder, each put together when its first frame is asked for. One that cannot be is a card that says why."""

  def __init__(self, folder, places, cues, version):
    self.folder, self.places, self.cues, self.version, self.held = folder, places, cues, version, {}

  def shot(self, name):
    if name not in self.held:
      self.held.clear()
      self.held[name] = Shot(self.folder, self.places, name, self.cues.shots.get(name), self.version)
    return self.held[name]

  def picture(self, asked):
    """What is asked for: a list of pictures, or the length of a shot, what is wrong with it and how its eye moves."""
    if asked.frames:
      return [self.painted(asked.name, frame, asked.width) for frame in asked.frames]
    try:
      shot = self.shot(asked.name)
      notes = {"eyeMoves": shot.eyeMoves(), "heads": shot.headsSeen()}
      return shot.length, remarks(shot), notes
    except refusals as error:
      return None, [f"cannot be played: {type(error).__name__} {error}"], {"eyeMoves": [], "heads": {}}

  def painted(self, name, frame, width):
    try:
      return marked(self.shot(name).picture(frame, width), f"{layoutWord} {name}"), None
    except refusals as error:
      refused = f"{type(error).__name__} {error}"
      return card(f"{name}, frame {frame}: {refused}", width), refused


def marked(picture, words):
  """A picture of a layout says that it is one, so that no film cut from layouts passes for the film."""
  cv2.putText(picture, words, (6, 16), 0, 0.45, (255, 255, 0), 1, cv2.LINE_AA)
  return picture


def card(text, width):
  picture, line, row = numpy.zeros((round(width * 9 / 32) * 2, width, 3), numpy.uint8), "", 40
  picture[..., 0] = 90
  for word in [*text.split(), None]:
    if word is None or len(line) + len(word) > width // 9:
      cv2.putText(picture, line, (12, row), 0, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
      line, row = "", row + 20
    line = f"{line} {word}"
  return picture


def playedInto(folder, places, names, into, ffmpeg, width, version="stages"):
  """Writes <name>.mp4 for each stage, and tells of each what is wrong with it, all their names, and which were refused in whole or in part."""
  os.makedirs(into, exist_ok=True)
  cues, known = readCues(folder), stageNames(folder, version)
  names = names or known
  strange = [name for name in names if name not in known]
  if strange:
    raise DrawingError(f"there is no stage {', '.join(strange)}; there are {', '.join(known)}")
  shots, told, lengths, notes = Shots(folder, places, cues, version), {}, {}, {}
  for name, (length, lines, noted) in zip(names, crew.done(shots, [Asked(name) for name in names])):
    slot = cues.shots[name].length if name in cues.shots else None
    lengths[name], told[name] = length or slot or rate, lines
    if length and slot and length != slot:
      lines.append(f"is {length} frames long and its place in the film {slot}")
    notes[name] = noted
  pictures = crew.done(shots, [Asked(name, tuple(range(0, lengths[name], step)[first:first + together]), width) for name in names
    for first in range(0, -(-lengths[name] // step), together)])
  pictures = (picture for made in pictures for picture in made)
  for name in names:
    length, refused = lengths[name], []
    path, partial = os.path.join(into, f"{name}.mp4"), os.path.join(into, f"{name}.partial.mp4")
    if os.path.exists(partial):
      os.remove(partial)
    encoded(partial, ffmpeg, rate, (picture for start in range(0, length, step) for picture, refusal in [next(pictures)] for _ in [refusal and refused.append(refusal)] for _ in range(min(step, length - start))), False)
    os.replace(partial, path)
    if refused and not any(line.startswith("cannot") for line in told[name]):
      told[name].append(f"{len(refused)} of its pictures cannot be painted: {refused[0]}")
    with open(os.path.join(into, f"{name}.json"), "w", encoding="utf-8") as file:
      json.dump({**notes[name], "refused": refused[:1]}, file)
  return {name: lines for name, lines in told.items() if lines}, names, [name for name in names if any(line.startswith("cannot") or "cannot be painted" in line for line in told[name])]


def picturesOf(path, every=1):
  film, frame = cv2.VideoCapture(path), 0
  while (read := film.read())[0]:
    if frame % every == 0:
      yield read[1][..., ::-1]
    frame += 1
  film.release()


def seen(folder, places, name, frames, width, version="stages"):
  """Frames of one shot as they will be in its film, below one another in pairs, and what is to be told of it."""
  shot = Shot(folder, places, name, readCues(folder).shots.get(name), version)
  beyond = [frame for frame in frames if not 0 <= frame < shot.length]
  if beyond:
    raise DrawingError(f"{name} has the frames 0 to {shot.length - 1}, not {beyond}")
  pictures = [marked(shot.picture(frame, width), f"{layoutWord} {name}: {frame}") for frame in frames]
  pictures += [numpy.zeros_like(pictures[0])] * (len(pictures) % 2 if len(pictures) > 1 else 0)
  across = min(2, len(pictures))
  path = os.path.join(folder, "played", f"{name}, seen.jpg")
  os.makedirs(os.path.dirname(path), exist_ok=True)
  cv2.imencode(".jpg", numpy.vstack([numpy.hstack(pictures[row:row + across]) for row in range(0, len(pictures), across)])[..., ::-1])[1].tofile(path)
  return path, remarks(shot)


def sheetOf(into, names, most=60):
  """What was played, a third of a second apart, each shot from a new row on."""
  cells, across = [], 8
  for name in names:
    taken = [cv2.resize(picture, (240, 135), interpolation=cv2.INTER_AREA) for picture in picturesOf(os.path.join(into, f"{name}.mp4"), rate // 3)]
    for index, cell in enumerate(taken):
      cv2.putText(cell, f"{name}: {index * rate // 3}", (5, 128), 0, 0.42, (255, 255, 0), 1, cv2.LINE_AA)
    cells += taken + [numpy.zeros((135, 240, 3), numpy.uint8)] * (-len(taken) % across)
  path, cells = os.path.join(into, "sheet.jpg"), cells[:most]
  cv2.imencode(".jpg", numpy.vstack([numpy.hstack(cells[row:row + across]) for row in range(0, len(cells) - len(cells) % across, across)])[..., ::-1])[1].tofile(path)
  return path


def besideOneAnother(into, names, ffmpeg):
  """One film of several, side by side, as long as the longest; one that is over holds its last picture."""
  held = [list(picturesOf(os.path.join(into, f"{name}.mp4"))) for name in names]
  path = os.path.join(into, f"{' and '.join(names)}.mp4")
  if os.path.exists(path):
    os.remove(path)
  encoded(path, ffmpeg, rate, (numpy.hstack([pictures[min(frame, len(pictures) - 1)] for pictures in held]) for frame in range(max(map(len, held)))), False)
  return path


def coverOf(lies, shown, owners, numbers):
  """By how much a drawn head is covered, and by what most: a thing by its name, the place, or people, himself among them."""
  before = {"people or their hands": (lies & ~shown).sum(), **{name: (shown & numpy.isin(owners, list(held))).sum() for name, held in numbers.items()}}
  before["the place"] = (shown & (owners > 0)).sum() - sum(before[name] for name in numbers)
  most = max(before, key=before.get)
  return float(sum(before.values()) / lies.sum()), most


def raisedHeads(shot):
  """Whose head goes up or down by more than one would think, from when to when, how far and what he looks at then."""
  runs, frames = {}, range(0, shot.length, step)
  for frame in frames:
    for name, raised in shot.played.headsRaised(frame).items():
      if abs(raised) > raisedFrom:
        of = runs.setdefault((name, raised > 0), [])
        if not of or of[-1][-1][0] < frame - step:
          of.append([])
        of[-1].append((frame, raised))
  lines = []
  for (name, isUp), found in runs.items():
    for run in found:
      frame, raised = max(run, key=lambda at: abs(at[1]))
      looks = shot.played.looksAt(name, frame)
      why = ", as he is posed" if looks is None else f": he looks {looks}" if isinstance(looks, str) else f": he looks at the place {list(looks.place)}" if isinstance(looks, Somewhere) \
        else f": he looks {list(looks)}, and that is a direction; a place is {{\"place\": {list(looks)}}}"
      lines.append(f"the head of {name} goes {abs(raised):.0f} degrees {'up' if isUp else 'down'} at frame {frame}, more than {raisedFrom} from {run[0][0]} to {run[-1][0]}{why}")
  return lines


def remarks(shot):
  """Where the eye went by itself, what stands right before it, whose head goes far up or down, what covers drawn heads, and where the line is crossed."""
  sheets = shot.sheeted()
  lines = [*shot.played.told, *shot.tooNear(), *raisedHeads(shot), *shot.misfits]
  if shot.round.heads or sheets:
    shot.covers = []
    for frame in range(0, shot.length, 6):
      shot.picture(frame, 160)
    for name in {*shot.round.heads, *sheets}:
      found = [(share, frame, what) for who, frame, share, what in shot.covers if who == name and share > 0.08]
      if found:
        share, frame, what = max(found)
        lines.append(f"the drawn head of {name} is covered from frame {found[0][1]} to {found[-1][1]}, most at {frame}: {share:.0%}, by {what}")
    shot.covers = None
  lines += [f"{name} {why}; he is a plain figure here" for name, why in shot.plain.items()]
  if shot.round.line is None:
    return lines
  left, right = shot.round.line
  for frame in range(0, shot.length, 6):
    seen = shot.facesSeen(frame)
    wrong = [f"{left} stands to the right of {right}"] if left in seen and right in seen and seen[left][0] > seen[right][0] else []
    wrong += [f"{who} faces {'left' if way > 0 else 'right'}" for who, way in ((left, 1), (right, -1)) if who in seen and seen[who][1] * way < -0.25]
    if wrong:
      return [*lines, f"the line is crossed at frame {frame}: {', '.join(wrong)}"]
  return lines
