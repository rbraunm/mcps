"""Where a take sits against the song, measured from sound: the take's own sound is slid along the song's, and the
place where the two are most alike is the answer. How alike they are at a place is the product of the take and the
stretch of song under it, each brought to the same loudness: 1 for the same sound at any level, 0 for unrelated
sound. Every place is tried at 8 kHz; the best few are then each settled to the sample at 48 kHz, and it is those
48 kHz figures, measured one way for all of them, that decide which place is the answer and by how much it
leads."""
from fractions import Fraction

import numpy

from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError
from videoEdit.songMap import loadSong, verifiedSong
from videoEdit.sourceLibrary import Sync, SyncMeasure, changeSource, loadSource, verifiedSource

coarseRate = 8000
fineRate = 48000
fineReach = 2 * fineRate // coarseRate
apart = coarseRate // 20
settledPlaces = 4
# How much of a sound has to lie on the other at a place, counted in the samples of it that have sound, so that
# silence before or after a take's playback counts for nothing. A place can be the answer when half of the take's
# sound, or half of the song's, lies on the other. A place with less, down to an eighth, cannot be the answer and
# is still compared: where it is as alike as the answer, the take's place cannot be told from sound.
answerShare = 0.5
comparedShare = 0.125
# A stretch of a hundredth of a second has sound when its power is within 30 dB of the whole sound's.
soundingStretch = Fraction(1, 100)
soundingPower = 1e-3
quietest = 1e-8
stateIt = "setSourceSync records the offset when a look or a listen tells which place it is"


def decoded(tools, sound, rate):
  """The sound of (path, audio stream) as mono samples at a rate, from its first sample."""
  pcm, _ = tools.runFFmpeg(["-i", sound[0], "-map", f"0:{sound[1]}", "-af",
    f"aresample={rate},aformat=sample_fmts=flt:channel_layouts=mono", "-f", "f32le", "-"])
  return numpy.frombuffer(pcm, dtype=numpy.float32).astype(numpy.float64)


def soundingBefore(samples, rate):
  """For each count of samples from the start, how many of those samples have sound."""
  stretch = int(rate * soundingStretch)
  starts = numpy.arange(0, len(samples), stretch)
  lengths = numpy.diff(numpy.append(starts, len(samples)))
  power = numpy.add.reduceat(samples ** 2, starts) / lengths
  sounding = power > soundingPower * numpy.mean(samples ** 2)
  return numpy.concatenate(([0], numpy.cumsum(numpy.repeat(sounding, lengths))))


def alikeness(song, take, rate):
  """(lags, how alike the take and the song under it are at each, the share of sound lying on the other at each),
  for every lag from the take's last sample on the song's first (lag 1 - len(take)) to its first sample on the
  song's last. How alike is minus infinity where either is silent under the other; the share is the larger of the
  take's sounding samples inside the overlap over all of the take's, and the same for the song."""
  lags = numpy.arange(1 - len(take), len(song))
  first, last = numpy.maximum(lags, 0), numpy.minimum(lags + len(take), len(song))
  energyBefore = lambda samples: numpy.concatenate(([0.0], numpy.cumsum(samples ** 2)))
  songBefore, takeBefore = energyBefore(song), energyBefore(take)
  songEnergy, takeEnergy = songBefore[last] - songBefore[first], takeBefore[last - lags] - takeBefore[first - lags]
  overlap = last - first
  heard = ((songEnergy > quietest * overlap * songBefore[-1] / len(song))
    & (takeEnergy > quietest * overlap * takeBefore[-1] / len(take)))
  alike = numpy.full(len(lags), -numpy.inf)
  # Loaded where it is used: scipy's signal package takes as long to load as the rest of the server together, and
  # the server starts once for every session.
  from scipy import signal
  products = signal.correlate(song, take, mode="full", method="fft")
  alike[heard] = products[heard] / numpy.sqrt(songEnergy[heard] * takeEnergy[heard])
  songSounding, takeSounding = soundingBefore(song, rate), soundingBefore(take, rate)
  share = numpy.zeros(len(lags))
  # Where both are heard both have sounding samples, so neither total is zero.
  share[heard] = numpy.maximum((songSounding[last] - songSounding[first])[heard] / songSounding[-1],
    (takeSounding[last - lags] - takeSounding[first - lags])[heard] / takeSounding[-1])
  return lags, alike, share


def settledPlacesOf(tools, songSound, takeSound):
  """The places where the take is most like the song, best first: each (lag in 48 kHz samples at which the take's
  first sample lies on the song, how alike the two are there, whether the place can be the answer). They are the
  best places of the search at 8 kHz that can be the answer and the best that cannot, at least 50 ms apart, each
  settled to the sample and measured at 48 kHz; each sound is (path, audio stream)."""
  lags, alike, share = alikeness(decoded(tools, songSound, coarseRate), decoded(tools, takeSound, coarseRate),
    coarseRate)
  alike[share < comparedShare] = -numpy.inf
  song, take = decoded(tools, songSound, fineRate), decoded(tools, takeSound, fineRate)
  finer = fineRate // coarseRate
  places = []
  for canAnswer in (True, False):
    for _ in range(settledPlaces):
      best = int(numpy.argmax(numpy.where((share >= answerShare) == canAnswer, alike, -numpy.inf)))
      if not numpy.isfinite(alike[best]) or (share[best] >= answerShare) != canAnswer:
        break
      centre = int(lags[best]) * finer
      # Only the stretch of song the take can lie on near that place is tried, so settling costs the same for any
      # song.
      songFrom = max(0, centre - fineReach)
      fineLags, fineAlike, _ = alikeness(song[songFrom:centre + fineReach + len(take)], take, fineRate)
      near = (fineLags + songFrom >= centre - fineReach) & (fineLags + songFrom <= centre + fineReach)
      settled = int(numpy.argmax(numpy.where(near, fineAlike, -numpy.inf)))
      if numpy.isfinite(fineAlike[settled]) and near[settled]:
        places.append((int(fineLags[settled]) + songFrom, float(fineAlike[settled]), canAnswer))
      alike[max(0, best - apart):best + apart + 1] = -numpy.inf
  # Places as alike as each other to the four digits a strength is recorded with stand in the order of their lags,
  # so that the same two are named the same way round on every run.
  return sorted(places, key=lambda place: (-round(place[1], 4), place[0]))


def measureSourceSync(tools, roots, projectFolder, name, minimumStrength, minimumLead):
  """Measures the take against the project's song and records the offset in the take's library entry. A match
  weaker than minimumStrength, or one that leads the best other place by less than minimumLead, is refused with
  both places: the first is not the song, and the second cannot be told from sound."""
  entry, takePath, _ = verifiedSource(tools, roots, projectFolder, name)
  if entry.kind != "video" or entry.measured.audio is None:
    raise ProjectError(f"{name} is {entry.kind}" + (" without sound" if entry.kind == "video" else "")
      + "; a take is placed against the song by its own sound, so it needs a picture and sound")
  song, songPath = verifiedSong(tools, roots, projectFolder)
  places = settledPlacesOf(tools, (songPath, song.measured.audio.stream), (takePath, entry.measured.audio.stream))
  if not places:
    raise ProjectError("the take's sound or the song's is silent, so there is nothing to match")
  soundStart = entry.measured.audio.startTime - entry.measured.video.startTime
  offsetOf = lambda place: Fraction(place[0], fineRate) - soundStart
  described = lambda place: (f"with the clip's first frame at {formatTime(offsetOf(place))} of the song, agrees "
    f"{place[1]:.3f}")
  answers = [place for place in places if place[2]]
  if not answers:
    raise ProjectError(f"the sound of {name} has sound on the song's only where less than half of either lies on "
      f"the other, which cannot be measured as its place: the best such place, {described(places[0])} (1 is the same "
      f"sound); {stateIt}")
  best = answers[0]
  others = [place for place in places if place is not best]
  runnerUp = others[0] if others else None
  told = f"the best place, {described(best)} (1 is the same sound)" + (
    f" and the best other place, {described(runnerUp)}" if runnerUp else "")
  if best[1] < minimumStrength:
    raise ProjectError(f"the sound of {name} does not match the song clearly enough to trust: {told}, under the "
      f"{formatTime(minimumStrength)} asked for")
  otherStrength = runnerUp[1] if runnerUp else 0.0
  if best[1] - otherStrength < minimumLead:
    why = ("matches two stretches of the song nearly alike" if runnerUp is None or runnerUp[2] else "is as much "
      "like the song at a place where less than half of either lies on the other, which cannot be measured as its place")
    raise ProjectError(f"the sound of {name} {why}, so its place cannot be told from sound: {told}, a lead under the "
      f"{formatTime(minimumLead)} asked for; {stateIt}")
  sync = Sync(song=song.sound[0], songStream=song.sound[1], songOffset=offsetOf(best), measured=SyncMeasure(
    strength=Fraction(str(round(best[1], 4))), runnerUp=Fraction(str(round(otherStrength, 4)))))
  return changeSource(projectFolder, name, measuredFrom=entry.measured.identity, sync=sync.model_dump(mode="json"))


def setSourceSync(projectFolder, name, songOffset):
  """Records a stated offset in a take's library entry, marked as not measured: for a take whose place a
  measurement cannot tell, or one without usable sound."""
  entry = loadSource(projectFolder, name)
  if entry.kind != "video":
    raise ProjectError(f"{name} is {entry.kind}; only a clip with a picture is placed against the song")
  song = loadSong(projectFolder)
  sync = Sync(song=song.sound[0], songStream=song.sound[1], songOffset=songOffset, measured=None)
  return changeSource(projectFolder, name, measuredFrom=entry.measured.identity, sync=sync.model_dump(mode="json"))
