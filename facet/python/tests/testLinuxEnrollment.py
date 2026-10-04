import io
import secrets
import subprocess
import unittest

import paramiko

from facetClient.credentials import readGenericCredential, writeGenericCredential
from facetClient.linuxEnrollment import EnrollmentError, linuxUserName, newKeyPair


class KeyPairTests(unittest.TestCase):
  def testPrivateKeyLoadsAndMatchesThePublicLine(self):
    privateText, publicLine = newKeyPair()
    key = paramiko.Ed25519Key.from_private_key(io.StringIO(privateText))
    keyType, keyData, comment = publicLine.split(" ")
    self.assertEqual((keyType, keyData, comment), ("ssh-ed25519", key.get_base64(), "claude@facet"))

  def testEveryPairIsNew(self):
    self.assertNotEqual(newKeyPair()[0], newKeyPair()[0])


class LinuxUserNameTests(unittest.TestCase):
  def testProxmoxPamRealmMapsToTheSystemAccount(self):
    self.assertEqual([linuxUserName(name) for name in ("root@pam", "strataadmin")], ["root", "strataadmin"])

  def testOtherRealmsAndDomainAccountsAreRefused(self):
    for name in ("admin@pve", "STRATA\\owner"):
      with self.assertRaises(EnrollmentError):
        linuxUserName(name)


class CredentialRoundTripTests(unittest.TestCase):
  def testWrittenKeyReadsBackExactly(self):
    target = f"facetTest/{secrets.token_hex(6)}"
    self.addCleanup(subprocess.run, ["cmdkey", f"/delete:{target}"], capture_output=True)
    privateText, _ = newKeyPair()
    writeGenericCredential(target, "claude", privateText, "facet test entry")
    self.assertEqual(readGenericCredential(target), ("claude", privateText))


if __name__ == "__main__":
  unittest.main()
