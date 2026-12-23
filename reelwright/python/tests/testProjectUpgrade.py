"""A project written in an earlier format: refused by the tools until upgradeProject has brought its files to
this one, upgraded by what has a neutral meaning alone, and then rendered to the pixels it rendered to before.
formerProjects/format1/main.json is a timeline file as the code before formats were counted wrote it (two stills on
two tracks, with keyframed opacity and scale, a mask and colour settings), and compositeOfFormat1 the SHA-256 of
the composite that code made of it."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

import numpy

from layerCut import composite
from syntheticMedia import layerSide, makeStill, roots, tools
from videoEdit import projectFiles, projectUpgrade, sourceLibrary
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import loadTimeline

former = os.path.join(os.path.dirname(os.path.abspath(__file__)), "formerProjects")
compositeOfFormat1 = "09f24e6abb4aa090c181b8ee5732c8e2c587481c0f65d6459c90d47f735d53c5"
stills = {"tones": lambda x, y: (40 + 2 * x, 60 + 2 * y, 100 + x + y), "white": lambda x, y: (255, 255, 255)}
addedToFormat1 = {"fromFormat": 1, "timeline": {"outputs": 1}, "track": {"look": 2}, "shot": {"look": 2, "reframes": 2}}


def setUpModule():
  """A project of this format with the stills the former timeline shows logged in it."""
  global template
  template = tempfile.TemporaryDirectory()
  projectFiles.createProject(template.name)
  os.makedirs(os.path.join(template.name, "media"))
  for name, pixel in stills.items():
    path = makeStill(os.path.join(template.name, "media", f"{name}.png"), layerSide, layerSide, pixel)
    sourceLibrary.logSource(tools, roots, template.name, path, name, False)


def tearDownModule():
  template.cleanup()


class UpgradeTests(unittest.TestCase):
  def setUp(self):
    self.holder = tempfile.TemporaryDirectory()
    self.project = os.path.join(self.holder.name, "project")
    shutil.copytree(template.name, self.project)
    os.makedirs(os.path.join(self.project, "timelines"))
    shutil.copyfile(os.path.join(former, "format1", "main.json"), self.timelineFile)
    self.mark(1)

  def tearDown(self):
    self.holder.cleanup()

  timelineFile = property(lambda self: os.path.join(self.project, "timelines", "main.json"))
  markerFile = property(lambda self: os.path.join(self.project, "reelwright.json"))

  def mark(self, number):
    with open(self.markerFile, "w", encoding="utf-8") as marker:
      json.dump({"format": number}, marker)

  def held(self, path):
    with open(path, "rb") as projectFile:
      return projectFile.read()

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)

  def testAProjectOfAnEarlierFormatIsRefusedWithTheUpgradeNamed(self):
    self.assertEqual(self.refusal(lambda: projectFiles.checkedProjectFolder(self.project)), f"{self.project} is a "
      "reelwright project of format 1, written by an earlier reelwright; this server works on format 2, and "
      "upgradeProject brings the project's files to it")

  def testAFormat1ProjectUpgradesAndRendersThePixelsItRenderedBefore(self):
    before = json.loads(self.held(self.timelineFile))
    result = projectUpgrade.upgradeProject(self.project)
    self.assertEqual(result, {"projectFolder": self.project, "fromFormat": 1, "toFormat": 2,
      "files": [{"file": "timelines/main.json", "added": [addedToFormat1]}], "leftAsTheyAre": []})
    self.assertEqual(json.loads(self.held(self.markerFile)), {"format": 2})
    self.assertEqual(projectFiles.checkedProjectFolder(self.project), self.project)
    # The file holds what it held, and the added fields with their neutral values, and nothing else.
    after = json.loads(self.held(self.timelineFile))
    look = {"blur": "0", "sharpen": "0", "glow": None, "grain": None, "vignette": None, "key": None}
    wanted = {**before, "outputs": [], "tracks": [{**track, "look": look, "entries": [{**shot, "look": look, "reframes": []}
      for shot in track["entries"]]} for track in before["tracks"]]}
    self.assertEqual(after, wanted)
    self.assertEqual(loadTimeline(self.project, "main").length, 6)
    picture = composite(ProjectContext(tools, roots, self.project), "main")
    self.assertEqual((picture.shape, hashlib.sha256(picture.astype(numpy.uint8).tobytes()).hexdigest()),
      ((6, 3, layerSide, layerSide), compositeOfFormat1))

  def testAFileThatLacksEveryFieldAddedSinceTheFirstTimelinesGetsEachWithItsNeutralValue(self):
    early = json.loads(self.held(self.timelineFile))
    for field in ("soundTracks", "songGain", "ducking", "loudness"):
      del early[field]
    for track in early["tracks"]:
      for field in ("colour", "gain"):
        del track[field]
      for shot in track["entries"]:
        shot.update(opacity="1", transform={**shot["transform"], "scale": "1"})
        for field in ("masks", "colour", "sound", "inBetweens", "blend", "transition", "transform", "opacity"):
          del shot[field]
        for take in shot["takes"]:
          del take["timeline"], take["title"]
    with open(self.timelineFile, "w", encoding="utf-8") as timelineFile:
      json.dump(early, timelineFile)
    result = projectUpgrade.upgradeProject(self.project)
    self.assertEqual(result["files"], [{"file": "timelines/main.json", "added": [{"fromFormat": 1,
      "timeline": {"soundTracks": 1, "songGain": 1, "ducking": 1, "loudness": 1, "outputs": 1},
      "track": {"colour": 2, "look": 2, "gain": 2},
      "shot": {"inBetweens": 2, "opacity": 2, "blend": 2, "transform": 2, "transition": 2, "masks": 2, "colour": 2,
        "look": 2, "sound": 2, "reframes": 2}, "take": {"timeline": 2, "title": 2}}]}])
    # Two stills laid on each other with nothing done to them: the upper one hides the lower on its frames.
    picture = composite(ProjectContext(tools, roots, self.project), "main")
    tones = numpy.array([[[stills["tones"](x, y)[channel] for x in range(layerSide)] for y in range(layerSide)]
      for channel in range(3)])
    self.assertEqual((picture[0].tolist(), numpy.unique(picture[1:5]).tolist()), (tones.tolist(), [255]))

  def testAFileThatLacksWhatHasNoNeutralMeaningStopsTheUpgradeAndNothingIsWritten(self):
    lacking = json.loads(self.held(self.timelineFile))
    del lacking["frameRate"], lacking["tracks"][0]["entries"][0]["takes"][0]["sourceIn"]
    with open(self.timelineFile, "w", encoding="utf-8") as timelineFile:
      json.dump(lacking, timelineFile)
    shutil.copyfile(self.timelineFile, os.path.join(self.project, "timelines", "other.json"))
    shutil.copyfile(os.path.join(former, "format1", "main.json"), os.path.join(self.project, "timelines", "first.json"))
    held = {name: self.held(os.path.join(self.project, "timelines", name)) for name in ("first.json", "main.json")}
    self.assertEqual(self.refusal(lambda: projectUpgrade.upgradeProject(self.project)), f"{self.timelineFile} lacks what "
      "an upgrade cannot give it, or holds what no format held: frameRate: Field required; "
      "tracks.0.entries.0.takes.0.sourceIn: Field required; nothing was written")
    self.assertEqual(({name: self.held(os.path.join(self.project, "timelines", name)) for name in held},
      json.loads(self.held(self.markerFile))), (held, {"format": 1}))

  def testAFormatWithNoWayFromItALaterOneAndThisOneAreEachRefused(self):
    self.mark(0)
    self.assertEqual(self.refusal(lambda: projectUpgrade.upgradeProject(self.project)), f"{self.project} is a reelwright "
      "project of format 0, and this server knows the way to format 2 from the formats [1]")
    self.mark(3)
    self.assertEqual(self.refusal(lambda: projectUpgrade.upgradeProject(self.project)), f"{self.project} is a reelwright "
      "project of format 3, and this server knows the way to format 2 from the formats [1]: it was written by a later "
      "reelwright, and is left as it is")
    self.assertEqual(self.refusal(lambda: projectFiles.checkedProjectFolder(self.project)), f"{self.project} is a "
      "reelwright project of format 3, written by a later reelwright than this server, which works on format 2; it is "
      "left as it is")
    self.mark(2)
    self.assertEqual(self.refusal(lambda: projectUpgrade.upgradeProject(self.project)), f"{self.project} is of format 2 "
      "already, the one this server reads and writes: there is nothing to upgrade")

  def testASourceEntryThatLacksAMeasuredFactIsNamedAndLeftAsItIs(self):
    entryFile = os.path.join(self.project, "sources", "white.json")
    entry = json.loads(self.held(entryFile))
    del entry["measured"]["video"]["opaque"]
    with open(entryFile, "w", encoding="utf-8") as entryJSON:
      json.dump(entry, entryJSON)
    held = self.held(entryFile)
    result = projectUpgrade.upgradeProject(self.project)
    self.assertEqual((result["toFormat"], [(left["file"].replace("\\", "/"), left["problem"]) for left in result["leftAsTheyAre"]],
      self.held(entryFile)), (2, [("sources/white.json", f"{entryFile} is not valid: measured.video.opaque: Field required")],
      held))


if __name__ == "__main__":
  unittest.main()
