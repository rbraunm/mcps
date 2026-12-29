import math
import bpy
import numpy

slotCount = 3
stepAlong = 6.0
beyondOutline = 1.35
widthRows = 48
nearCorner = 0.03
noGround = -1
alwaysBlack = -90.0
groupName = "tailoring.grounds"
quarters = 4
leastQuarter = 0.4
leastDrawn = 0.1
sleeveOutward = {("front", "L"): -1, ("front", "R"): 1, ("back", "L"): -1, ("back", "R"): 1, ("side", "L"): -1}
sleeveTurns = {"front": 0.25, "side": 0.0, "back": 0.75}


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
      self.at.append(tuple(a * (1 - share) + b * share for a, b in zip(self.at[first], self.at[second])))
    return self.made[key]

  def lookFrom(self, places):
    """Takes where every vertex is in one view, for the cuts that follow."""
    self.at = [tuple(sum(places[index] * weight for index, weight in mix.items())) if len(mix) > 1 else tuple(places[next(iter(mix))]) for mix in self.mixes]

  def boxed(self, numbers):
    """The smallest upright box round each of the numbered faces."""
    spots = [numpy.array([self.at[vertex] for vertex in self.faces[number]]) for number in numbers]
    return numpy.array([[*spot.min(axis=0), *spot.max(axis=0)] for spot in spots]).reshape(-1, 4)

  def cut(self, candidates, outline):
    """Cuts the candidate faces along a closed outline; returns the candidates and what was split off them."""
    boxes = self.boxed(candidates)
    for start, end in zip(outline, numpy.roll(outline, -1, axis=0)):
      low, high = numpy.minimum(start, end), numpy.maximum(start, end)
      near = numpy.nonzero((boxes[:, :2] <= high).all(axis=1) & (boxes[:, 2:] >= low).all(axis=1))[0]
      split = [index for index in near if self.split(candidates[index], start, end)]
      if split:
        added = list(range(len(self.faces) - len(split), len(self.faces)))
        boxes[split] = self.boxed([candidates[index] for index in split])
        candidates = candidates + added
        boxes = numpy.concatenate([boxes, self.boxed(added)])
    return candidates

  def split(self, number, start, end):
    """Cuts one face in two along the line from start to end, if that runs through it; the new half goes to the end."""
    along = end - start
    face = self.faces[number]
    spots = [numpy.subtract(self.at[vertex], start) for vertex in face]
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

  def middles(self, numbers):
    return numpy.array([numpy.mean([self.at[vertex] for vertex in self.faces[number]], axis=0) for number in numbers])


def inside(outline, spots):
  """Which places are inside a closed outline."""
  found = numpy.zeros(len(spots), dtype=bool)
  for (x0, y0), (x1, y1) in zip(outline, numpy.roll(outline, -1, axis=0)):
    if y0 != y1:
      found ^= ((y0 > spots[:, 1]) != (y1 > spots[:, 1])) & (spots[:, 0] < (x1 - x0) * (spots[:, 1] - y0) / (y1 - y0) + x0)
  return found


def outlineOf(view, points):
  """A drawn outline as places on the garment seen in its view: across from -1 to 1 between its two edges there, down
  by the view's rows: 0 at the shoulders, 1 at the waist and 2 at the hem of the trunk; 0 at the armhole and 1 at the
  cuff of a sleeve. Points are where they are in the drawing."""
  spots = []
  for start, end in zip(points, points[1:] + points[:1]):
    steps = max(1, round(math.dist(start, end) / stepAlong))
    spots += [(start[0] + (end[0] - start[0]) * step / steps, start[1] + (end[1] - start[1]) * step / steps) for step in range(steps)]
  downs = numpy.arange(len(view["rows"]), dtype=float)
  heights = numpy.array([y for x, y in spots])
  middle = numpy.interp(heights, *zip(*view["middle"]))
  half = numpy.interp(heights, *zip(*view["half"]))
  across = numpy.clip((numpy.array([x for x, y in spots]) - middle) / half, -beyondOutline, beyondOutline)
  return numpy.stack([across, numpy.interp(heights, view["rows"], downs)], axis=1)


def seenFrom(points, turn, down, viewTurn):
  """The same places for every vertex, by where the garment's own outline is when it is seen from a side."""
  angle = 2 * math.pi * viewTurn
  across = points[:, 0] * math.cos(angle) + points[:, 1] * math.sin(angle)
  facing = numpy.abs((turn - viewTurn + 0.5) % 1.0 - 0.5) <= 0.2501
  rows = numpy.linspace(0, 2, widthRows)
  low, high = [], []
  for row in rows:
    near = facing & (numpy.abs(down - row) < 3.0 / widthRows)
    low.append(across[near].min())
    high.append(across[near].max())
  low, high = numpy.interp(down, rows, low), numpy.interp(down, rows, high)
  return numpy.stack([(across - (low + high) / 2) / ((high - low) / 2), down], axis=1), facing


def sleeveSeenFrom(turn, down, viewName, side):
  """The same for a sleeve with the arm hanging."""
  angle = 2 * math.pi * (turn - sleeveTurns[viewName])
  return numpy.stack([sleeveOutward[viewName, side] * numpy.sin(angle), down], axis=1), numpy.cos(angle) > -0.05


def slotted(covers):
  """A slot for every drawn ground, so that no two that share a face have the same one."""
  order = sorted(covers)
  beside = {ground: [other for other in order if other != ground and covers[other] & covers[ground]] for ground in order}
  chosen = {}

  def fill(position):
    if position == len(order):
      return True
    ground = order[position]
    for slot in range(1, slotCount):
      if all(chosen.get(other) != slot for other in beside[ground]):
        chosen[ground] = slot
        if fill(position + 1):
          return True
        del chosen[ground]
    return False

  if not fill(0):
    shared = "; ".join(f"{ground} with " + ", ".join(f"{other} on {len(covers[ground] & covers[other])} faces" for other in beside[ground]) for ground in order)
    raise ValueError(f"the drawn grounds overlap so that {slotCount - 1} slots do not hold them: {shared}")
  return chosen


def drawOn(mesh, points, turn, down, sleeves, drawing):
  """Cuts a garment along its drawn shapes. turn and down are each vertex's place round the trunk and down it, NaN off
  it; sleeves holds the same per side. Returns the ground of every face in each slot, its shade bias,
  and the paint of those faces a shape paints.

  A ground is a part of the garment that is lit or black as a whole, by the one direction its cloth has on the whole:
  slot 0 holds the quarters of the trunk and of each sleeve, the others the drawn shapes. A face is black when any
  ground it is in is. A shape's tone is side (it is a ground, black when it is turned from the light) or always."""
  laid = []
  for shape in drawing["shapes"]:
    if shape["tone"] not in ("side", "always"):
      raise ValueError(f"a drawn shape's tone is side or always, not {shape['tone']!r}")
    view = drawing["views"][shape["view"]]
    if "sleeve" in shape:
      side = shape["sleeve"]
      places, facing = sleeveSeenFrom(*sleeves[side], shape["view"], side)
      laid.append((shape, outlineOf(view[f"sleeve{side}"], shape["points"]), places, facing & ~numpy.isnan(sleeves[side][1])))
      continue
    for mirrored in ((False, True) if shape["mirror"] else (False,)):
      outline = outlineOf(view["trunk"], shape["points"])
      viewTurn = -view["turn"] % 1.0 if mirrored else view["turn"]
      places, facing = seenFrom(points, turn, down, viewTurn)
      laid.append((shape, outline * (-1, 1) if mirrored else outline, places, facing & ~numpy.isnan(down)))

  def seen(facing):
    return [number for number, face in enumerate(mesh.faces) if all(facing[index] for vertex in face for index in mesh.mixes[vertex])]

  for shape, outline, places, facing in laid:
    mesh.lookFrom(places)
    mesh.cut(seen(facing), outline)
  count = len(mesh.faces)
  slots = numpy.full((slotCount, count), noGround)
  bias = numpy.zeros(count)
  painted = {}
  covers = {}
  for ground, (shape, outline, places, facing) in enumerate(laid, start=3 * quarters):
    numbers = numpy.array(seen(facing))
    mesh.lookFrom(places)
    covered = numbers[inside(outline, mesh.middles(numbers))]
    if not len(covered):
      raise ValueError(f"a drawn shape in the view {shape['view']} covers nothing of the garment")
    if shape["tone"] == "always":
      bias[covered] = alwaysBlack
      if "paint" in shape:
        painted.update(dict.fromkeys(covered.tolist(), shape["paint"]))
      continue
    covers[ground] = set(covered.tolist())
  for ground, slot in slotted(covers).items():
    slots[slot, list(covers[ground])] = ground
  for part, places in enumerate((turn, sleeves["L"][0], sleeves["R"][0])):
    for number, face in enumerate(mesh.faces):
      around = 2 * math.pi * numpy.array([places[index] for vertex in face for index in mesh.mixes[vertex]])
      if slots[0, number] == noGround and not numpy.isnan(around).any():
        middle = math.atan2(numpy.sin(around).sum(), numpy.cos(around).sum()) / (2 * math.pi)
        slots[0, number] = part * quarters + math.floor((middle + 0.5 / quarters) % 1.0 * quarters)
  return slots, bias, painted


def groundNormals(garment, slots, quartered):
  """Writes the grounds of a garment's faces and keeps the direction of every ground's cloth as it is posed, live, in
  the face attributes drawnNormal0 to drawnNormal2. The first quartered grounds are quarters round a trunk or a limb,
  four by four."""
  for slot in range(slotCount):
    garment.data.attributes.new(f"ground{slot}", "INT", "FACE").data.foreach_set("value", [int(ground) for ground in slots[slot]])
  limbs = numpy.where((slots[0] >= 0) & (slots[0] < quartered), slots[0] // quarters, noGround)
  garment.data.attributes.new("limb", "INT", "FACE").data.foreach_set("value", [int(limb) for limb in limbs])
  garment.modifiers.new("Grounds", "NODES").node_group = bpy.data.node_groups.get(groupName) or groundGroup()


def wholeGrounds(garment, grounds, quartered=0):
  """The same for a thing whose faces are each in one ground."""
  slots = numpy.full((slotCount, len(grounds)), noGround)
  slots[0] = grounds
  groundNormals(garment, slots, quartered)


def groundGroup():
  """The direction of a ground is the mean of its faces. A drawing never has a black strip along an outline, so a
  quarter of a limb that is turned so far from the camera that only its rim shows takes the direction of what the
  camera sees of the limb, and a drawn ground turned away counts for nothing."""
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

  def feed(entry, value):
    if isinstance(value, (int, float)):
      entry.default_value = value
    else:
      links.new(value, entry)

  def vector(operation, first, second=None, scale=None):
    made = node("ShaderNodeVectorMath", operation=operation)
    feed(made.inputs[0], first)
    if second is not None:
      feed(made.inputs[1], second)
    if scale is not None:
      feed(socket(made.inputs, "Scale"), scale)
    return made.outputs["Value"] if operation == "DOT_PRODUCT" else made.outputs["Vector"]

  def number(operation, first, second):
    made = node("ShaderNodeMath", operation=operation)
    feed(made.inputs[0], first)
    feed(made.inputs[1], second)
    return made.outputs[0]

  def sumOver(value, group):
    made = node("GeometryNodeAccumulateField", data_type="FLOAT_VECTOR", domain="FACE")
    links.new(value, socket(made.inputs, "Value"))
    links.new(group, socket(made.inputs, "Group ID"))
    return socket(made.outputs, "Total")

  def told(name):
    made = node("GeometryNodeInputNamedAttribute", data_type="INT")
    made.inputs["Name"].default_value = name
    return socket(made.outputs, "Attribute")

  def isBelow(value, limit):
    made = node("FunctionNodeCompare", data_type="FLOAT", operation="LESS_THAN")
    feed(socket(made.inputs, "A"), value)
    feed(socket(made.inputs, "B"), limit)
    return made.outputs[0]

  def either(condition, whenTrue, whenFalse):
    made = node("GeometryNodeSwitch", input_type="VECTOR")
    links.new(condition, socket(made.inputs, "Switch"))
    links.new(whenTrue, socket(made.inputs, "True"))
    links.new(whenFalse, socket(made.inputs, "False"))
    return made.outputs[0]

  geometry = node("NodeGroupInput").outputs[0]
  normal = node("GeometryNodeInputNormal").outputs[0]
  area = node("GeometryNodeInputMeshFaceArea").outputs[0]
  position = node("GeometryNodeInputPosition").outputs[0]
  camera = node("GeometryNodeObjectInfo", transform_space="RELATIVE")
  links.new(node("GeometryNodeInputActiveCamera").outputs[0], camera.inputs["Object"])
  eye = socket(camera.outputs, "Location")
  weighted = vector("SCALE", normal, scale=area)
  toEye = vector("NORMALIZE", vector("SUBTRACT", eye, position))
  seen = vector("SCALE", weighted, scale=number("MAXIMUM", vector("DOT_PRODUCT", normal, toEye), 0.0))
  limb = told("limb")
  front = vector("NORMALIZE", sumOver(seen, limb))
  own = None
  for slot in range(slotCount):
    ground = told(f"ground{slot}")
    direction = vector("NORMALIZE", sumOver(weighted, ground))
    # A point weighted by its own area, one component each: the middle of the ground as the camera would aim at it.
    middle = sumOver(vector("SCALE", position, scale=area), ground)
    ones = node("ShaderNodeCombineXYZ")
    for entry in ones.inputs:
      links.new(area, entry)
    middle = vector("DIVIDE", middle, sumOver(ones.outputs[0], ground))
    facing = vector("DOT_PRODUCT", direction, vector("NORMALIZE", vector("SUBTRACT", eye, middle)))
    if slot == 0:
      rim = number("MULTIPLY", isBelow(facing, leastQuarter), number("GREATER_THAN", limb, -0.5))
      own = chosen = either(isBelow(0.5, rim), front, direction)
    else:
      gone = number("MAXIMUM", isBelow(facing, leastDrawn), isBelow(ground, -0.5))
      chosen = either(isBelow(0.5, gone), own, direction)
    store = node("GeometryNodeStoreNamedAttribute", data_type="FLOAT_VECTOR", domain="FACE")
    store.inputs["Name"].default_value = f"drawnNormal{slot}"
    links.new(geometry, store.inputs["Geometry"])
    links.new(chosen, socket(store.inputs, "Value"))
    geometry = store.outputs[0]
  links.new(geometry, node("NodeGroupOutput").inputs[0])
  return tree
