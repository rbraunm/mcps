import math
import bpy
import numpy

slotCount = 3
stepAlong = 6.0
beyondOutline = 1.35
widthRows = 48
nearCorner = 1e-4
noGround = -1
alwaysBlack = -9.0
groupName = "tailoring.grounds"
grounds = ("back", "frontL", "frontR")
sleeveSides = 4


class CutMesh:
  """A mesh of quads that is cut along drawn lines. Every vertex is a mix of at most four vertices of the mesh it came
  from, so it goes where that goes; the first ones are those vertices themselves."""

  def __init__(self, faces, vertexCount):
    self.mixes = [{index: 1.0} for index in range(vertexCount)]
    self.faces = [tuple(int(corner) for corner in face) for face in faces]
    self.sources = list(range(len(self.faces)))
    self.made = {}

  def between(self, first, second, share):
    if share < nearCorner:
      return first
    if share > 1 - nearCorner:
      return second
    if first > second:
      first, second, share = second, first, 1 - share
    key = (first, second, round(share, 7))
    if key not in self.made:
      mix = {}
      for vertex, part in ((first, 1 - share), (second, share)):
        for index, weight in self.mixes[vertex].items():
          mix[index] = mix.get(index, 0.0) + weight * part
      self.made[key] = len(self.mixes)
      self.mixes.append(mix)
    return self.made[key]

  def place(self, places, vertex):
    return sum((places[index] * weight for index, weight in self.mixes[vertex].items()), numpy.zeros(2))

  def boxed(self, places, numbers):
    """The smallest upright box round each of the numbered faces."""
    spots = [numpy.array([self.place(places, vertex) for vertex in self.faces[number]]) for number in numbers]
    return numpy.array([[*spot.min(axis=0), *spot.max(axis=0)] for spot in spots]).reshape(-1, 4)

  def cut(self, places, candidates, outline):
    """Cuts the candidate faces along a closed outline; returns the candidates and what was split off them."""
    boxes = self.boxed(places, candidates)
    for start, end in zip(outline, numpy.roll(outline, -1, axis=0)):
      low, high = numpy.minimum(start, end), numpy.maximum(start, end)
      near = numpy.nonzero((boxes[:, :2] <= high).all(axis=1) & (boxes[:, 2:] >= low).all(axis=1))[0]
      split = [index for index in near if self.split(places, candidates[index], start, end)]
      if split:
        added = list(range(len(self.faces) - len(split), len(self.faces)))
        boxes[split] = self.boxed(places, [candidates[index] for index in split])
        candidates = candidates + added
        boxes = numpy.concatenate([boxes, self.boxed(places, added)])
    return candidates

  def split(self, places, number, start, end):
    """Cuts one face in two along the line from start to end, if that runs through it; the new half goes to the end."""
    along = end - start
    face = self.faces[number]
    spots = [self.place(places, vertex) - start for vertex in face]
    sides = [along[0] * spot[1] - along[1] * spot[0] for spot in spots]
    if min(sides) >= 0 or max(sides) <= 0:
      return False
    crossings = [(corner, here / (here - there)) for corner, (here, there) in enumerate(zip(sides, sides[1:] + sides[:1])) if (here < 0) != (there < 0)]
    travelled = [float((spots[corner] * (1 - share) + spots[(corner + 1) % len(face)] * share) @ along) / float(along @ along) for corner, share in crossings]
    if len(crossings) != 2 or max(travelled) < 0 or min(travelled) > 1:
      return False
    halves = ([], [])
    for corner, vertex in enumerate(face):
      halves[int(sides[corner] < 0)].append(vertex)
      for crossed, share in crossings:
        if crossed == corner:
          made = self.between(vertex, face[(corner + 1) % len(face)], share)
          for half in halves:
            half.append(made)
    cleaned = [tuple(vertex for index, vertex in enumerate(half) if vertex != half[index - 1]) for half in halves]
    if min(len(half) for half in cleaned) < 3:
      return False
    self.faces[number] = cleaned[0]
    self.faces.append(cleaned[1])
    self.sources.append(self.sources[number])
    return True

  def middles(self, places, numbers):
    return numpy.array([sum(self.place(places, vertex) for vertex in self.faces[number]) / len(self.faces[number]) for number in numbers])


def inside(outline, spots):
  """Which places are inside a closed outline."""
  found = numpy.zeros(len(spots), dtype=bool)
  for (x0, y0), (x1, y1) in zip(outline, numpy.roll(outline, -1, axis=0)):
    if y0 != y1:
      found ^= ((y0 > spots[:, 1]) != (y1 > spots[:, 1])) & (spots[:, 0] < (x1 - x0) * (spots[:, 1] - y0) / (y1 - y0) + x0)
  return found


def outlineOf(view, points):
  """A drawn outline as places on the garment seen in its view: across from -1 to 1 between its two edges there, down
  from 0 at the shoulders over 1 at the waist to 2 at the hem. Points are where they are in the drawing."""
  spots = []
  for start, end in zip(points, points[1:] + points[:1]):
    steps = max(1, round(math.dist(start, end) / stepAlong))
    spots += [(start[0] + (end[0] - start[0]) * step / steps, start[1] + (end[1] - start[1]) * step / steps) for step in range(steps)]
  heights = numpy.array([y for x, y in spots])
  middle = numpy.interp(heights, *zip(*view["middle"]))
  half = numpy.interp(heights, *zip(*view["half"]))
  across = numpy.clip((numpy.array([x for x, y in spots]) - middle) / half, -beyondOutline, beyondOutline)
  return numpy.stack([across, numpy.interp(heights, view["rows"], (0.0, 1.0, 2.0))], axis=1)


def seenFrom(points, turn, down, viewTurn):
  """The same places for every vertex, by where the garment's own outline is when it is seen from a side."""
  angle = 2 * math.pi * viewTurn
  across = points[:, 0] * math.cos(angle) + points[:, 1] * math.sin(angle)
  facing = numpy.abs((turn - viewTurn + 0.5) % 1.0 - 0.5) <= 0.26
  rows = numpy.linspace(0, 2, widthRows)
  low, high = [], []
  for row in rows:
    near = facing & (numpy.abs(down - row) < 3.0 / widthRows)
    low.append(across[near].min())
    high.append(across[near].max())
  low, high = numpy.interp(down, rows, low), numpy.interp(down, rows, high)
  return numpy.stack([(across - (low + high) / 2) / ((high - low) / 2), down], axis=1), facing


def drawOn(mesh, points, turn, down, sleeveGround, drawing):
  """Cuts a garment's trunk along its drawn shapes. turn and down are each vertex's place round it and down it, NaN off
  the trunk; sleeveGround is each sleeve vertex's own ground, below 0 on the trunk. Returns the ground of every face in each slot and its shade bias.

  A ground is a part of the garment that is lit or black as a whole, by the one direction its cloth has on the whole:
  slot 0 holds the garment's own large parts, the others the drawn shapes. A face is black when any ground it is in is."""
  laid = []
  for shape in drawing["shapes"]:
    if shape["tone"] not in ("side", "always"):
      raise ValueError(f"a drawn shape's tone is side or always, not {shape['tone']!r}")
    view = drawing["views"][shape["view"]]
    for mirrored in ((False, True) if shape["mirror"] else (False,)):
      outline = outlineOf(view, shape["points"])
      viewTurn = -view["turn"] % 1.0 if mirrored else view["turn"]
      places, facing = seenFrom(points, turn, down, viewTurn)
      laid.append((shape, outline * (-1, 1) if mirrored else outline, places, facing & ~numpy.isnan(down)))

  def seen(facing):
    return [number for number, face in enumerate(mesh.faces) if all(facing[index] for vertex in face for index in mesh.mixes[vertex])]

  for shape, outline, places, facing in laid:
    mesh.cut(places, seen(facing), outline)
  count = len(mesh.faces)
  slots = numpy.full((slotCount, count), noGround)
  bias = numpy.zeros(count)
  for ground, (shape, outline, places, facing) in enumerate(laid, start=len(grounds) + 2 * sleeveSides):
    numbers = numpy.array(seen(facing))
    covered = numbers[inside(outline, mesh.middles(places, numbers))]
    if not len(covered):
      raise ValueError(f"a drawn shape in the view {shape['view']} covers nothing of the garment")
    if shape["tone"] == "always":
      bias[covered] = alwaysBlack
      continue
    free = [slot for slot in range(1, slotCount) if (slots[slot, covered] == noGround).all()]
    if not free:
      raise ValueError(f"more than {slotCount - 1} drawn shapes lie on one place")
    slots[free[0], covered] = ground
  for number, face in enumerate(mesh.faces):
    around = 2 * math.pi * numpy.array([turn[index] for vertex in face for index in mesh.mixes[vertex]])
    if numpy.isnan(around).any():
      piece = numpy.array([sleeveGround[index] for vertex in face for index in mesh.mixes[vertex]])
      slots[0, number] = numpy.bincount(piece[piece >= 0]).argmax()
    else:
      middle = math.atan2(numpy.sin(around).sum(), numpy.cos(around).sum()) / (2 * math.pi)
      slots[0, number] = 0 if abs(middle) > 0.25 else 1 if middle > 0 else 2
  return slots, bias


def groundNormals(garment, slots):
  """Writes the grounds of a garment's faces and keeps the direction of every ground's cloth as it is posed, live, in
  the face attributes drawnNormal0 to drawnNormal2: the mean of its faces, or of the garment's own part where a slot
  is empty."""
  for slot in range(slotCount):
    garment.data.attributes.new(f"ground{slot}", "INT", "FACE").data.foreach_set("value", [int(ground) for ground in slots[slot]])
  tree = bpy.data.node_groups.get(groupName) or groundGroup()
  garment.modifiers.new("Grounds", "NODES").node_group = tree


def wholeGrounds(garment, grounds):
  """The same for a thing whose faces are each in one ground."""
  slots = numpy.full((slotCount, len(grounds)), noGround)
  slots[0] = grounds
  groundNormals(garment, slots)


def groundGroup():
  tree = bpy.data.node_groups.new(groupName, "GeometryNodeTree")
  tree.is_modifier = True
  for direction in ("INPUT", "OUTPUT"):
    tree.interface.new_socket("Geometry", in_out=direction, socket_type="NodeSocketGeometry")
  nodes, links = tree.nodes, tree.links

  def node(kind, **settings):
    made = nodes.new(kind)
    for name, value in settings.items():
      setattr(made, name, value)
    return made

  def socket(sockets, name):
    return next(entry for entry in sockets if entry.name == name and entry.enabled)

  geometry = node("NodeGroupInput").outputs[0]
  weighted = node("ShaderNodeVectorMath", operation="SCALE")
  links.new(node("GeometryNodeInputNormal").outputs[0], weighted.inputs[0])
  links.new(node("GeometryNodeInputMeshFaceArea").outputs[0], socket(weighted.inputs, "Scale"))
  own = None
  for slot in range(slotCount):
    ground = node("GeometryNodeInputNamedAttribute", data_type="INT")
    ground.inputs["Name"].default_value = f"ground{slot}"
    total = node("GeometryNodeAccumulateField", data_type="FLOAT_VECTOR", domain="FACE")
    links.new(weighted.outputs[0], socket(total.inputs, "Value"))
    links.new(socket(ground.outputs, "Attribute"), socket(total.inputs, "Group ID"))
    direction = node("ShaderNodeVectorMath", operation="NORMALIZE")
    links.new(socket(total.outputs, "Total"), direction.inputs[0])
    chosen = direction.outputs[0]
    if slot == 0:
      own = chosen
    else:
      empty = node("FunctionNodeCompare", data_type="INT", operation="LESS_THAN")
      links.new(socket(ground.outputs, "Attribute"), socket(empty.inputs, "A"))
      pick = node("GeometryNodeSwitch", input_type="VECTOR")
      links.new(empty.outputs[0], socket(pick.inputs, "Switch"))
      links.new(chosen, socket(pick.inputs, "False"))
      links.new(own, socket(pick.inputs, "True"))
      chosen = pick.outputs[0]
    store = node("GeometryNodeStoreNamedAttribute", data_type="FLOAT_VECTOR", domain="FACE")
    store.inputs["Name"].default_value = f"drawnNormal{slot}"
    links.new(geometry, store.inputs["Geometry"])
    links.new(chosen, socket(store.inputs, "Value"))
    geometry = store.outputs[0]
  links.new(geometry, node("NodeGroupOutput").inputs[0])
  return tree
