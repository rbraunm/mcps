"""Runs ElevenLabs' own MCP server (the PyPI package elevenlabs-mcp) with its API key read from OpenBao and its files
kept in the folder this machine names, so neither the key nor a folder is ever in configuration."""

import os
from pathlib import Path

# The machine's folder for what the server makes and reads, named on its user-scope claude mcp add line.
outputFolderVariable = "elevenLabsOutputFolder"
apiKeyPath = "services/elevenlabs/api"
# The upstream's own names, which it reads when its module is imported.
upstreamSettings = ("ELEVENLABS_API_KEY", "ELEVENLABS_MCP_BASE_PATH", "ELEVENLABS_MCP_OUTPUT_MODE")


class LaunchError(Exception):
  pass


def upstreamEnvironment(environment, readSecret):
  """The settings the upstream server takes, from this machine's environment and the OpenBao secret."""
  preset = sorted(name for name in upstreamSettings if name in environment)
  if preset:
    raise LaunchError(f"{', '.join(preset)} must not be set: the launcher sets them, the key from OpenBao")
  folder = environment.get(outputFolderVariable)
  if not folder or not Path(folder).is_dir():
    raise LaunchError(f"{outputFolderVariable} must name an existing folder for ElevenLabs' files, got {folder!r}")
  apiKey = readSecret(apiKeyPath).get("apiKey")
  if not isinstance(apiKey, str) or not apiKey:
    raise LaunchError(f"the OpenBao secret {apiKeyPath} has no apiKey")
  return {"ELEVENLABS_API_KEY": apiKey, "ELEVENLABS_MCP_BASE_PATH": folder, "ELEVENLABS_MCP_OUTPUT_MODE": "files"}


def main():
  from facetClient.secretStore import readSecret

  os.environ.update(upstreamEnvironment(os.environ, readSecret))
  from elevenlabs_mcp import server

  # The upstream's own main prints to stdout, which is the MCP channel.
  server.mcp.run()
