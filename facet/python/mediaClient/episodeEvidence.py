"""What a video file shows and says, gathered on the media host where the files are: its text subtitles and the
difference hashes of frames spread through it, plus the hashes of episode stills the host fetches. The probe runs with
the host's python3 and ffmpeg; results are cached on the host by file, so a pack too big for one call is finished by
calling again."""
import json
import shlex

timeoutSeconds = 1500
probeBudgetSeconds = 900

probe = r'''
import concurrent.futures, hashlib, json, os, re, subprocess, sys, time
request = json.load(sys.stdin)
started = time.monotonic()
cacheDirectory = os.path.expanduser("~/.cache/facetEpisodeEvidence")
os.makedirs(cacheDirectory, exist_ok=True)
videoTypes = (".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".mpg", ".ts", ".webm")
textSubtitles = ("subrip", "ass", "ssa", "mov_text", "webvtt", "text")

def run(arguments, timeout=300, data=None):
  return subprocess.run(arguments, input=data, capture_output=True, timeout=timeout)

def differenceHash(raw):
  """64-bit difference hash of a 64x48 grey picture, after trimming dark bars (letterbox or pillarbox) off its edges."""
  if len(raw) != 64 * 48:
    return None
  rows = [list(raw[row * 64:(row + 1) * 64]) for row in range(48)]
  dark = lambda values: sum(values) / len(values) < 20
  top, bottom = 0, 48
  while top < bottom - 8 and dark(rows[top]): top += 1
  while bottom > top + 8 and dark(rows[bottom - 1]): bottom -= 1
  left, right = 0, 64
  while left < right - 8 and dark([rows[r][left] for r in range(top, bottom)]): left += 1
  while right > left + 8 and dark([rows[r][right - 1] for r in range(top, bottom)]): right -= 1
  height, width = bottom - top, right - left
  def cell(gridRow, gridColumn):
    r0, r1 = top + gridRow * height // 8, top + (gridRow + 1) * height // 8
    c0, c1 = left + gridColumn * width // 9, left + (gridColumn + 1) * width // 9
    values = [rows[r][c] for r in range(r0, max(r1, r0 + 1)) for c in range(c0, max(c1, c0 + 1))]
    return sum(values) / len(values)
  grid = [[cell(r, c) for c in range(9)] for r in range(8)]
  bits = 0
  for row in range(8):
    for column in range(8):
      bits = (bits << 1) | (grid[row][column] > grid[row][column + 1])
  return "%016x" % bits

def frameHash(path, seconds):
  answer = run(["ffmpeg", "-v", "error", "-ss", "%.2f" % seconds, "-i", path, "-frames:v", "1",
    "-vf", "scale=64:48,format=gray", "-f", "rawvideo", "-"], timeout=120)
  return differenceHash(answer.stdout)

def subtitleText(path, streams):
  chosen = [s for s in streams if s.get("codec_name") in textSubtitles]
  english = [s for s in chosen if (s.get("tags") or {}).get("language", "").lower() in ("eng", "en", "english")]
  if not chosen:
    return None, [s.get("codec_name") for s in streams]
  stream = (english or chosen)[0]
  answer = run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:%d" % stream["index"], "-f", "srt", "-"], timeout=600)
  lines = [line for line in answer.stdout.decode("utf-8", "replace").splitlines()
    if line.strip() and not re.match(r"^\d+$|^\d\d:\d\d:\d\d", line.strip())]
  text = re.sub(r"<[^>]+>|\{[^}]+\}", "", "\n".join(lines))
  return text, [s.get("codec_name") for s in streams]

def evidence(path):
  status = os.stat(path)
  key = hashlib.sha1(("v2|%s|%d|%d|%d" % (path, status.st_size, int(status.st_mtime), request["frames"])).encode()).hexdigest()
  cached = os.path.join(cacheDirectory, key + ".json")
  if os.path.exists(cached):
    with open(cached, encoding="utf-8") as handle:
      return json.load(handle)
  information = json.loads(run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
    timeout=120).stdout or b"{}")
  duration = float((information.get("format") or {}).get("duration") or 0)
  streams = [s for s in information.get("streams", []) if s.get("codec_type") == "subtitle"]
  text, subtitleCodecs = subtitleText(path, streams)
  frames = []
  if duration > 0:
    count = request["frames"]
    for index in range(count):
      seconds = duration * (index + 1) / (count + 1)
      digest = frameHash(path, seconds)
      if digest and digest not in ("0000000000000000", "ffffffffffffffff"):
        frames.append([round(seconds), digest])
  result = {"path": path, "durationSeconds": round(duration), "subtitleCodecs": subtitleCodecs, "subtitles": text,
    "frames": frames}
  with open(cached, "w", encoding="utf-8") as handle:
    json.dump(result, handle)
  return result

def still(url):
  cached = os.path.join(cacheDirectory, "still-" + hashlib.sha1(("v2|" + url).encode()).hexdigest())
  if os.path.exists(cached):
    with open(cached, encoding="utf-8") as handle:
      return handle.read() or None
  answer = run(["curl", "-fsSL", "--max-time", "60", url], timeout=90)
  if answer.returncode != 0 or not answer.stdout:
    return None
  digest = differenceHash(run(["ffmpeg", "-v", "error", "-i", "-", "-vf", "scale=64:48,format=gray", "-f", "rawvideo", "-"],
    timeout=60, data=answer.stdout).stdout)
  with open(cached, "w", encoding="utf-8") as handle:
    handle.write(digest or "")
  return digest

files = [request["folder"]] if os.path.isfile(request["folder"]) else []
for root, folders, names in os.walk(request["folder"]):
  folders.sort()
  files += [os.path.join(root, name) for name in sorted(names) if name.lower().endswith(videoTypes)]
output = {"files": [], "remaining": [], "failed": [], "stills": {}}
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
  stills = {key: pool.submit(still, url) for key, url in request["stills"].items()}
  pending = {pool.submit(evidence, path): path for path in files}
  for future in concurrent.futures.as_completed(pending):
    path = pending[future]
    if future.cancelled():
      output["remaining"].append(path)
      continue
    try:
      output["files"].append(future.result())
    except Exception as error:
      output["failed"].append({"path": path, "error": str(error)[:300]})
    if time.monotonic() - started > request["budgetSeconds"]:
      for waiting in pending:
        waiting.cancel()
  output["stills"] = {key: future.result() for key, future in stills.items()}
output["files"].sort(key=lambda entry: entry["path"])
json.dump(output, sys.stdout)
'''


class EvidenceError(Exception):
  pass


def gather(connection, folder, stills, frames=48):
  """Evidence for the video at folder, or every video under it, on the host, and the difference hash of each still {key: url}."""
  if not folder.startswith("/"):
    raise ValueError(f"folder is an absolute path on the media host, got {folder!r}")
  if not 4 <= frames <= 120:
    raise ValueError(f"frames is 4 to 120 per file, got {frames}")
  request = json.dumps({"folder": folder, "stills": stills, "frames": frames, "budgetSeconds": probeBudgetSeconds})
  command = f"sudo -n python3 -c {shlex.quote(probe)}"
  exitCode, output, errors = connection.execute(command, request.encode("utf-8"), timeoutSeconds=timeoutSeconds)
  if exitCode != 0:
    raise EvidenceError(f"the evidence probe failed (exit {exitCode}): {errors.decode('utf-8', 'replace').strip()[-500:]}")
  try:
    return json.loads(output)
  except ValueError as error:
    raise EvidenceError(f"the evidence probe answered without JSON: {output[:300]!r}") from error
