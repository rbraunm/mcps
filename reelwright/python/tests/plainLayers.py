"""A shot and a track as the timeline file holds them when nothing is keyframed, blended or transformed, and as
results describe them."""


def unmoved(value):
  """A keyframed value that never changes, as the file holds it."""
  return [{"frame": 0, "value": value, "interpolation": "linear", "bezier": None}]


transformNames = ("positionX", "positionY", "scale", "rotation", "anchorX", "anchorY", "cropLeft", "cropTop",
  "cropRight", "cropBottom")
noTransform = {name: unmoved("1" if name == "scale" else "0") for name in transformNames}
plainShot = {"opacity": unmoved("1"), "blend": None, "transform": noTransform}
plainTrack = {"opacity": unmoved("1"), "blend": "normal"}
# What an edit's result says of a shot's layer when it is plain.
describedPlain = {"blend": None, "opacity": "1", **{name: "1" if name == "scale" else "0" for name in transformNames}}


def describedTrack(name):
  return {"name": name, "opacity": "1", "blend": "normal"}
