"""askOpinion: another AI looks at a few chosen pictures and answers one question. It runs only when it is called by name,
because the pictures leave this machine; what is sent is said before, recorded after, and nothing else goes along.

The one asked is the Codex command line of this machine, on the subscription it is signed in to. It works in a folder of
its own that holds the packet and nothing else, may write nothing, and has no one to ask back, so all it needs is in
the prompt and the pictures.

It is asked as a witness is: two versions come as A and B in an order drawn for the question, their names hidden; it is
not told what the asker thinks, nor which is newer; it says first what it notices by itself, and only then, on the
same pictures, what it makes of the fault that is suspected; and it may answer that the two are equal or that it
cannot tell. What it sees and what it concludes are kept apart."""
import datetime
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import tempfile

import cv2

from videoEdit.drawing import turned
from videoEdit.exactTime import formatMilliseconds
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, derivedFolder, unfinished
from videoEdit.sourceMotion import writePNG

opinionsFolderName = "opinions"
mostMoments, longestQuestion, longestFacts = 8, 1200, 2000
longestWait = 900
pictureWidth = 1024
answers = ("A", "B", "equal", "cannot tell")
weakness = ("another model's opinion from stills. It is worth asking about composition, framing, what draws the eye, lettering, colour, clutter, consistency and which of two reads better; it is weak on "
  "smoothness, rhythm, sound, and faults that last a frame or two, and says something plausible about them all the same")
rules = """You are looking at still pictures from a film for its editor. Answer from these pictures alone.
Do not open files, do not run commands, do not search. You cannot ask back.
You see stills: do not claim to have seen motion or heard sound.
Keep what you see in the pictures apart from what you conclude from it. Name the picture (such as {example}) for everything you say you see.
If the pictures do not settle something, say that you cannot tell. That is a useful answer."""


def codexProgram():
  found = shutil.which("codex")
  if found is None:
    raise ProjectError("the Codex command line is not installed on this machine, and it is the only other AI this server asks; nothing was sent")
  return found


def asked(prompt, pictures, folder, schema):
  """The answer of the other AI to a prompt with pictures, by a schema: the one place this module meets it."""
  schemaPath, answerPath = os.path.join(folder, "schema.json"), os.path.join(folder, "answer.json")
  with open(schemaPath, "w", encoding="utf-8") as written:
    json.dump(schema, written)
  arguments = [codexProgram(), "exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--color", "never", "-C", folder,
    "--output-schema", schemaPath, "-o", answerPath, *(part for picture in pictures for part in ("-i", picture)), "-"]
  try:
    done = subprocess.run(arguments, input=prompt.encode("utf-8"), capture_output=True, timeout=longestWait, creationflags=subprocess.CREATE_NO_WINDOW)
  except subprocess.TimeoutExpired as error:
    raise MediaError(f"the other AI gave no answer within {longestWait} seconds; the pictures were sent") from error
  if done.returncode != 0 or not os.path.exists(answerPath):
    said = done.stderr.decode("utf-8", errors="replace").strip().splitlines()[-3:]
    raise MediaError(f"the Codex command line ended with {done.returncode}: {' '.join(said)[:500]}")
  with open(answerPath, encoding="utf-8") as found:
    return json.load(found)


def schemaOf(properties):
  return {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}


text, texts = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
noticing = schemaOf({"seen": texts, "concluded": texts})


def askOpinion(first, second, times, question, suspected, facts):
  """The answer of the tool askOpinion. first and second are subjects, second None for one version."""
  if not question.strip() or len(question) > longestQuestion:
    raise ProjectError(f"question is one question of 1 to {longestQuestion} characters, got {len(question)}")
  if suspected is not None and not 1 <= len(suspected.strip()) <= longestQuestion:
    raise ProjectError(f"suspected is what you think may be wrong, 1 to {longestQuestion} characters; it is shown only after the first look")
  if facts is not None and len(facts) > longestFacts:
    raise ProjectError(f"facts are at most {longestFacts} characters of what the pictures cannot say (frame rate, length, how far apart they are), got {len(facts)}")
  if not 1 <= len(times) <= mostMoments:
    raise ProjectError(f"times are the 1 to {mostMoments} moments that are shown, got {len(times)}")
  versions = [first] if second is None else [first, second]
  for subject in versions:
    if not subject.hasPicture:
      raise ProjectError(f"{subject.name} has no picture, and the other AI cannot hear")
    for time in times:
      if not 0 <= time < subject.duration:
        raise ProjectError(f"the time {formatMilliseconds(time)} is outside {subject.name}")
  codexProgram()
  # Which version is A is drawn by chance, so that no order of asking can lean the answer.
  turned_ = second is not None and secrets.randbelow(2) == 1
  order = versions[::-1] if turned_ else versions
  names = ["A", "B"] if second is not None else ["P"]
  context, stamp = first.context, datetime.datetime.now(datetime.UTC).strftime("%Y%m%d-%H%M%S")
  record = os.path.join(derivedFolder(context.folder, opinionsFolderName), f"{stamp}-{secrets.token_hex(3)}")
  os.makedirs(record)
  sent = []
  for name, subject in zip(names, order):
    size = subject.scaled(pictureWidth)
    frames = [subject.frameAt(time) for time in times]
    pictures = subject.pictures(frames, size)
    for place, frame in enumerate(frames, 1):
      path = os.path.join(record, f"{name}{place}.png")
      writePNG(turned(pictures[frame]), path)
      with open(path, "rb") as held:
        sent.append({"picture": f"{name}{place}.png", "of": subject.name, "frame": frame, "sha256": hashlib.sha256(held.read()).hexdigest()})
  labels = ", ".join(one["picture"].removesuffix(".png") for one in sent)
  spans = ", ".join(f"{names[0]}{place} at {formatMilliseconds(time - times[0])} s" for place, time in enumerate(times, 1))
  opening = rules.format(example=f"{names[0]}1") + f"\n\nThe pictures are attached in this order: {labels}. " + ("A and B are two versions of the same thing; their pictures with one number are of one "
    "moment. The order of A and B was drawn by chance." if second is not None else "They are of one film.") + f" Counted from the first: {spans}." + (f"\nFacts: {facts}" if facts else "")
  with tempfile.TemporaryDirectory() as folder:
    packet = []
    for one in sent:
      packet.append(shutil.copyfile(os.path.join(record, one["picture"]), os.path.join(folder, one["picture"])))
    prompts = [opening + "\n\nSay what you notice by yourself, before any question: what is there, " + ("how A and B differ, " if second is not None else "") + "and what strikes you as wrong or odd, if anything does."]
    replies = [asked(prompts[0], packet, folder, noticing)]
    first_ = json.dumps(replies[0], ensure_ascii=False)
    prompts.append(opening + f"\n\nWhat you noticed on a first look: {first_}\n\nThe question: {question}" + ("\n\nAnswer A, B, equal, or cannot tell." if second is not None else "\n\nAnswer it, or say that you cannot tell.")
      + " Give the strongest reason for your answer and the strongest against it, and what picture or fact would change it.")
    replies.append(asked(prompts[1], packet, folder, schemaOf({"answer": {"type": "string", "enum": list(answers)} if second is not None else text, "seen": texts, "concluded": texts, "strongestReasonFor": text,
      "strongestReasonAgainst": text, "wouldChangeIt": text})))
    if suspected is not None:
      prompts.append(opening + f"\n\nWhat you noticed on a first look: {first_}\n\nSomeone suspects this: {suspected}\nIs it there? Answer yes, no or cannot tell, and point to the pictures. Do not agree out of courtesy.")
      replies.append(asked(prompts[2], packet, folder, schemaOf({"isThere": {"type": "string", "enum": ["yes", "no", "cannot tell"]}, "seen": texts, "concluded": texts})))
  who = {name: subject.name for name, subject in zip(names, order)}
  answer = {"noticedUnprompted": replies[0], "toTheQuestion": replies[1], **({"toTheSuspicion": replies[2]} if suspected is not None else {})}
  if second is not None:
    answer["means"] = {**who, "answer": who.get(replies[1]["answer"], replies[1]["answer"])}
  with unfinished(os.path.join(record, "record.json")) as partial, open(partial, "w", encoding="utf-8") as written:
    json.dump({"asked": "the Codex command line", "sent": {"pictures": sent, "prompts": prompts}, "whichIsWhich": who, "cameBack": replies}, written, ensure_ascii=False, indent=2)
  return {**answer, "sent": f"{len(sent)} pictures of {pictureWidth} pixels at most and the prompts, to the service behind the Codex command line; nothing else", "record": record, "limits": weakness}
