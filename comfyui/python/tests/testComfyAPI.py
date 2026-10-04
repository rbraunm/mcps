"""ComfyClient against an HTTP server on 127.0.0.1 answering with payloads recorded from ComfyUI 0.38; the client is
real, only ComfyUI's server is replaced."""
import socket
import tempfile
import unittest
import uuid
from pathlib import Path

from comfyDoubles import LocalComfyServer, loadPayload
from comfyuiClient import comfyAPI


class ComfyAPITests(unittest.TestCase):
  def setUp(self):
    self.server = LocalComfyServer(Path(tempfile.mkdtemp()))
    self.addCleanup(self.server.close)
    self.client = comfyAPI.ComfyClient(self.server.baseURL)
    self.promptID = str(uuid.uuid4())

  def testARefusalListsEachNodeErrorWithItsInputAndValue(self):
    self.server.answers[("POST", "/prompt")] = (400, loadPayload("promptRefusedNodes"))
    with self.assertRaises(comfyAPI.WorkflowRefused) as raised:
      self.client.queuePrompt({"node": {}}, self.promptID, "client")
    self.assertEqual(str(raised.exception), "ComfyUI refused the workflow:\n"
      "checkpoint CheckpointLoaderSimple: value_not_in_list Value not in list (input ckpt_name, received "
      "'missing.safetensors')\n"
      "sampler KSampler: value_smaller_than_min Value 0 smaller than min of 1 (input steps, received 0)")

  def testARefusalWithoutNodeErrorsGivesTheTopLevelError(self):
    self.server.answers[("POST", "/prompt")] = (400, loadPayload("promptRefusedNoOutputs"))
    with self.assertRaises(comfyAPI.WorkflowRefused) as raised:
      self.client.queuePrompt({"node": {}}, self.promptID, "client")
    self.assertEqual(str(raised.exception), "ComfyUI refused the workflow:\nprompt_no_outputs Prompt has no outputs")

  def testAnAcceptedPromptWithNodeErrorsIsCancelledAndRefused(self):
    self.server.answers[("POST", "/prompt")] = (200, loadPayload("promptAccepted") | {"prompt_id": self.promptID,
      "node_errors": loadPayload("promptRefusedNodes")["node_errors"]})
    with self.assertRaises(comfyAPI.WorkflowRefused) as raised:
      self.client.queuePrompt({"node": {}}, self.promptID, "client")
    self.assertEqual((str(raised.exception).splitlines()[0], self.server.requests[-1]),
      ("ComfyUI refused the workflow:", ("POST", "/api/jobs/cancel", {"job_ids": [self.promptID]})))

  def testQueueingSendsTheGraphUnderTheCallersPromptID(self):
    self.server.scripts.append(["pending"])
    self.client.queuePrompt({"save": {"class_type": "SaveImage", "inputs": {}}}, self.promptID, "client")
    self.assertEqual(self.server.requests, [("POST", "/prompt", {"prompt": {"save": {"class_type": "SaveImage",
      "inputs": {}}}, "prompt_id": self.promptID, "client_id": "client"})])

  def testAnUnknownJobIsNone(self):
    self.assertIsNone(self.client.getJob(self.promptID))

  def testAKnownJobIsItsRecordedState(self):
    self.server.scripts.append(["pending"])
    self.client.queuePrompt({}, self.promptID, "client")
    job = self.client.getJob(self.promptID)
    self.assertEqual((job["id"], job["status"]), (self.promptID, "pending"))

  def testNodeInfoIsTheClassEntryOrNoneForAnUnknownClass(self):
    self.assertEqual((self.client.nodeInfo("KSampler"), self.client.nodeInfo("NoSuchNode")),
      (loadPayload("nodeInfoKSampler")["KSampler"], None))

  def testCancelPostsExactlyTheGivenIDs(self):
    otherID = str(uuid.uuid4())
    self.assertEqual(self.client.cancelJobs([self.promptID, otherID]), False)
    self.assertEqual(self.server.requests, [("POST", "/api/jobs/cancel", {"job_ids": [self.promptID, otherID]})])

  def testAnUnexpectedStatusIsAnErrorWithTheBody(self):
    self.server.answers[("GET", "/system_stats")] = (500, {"error": "boom"})
    with self.assertRaises(comfyAPI.ComfyAPIError) as raised:
      self.client.systemStats()
    self.assertEqual(str(raised.exception), 'ComfyUI answered GET /system_stats with HTTP 500: {"error": "boom"}')

  def testARefusedConnectionIsConnectionLost(self):
    with socket.socket() as probe:
      probe.bind(("127.0.0.1", 0))
      port = probe.getsockname()[1]
    client = comfyAPI.ComfyClient(f"http://127.0.0.1:{port}")
    with self.assertRaises(comfyAPI.ConnectionLost) as raised:
      client.systemStats()
    self.assertTrue(str(raised.exception).startswith(f"ComfyUI at http://127.0.0.1:{port} dropped GET /system_stats: "))


if __name__ == "__main__":
  unittest.main()
