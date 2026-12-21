"""facet's Plex tools: the media server's libraries, shows and playback, through Plex's API."""
import pathlib

from mcp.server.mcpserver.exceptions import ToolError

from facetClient import labSettings
from facetClient.secretStore import SecretStoreError
from mediaClient import plex
from mediaClient.api import MediaError

instructions = (
  f"The plex tools work on Plex Media Server ({labSettings.services().plexURL}) with the server owner's token OpenBao "
  f"holds at {labSettings.services().plexSecret}. Items are named by their ratingKey, which plexSearch gives. "
  "plexShowEpisodes is how Plex numbers a show's episodes, which can differ from Sonarr's; files imported for a show "
  "are numbered the way Plex shows it.")


def withPlex(work):
  try:
    return work(plex.openSession())
  except (MediaError, SecretStoreError, ValueError) as error:
    raise ToolError(str(error)) from error


def register(server):
  @server.tool()
  def plexServerStatus() -> dict:
    """Plex's name, version, platform, whether it is signed in to Plex, transcode sessions, and running activities
    (scans, refreshes) with their progress."""
    return withPlex(plex.serverStatus)

  @server.tool()
  def plexListLibraries() -> list[dict]:
    """Libraries with key, title, type, agent, scanner, folders, item count, whether a scan is running, and the last
    scan."""
    return withPlex(plex.listLibraries)

  @server.tool()
  def plexSearch(query: str, limit: int = 30) -> list[dict]:
    """Films, shows, seasons and episodes matching query: ratingKey, type, title, year, library, and for an episode its
    show, season and number."""
    return withPlex(lambda session: plex.search(session, query, limit))

  @server.tool()
  def plexRecentlyAdded(libraryKey: str | None = None, limit: int = 30) -> list[dict]:
    """What was added most recently, across libraries or in one."""
    return withPlex(lambda session: plex.recentlyAdded(session, libraryKey, limit))

  @server.tool()
  def plexShowEpisodes(ratingKey: str) -> dict:
    """A show's episodes as Plex numbers them (its ordering: libraryDefault, tmdbAiring, tvdbAired, tvdbDVD or
    tvdbAbsolute), each with its season, number, title, air date, whether watched, and the files behind it; plus the
    show's TMDB, TVDB and IMDb IDs."""
    return withPlex(lambda session: plex.showEpisodes(session, ratingKey))

  @server.tool()
  def plexSetShowOrdering(ratingKey: str, ordering: str) -> dict:
    """Sets the episode order Plex shows a show in: libraryDefault, tmdbAiring, tvdbAired, tvdbDVD, tvdbAbsolute, or
    another ordering id plexEpisodeOrderings lists for the show (tmdbGroup-..., plexDvd); read back. Refresh the show's
    metadata afterwards for its episodes to follow."""
    return withPlex(lambda session: plex.setShowOrdering(session, ratingKey, ordering))

  @server.tool()
  def plexEditEpisode(ratingKey: str, title: str | None = None, summary: str | None = None, aired: str | None = None,
      picturePath: str | None = None) -> dict:
    """Gives an episode its own title, summary, air date (YYYY-MM-DD) and picture (a JPEG or PNG file on this
    workstation), locked so a refresh keeps them; read back. For an episode Plex's list has no entry for, such as a
    special numbered by hand, which Plex would otherwise call "Episode 1"."""
    def edit(session):
      picture = pathlib.Path(picturePath).read_bytes() if picturePath else None
      return plex.editEpisode(session, ratingKey, title, summary, aired, picture)
    try:
      return withPlex(edit)
    except OSError as error:
      raise ToolError(f"cannot read {picturePath}: {error}") from error

  @server.tool()
  def plexRefreshLibrary(libraryKey: str, path: str | None = None) -> dict:
    """Starts a scan of a library for new and removed files, or of one folder in it."""
    return withPlex(lambda session: plex.refreshLibrary(session, libraryKey, path))

  @server.tool()
  def plexRefreshMetadata(ratingKey: str) -> dict:
    """Starts a refresh of an item's metadata (a show takes its seasons and episodes with it)."""
    return withPlex(lambda session: plex.refreshMetadata(session, ratingKey))

  @server.tool()
  def plexNowPlaying() -> list[dict]:
    """What is playing now: the item, who, on which player, playing or paused, how far in, and direct play or
    transcode."""
    return withPlex(plex.nowPlaying)
