# sonicwall

Tools for the SonicWall at `192.0.2.1`, an **NSA 2600** on **SonicOS Enhanced 6.5.4.11-97n**, over
its REST API (`https://192.0.2.1/api/sonicos`).

| Package | Role |
|---|---|
| `python/sonicwallClient` | API session and staged-change transactions (`api.py`; the login comes from OpenBao at `services/sonicwall/<host>` through `facetClient`), the flattening of SonicOS's nested JSON into one record per item (`inventory.py`), and creates, modifies, and deletes (`changes.py`) |
| `python/sonicwallMcp` | The `sonicwall` MCP server: a list tool per object type, and create, modify, and delete for each |

## Tools

| Tool | Endpoint | Returns |
|---|---|---|
| `systemInfo` | `version` | model, serial, firmware, uptime, last change |
| `listDHCPReservations` | `dhcp-server/ipv4` (static scopes) | name, IP, MAC, enabled, comment, DNS servers (primary, secondary, tertiary, or `inherit`) |
| `listAddressObjects` | `address-objects/ipv4` | name, zone, address (host, CIDR, range, or null for an unaddressed interface's objects) |
| `listAddressGroups` | `address-groups/ipv4` | member objects and member groups |
| `listServiceObjects` | `service-objects` | protocol and ports (`TCP 80`, `UDP 9200-9201`, `ICMP echo-request`) |
| `listServiceGroups` | `service-groups` | member services and member groups |
| `listNATPolicies` | `nat-policies/ipv4` | interfaces, original and translated source, destination, service |
| `listAccessRules` | `access-rules/ipv4` | zones, action, source, source port, destination, service, priority, logging |
| `listPortForwards` | NAT policies, services, addresses, access rules | every forward resolved through groups to ports and host addresses, with the WAN rules that allow it; the WAN ports in use, sorted; overlapping ranges |
| `checkPorts` | as `listPortForwards` | whether a TCP or UDP range is free on the WAN, and what uses it if not |

`listPortForwards` counts a NAT policy as a forward when it remaps the destination. A loopback (translated
source not original) republishes an inbound forward to the LAN and takes no port of its own; disabled
forwards take none either. Only NAT forwards are counted, not services the firewall itself listens on.

References to other objects come back as names; a group's name is marked `[group]`, and the write tools take
references in the same form. A response in a shape the flattening does not know is an error, not a guess.

Each object type also has `create`, `modify` and `delete` tools (`createAddressObject`,
`modifyNATPolicy`, `deleteDHCPReservation`, and so on). NAT policies and access rules are identified by
name (the API uses UUIDs), so a create refuses a name that is already taken. DHCP reservations are
identified by IP; the IP and MAC cannot be modified, only deleted and created again.

## How a change runs

SonicOS stages API writes in a pending configuration until `POST config/pending` commits them. Every
create, modify, and delete is one transaction:

1. Refuse to start if the session already has pending changes.
2. Make the writes, then commit.
3. Any error before the commit discards everything staged (`DELETE config/pending`).
4. Read the item back and compare it with what was written. A difference raises `DivergenceError` (the
   MCP tools report `DIVERGENCE`); the change stays committed so the difference can be inspected.

A delete is confirmed by reading the item again and getting "not found".

## Publishing a host (the Ammolite pattern)

| Piece | Ammolite | Settings |
|---|---|---|
| Address object | `Ammolite` | LAN, host |
| Service object | `Ammolite Web` | TCP 1996 |
| NAT inbound | `Ammolite Inbound` | any to any interfaces; source any; destination `WAN Interface IP [group]`; translated destination the host; translated source and service original |
| NAT loopback | `Ammolite Loopback` | as inbound, with source `LAN Subnets [group]`, translated source `WAN Interface IP [group]`, source port remap on |
| Access rule | `Ammolite Inbound` | WAN to LAN, allow, source any, destination `WAN Interface IP [group]`, logging on |
| DHCP reservation | `Ammolite` | the host's IP and MAC, DNS 192.0.2.1, domain `lab.example.test`, 1440 minutes |

NAT policies created through the API match Ammolite's field for field. An access rule created through the
API differs in two places: SonicOS turns logging off unless it is set (the tools always set it), and the
priority is `auto` where Ammolite's is manual 18.

## SonicOS 6.5.4 API behaviour

The JSON API turns each request into SonicOS CLI commands. Where that translation is wrong, the client
sends the CLI itself through `POST direct/cli` (plain text), staged and committed like any other write.

| Behaviour | Handling |
|---|---|
| The first header line starting with `Accept` is read as `Accept`; `requests` sends `Accept-Encoding` first, and every call fails with an empty 406 | `SonicwallSession` sends `Accept` first |
| CLI echoes in replies escape spaces as `\ `, which is not valid JSON | a backslash that starts no JSON escape is doubled before parsing |
| Reading a missing item answers 200 with only a status block (`E_NO_CHANGE`), or 400 `E_NO_MATCH` | both raise `NotFoundError` |
| `PUT` on an address or service group adds members and never removes them | members to drop are removed with `no address-object ...` / `no service-object ...` in the same transaction |
| DHCP has no per-reservation endpoint: `dhcp-server/ipv4` is the only path (deeper ones answer "endpoint is too long") | POST creates, PUT edits (matched by IP and MAC, committed reservations only) |
| A reservation's static DNS maps to `dns server primary <ip>`, which the CLI rejects, on create and edit | DNS is set with one `dns server static primary|secondary|tertiary <ip>` command each (`0.0.0.0` clears one; a single combined line is refused with `E_EXTRA_TEXT`), or `dns server inherit`, through the CLI after the reservation is committed; a reservation reads back as a list of one to three servers |
| A JSON `DELETE` of a reservation demands the full record | deleted with `no scope static <ip> <mac>` |

A new reservation is therefore two commits (create, then DNS); if the second fails, the reservation stays
with DNS 0.0.0.0 and the error says so.

## Existing configuration

- Every DHCP reservation uses the domain `lab.example.test`, and DNS 192.0.2.1 (the IoT VLAN's
  reservation uses 198.51.100.1, its own interface).
- Ammolite's NAT policies use `any` for both interfaces rather than naming the WAN or LAN interface.
- The `Obsidian` NAT policy is a parked forward to the owner's desktop (192.0.2.11): SonicOS will not
  save a policy without a service, so its `Obsidian` service group holds only the ICMP type Address Mask
  Reply, and no WAN access rule allows it, so it passes nothing. To forward a port to the desktop
  temporarily, put the port in that group and add a WAN-to-LAN access rule; remove both afterwards.
- A NAT policy that remaps the destination must keep its outbound interface `any`: SonicOS refuses the
  commit otherwise ("Cannot set Outbound Interface for Destination Remap"). Only the inbound interface
  (X1 for the WAN, X0 for the LAN) can narrow a forward or a loopback.

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ..\facet
.venv\Scripts\python.exe -m pip install -e .
```

Tests (synthetic payloads in the API's shapes):

```powershell
cd python
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user sonicwall --env sonicwallHost=192.0.2.1 --env facetOpenBaoAddress=https://corundum.lab.example.test --env facetWorkstation=workstation -- <this folder>\.venv\Scripts\python.exe -m sonicwallMcp
```
