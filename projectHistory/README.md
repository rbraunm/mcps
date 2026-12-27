# projectHistory

The history of a project that is a folder of small text files, for the servers of this repository that keep their work so
([inkwright](../inkwright/README.md), [reelwright](../reelwright/README.md)). It uses Python and git alone.

- An edit is made whole or not at all, is an entry with its reason, and counts once its record is in the journal. A worker
  gathers the records into `history.git` inside the project, many at a time, and no edit waits for it.
- A file changed by hand is taken in as an edit of its own. Entries can be listed, compared, taken back and named.
- Several processes work on one project: a lock in its folder lets one edit at a time.
- The server says which files are the project's, how its JSON is written and what an edit must pass (`Project`).

A server that uses it installs it into its own `.venv` beside itself: `pip install -e projectHistory -e <server>`.

Tests: `python -m unittest discover -s projectHistory\python\tests`
