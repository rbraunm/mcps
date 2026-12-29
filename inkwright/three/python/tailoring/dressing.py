from . import bodyForm
from . import cloth
from . import coat
from . import figurine
from . import fittings
from . import footwear
from . import garments
from . import grown
from . import simulation


def dress(rig, costumeData):
  """Puts a costume on a person, replacing whatever an earlier dressing put there."""
  garments.undress(rig)
  form = bodyForm.BodyForm(rig)
  paintColors = costumeData["paints"]
  colliders = cloth.collidersOf(rig)
  cloth.bodyCollider(form, rig, costumeData["collider"])
  hidden = set()
  patterns = {}
  belts = {}
  for garmentData in costumeData["garments"]:
    kind = garmentData["kind"]
    if kind == "grown":
      garment, covered = grown.grow(form, rig, garmentData, paintColors)
      hidden |= covered
    elif kind == "boots":
      hidden |= footwear.boots(form, rig, garmentData, paintColors)
    elif kind == "coat":
      pattern, covered = coat.cutCoat(form, rig, garmentData, paintColors, colliders)
      patterns[garmentData["name"]] = pattern
      hidden |= covered
    elif kind == "standCollar":
      fittings.standCollar(form, rig, garmentData, patterns[garmentData["on"]], paintColors)
    elif kind == "fallCollar":
      fittings.fallCollar(form, rig, garmentData, patterns[garmentData["on"]], paintColors)
    elif kind == "belt":
      belts[garmentData["name"]] = fittings.belt(form, rig, garmentData, paintColors)
    elif kind == "figurine":
      figurine.figurine(rig, garmentData, belts[garmentData["on"]], paintColors)
    else:
      raise ValueError(f"{garmentData['name']}: there is no kind of garment {kind!r}")
  garments.hideSkin(rig, hidden)
  simulation.settle(rig, costumeData["settleFrames"])
