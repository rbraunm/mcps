"""Painted backgrounds for close shots: a wall of stone with a window, made for one camera, standing behind the people and hiding the room."""
import bpy
from mathutils import Matrix, Quaternion, Vector
from . import roomPaints, rooms, stoneworks
from .nodeGraphs import requiredCollection
from .shapes import Pieces


def backdrop(placeData, ones, paints, camera, data):
  """Everything on the wall is told in its own drawn metres, from its lower left corner; scale says how large one of them stands in the room."""
  name = f"room.backdrop.{camera}"
  receivers = requiredCollection(f"{name}.lit")
  holder = bpy.data.objects.new(name, None)
  ones.objects.link(holder)
  holder.matrix_world = Matrix.LocRotScale(Vector(data["at"]), Quaternion(data["turned"]), Vector((data["scale"],) * 3))
  (width, height), opening = data["size"], data["opening"]
  image = stoneworks.picture(name, width=width, height=height, opening=opening, **data["stones"])
  wall = Pieces()
  corners = [(0.0, 0.0), (width, 0.0), (width, height), (0.0, height)]
  wall.face([(x, y, 0.0) for x, y in corners], corners)
  made = [wall.build(f"{name}.wall", ones, roomPaints.stone(f"{name}.stone", paints["backdrop"], image, (0.0, 0.0), (width, height)))]
  (left, low), (right, high) = opening["low"], opening["high"]
  corners = [(left, low), (right, low), (right, high), (left, high)]
  sky = Pieces()
  sky.face([(x, y, 0.004) for x, y in corners], [(x + data["slant"] * (y - low), y - low) for x, y in corners])
  made.append(sky.build(f"{name}.sky", ones, roomPaints.nightSky(f"{name}.nightSky", paints["smallSky"], data["rainFall"])))
  if "bars" in data:
    made.append(barred(name, ones, paints, opening, data["bars"]))
  for item in made:
    receivers.objects.link(item)
  glow = rooms.lightObject(f"{name}.glow", "POINT", ones, receivers, data["glow"]["colour"])
  glow.location = ((left + right) / 2.0 + data["glow"]["aside"], (low + high) / 2.0, data["glow"]["before"])
  glow.data.energy = rooms.reachPower(data["glow"]["reach"] * data["scale"])
  glow.data.use_shadow = False
  for item in (*made, glow):
    item.parent = holder
    item[rooms.onlyCameraProperty] = camera
    if item.type == "MESH":
      item.visible_shadow = False


def barred(name, ones, paints, opening, barData):
  (left, low), (right, high), thick = opening["low"], opening["high"], barData["thick"]
  bars = Pieces()
  for share in barData["upright"]:
    x = left + (right - left) * share
    bars.box((x - thick / 2.0, low, 0.012), (x + thick / 2.0, high, 0.02), 1)
  for share in barData["level"]:
    y = low + (high - low) * share
    bars.box((left, y - thick / 2.0, 0.014), (right, y + thick / 2.0, 0.022), 0)
  return bars.build(f"{name}.bars", ones, roomPaints.flat(f"{name}.iron", paints["stone"]["line"]))
