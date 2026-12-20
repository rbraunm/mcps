import unittest

from mediaClient import qbittorrent
from mediaClient.api import MediaError
from standInMedia import StandInMedia

firstHash = "a" * 40
secondHash = "b" * 40


def torrent(hash, name):
  return {"hash": hash, "name": name, "category": "sonarr", "tags": "", "state": "stoppedUP", "progress": 1.0, "ratio": 2.01,
    "size": 100, "downloaded": 100, "uploaded": 201, "num_seeds": 0, "num_leechs": 0, "eta": 8640000, "added_on": 1700000000,
    "completion_on": 1700000600, "save_path": "/downloads", "content_path": f"/downloads/{name}", "tracker": "",
    "ratio_limit": -2, "seeding_time_limit": -2}


class QBittorrentTests(unittest.TestCase):
  def standIn(self, torrents=(), login="Ok.", preferences=None):
    self.torrents = {entry["hash"]: entry for entry in torrents}

    def listed(request):
      wanted = request["query"].get("hashes")
      chosen = [entry for entry in self.torrents.values() if wanted is None or entry["hash"] in wanted.split("|")]
      return 200, chosen

    def deleted(request):
      for value in request["body"]["hashes"].split("|"):
        self.torrents.pop(value, None)
      return 200, ""

    standIn = StandInMedia({("POST", "/api/v2/auth/login"): lambda request: (200, login),
      ("GET", "/api/v2/torrents/info"): listed, ("POST", "/api/v2/torrents/delete"): deleted,
      ("GET", "/api/v2/app/preferences"): lambda request: (200, preferences or {}),
      ("POST", "/api/v2/app/setPreferences"): lambda request: (200, "")})
    self.addCleanup(standIn.close)
    return standIn

  def session(self, standIn):
    return qbittorrent.openSession(standIn.url, "toshiro", "not-a-real-password")

  def testALoginThatIsNotOkIsRefused(self):
    with self.assertRaisesRegex(MediaError, r"qBittorrent refused the login \(Fails\.\)"):
      self.session(self.standIn(login="Fails."))

  def testTheLoginNamesQBittorrentsOwnPageAsItsReferer(self):
    standIn = self.standIn()
    self.session(standIn)
    login = standIn.requests[0]
    self.assertEqual((login["body"], login["headers"]["Referer"]),
      ({"username": "toshiro", "password": "not-a-real-password"}, standIn.url + "/"))

  def testDeleteWaitsUntilTheTorrentsAreGoneAndSaysWhetherTheirFilesWent(self):
    standIn = self.standIn([torrent(firstHash, "one"), torrent(secondHash, "two")])
    deleted = qbittorrent.deleteTorrents(self.session(standIn), [firstHash], True)
    self.assertEqual(deleted, [{"hash": firstHash, "name": "one", "filesDeleted": True}])
    self.assertEqual([request["body"] for request in standIn.requests if request["path"] == "/api/v2/torrents/delete"],
      [{"hashes": firstHash, "deleteFiles": "true"}])
    self.assertEqual(sorted(self.torrents), [secondHash])

  def testAnUnknownTorrentStopsTheWholeDeletion(self):
    standIn = self.standIn([torrent(firstHash, "one")])
    with self.assertRaisesRegex(MediaError, f"qBittorrent has no torrent {secondHash}"):
      qbittorrent.deleteTorrents(self.session(standIn), [firstHash, secondHash], True)
    self.assertNotIn("/api/v2/torrents/delete", standIn.paths())

  def testAHashThatIsNotFortyHexDigitsIsRefused(self):
    with self.assertRaisesRegex(ValueError, "40 hexadecimal digits; not abc"):
      qbittorrent.deleteTorrents(self.session(self.standIn()), ["abc"], False)

  def testPreferencesNeverIncludeAPassword(self):
    standIn = self.standIn(preferences={"max_ratio": 2, "web_ui_password": "x", "proxy_password": "y", "web_ui_port": 8080})
    self.assertEqual(qbittorrent.getPreferences(self.session(standIn)), {"max_ratio": 2, "web_ui_port": 8080})

  def testTheWebUIsAccessSettingsAreRefusedBeforeAnythingChanges(self):
    standIn = self.standIn(preferences={"bypass_local_auth": False, "max_ratio": 2})
    with self.assertRaisesRegex(ValueError, "bypass_local_auth decide who may use the Web UI"):
      qbittorrent.setPreferences(self.session(standIn), {"max_ratio": 3, "bypass_local_auth": True})
    self.assertNotIn("/api/v2/app/setPreferences", standIn.paths())

  def testARowGivesProgressAsAPercentAndNoETAWhenUnknown(self):
    row = qbittorrent.listTorrents(self.session(self.standIn([torrent(firstHash, "one")])))[0]
    self.assertEqual((row["progressPercent"], row["etaSeconds"], row["completedOn"]), (100.0, None, "2023-11-14T22:23:20+00:00"))


if __name__ == "__main__":
  unittest.main()
