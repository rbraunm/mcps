"""What is looked at and listened to: a logged source, a stretch of a timeline or of one of its outputs, or the song,
each as frames in order and as sound, with what a measurement of it is kept under.

A subject's frames are numbered as its own tool numbers them: a source's from its first, a cut's from the timeline's
frame 0. A cut is seen as a draft (draftWidth pixels wide at most) compiled from the same pieces a render is joined
from, and heard as the mix, so nothing has to be rendered first. A source's frames are proven by the checksums they
were logged with; a cut's by the renderer.

What is measured is kept in this machine's folder (perception, beside the media cache), a file per stretch of
chunkFrames frames, under a hash of the content seen, the rule and version of the measure, and its settings: the same
content is measured once a machine, and an edit of a cut measures again only the stretches whose pictures it
changed."""
import dataclasses
import hashlib
import json
import os
import tempfile
from fractions import Fraction

import cv2
import numpy

from videoEdit import cutRender, sourceColour, sourceProbe
from videoEdit.cutRender import CutRenderer, Profile
from videoEdit.cutSound import Mix
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError, StallWatch, decoderComplaints, ownRender, pictureInput, provenFrames, sourceFile
from videoEdit.projectFiles import ProjectError, makingDerived, unfinished
from videoEdit.sourceFrames import displaySize
from videoEdit.songMap import verifiedSong
from videoEdit.sourceProbe import shownFrames

perceptionFolderName = "perception"
chunkFrames = 240
draftWidth = 960
soundRate = 48000
# A sound of another rate than soundRate may come out of the resampler this many samples from its stated length.
soundSlack = 128
# A hundredth of a second of a shot is heard where its mean level is over -60 decibels of full scale.
quietest = 0.001


def digest(described):
  return hashlib.sha256(json.dumps(described, sort_keys=True).encode("utf-8")).hexdigest()


class Kept:
  """Measurements kept on this machine: named arrays and one described value a file, by the hash of what they are
  of."""

  def __init__(self, tools):
    self.folder = os.path.join(os.path.dirname(tools.cache.path), perceptionFolderName)

  def path(self, kind, described):
    return os.path.join(self.folder, kind, f"{digest(described)}.npz")

  def has(self, kind, described):
    return os.path.exists(self.path(kind, described))

  def get(self, kind, described, make):
    """(arrays by name, the described value) of a measurement, from this machine's folder or made and kept now. make
    returns them."""
    path = self.path(kind, described)
    if not os.path.exists(path):
      arrays, told = make()
      os.makedirs(os.path.dirname(path), exist_ok=True)
      with unfinished(path) as partial, open(partial, "wb") as written:
        numpy.savez_compressed(written, told=numpy.frombuffer(json.dumps(told).encode("utf-8"), dtype=numpy.uint8), **arrays)
    try:
      with numpy.load(path) as held:
        return {name: held[name] for name in held.files if name != "told"}, json.loads(held["told"].tobytes().decode("utf-8"))
    except (OSError, ValueError, KeyError) as error:
      raise MediaError(f"{path}, a measurement kept on this machine, cannot be read ({error}); delete it, and it is "
        "measured again") from error


@dataclasses.dataclass(eq=False)
class Subject:
  """Something seen and heard. name is how answers call it; first and count its frames; keyOf(first, end) describes
  the pictures of a stretch and soundKey the sound; shots are a cut's own changes of picture, as [first frame, what
  shows], None where they are to be found in the pictures."""
  context: object
  name: str
  kind: str
  size: tuple
  frameRate: Fraction
  count: int
  frameTimes: object
  soundKey: object
  duration: Fraction

  @property
  def tools(self):
    return self.context.tools

  @property
  def hasPicture(self):
    return self.count > 0

  @property
  def hasSound(self):
    return self.soundKey is not None

  def timeOf(self, frame):
    return self.frameTimes.timeOf(frame) if self.frameTimes is not None else frame / self.frameRate

  def frameAt(self, time):
    time = time if isinstance(time, Fraction) else Fraction(str(round(time, 6)))
    return min(self.count - 1, max(0, self.frameTimes.indexAt(time) if self.frameTimes is not None
      else int(time * self.frameRate)))

  def endOf(self, frame):
    return self.frameTimes.endOf(frame) if self.frameTimes is not None else (frame + 1) / self.frameRate

  def scaled(self, longSide):
    """The size of the picture with its longer side brought down to longSide pixels at most, both sides even."""
    shrink = min(1.0, longSide / max(self.size))
    return tuple(max(2, 2 * round(side * shrink / 2)) for side in self.size)

  def stretch(self, start, end):
    """(first frame, frame after the last) on screen from a time up to another, all of it where neither is given."""
    if not self.hasPicture:
      raise ProjectError(f"{self.name} is sound without a picture: there is nothing to watch in it, and listen hears it")
    begin, stop = self.span(start, end)
    first, last = self.frameAt(begin), self.frameAt(stop)
    return first, max(first + 1, last if self.timeOf(last) >= stop else last + 1)

  def span(self, start, end):
    begin, stop = Fraction(0) if start is None else start, self.duration if end is None else end
    if not 0 <= begin < stop <= self.duration:
      raise ProjectError(f"the stretch {formatTime(begin)} to {formatTime(stop)} is not inside {self.name}, which runs "
        f"from 0 to {formatTime(self.duration)}")
    return begin, stop

  def chunks(self, first, end):
    """The stretches of chunkFrames frames, counted from frame 0, that a stretch of frames touches."""
    return [(place, min(self.count, place + chunkFrames)) for place in range(first // chunkFrames * chunkFrames, end, chunkFrames)]

  def numberOf(self, place, first, end):
    """What a shot found in the pictures is called: its place among those of the stretch, counted from 1; for a cut, the
    number its shot has on the timeline, which is what every editing tool calls it."""
    return str(place + 1)

  def pixels(self, first, end, size):
    """Yields (frame, [height, width, 3] of red, green and blue) for the frames first to end - 1, in order."""
    raise NotImplementedError

  def pictures(self, frames, size):
    """{frame: pixels} of frames named in any order, decoded a run of near ones at a time."""
    found, wanted = {}, sorted(set(frames))
    while wanted:
      run = [wanted[0]]
      for frame in wanted[1:]:
        if frame - run[-1] > 24:
          break
        run.append(frame)
      wanted = wanted[len(run):]
      keep = set(run)
      for frame, pixels in self.pixels(run[0], run[-1] + 1, size):
        if frame in keep:
          found[frame] = pixels
    return found

  def seams(self):
    """The frames on which a draft goes on in another encoded piece: all of the picture changes a little there, and nothing
    is drawn anew."""
    return ()

  def stateOf(self, first, end):
    """The state of the pictures of a stretch: another as soon as one of them is."""
    return digest(self.keyOf(first, end))[:12]

  def soundState(self):
    return digest(self.soundKey)[:12]

  def originOf(self, first, end):
    """For a cut, which shots a stretch shows and which frames of which source."""
    return None

  def decodedSound(self):
    raise NotImplementedError

  def sound(self):
    """The whole sound as [sample, 2] of single precision at soundRate, its first sample at the subject's time 0."""
    if not self.hasSound:
      raise ProjectError(f"{self.name} has no sound to listen to")
    if not hasattr(self, "heldSound"):
      wanted = int(self.duration * soundRate)
      samples = self.decodedSound()
      held = numpy.zeros((wanted, 2), dtype=numpy.float32)
      taken = min(wanted, len(samples))
      held[:taken] = samples[:taken]
      self.heldSound = held
    return self.heldSound


def streamed(tools, arguments, count, size, reads):
  """Yields count pictures of a size, [height, width, 3], as ffmpeg writes them, and at the end gives its report to
  the caller by returning it."""
  width, height = size
  with tempfile.TemporaryFile() as errors:
    process = tools.started(tools.ffmpeg, ["-nostdin", "-nostats", *arguments, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], errors)
    try:
      with StallWatch(process, tools.stallLimit) as watch:
        for _ in range(count):
          block = process.stdout.read(width * height * 3)
          if len(block) < width * height * 3:
            break
          yield numpy.frombuffer(block, dtype=numpy.uint8).reshape(height, width, 3)
        process.stdout.close()
        process.wait()
      errors.seek(0)
      report = errors.read().decode("utf-8", errors="replace").replace("\r", "")
      tools.requireSound(tools.ffmpeg, process, watch, report, reads)
    finally:
      if process.poll() is None:
        process.kill()
        process.wait()
  return report


class SeenSource(Subject):
  """A logged source."""

  def keyOf(self, first, end):
    identity, video = self.entry.measured.identity, self.entry.measured.video
    return {"content": identity.sha256, "stream": video.stream, "frames": [first, end]}

  def pixels(self, first, end, size):
    video, frameTimes = self.entry.measured.video, self.frameTimes
    stored, turn = sourceProbe.upright(video, size)
    timestamps = frameTimes.timestamps
    clear = [] if video.opaque else ["premultiply=inplace=1"]
    chain = ",".join([f"select='between(pts,{timestamps[first]},{timestamps[end - 1]})'", "showinfo",
      sourceColour.stated(sourceColour.colourOf(self.tools, video)), f"scale={stored[0]}:{stored[1]}:flags=area+accurate_rnd+full_chroma_int",
      *(["format=gbrap", *clear] if clear else []), "format=rgb24", *turn])
    report = yield from numbered(first, streamed(self.tools, ["-copyts", *pictureInput(self.path, frameTimes.seekPoint(first)),
      "-map", f"0:{video.stream}", "-vf", chain, "-an", "-frames:v", str(end - first), "-fps_mode", "passthrough"], end - first,
      size, provenFrames))
    shown = [(timestamp, checksum) for _, _, timestamp, checksum in shownFrames(report)][:end - first]
    if shown != list(zip(timestamps[first:end], frameTimes.checksums[first:end])):
      raise MediaError(f"frames {first} to {end - 1} of {self.name} do not decode to the frames the clip was logged with, "
        "so nothing was measured of them" + decoderComplaints(report))

  def decodedSound(self):
    audio = self.entry.measured.audio
    start = self.context.soundStart(self.name)
    return soundOf(self.tools, self.path, audio, Fraction(start))


class HeardSong(Subject):
  def decodedSound(self):
    return soundOf(self.tools, self.path, self.context.song().measured.audio, Fraction(0))


def soundOf(tools, path, audio, start):
  """The sound of a stream at soundRate in two channels, its samples counted from `start` seconds before (or, below 0,
  after) its first one."""
  mixed = "pan=stereo|c0=c0|c1=c0" if audio.channels == 1 else "aformat=channel_layouts=stereo"
  output, _ = tools.runFFmpeg(["-i", path, "-map", f"0:{audio.stream}", "-af",
    f"asetpts=N/SR/TB,aresample={soundRate},{mixed}", "-f", "f32le", "-c:a", "pcm_f32le", "-"])
  samples = numpy.frombuffer(output, dtype=numpy.float32).reshape(-1, 2)
  if abs(len(samples) - audio.duration * soundRate) > soundSlack:
    raise MediaError(f"the sound of {path} decoded to {len(samples)} samples where {formatTime(audio.duration)} seconds of "
      f"it were logged")
  shift = int(start * soundRate)
  return numpy.vstack([numpy.zeros((shift, 2), numpy.float32), samples]) if shift >= 0 else samples[-shift:]


class SeenCut(Subject):
  """A timeline, or one of its outputs, compiled as a draft."""

  def prepare(self, timeline, output):
    self.timeline, self.output = timeline, output
    self.renderer = CutRenderer(self.context, timeline)
    width = self.size[0]
    self.profile = Profile(None if width <= draftWidth else draftWidth, False, "draft", False, output)
    self.pieces = self.renderer.stretchPieces(0, timeline.length, output)
    self.shown = cutRender.renderSize(timeline, self.profile)

  def held(self, first, end):
    return [piece for piece in self.pieces if piece.first < end and piece.first + piece.frames > first]

  def seams(self):
    return tuple(piece.first for piece in self.pieces)

  def keyOf(self, first, end):
    return {"pieces": [[self.renderer.pieceKey(piece, self.profile), piece.first - first, piece.frames]
      for piece in self.held(first, end)], "frames": end - first}

  def numberOf(self, place, first, end):
    middle = (first + end) // 2
    shown = [entry.shot for piece in self.held(middle, middle + 1) for entry in piece.entries if entry.activeTake.showsMedia]
    return "+".join(map(str, shown[:3])) if shown else f"without a clip at frame {middle}"

  def originOf(self, first, end):
    found = []
    for piece in self.held(first, end):
      for entry in piece.entries:
        take = entry.activeTake
        if take.source is None or any(one["shot"] == entry.shot for one in found):
          continue
        begin, stop = max(first, entry.start), min(end, entry.end)
        if begin < stop:
          start = self.context.takeIn(self.timeline, entry, take)
          shown = self.context.framesShown(self.timeline, entry, take, start, begin, stop)
          found.append({"shot": entry.shot, "source": take.source, "sourceFrames": {"start": min(shown), "endExclusive": max(shown) + 1}})
    return found[:4]

  def pixels(self, first, end, size):
    pieces = self.held(first, end)
    with makingDerived(self.context.folder), tempfile.TemporaryDirectory() as folder:
      rendered, _, _ = self.renderer.rendered(pieces, self.profile)
      joined = os.path.join(folder, "seen.mp4")
      frameTimes = self.renderer.joined(rendered, joined, None)
      offset = first - pieces[0].first
      chain = ",".join([f"select='between(pts,{frameTimes.timestamps[offset]},{frameTimes.timestamps[offset + end - first - 1]})'",
        sourceColour.stated(sourceColour.outputColour(*self.shown)),
        f"scale={size[0]}:{size[1]}:flags=area+accurate_rnd+full_chroma_int", "format=rgb24"])
      yield from numbered(first, streamed(self.tools, ["-copyts", "-i", joined, "-vf", chain, "-an", "-frames:v",
        str(end - first), "-fps_mode", "passthrough"], end - first, size, ownRender))

  def mixed(self):
    """The cut's mix as it is before the whole cut's loudness gain, made once a call."""
    if not hasattr(self, "heldMix"):
      song = self.renderer.checkedSong(False)
      mix = Mix(self.context, self.timeline)
      mix.checkedSources()
      self.heldMix = mix.mixed(0, self.timeline.length, None if song is None else song[1])
    return self.heldMix

  def decodedSound(self):
    mixed = self.mixed()
    samples, loudness = mixed.total, self.renderer.loudnessOf(self.output)
    if loudness is not None:
      song = self.renderer.checkedSong(False)
      samples = self.renderer.finalMix(None if song is None else song[1], False, loudness)[0].read()
    samples = numpy.clip(samples, -8, 8).astype(numpy.float32)
    if mixed.rate == soundRate:
      return samples
    with tempfile.TemporaryDirectory() as folder:
      raw = os.path.join(folder, "mix.f32")
      samples.tofile(raw)
      output, _ = self.tools.runFFmpeg(["-f", "f32le", "-ar", str(mixed.rate), "-ac", "2", "-i", raw, "-af",
        f"aresample={soundRate}", "-f", "f32le", "-c:a", "pcm_f32le", "-"], reads=ownRender)
    return numpy.frombuffer(output, dtype=numpy.float32).reshape(-1, 2)

  def soundingShots(self):
    """What each shot with sound does to the ear, against what the timeline says of it: {"shot", "track", "start" and
    "stop" of its place, "firstHeard" and "lastHeard" (None where nothing of it is louder than quietest), "under": how many
    decibels it lies over what else sounds while it is heard, "ducksSong", "jump": the greatest leap of its track's wave
    at either end beyond what the wave does beside it, with "jumpAt" and "jumpTime"}, in seconds."""
    mixed, ducking = self.mixed(), self.timeline.ducking
    part, found = mixed.rate // 100, []
    for voice in mixed.voices:
      first, end = voice.first - mixed.start, voice.end - mixed.start
      own = mixed.rows[voice.row][first:end] if voice.row in mixed.rows else numpy.zeros((0, 2), numpy.float32)
      count = len(own) // part
      level = numpy.sqrt((own[:count * part].astype(numpy.float64) ** 2).reshape(count, -1).mean(1)) if count else numpy.zeros(0)
      there = numpy.flatnonzero(level > quietest)
      told = {"shot": voice.entry.shot, "track": voice.track.name, "start": first / mixed.rate, "stop": end / mixed.rate, "firstHeard": None, "lastHeard": None,
        "under": None, "ducksSong": ducking is not None and voice.track.name in ducking.tracks, "jump": None, "jumpAt": None, "jumpTime": None}
      if len(there):
        rest = (mixed.total[first:end] - own)[there[0] * part:(there[-1] + 1) * part]
        power = lambda samples: float((samples ** 2).mean())
        told.update(firstHeard=(first + int(there[0]) * part) / mixed.rate, lastHeard=(first + (int(there[-1]) + 1) * part) / mixed.rate,
          under=None if power(rest) < 1e-8 else 10 * float(numpy.log10(power(own[there[0] * part:(there[-1] + 1) * part].astype(numpy.float64)) / power(rest))))
        row = mixed.rows[voice.row]
        for place, name in ((first, "starts"), (end, "ends")):
          if 0 < place < len(row):
            steps = numpy.abs(numpy.diff(row[max(0, place - 480):place + 480].astype(numpy.float64), axis=0)).max(1)
            at = place - max(0, place - 480) - 1
            beyond = float(steps[at] - 4 * numpy.median(steps))
            if beyond > (told["jump"] or 0):
              told.update(jump=beyond, jumpAt=name, jumpTime=place / mixed.rate)
      found.append(told)
    return found


def numbered(first, pictures):
  frame = first
  while True:
    try:
      yield frame, next(pictures)
    except StopIteration as done:
      return done.value
    frame += 1


def subjectOf(context, source=None, timeline=None, output=None, song=False):
  """The subject a tool was asked about: exactly one of a logged source, a timeline (or one of its outputs) and the
  project's song."""
  if (source is not None) + (timeline is not None) + bool(song) != 1:
    raise ProjectError("name one thing to look at or listen to: source, a logged clip or sound; timeline, a cut of the "
      "project (with output for one of its outputs); or song")
  if output is not None and timeline is None:
    raise ProjectError("output names an output of a timeline; give the timeline as well")
  if song:
    entry, path = verifiedSong(context.tools, context.roots, context.folder)
    found = HeardSong(context, "the song", "song", (0, 0), Fraction(1), 0, None,
      {"content": entry.measured.identity.sha256, "stream": entry.measured.audio.stream}, entry.duration)
    found.path, found.entry = path, entry
    return found
  if source is not None:
    entry = context.source(source)
    path, frameTimes = context.verifiedSource(source)
    video, audio = entry.measured.video, entry.measured.audio
    found = SeenSource(context, source, "source", (0, 0) if video is None else displaySize(video),
      Fraction(1) if video is None else video.frameRate, 0 if video is None else frameTimes.count, frameTimes,
      None if audio is None else {"content": entry.measured.identity.sha256, "stream": audio.stream,
        "start": formatTime(Fraction(context.soundStart(source)))}, entry.duration)
    found.path, found.entry = path, entry
    return found
  cut = context.timeline(timeline)
  if cut.length == 0:
    raise ProjectError(f"the timeline {timeline} holds no shots, so there is nothing to look at")
  stated = cut if output is None else cut.output(output)
  mix = Mix(context, cut)
  loudness = cut.loudness if output is None or stated.loudness is None else stated.loudness
  found = SeenCut(context, f"the timeline {timeline}" + ("" if output is None else f" as {output}"), "cut",
    (stated.width, stated.height), cut.frameRate, cut.length, None, None if not mix.hasSound else
    {"mix": mix.described(0, cut.length), "loudness": None if loudness is None else loudness.model_dump(mode="json")},
    cut.timeOf(cut.length))
  found.prepare(cut, output)
  return found


def grey(pixels):
  return cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)

