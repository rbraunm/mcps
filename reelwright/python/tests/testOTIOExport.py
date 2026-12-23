"""A timeline written as an OpenTimelineIO file and read back: the clips with their frames, source ranges, takes
and speeds, the gaps for what the format has no place for, the transitions, and the song with its map as markers.
The timeline runs at 30 frames a second; plain.mp4 is three seconds at that rate."""
import json
import os
import pathlib
import unittest
from fractions import Fraction

from layerCut import build, timelineOf
from syntheticMedia import layerProject, makeClickTrack, roots, tools
from testServer import ServerTestCase
from videoEdit import otioExport, songMap, sourceLibrary
from videoEdit import timelineEdits as edits
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectContext import ProjectContext
from videoEdit.timelineModel import changeTimeline, loadTimeline

schemas = {"Timeline.1", "Stack.1", "Track.1", "Clip.2", "Gap.1", "Transition.1", "Marker.2", "ExternalReference.1",
  "RationalTime.1", "TimeRange.1", "LinearTimeWarp.1", "FreezeFrame.1"}


def setUpModule():
  global holder, project
  holder, _ = layerProject(roots, ramp="ramp.png", plain="plain.mp4")
  project = holder.name
  song = makeClickTrack(os.path.join(project, "song.wav"), 48000, 4, [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5], {0, 4})
  songMap.setSong(tools, roots, project, song, False)
  songMap.mapSong(tools, roots, project, 4, Fraction(120), "", False)
  sourceLibrary.logSource(tools, roots, project, song, "clicks", False)
  songMap.changeSong(project, sections=[{"name": "verse", "start": "0.5", "end": "2"}],
    lyrics=[{"start": "1", "end": "1.5", "text": "a line: \"said\""}, {"start": "3.9", "end": "4", "text": "past the cut"}])


def tearDownModule():
  holder.cleanup()


def schemasIn(found):
  """Every OTIO_SCHEMA a document names."""
  if isinstance(found, dict):
    return {found["OTIO_SCHEMA"]} | set().union(*map(schemasIn, found.values())) if "OTIO_SCHEMA" in found else set().union(
      set(), *map(schemasIn, found.values()))
  return set().union(set(), *map(schemasIn, found)) if isinstance(found, list) else set()


class ExportTests(unittest.TestCase):
  def cut(self):
    """A cut that holds one of everything the file tells apart: two clips with a crossfade between them and a
    second take, a gap, a still, a shot at twice the speed that comes in by a wipe, a held shot, a title, a colour
    and a shot of sound; the song starts 12 frames before the cut."""
    name = timelineOf(self)
    edit = lambda operation: changeTimeline(project, name, operation)
    take = lambda sourceIn, source="plain": edits.newTake("a", source, Fraction(sourceIn), False)
    build(project, [("V1", 0, 10, "plain"), ("V1", 10, 10, "plain"), ("V1", 25, 5, "ramp"), ("V2", 0, 6, "plain"),
      ("V2", 6, 6, "plain")], name, (192, 108))
    edit(lambda cut: edits.setSongStart(cut, -12))
    edit(lambda cut: edits.slipShot(cut, 1, None, Fraction(1, 2)))
    edit(lambda cut: edits.addTake(cut, 1, edits.newTake("b", "plain", Fraction(1), False)))
    edit(lambda cut: edits.setTransition(cut, 2, "crossfade", 4, "centred", "linear", None, None, None, None))
    edit(lambda cut: edits.setShotSpeed(cut, 4, Fraction(2), None))
    edit(lambda cut: edits.setTransition(cut, 5, "wipeRight", 2, "startsAtCut", "linear", Fraction(0), None, None, None))
    edit(lambda cut: edits.setShotSpeed(cut, 5, Fraction(0), None))
    edit(lambda cut: edits.placeTitle(cut, "V2", 14, 4, edits.titleWith(cut, "A TITLE", None, {}), 0, 0))
    edit(lambda cut: edits.placeShot(cut, "V2", 20, 4, edits.newTake("a", None, Fraction(0), False, None, "#FFFFFF"),
      Fraction(1), "place", "track"))
    edit(lambda cut: edits.addTrack(cut, "A1", "sound"))
    edit(lambda cut: edits.placeShot(cut, "A1", 5, 20, take("0.25", "clicks"), Fraction(1), "place", "track"))
    return name

  def testAFileReadsBackAsItsTimelineClipByClip(self):
    self.maxDiff = None
    name = self.cut()
    context = ProjectContext(tools, roots, project)
    result = otioExport.exportOTIO(context, name)
    plain, ramp, clicks = (pathlib.Path(context.sourcePath(source)).as_uri() for source in ("plain", "ramp", "clicks"))
    clip = lambda shot, start, frames, sourceStart, url, speed=1.0, **more: {"name": f"shot {shot}", "start": float(start),
      "frames": float(frames), "sourceStart": float(sourceStart), "speed": speed, "active": "a", "references": {"a": url},
      "markers": [], **more}
    found = otioExport.read(result["file"])
    # The song's clip starts at the cut's first frame, 12 frames into the song, and runs the cut's 30 frames; its
    # markers are at their times of the song in frames: beats and bars from 0.4 s on, the section, and the one
    # lyric line that starts inside the cut.
    song = found["tracks"][3]["clips"][0]
    beatMap = songMap.loadSong(project).beatMap
    self.assertEqual(([formatTime(beat) for beat in beatMap.beats[:3]], [formatTime(bar) for bar in beatMap.downbeats[:1]]),
      (["0.5", "1", "1.5"], ["0.5"]))
    self.assertEqual((found["name"], found["rate"], found["tracks"][:3], {**song, "references": None}), (name, 30.0, [
      {"name": "V1", "kind": "Video", "frames": 30.0, "clips": [
        {**clip(1, 0, 10, 15, plain), "references": {"a": plain, "b": plain}}, clip(2, 10, 10, 0, plain),
        clip(3, 25, 5, 0, ramp)],
        "transitions": [{"before": 2.0, "after": 2.0, "type": "SMPTE_Dissolve", "name": "", "into": "shot 2", "cut": 10.0}]},
      {"name": "V2", "kind": "Video", "frames": 24.0, "clips": [clip(4, 0, 6, 0, plain, 2.0), clip(5, 6, 6, 0, plain, 0.0)],
        "transitions": [{"before": 0.0, "after": 2.0, "type": "Custom", "name": "wipeRight", "into": "shot 5", "cut": 6.0}]},
      {"name": "A1", "kind": "Audio", "frames": 25.0, "clips": [clip(8, 5, 20, 7.5, clicks)], "transitions": []}],
      {"name": "song", "start": 0.0, "frames": 30.0, "sourceStart": 12.0, "speed": 1.0, "active": "song", "references": None,
       "markers": [("beat", 15.0, 0.0, ""), ("beat", 30.0, 0.0, ""), ("bar", 15.0, 0.0, ""), ("section", 15.0, 45.0, "verse"),
         ("lyric", 30.0, 15.0, "a line: \"said\"")]}))
    self.assertEqual({key: result[key] for key in ("frames", "clips", "takesAsReferences", "dissolves", "otherTransitions",
      "markers", "tracks")}, {"frames": 30, "clips": 7, "takesAsReferences": 8, "dissolves": 1, "otherTransitions": 1,
      "markers": {"beat": 2, "bar": 1, "section": 1, "lyric": 1}, "tracks": [
        {"name": "V1", "kind": "Video", "clips": 3, "transitions": 1}, {"name": "V2", "kind": "Video", "clips": 2, "transitions": 1},
        {"name": "A1", "kind": "Audio", "clips": 1, "transitions": 0}, {"name": "song", "kind": "Audio", "clips": 1, "transitions": 0}]})
    self.assertEqual((result["notCarried"]["byShot"], len(result["notCarried"]["never"])), ({"titles": [6], "colourShots": [7],
      "otherTransitions": [5]}, 13))

  def testTheFileIsPlainJSONOfTheSchemasOpenTimelineIONamesWithGapsForWhatItCannotCarry(self):
    name = self.cut()
    result = otioExport.exportOTIO(ProjectContext(tools, roots, project), name)
    with open(result["file"], encoding="utf-8") as held:
      written = json.load(held)
    upper = written["tracks"]["children"][1]["children"]
    self.assertEqual((os.path.basename(result["file"]), schemasIn(written), [child["OTIO_SCHEMA"] for child in upper],
      [child["name"] for child in upper if child["OTIO_SCHEMA"] == "Gap.1"],
      [effect["OTIO_SCHEMA"] for child in upper for effect in child.get("effects", ())],
      upper[5]["source_range"]["duration"], upper[4]["metadata"]["reelwright"]),
      (f"{name}.otio", schemas, ["Clip.2", "Transition.1", "Clip.2", "Gap.1", "Gap.1", "Gap.1", "Gap.1"],
       ["", "shot 6 (title)", "", "shot 7 (colour)"], ["LinearTimeWarp.1", "FreezeFrame.1"],
       {"OTIO_SCHEMA": "RationalTime.1", "rate": 30.0, "value": 2.0}, {"shot": 6, "kind": "title", "text": "A TITLE"}))

  def testAFileThatIsNoTimelineIsRefusedByTheReader(self):
    path = os.path.join(project, "other.otio")
    with open(path, "w", encoding="utf-8") as held:
      json.dump({"OTIO_SCHEMA": "Clip.2"}, held)
    with self.assertRaises(MediaError) as raised:
      otioExport.read(path)
    self.assertEqual(str(raised.exception), f"{path} is no Timeline.1 with a Stack.1 of tracks")


class ExportToolTests(ServerTestCase):
  def testTheToolWritesTheFileAndSaysWhatItDoesNotCarry(self):
    name = timelineOf(self)
    build(project, [("V1", 0, 10, "plain")], name, (192, 108))

    async def work(session):
      result = await session.call_tool("exportOTIO", {"projectFolder": project, "timeline": name})
      return result.structured_content["result"] if result.structured_content else json.loads(result.content[0].text)
    result = self.withServer(work)
    # The shot's clip and the song's.
    self.assertEqual((result["clips"], os.path.isfile(result["file"]), result["media"], result["opened"],
      sorted(result["notCarried"]), result["notCarried"]["byShot"]), (2, True, "named by this machine's paths, as file "
      "URLs: a file for another program can name no media root", "this file has not been opened in DaVinci Resolve or "
      "any other editor by this server", ["byShot", "never"], {}))


if __name__ == "__main__":
  unittest.main()
