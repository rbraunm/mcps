"""PromptRunner and JobRecord with a real ComfyClient against an HTTP server on 127.0.0.1 that answers with job states
recorded from ComfyUI 0.38 and writes SaveImage files as ComfyUI does; the child process is a stand-in that stays alive
until a connection to it is lost. The runner and job.json are real."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import anyio

from comfyDoubles import ChildDouble, LocalComfyServer, loadPayload
from comfyuiClient import comfyAPI, generationRuns, jobFolders
from comfyuiClient.comfyProcess import ComfyUIError
from comfyuiClient.generationRuns import GenerationError, PromptRun

recordedJob = loadPayload("jobCompleted")
recordedSeconds = round((recordedJob["execution_end_time"] - recordedJob["execution_start_time"]) / 1000, 1)
failure = ("{}: VAEDecodeTiled (node decode) raised RuntimeError: tiled VAE coding breaks seamless tiling; lower the "
  "size")


def saveGraph(prefix):
  return {"save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": prefix}}}


class GenerationRunsTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.outputFolder = self.folder / "output"
    self.outputFolder.mkdir()
    self.server = LocalComfyServer(self.outputFolder)
    self.addCleanup(self.server.close)
    self.child = ChildDouble()
    self.jobFolder = self.outputFolder / "mcp" / "20261004-120000-000000-testTool"
    self.record = jobFolders.JobRecord(self.jobFolder, "testTool", {"variants": 2}, "0.38.0", ("--force-fp16",),
      {"sdxlBase": "a" * 64})
    self.progress = []

  def prompts(self, *labels):
    return [PromptRun(f"{label} seed {seed}", {"label": label, "seed": seed}, saveGraph(f"mcp/{self.jobFolder.name}/{label}-{seed}"))
      for seed, label in enumerate(labels, 1)]

  async def reportProgress(self, *report):
    self.progress.append(report)

  def runner(self, deadlineSeconds=600):
    return generationRuns.PromptRunner(comfyAPI.ComfyClient(self.server.baseURL), self.child, "testTool", self.record,
      self.outputFolder, deadlineSeconds, self.reportProgress)

  def runPrompts(self, prompts, deadlineSeconds=600):
    return anyio.run(self.runner(deadlineSeconds).run, prompts)

  def jobJSON(self):
    return json.loads((self.jobFolder / "job.json").read_text(encoding="utf-8"))

  def cancelRequests(self):
    return [body for method, path, body in self.server.requests if path == "/api/jobs/cancel"]

  def expectedJob(self, state, prompts):
    return {"tool": "testTool", "arguments": {"variants": 2}, "comfyuiVersion": "0.38.0", "launchFlags": ["--force-fp16"],
      "models": {"sdxlBase": "a" * 64}, "state": state, "prompts": prompts}

  def completedEntry(self, prompt):
    return prompt.entry | {"promptID": prompt.promptID, "outputs": [{"nodeID": "save",
      "file": f"{prompt.entry['label']}-{prompt.entry['seed']}_00001_.png"}], "seconds": recordedSeconds}

  def testPromptsRunInOrderWithExactProgressFilesAndJobJSON(self):
    prompts = self.prompts("crystal", "hero")
    self.server.scripts += [["pending", "in_progress", "completed"], ["pending", "in_progress", "completed"]]
    results = self.runPrompts(prompts)
    self.assertEqual(self.progress, [
      (0, 2, "crystal seed 1 queued (1 of 2)"),
      (0, 2, "hero seed 2 queued (2 of 2)"),
      (0, 2, "crystal seed 1 running (1 of 2)"),
      (1, 2, f"crystal seed 1 done in {recordedSeconds} s (1 of 2)"),
      (1, 2, "hero seed 2 running (2 of 2)"),
      (2, 2, f"hero seed 2 done in {recordedSeconds} s (2 of 2)"),
    ])
    self.assertEqual(results, [prompt.entry | {"promptID": prompt.promptID, "outputs": [{"nodeID": "save",
      "path": self.outputFolder / "mcp" / self.jobFolder.name / f"{prompt.entry['label']}-{prompt.entry['seed']}_00001_.png"}],
      "seconds": recordedSeconds} for prompt in prompts])
    self.assertEqual(self.jobJSON(), self.expectedJob("complete", [self.completedEntry(prompt) for prompt in prompts]))
    self.assertEqual([body["prompt_id"] for method, path, body in self.server.requests if path == "/prompt"],
      [prompt.promptID for prompt in prompts])

  def testAFailedPromptNamesTheNodeAndExceptionAndCancelsTheCallsPrompts(self):
    prompts = self.prompts("crystal", "hero")
    self.server.scripts += [["failed"], ["pending"]]
    with self.assertRaises(GenerationError) as raised:
      self.runPrompts(prompts)
    self.assertEqual(str(raised.exception), failure.format("crystal seed 1"))
    self.assertEqual((self.cancelRequests(), self.jobJSON()), ([{"job_ids": [prompt.promptID for prompt in prompts]}],
      self.expectedJob("failed", [])))

  def testAFailureAfterASavedImageNamesTheSavedFiles(self):
    prompts = self.prompts("crystal", "hero")
    self.server.scripts += [["completed"], ["failed"]]
    with self.assertRaises(GenerationError) as raised:
      self.runPrompts(prompts)
    savedPath = self.outputFolder / "mcp" / self.jobFolder.name / "crystal-1_00001_.png"
    self.assertEqual(str(raised.exception), failure.format("hero seed 2") + f"; already saved: {savedPath}")
    self.assertEqual(self.jobJSON(), self.expectedJob("failed", [self.completedEntry(prompts[0])]))

  def testCancellingTheCallCancelsExactlyItsPromptsAndKeepsFinishedImages(self):
    prompts = self.prompts("crystal", "hero")
    self.server.scripts += [["completed"], ["in_progress"]]

    async def runUntilSecondIsRunning():
      scope = anyio.CancelScope()

      async def reportProgress(*report):
        self.progress.append(report)
        if report[2].startswith("hero seed 2 running"):
          scope.cancel()

      runner = generationRuns.PromptRunner(comfyAPI.ComfyClient(self.server.baseURL), self.child, "testTool", self.record,
        self.outputFolder, 600, reportProgress)
      with scope:
        await runner.run(prompts)
      return scope.cancelled_caught

    self.assertTrue(anyio.run(runUntilSecondIsRunning))
    self.assertEqual(self.cancelRequests(), [{"job_ids": [prompt.promptID for prompt in prompts]}])
    self.assertEqual(self.jobJSON(), self.expectedJob("cancelled", [self.completedEntry(prompts[0])]))

  def testAPromptThatVanishesIsReported(self):
    [prompt] = self.prompts("crystal")
    self.server.scripts.append(["vanished"])
    with self.assertRaises(GenerationError) as raised:
      self.runPrompts([prompt])
    self.assertEqual(str(raised.exception), f"prompt {prompt.promptID} (crystal seed 1) vanished from ComfyUI")

  def testAPromptCancelledElsewhereIsReported(self):
    [prompt] = self.prompts("crystal")
    self.server.scripts.append(["cancelled"])
    with self.assertRaises(GenerationError) as raised:
      self.runPrompts([prompt])
    self.assertEqual(str(raised.exception), f"crystal seed 1 (prompt {prompt.promptID}) was cancelled outside this call")

  def testAPromptPastItsDeadlineIsCancelledAndReportedWithTheLastOutput(self):
    [prompt] = self.prompts("crystal")
    self.server.scripts.append(["in_progress"])
    with self.assertRaises(GenerationError) as raised:
      self.runPrompts([prompt], deadlineSeconds=1)
    self.assertEqual(str(raised.exception), "crystal seed 1 did not finish within 1 s and was cancelled. Last output:\n"
      "last line")
    self.assertEqual((self.cancelRequests(), self.jobJSON()["state"]), ([{"job_ids": [prompt.promptID]}], "failed"))

  def testALostConnectionIsHandedToTheChildAndItsCrashIsWhatTheCallRaises(self):
    [prompt] = self.prompts("crystal")
    self.server.scripts.append(["pending"])

    async def runAndDropServer():
      async def reportProgress(*report):
        self.server.close()

      runner = generationRuns.PromptRunner(comfyAPI.ComfyClient(self.server.baseURL), self.child, "testTool", self.record,
        self.outputFolder, 600, reportProgress)
      await runner.run([prompt])

    with self.assertRaises(ComfyUIError) as raised:
      anyio.run(runAndDropServer)
    [(toolName, error)] = self.child.lostConnections
    self.assertEqual((raised.exception is self.child.crash, toolName, type(error), self.jobJSON()["state"]),
      (True, "testTool", comfyAPI.ConnectionLost, "failed"))
    self.assertEqual(str(error).split(": ", 1)[0], f"ComfyUI at {self.server.baseURL} dropped GET /api/jobs/"
      f"{prompt.promptID}")

  def testACancelRefusedAfterAFailureIsLoggedAndTheFailureIsWhatTheCallRaises(self):
    [prompt] = self.prompts("crystal")
    self.server.scripts.append(["in_progress"])
    self.server.answers[("POST", "/api/jobs/cancel")] = (500, {"error": "cancel failed"})
    with self.assertLogs("comfyuiClient.generationRuns", "ERROR") as logged, self.assertRaises(GenerationError) as raised:
      self.runPrompts([prompt], deadlineSeconds=1)
    self.assertEqual((str(raised.exception), self.jobJSON()["state"]), ("crystal seed 1 did not finish within 1 s and "
      "was cancelled. Last output:\nlast line", "failed"))
    self.assertEqual(logged.output, [f"ERROR:comfyuiClient.generationRuns:testTool could not cancel prompts "
      f"['{prompt.promptID}'] in ComfyUI: ComfyUI answered POST /api/jobs/cancel with HTTP 500: "
      '{"error": "cancel failed"}'])

  def testACancelledCallWhoseComfyUIIsGoneIsStillMarkedCancelled(self):
    [prompt] = self.prompts("crystal")
    self.server.scripts.append(["in_progress"])

    async def cancelOnceRunningAndDropServer():
      scope = anyio.CancelScope()

      async def reportProgress(*report):
        if report[2].startswith("crystal seed 1 running"):
          self.server.close()
          scope.cancel()

      runner = generationRuns.PromptRunner(comfyAPI.ComfyClient(self.server.baseURL), self.child, "testTool", self.record,
        self.outputFolder, 600, reportProgress)
      with scope:
        await runner.run([prompt])
      return scope.cancelled_caught

    with self.assertLogs("comfyuiClient.generationRuns", "ERROR") as logged:
      cancelled = anyio.run(cancelOnceRunningAndDropServer)
    self.assertEqual((cancelled, self.jobJSON()["state"], [toolName for toolName, _ in self.child.lostConnections],
      logged.output), (True, "cancelled", ["testTool"], [f"ERROR:comfyuiClient.generationRuns:testTool could not cancel "
      f"prompts ['{prompt.promptID}'] in ComfyUI: ComfyUI exited during testTool"]))

  def testSavedFilesAreEveryOutputFileWhateverItsMediaKey(self):
    folder = f"mcp\\{self.jobFolder.name}"
    job = {"outputs": {
      "save": {"images": [{"filename": "save_00001_.png", "subfolder": folder, "type": "output"}]},
      "latent": {"latents": [{"filename": "latent_00001_.latent", "subfolder": folder, "type": "output"}]},
      "preview": {"images": [{"filename": "preview_00001_.png", "subfolder": "", "type": "temp"}]},
      "animation": {"images": [], "animated": [True]},
      "text": {"text": ["a caption"]},
    }}
    self.assertEqual(generationRuns.savedFiles(job, self.outputFolder, self.jobFolder),
      [("save", self.jobFolder / "save_00001_.png"), ("latent", self.jobFolder / "latent_00001_.latent")])

  def testAFileOfAnyMediaKeySavedOutsideTheJobFolderIsRefused(self):
    job = {"outputs": {"latent": {"latents": [{"filename": "latent_00001_.latent", "subfolder": "latents",
      "type": "output"}]}}}
    with self.assertRaises(GenerationError) as raised:
      generationRuns.savedFiles(job, self.outputFolder, self.jobFolder)
    self.assertEqual(str(raised.exception), f"node latent saved {self.outputFolder / 'latents' / 'latent_00001_.latent'}, "
      f"outside the job folder {self.jobFolder}")

  def testAFileSavedOutsideTheJobFolderIsRefused(self):
    prompt = PromptRun("crystal seed 1", {"label": "crystal", "seed": 1}, saveGraph("elsewhere/crystal-1"))
    self.server.scripts.append(["completed"])
    with self.assertRaises(GenerationError) as raised:
      self.runPrompts([prompt])
    self.assertEqual(str(raised.exception), f"node save saved {self.outputFolder / 'elsewhere' / 'crystal-1_00001_.png'}, "
      f"outside the job folder {self.jobFolder}")


if __name__ == "__main__":
  unittest.main()
