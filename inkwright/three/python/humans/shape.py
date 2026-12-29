import numpy


class Shape:
  """Vertex coordinates of the shared base mesh on their way to a person, with the mesh's named vertex sets."""

  def __init__(self, coordinates, groups, polygons):
    self.coordinates = coordinates
    self.start = coordinates.copy()
    self.finish = []
    self.groups = groups
    self.polygons = polygons
    self.operations = []

  def center(self, group):
    if group not in self.groups:
      raise KeyError(f"the base mesh has no vertex group {group!r}")
    return self.coordinates[self.groups[group]].mean(axis=0)

  def apply(self, operation):
    self.coordinates = operation(self.coordinates)
    self.operations.append(operation)

  def replay(self, coordinates):
    for operation in self.operations:
      coordinates = operation(coordinates)
    return coordinates


def smoothStep(low, high, values):
  ramp = numpy.clip((values - low) / (high - low), 0.0, 1.0)
  return ramp * ramp * (3.0 - 2.0 * ramp)


def bell(coordinates, center, radius):
  """1 at the center, falling off smoothly; radius may differ per axis."""
  scaled = (coordinates - center) / numpy.asarray(radius, dtype=float)
  return numpy.exp(-(scaled * scaled).sum(axis=1))


def scaleUniform(factor):
  return lambda coordinates: coordinates * factor
