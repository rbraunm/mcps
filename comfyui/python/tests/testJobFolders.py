"""Image staging, job.json, and job folder usage, on real files. Nothing is replaced."""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from comfyuiClient import jobFolders

orientationTag = 0x0112
rotatedClockwise = 6


class JobFoldersTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    (self.folder / "input").mkdir()
    (self.folder / "output").mkdir()
    self.stagingFolder = self.folder / "input" / "mcp"

  def saveImage(self, name, mode, size, color):
    path = self.folder / name
    Image.new(mode, size, color).save(path)
    return path

  def stageError(self, path):
    with self.assertRaises(ValueError) as raised:
      jobFolders.stageImage(self.stagingFolder, path)
    return str(raised.exception)

  def testASmallImageIsScaledToA1024LongSideAndCroppedToMultiplesOf16(self):
    source = self.saveImage("medallion.png", "RGB", (95, 94), (200, 160, 40))
    staged = jobFolders.stageImage(self.stagingFolder, source)
    stagedPath = self.folder / "input" / staged["staged"]
    with Image.open(stagedPath) as image:
      stagedSize = image.size
    self.assertEqual({key: value for key, value in staged.items() if key != "staged"}, {"path": str(source),
      "originalSize": [95, 94], "preparedSize": [1024, 1008], "scale": 10.779})
    self.assertEqual((stagedSize, staged["staged"]),
      ((1024, 1008), f"mcp/{hashlib.sha256(stagedPath.read_bytes()).hexdigest()[:16]}.png"))

  def testTheSameImageStagesToTheSameFileOnce(self):
    first = jobFolders.stageImage(self.stagingFolder, self.saveImage("one.png", "RGB", (300, 200), (10, 20, 30)))
    second = jobFolders.stageImage(self.stagingFolder, self.saveImage("two.png", "RGB", (300, 200), (10, 20, 30)))
    self.assertEqual((first["staged"], [path.name for path in self.stagingFolder.iterdir()]),
      (second["staged"], [first["staged"].split("/")[1]]))

  def testGreyAndOpaqueRGBAImagesAreAccepted(self):
    grey = jobFolders.stageImage(self.stagingFolder, self.saveImage("grey.png", "L", (512, 256), 128))
    opaque = jobFolders.stageImage(self.stagingFolder, self.saveImage("opaque.png", "RGBA", (256, 512), (1, 2, 3, 255)))
    self.assertEqual((grey["preparedSize"], opaque["preparedSize"]), ([1024, 512], [512, 1024]))

  def testAnImageIsStagedUprightByItsEXIFOrientation(self):
    source = self.folder / "rotated.png"
    exif = Image.Exif()
    exif[orientationTag] = rotatedClockwise
    Image.new("RGB", (200, 100), (1, 2, 3)).save(source, exif=exif)
    staged = jobFolders.stageImage(self.stagingFolder, source)
    self.assertEqual((staged["originalSize"], staged["preparedSize"]), ([100, 200], [512, 1024]))

  def testTransparentPaletteRelativeMissingAndThinImagesAreRefused(self):
    transparent = self.saveImage("transparent.png", "RGBA", (64, 64), (1, 2, 3, 0))
    keyed = self.folder / "keyed.png"
    Image.new("RGB", (64, 64), (255, 0, 255)).save(keyed, transparency=(255, 0, 255))
    keyedGrey = self.folder / "keyedGrey.png"
    Image.new("L", (64, 64), 7).save(keyedGrey, transparency=7)
    palette = self.saveImage("palette.png", "P", (64, 64), 3)
    thin = self.saveImage("thin.png", "RGB", (2000, 20), (1, 2, 3))
    self.assertEqual([self.stageError(path) for path in (transparent, keyed, keyedGrey, palette, Path("relative.png"),
      self.folder / "absent.png", thin)], [
      f"image {transparent} has transparent pixels; flatten it first",
      f"image {keyed} has transparent pixels; flatten it first",
      f"image {keyedGrey} has transparent pixels; flatten it first",
      f"image {palette} is mode P; RGB, RGBA, and L without transparency are accepted",
      "image path 'relative.png' must be absolute",
      f"image {self.folder / 'absent.png'} does not exist",
      f"image {thin} is 2000x20; scaled to a 1024 px long side its short side would be under 16 px",
    ])

  def testJobJSONRecordsTheCallAndEachPrompt(self):
    record = jobFolders.JobRecord(self.folder / "output" / "mcp" / "job1", "runWorkflow", {"images": []}, "0.38.0",
      ("--force-fp16",), {"sdxlBase": "a" * 64})
    running = json.loads(record.path.read_text(encoding="utf-8"))
    record.addPrompt({"promptID": "p", "outputs": [{"nodeID": "save", "file": "save_00001_.png"}], "seconds": 2.5})
    record.finish("complete")
    self.assertEqual((running["state"], json.loads(record.path.read_text(encoding="utf-8"))), ("running", {
      "tool": "runWorkflow", "arguments": {"images": []}, "comfyuiVersion": "0.38.0", "launchFlags": ["--force-fp16"],
      "models": {"sdxlBase": "a" * 64}, "state": "complete",
      "prompts": [{"promptID": "p", "outputs": [{"nodeID": "save", "file": "save_00001_.png"}], "seconds": 2.5}]}))

  def testJobsUsageCountsFoldersAndBytes(self):
    jobsFolder = self.folder / "output" / "mcp"
    self.assertEqual(jobFolders.jobsUsage(jobsFolder), {"count": 0, "bytes": 0})
    for name, size in (("job1", 100), ("job2", 250)):
      (jobsFolder / name).mkdir(parents=True)
      (jobsFolder / name / "image.png").write_bytes(b"x" * size)
    (jobsFolder / "job2" / "job.json").write_bytes(b"y" * 7)
    self.assertEqual(jobFolders.jobsUsage(jobsFolder), {"count": 2, "bytes": 357})


if __name__ == "__main__":
  unittest.main()
