import urllib.parse

import requests

requestTimeoutSeconds = 60


class ComfyAPIError(RuntimeError):
  pass


class WorkflowRefused(ComfyAPIError):
  pass


class ConnectionLost(ComfyAPIError):
  pass


def describeNodeError(nodeID, classType, error):
  extraInformation = error.get("extra_info") or {}
  text = f"{nodeID} {classType}: {error['type']} {error['message']}"
  if "input_name" in extraInformation:
    return text + f" (input {extraInformation['input_name']}, received {extraInformation.get('received_value')!r})"
  if error.get("details"):
    return text + f" ({error['details']})"
  return text


def describeRefusal(body):
  # error.details is often empty on a refusal; node_errors carries the reasons.
  lines = [describeNodeError(nodeID, nodeError["class_type"], error)
    for nodeID, nodeError in body["node_errors"].items() for error in nodeError["errors"]]
  if not lines:
    error = body["error"]
    lines = [f"{error['type']} {error['message']}" + (f" ({error['details']})" if error.get("details") else "")]
  return "ComfyUI refused the workflow:\n" + "\n".join(lines)


class ComfyClient:
  def __init__(self, baseURL):
    self.baseURL = baseURL
    self.session = requests.Session()
    # ComfyUI listens on loopback only; a proxy named in the environment must not carry these calls.
    self.session.trust_env = False

  def send(self, method, path, payload=None, timeoutSeconds=requestTimeoutSeconds):
    try:
      return self.session.request(method, self.baseURL + path, json=payload, timeout=timeoutSeconds)
    except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as error:
      raise ConnectionLost(f"ComfyUI at {self.baseURL} dropped {method} {path}: {error}") from error
    except requests.Timeout as error:
      raise ComfyAPIError(f"ComfyUI at {self.baseURL} did not answer {method} {path} in {timeoutSeconds} s") from error
    except requests.RequestException as error:
      raise ComfyAPIError(f"ComfyUI at {self.baseURL} failed {method} {path}: {error!r}") from error

  def readJSON(self, response, method, path, statuses=(200,)):
    if response.status_code not in statuses:
      raise ComfyAPIError(f"ComfyUI answered {method} {path} with HTTP {response.status_code}: {response.text[:500]}")
    try:
      return response.json()
    except ValueError as error:
      raise ComfyAPIError(f"ComfyUI answered {method} {path} with a body that is not JSON: {response.text[:200]!r}") \
        from error

  def getJSON(self, path, timeoutSeconds=requestTimeoutSeconds):
    return self.readJSON(self.send("GET", path, timeoutSeconds=timeoutSeconds), "GET", path)

  def systemStatistics(self, timeoutSeconds=requestTimeoutSeconds):
    return self.getJSON("/system_stats", timeoutSeconds)

  def objectInformation(self):
    return self.getJSON("/object_info")

  def nodeInformation(self, classType):
    """The class's /object_info entry, or None for a class ComfyUI does not have."""
    return self.getJSON(f"/object_info/{urllib.parse.quote(classType, safe='')}").get(classType)

  def modelFiles(self, folder):
    return self.getJSON(f"/models/{urllib.parse.quote(folder, safe='')}")

  def queuePrompt(self, graph, promptID, clientID):
    response = self.send("POST", "/prompt", {"prompt": graph, "prompt_id": promptID, "client_id": clientID})
    body = self.readJSON(response, "POST", "/prompt", (200, 400))
    if response.status_code == 400:
      raise WorkflowRefused(describeRefusal(body))
    if body["prompt_id"] != promptID:
      raise ComfyAPIError(f"ComfyUI queued prompt {body['prompt_id']} for requested prompt {promptID}")
    # A 200 can still carry node_errors: the outputs that failed validation would silently not run.
    if body["node_errors"]:
      self.cancelJobs([promptID])
      raise WorkflowRefused(describeRefusal(body))

  def getJob(self, promptID):
    """The job's state, or None once ComfyUI knows no job of that ID."""
    path = f"/api/jobs/{promptID}"
    response = self.send("GET", path)
    if response.status_code == 404:
      return None
    return self.readJSON(response, "GET", path)

  def cancelJobs(self, promptIDs):
    """Interrupts the running prompt and drops the pending ones among promptIDs; finished ones are left alone."""
    return self.readJSON(self.send("POST", "/api/jobs/cancel", {"job_ids": list(promptIDs)}), "POST",
      "/api/jobs/cancel")["cancelled"]
