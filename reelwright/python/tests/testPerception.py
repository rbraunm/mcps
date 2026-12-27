"""What the perception tools say of pictures and sounds whose every movement, hit and fault is known, the ledger of paid
calls, and one answer of each tool over the protocol on a machine without the optional models."""
import json
import os
import tempfile
import unittest

import numpy

import testServer
from plantedPictures import Figure, finished, measuresOf, painted, rate, seen
from plantedSounds import both, drumKit, tones
from syntheticMedia import projectWith, tools, writeWave
from paidWork import ElevenLabs, PaidWorkError, makePicture
from videoEdit import earMeasures, earMusic, eyeFindings


def toldOf(frames):
  """(the measures of frames, their shots, and per shot its camera, cadence, hitches, movers and sudden changes)."""
  measures = measuresOf(finished(frames, noise=0.6))
  shots = eyeFindings.shotsOf(measures)
  told = []
  for shot in shots:
    cadence = eyeFindings.cadenceOf(measures, shot)
    hitches = eyeFindings.hitchesOf(measures, shot, cadence)
    told.append((eyeFindings.cameraOf(measures, shot, rate, sum(hitches.values(), [])), cadence, hitches, eyeFindings.moversOf(measures, shot, rate),
      eyeFindings.suddenChanges(measures, shot)))
  return measures, shots, told


class PerceptionTests(unittest.TestCase):
  def testAKnownMotionIsToldAsWhatItIs(self):
    world, other, figure, thing = painted(1), painted(2), Figure(3, 90, 130), Figure(9, 70, 70)
    # A pan of 2 pixels of 480 a frame that leaves out one frame, then a cut to a still ground on which a figure drawn
    # on threes goes right 5 pixels a frame and something is there from one frame to the next.
    pan = [seen(world, 2.0 * (frame + (frame >= 20))) for frame in range(40)]
    ground = seen(other)
    drawn = [figure.laid(ground, 60 + 15 * (frame // 3), 140) for frame in range(48)]
    drawn = [thing.laid(frame, 420, 60) if place >= 24 else frame for place, frame in enumerate(drawn)]
    measures, shots, told = toldOf(pan + drawn)
    self.assertEqual([(shot.first, shot.end, shot.enters) for shot in shots], [(0, 40, "start"), (40, 88, "cut")])
    camera, cadence, hitches, movers, sudden = told[0]
    self.assertEqual([move["kind"] for move in camera["moves"]], ["pan"])
    # The content goes left as the camera pans right: 80 pixels of 480.
    self.assertAlmostEqual(camera["moves"][0]["total"][0], -100 * 80 / 480, delta=0.15)
    self.assertAlmostEqual(camera["moves"][0]["total"][1], 0, delta=0.1)
    self.assertEqual((camera["moves"][0]["goes"], camera["shake"], hitches, movers, sudden), ("steady", None, {"late": [], "doubled": [], "missing": [20]}, [], []))
    camera, cadence, hitches, movers, sudden = told[1]
    self.assertEqual((camera["moves"], camera["shake"], cadence["kind"], cadence["every"]), ([], None, "steps", 3))
    self.assertEqual({drawing % 3 for drawing in cadence["drawings"]}, {1})
    self.assertEqual(hitches, {"late": [], "doubled": [], "missing": []})
    self.assertAlmostEqual(movers[0]["toX"], 100 * 225 / 480, delta=3)
    self.assertAlmostEqual(movers[0]["toY"], 0, delta=1)
    self.assertEqual([(change["frame"], eyeFindings.placeOf(change["box"])) for change in sudden], [(64, "the top right")])
    self.assertEqual(eyeFindings.flashesOf(measures, shots, rate), [])

  def testAKnownSoundIsToldAsWhatItIs(self):
    # Drums at 100 beats a minute, kick and snare in turns with cymbals between, over A minor, with faults planted.
    sound = both(0.7 * (drumKit(24, 100) + tones(24, (220.0, 261.63, 329.63))))
    clean = sound.copy()
    sound[int(5.37 * 48000)] += 0.5
    sound[int(11.0 * 48000):int(11.03 * 48000)] = 0
    heard = earMeasures.heardOf(sound)
    faults = earMeasures.faultsOf(sound, heard)
    self.assertEqual([(fault.name, round(fault.start, 2)) for fault in faults], [("click", 5.37), ("hole", 11.0)])
    self.assertEqual(earMeasures.faultsOf(clean, earMeasures.heardOf(clean)), [])
    self.assertEqual([fault.name for fault in earMeasures.faultsOf(numpy.clip(2.5 * clean, -0.8, 0.8), heard)], ["flatTop"])
    counts = earMusic.countsOf(earMusic.hitsOf(heard), heard.onset.sum(1))
    self.assertAlmostEqual(counts[0]["beatsPerMinute"], 100, delta=0.3)
    self.assertEqual((counts[0]["why"].split(";")[0], counts[0]["split"][0], earMusic.sureOfCount(counts)), ("kick and snare take turns on it", 2, "clear"))
    self.assertEqual(earMusic.keyOf(earMusic.harmonyOf(both(tones(12, (220.0, 246.94, 261.63, 293.66, 329.63, 349.23, 392.0, 220.0, 329.63)))))[0], "A minor")
    # The loudness is that of ffmpeg's own meter, which measures it by the same recommendation.
    with tempfile.TemporaryDirectory() as folder:
      path = writeWave(os.path.join(folder, "clean.wav"), 48000, clean[:, 0].tolist())
      _, report = tools.runFFmpeg(["-i", path, "-af", "pan=stereo|c0=c0|c1=c0,ebur128", "-f", "null", "-"])
    measured = float(report.rsplit("I:", 1)[1].split("LUFS")[0])
    self.assertAlmostEqual(earMeasures.heardOf(clean).loudness, measured, delta=0.1)

  def testAPaidCallIsReservedChargedOnceAndStoppedAtItsLimit(self):
    answers = []

    def send(request):
      # What the service answered on 2026-12-27, but for the sound and the picture themselves.
      status, headers, body = answers.pop(0)
      if status is None:
        raise ConnectionResetError("reset")
      return status, headers, body
    machine = tempfile.TemporaryDirectory()
    self.addCleanup(machine.cleanup)
    service = ElevenLabs("film", "makeSound", machine.name, readKey=lambda: "a-secret-key", send=send)
    ledger = service.ledger
    self.assertEqual(ledger.totals()["limits"], {"call": 2000, "project": 20000, "month": 50000})
    answers.append((200, {"character-cost": "38", "x-trace-id": "one"}, b"ID3"))
    _, paid = service.speech("a" * 78, None, "first")
    self.assertEqual((paid["estimatedCredits"], paid["chargedCredits"]), (43, 38))
    answers.append((200, {"x-trace-id": "two"}, b"ID3"))
    self.assertIsNone(service.music("a slow piano", 6, "second")[1]["chargedCredits"])
    answers.append((400, {"x-trace-id": "three"}, b"{\"detail\": {\"message\": \"no such voice\"}}"))
    with self.assertRaisesRegex(PaidWorkError, "refused the call with 400: no such voice; nothing was charged"):
      service.speech("words", "nobody", "third")
    answers.append((None, None, None))
    with self.assertRaisesRegex(PaidWorkError, "says unknown") as broken:
      service.effect("a door", 2, "fourth")
    self.assertNotIn("a-secret-key", str(broken.exception))
    with self.assertRaisesRegex(PaidWorkError, "this very call was sent before"):
      service.effect("a door", 2, "fourth")
    self.assertEqual([(entry["state"], entry["charged"], entry["estimate"]) for entry in reversed(ledger.entries())],
      [("charged", 38, 43), ("unsettled", None, 100), ("notCharged", 0, 3), ("unknown", None, 27)])
    # 38 charged and 127 that may yet be: 35 more fit into 200, and 36 do not.
    ledger.setLimit("project", 200)
    with self.assertRaisesRegex(PaidWorkError, "limit of 200 credits a project has 35 left; it was not made"):
      service.speech("a" * 65, None, "fifth")
    answers.append((200, {"character-cost": "32"}, b"ID3"))
    service.speech("a" * 63, None, "sixth")
    self.assertEqual((ledger.totals()["byProject"], answers), ({"film": {"calls": 5, "charged": 70, "open": 127}}, []))

    # A picture is a job: a caller cut off while it waits finds the same one again, and what was made is not bought twice.
    ledger.setLimit("project", 1000)
    ask = lambda **more: makePicture(service, "a red apple", "gemini-3.1-flash-lite-image", {"aspectRatio": "1:1"}, folder=machine.name, **more)
    answers += [(200, {"x-trace-id": "seven"}, b"{\"id\": \"job\", \"status\": \"pending\"}"), (None, None, None)]
    with self.assertRaisesRegex(PaidWorkError, "could not be reached"):
      ask()
    done = b"{\"status\": \"completed\", \"id\": \"job\", \"content_mime_type\": \"image/png\", \"content_url\": \"https://example.test/one\"}"
    answers += [(200, {}, done), (200, {}, b"\x89PNG")]
    made = ask()
    self.assertEqual((ask()["file"], ask()["ledger"]["chargedCredits"], made["record"]["settings"]), (made["file"], 0, {"aspectRatio": "1:1", "resolution": "1K"}))
    answers += [(200, {"x-trace-id": "eight"}, b"{\"id\": \"other\", \"status\": \"pending\"}"),
      (200, {}, b"{\"status\": \"failed\", \"id\": \"other\", \"failure_reason\": \"moderated\", \"error_message\": \"no\"}")]
    with self.assertRaisesRegex(PaidWorkError, "moderated.*nothing was charged"):
      ask(take=2)
    self.assertEqual([(entry["state"], entry["estimate"], entry["job"]) for entry in ledger.entries(most=2)], [("notCharged", 206, "other"), ("unsettled", 206, "job")])
    with self.assertRaisesRegex(PaidWorkError, "state mostCredits"):
      makePicture(service, "a red apple", "gpt-image-2", {"quality": "high"}, folder=machine.name)
    self.assertEqual(answers, [])


class PerceptionServerTests(unittest.TestCase):
  setUp, withServer = testServer.ServerTests.setUp, testServer.ServerTests.withServer

  def testEveryToolAnswersOverTheProtocolWithoutTheModelsAndSaysSo(self):
    with projectWith("plain.mp4") as project:
      media = lambda name: os.path.join(project, "media", name)
      writeWave(media("song.wav"), 48000, (0.5 * (drumKit(12, 120) + tones(12, (220.0, 277.18, 329.63)))).tolist())

      async def work(session, call):
        await call("logSource", projectFolder=project, name="walk", file=media("plain.mp4"))
        await call("logSource", projectFolder=project, name="tune", file=media("song.wav"))
        await call("song", projectFolder=project, file=media("song.wav"))
        await call("edit", projectFolder=project, operations=[{"op": "createTimeline", "name": "main", "frameRate": 30, "width": 192, "height": 108, "tracks": ["V1"]},
          {"op": "placeShot", "track": "V1", "source": "walk", "start": 0, "length": 30, "sourceIn": 0}])
        asked = {"watch": {"timeline": "main"}, "listen": {"source": "tune"}, "inspectMoment": {"timeline": "main", "time": "0.5"},
          "compareVersions": {"source": "walk", "withTimeline": "main"}, "reviewCut": {"timeline": "main"}, "spending": {"limitPerCall": 100}}
        refused = {"findMoments": {"words": "a walk"}, "workOnSound": {"job": "separate", "source": "tune"}, "makeSound": {"kind": "effect", "text": "a door", "name": "door"},
          "edit": {"operations": [{"op": "followSound", "shot": 1, "value": "opacity", "what": "drums", "low": 0, "high": 1}]}, "askOpinion": {"question": "", "times": ["0"], "timeline": "main"}}
        return ({tool: await call(tool, projectFolder=project, **more) for tool, more in asked.items()}, {tool: await call(tool, projectFolder=project, **more) for tool, more in refused.items()})
      told, refused = self.withServer(work)
    self.assertEqual({tool: type(answer) for tool, answer in told.items()}, dict.fromkeys(told, dict))
    for tool in ("watch", "listen", "inspectMoment", "compareVersions", "reviewCut"):
      answer = told[tool]
      self.assertLessEqual(len(json.dumps(answer, ensure_ascii=False)), answer["characters"]["most"], tool)
      self.assertGreater(len(answer["account"]), 1, tool)
      self.assertGreater(len(answer["limits"]), 20, tool)
    self.assertIn("no model asked", told["watch"]["limits"])
    self.assertIn("likeliest counted at 120 beats a minute (kick and snare take turns on it", " ".join(told["listen"]["account"]))
    self.assertEqual(len(told["reviewCut"]["cannotBeKnown"]), 6)
    self.assertEqual((told["spending"]["provider"], told["spending"]["limits"]["call"], told["spending"]["byProject"]), ("local", 100, {}))
    self.assertIn("finding moments by what is in them needs models", refused["findMoments"])
    self.assertIn("parting a sound needs models", refused["workOnSound"])
    self.assertIn("no local model that passes this server's rules makes sound effects; provider elevenLabs does", refused["makeSound"])
    self.assertIn("following a part of a sound needs models", refused["edit"])
    self.assertIn("question is one question of 1 to 1200 characters, got 0", refused["askOpinion"])


if __name__ == "__main__":
  unittest.main()
