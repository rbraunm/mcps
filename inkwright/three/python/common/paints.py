import re
import bpy

normalMapProperty = "normalMap"
planeMapProperty = "planeMap"
normalMapUVProperty = "normalMapUV"
skullAxisAttributes = ("skullAcross", "skullUp", "skullOut")
deepProperty = "deep"
duskProperty = "dusk"
toneMapProperty = "toneMap"
bandMapProperty = "bandMap"
farProperty = "far"
unshadowedProperty = "unshadowed"
contourProperty = "contour"
hexColor = re.compile(r"#[0-9a-fA-F]{6}")


def paintMaterial(owner, name, lit, shade):
  """The material paint.<owner>.<name>; lit and shade are sRGB hex strings the picture package reads."""
  for color in (lit, shade):
    if not hexColor.fullmatch(color):
      raise ValueError(f"paint {owner}.{name}: {color!r} is not a colour like #7a1420")
  materialName = f"paint.{owner}.{name}"
  material = bpy.data.materials.get(materialName) or bpy.data.materials.new(materialName)
  material["lit"] = lit
  material["shade"] = shade
  material.diffuse_color = (*linearFromHex(lit), 1.0)
  return material


def linearFromHex(color):
  channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
  return tuple(channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4 for channel in channels)
