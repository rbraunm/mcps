"""Records the ComfyUI payloads the tier-1 tests replay, from the real pinned ComfyUI on the GPU: the /object_info of
every class the graph builders and tests use, /system_stats, POST /prompt answers (accepted and refused), every
/api/jobs/{id} state, the 404 of a cancelled pending job, and cancel answers. Run it again after a ComfyUI pin changes:

  ..\\.venv\\Scripts\\python.exe liveTests\\recordFixtures.py
"""
import json
import os
import time
import uuid
from pathlib import Path

from comfyuiClient import comfyProcess, machineProfile, toolingLayout, toolingLog, toolingManifest, workflowGraphs

testsFolder = Path(__file__).resolve().parents[1] / "tests"
payloadsFolder = testsFolder / "payloads"
fixturePath = testsFolder / "fixtures" / "objectInformation038.json"
extraFixtureClasses = ("EmptyImage", "PreviewImage", "SaveAnimatedWEBP", "VAEDecodeTiled")
recordClientID = "recordFixtures"
homeText = json.dumps(str(Path.home()))[1:-1]
neutralHomeText = json.dumps("C:\\Users\\owner")[1:-1]


def writeJSON(path, payload):
  """ASCII JSON with the recording account's home folder replaced, since paths in payloads carry it."""
  path.write_text(json.dumps(payload, indent=2, sort_keys=True).replace(homeText, neutralHomeText) + "\n",
    encoding="ascii")


def writePayload(name, payload):
  writeJSON(payloadsFolder / f"{name}.json", payload)


def waitForStatus(client, promptID, statuses):
  while True:
    job = client.getJob(promptID)
    if job is not None and job["status"] in statuses:
      return job
    time.sleep(0.2)


def rawPrompt(client, graph):
  response = client.send("POST", "/prompt", {"prompt": graph, "prompt_id": str(uuid.uuid4()), "client_id": recordClientID})
  return response.status_code, response.json()


def main():
  layout = toolingLayout.ToolingLayout(comfyuiRoot=Path(os.environ["comfyuiRoot"]),
    stateRoot=Path(os.environ["LOCALAPPDATA"]) / "comfyui")
  toolingLog.configureLogging(layout.logFolder)
  manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
  profile = machineProfile.loadMachineProfile(layout, manifest)
  files = workflowGraphs.modelFiles(manifest["models"])
  process = comfyProcess.ComfyProcess(layout, toolingLayout.repositoryFolder, workflowGraphs.requiredNodeClasses(),
    comfyProcess.readyDeadlineSeconds)
  process.ensureRunning("recordFixtures", comfyProcess.LaunchSettings(manifest["comfyui"]["version"],
    tuple(profile["launchFlags"])), lambda *arguments: None)
  try:
    client = process.client
    objectInformation = client.objectInformation()
    fixture = {name: objectInformation[name]
      for name in sorted([*workflowGraphs.requiredNodeClasses(), *extraFixtureClasses])}
    # The input folder's own files are the owner's; the fixture keeps only the file the portable ships.
    fixture["LoadImage"]["input"]["required"]["image"][0] = ["example.png"]
    writeJSON(fixturePath, fixture)
    writePayload("systemStatistics", client.systemStatistics())
    writePayload("modelsVAE", client.modelFiles("vae"))
    writePayload("nodeInformationKSampler", client.getJSON("/object_info/KSampler"))
    writePayload("nodeInformationUnknown", client.getJSON("/object_info/NoSuchNode"))

    refused = workflowGraphs.sdxlTextureGraph(files, "stone", "text", (512, 512), "both", 1, 10, 6.5,
      "mcp/recordFixtures/refused")
    refused["checkpoint"]["inputs"]["ckpt_name"] = "missing.safetensors"
    refused["sampler"]["inputs"]["steps"] = 0
    writePayload("promptRefusedNodes", rawPrompt(client, refused)[1])
    writePayload("promptRefusedNoOutputs", rawPrompt(client, {"vae": workflowGraphs.node("VAELoader",
      vae_name=files["flux1VAE"])})[1])

    first, second, third, fourth = (workflowGraphs.sdxlTextureGraph(files, "a weathered stone wall", "text", (768, 768),
      "both", seed, 20, 6.5, f"mcp/recordFixtures/texture{seed}") for seed in (1, 2, 3, 4))
    firstID, secondID, thirdID, fourthID = (str(uuid.uuid4()) for _ in range(4))
    acceptedStatus = client.send("POST", "/prompt", {"prompt": first, "prompt_id": firstID, "client_id": recordClientID})
    writePayload("promptAccepted", acceptedStatus.json())
    client.queuePrompt(second, secondID, recordClientID)
    writePayload("jobPending", waitForStatus(client, secondID, ("pending",)))
    writePayload("jobInProgress", waitForStatus(client, firstID, ("in_progress",)))
    writePayload("jobCompleted", waitForStatus(client, firstID, ("completed",)))
    waitForStatus(client, secondID, ("completed",))
    writePayload("cancelFinished", client.readJSON(client.send("POST", "/api/jobs/cancel", {"job_ids": [firstID]}), "POST",
      "/api/jobs/cancel"))
    client.queuePrompt(third, thirdID, recordClientID)
    waitForStatus(client, thirdID, ("in_progress",))
    client.queuePrompt(fourth, fourthID, recordClientID)
    client.cancelJobs([fourthID])
    # The tier-1 double drops a cancelled pending job as ComfyUI does; this checks that it still does.
    notFound = client.send("GET", f"/api/jobs/{fourthID}")
    if notFound.status_code != 404:
      raise RuntimeError(f"a cancelled pending job answered HTTP {notFound.status_code}, not 404")
    writePayload("jobNotFound", notFound.json())
    time.sleep(2)
    writePayload("cancelRunning", client.readJSON(client.send("POST", "/api/jobs/cancel", {"job_ids": [thirdID]}), "POST",
      "/api/jobs/cancel"))
    writePayload("jobCancelled", waitForStatus(client, thirdID, ("cancelled",)))

    failing = {
      "vae": workflowGraphs.node("VAELoader", vae_name=files["flux1VAE"]),
      "tileVAE": workflowGraphs.node("SeamlessTilingVAE", vae=["vae", 0], tiling="both"),
      "latent": workflowGraphs.node("EmptySD3LatentImage", width=512, height=512, batch_size=1),
      "decode": workflowGraphs.node("VAEDecodeTiled", samples=["latent", 0], vae=["tileVAE", 0], tile_size=512, overlap=64,
        temporal_size=64, temporal_overlap=8),
      "save": workflowGraphs.node("SaveImage", images=["decode", 0], filename_prefix="mcp/recordFixtures/failing"),
    }
    failingID = str(uuid.uuid4())
    client.queuePrompt(failing, failingID, recordClientID)
    writePayload("jobFailed", waitForStatus(client, failingID, ("failed",)))
  finally:
    process.stop()


if __name__ == "__main__":
  main()
