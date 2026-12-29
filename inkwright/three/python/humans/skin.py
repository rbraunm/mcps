from common import paints


def paint(person, body):
  if "skin" not in person.paints:
    raise KeyError(f"{person.name} has no skin paint")
  skin = person.paints["skin"]
  body.data.materials.append(paints.paintMaterial(person.name, "skin", skin["lit"], skin["shade"]))
