import os
import tempfile
import time
import unittest
from multiprocessing.connection import Listener

from syntheticMedia import newTools, standardSources, tools
from videoEdit.mediaTools import (MediaError, SettingError, decoderComplaints, judgedErrors, ownRender, provenFrames,
  provenVersion, sourceFile)


class ReportedErrorTests(unittest.TestCase):
  """ffmpeg exits 0 after reading a damaged file; what it reports at error level is what tells."""

  def refusal(self, action):
    with self.assertRaises(MediaError) as raised:
      action()
    return str(raised.exception)

  def testADecodeThatReportsErrorsFailsWithFFmpegsWordsThoughItExitsZero(self):
    damaged = os.path.join(standardSources(), "damaged.mp4")
    reason = self.refusal(lambda: tools.runFFmpeg(["-i", damaged, "-map", "0:0", "-f", "null", "-"]))
    self.assertRegex(reason, r"\Affmpeg\.exe reported [0-9]+ errors, so what it read cannot be trusted; the first: "
      r"\[h264 @ [0-9a-f]+\] \[error\] ")
    self.assertEqual(len(reason.splitlines()), 6)

  def testErrorsAreSeenAmongTheLinesOfARunThatAlsoReports(self):
    damaged = os.path.join(standardSources(), "damaged.mp4")
    reason = self.refusal(lambda: tools.runFFmpeg(["-i", damaged, "-map", "0:0", "-vf", "showinfo", "-f", "null",
      "-"]))
    self.assertRegex(reason, r"\Affmpeg\.exe reported [0-9]+ errors, so what it read cannot be trusted; the first: "
      r"\[h264 @ [0-9a-f]+\] \[error\] ")
    self.assertNotIn("[info]", reason)

  def testTheSameDecodeOfTheIntactFileReportsNothingAndReturnsItsLines(self):
    intact = os.path.join(standardSources(), "plain.mp4")
    output, report = tools.runFFmpeg(["-i", intact, "-map", "0:0", "-vf", "showinfo", "-f", "null", "-"])
    self.assertEqual(sum(" [info] n:" in line for line in report.splitlines()), 90)
    self.assertEqual((output, judgedErrors(report, ownRender), [line for line in report.splitlines()
      if "[info] " not in line]), (b"", ([], []), []))

  def testWarningsAreNotErrors(self):
    # ffmpeg warns about the pixel format asked for here, and the run is sound.
    output, warnings = tools.runFFmpeg(["-f", "lavfi", "-i", "color=size=16x16:duration=0.1", "-pix_fmt", "yuvj420p",
      "-f", "null", "-"])
    self.assertEqual(output, b"")
    self.assertRegex(warnings, r"\[warning\] ")

  def testCountingOutputFailsOnReportedErrorsToo(self):
    damaged = os.path.join(standardSources(), "damaged.mp4")
    reason = self.refusal(lambda: tools.countFFmpegOutput(["-i", damaged, "-map", "0:0", "-f", "rawvideo", "-"]))
    self.assertRegex(reason, r"\Affmpeg\.exe reported [0-9]+ errors, so what it read cannot be trusted; the first: ")

  def testASeekFFmpegCouldNotMakeIsAFailureThoughFFmpegCallsItAWarning(self):
    with tempfile.TemporaryDirectory() as folder:
      clip = os.path.join(folder, "clip.flv")
      tools.runFFmpeg(["-f", "lavfi", "-i", "testsrc2=size=192x108:rate=30:duration=2", "-c:v", "libx264", "-bf", "2",
        "-g", "30", clip])
      reason = self.refusal(lambda: tools.runFFmpeg(["-ss", "0", "-i", clip, "-frames:v", "1", "-f", "null", "-"]))
    self.assertRegex(reason, r"\Affmpeg\.exe reported 1 errors, so what it read cannot be trusted; the first: "
      r"\[in#0/flv @ [0-9a-f]+\] \[warning\] could not seek to position 0\.[0-9]+\Z")

  def testAnExitWithAnErrorCarriesTheProgramsLastLines(self):
    absent = os.path.join(standardSources(), "absent.mp4")
    self.assertRegex(self.refusal(lambda: tools.runFFprobe(["-show_format", absent])),
      r"\Affprobe\.exe exited with 1: .*absent\.mp4: No such file or directory\Z")

  def testAStreamThatStartsBetweenKeyframesIsReadThoughItsDecoderComplainsWhileItIsOpened(self):
    # midGroup.ts starts twenty packets before its first keyframe: three complaints a packet from the look ffmpeg
    # takes at them to find out what the stream is, and none from the decode.
    clip = os.path.join(standardSources(), "midGroup.ts")
    _, report = tools.runFFmpeg(["-i", clip, "-map", "0:0", "-vf", "showinfo", "-f", "null", "-"])
    failures, allowed = judgedErrors(report, sourceFile)
    self.assertEqual((failures, len(allowed), sum(" [info] n:" in line for line in report.splitlines())), ([], 60, 30))
    # Read as a file this server rendered, where no decode would answer for those packets, each is a failure.
    self.assertEqual(judgedErrors(report, ownRender), (allowed, []))
    self.assertLess(max(report.index(line) for line in allowed), report.index("[info] Stream mapping:"))
    self.assertRegex(allowed[0], r"\A\[h264 @ [0-9a-f]+\] \[error\] non-existing PPS 0 referenced\Z")

  def testWhatADecoderSaysAfterASeekOntoAnOpenKeyframeFailsARunUnlessItsFramesAreProven(self):
    clip = os.path.join(standardSources(), "openGroups.ts")
    arguments = ["-copyts", "-ss", "3", "-i", clip, "-map", "0:0", "-frames:v", "1", "-f", "null", "-"]
    self.assertRegex(self.refusal(lambda: tools.runFFmpeg(arguments)), r"\Affmpeg\.exe reported 1 errors, so what it "
      r"read cannot be trusted; the first: \[h264 @ [0-9a-f]+\] \[error\] mmco: unref short failure\Z")
    _, report = tools.runFFmpeg(arguments, reads=provenFrames)
    self.assertEqual(decoderComplaints(report), "; the decoder reported: mmco: unref short failure")


class JudgedErrorTests(unittest.TestCase):
  """Reports written by hand, as ffmpeg writes them with every line's level stated."""
  opened = ["[info] Input #0, mpegts, from 'clip.ts':", "[info]   Duration: 00:00:02.00, start: 1.400000",
    "[info]   Stream #0:0[0x100]: Video: h264 (High) ([27][0][0][0] / 0x001B), yuv420p(progressive), 192x108, 30 fps",
    "[info]   Stream #0:1[0x101](eng): Audio: mp2 ([3][0][0][0] / 0x0003), 48000 Hz, stereo, s16p, 128 kb/s"]
  written = ["[info] Output #0, mp4, to 'out.mp4':", "[info]   Stream #0:0: Video: h264 (avc1 / 0x31637661), yuv420p",
    "[info]   Stream #0:1: Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo, fltp, 128 kb/s"]
  mapping = ["[info] Stream mapping:", "[info]   Stream #0:0 -> #0:0 (h264 (native) -> h264 (libx264))"]
  complaint = "[h264 @ 000001eb581899c0] [error] non-existing PPS 0 referenced"

  def judged(self, lines, reads):
    return judgedErrors("\n".join(lines), reads)

  def testWhatADecoderSaysWhileASourceFileIsOpenedIsNoFailure(self):
    # The complaints of the look at a file's first packets come before the file is described.
    lines = [self.complaint, *self.opened, *self.mapping]
    self.assertEqual([self.judged(lines, reads) for reads in (sourceFile, provenFrames)], [([], [self.complaint])] * 2)

  def testWhatADecoderSaysDuringTheDecodeIsAFailureUnlessTheFramesAreProven(self):
    lines = [*self.opened, *self.mapping, self.complaint, "[mp2 @ 00000000deadbeef] [fatal] Header missing"]
    self.assertEqual(self.judged(lines, sourceFile), (lines[-2:], []))
    self.assertEqual(self.judged(lines, provenFrames), ([], lines[-2:]))

  def testWhatADecoderSaysOfAFileThisServerRenderedIsAFailureWhereverItStands(self):
    lines = [self.complaint, *self.opened, *self.mapping, self.complaint]
    self.assertEqual(self.judged(lines, ownRender), ([self.complaint] * 2, []))

  def testWhatAnyOtherPartSaysIsAFailureWhereverItStands(self):
    others = ["[mpegts @ 000001eb58189000] [error] Packet corrupt (stream = 0, dts = 153000).",
      "[in#0/mpegts @ 000001eb58189000] [error] Error during demuxing: Invalid data found when processing input",
      "[vist#0:0/h264 @ 000001eb58189000] [error] Error submitting packet to decoder: Invalid data found",
      "[libx264 @ 000001eb58189000] [error] malloc of size 1048576 failed", "[error] Conversion failed!",
      "[out#0/mp4 @ 000001eb58189000] [fatal] Error writing trailer: No space left on device"]
    self.assertEqual(self.judged([*others, *self.opened, *self.mapping, *others], provenFrames), (others * 2, []))

  def testAnEncoderNamedAsAStreamOfTheOutputGetsNoAllowance(self):
    # The output's sound is AAC; the input has none, so an [aac] line is the encoder's.
    line = "[aac @ 000001eb58189000] [error] Input contains (near) NaN/+-Inf"
    self.assertEqual(self.judged([*self.opened, *self.written, *self.mapping, line], provenFrames), ([line], []))

  def testAStreamReadByADemuxerNamedAsItsDecoderGetsNoAllowance(self):
    lines = [self.complaint, "[info] Input #0, h264, from 'clip.h264':",
      "[info]   Stream #0:0: Video: h264 (High), yuv420p(progressive), 192x108, 30 fps", *self.mapping]
    self.assertEqual(self.judged(lines, provenFrames), ([self.complaint], []))

  def testAFormatOfSeveralNamesIsKnownByEach(self):
    lines = ["[mov @ 000001eb58189000] [error] moov atom not found", "[info] Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'c.mov':",
      "[info]   Stream #0:0[0x1](und): Video: mov (avc1 / 0x31637661), yuv420p, 192x108", *self.mapping]
    self.assertEqual(self.judged(lines, provenFrames), (lines[:1], []))

  def testWhatFFmpegOnlyWarnsOfAndCannotBeTrustedAfterIsAFailureThoughTheFramesAreProven(self):
    # A seek that failed, a time that does not rise, a packet its container marks as damaged and a frame its
    # decoder marks so.
    warnings = ["[in#0/flv @ 000001eb58189000] [warning] could not seek to position 0.033",
      "[vost#0:0/copy @ 000001eb58189000] [warning] Non-monotonic DTS; previous: 3000, current: 2000; changing to 3001.",
      "[mpegts @ 000001eb58189000] [warning] Packet corrupt (stream = 0, dts = 216000).",
      "[in#0/mpegts @ 000001eb58189000] [warning] corrupt input packet in stream 0",
      "[vist#0:0/h264 @ 000001eb58189000] [warning] corrupt decoded frame"]
    self.assertEqual(self.judged([*self.opened, *self.mapping, *warnings,
      "[h264 @ 000001eb58189000] [warning] Increasing reorder buffer"], provenFrames), (warnings, []))

  def testTheComplaintsOfAProvenRunAreNamedOnceEach(self):
    report = "\n".join([*self.opened, *self.mapping, self.complaint, self.complaint,
      "[h264 @ 000001eb581899c0] [error] no frame!"])
    self.assertEqual(decoderComplaints(report), "; the decoder reported: non-existing PPS 0 referenced; no frame!")
    self.assertEqual(decoderComplaints("\n".join([*self.opened, *self.mapping])), "")


class StallTests(unittest.TestCase):
  def testARunThatStandsStillIsStoppedAndSaysSo(self):
    quick = newTools(stallLimit=3)
    address = rf"\\.\pipe\reelwrightStall{os.getpid()}"
    # A pipe nobody writes to stands in for a file on a share that has stopped answering.
    with Listener(address, family="AF_PIPE"):
      started = time.monotonic()
      with self.assertRaises(MediaError) as raised:
        quick.runFFmpeg(["-i", address, "-f", "null", "-"])
      waited = time.monotonic() - started
    self.assertEqual(str(raised.exception), "ffmpeg.exe was stopped: for 3 seconds it read nothing, wrote nothing "
      "and used no processor time, as when the drive or share its file is on stops answering")
    self.assertTrue(3 <= waited < 8, waited)

  def testCountingOutputStopsAStalledRunToo(self):
    quick = newTools(stallLimit=3)
    address = rf"\\.\pipe\reelwrightStallCount{os.getpid()}"
    with Listener(address, family="AF_PIPE"):
      with self.assertRaises(MediaError) as raised:
        quick.countFFmpegOutput(["-i", address, "-f", "s16le", "-"])
    self.assertEqual(str(raised.exception), "ffmpeg.exe was stopped: for 3 seconds it read nothing, wrote nothing "
      "and used no processor time, as when the drive or share its file is on stops answering")

  def testWorkThatTakesLongerThanTheLimitRunsToItsEnd(self):
    quick = newTools(stallLimit=1)
    started = time.monotonic()
    output, _ = quick.runFFmpeg(["-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=20", "-c:v", "libx264",
      "-preset", "slow", "-f", "null", "-"])
    self.assertEqual(output, b"")
    self.assertGreater(time.monotonic() - started, 3)


class PixelFormatTests(unittest.TestCase):
  def testAPixelFormatHasItsDepthWhetherItIsRGBHoldsAlphaIsGreyAndIsAPalettes(self):
    self.assertEqual([tuple(tools.pixelFormat(name)) for name in ("yuv420p", "yuvj420p", "yuv444p10le", "rgb24", "gbrp",
      "pal8", "gray", "rgba", "yuva420p", "ya8", "nv12", "monob")], [(8, False, False, False, False),
      (8, False, False, False, False), (10, False, False, False, False), (8, True, False, False, False),
      (8, True, False, False, False), (8, True, True, False, True), (8, False, False, True, False),
      (8, True, True, False, False), (8, False, True, False, False), (8, False, True, True, False),
      (8, False, False, False, False), (1, False, False, True, False)])

  def testAnUnknownPixelFormatIsRefused(self):
    with self.assertRaises(MediaError) as raised:
      tools.pixelFormat("yuv999p")
    self.assertEqual(str(raised.exception), "ffprobe does not know the pixel format yuv999p")


class VersionTests(unittest.TestCase):
  def testOnlyTheProvenFFmpegIsAccepted(self):
    self.assertEqual([provenVersion(f"ffmpeg version {version} Copyright", "ffmpeg.exe") for version in
      ("9.1", "9.1-full_build-www.gyan.dev")], ["9.1", "9.1-full_build-www.gyan.dev"])
    for banner, reason in (("ffmpeg version 9.10 Copyright", "ffmpeg.exe is ffmpeg 9.10; this server is proven on "
        "ffmpeg 9.1 and refuses another until its tests have passed on it"),
        ("\nffmpeg version 9.1", "ffmpeg.exe does not state its version")):
      with self.assertRaises(SettingError) as raised:
        provenVersion(banner, "ffmpeg.exe")
      self.assertEqual(str(raised.exception), reason)


if __name__ == "__main__":
  unittest.main()
