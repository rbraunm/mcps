"""What ffprobe measures about one media file: its streams' facts and the timestamp of every video frame."""
import bisect
import dataclasses
import datetime
import hashlib
import json
import os
import re
from decimal import Decimal
from fractions import Fraction

from videoEdit.exactTime import ExactRatio, ExactTime
from videoEdit.mediaTools import MediaError
from videoEdit.strictModel import StrictModel


# ashowinfo counts a frame's timestamp in samples.
firstShownSample = re.compile(r"\[Parsed_ashowinfo_0 @ [^\]]+\] n:0 pts:(-?\d+) ")
interlacedFieldOrders = ("tt", "bb", "tb", "bt")
highDynamicRangeTransfers = ("smpte2084", "arib-std-b67")


class Identity(StrictModel):
  """A file as it was when logged. The hash is its content; size and modified time are what a later look can check
  without reading the file."""
  sha256: str
  size: int
  modified: str


class Colour(StrictModel):
  matrix: str
  range: str
  primaries: str
  transfer: str


class VideoFacts(StrictModel):
  codec: str
  width: int
  height: int
  pixelFormat: str
  bitDepth: int
  colour: Colour
  sampleAspectRatio: ExactRatio
  rotation: int
  fieldOrder: str
  frameRate: ExactRatio
  constantFrameRate: bool
  frameCount: int
  startTime: ExactTime
  duration: ExactTime


class AudioFacts(StrictModel):
  codec: str
  sampleRate: int
  channels: int
  channelLayout: str
  startTime: ExactTime
  duration: ExactTime


class MediaFacts(StrictModel):
  identity: Identity
  container: str
  video: VideoFacts | None
  audio: AudioFacts | None


@dataclasses.dataclass(frozen=True)
class FrameTimes:
  """Frame n of a video stream: where it sits in the container, and its time counted from the first frame."""
  timestamps: tuple
  timeBase: Fraction
  frameRate: Fraction
  isConstant: bool
  duration: Fraction
  containerStart: Fraction

  @property
  def count(self):
    return len(self.timestamps)

  def timeOf(self, index):
    if self.isConstant:
      return index / self.frameRate
    return (self.timestamps[index] - self.timestamps[0]) * self.timeBase

  def indexAt(self, time):
    """The frame on screen at a time: the last one that starts at or before it."""
    if self.isConstant:
      return time.numerator * self.frameRate.numerator // (time.denominator * self.frameRate.denominator)
    offset = time / self.timeBase + self.timestamps[0]
    return bisect.bisect_right(self.timestamps, offset) - 1

  def seekPoint(self, index):
    """A container time between the frame and the one before it, so a seek there starts output at the frame; None for
    the first frame, which needs no seek."""
    if index == 0:
      return None
    middle = Fraction(self.timestamps[index] + self.timestamps[index - 1], 2)
    return middle * self.timeBase - self.containerStart


@dataclasses.dataclass(frozen=True)
class Measurement:
  facts: MediaFacts
  frameTimes: FrameTimes | None


def stampOf(path):
  """(size, modified time as UTC text to the nanosecond) of a file."""
  status = os.stat(path)
  seconds, nanoseconds = divmod(status.st_mtime_ns, 10 ** 9)
  moment = datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc)
  return status.st_size, f"{moment:%Y-%m-%dT%H:%M:%S}.{nanoseconds:09d}Z"


def hashOf(path):
  digest = hashlib.sha256()
  with open(path, "rb") as mediaFile:
    while block := mediaFile.read(1 << 20):
      digest.update(block)
  return digest.hexdigest()


def identityOf(path):
  size, modified = stampOf(path)
  identity = Identity(sha256=hashOf(path), size=size, modified=modified)
  if stampOf(path) != (size, modified):
    raise MediaError(f"{path} changed while it was being read")
  return identity


def rotationOf(stream):
  rotations = [sideData["rotation"] for sideData in stream.get("side_data_list", ()) if "rotation" in sideData]
  if len(rotations) > 1:
    raise MediaError(f"the video stream carries {len(rotations)} rotations")
  rotation = rotations[0] if rotations else 0
  if rotation != int(rotation) or rotation % 90 != 0:
    raise MediaError(f"the video stream is rotated by {rotation} degrees; only quarter turns are handled")
  return int(rotation) % 360


def sampleAspectRatioOf(stream):
  # ffprobe leaves the ratio out, or gives 0:1, when the file does not state one, which means square pixels.
  numerator, denominator = (int(part) for part in stream.get("sample_aspect_ratio", "1:1").split(":"))
  return Fraction(numerator, denominator) if numerator else Fraction(1)


def frameTimesOf(tools, path):
  """The frame times of a file's one video stream, from the timestamp of every packet."""
  output, _ = tools.runFFprobe(["-v", "error", "-select_streams", "V", "-show_entries",
    "stream=time_base,r_frame_rate:format=start_time:packet=pts,duration", "-of", "json", path])
  report = json.loads(output)
  if len(report["streams"]) != 1:
    raise MediaError(f"{path} has {len(report['streams'])} video streams where one was expected")
  timeBase, nominalRate = (Fraction(report["streams"][0][key]) for key in ("time_base", "r_frame_rate"))
  if any("pts" not in packet for packet in report["packets"]):
    raise MediaError(f"the video stream of {path} has a frame without a timestamp")
  packets = sorted((packet["pts"], packet.get("duration")) for packet in report["packets"])
  timestamps = tuple(timestamp for timestamp, _ in packets)
  if not timestamps or len(set(timestamps)) != len(timestamps):
    raise MediaError(f"the video stream of {path} has no frames, or two frames with one timestamp")
  ticksPerFrame = 1 / (nominalRate * timeBase)
  # Matroska rounds timestamps to its time base, so a constant rate shows as timestamps within one tick of the grid.
  isConstant = all(abs(timestamp - timestamps[0] - index * ticksPerFrame) < 1
    for index, timestamp in enumerate(timestamps))
  if isConstant:
    duration = len(timestamps) / nominalRate
  else:
    lastTimestamp, lastDuration = packets[-1]
    if not lastDuration:
      raise MediaError(f"the last frame of {path} has no duration, so the length of its variable-rate video is unknown")
    duration = (lastTimestamp + lastDuration - timestamps[0]) * timeBase
  # A container without a start time is one ffmpeg seeks in from zero.
  containerStart = Fraction(Decimal(report["format"].get("start_time", "0")))
  return FrameTimes(timestamps, timeBase, nominalRate if isConstant else len(timestamps) / duration, isConstant,
    duration, containerStart)


def measureVideo(tools, path, stream):
  """The stream's facts, refused for the kinds of video nothing here handles yet, with what was found."""
  fieldOrder = stream.get("field_order", "unknown")
  if fieldOrder in interlacedFieldOrders:
    raise MediaError(f"{path} is interlaced (field order {fieldOrder}); interlaced video is not handled")
  bitDepth = tools.bitDepthOf(stream["pix_fmt"])
  if bitDepth != 8:
    raise MediaError(f"{path} has {bitDepth}-bit video (pixel format {stream['pix_fmt']}); only 8-bit video is handled")
  # ffprobe leaves a colour tag out when the file does not carry it.
  colour = Colour(matrix=stream.get("color_space", "unknown"), range=stream.get("color_range", "unknown"),
    primaries=stream.get("color_primaries", "unknown"), transfer=stream.get("color_transfer", "unknown"))
  if colour.transfer in highDynamicRangeTransfers:
    raise MediaError(f"{path} is high dynamic range video (transfer {colour.transfer}); it is not handled")
  frameTimes = frameTimesOf(tools, path)
  facts = VideoFacts(codec=stream["codec_name"], width=stream["width"], height=stream["height"],
    pixelFormat=stream["pix_fmt"], bitDepth=bitDepth, colour=colour, sampleAspectRatio=sampleAspectRatioOf(stream),
    rotation=rotationOf(stream), fieldOrder=fieldOrder, frameRate=frameTimes.frameRate,
    constantFrameRate=frameTimes.isConstant, frameCount=frameTimes.count,
    startTime=frameTimes.timestamps[0] * frameTimes.timeBase, duration=frameTimes.duration)
  return facts, frameTimes


def measureAudio(tools, path, stream):
  """Start and length are those of the decoded sound: packets also carry an encoder's priming and padding."""
  selection = ["-copyts", "-i", path, "-map", f"0:{stream['index']}"]
  _, errors = tools.runFFmpeg(["-v", "info", "-nostats", *selection, "-af", "ashowinfo", "-frames:a", "1", "-f", "null",
    "-"])
  firstFrames = firstShownSample.findall(errors)
  if len(firstFrames) != 1:
    raise MediaError(f"the audio stream of {path} decoded to {len(firstFrames)} first frames")
  channels, sampleRate = stream["channels"], int(stream["sample_rate"])
  byteCount = tools.countFFmpegOutput(["-v", "error", *selection, "-f", "s16le", "-"])
  return AudioFacts(codec=stream["codec_name"], sampleRate=sampleRate, channels=channels,
    channelLayout=stream.get("channel_layout", "unknown"), startTime=Fraction(int(firstFrames[0]), sampleRate),
    duration=Fraction(byteCount, 2 * channels * sampleRate))


def onlyStream(streams, kind, path):
  if len(streams) > 1:
    found = ", ".join(f"stream {stream['index']} {stream['codec_name']}" for stream in streams)
    raise MediaError(f"{path} has {len(streams)} {kind} streams ({found}); a source has at most one")
  return streams[0] if streams else None


def measure(tools, path):
  if not os.path.isfile(path):
    raise MediaError(f"{path} is not a file")
  output, _ = tools.runFFprobe(["-v", "error", "-show_format", "-show_streams", "-of", "json", path])
  report = json.loads(output)
  streams = [stream for stream in report["streams"] if not stream["disposition"]["attached_pic"]]
  video = onlyStream([stream for stream in streams if stream["codec_type"] == "video"], "video", path)
  audio = onlyStream([stream for stream in streams if stream["codec_type"] == "audio"], "audio", path)
  if video is None and audio is None:
    raise MediaError(f"{path} has neither a video nor an audio stream")
  videoFacts, frameTimes = measureVideo(tools, path, video) if video else (None, None)
  facts = MediaFacts(identity=identityOf(path), container=report["format"]["format_name"], video=videoFacts,
    audio=measureAudio(tools, path, audio) if audio else None)
  return Measurement(facts, frameTimes)
