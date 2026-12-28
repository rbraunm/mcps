"""Plays a stage: where everybody is at a frame, from where that is seen, and the picture of it."""
import functools
import math
import os
import re

import numpy

from artwork.curves import DrawingError
from people.between import between
from people.model import BodyPose, Person
from people.posing import bodyIn, builtAs
from people.solving import Body, facings, turned, unit
from stage.becoming import become
from stage.figure import Clothed, flip, parts
from stage.head import onItsWay
from stage.model import Does, EyeKey, Somewhere, Stage, everyone, everyoneMissing, requireLook
from stage.render import Eye, Solids, awayAt, coloured, tube
from stage.shots import checked, hungAt, loaded, namesIn

taken = {"sudden": 4, "steady": 12, "cut": 0}
extents = {"far": 30, "wide": 16, "whole": 10, "knee": 6.6, "waist": 4.7, "bust": 2.9, "face": 1.55, "eyes": 0.62}
heights = {"ground": 0.35, "knee": 2.1, "waist": 4.3, "chest": 5.8, "eye": 7.4, "above": 12, "sky": 22}
lenses = {"wide": 58, "normal": 34, "long": 16}
held = {"left": -0.2, "center": 0, "right": 0.2}
arrowShape = [(0, 0.035), (0.92, 0.035), (0.93, 0.08), (1, 0.01)]
# How far an arrow goes in a drawing, and how far off nobody sees it any more, in heads.
arrowGoes, arrowSeen = 40, 400


@functools.lru_cache(maxsize=256)
def readPerson(path, changed):
  return checked(Person, loaded(path), os.path.basename(path))


def personIn(folder, name):
  person = heldIn(folder, name)
  return person if person.built is None else builtAs(person, personIn(folder, person.built))


def heldIn(folder, name):
  """The file of somebody, or of everyone, as it is now."""
  people = os.path.join(folder, "people")
  path = os.path.join(people, f"{name}.json")
  if not os.path.isfile(path):
    raise DrawingError(everyoneMissing if name == everyone else f"there is no {name} in {people}; there are {namesIn(people) or 'none yet'}")
  return readPerson(path, os.stat(path).st_mtime_ns)


@functools.lru_cache(maxsize=4096)
def solvedAs(folder, who, stamp, pose, facing, isMirrored):
  return solvedFor(personIn(folder, who), folder, who, pose, facing, isMirrored)


def solvedFor(person, folder, who, pose, facing, isMirrored):
  return bodyIn(person, heldIn(folder, everyone), who, pose, facing, isMirrored)


def eased(share, way):
  if way == "sudden":
    return 1 - (1 - share) ** 3
  return share * share * (3 - 2 * share)


class Played:
  """A stage with everything that was left unsaid filled in from what was said before."""

  def __init__(self, folder, stage, marks=(), drawnHeads=None):
    # marks are places of the shot with a name of their own.
    self.marks, self.drawnHeads = dict(marks), drawnHeads or {}
    self.folder, self.stage = folder, stage if isinstance(stage, Stage) else Stage.model_validate(stage)
    self.somebodies = {one.called: one for one in self.stage.people}
    if len(self.somebodies) != len(self.stage.people):
      raise DrawingError("two people of a stage have the same name: give one of them an id")
    heldIn(folder, everyone)
    self.people = {one.called: personIn(folder, one.who) for one in self.stage.people}
    self.others = {each.who: personIn(folder, each.who) for one in self.stage.people for each in one.becomes}
    for who, person in [*((self.somebodies[name].who, person) for name, person in self.people.items()), *self.others.items()]:
      requireLook(who, person)
    self.stamp = tuple(os.stat(os.path.join(folder, "people", f"{name}.json")).st_mtime_ns for name in (everyone, *sorted({one.who for one in self.stage.people})))
    self.keys = {name: self.filled(one) for name, one in self.somebodies.items()}
    self.eyes, self.freed, self.told, self.loosings, self.spotsHeld = [], False, [], {}, {}
    before = EyeKey(on=[one.called for one in self.stage.people] or [0, 4, 0], shows="whole", side="front", height="chest", lens="normal", holds="center", roll=0)
    for key in sorted(self.stage.eye, key=lambda key: key.at):
      before = before.model_copy(update=key.model_dump(exclude_none=True, exclude_unset=True))
      self.eyes.append(before)
      before = before.model_copy(update={"shakes": 0, "way": "slow"})

  def filled(self, one):
    before = Does(pose="stand", to=one.stands, faces=one.faces, face="calm")
    result = []
    for does in sorted(one.does, key=lambda does: does.at):
      before = before.model_copy(update={"walks": False, "way": "steady", "over": None, **{field: value for field in does.model_fields_set if (value := getattr(does, field)) is not None}})
      result.append(before)
    if result[0].at > 0:
      result.insert(0, Does(pose="stand", to=one.stands, faces=one.faces, face="calm"))
    return result

  def moment(self, keys, frame):
    """The key before and the one he goes to, and how far he is on the way."""
    index = max(0, sum(key.at <= frame for key in keys) - 1)
    if index + 1 == len(keys):
      return keys[index], keys[index], 0.0
    here, there = keys[index], keys[index + 1]
    over = getattr(there, "over", None)
    over = over if over is not None else there.at - here.at if there.way == "slow" else min(taken[there.way], there.at - here.at)
    share = 1 - (there.at - frame) / over if over and frame > there.at - over else 0.0
    return here, there, share

  def facingOf(self, name, faces, places):
    if not isinstance(faces, str):
      return float(faces)
    if faces in facings:
      return facings[faces]
    other = faces.split(".")[0]
    if other not in places:
      raise DrawingError(f"{name} faces {faces!r}, which is neither a side of the picture nor somebody here")
    way = numpy.array(places[other]) - places[name]
    return math.degrees(math.atan2(way[0], -way[-1])) if numpy.linalg.norm(way) > 0.01 else 0

  def personAt(self, name, frame):
    """Who he is by then: himself, or on his way to be another."""
    person = self.people[name]
    before, gone, into = person, 0.0, None
    for each in sorted(self.somebodies[name].becomes, key=lambda each: each.at):
      if frame <= each.at:
        break
      if each.who != into:
        before, gone, into = person, 0.0, each.who
      gone += (each.share - gone) * eased(min(1.0, (frame - each.at) / each.over), "steady")
      person = become(before, self.others[into], gone)
    return person

  def bodies(self, frame):
    moments = {name: self.moment(keys, frame) for name, keys in self.keys.items()}
    ground = lambda spot: numpy.array([spot[0], spot[1] if len(spot) == 3 else 0, spot[-1]], float)
    places = {}
    for name, (here, there, share) in moments.items():
      places[name] = ground(here.to) * (1 - (even := share if there.walks else eased(share, there.way))) + ground(there.to) * even
    result = {}
    for name, (here, there, share) in moments.items():
      one, even = self.somebodies[name], eased(share, there.way)
      flat = lambda does: self.facingOf(name, does.faces, places)
      person = self.personAt(name, frame)
      if person is self.people[name]:
        solve = lambda does: solvedAs(self.folder, one.who, self.stamp, does.pose, round(flat(does), 1), bool(does.mirrored))
      else:
        solve = lambda does: solvedFor(person, self.folder, one.who, does.pose, round(flat(does), 1), bool(does.mirrored))
      first = solve(here)
      if share <= 0:
        body = first
      elif there.walks:
        body = self.walking(person, here, there, share)
      else:
        body = between(first, solve(there), even) if (here.pose, here.mirrored, flat(here)) != (there.pose, there.mirrored, flat(there)) else first
      result[name] = [body, places[name], onItsWay(here.face, there.face, share), there.looks if share > 0.5 else here.looks, there.hands if share > 0.5 else here.hands]
    return result

  def walking(self, person, here, there, share):
    """Two steps make a stride; the foot that stands stays where it was set down."""
    start, end = (numpy.array([spot[0], spot[-1]], float) for spot in (here.to, there.to))
    way = end - start
    long = numpy.linalg.norm(way)
    steps = max(1, round(long / 2.1))
    step, gone = long / steps, share * steps
    number, part = int(min(gone, steps - 1e-6)), gone - int(min(gone, steps - 1e-6))
    back = -step * (part - 0.0) * 1.0 + step * 0.5
    ahead = back - step + 2 * step * (part * part * (3 - 2 * part)) - 0.0
    lifted = math.sin(math.pi * part) * 0.45
    stands, swings = ("left", "right") if number % 2 else ("right", "left")
    pose = {"id": "walks", "facing": round(math.degrees(math.atan2(way[0], -way[1])), 1), "lean": [5, 0], "twist": (12 if swings == "left" else -12) * math.cos(math.pi * part),
      "feet": {stands: {"at": [back, 0.22 if stands == "left" else -0.22]}, swings: {"at": [ahead, 0.22 if swings == "left" else -0.22], "up": lifted, "heel": 35 * (1 - part)}},
      "pelvis": {"forward": -(back + ahead) / 2, "sink": 0.12},
      "hands": {stands: {"toward": [0.5 * math.cos(math.pi * (1 - part)), -1, 0.12 if stands == "left" else -0.12], "stretch": 0.96},
        swings: {"toward": [-0.5 * math.cos(math.pi * (1 - part)), -1, 0.12 if swings == "left" else -0.12], "stretch": 0.96}}}
    return Body(person, BodyPose.model_validate(pose))

  def posed(self, frame):
    """Everybody as he stands, breathes, holds and looks in the drawing of a frame, (body, place, face, gaze) by name, and all places."""
    frame = frame - frame % 2
    spots, bodies, result = dict(self.marks), self.bodies(frame), {}
    for name, (body, place, *_) in bodies.items():
      spots |= placesOf(name, body, place)
    for number, (name, (body, place, face, looks, hands)) in enumerate(bodies.items()):
      if not self.somebodies[name].still:
        body = breathing(body, frame + 17 * number)
      if hands:
        body = holding(body, {side: self.spot(at, spots) - place for side, at in hands.items()})
      gaze = None
      if isinstance(looks, (str, Somewhere)):
        gaze = unit(self.spot(looks.place if isinstance(looks, Somewhere) else looks, spots) - (body.joints["head"] * flip + place))
      elif looks is not None:
        gaze = unit(numpy.array(looks, float))
      if gaze is not None:
        body = lookingTo(body, gaze * flip)
      spots |= placesOf(name, body, place)
      result[name] = body, place, face, gaze
    return result, spots

  def scene(self, frame):
    """The solids of the frame, and where hands, heads and shoulders are."""
    frame = frame - frame % 2
    solids, (people, spots) = Solids(), self.posed(frame)
    for number, (name, (body, place, face, gaze)) in enumerate(people.items()):
      one, look = self.somebodies[name], self.personAt(name, frame).look
      Clothed(solids, body, look.model_copy(update={"threads": True}) if one.threads else look, (place[0], place[2], place[1]), number, face, gaze, self.stage.wind, frame, one.still)
    count = len(people) * len(parts)
    for index, thing in enumerate(self.stage.things):
      if thing.since <= frame and (thing.until is None or frame < thing.until):
        self.put(solids, thing, spots, count + index, frame)
    return solids, spots

  def headsRaised(self, frame):
    """By how many degrees everybody's head looks up, or down below 0; of one who lies nothing is said."""
    up = {name: (body.frames["chest"][1] * flip, body.frames["head"][0] * flip) for name, (body, *_) in self.posed(frame)[0].items()}
    return {name: math.degrees(math.asin(numpy.clip(head[1], -1, 1))) for name, (chest, head) in up.items() if chest[1] > 0.5}

  def looksAt(self, name, frame):
    """What the stage says he looks at by then, as it is written there."""
    here, there, share = self.moment(self.keys[name], frame)
    return (there if share > 0.5 else here).looks

  def spotsAt(self, frame):
    """The places of a frame, held for a while: what trails behind a swing asks for those before it again and again."""
    frame = int(frame) - int(frame) % 2
    if frame not in self.spotsHeld:
      if len(self.spotsHeld) > 60:
        self.spotsHeld.clear()
      self.spotsHeld[frame] = self.scene(frame)[1]
    return self.spotsHeld[frame]

  def spot(self, at, spots):
    """A place: three numbers, somebody's rightHand, head, chest, shoulders, feet, with +x,y,z after it, or somebody alone, his chest."""
    if not isinstance(at, str):
      return numpy.array(at, float)
    name, _, offset = at.partition("+")
    name = name if "." in name else f"{name}.chest"
    if name not in spots:
      raise DrawingError(f"there is no place {at!r} on this stage; there are {', '.join(sorted(spots))}")
    return spots[name] + (numpy.array([float(value) for value in offset.split(",")]) if offset else 0)

  def put(self, solids, thing, spots, owner, frame):
    start = self.spot(thing.at, spots)
    colour = coloured(thing.colour)
    if thing.what == "ball":
      solids.add(*tube(start - (0, 0.001, 0), start + (0, 0.001, 0), [(0, thing.thick), (1, thing.thick)], 16), colour, owner, thing.glows)
      return
    if thing.what == "ribbon":
      end = self.spot(thing.to, spots)
      # At somebody's breast or head it ends where it meets him, on its own side.
      start, end = (self.skinOf(at, spot, other) for at, spot, other in ((thing.at, start, end), (thing.to, end, start)))
      shares = numpy.linspace(0, 1, 14)
      line = start + (end - start) * shares[:, None] - numpy.outer(4 * shares * (1 - shares) * thing.slack, (0, 1, 0))
      for first, second in zip(line, line[1:]):
        solids.add(*tube(first, second, [(0, thing.thick), (1, thing.thick)], 8), colour, owner, thing.glows)
      return
    if thing.what == "bow":
      self.putBow(solids, thing, spots, owner, start, colour, frame)
      return
    along = unit(self.alongOf(thing, spots) if thing.along else self.spot(thing.to, spots) - start if thing.to else self.handsWay(thing.at, spots))
    solids.add(*tube(start - along * thing.length * 0.12, start + along * thing.length * 0.88, [(0, thing.thick), (0.9, thing.thick), (1, thing.thick * 0.3)], 8), colour, owner, thing.glows)

  def putBow(self, solids, thing, spots, owner, start, colour, frame):
    isDrawn = thing.to is not None and (thing.loosed is None or frame < thing.loosed)
    drawn = self.spot(thing.to, spots) if isDrawn else None
    away = unit(drawn - start) if isDrawn else self.wayOf(thing.model_copy(update={"along": "back"}), spots)
    # Upright means square to the arrow and as near to up as that goes.
    up = numpy.array([0.0, 1, 0])
    along = unit(self.alongOf(thing, spots) if thing.along else up - away * (up @ away))
    strung = min(1.3, 0.45 + 0.25 * numpy.linalg.norm(drawn - start)) if isDrawn else 0.45
    shares = numpy.linspace(-1, 1, 11)
    line = start + along * (shares * thing.length / 2)[:, None] + away * (shares ** 2 * strung)[:, None]
    for first, second in zip(line, line[1:]):
      solids.add(*tube(first, second, [(0, thing.thick), (1, thing.thick)], 8), colour, owner)
    for tip in (line[0], line[-1]):
      solids.strings.append((tip, drawn if isDrawn else start + away * strung))
    if thing.arrow and isDrawn:
      solids.add(*tube(drawn, start - away * 0.9, arrowShape, 6), coloured(thing.arrow), owner)
    elif thing.arrow and thing.loosed is not None:
      self.putFlying(solids, thing, spots, owner, frame)

  def putFlying(self, solids, thing, spots, owner, frame):
    """A loosed arrow, drawn as long as the way it goes in a drawing, and as itself where it sticks."""
    known = id(thing)
    if known not in self.loosings:
      before = self.scene(max(0, math.ceil(thing.loosed) - 1))[1]
      nock, hand = self.spot(thing.to, before), self.spot(thing.at, before)
      self.loosings[known] = nock, hand + unit(hand - nock) * 0.9
    nock, tip = self.loosings[known]
    goal = None if thing.flies is None else self.spot(thing.flies, spots)
    way = unit(tip - nock if goal is None else goal - tip)
    drawings = (frame - thing.loosed) // 2 + 1
    first, last = (drawings - 1) * arrowGoes, drawings * arrowGoes
    ends = arrowSeen if goal is None else float(numpy.linalg.norm(goal - tip))
    if first >= ends:
      if goal is not None:
        solids.add(*tube(goal - way * numpy.linalg.norm(tip - nock), goal, arrowShape, 6), coloured(thing.arrow), owner)
      return
    # In pieces, so that only what is behind the eye is left out when it flies past; its trail still hangs in the air for a second drawing.
    begin, wide = (nock, 1) if drawings == 1 else (nock, 0.35) if drawings == 2 else (tip + way * first, 1)
    shares = numpy.concatenate([numpy.linspace(0, 0.2, 60)[:-1], numpy.linspace(0.2, 1, 40)])
    line = begin + (tip + way * min(last, ends) - begin) * shares[:, None]
    for index, (one, two) in enumerate(zip(line, line[1:])):
      thick = wide * (0.03 + 0.2 * min(1, index / 60))
      solids.add(*tube(one, two, [(0, thick), (1, thick)], 6), coloured(thing.arrow), owner, 1.0)

  def alongOf(self, thing, spots):
    return self.wayOf(thing, spots) if isinstance(thing.along, str) else numpy.array(thing.along, float)

  def wayOf(self, thing, spots):
    """A way as the one who holds the thing stands: ahead, back, up, down, his left or right."""
    turn = math.radians(spots[f"{thing.at.partition('.')[0]}.facing"][0])
    ahead, left = numpy.array([math.sin(turn), 0, -math.cos(turn)]), numpy.array([math.cos(turn), 0, math.sin(turn)])
    return {"ahead": ahead, "back": -ahead, "up": numpy.array([0.0, 1, 0]), "down": numpy.array([0.0, -1, 0]), "left": left, "right": -left}[thing.along]

  def skinOf(self, at, spot, other):
    place = at.partition("+")[0] if isinstance(at, str) else ""
    room = 0.62 if place in self.somebodies or place.endswith((".chest", ".hips")) else 0.5 if place.endswith((".head", ".eyes", ".mouth")) else 0
    way = (other - spot) * (1, 0.3, 1)
    return spot + way / max(1e-6, numpy.linalg.norm(way)) * room

  def handsWay(self, at, spots):
    name, _, hand = at.partition(".")
    way = spots.get(f"{name}.{hand}Way", numpy.array([0.0, 1.0, 0.0]))
    turn = math.radians(spots[f"{name}.facing"][0]) if f"{name}.facing" in spots else 0
    return way if way @ (math.sin(turn) * 0.6, 1, -math.cos(turn) * 0.6) >= 0 else -way

  # From where it is seen.

  def eyeAt(self, frame, wide=16 / 9, spots=None):
    if spots is None:
      spots = self.scene(frame)[1]
    if not self.freed:
      self.freeFaces(wide)
    here, there, share = self.moment(self.eyes, frame)
    first = self.lookOf(here, spots, wide)
    if share > 0:
      second = self.lookOf(there, spots, wide)
      even = eased(share, there.way)
      first = [a * (1 - even) + b * even for a, b in zip(first, second)]
    position, target, spread, roll, aside = first
    shakes = there.shakes if share > 0 else here.shakes
    if shakes:
      chance = numpy.random.default_rng(int(frame) // 2)
      target = target + chance.uniform(-1, 1, 3) * shakes * 0.1
    position = position.copy()
    position[1] = max(position[1], 0.12)
    return Eye(position, target, float(spread), float(roll), float(aside))

  def freeFaces(self, wide):
    """Where a face is asked for and is turned away, or something stands before it, the eye goes to the nearest side from which it is
    free, by the same way for the whole stretch from one cut to the next, so that it does not wander."""
    self.freed = True
    starts = [index for index, key in enumerate(self.eyes) if index == 0 or key.way == "cut"]
    for start, end in zip(starts, [*starts[1:], len(self.eyes)]):
      asked, stays = [], False
      for index in range(start, end):
        key = self.eyes[index]
        names, near = self.facesOf(key)
        following = self.eyes[index + 1].at - (self.eyes[index + 1].way == "cut") if index + 1 < len(self.eyes) else self.stage.length - 1
        for frame in sorted({int(key.at), int((key.at + following) / 2)}) if names else ():
          solids, spots = self.scene(frame)
          stays = stays or any(self.isDrawn(name, frame) for name in names)
          look = self.lookOf(key, spots, wide)
          if abs(sideOf(key.side)[0]) >= 110 and all(spots[f"{name}.ahead"] @ unit(look[0] - spots[f"{name}.eyes"]) < -0.3 for name in names):
            # Who goes round behind somebody means his back.
            break
          asked.append((index, names, near, numpy.concatenate(solids.places), numpy.concatenate(solids.faces), spots))
      if not asked or stays:
        continue
      best = None
      for aside, lifts in sorted(((aside, lifts) for aside in range(-75, 76, 15) for lifts in ((0, 28, -28, 50) if all(near for _, _, near, *_ in asked) else (0,))),
          key=lambda way: abs(way[0]) + 1.3 * abs(way[1])):
        worth = [sum(self.freeness(places, faces, spots, name, self.lookOf(self.eyes[index], spots, wide, aside, lifts), wide, near) for name in names) / len(names) for
          index, names, near, places, faces, spots in asked]
        if aside and self.crosses(asked, wide, aside, lifts):
          continue
        # A side far from the one asked for has to be so much better.
        worth = 0.5 * min(worth) + 0.5 * sum(worth) / len(worth) - 0.002 * abs(aside)
        if best is None or worth > best[0] + 0.08:
          best = worth, aside, lifts
        if worth > 0.86:
          break
      if best[1] or best[2]:
        moved = sorted({index for index, *_ in asked})
        for index in moved:
          self.eyes[index] = self.eyes[index].model_copy(update={"aside": best[1], "lifts": best[2]})
        self.told.append(f"eye from {self.eyes[moved[0]].at:g} to {self.eyes[moved[-1]].at:g}: {self.eyes[moved[0]].side} would not show the face; it goes " + ", ".join(filter(None, [
          f"{abs(best[1])} degrees further {'right' if best[1] > 0 else 'left'}" if best[1] else "", f"{abs(best[2])} degrees {'higher' if best[2] > 0 else 'lower'}" if best[2] else ""])))

  def isDrawn(self, name, frame):
    """Whether a drawing hangs in place of his head, which is of one side: then the eye stays where it is said to be."""
    return any(key.drawing for key, _ in hungAt(self.drawnHeads.get(name, ()), frame))

  def crosses(self, asked, wide, aside, lifts):
    """Whether somebody who goes to one side of the picture would go to the other from there."""
    for index, names, _, _, _, spots in asked:
      ways = []
      for turn in (0, aside):
        position, target, *_ = self.lookOf(self.eyes[index], spots, wide, turn, lifts)
        away = target - position
        ways.append(unit(numpy.array([away[2], 0, -away[0]])))
      for name in names:
        turn = math.radians(spots[f"{name}.facing"][0])
        before, after = (float(way @ (math.sin(turn), 0, -math.cos(turn))) for way in ways)
        if abs(before) > 0.3 and before * after < 0.12 * abs(before):
          return True
    return False

  def facesOf(self, key):
    """Whose faces a key asks for, and whether from near by."""
    names = [key.on] if isinstance(key.on, str) else [name for name in key.on if isinstance(name, str)]
    near = key.shows in ("bust", "face", "eyes")
    wanted = names and set(names) <= set(self.somebodies) and (near or len(names) == 1 and key.shows in ("waist", "knee", "whole")) and "back" not in key.side and key.side != "behind"
    return (names if wanted else []), near

  def freeness(self, places, faces, spots, name, look, wide, isAsked):
    """How much of the face turned to the eye is to be seen, less what stands large before it; 1 when the back of his head is meant."""
    position, target, spread, roll, aside = look
    eye, height = Eye(position, target, spread, roll, aside), 54
    width = round(height * wide)
    spot, ahead = spots[f"{name}.eyes"], spots[f"{name}.ahead"]
    toEye = unit(position - spot)
    turnedToUs = float(ahead @ toEye)
    if turnedToUs < 0.12 and not isAsked:
      return 1.0
    left = numpy.cross(numpy.array([0.0, 1, 0]), ahead)
    down = numpy.cross(ahead, left)
    points = numpy.array([spot + left * x + down * y + ahead * 0.12 for x, y in ((0, 0.12), (0.14, 0), (-0.14, 0), (0, -0.28), (0.12, -0.12), (-0.12, -0.12), (0, -0.1))])
    side = (points - spot) @ left
    points = points[side * float(left @ toEye) > -0.08] if abs(left @ toEye) > 0.35 else points
    seen = eye.seen(points, width, height)
    depths = awayAt(places, faces, eye, width, height)
    column, row = seen[:, 0].astype(int), seen[:, 1].astype(int)
    inside = (column >= 0) & (column < width) & (row >= 0) & (row < height)
    if not inside.any():
      return 0.0
    free = (depths[row[inside], column[inside]] > seen[inside, 2] - 0.16).mean()
    before = (depths < seen[:, 2].min() - 0.55).mean()
    return float(free) * min(1, max(0, turnedToUs + 0.1) / 0.3) - max(0, before - 0.22) * 1.2

  def lookOf(self, key, spots, wide, aside=0, lifts=0):
    names = [key.on] if isinstance(key.on, str) else list(key.on) if all(isinstance(name, str) for name in key.on) else None
    shows = extents[key.shows] if isinstance(key.shows, str) else key.shows
    single = names is not None and len(names) == 1
    if names is None:
      middle, facing, crown = numpy.array(key.on, float), 0, None
    else:
      heads = [spots[f"{name.partition('.')[0]}.head"] for name in names]
      facing = spots[f"{names[0].partition('.')[0]}.facing"][0]
      if single and "." in names[0]:
        middle, crown = self.spot(names[0], spots), None
      else:
        points = numpy.array([*heads, *(spots[f"{name}.chest"] for name in names)])
        middle = (points.min(0) + points.max(0)) / 2
        crown = max(head[1] for head in heads) + 0.62
        if isinstance(key.shows, str) and key.shows in ("face", "eyes") and single:
          middle = spots[f"{names[0]}.eyes"] - (0, 0.13 if key.shows == "face" else 0, 0)
          crown = None
        elif not single:
          # All of them have to be in it, side by side.
          across = numpy.linalg.norm((points.max(0) - points.min(0))[[0, 2]]) + 2.4
          shows = max(shows, across / wide)
    if crown is not None:
      # The picture hangs from above the head down, or stands on the ground when that is nearer.
      room = 0.07 * shows
      middle = middle.copy()
      middle[1] = max(crown + room - shows / 2, shows / 2 - 0.09 * shows)
    lens = lenses[key.lens] if isinstance(key.lens, str) else key.lens
    distance = shows / 2 / math.tan(math.radians(lens) / 2)
    turn, ofHim = sideOf(key.side)
    turn += key.aside + aside
    if ofHim:
      turn = turn + facing
    height = heights[key.height] if isinstance(key.height, str) else key.height
    if isinstance(key.height, str) and key.height == "eye" and names is not None:
      height = heads[0][1]
    rise = height - middle[1]
    if rise < 0 and names is not None and not isinstance(key.height, (int, float)):
      # A low eye stands so far off that it looks up at him, not under him, and sees with a longer lens.
      steepest = math.radians(24 if shows < 3.5 else 28 if shows < 5 else 34)
      if -rise > distance * math.sin(steepest):
        distance = -rise / math.sin(steepest)
        lens = 2 * math.degrees(math.atan(shows / 2 / distance))
    ahead = numpy.array([-math.sin(math.radians(turn)), 0, math.cos(math.radians(turn))])
    level = math.sqrt(max((0.35 * distance) ** 2, distance ** 2 - rise ** 2))
    lifts += key.lifts
    if lifts:
      high = math.radians(max(-34, min(80, math.degrees(math.atan2(rise, level)) + lifts)))
      level, rise = distance * math.cos(high), distance * math.sin(high)
    position = middle - ahead * level + (0, rise, 0)
    if crown is not None and single:
      # One who leans towards a low eye would lose the top of his head.
      eye = Eye(position, middle, lens)
      top = min(eye.seen(heads[0] + eye.matrix[1] * 0.62, 1, 1)[0][1], eye.seen(heads[0], 1, 1)[0][1])
      middle = middle + eye.matrix[1] * shows * max(0, 0.05 - top)
    return [position, middle, lens, key.roll, held[key.holds] if isinstance(key.holds, str) else key.holds]

  def picture(self, frame, width, height, solids=None):
    solids, spots = self.scene(frame)
    eye = self.eyeAt(frame, width / height, spots)
    light = self.stage.light
    picture, depths = solids.picture(eye, width, height, light.from_, coloured(light.colour), light.dark)
    return picture, depths, eye, spots


def sideOf(side):
  words = side.split()
  ofHim = words[0] == "his"
  words = words[1:] if ofHim else words
  number = float(words[1]) if len(words) > 1 else 90 if words[0] in ("left", "right") else 0
  known = {"front": 0, "behind": 180, "back": 180, "left": -number, "right": number}
  if words[0] not in known:
    raise DrawingError(f"a side is front, behind, left or right with degrees, or his front, his back, his left 30, not {side!r}")
  # His own left lies to the viewer's right when he faces us.
  return (known[words[0]] * (-1 if ofHim else 1)), ofHim


def placesOf(name, body, place):
  at = lambda joint: body.joints[joint] * flip + place
  head = body.frames["head"] * flip
  result = {f"{name}.head": at("head"), f"{name}.eyes": at("skull") + head[1] * 0.4 + head[0] * 0.4, f"{name}.chest": at("neck") - body.frames["chest"][1] * flip * 0.8,
    f"{name}.hips": at("pelvis"), f"{name}.feet": place + (0, 0, 0), f"{name}.ahead": head[0], f"{name}.headUp": head[1], f"{name}.neck": at("skull"), f"{name}.facing": numpy.array([body.facing, 0, 0], float), f"{name}.mouth": at("skull") + head[1] * 0.1 + head[0] * 0.45}
  for side in ("left", "right"):
    hand = body.frames[f"{side}Hand"] * flip
    result |= {f"{name}.{side}Hand": at(f"{side}Wrist") + hand[0] * body.person.bones.hand * 0.55, f"{name}.{side}Shoulder": at(f"{side}Shoulder"),
      f"{name}.{side}HandWay": hand[1], f"{name}.{side}Foot": at(f"{side}Ball")}
  return result


def copied(body):
  other = Body.__new__(Body)
  other.person, other.pose, other.facing = body.person, body.pose, body.facing
  other.joints, other.frames = dict(body.joints), dict(body.frames)
  return other


def breathing(body, frame):
  """A hold lives: chest, shoulders and head rise and sink a little, hands follow late."""
  other = copied(body)
  up = other.frames["chest"][1]
  for joint, much, late in (("neck", 0.035, 0), ("leftShoulder", 0.045, 0.2), ("rightShoulder", 0.045, 0.2), ("skull", 0.03, 0.3), ("head", 0.03, 0.3), ("face", 0.03, 0.3),
      ("leftElbow", 0.03, 0.6), ("rightElbow", 0.03, 0.6), ("leftWrist", 0.022, 0.9), ("rightWrist", 0.022, 0.9)):
    other.joints[joint] = other.joints[joint] + up * much * math.sin(frame / 48 * 2 * math.pi - late)
  return other


def lookingTo(body, way):
  """Turns the head towards something, as far as the neck lets it."""
  other, limits, chest = copied(body), body.person.limits, body.frames["chest"]
  local = chest @ way
  turn = numpy.clip(math.degrees(math.atan2(local[2], local[0])), -limits.headTurn, limits.headTurn)
  rise = numpy.clip(math.degrees(math.asin(numpy.clip(local[1], -1, 1))), -limits.headDown, limits.headUp)
  level = turned(chest[1], turn) @ chest[0]
  aim = turned(numpy.cross(level, chest[1]), rise)
  old = body.frames["head"]
  other.frames["head"] = numpy.array([aim @ level, aim @ chest[1], numpy.cross(aim @ chest[1], aim @ level)])
  for name in ("head", "face"):
    other.joints[name] = other.joints["skull"] + old @ (body.joints[name] - body.joints["skull"]) @ other.frames["head"]
  return other


def holding(body, goals):
  """Hands reach for places of the stage, as near as the arm comes."""
  other, bones = copied(body), body.person.bones
  for side, goal in goals.items():
    shoulder = other.joints[f"{side}Shoulder"]
    gap = goal * flip - shoulder
    distance = numpy.linalg.norm(gap)
    reach = numpy.clip(distance - bones.hand * 0.5, 0.75, (bones.upperArm + bones.forearm) * 0.995)
    wrist = shoulder + gap / distance * reach
    try:
      elbow = other.elbowOf(side, shoulder, wrist, "down")
    except DrawingError:
      continue
    along = unit(wrist - elbow)
    across = other.frames[f"{side}Hand"][1]
    across = unit(across - along * (across @ along) + 1e-4)
    other.joints |= {f"{side}Elbow": elbow, f"{side}Wrist": wrist}
    other.frames[f"{side}Hand"] = numpy.array([along, across, numpy.cross(along, across)])
  return other
