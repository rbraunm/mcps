"""Makes one edit and gathers it into git, in a process of its own that dies before the numbered step it takes on the
disk: its record written, a file opened, moved or removed, or git started."""
import os
import sys

from testProjectHistory import historyOf, writeJSON

folder, stepsLeft = sys.argv[1], int(sys.argv[2])
counting = False


def die(event, arguments):
  global stepsLeft
  if counting and event in ("open", "os.rename", "os.remove", "os.truncate", "subprocess.Popen", "write"):
    if stepsLeft == 0:
      os._exit(7)
    stepsLeft -= 1


writeToDisk = os.write


def writeOrDie(file, content):
  die("write", None)
  return writeToDisk(file, content)


history = historyOf(folder)
history.settle()
history.gather()
sys.addaudithook(die)
os.write = writeOrDie
with history.editing() as held:
  held.read("project.json")
  counting = True
  held.apply({"project.json": writeJSON({"name": "two"}), "parts/blade.json": None, "parts/grip.json":
    writeJSON({"length": 9})}, "both halves")
history.gather()
counting = False
history.worker.stop()
print(int(sys.argv[2]) - stepsLeft)
