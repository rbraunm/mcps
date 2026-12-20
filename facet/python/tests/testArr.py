import unittest

from mediaClient import arr
from mediaClient.api import MediaError
from standInMedia import StandInMedia

folder = "/pending/Show.S01"
episodePath = folder + "/Show.S01E01.mkv"
quality = {"quality": {"id": 3, "name": "WEBDL-1080p"}, "revision": {"version": 1}}


def previewItem(path=episodePath):
  return {"path": path, "name": "Show.S01E01", "size": 10, "quality": quality, "languages": [{"id": 1, "name": "English"}],
    "releaseGroup": "GRP", "downloadId": "ABC123", "indexerFlags": 0, "releaseType": "singleEpisode",
    "series": {"id": 7, "title": "Show"}, "episodes": [{"id": 70, "seasonNumber": 1, "episodeNumber": 1, "title": "Pilot"}],
    "rejections": []}


class ArrTests(unittest.TestCase):
  def standIn(self, app, routes):
    standIn = StandInMedia(routes)
    self.addCleanup(standIn.close)
    return standIn, arr.openSession(app, standIn.url, "not-a-real-key")

  def sonarrRoutes(self, preview=(), episodes=({"id": 70}, {"id": 71})):
    return {("GET", "/api/v3/manualimport"): lambda request: (200, list(preview)),
      ("GET", "/api/v3/episode"): lambda request: (200, list(episodes)),
      ("POST", "/api/v3/command"): lambda request: (201, {"id": 5, "name": "ManualImport", "status": "queued"}),
      ("GET", "/api/v3/command/5"): lambda request: (200, {"id": 5, "name": "ManualImport", "status": "completed",
        "message": "Completed"})}

  def testManualImportTakesEachFilesDetailsFromThePreviewAndTheEpisodesFromTheCaller(self):
    standIn, session = self.standIn("sonarr", self.sonarrRoutes([previewItem()]))
    result = arr.manualImport(session, [{"path": episodePath, "seriesID": 7, "episodeIDs": [71]}], "copy")
    command = [request["body"] for request in standIn.requests if request["path"] == "/api/v3/command"][0]
    self.assertEqual(command, {"name": "ManualImport", "importMode": "copy", "files": [{"path": episodePath, "quality": quality,
      "languages": [{"id": 1, "name": "English"}], "releaseGroup": "GRP", "downloadId": "ABC123", "indexerFlags": 0,
      "seriesId": 7, "episodeIds": [71], "releaseType": "singleEpisode"}]})
    self.assertEqual((result["status"], result["message"]), ("completed", "Completed"))
    self.assertEqual([request["query"]["folder"] for request in standIn.requests if request["path"] == "/api/v3/manualimport"],
      [folder])

  def testManualImportRefusesEpisodesFromAnotherSeries(self):
    standIn, session = self.standIn("sonarr", self.sonarrRoutes([previewItem()]))
    with self.assertRaisesRegex(MediaError, r"episodes \[99\] are not in series 7"):
      arr.manualImport(session, [{"path": episodePath, "seriesID": 7, "episodeIDs": [70, 99]}])
    self.assertNotIn("/api/v3/command", standIn.paths("POST"))

  def testManualImportRefusesAFileThePreviewDoesNotOffer(self):
    standIn, session = self.standIn("sonarr", self.sonarrRoutes([previewItem()]))
    with self.assertRaisesRegex(MediaError, "does not offer /pending/Show.S01/Other.mkv for import"):
      arr.manualImport(session, [{"path": folder + "/Other.mkv", "seriesID": 7, "episodeIDs": [70]}])

  def testAnUnknownImportModeIsRefused(self):
    standIn, session = self.standIn("sonarr", {})
    with self.assertRaisesRegex(ValueError, "importMode is one of auto, move, copy, not 'hardlink'"):
      arr.manualImport(session, [{"path": episodePath}], "hardlink")

  def testAddingAFilmWithSeveralRootFoldersNeedsOneNamed(self):
    standIn, session = self.standIn("radarr", {
      ("GET", "/api/v3/movie/lookup/tmdb"): lambda request: (200, {"title": "Film", "year": 2001, "tmdbId": 5}),
      ("GET", "/api/v3/rootfolder"): lambda request: (200, [{"id": 1, "path": "/films"}, {"id": 2, "path": "/kids"}]),
      ("GET", "/api/v3/qualityprofile"): lambda request: (200, [{"id": 4, "name": "2160p"}])})
    with self.assertRaisesRegex(ValueError, r"there are 2 root folders \(/films, /kids\); name one"):
      arr.addMovie(session, 5)
    self.assertNotIn("/api/v3/movie", standIn.paths("POST"))

  def testHistoryAsksForTheDownloadInCapitalsAndKeepsOnlyTheEventType(self):
    records = [{"id": 1, "date": "2026-01-02", "eventType": "grabbed", "downloadId": "ABC"},
      {"id": 2, "date": "2026-01-01", "eventType": "downloadFolderImported", "downloadId": "ABC",
        "data": {"importedPath": "/library/a.mkv", "droppedPath": "/pending/a.mkv", "size": "9"}}]
    standIn, session = self.standIn("sonarr", {("GET", "/api/v3/history"): lambda request: (200, {"records": records})})
    rows = arr.history(session, downloadId="abc", eventType="downloadFolderImported")
    self.assertEqual([(row["id"], row["details"]) for row in rows],
      [(2, {"importedPath": "/library/a.mkv", "droppedPath": "/pending/a.mkv"})])
    self.assertEqual(standIn.requests[0]["query"]["downloadId"], "ABC")

  def testRemovingAnItemNotInTheQueueRemovesNothing(self):
    standIn, session = self.standIn("radarr", {("GET", "/api/v3/queue"): lambda request: (200, {"records": [
      {"id": 3, "title": "Film", "status": "downloading"}]})})
    with self.assertRaisesRegex(MediaError, "queue has no item 4"):
      arr.removeFromQueue(session, [3, 4], True, False)
    self.assertNotIn("/api/v3/queue/bulk", standIn.paths())

  def testProwlarrSearchLeavesOutDownloadLinksAndPutsTheMostSeededFirst(self):
    releases = [{"guid": "g1", "indexerId": 1, "title": "Few", "seeders": 1, "downloadUrl": "https://prowlarr/?apikey=secret"},
      {"guid": "g2", "indexerId": 1, "title": "Many", "seeders": 40, "magnetUrl": "magnet:?xt=urn:btih:x"}]
    standIn, session = self.standIn("prowlarr", {("GET", "/api/v1/search"): lambda request: (200, releases)})
    rows = arr.searchReleases(session, "film")
    self.assertEqual([row["title"] for row in rows], ["Many", "Few"])
    self.assertNotIn("apikey", repr(rows))

  def testALibraryCallOnProwlarrIsRefused(self):
    standIn, session = self.standIn("prowlarr", {})
    with self.assertRaisesRegex(ValueError, "this works on radarr or sonarr, not prowlarr"):
      arr.queue(session)


if __name__ == "__main__":
  unittest.main()
