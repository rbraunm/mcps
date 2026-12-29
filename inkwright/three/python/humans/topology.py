import collections
import numpy
from mathutils import kdtree

leftLidSeed = (6784, 6790)
leftMouthCorner = (7188, 7189)


class Topology:
  """Edge loops and neighbourhoods of the base mesh's skin; the same for every person, so features are found by walking from known vertices."""

  def __init__(self, polygons, skinVertices, baseCoordinates):
    skin = numpy.zeros(len(baseCoordinates), dtype=bool)
    skin[skinVertices] = True
    self.faceIndices = numpy.nonzero(skin[polygons].all(axis=1))[0]
    self.polygons = polygons[self.faceIndices]
    self.edgeFaces = collections.defaultdict(list)
    self.vertexEdges = collections.defaultdict(set)
    self.neighbours = collections.defaultdict(set)
    for face, polygon in enumerate(self.polygons.tolist()):
      for corner in range(4):
        edge = edgeKey(polygon[corner], polygon[(corner + 1) % 4])
        self.edgeFaces[edge].append(face)
        for vertex in edge:
          self.vertexEdges[vertex].add(edge)
        self.neighbours[edge[0]].add(edge[1])
        self.neighbours[edge[1]].add(edge[0])
    tree = kdtree.KDTree(len(baseCoordinates))
    for index, point in enumerate(baseCoordinates.tolist()):
      tree.insert(point, index)
    tree.balance()
    self.mirror = numpy.empty(len(baseCoordinates), dtype=numpy.int64)
    for index, point in enumerate(baseCoordinates.tolist()):
      _, twin, distance = tree.find((-point[0], point[1], point[2]))
      if distance > 1e-4:
        raise ValueError(f"base mesh vertex {index} has no mirror twin")
      self.mirror[index] = twin

  def loop(self, first, second):
    """The closed edge loop that runs through the edge from first to second."""
    loop = [first, second]
    while True:
      previous, current = loop[-2], loop[-1]
      if len(self.vertexEdges[current]) != 4:
        raise ValueError(f"the edge loop from {first} to {second} ends at vertex {current}")
      behind = set(self.edgeFaces[edgeKey(previous, current)])
      onward = [edge for edge in self.vertexEdges[current] if not behind & set(self.edgeFaces[edge])]
      if len(onward) != 1:
        raise ValueError(f"the edge loop from {first} to {second} cannot pass vertex {current}")
      following = onward[0][0] if onward[0][1] == current else onward[0][1]
      if following == first:
        return loop
      loop.append(following)

  def enclosed(self, loop):
    """Skin faces behind a closed edge loop: the smaller of the two parts it divides the skin into."""
    border = {edgeKey(vertex, loop[(index + 1) % len(loop)]) for index, vertex in enumerate(loop)}
    parts = []
    for seed in self.edgeFaces[next(iter(border))]:
      part = {seed}
      frontier = [seed]
      while frontier and len(part) < len(self.polygons) // 2:
        polygon = self.polygons[frontier.pop()].tolist()
        for corner in range(4):
          edge = edgeKey(polygon[corner], polygon[(corner + 1) % 4])
          if edge in border:
            continue
          for neighbour in self.edgeFaces[edge]:
            if neighbour not in part:
              part.add(neighbour)
              frontier.append(neighbour)
      parts.append(part)
    inside = min(parts, key=len)
    if len(inside) >= len(self.polygons) // 2:
      raise ValueError(f"the edge loop through vertex {loop[0]} does not close anything off")
    return sorted(inside)

  def mirrored(self, vertices):
    return [int(self.mirror[vertex]) for vertex in vertices]

  def lidMargin(self, side):
    margin = self.loop(*leftLidSeed)
    return margin if side == "L" else self.mirrored(margin)

  def mouthRim(self):
    return self.loop(*leftMouthCorner)


def edgeKey(first, second):
  return (first, second) if first < second else (second, first)
