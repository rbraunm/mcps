"""facet's web tools: a page reduced to its meaningful text and links, and the raw bytes behind it to check that against."""
import logging
import os

from mcp.server.mcpserver.exceptions import ToolError

from facetClient.webPage import (PageError, checkedOutputPath, defaultSettleMilliseconds, defaultTimeoutSeconds,
  extractPage, fetchRendered, userAgent)

log = logging.getLogger("facetMcp.web")
instructions = (
  "The web tools read a page with a real Chromium browser, so pages that build themselves with scripts come back "
  "whole. fetchPage returns what the page actually says - headings, lists, tables, quotes and text, with its links "
  "collated and deduplicated - and is a fraction of the size of the page it came from. Nothing is summarized: the "
  "words are the page's own, so when the reduced text looks wrong or thin, fetchPageRaw writes the untouched HTML to "
  "a file to hold it against. Reach for fetchPageRaw when fetchPage returns little, when a figure matters enough to "
  "see in its original markup, or when a page needs searching rather than reading. Both keep two seconds between "
  "fetches of the same site as a courtesy; different sites never wait on each other, so fetching several sites at "
  "once costs nothing.")


def withPage(work):
  try:
    return work()
  except (PageError, ValueError, OSError) as error:
    raise ToolError(str(error)) from error


def register(server):
  @server.tool()
  def fetchPage(url: str, timeoutSeconds: int = defaultTimeoutSeconds,
      settleMilliseconds: int = defaultSettleMilliseconds, includeLinks: bool = True) -> dict:
    """A web page as text that carries its meaning, with the markup dropped. Headings keep their level, lists stay
    lists, table rows come back as cells separated by a pipe, and quotes and preformatted blocks keep their shape.
    Returns finalURL after redirects, status, contentType, the title, the text, the links as url and anchor text with
    duplicates removed, and rawBytes against textCharacters so the reduction is visible. settleMilliseconds waits
    after the document loads for late scripts; raise it for a page that comes back thin."""
    def work():
      page = fetchRendered(url, timeoutSeconds=timeoutSeconds, settleMilliseconds=settleMilliseconds)
      text, links, title = extractPage(page["html"], page["finalURL"])
      log.info("fetched %s: %d bytes to %d characters", page["finalURL"], len(page["html"]), len(text))
      answer = {
        "finalURL": page["finalURL"],
        "status": page["status"],
        "contentType": page["contentType"],
        "title": title,
        "text": text,
        "rawBytes": len(page["html"]),
        "textCharacters": len(text),
        "linkCount": len(links),
        "waitedSeconds": page["waitedSeconds"],
        "userAgent": userAgent(),
      }
      if includeLinks:
        answer["links"] = links
      return answer
    return withPage(work)

  @server.tool()
  def fetchPageRaw(url: str, outputPath: str, overwrite: bool = False,
      timeoutSeconds: int = defaultTimeoutSeconds, settleMilliseconds: int = defaultSettleMilliseconds,
      headCharacters: int = 500) -> dict:
    """The page's HTML as the browser rendered it, written to outputPath, for checking fetchPage's reduction or
    searching markup the reduction drops. outputPath is absolute and is not replaced unless overwrite is set. Returns
    the path, byte count, finalURL, status, contentType and the first headCharacters of the file, so the whole page
    never lands in the conversation; read or search the file for the rest."""
    def work():
      checkedOutputPath(outputPath, overwrite)
      page = fetchRendered(url, timeoutSeconds=timeoutSeconds, settleMilliseconds=settleMilliseconds)
      folder = os.path.dirname(outputPath)
      if folder:
        os.makedirs(folder, exist_ok=True)
      with open(outputPath, "w", encoding="utf-8", newline="") as handle:
        handle.write(page["html"])
      log.info("wrote %d bytes of %s to %s", len(page["html"]), page["finalURL"], outputPath)
      return {
        "outputPath": outputPath,
        "bytes": len(page["html"]),
        "finalURL": page["finalURL"],
        "status": page["status"],
        "contentType": page["contentType"],
        "head": page["html"][:max(0, headCharacters)],
        "waitedSeconds": page["waitedSeconds"],
        "userAgent": userAgent(),
      }
    return withPage(work)
