"""Finding what there is for a task: every registered function and every tool, by the words of a request."""
import math
import re

from editSurface.registry import areas, kinds, registered
from videoEdit.projectFiles import ProjectError

askedBy = {"operation": "edit: operations", "view": "pictures: requests", "reading": "inspect: requests"}
discriminators = {"operation": "op", "view": "view", "reading": "reading"}
idle = frozenset("a an and are as at be by do for from how i in into is it my of on or our out over so some that the their them then this to under up use "
  "want we what when with without make made".split())


def stems(text):
  """The words of a text in the form they are compared by: camelCase parted, endings off."""
  words = re.findall(r"[a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text).lower())
  return [re.sub(r"(ing|ers?|ed|es|s|e)$", "", word) if len(word) > 4 else word for word in words]


def everything():
  return [found for kind in kinds for found in registered[kind].values()]


def told(found):
  return {"kind": found.kind, "ask": f"{askedBy[found.kind]} [{{\"{discriminators[found.kind]}\": \"{found.name}\", ...}}]", "signature": found.signature,
    "says": " ".join(found.function.__doc__.split())}


def discover(tools, words, name, area, limit):
  if (words is not None) + (name is not None) + (area is not None) > 1:
    raise ProjectError("discover takes words, a name or an area, one of them")
  if name is not None:
    answers = {}
    for one in (part.strip() for part in name.split(",")):
      found = [entry for entry in everything() if entry.name == one]
      if one in tools:
        answers[one] = {"kind": "tool", "says": tools[one]}
      elif not found:
        near = [entry.name for entry in search(one, 5)]
        raise ProjectError(f"nothing is named {one!r:.80}" + (f"; near it: {near}" if near else ""))
      else:
        answers[one] = told(found[0]) if len(found) == 1 else [told(entry) for entry in found]
    return answers
  if area is not None:
    if area not in areas:
      raise ProjectError(f"the areas are {areas}")
    return {kind: {entry.name: entry.purpose for entry in registered[kind].values() if entry.area == area} for kind in kinds}
  if words is None:
    return {"areas": {name: {"holds": what, **{f"{kind}s": [entry.name for entry in registered[kind].values() if entry.area == name] for kind in kinds}}
      for name, what in areas.items()}, "tools": sorted(tools)}
  wanted = rarity([word for word in stems(words) if word not in idle])
  found = search(words, limit)
  matching = sorted(((score(wanted, stems(tool), stems(tool), stems(says)), tool) for tool, says in tools.items()), reverse=True)
  return {"found": [{"kind": entry.kind, "purpose": entry.purpose, "signature": entry.signature} for entry in found],
    "tools": [tool for points, tool in matching if points >= 5][:4],
    **({} if found else {"note": "nothing fits these words; discover without arguments tells the areas and all there is in them"})}


def rarity(wanted):
  """How much each word of a request tells: little where half of all there is speaks of it."""
  texts = [stems(entry.name) + stems(entry.words) + stems(entry.function.__doc__) for entry in everything()]
  return {word: math.log(1 + len(texts) / (1 + sum(word in text for text in texts))) for word in wanted}


def score(wanted, name, words, says):
  return sum(weight * (4 * (word in name) + 3 * (word in words) + (word in says)) for word, weight in wanted.items())


def search(text, limit):
  wanted = rarity([word for word in stems(text) if word not in idle])
  rated = [(score(wanted, stems(entry.name), stems(entry.words), stems(entry.function.__doc__)), entry) for entry in everything()]
  best = max((points for points, _ in rated), default=0)
  return [entry for points, entry in sorted(rated, key=lambda pair: -pair[0]) if points and points * 3 >= best][:limit]
