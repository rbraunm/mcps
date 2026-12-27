"""A shot and a track as the timeline file holds them when nothing is keyframed, blended or transformed, and as
results describe them."""


transformNames = ("positionX", "positionY", "scale", "rotation", "anchorX", "anchorY", "cropLeft", "cropTop",
  "cropRight", "cropBottom")
noTransform = {name: "1" if name == "scale" else "0" for name in transformNames}
plainLook = {"blur": "0", "sharpen": "0", "glow": None, "grain": None, "vignette": None, "key": None, "clean": None}
plainShot = {"inBetweens": "none", "opacity": "1", "blend": None, "light": None, "transform": noTransform, "transition": None, "masks": [],
  "colour": {"grade": None, "exposure": "0", "contrast": "1", "saturation": "1", "warmth": "0", "tint": "0", "hue": "0",
    "vibrance": "0", "highlights": "0", "shadows": "0", "curves": None, "wheels": None, "ranges": [], "lut": None},
  "look": plainLook, "sound": None, "reframes": [], "stabilize": None}
plainTrack = {"opacity": "1", "blend": "normal", "light": None, "colour": plainShot["colour"], "look": plainLook, "gain": "0"}
# What a timeline file holds of its sound when it has none beyond the song.
plainMix = {"soundTracks": [], "songGain": "0", "ducking": None, "loudness": None, "outputs": []}
# What an edit's result says of a shot's layer when it is plain.
describedPlain = {"inBetweens": "none", "blend": None, "opacity": "1", "transition": None,
  **{name: "1" if name == "scale" else "0" for name in transformNames}}


def describedTrack(name):
  return {"name": name, "opacity": "1", "blend": "normal"}
