# ad

Tools for the home lab's certificate authority (`agate`, issuing authority AGATE-CA under QUARTZ-CA) and, later,
Active Directory (`olivine`, the domain controller), over WinRM as Claude's own account. It builds on `facetClient`
for the inventory, the credential, and the connection, so nothing here handles a login.

| Package | Role |
|---|---|
| `python/adClient` | `certificateSource.py` (the PowerShell run on the authority's host and its parsing), `certificateReport.py` (the status logic, pure functions of a snapshot and a moment) |
| `python/adMcp` | The `ad` MCP server |

## Tools

| Tool | Reads | Returns |
|---|---|---|
| `certificateStatus` | The authority's database (its `CertificateAuthority.View` COM interface) and the CRLs it publishes | every issued certificate as expired, expiring, or ok; the authority's own certificates; its CRLs; requests waiting for approval; superseded and revoked certificates |

## How certificateStatus decides

The authority's local configuration string names the CA, so the script needs no name. Each row's certificate is read
from its `RawCertificate` column and parsed here, so names and dates come from the certificate itself, not from the
view's locale-formatted text. Many of the lab's certificates have an empty subject; their identity is the first DNS
name in the alternative names.

- **Current:** a certificate is current when no other issued certificate with the same identity and template
  outlives it. The others are **superseded** and need nothing, so a rotated certificate does not keep warning.
- **Status:** a current certificate is `expired` (past its end date), `expiring` (ends within `expiringDays`,
  default 31, the renewal window `Manage-CertificateByFQDN.ps1` uses), or `ok`.
- **Overall:** `critical` when a current certificate, an authority certificate, or a CRL has expired; `warning`
  when anything is expiring or a request waits for approval; otherwise `ok`.
- **Revoked** certificates are listed apart and never counted. Failed and denied requests are ignored. A
  `CAExchange` certificate (the authority's own seven-day encryption certificate, reissued only when key archival
  needs it) is not watched. A disposition the script does not know is an error.
- **CRLs:** every `.crl` in `CertEnroll` is read; one past its next update is `expired`.

The template shows as the authority reports it: a name for built-in templates, a dotted number for the lab's own,
which the authority cannot name without Active Directory.

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ..\facet
.venv\Scripts\python.exe -m pip install -e .
```

Tests (certificates, CRLs, and snapshots built in the tests):

```powershell
cd python
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user ad --env adInventory=<operations>\hosts\inventory.yaml --env adCertificateAuthority=agate -- <this folder>\.venv\Scripts\python.exe -m adMcp
```

The server logs to `%LOCALAPPDATA%\ad\logs\ad.log` (90 days); nothing but the protocol goes to stdout.
