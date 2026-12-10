"""A minimal SSH 2 client for HP Comware 5 switches, whose SSH server offers only diffie-hellman-group14-sha1, the
ssh-rsa host key, aes128-cbc and hmac-sha1, none of which paramiko still implements. It does password login and one
interactive shell channel with a pseudo-terminal, and nothing else; every other algorithm is refused."""
import hashlib
import hmac
import os
import socket
import struct

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

clientVersion = b"SSH-2.0-facet"
kexAlgorithm = "diffie-hellman-group14-sha1"
hostKeyAlgorithm = "ssh-rsa"
cipherAlgorithm = "aes128-cbc"
macAlgorithm = "hmac-sha1"
blockSize = 16
macSize = 20
maxPacketSize = 35000
channelWindow = 1 << 21
groupPrime = int(
  "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DD"
  "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
  "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
  "83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
  "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
  "15728E5A8AACAA68FFFFFFFFFFFFFFFF", 16)
groupGenerator = 2

disconnectMessage = 1
ignoreMessage = 2
unimplementedMessage = 3
debugMessage = 4
serviceRequestMessage = 5
serviceAcceptMessage = 6
kexInitMessage = 20
newKeysMessage = 21
kexDHInitMessage = 30
kexDHReplyMessage = 31
userAuthRequestMessage = 50
userAuthFailureMessage = 51
userAuthSuccessMessage = 52
userAuthBannerMessage = 53
globalRequestMessage = 80
requestFailureMessage = 82
channelOpenMessage = 90
channelOpenConfirmationMessage = 91
channelOpenFailureMessage = 92
channelWindowAdjustMessage = 93
channelDataMessage = 94
channelExtendedDataMessage = 95
channelEOFMessage = 96
channelCloseMessage = 97
channelRequestMessage = 98
channelSuccessMessage = 99
channelFailureMessage = 100


class LegacySSHError(Exception):
  pass


def encodeString(value):
  return struct.pack(">I", len(value)) + value


def encodeMPInt(value):
  length = 0 if value == 0 else (value.bit_length() + 8) // 8
  return encodeString(value.to_bytes(length, "big"))


def encodeNameList(names):
  return encodeString(",".join(names).encode("ascii"))


class Reader:
  def __init__(self, data):
    self.data = data
    self.offset = 0

  def take(self, count):
    if self.offset + count > len(self.data):
      raise LegacySSHError("a message from the server is shorter than its fields")
    chunk = self.data[self.offset:self.offset + count]
    self.offset += count
    return chunk

  def byte(self):
    return self.take(1)[0]

  def integer(self):
    return struct.unpack(">I", self.take(4))[0]

  def string(self):
    return self.take(self.integer())

  def mpint(self):
    return int.from_bytes(self.string(), "big")

  def nameList(self):
    return self.string().decode("ascii").split(",")

  def rest(self):
    return self.data[self.offset:]


class LegacySSH:
  def __init__(self, address, connection):
    self.address = address
    self.socket = connection
    self.sequenceOut = 0
    self.sequenceIn = 0
    self.encryptor = None
    self.decryptor = None
    self.macKeyOut = None
    self.macKeyIn = None
    self.buffer = b""
    self.sessionID = None
    self.hostKeyBlob = None
    self.remoteChannel = None
    self.remoteWindow = 0
    self.localWindow = channelWindow
    self.remoteMaxPacket = 0

  def close(self):
    self.socket.close()

  def readExactly(self, count):
    while len(self.buffer) < count:
      chunk = self.socket.recv(65536)
      if not chunk:
        raise LegacySSHError(f"{self.address} closed the connection")
      self.buffer += chunk
    data, self.buffer = self.buffer[:count], self.buffer[count:]
    return data

  def readLine(self):
    while b"\n" not in self.buffer:
      chunk = self.socket.recv(65536)
      if not chunk:
        raise LegacySSHError(f"{self.address} closed the connection")
      self.buffer += chunk
    line, self.buffer = self.buffer.split(b"\n", 1)
    return line.rstrip(b"\r")

  def sendPacket(self, payload):
    blockLength = blockSize if self.encryptor else 8
    paddingLength = blockLength - ((5 + len(payload)) % blockLength)
    if paddingLength < 4:
      paddingLength += blockLength
    packet = struct.pack(">IB", 1 + len(payload) + paddingLength, paddingLength) + payload + os.urandom(paddingLength)
    if self.encryptor:
      mac = hmac.new(self.macKeyOut, struct.pack(">I", self.sequenceOut) + packet, hashlib.sha1).digest()
      packet = self.encryptor.update(packet) + mac
    self.sequenceOut = (self.sequenceOut + 1) & 0xFFFFFFFF
    self.socket.sendall(packet)

  def receivePacket(self):
    if self.decryptor:
      first = self.decryptor.update(self.readExactly(blockSize))
      length = struct.unpack(">I", first[:4])[0]
      if length > maxPacketSize or (length + 4) % blockSize:
        raise LegacySSHError("the server sent a packet of an invalid size")
      packet = first + self.decryptor.update(self.readExactly(length + 4 - blockSize))
      mac = self.readExactly(macSize)
      expected = hmac.new(self.macKeyIn, struct.pack(">I", self.sequenceIn) + packet, hashlib.sha1).digest()
      if not hmac.compare_digest(mac, expected):
        raise LegacySSHError("a packet from the server failed its integrity check")
    else:
      header = self.readExactly(4)
      length = struct.unpack(">I", header)[0]
      if length > maxPacketSize:
        raise LegacySSHError("the server sent a packet of an invalid size")
      packet = header + self.readExactly(length)
    self.sequenceIn = (self.sequenceIn + 1) & 0xFFFFFFFF
    paddingLength = packet[4]
    return packet[5:len(packet) - paddingLength]

  def receiveMessage(self):
    while True:
      payload = self.receivePacket()
      kind = payload[0]
      if kind in (ignoreMessage, debugMessage, userAuthBannerMessage):
        continue
      if kind == disconnectMessage:
        reader = Reader(payload[1:])
        reader.integer()
        raise LegacySSHError(f"the server disconnected: {reader.string().decode('ascii', 'replace')}")
      if kind == unimplementedMessage:
        raise LegacySSHError("the server did not understand a message")
      return payload

  def exchangeVersions(self):
    self.socket.sendall(clientVersion + b"\r\n")
    for _ in range(32):
      line = self.readLine()
      if line.startswith(b"SSH-"):
        if not line.startswith((b"SSH-2.0-", b"SSH-1.99-")):
          raise LegacySSHError(f"the server speaks {line.decode('ascii', 'replace')}, not SSH 2")
        return line
    raise LegacySSHError("the server sent no version line")

  def negotiate(self):
    cookie = os.urandom(16)
    clientInit = bytes([kexInitMessage]) + cookie + encodeNameList([kexAlgorithm]) + encodeNameList([hostKeyAlgorithm]) \
      + encodeNameList([cipherAlgorithm]) * 2 + encodeNameList([macAlgorithm]) * 2 + encodeNameList(["none"]) * 2 \
      + encodeNameList([]) * 2 + b"\x00" + struct.pack(">I", 0)
    self.sendPacket(clientInit)
    serverInit = self.receiveMessage()
    if serverInit[0] != kexInitMessage:
      raise LegacySSHError("the server did not start key exchange")
    reader = Reader(serverInit[17:])
    offers = [reader.nameList() for _ in range(8)]
    wanted = [kexAlgorithm, hostKeyAlgorithm, cipherAlgorithm, cipherAlgorithm, macAlgorithm, macAlgorithm]
    for offered, name in zip(offers[:6], wanted):
      if name not in offered:
        raise LegacySSHError(f"the server does not offer {name}")
    return clientInit, serverInit

  def exchangeKeys(self, serverVersion, clientInit, serverInit):
    exponent = int.from_bytes(os.urandom(64), "big") | (1 << 511)
    e = pow(groupGenerator, exponent, groupPrime)
    self.sendPacket(bytes([kexDHInitMessage]) + encodeMPInt(e))
    reply = self.receiveMessage()
    if reply[0] != kexDHReplyMessage:
      raise LegacySSHError("the server did not answer the key exchange")
    reader = Reader(reply[1:])
    hostKeyBlob = reader.string()
    f = reader.mpint()
    signature = reader.string()
    if not 1 < f < groupPrime - 1:
      raise LegacySSHError("the server sent an invalid key exchange value")
    shared = pow(f, exponent, groupPrime)
    exchangeHash = hashlib.sha1(encodeString(clientVersion) + encodeString(serverVersion) + encodeString(clientInit)
      + encodeString(serverInit) + encodeString(hostKeyBlob) + encodeMPInt(e) + encodeMPInt(f)
      + encodeMPInt(shared)).digest()
    self.verifyHostKey(hostKeyBlob, signature, exchangeHash)
    self.hostKeyBlob = hostKeyBlob
    self.sessionID = exchangeHash
    self.sendPacket(bytes([newKeysMessage]))
    if self.receiveMessage()[0] != newKeysMessage:
      raise LegacySSHError("the server did not activate its keys")

    def derive(letter):
      return hashlib.sha1(encodeMPInt(shared) + exchangeHash + letter + self.sessionID).digest()

    self.macKeyOut = derive(b"E")
    self.macKeyIn = derive(b"F")
    self.encryptor = Cipher(algorithms.AES(derive(b"C")[:16]), modes.CBC(derive(b"A")[:16])).encryptor()
    self.decryptor = Cipher(algorithms.AES(derive(b"D")[:16]), modes.CBC(derive(b"B")[:16])).decryptor()

  @staticmethod
  def verifyHostKey(hostKeyBlob, signature, exchangeHash):
    keyReader = Reader(hostKeyBlob)
    if keyReader.string() != hostKeyAlgorithm.encode("ascii"):
      raise LegacySSHError("the host key is not an ssh-rsa key")
    publicExponent = keyReader.mpint()
    modulus = keyReader.mpint()
    signatureReader = Reader(signature)
    if signatureReader.string() != hostKeyAlgorithm.encode("ascii"):
      raise LegacySSHError("the host key signature is not ssh-rsa")
    key = rsa.RSAPublicNumbers(publicExponent, modulus).public_key()
    try:
      key.verify(signatureReader.string(), exchangeHash, padding.PKCS1v15(), hashes.SHA1())
    except InvalidSignature:
      raise LegacySSHError("the host key signature does not match the key exchange") from None

  def login(self, userName, password):
    self.sendPacket(bytes([serviceRequestMessage]) + encodeString(b"ssh-userauth"))
    if self.receiveMessage()[0] != serviceAcceptMessage:
      raise LegacySSHError("the server refused the authentication service")
    self.sendPacket(bytes([userAuthRequestMessage]) + encodeString(userName.encode("utf-8")) + encodeString(b"ssh-connection")
      + encodeString(b"password") + b"\x00" + encodeString(password.encode("utf-8")))
    reply = self.receiveMessage()
    if reply[0] == userAuthFailureMessage:
      raise LegacySSHError(f"{self.address} refused the login for {userName}")
    if reply[0] != userAuthSuccessMessage:
      raise LegacySSHError(f"the server answered the login with message {reply[0]}")

  def openShell(self, columns=200, rows=500):
    self.sendPacket(bytes([channelOpenMessage]) + encodeString(b"session") + struct.pack(">III", 0, channelWindow, 32768))
    reply = self.receiveMessage()
    if reply[0] == channelOpenFailureMessage:
      raise LegacySSHError("the server refused to open a session")
    if reply[0] != channelOpenConfirmationMessage:
      raise LegacySSHError(f"the server answered the session request with message {reply[0]}")
    reader = Reader(reply[1:])
    reader.integer()
    self.remoteChannel = reader.integer()
    self.remoteWindow = reader.integer()
    self.remoteMaxPacket = reader.integer()
    self.requestChannel(b"pty-req", encodeString(b"vt100") + struct.pack(">IIII", columns, rows, 0, 0) + encodeString(b"\x00"))
    self.requestChannel(b"shell", b"")

  def requestChannel(self, name, body):
    self.sendPacket(bytes([channelRequestMessage]) + struct.pack(">I", self.remoteChannel) + encodeString(name) + b"\x01" + body)
    while True:
      reply = self.receiveMessage()
      if reply[0] == channelSuccessMessage:
        return
      if reply[0] == channelFailureMessage:
        raise LegacySSHError(f"the server refused the {name.decode('ascii')} request")
      self.handleChannelMessage(reply)

  def handleChannelMessage(self, message):
    """Returns the data in a channel data message and None for anything else."""
    kind = message[0]
    if kind == channelDataMessage:
      reader = Reader(message[1:])
      reader.integer()
      data = reader.string()
      self.localWindow -= len(data)
      if self.localWindow < channelWindow // 2:
        self.sendPacket(bytes([channelWindowAdjustMessage]) + struct.pack(">II", self.remoteChannel, channelWindow - self.localWindow))
        self.localWindow = channelWindow
      return data
    if kind == channelWindowAdjustMessage:
      reader = Reader(message[1:])
      reader.integer()
      self.remoteWindow += reader.integer()
      return None
    if kind == globalRequestMessage:
      reader = Reader(message[1:])
      reader.string()
      if reader.byte():
        self.sendPacket(bytes([requestFailureMessage]))
      return None
    if kind in (channelEOFMessage, channelCloseMessage):
      raise LegacySSHError("the server closed the session")
    if kind == channelExtendedDataMessage:
      reader = Reader(message[1:])
      reader.integer()
      reader.integer()
      return reader.string()
    return None

  def send(self, text):
    data = text.encode("ascii")
    while data:
      if self.remoteWindow <= 0:
        if self.handleChannelMessage(self.receiveMessage()):
          raise LegacySSHError("the server sent data while the client was sending")
        continue
      chunk = data[:min(len(data), self.remoteWindow, self.remoteMaxPacket)]
      self.sendPacket(bytes([channelDataMessage]) + struct.pack(">I", self.remoteChannel) + encodeString(chunk))
      self.remoteWindow -= len(chunk)
      data = data[len(chunk):]

  def receive(self):
    """Blocks for the next data from the shell, or returns None when the timeout passes."""
    try:
      while True:
        data = self.handleChannelMessage(self.receiveMessage())
        if data is not None:
          return data
    except socket.timeout:
      return None


def connect(address, userName, password, hostKeyCheck, port=22, timeout=30):
  """Opens an authenticated shell. hostKeyCheck(hostKeyBlob) raises when the host key is not trusted."""
  session = LegacySSH(address, socket.create_connection((address, port), timeout=timeout))
  try:
    serverVersion = session.exchangeVersions()
    clientInit, serverInit = session.negotiate()
    session.exchangeKeys(serverVersion, clientInit, serverInit)
    hostKeyCheck(session.hostKeyBlob)
    session.login(userName, password)
    session.openShell()
  except BaseException:
    session.close()
    raise
  return session
