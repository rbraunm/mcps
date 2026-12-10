"""The SSH framing and host key checks against a local socket pair and a generated RSA key."""
import hashlib
import socket
import unittest

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from facetClient.legacySSH import LegacySSH, LegacySSHError, Reader, encodeMPInt, encodeNameList, encodeString


def connectedPair():
  clientSocket, serverSocket = socket.socketpair()
  clientSocket.settimeout(5)
  serverSocket.settimeout(5)
  client = LegacySSH("client", clientSocket)
  server = LegacySSH("server", serverSocket)
  key, vector, macKey = bytes(range(16)), bytes(range(16, 32)), bytes(range(32, 52))
  client.encryptor = Cipher(algorithms.AES(key), modes.CBC(vector)).encryptor()
  server.decryptor = Cipher(algorithms.AES(key), modes.CBC(vector)).decryptor()
  client.macKeyOut = macKey
  server.macKeyIn = macKey
  return client, server


class EncodingTests(unittest.TestCase):
  def testMPIntMatchesTheRFCExamples(self):
    self.assertEqual(encodeMPInt(0), bytes.fromhex("00000000"))
    self.assertEqual(encodeMPInt(0x9a378f9b2e332a7), bytes.fromhex("0000000809a378f9b2e332a7"))
    self.assertEqual(encodeMPInt(0x80), bytes.fromhex("000000020080"))

  def testReaderReadsWhatTheEncodersWrite(self):
    reader = Reader(encodeString(b"abc") + encodeMPInt(0x80) + encodeNameList(["one", "two"]) + b"\x07")
    self.assertEqual(reader.string(), b"abc")
    self.assertEqual(reader.mpint(), 0x80)
    self.assertEqual(reader.nameList(), ["one", "two"])
    self.assertEqual(reader.byte(), 7)

  def testReaderRefusesAFieldLongerThanTheMessage(self):
    with self.assertRaises(LegacySSHError):
      Reader(b"\x00\x00\x00\x09abc").string()


class PacketTests(unittest.TestCase):
  def testEncryptedPacketsArriveIntact(self):
    client, server = connectedPair()
    for payload in (b"\x5e", bytes(range(200)), b"x" * 1000):
      client.sendPacket(payload)
      self.assertEqual(server.receivePacket(), payload)

  def testPlainPacketsArriveIntact(self):
    clientSocket, serverSocket = socket.socketpair()
    client, server = LegacySSH("client", clientSocket), LegacySSH("server", serverSocket)
    client.sendPacket(b"hello")
    self.assertEqual(server.receivePacket(), b"hello")

  def testATamperedPacketFailsItsIntegrityCheck(self):
    client, server = connectedPair()
    client.socket.close()
    wire, tap = socket.socketpair()
    client.socket = wire
    client.sendPacket(b"payload")
    damaged = bytearray(tap.recv(4096))
    damaged[20] ^= 1
    server.socket.close()
    receiving, feed = socket.socketpair()
    receiving.settimeout(5)
    server.socket = receiving
    feed.sendall(bytes(damaged))
    with self.assertRaisesRegex(LegacySSHError, "integrity"):
      server.receivePacket()


class HostKeyTests(unittest.TestCase):
  def setUp(self):
    self.privateKey = rsa.generate_private_key(65537, 2048)
    numbers = self.privateKey.public_key().public_numbers()
    self.blob = encodeString(b"ssh-rsa") + encodeMPInt(numbers.e) + encodeMPInt(numbers.n)
    self.exchangeHash = hashlib.sha1(b"exchange").digest()

  def sign(self, data):
    return encodeString(b"ssh-rsa") + encodeString(self.privateKey.sign(data, padding.PKCS1v15(), hashes.SHA1()))

  def testAValidSignatureIsAccepted(self):
    LegacySSH.verifyHostKey(self.blob, self.sign(self.exchangeHash), self.exchangeHash)

  def testASignatureOverAnotherHashIsRefused(self):
    with self.assertRaisesRegex(LegacySSHError, "does not match"):
      LegacySSH.verifyHostKey(self.blob, self.sign(hashlib.sha1(b"other").digest()), self.exchangeHash)

  def testAKeyOfAnotherTypeIsRefused(self):
    with self.assertRaisesRegex(LegacySSHError, "not an ssh-rsa key"):
      LegacySSH.verifyHostKey(encodeString(b"ssh-ed25519") + encodeString(b"k"), b"", self.exchangeHash)


if __name__ == "__main__":
  unittest.main()
