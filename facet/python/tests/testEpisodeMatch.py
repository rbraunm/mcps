import unittest

from mediaClient import episodeMatch


def episode(season, number, title, summary):
  return {"season": season, "episode": number, "title": title, "summary": summary}


def video(path, subtitles, frames=()):
  return {"path": path, "subtitles": subtitles, "frames": [[0, frame] for frame in frames]}


class TestAssign(unittest.TestCase):
  def testTheBestTotalWinsOverEachFilesGreedyPick(self):
    scores = {0: {0: 0.9, 1: 0.8}, 1: {0: 0.85, 1: 0.1}}
    self.assertEqual(episodeMatch.assign(scores, 2, 2), {0: 1, 1: 0})

  def testMoreFilesThanEpisodesIsRefused(self):
    with self.assertRaises(ValueError):
      episodeMatch.assign({}, 3, 2)


class TestTitleSaid(unittest.TestCase):
  def testATitleSaidInTheBodyCounts(self):
    self.assertTrue(episodeMatch.titleSaid("Smack in the Middle", "word " * 50 + "smack in the middle " + "word " * 50))

  def testATitleSaidOnlyInTheClosingTeaserDoesNot(self):
    self.assertFalse(episodeMatch.titleSaid("Smack in the Middle", "word " * 100 + "smack in the middle"))


class TestFileNumber(unittest.TestCase):
  def testBothNamingStylesAreRead(self):
    self.assertEqual(episodeMatch.fileNumber("/a/Show.S02E07.720p.mkv"), (2, 7))
    self.assertEqual(episodeMatch.fileNumber("/a/Show - 3x11 - Title.avi"), (3, 11))
    self.assertIsNone(episodeMatch.fileNumber("/a/Episode Title.mkv"))


class TestIdentify(unittest.TestCase):
  def testFilesNamedInAnotherOrderAreMatchedByWhatTheySay(self):
    episodes = [episode(1, 1, "Factory of Fear", "The crew investigates an abandoned glove factory in Ohio."),
      episode(1, 2, "Possession in Pilot Rock", "A family in Pilot Rock, Oregon reports a demonic presence in their barn.")]
    files = [video("/a/Show.S01E01.mkv", "this barn in pilot rock oregon the family heard the demonic voice again"),
      video("/a/Show.S01E02.mkv", "the old glove factory in ohio has been abandoned since the fire")]
    results = episodeMatch.identify(files, episodes, {})
    self.assertEqual([(result["episode"]["episode"], result["fileNameAgrees"], result["basis"]) for result in results],
      [(2, False, "subtitles"), (1, False, "subtitles")])

  def testANotedBarNameSaidInTheFileDecidesBetweenVagueSummaries(self):
    episodes = [{**episode(3, 3, "Bro's Got to Geaux!", "Jon schools the owner of a beat-up college bar."), "notes": ["Bourbon Street Bar"]},
      {**episode(9, 27, "Bar Guy", "Jon heads to rescue a family bar that is off the mark."), "notes": ["Daiquiri Shack"]}]
    files = [video("/a/x.mkv", "welcome to the bourbon street bar where the owner keeps losing money on the bar"),
      video("/a/y.mkv", "the daiquiri shack is losing money and the family bar needs help")]
    results = episodeMatch.identify(files, episodes, {})
    self.assertEqual([result["episode"]["episode"] for result in results], [3, 27])

  def testFramesDecideWhereThereAreNoSubtitles(self):
    episodes = [episode(1, 1, "One", "first"), episode(1, 2, "Two", "second")]
    files = [video("/a/x.mkv", None, ["00ff00ff00ff00ff"]), video("/a/y.mkv", None, ["ffffffff00000000"])]
    results = episodeMatch.identify(files, episodes, {0: "ffffffff00000001", 1: "00ff00ff00ff00fe"})
    self.assertEqual([(result["episode"]["episode"], result["basis"], result["visualScore"]) for result in results],
      [(2, "frames", 0.95), (1, "frames", 0.95)])


if __name__ == "__main__":
  unittest.main()
