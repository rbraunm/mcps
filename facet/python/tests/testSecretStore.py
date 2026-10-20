import ssl
import threading
import unittest
from unittest import mock

from facetClient.credentials import CredentialError
from facetClient.inventory import Host
from facetClient.secretStore import (SecretDeniedError, SecretNotFoundError, SecretStore, SecretStoreError,
  SecretStoreSealedError, SecretStoreUnreachableError, defaultStore, checkedOwnerPath, hostSecretPath, servicePath)
from standInOpenBao import StandInOpenBao


class FakeClock:
  def __init__(self):
    self.now = 1000.0

  def __call__(self):
    return self.now


class ServicePathTests(unittest.TestCase):
  def testOldTargetsMapToServicePaths(self):
    expected = {
      "sonicwall/192.0.2.1": "services/sonicwall/192.0.2.1",
      "grafana/facetToken": "services/grafana/facetToken",
      "ammoliteAPI/ammolite.unseencolor.com": "services/ammoliteAPI/ammolite.unseencolor.com",
      "githubRead/AmmolitePreservation": "services/githubRead/AmmolitePreservation",
    }
    for target, path in expected.items():
      self.assertEqual(servicePath(target), path)

  def testCharactersOutsideThePathAlphabetBecomeUnderscores(self):
    self.assertEqual(servicePath("a b/c:d@e"), "services/a_b/c_d_e")

  def testHostSecretsLiveUnderTheHost(self):
    self.assertEqual(hostSecretPath("feldspar", "claude"), "hosts/feldspar/claude")
    self.assertEqual(hostSecretPath("onyx", "zabbixPsk"), "hosts/onyx/zabbixPsk")


class OwnerPathTests(unittest.TestCase):
  host = Host(name="onyx", address="onyx.example", operatingSystem="linux", shell="bash", domain=None, purpose=None)

  def testTheHostsOwnPathIsAccepted(self):
    self.assertEqual(checkedOwnerPath(self.host, "hosts/onyx/owner"), "hosts/onyx/owner")

  def testOtherPathsAndCredentialManagerTargetsAreRefused(self):
    for path in ("ssh/onyx.example", "hosts/feldspar/owner", "hosts/onyx/claude", "services/x"):
      with self.assertRaises(SecretStoreError) as caught:
        checkedOwnerPath(self.host, path)
      self.assertIn("hosts/onyx/owner", str(caught.exception))


class SecretStoreTests(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.bao = StandInOpenBao()

  @classmethod
  def tearDownClass(cls):
    cls.bao.close()

  def setUp(self):
    self.bao.requests.clear()
    self.bao.scripted.clear()
    self.bao.secrets.clear()
    self.bao.tokens.clear()
    self.bao.deniedNames.clear()
    self.bao.logins = 0
    self.bao.sealed = False
    self.bao.leaseSeconds = 3600
    self.clock = FakeClock()
    self.sleeps = []
    self.store = self.newStore()

  def newStore(self, roleID="role-1", secretID="secret-1"):
    return SecretStore(self.bao.address, "workstation", sslContext=self.bao.trustingContext(),
      readAppRole=lambda target: self.appRoleRead(target, roleID, secretID), clock=self.clock, sleep=self.sleeps.append)

  def appRoleRead(self, target, roleID, secretID):
    self.assertEqual(target, "openbao/approle/workstation")
    return roleID, secretID

  def testReadReturnsTheFieldsAfterOneLogin(self):
    self.bao.secrets["hosts/feldspar/claude"] = {"username": "claude", "password": "pw"}
    self.assertEqual(self.store.read("hosts/feldspar/claude"), {"username": "claude", "password": "pw"})
    self.assertEqual(self.store.read("hosts/feldspar/claude"), {"username": "claude", "password": "pw"})
    self.assertEqual(self.bao.logins, 1)
    self.assertEqual(self.bao.requests[1][2], "token-1")

  def testTokenIsRenewedByLoginShortlyBeforeItsLeaseEnds(self):
    self.bao.leaseSeconds = 100
    self.bao.secrets["services/x"] = {"username": "u", "password": "p"}
    self.store.read("services/x")
    self.clock.now += 89
    self.store.read("services/x")
    self.assertEqual(self.bao.logins, 1)
    self.clock.now += 2
    self.store.read("services/x")
    self.assertEqual(self.bao.logins, 2)
    self.assertEqual(self.bao.requests[-1][2], "token-2")

  def testWriteLoginStoresTheFieldsAndReadLoginReturnsThem(self):
    key = "-----BEGIN KEY-----\nabc\n-----END KEY-----\n"
    self.store.writeLogin("hosts/a/claude", "claude", key, "note")
    self.assertEqual(self.bao.secrets["hosts/a/claude"], {"username": "claude", "password": key, "comment": "note"})
    self.assertEqual(self.store.readLogin("hosts/a/claude"), ("claude", key))

  def testListReturnsTheChildKeys(self):
    self.bao.secrets["hosts/a/claude"] = {}
    self.bao.secrets["hosts/a/owner"] = {}
    self.bao.secrets["hosts/b/claude"] = {}
    self.assertEqual(self.store.list("hosts"), ["a/", "b/"])
    self.assertEqual(self.store.list("hosts/a"), ["claude", "owner"])

  def testDeleteRemovesTheSecretAndHasSeesIt(self):
    self.bao.secrets["hosts/a/owner"] = {"username": "u", "password": "p"}
    self.assertTrue(self.store.has("hosts/a/owner"))
    self.store.delete("hosts/a/owner")
    self.assertFalse(self.store.has("hosts/a/owner"))

  def testMissingSecretIsNotFound(self):
    with self.assertRaises(SecretNotFoundError) as caught:
      self.store.read("hosts/none/claude")
    self.assertIn("hosts/none/claude", str(caught.exception))

  def testDeniedPathIsPermissionDeniedWithoutTheSecret(self):
    self.bao.secrets["hosts/a/claude"] = {"username": "u", "password": "topsecret"}
    self.bao.deniedNames.add("hosts/a/claude")
    with self.assertRaises(SecretDeniedError) as caught:
      self.store.read("hosts/a/claude")
    self.assertNotIn("topsecret", str(caught.exception))
    self.assertIn("permission denied", str(caught.exception))

  def testWrongSecretIDIsALoginDenialThatNamesNeitherID(self):
    store = self.newStore(secretID="wrong-secret-id")
    with self.assertRaises(SecretStoreError) as caught:
      store.read("hosts/a/claude")
    message = str(caught.exception)
    self.assertNotIn("wrong-secret-id", message)
    self.assertNotIn("role-1", message)
    self.assertEqual(self.bao.logins, 0)

  def testSealedServerIsItsOwnError(self):
    self.bao.sealed = True
    with self.assertRaises(SecretStoreSealedError) as caught:
      self.store.read("hosts/a/claude")
    self.assertIn("sealed", str(caught.exception))
    self.assertEqual(len(self.bao.requests), 1)

  def testMissingAppRoleCredentialFailsLoudWithoutAnyRequest(self):
    def missing(target):
      raise CredentialError("no generic credential named x")
    store = SecretStore(self.bao.address, "workstation", sslContext=self.bao.trustingContext(), readAppRole=missing)
    with self.assertRaises(SecretStoreError) as caught:
      store.read("hosts/a/claude")
    self.assertIn("AppRole credential", str(caught.exception))
    self.assertEqual(self.bao.requests, [])

  def testServerErrorsAreRetriedThenSucceed(self):
    self.bao.secrets["services/x"] = {"username": "u", "password": "p"}
    self.store.read("services/x")
    self.bao.scripted.extend([(502, {"errors": ["bad gateway"]}), (500, None)])
    self.assertEqual(self.store.read("services/x"), {"username": "u", "password": "p"})
    self.assertEqual(self.sleeps, [1.0, 2.0])

  def testPersistentServerErrorRaisesAfterThreeAttemptsWithoutFallback(self):
    self.bao.secrets["services/x"] = {"username": "u", "password": "p"}
    self.store.read("services/x")
    self.bao.scripted.extend([(500, None)] * 3)
    with self.assertRaises(SecretStoreError) as caught:
      self.store.read("services/x")
    self.assertIn("500", str(caught.exception))
    self.assertEqual(len(self.bao.requests), 1 + 1 + 3)

  def testForbiddenIsNotRetried(self):
    self.bao.secrets["services/x"] = {}
    self.store.read("services/x")
    self.bao.scripted.append((403, {"errors": ["permission denied"]}))
    with self.assertRaises(SecretDeniedError):
      self.store.read("services/x")
    self.assertEqual(self.sleeps, [])

  def testUnreachableServerRaisesAfterRetries(self):
    store = SecretStore("https://127.0.0.1:1", "workstation", sslContext=self.bao.trustingContext(),
      readAppRole=lambda target: ("r", "s"), clock=self.clock, sleep=self.sleeps.append)
    with self.assertRaises(SecretStoreUnreachableError):
      store.read("hosts/a/claude")
    self.assertEqual(len(self.sleeps), 2)

  def testUntrustedCertificateIsRefused(self):
    store = SecretStore(self.bao.address, "workstation", sslContext=ssl.create_default_context(),
      readAppRole=lambda target: ("role-1", "secret-1"), clock=self.clock, sleep=self.sleeps.append)
    with self.assertRaises(SecretStoreUnreachableError) as caught:
      store.read("hosts/a/claude")
    self.assertIn("TLS", str(caught.exception))
    self.assertEqual(self.bao.requests, [])

  def testLoginAnswerWithoutATokenIsAnError(self):
    self.bao.scripted.append((200, {"auth": {"lease_duration": 60}}))
    with self.assertRaises(SecretStoreError) as caught:
      self.store.read("hosts/a/claude")
    self.assertIn("client token", str(caught.exception))

  def testReadAnswerWithoutDataIsMalformed(self):
    self.store.currentToken()
    self.bao.scripted.append((200, {"data": {}}))
    with self.assertRaises(SecretStoreError) as caught:
      self.store.read("hosts/a/claude")
    self.assertIn("malformed", str(caught.exception))

  def testReadLoginNamesMissingFieldsButNoValues(self):
    self.bao.secrets["services/tokenOnly"] = {"password": "topsecret"}
    with self.assertRaises(SecretStoreError) as caught:
      self.store.readLogin("services/tokenOnly")
    self.assertIn("username", str(caught.exception))
    self.assertNotIn("topsecret", str(caught.exception))

  def testInvalidPathsAreRefusedBeforeAnyRequest(self):
    for path in ("", "/hosts/a", "hosts/a/", "hosts/../a", "hosts/a b", "hosts//a"):
      with self.assertRaises(SecretStoreError):
        self.store.read(path)
    self.assertEqual(self.bao.requests, [])

  def testParallelReadsShareOneLogin(self):
    self.bao.secrets["services/x"] = {"username": "u", "password": "p"}
    results = []
    barrier = threading.Barrier(8)

    def reader():
      barrier.wait()
      results.append(self.store.read("services/x"))

    threads = [threading.Thread(target=reader) for _ in range(8)]
    for thread in threads:
      thread.start()
    for thread in threads:
      thread.join()
    self.assertEqual(results, [{"username": "u", "password": "p"}] * 8)
    self.assertEqual(self.bao.logins, 1)


class ConstructionTests(unittest.TestCase):
  def testPlainHTTPAddressIsRefused(self):
    with self.assertRaises(SecretStoreError):
      SecretStore("http://corundum:8200", "workstation")

  def testEmptyWorkstationIsRefused(self):
    with self.assertRaises(SecretStoreError):
      SecretStore("https://corundum:8200", "")

  def testDefaultStoreNeedsBothSettings(self):
    with mock.patch.dict("os.environ", {}, clear=True):
      with self.assertRaises(SecretStoreError) as caught:
        defaultStore()
    self.assertIn("facetOpenBaoAddress", str(caught.exception))
    with mock.patch.dict("os.environ", {"facetOpenBaoAddress": "https://corundum:8200"}, clear=True):
      with self.assertRaises(SecretStoreError) as caught:
        defaultStore()
    self.assertIn("facetWorkstation", str(caught.exception))


if __name__ == "__main__":
  unittest.main()
