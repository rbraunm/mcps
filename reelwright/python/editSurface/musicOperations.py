"""Operations that make a picture go with what is heard."""
from typing import Literal

from editSurface.registry import Exact, operation
from videoEdit import keyframes, soundWork, timelineEdits as edits


@operation("music", "pulse beat drums bass voice loudness react audio reactive visualizer")
def followSound(edit, shot: int, value: str, what: Literal["drums", "bass", "voice", "other", "mix", "kick", "snare", "cymbal", "beats"], low: Exact, high: Exact,
    source: str | None = None, firstFrame: int | None = None, lastFrame: int | None = None, hold: int = 8, replace: bool = False):
  """Writes keyframes that make one of a shot's values go with a sound. value: any the shot holds keyframes of (opacity, scale,
  positionX, look.glow ...). what: the level of drums, bass, voice, other or the mix; or a stroke at each kick, snare, cymbal
  or beat that dies down over hold frames. low and high: the value where the sound is silent and where it is loudest. The sound is
  the song as the timeline plays it, or source, a logged sound that then starts with the shot. firstFrame, lastFrame: frames of the
  timeline, the shot's own when left out. Needs the optional models. replace: keyframes the value holds may go."""
  project, cut = edit.project, edit.cut
  owned = edits.owner(cut, shot, None, value)[0]
  if keyframes.isKeyed(owned.value(value)):
    edit.losing(replace, f"the {len(owned.value(value))} keyframes of {value} of shot {shot}")
  numbers, heard = soundWork.followSound(project, cut, shot, value, what, float(low), float(high), source, (firstFrame, lastFrame), hold)
  owned.setValue(value, numbers)
  edit.link("followSound", shot, [value], *([{"song": "measured"}, {"setting": "placeInTheSong"}] if source is None else [{"source": source}]),
    {"shot": shot, "fields": ["length"]})
  return {"value": value, "follows": what, "heard": heard, "keyframes": len(numbers)}
