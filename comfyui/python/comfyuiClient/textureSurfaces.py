"""What each texture surface is generated and finished to. References are EQ's own medians, measured with
textureOperations on zonewright's measured catalog (README, Texture targets): EQG ground (150 textures, brightness the
effective 0.25 of the texture survey), EQG walls (394), EQG roofs (17), and trims of both eras (44)."""

framingBase = "seamless tileable game texture, flat even diffuse lighting, no perspective, "
negativeBase = ("seams, border, frame, text, watermark, perspective, vanishing point, horizon, uneven lighting, gradient, "
  "vignette, cast shadows, specular highlights")
surfaces = {
  "ground": {
    "tiling": "both",
    "prefix": "seamless tileable game texture, orthographic top-down view, flat even diffuse lighting, uniform fine "
      "detail, ",
    "negativePrompt": f"{negativeBase}, large objects, single focal object",
    "reference": {"brightness": 0.25, "contrast": 0.058, "saturation": 0.297, "largeScaleStd": 0.01,
      "medianFrequency": 29.6, "octaveShares": [0.013, 0.043, 0.095, 0.136, 0.176, 0.232, 0.222, 0.023]},
  },
  "wall": {
    "tiling": "both",
    "prefix": f"{framingBase}straight-on front elevation of a flat wall surface, ",
    "negativePrompt": f"{negativeBase}, windows, doors, people, plants, sky, ground, roof",
    "reference": {"brightness": 0.334, "contrast": 0.079, "saturation": 0.272, "largeScaleStd": 0.0187,
      "medianFrequency": 21.2, "octaveShares": [0.032, 0.064, 0.107, 0.141, 0.177, 0.189, 0.162, 0.014]},
  },
  "roof": {
    "tiling": "both",
    "prefix": f"{framingBase}straight-on view of a roof covering laid in even horizontal rows, ",
    "negativePrompt": f"{negativeBase}, sky, chimney, gutter, walls, windows",
    "reference": {"brightness": 0.276, "contrast": 0.092, "saturation": 0.302, "largeScaleStd": 0.0138,
      "medianFrequency": 17.0, "octaveShares": [0.017, 0.028, 0.107, 0.238, 0.211, 0.183, 0.111, 0.01]},
  },
  "trim": {
    "tiling": "horizontal",
    "prefix": "seamless horizontal game texture strip, straight-on front elevation of an architectural band running "
      "left to right, flat even diffuse lighting, no perspective, ",
    "negativePrompt": f"{negativeBase}, sky, walls, windows, people",
    "reference": {"brightness": 0.281, "contrast": 0.113, "saturation": 0.136, "largeScaleStd": 0.0395,
      "medianFrequency": 11.8, "octaveShares": [0.068, 0.072, 0.129, 0.173, 0.174, 0.112, 0.068, 0.001]},
  },
}
# The owner set ground's contrast and large-scale ceiling from the texture survey's EQG ground (0.062-0.075, 0.010-0.018).
groundTargets = {"contrast": 0.07, "largeScaleStd": 0.014}
targetNames = ("brightness", "contrast", "saturation", "largeScaleStd")


def defaultTargets(surface):
  """The targets finishTexture uses without a guide: the surface's EQ medians, apart from brightness, which is the
  material's."""
  reference = surfaces[surface]["reference"]
  defaults = {name: reference[name] for name in ("contrast", "saturation", "largeScaleStd")}
  return defaults | groundTargets if surface == "ground" else defaults
