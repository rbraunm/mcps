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
  skin: object
  followers: list

  def paint(self, name):
    if name not in self.who.paints:
      raise KeyError(f"{self.who.name} has no paint {name!r}")
    colors = self.who.paints[name]
    return paints.paintMaterial(self.who.name, name, colors["lit"], colors["shade"])

  def bodySlot(self, name):
    """The body's material slot of the paint, added when it is not there yet."""
    material = self.paint(name)
    materials = self.body.data.materials
    if material.name not in materials:
      materials.append(material)
    return materials.find(material.name)

  def paintFaces(self, faces, name):
    slot = self.bodySlot(name)
    indices = numpy.empty(len(self.body.data.polygons), dtype=numpy.int32)
    self.body.data.polygons.foreach_get("material_index", indices)
    indices[faces] = slot
    self.body.data.polygons.foreach_set("material_index", indices)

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
