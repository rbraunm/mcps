"""Plex's own metadata service: the episode lists (orderings) Plex offers for a show, read by the show's TheTVDB ID, so
a show need not be in the library yet."""
from mediaClient import plex
from mediaClient.api import MediaError, WebSession

providerURL = "https://metadata.provider.plex.tv"
pageSize = 100


def openSession(plexSession=None):
  plexSession = plexSession or plex.openSession()
  return WebSession("Plex metadata", providerURL, {"X-Plex-Token": plexSession.headers["X-Plex-Token"]})


def show(session, tvdbID):
  if not isinstance(tvdbID, int) or tvdbID <= 0:
    raise ValueError(f"tvdbID is a show's TheTVDB number, got {tvdbID!r}")
  matches = plex.container(session.get("/library/metadata/matches", {"type": 2, "guid": f"tvdb://{tvdbID}"})).get("Metadata", [])
  if not matches:
    raise MediaError(f"Plex knows no show with TheTVDB ID {tvdbID}")
  entry = matches[0]
  return {"key": entry["guid"].rsplit("/", 1)[-1], "title": entry.get("title"), "year": entry.get("year"),
    "orderings": [{"id": kind["id"], "name": kind.get("title"), "deprecated": kind.get("title", "").startswith("Deprecated")}
      for kind in entry.get("SeasonType", [])]}


def orderings(session, tvdbID):
  entry = show(session, tvdbID)
  return {**entry, "orderings": [{**ordering, "episodes": len(episodes(session, tvdbID, ordering["id"], entry))}
    for ordering in entry["orderings"]]}


def episodes(session, tvdbID, ordering, entry=None):
  """The show's episodes in one of its orderings, each with season, episode, title, summary, air date and still."""
  entry = entry or show(session, tvdbID)
  known = [kind["id"] for kind in entry["orderings"]]
  if ordering not in known:
    raise MediaError(f"{entry['title']} has no ordering {ordering!r}; it has {', '.join(known)}")
  rows, start = [], 0
  while True:
    page = plex.container(session.get(f"/library/metadata/{entry['key']}/grandchildren",
      {"episodeOrder": ordering, "X-Plex-Container-Start": start, "X-Plex-Container-Size": pageSize}))
    items = page.get("Metadata", [])
    rows += [{"season": item.get("parentIndex"), "episode": item.get("index"), "title": item.get("title"),
      "summary": item.get("summary") or "", "aired": item.get("originallyAvailableAt"), "still": item.get("thumb")}
      for item in items]
    start += len(items)
    if not items or start >= page.get("totalSize", 0):
      return rows
