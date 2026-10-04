"""Claude's accounts on Windows: the domain account, created on a domain controller, and local administrator accounts."""
import json
import logging
import secrets
import string

from facetClient.credentials import hasGenericCredential, writeGenericCredential
from facetClient.winrmConnection import WinRMConnection

accountName = "claude"
accountDescription = "Claude service account (facet)"
passwordLength = 40
passwordSymbols = "!#%+-.=?@^_~"
log = logging.getLogger(__name__)


class WindowsEnrollmentError(Exception):
  pass


def newPassword():
  """A random password with every character class, so any complexity policy accepts it."""
  alphabet = string.ascii_letters + string.digits + passwordSymbols
  while True:
    password = "".join(secrets.choice(alphabet) for _ in range(passwordLength))
    if all(any(character in group for character in password)
        for group in (string.ascii_lowercase, string.ascii_uppercase, string.digits, passwordSymbols)):
      return password


domainAccountScript = r"""param([string]$password, [string]$description)
$ErrorActionPreference = 'Stop'
if ((Get-CimInstance Win32_ComputerSystem).DomainRole -lt 4) { throw 'this host is not a domain controller' }
Import-Module ActiveDirectory
$domain = Get-ADDomain
$serviceOUs = @(Get-ADOrganizationalUnit -Filter "Name -eq 'Service Accounts'")
if ($serviceOUs.Count -ne 1) { throw "expected one OU named Service Accounts for Claude's account, found $($serviceOUs.Count)" }
$path = $serviceOUs[0].DistinguishedName
$secure = ConvertTo-SecureString $password -AsPlainText -Force
$user = Get-ADUser -Filter "SamAccountName -eq 'claude'"
$created = -not $user
if ($user) {
  if ($user.DistinguishedName -notlike "*,$path") { Move-ADObject -Identity $user -TargetPath $path }
  Set-ADAccountPassword -Identity $user -Reset -NewPassword $secure
  Set-ADUser -Identity $user -PasswordNeverExpires $true
  Enable-ADAccount -Identity $user
} else {
  New-ADUser -Name 'claude' -SamAccountName 'claude' -UserPrincipalName "claude@$($domain.DNSRoot)" -Path $path `
    -Description $description -AccountPassword $secure -Enabled $true -PasswordNeverExpires $true -CannotChangePassword $true
}
$groups = @('Domain Admins')
if (Get-ADGroup -Filter "Name -eq 'Server Admins'") { $groups += 'Server Admins' }
foreach ($group in $groups) {
  $members = @(Get-ADGroupMember -Identity $group | ForEach-Object { $_.SamAccountName })
  if ($members -notcontains 'claude') { Add-ADGroupMember -Identity $group -Members 'claude' }
}
@{ created = $created; userPrincipalName = "claude@$($domain.DNSRoot)"; groups = $groups;
  path = (Get-ADUser -Identity 'claude').DistinguishedName } | ConvertTo-Json -Compress
"""

localAccountScript = r"""param([string]$password, [string]$description)
$ErrorActionPreference = 'Stop'
if ((Get-CimInstance Win32_ComputerSystem).PartOfDomain) { throw 'this host is in a domain; it uses the domain account' }
$secure = ConvertTo-SecureString $password -AsPlainText -Force
$user = Get-LocalUser -Name 'claude' -ErrorAction SilentlyContinue
$created = -not $user
if ($user) {
  Set-LocalUser -Name 'claude' -Password $secure -PasswordNeverExpires $true
  Enable-LocalUser -Name 'claude'
} else {
  New-LocalUser -Name 'claude' -Password $secure -PasswordNeverExpires -AccountNeverExpires -Description $description |
    Out-Null
}
try {
  Add-LocalGroupMember -Group 'Administrators' -Member 'claude'
} catch [Microsoft.PowerShell.Commands.MemberExistsException] {
}
New-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' `
  -Name 'LocalAccountTokenFilterPolicy' -Value 1 -PropertyType DWord -Force | Out-Null
@{ created = $created } | ConvertTo-Json -Compress
"""

verifyScript = r"""$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
@{ user = $identity.Name; administrator = ([System.Security.Principal.WindowsPrincipal]$identity).IsInRole(
  [System.Security.Principal.WindowsBuiltInRole]::Administrator) } | ConvertTo-Json -Compress
"""


def verifyAdministrator(host, login):
  """Logs in to host with login over WinRM and confirms the session is an elevated administrator."""
  connection = WinRMConnection(host, login=login)
  try:
    identity = json.loads(connection.runScript(verifyScript))
  finally:
    connection.close()
  if not identity["administrator"]:
    raise WindowsEnrollmentError(f"{identity['user']} logs in to {host.name} but is not an elevated administrator")
  return identity["user"]


def enrollDomain(host, ownerLogin, ownerSource):
  """Creates (or resets) Claude's domain account on the domain controller host and saves it as claude/<domain>."""
  if not host.domain:
    raise WindowsEnrollmentError(f"{host.name} is not in a domain")
  password = newPassword()
  owner = WinRMConnection(host, login=ownerLogin)
  try:
    account = json.loads(owner.runScript(domainAccountScript, {"password": password,
      "description": accountDescription}))
  finally:
    owner.close()
  login = (account["userPrincipalName"], password)
  user = verifyAdministrator(host, login)
  writeGenericCredential(host.credentialTarget, account["userPrincipalName"], password,
    f"Claude's domain account for {host.domain} (facet)")
  log.info("enrolled the domain %s as %s on %s using %s", host.domain, user, host.name, ownerSource)
  return {"host": host.name, "account": account["userPrincipalName"], "credential": host.credentialTarget,
    "createdAccount": account["created"], "groups": account["groups"], "path": account["path"]}


def verifyDomainMember(host):
  if not hasGenericCredential(host.credentialTarget):
    raise WindowsEnrollmentError(f"{host.credentialTarget} does not exist yet; enroll the domain on its controller")
  user = verifyAdministrator(host, None)
  return {"host": host.name, "account": user, "credential": host.credentialTarget, "createdAccount": False}


def finishLocalEnrollment(host, password, created, ownerSource):
  """Confirms the local account works as an elevated administrator over WinRM, then saves it as claude/<address>."""
  user = verifyAdministrator(host, (accountName, password))
  writeGenericCredential(host.credentialTarget, accountName, password, f"Claude's local account on {host.address} (facet)")
  log.info("enrolled %s as %s using %s", host.name, user, ownerSource)
  return {"host": host.name, "account": user, "credential": host.credentialTarget, "createdAccount": created}


def enrollStandalone(host, ownerLogin, ownerSource):
  """Creates (or resets) a local claude administrator on a Windows host outside any domain."""
  if host.domain:
    raise WindowsEnrollmentError(f"{host.name} is in {host.domain}; it uses the domain account")
  password = newPassword()
  owner = WinRMConnection(host, login=ownerLogin)
  try:
    account = json.loads(owner.runScript(localAccountScript, {"password": password, "description": accountDescription}))
  finally:
    owner.close()
  return finishLocalEnrollment(host, password, account["created"], ownerSource)
