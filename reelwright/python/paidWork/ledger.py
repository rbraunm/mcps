"""What paid services were asked to do and what it cost, kept on this machine beside the media cache and never in a
project: one entry a call, its estimate reserved before it is made, what was charged taken from the service's own
answer, and limits a call, a project and a month that stop a call before it is made.

A call is in one of these states: reserved (it is under way), charged (the service said what it took), unsettled (it was
done and the service has not said yet), notCharged (the service refused it), or unknown (the connection broke after it was
sent, so whether it was done and charged nobody here knows). A reservation, an unsettled and an unknown call count
against every limit with their estimate until they are settled, and a call that is unknown is not made again before."""
import contextlib
import datetime
import os
import sqlite3
import time

ledgerFileName = "ledger.sqlite3"
# Credits. They stand until spending sets others.
usualLimits = {"call": 2000, "project": 20000, "month": 50000}
open_ = ("reserved", "unsettled", "unknown")
columns = ("id", "began", "project", "tool", "operation", "model", "units", "unit", "estimate", "charged", "state", "requestID", "answerKey", "job", "note")


class PaidWorkError(Exception):
  """A paid call that was not made, or did not work, with the reason."""


def machineFolder():
  """The folder of this machine that holds the ledger and what was bought, one for every server."""
  local = os.environ.get("LOCALAPPDATA")
  if not local or not os.path.isdir(local):
    raise PaidWorkError("the environment has no LOCALAPPDATA folder to keep the ledger of paid calls in")
  return os.path.join(local, "paidWork")


def month(moment):
  return datetime.datetime.fromtimestamp(moment, datetime.UTC).strftime("%Y-%m")


class Ledger:
  def __init__(self, folder=None, clock=time.time):
    folder = machineFolder() if folder is None else folder
    os.makedirs(folder, exist_ok=True)
    self.path, self.clock = os.path.join(folder, ledgerFileName), clock
    with self.changing() as table:
      table.execute("CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, began REAL NOT NULL, project TEXT NOT NULL, tool TEXT NOT NULL, operation TEXT NOT NULL, "
        "model TEXT NOT NULL, units REAL NOT NULL, unit TEXT NOT NULL, estimate INTEGER NOT NULL, charged INTEGER, state TEXT NOT NULL, requestID TEXT, answerKey TEXT NOT NULL, "
        "job TEXT, note TEXT NOT NULL)")
      table.execute("CREATE TABLE IF NOT EXISTS limits (scope TEXT PRIMARY KEY, credits INTEGER NOT NULL)")

  @contextlib.contextmanager
  def changing(self):
    """A connection that holds the ledger alone until it is done, so no two calls see one allowance."""
    try:
      with contextlib.closing(sqlite3.connect(self.path, timeout=60, isolation_level=None)) as table:
        table.execute("BEGIN IMMEDIATE")
        try:
          yield table
        except BaseException:
          table.execute("ROLLBACK")
          raise
        table.execute("COMMIT")
    except sqlite3.Error as error:
      raise PaidWorkError(f"the ledger of paid calls {self.path} cannot be used, so none is made: {error}") from error

  def limits(self, table):
    return {**usualLimits, **dict(table.execute("SELECT scope, credits FROM limits").fetchall())}

  def setLimit(self, scope, credits):
    if credits < 0:
      raise PaidWorkError(f"a limit is 0 credits or more, got {credits}")
    with self.changing() as table:
      table.execute("INSERT OR REPLACE INTO limits VALUES (?, ?)", (scope, credits))

  def spent(self, table, project=None, inMonth=None):
    """The credits charged and those that may yet be, over a project or a month."""
    rows = table.execute("SELECT began, project, estimate, charged, state FROM calls").fetchall()
    total = 0
    for began, where, estimate, charged, state in rows:
      if (project is None or where == project) and (inMonth is None or month(began) == inMonth):
        total += charged if state == "charged" else estimate if state in open_ else 0
    return total

  def reserve(self, project, tool, operation, model, units, unit, estimate, answerKey):
    """The number of a call that may be made now, its estimate set aside; refused where it would pass a limit, or where
    the same call was sent before and nobody knows what became of it."""
    with self.changing() as table:
      lost = table.execute("SELECT id, estimate FROM calls WHERE answerKey = ? AND state = 'unknown'", (answerKey,)).fetchone()
      if lost:
        raise PaidWorkError(f"this very call was sent before (ledger entry {lost[0]}) and the connection broke, so it may have been charged {lost[1]} credits; settling "
          "asks the service what became of it, and until then it is not sent again")
      limits, now = self.limits(table), self.clock()
      for scope, taken in (("call", 0), ("project", self.spent(table, project=project)), ("month", self.spent(table, inMonth=month(now)))):
        if taken + estimate > limits[scope]:
          raise PaidWorkError(f"this call would take about {estimate} credits, and the limit of {limits[scope]} credits a {scope} has {max(0, limits[scope] - taken)} left; it was not made. "
            "The limits are set where the spending is told")
      return table.execute("INSERT INTO calls (began, project, tool, operation, model, units, unit, estimate, charged, state, requestID, answerKey, job, note) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, 'reserved', NULL, ?, NULL, '')", (now, project, tool, operation, model, units, unit, estimate, answerKey)).lastrowid

  def close(self, number, state, charged=None, requestID=None, note=""):
    with self.changing() as table:
      table.execute("UPDATE calls SET state = ?, charged = ?, requestID = COALESCE(?, requestID), note = ? WHERE id = ?", (state, charged, requestID, note[:300], number))

  def keepJob(self, number, job):
    """Notes the job a call started, by which what it makes can be fetched whatever becomes of the caller."""
    with self.changing() as table:
      table.execute("UPDATE calls SET job = ? WHERE id = ?", (job, number))

  def underWay(self, answerKey):
    """The last entry of a call that started a job and was not refused, or None."""
    return next((entry for entry in self.entries() if entry["answerKey"] == answerKey and entry["job"] and entry["state"] != "notCharged"), None)

  def lastCharge(self, operation, model):
    """What the last call of one kind was charged, or None."""
    return next((entry["charged"] for entry in self.entries() if (entry["operation"], entry["model"], entry["state"]) == (operation, model, "charged") and entry["charged"]), None)

  def entries(self, project=None, most=None):
    with self.changing() as table:
      rows = table.execute(f"SELECT {', '.join(columns)} FROM calls" + (" WHERE project = ?" if project else "") + " ORDER BY id DESC" + (f" LIMIT {int(most)}" if most else ""),
        (project,) if project else ()).fetchall()
    return [dict(zip(columns, row)) for row in rows]

  def totals(self):
    """{"byProject", "byTool", "byMonth": {name: {"calls", "charged", "open"}}, "limits"}: open is what may yet be
    charged."""
    found = {"byProject": {}, "byTool": {}, "byMonth": {}}
    for entry in self.entries():
      for name, key in (("byProject", entry["project"]), ("byTool", entry["tool"]), ("byMonth", month(entry["began"]))):
        total = found[name].setdefault(key, {"calls": 0, "charged": 0, "open": 0})
        total["calls"] += 1
        total["charged"] += entry["charged"] or 0
        total["open"] += entry["estimate"] if entry["state"] in open_ else 0
    with self.changing() as table:
      found["limits"] = self.limits(table)
    return found
