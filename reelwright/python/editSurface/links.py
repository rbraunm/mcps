"""What was worked out from something else: keyframes that follow a motion track, a patch copied from a shot, lyric lines
placed by the song, a colour matched to another shot. Each is kept as a link: what it was made from, as it was then, and the
values that were made. When what it was made from changes, the link has gone stale: the values still stand, and are no longer
what the same operation would make now."""
import hashlib
import json
import os

from pydantic import Field

from videoEdit import sourceLibrary, sourceMotion
from videoEdit.projectFiles import changeModel, isFile, readModel
from videoEdit.strictModel import StrictModel
from videoEdit.timelineModel import loadTimeline, timelineNames

linksFileName = "links.json"
# What of a shot decides where and when something in its picture lies.
placing = ("takes", "active", "speed", "transform", "stabilize", "start", "length")


class Link(StrictModel):
  """kind is the operation; shot what it wrote to, and fields which values; inputs what it went by, each named by one key:
  shot (with the fields that matter of it), motion ([source, track]), song (one of its parts), source, or setting (placeInTheSong)."""
  kind: str
  timeline: str
  shot: int
  fields: list[str]
  inputs: list[dict]
  basis: str
  made: str


class Links(StrictModel):
  links: list[Link] = Field(default_factory=list)


def digest(value):
  return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def linksPath(folder):
  return os.path.join(folder, linksFileName)


def loadLinks(folder):
  return readModel(linksPath(folder), Links).links if isFile(linksPath(folder)) else []


def valuesOf(entry, fields):
  told = json.loads(entry.line)
  told["sound.filters"] = (told.get("sound") or {}).get("filters")
  return {field: str(entry.value(field)) if field in entry.valueNames else told.get(field) for field in fields}


def inputOf(folder, timeline, own, given):
  """What an input holds now; None for one that is gone."""
  if "shot" in given:
    entry = next((entry for entry in timeline.allEntries if entry.shot == given["shot"]), None)
    if entry is None:
      return None
    held = valuesOf(entry, given["fields"])
    # Two shots that move along together stay as they were to each other.
    return {**held, **({"start": entry.start - own.start} if "start" in held else {})}
  if "motion" in given:
    source, name = given["motion"]
    path = sourceMotion.motionPath(folder, source)
    track = readModel(path, sourceMotion.SourceMotion).tracks.get(name) if isFile(path) else None
    return None if track is None else digest(track.model_dump(mode="json"))
  if "song" in given:
    from videoEdit import songMap
    return digest(songMap.loadSong(folder).model_dump(mode="json")[given["song"]]) if isFile(songMap.songPath(folder)) else None
  if "source" in given:
    path = sourceLibrary.entryPath(folder, given["source"])
    return readModel(path, sourceLibrary.SourceEntry).measured.identity.sha256 if isFile(path) else None
  return {"placeInTheSong": str(timeline.songTimeOf(own.start))}[given["setting"]]


def basisOf(folder, timeline, own, inputs):
  return digest([inputOf(folder, timeline, own, given) for given in inputs])


def keep(folder, made):
  """Keeps the links an edit made, each (kind, timeline, shot, fields, inputs), in the place of what wrote the same values
  before."""
  if not made:
    return
  links = []
  for kind, name, shot, fields, inputs in made:
    timeline = loadTimeline(folder, name)
    own = next(entry for entry in timeline.allEntries if entry.shot == shot)
    links.append(Link(kind=kind, timeline=name, shot=shot, fields=list(fields), inputs=inputs, basis=basisOf(folder, timeline, own, inputs),
      made=digest(valuesOf(own, fields))))
  present = {name: {entry.shot for entry in loadTimeline(folder, name).allEntries} for name in timelineNames(folder)}
  isReplaced = lambda held: any(held.timeline == link.timeline and held.shot == link.shot and set(held.fields) & set(link.fields) for link in links)
  changeModel(folder, linksPath(folder), Links, lambda held: Links(links=[*(link for link in ([] if held is None else held.links)
    if not isReplaced(link) and link.shot in present.get(link.timeline, ())), *links]))


def stale(folder, timelines=None, shots=None):
  """The links that have gone stale, for an answer; of the timelines named, and of the shots named or made from them."""
  found = []
  for link in loadLinks(folder):
    if timelines is not None and link.timeline not in timelines or link.timeline not in timelineNames(folder):
      continue
    if shots is not None and not {link.shot, *(given.get("shot") for given in link.inputs)} & set(shots):
      continue
    timeline = loadTimeline(folder, link.timeline)
    own = next((entry for entry in timeline.allEntries if entry.shot == link.shot), None)
    if own is None or basisOf(folder, timeline, own, link.inputs) == link.basis:
      continue
    changedByHand = digest(valuesOf(own, link.fields)) != link.made
    found.append({"timeline": link.timeline, "shot": link.shot, "values": link.fields, "madeBy": link.kind, "from": [{name: value for name, value
      in given.items() if name != "fields"} for given in link.inputs], "note": "what it was made from has changed since; the same "
      f"operation again would make it anew" + (", and lose what was changed of it since" if changedByHand else "")})
  return found
