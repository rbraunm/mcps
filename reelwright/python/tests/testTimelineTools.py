"""The timeline tools through the server's own process, as Claude Code calls them."""
import json
import os
import shutil
import unittest
from fractions import Fraction

import anyio
import numpy

from plainLayers import describedPlain, describedTrack
from syntheticMedia import (identitiesOfVideo, identityOfPicture, loggedProject, makeClickTrack, makeSoundVideo, noise,
  roots, soundOf, standardSources, tools, writeWave)
from testServer import ServerTestCase
from videoEdit import songMap, sourceLibrary
from videoEdit import timelineEdits as edits
from videoEdit.projectContext import ProjectContext
from videoEdit.timelineModel import createTimeline

sources = {"plain": "plain.mp4", "late": "late.mkv", "ntsc": "ntsc.mp4", "tone": "tone.wav", "still": "still.png"}
black = (0, 0)


def take(source, sourceIn, name="a", rejected=False, note="", synced=False):
  return {"name": name, "source": source, "synced": synced, "sourceIn": sourceIn, "rejected": rejected, "note": note}


def described(number, track, start, length, source, sourceIn, speed="1"):
  return {"shot": number, "track": track, "start": start, "length": length, "speed": speed, "active": "a",
    "source": source, "takes": [take(source, sourceIn)], **describedPlain}


def moved(number, **fields):
  """A changed shot as an edit reports it: each field with its value before and after."""
  return {"shot": number, **{field: {"before": before, "after": after} for field, (before, after) in fields.items()}}


class TimelineToolTestCase(ServerTestCase):
  def setUp(self):
    super().setUp()
    self.holder, _ = loggedProject(roots, **sources)
    self.project = self.holder.name
    self.timelineFile = os.path.join(self.project, "timelines", "main.json")

  def tearDown(self):
    self.holder.cleanup()
    super().tearDown()

  def caller(self, session):
    """call(tool, **arguments) -> the tool's result, or its refusal as text."""
    async def call(tool, **arguments):
      result = await session.call_tool(tool, {"projectFolder": self.project, **arguments})
      if result.is_error:
        return result.content[0].text
      return result.structured_content["result"] if result.structured_content else json.loads(result.content[0].text)
    return call


class EveryToolTests(TimelineToolTestCase):
  def testEveryTimelineToolWorksThroughTheProtocolAndReportsWhatItChanged(self):
    # The song is clicks every half second from 0.5 s over quiet noise that repeats nowhere; sung is a clip at 24 a
    # second whose sound is the song from 4 s on.
    clicks = makeClickTrack(os.path.join(self.project, "media", "clicks.wav"), 48000, 20,
      [0.5 + 0.5 * beat for beat in range(39)], set(range(2, 39, 4)))
    song = numpy.array(soundOf(clicks), dtype=numpy.float64) / 32768 * 0.6 + numpy.array(noise(7, 20 * 48000)) * 0.03
    songMap.setSong(tools, roots, self.project, writeWave(os.path.join(self.project, "song.wav"), 48000, song.tolist()),
      False)
    mapped = songMap.mapSong(tools, roots, self.project, 4, Fraction(120), "", False)[0]
    sourceLibrary.logSource(tools, roots, self.project, makeSoundVideo(os.path.join(self.project, "media", "sung.mkv"), 20,
      72, "24", song[4 * 48000:7 * 48000].tolist()), "sung", False)

    async def work(session):
      call = self.caller(session)
      steps = [await call("createTimeline", frameRate="30", width=192, height=108)]
      for tool, arguments in (
          ("addTrack", {"name": "V1"}), ("addTrack", {"name": "V2"}),
          ("placeShot", {"track": "V1", "start": 0, "length": 30, "source": "plain"}),
          ("placeShot", {"track": "V1", "atSongTime": "0.99", "length": 30, "source": "late", "sourceIn": "1"}),
          ("placeShot", {"track": "V1", "start": 60, "length": 24, "source": "ntsc", "sourceIn": "0.5", "sourceOut": "2.5"}),
          ("placeShot", {"track": "V1", "start": 20, "length": 20, "source": "plain", "sourceIn": "2", "mode": "overwrite"}),
          ("placeShot", {"track": "V1", "start": 10, "length": 5, "source": "late", "sourceIn": "0", "mode": "insert"}),
          ("trimShot", {"shot": 2, "edge": "end", "frames": -5}),
          ("trimShot", {"shot": 4, "edge": "end", "frames": 3, "mode": "roll"}),
          ("trimShot", {"shot": 6, "edge": "start", "frames": 2, "mode": "ripple", "ripple": "all"}),
          ("slipShot", {"shot": 1, "by": "0.5"}),
          ("slideShot", {"shot": 4, "frames": -3}),
          ("moveShot", {"shot": 5, "start": 0, "track": "V2"}),
          ("splitShot", {"shot": 4, "frame": 30}),
          ("removeShot", {"shot": 7, "closeGap": True}),
          ("shiftShotsAfter", {"frame": 30, "frames": 6}),
          ("addTake", {"shot": 2, "take": "b", "source": "plain", "sourceIn": "1"}),
          ("setActiveTake", {"shot": 2, "take": "b"}),
          ("markTake", {"shot": 2, "take": "a", "rejected": True, "note": "soft"}),
          ("removeTake", {"shot": 2, "take": "a"}),
          ("setShotSpeed", {"shot": 3, "speed": "1"}),
          ("setSongStart", {"frame": -15}),
          ("removeShot", {"shot": 5}),
          ("removeTrack", {"name": "V2"}),
          ("copyTimeline", {"timeline": "main", "copy": "alternate"})):
        steps.append(await call(tool, **arguments))
      looks = {tool: await call(tool, **arguments) for tool, arguments in (
        ("listTimelines", {}), ("listShots", {}), ("checkTimeline", {}), ("grabCutFrame", {"frame": 22}),
        ("cutFrameStrip", {"frame": 20, "before": 1, "after": 1, "tileWidth": 96}),
        ("cutPointStrip", {"shot": 2, "frames": 1, "tileWidth": 96}),
        ("cutPointSheet", {"frames": 1, "rows": 3, "tileWidth": 96}),
        ("cutContactSheet", {"columns": 3, "rows": 2, "tileWidth": 96}),
        ("previewCut", {"width": 96}), ("renderCut", {}))}
      parts = [await call("checkTimeline", only=["gaps", "hasSong"]), await call("checkTimeline", only=["gap"])]
      synced = [await call("measureSourceSync", source="plain"), await call("measureSourceSync", source="sung", minimumLead="0.02"),
        await call("placeShot", track="V1", start=105, length=10, source="sung", synced=True),
        await call("listShots"), await call("grabCutFrame", frame=110)]
      stated = [await call("setSourceSync", source="sung", songOffset="3.5"), await call("grabCutFrame", frame=111),
        await call("setSourceSync", source="tone", songOffset="0")]
      pruned = [await call("pruneCache"), await call("renderCut")]
      return steps, looks, synced, stated, pruned, parts
    steps, looks, synced, stated, pruned, parts = self.withServer(work)
    nothing = {"added": [], "removed": [], "changed": [], "brokenTakes": []}
    lateTake = lambda sourceIn: [take("late", sourceIn)]
    self.assertEqual(steps, [
      {"timeline": "main", "file": self.timelineFile},
      {"timeline": "main", "frames": 0, **nothing, "tracks": {"before": [], "after": [describedTrack("V1")]}},
      {"timeline": "main", "frames": 0, **nothing, "tracks": {"before": [describedTrack("V1")],
        "after": [describedTrack("V1"), describedTrack("V2")]}},
      {"timeline": "main", "frames": 30, "shot": 1, **nothing, "added": [described(1, "V1", 0, 30, "plain", "0")]},
      # The frame that starts nearest 0.99 s of the song is frame 30.
      {"timeline": "main", "frames": 60, "shot": 2, **nothing, "added": [described(2, "V1", 30, 30, "late", "1")]},
      # Two seconds of source in 24 frames at 30 a second is a speed of 2.5.
      {"timeline": "main", "frames": 84, "shot": 3, **nothing, "added": [described(3, "V1", 60, 24, "ntsc", "0.5", "2.5")]},
      {"timeline": "main", "frames": 84, "shot": 4, "added": [described(4, "V1", 20, 20, "plain", "2")], "removed": [], "brokenTakes": [],
        "changed": [moved(1, length=(30, 20)), moved(2, start=(30, 40), length=(30, 20), takes=(lateTake("1"), lateTake("4/3")))]},
      {"timeline": "main", "frames": 89, "shot": 5, "added": [described(5, "V1", 10, 5, "late", "0"),
        described(6, "V1", 15, 10, "plain", "1/3")], "removed": [], "brokenTakes": [], "changed": [moved(1, length=(20, 10)),
        moved(2, start=(40, 45)), moved(3, start=(60, 65)), moved(4, start=(20, 25))]},
      {"timeline": "main", "frames": 89, **nothing, "changed": [moved(2, length=(20, 15))]},
      {"timeline": "main", "frames": 89, **nothing, "changed": [moved(2, start=(45, 48), length=(15, 12),
        takes=(lateTake("4/3"), lateTake("43/30"))), moved(4, length=(20, 23))]},
      {"timeline": "main", "frames": 87, **nothing, "changed": [moved(2, start=(48, 46)), moved(3, start=(65, 63)),
        moved(4, start=(25, 23)), moved(6, length=(10, 8), takes=([take("plain", "1/3")], [take("plain", "0.4")]))]},
      {"timeline": "main", "frames": 87, **nothing, "changed": [moved(1, takes=([take("plain", "0")], [take("plain", "0.5")]))]},
      {"timeline": "main", "frames": 87, **nothing, "changed": [moved(2, start=(46, 43), length=(12, 15),
        takes=(lateTake("43/30"), lateTake("4/3"))), moved(4, start=(23, 20)), moved(6, length=(8, 5))]},
      {"timeline": "main", "frames": 87, **nothing, "changed": [moved(5, track=("V1", "V2"), start=(10, 0))]},
      {"timeline": "main", "frames": 87, "newShot": 7, "added": [described(7, "V1", 30, 13, "plain", "7/3")], "removed": [], "brokenTakes": [],
        "changed": [moved(4, length=(23, 10))]},
      {"timeline": "main", "frames": 74, "added": [], "removed": [described(7, "V1", 30, 13, "plain", "7/3")], "brokenTakes": [],
        "changed": [moved(2, start=(43, 30)), moved(3, start=(63, 50))]},
      {"timeline": "main", "frames": 80, **nothing, "changed": [moved(2, start=(30, 36)), moved(3, start=(50, 56))]},
      {"timeline": "main", "frames": 80, **nothing, "changed": [moved(2, takes=(lateTake("4/3"),
        [take("late", "4/3"), take("plain", "1", "b")]))]},
      {"timeline": "main", "frames": 80, **nothing, "changed": [moved(2, active=("a", "b"), source=("late", "plain"))]},
      {"timeline": "main", "frames": 80, **nothing, "changed": [moved(2, takes=([take("late", "4/3"),
        take("plain", "1", "b")], [take("late", "4/3", rejected=True, note="soft"), take("plain", "1", "b")]))]},
      {"timeline": "main", "frames": 80, **nothing, "changed": [moved(2, takes=([take("late", "4/3", rejected=True,
        note="soft"), take("plain", "1", "b")], [take("plain", "1", "b")]))]},
      {"timeline": "main", "frames": 80, **nothing, "changed": [moved(3, speed=("2.5", "1"))]},
      {"timeline": "main", "frames": 80, **nothing, "songStart": {"before": 0, "after": -15}},
      {"timeline": "main", "frames": 80, **nothing, "removed": [described(5, "V2", 0, 5, "late", "0")]},
      {"timeline": "main", "frames": 80, **nothing, "tracks": {"before": [describedTrack("V1"),
        describedTrack("V2")], "after": [describedTrack("V1")]}},
      {"timeline": "alternate", "file": os.path.join(self.project, "timelines", "alternate.json")}])

    summary = {"frameRate": "30", "width": 192, "height": 108, "songStart": -15, "frames": 80, "seconds": "8/3"}
    self.assertEqual(looks["listTimelines"], [{"timeline": name, **summary, "tracks": ["V1"], "soundTracks": [], "outputs": [], "shots": 5}
      for name in ("alternate", "main")])
    listed = lambda number, first, length, time, songTime, source, sourceIn, frames, active="a": {"shot": number,
      "track": "V1", "firstFrame": first, "lastFrame": first + length - 1, "frames": length, "time": time,
      "songTime": songTime, "speed": "1", "active": active, "source": source, "takes": [take(source, sourceIn, active)],
      **describedPlain, "shows": {"sourceIn": sourceIn, "sourceFrames": frames}}
    self.assertEqual(looks["listShots"], {"timeline": "main", **summary, "tracks": [describedTrack("V1")], "soundTracks": [],
      "mix": {"songGain": "0", "ducking": None, "loudness": None}, "outputs": [], "shots": [
      listed(1, 0, 10, "0", "0.5", "plain", "0.5", [15, 24]), listed(6, 15, 5, "0.5", "1", "plain", "0.4", [12, 16]),
      listed(4, 20, 10, "2/3", "7/6", "plain", "2", [60, 69]), listed(2, 36, 15, "1.2", "1.7", "plain", "1", [30, 44], "b"),
      listed(3, 56, 24, "28/15", "71/30", "ntsc", "0.5", [14, 37])], "mostShotsListed": 60, "shotsFollowing": 0,
      "nextFirstFrame": None})

    checked = looks["checkTimeline"]
    self.assertEqual((parts[0], parts[1][:86]), ({name: checked[name] for name in ("frames", "hasSong", "firstFrame",
      "lastFrame", "gaps", "cutsFollowing", "nextFirstFrame")}, "Error executing tool checkTimeline: checkTimeline's "
      "result has no part named ['gap']; "))
    self.assertEqual((checked["firstFrame"], checked["lastFrame"], checked["mostCutsChecked"], checked["cutsFollowing"],
      checked["nextFirstFrame"], checked["hasSong"], checked["beatMap"]["confirmed"]), (0, 79, 60, 0, None, True, False))
    self.assertEqual((checked["frames"], checked["gaps"], checked["hidden"], checked["sourceProblems"],
      checked["mediaProblems"], checked["reuse"], checked["shotLengths"], checked["conform"]), (80,
      [{"firstFrame": 10, "lastFrame": 14, "frames": 5}, {"firstFrame": 30, "lastFrame": 35, "frames": 6},
      {"firstFrame": 51, "lastFrame": 55, "frames": 5}], [], [], [],
      [{"source": "plain", "shots": [1, 6, 4, 2], "showingTheSameFrames": [{"shots": [1, 6], "frames": 2}]}],
      {"shortest": {"frames": 5, "shots": [6]}, "longest": {"frames": 24, "shots": [3]}, "median": "10"},
      [{"source": "ntsc", "differences": ["its rate is 30000/1001 and the timeline's 30"]}]))
    # Frame 15 of the timeline plays the song's first sample, so the cut at frame 15 lies on the beat at 1 s.
    self.assertEqual([(cut["frame"], cut["from"], cut["to"], cut["songTime"], cut["nearestBeat"]["time"],
      cut["nearestBeat"]["framesAfter"]) for cut in checked["cuts"]], [(10, [1], [], "5/6", "1", "-5"),
      (15, [], [6], "1", "1", "0"), (20, [6], [4], "7/6", "1", "5"), (30, [4], [], "1.5", "1.5", "0"),
      (36, [], [2], "1.7", "1.5", "6"), (51, [2], [], "2.2", "2", "6"), (56, [], [3], "71/30", "2.5", "-4")])

    shown = ([(1, 15 + k) for k in range(10)] + [black] * 5 + [(1, 12 + k) for k in range(5)] + [(1, 60 + k) for k in range(10)]
      + [black] * 6 + [(1, 30 + k) for k in range(15)] + [black] * 5 + [(2, 14 + k) for k in range(24)])
    review = os.path.join(self.project, "review", "cut", "main")
    self.assertEqual(looks["grabCutFrame"], {"file": os.path.join(review, "frame000022.png"), "frame": 22,
      "time": "11/15", "shots": [4], "width": 192, "height": 108})
    self.assertEqual(identityOfPicture(looks["grabCutFrame"]["file"]), shown[22])
    self.assertEqual([(os.path.basename(looks[tool]["file"]), [(found["row"], found["column"], found["frame"],
      found["shots"]) for found in looks[tool]["tiles"]]) for tool in ("cutFrameStrip", "cutPointStrip", "cutPointSheet",
      "cutContactSheet")], [
      ("strip000019-000021w96.png", [(0, 0, 19, [6]), (0, 1, 20, [4]), (0, 2, 21, [4])]),
      ("cutAtShot0002-1w96.png", [(0, 0, 35, []), (0, 1, 36, [2])]),
      ("cuts000010-000020-1w96.png", [(0, 0, 9, [1]), (0, 1, 10, []), (1, 0, 14, []), (1, 1, 15, [6]), (2, 0, 19, [6]),
        (2, 1, 20, [4])]),
      ("sheet000000-000079-3x2w96.png", [(0, 0, 4, [1]), (0, 1, 17, [6]), (0, 2, 24, [4]), (1, 0, 43, [2]),
        (1, 1, 67, [3])])])
    self.assertEqual((looks["cutPointStrip"]["cutFrame"], looks["cutPointSheet"]["cuts"],
      looks["cutPointSheet"]["cutsFollowing"], looks["cutPointSheet"]["nextFirstFrame"],
      looks["cutContactSheet"]["shotsFollowing"]), (36, [{"row": 0, "frame": 10, "from": [1], "to": []},
      {"row": 1, "frame": 15, "from": [], "to": [6]}, {"row": 2, "frame": 20, "from": [6], "to": [4]}], 4, 30, 0))
    rendered = {"firstFrame": 0, "lastFrame": 79, "frames": 80, "seconds": "8/3", "pieces": 8, "piecesRendered": 8,
      "piecesFromCache": 0, "groups": 0, "groupsJoined": 0, "cacheFilesThatFailedTheirProof": 0, "hasSound": True,
      "shots": [1, 6, 4, 2, 3],
      "framesWithoutAShot": 16}
    renders = os.path.join(self.project, "renders", "main")
    encoded = {"pixelFormat": "yuv420p", "colour": "smpte170m tv", "sound": "aac b:a 256k", "loudness": None}
    self.assertEqual((looks["previewCut"], looks["renderCut"]), (
      {"file": os.path.join(renders, "preview.mp4"), "width": 96, "height": 54, **rendered, "encoding": {**encoded,
        "picture": "libx264 preset veryfast crf 24"}},
      {"file": os.path.join(renders, "cut.mp4"), "width": 192, "height": 108, **rendered, "encoding": {**encoded,
        "picture": "libx264 preset medium crf 16"}}))
    # The file is the render made last, after shot 8 came on frames 105 to 114 and its clip's offset was stated as
    # 3.5 s: frame 105, four seconds into the song, shows the clip half a second in.
    self.assertEqual((pruned[1]["file"], identitiesOfVideo(looks["renderCut"]["file"])), (looks["renderCut"]["file"],
      shown + [black] * 25 + [(20, int((Fraction(1, 2) + Fraction(k, 30)) * 24)) for k in range(10)]))
    # The cut starts half a second into the song.
    sound = numpy.array(soundOf(looks["renderCut"]["file"]), dtype=numpy.float64)
    alike = [float(numpy.dot(sound[20000 + lag:60000 + lag], song[44000:84000])) for lag in range(-50, 51)]
    self.assertEqual((len(sound), alike.index(max(alike)) - 50), (115 * 1600, 0))

    unrelated, measured, placed, listed, grabbed = synced
    self.assertRegex(unrelated, r"\AError executing tool measureSourceSync: the sound of plain does not match the song "
      r"clearly enough to trust: the best place, with the clip's first frame at \S+ of the song, agrees 0\.[01][0-9]{2} ")
    self.assertEqual((measured["name"], measured["song"], measured["songStream"], measured["songOffset"],
      measured["measured"]["strength"], sorted(measured), sorted(measured["measured"])), ("sung",
      mapped.measured.identity.sha256, 0, "4", "1", ["measured", "name", "song", "songOffset", "songStream"],
      ["runnerUp", "strength"]))
    # Frame 105 plays the song's fourth second, which is the clip's first frame.
    self.assertEqual(placed, {"timeline": "main", "frames": 115, "shot": 8, **nothing, "added": [{"shot": 8, "track": "V1",
      "start": 105, "length": 10, "speed": "1", "active": "a", "source": "sung", "takes": [take("sung", None, synced=True)], **describedPlain}]})
    self.assertEqual(listed["shots"][-1]["shows"], {"sourceIn": "0", "sourceFrames": [0, 7]})
    self.assertEqual((grabbed["shots"], identityOfPicture(grabbed["file"])), ([8], (20, 4)))
    # A stated offset half a second earlier shows the clip half a second further on: frame 111 of the cut, 4.2 s
    # into the song, shows the clip at 0.7 s.
    self.assertEqual((stated[0], identityOfPicture(stated[1]["file"]), stated[2]), ({"name": "sung",
      "song": mapped.measured.identity.sha256, "songStream": 0, "songOffset": "3.5", "measured": None}, (20, 16),
      "Error executing tool setSourceSync: tone is audio; only a clip with a picture is placed against the song"))
    # The pieces of the cut as it stood before shot 8 came go, in every kind the cache holds; what the cut is
    # joined from now stays, so the render after the pruning makes only the piece of shot 8 at its new place.
    self.assertEqual((pruned[0]["halfMadeFilesRemoved"], pruned[0]["removedFiles"] > 0, pruned[0]["keptFiles"] > 0,
      pruned[1]["piecesRendered"], pruned[1]["piecesFromCache"]), (0, True, True, 2, 8))


class RefusalTests(TimelineToolTestCase):
  def testARefusedEditSaysWhyAndLeavesTheTimelineFileByteForByteAsItWas(self):
    refusals = (
      ("placeShot", {"track": "V1", "start": 20, "length": 20, "source": "plain", "sourceIn": "0"}, "value: Value error, "
        "on track V1 shot 3 starts at frame 20, before shot 1 ends at frame 30; a track's entries are in order and do "
        "not overlap"),
      ("placeShot", {"track": "V2", "start": 0, "length": 30, "source": "plain", "sourceIn": "2.5"}, "take a of shot 3 "
        "needs plain from 2.5 to 52/15, and the clip runs from 0 to 3"),
      ("placeShot", {"track": "V2", "start": 0, "length": 30, "source": "tone", "sourceIn": "0"}, "take a of shot 3 "
        "uses tone, which is sound without a picture"),
      ("placeShot", {"track": "V2", "start": 0, "length": 30, "source": "still", "sourceIn": "0", "speed": "2"},
        "take a of shot 3 uses still, which is a still: it has one frame, so it is not synced to the song, its shot "
        "plays at speed 1 and nothing lies between its frames"),
      ("placeShot", {"track": "V2", "start": 0, "length": 30, "source": "ghost", "sourceIn": "0"}, "no source named "
        f"ghost is logged in {self.project}"),
      ("placeShot", {"track": "V2", "start": 0, "atSongTime": "1", "length": 30, "source": "plain", "sourceIn": "0"},
        "give exactly one of start and atSongTime"),
      ("placeShot", {"track": "V2", "length": 30, "source": "plain", "sourceIn": "0"},
        "give exactly one of start and atSongTime"),
      ("placeShot", {"track": "V2", "start": 0, "length": 30, "source": "plain", "sourceIn": "0", "synced": True},
        "value: Value error, take a must be synced or have a sourceIn, not both and not neither"),
      ("placeShot", {"track": "V2", "start": 0, "length": 30, "source": "plain", "synced": True}, "take a of shot 3 is "
        "synced, and the project has no song"),
      ("placeShot", {"track": "V2", "start": 0, "length": 30, "source": "plain", "sourceIn": "0", "speed": "2",
        "sourceOut": "1"}, "sourceOut stands in for speed and goes with a sourceIn; a synced take plays at speed 1"),
      ("placeShot", {"track": "V2", "start": 0, "length": 30, "source": "plain", "sourceIn": "0:05"}, "a time is text "
        "holding seconds as a decimal or a fraction, such as \"12.5\" or \"1001/30000\", got '0:05'"),
      ("placeShot", {"track": "V2", "start": 0, "length": 30, "source": "plain", "sourceIn": "0", "mode": "replace"},
        "mode is one of ['place', 'overwrite', 'insert'], got 'replace'"),
      ("placeShot", {"track": "V3", "start": 0, "length": 30, "source": "plain", "sourceIn": "0"}, "the timeline has no "
        "track named V3; it has ['V1', 'V2']"),
      ("trimShot", {"shot": 2, "edge": "end", "frames": 60}, "take a of shot 2 needs late from 1 to 119/30, and the "
        "clip runs from 0 to 3.75"),
      ("trimShot", {"shot": 1, "edge": "end", "frames": 4}, "value: Value error, on track V1 shot 2 starts at frame 30, "
        "before shot 1 ends at frame 34; a track's entries are in order and do not overlap"),
      ("trimShot", {"shot": 1, "edge": "start", "frames": -4, "mode": "roll"}, "shot 1 has no shot touching its start "
        "to roll against"),
      ("trimShot", {"shot": 1, "edge": "middle", "frames": 4}, "edge is 'start' or 'end' and mode is 'trim', 'ripple' or "
        "'roll', got 'middle' and 'trim'"),
      ("trimShot", {"shot": 1, "edge": "end", "frames": -30}, "shot 1 is 30 frames long; its end cannot move 30 frames "
        "earlier"),
      ("trimShot", {"shot": 1, "edge": "end", "frames": -4, "timeline": "other"}, "the project has no timeline named "
        "other; it has ['main']"),
      ("slipShot", {"shot": 1, "by": "-1"}, "take a of shot 1 needs plain from -1 to -1/30, and the clip runs from 0 to 3"),
      ("slipShot", {"shot": 1, "by": "2.5"}, "take a of shot 1 needs plain from 2.5 to 52/15, and the clip runs from 0 to 3"),
      ("slideShot", {"shot": 2, "frames": -40}, "shot 1 is 30 frames long; its end cannot move 40 frames earlier"),
      ("moveShot", {"shot": 2, "start": 10}, "value: Value error, on track V1 shot 2 starts at frame 10, before shot 1 "
        "ends at frame 30; a track's entries are in order and do not overlap"),
      ("splitShot", {"shot": 2, "frame": 30}, "shot 2 runs from frame 30 to 59; it can be split at a frame after its "
        "first, got 30"),
      ("removeShot", {"shot": 9}, "the timeline has no shot 9"),
      ("shiftShotsAfter", {"frame": 30, "frames": -5, "track": "V1"}, "value: Value error, on track V1 shot 2 starts at "
        "frame 25, before shot 1 ends at frame 30; a track's entries are in order and do not overlap"),
      ("addTake", {"shot": 1, "take": "b", "source": "tone", "sourceIn": "0"}, "take b of shot 1 uses tone, which is "
        "sound without a picture"),
      ("addTake", {"shot": 1, "take": "b", "source": "late", "sourceIn": "3"}, "take b of shot 1 needs late from 3 to "
        "119/30, and the clip runs from 0 to 3.75"),
      ("addTake", {"shot": 1, "take": "a", "source": "late", "sourceIn": "0"}, "tracks.0.entries.0: Value error, shot 1 "
        "needs at least one take and no two of one name, got ['a', 'a']"),
      ("setActiveTake", {"shot": 1, "take": "z"}, "shot 1 has no take named z; it has ['a']"),
      ("markTake", {"shot": 1, "take": "a", "rejected": True, "note": "soft"}, "tracks.0.entries.0: Value error, shot "
        "1's active take a is marked rejected"),
      ("removeTake", {"shot": 1, "take": "a"}, "take a is the active take of shot 1; make another take active before "
        "removing it"),
      ("setShotSpeed", {"shot": 1, "speed": "4"}, "take a of shot 1 needs plain from 0 to 58/15, and the clip runs from "
        "0 to 3"),
      ("setShotSpeed", {"shot": 1}, "give exactly one of speed and sourceOut"),
      ("removeTrack", {"name": "V1"}, "track V1 still holds shots [1, 2]"),
      ("addTrack", {"name": "V2"}, "value: Value error, a track's name is letters, digits, dots, hyphens and "
        "underscores, at most 100 of them, starting with a letter or digit, not ending with a dot, and not a device name of Windows such as "
        "NUL, and each is used once, got ['V1', 'V2', 'V2']"),
      ("createTimeline", {"frameRate": "30", "width": 192, "height": 108}, "the project already has a timeline named "
        "main"),
      ("copyTimeline", {"timeline": "main", "copy": "MAIN"}, "the project already has a timeline named main"))

    async def work(session):
      call = self.caller(session)
      await call("createTimeline", frameRate="30", width=192, height=108)
      for track in ("V1", "V2"):
        await call("addTrack", name=track)
      await call("placeShot", track="V1", start=0, length=30, source="plain", sourceIn="0")
      await call("placeShot", track="V1", start=30, length=30, source="late", sourceIn="1")
      with open(self.timelineFile, "rb") as timelineFile:
        before = timelineFile.read()
      answers = [await call(tool, **arguments) for tool, arguments, _ in refusals]
      with open(self.timelineFile, "rb") as timelineFile:
        return before, answers, timelineFile.read()
    before, answers, after = self.withServer(work)
    self.assertEqual(answers, [f"Error executing tool {tool}: {problem}" for tool, _, problem in refusals])
    self.assertEqual((after, os.listdir(os.path.dirname(self.timelineFile))), (before, ["main.json"]))
    self.assertEqual(json.loads(before)["nextShot"], 3)

  def testAShotWhoseActiveTakeNoLongerFitsIsShownAndCanBeRepairedByEditsThatMakeNothingWorse(self):
    # Shot 1 has take a of plain, active, and take b of late; shot 2 follows it. Then plain is logged again from
    # a clip of 0.4 s: take a can no longer fill its sixty frames.
    short = shutil.copyfile(os.path.join(standardSources(), "tagged.mp4"), os.path.join(self.project, "media", "short.mp4"))
    needs = "take a of shot 1 needs plain from 0.5 to 37/15, and the clip runs from 0 to 0.4"
    broken = lambda isActive, problem=needs: [{"shot": 1, "take": "a", "isActive": isActive, "problem": problem}]

    async def work(session):
      call = self.caller(session)
      await call("createTimeline", frameRate="30", width=192, height=108)
      await call("addTrack", name="V1")
      await call("placeShot", track="V1", start=0, length=60, source="plain", sourceIn="0.5")
      await call("addTake", shot=1, take="b", source="late", sourceIn="1")
      await call("placeShot", track="V1", start=60, length=20, source="ntsc", sourceIn="0")
      sourceLibrary.logSource(tools, roots, self.project, short, "plain", True)
      shown = {"checked": (await call("checkTimeline"))["sourceProblems"],
        "listed": (await call("listShots"))["shots"][0]["shows"], "render": await call("renderCut"),
        "preview": await call("previewCut", width=192), "picture": await call("grabCutFrame", frame=5),
        "pictureOfShot2": (await call("grabCutFrame", frame=70))["shots"]}
      # What makes something worse is refused: a second shot with the take, a new take that does not fit, and
      # taking away the take that does.
      with open(self.timelineFile, "rb") as timelineFile:
        before = timelineFile.read()
      refused = [await call("splitShot", shot=1, frame=30), await call("addTake", shot=1, take="c", source="plain",
        sourceIn="0.3"), await call("removeTake", shot=1, take="a"),
        # An argument that a call would not use is refused, not dropped.
        await call("trackMotion", source="plain", motion="mark", remove=True, frame=3),
        await call("trackMotion", source="plain", point=["1", "1"]),
        await call("trackMotion", source="plain", motion="mark", against="previous")]
      with open(self.timelineFile, "rb") as timelineFile:
        unchanged = timelineFile.read() == before
      # What leaves the take as it was goes through, and says that it is still broken.
      through = [await call("slipShot", shot=1, take="b", by="0.1"), await call("trimShot", shot=2, edge="start", frames=2,
        mode="roll"), await call("markTake", shot=1, take="b", rejected=False, note="the one to use")]
      swapped = await call("setActiveTake", shot=1, take="b")
      back = await call("setActiveTake", shot=1, take="a")
      removed = await call("removeTake", shot=1, take="a")
      return shown, refused, unchanged, through, swapped, back, removed, await call("checkTimeline"), await call("renderCut")
    shown, refused, unchanged, through, swapped, back, removed, checked, render = self.withServer(work)
    self.assertEqual(shown, {"checked": broken(True), "listed": {"problem": needs},
      "render": f"Error executing tool renderCut: {needs}", "preview": f"Error executing tool previewCut: {needs}",
      "picture": f"Error executing tool grabCutFrame: {needs}", "pictureOfShot2": [2]})
    self.assertEqual((refused, unchanged), ([
      "Error executing tool splitShot: take a of shot 3 needs plain from 1.5 to 37/15, and the clip runs from 0 to 0.4",
      "Error executing tool addTake: take c of shot 1 needs plain from 0.3 to 34/15, and the clip runs from 0 to 0.4",
      "Error executing tool removeTake: take a is the active take of shot 1; make another take active before removing "
      "it", "Error executing tool trackMotion: remove takes the motion track off and goes with nothing else, got ['frame']",
      "Error executing tool trackMotion: name the motion track: motion; a source alone tells its tracks and takes "
      "nothing else, got ['point']", "Error executing tool trackMotion: a track is measured from frame, the frame of the "
      "clip it starts on; without it the track as it is kept is shown, and nothing else is taken, got ['against']"], True))
    longer = "take a of shot 1 needs plain from 0.5 to 38/15, and the clip runs from 0 to 0.4"
    self.assertEqual([(step["brokenTakes"], sorted(change["shot"] for change in step["changed"])) for step in through],
      [(broken(True), [1]), (broken(True, longer), [1, 2]), (broken(True, longer), [1])])
    self.assertEqual((swapped["brokenTakes"], swapped["changed"][0]["active"]), (broken(False, longer),
      {"before": "a", "after": "b"}))
    self.assertEqual(back, f"Error executing tool setActiveTake: {longer}; a take that cannot fill its shot is not made "
      "the active one")
    self.assertEqual((removed["brokenTakes"], checked["sourceProblems"]), ([], []))
    # Take b shows late, 24 frames a second, from 1.1 s on shot 1's 62 frames; shot 2 shows ntsc from its third frame.
    self.assertEqual(identitiesOfVideo(render["file"]), [(3, int((Fraction(11, 10) + Fraction(k, 30)) * 24))
      for k in range(62)] + [(2, int(Fraction(2 + k, 30) * Fraction(30000, 1001))) for k in range(18)])

  def testAShotWhoseClipIsNoLongerLoggedKeepsItsNumberAndItsOtherTakes(self):
    async def work(session):
      call = self.caller(session)
      await call("createTimeline", frameRate="30", width=192, height=108)
      await call("addTrack", name="V1")
      await call("placeShot", track="V1", start=0, length=60, source="plain", sourceIn="0.5")
      await call("addTake", shot=1, take="b", source="late", sourceIn="1")
      os.remove(os.path.join(self.project, "sources", "plain.json"))
      return [await call("setActiveTake", shot=1, take="b"), await call("trimShot", shot=1, edge="end", frames=-50),
        await call("removeTake", shot=1, take="a"), await call("listShots")]
    swapped, trimmed, removed, listed = self.withServer(work)
    gone = [{"shot": 1, "take": "a", "isActive": False, "problem": f"no source named plain is logged in {self.project}"}]
    self.assertEqual((swapped["brokenTakes"], trimmed["brokenTakes"], removed["brokenTakes"]), (gone, gone, []))
    self.assertEqual([(shot["shot"], shot["frames"], shot["active"], [take["name"] for take in shot["takes"]], shot["shows"])
      for shot in listed["shots"]], [(1, 10, "b", ["b"], {"sourceIn": "1", "sourceFrames": [24, 31]})])

  def testALongCutIsListedAndCheckedAStretchAtATime(self):
    # Seventy shots of two frames on V1, and on V2 a shot of four frames from frame 118, where V1's sixtieth starts.
    def long(cut):
      for track in ("V1", "V2"):
        edits.addTrack(cut, track)
      for number in range(70):
        edits.placeShot(cut, "V1", 2 * number, 2, edits.newTake("a", "plain", Fraction(number, 30), False), Fraction(1),
          "place", "track")
      return edits.placeShot(cut, "V2", 118, 4, edits.newTake("a", "late", Fraction(0), False), Fraction(1), "place", "track")
    createTimeline(self.project, "main", Fraction(30), 192, 108, 0)
    ProjectContext(tools, roots, self.project).editTimeline("main", long)

    async def work(session):
      call = self.caller(session)
      listed = [await call("listShots")]
      listed.append(await call("listShots", firstFrame=listed[0]["nextFirstFrame"]))
      checked = [await call("checkTimeline")]
      checked.append(await call("checkTimeline", firstFrame=checked[0]["nextFirstFrame"]))
      return listed, checked, await call("listShots", firstFrame=10, lastFrame=13), await call("checkTimeline",
        firstFrame=10, lastFrame=13)
    listed, checked, some, part = self.withServer(work)
    # Shots that start on one frame stay on one page: the first page stops before the two that start at frame 118.
    self.assertEqual([([(found["shot"], found["track"], found["firstFrame"]) for found in page["shots"]],
      page["shotsFollowing"], page["nextFirstFrame"]) for page in listed], [
      ([(number + 1, "V1", 2 * number) for number in range(59)], 12, 118),
      ([(60, "V1", 118), (71, "V2", 118)] + [(number + 1, "V1", 2 * number) for number in range(60, 70)], 0, None)])
    # Under the shot on V2 the cut at frame 120 is not seen: 68 cuts, of which the sixtieth is at frame 122.
    self.assertEqual([([cut["frame"] for cut in page["cuts"]], page["firstFrame"], page["lastFrame"], page["cutsFollowing"],
      page["nextFirstFrame"]) for page in checked], [
      ([2 * number for number in range(1, 60)] + [122], 0, 123, 8, 124),
      ([2 * number for number in range(62, 70)], 124, 139, 0, None)])
    self.assertEqual(([found["shot"] for found in some["shots"]], [cut["frame"] for cut in part["cuts"]],
      part["shotLengths"]["longest"]["shots"]), ([6, 7], [10, 12], [6, 7]))

  def testEditsOfOneTimelineSentTogetherAreAllKept(self):
    async def work(session):
      call = self.caller(session)
      await call("createTimeline", frameRate="30", width=192, height=108)
      await call("addTrack", name="V1")
      placed = {}

      async def place(number):
        placed[number] = await call("placeShot", track="V1", start=6 * number, length=6, source="plain",
          sourceIn=f"{number}/10")
      async with anyio.create_task_group() as group:
        for number in range(12):
          group.start_soon(place, number)
      return placed, await call("listShots")
    placed, listed = self.withServer(work)
    self.assertEqual(sorted(result["shot"] for result in placed.values()), list(range(1, 13)))
    shots = listed["shots"]
    self.assertEqual([(found["firstFrame"], found["takes"][0]["sourceIn"]) for found in shots],
      [(6 * number, f"{number / 10:g}") for number in range(12)])
    self.assertEqual({found["firstFrame"]: found["shot"] for found in shots},
      {6 * number: result["shot"] for number, result in placed.items()})


if __name__ == "__main__":
  unittest.main()
