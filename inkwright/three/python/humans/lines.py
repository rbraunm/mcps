import heapq
import numpy
from . import sliders
from .shape import Shape


def mouth(figure):
  """The closed mouth as one ink line: the upper lip's edge where the lips meet."""
  coordinates = figure.coordinates()
  rim = figure.topology.mouthRim()
  rimCoordinates = coordinates[rim]
  left = rimCoordinates[rimCoordinates[:, 0].argmax()]
  right = rimCoordinates[rimCoordinates[:, 0].argmin()]
  marked = []
  for index, vertex in enumerate(rim):
    following = rim[(index + 1) % len(rim)]
    middle = (coordinates[vertex] + coordinates[following]) / 2.0
    cornerHeight = right[2] + (left[2] - right[2]) * (middle[0] - right[0]) / (left[0] - right[0])
    if middle[2] >= cornerHeight:
      marked.append((vertex, following))
  figure.markEdges(marked)


creasePaths = {
  "forehead": [[(-1.4, 1.2), (-0.7, 1.32), (0.0, 1.28), (0.7, 1.32), (1.4, 1.2)], [(-1.2, 1.72), (0.0, 1.8), (1.2, 1.72)], [(-0.9, 2.2), (0.0, 2.27), (0.9, 2.2)]],
  "furrow": [[(0.2, 0.5), (0.24, 0.95)], [(-0.2, 0.5), (-0.24, 0.95)]],
  "crowsFeet": [[(1.62, 0.05), (2.05, 0.28)], [(1.64, -0.02), (2.12, -0.06)], [(1.6, -0.1), (2.0, -0.34)]],
  "underEye": [[(0.5, -0.4), (1.0, -0.52), (1.5, -0.4)]],
  "nasolabial": [[(0.62, -1.5), (0.95, -2.15), (1.08, -2.75)]],
  "cheek": [[(1.55, -1.2), (1.65, -1.9), (1.5, -2.7)], [(1.9, -1.0), (1.98, -1.7)]],
  "mouthCorner": [[(0.88, -2.55), (0.98, -2.95)]],
}
sidedCreases = ("crowsFeet", "underEye", "nasolabial", "cheek", "mouthCorner")
strayCost = 8.0


def creases(figure):
  """Lines of age and character as ink lines: each drawn path, given in face units on the unshaped head, becomes the chain of skin edges that runs closest to it."""
  shape = figure.shape
  unshaped = Shape(shape.start, shape.groups, shape.polygons)
  frame = sliders.FaceFrame(unshaped)
  flat = (unshaped.coordinates[:, [0, 2]] - frame.origin[[0, 2]]) / frame.unit
  depth = (frame.origin[1] - unshaped.coordinates[:, 1]) / frame.unit
  front = [vertex for vertex in figure.topology.neighbours if frame.head[vertex] > 0.5 and depth[vertex] > -2.6]
  isFront = numpy.zeros(len(flat), dtype=bool)
  isFront[front] = True
  front = numpy.array(front)
  marked = []
  for name, count in figure.who.lines.items():
    if name not in creasePaths:
      raise KeyError(f"{figure.who.name}: no line {name!r} can be drawn; the lines are {sorted(creasePaths)}")
    for path in creasePaths[name][:int(count)]:
      for mirror in ((1.0, -1.0) if name in sidedCreases else (1.0,)):
        points = numpy.array(path) * (mirror, 1.0)
        ends = []
        for point in (points[0], points[-1]):
          near = front[numpy.linalg.norm(flat[front] - point, axis=1) < 0.25]
          if not len(near):
            raise ValueError(f"the line {name} starts off the face at {tuple(point)}")
          ends.append(int(near[depth[near].argmax()]))
        marked += edgePath(figure.topology, unshaped.coordinates, flat, isFront, points, ends[0], ends[1], frame.unit)
  figure.markEdges(marked)


def edgePath(topology, coordinates, flat, allowed, points, start, goal, unit):
  """The chain of edges from start to goal that is short and keeps to the drawn path."""
  best = {start: 0.0}
  cameFrom = {}
  queue = [(0.0, start)]
  while queue:
    cost, vertex = heapq.heappop(queue)
    if vertex == goal:
      break
    if cost > best[vertex]:
      continue
    for neighbour in topology.neighbours[vertex]:
      if not allowed[neighbour]:
        continue
      middle = (flat[vertex] + flat[neighbour]) / 2.0
      stray = min(distanceToSegment(middle, points[index], points[index + 1]) for index in range(len(points) - 1))
      step = cost + numpy.linalg.norm(coordinates[neighbour] - coordinates[vertex]) / unit * (1.0 + strayCost * stray)
      if step < best.get(neighbour, numpy.inf):
        best[neighbour] = step
        cameFrom[neighbour] = vertex
        heapq.heappush(queue, (step, neighbour))
  if goal not in cameFrom and goal != start:
    raise ValueError("no chain of skin edges joins the ends of a drawn line")
  chain = []
  vertex = goal
  while vertex != start:
    chain.append((cameFrom[vertex], vertex))
    vertex = cameFrom[vertex]
  return chain


def distanceToSegment(point, first, second):
  along = second - first
  share = numpy.clip((point - first) @ along / (along @ along), 0.0, 1.0)
  return float(numpy.linalg.norm(point - (first + along * share)))
