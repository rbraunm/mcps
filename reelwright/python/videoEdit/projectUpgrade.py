"""Bringing a project's files from an earlier format to the one this server reads and writes.

A project has one format number, in its marker file. A project's files are read together (a render reads the
timeline, the sources it names and the song) and by one version of this code, so they change shape together: one
number says of all of them which shape they are in, one check at the door of every tool reads it, and git shows
the marker change in the same commit as the files it speaks for. A number in every file would allow a project
half in one format and half in another, which no tool could work on.

Every tool but upgradeProject refuses a project of another format than its own. An upgrade goes from the
project's format to this one a step at a time, each step a function here that changes the files' JSON as text
data, never through the models of today, which cannot read what they are to change. A step adds only what has a
neutral meaning (no masks, no colour settings, no look, no outputs): what a file lacks and nobody can know (a
frame rate, a source's measured facts) stops the upgrade, with the file and the field named, and nothing is
written. After the last step every timeline must read as today's model reads it; then the files are written, each
under its lock, and last the marker.

Format 1 is everything written before formats were counted: timelines as they stood before masks, colour
settings, titles, sound, looks and outputs came, in whatever order those fields were added. Format 2 is the first
that is counted.

From format 2 on, a change of what a project file holds raises projectFiles.projectFormat and adds the step from
the format before to `steps`."""
import json
import os

from pydantic import ValidationError

from videoEdit import songMap, sourceLibrary
from videoEdit.projectFiles import (ProjectError, ProjectMarker, markerFileName, problemsOf, projectFormat, projectLock,
  readModel, readText, writeModel)
from videoEdit.timelineModel import Timeline, timelineNames, timelinePath

neutralColour = {"exposure": "0", "contrast": "1", "saturation": "1", "warmth": "0", "curves": None, "lut": None}
neutralLook = {"blur": "0", "sharpen": "0", "glow": None, "grain": None, "vignette": None, "key": None}
noTransform = {**{name: "0" for name in ("positionX", "positionY", "rotation", "anchorX", "anchorY", "cropLeft", "cropTop",
  "cropRight", "cropBottom")}, "scale": "1"}
# What a file of format 1 may lack, with what its absence meant: nothing of the kind.
neutralInFormat1 = {
  "timeline": {"soundTracks": [], "songGain": "0", "ducking": None, "loudness": None, "outputs": []},
  "track": {"opacity": "1", "blend": "normal", "colour": neutralColour, "look": neutralLook, "gain": "0"},
  "shot": {"inBetweens": "none", "opacity": "1", "blend": None, "transform": noTransform, "transition": None, "masks": [],
    "colour": neutralColour, "look": neutralLook, "sound": None, "reframes": []},
  "take": {"timeline": None, "title": None}}


def completed(held, kind, added):
  """Gives a part of a timeline of format 1 the fields it lacks, each with its neutral value, and counts them."""
  for field, neutral in neutralInFormat1[kind].items():
    if field not in held:
      held[field] = json.loads(json.dumps(neutral))
      added.setdefault(kind, {}).setdefault(field, 0)
      added[kind][field] += 1


def timelineFromFormat1(timeline):
  """A timeline of format 1 as format 2 holds it, changed in place; returns what was added: per kind of part
  (timeline, track, shot, take) each field with how many parts got it."""
  added = {}
  if not isinstance(timeline, dict):
    raise ProjectError("it does not hold a timeline: its content is no JSON object")
  completed(timeline, "timeline", added)
  for track in [*timeline.get("tracks", []), *timeline["soundTracks"]]:
    if not isinstance(track, dict):
      continue
    completed(track, "track", added)
    for shot in track.get("entries", []):
      if not isinstance(shot, dict):
        continue
      completed(shot, "shot", added)
      for take in shot.get("takes", []):
        if isinstance(take, dict):
          completed(take, "take", added)
  return added


def fromFormat1(projectFolder, contentOf):
  """The step from format 1 to format 2: {file: (its new content as JSON data, what was added)} for the timelines;
  a project's other files have the shape they had. contentOf(path) is a file's content as the steps before left
  it."""
  changed = {}
  for name in timelineNames(projectFolder):
    path = timelinePath(projectFolder, name)
    try:
      content = contentOf(path)
      changed[path] = (content, timelineFromFormat1(content))
    except (json.JSONDecodeError, ProjectError) as error:
      raise ProjectError(f"{path} cannot be upgraded: {error}") from error
  return changed


# {format: the step that brings a project's files from it to the next}.
steps = {1: fromFormat1}


def unread(projectFolder):
  """The source entries and the song of a project that today's models do not read, each with why: files an
  upgrade does not write, since what they lack was measured from media and cannot be known from the file."""
  found = []
  for name in sourceLibrary.loggedNames(projectFolder):
    path = sourceLibrary.entryPath(projectFolder, name)
    try:
      readModel(path, sourceLibrary.SourceEntry)
    except ProjectError as error:
      found.append({"file": os.path.relpath(path, projectFolder), "problem": str(error), "remedy": "remove the file "
        "and log the clip again (logSource); its description, tags and usable ranges are in the file as it is"})
  if os.path.exists(songMap.songPath(projectFolder)):
    try:
      songMap.loadSong(projectFolder)
    except ProjectError as error:
      found.append({"file": songMap.songFileName, "problem": str(error), "remedy": "remove the file and set the song "
        "again (setSong, then mapSong and the sections and lyrics, which are in the file as it is)"})
  return found


def upgradeProject(folder):
  """Brings a project's files from the format its marker states to this server's, and returns what was done:
  the format it had and has, per file what was added to it, and the files that were left as they are and do not
  read as today's. A format with no step from it is refused, and so is a file that lacks what has no neutral
  meaning; then nothing is written."""
  if not os.path.isabs(folder) or not os.path.isdir(folder):
    raise ProjectError(f"the project folder must be an existing folder given by its full path, got {folder!r}")
  folder = os.path.normpath(folder)
  markerPath = os.path.join(folder, markerFileName)
  if not os.path.isfile(markerPath):
    raise ProjectError(f"{folder} is not a reelwright project: it holds no {markerFileName}")
  held = readModel(markerPath, ProjectMarker).format
  if held == projectFormat:
    raise ProjectError(f"{folder} is of format {projectFormat} already, the one this server reads and writes: there "
      "is nothing to upgrade")
  if held not in steps:
    raise ProjectError(f"{folder} is a reelwright project of format {held}, and this server knows the way to format "
      f"{projectFormat} from the formats {sorted(steps)}"
      + (": it was written by a later reelwright, and is left as it is" if held > projectFormat else ""))
  files = {}
  contentOf = lambda path: files[path][0] if path in files else json.loads(readText(path))
  for step in range(held, projectFormat):
    for path, (content, added) in steps[step](folder, contentOf).items():
      files[path] = (content, [*files.get(path, (None, []))[1], {"fromFormat": step, **added}])
  checked = {}
  for path, (content, added) in files.items():
    try:
      checked[path] = (Timeline.model_validate_json(json.dumps(content)), added)
    except ValidationError as error:
      raise ProjectError(f"{path} lacks what an upgrade cannot give it, or holds what no format held: "
        f"{problemsOf(error)}; nothing was written") from error
  for path, (timeline, _) in checked.items():
    with projectLock(folder, path):
      writeModel(path, timeline)
  with projectLock(folder, markerPath):
    writeModel(markerPath, ProjectMarker(format=projectFormat))
  return {"projectFolder": folder, "fromFormat": held, "toFormat": projectFormat,
    "files": [{"file": os.path.relpath(path, folder).replace("\\", "/"), "added": added}
      for path, (_, added) in checked.items()],
    "leftAsTheyAre": unread(folder)}
