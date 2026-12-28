"""Times are exact fractions of a second. In files and tool arguments a time is text: a decimal ("12.5") or a
fraction ("1001/30000"), never a binary float."""
import functools
import hashlib
import re
from fractions import Fraction
from typing import Annotated

from pydantic import BeforeValidator, PlainSerializer

# A time of more characters than this is named by its hash where it is part of a file's name.
longestNamedTime = 40
timeText = re.compile(r"\A-?[0-9]+(\.[0-9]+)?\Z|\A-?[0-9]+/[1-9][0-9]*\Z")


class TimeError(ValueError):
  pass


# A timeline file holds tens of numbers a shot, most of them the same few ("0", "1"), and is read whole and checked
# whole on every edit: the texts already parsed and the times already written out are kept.
keptTimes = 65536


@functools.lru_cache(maxsize=keptTimes)
def parsedText(text):
  if not timeText.match(text):
    raise TimeError(f"a time is text holding seconds as a decimal or a fraction, such as \"12.5\" or \"1001/30000\", "
      f"got {text!r}")
  return Fraction(text)


def parseTime(text):
  if isinstance(text, Fraction):
    return text
  if not isinstance(text, str):
    raise TimeError(f"a time is text holding seconds as a decimal or a fraction, such as \"12.5\" or \"1001/30000\", "
      f"got {text!r}")
  return parsedText(text)


clockText = re.compile(r"\A(?:([0-9]+):)?([0-9]+):([0-9]{2}(?:\.[0-9]+)?)\Z")


def clockTime(text):
  """A time as a tool is asked with it: seconds as a file holds them, or minutes and seconds as a film's plan writes them, 2:30.62."""
  found = clockText.match(text) if isinstance(text, str) else None
  if not found:
    return parseTime(text)
  return (int(found[1] or 0) * 60 + int(found[2])) * 60 + Fraction(found[3])


@functools.lru_cache(maxsize=keptTimes)
def formatTime(time):
  """The shortest exact text of a time: a decimal when one is exact, else a fraction."""
  denominator = time.denominator
  digits = 0
  while denominator % 10 == 0:
    denominator //= 10
    digits += 1
  while denominator % 2 == 0:
    denominator //= 2
    digits += 1
  while denominator % 5 == 0:
    denominator //= 5
    digits += 1
  if denominator != 1:
    return f"{time.numerator}/{time.denominator}"
  scaled = abs(time.numerator) * 10 ** digits // time.denominator
  whole, fraction = divmod(scaled, 10 ** digits)
  text = f"{whole}.{fraction:0{digits}d}" if digits else str(whole)
  return f"-{text}" if time < 0 else text


def timeInName(time):
  """A time as part of a file's name: its exact text, a fraction's slash written out, or for a time of very many
  digits, which no file's name has room for, the start of its text's hash."""
  text = formatTime(time).replace("/", "over")
  return text if len(text) <= longestNamedTime else f"hash{hashlib.sha256(text.encode('ascii')).hexdigest()[:16]}"


def formatMilliseconds(time):
  """A time rounded down to the millisecond, for labels people read; never parsed back."""
  milliseconds = time.numerator * 1000 // time.denominator
  return f"{milliseconds // 1000}.{milliseconds % 1000:03d}"


ExactTime = Annotated[Fraction, BeforeValidator(parseTime), PlainSerializer(formatTime, return_type=str)]
ExactRatio = Annotated[Fraction, BeforeValidator(parseTime), PlainSerializer(formatTime, return_type=str)]
