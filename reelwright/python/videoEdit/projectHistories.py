"""The history of every project this process works on: one opened history a folder (projectHistory), which every edit of a
project is an entry of, and the check a state has to pass that is taken from it."""
import atexit
import contextlib
import contextvars
import json
import logging
import os
import threading

from projectHistory import Depended, History, Project

patterns = ("reelwright.json", "song.json", "grades.json", "textStyles.json", "timelines/*.json", "sources/*.json", "motion/*.json",
  "links.json", "brief.json")
# The fields by which the members of a list are known, whichever a list's members all have.
identityFields = ("shot", "name", "output", "frame", "id")
log = logging.getLogger("reelwright")
histories = {}
guard = threading.Lock()
isProven = contextvars.ContextVar("isProven", default=False)


@contextlib.contextmanager
def proven():
  """For an edit whose result its own rules have already been held to."""
  token = isProven.set(True)
  try:
    yield
  finally:
    isProven.reset(token)


def historyOf(folder):
  with guard:
    if folder not in histories:
      histories[folder] = History(Project(folder, patterns, "reelwright", written, identityFields, check))
    return histories[folder]


def close(folder):
  """Lets go of a project: what its journal still holds goes into git."""
  with guard:
    history = histories.pop(folder, None)
  if history is not None:
    history.close()


@atexit.register
def closeAll():
  for folder in list(histories):
    close(folder)


def written(value):
  """A project file's bytes from its value, as the history has it after taking something back."""
  from videoEdit.timelineModel import Timeline
  if "tracks" in value and "frameRate" in value:
    return Timeline.read(json.dumps(value), None).written().encode("utf-8")
  return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def check(changes, standing):
  """Stops an edit after which a timeline would name something the project has not: a source, a grade, a text style or
  another timeline."""
  if isProven.get():
    return
  names = {name for name in standing.names() if changes.get(name, True) is not None} | {name for name, content in changes.items()
    if content is not None}
  if not {name for name, content in changes.items() if content is None or not name.startswith("sources/")}:
    return
  found = lambda folder: {name[len(folder) + 1:-len(".json")] for name in names if name.startswith(f"{folder}/")}
  sources, timelines = found("sources"), found("timelines")
  held = lambda name: json.loads(changes[name] if name in changes else standing.read(name)) if name in names else {}
  gone = {name for name, content in changes.items() if content is None}
  shared = bool(gone) or "grades.json" in changes or "textStyles.json" in changes
  grades, styles = held("grades.json").get("grades", {}), {"project", *held("textStyles.json").get("styles", {})}
  missing, needing = [], []
  for name in sorted(timelines) if shared else [name for name in changes if name.startswith("timelines/")]:
    path = name if name.startswith("timelines/") else f"timelines/{name}.json"
    wanted = needs(held(path))
    lacking = [f"the {what} {one}" for what, had in (("source", sources), ("timeline", timelines), ("grade", grades), ("text style", styles))
      for one in sorted(wanted[what] - set(had))]
    if lacking:
      missing += lacking
      needing.append(path)
  if missing:
    raise Depended(f"without {', '.join(dict.fromkeys(missing))} the project would name what it has not", needing)


def needs(timeline):
  """What a timeline's value names of the project, by kind."""
  found = {"source": set(), "timeline": set(), "grade": set(), "text style": set()}
  for track in timeline.get("tracks", []) + timeline.get("soundTracks", []):
    for owner in (track, *track.get("entries", [])):
      found["grade"].add((owner.get("colour") or {}).get("grade"))
      found["source"].add((owner.get("transition") or {}).get("pattern"))
      for take in owner.get("takes", []):
        found["source"].add(take.get("source"))
        found["timeline"].add(take.get("timeline"))
        if take.get("title"):
          found["text style"].add(take["title"].get("style", "project"))
  return {what: names - {None} for what, names in found.items()}


def editOf(folder):
  """The number of the last edit of a project."""
  with historyOf(folder).held() as standing:
    return standing.edit
