import hashlib
import json
import os
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import requests
from requests.adapters import BaseAdapter

from ammoliteClient.api import AmmoliteError, AmmoliteSession, credentialPath

siteURL = "https://ammolite.test:1996"
token = "ammolite_test-token"


class RecordingTransport(BaseAdapter):
  """Stands in for the network: keeps each prepared request and answers with the next canned (status, body)."""

  def __init__(self, answers):
    super().__init__()
    self.answers = list(answers)
    self.requests = []
    self.bodies = []

  def send(self, request, **keywordArguments):
    self.requests.append(request)
    body = request.body
    self.bodies.append(b"".join(iter(lambda: body.read(65536), b"")) if hasattr(body, "read") else body)
    status, content = self.answers.pop(0)
    response = requests.Response()
    response.status_code = status
    response._content = content if isinstance(content, bytes) else json.dumps(content).encode()
    response.request = request
    response.url = request.url
    return response

  def close(self):
    pass


def session(answers):
  transport = RecordingTransport(answers)
  with mock.patch("ammoliteClient.api.readLogin", return_value=("claude", token)) as reader:
    result = AmmoliteSession(siteURL, transport)
  reader.assert_called_once_with("services/ammoliteAPI/ammolite.test")
  return result, transport


class TestCalls(unittest.TestCase):
  def testTheTokenGoesInTheAuthorizationHeaderToTheAdminAPI(self):
    client, transport = session([(200, {"servers": [{"name": "Fordite", "variant": "original", "packages": []}]})])
    self.assertEqual(client.listServers(), [{"name": "Fordite", "variant": "original", "packages": []}])
    sent = transport.requests[0]
    self.assertEqual((sent.method, sent.url), ("GET", f"{siteURL}/api/admin/servers"))
    self.assertEqual(sent.headers["Authorization"], f"Bearer {token}")

  def testAnUploadStreamsTheFileWithItsHashLengthAndNames(self):
    content = os.urandom(3 * 1024 * 1024 + 17)
    with tempfile.TemporaryDirectory() as folder:
      path = os.path.join(folder, "client.zip")
      with open(path, "wb") as file:
        file.write(content)
      client, transport = session([(201, {"version": "2026.10.11"})])
      self.assertEqual(client.uploadVersion("motorcityonline-fordite", "2026.10.11", path, "MotorCityOnline.zip"),
                       {"version": "2026.10.11"})
    sent = transport.requests[0]
    parts = urlsplit(sent.url)
    self.assertEqual((sent.method, parts.path), ("POST", "/api/admin/packages/motorcityonline-fordite/versions"))
    self.assertEqual(parse_qs(parts.query), {"version": ["2026.10.11"], "fileName": ["MotorCityOnline.zip"]})
    self.assertEqual(sent.headers["X-Content-SHA256"], hashlib.sha256(content).hexdigest())
    self.assertEqual(sent.headers["Content-Length"], str(len(content)))
    self.assertEqual(transport.bodies[0], content)

  def testNamesAreEscapedInThePath(self):
    client, transport = session([(200, {"server": "Gates of Qeynos", "instructions": "x"})])
    client.instructions("Gates of Qeynos")
    self.assertEqual(urlsplit(transport.requests[0].url).path, "/api/admin/servers/Gates%20of%20Qeynos/instructions")

  def testARenameSendsTheNewNameAsJSON(self):
    client, transport = session([(200, {"renamed": {"from": "Nightseye", "to": "Khorium"}})])
    client.renameServer("Nightseye", "Khorium")
    self.assertEqual((transport.requests[0].method, urlsplit(transport.requests[0].url).path),
                     ("PUT", "/api/admin/servers/Nightseye/name"))
    self.assertEqual(json.loads(transport.bodies[0]), {"name": "Khorium"})

  def testACreatePostsTheNameLabelRoleCategoryAndDescriptionAsJSON(self):
    created = {"name": "fake-login", "label": "Login", "role": "optionalPlugin", "category": "Login",
               "description": "Signs in.", "versions": [], "editions": []}
    client, transport = session([(201, created)])
    self.assertEqual(client.createPackage("fake-login", "Login", "optionalPlugin", "Login", "Signs in."), created)
    self.assertEqual((transport.requests[0].method, urlsplit(transport.requests[0].url).path),
                     ("POST", "/api/admin/packages"))
    self.assertEqual(json.loads(transport.bodies[0]),
                     {"name": "fake-login", "label": "Login", "role": "optionalPlugin", "category": "Login",
                      "description": "Signs in."})

  def testAnAttachNamesThePackageGameAndVariantInThePath(self):
    attached = {"attached": {"package": "everquest-peridot", "game": "EverQuest", "variant": "pop"}}
    client, transport = session([(200, attached), (200, {"detached": attached["attached"]})])
    self.assertEqual(client.attachPackage("everquest-peridot", "EverQuest", "pop"), attached)
    client.detachPackage("everquest-peridot", "EverQuest", "pop")
    self.assertEqual([(sent.method, urlsplit(sent.url).path) for sent in transport.requests], [
      ("PUT", "/api/admin/packages/everquest-peridot/editions/EverQuest/pop"),
      ("DELETE", "/api/admin/packages/everquest-peridot/editions/EverQuest/pop")])

  def testCharacterMovesAreListedMadeAndReturnedUnderTheServerAndPlayer(self):
    moves = [{"characterName": "Drek", "from": "THRALL2", "to": "thrall", "movedAt": "now", "returnedAt": None}]
    client, transport = session([(200, {"moves": moves}), (201, {"moved": [{"characterName": "Drek", "from": "THRALL2"}]}),
                                 (200, {"returned": [{"characterName": "Drek", "to": "THRALL2"}]})])
    self.assertEqual(client.characterMoves("Old Realm", "thrall"), moves)
    self.assertEqual(client.mergeCharacters("Old Realm", "thrall"), [{"characterName": "Drek", "from": "THRALL2"}])
    self.assertEqual(client.returnCharacters("Old Realm", "thrall"), [{"characterName": "Drek", "to": "THRALL2"}])
    self.assertEqual([(sent.method, urlsplit(sent.url).path) for sent in transport.requests], [
      ("GET", "/api/admin/servers/Old%20Realm/players/thrall/characterMoves"),
      ("POST", "/api/admin/servers/Old%20Realm/players/thrall/characterMoves"),
      ("DELETE", "/api/admin/servers/Old%20Realm/players/thrall/characterMoves")])

  def testPluginPublishersAreListedAddedAndRemovedForTheSite(self):
    listed = [{"pluginPublisherID": 3, "repositoryName": "Owner/plugins", "repositoryID": 77,
               "workflowPath": ".github/workflows/publish.yml", "ref": "refs/heads/main"}]
    client, transport = session([(200, {"publishers": listed}), (201, {"pluginPublisherID": 4}), (200, {"removed": "Owner/plugins"})])
    self.assertEqual(client.listPluginPublishers(), listed)
    self.assertEqual(client.addPluginPublisher("Owner/plugins", "77", ".github/workflows/publish.yml", "main"),
                     {"pluginPublisherID": 4})
    self.assertEqual(client.removePluginPublisher(3), {"removed": "Owner/plugins"})
    self.assertEqual([(sent.method, urlsplit(sent.url).path) for sent in transport.requests], [
      ("GET", "/api/admin/pluginPublishers"), ("POST", "/api/admin/pluginPublishers"),
      ("DELETE", "/api/admin/pluginPublishers/3")])
    self.assertEqual(json.loads(transport.bodies[1]), {"repositoryName": "Owner/plugins", "repositoryID": "77",
                                                       "workflowPath": ".github/workflows/publish.yml", "branch": "main"})

  def testEditionsAreListedFromTheirKey(self):
    editions = [{"game": "World of Warcraft", "variant": "classic", "edition": "Classic (1.12.1)", "servers": ["Arcanite"],
                 "packages": ["worldofwarcraft-arcanite"]}]
    client, transport = session([(200, {"editions": editions})])
    self.assertEqual(client.listEditions(), editions)
    self.assertEqual(urlsplit(transport.requests[0].url).path, "/api/admin/editions")

  def testADeleteNamesThePackageInThePath(self):
    client, transport = session([(200, {"deleted": {"package": "wow-1.12.1-pristine", "versions": 1}})])
    self.assertEqual(client.deletePackage("wow-1.12.1-pristine"), {"deleted": {"package": "wow-1.12.1-pristine", "versions": 1}})
    self.assertEqual((transport.requests[0].method, urlsplit(transport.requests[0].url).path),
                     ("DELETE", "/api/admin/packages/wow-1.12.1-pristine"))

  def testInstructionsAreSentAsJSON(self):
    client, transport = session([(200, {"server": "Fordite", "instructions": "## Install\n"})])
    client.setInstructions("Fordite", "## Install\n")
    self.assertEqual(transport.requests[0].method, "PUT")
    self.assertEqual(json.loads(transport.bodies[0]), {"instructions": "## Install\n"})

  def testTheSitesRefusalIsRaisedWithItsReasonAndNoToken(self):
    client, _ = session([(409, {"error": "motorcityonline-fordite already has version 2026.10.11."})])
    with self.assertRaises(AmmoliteError) as raised:
      client.deleteVersion("motorcityonline-fordite", "2026.10.11")
    self.assertEqual(str(raised.exception), "DELETE /packages/motorcityonline-fordite/versions/2026.10.11 answered 409: "
                     "motorcityonline-fordite already has version 2026.10.11.")
    self.assertNotIn(token, str(raised.exception))

  def testAnAnswerThatIsNotJSONIsAnError(self):
    client, _ = session([(502, b"<html>Bad Gateway</html>")])
    with self.assertRaisesRegex(AmmoliteError, "answered 502 without JSON"):
      client.listPackages()

  def testTheCredentialIsNamedForTheSitesHost(self):
    self.assertEqual(credentialPath("https://ammolite.unseencolor.com:1996"), "services/ammoliteAPI/ammolite.unseencolor.com")


if __name__ == "__main__":
  unittest.main()
