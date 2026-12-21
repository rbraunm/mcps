"""Which episode a video file is, judged by its content: what its subtitles say against each episode's title and
summary, and how close its frames come to each episode's still. Every file gets a different episode, the assignment
that scores best overall."""
import collections
import math
import re

stopWords = frozenset("""a about after again all also an and any are as at back be because been before being but by can
come could did do does down even every for from get go going gonna got had has have he her here him his how i if in into
is it its just know let like look make me more my no not now of off oh okay on one only or our out over really right said
say see she so some something tell than that the their them then there these they thing think this those through time to
too up us very want was way we well were what when where which who why will with would yeah yes you your""".split())
titleMentionBonus = 0.25
notedNameBonus = 0.35
mentionWindow = (0.1, 0.85)
visualRange = 20
confidentMargin = 0.15
framesOnlyScore = 0.6
framesOnlyMargin = 0.3
fileNumberWeight = 0.08


def words(text):
  return [word for word in re.findall(r"[a-z][a-z']{2,}", (text or "").lower()) if word not in stopWords]


def normalized(text):
  return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def hamming(first, second):
  return bin(int(first, 16) ^ int(second, 16)).count("1")


def textScores(subtitles, episodes):
  """{fileIndex: {episodeIndex: score}} for files with subtitles: the weight of the episode's own words found in the
  file (rare across episodes and across files weighs more), scaled to the file's best, plus a bonus when the
  episode's title is said."""
  episodeWords = [set(words(" ".join([episode["title"], episode["summary"], *episode.get("notes", [])]))) for episode in episodes]
  fileWords = {index: collections.Counter(words(text)) for index, text in subtitles.items()}
  episodeFrequency = collections.Counter(word for vocabulary in episodeWords for word in vocabulary)
  fileFrequency = collections.Counter(word for counts in fileWords.values() for word in counts)
  scores = {}
  for index, counts in fileWords.items():
    spoken = normalized(subtitles[index])
    raw = {}
    for episodeIndex, vocabulary in enumerate(episodeWords):
      total = sum(math.log(1 + counts[word]) * math.log(1 + len(episodes) / episodeFrequency[word])
        * math.log(1 + len(fileWords) / fileFrequency[word]) for word in vocabulary if counts[word])
      raw[episodeIndex] = total / math.sqrt(len(vocabulary) or 1)
    best = max(raw.values(), default=0) or 1
    scores[index] = {}
    for episodeIndex, value in raw.items():
      scores[index][episodeIndex] = (value / best + (titleMentionBonus if titleSaid(episodes[episodeIndex]["title"], spoken) else 0)
        + (notedNameBonus if notedNameSaid(episodes[episodeIndex].get("notes", []), spoken) else 0))
  return scores


def titleSaid(title, spoken):
  """Whether the episode's title is said in the body of the file. Openings recap the last episode and closings tease
  the next one by name, so a title said only there points at a neighbour, not at this file."""
  title = normalized(title)
  if len(title) < 8:
    return False
  padded = f" {spoken} "
  low, high = mentionWindow[0] * len(padded), mentionWindow[1] * len(padded)
  position = padded.find(f" {title} ")
  while position != -1:
    if low <= position <= high:
      return True
    position = padded.find(f" {title} ", position + 1)
  return False


def notedNameSaid(notes, spoken):
  """Whether a name noted for the episode from elsewhere (the bar, the place) is said anywhere in the file."""
  padded = f" {spoken} "
  return any(len(name) >= 6 and f" {name} " in padded for name in (normalized(note) for note in notes))


def fileNumber(path):
  """The season and episode a file's name claims (S01E02 or 1x02), or None."""
  match = re.search(r"[Ss](\d{1,2})[ ._-]?[Ee](\d{1,3})|\b(\d{1,2})x(\d{2,3})\b", path.rsplit("/", 1)[-1])
  if not match:
    return None
  return (int(match.group(1) or match.group(3)), int(match.group(2) or match.group(4)))


def visualScores(frameHashes, stillHashes):
  """{fileIndex: {episodeIndex: score}}: 1 when a frame matches the episode's still exactly, falling to 0 at
  visualRange differing bits."""
  scores = {}
  for index, frames in frameHashes.items():
    scores[index] = {}
    for episodeIndex, still in stillHashes.items():
      if frames and still:
        distance = min(hamming(frame, still) for frame in frames)
        scores[index][episodeIndex] = max(0, visualRange - distance) / visualRange
  return scores


def assign(scores, fileCount, episodeCount):
  """The best total assignment of files to distinct episodes (Hungarian method); {fileIndex: episodeIndex}. An
  episodeCount past the real episodes gives spare columns that score nothing, for files that are no episode."""
  if fileCount > episodeCount:
    raise ValueError(f"{fileCount} files cannot each be a different one of {episodeCount} episodes")
  infinity = float("inf")
  cost = [[-scores.get(row, {}).get(column, 0.0) for column in range(episodeCount)] for row in range(fileCount)]
  rowPotential = [0.0] * (fileCount + 1)
  columnPotential = [0.0] * (episodeCount + 1)
  owner = [0] * (episodeCount + 1)
  previous = [0] * (episodeCount + 1)
  for row in range(1, fileCount + 1):
    owner[0] = row
    column = 0
    least = [infinity] * (episodeCount + 1)
    used = [False] * (episodeCount + 1)
    while True:
      used[column] = True
      currentRow, delta, nextColumn = owner[column], infinity, 0
      for candidate in range(1, episodeCount + 1):
        if not used[candidate]:
          reduced = cost[currentRow - 1][candidate - 1] - rowPotential[currentRow] - columnPotential[candidate]
          if reduced < least[candidate]:
            least[candidate], previous[candidate] = reduced, column
          if least[candidate] < delta:
            delta, nextColumn = least[candidate], candidate
      for candidate in range(episodeCount + 1):
        if used[candidate]:
          rowPotential[owner[candidate]] += delta
          columnPotential[candidate] -= delta
        else:
          least[candidate] -= delta
      column = nextColumn
      if owner[column] == 0:
        break
    while column:
      owner[column] = owner[previous[column]]
      column = previous[column]
  return {owner[column] - 1: column - 1 for column in range(1, episodeCount + 1) if owner[column]}


def identify(files, episodes, stillHashes):
  """files are evidence entries (path, subtitles, frames); episodes the candidates (season, episode, title, summary);
  stillHashes {episodeIndex: hash}. Each file's assigned episode, its runner-up, and how sure the match is."""
  subtitles = {index: entry["subtitles"] for index, entry in enumerate(files) if entry.get("subtitles")}
  text = textScores(subtitles, episodes)
  visual = visualScores({index: [frame[1] for frame in entry.get("frames", [])] for index, entry in enumerate(files)},
    stillHashes)
  combined = {}
  for index in range(len(files)):
    combined[index] = {}
    for episodeIndex in range(len(episodes)):
      textPart = text.get(index, {}).get(episodeIndex)
      visualPart = visual.get(index, {}).get(episodeIndex)
      parts = [(0.7, textPart), (0.3, visualPart)] if textPart is not None else [(1.0, visualPart)]
      present = [(weight, value) for weight, value in parts if value is not None]
      combined[index][episodeIndex] = (sum(weight * value for weight, value in present) / sum(weight for weight, _ in present)
        if present else 0.0)
  # The file's own claimed number only breaks near ties between episodes its content cannot tell apart.
  withNumbers = {index: {episodeIndex: value + (fileNumberWeight if fileNumber(files[index]["path"])
    == (episodes[episodeIndex]["season"], episodes[episodeIndex]["episode"]) else 0)
    for episodeIndex, value in row.items()} for index, row in combined.items()}
  # More files than episodes (an extra, a trailer, a duplicate): the spare files are left without an episode.
  chosen = assign(withNumbers, len(files), max(len(episodes), len(files)))
  results = []
  for index, entry in enumerate(files):
    ranked = sorted(combined[index].items(), key=lambda item: -item[1])
    episodeIndex = chosen[index]
    if episodeIndex >= len(episodes):
      results.append({"path": entry["path"], "episode": None, "score": 0.0, "bestGuess": label(episodes[ranked[0][0]]),
        "bestGuessScore": round(ranked[0][1], 3), "confident": False, "fileNameAgrees": False})
      continue
    score = combined[index][episodeIndex]
    runnerUp = next(((other, value) for other, value in ranked if other != episodeIndex), (None, 0.0))
    basis = ("subtitles and frames" if index in text and visual.get(index) else "subtitles" if index in text
      else "frames" if visual.get(index) else "nothing")
    results.append({"path": entry["path"], "episode": label(episodes[episodeIndex]), "score": round(score, 3),
      "textScore": rounded(text.get(index, {}).get(episodeIndex)), "visualScore": rounded(visual.get(index, {}).get(episodeIndex)),
      "runnerUp": label(episodes[runnerUp[0]]) if runnerUp[0] is not None else None, "runnerUpScore": round(runnerUp[1], 3),
      "bestForFile": ranked[0][0] == episodeIndex, "basis": basis,
      "fileNameAgrees": fileNumber(entry["path"]) == (episodes[episodeIndex]["season"], episodes[episodeIndex]["episode"]),
      "confident": confident(basis, ranked[0][0] == episodeIndex, score, score - runnerUp[1])})
  return results


def confident(basis, isBest, score, margin):
  """Frames alone mislead more than words (a sample, a recap, a shared set), so they need a near match and a clear lead."""
  if basis == "nothing" or not isBest:
    return False
  if basis == "frames":
    return score >= framesOnlyScore and margin >= framesOnlyMargin
  return margin >= confidentMargin


def label(episode):
  return {"season": episode["season"], "episode": episode["episode"], "title": episode["title"]}


def rounded(value):
  return None if value is None else round(value, 3)
