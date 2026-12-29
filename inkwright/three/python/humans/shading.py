import numpy
from . import sliders


def smoothNormals(figure):
  """Evens the head's normals out over a few edges, so the one hard shadow edge runs in large sure shapes instead of following every small bump."""
  rounds = int(round(figure.who.sliders["shadeSmooth"]))
  mesh = figure.body.data
  count = len(mesh.vertices)
  normals = numpy.empty(count * 3)
  mesh.vertices.foreach_get("normal", normals)
  normals = normals.reshape(-1, 3)
  edges = numpy.array(sorted(figure.topology.edgeFaces), dtype=numpy.int64)
  frame = sliders.FaceFrame(figure.shape)
  share = numpy.clip(frame.head * 1.5, 0.0, 1.0)[:, None]
  smoothed = normals.copy()
  for _ in range(rounds):
    gathered = smoothed.copy()
    numpy.add.at(gathered, edges[:, 0], smoothed[edges[:, 1]])
    numpy.add.at(gathered, edges[:, 1], smoothed[edges[:, 0]])
    lengths = numpy.linalg.norm(gathered, axis=1)[:, None]
    smoothed = numpy.where(lengths > 1e-9, gathered / numpy.maximum(lengths, 1e-9), smoothed)
  blended = normals * (1.0 - share) + smoothed * share
  blended /= numpy.linalg.norm(blended, axis=1)[:, None]
  mesh.normals_split_custom_set_from_vertices(blended.tolist())


shadowPlanes = {
  "shadeUnderBrow": [((1.0, 0.75, 0.42), (0.95, 1.2, 0.26))],
  "shadeNoseSide": [((0.42, 0.95, -0.75), (0.2, 0.9, 0.8))],
  "shadeCheek": [((1.55, -0.1, -1.9), (0.5, 1.1, 0.75))],
  "shadeUnderLip": [((0.0, 0.9, -3.0), (0.55, 0.8, 0.14))],
  "shadeUnderNose": [((0.0, 1.1, -1.95), (0.45, 0.6, 0.12))],
}


def shadowShapes(figure):
  """Designed shadow planes of the face as the vertex attribute shadeBias the picture adds to the light."""
  frame = sliders.FaceFrame(figure.shape)
  bias = numpy.zeros(len(figure.shape.coordinates))
  for name, places in shadowPlanes.items():
    depth = figure.who.sliders[name]
    for place, radius in places:
      for across in ({place[0], -place[0]}):
        bias -= depth * frame.around((across, place[1], place[2]), radius)
  mesh = figure.body.data
  attribute = mesh.attributes.get("shadeBias") or mesh.attributes.new("shadeBias", "FLOAT", "POINT")
  attribute.data.foreach_set("value", numpy.clip(bias, -1.0, 1.0))
