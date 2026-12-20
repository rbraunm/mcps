"""facet's arr tools: Radarr (films), Sonarr (series) and Prowlarr (indexers), through their APIs."""
from mcp.server.mcpserver.exceptions import ToolError

from facetClient import labSettings
from facetClient.secretStore import SecretStoreError
from mediaClient import arr
from mediaClient.api import MediaError

instructions = (
  f"The radarr, sonarr, prowlarr and arr tools work on Radarr ({labSettings.services().radarrURL}), Sonarr "
  f"({labSettings.services().sonarrURL}) and Prowlarr ({labSettings.services().prowlarrURL}) through their APIs, with "
  "the keys OpenBao holds. The arr tools take app: radarr or sonarr (arrSystemStatus also prowlarr). Films and series "
  "are named by the app's own IDs, which the list and lookup tools give. A manual import is previewed first "
  "(arrManualImportPreview), then imported with the series and episodes, or the film, chosen.")


def withArr(app, work):
  try:
    return work(arr.openSession(app))
  except (MediaError, SecretStoreError, ValueError) as error:
    raise ToolError(str(error)) from error


def register(server):
  @server.tool()
  def arrSystemStatus(app: str) -> dict:
    """An app's version, start time and health checks; for radarr and sonarr also its disks and root folders."""
    return withArr(app, arr.systemStatus)

  @server.tool()
  def arrQueue(app: str) -> list[dict]:
    """What radarr or sonarr is downloading or waiting to import: status, tracked state, messages, download ID and
    client, indexer, sizes, time left, output path and the film or episode."""
    return withArr(app, arr.queue)

  @server.tool()
  def arrRemoveFromQueue(app: str, ids: list[int], removeFromClient: bool, blocklist: bool) -> dict:
    """Removes queue items; removeFromClient also deletes the torrent in qBittorrent, blocklist stops the release being
    grabbed again."""
    return withArr(app, lambda session: arr.removeFromQueue(session, ids, removeFromClient, blocklist))

  @server.tool()
  def arrHistory(app: str, downloadId: str | None = None, eventType: str | None = None, limit: int = 50) -> list[dict]:
    """History newest first: grabs, imports (with the imported and source paths), failures and deletions, optionally of
    one download (its torrent hash) or one event type such as grabbed, downloadFolderImported, downloadFailed."""
    return withArr(app, lambda session: arr.history(session, downloadId, eventType, limit))

  @server.tool()
  def arrSearchMissing(app: str) -> dict:
    """Starts a search for everything monitored and missing (radarr's films, sonarr's episodes); returns the command."""
    return withArr(app, arr.searchMissing)

  @server.tool()
  def arrRunCommand(app: str, name: str, options: dict | None = None, wait: bool = True) -> dict:
    """Runs any of the app's commands by name (RefreshMovie, RefreshSeries, RssSync, DownloadedEpisodesScan, ...) with
    its options; with wait, until it finishes or 2 minutes pass."""
    return withArr(app, lambda session: arr.runCommand(session, name, options, wait))

  @server.tool()
  def arrCommandStatus(app: str, commandID: int) -> dict:
    """A command's status, times and message."""
    return withArr(app, lambda session: arr.commandStatus(session, commandID))

  @server.tool()
  def arrManualImportPreview(app: str, folder: str) -> list[dict]:
    """The video files in a folder on the media server that radarr or sonarr would import: path, size, quality, release
    group, download ID, the film or series and episodes it matched, and why it would refuse any."""
    return withArr(app, lambda session: arr.manualImportPreview(session, folder))

  @server.tool()
  def arrManualImport(app: str, files: list[dict], importMode: str = "auto") -> dict:
    """Imports files from a preview into the library: for sonarr each {path, seriesID, episodeIDs}, for radarr each
    {path, movieID}. importMode is auto, move or copy. Waits for the import, up to 2 minutes, and returns its result."""
    return withArr(app, lambda session: arr.manualImport(session, files, importMode))

  @server.tool()
  def arrDownloadClients(app: str) -> list[dict]:
    """The app's download clients and their settings, without passwords."""
    return withArr(app, arr.downloadClients)

  @server.tool()
  def radarrListMovies(search: str | None = None, missingOnly: bool = False, monitored: bool | None = None) -> list[dict]:
    """Radarr's films: ID, title, year, TMDB and IMDb IDs, monitored, whether it has a file and that file's quality,
    status, path, size and quality profile; narrowed by title, to those without a file, or by monitored."""
    return withArr("radarr", lambda session: arr.listMovies(session, search, missingOnly, monitored))

  @server.tool()
  def radarrMovieDetails(movieID: int) -> dict:
    """One film in full, with its recent history."""
    return withArr("radarr", lambda session: arr.movieDetails(session, movieID))

  @server.tool()
  def radarrLookupMovie(term: str) -> list[dict]:
    """Finds films to add by title (or tmdb:ID, imdb:ID), with whether each is already in Radarr."""
    return withArr("radarr", lambda session: arr.lookupMovie(session, term))

  @server.tool()
  def radarrAddMovie(tmdbID: int, rootFolder: str | None = None, qualityProfile: str | None = None, monitored: bool = True,
      search: bool = True) -> dict:
    """Adds a film by TMDB ID. rootFolder and qualityProfile may be left out only when Radarr has exactly one of each.
    search starts looking for it at once."""
    return withArr("radarr", lambda session: arr.addMovie(session, tmdbID, rootFolder, qualityProfile, monitored, search))

  @server.tool()
  def radarrSetMoviesMonitored(movieIDs: list[int], monitored: bool) -> list[dict]:
    """Monitors or stops monitoring films; returns them as read back."""
    return withArr("radarr", lambda session: arr.setMoviesMonitored(session, movieIDs, monitored))

  @server.tool()
  def radarrSearchMovies(movieIDs: list[int]) -> dict:
    """Starts a search for these films; returns the command."""
    return withArr("radarr", lambda session: arr.searchMovies(session, movieIDs))

  @server.tool()
  def radarrDeleteMovie(movieID: int, deleteFiles: bool, excludeFromImport: bool = False) -> dict:
    """Removes a film from Radarr; deleteFiles also deletes its folder from disk, excludeFromImport keeps lists from
    adding it again."""
    return withArr("radarr", lambda session: arr.deleteMovie(session, movieID, deleteFiles, excludeFromImport))

  @server.tool()
  def sonarrListSeries(search: str | None = None, monitored: bool | None = None, incompleteOnly: bool = False) -> list[dict]:
    """Sonarr's series: ID, title, year, TVDB ID, monitored, status, type, path, quality profile, episode files against
    wanted and total episodes, and size; narrowed by title, monitored, or to those missing wanted episodes."""
    return withArr("sonarr", lambda session: arr.listSeries(session, search, monitored, incompleteOnly))

  @server.tool()
  def sonarrSeriesDetails(seriesID: int) -> dict:
    """One series with each season's monitored flag and episode counts."""
    return withArr("sonarr", lambda session: arr.seriesDetails(session, seriesID))

  @server.tool()
  def sonarrListEpisodes(seriesID: int, season: int | None = None, missingOnly: bool = False) -> list[dict]:
    """A series' episodes in Sonarr's numbering: ID, season, episode, absolute number, title, air date, monitored, and
    the file with its quality; optionally one season, or only those without a file."""
    return withArr("sonarr", lambda session: arr.listEpisodes(session, seriesID, season, missingOnly))

  @server.tool()
  def sonarrMissingEpisodes(limit: int = 100) -> dict:
    """Monitored episodes that have aired and have no file, newest first, with the total."""
    return withArr("sonarr", lambda session: arr.missingEpisodes(session, limit))

  @server.tool()
  def sonarrLookupSeries(term: str) -> list[dict]:
    """Finds series to add by title (or tvdb:ID), with whether each is already in Sonarr."""
    return withArr("sonarr", lambda session: arr.lookupSeries(session, term))

  @server.tool()
  def sonarrAddSeries(tvdbID: int, rootFolder: str | None = None, qualityProfile: str | None = None, monitored: bool = True,
      seriesType: str = "standard", search: bool = True) -> dict:
    """Adds a series by TVDB ID (seriesType standard, daily or anime). rootFolder and qualityProfile may be left out only
    when Sonarr has exactly one of each. search starts looking for its missing episodes at once."""
    return withArr("sonarr", lambda session: arr.addSeries(session, tvdbID, rootFolder, qualityProfile, monitored,
      seriesType, search))

  @server.tool()
  def sonarrSearch(seriesID: int, season: int | None = None, episodeIDs: list[int] | None = None) -> dict:
    """Starts a search for a whole series, one season of it, or particular episodes; returns the command."""
    return withArr("sonarr", lambda session: arr.searchSeries(session, seriesID, season, episodeIDs))

  @server.tool()
  def sonarrSetEpisodesMonitored(episodeIDs: list[int], monitored: bool) -> dict:
    """Monitors or stops monitoring episodes."""
    return withArr("sonarr", lambda session: arr.setEpisodesMonitored(session, episodeIDs, monitored))

  @server.tool()
  def sonarrSetSeriesMonitored(seriesIDs: list[int], monitored: bool) -> list[dict]:
    """Monitors or stops monitoring whole series; returns them as read back."""
    return withArr("sonarr", lambda session: arr.setSeriesMonitored(session, seriesIDs, monitored))

  @server.tool()
  def sonarrDeleteSeries(seriesID: int, deleteFiles: bool, excludeFromImport: bool = False) -> dict:
    """Removes a series from Sonarr; deleteFiles also deletes its folder from disk, excludeFromImport keeps lists from
    adding it again."""
    return withArr("sonarr", lambda session: arr.deleteSeries(session, seriesID, deleteFiles, excludeFromImport))

  @server.tool()
  def prowlarrListIndexers() -> list[dict]:
    """Prowlarr's indexers: ID, name, enabled, protocol, privacy, priority, and when one is disabled after failures."""
    return withArr("prowlarr", arr.listIndexers)

  @server.tool()
  def prowlarrSetIndexerEnabled(indexerID: int, enabled: bool) -> dict:
    """Enables or disables an indexer; returns it as read back."""
    return withArr("prowlarr", lambda session: arr.setIndexerEnabled(session, indexerID, enabled))

  @server.tool()
  def prowlarrTestIndexers() -> list[dict]:
    """Tests every indexer and returns which pass and why the others fail."""
    return withArr("prowlarr", arr.testIndexers)

  @server.tool()
  def prowlarrSearch(query: str, kind: str = "search", categories: list[int] | None = None,
      indexerIDs: list[int] | None = None, limit: int = 100) -> list[dict]:
    """Searches the indexers (kind search, tvsearch, movie, music or book; categories as Newznab numbers such as 2000
    films, 5000 TV): GUID, indexer, title, size, seeders, leechers, date, categories, info page; most seeded first."""
    return withArr("prowlarr", lambda session: arr.searchReleases(session, query, kind, categories, indexerIDs, limit))

  @server.tool()
  def prowlarrGrab(guid: str, indexerID: int) -> dict:
    """Sends a release from prowlarrSearch to Prowlarr's download client (qBittorrent)."""
    return withArr("prowlarr", lambda session: arr.grabRelease(session, guid, indexerID))

  @server.tool()
  def prowlarrApplications() -> list[dict]:
    """The apps Prowlarr keeps its indexers synced to, and how."""
    return withArr("prowlarr", arr.applications)
