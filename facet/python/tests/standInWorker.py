"""A worker for the front's tests: its tools and instructions come from the JSON file named on its command line, read
at start, so rewriting the file and reloading stands in for changed code. Each tool answers its name and version;
slow waits until the file named by its release argument exists."""
import json
import os
import sys
import time

from mcp.server.mcpserver import MCPServer

with open(sys.argv[1], encoding="utf-8") as definitionFile:
  definition = json.load(definitionFile)
if definition.get("failToStart"):
  raise SystemExit("this build does not start")
server = MCPServer(name="standIn", instructions=definition["instructions"])


def answering(name):
  def tool(text: str = "") -> str:
    return f"{name} {definition['version']} {text}".strip()
  return tool


for toolName in definition["tools"]:
  server.add_tool(answering(toolName), name=toolName, description=f"{toolName} of version {definition['version']}")


def slow(release: str) -> str:
  while not os.path.exists(release):
    time.sleep(0.05)
  return "released"


server.add_tool(slow, name="slow")
server.run()
