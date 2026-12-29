import dataclasses
import numpy
from common import paints
from . import meshData


@dataclasses.dataclass
class Figure:
  """A person while it is being built: the data, its objects, and what later steps need of the earlier ones."""
  who: object
  rig: object
  body: object
  shape: object
  topology: object
  shared: object
  drawn: dict
  own: object
  skin: object
  followers: list
  strokes: dict = dataclasses.field(default_factory=dict)

  def paint(self, name):
    if name not in self.who.paints:
      raise KeyError(f"{self.who.name} has no paint {name!r}")
    colors = self.who.paints[name]
    material = paints.paintMaterial(self.who.name, name, colors["lit"], colors["shade"])
    if "far" in colors:
      material[paints.farProperty] = colors["far"]
    if colors.get("unshadowed", False):
      material[paints.unshadowedProperty] = 1
    return material

  def bodySlot(self, name):
    """The body's material slot of the paint, added when it is not there yet."""
    material = self.paint(name)
    materials = self.body.data.materials
    if material.name not in materials:
      materials.append(material)
    return materials.find(material.name)

  def paintFaces(self, faces, name):
    slot = self.bodySlot(name)
    polygons = self.body.data.polygons
    for face in faces:
      polygons[int(face)].material_index = slot

  def markEdges(self, vertexPairs):
    """Marks the body's edges between the vertex pairs as ink lines."""
    mesh = self.body.data
    marks = mesh.attributes.get("freestyle_edge") or mesh.attributes.new("freestyle_edge", "BOOLEAN", "EDGE")
    ends = numpy.empty(len(mesh.edges) * 2, dtype=numpy.int32)
    mesh.edges.foreach_get("vertices", ends)
    edgeIndex = {(min(first, second), max(first, second)): index for index, (first, second) in enumerate(ends.reshape(-1, 2).tolist())}
    for first, second in vertexPairs:
      pair = (min(first, second), max(first, second))
      if pair not in edgeIndex:
        raise KeyError(f"the body has no edge between vertices {first} and {second}")
      marks.data[edgeIndex[pair]].value = True

  def coordinates(self):
    return meshData.readCoordinates(self.body.data)

  def collections(self):
    return list(self.body.users_collection)

  def carry(self, item, points):
    """Ties a thing lying on the skin to it: the item takes the skin's bone weights under each of its points and follows the skin's shape keys."""
    binding = self.skin.bind(points, self.coordinates())
    boneNames = [group.name for group in self.body.vertex_groups if group.name in self.rig.data.bones]
    for boneName, boneWeights in meshData.readWeights(self.body, boneNames).items():
      weights = binding.blend(boneWeights)
      members = numpy.nonzero(weights > 1e-4)[0]
      if len(members):
        carried = item.vertex_groups.new(name=boneName)
        for member in members:
          carried.add([int(member)], float(weights[member]), "REPLACE")
    self.followers.append((item, binding))


def follow(curve, rig, control):
  """Makes the curve's property equal to a property of the rig, without a scripted expression."""
  driver = curve.driver
  driver.type = "AVERAGE"
  variable = driver.variables.new()
  variable.name = "control"
  variable.type = "SINGLE_PROP"
  variable.targets[0].id = rig
  variable.targets[0].data_path = f'["{control}"]'
