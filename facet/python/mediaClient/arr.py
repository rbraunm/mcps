"""Radarr (films), Sonarr (series) and Prowlarr (indexers) through their reverse proxy, with the API keys OpenBao holds."""
import os
import time

from mediaClient.api import MediaError, WebSession, requireChoice, requireIDs, secretField, serviceAddress

apps = {"radarr": "/api/v3", "sonarr": "/api/v3", "prowlarr": "/api/v1"}
libraryApps = ("radarr", "sonarr")
importModes = ("auto", "move", "copy")
commandWaitSeconds = 120
finishedCommandStates = ("completed", "failed", "aborted", "cancelled", "orphaned")


def openSession(app, url=None, apiKey=None, sslContext=None):
  requireChoice("app", app, tuple(apps))
  if url is None:
    url, secret = serviceAddress(app)
    apiKey = secretField(secret, "apiKey")
  session = WebSession(app.capitalize(), url + apps[app], {"X-Api-Key": apiKey}, sslContext)
  session.app = app
  return session


def requireLibraryApp(session):
  if session.app not in libraryApps:
    raise ValueError(f"this works on radarr or sonarr, not {session.app}")


def systemStatus(session):
  status = session.get("/system/status")
  result = {"app": status["appName"], "version": status["version"], "startTime": status.get("startTime"),
    "health": [{"source": check["source"], "type": check["type"], "message": check["message"]}
      for check in session.get("/health")]}
  if session.app in libraryApps:
    result["disks"] = [{"path": disk["path"], "freeBytes": disk["freeSpace"], "totalBytes": disk["totalSpace"]}
      for disk in session.get("/diskspace")]
    result["rootFolders"] = [{"id": folder["id"], "path": folder["path"], "freeBytes": folder.get("freeSpace"),
      "accessible": folder.get("accessible")} for folder in session.get("/rootfolder")]
  return result


def queue(session):
  requireLibraryApp(session)
  unknown = "includeUnknownMovieItems" if session.app == "radarr" else "includeUnknownSeriesItems"
  records = session.get("/queue", {"page": 1, "pageSize": 1000, unknown: "true"})["records"]
  return [{"id": record["id"], "title": record["title"], "status": record["status"],
    "trackedDownloadStatus": record.get("trackedDownloadStatus"), "trackedDownloadState": record.get("trackedDownloadState"),
    "messages": [message for entry in record.get("statusMessages", []) for message in entry.get("messages", [])],
    "errorMessage": record.get("errorMessage"), "downloadId": record.get("downloadId"),
    "downloadClient": record.get("downloadClient"), "indexer": record.get("indexer"), "protocol": record.get("protocol"),
    "sizeBytes": record.get("size"), "leftBytes": record.get("sizeleft"), "timeLeft": record.get("timeleft"),
    "outputPath": record.get("outputPath"), "movieID": record.get("movieId"), "seriesID": record.get("seriesId"),
    "episodeID": record.get("episodeId")} for record in records]


def removeFromQueue(session, ids, removeFromClient, blocklist):
  requireLibraryApp(session)
  requireIDs("ids", ids)
  present = {record["id"] for record in queue(session)}
  missing = [value for value in ids if value not in present]
  if missing:
    raise MediaError(f"{session.name}'s queue has no item {', '.join(map(str, missing))}")
  session.call("DELETE", "/queue/bulk", {"removeFromClient": str(bool(removeFromClient)).lower(),
    "blocklist": str(bool(blocklist)).lower()}, body={"ids": ids})
  return {"removed": ids, "removedFromClient": bool(removeFromClient), "blocklisted": bool(blocklist)}


def historyRow(record):
  data = record.get("data", {})
  return {"id": record["id"], "date": record["date"], "eventType": record["eventType"],
    "sourceTitle": record.get("sourceTitle"), "downloadId": record.get("downloadId"), "movieID": record.get("movieId"),
    "seriesID": record.get("seriesId"), "episodeID": record.get("episodeId"),
    "quality": record.get("quality", {}).get("quality", {}).get("name"),
    "details": {key: data[key] for key in ("importedPath", "droppedPath", "indexer", "downloadClient", "message", "reason")
      if data.get(key)}}


def history(session, downloadId=None, eventType=None, limit=50):
  requireLibraryApp(session)
  if not 1 <= limit <= 1000:
    raise ValueError("limit is 1 to 1000")
  query = {"page": 1, "pageSize": limit if not eventType else 1000, "sortKey": "date", "sortDirection": "descending"}
  if downloadId:
    query["downloadId"] = downloadId.upper()
  rows = [historyRow(record) for record in session.get("/history", query)["records"]]
  if eventType:
    rows = [row for row in rows if row["eventType"] == eventType]
  return rows[:limit]


def runCommand(session, name, options=None, wait=True):
  started = session.call("POST", "/command", body={"name": name, **(options or {})})
  if not wait:
    return commandRow(started)
  return waitForCommand(session, started["id"])


def commandRow(command):
  return {"id": command["id"], "name": command["name"], "status": command["status"], "queued": command.get("queued"),
    "started": command.get("started"), "ended": command.get("ended"), "message": command.get("message"),
    "exception": command.get("exception")}


def waitForCommand(session, commandID, seconds=commandWaitSeconds):
  deadline = time.monotonic() + seconds
  while True:
    command = session.get(f"/command/{commandID}")
    if command["status"] in finishedCommandStates or time.monotonic() >= deadline:
      return commandRow(command)
    time.sleep(1)


def commandStatus(session, commandID):
  return commandRow(session.get(f"/command/{commandID}"))


def searchMissing(session):
  requireLibraryApp(session)
  return runCommand(session, "MissingMoviesSearch" if session.app == "radarr" else "MissingEpisodeSearch", wait=False)


def previewRow(item):
  row = {"path": item["path"], "name": item.get("name"), "sizeBytes": item.get("size"),
    "quality": item.get("quality", {}).get("quality", {}).get("name"), "releaseGroup": item.get("releaseGroup"),
    "downloadId": item.get("downloadId"), "rejections": [rejection["reason"] for rejection in item.get("rejections", [])]}
  if "series" in item or "episodes" in item:
    row["seriesID"] = item.get("series", {}).get("id")
    row["seriesTitle"] = item.get("series", {}).get("title")
    row["episodes"] = [{"id": episode["id"], "season": episode["seasonNumber"], "episode": episode["episodeNumber"],
      "title": episode.get("title")} for episode in item.get("episodes", [])]
  else:
    row["movieID"] = item.get("movie", {}).get("id")
    row["movieTitle"] = item.get("movie", {}).get("title")
  return row


def manualImportItems(session, folder):
  return session.get("/manualimport", {"folder": folder, "filterExistingFiles": "true"})


def manualImportPreview(session, folder):
  requireLibraryApp(session)
  return [previewRow(item) for item in manualImportItems(session, folder)]


def manualImport(session, files, importMode="auto"):
  """files are {path, seriesID, episodeIDs} (Sonarr) or {path, movieID} (Radarr); the rest of each file's details
  (quality, languages, release group, download) come from the app's own preview of its folder."""
  requireLibraryApp(session)
  requireChoice("importMode", importMode, importModes)
  if not isinstance(files, list) or not files:
    raise ValueError("files is a list of one or more files to import")
  previews = {}
  chosen = []
  for entry in files:
    path = entry.get("path") if isinstance(entry, dict) else None
    if not path:
      raise ValueError("every file to import has a path")
    folder = os.path.dirname(path.replace("\\", "/"))
    if folder not in previews:
      previews[folder] = {item["path"]: item for item in manualImportItems(session, folder)}
    item = previews[folder].get(path)
    if item is None:
      raise MediaError(f"{session.name} does not offer {path} for import (already imported, or not a video it reads)")
    selected = {"path": path, "quality": item["quality"], "languages": item.get("languages", []),
      "releaseGroup": item.get("releaseGroup"), "downloadId": item.get("downloadId"),
      "indexerFlags": item.get("indexerFlags", 0)}
    if session.app == "sonarr":
      seriesID, episodeIDs = entry.get("seriesID"), entry.get("episodeIDs")
      if not isinstance(seriesID, int):
        raise ValueError(f"{path} needs its seriesID")
      requireIDs(f"{path}'s episodeIDs", episodeIDs)
      known = {episode["id"] for episode in session.get("/episode", {"seriesId": seriesID})}
      strangers = [value for value in episodeIDs if value not in known]
      if strangers:
        raise MediaError(f"episodes {strangers} are not in series {seriesID}")
      selected.update({"seriesId": seriesID, "episodeIds": episodeIDs, "releaseType": item.get("releaseType", "singleEpisode")})
    else:
      movieID = entry.get("movieID")
      if not isinstance(movieID, int):
        raise ValueError(f"{path} needs its movieID")
      selected["movieId"] = movieID
    chosen.append(selected)
  return runCommand(session, "ManualImport", {"files": chosen, "importMode": importMode})


def downloadClients(session):
  return [{"id": client["id"], "name": client["name"], "implementation": client["implementation"],
    "enabled": client["enable"], "priority": client.get("priority"),
    "settings": {field["name"]: field.get("value") for field in client["fields"]
      if "password" not in field["name"].lower() and field.get("value") not in (None, "")}}
    for client in session.get("/downloadclient")]


def profileNames(session):
  return {profile["id"]: profile["name"] for profile in session.get("/qualityprofile")}


def onlyOrNamed(kind, entries, name, key):
  if name is None:
    if len(entries) != 1:
      raise ValueError(f"there are {len(entries)} {kind}s ({', '.join(entry[key] for entry in entries)}); name one")
    return entries[0]
  matches = [entry for entry in entries if entry[key] == name]
  if not matches:
    raise ValueError(f"no {kind} {name!r}; there are {', '.join(entry[key] for entry in entries)}")
  return matches[0]


# Radarr

def movieRow(movie, profiles):
  movieFile = movie.get("movieFile") or {}
  return {"id": movie["id"], "title": movie["title"], "year": movie.get("year"), "tmdbID": movie.get("tmdbId"),
    "imdbID": movie.get("imdbId"), "monitored": movie["monitored"], "hasFile": movie.get("hasFile", False),
    "isAvailable": movie.get("isAvailable"), "status": movie.get("status"), "path": movie.get("path"),
    "sizeOnDiskBytes": movie.get("sizeOnDisk"), "qualityProfile": profiles.get(movie.get("qualityProfileId")),
    "file": {"relativePath": movieFile.get("relativePath"), "quality": movieFile.get("quality", {}).get("quality", {}).get("name")}
      if movieFile else None}


def requireRadarr(session):
  if session.app != "radarr":
    raise ValueError(f"this is a Radarr call, not {session.app}")


def listMovies(session, search=None, missingOnly=False, monitored=None):
  requireRadarr(session)
  profiles = profileNames(session)
  rows = [movieRow(movie, profiles) for movie in session.get("/movie")]
  if search:
    rows = [row for row in rows if search.casefold() in row["title"].casefold()]
  if missingOnly:
    rows = [row for row in rows if not row["hasFile"]]
  if monitored is not None:
    rows = [row for row in rows if row["monitored"] == monitored]
  return sorted(rows, key=lambda row: (row["title"].casefold(), row["year"] or 0))


def movieDetails(session, movieID):
  requireRadarr(session)
  return {**movieRow(session.get(f"/movie/{movieID}"), profileNames(session)),
    "history": historyFor(session, {"movieId": movieID})}


def historyFor(session, query):
  return [historyRow(record) for record in session.get("/history/" + ("movie" if session.app == "radarr" else "series"), query)][:30]


def lookupMovie(session, term):
  requireRadarr(session)
  return [{"title": movie["title"], "year": movie.get("year"), "tmdbID": movie.get("tmdbId"), "imdbID": movie.get("imdbId"),
    "inLibraryID": movie.get("id") or None, "overview": (movie.get("overview") or "")[:300]}
    for movie in session.get("/movie/lookup", {"term": term})][:20]


def addMovie(session, tmdbID, rootFolder=None, qualityProfile=None, monitored=True, search=True):
  requireRadarr(session)
  found = session.get("/movie/lookup/tmdb", {"tmdbId": tmdbID})
  if found.get("id"):
    raise MediaError(f"{found['title']} ({found.get('year')}) is already in Radarr as {found['id']}")
  folder = onlyOrNamed("root folder", session.get("/rootfolder"), rootFolder, "path")
  profile = onlyOrNamed("quality profile", session.get("/qualityprofile"), qualityProfile, "name")
  added = session.call("POST", "/movie", body={**found, "qualityProfileId": profile["id"], "rootFolderPath": folder["path"],
    "monitored": monitored, "minimumAvailability": found.get("minimumAvailability", "released"),
    "addOptions": {"searchForMovie": search}})
  return movieRow(added, profileNames(session))


def setMoviesMonitored(session, movieIDs, monitored):
  requireRadarr(session)
  requireIDs("movieIDs", movieIDs)
  session.call("PUT", "/movie/editor", body={"movieIds": movieIDs, "monitored": monitored})
  profiles = profileNames(session)
  return [movieRow(session.get(f"/movie/{movieID}"), profiles) for movieID in movieIDs]


def searchMovies(session, movieIDs):
  requireRadarr(session)
  requireIDs("movieIDs", movieIDs)
  return runCommand(session, "MoviesSearch", {"movieIds": movieIDs}, wait=False)


def deleteMovie(session, movieID, deleteFiles, excludeFromImport=False):
  requireRadarr(session)
  movie = session.get(f"/movie/{movieID}")
  session.call("DELETE", f"/movie/{movieID}", {"deleteFiles": str(bool(deleteFiles)).lower(),
    "addImportExclusion": str(bool(excludeFromImport)).lower()})
  return {"id": movieID, "title": movie["title"], "filesDeleted": bool(deleteFiles)}


# Sonarr

def requireSonarr(session):
  if session.app != "sonarr":
    raise ValueError(f"this is a Sonarr call, not {session.app}")


def seriesRow(series, profiles):
  statistics = series.get("statistics", {})
  return {"id": series["id"], "title": series["title"], "year": series.get("year"), "tvdbID": series.get("tvdbId"),
    "monitored": series["monitored"], "status": series.get("status"), "seriesType": series.get("seriesType"),
    "path": series.get("path"), "qualityProfile": profiles.get(series.get("qualityProfileId")),
    "episodeFiles": statistics.get("episodeFileCount"), "episodesWanted": statistics.get("episodeCount"),
    "episodesTotal": statistics.get("totalEpisodeCount"), "sizeOnDiskBytes": statistics.get("sizeOnDisk")}


def listSeries(session, search=None, monitored=None, incompleteOnly=False):
  requireSonarr(session)
  profiles = profileNames(session)
  rows = [seriesRow(series, profiles) for series in session.get("/series")]
  if search:
    rows = [row for row in rows if search.casefold() in row["title"].casefold()]
  if monitored is not None:
    rows = [row for row in rows if row["monitored"] == monitored]
  if incompleteOnly:
    rows = [row for row in rows if (row["episodeFiles"] or 0) < (row["episodesWanted"] or 0)]
  return sorted(rows, key=lambda row: row["title"].casefold())


def seriesDetails(session, seriesID):
  requireSonarr(session)
  series = session.get(f"/series/{seriesID}")
  return {**seriesRow(series, profileNames(session)),
    "seasons": [{"season": season["seasonNumber"], "monitored": season["monitored"],
      "episodeFiles": season.get("statistics", {}).get("episodeFileCount"),
      "episodesWanted": season.get("statistics", {}).get("episodeCount"),
      "episodesTotal": season.get("statistics", {}).get("totalEpisodeCount")} for season in series.get("seasons", [])]}


def listEpisodes(session, seriesID, season=None, missingOnly=False):
  requireSonarr(session)
  query = {"seriesId": seriesID, "includeEpisodeFile": "true"}
  if season is not None:
    query["seasonNumber"] = season
  rows = []
  for episode in session.get("/episode", query):
    episodeFile = episode.get("episodeFile") or {}
    rows.append({"id": episode["id"], "season": episode["seasonNumber"], "episode": episode["episodeNumber"],
      "absolute": episode.get("absoluteEpisodeNumber"), "title": episode.get("title"), "airDate": episode.get("airDate"),
      "monitored": episode["monitored"], "hasFile": episode.get("hasFile", False),
      "file": {"relativePath": episodeFile.get("relativePath"),
        "quality": episodeFile.get("quality", {}).get("quality", {}).get("name")} if episodeFile else None})
  if missingOnly:
    rows = [row for row in rows if not row["hasFile"]]
  return sorted(rows, key=lambda row: (row["season"], row["episode"]))


def missingEpisodes(session, limit=100):
  requireSonarr(session)
  if not 1 <= limit <= 1000:
    raise ValueError("limit is 1 to 1000")
  answer = session.get("/wanted/missing", {"page": 1, "pageSize": limit, "monitored": "true", "includeSeries": "true",
    "sortKey": "episodes.airDateUtc", "sortDirection": "descending"})
  return {"total": answer["totalRecords"], "episodes": [{"id": record["id"], "seriesID": record["seriesId"],
    "series": record.get("series", {}).get("title"), "season": record["seasonNumber"], "episode": record["episodeNumber"],
    "title": record.get("title"), "airDate": record.get("airDate")} for record in answer["records"]]}


def lookupSeries(session, term):
  requireSonarr(session)
  return [{"title": series["title"], "year": series.get("year"), "tvdbID": series.get("tvdbId"),
    "status": series.get("status"), "seasons": len(series.get("seasons", [])), "inLibraryID": series.get("id") or None,
    "overview": (series.get("overview") or "")[:300]} for series in session.get("/series/lookup", {"term": term})][:20]


def addSeries(session, tvdbID, rootFolder=None, qualityProfile=None, monitored=True, seriesType="standard", search=True):
  requireSonarr(session)
  requireChoice("seriesType", seriesType, ("standard", "daily", "anime"))
  found = session.get("/series/lookup", {"term": f"tvdb:{tvdbID}"})
  if not found:
    raise MediaError(f"Sonarr found no series with TVDB ID {tvdbID}")
  series = found[0]
  if series.get("id"):
    raise MediaError(f"{series['title']} is already in Sonarr as {series['id']}")
  folder = onlyOrNamed("root folder", session.get("/rootfolder"), rootFolder, "path")
  profile = onlyOrNamed("quality profile", session.get("/qualityprofile"), qualityProfile, "name")
  added = session.call("POST", "/series", body={**series, "qualityProfileId": profile["id"], "rootFolderPath": folder["path"],
    "monitored": monitored, "seriesType": seriesType, "seasonFolder": True,
    "addOptions": {"monitor": "all" if monitored else "none", "searchForMissingEpisodes": search}})
  return seriesRow(added, profileNames(session))


def searchSeries(session, seriesID, season=None, episodeIDs=None):
  requireSonarr(session)
  if episodeIDs:
    requireIDs("episodeIDs", episodeIDs)
    return runCommand(session, "EpisodeSearch", {"episodeIds": episodeIDs}, wait=False)
  if season is not None:
    return runCommand(session, "SeasonSearch", {"seriesId": seriesID, "seasonNumber": season}, wait=False)
  return runCommand(session, "SeriesSearch", {"seriesId": seriesID}, wait=False)


def setEpisodesMonitored(session, episodeIDs, monitored):
  requireSonarr(session)
  requireIDs("episodeIDs", episodeIDs)
  session.call("PUT", "/episode/monitor", body={"episodeIds": episodeIDs, "monitored": monitored})
  return {"episodeIDs": episodeIDs, "monitored": monitored}


def setSeriesMonitored(session, seriesIDs, monitored):
  requireSonarr(session)
  requireIDs("seriesIDs", seriesIDs)
  session.call("PUT", "/series/editor", body={"seriesIds": seriesIDs, "monitored": monitored})
  profiles = profileNames(session)
  return [seriesRow(session.get(f"/series/{seriesID}"), profiles) for seriesID in seriesIDs]


def deleteSeries(session, seriesID, deleteFiles, excludeFromImport=False):
  requireSonarr(session)
  series = session.get(f"/series/{seriesID}")
  session.call("DELETE", f"/series/{seriesID}", {"deleteFiles": str(bool(deleteFiles)).lower(),
    "addImportListExclusion": str(bool(excludeFromImport)).lower()})
  return {"id": seriesID, "title": series["title"], "filesDeleted": bool(deleteFiles)}


# Prowlarr

def requireProwlarr(session):
  if session.app != "prowlarr":
    raise ValueError(f"this is a Prowlarr call, not {session.app}")


def listIndexers(session):
  requireProwlarr(session)
  statuses = {status["indexerId"]: status for status in session.get("/indexerstatus")}
  return [{"id": indexer["id"], "name": indexer["name"], "enabled": indexer["enable"], "protocol": indexer["protocol"],
    "privacy": indexer.get("privacy"), "priority": indexer.get("priority"),
    "disabledUntil": statuses.get(indexer["id"], {}).get("disabledTill"),
    "mostRecentFailure": statuses.get(indexer["id"], {}).get("mostRecentFailure")}
    for indexer in sorted(session.get("/indexer"), key=lambda indexer: indexer["name"].casefold())]


def setIndexerEnabled(session, indexerID, enabled):
  requireProwlarr(session)
  indexer = session.get(f"/indexer/{indexerID}")
  indexer["enable"] = bool(enabled)
  session.call("PUT", f"/indexer/{indexerID}", body=indexer)
  return [row for row in listIndexers(session) if row["id"] == indexerID][0]


def testIndexers(session):
  requireProwlarr(session)
  names = {indexer["id"]: indexer["name"] for indexer in session.get("/indexer")}
  return [{"id": result["id"], "name": names.get(result["id"]), "valid": result["isValid"],
    "failures": [failure.get("errorMessage") for failure in result.get("validationFailures", [])]}
    for result in session.call("POST", "/indexer/testall")]


def searchReleases(session, query, kind="search", categories=None, indexerIDs=None, limit=100):
  """Releases matching query; their download links carry Prowlarr's key, so they are left out."""
  requireProwlarr(session)
  requireChoice("kind", kind, ("search", "tvsearch", "movie", "music", "book"))
  parameters = {"query": query, "type": kind, "limit": limit}
  if categories:
    parameters["categories"] = categories
  if indexerIDs:
    parameters["indexerIds"] = indexerIDs
  releases = session.get("/search", parameters)
  return [{"guid": release["guid"], "indexerID": release["indexerId"], "indexer": release.get("indexer"),
    "title": release["title"], "sizeBytes": release.get("size"), "seeders": release.get("seeders"),
    "leechers": release.get("leechers"), "published": release.get("publishDate"), "protocol": release.get("protocol"),
    "categories": [category.get("name") for category in release.get("categories", [])], "infoURL": release.get("infoUrl")}
    for release in sorted(releases, key=lambda release: -(release.get("seeders") or 0))][:limit]


def grabRelease(session, guid, indexerID):
  requireProwlarr(session)
  session.call("POST", "/search", body={"guid": guid, "indexerId": indexerID})
  return {"grabbed": guid, "indexerID": indexerID}


def applications(session):
  requireProwlarr(session)
  return [{"id": application["id"], "name": application["name"], "implementation": application["implementation"],
    "syncLevel": application.get("syncLevel")} for application in session.get("/applications")]
