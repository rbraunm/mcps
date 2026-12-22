"""What is measured about one media file: its streams' facts and the time of every video frame. The frames of a
stream are the frames a decode puts out, with the timestamps it gives them: a file can hold packets that never
become frames (those an MP4's edit list cuts away, those before a stream's first keyframe) and frames whose packets
carry no timestamp (AVI), so packets alone do not say what a picture tool will get."""
import bisect
import dataclasses
import json
import os
import re
from decimal import Decimal
from fractions import Fraction

from videoEdit import sourceColour
from videoEdit.exactTime import ExactRatio, ExactTime
from videoEdit.mediaCache import hashOf, stampOf
from videoEdit.mediaTools import MediaError, ownRender
from videoEdit.strictModel import StrictModel


# ashowinfo counts a frame's timestamp in samples.
firstShownSample = re.compile(r"\[Parsed_ashowinfo_0 @ [^\]]+\] \[info\] n:0 pts:(-?[0-9]+) ")
shownFrame = re.compile(
  r"\[Parsed_showinfo_([0-9]+) @ [^\]]+\] \[info\] n:\s*([0-9]+) pts:\s*(-?[0-9]+) .*? checksum:([0-9A-F]+) ")
interlacedFieldOrders = ("tt", "bb", "tb", "bt")
highDynamicRangeTransfers = ("smpte2084", "arib-std-b67")
frameRule = 2
# ffmpeg seeks up to 3/23 of a second before the time asked for when frames are stored out of order, and a seek to
# before a stream's start fails and leaves the file somewhere else; a second from the start, a decode simply starts
# at the start.
seekMargin = Fraction(1)


class Identity(StrictModel):
  """A file's content, which is the same on every machine: its hash and its size. Where the file lies and when it
  was last written are facts of one machine and are kept in that machine's media cache."""
  sha256: str
  size: int


class Colour(StrictModel):
  matrix: str
  range: str
  primaries: str
  transfer: str


class VideoFacts(StrictModel):
  stream: int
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
  stream: int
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
  """Frame n of a video stream: where it sits in the container, and its time counted from the first frame.
  keyframes are the timestamps a decode can start from. checksums holds, per frame, the checksum of its pixels as
  the whole decode at logging put them out, by which every later use of the frame is proven; None for a file this
  server rendered, whose frames are not decoded to learn their times."""
  timestamps: tuple
  timeBase: Fraction
  frameRate: Fraction
  isConstant: bool
  duration: Fraction
  containerStart: Fraction
  keyframes: tuple
  checksums: tuple | None

  @property
  def count(self):
    return len(self.timestamps)

  def timeOf(self, index):
    if self.isConstant:
      return index / self.frameRate
    return (self.timestamps[index] - self.timestamps[0]) * self.timeBase

  def endOf(self, index):
    """The time a frame leaves the screen: the next frame's time, and for the last frame the clip's end."""
    return self.timeOf(index + 1) if index + 1 < self.count else self.duration

  def indexAt(self, time):
    """The frame on screen at a time: the last one that starts at or before it."""
    if self.isConstant:
      return time.numerator * self.frameRate.numerator // (time.denominator * self.frameRate.denominator)
    offset = time / self.timeBase + self.timestamps[0]
    return bisect.bisect_right(self.timestamps, offset) - 1

  def seekPoint(self, index):
    """The container time to seek to before decoding towards a frame, or None to decode from the start. It is the
    time of the keyframe before the one the frame is decoded from: a demuxer lands near the time asked for, not on
    it, and landing a keyframe early only costs decoding, while landing late loses the frame."""
    earlier = bisect.bisect_right(self.keyframes, self.timestamps[index]) - 2
    if earlier < 0:
      return None
    first = min(self.keyframes[0], self.timestamps[0])
    if (self.keyframes[earlier] - first) * self.timeBase < seekMargin:
      return None
    return self.keyframes[earlier] * self.timeBase - self.containerStart

  def packed(self):
    return {"timestamps": list(self.timestamps), "keyframes": list(self.keyframes), "isConstant": self.isConstant,
      "checksums": list(self.checksums),
      **{name: str(getattr(self, name)) for name in ("timeBase", "frameRate", "duration", "containerStart")}}

  @classmethod
  def unpacked(cls, packed):
    return cls(tuple(packed["timestamps"]), Fraction(packed["timeBase"]), Fraction(packed["frameRate"]),
      packed["isConstant"], Fraction(packed["duration"]), Fraction(packed["containerStart"]), tuple(packed["keyframes"]),
      tuple(packed["checksums"]))


def rotationOf(path, stream):
  rotations = [sideData["rotation"] for sideData in stream.get("side_data_list", ()) if "rotation" in sideData]
  if len(rotations) > 1:
    raise MediaError(f"the video of {path} carries {len(rotations)} rotations")
  rotation = rotations[0] if rotations else 0
  if rotation != int(rotation) or rotation % 90 != 0:
    raise MediaError(f"the video of {path} is rotated by {rotation} degrees; only quarter turns are handled")
  return int(rotation) % 360


def sampleAspectRatioOf(stream):
  # ffprobe leaves the ratio out, or gives 0:1, when the file does not state one, which means square pixels.
  numerator, denominator = (int(part) for part in stream.get("sample_aspect_ratio", "1:1").split(":"))
  return Fraction(numerator, denominator) if numerator else Fraction(1)


def shownFrames(report):
  """[(number of the showinfo filter in its graph, the frame's number there, its timestamp, the checksum of its
  pixels)] of every frame a report's showinfo lines tell of, in the order the lines came."""
  return [(int(number), int(count), int(timestamp), int(checksum, 16))
    for number, count, timestamp, checksum in shownFrame.findall(report)]


def decodedFrames(tools, path, stream):
  """(timestamp, checksum of its pixels) of every frame a decode of the whole stream puts out, in the order they
  come out. Nothing a decoder says during this decode is let pass: the checksums are what every later use of a
  frame is proven against."""
  _, report = tools.runFFmpeg(["-copyts", "-i", path, "-map", f"0:{stream}", "-vf", "showinfo", "-f", "null", "-"])
  return [(timestamp, checksum) for _, _, timestamp, checksum in shownFrames(report)]


def frameTimesFrom(path, report, decoded, checksums):
  """Frame times from ffprobe's report of a stream's packets and the timestamps a decode put out, with the
  checksums of the frames when they were decoded for it."""
  timeBase, nominalRate = (Fraction(report["streams"][0][key]) for key in ("time_base", "r_frame_rate"))
  if not decoded:
    raise MediaError(f"the video stream of {path} decodes to no frames")
  for earlier, later in zip(decoded, decoded[1:]):
    if later <= earlier:
      raise MediaError(f"the video stream of {path} puts out a frame with the timestamp {later} after one with "
        f"{earlier}; every frame needs a timestamp of its own, later than the one before")
  timestamps = tuple(decoded)
  # A packet's presentation time, and where the container gives none (AVI) its decoding time, which is no later.
  packets = [(packet.get("pts", packet.get("dts")), packet) for packet in report["packets"]]
  keyframes = tuple(sorted({time for time, packet in packets if time is not None and packet["flags"].startswith("K")}))
  if not keyframes:
    raise MediaError(f"the video stream of {path} has no keyframe a decode could start from")
  ticksPerFrame = 1 / (nominalRate * timeBase)
  # Matroska rounds timestamps to its time base, so a constant rate shows as timestamps within one tick of the grid.
  # The comparison is made in whole numbers, both sides times the denominator: a long clip has many frames.
  isConstant = all(abs((timestamp - timestamps[0]) * ticksPerFrame.denominator - index * ticksPerFrame.numerator)
    < ticksPerFrame.denominator for index, timestamp in enumerate(timestamps))
  if isConstant:
    duration = len(timestamps) / nominalRate
  else:
    lastDurations = [packet.get("duration") for time, packet in packets if time == timestamps[-1]]
    if len(lastDurations) != 1 or not lastDurations[0]:
      raise MediaError(f"the last frame of {path} has no duration, so the length of its variable-rate video is unknown")
    duration = (timestamps[-1] + lastDurations[0] - timestamps[0]) * timeBase
  # A container without a start time is one ffmpeg seeks in from zero.
  containerStart = Fraction(Decimal(report["format"].get("start_time", "0")))
  return FrameTimes(timestamps, timeBase, nominalRate if isConstant else len(timestamps) / duration, isConstant,
    duration, containerStart, keyframes, checksums)


def frameTimesOf(tools, path, stream):
  """The frame times of a video stream, measured: its packets from ffprobe and one whole decode."""
  output, _ = tools.runFFprobe(["-select_streams", str(stream), "-show_entries",
    "stream=time_base,r_frame_rate:format=start_time:packet=pts,dts,duration,flags", "-of", "json", path])
  decoded = decodedFrames(tools, path, stream)
  return frameTimesFrom(path, json.loads(output), [timestamp for timestamp, _ in decoded],
    tuple(checksum for _, checksum in decoded))


def measuredBy(tools):
  """What decides the frame times read from a content beside the content itself; the cache keeps them under both."""
  return f"ffmpeg {tools.version}, frame rule {frameRule}"


def knownFrameTimes(tools, path, sha256, stream):
  """The frame times of a stream of a file whose content is known, measured once on this machine and then kept in
  its media cache under the content's hash."""
  kept = tools.cache.frameTimes(sha256, stream, measuredBy(tools))
  if kept is not None:
    return FrameTimes.unpacked(kept)
  frameTimes = frameTimesOf(tools, path, stream)
  tools.cache.storeFrameTimes(sha256, stream, measuredBy(tools), frameTimes.packed())
  return frameTimes


def renderedFrameTimes(tools, path):
  """(the frame times of a file this server rendered, the (presentation, decoding) time of each of its packets as
  they lie in the file), from its packets alone: every packet of such a file becomes a frame, so nothing needs
  decoding, and nothing of it is kept in the media cache."""
  output, _ = tools.runFFprobe(["-select_streams", "v:0", "-show_entries",
    "stream=time_base,r_frame_rate:format=start_time:packet=pts,dts,duration,flags", "-of", "json", path],
    reads=ownRender)
  report = json.loads(output)
  packets = [(packet["pts"], packet["dts"]) for packet in report["packets"]]
  return frameTimesFrom(path, report, sorted(shown for shown, _ in packets), None), packets


def measureVideo(tools, path, stream, sha256):
  """The stream's facts, its frame times and whether those were measured now (they are not when this machine's cache
  already holds them for the content); refused for the kinds of video nothing here handles yet, with what was
  found."""
  # ffprobe leaves these out when the look it takes at the file's first packets finds no picture it can decode.
  if not all(stream.get(key) for key in ("pix_fmt", "width", "height")):
    raise MediaError(f"ffprobe could not tell the frame size and pixel format of the video of {path}: nothing of "
      "what it read of the stream could be decoded")
  fieldOrder = stream.get("field_order", "unknown")
  if fieldOrder in interlacedFieldOrders:
    raise MediaError(f"{path} is interlaced (field order {fieldOrder}); interlaced video is not handled")
  bitDepth, _, _ = tools.pixelFormat(stream["pix_fmt"])
  if bitDepth != 8:
    raise MediaError(f"{path} has {bitDepth}-bit video (pixel format {stream['pix_fmt']}); only 8-bit video is handled")
  # ffprobe leaves a colour tag out when the file does not carry it.
  colour = Colour(matrix=stream.get("color_space", "unknown"), range=stream.get("color_range", "unknown"),
    primaries=stream.get("color_primaries", "unknown"), transfer=stream.get("color_transfer", "unknown"))
  if colour.transfer in highDynamicRangeTransfers:
    raise MediaError(f"{path} is high dynamic range video (transfer {colour.transfer}); it is not handled")
  kept = tools.cache.frameTimes(sha256, stream["index"], measuredBy(tools))
  frameTimes = frameTimesOf(tools, path, stream["index"]) if kept is None else FrameTimes.unpacked(kept)
  facts = VideoFacts(stream=stream["index"], codec=stream["codec_name"], width=stream["width"], height=stream["height"],
    pixelFormat=stream["pix_fmt"], bitDepth=bitDepth, colour=colour, sampleAspectRatio=sampleAspectRatioOf(stream),
    rotation=rotationOf(path, stream), fieldOrder=fieldOrder, frameRate=frameTimes.frameRate,
    constantFrameRate=frameTimes.isConstant, frameCount=frameTimes.count,
    startTime=frameTimes.timestamps[0] * frameTimes.timeBase, duration=frameTimes.duration)
  try:
    sourceColour.colourOf(tools, facts)
  except MediaError as error:
    raise MediaError(f"{path} is refused: {error}") from error
  return facts, frameTimes, kept is None


def measureAudio(tools, path, stream):
  """Start and length are those of the decoded sound: packets also carry an encoder's priming and padding."""
  selection = ["-copyts", "-i", path, "-map", f"0:{stream['index']}"]
  _, report = tools.runFFmpeg([*selection, "-af", "ashowinfo", "-frames:a", "1", "-f", "null", "-"])
  firstFrames = firstShownSample.findall(report)
  if len(firstFrames) != 1:
    raise MediaError(f"the audio stream of {path} decoded to {len(firstFrames)} first frames")
  channels, sampleRate = stream["channels"], int(stream["sample_rate"])
  byteCount = tools.countFFmpegOutput([*selection, "-f", "s16le", "-"])
  return AudioFacts(stream=stream["index"], codec=stream["codec_name"], sampleRate=sampleRate, channels=channels,
    channelLayout=stream.get("channel_layout", "unknown"), startTime=Fraction(int(firstFrames[0]), sampleRate),
    duration=Fraction(byteCount, 2 * channels * sampleRate))


def described(streams):
  return ", ".join(f"stream {stream['index']} {stream['codec_name']}"
    + (f" \"{stream['tags']['title']}\"" if stream.get("tags", {}).get("title") else "") for stream in streams)


def chosenStream(streams, kind, chosen, path):
  """The stream of a kind a source uses: the only one, or the one named by its number in the file. A file with
  several is refused until one is named; none is ever picked for the caller."""
  ofKind = [stream for stream in streams if stream["codec_type"] == kind]
  if chosen is None:
    if len(ofKind) > 1:
      raise MediaError(f"{path} has {len(ofKind)} {kind} streams ({described(ofKind)}); name the one to use as "
        f"{kind}Stream")
    return ofKind[0] if ofKind else None
  named = [stream for stream in ofKind if stream["index"] == chosen]
  if not named:
    raise MediaError(f"{path} has no {kind} stream {chosen}; its {kind} streams are: {described(ofKind) or 'none'}")
  return named[0]


def measure(tools, path, videoStream=None, audioStream=None, soundOnly=False):
  """Measures a file and remembers its content and frame times in this machine's media cache. soundOnly leaves the
  picture of a file out, for a song. The file is read several times over; the stamp taken before the first read and
  after the last spans them all, and nothing is remembered of a file that changed in between."""
  if not os.path.isfile(path):
    raise MediaError(f"{path} is not a file")
  stamp = stampOf(path)
  sha256 = hashOf(path)
  output, _ = tools.runFFprobe(["-show_format", "-show_streams", "-of", "json", path])
  report = json.loads(output)
  streams = [stream for stream in report["streams"] if not stream["disposition"]["attached_pic"]]
  video = None if soundOnly else chosenStream(streams, "video", videoStream, path)
  audio = chosenStream(streams, "audio", audioStream, path)
  if video is None and audio is None:
    raise MediaError(f"{path} has no audio" if soundOnly else f"{path} has neither a video nor an audio stream")
  videoFacts, frameTimes, measuredNow = measureVideo(tools, path, video, sha256) if video else (None, None, False)
  audioFacts = measureAudio(tools, path, audio) if audio else None
  if stampOf(path) != stamp:
    raise MediaError(f"{path} changed while it was being read")
  tools.cache.remember(path, stamp, sha256)
  if measuredNow:
    tools.cache.storeFrameTimes(sha256, videoFacts.stream, measuredBy(tools), frameTimes.packed())
  return MediaFacts(identity=Identity(sha256=sha256, size=stamp[0]), container=report["format"]["format_name"],
    video=videoFacts, audio=audioFacts)
