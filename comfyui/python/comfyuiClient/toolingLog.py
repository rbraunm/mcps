import logging
import logging.handlers

logRetentionDays = 90


def configureLogging(logFolder):
  """The root logger writes comfyui.log; it must run before MCPServer is built, or the SDK logs to stderr instead."""
  logFolder.mkdir(parents=True, exist_ok=True)
  handler = logging.handlers.TimedRotatingFileHandler(logFolder / "comfyui.log", when="midnight",
    backupCount=logRetentionDays, encoding="utf-8")
  handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
  rootLogger = logging.getLogger()
  rootLogger.handlers = [handler]
  rootLogger.setLevel(logging.INFO)
  logging.getLogger("urllib3").setLevel(logging.WARNING)
