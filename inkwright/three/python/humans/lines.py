import numpy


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
