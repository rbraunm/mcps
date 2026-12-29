from locks.cameraNodes import CameraNodes

modifierName = "small"
paintAttribute = "smallPaint"
shiftAttribute = "partShift"
# Below this share of the picture's height the head shows no dark sides on its locks.
smallShare = 0.16


def simplify(hair, centre, height, paintNames):
  """Where the head is small in the active camera, faces whose smallPaint names a paint (its slot, from 1) take that paint, so that only the big shapes stay."""
  nodes = CameraNodes(hair, modifierName)
  lens = nodes.node("GeometryNodeCameraInfo", {"Camera": nodes.camera}).outputs
  distance = nodes.node("ShaderNodeVectorMath", {0: nodes.place, 1: tuple(centre)}, operation="DISTANCE").outputs["Value"]
  away = nodes.node("GeometryNodeSwitch", {"Switch": lens["Is Orthographic"], "False": distance, "True": 1.0}, input_type="FLOAT").outputs[0]
  magnified = nodes.node("FunctionNodeSeparateMatrix", {0: lens["Projection Matrix"]}).outputs["Column 2 Row 2"]
  share = nodes.math("DIVIDE", nodes.math("MULTIPLY", magnified, height / 2.0), away)
  chosen = nodes.math("MULTIPLY", nodes.attribute(paintAttribute), nodes.math("LESS_THAN", share, smallShare))
  shown = nodes.source
  for index, _ in enumerate(paintNames):
    takes = nodes.math("COMPARE", chosen, index + 1.0, 0.1)
    painted = nodes.node("GeometryNodeSetMaterial", {"Geometry": shown, "Selection": takes, "Material": hair.data.materials[index]}).outputs[0]
    shown = nodes.node("GeometryNodeStoreNamedAttribute", {"Geometry": painted, "Selection": takes, "Name": shiftAttribute, "Value": 0.0}, data_type="FLOAT", domain="FACE").outputs[0]
  nodes.finish(hair, shown, modifierName)
