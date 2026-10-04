"""Gives Claude its own account on a Linux host, logging in once with the owner's stored login."""
import logging
import os
import secrets
import shlex

import paramiko
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from facetClient.credentials import readGenericCredential, writeGenericCredential
from facetClient.sshConnection import ConnectionFailure, SSHConnection, knownHostsPath, privateKeyPrefix

accountName = "claude"
pamRealmSuffix = "@pam"
rootTimeoutSeconds = 300
log = logging.getLogger(__name__)


class EnrollmentError(Exception):
  pass


def newKeyPair():
  """(privateKeyText, publicKeyLine) for a new ed25519 key, both in OpenSSH format."""
  privateKey = Ed25519PrivateKey.generate()
  privateText = privateKey.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
    serialization.NoEncryption()).decode("ascii")
  publicText = privateKey.public_key().public_bytes(serialization.Encoding.OpenSSH,
    serialization.PublicFormat.OpenSSH).decode("ascii")
  return privateText, f"{publicText} {accountName}@facet"


def linuxUserName(storedUserName):
  """The Linux account a stored login names; a Proxmox login's PAM realm (root@pam) is the system account."""
  if storedUserName.endswith(pamRealmSuffix):
    return storedUserName[:-len(pamRealmSuffix)]
  if "@" in storedUserName or "\\" in storedUserName:
    raise EnrollmentError(f"{storedUserName!r} is not a local Linux account name")
  return storedUserName


def accountScript(publicKey):
  """Root's part: sudo present, the claude account with only this key, and passwordless sudo for it."""
  sudoersPath = f"/etc/sudoers.d/{accountName}"
  return f"""set -e
if ! command -v sudo > /dev/null; then
  command -v apt-get > /dev/null || {{ echo "sudo is missing and there is no apt-get to install it" >&2; exit 30; }}
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q sudo > /dev/null
  echo installedSudo
fi
command -v useradd > /dev/null || {{ echo "useradd is missing" >&2; exit 31; }}
if ! id {accountName} > /dev/null 2>&1; then
  useradd --create-home --shell /bin/bash --comment "Claude service account" {accountName}
  echo createdAccount
fi
home=$(getent passwd {accountName} | cut -d: -f6)
install -d -m 700 -o {accountName} -g {accountName} "$home/.ssh"
printf '%s\\n' {shlex.quote(publicKey)} > "$home/.ssh/authorized_keys"
chown {accountName}:{accountName} "$home/.ssh/authorized_keys"
chmod 600 "$home/.ssh/authorized_keys"
printf '%s\\n' '{accountName} ALL=(ALL) NOPASSWD: ALL' > {sudoersPath}.facet
chmod 440 {sudoersPath}.facet
visudo -cqf {sudoersPath}.facet
mv -f {sudoersPath}.facet {sudoersPath}
"""


def runAsRoot(connection, ownerUser, secret, script):
  """Runs script as root over the owner's connection; sudo reads the owner's password from stdin, never the shell."""
  with connection.sftp() as sftp:
    scriptPath = f"{sftp.normalize('.')}/.facet-enroll-{secrets.token_hex(4)}.sh"
    with sftp.open(scriptPath, "wb") as scriptFile:
      scriptFile.write(script.encode("utf-8"))
  quotedPath = shlex.quote(scriptPath)
  runScript = f"sh -c 'exec sh \"$0\" < /dev/null' {quotedPath}"
  standardInput = b""
  if ownerUser == "root":
    command = runScript
  elif secret.startswith(privateKeyPrefix):
    command = f"sudo -n {runScript}"
  else:
    command = f"sudo -k -S -p '' {runScript}"
    standardInput = (secret + "\n").encode("utf-8")
  try:
    exitCode, output, errors = connection.execute(command, standardInput, timeoutSeconds=rootTimeoutSeconds)
  finally:
    try:
      connection.execute(f"rm -f {quotedPath}")
    except ConnectionFailure as error:
      log.warning("could not remove the enrollment script (no secrets) from %s: %s", connection.host.name, error)
  if exitCode != 0:
    raise EnrollmentError(f"setting up Claude's account on {connection.host.name} as root failed (exit {exitCode}): "
      + errors.decode("utf-8", errors="replace").strip())
  return output.decode("utf-8").split()


def enrollLinuxHost(host, ownerLogin, ownerSource):
  """ownerLogin is (storedUserName, secret); ownerSource says where it came from, for the log."""
  if host.operatingSystem != "linux":
    raise EnrollmentError(f"{host.name} is not a Linux host")
  if host.domain:
    raise EnrollmentError(f"{host.name} is joined to {host.domain}; domain members use the domain account")
  storedUserName, secret = ownerLogin
  ownerUser = linuxUserName(storedUserName)
  privateKey, publicKey = newKeyPair()
  wasKnown = os.path.exists(knownHostsPath) and paramiko.HostKeys(knownHostsPath).lookup(host.address) is not None
  owner = SSHConnection(host, login=(ownerUser, secret), acceptNewHostKey=True)
  try:
    changes = runAsRoot(owner, ownerUser, secret, accountScript(publicKey))
  finally:
    owner.close()
  claude = SSHConnection(host, login=(accountName, privateKey))
  try:
    exitCode, output, errors = claude.execute("sudo -n id -un")
  finally:
    claude.close()
  if exitCode != 0 or output.strip() != b"root":
    raise EnrollmentError(f"Claude's new account on {host.name} cannot use sudo (exit {exitCode}): "
      + errors.decode("utf-8", errors="replace").strip())
  writeGenericCredential(host.credentialTarget, accountName, privateKey, f"Claude's SSH key for {host.address} (facet)")
  log.info("enrolled %s as %s using %s", host.name, host.credentialTarget, ownerSource)
  return {"host": host.name, "account": accountName, "credential": host.credentialTarget,
    "createdAccount": "createdAccount" in changes, "installedSudo": "installedSudo" in changes,
    "recordedHostKey": not wasKnown}


def domainSudoScript(qualifiedName):
  """Root's part on a domain member: confirms sssd resolves the domain account by its short name, creates its home
  if the host never made one (a host joined without pam_mkhomedir), then grants it passwordless sudo under that
  name."""
  sudoersPath = f"/etc/sudoers.d/{accountName}"
  return f"""set -e
uid=$(getent passwd {shlex.quote(qualifiedName)} | cut -d: -f3 || true)
[ -n "$uid" ] || {{ echo "sssd does not resolve {qualifiedName}" >&2; exit 32; }}
shortUID=$(getent passwd {accountName} | cut -d: -f3 || true)
[ "$shortUID" = "$uid" ] || {{ echo "{accountName} resolves to another account than {qualifiedName}" >&2; exit 33; }}
home=$(getent passwd {shlex.quote(qualifiedName)} | cut -d: -f6)
if [ ! -d "$home" ]; then
  [ -x /usr/sbin/mkhomedir_helper ] || {{ echo "$home does not exist and there is no mkhomedir_helper" >&2; exit 34; }}
  /usr/sbin/mkhomedir_helper {shlex.quote(qualifiedName)} 0027
fi
printf '%s\n' '{accountName} ALL=(ALL) NOPASSWD: ALL' > {sudoersPath}.facet
chmod 440 {sudoersPath}.facet
visudo -cqf {sudoersPath}.facet
mv -f {sudoersPath}.facet {sudoersPath}
"""


def verifyDomainLinux(host):
  """Logs in with the domain credential and confirms its home is writable (facet keeps jobs there) and passwordless
  sudo gives root."""
  claude = SSHConnection(host)
  try:
    exitCode, output, errors = claude.execute(
      'test -d "$HOME" -a -w "$HOME" || { echo "the home $HOME is missing or not writable" >&2; exit 40; }; sudo -n id -un')
  finally:
    claude.close()
  if exitCode != 0 or output.strip() != b"root":
    raise EnrollmentError(f"Claude's domain account on {host.name} is not usable (exit {exitCode}): "
      + errors.decode("utf-8", errors="replace").strip())
  return {"host": host.name, "account": readGenericCredential(host.credentialTarget)[0], "credential":
    host.credentialTarget, "createdAccount": False}


def enrollDomainLinux(host, ownerLogin, ownerSource):
  """Gives the domain account passwordless sudo on a domain-joined Linux host, as root through the owner's login."""
  if not host.domain:
    raise EnrollmentError(f"{host.name} is not in a domain")
  qualifiedName = readGenericCredential(host.credentialTarget)[0]
  storedUserName, secret = ownerLogin
  ownerUser = linuxUserName(storedUserName)
  owner = SSHConnection(host, login=(ownerUser, secret), acceptNewHostKey=True)
  try:
    runAsRoot(owner, ownerUser, secret, domainSudoScript(qualifiedName))
  finally:
    owner.close()
  result = verifyDomainLinux(host)
  log.info("enrolled %s for %s using %s", host.name, qualifiedName, ownerSource)
  return result
