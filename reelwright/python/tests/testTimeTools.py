"""The tools for time, transitions and a timeline shown in another, through the server's own process."""
import os
import unittest

from testTimelineTools import TimelineToolTestCase


class TimeToolTests(TimelineToolTestCase):
  def testTheToolsForTimeTransitionsAndShownTimelinesWorkThroughTheProtocol(self):
    async def work(session):
      call = self.caller(session)
      steps = [await call(tool, **arguments) for tool, arguments in (
        ("createTimeline", {"frameRate": "30", "width": 192, "height": 108}), ("addTrack", {"name": "V1"}),
        ("placeShot", {"track": "V1", "start": 0, "length": 20, "source": "plain", "sourceIn": "1"}),
        ("placeShot", {"track": "V1", "start": 20, "length": 20, "source": "late", "sourceIn": "1", "speed": "-1"}),
        ("placeShot", {"track": "V1", "start": 40, "length": 12, "source": "plain", "sourceIn": "2", "sourceOut": "1.8"}),
        ("reverseShot", {"shot": 1}),
        ("setKeyframe", {"shot": 2, "value": "speed", "frame": 10, "level": "0", "interpolation": "hold"}),
        ("freezeFrame", {"shot": 3, "frame": 44, "frames": 6}),
        ("setInBetweens", {"shot": 3, "kind": "blend"}),
        ("setTransition", {"shot": 2, "kind": "wipeLeft", "frames": 6, "softness": "0.5", "incomingHandle": "hold"}),
        ("setTransition", {"shot": 2, "kind": "crossfade", "frames": 4, "place": "endsAtCut"}),
        ("createTimeline", {"frameRate": "30", "width": 192, "height": 108, "timeline": "outer"}),
        ("addTrack", {"name": "V1", "timeline": "outer"}),
        ("placeShot", {"track": "V1", "start": 0, "length": 12, "nestedTimeline": "main", "sourceIn": "0.5",
          "timeline": "outer"}))]
      looks = {tool: await call(tool, **arguments) for tool, arguments in (
        ("readShotTime", {"shot": 2, "firstFrame": 8, "lastFrame": 12}), ("shotTimeStrip", {"shot": 3, "frames": 2,
          "tileWidth": 192}), ("transitionStrip", {"shot": 2, "tileWidth": 96}), ("matchCutPicture", {"shot": 2,
          "tileWidth": 96}), ("nestedStrip", {"shot": 1, "frames": 2, "tileWidth": 96, "timeline": "outer"}),
        ("checkTimeline", {}), ("listShots", {"timeline": "outer"}), ("grabCutFrame", {"frame": 3, "timeline": "outer"}))}
      undone = await call("setTransition", shot=2, kind="cut")
      refusals = [await call(tool, **arguments) for tool, arguments in (
        ("reverseShot", {"shot": 2}), ("freezeFrame", {"shot": 1, "frame": 30, "frames": 2}),
        ("setInBetweens", {"shot": 1, "kind": "smooth"}), ("setTransition", {"shot": 1, "kind": "crossfade", "frames": 4}),
        ("setTransition", {"shot": 2, "kind": "crossfade", "frames": 4, "softness": "0.5"}),
        ("setTransition", {"shot": 2, "kind": "cut"}), ("matchCutPicture", {"shot": 1}), ("nestedStrip", {"shot": 1}),
        ("placeShot", {"track": "V1", "start": 60, "length": 5, "nestedTimeline": "outer", "sourceIn": "0"}),
        ("placeShot", {"track": "V1", "start": 60, "length": 5, "sourceIn": "0"}),
        ("setTransition", {"shot": 2, "kind": "cut", "frames": 4, "easing": "easeIn"}),
        ("setTransition", {"shot": 2, "kind": "crossfade"}))]
      return steps, looks, undone, refusals
    steps, looks, undone, refusals = self.withServer(work)
    changed = lambda step: [(found["shot"], sorted(key for key in found if key != "shot")) for found in step["changed"]]
    self.assertEqual([(step["shot"], step["added"][0]["speed"]) for step in steps[2:5]], [(1, "1"), (2, "-1"), (3, "-0.5")])
    # Turned round, shot 1 starts on the time its last frame showed, 1 + 19/30.
    self.assertEqual((changed(steps[5]), steps[5]["changed"][0]["speed"], steps[5]["changed"][0]["takes"]["after"][0]["sourceIn"]),
      ([(1, ["speed", "takes"])], {"before": "1", "after": "-1"}, "49/30"))
    self.assertEqual(steps[6]["changed"][0]["speed"], {"before": "-1", "after": [{"frame": 10, "value": "0",
      "interpolation": "hold"}]})
    # The freeze of shot 3's frame 44 is shot 4, and the later half of shot 3 is shot 5, six frames later.
    self.assertEqual((steps[7]["freezeShot"], [(found["shot"], found["start"], found["length"], found["speed"])
      for found in steps[7]["added"]], changed(steps[7])), (4, [(4, 44, 6, "0"), (5, 50, 8, "-0.5")], [(3, ["length"])]))
    self.assertEqual((steps[8]["changed"], steps[10]["changed"][0]["transition"]["after"]), (
      [{"shot": 3, "inBetweens": {"before": "none", "after": "blend"}}], {"fromShot": 1, "kind": "crossfade", "frames": 4,
      "place": "endsAtCut", "easing": "linear", "softness": None, "pattern": None, "outgoingHandle": None,
      "incomingHandle": "source"}))
    self.assertEqual(steps[9]["changed"][0]["transition"]["after"], {"fromShot": 1, "kind": "wipeLeft", "frames": 6,
      "place": "centred", "easing": "linear", "softness": "0.5", "pattern": None, "outgoingHandle": "source",
      "incomingHandle": "hold"})
    self.assertEqual((steps[13]["shot"], steps[13]["added"][0]["source"], steps[13]["added"][0]["timeline"]), (1, None, "main"))
    # Shot 2 holds from its frame 10 on: late at 1 s is its frame 24, and the speed 0 keeps it there.
    self.assertEqual({key: looks["readShotTime"][key] for key in ("speeds", "sourceTimes", "sourceFrames")},
      {"speeds": ["0"] * 5, "sourceTimes": ["1"] * 5, "sourceFrames": [24] * 5})
    self.assertEqual([(tile["frame"], tile["sourceFrame"], tile["isSourceFrame"]) for tile in looks["shotTimeStrip"]["tiles"]],
      [(40, 60, True), (43, 58, False)])
    self.assertEqual(([(tile["frame"], tile["progress"]) for tile in looks["transitionStrip"]["tiles"]],
      looks["transitionStrip"]["kind"]), ([(15, None), (16, "0.2"), (17, "0.4"), (18, "0.6"), (19, "0.8"), (20, None)], "crossfade"))
    self.assertEqual((looks["matchCutPicture"]["outgoing"], looks["matchCutPicture"]["incoming"]),
      ({"shot": 1, "frame": 19, "source": "plain", "sourceFrame": 30}, {"shot": 2, "frame": 20, "source": "late",
      "sourceFrame": 24}))
    # The outer timeline shows this one from its frame 15: its frame 3 is frame 18 here, in the crossfade.
    self.assertEqual(([(tile["frame"], tile["timelineFrame"], tile["timelineShots"]) for tile in looks["nestedStrip"]["tiles"]],
      looks["listShots"]["shots"][0]["shows"], looks["listShots"]["shots"][0]["timeline"], looks["grabCutFrame"]["shots"]),
      ([(0, 15, [1]), (11, 26, [2])], {"sourceIn": "0.5", "sourceFrames": [15, 26]}, "main", [1]))
    checked = looks["checkTimeline"]
    self.assertEqual(([(found["shot"], found["backwards"], found["held"]) for found in checked["retimed"]],
      [(found["shot"], found["kind"], found["firstFrame"], found["lastFrame"]) for found in checked["transitions"]],
      [(cut["frame"], cut["from"], cut["to"], "transitions" in cut) for cut in checked["cuts"]], checked["nested"]),
      ([(1, [[1, 19]], []), (2, [], [[21, 39]]), (3, [[41, 43]], []), (4, [], [[45, 49]]), (5, [[51, 57]], [])],
      [(2, "crossfade", 16, 19)], [(20, [1], [2], True), (40, [2], [3], False), (44, [3], [4], False), (50, [4], [5], False)],
      []))
    self.assertEqual(undone["changed"][0]["transition"]["after"], None)
    error = "Error executing tool"
    self.assertEqual(refusals[:2] + refusals[3:4] + refusals[5:9], [
      f"{error} reverseShot: shot 2's speed is keyframed; a speed that changes is turned round by its keyframes, each "
      "speed with the other sign",
      f"{error} freezeFrame: shot 1 runs from frame 0 to 19; a freeze holds one of those frames for 1 frame or more, got "
      "frame 30 for 2",
      f"{error} setTransition: no shot of track V1 ends where shot 1 starts, at frame 0; a transition lies between two "
      "shots that touch",
      f"{error} setTransition: shot 2 comes in by a cut; it has no transition to take off",
      f"{error} matchCutPicture: no shot of track V1 ends where shot 1 starts, at frame 0; name the shot whose last "
      "frame it is to be laid over as fromShot",
      f"{error} nestedStrip: shot 1 shows the source plain, not a timeline",
      f"{error} placeShot: take a of shot 6 shows the timeline outer, which shows main itself; a timeline is not shown "
      "inside itself"])
    self.assertIn("shot 1's inBetweens is one of ['none', 'blend', 'motion'], got 'smooth'", refusals[2])
    self.assertIn("a wipe has a softness from 0 to 1 and no other transition has one; this crossfade has 0.5", refusals[4])
    self.assertIn("a shot shows a logged source (source), another timeline (nestedTimeline) or a colour (colour), or "
      "is an adjustment: give one", refusals[9])
    self.assertEqual(refusals[10:], [
      f"{error} setTransition: the kind cut takes a shot's transition off and goes with nothing else, got ['frames', "
      "'easing']", f"{error} setTransition: a crossfade lasts a number of frames: give frames"])
    self.assertTrue(all(os.path.isfile(looks[tool]["file"]) for tool in ("shotTimeStrip", "transitionStrip",
      "matchCutPicture", "nestedStrip", "grabCutFrame")))


if __name__ == "__main__":
  unittest.main()
