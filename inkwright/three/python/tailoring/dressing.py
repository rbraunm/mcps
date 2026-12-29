from . import bodyForm
from . import cloth
from . import coat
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
  for garmentData in costumeData["garments"]:
    kind = garmentData["kind"]
    if kind == "grown":
      garment, covered = grown.grow(form, rig, garmentData, paintColors)
      hidden |= covered
    elif kind == "coat":
      coat.cutCoat(form, rig, garmentData, paintColors, colliders)
    else:
      raise ValueError(f"{garmentData['name']}: there is no kind of garment {kind!r}")
  garments.hideSkin(rig, hidden)
  simulation.settle(rig, costumeData["settleFrames"])
