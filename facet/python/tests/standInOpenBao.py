"""A loopback OpenBao stand-in over real TLS: AppRole login with a TTL and KV v2 with seal, deny, and miss answers."""
import datetime
import ipaddress
import json
import ssl
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


def newCertificate(directory):
  key = ec.generate_private_key(ec.SECP256R1())
  name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "standInOpenBao")])
  now = datetime.datetime.now(datetime.timezone.utc)
  certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
    .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(hours=1))
    .not_valid_after(now + datetime.timedelta(hours=1))
    .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
    .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
    .sign(key, hashes.SHA256()))
  certificatePath = f"{directory}/certificate.pem"
  keyPath = f"{directory}/key.pem"
  with open(certificatePath, "wb") as target:
    target.write(certificate.public_bytes(serialization.Encoding.PEM))
  with open(keyPath, "wb") as target:
    target.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
      serialization.NoEncryption()))
  return certificatePath, keyPath


class Handler(BaseHTTPRequestHandler):
  def log_message(self, *arguments):
    pass

  def answer(self, status, body=None):
    payload = json.dumps(body).encode("utf-8") if body is not None else b""
    self.send_response(status)
    self.send_header("Content-Length", str(len(payload)))
    self.end_headers()
    self.wfile.write(payload)

  def handle(self):
    try:
      super().handle()
    except (ConnectionError, ssl.SSLError):
      pass

  def serve(self):
    state = self.server.state
    body = None
    length = int(self.headers.get("Content-Length", 0))
    if length:
      body = json.loads(self.rfile.read(length))
    with state.lock:
      state.requests.append((self.command, self.path, self.headers.get("X-Vault-Token"), body))
      scripted = state.scripted.pop(0) if state.scripted else None
      if scripted is not None:
        status, scriptedBody = scripted
        return self.answer(status, scriptedBody)
      if state.sealed:
        return self.answer(503, {"errors": []})
      return self.route(state, body)

  def route(self, state, body):
    path = self.path.split("?")[0]
    if path == "/v1/auth/approle/login":
      if self.command != "POST" or body.get("role_id") != state.roleID or body.get("secret_id") != state.secretID:
        return self.answer(400, {"errors": ["invalid role or secret ID"]})
      state.logins += 1
      token = f"token-{state.logins}"
      state.tokens.add(token)
      return self.answer(200, {"auth": {"client_token": token, "lease_duration": state.leaseSeconds}})
    if self.headers.get("X-Vault-Token") not in state.tokens:
      return self.answer(403, {"errors": ["permission denied"]})
    if path.startswith("/v1/secret/data/"):
      name = path[len("/v1/secret/data/"):]
      if name in state.deniedNames:
        return self.answer(403, {"errors": ["1 error occurred: permission denied"]})
      if self.command == "GET":
        if name not in state.secrets:
          return self.answer(404, {"errors": []})
        return self.answer(200, {"data": {"data": state.secrets[name], "metadata": {"version": 1}}})
      if self.command == "POST":
        state.secrets[name] = body["data"]
        return self.answer(200, {"data": {"version": 1}})
    if path.startswith("/v1/secret/metadata/"):
      name = path[len("/v1/secret/metadata/"):].rstrip("/")
      if self.command == "LIST":
        keys = sorted({rest.split("/")[0] + ("/" if "/" in rest else "") for secret in state.secrets
          if secret.startswith(name + "/") for rest in [secret[len(name) + 1:]]})
        if not keys:
          return self.answer(404, {"errors": []})
        return self.answer(200, {"data": {"keys": keys}})
      if self.command == "DELETE":
        state.secrets.pop(name, None)
        return self.answer(204)
    return self.answer(404, {"errors": ["unsupported path"]})

  do_GET = do_POST = do_DELETE = do_LIST = serve


class StandInOpenBao:
  def __init__(self):
    self.lock = threading.Lock()
    self.requests = []
    self.scripted = []
    self.secrets = {}
    self.tokens = set()
    self.deniedNames = set()
    self.roleID = "role-1"
    self.secretID = "secret-1"
    self.leaseSeconds = 3600
    self.logins = 0
    self.sealed = False
    self.directory = tempfile.TemporaryDirectory()
    self.certificatePath, keyPath = newCertificate(self.directory.name)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(self.certificatePath, keyPath)
    self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    self.httpd.state = self
    self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
    self.address = f"https://127.0.0.1:{self.httpd.server_address[1]}"
    self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
    self.thread.start()

  def trustingContext(self):
    return ssl.create_default_context(cafile=self.certificatePath)

  def close(self):
    self.httpd.shutdown()
    self.httpd.server_close()
    self.directory.cleanup()
