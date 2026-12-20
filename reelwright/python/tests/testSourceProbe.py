import hashlib
import os
import unittest
from fractions import Fraction

from syntheticMedia import standardSources, tools
from videoEdit.mediaTools import MediaError
from videoEdit.sourceProbe import FrameTimes, measure


def measured(fileName):
  return measure(tools, os.path.join(standardSources(), fileName))


def videoOf(fileName):
  return measured(fileName).facts.model_dump(mode="json")["video"]


def audioOf(fileName):
  return measured(fileName).facts.model_dump(mode="json")["audio"]


class VideoFactsTests(unittest.TestCase):
  def testAConstantRateClipHasItsRateCountAndDuration(self):
    self.assertEqual(videoOf("plain.mp4"), {"codec": "h264", "width": 192, "height": 108, "pixelFormat": "yuv420p",
      "bitDepth": 8, "colour": {"matrix": "unknown", "range": "unknown", "primaries": "unknown",
      "transfer": "unknown"}, "sampleAspectRatio": "1", "rotation": 0, "fieldOrder": "progressive", "frameRate": "30",
      "constantFrameRate": True, "frameCount": 90, "startTime": "0", "duration": "3"})

  def testColourTagsAreReadWhereTheFileCarriesThem(self):
    self.assertEqual(videoOf("tagged.mp4")["colour"], {"matrix": "bt709", "range": "tv", "primaries": "bt709",
      "transfer": "bt709"})

  def testAnNTSCRateIsKeptAsItsExactFraction(self):
    video = videoOf("ntsc.mp4")
    self.assertEqual((video["frameRate"], video["frameCount"], video["duration"], video["constantFrameRate"]),
      ("30000/1001", 90, "3.003", True))

  def testMatroskaTimestampsRoundedToMillisecondsStillCountAsAConstantRate(self):
    measurement = measured("late.mkv")
    video = measurement.facts.video
    self.assertEqual(measurement.frameTimes.timestamps[:4], (7500, 7542, 7583, 7625))
    self.assertEqual((video.frameRate, video.constantFrameRate, video.startTime, video.duration),
      (Fraction(24), True, Fraction(15, 2), Fraction(15, 4)))

  def testAVariableRateClipIsMeasuredFromItsFrameTimes(self):
    video = videoOf("jitter.mp4")
    self.assertEqual((video["constantFrameRate"], video["frameCount"], video["duration"], video["frameRate"]),
      (False, 60, "13/6", "360/13"))

  def testRotationAndPixelShapeAreRead(self):
    self.assertEqual(videoOf("turned.mp4")["rotation"], 90)
    wide = videoOf("wide.mp4")
    self.assertEqual((wide["width"], wide["height"], wide["sampleAspectRatio"]), (96, 108, "2"))

  def testAStillIsOneFrameWithoutSound(self):
    facts = measured("still.png").facts
    self.assertEqual((facts.container, facts.video.codec, facts.video.frameCount, facts.audio),
      ("png_pipe", "png", 1, None))


class AudioFactsTests(unittest.TestCase):
  def testEncodedSoundIsMeasuredAsItDecodesWithoutTheEncodersPriming(self):
    self.assertEqual(audioOf("plain.mp4"), {"codec": "aac", "sampleRate": 48000, "channels": 1,
      "channelLayout": "mono", "startTime": "0", "duration": "3"})

  def testASoundFileHasNoVideo(self):
    facts = measured("tone.wav").facts.model_dump(mode="json")
    self.assertEqual((facts["container"], facts["video"]), ("wav", None))
    self.assertEqual(facts["audio"], {"codec": "pcm_s16le", "sampleRate": 44100, "channels": 1,
      "channelLayout": "unknown", "startTime": "0", "duration": "2"})

  def testSoundThatStartsAfterThePictureKeepsItsStartTime(self):
    facts = measured("lateSound.mkv").facts
    self.assertEqual((facts.video.startTime, facts.audio.startTime, facts.audio.duration),
      (Fraction(0), Fraction(1, 2), Fraction(1)))


class IdentityTests(unittest.TestCase):
  def testIdentityIsTheFilesHashSizeAndModifiedTime(self):
    path = os.path.join(standardSources(), "plain.mp4")
    with open(path, "rb") as clip:
      content = clip.read()
    os.utime(path, ns=(1_800_000_000_123_456_700, 1_800_000_000_123_456_700))
    identity = measured("plain.mp4").facts.identity
    self.assertEqual((identity.sha256, identity.size, identity.modified),
      (hashlib.sha256(content).hexdigest(), len(content), "2027-01-15T08:00:00.123456700Z"))


class RefusalTests(unittest.TestCase):
  def testAFileWithTwoVideoStreamsIsRefused(self):
    path = os.path.join(standardSources(), "twoPictures.mkv")
    with self.assertRaises(MediaError) as raised:
      measure(tools, path)
    self.assertEqual(str(raised.exception), f"{path} has 2 video streams (stream 0 h264, stream 1 h264); a source "
      "has at most one")

  def refusalOf(self, fileName):
    path = os.path.join(standardSources(), fileName)
    with self.assertRaises(MediaError) as raised:
      measure(tools, path)
    return str(raised.exception).replace(path, "<file>")

  def testInterlacedVideoIsRefusedWithItsFieldOrder(self):
    self.assertEqual(self.refusalOf("interlaced.mp4"), "<file> is interlaced (field order tt); interlaced video is not "
      "handled")

  def testVideoOfMoreThanEightBitsIsRefusedWithItsDepthAndPixelFormat(self):
    self.assertEqual(self.refusalOf("tenBit.mov"), "<file> has 10-bit video (pixel format yuv444p10le); only 8-bit "
      "video is handled")

  def testHighDynamicRangeVideoIsRefusedWithItsTransfer(self):
    self.assertEqual(self.refusalOf("brightRange.mp4"), "<file> is high dynamic range video (transfer smpte2084); it "
      "is not handled")

  def testAMissingFileIsRefused(self):
    path = os.path.join(standardSources(), "absent.mp4")
    with self.assertRaises(MediaError) as raised:
      measure(tools, path)
    self.assertEqual(str(raised.exception), f"{path} is not a file")

  def testAFileThatIsNotMediaIsRefusedWithFFprobesReason(self):
    path = os.path.join(standardSources(), "notes.txt")
    with open(path, "w", encoding="ascii") as notes:
      notes.write("not media\n")
    with self.assertRaises(MediaError) as raised:
      measure(tools, path)
    self.assertRegex(str(raised.exception), r"^ffprobe\.exe exited with \d+: .*Invalid data found when processing input")


class FrameTimesTests(unittest.TestCase):
  constant = FrameTimes(tuple(range(0, 9009, 1001)), Fraction(1, 30000), Fraction(30000, 1001), True,
    Fraction(9009, 30000), Fraction(0))
  variable = FrameTimes((100, 110, 120, 150, 160), Fraction(1, 100), Fraction(50, 7), False, Fraction(7, 10),
    Fraction(1))

  def testAConstantRateFrameIsOnScreenFromItsTimeUntilTheNext(self):
    self.assertEqual(self.constant.timeOf(2), Fraction(2002, 30000))
    self.assertEqual([self.constant.indexAt(time) for time in (Fraction(0), Fraction(2001, 30000), Fraction(2002, 30000),
      Fraction(3002, 30000))], [0, 1, 2, 2])

  def testAVariableRateFrameIsOnScreenFromItsOwnTimestampUntilTheNext(self):
    self.assertEqual([self.variable.timeOf(index) for index in range(5)],
      [Fraction(0), Fraction(1, 10), Fraction(1, 5), Fraction(1, 2), Fraction(3, 5)])
    self.assertEqual([self.variable.indexAt(time) for time in (Fraction(0), Fraction(19, 100), Fraction(1, 5),
      Fraction(49, 100), Fraction(1, 2), Fraction(2))], [0, 1, 2, 2, 3, 4])

  def testTheSeekPointLiesBetweenAFrameAndTheOneBeforeItInContainerTime(self):
    self.assertEqual(self.variable.seekPoint(3), Fraction(135, 100) - 1)
    self.assertEqual(self.constant.seekPoint(1), Fraction(1001, 60000))
    self.assertIsNone(self.constant.seekPoint(0))


if __name__ == "__main__":
  unittest.main()
