"""Operations on sound: what is heard of a shot, a track, the song and the whole mix."""
from typing import Literal

from editSurface.registry import Exact, operation
from videoEdit import keyframes, timelineEdits as edits
from videoEdit.projectFiles import ProjectError


@operation("sound", "volume gain fade in out mute unmute original sound level")
def setSound(edit, shot: int | list[int] | None = None, track: str | None = None, on: bool | None = None, gain: Exact | None = None, fadeIn: int | None = None,
    fadeOut: int | None = None, replace: bool = False):
  """Sets the sound of a shot, of several shots, or the gain of a track. A shot of a picture track is silent until on: true, a gain
  or a fade turns its own clip's sound on; on: false turns it off. gain: decibels, -96 to 24, on every frame (setKeyframes for a
  curve); a shot's and its track's add up. fadeIn, fadeOut: frames from and to silence. replace: keyframes of the gain may go."""
  for one in shot if isinstance(shot, list) else [shot]:
    owned, what = edits.owner(edit.cut, one, track)
    held = owned.gain if one is None else None if owned.sound is None else owned.sound.gain
    if held is not None and keyframes.isKeyed(held) and (gain is not None or on is False):
      edit.losing(replace, f"the {len(held)} keyframes of the gain of {what}")
    edits.setSound(edit.cut, one, track, on, gain, fadeIn, fadeOut)


@operation("sound", "music volume ducking sidechain loudness lufs normalize true peak")
def setMix(edit, songGain: Exact | None = None, duckUnder: list[str] | None = None, duckBy: Exact | None = None, duckFall: int | None = None,
    duckRise: int | None = None, loudness: Exact | Literal["none"] | None = None, truePeak: Exact | None = None, replace: bool = False):
  """Sets what the mix does with the song and with its own level; what is left out stays. songGain: decibels on every frame.
  duckUnder: tracks under whose shots the song goes down by duckBy decibels (12), falling over duckFall frames before a shot and
  rising over duckRise after it; [] takes it off. loudness: what the whole mix is brought to in LUFS (-14 is what music
  streaming plays at, -23 European broadcast), with true peaks under truePeak (-1); none takes it off. replace: keyframes of
  the song's gain may go."""
  if songGain is None and duckUnder is None and duckBy is None and duckFall is None and duckRise is None and loudness is None and truePeak is None:
    raise ProjectError("give what to set: songGain, the ducking or the loudness")
  if songGain is not None and keyframes.isKeyed(edit.cut.songGain):
    edit.losing(replace, f"the {len(edit.cut.songGain)} keyframes of the song's gain")
  edits.setMix(edit.cut, songGain, duckUnder, duckBy, duckFall, duckRise, False if loudness == "none" else loudness, truePeak)
