import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import zlib
from fractions import Fraction

from syntheticMedia import (frameHeight, frameWidth, h264, makeVideo, newCache, runFFmpeg, standardSources, tools,
  watchedTools)
from videoEdit.mediaTools import MediaError
from videoEdit.sourceProbe import FrameTimes, frameTimesFrom, frameTimesOf, measure


def measured(fileName):
  return measure(tools, os.path.join(standardSources(), fileName))


def videoOf(fileName):
  return measured(fileName).model_dump(mode="json")["video"]


def audioOf(fileName):
  return measured(fileName).model_dump(mode="json")["audio"]


class VideoFactsTests(unittest.TestCase):
  def testAConstantRateClipHasItsRateCountAndDuration(self):
    self.assertEqual(videoOf("plain.mp4"), {"stream": 0, "codec": "h264", "width": 192, "height": 108, "pixelFormat": "yuv420p",
      "bitDepth": 8, "colour": {"matrix": "unknown", "range": "unknown", "primaries": "unknown",
      "transfer": "unknown"}, "sampleAspectRatio": "1", "rotation": 0, "mirrored": False, "opaque": True,
      "fieldOrder": "progressive", "frameRate": "30",
      "constantFrameRate": True, "frameCount": 90, "startTime": "0", "duration": "3"})

  def testColourTagsAreReadWhereTheFileCarriesThem(self):
    self.assertEqual(videoOf("tagged.mp4")["colour"], {"matrix": "bt709", "range": "tv", "primaries": "bt709",
      "transfer": "bt709"})

  def testAnNTSCRateIsKeptAsItsExactFraction(self):
    video = videoOf("ntsc.mp4")
    self.assertEqual((video["frameRate"], video["frameCount"], video["duration"], video["constantFrameRate"]),
      ("30000/1001", 90, "3.003", True))

  def testMatroskaTimestampsRoundedToMillisecondsStillCountAsAConstantRate(self):
    video = measured("late.mkv").video
    frameTimes = frameTimesOf(tools, os.path.join(standardSources(), "late.mkv"), 0)
    self.assertEqual((frameTimes.timestamps[:4], frameTimes.keyframes), ((7500, 7542, 7583, 7625), (7500, 8750, 10000)))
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
    facts = measured("still.png")
    self.assertEqual((facts.container, facts.video.codec, facts.video.frameCount, facts.audio),
      ("png_pipe", "png", 1, None))


class DecodedFrameTests(unittest.TestCase):
  """The frames of a clip are those a decode puts out, which its packets alone do not tell."""

  def testAClipTrimmedByStreamCopyHasTheFramesItsEditListLeavesAndStartsAtTheFirstOfThem(self):
    video = videoOf("trimmed.mp4")
    self.assertEqual((video["frameCount"], video["duration"], video["startTime"], video["frameRate"],
      video["constantFrameRate"]), (45, "1.5", "0", "30", True))
    frameTimes = frameTimesOf(tools, os.path.join(standardSources(), "trimmed.mp4"), 0)
    self.assertEqual((frameTimes.timestamps[:3], frameTimes.timestamps[-1], frameTimes.keyframes),
      ((0, 512, 1024), 22528, (-7680, 7680)))

  def testAnAVIWhosePacketsCarryNoPresentationTimeIsMeasuredFromItsDecode(self):
    with tempfile.TemporaryDirectory() as folder:
      clip = makeVideo(os.path.join(folder, "capture.avi"), 9, 90, "30", [*h264, "-bf", "0"])
      facts = measure(tools, clip)
      frameTimes = frameTimesOf(tools, clip, 0)
    self.assertEqual((facts.container, facts.video.frameCount, facts.video.frameRate, facts.video.constantFrameRate,
      facts.video.duration, frameTimes.timestamps[:3], frameTimes.keyframes),
      ("avi", 90, Fraction(30), True, Fraction(3), (0, 1, 2), (0, 30, 60)))

  def testATransportStreamKeepsItsStartTime(self):
    video = videoOf("whole.ts")
    self.assertEqual((video["frameCount"], video["duration"], video["startTime"], video["frameRate"]),
      (60, "2", "22/15", "30"))


class StreamChoiceTests(unittest.TestCase):
  path = property(lambda self: os.path.join(standardSources(), "twoSounds.mkv"))

  def refusal(self, **chosen):
    with self.assertRaises(MediaError) as raised:
      measure(tools, self.path, **chosen)
    return str(raised.exception).replace(self.path, "<file>")

  def testAFileWithTwoSoundsIsRefusedWithItsStreamsUntilOneIsNamed(self):
    self.assertEqual(self.refusal(), "<file> has 2 audio streams (stream 1 aac \"game\", stream 2 aac "
      "\"microphone\"); name the one to use as audioStream")

  def testTheNamedStreamIsTheOneMeasured(self):
    game, microphone = (measure(tools, self.path, audioStream=stream).audio for stream in (1, 2))
    self.assertEqual(((game.stream, game.sampleRate, game.duration), (microphone.stream, microphone.sampleRate,
      microphone.duration)), ((1, 48000, Fraction(3)), (2, 44100, Fraction(2))))

  def testAStreamThatIsNotThereOrNotOfTheKindIsRefused(self):
    self.assertEqual(self.refusal(audioStream=0), "<file> has no audio stream 0; its audio streams are: stream 1 aac "
      "\"game\", stream 2 aac \"microphone\"")
    self.assertEqual(self.refusal(videoStream=1, audioStream=1), "<file> has no video stream 1; its video streams "
      "are: stream 0 h264")

  def testAStreamMayBeNamedThoughTheFileHasOnlyOne(self):
    facts = measure(tools, os.path.join(standardSources(), "plain.mp4"), videoStream=0, audioStream=1)
    self.assertEqual((facts.video.stream, facts.audio.stream), (0, 1))

  def testASoundOnlyMeasurementLeavesThePictureOut(self):
    facts = measure(tools, os.path.join(standardSources(), "plain.mp4"), soundOnly=True)
    self.assertEqual((facts.video, facts.audio.duration), (None, Fraction(3)))


class AudioFactsTests(unittest.TestCase):
  def testEncodedSoundIsMeasuredAsItDecodesWithoutTheEncodersPriming(self):
    self.assertEqual(audioOf("plain.mp4"), {"stream": 1, "codec": "aac", "sampleRate": 48000, "channels": 1,
      "channelLayout": "mono", "startTime": "0", "duration": "3"})

  def testASoundFileHasNoVideo(self):
    facts = measured("tone.wav").model_dump(mode="json")
    self.assertEqual((facts["container"], facts["video"]), ("wav", None))
    self.assertEqual(facts["audio"], {"stream": 0, "codec": "pcm_s16le", "sampleRate": 44100, "channels": 1,
      "channelLayout": "unknown", "startTime": "0", "duration": "2"})

  def testSoundThatStartsAfterThePictureKeepsItsStartTime(self):
    facts = measured("lateSound.mkv")
    self.assertEqual((facts.video.startTime, facts.audio.startTime, facts.audio.duration),
      (Fraction(0), Fraction(1, 2), Fraction(1)))


class IdentityTests(unittest.TestCase):
  def testIdentityIsTheFilesHashAndSizeAndNothingOfThisMachine(self):
    path = os.path.join(standardSources(), "plain.mp4")
    with open(path, "rb") as clip:
      content = clip.read()
    self.assertEqual(measured("plain.mp4").identity.model_dump(),
      {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content)})


class RefusalTests(unittest.TestCase):
  def testAFileWithTwoVideoStreamsIsRefused(self):
    path = os.path.join(standardSources(), "twoPictures.mkv")
    with self.assertRaises(MediaError) as raised:
      measure(tools, path)
    self.assertEqual(str(raised.exception), f"{path} has 2 video streams (stream 0 h264, stream 1 h264); name the "
      "one to use as videoStream")

  def refusalOf(self, fileName):
    path = os.path.join(standardSources(), fileName)
    with self.assertRaises(MediaError) as raised:
      measure(tools, path)
    return str(raised.exception).replace(path, "<file>")

  def testInterlacedVideoIsRefusedWithItsFieldOrder(self):
    self.assertEqual(self.refusalOf("interlaced.mp4"), "<file> is interlaced (field order tt); interlaced video is not "
      "handled")

  def testInterlacedVideoWhoseFileDoesNotSayItIsRefusedByWhatItsFramesHold(self):
    self.assertRegex(self.refusalOf("combed.avi"), r"^<file> is interlaced: its file states (no field order|the field "
      r"order progressive), and 3[0-9] of its 36 frames hold two fields of different moments; interlaced video is not")
    stated = measure(tools, os.path.join(standardSources(), "combed.avi"), fieldOrder="progressive")
    self.assertEqual((stated.video.fieldOrder, stated.video.frameCount), ("progressive", 36))
    with self.assertRaisesRegex(MediaError, r"fieldOrder states what a clip's frames are and is one of \['progressive'\]"):
      measure(tools, os.path.join(standardSources(), "combed.avi"), fieldOrder="tff")

  def testAClipOfHardMovingLinesThatLookCombedInEitherOrderIsNotTakenForAnInterlacedOne(self):
    with tempfile.TemporaryDirectory() as folder:
      path = os.path.join(folder, "lines.mkv")
      runFFmpeg(["-f", "lavfi", "-i", "testsrc2=s=192x108:r=24:d=2,noise=alls=60:allf=t,scroll=v=0.013", "-c:v", "ffv1",
        "-pix_fmt", "yuv420p", path])
      self.assertEqual(measure(tools, path).video.frameCount, 48)

  def testVideoOfMoreThanEightBitsIsRefusedWithItsDepthAndPixelFormat(self):
    self.assertEqual(self.refusalOf("tenBit.mov"), "<file> has 10-bit video (pixel format yuv444p10le); only 8-bit "
      "video is handled")

  def testHighDynamicRangeVideoIsRefusedWithItsTransfer(self):
    self.assertEqual(self.refusalOf("brightRange.mp4"), "<file> is high dynamic range video (transfer smpte2084); it "
      "is not handled")

  def testAVideoTurnedByOtherThanAQuarterTurnIsRefused(self):
    self.assertEqual(self.refusalOf("tilted.mp4"), "the video of <file> is rotated by 45 degrees; only quarter turns "
      "are handled")

  def damagedIn(self, fileName, keyframe):
    """A copy of a standard source with the middle of one of its keyframes overwritten, more bytes than a packet
    of a transport stream holds."""
    source = os.path.join(standardSources(), fileName)
    listed = json.loads(subprocess.run([tools.ffprobe, "-v", "quiet", "-select_streams", "v:0", "-show_entries",
      "packet=pos,size,flags", "-of", "json", source], capture_output=True, check=True).stdout)["packets"]
    packet = [found for found in listed if found["flags"].startswith("K")][keyframe]
    with open(source, "rb") as intact:
      content = bytearray(intact.read())
    first = int(packet["pos"]) + int(packet["size"]) // 4
    for offset in range(first, first + max(200, int(packet["size"]) // 3)):
      content[offset] = (content[offset] * 7 + 13) & 255
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    target = os.path.join(folder.name, fileName)
    with open(target, "wb") as damaged:
      damaged.write(content)
    return target

  def testAStreamWhoseContainerMarksAPacketAsDamagedIsRefusedThoughFFmpegOnlyWarns(self):
    # The last keyframe of whole.ts overwritten: the transport stream's own counters tell, the decoder passes the
    # pictures on without an error line, and one of them is another picture.
    with self.assertRaises(MediaError) as raised:
      measure(tools, self.damagedIn("whole.ts", -1))
    self.assertRegex(str(raised.exception), r"\Aff(probe|mpeg)\.exe reported [0-9]+ errors, so what it read cannot be "
      r"trusted; the first: \[(in#0/)?mpegts @ [0-9a-f]+\] \[warning\] Packet corrupt \(stream = 0, dts = [0-9]+\)\.")

  def testAStreamOfWhichNothingCanBeDecodedIsRefusedWithThatReason(self):
    # whole.ts without its keyframes: the look ffprobe takes finds no picture, and what the decoder says during
    # that look is no failure by itself.
    with tempfile.TemporaryDirectory() as folder:
      runFFmpeg(["-i", os.path.join(standardSources(), "whole.ts"), "-c", "copy", "-bsf:v", "noise=drop=key",
        os.path.join(folder, "noKeyframe.ts")])
      self.assertEqual(self.refusalOf(os.path.join(folder, "noKeyframe.ts")), "ffprobe could not tell the frame size "
        "and pixel format of the video of <file>: nothing of what it read of the stream could be decoded")

  def testAStreamWhoseFirstKeyframeLeansOnPicturesItDoesNotHoldIsRefusedWithWhatTheDecoderReports(self):
    # Cut out of the middle of a stream of open groups: the decode itself complains, at its start, and nothing
    # tells that from damage.
    self.assertRegex(self.refusalOf("openMidGroup.ts"), r"\Affmpeg\.exe reported 1 errors, so what it read cannot be "
      r"trusted; the first: \[h264 @ [0-9a-f]+\] \[error\] mmco: unref short failure\Z")

  def testADamagedFileIsRefusedWithWhatFFmpegReports(self):
    self.assertRegex(self.refusalOf("damaged.mp4"), r"\Affmpeg\.exe reported [0-9]+ errors, so what it read cannot "
      r"be trusted; the first: \[h264 @ [0-9a-f]+\] \[error\] ")

  def testAFileThatChangesAtAnyPointWhileItIsMeasuredIsRefused(self):
    # Another program appends to the file: right after the first look at it, or after the last decode of it.
    for point in ("-show_streams", "-vf"):
      with tempfile.TemporaryDirectory() as folder:
        clip = shutil.copyfile(os.path.join(standardSources(), "ntsc.mp4"), os.path.join(folder, "clip.mp4"))
        def meanwhile(program, arguments):
          if point in arguments:
            with open(clip, "ab") as growing:
              growing.write(bytes(8))
        watched = watchedTools([], meanwhile)
        watched.cache = newCache()
        with self.assertRaises(MediaError) as raised:
          measure(watched, clip)
        self.assertEqual(str(raised.exception), f"{clip} changed while it was being read", point)
        self.assertEqual((watched.cache.run("SELECT COUNT(*) FROM verifiedFiles", ()),
          watched.cache.run("SELECT COUNT(*) FROM frameTimes", ())), ([(0,)], [(0,)]))

  def testAContentThisMachineHasMeasuredIsNotDecodedAgainWhenLoggedFromAnotherFile(self):
    with tempfile.TemporaryDirectory() as folder:
      runs = []
      watched = watchedTools(runs)
      watched.cache = newCache()
      first = measure(watched, shutil.copyfile(os.path.join(standardSources(), "ntsc.mp4"), os.path.join(folder, "a.mp4")))
      decodes = sum("-vf" in arguments for _, arguments in runs)
      second = measure(watched, shutil.copyfile(os.path.join(standardSources(), "ntsc.mp4"), os.path.join(folder, "b.mp4")))
    self.assertEqual((decodes, sum("-vf" in arguments for _, arguments in runs), first), (1, 1, second))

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


class LoggedFramesTests(unittest.TestCase):
  def testEveryFrameIsLoggedWithTheChecksumOfItsPixels(self):
    clip = os.path.join(standardSources(), "plain.mp4")
    pixels = runFFmpeg(["-i", clip, "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"])
    size = frameWidth * frameHeight * 3 // 2
    self.assertEqual(frameTimesOf(tools, clip, 0).checksums,
      tuple(zlib.adler32(pixels[offset:offset + size], 0) for offset in range(0, 90 * size, size)))

  def testAStreamThatStartsBetweenKeyframesIsLoggedFromItsFirstKeyframe(self):
    # midGroup.ts lacks the first ten packets of whole.ts, whose second keyframe is its frame 30. While the file
    # is opened the decoder complains about the twenty packets before it; the decode itself reports nothing, and
    # puts out the pictures the whole stream has from that keyframe on.
    whole, cut = (frameTimesOf(tools, os.path.join(standardSources(), name), 0) for name in ("whole.ts", "midGroup.ts"))
    self.assertEqual(whole.timestamps.index(whole.keyframes[1]), 30)
    self.assertEqual((cut.checksums, cut.keyframes), (whole.checksums[30:], (cut.timestamps[0],)))
    video = videoOf("midGroup.ts")
    self.assertEqual((video["frameCount"], video["duration"], video["constantFrameRate"]), (30, "1", True))

  def testFrameTimesGoIntoTheCacheAndComeOutOfItWithTheirChecksums(self):
    times = frameTimesOf(tools, os.path.join(standardSources(), "late.mkv"), 0)
    self.assertEqual(FrameTimes.unpacked(times.packed()), times)
    self.assertEqual(len(times.checksums), 90)


class FrameTimesTests(unittest.TestCase):
  constant = FrameTimes(tuple(range(0, 9009, 1001)), Fraction(1, 30000), Fraction(30000, 1001), True,
    Fraction(9009, 30000), Fraction(0), (0,), None, None, None, None)
  variable = FrameTimes((100, 110, 120, 150, 160), Fraction(1, 100), Fraction(50, 7), False, Fraction(7, 10),
    Fraction(1), (100,), None, None, None, None)

  def testAConstantRateFrameIsOnScreenFromItsTimeUntilTheNext(self):
    self.assertEqual(self.constant.timeOf(2), Fraction(2002, 30000))
    self.assertEqual([self.constant.indexAt(time) for time in (Fraction(0), Fraction(2001, 30000), Fraction(2002, 30000),
      Fraction(3002, 30000))], [0, 1, 2, 2])

  def testAVariableRateFrameIsOnScreenFromItsOwnTimestampUntilTheNext(self):
    self.assertEqual([self.variable.timeOf(index) for index in range(5)],
      [Fraction(0), Fraction(1, 10), Fraction(1, 5), Fraction(1, 2), Fraction(3, 5)])
    self.assertEqual([self.variable.indexAt(time) for time in (Fraction(0), Fraction(19, 100), Fraction(1, 5),
      Fraction(49, 100), Fraction(1, 2), Fraction(2))], [0, 1, 2, 2, 3, 4])

  def testAFrameLeavesTheScreenWhenTheNextOneStartsAndTheLastAtTheClipsEnd(self):
    self.assertEqual([self.variable.endOf(index) for index in range(5)],
      [Fraction(1, 10), Fraction(1, 5), Fraction(1, 2), Fraction(3, 5), Fraction(7, 10)])
    self.assertEqual((self.constant.endOf(0), self.constant.endOf(8)), (Fraction(1001, 30000), Fraction(9009, 30000)))

  def testTheSeekPointIsTheKeyframeBeforeTheOneAFrameIsDecodedFromInContainerTime(self):
    # Frames every 0.1 s from 5 s of a container that starts at 2 s; keyframes every second. Frame 30, at 8 s, is
    # decoded from the keyframe at 8 s, so the seek goes to the one at 7 s, which is 5 s into the container.
    times = FrameTimes(tuple(range(500, 1000, 10)), Fraction(1, 100), Fraction(10), True, Fraction(5), Fraction(2),
      (500, 600, 700, 800, 900), None, None, None, None)
    self.assertEqual([times.seekPoint(index) for index in (30, 39, 40, 49)],
      [Fraction(5), Fraction(5), Fraction(6), Fraction(6)])

  def testAFrameNearTheStartIsDecodedFromTheStartWithoutASeek(self):
    times = FrameTimes(tuple(range(500, 1000, 10)), Fraction(1, 100), Fraction(10), True, Fraction(5), Fraction(2),
      (500, 550, 600, 700, 800, 900), None, None, None, None)
    # Frames 0 to 9 have no keyframe before theirs, or only the first; the one before frame 10's lies half a second
    # in, short of the second a seek keeps from the start; the one before frame 20's lies a whole second in.
    self.assertEqual([times.seekPoint(index) for index in (0, 5, 9, 10, 19)], [None] * 5)
    self.assertEqual((times.seekPoint(20), times.seekPoint(29)), (Fraction(4), Fraction(4)))


class FrameListTests(unittest.TestCase):
  """The rules alone, on a packet report and decoded timestamps written by hand: 25 frames a second in 1/100 s."""

  def report(self, packets):
    return {"streams": [{"time_base": "1/100", "r_frame_rate": "25/1"}], "format": {"start_time": "0.000000"},
      "packets": packets}

  def packet(self, timestamp, flags="___", **fields):
    return {"pts": timestamp, "dts": timestamp, "duration": 4, "flags": flags, **fields}

  def refusal(self, packets, decoded):
    with self.assertRaises(MediaError) as raised:
      frameTimesFrom("clip.mp4", self.report(packets), decoded, None, None, (None, None))
    return str(raised.exception)

  def testTheFramesAreThoseADecodePutsOutWhateverThePacketsAre(self):
    packets = [self.packet(-8, "KD_"), self.packet(-4, "_D_"), self.packet(0), self.packet(4), self.packet(8, "K__")]
    times = frameTimesFrom("clip.mp4", self.report(packets), [0, 4, 8], (11, 12, 13), True, (0, 3))
    self.assertEqual((times.timestamps, times.keyframes, times.isConstant, times.frameRate, times.duration,
      times.checksums), ((0, 4, 8), (-8, 8), True, Fraction(25), Fraction(3, 25), (11, 12, 13)))

  def testPacketsWithoutAPresentationTimeGiveKeyframesByTheirDecodingTime(self):
    packets = [{"dts": timestamp, "duration": 4, "flags": "K__" if timestamp % 40 == 0 else "___"}
      for timestamp in range(0, 80, 4)]
    times = frameTimesFrom("clip.avi", self.report(packets), list(range(0, 80, 4)), None, None, (None, None))
    self.assertEqual((times.count, times.keyframes), (20, (0, 40)))

  def testTwoFramesWithOneTimestampAreRefused(self):
    packets = [self.packet(0, "K__"), self.packet(4), self.packet(4)]
    self.assertEqual(self.refusal(packets, [0, 4, 4]), "the video stream of clip.mp4 puts out a frame with the "
      "timestamp 4 after one with 4; every frame needs a timestamp of its own, later than the one before")

  def testAVariableRateClipWhoseLastFrameHasNoDurationIsRefused(self):
    packets = [self.packet(0, "K__"), self.packet(4), {"pts": 20, "dts": 20, "flags": "___"}]
    self.assertEqual(self.refusal(packets, [0, 4, 20]), "the last frame of clip.mp4 has no duration, so the length "
      "of its variable-rate video is unknown")

  def testAClipWithEqualTimestampsAndAMissingDurationIsRefusedForTheTimestamps(self):
    packets = [self.packet(0, "K__"), {"pts": 4, "dts": 4, "flags": "___"}, self.packet(4)]
    self.assertEqual(self.refusal(packets, [0, 4, 4]), "the video stream of clip.mp4 puts out a frame with the "
      "timestamp 4 after one with 4; every frame needs a timestamp of its own, later than the one before")

  def testAStreamThatDecodesToNothingOrHasNoKeyframeIsRefused(self):
    self.assertEqual(self.refusal([self.packet(0, "K__")], []), "the video stream of clip.mp4 decodes to no frames")
    self.assertEqual(self.refusal([self.packet(0), self.packet(4)], [0, 4]), "the video stream of clip.mp4 has no "
      "keyframe a decode could start from")


if __name__ == "__main__":
  unittest.main()
