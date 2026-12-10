"""facet's front: the process Claude Code starts. It serves the tools of a worker process running facet's code and
passes each call to it; reloadFacet replaces the worker with one running the code now on disk and tells Claude Code
the tool list changed on its subscriptions/listen stream. Claude Code cannot restart a server on its own, so the front keeps the connection and stays
small enough that it rarely changes itself."""
import logging
import os
import sys
import tempfile

import anyio
import mcp_types as types
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.lowlevel.server import Server
from mcp.server.stdio import stdio_server
from mcp.server.subscriptions import InMemorySubscriptionBus, ListenHandler
from mcp.shared.subscriptions import ToolsListChanged

from facetClient.dailyLog import configureLogging

reloadToolName = "reloadFacet"
facetWorker = ["-m", "facetMcp.worker"]
errorTailCharacters = 2000
reloadTool = types.Tool(name=reloadToolName, input_schema={"type": "object", "properties": {}},
  description="Restarts facet on the code now on disk, after a change to facet, and returns which tools were added, "
  "removed or changed. Refused while other facet calls are running. If the new code fails to start, the running "
  "facet stays and the failure is returned. Tool lists refresh; changed server instructions reach Claude only after "
  "the user reconnects facet in /mcp.")
log = logging.getLogger("facetFront")


class WorkerError(Exception):
  pass


class Worker:
  """One worker process and the MCP session to it, held open by serve() in its own task until stop is set."""

  def __init__(self, arguments):
    self.parameters = StdioServerParameters(command=sys.executable, args=arguments, env=dict(os.environ))
    self.ready = anyio.Event()
    self.stop = anyio.Event()
    self.finished = anyio.Event()
    self.failure = None
    self.errors = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace")

  def errorTail(self):
    self.errors.flush()
    self.errors.seek(0)
    text = self.errors.read().strip()
    return text[-errorTailCharacters:]

  async def serve(self):
    try:
      async with stdio_client(self.parameters, self.errors) as (readStream, writeStream), \
          ClientSession(readStream, writeStream) as session:
        initialized = await session.initialize()
        listing = await session.list_tools()
        if listing.next_cursor is not None:
          raise WorkerError("the worker pages its tool list; the front reads one page")
        if any(tool.name == reloadToolName for tool in listing.tools):
          raise WorkerError(f"the worker has its own {reloadToolName}")
        self.session = session
        self.instructions = initialized.instructions
        self.tools = {tool.name: tool for tool in listing.tools}
        self.ready.set()
        await self.stop.wait()
    except Exception as error:
      self.failure = error
    finally:
      self.ready.set()
      self.finished.set()

  def close(self):
    self.errors.close()


def described(error):
  if isinstance(error, BaseExceptionGroup):
    return "; ".join(described(inner) for inner in error.exceptions)
  return f"{type(error).__name__}: {error}"


def failed(text):
  return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=True)


def toolChanges(oldTools, newTools):
  same = oldTools.keys() & newTools.keys()
  return {"added": sorted(newTools.keys() - oldTools.keys()), "removed": sorted(oldTools.keys() - newTools.keys()),
    "changed": sorted(name for name in same if oldTools[name] != newTools[name])}


class Front:
  def __init__(self, taskGroup, workerArguments=facetWorker):
    self.taskGroup = taskGroup
    self.workerArguments = workerArguments
    self.worker = None
    self.lock = anyio.Lock()
    self.running = 0

  async def startWorker(self):
    worker = Worker(self.workerArguments)
    self.taskGroup.start_soon(worker.serve)
    await worker.ready.wait()
    if worker.failure is not None:
      message = f"facet did not start: {described(worker.failure)}; its stderr ends: {worker.errorTail() or '(empty)'}"
      worker.close()
      raise WorkerError(message)
    return worker

  async def start(self):
    self.worker = await self.startWorker()
    log.info("facet worker started with %d tools", len(self.worker.tools))

  def tools(self):
    return [*self.worker.tools.values(), reloadTool]

  async def call(self, name, arguments, notifyToolsChanged):
    if name == reloadToolName:
      return await self.reload(notifyToolsChanged)
    async with self.lock:
      worker = self.worker
      if name not in worker.tools:
        return failed(f"facet has no tool {name}")
      self.running += 1
    try:
      return await worker.session.call_tool(name, arguments)
    except Exception as error:
      log.error("facet call %s failed in the worker: %s", name, error)
      return failed(f"the facet worker failed during {name}: {described(error)}; its stderr ends: "
        f"{worker.errorTail() or '(empty)'}; {reloadToolName} starts a new one")
    finally:
      self.running -= 1

  async def reload(self, notifyToolsChanged):
    async with self.lock:
      if self.running:
        return failed(f"{self.running} facet calls are running; reload when they finish")
      try:
        newWorker = await self.startWorker()
      except WorkerError as error:
        log.error("reload refused: %s", error)
        return failed(f"{error}; the running facet stays")
      oldWorker, self.worker = self.worker, newWorker
    oldWorker.stop.set()
    await oldWorker.finished.wait()
    oldWorker.close()
    changes = toolChanges(oldWorker.tools, newWorker.tools)
    changes["instructionsChanged"] = oldWorker.instructions != newWorker.instructions
    await notifyToolsChanged()
    log.info("facet reloaded: %s", changes)
    return types.CallToolResult(content=[types.TextContent(type="text", text=str(changes))], structured_content=changes)


def buildServer(front):
  bus = InMemorySubscriptionBus()

  async def listTools(context, parameters):
    return types.ListToolsResult(tools=front.tools())

  async def notifyToolsChanged():
    await bus.publish(ToolsListChanged())

  async def callTool(context, parameters):
    return await front.call(parameters.name, parameters.arguments, notifyToolsChanged)

  instructions = (f"{front.worker.instructions} After a change to facet's code, {reloadToolName} restarts facet on "
    "it without the user.")
  return Server("facet", instructions=instructions, on_list_tools=listTools, on_call_tool=callTool,
    on_subscriptions_listen=ListenHandler(bus))


async def main():
  configureLogging(os.path.join(os.environ["LOCALAPPDATA"], "facet", "logs"))
  async with anyio.create_task_group() as taskGroup:
    front = Front(taskGroup)
    await front.start()
    server = buildServer(front)
    async with stdio_server() as (readStream, writeStream):
      await server.run(readStream, writeStream, server.create_initialization_options())
    front.worker.stop.set()
