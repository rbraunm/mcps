"""A body seen from a direction: the volumes on its bones, which of them stands before which at every pixel, and how the light
falls on them. Things grow a little towards the viewer, who stands so many heads away."""
import math

import cv2
import numba
import numpy
from scipy.spatial.transform import Rotation, Slerp

from artwork.curves import DrawingError

slices = 44
light = numpy.array([-0.55, -0.7, -0.46])


class Seen:
  """Each volume as balls (x, y, depth, radius) or as an ellipsoid (middle, three half axes), named by what it is of."""

  def __init__(self, body, eye):
    self.body = body
    volumes, joints, frames = body.person.volumes, body.joints, body.frames
    # The eye stands before the ground under him and looks at the middle of his body.
    self.centre = joints["pelvis"] * (1, 0, 1) + joints["loin"] * (0, 1, 0)
    above = eye.height + float(self.centre[1])
    self.distance = math.hypot(eye.distance, above)
    self.matrix = lookingFrom(eye.turn, math.degrees(math.atan2(above, eye.distance)))
    self.ground = 0
    self.ground = self.seen(joints["pelvis"] * (1, 0, 1))[1]
    self.names, self.balls, self.eggs = [], [], []
    chest, head = frames["chest"], frames["head"]
    self.trunk()
    self.egg("head", joints["skull"] + head[1] * 0.54 + head[0] * 0.08, head, volumes.skull)
    self.egg("head", joints["skull"] + head[1] * 0.26 + head[0] * 0.2, head, volumes.face)
    self.limb("head", joints["skull"] + head[1] * 0.4 + head[0] * 0.44, joints["skull"] + head[1] * 0.26 + head[0] * 0.54, [(0, 0.04), (1, 0.065)])
    self.limb("neck", joints["neck"], joints["skull"] + head[1] * 0.1, volumes.neck)
    for side, outward in (("left", 1), ("right", -1)):
      at = lambda name: joints[side + name]
      hinge = joints["skull"] + head[1] * 0.17 + head[0] * 0.05 + head[2] * outward * 0.2
      self.limb("head", hinge, joints["skull"] - head[1] * 0.02 + head[0] * 0.34 + head[2] * outward * 0.05, volumes.jaw)
      # The muscle that slopes from the neck to the shoulder, and the blade that carries the shoulder on the back.
      self.limb("trunk", joints["neck"] + (joints["skull"] - joints["neck"]) * 0.45 - chest[0] * 0.06, at("Shoulder"), volumes.girdle)
      self.limb("trunk", joints["neck"] - chest[1] * 0.62 - chest[0] * 0.12 + chest[2] * outward * 0.42, at("Shoulder") - chest[1] * 0.06, volumes.blade)
      self.limb(f"{side}Arm", at("Shoulder"), at("Elbow"), volumes.upperArm)
      self.limb(f"{side}Arm", at("Elbow"), at("Wrist"), volumes.forearm)
      self.hand(side)
      self.limb(f"{side}Leg", at("Hip"), at("Knee"), volumes.thigh)
      self.limb(f"{side}Leg", at("Knee"), at("Ankle"), volumes.shin)
      self.limb(f"{side}Leg", at("Heel") + (0, -0.1, 0), at("Ball") + (0, -0.03, 0), volumes.foot[:2])
      self.limb(f"{side}Leg", at("Ball") + (0, -0.03, 0), at("Toe"), [(0, volumes.foot[1][1]), (1, volumes.foot[2][1])])
    self.balls, self.eggs = numpy.concatenate(self.balls), numpy.array(self.eggs)

  def trunk(self):
    """Flat slices along the spine, which bends in a curve and turns from the hips to the chest."""
    joints, frames, volumes = self.body.joints, self.body.frames, self.body.person.volumes
    shares, wide, deep = zip(*volumes.trunk)
    start, middle, end = joints["pelvis"], joints["loin"], joints["neck"]
    # The curve through the loin that starts and ends where the spine does.
    bend = 2 * middle - (start + end) / 2
    middle = middle + (bend - middle) * 0.5
    along = numpy.linspace(shares[0], shares[-1], slices)
    turned = turnedToward(frames["pelvis"], frames["chest"], (along / 0.75).clip(0, 1))
    for share, frame in zip(along, turned):
      spot = start * (1 - share) ** 2 + middle * 2 * share * (1 - share) + end * share ** 2
      self.egg("trunk", spot, frame, (float(numpy.interp(share, shares, wide)), 0.2, float(numpy.interp(share, shares, deep))))

  def hand(self, side):
    along, across, flat = self.body.frames[f"{side}Hand"]
    wrist, length = self.body.joints[f"{side}Wrist"], self.body.person.bones.hand
    hand = self.body.pose.hands.get(side)
    name = f"{side}Hand"
    if hand is None or hand.shape in ("fist", "holds"):
      self.egg(name, wrist + along * length * 0.55, (along, across, flat), (length * 0.48, length * 0.6, length * 0.55))
      return
    self.egg(name, wrist + along * length * 0.45, (along, across, flat), (length * 0.24, length * 0.42, length * 0.55))
    for finger, spread in enumerate((-0.5, -0.16, 0.16, 0.5)):
      root = wrist + along * length * 0.8 + across * spread * length * 0.6
      self.limb(name, root, root + (along + across * spread * 0.5) * length * (0.9 - 0.12 * (finger % 3)), [(0, 0.055), (1, 0.035)])
    self.limb(name, wrist + along * length * 0.3 + across * length * 0.3, wrist + along * length * 0.8 + across * length * 0.95, [(0, 0.07), (1, 0.045)])

  def seen(self, point):
    """x, y from the ground under him, depth and how large things are there."""
    x, y, z = self.matrix @ (point - self.centre)
    near = self.nearness(z)
    return x * near, y * near - self.ground, z, near

  def nearness(self, depth):
    if numpy.min(depth) < 0.8 - self.distance:
      raise DrawingError(f"a part of him is nearer than the eye, which is {self.distance:.1f} heads off")
    return self.distance / (self.distance + depth)

  def limb(self, name, start, end, profile):
    shares, widths = zip(*profile)
    count = max(6, int(numpy.linalg.norm(end - start) / (min(widths) * 0.16)))
    along = numpy.linspace(0, 1, count)
    places = (start + (end - start) * along[:, None] - self.centre) @ self.matrix.T
    near = self.nearness(places[:, 2])
    self.balls.append(numpy.column_stack([places[:, 0] * near, places[:, 1] * near - self.ground, places[:, 2], near * numpy.interp(along, shares, widths),
      numpy.full(count, self.number(name))]))

  def egg(self, name, middle, frame, half):
    """half axes aside, up and forward; the frame's rows are forward, up and left."""
    x, y, z, near = self.seen(middle)
    axes = numpy.array([frame[2], frame[1], frame[0]]) @ self.matrix.T * near * numpy.array(half)[:, None]
    self.eggs.append((x, y, z, *numpy.linalg.inv(axes).ravel(), *numpy.abs(axes).sum(0)[:2], self.number(name)))

  def number(self, name):
    if name not in self.names:
      self.names.append(name)
    return self.names.index(name) + 1

  def look(self, window, scale):
    """What stands foremost at every pixel of a window (left, top, width, height in heads): its number, how deep, how lit."""
    width, height = round(window[2] * scale), round(window[3] * scale)
    owners, depths = numpy.zeros((height, width), numpy.int32), numpy.full((height, width), 1e9, numpy.float32)
    lit = numpy.zeros((height, width), numpy.float32)
    direction = light / numpy.linalg.norm(light)
    fillBalls(self.balls, window[0], window[1], scale, owners, depths, lit, direction)
    fillEggs(self.eggs, window[0], window[1], scale, owners, depths, lit, direction)
    # The trunk is slices laid close; the light goes over their edges.
    trunk = (owners == self.number("trunk")).astype(numpy.float32)
    room = (max(3, round(scale * 0.12) | 1),) * 2
    spread, share = cv2.blur(lit * trunk, room), cv2.blur(trunk, room)
    return owners, depths, numpy.where(trunk > 0, spread / numpy.maximum(share, 1e-6), lit)

  def outline(self, window, scale, names):
    """Where the named volumes lie, whatever stands before them."""
    alone = [self.names.index(name) + 1 for name in names if name in self.names]
    owners = numpy.zeros((round(window[3] * scale), round(window[2] * scale)), numpy.int32)
    depths, lit = numpy.full(owners.shape, 1e9, numpy.float32), numpy.zeros(owners.shape, numpy.float32)
    balls, eggs = (rows[numpy.isin(rows[:, -1], alone)] for rows in (self.balls, self.eggs))
    if len(balls):
      fillBalls(balls, window[0], window[1], scale, owners, depths, lit, light)
    if len(eggs):
      fillEggs(eggs, window[0], window[1], scale, owners, depths, lit, light)
    return owners > 0, depths


def seenFrom(body, eye):
  views = body.__dict__.setdefault("views", {})
  if eye not in views:
    views[eye] = Seen(body, eye)
  return views[eye]


def turnedToward(first, second, share):
  # Forward, up and left make a left-handed frame, which is no turn until one of them is turned round.
  way = numpy.sign(numpy.linalg.det(first))
  return Slerp([0, 1], Rotation.from_matrix([(first * way).T, (second * way).T]))(share).as_matrix().swapaxes(-1, -2) * way


def lookingFrom(turn, rise):
  """The matrix from the stage to the view of one who has gone round it by an angle, to the right, and stands higher by another."""
  a, b = math.radians(turn), math.radians(rise)
  aside = numpy.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
  return numpy.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]]) @ aside


@numba.njit(cache=True, nogil=True)
def fillBalls(balls, left, top, scale, owners, depths, lit, direction):
  rows, columns = owners.shape
  for index in range(len(balls)):
    x, y, z, radius, owner = balls[index]
    for row in range(max(0, int((y - radius - top) * scale)), min(rows, int((y + radius - top) * scale) + 2)):
      down = (row + 0.5) / scale + top - y
      for column in range(max(0, int((x - radius - left) * scale)), min(columns, int((x + radius - left) * scale) + 2)):
        aside = (column + 0.5) / scale + left - x
        rest = radius * radius - aside * aside - down * down
        if rest > 0:
          near = math.sqrt(rest)
          if z - near < depths[row, column]:
            depths[row, column] = z - near
            owners[row, column] = int(owner)
            lit[row, column] = (aside * direction[0] + down * direction[1] - near * direction[2]) / radius


@numba.njit(cache=True, nogil=True)
def fillEggs(eggs, left, top, scale, owners, depths, lit, direction):
  rows, columns = owners.shape
  for index in range(len(eggs)):
    x, y, z = eggs[index, 0], eggs[index, 1], eggs[index, 2]
    inverse = eggs[index, 3:12].copy().reshape(3, 3)
    wide, high, owner = eggs[index, 12], eggs[index, 13], eggs[index, 14]
    form = inverse @ inverse.T
    for row in range(max(0, int((y - high - top) * scale)), min(rows, int((y + high - top) * scale) + 2)):
      down = (row + 0.5) / scale + top - y
      for column in range(max(0, int((x - wide - left) * scale)), min(columns, int((x + wide - left) * scale) + 2)):
        aside = (column + 0.5) / scale + left - x
        a = form[2, 2]
        b = 2 * (form[0, 2] * aside + form[1, 2] * down)
        c = form[0, 0] * aside * aside + 2 * form[0, 1] * aside * down + form[1, 1] * down * down - 1
        inner = b * b - 4 * a * c
        if inner > 0:
          depth = (-b - math.sqrt(inner)) / (2 * a)
          if z + depth < depths[row, column]:
            depths[row, column] = z + depth
            owners[row, column] = int(owner)
            u = form[0, 0] * aside + form[0, 1] * down + form[0, 2] * depth
            v = form[0, 1] * aside + form[1, 1] * down + form[1, 2] * depth
            w = form[0, 2] * aside + form[1, 2] * down + form[2, 2] * depth
            lit[row, column] = (u * direction[0] + v * direction[1] + w * direction[2]) / math.sqrt(u * u + v * v + w * w)
