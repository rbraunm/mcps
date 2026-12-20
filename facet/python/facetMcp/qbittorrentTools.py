"""facet's qBittorrent tools: the media server's torrents, through its Web API."""
from mcp.server.mcpserver.exceptions import ToolError

from facetClient import labSettings
from facetClient.secretStore import SecretStoreError
from mediaClient import qbittorrent
from mediaClient.api import MediaError

instructions = (
  f"The qbittorrent tools work on qBittorrent ({labSettings.services().qbittorrentURL}) through its Web API, logged in "
  f"with the account OpenBao holds at {labSettings.services().qbittorrentSecret}. Torrents are named by their 40-digit "
  "hash, which qbittorrentListTorrents gives. Deleting a torrent with deleteFiles removes what it downloaded from "
  "disk; check through Radarr or Sonarr that an imported torrent's content is in the library first.")


def withQBittorrent(work):
  try:
    return work(qbittorrent.openSession())
  except (MediaError, SecretStoreError, ValueError) as error:
    raise ToolError(str(error)) from error


def register(server):
  @server.tool()
  def qbittorrentListTorrents(filter: str = "all", category: str | None = None, tag: str | None = None,
      search: str | None = None) -> list[dict]:
    """Torrents with hash, name, category, tags, state, progress, ratio, sizes, seeds, peers, ETA, added and completed
    times, save and content paths, by category then name. filter is all, downloading, seeding, completed, stopped,
    running, active, inactive, stalled, stalled_uploading, stalled_downloading or errored; category "" means none; search
    matches part of the name."""
    return withQBittorrent(lambda session: qbittorrent.listTorrents(session, filter, category, tag, search))

  @server.tool()
  def qbittorrentTorrentDetails(hash: str) -> dict:
    """One torrent in full: its row, comment, seeding time, share limits, every file with its progress and priority, and
    its trackers with their status and message."""
    return withQBittorrent(lambda session: qbittorrent.torrentDetails(session, hash))

  @server.tool()
  def qbittorrentAddTorrents(urls: list[str], category: str | None = None, savePath: str | None = None,
      tags: list[str] | None = None, stopped: bool = False) -> dict:
    """Adds torrents from magnet links or torrent file URLs, optionally into an existing category, a save path and tags,
    and stopped instead of started."""
    return withQBittorrent(lambda session: qbittorrent.addTorrents(session, urls, category, savePath, tags, stopped))

  @server.tool()
  def qbittorrentDeleteTorrents(hashes: list[str], deleteFiles: bool) -> list[dict]:
    """Deletes torrents and waits until qBittorrent no longer lists them. deleteFiles true also deletes what they
    downloaded from disk. Every hash must name a torrent, or nothing is deleted."""
    return withQBittorrent(lambda session: qbittorrent.deleteTorrents(session, hashes, deleteFiles))

  @server.tool()
  def qbittorrentStopTorrents(hashes: list[str]) -> list[dict]:
    """Stops torrents (no downloading or seeding until started)."""
    return withQBittorrent(lambda session: qbittorrent.stopTorrents(session, hashes))

  @server.tool()
  def qbittorrentStartTorrents(hashes: list[str]) -> list[dict]:
    """Starts stopped torrents."""
    return withQBittorrent(lambda session: qbittorrent.startTorrents(session, hashes))

  @server.tool()
  def qbittorrentRecheckTorrents(hashes: list[str]) -> list[dict]:
    """Rechecks torrents' downloaded data against their hashes."""
    return withQBittorrent(lambda session: qbittorrent.recheckTorrents(session, hashes))

  @server.tool()
  def qbittorrentReannounceTorrents(hashes: list[str]) -> list[dict]:
    """Announces torrents to their trackers now, to find peers sooner."""
    return withQBittorrent(lambda session: qbittorrent.reannounceTorrents(session, hashes))

  @server.tool()
  def qbittorrentSetCategory(hashes: list[str], category: str) -> list[dict]:
    """Moves torrents into an existing category ("" for none); returns each one's category as read back."""
    return withQBittorrent(lambda session: qbittorrent.setCategory(session, hashes, category))

  @server.tool()
  def qbittorrentSetShareLimits(hashes: list[str], ratio: float, seedingMinutes: int, inactiveSeedingMinutes: int) -> list[dict]:
    """Sets torrents' share limits: each -2 for the global limit, -1 for none, or the limit itself."""
    return withQBittorrent(lambda session: qbittorrent.setShareLimits(session, hashes, ratio, seedingMinutes,
      inactiveSeedingMinutes))

  @server.tool()
  def qbittorrentListCategories() -> list[dict]:
    """Categories with their save paths."""
    return withQBittorrent(qbittorrent.listCategories)

  @server.tool()
  def qbittorrentCreateCategory(name: str, savePath: str = "") -> dict:
    """Creates a category, optionally with its own save path."""
    return withQBittorrent(lambda session: qbittorrent.createCategory(session, name, savePath))

  @server.tool()
  def qbittorrentTransferInfo() -> dict:
    """qBittorrent's version, connection status, current speeds, session and all-time totals, global ratio, free disk
    space, DHT nodes, listening port and network interface."""
    return withQBittorrent(qbittorrent.transferInfo)

  @server.tool()
  def qbittorrentGetPreferences(names: list[str] | None = None) -> dict:
    """qBittorrent's preferences (all, or the named ones), without any password."""
    return withQBittorrent(lambda session: qbittorrent.getPreferences(session, names))

  @server.tool()
  def qbittorrentSetPreferences(changes: dict) -> dict:
    """Changes preferences by name and returns them as read back. The Web UI's login and access settings (web_ui_*,
    bypass_*, passwords) are refused: a wrong value would lock every client out."""
    return withQBittorrent(lambda session: qbittorrent.setPreferences(session, changes))
