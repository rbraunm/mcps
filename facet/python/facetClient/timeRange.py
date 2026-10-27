"""Time ranges the tools take: an ISO 8601 time with its offset, or a duration back from now (15m, 6h, 7d, 2w)."""
import datetime
import re

durationUnits = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def moment(label, text, now):
  match = re.fullmatch(r"(\d+)([smhdw])", text)
  if match is not None:
    return now - datetime.timedelta(seconds=int(match.group(1)) * durationUnits[match.group(2)])
  try:
    parsed = datetime.datetime.fromisoformat(text)
  except ValueError as error:
    raise ValueError(f"{label} is an ISO 8601 time with its offset or a duration such as 6h: {error}") from error
  if parsed.tzinfo is None:
    raise ValueError(f"{label} needs its UTC offset: {text}")
  return parsed


def timeRange(start, end, now=None):
  """The start and end moments; end defaults to now and must come after start."""
  now = now or datetime.datetime.now(datetime.UTC)
  startTime = moment("start", start, now)
  endTime = moment("end", end, now) if end else now
  if startTime >= endTime:
    raise ValueError(f"start {startTime.isoformat()} is not before end {endTime.isoformat()}")
  return startTime, endTime
