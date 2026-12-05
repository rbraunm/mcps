"""A web page reduced to what carries meaning: headings, lists, tables, quotes and text, with its links collated.

Structure is kept where it says something (a heading is a heading, a list is a list) and dropped where it is only
markup. Nothing is summarized: the text is the page's own words, so the raw route can be held against it."""
import os
import re
import threading
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

# Chrome-class, so sites serve what they would serve a browser, with a token that says plainly what is asking.
defaultUserAgent = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
  "Chrome/141.0.0.0 Safari/537.36 facetFetch/1.0")
userAgentVariable = "FACET_FETCH_USER_AGENT"
defaultTimeoutSeconds = 45
defaultSettleMilliseconds = 400
settleRange = (0, 15000)
timeoutRange = (5, 180)
# Courtesy to one site, not to the web: two hosts never wait on each other. Measured over 981 fetches across 288
# hosts, two seconds a host would have cost four minutes in two months, because most close pairs are to different
# sites.
defaultHostIntervalSeconds = 2.0
hostIntervalVariable = "FACET_FETCH_HOST_INTERVAL_SECONDS"
registryLock = threading.Lock()
hostLocks = {}
nextHitByHost = {}

# Chrome, furniture and anything that is not the page's content.
droppedElements = frozenset({"script", "style", "noscript", "template", "svg", "canvas", "iframe", "object", "embed",
  "nav", "footer", "header", "aside", "form", "button", "select", "textarea", "dialog", "figcaption", "label"})
voidElements = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
  "source", "track", "wbr"})
headingLevels = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
blockElements = frozenset({"address", "article", "blockquote", "div", "dd", "dl", "dt", "figure", "main", "ol", "p",
  "pre", "section", "table", "tbody", "thead", "tfoot", "ul"}) | set(headingLevels)
# The same furniture as droppedElements, for pages that build it out of divs and say so with ARIA instead.
droppedRoles = frozenset({"navigation", "banner", "contentinfo", "complementary", "dialog", "alertdialog", "search",
  "menu", "menubar", "menubar", "toolbar", "tablist", "alert", "status", "presentation"})
hiddenStyle = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.IGNORECASE)
collapsibleSpace = re.compile(r"[ \t\r\f\v]+")
blankRun = re.compile(r"\n{3,}")


class PageError(Exception):
  pass


class PageExtractor(HTMLParser):
  """Walks the document once, emitting one line per block and collecting every link it passes."""

  def __init__(self, baseURL):
    super().__init__(convert_charrefs=True)
    self.baseURL = baseURL
    self.lines = []
    self.fragments = []
    self.linePrefix = ""
    self.dropStack = []
    self.preDepth = 0
    self.listStack = []
    self.cells = None
    self.links = {}
    self.anchorText = None
    self.currentHref = None
    self.titleText = []
    self.inTitle = False

  def flush(self):
    text = "".join(self.fragments)
    if not self.preDepth:
      text = collapsibleSpace.sub(" ", text.replace("\n", " ")).strip()
    self.fragments = []
    prefix, self.linePrefix = self.linePrefix, ""
    if text:
      self.lines.append(prefix + text)

  def handle_starttag(self, tag, attrs):
    attributes = dict(attrs)
    if self.dropStack:
      if tag not in voidElements:
        self.dropStack.append(tag)
      return
    if (tag in droppedElements or "hidden" in attributes
        or (attributes.get("aria-hidden") or "").lower() == "true"
        or (attributes.get("role") or "").strip().lower() in droppedRoles
        or hiddenStyle.search(attributes.get("style") or "")):
      if tag not in voidElements:
        self.dropStack.append(tag)
      return
    if tag == "title":
      self.inTitle = True
      return
    if tag == "br":
      self.flush()
      return
    if tag == "hr":
      self.flush()
      self.lines.append("---")
      return
    if tag == "img":
      description = (attributes.get("alt") or "").strip()
      if description:
        self.fragments.append(f"[image: {description}]")
      return
    if tag == "a":
      self.anchorText = []
      href = (attributes.get("href") or "").strip()
      if href and not href.startswith("#") and not href.lower().startswith("javascript:"):
        self.currentHref = urljoin(self.baseURL, href)
      else:
        self.currentHref = None
      return
    if tag in ("ul", "ol"):
      self.flush()
      self.listStack.append([tag, 0])
      return
    if tag == "li":
      self.flush()
      if self.listStack and self.listStack[-1][0] == "ol":
        self.listStack[-1][1] += 1
        self.linePrefix = "  " * (len(self.listStack) - 1) + f"{self.listStack[-1][1]}. "
      else:
        self.linePrefix = "  " * max(0, len(self.listStack) - 1) + "- "
      return
    if tag in ("td", "th", "tr"):
      if tag == "tr":
        self.flush()
        self.cells = []
      else:
        self.flush()
      return
    if tag == "blockquote":
      self.flush()
      self.linePrefix = "> "
      return
    if tag == "pre":
      self.flush()
      self.preDepth += 1
      return
    if tag in headingLevels:
      self.flush()
      self.linePrefix = "#" * headingLevels[tag] + " "
      return
    if tag in blockElements:
      self.flush()

  def handle_endtag(self, tag):
    if self.dropStack:
      if tag in self.dropStack:
        del self.dropStack[len(self.dropStack) - 1 - self.dropStack[::-1].index(tag):]
      return
    if tag == "title":
      self.inTitle = False
      return
    if tag == "a":
      text = collapsibleSpace.sub(" ", "".join(self.anchorText or [])).strip()
      if getattr(self, "currentHref", None):
        self.links.setdefault(self.currentHref, text)
        if text and not self.links[self.currentHref]:
          self.links[self.currentHref] = text
      self.anchorText = None
      self.currentHref = None
      return
    if tag in ("td", "th"):
      cell = collapsibleSpace.sub(" ", "".join(self.fragments)).strip()
      self.fragments = []
      if self.cells is not None:
        self.cells.append(cell)
      elif cell:
        self.lines.append(cell)
      return
    if tag == "tr":
      cells = [cell for cell in (self.cells or []) if cell]
      self.cells = None
      if cells:
        self.lines.append(" | ".join(cells))
      return
    if tag in ("ul", "ol"):
      self.flush()
      if self.listStack:
        self.listStack.pop()
      return
    if tag == "pre":
      self.flush()
      self.preDepth = max(0, self.preDepth - 1)
      return
    if tag in blockElements or tag in ("li", "blockquote"):
      self.flush()

  def handle_data(self, data):
    if self.dropStack:
      return
    if self.inTitle:
      self.titleText.append(data)
      return
    self.fragments.append(data)
    if self.anchorText is not None:
      self.anchorText.append(data)

  def finish(self):
    self.flush()
    text = blankRun.sub("\n\n", "\n".join(self.lines)).strip()
    links = [{"url": url, "text": anchor} for url, anchor in self.links.items()]
    return text, links, collapsibleSpace.sub(" ", "".join(self.titleText)).strip()


def extractPage(documentHTML, baseURL):
  """The page's text, its deduplicated links and its title. Pure: give it a string, get the same answer every time."""
  if not isinstance(documentHTML, str):
    raise PageError(f"the document must be text, got {type(documentHTML).__name__}")
  extractor = PageExtractor(baseURL)
  extractor.feed(documentHTML)
  extractor.close()
  return extractor.finish()


def checkedURL(url):
  parts = urlsplit(url)
  if parts.scheme not in ("http", "https") or not parts.netloc:
    raise PageError(f"url is an http or https address, got {url!r}")
  return url


def checkedOutputPath(outputPath, overwrite):
  if not os.path.isabs(outputPath):
    raise PageError(f"outputPath is an absolute path, got {outputPath}")
  if os.path.exists(outputPath) and not overwrite:
    raise PageError(f"{outputPath} exists; pass overwrite to replace it")
  return outputPath


def userAgent():
  return os.environ.get(userAgentVariable) or defaultUserAgent


def hostInterval():
  setting = os.environ.get(hostIntervalVariable)
  if setting is None or setting == "":
    return defaultHostIntervalSeconds
  try:
    interval = float(setting)
  except ValueError:
    raise PageError(f"{hostIntervalVariable} is a number of seconds, got {setting!r}") from None
  if interval < 0:
    raise PageError(f"{hostIntervalVariable} cannot be negative, got {setting!r}")
  return interval


class HostCooldown:
  """One site at a time, with the cooldown starting when the page is actually hit rather than when the fetch is
  asked for, so the browser's own start-up never counts toward it. Two hits of a host are never closer together than
  the interval; two different hosts never wait on each other at all.

  Entering gives the seconds waited. The host's lock is held for the whole fetch, so a second request for the same
  host queues behind the first instead of racing it."""

  def __init__(self, host, now=time.monotonic, sleep=time.sleep):
    self.host = host
    self.now = now
    self.sleep = sleep
    self.interval = hostInterval()
    self.lock = None

  def __enter__(self):
    if not self.interval or not self.host:
      return 0.0
    with registryLock:
      self.lock = hostLocks.setdefault(self.host, threading.Lock())
    self.lock.acquire()
    waited = max(0.0, nextHitByHost.get(self.host, 0.0) - self.now())
    if waited:
      self.sleep(waited)
    return waited

  def __exit__(self, kind, value, traceback):
    if self.lock is None:
      return False
    nextHitByHost[self.host] = self.now() + self.interval
    self.lock.release()
    self.lock = None
    return False


def checkedRange(name, value, bounds):
  low, high = bounds
  if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
    raise PageError(f"{name} is a whole number from {low} to {high}, got {value!r}")
  return value


def fetchRendered(url, timeoutSeconds=defaultTimeoutSeconds, settleMilliseconds=defaultSettleMilliseconds):
  """The page as a real browser leaves it, after its scripts have run. Returns the final URL, status and HTML."""
  checkedURL(url)
  checkedRange("timeoutSeconds", timeoutSeconds, timeoutRange)
  checkedRange("settleMilliseconds", settleMilliseconds, settleRange)
  try:
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright
  except ImportError as error:
    raise PageError("playwright is not installed in facet's environment; "
      "run 'pip install playwright' then 'playwright install chromium'") from error
  try:
    with sync_playwright() as playwright:
      browser = playwright.chromium.launch(headless=True)
      try:
        context = browser.new_context(user_agent=userAgent())
        page = context.new_page()
        # The cooldown opens only once the page has been hit, so it measures the gap between hits on the site.
        with HostCooldown((urlsplit(url).hostname or "").lower()) as waited:
          response = page.goto(url, wait_until="domcontentloaded", timeout=timeoutSeconds * 1000)
          if settleMilliseconds:
            page.wait_for_timeout(settleMilliseconds)
          return {
            "finalURL": page.url,
            "status": response.status if response is not None else None,
            "contentType": (response.header_value("content-type") if response is not None else None) or "",
            "html": page.content(),
            "waitedSeconds": round(waited, 2),
          }
      finally:
        browser.close()
  except BrowserError as error:
    raise PageError(f"{url} could not be loaded: {str(error).splitlines()[0]}") from error
