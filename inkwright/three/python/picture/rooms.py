import json
import math
import bpy
from mathutils import Matrix, Vector
from common.paints import linearFromHex
from . import lightStates, roomPaints, stoneworks
from .nodeGraphs import drive, requiredCollection
from .shapes import Pieces, archHalfWidth, meshObject, pierced, pointedArch

whiteLightName = "picture.whiteLight"
paintedName = "picture.painted"
onlyCameraProperty = "onlyCamera"
groundLightName = "room.groundLight"
candleStandName = "room.candleStand"


def room(placeData):
  """Builds and lights the room in the open scene: collection room with objects room.*, its moving parts and lights in the collection ones."""
  scene = bpy.context.scene
  name = "room"
  cleared(name)
  collection = bpy.data.collections.new(name)
  scene.collection.children.link(collection)
  ones = lightStates.ones(scene)
  control = lightStates.control(scene)
  paints = placeData["paints"]
  roomPaints.gouacheGroup()
  shell(placeData, collection, paints)
  window(placeData, collection, ones, paints)
  woodPaint = roomPaints.wood(f"{name}.wood", paints["wood"], 0.16)
  table(placeData["table"], collection, woodPaint)
  chair(placeData["chair"], collection, woodPaint)
  candle(placeData, collection, ones, control, paints)
  lights(placeData, collection, ones, control)
  for camera, smallData in placeData["smallWindows"].items():
    smallWindow(placeData, collection, ones, paints, camera, smallData)
  return collection


def smallWindow(placeData, collection, ones, paints, camera, smallData):
  """A small barred window on the wall beside the niche that only one camera sees: a drawn background may hold what the room does not."""
  name = f"{collection.name}.smallWindow.{camera}"
  wall = placeData["depth"] / 2.0 - placeData["niche"]["depth"]
  (left, low), (right, high) = smallData["low"], smallData["high"]
  corners = [(left, low), (right, low), (right, high), (left, high)]
  made = [meshObject(f"{name}.sky", [(x, wall - 0.006, z) for x, z in corners], [(0, 1, 2, 3)], corners, ones,
    roomPaints.nightSky(f"{name}.nightSky", paints["smallSky"], placeData["window"]["rainFall"]))]
  bars, bar = Pieces(), smallData["bar"]
  columns, rows = smallData["panes"]
  for column in range(1, columns):
    x = left + (right - left) * column / columns
    bars.box((x - bar / 2.0, wall - 0.03, low), (x + bar / 2.0, wall - 0.01, high), 2)
  for row in range(1, rows):
    z = low + (high - low) * row / rows
    bars.box((left, wall - 0.032, z - bar / 2.0), (right, wall - 0.01, z + bar / 2.0), 0)
  made.append(bars.build(f"{name}.bars", ones, roomPaints.flat(f"{name}.iron", paints["stone"]["line"])))
  rim, wide = Pieces(), smallData["rim"]
  for lowX, highX, lowZ, highZ in ((left - wide, left, low - wide, high + wide), (right, right + wide, low - wide, high + wide), (left, right, high, high + wide), (left - 0.03, right + 0.03, low - wide, low)):
    rim.box((lowX, wall - 0.05, lowZ), (highX, wall, highZ), 0)
  shoulders = bpy.data.images[f"{collection.name}.shoulders"]
  halfWidth = placeData["width"] / 2.0
  made.append(rim.build(f"{name}.rim", collection, roomPaints.stone(f"{name}.stone", paints["smallRim"], shoulders, (-halfWidth, low - 0.6), (2.0 * halfWidth, placeData["height"]))))
  glow = lightObject(f"{name}.glow", "POINT", ones, collection, placeData["lights"]["window"]["colour"])
  glow.location = ((left + right) / 2.0, wall - 0.3, (low + high) / 2.0)
  glow.data.energy = reachPower(smallData["reach"])
  glow.data.use_shadow = False
  made.append(glow)
  for item in made:
    item[onlyCameraProperty] = camera


def cleared(name):
  for prefix in (f"{name}.", whiteLightName):
    for item in [item for item in bpy.data.objects if item.name.startswith(prefix)]:
      bpy.data.objects.remove(item)
  for collectionName in (name, f"{name}.windowBlockers", f"{name}.grounds", f"{name}.groundBlockers"):
    existing = bpy.data.collections.get(collectionName)
    if existing is not None:
      bpy.data.collections.remove(existing)


def shell(placeData, collection, paints):
  """Floor, side walls, ceiling, and the window's wall: set back as a niche between two shoulders of thicker wall."""
  name = collection.name
  halfWidth, halfDepth, height = placeData["width"] / 2.0, placeData["depth"] / 2.0, placeData["height"]
  front = -halfDepth - placeData["stage"]
  opening, niche, stones = placeData["window"], placeData["niche"], placeData["stones"]
  shoulder = halfDepth - niche["depth"]
  density = stones["density"]

  images = {}

  def face(part, paint, corner, size, **extra):
    if part not in images:
      images[part] = stoneworks.picture(f"{name}.{part}", width=size[0], height=size[1], density=density, **stones[part])
    image = images[part]
    return roomPaints.stone(f"{name}.{paint}Of.{part}", paints[paint], image, corner, size, **extra)

  reflection = {"plane": halfDepth, "center": opening["centerX"], "width": opening["width"], "bar": opening["bar"], **opening["mirrored"]}
  shown = halfDepth + placeData["shown"]
  floor = Pieces()
  floor.face([(-halfWidth, front, 0.0), (halfWidth, front, 0.0), (halfWidth, halfDepth, 0.0), (-halfWidth, halfDepth, 0.0)],
    [(-halfWidth, front), (halfWidth, front), (halfWidth, halfDepth), (-halfWidth, halfDepth)])
  floor.build(f"{name}.floor", collection, face("floor", "flagstone", (-halfWidth, -placeData["shown"]), (2.0 * halfWidth, shown), reflection=reflection, cracking=True, shadowed=True))
  for part, side in (("leftWall", -halfWidth), ("rightWall", halfWidth)):
    wall = Pieces()
    wall.face([(side, front, 0.0), (side, halfDepth, 0.0), (side, halfDepth, height), (side, front, height)],
      [(front, 0.0), (halfDepth, 0.0), (halfDepth, height), (front, height)])
    wall.build(f"{name}.{part}", collection, face(part, "stone", (-placeData["shown"], 0.0), (shown, height)))
  ceiling = Pieces()
  ceiling.face([(-halfWidth, front, height), (halfWidth, front, height), (halfWidth, halfDepth, height), (-halfWidth, halfDepth, height)], [(0.0, 0.0)] * 4)
  ceiling.build(f"{name}.ceiling", collection, roomPaints.flat(f"{name}.dark", paints["stone"]["line"]))
  shoulders = Pieces()
  low, high = opening["centerX"] - niche["halfWidth"], opening["centerX"] + niche["halfWidth"]
  for left, right in ((-halfWidth, low), (high, halfWidth)):
    shoulders.face([(left, shoulder, 0.0), (right, shoulder, 0.0), (right, shoulder, height), (left, shoulder, height)],
      [(left, 0.0), (right, 0.0), (right, height), (left, height)])
  for x, inward in ((low, 1.0), (high, -1.0)):
    shoulders.face([(x, shoulder, 0.0), (x, halfDepth, 0.0), (x, halfDepth, height), (x, shoulder, height)],
      [(x, 0.0), (x + inward * niche["depth"], 0.0), (x + inward * niche["depth"], height), (x, height)])
  shoulders.build(f"{name}.shoulders", collection, face("shoulders", "shoulders", (-halfWidth, 0.0), (2.0 * halfWidth, height)))
  nicheStone = face("niche", "niche", (low, 0.0), (high - low, height))
  outline = pointedArch(opening["centerX"], opening["sill"], opening["width"], opening["height"])
  points, faces = pierced([(low, 0.0), (high, 0.0), (high, height), (low, height)], outline)
  meshObject(f"{name}.windowWall", [(x, halfDepth, z) for x, z in points], faces, points, collection, nicheStone)
  reveal = Pieces()
  for index, (x1, z1) in enumerate(outline):
    x2, z2 = outline[(index + 1) % len(outline)]
    reveal.face([(x1, halfDepth, z1), (x2, halfDepth, z2), (x2, halfDepth + opening["reveal"], z2), (x1, halfDepth + opening["reveal"], z1)],
      [(x1, z1), (x2, z2), (x2 + opening["reveal"], z2), (x1 + opening["reveal"], z1)])
  reveal.build(f"{name}.windowReveal", collection, nicheStone)
  frame = Pieces()
  outer = pointedArch(opening["centerX"], opening["sill"] - niche["band"], opening["width"] + 2.0 * niche["band"], opening["height"] + 2.2 * niche["band"])
  before = halfDepth - niche["bandOut"]
  for index, ((x1, z1), (x2, z2)) in enumerate(zip(outline, outer)):
    (x3, z3), (x4, z4) = outer[(index + 1) % len(outer)], outline[(index + 1) % len(outline)]
    frame.face([(x1, before, z1), (x4, before, z4), (x3, before, z3), (x2, before, z2)], [(x1, z1), (x4, z4), (x3, z3), (x2, z2)])
    frame.face([(x2, before, z2), (x3, before, z3), (x3, halfDepth, z3), (x2, halfDepth, z2)], [(x2, z2), (x3, z3), (x3 + 0.05, z3), (x2 + 0.05, z2)])
  frame.build(f"{name}.windowBand", collection, face("shoulders", "band", (-halfWidth, 0.0), (2.0 * halfWidth, height)))


def window(placeData, collection, ones, paints):
  name = collection.name
  opening = placeData["window"]
  centerX, width = opening["centerX"], opening["width"]
  bars = Pieces()
  for low, high, grain in windowBars(opening, placeData["depth"] / 2.0 + opening["reveal"] - 2.0 * opening["bar"]):
    bars.box(low, high, grain)
  bars.build(f"{name}.windowBars", collection, roomPaints.plain(f"{name}.windowFrame", paints["frame"]))
  behind = placeData["depth"] / 2.0 + opening["reveal"] + opening["skyBehind"]
  low, high, half = -2.0, placeData["height"] + 4.0, width / 2.0 + 4.0
  corners = [(centerX - half, low), (centerX + half, low), (centerX + half, high), (centerX - half, high)]
  sky = meshObject(f"{name}.sky", [(x, behind, z) for x, z in corners], [(0, 1, 2, 3)], corners, ones,
    roomPaints.nightSky(f"{name}.nightSky", paints["sky"], opening["rainFall"]))
  sky.visible_shadow = False


def table(tableData, collection, material):
  centerX, centerY = tableData["center"]
  halfX, halfY = tableData["top"][0] / 2.0, tableData["top"][1] / 2.0
  height, thick, leg, inset = tableData["height"], 0.05, 0.085, 0.07
  pieces = Pieces()
  pieces.box((centerX - halfX, centerY - halfY, height - thick), (centerX + halfX, centerY + halfY, height), 0)
  for index, (signX, signY) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
    x = centerX + signX * (halfX - inset) - leg / 2.0
    y = centerY + signY * (halfY - inset) - leg / 2.0
    pieces.box((x, y, 0.0), (x + leg, y + leg, height - thick), 2, shift=(0.37 * index, 0.11 * index))
  for signY in (-1, 1):
    y = centerY + signY * (halfY - inset) - 0.015
    pieces.box((centerX - halfX + inset, y, height - thick - 0.11), (centerX + halfX - inset, y + 0.03, height - thick), 0, shift=(0.5, 0.3))
  for signX in (-1, 1):
    x = centerX + signX * (halfX - inset) - 0.015
    pieces.box((x, centerY - halfY + inset, height - thick - 0.11), (x + 0.03, centerY + halfY - inset, height - thick), 1, shift=(0.2, 0.7))
  pieces.build(f"{collection.name}.table", collection, material)


def chair(chairData, collection, material):
  """A plain wooden chair as its own object at the world origin: origin on the floor under the seat, front along -Y, to be placed and keyed by its parent."""
  seat, back = chairData["seat"], chairData["back"]
  half, leg, thick = 0.21, 0.045, 0.035
  pieces = Pieces()
  pieces.box((-half, -half, seat - thick), (half, half, seat), 1)
  for index, (signX, signY) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
    x = signX * (half - leg / 2.0) - leg / 2.0
    y = signY * (half - leg / 2.0) - leg / 2.0
    top = back if signY > 0 else seat - thick
    pieces.box((x, y, 0.0), (x + leg, y + leg, top), 2, shift=(0.23 * index, 0.31 * index))
  pieces.box((-half + leg, half - 0.033, back - 0.16), (half - leg, half - 0.008, back - 0.01), 0, shift=(0.4, 0.1))
  pieces.box((-half + leg, half - 0.033, seat + 0.14), (half - leg, half - 0.008, seat + 0.2), 0, shift=(0.1, 0.6))
  for signX in (-1, 1):
    x = signX * (half - leg / 2.0) - 0.012
    pieces.box((x, -half + leg, 0.16), (x + 0.024, half - leg, 0.2), 1, shift=(0.7, 0.2))
  return pieces.build(f"{collection.name}.chair", collection, material)


def candle(placeData, collection, ones, control, paints):
  name = collection.name
  candleData = placeData["candle"]
  if candleData["on"] != "table":
    raise ValueError(f"the candle stands on {candleData['on']!r}; only the table is built so far")
  x, y = candleData["at"]
  base = placeData["table"]["height"]
  top = base + 0.012 + candleData["height"]
  dish = Pieces()
  dish.cylinder((x, y), 0.085, base, base + 0.014)
  dishes = dish.build(f"{name}.candleDish", collection, roomPaints.plain(f"{name}.dish", paints["dish"]))
  wax = Pieces()
  thick = candleData["thick"]
  wax.cylinder((x, y), thick, base + 0.012, top, segments=12)
  for angle, long, wide in ((0.4, 0.55, 0.28), (1.9, 0.8, 0.22), (3.3, 0.4, 0.3), (4.3, 0.95, 0.25), (5.4, 0.6, 0.2)):
    wax.cylinder((x + thick * math.cos(angle), y + thick * math.sin(angle)), thick * wide, max(base + 0.012, top - long * candleData["height"]), top - 0.004, segments=6)
  waxes = wax.build(f"{name}.candleWax", collection, roomPaints.wax(f"{name}.wax", paints["wax"]))
  wick = Pieces()
  wick.cylinder((x, y), 0.0025, top, top + 0.014, segments=5)
  wicks = wick.build(f"{name}.candleWick", collection, roomPaints.flat(f"{name}.wick", paints["wood"]["line"]))
  flame = flameObject(f"{name}.flame", candleData["flame"], ones, roomPaints.flame(f"{name}.flamePaint", paints["flame"]))
  flame.location = (x, y, top + 0.006)
  flame.visible_shadow = False
  variables = {"candle": (control, '["candle"]'), "gust": (control, '["gust"]')}
  towardX, towardY = candleData["gustToward"]
  drive(flame, "scale", "candle * (1 - 0.45 * gust) * (1 + 0.12 * sin(frame * 2.3) * sin(frame * 0.71) + 0.9 * gust)", variables, index=2)
  drive(flame, "scale", "candle * (1 - 0.45 * gust) * (1 + 0.08 * sin(frame * 1.7 + 1.0))", variables, index=0)
  drive(flame, "scale", "candle * (1 - 0.45 * gust)", variables, index=1)
  drive(flame, "rotation_euler", f"0.12 * sin(frame * 1.9) * sin(frame * 0.53 + 2.0) + {1.25 * towardX} * gust", variables, index=1)
  drive(flame, "rotation_euler", f"{-1.25 * towardY} * gust", variables, index=0)
  smoke = smokeObject(f"{name}.smoke", candleData["smokeHeight"], ones, roomPaints.smoke(f"{name}.smokePaint", paints["smoke"]))
  smoke.location = (x, y, top + 0.006 + candleData["flame"])
  smoke.rotation_mode = "ZXY"
  drive(smoke, "rotation_euler", f"{1.2 * towardX} * gust", variables, index=1)
  drive(smoke, "rotation_euler", f"{-1.2 * towardY} * gust", variables, index=0)
  drive(smoke, "location", f"{top + 0.006} + {candleData['flame']} * candle * (1 - 0.45 * gust)", variables, index=2)
  stand = bpy.data.objects.new(candleStandName, None)
  ones.objects.link(stand)
  stand["places"] = json.dumps({"": {"at": [x, y], "scale": 1.0}, **candleData["byCamera"]})
  stand["height"] = base
  for item in (dishes, waxes, wicks, flame, smoke):
    item.parent = stand
    item.matrix_parent_inverse = Matrix.Translation((-x, -y, -base))


def aimCandle(scene):
  """A drawing puts a candle where it looks right: the camera in use may have it stand elsewhere on the table, and smaller."""
  stand = scene.objects.get(candleStandName)
  if stand is None:
    return
  places = json.loads(stand["places"])
  place = places.get(scene.camera.name, places[""])
  stand.location = (*place["at"], stand["height"])
  stand.scale = (place["scale"],) * 3


def flameObject(name, height, collection, material):
  rings, segments = 9, 10
  vertices, faces, uvs = [], [], []
  for ring in range(rings + 1):
    along = ring / rings
    radius = 0.3 * height * math.sin(math.pi * along ** 0.6) * (1.0 - 0.35 * along)
    for segment in range(segments):
      angle = 2 * math.pi * segment / segments
      vertices.append((radius * math.cos(angle), radius * math.sin(angle), height * along))
      uvs.append((segment / segments, along))
  for ring in range(rings):
    for segment in range(segments):
      following = (segment + 1) % segments
      faces.append((ring * segments + segment, ring * segments + following, (ring + 1) * segments + following, (ring + 1) * segments + segment))
  item = meshObject(name, vertices, faces, uvs, collection, material)
  for polygon in item.data.polygons:
    polygon.use_smooth = True
  return item


def smokeObject(name, height, collection, material):
  """A ribbon of smoke seen from the front: it leaves the wick as a thread, swings wider as it rises, swells and thins as a brush would draw it. It has a drawing for every second frame, so that the swings climb."""
  drawings = 12
  holder = bpy.data.objects.new(name, None)
  collection.objects.link(holder)
  steps = 60
  for number in range(drawings):
    sides = []
    for step in range(steps + 1):
      along = step / steps
      phase = 2.0 * math.pi * (1.35 * along ** 0.8 - number / drawings)
      swing = 0.13 * height * along ** 0.8 * (math.sin(phase) + 0.35 * math.sin(2.0 * phase + 1.0))
      wide = 0.0016 + 0.02 * height * math.sin(math.pi * min(1.0, along * 1.02)) ** 0.6 * (0.45 + 0.55 * abs(math.cos(phase + 0.6)))
      sides.append((swing, height * along, wide / 2.0))
    ribbon = Pieces()
    for (x1, z1, wide1), (x2, z2, wide2) in zip(sides, sides[1:]):
      ribbon.face([(x1 - wide1, 0.0, z1), (x2 - wide2, 0.0, z2), (x2 + wide2, 0.0, z2), (x1 + wide1, 0.0, z1)], [(0.0, z1 / height), (0.0, z2 / height), (1.0, z2 / height), (1.0, z1 / height)])
    drawing = ribbon.build(f"{name}.{number}", collection, material)
    drawing.parent = holder
    drawing.visible_shadow = False
    drive(drawing, "hide_render", f"1 - (floor((frame + 1) / 2) % {drawings} == {number})", {})
  return holder


def lights(placeData, collection, ones, control):
  name = collection.name
  lightData = placeData["lights"]
  windowLight(placeData, collection, ones)
  groundLight(placeData, collection, ones)
  candleData = lightData["candle"]
  candleLight = lightObject(f"{name}.candleLight", "POINT", ones, collection, candleData["colour"])
  standing = placeData["candle"]
  candleLight.location = (*standing["at"], placeData["table"]["height"] + standing["height"] + 0.5 * standing["flame"])
  flicker = candleData["flicker"]
  drive(candleLight.data, "energy", f"{reachPower(candleData['reach'])} * candle * (1 + {flicker} * sin(frame * 2.3) * sin(frame * 0.71))",
    {"candle": (control, '["candle"]')})
  # Under the table's edge the candle itself throws no light; the drawn pools on the floor, the wood and the wall come from places of their own.
  for number, spillData in enumerate(candleData["spills"]):
    spill = lightObject(f"{name}.candleSpill.{number}", "POINT", ones, collection, candleData["colour"])
    spill.location = candleLight.location + Vector(spillData["offset"])
    spill.data.use_shadow = False
    drive(spill.data, "energy", f"{reachPower(spillData['reach'])} * candle * (1 + {flicker} * sin(frame * 2.3) * sin(frame * 0.71))", {"candle": (control, '["candle"]')})
  whiteData = lightData["whiteLight"]
  whiteLight = lightObject(whiteLightName, "POINT", ones, collection, whiteData["colour"])
  whiteLight.location = whiteData["at"]
  drive(whiteLight.data, "energy", f"{reachPower(whiteData['reach'])} * whiteLight", {"whiteLight": (control, '["whiteLight"]')})


def groundLight(placeData, collection, ones):
  """The even light that shows the floor at all. It is far too weak to colour it, but the floor's paint goes black where people and things keep it off, so everybody stands on a shadow."""
  groundData = placeData["lights"]["ground"]
  floors = bpy.data.collections.get(f"{collection.name}.grounds") or bpy.data.collections.new(f"{collection.name}.grounds")
  floors.objects.link(bpy.data.objects[f"{collection.name}.floor"])
  things = bpy.data.collections.get(f"{collection.name}.groundBlockers") or bpy.data.collections.new(f"{collection.name}.groundBlockers")
  for item in ("table", "chair"):
    things.objects.link(bpy.data.objects[f"{collection.name}.{item}"])
  things.children.link(requiredCollection(paintedName))
  light = lightObject(groundLightName, "SUN", ones, floors, "#ffffff")
  light["ground"] = json.dumps(groundData)
  light.data.angle = 0.0
  light.light_linking.blocker_collection = things


def aimGround(scene):
  """Turns the floor's even light as the camera in use wants its shadows: long, or only a dark edge under who lies there."""
  light = scene.objects.get(groundLightName)
  if light is None:
    return
  groundData = json.loads(light["ground"])
  toward = Vector(groundData["byCamera"].get(scene.camera.name, groundData["from"])).normalized()
  # Reads groundLevel on the level floor, whatever its slope.
  light.data.energy = math.pi * roomPaints.groundLevel / toward.z
  light.rotation_euler = toward.to_track_quat("Z", "Y").to_euler()


def windowLight(placeData, collection, ones):
  """The window's pale shape on the floor, and the night's glow on the window's own stone.

  The shape is thrown by a sun through an unseen copy of the opening that stands behind the wall, so it can begin at the
  wall's foot and be as long as the data says, which light through the real opening cannot do.
  """
  name = collection.name
  opening = placeData["window"]
  windowData = placeData["lights"]["window"]
  if windowData["from"] != "+Y":
    raise ValueError(f"the window's light comes from {windowData['from']!r}; only +Y is built so far")
  halfDepth = placeData["depth"] / 2.0
  slope = opening["height"] / windowData["poolLength"]
  behind = halfDepth - windowData["poolStart"] + opening["sill"] / slope
  centerX, sill, width, height = opening["centerX"], opening["sill"], opening["width"], opening["height"]
  reachX, reachZ = placeData["width"], placeData["height"] + 12.0
  points, faces = pierced([(centerX - reachX, -1.0), (centerX + reachX, -1.0), (centerX + reachX, reachZ), (centerX - reachX, reachZ)],
    pointedArch(centerX, sill, width, height))
  shade = Pieces()
  for face in faces:
    shade.face([(points[index][0], behind, points[index][1]) for index in face], [points[index] for index in face])
  for low, high, grain in windowBars(opening, behind):
    shade.box(low, high, grain)
  shadeObject = shade.build(f"{name}.windowShade", collection, roomPaints.flat(f"{name}.unseen", "#000000"))
  shadeObject.visible_camera = False
  blockers = bpy.data.collections.new(f"{name}.windowBlockers")
  blockers.objects.link(shadeObject)
  for item in (f"{name}.table", f"{name}.chair", f"{name}.candleDish", f"{name}.candleWax"):
    blockers.objects.link(bpy.data.objects[item])
  blockers.children.link(requiredCollection(paintedName))
  light = lightObject(f"{name}.windowLight", "SUN", ones, collection, windowData["colour"])
  light.data.energy = windowData["strength"]
  light.data.angle = windowData["softness"]
  light.rotation_euler = Vector((0.0, 1.0, slope)).to_track_quat("Z", "Y").to_euler()
  light.light_linking.blocker_collection = blockers
  glow = lightObject(f"{name}.windowGlow", "POINT", ones, collection, windowData["colour"])
  glow.location = (centerX, halfDepth + opening["reveal"] + 0.5 * opening["skyBehind"], sill + 0.6 * height)
  glow.data.energy = reachPower(windowData["glowReach"])
  glow.data.shadow_soft_size = 0.3
  # What the window sheds on the stone beside it and on the floor before it; it stands in the room, so no wall can stop it.
  spill = lightObject(f"{name}.windowSpill", "POINT", ones, collection, windowData["colour"])
  spill.location = (centerX, halfDepth - windowData["spillBefore"], sill + 0.35 * height)
  spill.data.energy = reachPower(windowData["spillReach"])
  spill.data.use_shadow = False


def windowBars(opening, inner):
  """The boxes of the window's bars (low corner, high corner, long axis), their inner faces at that Y."""
  bar = opening["bar"]
  centerX, sill, width, height = opening["centerX"], opening["sill"], opening["width"], opening["height"]
  columns, rows = opening["panes"]
  for column in range(1, columns):
    x = centerX - width / 2.0 + width * column / columns
    top = sill + height
    while archHalfWidth(width, sill, height, top) < abs(x - centerX):
      top -= 0.01
    yield (x - bar / 2.0, inner, sill), (x + bar / 2.0, inner + bar, top), 2
  for row in range(1, rows):
    z = sill + height * row / rows
    half = archHalfWidth(width, sill, height, z + bar / 2.0)
    yield (centerX - half, inner, z - bar / 2.0), (centerX + half, inner + bar, z + bar / 2.0), 0


def reachPower(reach):
  """The power of a point light whose middle band of light ends at that distance."""
  return roomPaints.bandStarts[1] * 4.0 * math.pi ** 2 * reach ** 2


def lightObject(name, kind, ones, receivers, hexColor):
  data = bpy.data.lights.new(name, kind)
  data.color = linearFromHex(hexColor)
  data.use_shadow = True
  data.use_shadow_jitter = False
  data.shadow_filter_radius = 0.5
  if kind == "POINT":
    data.shadow_soft_size = 0.01
  item = bpy.data.objects.new(name, data)
  ones.objects.link(item)
  item.light_linking.receiver_collection = receivers
  return item
