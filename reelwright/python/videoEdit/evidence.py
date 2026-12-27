"""The one form every finding and every answer of the perception tools has.

A finding says what was found, of which subject and at which state of it, on which frames and where in the picture, by
which method, how sure that is and for what kind of footage the sureness was measured, and which frames show it. Its
`is` says which of three things it is: a `fact` that was measured, something `expected` (a drawing held on purpose, a
fade), or something to `act` on; its `kind` puts what is to act on among certain faults, likely faults, things to look at (a
measure found something odd that may well be meant) and matters of taste. Its `state` is the hash of the pictures or sound of its frames: an edit that touches them gives them another, and
the finding is stale (`stale`).

An answer is short by measure: every level of detail has its number of characters, and what does not fit is left out from
the least important on and counted, never cut off in silence."""
import dataclasses
import json

from videoEdit.exactTime import formatMilliseconds
from videoEdit.perceivedMedia import digest

certain, likely, toLookAt, taste = "certain fault", "likely fault", "to look at", "matter of taste"
fact, expected, act = "fact", "expected", "act"
# The characters an answer has, as it is handed back, by its level of detail.
answerLimits = {"whole": 8000, "close": 14000, "moment": 9000}


@dataclasses.dataclass
class Finding:
  """found is a short name of what it is; first to end - 1 are frames for a picture, start and stop seconds for a sound;
  region is (left, top, right, bottom) in percent of the picture; weight orders findings, the greatest first; method is
  the short name under which the answer's madeWith says how it was found and what that was tried on."""
  found: str
  text: str
  weight: float
  method: str
  sureness: str
  isA: str = fact
  kind: str | None = None
  first: int | None = None
  end: int | None = None
  start: float | None = None
  stop: float | None = None
  region: tuple | None = None
  shownBy: tuple = ()
  shot: int | None = None

  def told(self, subject):
    told = {"found": self.found, "is": self.isA, **({"kind": self.kind} if self.kind else {}), "text": self.text}
    if self.first is not None:
      told.update(frames={"start": self.first, "endExclusive": self.end}, state=subject.stateOf(self.first, self.end))
    elif self.start is not None:
      told.update(seconds={"start": f"{self.start:.2f}", "endExclusive": f"{self.stop:.2f}"}, state=subject.soundState())
    if self.region is not None:
      told["region"] = [round(float(side)) for side in self.region]
    if self.first is not None and (origin := subject.originOf(self.first, self.end)):
      told["from"] = origin
    return {**told, "by": self.method, "sure": self.sureness, **({"shownBy": list(self.shownBy)} if self.shownBy else {})}


def seconds(time):
  return formatMilliseconds(time)


def clock(time):
  """A time as a listener writes it down: minutes, seconds and hundredths."""
  hundredths = round(float(time) * 100)
  return f"{hundredths // 6000}:{hundredths // 100 % 60:02d}.{hundredths % 100:02d}"


@dataclasses.dataclass
class Line:
  """A line of an account; of lines that do not all fit the least important goes first."""
  text: str
  importance: float = 1.0


def sizeOf(told):
  """The characters of an answer as the server writes it out."""
  return len(json.dumps(told, ensure_ascii=False))


def answered(subject, detail, lines, findings, pictures, limits, madeWith, limit=None, cursor=None, **more):
  """An answer as a tool returns it, brought under the characters its detail has: findings and lines go from the
  least important on, and what went is counted under leftOut."""
  limit = answerLimits[detail] if limit is None else limit
  findings = sorted(findings, key=lambda finding: -finding.weight)
  kept, shown = list(lines), [finding.told(subject) for finding in findings]
  leftOut = {"lines": 0, "findings": 0}

  def whole():
    return {"of": subject.name, "detail": detail, "account": [line.text for line in kept], "findings": shown,
      "pictures": pictures, "limits": limits, "madeWith": madeWith, **more,
      **({"cursor": cursor} if cursor is not None else {}), "characters": {"most": limit},
      **({"leftOut": {**leftOut, "why": "the answer has reached its characters; ask for a shorter stretch, or the next "
        "level of detail of one"}} if any(leftOut.values()) else {})}
  while sizeOf(whole()) > limit and (len(shown) > 3 or len(kept) > 1):
    # A finding is some six lines long; the two give way in turn, the findings first while there are many.
    if len(shown) > max(3, len(kept) // 3):
      shown.pop()
      leftOut["findings"] += 1
    elif len(kept) > 1:
      kept.pop(min(range(len(kept)), key=lambda place: (kept[place].importance, -place)))
      leftOut["lines"] += 1
    else:
      shown.pop()
      leftOut["findings"] += 1
  return whole()


def stateIn(described):
  return digest(described)[:12]
