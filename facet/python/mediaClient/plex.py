"""Plex Media Server's API, with the server owner's token OpenBao holds."""
import re

from mediaClient.api import MediaError, WebSession, fromEpoch, requireChoice, secretField, serviceAddress

# Plex's names for a show's episode order: tmdbAiring is The Movie Database's aired order, the rest TheTVDB's.
showOrderings = {"libraryDefault": "", "tmdbAiring": "tmdbAiring", "tvdbAired": "aired", "tvdbDVD": "dvd",
  "tvdbAbsolute": "absolute"}
orderingNames = {value: name for name, value in showOrderings.items()}


def openSession(url=None, token=None, sslContext=None):
  if url is None:
    url, secret = serviceAddress("plex")
    token = secretField(secret, "token")
  return WebSession("Plex", url, {"X-Plex-Token": token}, sslContext)


def container(answer):
  if not isinstance(answer, dict) or not isinstance(answer.get("MediaContainer"), dict):
    raise MediaError(f"Plex answered without a MediaContainer: {str(answer)[:200]}")
  return answer["MediaContainer"]


def serverStatus(session):
  server = container(session.get("/"))
  activities = container(session.get("/activities")).get("Activity", [])
  return {"name": server.get("friendlyName"), "version": server.get("version"), "platform": server.get("platform"),
    "signedIn": bool(server.get("myPlexUsername")), "transcodeSessions": server.get("transcoderActiveVideoSessions"),
    "activities": [{"type": activity.get("type"), "title": activity.get("title"), "subtitle": activity.get("subtitle"),
      "progress": activity.get("progress")} for activity in activities]}


def listLibraries(session):
  rows = []
  for section in container(session.get("/library/sections")).get("Directory", []):
    count = container(session.get(f"/library/sections/{section['key']}/all",
      {"X-Plex-Container-Start": 0, "X-Plex-Container-Size": 0}))
    rows.append({"key": section["key"], "title": section["title"], "type": section["type"], "agent": section.get("agent"),
      "scanner": section.get("scanner"), "locations": [location["path"] for location in section.get("Location", [])],
      "refreshing": section.get("refreshing", False), "items": count.get("totalSize"),
      "scannedAt": fromEpoch(section.get("scannedAt"))})
  return rows


def itemRow(item):
  return {"ratingKey": item["ratingKey"], "type": item["type"], "title": item["title"], "year": item.get("year"),
    "library": item.get("librarySectionTitle"), "show": item.get("grandparentTitle"), "season": item.get("parentIndex"),
    "episode": item.get("index") if item["type"] == "episode" else None,
    "addedAt": fromEpoch(item.get("addedAt"))}


def search(session, query, limit=30):
  hubs = container(session.get("/hubs/search", {"query": query, "limit": limit})).get("Hub", [])
  return [itemRow(item) for hub in hubs for item in hub.get("Metadata", [])][:limit]


def recentlyAdded(session, libraryKey=None, limit=30):
  path = f"/library/sections/{libraryKey}/recentlyAdded" if libraryKey else "/library/recentlyAdded"
  items = container(session.get(path, {"X-Plex-Container-Start": 0, "X-Plex-Container-Size": limit})).get("Metadata", [])
  return [itemRow(item) for item in items][:limit]


def show(session, ratingKey):
  items = container(session.get(f"/library/metadata/{ratingKey}")).get("Metadata", [])
  if not items or items[0]["type"] != "show":
    raise MediaError(f"Plex item {ratingKey} is not a show")
  return items[0]


def showEpisodes(session, ratingKey):
  """Every episode of a show as Plex numbers and shows it, with the files behind each."""
  entry = show(session, ratingKey)
  episodes = container(session.get(f"/library/metadata/{ratingKey}/allLeaves")).get("Metadata", [])
  return {"ratingKey": entry["ratingKey"], "title": entry["title"], "year": entry.get("year"),
    "ordering": orderingNames.get(entry.get("showOrdering", ""), entry.get("showOrdering")),
    "ids": [guid["id"] for guid in entry.get("Guid", [])],
    "episodes": [{"ratingKey": episode["ratingKey"], "season": episode.get("parentIndex"), "episode": episode.get("index"),
      "title": episode.get("title"), "aired": episode.get("originallyAvailableAt"), "watched": bool(episode.get("viewCount")),
      "files": [part["file"] for media in episode.get("Media", []) for part in media.get("Part", [])]}
      for episode in episodes]}


def setShowOrdering(session, ratingKey, ordering):
  """ordering is one of showOrderings, or an id plexEpisodeOrderings lists for the show (a tmdbGroup-..., plexDvd)."""
  if ordering not in showOrderings and not re.fullmatch(r"tmdbGroup-[0-9a-f]+|plex[A-Z][A-Za-z]+", ordering or ""):
    raise ValueError(f"ordering is one of {', '.join(showOrderings)} or an ordering id the show offers, got {ordering!r}")
  value = showOrderings.get(ordering, ordering)
  show(session, ratingKey)
  session.send("PUT", f"/library/metadata/{ratingKey}/prefs", {"showOrdering": value})
  after = show(session, ratingKey)
  if after.get("showOrdering", "") != value:
    raise MediaError(f"Plex kept the ordering {after.get('showOrdering', '')!r}")
  return {"ratingKey": ratingKey, "title": after["title"], "ordering": ordering}


def refreshLibrary(session, libraryKey, path=None):
  keys = {section["key"] for section in container(session.get("/library/sections")).get("Directory", [])}
  if str(libraryKey) not in keys:
    raise MediaError(f"Plex has no library {libraryKey}; there are {', '.join(sorted(keys))}")
  session.send("GET", f"/library/sections/{libraryKey}/refresh", {"path": path} if path else None)
  return {"library": str(libraryKey), "path": path, "scanning": True}


def refreshMetadata(session, ratingKey):
  items = container(session.get(f"/library/metadata/{ratingKey}")).get("Metadata", [])
  if not items:
    raise MediaError(f"Plex has no item {ratingKey}")
  session.send("PUT", f"/library/metadata/{ratingKey}/refresh")
  return {"ratingKey": ratingKey, "title": items[0]["title"], "refreshing": True}


def nowPlaying(session):
  sessions = container(session.get("/status/sessions")).get("Metadata", [])
  return [{**itemRow(item), "user": item.get("User", {}).get("title"), "player": item.get("Player", {}).get("title"),
    "state": item.get("Player", {}).get("state"),
    "progressPercent": round(100 * item["viewOffset"] / item["duration"], 1) if item.get("duration") and item.get("viewOffset") else None,
    "decision": (item.get("TranscodeSession") or {}).get("videoDecision", "direct play")} for item in sessions]
