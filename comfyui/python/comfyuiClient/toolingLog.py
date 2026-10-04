import json
import logging
import logging.handlers

logRetentionDays = 90
runWorkflowLogName = "runWorkflow.log"


def rotatingHandler(path, logFormat):
  handler = logging.handlers.TimedRotatingFileHandler(path, when="midnight", backupCount=logRetentionDays,
    encoding="utf-8", delay=True)
  handler.setFormatter(logging.Formatter(logFormat))
  return handler


def configureLogging(logFolder):
  """Must run before MCPServer is built, or the SDK logs to stderr instead."""
  logFolder.mkdir(parents=True, exist_ok=True)
  rootLogger = logging.getLogger()
  rootLogger.handlers = [rotatingHandler(logFolder / "comfyui.log", "%(asctime)s %(levelname)s %(name)s %(message)s")]
  rootLogger.setLevel(logging.INFO)
  logging.getLogger("urllib3").setLevel(logging.WARNING)
  for name, path, logFormat in (("comfyuiProcess", logFolder / "comfyuiProcess.log", "%(asctime)s %(message)s"),
      ("runWorkflow", logFolder / runWorkflowLogName, "%(message)s")):
    logger = logging.getLogger(name)
    logger.handlers = [rotatingHandler(path, logFormat)]
    logger.propagate = False


def recordRunWorkflow(workflow, images):
  logging.getLogger("runWorkflow").info(json.dumps({"workflow": workflow, "images": images}, sort_keys=True))


def countRunWorkflow(logFolder):
  """runWorkflow calls in the kept logs, so a fallback used for the same kind of job again is noticed."""
  logFiles = sorted(logFolder.glob(f"{runWorkflowLogName}*"))
  calls = sum(len(path.read_text(encoding="utf-8").splitlines()) for path in logFiles)
  return {"calls": calls, "logFiles": [path.name for path in logFiles]}
