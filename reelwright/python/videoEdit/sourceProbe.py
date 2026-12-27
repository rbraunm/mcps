"""What is measured about one media file: its streams' facts and the time of every video frame. The frames of a
stream are the frames a decode puts out, with the timestamps it gives them: a file can hold packets that never
become frames (those an MP4's edit list cuts away, those before a stream's first keyframe) and frames whose packets
carry no timestamp (AVI), so packets alone do not say what a picture tool will get."""
import bisect
import dataclasses
import json
import os
import re
import struct
from decimal import Decimal
from fractions import Fraction

from videoEdit import sourceColour
from videoEdit.exactTime import ExactRatio, ExactTime
from videoEdit.mediaCache import hashOf, stampOf
from videoEdit.mediaTools import MediaError, ownRender, pictureInput
from videoEdit.strictModel import StrictModel


# ashowinfo counts a frame's timestamp in samples.
firstShownSample = re.compile(r"\[Parsed_ashowinfo_0 @ [^\]]+\] \[info\] n:0 pts:(-?[0-9]+) ")
shownFrame = re.compile(
  r"\[Parsed_showinfo_([0-9]+) @ [^\]]+\] \[info\] n:\s*([0-9]+) pts:\s*(-?[0-9]+) .*? checksum:([0-9A-F]+) ")
interlacedFieldOrders = ("tt", "bb", "tb", "bt")
highDynamicRangeTransfers = ("smpte2084", "arib-std-b67")
# idet, which looks for combing, takes brightness planes in these formats as they are.
combableFormat = re.compile(r"\A(yuvj?4[0-9]{2}p|gray)([0-9]+le)?\Z")
combed = re.compile(r"Single frame detection: TFF:\s*([0-9]+) BFF:\s*([0-9]+) Progressive:\s*([0-9]+) Undetermined:\s*([0-9]+)")
flaggedInterlaced = re.compile(r"\[Parsed_showinfo_0 @ [^\]]+\] \[info\] n:.*? i:[TB] ")
# Fields of different moments follow one another in one order through a clip; pictures that merely look combed (hard
# lines that move) are taken for one order as often as for the other. So the frames of the commoner order count only
# where they are this many times those of the other.
oneOrder = 4
# What a caller may state of a stream's fields in place of what its file says or a look at its frames finds.
statedFieldOrders = ("progressive",)
frameRule = 5
# What a display matrix may say, by the four numbers that turn and mirror (in 65536ths): (the quarter turns
# counter-clockwise the picture is shown by, whether it is first mirrored left to right). The matrix gives a point
# (x, y) of the stored picture, y counted downwards, the place (a * x + c * y, b * x + d * y) on the display.
matrixUnit = 65536
orientations = {(1, 0, 0, 1): (0, False), (-1, 0, 0, 1): (0, True), (-1, 0, 0, -1): (180, False),
  (1, 0, 0, -1): (180, True), (0, -1, 1, 0): (90, False), (0, 1, 1, 0): (90, True), (0, 1, -1, 0): (270, False),
  (0, -1, -1, 0): (270, True)}
turns = {0: [], 90: ["transpose=cclock"], 180: ["hflip", "vflip"], 270: ["transpose=clock"]}
# JPEG holds no alpha: a fourth channel is the black of CMYK, which ffmpeg hands on as alpha.
jpegCodecs = ("mjpeg", "jpegls", "ljpeg")
tiffPageTags = {262: "photometric"}
separatedInks = 5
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
  mirrored: bool
  opaque: bool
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
  server rendered, whose frames are not decoded to learn their times. opaque says whether that decode found every
  pixel of every frame opaque (a stream without an alpha channel is); None for a rendered file. interlacedFrames is
  how many frames that decode found interlaced: flagged so by the decoder, or showing the combing of two fields of
  different moments, all in one order (ffmpeg's idet, frame by frame), whichever is more; progressiveFrames how many
  idet found to be one picture. The others gave it nothing to go by."""
  timestamps: tuple
  timeBase: Fraction
  frameRate: Fraction
  isConstant: bool
  duration: Fraction
  containerStart: Fraction
  keyframes: tuple
  checksums: tuple | None
  opaque: bool | None
  interlacedFrames: int | None
  progressiveFrames: int | None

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
      "checksums": list(self.checksums), "opaque": self.opaque, "interlacedFrames": self.interlacedFrames, "progressiveFrames": self.progressiveFrames,
      **{name: str(getattr(self, name)) for name in ("timeBase", "frameRate", "duration", "containerStart")}}

  @classmethod
  def unpacked(cls, packed):
    return cls(tuple(packed["timestamps"]), Fraction(packed["timeBase"]), Fraction(packed["frameRate"]),
      packed["isConstant"], Fraction(packed["duration"]), Fraction(packed["containerStart"]), tuple(packed["keyframes"]),
      tuple(packed["checksums"]), packed["opaque"], packed["interlacedFrames"], packed["progressiveFrames"])


def displayMatrix(sideData):
  """The rows of a display matrix as ffprobe prints it, each "row: number number number"."""
  return tuple(tuple(int(number) for number in row.split(":")[1].split())
    for row in sideData["displaymatrix"].strip().splitlines())


def orientationOf(tools, path, stream):
  """(the quarter turns counter-clockwise, in degrees, by which a stream's picture is shown, whether it is first
  mirrored left to right): what the display matrix says that the stream carries (a phone's video) or its first
  frame does (the EXIF orientation of a JPEG), and (0, False) where neither carries one. A stream's matrix is also
  on its frames; one that differs from the frame's is refused, as is any that does more than turn by quarter turns
  and mirror."""
  output, _ = tools.runFFprobe(["-select_streams", str(stream["index"]), "-show_frames", "-read_intervals", "%+#1",
    "-show_entries", "frame=side_data_list", "-of", "json", path])
  frames = json.loads(output).get("frames", [])
  carried = {displayMatrix(sideData): sideData.get("rotation") for holder in (stream, *frames[:1])
    for sideData in holder.get("side_data_list", ()) if "displaymatrix" in sideData}
  if len(carried) > 1:
    raise MediaError(f"the video of {path} and its first frame carry different display matrices, which turn it by "
      f"{' and by '.join(str(rotation) for rotation in carried.values())} degrees")
  for matrix, rotation in carried.items():
    turn = tuple(Fraction(number, matrixUnit) for row in matrix[:2] for number in row[:2])
    if len(turn) == 4 and turn in orientations and not any(row[2:3] != (0,) for row in matrix[:2]):
      return orientations[turn]
    if rotation is not None and rotation % 90:
      raise MediaError(f"the video of {path} is rotated by {rotation} degrees; only quarter turns are handled")
    raise MediaError(f"the video of {path} carries a display matrix that does more than turn it by quarter turns and "
      f"mirror it: {matrix}")
  return 0, False


def upright(video, size):
  """(the size a stream's stored picture is scaled to, the filters that then make it the upright picture of the
  size given): the stored picture is mirrored and turned as its source was logged, once it is scaled and holds
  R'G'B', so that no turn ever has ffmpeg convert pixels by assumptions of its own. ffmpeg is told to turn nothing
  by itself wherever a source is opened (mediaTools.pictureInput)."""
  stored = size[::-1] if video.rotation in (90, 270) else size
  return stored, [*(["hflip"] if video.mirrored else []), *turns[video.rotation]]


def sampleAspectRatioOf(stream):
  # ffprobe leaves the ratio out, or gives 0:1, when the file does not state one, which means square pixels.
  numerator, denominator = (int(part) for part in stream.get("sample_aspect_ratio", "1:1").split(":"))
  return Fraction(numerator, denominator) if numerator else Fraction(1)


def shownFrames(report):
  """[(number of the showinfo filter in its graph, the frame's number there, its timestamp, the checksum of its
  pixels)] of every frame a report's showinfo lines tell of, in the order the lines came."""
  return [(int(number), int(count), int(timestamp), int(checksum, 16))
    for number, count, timestamp, checksum in shownFrame.findall(report)]


def opaqueChecksum(width, height):
  """The checksum showinfo reports for a plane of a size whose every pixel is 255: Adler-32 from 0, row by row."""
  low = width * height * 255 % 65521
  high = 255 * (width * height * (width * height + 1) // 2) % 65521
  return high << 16 | low


def decodedFrames(tools, path, stream, size, formatName):
  """((timestamp, checksum of its pixels) of every frame a decode of the whole stream puts out, in the order they
  come out, whether every pixel of every one is opaque, (how many are interlaced, how many are not): FrameTimes). Nothing a decoder says during this decode is let pass:
  the checksums are what every later use of a frame is proven against. Of a stream with an alpha channel the alpha
  of every frame is looked at too, by its own checksum: a format that can hold transparency says nothing of
  whether the file does (a palette PNG's always can). A palette's colours are first looked up, each with its
  alpha as it is: ffmpeg takes no alpha out of a palette by itself."""
  pixelFormat = tools.pixelFormat(formatName)
  alpha = ["format=rgba" if pixelFormat.isPalette else None, "alphaextract", "showinfo"] if pixelFormat.holdsAlpha else []
  looked = ["idet"] if combableFormat.match(formatName) else []
  chain = ",".join(step for step in ("showinfo", *looked, *alpha) if step)
  _, report = tools.runFFmpeg(["-copyts", *pictureInput(path), "-map", f"0:{stream}", "-vf", chain, "-f", "null", "-"])
  shown = shownFrames(report)
  frames = [(timestamp, checksum) for number, _, timestamp, checksum in shown if number == 0]
  alphas = [checksum for number, _, _, checksum in shown if number != 0]
  if pixelFormat.holdsAlpha and len(alphas) != len(frames):
    raise MediaError(f"the video stream of {path} put out {len(frames)} frames and the alpha of {len(alphas)}")
  upper, lower, progressive, _ = (int(count) for count in combed.findall(report)[-1]) if looked else (0, 0, 0, 0)
  inOneOrder = max(upper, lower) if max(upper, lower) >= oneOrder * min(upper, lower) else 0
  return (frames, all(checksum == opaqueChecksum(*size) for checksum in alphas),
    (max(inOneOrder, len(flaggedInterlaced.findall(report))), progressive))


def frameTimesFrom(path, report, decoded, checksums, opaque, fields):
  """Frame times from ffprobe's report of a stream's packets and the timestamps a decode put out, with the
  checksums of the frames when they were decoded for it, whether they were all opaque and (how many were interlaced, how many
  were not)."""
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
    duration, containerStart, keyframes, checksums, opaque, *fields)


def frameTimesOf(tools, path, stream):
  """The frame times of a video stream, measured: its packets from ffprobe and one whole decode."""
  output, _ = tools.runFFprobe(["-select_streams", str(stream), "-show_entries",
    "stream=time_base,r_frame_rate,width,height,pix_fmt:format=start_time:packet=pts,dts,duration,flags", "-of", "json",
    path])
  report = json.loads(output)
  described = report["streams"][0]
  decoded, opaque, fields = decodedFrames(tools, path, stream, (described["width"], described["height"]),
    described["pix_fmt"])
  return frameTimesFrom(path, report, [timestamp for timestamp, _ in decoded],
    tuple(checksum for _, checksum in decoded), opaque, fields)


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
  return frameTimesFrom(path, report, sorted(shown for shown, _ in packets), None, None, (None, None)), packets


def fieldOrderOf(path, stream, frameTimes, stated):
  """The field order of a stream that is one whole picture a frame; refused where the file says, or its frames
  show, that it is not. A tag is believed; where the file carries none, or says progressive, the frames are what
  tells: more of them interlaced than not, and at least a quarter of all, is an interlaced clip. stated, a caller's own judgement from a look at
  the frames, stands over both."""
  if stated is not None:
    if stated not in statedFieldOrders:
      raise MediaError(f"fieldOrder states what a clip's frames are and is one of {list(statedFieldOrders)}, got {stated!r}")
    return stated
  tagged = stream.get("field_order", "unknown")
  if tagged in interlacedFieldOrders:
    raise MediaError(f"{path} is interlaced (field order {tagged}); interlaced video is not handled")
  if frameTimes.interlacedFrames > frameTimes.progressiveFrames and 4 * frameTimes.interlacedFrames >= frameTimes.count:
    raise MediaError(f"{path} is interlaced: its file "
      + ("states no field order" if tagged == "unknown" else f"states the field order {tagged}")
      + f", and {frameTimes.interlacedFrames} of its {frameTimes.count} frames hold two fields of different moments; "
      "interlaced video is not handled. Where a look at its frames (pictures: sourceFrame of a copy logged so) shows no "
      "combing, state fieldOrder progressive")
  return tagged


def measureVideo(tools, path, stream, sha256, fieldOrder=None):
  """The stream's facts, its frame times and whether those were measured now (they are not when this machine's cache
  already holds them for the content); refused for the kinds of video nothing here handles yet, with what was
  found."""
  # ffprobe leaves these out when the look it takes at the file's first packets finds no picture it can decode.
  if not all(stream.get(key) for key in ("pix_fmt", "width", "height")):
    raise MediaError(f"ffprobe could not tell the frame size and pixel format of the video of {path}: nothing of "
      "what it read of the stream could be decoded")
  bitDepth, holdsAlpha = tools.pixelFormat(stream["pix_fmt"]).bits, tools.pixelFormat(stream["pix_fmt"]).holdsAlpha
  if not 8 <= bitDepth <= 16 or "f32" in stream["pix_fmt"] or "f16" in stream["pix_fmt"]:
    raise MediaError(f"{path} has {bitDepth}-bit video (pixel format {stream['pix_fmt']}); video of 8 to 16 bits a sample is handled")
  if stream["codec_name"] in jpegCodecs and holdsAlpha:
    raise MediaError(f"{path} is a CMYK JPEG: it holds four inks where a picture for the screen holds three colours "
      "(ffmpeg hands the fourth on as alpha), and turning inks into colours takes the colour profile of a printing "
      "process, which nothing here reads; save it as RGB")
  if stream["codec_name"] == "tiff":
    requireOnePageOfColours(path)
  # ffprobe leaves a colour tag out when the file does not carry it.
  colour = Colour(matrix=stream.get("color_space", "unknown"), range=stream.get("color_range", "unknown"),
    primaries=stream.get("color_primaries", "unknown"), transfer=stream.get("color_transfer", "unknown"))
  if colour.transfer in highDynamicRangeTransfers:
    raise MediaError(f"{path} is high dynamic range video (transfer {colour.transfer}); it is not handled")
  kept = tools.cache.frameTimes(sha256, stream["index"], measuredBy(tools))
  frameTimes = frameTimesOf(tools, path, stream["index"]) if kept is None else FrameTimes.unpacked(kept)
  fieldOrder = fieldOrderOf(path, stream, frameTimes, fieldOrder)
  rotation, mirrored = orientationOf(tools, path, stream)
  facts = VideoFacts(stream=stream["index"], codec=stream["codec_name"], width=stream["width"], height=stream["height"],
    pixelFormat=stream["pix_fmt"], bitDepth=bitDepth, colour=colour, sampleAspectRatio=sampleAspectRatioOf(stream),
    rotation=rotation, mirrored=mirrored, opaque=frameTimes.opaque, fieldOrder=fieldOrder,
    frameRate=frameTimes.frameRate,
    constantFrameRate=frameTimes.isConstant, frameCount=frameTimes.count,
    startTime=frameTimes.timestamps[0] * frameTimes.timeBase, duration=frameTimes.duration)
  try:
    sourceColour.colourOf(tools, facts)
  except MediaError as error:
    raise MediaError(f"{path} is refused: {error}") from error
  return facts, frameTimes, kept is None


def tiffPages(path):
  """Per page of a TIFF file, in the file's order, {name: value} of the tags of tiffPageTags it carries: the
  file's chain of image directories is walked, each of which is one page. A classic TIFF or a BigTIFF, in either
  byte order."""
  with open(path, "rb") as tiffFile:
    content = tiffFile.read()
  order = {b"II": "<", b"MM": ">"}.get(content[:2])
  broken = MediaError(f"{path} is not a TIFF file whose pages can be counted")
  try:
    if order is None:
      raise broken
    version, = struct.unpack_from(order + "H", content, 2)
    if version == 42:
      count, entry, pointer, (offset,) = "H", 12, "I", struct.unpack_from(order + "I", content, 4)
    elif version == 43:
      count, entry, pointer, (offset,) = "Q", 20, "Q", struct.unpack_from(order + "Q", content, 8)
    else:
      raise broken
    pages, visited = [], set()
    while offset:
      if offset in visited:
        raise broken
      visited.add(offset)
      entries, = struct.unpack_from(order + count, content, offset)
      first = offset + struct.calcsize(count)
      page = {}
      for place in range(first, first + entries * entry, entry):
        tag, kind = struct.unpack_from(order + "HH", content, place)
        # A SHORT, the type every tag read here has, lies in the entry itself.
        if tag in tiffPageTags and kind == 3:
          page[tiffPageTags[tag]], = struct.unpack_from(order + "H", content, place + entry - struct.calcsize(pointer))
      pages.append(page)
      offset, = struct.unpack_from(order + pointer, content, first + entries * entry)
  except struct.error as error:
    raise broken from error
  return pages


def requireOnePageOfColours(path):
  """Stops for a TIFF of several pages, of which ffmpeg decodes the first and nothing would say so, and for one
  whose page holds printing inks."""
  pages = tiffPages(path)
  if len(pages) != 1:
    raise MediaError(f"{path} is a TIFF of {len(pages)} pages, and a still is one picture; save the page wanted as "
      "a file of its own")
  if pages[0].get("photometric") == separatedInks:
    raise MediaError(f"{path} is a CMYK TIFF: it holds printing inks, and turning inks into colours takes the colour "
      "profile of a printing process, which nothing here reads; save it as RGB")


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


def measure(tools, path, videoStream=None, audioStream=None, soundOnly=False, fieldOrder=None):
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
  videoFacts, frameTimes, measuredNow = measureVideo(tools, path, video, sha256, fieldOrder) if video else (None, None, False)
  audioFacts = measureAudio(tools, path, audio) if audio else None
  if stampOf(path) != stamp:
    raise MediaError(f"{path} changed while it was being read")
  tools.cache.remember(path, stamp, sha256)
  if measuredNow:
    tools.cache.storeFrameTimes(sha256, videoFacts.stream, measuredBy(tools), frameTimes.packed())
  return MediaFacts(identity=Identity(sha256=sha256, size=stamp[0]), container=report["format"]["format_name"],
    video=videoFacts, audio=audioFacts)
