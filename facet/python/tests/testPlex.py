import unittest

from mediaClient import plex
from mediaClient.api import MediaError
from standInMedia import StandInMedia


class PlexTests(unittest.TestCase):
  def standIn(self, ordering="dvd"):
    self.ordering = ordering

    def showMetadata(request):
      entry = {"ratingKey": "10", "type": "show", "title": "Show", "year": 1990,
        "Guid": [{"id": "tvdb://7"}, {"id": "tmdb://8"}]}
      if self.ordering:
        entry["showOrdering"] = self.ordering
      return 200, {"MediaContainer": {"Metadata": [entry]}}

    def setPreference(request):
      self.ordering = request["query"]["showOrdering"]
      return 200, ""

    episodes = [{"ratingKey": "11", "parentIndex": 1, "index": 2, "title": "Second", "originallyAvailableAt": "1990-01-08",
      "viewCount": 1, "Media": [{"Part": [{"file": "/series/Show/S01E02.mkv"}]}]},
      {"ratingKey": "12", "parentIndex": 2, "index": 1, "title": "Third", "Media": []}]
    standIn = StandInMedia({("GET", "/library/metadata/10"): showMetadata,
      ("GET", "/library/metadata/10/allLeaves"): lambda request: (200, {"MediaContainer": {"Metadata": episodes}}),
      ("PUT", "/library/metadata/10/prefs"): setPreference,
      ("GET", "/library/metadata/20"): lambda request: (200, {"MediaContainer": {"Metadata": [{"ratingKey": "20",
        "type": "movie", "title": "Film"}]}}),
      ("GET", "/"): lambda request: (200, {"errors": ["unauthorised"]})})
    self.addCleanup(standIn.close)
    return standIn, plex.openSession(standIn.url, "not-a-real-token")

  def testShowEpisodesFollowPlexsNumberingWithTheFilesBehindThem(self):
    standIn, session = self.standIn()
    shown = plex.showEpisodes(session, "10")
    self.assertEqual((shown["ordering"], shown["ids"]), ("tvdbDVD", ["tvdb://7", "tmdb://8"]))
    self.assertEqual([(episode["season"], episode["episode"], episode["title"], episode["watched"], episode["files"])
      for episode in shown["episodes"]],
      [(1, 2, "Second", True, ["/series/Show/S01E02.mkv"]), (2, 1, "Third", False, [])])

  def testAShowWithoutItsOwnOrderingFollowsTheLibrary(self):
    standIn, session = self.standIn(ordering=None)
    self.assertEqual(plex.showEpisodes(session, "10")["ordering"], "libraryDefault")

  def testSettingTheOrderingSendsPlexsOwnNameAndIsReadBack(self):
    standIn, session = self.standIn()
    self.assertEqual(plex.setShowOrdering(session, "10", "tmdbAiring")["ordering"], "tmdbAiring")
    self.assertEqual([request["query"] for request in standIn.requests if request["method"] == "PUT"],
      [{"showOrdering": "tmdbAiring"}])

  def testANamedGroupOrderingIsSentAsItsOwnID(self):
    standIn, session = self.standIn()
    plex.setShowOrdering(session, "10", "tmdbGroup-6ad148cdd29c8c04fae9b834")
    self.assertEqual([request["query"] for request in standIn.requests if request["method"] == "PUT"],
      [{"showOrdering": "tmdbGroup-6ad148cdd29c8c04fae9b834"}])

  def testAnUnknownOrderingIsRefusedBeforeAsking(self):
    standIn, session = self.standIn()
    with self.assertRaisesRegex(ValueError, "ordering is one of libraryDefault, tmdbAiring"):
      plex.setShowOrdering(session, "10", "dvd")
    self.assertEqual(standIn.requests, [])

  def testEpisodesOfAFilmAreRefused(self):
    standIn, session = self.standIn()
    with self.assertRaisesRegex(MediaError, "Plex item 20 is not a show"):
      plex.showEpisodes(session, "20")

  def testAnAnswerWithoutAMediaContainerIsAnError(self):
    standIn, session = self.standIn()
    with self.assertRaisesRegex(MediaError, "Plex answered without a MediaContainer"):
      plex.serverStatus(session)


if __name__ == "__main__":
  unittest.main()
