"""Looking: the views one call asks for, within its budget, with a note of what they showed; and a check whose findings are
sorted by whether anything is to be done about them."""
import dataclasses

import cv2
import numpy

from editSurface import findings, seen
from editSurface.registry import called, find, plain
from videoEdit import timelineChecks
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import loadTimeline

# The longest side of a picture as an answer carries it: more is scaled down before it is seen.
longestSide = 1980


@dataclasses.dataclass
class Budget:
  mostPictures: int = 6
  mostPixels: int = 6000000


def inShort(told):
  """What a view says beside its picture: its tiles by their frames alone, whose labels the picture carries."""
  short = {name: value for name, value in told.items() if name not in ("tiles", "tileWidth", "tileHeight", "width", "height") and value not in ([], None)}
  tiles = told.get("tiles")
  if tiles and all("frame" in tile for tile in tiles):
    short["frames"] = [tile["frame"] for tile in tiles]
  elif tiles:
    short["tiles"] = tiles
  return {name: apart(value) for name, value in short.items()}


def apart(members):
  """A list of like things as what is the same of all of them, told once, and what differs of each."""
  if not isinstance(members, list) or len(members) < 3 or not all(isinstance(member, dict) for member in members):
    return members
  same = {name: value for name, value in members[0].items() if all(name in member and member[name] == value for member in members)}
  return members if len(same) < 2 else {"allAlike": same, "each": [{name: value for name, value in member.items() if name not in same} for member in members]}


def pictures(project, timeline, requests, budget):
  """{views: what each says, shown: the pictures as PNG}, up to the budget."""
  if not requests:
    raise ProjectError("name one or more views: [{\"view\": \"sheet\", \"track\": \"V1\"}]")
  views, shown, left = [], [], budget.mostPixels
  for place, asked in enumerate(requests):
    if not isinstance(asked, dict) or not isinstance(asked.get("view"), str):
      raise ProjectError(f"a request is {{\"view\": its name, ...its arguments}}, got {asked!r:.100}")
    if len(shown) >= budget.mostPictures or left <= 0:
      return {"views": views, "shown": shown, "notShown": {"requests": requests[place:], "why": f"the budget of {budget.mostPictures} pictures and "
        f"{budget.mostPixels} pixels is used up; ask for them again"}}
    given = {name: value for name, value in asked.items() if name != "view"}
    onTimeline = given.get("timeline", timeline)
    told = called("view", asked["view"], project, given, timeline)
    files = told.pop("files", None) or [told["file"]]
    for file in files:
      data, size = asSeen(file)
      shown.append(data)
      left -= size[0] * size[1]
    if "timeline" in find("view", asked["view"]).model.model_fields:
      seen.note(project, onTimeline, asked["view"], told)
    views.append({"view": asked["view"], "picture": len(shown) if len(files) == 1 else [len(shown) - len(files) + 1, len(shown)], **inShort(plain(told))})
  return {"views": views, "shown": shown}


def asSeen(file):
  """(a picture as PNG, its size), no longer on a side than what is seen of one."""
  pixels = cv2.imdecode(numpy.fromfile(file, dtype=numpy.uint8), cv2.IMREAD_UNCHANGED)
  height, width = pixels.shape[:2]
  if max(width, height) > longestSide:
    scale = longestSide / max(width, height)
    pixels = cv2.resize(pixels, (max(1, round(width * scale)), max(1, round(height * scale))), interpolation=cv2.INTER_AREA)
  return cv2.imencode(".png", pixels)[1].tobytes(), pixels.shape[1::-1]


def checked(project, timeline, firstFrame, lastFrame, only, sinceEdit):
  cut = loadTimeline(project.folder, timeline)
  end = None if lastFrame is None else lastFrame + 1
  if only is not None:
    found = timelineChecks.checkTimeline(project, cut, firstFrame, end)
    unknown = [name for name in only if name not in found]
    if unknown:
      raise ProjectError(f"a check has no part named {unknown}; its parts are {list(found)}")
    return {name: value for name, value in found.items() if name in (*only, *timelineChecks.extent)}
  return findings.sortedFindings(project, timeline, cut, firstFrame, end, sinceEdit)
