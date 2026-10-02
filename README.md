# sonicwall

Tools for the SonicWall at `192.0.2.1`, an **NSA 2600** on **SonicOS Enhanced 6.5.4.11-97n**, over
its REST API (`https://192.0.2.1/api/sonicos`). Read-only for now.

| Package | Role |
|---|---|
| `python/sonicwallClient` | API session (`api.py`), Credential Manager access (`credentials.py`), and the flattening of SonicOS's nested JSON into one record per item (`inventory.py`) |
| `python/sonicwallMcp` | The `sonicwall` MCP server: one tool per object type |

## Tools

| Tool | Endpoint | Returns |
|---|---|---|
| `systemInfo` | `version` | model, serial, firmware, uptime, last change |
| `listDHCPReservations` | `dhcp-server/ipv4` (static scopes) | name, IP, MAC, enabled, comment |
| `listAddressObjects` | `address-objects/ipv4` | name, zone, address (host, CIDR, range, or null for an unaddressed interface's objects) |
| `listAddressGroups` | `address-groups/ipv4` | member objects and member groups |
| `listServiceObjects` | `service-objects` | protocol and ports (`TCP 80`, `UDP 9200-9201`, `ICMP echo-request`) |
| `listServiceGroups` | `service-groups` | member services and member groups |
| `listNATPolicies` | `nat-policies/ipv4` | interfaces, original and translated source, destination, service |
| `listAccessRules` | `access-rules/ipv4` | zones, action, source, source port, destination, service, priority |

References to other objects come back as names; a group's name is marked `[group]`. A response in a shape
the flattening does not know is an error, not a guess.

## Appliance settings this needs

- **SonicOS API** on (Manage, Appliance, Base Settings) with **RFC-7616 Digest** authentication (SHA-256),
  as configured. Basic and token authentication stay off, so HTTP management is unaffected.
- The administrator login in Windows Credential Manager as the generic credential `sonicwall/192.0.2.1`:

  ```powershell
  cmdkey /generic:sonicwall/192.0.2.1 /user:admin /pass
  ```

Each call logs in and out (`/api/sonicos/auth`) without `override`. SonicOS allows one configuration
session per administrator, so a call fails while that administrator is logged in to the web UI rather
than ending that session.

## API quirk

SonicOS takes the first request header line that begins with `Accept`. `requests` sends
`Accept-Encoding` before `Accept` by default, which makes every call fail with an empty `406 Not
Acceptable`. `SonicwallSession` sets its own headers with `Accept` first.

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
```

Tests (synthetic payloads in the API's shapes):

```powershell
cd python
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user sonicwall --env sonicwallHost=192.0.2.1 -- <this folder>\.venv\Scripts\python.exe -m sonicwallMcp
```
