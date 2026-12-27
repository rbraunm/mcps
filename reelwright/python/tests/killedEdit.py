"""Makes one edit of a project in a process of its own and dies at the numbered move of a file into its place."""
import json
import os
import sys

from testProjectHistory import historyOf

folder, movesLeft, changes = sys.argv[1], int(sys.argv[2]), json.loads(sys.argv[3])
moveFile = os.replace


def moveOrDie(source, target):
  global movesLeft
  if movesLeft == 0:
    os._exit(7)
  movesLeft -= 1
  moveFile(source, target)


os.replace = moveOrDie
with historyOf(folder).editing() as held:
  held.apply({name: None if text is None else text.encode() for name, text in changes.items()}, "both halves")
