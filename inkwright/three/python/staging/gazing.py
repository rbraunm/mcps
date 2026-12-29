"""Where a person's eyes look: toward a point, but no further from the head's own front than eyes turn before the iris leaves the opening."""
import math

import bpy
from mathutils import Vector

turnLimits = {"side": 18.0, "up": 0.0, "down": 14.0}
gazeDistance = 2.0


def keyGaze(scene, rig, frame, point):
  """Keys the point the eyes follow on a frame, for the head as it is posed there."""
  scene.frame_set(frame)
  head = rig.data.bones["head"]
  moved = rig.matrix_world @ rig.pose.bones["head"].matrix @ head.matrix_local.inverted()
  eyes = (rig.data.bones["eye.L"].head_local + rig.data.bones["eye.R"].head_local) / 2.0
  toward = moved.inverted() @ point - eyes
  side = math.degrees(math.atan2(toward.x, -toward.y))
  rise = math.degrees(math.atan2(toward.z, math.hypot(toward.x, toward.y)))
  side = math.radians(min(max(side, -turnLimits["side"]), turnLimits["side"]))
  rise = math.radians(min(max(rise, -turnLimits["down"]), turnLimits["up"]))
  direction = Vector((math.sin(side) * math.cos(rise), -math.cos(side) * math.cos(rise), math.sin(rise)))
  gaze = bpy.data.objects[rig.name.removesuffix(".rig") + ".gaze"]
  gaze.location = (rig.matrix_world @ gaze.matrix_parent_inverse).inverted() @ (moved @ (eyes + direction * gazeDistance))
  gaze.keyframe_insert("location", frame=frame)
