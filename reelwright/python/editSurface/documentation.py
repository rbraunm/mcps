"""Writes the README's lists of operations, views and readings from the registry: python -m editSurface.documentation"""
import os

import editSurface
from editSurface.registry import areas, registered

readme = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "README.md")
marks = "<!-- from the registry -->", "<!-- end of what is from the registry -->"
titles = {"operation": "Operations of `edit`", "view": "Views of `pictures`", "reading": "Readings of `inspect`"}


def lists():
  lines = []
  for kind, title in titles.items():
    lines += [f"### {title}", ""]
    for area, holds in areas.items():
      members = [entry for entry in registered[kind].values() if entry.area == area]
      if members:
        lines += [f"**{area}** ({holds})", "", *(f"- `{entry.name}`: {entry.purpose[0].lower()}{entry.purpose[1:]}" for entry in members), ""]
  return "\n".join(lines)


def write():
  editSurface.load()
  with open(readme, encoding="utf-8") as held:
    text = held.read()
  before, rest = text.split(marks[0])
  _, after = rest.split(marks[1])
  with open(readme, "w", encoding="utf-8", newline="\n") as held:
    held.write(f"{before}{marks[0]}\n\n{lists()}\n{marks[1]}{after}")


if __name__ == "__main__":
  write()
