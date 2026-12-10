import os
import tempfile
import unittest

from facetClient import webPage
from facetClient.webPage import (PageError, checkedOutputPath, checkedRange, checkedURL, extractPage, HostCooldown,
  hostInterval, userAgent)

baseURL = "https://example.test/db/item/22899"


def textOf(documentHTML, base=baseURL):
  return extractPage(documentHTML, base)[0]


def linksOf(documentHTML, base=baseURL):
  return extractPage(documentHTML, base)[1]


def titleOf(documentHTML, base=baseURL):
  return extractPage(documentHTML, base)[2]


class StructureSurvives(unittest.TestCase):
  def testHeadingsKeepTheirLevel(self):
    self.assertEqual(textOf("<h1>Item</h1><h3>Drops</h3>"), "# Item\n### Drops")

  def testUnorderedListsStayLists(self):
    self.assertEqual(textOf("<ul><li>Stonebrunt</li><li>Paineel</li></ul>"), "- Stonebrunt\n- Paineel")

  def testOrderedListsAreNumbered(self):
    self.assertEqual(textOf("<ol><li>first</li><li>second</li></ol>"), "1. first\n2. second")

  def testNestedListsAreIndented(self):
    self.assertEqual(textOf("<ul><li>zones<ul><li>Stonebrunt</li></ul></li></ul>"), "- zones\n  - Stonebrunt")

  def testTableRowsBecomeCellsSeparatedByAPipe(self):
    self.assertEqual(textOf("<table><tr><th>WT</th><th>Size</th></tr><tr><td>1.2</td><td>SMALL</td></tr></table>"),
      "WT | Size\n1.2 | SMALL")

  def testEmptyCellsAreDroppedFromARow(self):
    self.assertEqual(textOf("<table><tr><td>Tribute</td><td></td><td>4</td></tr></table>"), "Tribute | 4")

  def testBlockquotesAreMarked(self):
    self.assertEqual(textOf("<blockquote>Ghostback's Fang</blockquote>"), "> Ghostback's Fang")

  def testHorizontalRuleBecomesASeparator(self):
    self.assertEqual(textOf("<p>a</p><hr><p>b</p>"), "a\n---\nb")

  def testPreformattedTextKeepsItsLineBreaks(self):
    self.assertEqual(textOf("<pre>one\ntwo</pre>"), "one\ntwo")

  def testInlineEmphasisIsNotMarkedUp(self):
    self.assertEqual(textOf("<p>a <strong>bold</strong> and <em>italic</em> word</p>"), "a bold and italic word")

  def testBreakStartsANewLine(self):
    self.assertEqual(textOf("<p>first<br>second</p>"), "first\nsecond")

  def testImageAltTextIsKeptAndTheImageIsNot(self):
    self.assertEqual(textOf("<p><img src='x.png' alt='Gorilla Fang'></p>"), "[image: Gorilla Fang]")

  def testRunsOfWhitespaceCollapse(self):
    self.assertEqual(textOf("<p>a   \n  b</p>"), "a b")

  def testTheDocumentTitleIsCapturedAndKeptOutOfTheText(self):
    text, _, title = extractPage("<head><title>Gigantic Gorilla Fang</title></head><body><p>keep</p></body>", baseURL)
    self.assertEqual(title, "Gigantic Gorilla Fang")
    self.assertEqual(text, "keep")

  def testAPageWithNoTitleGivesAnEmptyOne(self):
    self.assertEqual(titleOf("<p>keep</p>"), "")

  def testEntitiesAreDecoded(self):
    self.assertEqual(textOf("<p>3&nbsp;pp &amp; 6 gp</p>").replace("\u00a0", " "), "3 pp & 6 gp")


class FurnitureIsDropped(unittest.TestCase):
  def testScriptAndStyleContentNeverAppears(self):
    self.assertEqual(textOf("<p>keep</p><script>var drop = 1;</script><style>.drop{color:red}</style>"), "keep")

  def testNavigationHeaderFooterAndAsideAreDropped(self):
    document = "<nav>Home Database Wiki</nav><header>Login</header><p>keep</p><aside>ads</aside><footer>legal</footer>"
    self.assertEqual(textOf(document), "keep")

  def testNestedContentInsideADroppedElementIsAlsoDropped(self):
    self.assertEqual(textOf("<nav><ul><li>Home</li></ul></nav><p>keep</p>"), "keep")

  def testTheHiddenAttributeDropsAnElement(self):
    self.assertEqual(textOf("<div hidden>secret</div><p>keep</p>"), "keep")

  def testInlineDisplayNoneDropsAnElement(self):
    self.assertEqual(textOf("<div style='display: none'>secret</div><p>keep</p>"), "keep")

  def testAriaHiddenDropsAnElement(self):
    self.assertEqual(textOf("<div aria-hidden='true'>close</div><p>keep</p>"), "keep")

  def testADivWithANavigationRoleIsDropped(self):
    self.assertEqual(textOf("<div role='navigation'>Home Database</div><p>keep</p>"), "keep")

  def testADivWithADialogRoleIsDropped(self):
    self.assertEqual(textOf("<div role='dialog'>Are you sure?</div><p>keep</p>"), "keep")

  def testAnOrdinaryRoleIsNotDropped(self):
    self.assertEqual(textOf("<div role='main'>keep</div>"), "keep")

  def testContentAfterADroppedElementClosesIsKept(self):
    self.assertEqual(textOf("<div><nav>drop</nav><p>keep</p></div>"), "keep")


class LinksAreCollated(unittest.TestCase):
  def testRelativeLinksAreResolvedAgainstThePage(self):
    self.assertEqual(linksOf("<a href='/db/npc/1'>Old Ghostback</a>"),
      [{"url": "https://example.test/db/npc/1", "text": "Old Ghostback"}])

  def testDuplicateURLsAppearOnce(self):
    links = linksOf("<a href='/a'>first</a><a href='/a'>again</a><a href='/b'>other</a>")
    self.assertEqual([link["url"] for link in links], ["https://example.test/a", "https://example.test/b"])

  def testTheFirstAnchorTextIsKeptForADuplicate(self):
    self.assertEqual(linksOf("<a href='/a'>first</a><a href='/a'>second</a>")[0]["text"], "first")

  def testSamePageAnchorsAreNotLinks(self):
    self.assertEqual(linksOf("<a href='#comments'>Comments</a>"), [])

  def testJavascriptHrefsAreNotLinks(self):
    self.assertEqual(linksOf("<a href='javascript:void(0)'>Hide</a>"), [])

  def testAnchorTextStillAppearsInTheText(self):
    self.assertEqual(textOf("<p>Dropped by <a href='/db/npc/1'>Old Ghostback</a></p>"), "Dropped by Old Ghostback")

  def testLinksInsideDroppedFurnitureAreNotCollected(self):
    self.assertEqual(linksOf("<nav><a href='/home'>Home</a></nav><a href='/keep'>Keep</a>"),
      [{"url": "https://example.test/keep", "text": "Keep"}])


class ArgumentsAreChecked(unittest.TestCase):
  def testANonHTTPURLIsRefused(self):
    with self.assertRaises(PageError) as raised:
      checkedURL("file:///c:/secret.txt")
    self.assertIn("http or https", str(raised.exception))

  def testAURLWithoutAHostIsRefused(self):
    with self.assertRaises(PageError):
      checkedURL("https://")

  def testAnOrdinaryURLPasses(self):
    self.assertEqual(checkedURL(baseURL), baseURL)

  def testARelativeOutputPathIsRefused(self):
    with self.assertRaises(PageError) as raised:
      checkedOutputPath("page.html", False)
    self.assertIn("absolute", str(raised.exception))

  def testAnExistingFileIsNotReplacedWithoutOverwrite(self):
    with tempfile.TemporaryDirectory() as folder:
      path = os.path.join(folder, "page.html")
      with open(path, "w", encoding="utf-8") as handle:
        handle.write("old")
      with self.assertRaises(PageError) as raised:
        checkedOutputPath(path, False)
      self.assertIn("exists", str(raised.exception))
      self.assertEqual(checkedOutputPath(path, True), path)

  def testAValueOutsideItsRangeIsRefused(self):
    with self.assertRaises(PageError) as raised:
      checkedRange("timeoutSeconds", 600, (5, 180))
    self.assertIn("from 5 to 180", str(raised.exception))

  def testABooleanIsNotAWholeNumber(self):
    with self.assertRaises(PageError):
      checkedRange("settleMilliseconds", True, (0, 15000))

  def testAValueInsideItsRangeIsReturned(self):
    self.assertEqual(checkedRange("timeoutSeconds", 45, (5, 180)), 45)

  def testTheDocumentMustBeText(self):
    with self.assertRaises(PageError) as raised:
      extractPage(b"<p>bytes</p>", baseURL)
    self.assertIn("must be text", str(raised.exception))


class UserAgentIsConfigurable(unittest.TestCase):
  def setUp(self):
    self.previous = os.environ.pop("FACET_FETCH_USER_AGENT", None)
    self.addCleanup(lambda: os.environ.__setitem__("FACET_FETCH_USER_AGENT", self.previous)
      if self.previous is not None else os.environ.pop("FACET_FETCH_USER_AGENT", None))

  def testTheDefaultSaysChromeAndSaysWhatIsAsking(self):
    agent = userAgent()
    self.assertIn("Chrome/", agent)
    self.assertIn("facetFetch/", agent)

  def testTheEnvironmentOverridesIt(self):
    os.environ["FACET_FETCH_USER_AGENT"] = "somethingElse/2.0"
    self.assertEqual(userAgent(), "somethingElse/2.0")


class WholePages(unittest.TestCase):
  def testAnItemPageReducesToItsContent(self):
    document = """<html><head><title>Gigantic Gorilla Fang</title>
      <script>window.data={}</script><style>body{margin:0}</style></head>
      <body><nav><a href="/">Home</a><a href="/db">Database</a></nav>
      <h1>Gigantic Gorilla Fang</h1>
      <table><tr><td>WT:</td><td>1.2</td></tr><tr><td>Class:</td><td>ALL</td></tr></table>
      <h2>Drops</h2><ul><li><a href="/db/npc/9">Old Ghostback</a></li></ul>
      <footer>Allakhazam</footer></body></html>"""
    text, links, title = extractPage(document, baseURL)
    self.assertEqual(title, "Gigantic Gorilla Fang")
    self.assertEqual(text, "# Gigantic Gorilla Fang\nWT: | 1.2\nClass: | ALL\n## Drops\n- Old Ghostback")
    self.assertEqual(links, [{"url": "https://example.test/db/npc/9", "text": "Old Ghostback"}])
    self.assertLess(len(text), len(document) // 3)


class FakeClock:
  """A clock the test moves by hand, and a sleep that moves it."""

  def __init__(self):
    self.moment = 1000.0
    self.slept = []

  def now(self):
    return self.moment

  def sleep(self, seconds):
    self.slept.append(round(seconds, 3))
    self.moment += seconds


class OneSiteAtATime(unittest.TestCase):
  """The cooldown opens when the page is hit, not when the fetch is asked for."""

  def setUp(self):
    webPage.nextHitByHost.clear()
    webPage.hostLocks.clear()
    self.addCleanup(webPage.nextHitByHost.clear)
    self.addCleanup(webPage.hostLocks.clear)
    self.previous = os.environ.pop("FACET_FETCH_HOST_INTERVAL_SECONDS", None)
    self.addCleanup(lambda: os.environ.__setitem__("FACET_FETCH_HOST_INTERVAL_SECONDS", self.previous)
      if self.previous is not None else os.environ.pop("FACET_FETCH_HOST_INTERVAL_SECONDS", None))
    self.clock = FakeClock()

  def hit(self, host, takingSeconds=0.0):
    """One fetch of a host, which takes takingSeconds on the wire. Returns the seconds it waited first."""
    with HostCooldown(host, now=self.clock.now, sleep=self.clock.sleep) as waited:
      self.clock.moment += takingSeconds
    return waited

  def testTheFirstHitOfAHostGoesStraightThrough(self):
    self.assertEqual(self.hit("example.test"), 0.0)
    self.assertEqual(self.clock.slept, [])

  def testTheCooldownOnlyStartsAfterThatFirstHit(self):
    self.hit("example.test")
    self.assertEqual(webPage.nextHitByHost["example.test"], self.clock.moment + 2.0)

  def testASecondHitWaitsOutTheCooldown(self):
    self.hit("example.test")
    self.assertEqual(self.hit("example.test"), 2.0)
    self.assertEqual(self.clock.slept, [2.0])

  def testTheBrowsersOwnStartupDoesNotCountTowardTheCooldown(self):
    self.hit("example.test", takingSeconds=4.5)
    self.assertEqual(self.hit("example.test"), 2.0)

  def testASlowFetchStillLeavesAFullCooldownBehindIt(self):
    self.hit("example.test", takingSeconds=30.0)
    self.assertEqual(webPage.nextHitByHost["example.test"], self.clock.moment + 2.0)

  def testWaitingTimeBetweenHitsCountsTowardTheCooldown(self):
    self.hit("example.test")
    self.clock.moment += 1.5
    self.assertAlmostEqual(self.hit("example.test"), 0.5)

  def testNoWaitOnceTheCooldownHasExpired(self):
    self.hit("example.test")
    self.clock.moment += 10.0
    self.assertEqual(self.hit("example.test"), 0.0)

  def testADifferentHostNeverWaits(self):
    self.hit("example.test")
    self.assertEqual(self.hit("other.test"), 0.0)
    self.assertEqual(self.hit("third.test"), 0.0)
    self.assertEqual(self.clock.slept, [])

  def testThreeInARowEachPayTheFullCooldown(self):
    self.assertEqual([self.hit("example.test") for _ in range(3)], [0.0, 2.0, 2.0])

  def testTheCooldownIsLeftBehindEvenWhenTheFetchFails(self):
    try:
      with HostCooldown("example.test", now=self.clock.now, sleep=self.clock.sleep):
        raise RuntimeError("the page did not load")
    except RuntimeError:
      pass
    self.assertEqual(self.hit("example.test"), 2.0)

  def testTheIntervalIsConfigurable(self):
    os.environ["FACET_FETCH_HOST_INTERVAL_SECONDS"] = "5"
    self.hit("example.test")
    self.assertEqual(self.hit("example.test"), 5.0)

  def testZeroTurnsTheCooldownOff(self):
    os.environ["FACET_FETCH_HOST_INTERVAL_SECONDS"] = "0"
    self.hit("example.test")
    self.assertEqual(self.hit("example.test"), 0.0)

  def testAnEmptyHostIsNotThrottled(self):
    self.assertEqual(self.hit(""), 0.0)
    self.assertEqual(self.hit(""), 0.0)

  def testANonsenseIntervalIsRefused(self):
    os.environ["FACET_FETCH_HOST_INTERVAL_SECONDS"] = "soon"
    with self.assertRaises(PageError) as raised:
      hostInterval()
    self.assertIn("number of seconds", str(raised.exception))

  def testANegativeIntervalIsRefused(self):
    os.environ["FACET_FETCH_HOST_INTERVAL_SECONDS"] = "-1"
    with self.assertRaises(PageError):
      hostInterval()

  def testTheDefaultIsTwoSeconds(self):
    self.assertEqual(hostInterval(), 2.0)


if __name__ == "__main__":
  unittest.main()
