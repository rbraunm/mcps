"""qBittorrent's Web API (v2, qBittorrent 5) through its reverse proxy, logged in with the account OpenBao holds."""
import json
import re
import time

from mediaClient.api import MediaError, WebSession, fromEpoch, requireChoice, secretField, serviceAddress

filters = ("all", "downloading", "seeding", "completed", "stopped", "running", "active", "inactive", "stalled",
  "stalled_uploading", "stalled_downloading", "errored")
hashPattern = re.compile(r"[0-9a-f]{40}")
unknownETA = 8640000
deleteWaitSeconds = 15
# A wrong value for any of these locks every client, this one included, out of the Web UI.
guardedPreferences = re.compile(r"^(web_ui_|bypass_)|password")


def openSession(url=None, username=None, password=None, sslContext=None):
  if url is None:
    url, secret = serviceAddress("qbittorrent")
    username, password = secretField(secret, "username"), secretField(secret, "password")
  session = WebSession("qBittorrent", url + "/api/v2", sslContext=sslContext)
  # qBittorrent refuses a login whose Referer is not its own page.
  answer = session.send("POST", "/auth/login", form={"username": username, "password": password},
    headers={"Referer": url.rstrip("/") + "/"}).decode().strip()
  if answer != "Ok.":
    raise MediaError(f"qBittorrent refused the login ({answer or 'no answer'})")
  return session


def torrentRow(torrent):
  return {"hash": torrent["hash"], "name": torrent["name"], "category": torrent["category"],
    "tags": [tag for tag in torrent["tags"].split(", ") if tag], "state": torrent["state"],
    "progressPercent": round(torrent["progress"] * 100, 1), "ratio": round(torrent["ratio"], 3),
    "sizeBytes": torrent["size"], "downloadedBytes": torrent["downloaded"], "uploadedBytes": torrent["uploaded"],
    "seeds": torrent["num_seeds"], "peers": torrent["num_leechs"],
    "etaSeconds": None if torrent["eta"] >= unknownETA else torrent["eta"], "addedOn": fromEpoch(torrent["added_on"]),
    "completedOn": fromEpoch(torrent["completion_on"]), "savePath": torrent["save_path"],
    "contentPath": torrent["content_path"], "tracker": torrent["tracker"]}


def listTorrents(session, filter="all", category=None, tag=None, search=None):
  requireChoice("filter", filter, filters)
  query = {"filter": filter}
  if category is not None:
    query["category"] = category
  if tag is not None:
    query["tag"] = tag
  rows = [torrentRow(torrent) for torrent in session.get("/torrents/info", query)]
  if search:
    rows = [row for row in rows if search.casefold() in row["name"].casefold()]
  return sorted(rows, key=lambda row: (row["category"], row["name"].casefold()))


def knownTorrents(session, hashes):
  if not isinstance(hashes, list) or not hashes:
    raise ValueError("hashes is a list of one or more torrent hashes")
  wanted = [str(value).lower() for value in hashes]
  malformed = [value for value in wanted if not hashPattern.fullmatch(value)]
  if malformed:
    raise ValueError(f"a torrent hash is 40 hexadecimal digits; not {', '.join(malformed)}")
  present = {torrent["hash"]: torrent for torrent in session.get("/torrents/info", {"hashes": "|".join(wanted)})}
  missing = [value for value in wanted if value not in present]
  if missing:
    raise MediaError(f"qBittorrent has no torrent {', '.join(missing)}")
  return [present[value] for value in wanted]


def torrentDetails(session, hash):
  torrent = knownTorrents(session, [hash])[0]
  properties = session.get("/torrents/properties", {"hash": torrent["hash"]})
  files = session.get("/torrents/files", {"hash": torrent["hash"]})
  trackers = session.get("/torrents/trackers", {"hash": torrent["hash"]})
  return {**torrentRow(torrent), "comment": properties.get("comment", ""),
    "seedingSeconds": properties.get("seeding_time"), "pieces": properties.get("pieces_num"),
    "shareLimits": {"ratio": torrent["ratio_limit"], "seedingMinutes": torrent["seeding_time_limit"],
      "inactiveSeedingMinutes": torrent.get("inactive_seeding_time_limit")},
    "files": [{"name": entry["name"], "sizeBytes": entry["size"], "progressPercent": round(entry["progress"] * 100, 1),
      "priority": entry["priority"]} for entry in files],
    "trackers": [{"url": entry["url"], "status": entry["status"], "message": entry["msg"], "seeds": entry["num_seeds"],
      "peers": entry["num_leeches"]} for entry in trackers if not entry["url"].startswith("** [")]}


def addTorrents(session, urls, category=None, savePath=None, tags=None, stopped=False):
  if not isinstance(urls, list) or not urls or not all(isinstance(url, str) and url for url in urls):
    raise ValueError("urls is a list of one or more magnet links or torrent file URLs")
  form = {"urls": "\n".join(urls), "stopped": "true" if stopped else "false"}
  if category is not None:
    if category not in session.get("/torrents/categories"):
      raise MediaError(f"qBittorrent has no category {category!r}; create it first")
    form["category"] = category
  if savePath:
    form["savepath"] = savePath
  if tags:
    form["tags"] = ",".join(tags)
  answer = session.text("POST", "/torrents/add", form=form)
  if answer != "Ok.":
    raise MediaError(f"qBittorrent did not add the torrents ({answer})")
  return {"added": len(urls)}


def deleteTorrents(session, hashes, deleteFiles):
  if not isinstance(deleteFiles, bool):
    raise ValueError("deleteFiles is true (the downloaded files go too) or false (only the torrent)")
  torrents = knownTorrents(session, hashes)
  chosen = [torrent["hash"] for torrent in torrents]
  session.send("POST", "/torrents/delete", form={"hashes": "|".join(chosen), "deleteFiles": "true" if deleteFiles else "false"})
  deadline = time.monotonic() + deleteWaitSeconds
  while True:
    left = {torrent["hash"] for torrent in session.get("/torrents/info", {"hashes": "|".join(chosen)})}
    if not left:
      break
    if time.monotonic() >= deadline:
      raise MediaError(f"qBittorrent still lists {', '.join(sorted(left))} after {deleteWaitSeconds}s")
    time.sleep(0.5)
  return [{"hash": torrent["hash"], "name": torrent["name"], "filesDeleted": deleteFiles} for torrent in torrents]


def actOn(session, hashes, endpoint, form=None):
  torrents = knownTorrents(session, hashes)
  session.send("POST", endpoint, form={"hashes": "|".join(torrent["hash"] for torrent in torrents), **(form or {})})
  return [{"hash": torrent["hash"], "name": torrent["name"]} for torrent in torrents]


def stopTorrents(session, hashes):
  return actOn(session, hashes, "/torrents/stop")


def startTorrents(session, hashes):
  return actOn(session, hashes, "/torrents/start")


def recheckTorrents(session, hashes):
  return actOn(session, hashes, "/torrents/recheck")


def reannounceTorrents(session, hashes):
  return actOn(session, hashes, "/torrents/reannounce")


def setCategory(session, hashes, category):
  if category and category not in session.get("/torrents/categories"):
    raise MediaError(f"qBittorrent has no category {category!r}; create it first")
  actOn(session, hashes, "/torrents/setCategory", {"category": category})
  return [{"hash": torrent["hash"], "name": torrent["name"], "category": torrent["category"]}
    for torrent in knownTorrents(session, hashes)]


def setShareLimits(session, hashes, ratio, seedingMinutes, inactiveSeedingMinutes):
  for name, value in (("ratio", ratio), ("seedingMinutes", seedingMinutes), ("inactiveSeedingMinutes", inactiveSeedingMinutes)):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or (value < 0 and value not in (-1, -2)):
      raise ValueError(f"{name} is -2 (the global limit), -1 (no limit) or a limit of 0 or more, not {value!r}")
  actOn(session, hashes, "/torrents/setShareLimits", {"ratioLimit": ratio, "seedingTimeLimit": seedingMinutes,
    "inactiveSeedingTimeLimit": inactiveSeedingMinutes})
  return [{"hash": torrent["hash"], "name": torrent["name"], "ratioLimit": torrent["ratio_limit"],
    "seedingMinutesLimit": torrent["seeding_time_limit"]} for torrent in knownTorrents(session, hashes)]


def listCategories(session):
  return sorted(({"name": name, "savePath": entry.get("savePath", "")} for name, entry in session.get("/torrents/categories").items()),
    key=lambda row: row["name"])


def createCategory(session, name, savePath=""):
  if not name or not isinstance(name, str):
    raise ValueError("a category has a name")
  if name in session.get("/torrents/categories"):
    raise MediaError(f"qBittorrent already has the category {name!r}")
  session.send("POST", "/torrents/createCategory", form={"category": name, "savePath": savePath})
  return [row for row in listCategories(session) if row["name"] == name][0]


def transferInfo(session):
  state = session.get("/sync/maindata", {"rid": 0})["server_state"]
  preferences = session.get("/app/preferences")
  return {"version": session.text("GET", "/app/version"), "connectionStatus": state["connection_status"],
    "downloadBytesPerSecond": state["dl_info_speed"], "uploadBytesPerSecond": state["up_info_speed"],
    "sessionDownloadedBytes": state["dl_info_data"], "sessionUploadedBytes": state["up_info_data"],
    "allTimeDownloadedBytes": state.get("alltime_dl"), "allTimeUploadedBytes": state.get("alltime_ul"),
    "globalRatio": state.get("global_ratio"), "freeSpaceBytes": state.get("free_space_on_disk"),
    "dhtNodes": state.get("dht_nodes"), "listenPort": preferences["listen_port"],
    "networkInterface": preferences.get("current_network_interface")}


def getPreferences(session, names=None):
  preferences = {name: value for name, value in session.get("/app/preferences").items() if "password" not in name}
  if not names:
    return preferences
  unknown = sorted(set(names) - set(preferences))
  if unknown:
    raise ValueError(f"qBittorrent has no readable preference {', '.join(unknown)}")
  return {name: preferences[name] for name in names}


def setPreferences(session, changes):
  if not isinstance(changes, dict) or not changes:
    raise ValueError("changes maps one or more preference names to their new values")
  guarded = sorted(name for name in changes if guardedPreferences.search(name))
  if guarded:
    raise ValueError(f"{', '.join(guarded)} decide who may use the Web UI; change them by hand in qBittorrent")
  current = session.get("/app/preferences")
  unknown = sorted(set(changes) - set(current))
  if unknown:
    raise ValueError(f"qBittorrent has no preference {', '.join(unknown)}")
  session.send("POST", "/app/setPreferences", form={"json": json.dumps(changes)})
  after = session.get("/app/preferences")
  differing = {name: after[name] for name in changes if after[name] != changes[name]}
  if differing:
    raise MediaError(f"qBittorrent kept other values than asked: {differing}")
  return {name: after[name] for name in changes}
