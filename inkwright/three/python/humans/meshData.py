import numpy


def readCoordinates(mesh):
  coordinates = numpy.empty(len(mesh.vertices) * 3)
  mesh.vertices.foreach_get("co", coordinates)
  return coordinates.reshape(-1, 3)


def writeCoordinates(mesh, coordinates):
  mesh.vertices.foreach_set("co", numpy.ascontiguousarray(coordinates).reshape(-1))
  mesh.update()


def readPolygons(mesh):
  """The corner vertex indices of the mesh's faces, which are all quads on the base mesh."""
  corners = numpy.empty(len(mesh.loops), dtype=numpy.int32)
  mesh.loops.foreach_get("vertex_index", corners)
  sizes = numpy.empty(len(mesh.polygons), dtype=numpy.int32)
  mesh.polygons.foreach_get("loop_total", sizes)
  if (sizes != 4).any():
    raise ValueError(f"mesh {mesh.name} is not all quads")
  return corners.reshape(-1, 4)


def readGroups(body):
  """Vertex indices of every vertex group of the object."""
  names = [group.name for group in body.vertex_groups]
  members = {name: [] for name in names}
  for vertex in body.data.vertices:
    for element in vertex.groups:
      members[names[element.group]].append(vertex.index)
  return {name: numpy.array(indices, dtype=numpy.int64) for name, indices in members.items()}


def readWeights(body, names):
  """Per named vertex group, each vertex's weight in it; 0 where it is not a member."""
  indexNames = {body.vertex_groups[name].index: name for name in names}
  weights = {name: numpy.zeros(len(body.data.vertices)) for name in names}
  for vertex in body.data.vertices:
    for element in vertex.groups:
      if element.group in indexNames:
        weights[indexNames[element.group]][vertex.index] = element.weight
  return weights
