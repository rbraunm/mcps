import numpy


class Shape:
  """Vertex coordinates of the shared base mesh on their way to a person, with the mesh's named vertex sets."""

  def __init__(self, coordinates, groups, polygons):
    self.coordinates = coordinates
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


def mirrored(point):
  return numpy.array([-point[0], point[1], point[2]])


def displace(weights, offset):
  step = weights[:, None] * numpy.asarray(offset, dtype=float)
  return lambda coordinates: coordinates + step


def scaleAbout(weights, pivot, factors):
  pivot = numpy.asarray(pivot, dtype=float)
  gain = weights[:, None] * (numpy.asarray(factors, dtype=float) - 1.0)
  return lambda coordinates: coordinates + (coordinates - pivot) * gain


def scaleUniform(factor):
  return lambda coordinates: coordinates * factor
