"""Pictures made from a description, and from other pictures, by the models ElevenLabs offers.

A picture is made as a job there: it is asked for, and fetched when it is done. The job's name goes into the ledger the
moment it is known, so a caller that dies while it waits finds the same picture when it asks again and pays once. What
was made is kept on this machine by its prompt, model, settings and the content of its references (madeFolder), with
picture.json beside it; the same request is answered from there. take makes another one of the same request.

What a picture costs is published nowhere (2026-12-27); an answer does not say it either. The service's own account does, by
model and minute, some seconds later. So a picture of a kind this machine has bought before is thought to cost what it
did then, of a kind that was measured what the table says, and of any other the caller states the most it may cost."""
import base64
import dataclasses
import hashlib
import json
import os
import time

from paidWork.ledger import PaidWorkError, machineFolder

ratiosOfGemini = ("auto", "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9")
ratiosOfSeedream = ("auto", "1:1", "3:4", "16:9", "4:3", "9:16")
ratiosOfGPT = ("auto", "1:1", "4:5", "5:4", "3:4", "4:3", "2:3", "3:2", "1:2", "2:1", "9:16", "16:9", "21:9", "1:3", "3:1")
longestPrompt, largestReference = 8000, 25_000_000
mimeTypes = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"RIFF": "image/webp"}
extensions = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
longestMaking, askEvery = 600, 2.0


@dataclasses.dataclass(frozen=True)
class PictureModel:
  """What a model may be asked: the shapes, sizes and qualities it knows, the first of each being what it takes when nothing
  is said, and how many pictures it can go by."""
  aspectRatios: tuple
  resolutions: tuple = ()
  qualities: tuple = ()
  references: int = 10
  hasSeed: bool = False
  hasMask: bool = False
  hasBackground: bool = False


def ofGPT(qualities=("high", "low", "medium", "xhigh", "max"), hasBackground=True):
  return PictureModel(("16:9", *(ratio for ratio in ratiosOfGPT if ratio != "16:9")), ("1K", "2K", "4K"), qualities, hasMask=True, hasBackground=hasBackground)


def wide(ratios):
  return ("16:9", *(ratio for ratio in ratios if ratio != "16:9"))


# As the service's description of its interface has them on 2026-12-27; those it calls deprecated are left out. It refuses the
# bytedance ones (403) until its support has opened them for the account.
modelsOfPictures = {
  "bytedance-seedream-5-lite": PictureModel(wide(ratiosOfSeedream), ("2K", "3K"), hasSeed=True),
  "bytedance-seedream-5-pro": PictureModel(wide(ratiosOfSeedream), ("2K", "1K"), hasSeed=True),
  "gemini-2.5-flash-image": PictureModel(wide(ratiosOfGemini), references=5),
  "gemini-3-pro-image": PictureModel(wide(ratiosOfGemini), ("1K", "2K", "4K")),
  "gemini-3.1-flash-image": PictureModel((*wide(ratiosOfGemini), "1:4", "4:1", "1:8", "8:1"), ("1K", "512", "2K", "4K"), references=14),
  "gemini-3.1-flash-lite-image": PictureModel(wide(ratiosOfGemini), ("1K",), references=14),
  "gpt-image-2": ofGPT(("medium", "low", "high"), hasBackground=False),
  "gpt-image-2.5-flare": ofGPT(), "gpt-image-2.5-sunburst": ofGPT(), "gpt-image-2.6-flare": ofGPT(), "gpt-image-2.6-sunburst": ofGPT()}
# Credits a picture by its kind (kindOf), as the account was charged on 2026-12-27.
measured = {"gemini-3.1-flash-lite-image 1K": 206, "gemini-3.1-flash-lite-image 1K 1 references": 309, "gpt-image-2 1K low": 48}
wordsOfSettings = {"aspectRatio": "aspect_ratio", "resolution": "resolution", "quality": "quality", "background": "background", "seed": "seed"}


def madeFolder(folder=None):
  return os.path.join(machineFolder() if folder is None else folder, "pictures")


def checkedSettings(model, settings):
  """The settings of a request, with what the model takes where nothing is said put in."""
  if model not in modelsOfPictures:
    raise PaidWorkError(f"the models for pictures are {list(modelsOfPictures)}, got {model!r:.60}")
  known = modelsOfPictures[model]
  allowed = {"aspectRatio": known.aspectRatios, "resolution": known.resolutions, "quality": known.qualities, "background": ("auto", "opaque", "transparent") if known.hasBackground else ()}
  settings = {name: value for name, value in settings.items() if value is not None}
  for name, value in settings.items():
    if name == "seed":
      if not known.hasSeed or isinstance(value, bool) or not isinstance(value, int):
        raise PaidWorkError(f"{model} takes " + ("a whole number for seed" if known.hasSeed else "no seed"))
    elif value not in allowed.get(name, ()):
      raise PaidWorkError(f"{model} takes " + (f"{name} {list(allowed[name])}, got {value!r:.40}" if allowed.get(name) else f"no {name}"))
  return {**{name: values[0] for name, values in allowed.items() if values}, **settings}


def referenceOf(path):
  """(its content, its type) of a picture to go by."""
  try:
    with open(path, "rb") as held:
      content = held.read(largestReference + 1)
  except OSError as error:
    raise PaidWorkError(f"the reference {path} cannot be read: {error.strerror}") from error
  kind = next((kind for start, kind in mimeTypes.items() if content.startswith(start)), None)
  if kind is None or len(content) > largestReference:
    raise PaidWorkError(f"a reference is a PNG, JPEG or WebP file of {largestReference // 1_000_000} MB at most; {path} is none")
  return content, kind


def kindOf(model, settings, count):
  """What decides the price of a picture, as the ledger names it."""
  parts = [model, settings.get("resolution"), settings.get("quality"), f"{count} references" if count else None]
  return " ".join(part for part in parts if part)


def thoughtToCost(ledger, model, settings, count, mostCredits):
  """(credits, where the number is from)."""
  kind = kindOf(model, settings, count)
  last = ledger.lastCharge("picture", kind)
  if last is not None:
    return last, "what the last one of this kind was charged"
  if kind in measured:
    return measured[kind], "what one was charged on 2026-12-27"
  if mostCredits is None:
    raise PaidWorkError(f"nobody has bought a picture of this kind on this machine yet ({kind}), and the service publishes no price: state mostCredits, the most it may cost. For "
      "comparison: " + ", ".join(f"{name} took {credits}" for name, credits in measured.items()))
  return mostCredits, "the most the caller allows"


def makePicture(service, prompt, model, settings=None, references=(), mask=None, take=1, mostCredits=None, folder=None):
  """{"file": the picture on this machine, "record": what it was made by, "ledger": what it was thought to cost and did}.
  service is an ElevenLabs. settings: aspectRatio, resolution, quality, background, seed, as the model takes them.
  references: paths of pictures to go by; mask: one whose clear places say where the first of them may be changed. The prompt
  and those pictures are sent to the service. mostCredits: a call thought to cost more is not made. folder: where what was
  bought is kept, this machine's own when left out."""
  if not prompt.strip() or len(prompt) > longestPrompt:
    raise PaidWorkError(f"a prompt is 1 to {longestPrompt} characters, got {len(prompt)}")
  if isinstance(take, bool) or not isinstance(take, int) or take < 1:
    raise PaidWorkError("take is a whole number from 1 on: another one makes another picture of the same request")
  settings = checkedSettings(model, settings or {})
  if len(references) > modelsOfPictures[model].references:
    raise PaidWorkError(f"{model} goes by {modelsOfPictures[model].references} pictures at most, got {len(references)}")
  if mask is not None and (not modelsOfPictures[model].hasMask or not references):
    raise PaidWorkError("a mask goes with a reference, and with the gpt-image models alone")
  given = [referenceOf(path) for path in (*references, *([mask] if mask else []))]
  described = {"provider": service.name, "model": model, "prompt": prompt, "settings": settings, "references": [hashlib.sha256(content).hexdigest() for content, _ in given[:len(references)]],
    **({"mask": hashlib.sha256(given[-1][0]).hexdigest()} if mask else {}), "take": take}
  key = hashlib.sha256(json.dumps(described, sort_keys=True).encode("utf-8")).hexdigest()
  folder = os.path.join(madeFolder(folder), key)
  recordPath = os.path.join(folder, "picture.json")
  if os.path.exists(recordPath):
    with open(recordPath, encoding="utf-8") as held:
      record = json.load(held)
    return {"file": os.path.join(folder, record["file"]), "record": record, "ledger": {"chargedCredits": 0, "note": "it was made before and is not paid again; take: 2 makes another"}}
  under = service.ledger.underWay(key)
  if under is None:
    guess, source = thoughtToCost(service.ledger, model, settings, len(references), mostCredits)
    if mostCredits is not None and guess > mostCredits:
      raise PaidWorkError(f"this picture is thought to cost {guess} credits ({source}), more than the {mostCredits} allowed; it was not made")
    inline = lambda content, kind: {"type": "inline_base64", "content_base64": base64.b64encode(content).decode("ascii"), "mime_type": kind}
    body = {"model_id": model, "prompt": prompt, **{wordsOfSettings[name]: value for name, value in settings.items()},
      **({"images": [inline(*one) for one in given[:len(references)]]} if references else {}), **({"mask": inline(*given[-1])} if mask else {})}
    number, generation = service.pictureAsked(kindOf(model, settings, len(references)), guess, body, key)
  else:
    number, generation, guess, source = under["id"], under["job"], under["estimate"], "the call this one goes on with"
  content, kind = service.pictureDone(number, generation, longestMaking, askEvery)
  record = {"file": f"picture.{extensions.get(kind, 'bin')}", "sha256": hashlib.sha256(content).hexdigest(), "made": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "generation": generation, "ledgerEntry": number, **described}
  os.makedirs(folder, exist_ok=True)
  with open(os.path.join(folder, record["file"]), "wb") as written:
    written.write(content)
  # The record is written last and whole: a picture without one is asked for again under the same job.
  partial = f"{recordPath}.partial"
  with open(partial, "w", encoding="utf-8") as written:
    json.dump(record, written, ensure_ascii=False, indent=2)
  os.replace(partial, recordPath)
  return {"file": os.path.join(folder, record["file"]), "record": record, "ledger": {"ledgerEntry": number, "estimatedCredits": guess, "estimateFrom": source, "chargedCredits": None,
    "note": "the service's account tells the cost some seconds later: settle asks it, and so does the next paid call"}}
