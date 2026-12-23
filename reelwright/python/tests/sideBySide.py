"""Runs the whole suite in one command, the test files side by side, each in a process of its own:
`python tests\\sideBySide.py` runs eight at a time, `python tests\\sideBySide.py 6` six, and file names after the
number run those files alone. The files share nothing but the programs (each makes its own sources, projects and
media cache in temporary folders), so the result is that of the suite run in a row. Prints each file's time and its
result as it ends, then how many files passed and how many tests they ran, keeps each file's output in a temporary
folder it names, and exits with 1 when any file failed."""
import glob
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

testFolder = os.path.dirname(os.path.abspath(__file__))


# The files that take longest, started first so that the others fill in beside them and the whole run is no longer
# than they are.
startedFirst = ("testToolSurface.py", "testCutRender.py", "testSourceFrames.py", "testServer.py", "testTimelineTools.py")
usualAtATime = 8
testsRun = re.compile(r"^Ran ([0-9]+) tests? in ", re.MULTILINE)
testsSkipped = re.compile(r"skipped=([0-9]+)")


def run(fileName, outputFolder):
  """(file name, seconds it took, whether it passed, the last lines unittest printed, tests run, tests skipped)."""
  started = time.monotonic()
  result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", fileName],
    cwd=os.path.dirname(testFolder), capture_output=True, text=True)
  with open(os.path.join(outputFolder, f"{fileName}.txt"), "w", encoding="utf-8") as output:
    output.write(result.stdout + result.stderr)
  lines = [line for line in result.stderr.splitlines() if line.strip()]
  ran, skipped = testsRun.search(result.stderr), testsSkipped.search(lines[-1]) if lines else None
  # A file that ran no test (it failed to load, or its name matched nothing) has not passed.
  return (fileName, time.monotonic() - started, result.returncode == 0 and ran is not None and int(ran.group(1)) > 0,
    " ".join(lines[-2:]), int(ran.group(1)) if ran else 0, int(skipped.group(1)) if skipped else 0)


def main(arguments):
  atATime = int(arguments[0]) if arguments and arguments[0].isdigit() else usualAtATime
  named = arguments[1:] if arguments and arguments[0].isdigit() else arguments
  if atATime < 1 or any(not name.startswith("test") or not name.endswith(".py") for name in named):
    raise SystemExit("usage: python tests\\sideBySide.py [files at a time] [test file names]")
  fileNames = named or sorted((os.path.basename(path) for path in glob.glob(os.path.join(testFolder, "test*.py"))),
    key=lambda name: (startedFirst.index(name) if name in startedFirst else len(startedFirst), name))
  outputFolder = tempfile.mkdtemp(prefix="reelwrightTests")
  print(f"{len(fileNames)} test files, {atATime} at a time; the output of each is kept in {outputFolder}", flush=True)
  started = time.monotonic()
  with ThreadPoolExecutor(max_workers=atATime) as pool:
    results = []
    for finished in as_completed([pool.submit(run, fileName, outputFolder) for fileName in fileNames]):
      results.append(finished.result())
      fileName, seconds, passed, said, _, _ = results[-1]
      print(f"{'passed' if passed else 'FAILED'} {fileName} in {seconds:.0f} s: {said}", flush=True)
  failed = sorted(fileName for fileName, _, passed, _, _, _ in results if not passed)
  skipped = sum(result[5] for result in results)
  print(f"{len(results) - len(failed)} of {len(results)} files passed, {sum(result[4] for result in results)} tests"
    + (f" ({skipped} skipped)" if skipped else "") + f", in {time.monotonic() - started:.0f} s"
    + (f"; failed: {', '.join(failed)}" if failed else ""), flush=True)
  return 1 if failed else 0


if __name__ == "__main__":
  sys.exit(main(sys.argv[1:]))
