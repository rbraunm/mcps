"""ElevenLabs as one who does work on sound, and makes pictures (pictures.py), when a caller chose it by name: writing down
words, laying known words on a sound, lifting a voice out of a sound, parting a song, and making a voice line, a sound effect
or music. Each call sends the sound, the text or the pictures to that service; nothing here is called unless a tool was
told provider elevenLabs.

What a call is thought to cost is worked out from the service's published prices before it, set aside in the ledger, and
replaced by what the service itself says after it: the character-cost header of its answer, or, where an answer
carries none (music, stems and pictures, as of 2026-12-27), the workspace's own account of what that model took in that minute.

The key comes from OpenBao through facetClient, an optional part of this server, and is in no message, log or error."""
import datetime
import io
import json
import math
import time
import urllib.error
import urllib.request
import uuid
import wave
import zipfile

import numpy

from paidWork.ledger import Ledger, PaidWorkError

address = "https://api.elevenlabs.io"
keyPath = "services/elevenlabs/api"
longestWait = 600
# The account counts a call some seconds after it was made.
settleAfter = 90
soundRate = 44100
# Credits by operation: (a unit, credits a unit, where the number is from). The published prices are in dollars, and a
# plan's credits are taken at the plan's own rate: these are what a Pro plan was charged on 2026-12-27, a tenth put on
# top, so an estimate is a little high as a rule. The ledger shows it beside what was charged.
prices = {
  "transcribe": ("minute", 26, "2 credits for 5 seconds"), "align": ("minute", 26, "2 credits for 5 seconds"),
  "isolate": ("minute", 800, "62 credits for 5.1 seconds"), "separate": ("minute", 2010, "183 credits for 6 seconds"),
  "speech": ("character", 0.55, "38 credits for 78 characters"), "effect": ("second", 13.2, "24 credits for 2 seconds"),
  "music": ("minute", 1000, "91 credits for 6 seconds")}
# The models, as the service's own account of usage names them.
modelNames = {"transcribe": "scribe_v3", "align": "eleven_alignment_v1", "isolate": "audio_isolation", "separate": "six_stems_v1", "speech": "eleven_v4",
  "effect": "eleven_text_to_sound_v3", "music": "music_v2_5"}
paths = {"transcribe": "/v1/speech-to-text", "align": "/v1/forced-alignment", "isolate": "/v1/audio-isolation", "separate": "/v1/music/stem-separation",
  "speech": "/v1/text-to-speech/", "effect": "/v1/sound-generation", "music": "/v1/music", "picture": "/v1/flows/image"}
usualVoice = "JBFqnCBsd6RMkjVDRZzb"


def keyFromSecretStore():
  try:
    from facetClient.secretStore import SecretStoreError, readSecret
  except ImportError as error:
    raise PaidWorkError("provider elevenLabs needs an API key, which this server reads from OpenBao through facetClient, and that is not installed on this machine (see the README, "
      "\"ElevenLabs\"); provider local needs neither") from error
  try:
    key = readSecret(keyPath).get("apiKey")
  except (SecretStoreError, OSError) as error:
    raise PaidWorkError(f"the API key for ElevenLabs could not be read from OpenBao ({type(error).__name__}); provider local needs none") from error
  if not isinstance(key, str) or not key:
    raise PaidWorkError(f"the OpenBao secret {keyPath} has no apiKey; provider local needs none")
  return key


def sent(request):
  """(status, headers, body) of a request: the one place this module meets the network."""
  try:
    with urllib.request.urlopen(request, timeout=longestWait) as answer:
      return answer.status, {name.lower(): value for name, value in answer.headers.items()}, answer.read()
  except urllib.error.HTTPError as error:
    return error.code, {name.lower(): value for name, value in error.headers.items()}, error.read()


def multipart(fields, files):
  """(content type, body) of a form of text fields and files, each (name, file name, content type, bytes)."""
  edge = uuid.uuid4().hex
  parts = [f"--{edge}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8") for name, value in fields]
  for name, fileName, kind, content in files:
    parts += [f"--{edge}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{fileName}\"\r\nContent-Type: {kind}\r\n\r\n".encode("utf-8"), content, b"\r\n"]
  return f"multipart/form-data; boundary={edge}", b"".join([*parts, f"--{edge}--\r\n".encode("ascii")])


def asWave(samples, rate):
  """A sound [sample, channel] as a WAV file of 16 bits."""
  held = io.BytesIO()
  with wave.open(held, "wb") as written:
    written.setnchannels(samples.shape[1])
    written.setsampwidth(2)
    written.setframerate(rate)
    written.writeframes(numpy.round(numpy.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
  return held.getvalue()


class ElevenLabs:
  """The service for one tool call: who asks (project, tool), and the ledger its calls go into."""
  name = "elevenLabs"

  def __init__(self, project, tool, folder=None, readKey=keyFromSecretStore, send=sent):
    self.project, self.tool, self.readKey, self.send = project, tool, readKey, send
    self.ledger, self.key = Ledger(folder), None

  def headers(self):
    if self.key is None:
      self.key = self.readKey()
    return {"xi-api-key": self.key, "Accept": "*/*"}

  def estimate(self, operation, units):
    return max(1, math.ceil(prices[operation][1] * units))

  def asked(self, operation, units, path, contentType, body, answerKey):
    """(the answer's body, what the ledger says of the call) of one paid call whose price goes by its length."""
    return self.called(operation, modelNames[operation], units, prices[operation][0], self.estimate(operation, units), path, contentType, body, answerKey)

  def called(self, operation, model, units, unit, guess, path, contentType, body, answerKey):
    """(the answer's body, what the ledger says of the call) of one paid call: reserved, sent, and closed with what the
    service says it took."""
    # The key is read first: a call that cannot be made reserves nothing.
    request = urllib.request.Request(address + path, data=body, method="POST", headers={**self.headers(), "Content-Type": contentType})
    if any(entry["state"] == "unsettled" and self.ledger.clock() - entry["began"] > settleAfter for entry in self.ledger.entries()):
      self.settle()
    number = self.ledger.reserve(self.project, self.tool, operation, model, round(units, 3), unit, guess, answerKey)
    try:
      status, headers, answer = self.send(request)
    except (OSError, TimeoutError) as error:
      self.ledger.close(number, "unknown", note=f"the connection broke: {type(error).__name__}")
      raise PaidWorkError(f"the connection to ElevenLabs broke after the call was sent ({type(error).__name__}), so it may have been done and charged up to {guess} credits: ledger entry "
        f"{number} says unknown, and settling asks the service") from error
    requestID = headers.get("x-trace-id")
    if status >= 400:
      self.ledger.close(number, "notCharged", 0, requestID, f"refused with {status}")
      raise PaidWorkError(f"ElevenLabs refused the call with {status}: {reasonIn(answer)}; nothing was charged (ledger entry {number})")
    cost = headers.get("character-cost")
    if cost is not None and cost.isdigit():
      self.ledger.close(number, "charged", int(cost), requestID)
    else:
      self.ledger.close(number, "unsettled", None, requestID, "the answer did not say what it cost")
    return answer, {"ledgerEntry": number, "estimatedCredits": guess, "chargedCredits": int(cost) if cost is not None and cost.isdigit() else None,
      **({} if cost is not None else {"note": "the answer did not say what it cost; settling asks the service"})}

  # --- the work ---

  def transcribe(self, samples, rate, language, answerKey):
    """({"words": [{"text", "start", "end", "speaker"}], "events": [...]}, the ledger's word on it)."""
    kind, body = multipart([("model_id", "scribe_v3"), ("tag_audio_events", "true"), ("diarize", "true"), ("timestamps_granularity", "word"),
      *([("language_code", language)] if language else [])], [("file", "sound.wav", "audio/wav", asWave(samples, rate))])
    answer, paid = self.asked("transcribe", len(samples) / rate / 60, "/v1/speech-to-text", kind, body, answerKey)
    told = json.loads(answer)
    words = [word for word in told["words"] if word["type"] == "word"]
    return {"language": told.get("language_code"), "words": [{"text": word["text"], "start": word["start"], "end": word["end"], "speaker": word.get("speaker_id")} for word in words],
      "events": [{"text": word["text"], "start": word["start"], "end": word["end"]} for word in told["words"] if word["type"] == "audio_event"]}, paid

  def align(self, samples, rate, text, answerKey):
    """([{"text", "start", "end", "loss"}], the ledger's word on it) of known words laid on a sound."""
    kind, body = multipart([("text", text)], [("file", "sound.wav", "audio/wav", asWave(samples, rate))])
    answer, paid = self.asked("align", len(samples) / rate / 60, "/v1/forced-alignment", kind, body, answerKey)
    return [word for word in json.loads(answer)["words"] if word["text"].strip()], paid

  def isolate(self, samples, rate, answerKey):
    """(the voice as an encoded file, the ledger's word on it)."""
    kind, body = multipart([], [("audio", "sound.wav", "audio/wav", asWave(samples, rate))])
    return self.asked("isolate", len(samples) / rate / 60, "/v1/audio-isolation", kind, body, answerKey)

  def separate(self, samples, rate, answerKey):
    """({part: encoded file}, the ledger's word on it) of a song's parts, named as the service names them."""
    kind, body = multipart([], [("file", "sound.wav", "audio/wav", asWave(samples, rate))])
    answer, paid = self.asked("separate", len(samples) / rate / 60, "/v1/music/stem-separation?output_format=mp3_44100_192", kind, body, answerKey)
    with zipfile.ZipFile(io.BytesIO(answer)) as archive:
      return {name.rsplit("/", 1)[-1].rsplit(".", 1)[0]: archive.read(name) for name in archive.namelist() if not name.endswith("/")}, paid

  def speech(self, text, voice, answerKey):
    body = json.dumps({"text": text, "model_id": "eleven_v4"}).encode("utf-8")
    return self.asked("speech", len(text), f"/v1/text-to-speech/{voice or usualVoice}?output_format=mp3_44100_192", "application/json", body, answerKey)

  def effect(self, text, seconds, answerKey):
    body = json.dumps({"text": text, "duration_seconds": seconds, "model_id": "eleven_text_to_sound_v3"}).encode("utf-8")
    return self.asked("effect", seconds, "/v1/sound-generation?output_format=mp3_44100_192", "application/json", body, answerKey)

  def music(self, text, seconds, answerKey):
    body = json.dumps({"prompt": text, "music_length_ms": int(seconds * 1000), "model_id": "music_v2_5"}).encode("utf-8")
    return self.asked("music", seconds / 60, "/v1/music?output_format=auto", "application/json", body, answerKey)

  def pictureAsked(self, kind, guess, body, answerKey):
    """(the ledger's entry, the job) of a picture that is asked for."""
    answer, paid = self.called("picture", kind, 1, "picture", guess, paths["picture"], "application/json", json.dumps(body).encode("utf-8"), answerKey)
    job = json.loads(answer)["id"]
    self.ledger.keepJob(paid["ledgerEntry"], job)
    return paid["ledgerEntry"], job

  def pictureDone(self, number, job, longest, every):
    """(content, type) of a picture that was asked for, once it is made. A job that failed is not charged."""
    until = time.monotonic() + longest
    while (told := self.told(f"{paths['picture']}/{job}"))["status"] not in ("completed", "failed"):
      if time.monotonic() > until:
        raise PaidWorkError(f"the picture is still being made after {longest} seconds; the same request again goes on waiting for it and does not pay twice (ledger entry {number})")
      time.sleep(every)
    if told["status"] == "failed":
      self.ledger.close(number, "notCharged", 0, None, f"failed: {told.get('failure_reason')}")
      raise PaidWorkError(f"ElevenLabs could not make the picture ({told.get('failure_reason')}): {str(told.get('error_message'))[:300]}; nothing was charged (ledger entry {number})")
    try:
      status, _, content = self.send(urllib.request.Request(told["content_url"]))
    except OSError as error:
      raise PaidWorkError(f"the picture was made and could not be fetched ({type(error).__name__}); the same request again fetches it and does not pay twice") from error
    if status >= 400:
      raise PaidWorkError(f"the picture was made and could not be fetched ({status}); the same request again fetches it and does not pay twice")
    return content, told["content_mime_type"]

  # --- the account ---

  def told(self, path, body=None):
    """The service's answer to a question that costs nothing."""
    request = urllib.request.Request(address + path, data=None if body is None else json.dumps(body).encode("utf-8"), method="GET" if body is None else "POST",
      headers={**self.headers(), **({} if body is None else {"Content-Type": "application/json"})})
    try:
      status, _, answer = self.send(request)
    except OSError as error:
      raise PaidWorkError(f"ElevenLabs could not be reached: {type(error).__name__}") from error
    if status >= 400:
      raise PaidWorkError(f"ElevenLabs refused the question with {status}: {reasonIn(answer)}")
    return json.loads(answer)

  def account(self):
    """{"used", "limit", "left", "resetsAt"} in credits, as the account itself counts them."""
    told = self.told("/v1/user/subscription")
    return {"plan": told["tier"], "used": told["character_count"], "limit": told["character_limit"], "left": told["character_limit"] - told["character_count"],
      "resetsAt": told.get("next_character_count_reset_unix")}

  def settle(self):
    """Asks the service what became of every call that is not settled: whether it is in its list of requests, by the
    trace the answer named or, where no answer came, by its kind and time; and what that model took in that minute. A
    call that never arrived was not charged. What cannot be told yet stays open."""
    # A call still reserved long after the longest wait was left behind by a process that died.
    waiting = [entry for entry in self.ledger.entries() if entry["state"] in ("unsettled", "unknown") or entry["state"] == "reserved" and self.ledger.clock() - entry["began"] > 2 * longestWait]
    if not waiting:
      return {"settled": 0, "stillOpen": 0}
    now = time.time()
    start, end = int((min(entry["began"] for entry in waiting) - 60) // 60 * 60000), int(now * 1000)
    told = self.told("/v1/workspace/analytics/requests", {"start_time": start, "end_time": end, "sort": "asc", "limit": 1000})
    requests = [dict(zip(told["columns"], row)) for row in told["rows"]]
    told = self.told("/v1/workspace/analytics/query/usage-by-product-over-time", {"start_time": start, "end_time": end, "interval_seconds": 60, "group_by": ["model"]})
    used = {(row["model"], row["timestamp"][:16]): row for row in (dict(zip(told["columns"], line)) for line in told["rows"])}
    claimed = {entry["requestID"] for entry in self.ledger.entries()}
    settled = 0
    for entry in waiting:
      moment = lambda request: datetime.datetime.fromisoformat(request["timestamp"]).timestamp()
      match = next((request for request in requests if entry["requestID"] and request["trace_id"] == entry["requestID"]), None) or next((request for request in requests
        if entry["state"] in ("unknown", "reserved") and request["trace_id"] not in claimed and request["path"].startswith(paths[entry["operation"]]) and -5 <= moment(request) - entry["began"] <= 60), None)
      if match is None:
        # The list lags by a minute or so: only what is still not in it much later never arrived.
        if entry["state"] in ("unknown", "reserved") and now - entry["began"] > 900:
          self.ledger.close(entry["id"], "notCharged", 0, None, "the service has no such request: it never arrived")
          settled += 1
        continue
      if match["response_code"] >= 400:
        self.ledger.close(entry["id"], "notCharged", 0, match["trace_id"], f"refused with {match['response_code']}")
        settled += 1
        continue
      if entry["operation"] == "picture":
        price = pricePaid(entry["model"], match["timestamp"][:16], used)
        if price is not None:
          self.ledger.close(entry["id"], "charged", price, match["trace_id"], "settled from the service's account of that minute")
          settled += 1
        continue
      minute = used.get((entry["model"], match["timestamp"][:16]))
      if minute and minute["usage_count"]:
        # Of several calls in one minute each took its share by its length.
        share = 1.0 if minute["usage_count"] == 1 or not minute["total_minutes"] else min(1.0, entry["units"] / {"minute": 1, "second": 60, "character": 1e9}[entry["unit"]] / minute["total_minutes"])
        self.ledger.close(entry["id"], "charged", round(minute["total_usage"] * share), match["trace_id"], "settled from the service's account of that minute")
        settled += 1
    return {"settled": settled, "stillOpen": len(waiting) - settled}


def pricePaid(kind, minute, used):
  """What a picture was charged, by the account's rows {(model, minute): row}: the first of its model and size from the
  minute it was asked for on. None while the account has none."""
  model, *parts = kind.split(" ")
  # The account's names end in the size or the quality, whichever its price goes by: gemini-3.1-flash-lite-image-1K, gpt-image-2-low.
  mine = lambda name: name == model or name.startswith(f"{model}-") and set(name[len(model) + 1:].split("-")) <= set(parts)
  rows = sorted(((when, name, row) for (name, when), row in used.items() if when >= minute and row["usage_count"] and mine(name)), key=lambda one: one[:2])
  return round(rows[0][2]["total_usage"] / rows[0][2]["usage_count"]) if rows else None


def reasonIn(answer):
  """What a refusal says, without anything of the request."""
  try:
    detail = json.loads(answer).get("detail")
  except (ValueError, AttributeError):
    return "no reason given"
  if isinstance(detail, dict):
    detail = detail.get("message") or detail.get("status")
  elif isinstance(detail, list) and detail:
    detail = "; ".join(str(one.get("msg", "")) for one in detail if isinstance(one, dict))
  return str(detail)[:300]
