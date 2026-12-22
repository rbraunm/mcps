"""Where a take sits against the song, measured from sound: the take's own audio is slid along the song's and the
offset where they agree best is the answer. The search runs at 8 kHz over every possible offset and is then settled
to the sample at 48 kHz around the best one."""
from fractions import Fraction

import numpy
from scipy import signal

from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError
from videoEdit.songMap import verifiedSong
from videoEdit.sourceLibrary import Sync, changeSource, verifiedSource

coarseRate = 8000
fineRate = 48000
fineReach = 2 * fineRate // coarseRate
runnerUpGap = coarseRate // 20


def decoded(tools, sound, rate):
  """The sound of (path, audio stream) as mono samples at a rate."""
  pcm, _ = tools.runFFmpeg(["-i", sound[0], "-map", f"0:{sound[1]}", "-af",
    f"aresample={rate},aformat=sample_fmts=flt:channel_layouts=mono", "-f", "f32le", "-"])
  return numpy.frombuffer(pcm, dtype=numpy.float32).astype(numpy.float64)


def agreement(song, take, lag):
  """How alike the take and the stretch of song it would lie on are, from -1 to 1 (their normalised product)."""
  first, last = max(lag, 0), min(lag + len(take), len(song))
  if last - first < 2:
    return 0.0
  songPart, takePart = song[first:last], take[first - lag:last - lag]
  scale = numpy.linalg.norm(songPart) * numpy.linalg.norm(takePart)
  return float(numpy.dot(songPart, takePart) / scale) if scale else 0.0


def measuredLag(tools, songSound, takeSound):
  """(lag in 48 kHz samples at which the take's first sample lies on the song, strength there, strength of the best
  other place); each sound is (path, audio stream)."""
  song, take = decoded(tools, songSound, coarseRate), decoded(tools, takeSound, coarseRate)
  if not len(song) or not len(take):
    raise ProjectError("the song or the take decoded to no sound")
  products = signal.correlate(song, take, mode="full", method="fft")
  best = int(numpy.argmax(products))
  coarseLag = best - (len(take) - 1)
  products[max(0, best - runnerUpGap):best + runnerUpGap + 1] = -numpy.inf
  other = int(numpy.argmax(products))
  runnerUp = agreement(song, take, other - (len(take) - 1)) if numpy.isfinite(products[other]) else 0.0
  song, take = decoded(tools, songSound, fineRate), decoded(tools, takeSound, fineRate)
  centre = coarseLag * fineRate // coarseRate
  scored = [(agreement(song, take, lag), lag) for lag in range(centre - fineReach, centre + fineReach + 1)]
  strength, lag = max(scored)
  return lag, strength, runnerUp


def measureSourceSync(tools, roots, projectFolder, name, minimumStrength):
  """Measures the take against the project's song and records the offset in the take's library entry."""
  entry, takePath, _ = verifiedSource(tools, roots, projectFolder, name)
  if entry.measured.audio is None:
    raise ProjectError(f"{name} has no sound to measure against the song")
  song, songPath = verifiedSong(tools, roots, projectFolder)
  lag, strength, runnerUp = measuredLag(tools, (songPath, song.measured.audio.stream),
    (takePath, entry.measured.audio.stream))
  if strength < minimumStrength:
    raise ProjectError(f"the sound of {name} does not match the song clearly enough to trust: the best place agrees "
      f"{strength:.3f} (1 is identical) and the next best {runnerUp:.3f}, under the {formatTime(minimumStrength)} asked for")
  video = entry.measured.video
  soundStart = entry.measured.audio.startTime - (video.startTime if video else entry.measured.audio.startTime)
  sync = Sync(song=song.measured.identity.sha256, songOffset=Fraction(lag, fineRate) - soundStart,
    strength=Fraction(str(round(strength, 4))), runnerUp=Fraction(str(round(runnerUp, 4))))
  return changeSource(projectFolder, name, measuredFrom=entry.measured.identity, sync=sync.model_dump(mode="json"))
