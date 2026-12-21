"""facet's episode tools: the episode lists Plex offers for a show, and which episode each video in a folder is, judged
by its content rather than its file name."""
import urllib.parse

from mcp.server.mcpserver.exceptions import ToolError

from facetClient import labSettings
from facetClient.secretStore import SecretStoreError
from mediaClient import episodeEvidence, episodeMatch, plexMetadata
from mediaClient.api import MediaError

instructions = (
  "plexEpisodeOrderings and plexOrderedEpisodes read the episode lists Plex offers for a show by its TheTVDB ID, from "
  "Plex's own metadata service, so the show need not be in the library. mediaIdentifyEpisodes says which episode each "
  "video in a folder on the media host is, from what its subtitles say against each episode's title and summary and "
  "how close its frames come to each episode's still, never from its file name; files are named and imported by that "
  "answer only where it is confident, and the rest are looked at before anything is done with them.")


def mediaHost():
  return urllib.parse.urlparse(labSettings.services().qbittorrentURL).hostname.split(".")[0]


def register(server, hostConnection, hostFailures):
  """hostConnection(name) is facet's connection to an inventory host; hostFailures are the errors it raises."""
  def withMetadata(work):
    try:
      return work(plexMetadata.openSession())
    except (MediaError, SecretStoreError, ValueError) as error:
      raise ToolError(str(error)) from error

  @server.tool()
  def plexEpisodeOrderings(tvdbID: int) -> dict:
    """The episode lists (orderings) Plex offers for the show with this TheTVDB ID: each one's id, name, how many
    episodes it has, and whether Plex marks it deprecated. The library's default is tmdbAiring."""
    return withMetadata(lambda session: plexMetadata.orderings(session, tvdbID))

  @server.tool()
  def plexOrderedEpisodes(tvdbID: int, ordering: str = "tmdbAiring", season: int | None = None) -> list[dict]:
    """The show's episodes in one ordering, as Plex would number them: season, episode, title, air date and the start
    of the summary; optionally one season."""
    def listing(session):
      rows = plexMetadata.episodes(session, tvdbID, ordering)
      return [{**{key: row[key] for key in ("season", "episode", "title", "aired")}, "summary": row["summary"][:200]}
        for row in rows if season is None or row["season"] == season]
    return withMetadata(listing)

  @server.tool()
  def mediaIdentifyEpisodes(folder: str, tvdbID: int, ordering: str = "tmdbAiring", seasons: list[int] | None = None,
      frames: int = 48, episodeNotes: dict[str, list[str]] | None = None) -> dict:
    """Which episode the video at folder, or each video under it (on the media host), is, among the show's episodes in ordering (optionally
    only seasons), judged by content: the file's text subtitles against each episode's title and summary, and frames
    spread through the file (frames per file) against each episode's still. Every file gets a different episode; files
    beyond the episodes to choose from (extras, duplicates) get none, with their best guess.

    Each file comes back with its episode, score (0 to 1 and more when the title is said), textScore and visualScore,
    the runner-up, whether the episode is the file's own best, the basis (subtitles, frames or both) and confident.
    episodeNotes adds names known from elsewhere for an episode, keyed "S03E07" in ordering's numbering (a reality
    show's bar or venue, a place): they count as the episode's words, and one said in the file counts strongly.
    Files without text subtitles are judged by frames alone, which is weaker. Evidence is cached on the host, so a
    folder the call could not finish in time (remaining) is finished by calling again."""
    def identify(session):
      show = plexMetadata.show(session, tvdbID)
      episodes = [episode for episode in plexMetadata.episodes(session, tvdbID, ordering, show)
        if episode["season"] and (not seasons or episode["season"] in seasons)]
      if not episodes:
        raise MediaError(f"{show['title']} has no episodes in {ordering} for seasons {seasons}")
      known = {f"S{episode['season']:02}E{episode['episode']:02}": episode for episode in episodes}
      for key, names in (episodeNotes or {}).items():
        if key not in known:
          raise MediaError(f"episodeNotes names {key}, which is not one of the episodes to choose from")
        if not isinstance(names, list) or not all(isinstance(name, str) and name for name in names):
          raise ValueError(f"episodeNotes[{key}] is a list of names")
        known[key]["notes"] = names
      stills = {str(index): episode["still"] for index, episode in enumerate(episodes) if episode["still"]}
      try:
        evidence = episodeEvidence.gather(hostConnection(mediaHost()), folder, stills, frames)
      except (episodeEvidence.EvidenceError, *hostFailures) as error:
        raise MediaError(str(error)) from error
      if not evidence["files"]:
        return {"show": show["title"], "ordering": ordering, "files": [], "remaining": evidence["remaining"],
          "failed": evidence["failed"]}
      stillHashes = {int(key): value for key, value in evidence["stills"].items() if value}
      results = episodeMatch.identify(evidence["files"], episodes, stillHashes)
      return {"show": show["title"], "ordering": ordering, "candidates": len(episodes), "files": results,
        "confident": sum(result["confident"] for result in results), "remaining": evidence["remaining"],
        "failed": evidence["failed"], "stillsHashed": len(stillHashes)}
    return withMetadata(identify)
