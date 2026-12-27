"""The tools that see over time and hear for a user that sees stills and reads text. All of one shape: one thing to look at
or listen to (source, timeline with an output of it, or the song), one stretch of it from start up to end, one level of
detail; an answer in words with times, short by measure, findings of one form, and pictures, the first of them in the answer."""
from mcp.server.mcpserver.exceptions import ToolError

from editSurface import looks
from videoEdit import comparison, cutCritique, earAccount, eyeAccount, momentAccount, momentFinder, pictureWork, secondOpinion, soundWork
from videoEdit.exactTime import parseTime
from videoEdit.perceivedMedia import subjectOf

mostShown = 8


def register(tool, inProject, context, withPictures, optionalTime):
  """Adds the perception tools to the server."""
  def subject(folder, source, timeline, output, song=False):
    return subjectOf(context(folder), source, timeline, output, song)

  def seen(toolName, projectFolder, showPictures, action):
    """An answer with the first of its pictures in it; the others are files."""
    if not 0 <= showPictures <= mostShown:
      raise ToolError(f"showPictures is 0 to {mostShown}, got {showPictures}")

    def asked(folder):
      answer = action(folder)
      return {**answer, "shown": [looks.asSeen(picture["file"])[0] for picture in answer["pictures"][:showPictures]]}
    return withPictures(inProject(toolName, projectFolder, asked))

  @tool
  def watch(projectFolder: str, source: str | None = None, timeline: str | None = None, output: str | None = None, start: str | None = None, end: str | None = None,
      detail: str = "whole", lookFor: list[str] | None = None, cursor: str | None = None, showPictures: int = 1) -> list:
    """Tells what happens to the eye over a stretch, in words with times and in pictures made for an eye that sees stills.
    Name one of source (a logged clip) and timeline (a cut; with output, that output of it), and with start and end, times
    in seconds, a stretch of it. detail: whole (the pace and a line or two a shot), close (every shot: the camera's
    moves with how far, how fast and how evenly; whether motion is smooth: a new drawing on every frame, on twos or threes,
    or unevenly; what moves, where, which way and how fast; people, faces and text with its contrast and the time it stands
    against the time it takes to read; light; each cut as it meets the eye), or moment (up to 3 seconds, frame by
    frame). lookFor: up to 12 things in a few words each to be looked for beside people and faces ("a red car").
    Findings are the things worth pointing at: frames shown twice or missing in an even motion, a stutter, something that
    appears, is gone or turns into something else without a cut (the usual fault of generated footage), swimming,
    pulsing or harmful flashing, text too short or too faint, jump cuts. Candidates are told as such, with a picture close up.
    People, text and the last kind of change need the optional models; without them the answer says so.
    Returns account (lines), findings, pictures (files, each with why; the first showPictures of them are in the answer),
    limits, and cursor where the rest is in the next answer."""
    return seen("watch", projectFolder, showPictures, lambda folder: eyeAccount.watch(subject(folder, source, timeline, output), optionalTime(start), optionalTime(end), detail,
      tuple(lookFor or ()), optionalTime(cursor)))

  @tool
  def listen(projectFolder: str, source: str | None = None, timeline: str | None = None, output: str | None = None, song: bool = False, start: str | None = None,
      end: str | None = None, detail: str = "whole", listenFor: list[str] | None = None, language: str = "en", cursor: str | None = None, showPictures: int = 1) -> list:
    """Tells what happens to the ear over a stretch, in words with times and one picture that holds everything on one axis
    of time. Name one of source (a logged clip or sound), timeline (the cut's mix as it renders) and song. detail: whole
    (loudness, sections and what repeats, the beat with its alternatives and what speaks for each, key, words, what
    comes and goes), close (an event a line: who comes in and stops at what level, every line said or sung with how
    sure it is, hits, swells, faults) or moment (up to 5 seconds taken apart: levels of the parts, what covers the
    voice at which frequencies, words one by one, notes, chords, each hit). listenFor: up to 12 sounds in a few words
    each ("a creaking door") to be listened for beside the usual ones; what is named is a model's guess. language: a
    code of two letters; words are timed one by one in English only.
    Findings: samples beyond full scale, clipping, clicks, holes, ends cut short, hum, noise, sides that cancel, pumping,
    words that are covered, and in a cut shots that are silent, late or leap at a join. The parts, words and names need the
    optional models. Nothing leaves this machine."""
    return seen("listen", projectFolder, showPictures, lambda folder: earAccount.listen(subject(folder, source, timeline, output, song), optionalTime(start), optionalTime(end), detail,
      tuple(listenFor or ()), language, optionalTime(cursor)))

  @tool
  def inspectMoment(projectFolder: str, time: str, source: str | None = None, timeline: str | None = None, output: str | None = None, song: bool = False,
      question: str = "what", region: list[float] | None = None, showPictures: int = 1) -> list:
    """Takes one moment apart for a question, with the few pictures that tell its explanations apart and why those.
    question: what (what is in the frame, what draws the eye, what moves), hitch (does a movement hitch here), seam (does a
    patch or a mask's edge in region show), jump (does a title or a thing in region jump), cut (how the nearest cut
    meets a viewer), sound (what sounds here). region: [left, top, right, bottom] in percent of the picture."""
    return seen("inspectMoment", projectFolder, showPictures, lambda folder: momentAccount.inspectMoment(subject(folder, source, timeline, output, song), parseTime(time), question, region))

  @tool
  def compareVersions(projectFolder: str, source: str | None = None, timeline: str | None = None, output: str | None = None, withSource: str | None = None,
      withTimeline: str | None = None, withOutput: str | None = None, withSong: bool = False, start: str | None = None, end: str | None = None, showPictures: int = 1) -> list:
    """Tells what changed from the first (source, or timeline with output) to the second (withSource, withTimeline with
    withOutput, or withSong) to the eye and to the ear: shots left out, added, moved or made longer, brighter, softer or of
    another colour, another camera or cadence, where in the picture; loudness, balance of low and high, parts louder or
    quieter, how clear the voice stands; and the findings the one has and the other has not. For two versions of a cut,
    two takes, a clip before and after an effect, or a mix against a reference recording. It does not say which is
    better."""
    return seen("compareVersions", projectFolder, showPictures, lambda folder: comparison.compareVersions(subject(folder, source, timeline, output),
      subject(folder, withSource, withTimeline, withOutput, withSong), optionalTime(start), optionalTime(end)))

  @tool
  def findMoments(projectFolder: str, words: str | None = None, like: str | None = None, among: str = "picture", sources: list[str] | None = None, most: int = 12, showPictures: int = 1) -> list:
    """Finds moments of the logged sources: by words, a description of what is seen or heard, or what is said; or by like, a
    source or "source@seconds" whose picture they are to look like. among: picture, sound or words (what is said).
    sources: the names to search, all when left out. The first search looks through every clip and keeps an index of it
    on this machine; what one call has no time for is named under waiting, and the next call goes on. Each moment has
    how far it stands out of all the others; the answer says so where nothing does. Needs the optional models."""
    return seen("findMoments", projectFolder, showPictures, lambda folder: momentFinder.findMoments(context(folder), words, like, among, sources, most))

  @tool
  def reviewCut(projectFolder: str, timeline: str | None = None, output: str | None = None, source: str | None = None, start: str | None = None, end: str | None = None, showPictures: int = 1) -> list:
    """Looks at and listens to a whole cut (a timeline, one of its outputs, or a finished film logged as a source) and lists
    what is worth a look: certain faults, likely faults, things to look at and matters of taste, the most serious first,
    each with its frames and how sure it is; how cuts and movement meet the music, against what chance would give;
    the score, a picture of the whole on one axis of time; what became of the last review's findings; and what no
    measurement can know, every time. It calls nothing good: that nothing was found is no praise. A cut of more than 15
    minutes is reviewed a stretch at a time."""
    return seen("reviewCut", projectFolder, showPictures, lambda folder: cutCritique.reviewCut(subject(folder, source, timeline, output), optionalTime(start), optionalTime(end)))

  @tool
  def workOnSound(projectFolder: str, job: str, source: str | None = None, song: bool = False, name: str | None = None, provider: str | None = None, language: str | None = "en",
      lyrics: list[str] | None = None, start: str | None = None, end: str | None = None, replace: bool = False) -> dict:
    """Does a piece of work on the sound of a source or of the song. job: separate (parts it into voice, drums, bass and
    the rest, each a new source in the project's sounds folder named <name>-voice and so on, to place on sound tracks,
    duck under, listen to or follow), isolate (lifts the voice out as one new source), transcribe (the words with a
    time each; from elevenLabs also who speaks and sounds that are no words), alignLyrics (lays the lyrics on the song
    and writes the lines' times into its song map, in place of times entered by hand; lyrics: the lines in their
    order, or left out those the map holds; start and end: the stretch of the song they are of).
    provider: local, the models on this machine, or elevenLabs, which IS SENT THE SOUND and is paid in credits; left out,
    what the project states (spending), else local. One never stands in for the other. The result says who made
    it with which model, what was thought and what was charged; the same work is not bought twice."""
    return inProject("workOnSound", projectFolder, lambda folder: soundWork.workOnSound(context(folder), job, source, song, name, provider, language, lyrics,
      optionalTime(start), optionalTime(end), replace))

  @tool
  def makeSound(projectFolder: str, kind: str, text: str, name: str, seconds: float | None = None, voice: str | None = None, provider: str | None = None, replace: bool = False) -> dict:
    """Makes a sound into the project as a new source. kind: speech (text is what is said), effect (text describes it;
    seconds 0.5 to 30, 3 when left out) or music (text describes it; seconds 3 to 300, 30 when left out). provider:
    local speaks English in one voice and makes no effects and no music; elevenLabs makes all three, IS SENT THE TEXT and
    is paid, voice being the id of one of its voices. Left out, what the project states, else local."""
    return inProject("makeSound", projectFolder, lambda folder: soundWork.makeSound(context(folder), kind, text, name, seconds, voice, provider, replace))

  @tool
  def makePicture(projectFolder: str, prompt: str, name: str, model: str, provider: str, aspectRatio: str | None = None, resolution: str | None = None, quality: str | None = None,
      background: str | None = None, seed: int | None = None, references: list[str] | None = None, take: int = 1, mostCredits: int | None = None, replace: bool = False,
      showPictures: int = 1) -> list:
    """Makes a picture from a description into the project as a still source, going by references, stills of the library, where given.
    provider: elevenLabs, which IS SENT THE PROMPT AND THE REFERENCES and is paid; nothing local makes pictures yet.
    model: bytedance-seedream-5-lite, bytedance-seedream-5-pro, gemini-2.5-flash-image, gemini-3-pro-image, gemini-3.1-flash-image,
    gemini-3.1-flash-lite-image, gpt-image-2, gpt-image-2.5-flare, gpt-image-2.5-sunburst, gpt-image-2.6-flare or gpt-image-2.6-sunburst;
    the bytedance ones once ElevenLabs has opened them for the account. A setting one does not take is refused with those it does (aspectRatio such as "16:9", resolution such as "2K", quality,
    background, seed). The same request is never bought twice: take 2, 3 ... makes another picture of it. mostCredits: the most
    it may cost; needed for a kind this machine has not bought yet, since the service publishes no prices. Limits and what was
    spent: spending."""
    def made(folder):
      answer = pictureWork.makePicture(context(folder), prompt, name, model, provider, {"aspectRatio": aspectRatio, "resolution": resolution, "quality": quality,
        "background": background, "seed": seed}, references or [], take, mostCredits, replace)
      return {**answer, "pictures": [{"file": answer["file"]}]}
    return seen("makePicture", projectFolder, showPictures, made)

  @tool
  def spending(projectFolder: str, provider: str | None = None, limitPerCall: int | None = None, limitPerProject: int | None = None, limitPerMonth: int | None = None,
      settle: bool = False, account: bool = False, onlyThisProject: bool = False) -> dict:
    """What paid work on sound and pictures was asked for and what it cost, from the ledger this machine keeps: totals by project, tool and
    month, the last calls with what was thought beforehand and what the service charged, and calls that are still open.
    provider: states who does sound work in this project when a call does not say. limitPerCall, limitPerProject,
    limitPerMonth: credits; a call that would pass one is not made. settle: asks ElevenLabs what became of calls whose
    cost its answer did not tell or whose connection broke. account: asks it what the account has left and when that
    is filled again. Neither question costs anything."""
    return inProject("spending", projectFolder, lambda folder: soundWork.spending(context(folder), onlyThisProject, settle, limitPerCall, limitPerProject, limitPerMonth,
      provider, account))

  @tool
  def askOpinion(projectFolder: str, question: str, times: list[str], source: str | None = None, timeline: str | None = None, output: str | None = None, withSource: str | None = None,
      withTimeline: str | None = None, withOutput: str | None = None, suspected: str | None = None, facts: str | None = None) -> dict:
    """Asks another AI (the Codex command line of this machine) one question about a few pictures. THE PICTURES LEAVE THIS
    MACHINE: those of the 1 to 8 times named, 1024 pixels at most, and the prompts, nothing else; what was sent and
    what came back is kept in the project's opinions folder. One version (source, or timeline with output), or two
    (withSource, or withTimeline with withOutput), which it sees as A and B in an order drawn by chance, without their
    names. It is asked first what it notices unprompted, then question, then whether suspected, a fault you think is
    there, is there. facts: what the pictures cannot say, such as the frame rate; do not say what you think. It may
    answer that the two are equal or that it cannot tell. Worth asking about composition, readability, colour,
    consistency and which of two reads better; weak on smoothness, rhythm, sound and faults of a frame or two."""
    return inProject("askOpinion", projectFolder, lambda folder: secondOpinion.askOpinion(subject(folder, source, timeline, output),
      None if withSource is None and withTimeline is None else subject(folder, withSource, withTimeline, withOutput), [parseTime(time) for time in times], question, suspected, facts))
