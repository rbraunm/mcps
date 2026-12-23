"""Runs the test files side by side, each in a process of its own: `python tests\\sideBySide.py 6` runs six at a
time, and file names after the number run those files alone. The files share nothing but the programs (each makes
its own sources, projects and media cache in temporary folders), so the result is that of the suite run in a row.
Prints each file's time and its result as it ends, keeps each file's output in a temporary folder it names, and
exits with 1 when any file failed."""
import glob
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

testFolder = os.path.dirname(os.path.abspath(__file__))


def run(fileName, outputFolder):
  """(file name, seconds it took, whether it passed, the last line unittest printed)."""
  started = time.monotonic()
  result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", fileName],
    cwd=os.path.dirname(testFolder), capture_output=True, text=True)
  with open(os.path.join(outputFolder, f"{fileName}.txt"), "w", encoding="utf-8") as output:
    output.write(result.stdout + result.stderr)
  lines = [line for line in result.stderr.splitlines() if line.strip()]
  return fileName, time.monotonic() - started, result.returncode == 0, " ".join(lines[-2:])


def main(arguments):
  if not arguments or not arguments[0].isdigit() or int(arguments[0]) < 1:
    raise SystemExit("usage: python tests\\sideBySide.py <files at a time> [test file names]")
  fileNames = arguments[1:] or sorted(os.path.basename(path) for path in glob.glob(os.path.join(testFolder, "test*.py")))
  outputFolder = tempfile.mkdtemp(prefix="reelwrightTests")
  print(f"the output of each file is kept in {outputFolder}", flush=True)
  started = time.monotonic()
  with ThreadPoolExecutor(max_workers=int(arguments[0])) as pool:
    results = []
    for finished in as_completed([pool.submit(run, fileName, outputFolder) for fileName in fileNames]):
      results.append(finished.result())
      fileName, seconds, passed, said = results[-1]
      print(f"{'passed' if passed else 'FAILED'} {fileName} in {seconds:.0f} s: {said}", flush=True)
  failed = sorted(fileName for fileName, _, passed, _ in results if not passed)
  print(f"{len(results) - len(failed)} of {len(results)} files passed in {time.monotonic() - started:.0f} s"
    + (f"; failed: {', '.join(failed)}" if failed else ""), flush=True)
  return 1 if failed else 0


if __name__ == "__main__":
  sys.exit(main(sys.argv[1:]))
