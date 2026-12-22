"""Where a take sits against the song, measured from sound: the take's own sound is slid along the song's, and the
place where the two are most alike is the answer. How alike they are at a place is the product of the take and the
stretch of song under it, each brought to the same loudness: 1 for the same sound at any level, 0 for unrelated
sound. Every place is tried at 8 kHz, and the best is then settled to the sample at 48 kHz."""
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
# A place counts only when the take and the song lie on each other for at least this share of the shorter of them,
# and when both have sound there: a few samples, or silence, agree with anything.
minimumOverlap = Fraction(1, 2)
quietest = 1e-8


def decoded(tools, sound, rate):
  """The sound of (path, audio stream) as mono samples at a rate, from its first sample."""
  pcm, _ = tools.runFFmpeg(["-i", sound[0], "-map", f"0:{sound[1]}", "-af",
    f"aresample={rate},aformat=sample_fmts=flt:channel_layouts=mono", "-f", "f32le", "-"])
  return numpy.frombuffer(pcm, dtype=numpy.float32).astype(numpy.float64)


def alikeness(song, take):
  """How alike the take and the song under it are for every lag, from the take's last sample on the song's first
  (lag 1 - len(take)) to its first sample on the song's last; minus infinity where the place does not count."""
  lags = numpy.arange(1 - len(take), len(song))
  first, last = numpy.maximum(lags, 0), numpy.minimum(lags + len(take), len(song))
  energyBefore = lambda samples: numpy.concatenate(([0.0], numpy.cumsum(samples ** 2)))
  songBefore, takeBefore = energyBefore(song), energyBefore(take)
  songEnergy, takeEnergy = songBefore[last] - songBefore[first], takeBefore[last - lags] - takeBefore[first - lags]
  overlap = last - first
  counts = ((overlap >= float(minimumOverlap) * min(len(song), len(take)))
    & (songEnergy > quietest * overlap * songBefore[-1] / len(song))
    & (takeEnergy > quietest * overlap * takeBefore[-1] / len(take)))
  alike = numpy.full(len(lags), -numpy.inf)
  products = signal.correlate(song, take, mode="full", method="fft")
  alike[counts] = products[counts] / numpy.sqrt(songEnergy[counts] * takeEnergy[counts])
  return lags, alike


def measuredLag(tools, songSound, takeSound):
  """(lag in 48 kHz samples at which the take's first sample lies on the song, how alike they are there, the lag of
  the best other place, at least 50 ms away and known to 6 samples, how alike they are there); each sound is
  (path, audio stream)."""
  lags, alike = alikeness(decoded(tools, songSound, coarseRate), decoded(tools, takeSound, coarseRate))
  best = int(numpy.argmax(alike))
  if not numpy.isfinite(alike[best]):
    raise ProjectError("the take's sound or the song's is silent, so there is nothing to match")
  elsewhere = alike.copy()
  elsewhere[max(0, best - runnerUpGap):best + runnerUpGap + 1] = -numpy.inf
  other = int(numpy.argmax(elsewhere))
  song, take = decoded(tools, songSound, fineRate), decoded(tools, takeSound, fineRate)
  finer = fineRate // coarseRate
  centre = int(lags[best]) * finer
  # Only the stretch of song the take can lie on near that place is tried, so settling costs the same for any song.
  songFrom = max(0, centre - fineReach)
  fineLags, fineAlike = alikeness(song[songFrom:centre + fineReach + len(take)], take)
  near = (fineLags + songFrom >= centre - fineReach) & (fineLags + songFrom <= centre + fineReach)
  settled = int(numpy.argmax(numpy.where(near, fineAlike, -numpy.inf)))
  return (int(fineLags[settled]) + songFrom, float(fineAlike[settled]), int(lags[other]) * finer,
    float(elsewhere[other]) if numpy.isfinite(elsewhere[other]) else 0.0)


def measureSourceSync(tools, roots, projectFolder, name, minimumStrength, minimumLead):
  """Measures the take against the project's song and records the offset in the take's library entry. A match
  weaker than minimumStrength, or one that leads the best other place by less than minimumLead, is refused: the
  first is not the song, and the second is a stretch the song repeats."""
  entry, takePath, _ = verifiedSource(tools, roots, projectFolder, name)
  if entry.kind != "video" or entry.measured.audio is None:
    raise ProjectError(f"{name} is {entry.kind}" + (" without sound" if entry.kind == "video" else "")
      + "; a take is placed against the song by its own sound, so it needs a picture and sound")
  song, songPath = verifiedSong(tools, roots, projectFolder)
  lag, strength, otherLag, runnerUp = measuredLag(tools, (songPath, song.measured.audio.stream),
    (takePath, entry.measured.audio.stream))
  soundStart = entry.measured.audio.startTime - entry.measured.video.startTime
  songOffset, otherOffset = (Fraction(found, fineRate) - soundStart for found in (lag, otherLag))
  places = (f"the best place, with the clip's first frame at {formatTime(songOffset)} of the song, agrees {strength:.3f} "
    f"(1 is the same sound) and the next best, at {formatTime(otherOffset)}, {runnerUp:.3f}")
  if strength < minimumStrength:
    raise ProjectError(f"the sound of {name} does not match the song clearly enough to trust: {places}, under the "
      f"{formatTime(minimumStrength)} asked for")
  if strength - runnerUp < minimumLead:
    raise ProjectError(f"the sound of {name} matches two stretches of the song nearly alike, so its place is not "
      f"settled: {places}, a lead under the {formatTime(minimumLead)} asked for")
  sync = Sync(song=song.measured.identity.sha256, songOffset=songOffset, strength=Fraction(str(round(strength, 4))),
    runnerUp=Fraction(str(round(runnerUp, 4))))
  return changeSource(projectFolder, name, measuredFrom=entry.measured.identity, sync=sync.model_dump(mode="json"))
