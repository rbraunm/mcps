import math
import numpy
from . import meshData, skinDecal

limbs = {"forearm.R": ("lowerarm01.R", "lowerarm02.R"), "forearm.L": ("lowerarm01.L", "lowerarm02.L")}
stationsPerTurn = 40
bodyLift = 0.0005
trimLift = 0.0009
castFrom = 0.15


def build(figure):
  """Marks on the skin that move with it."""
  for mark in figure.who.marks:
    if mark["kind"] != "woundCreature":
      raise ValueError(f"{figure.who.name}: no mark of the kind {mark['kind']!r} can be made; the kinds are ['woundCreature']")
    woundCreature(figure, mark)


def woundCreature(figure, mark):
  """A long creature wound round a limb: a tapering body with a spine line and back spikes in the trim paint, its head toward the limb's end."""
  if mark["limb"] not in limbs:
    raise KeyError(f"{figure.who.name}: a mark cannot go on {mark['limb']!r}; the limbs are {sorted(limbs)}")
  upperBone, lowerBone = (figure.rig.data.bones[name] for name in limbs[mark["limb"]])
  far = numpy.array(lowerBone.tail_local)
  near = numpy.array(upperBone.head_local)
  axis = (near - far) / numpy.linalg.norm(near - far)
  side = numpy.cross(axis, (0.0, 0.0, 1.0))
  side /= numpy.linalg.norm(side)
  other = numpy.cross(axis, side)
  length = numpy.linalg.norm(near - far)
  width = mark["width"]
  stations = int(stationsPerTurn * mark["turns"])

  def onSkin(point, lift):
    along = (point - far) @ axis
    foot = far + axis * along
    outward = point - foot
    outward /= numpy.linalg.norm(outward)
    location, normal = figure.skin.project(foot + outward * castFrom, -outward)
    return location + normal * lift

  centers = []
  for station in range(stations + 1):
    share = station / stations
    angle = mark["startAngle"] + 2.0 * math.pi * mark["turns"] * share
    place = far + axis * length * (mark["from"] + (mark["to"] - mark["from"]) * share)
    centers.append(onSkin(place + (side * math.cos(angle) + other * math.sin(angle)) * 0.05, 0.0))
  centers = numpy.array(centers)
  tangents = numpy.gradient(centers, axis=0)
  tangents /= numpy.linalg.norm(tangents, axis=1)[:, None]
  vertices = []
  faces = []
  paints = []

  def strip(rows, lift, paint):
    start = len(vertices)
    for row in rows:
      vertices.extend(onSkin(point, lift) for point in row)
    count = len(rows[0])
    for index in range(len(rows) - 1):
      for column in range(count - 1):
        low = start + index * count + column
        faces.append((low, low + 1, low + count + 1, low + count))
        paints.append(paint)

  def acrossAt(index):
    outward = centers[index] - (far + axis * ((centers[index] - far) @ axis))
    across = numpy.cross(outward, tangents[index])
    return across / numpy.linalg.norm(across)

  bodyRows = []
  spineRows = []
  for index in range(stations + 1):
    share = index / stations
    half = width / 2.0 * (1.0 - 0.8 * share ** 1.5)
    across = acrossAt(index)
    bodyRows.append([centers[index] + across * half * step for step in (-1.0, -0.5, 0.0, 0.5, 1.0)])
    spineRows.append([centers[index] + across * half * step for step in (-0.22, 0.22)])
  strip(bodyRows, bodyLift, "body")
  strip(spineRows, trimLift, "trim")
  for index in range(3, stations - 2, 4):
    share = index / stations
    half = width / 2.0 * (1.0 - 0.8 * share ** 1.5)
    across = acrossAt(index)
    base = centers[index] + across * half
    strip([[base - tangents[index] * half * 0.6, base + tangents[index] * half * 0.6], [base + across * half * 0.9 + tangents[index] * half * 0.5] * 2], trimLift, "trim")
  headAcross = acrossAt(0)
  back = tangents[0]
  nose = centers[0] - back * width * 2.4
  strip([[centers[0] - headAcross * width * 0.5, centers[0] + headAcross * width * 0.5],
    [centers[0] - back * width * 0.9 - headAcross * width * 0.85, centers[0] - back * width * 0.9 + headAcross * width * 0.85],
    [nose - headAcross * width * 0.3, nose + headAcross * width * 0.3]], bodyLift, "body")
  for sign in (-1.0, 1.0):
    root = centers[0] - back * width * 0.5 + headAcross * sign * width * 0.6
    strip([[root - back * width * 0.3, root + back * width * 0.3], [root + back * width * 1.5 + headAcross * sign * width * 0.9] * 2], trimLift, "trim")
    eye = centers[0] - back * width * 1.2 + headAcross * sign * width * 0.42
    strip([[eye - back * width * 0.16, eye + headAcross * sign * width * 0.16], [eye - headAcross * sign * width * 0.16, eye + back * width * 0.16]], trimLift, "trim")
  paintNames = [mark["paints"]["body"], mark["paints"]["trim"]]
  item = skinDecal.meshObject(f"{figure.who.name}.{mark['name']}", vertices, faces, [figure.paint(name) for name in paintNames], figure.collections(), figure.rig)
  item.data.polygons.foreach_set("material_index", [0 if paint == "body" else 1 for paint in paints])
  binding = figure.skin.bind(vertices, figure.coordinates())
  boneNames = [group.name for group in figure.body.vertex_groups if group.name in figure.rig.data.bones]
  for boneName, boneWeights in meshData.readWeights(figure.body, boneNames).items():
    weights = binding.blend(boneWeights)
    members = numpy.nonzero(weights > 1e-4)[0]
    if len(members):
      carried = item.vertex_groups.new(name=boneName)
      for member in members:
        carried.add([int(member)], float(weights[member]), "REPLACE")
  figure.followers.append((item, binding))
  return item
