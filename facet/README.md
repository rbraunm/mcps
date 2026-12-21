# facet

The home lab's MCP server. The caller names a host and what to run there; facet picks the
transport (SSH for Linux, WinRM for Windows, SSH with a Comware command line for HPE 1920 switches) and Claude's login from the inventory, so connection details never reach
the conversation. Deeper work on one product is a module of facet with its own client package and its own
prefixed tools: the SonicWall (`sonicwall*`), Zabbix (`zabbix*`), Grafana (`grafana*`), and the media stack
(`qbittorrent*`, `radarr*`, `sonarr*`, `prowlarr*`, `arr*`, `plex*`). Other servers can import `facetClient`.

| Package | Role |
|---|---|
| `python/facetClient` | the time ranges tools take (`timeRange.py`), the OpenBao secret store (`secretStore.py`) and the AppRole credential it reads from Credential Manager (`credentials.py`), the inventory (`inventory.py`), connections (`sshConnection.py`, `winrmConnection.py`), jobs (`linuxJobs.py`, `windowsJobs.py`, `comwareJobs.py`), the legacy SSH client the 1920 needs (`legacySSH.py`), bounded output decoding (`jobOutput.py`), file transfer (`linuxFiles.py`, `windowsFiles.py`), health checks (`hostHealth.py`), facet's daily log (`dailyLog.py`), and enrollment (`linuxEnrollment.py`, `windowsEnrollment.py`) |
| `python/sonicwallClient` | API session and staged-change transactions (`api.py`; the login comes from OpenBao at `services/sonicwall/<host>`), the flattening of SonicOS's nested JSON into one record per item (`inventory.py`), and creates, modifies, and deletes (`changes.py`) |
| `python/zabbixClient` | Zabbix API session as Claude's Zabbix user (`api.py`, login from OpenBao at the path `services.yaml` names), open problems and their dispositions (`problems.py`), disabling, enabling and listing alerts (`alerts.py`), unsupported items (`items.py`), and numeric item data to CSV (`history.py`) |
| `python/grafanaClient` | Grafana API session as the service account `facet` (`api.py`, token from OpenBao at `services/grafana/facetToken`), the logs in Loki through Grafana's data source proxy (`logs.py`), dashboards deployed as provisioning files (`dashboards.py`), and annotations (`annotations.py`) |
| `python/mediaClient` | HTTPS sessions to the media apps with their credentials from OpenBao (`api.py`), and qBittorrent (`qbittorrent.py`), Radarr, Sonarr and Prowlarr (`arr.py`) and Plex (`plex.py`) |
| `python/facetMcp` | The front Claude Code starts (`front.py`, run by `python -m facetMcp`), and the worker it runs (`worker.py`): the `facet` MCP server (`server.py`) and its SonicWall, Zabbix, Grafana and media tools (`sonicwallTools.py`, `zabbixTools.py`, `grafanaTools.py`, `qbittorrentTools.py`, `arrTools.py`, `plexTools.py`) |

## Tools

| Tool | Does |
|---|---|
| `listHosts` | The inventory, with each host's services, transport, the OpenBao path of Claude's login, and whether that secret exists (`credentialStored`) |
| `run` | Starts a job of shell entries on one or more hosts in parallel and waits up to `wait` seconds for it |
| `getJob` | A job's state and output, waiting up to `wait` seconds for it to finish |
| `listJobs` | The jobs kept on a host |
| `cancelJob` | Stops a running job |
| `getFile` | Copies a file from a host to this workstation |
| `putFile` | Copies a file from this workstation to a host |
| `checkHealth` | A host's CPU, memory, swap, disks, and the services the inventory lists for it, each with a status |
| `enrollHost` | Gives Claude its own account on a host, using the owner's stored login once |
| `reloadFacet` | Restarts facet on the code now on disk and returns the tools added, removed and changed |

The SonicWall's tools are under [SonicWall](#sonicwall), Zabbix's under [Zabbix](#zabbix), Grafana's under [Grafana](#grafana),
and the media apps' under [Media stack](#media-stack).

## HPE 1920 switches (`os: comware`)

The 1920 runs Comware 5.20, whose SSH server offers only `diffie-hellman-group14-sha1`, the `ssh-rsa` host key,
`aes128-cbc` and `hmac-sha1`, which paramiko no longer implements. `legacySSH.py` is a minimal SSH 2 client for
exactly those (password login, one shell channel, host key checked against `~/.ssh/known_hosts`); it refuses every
other algorithm.

- `run` takes CLI lines: each entry is one line, or several separated by newlines, typed into one session, so views
  carry from entry to entry. Every job starts in the user view with paging off.
- The 1920's normal command line has no configuration commands. Each job turns on its all-command mode first
  (`_cmdline-mode on`, the developer mode HPE keeps hidden), with the password in OpenBao at
  `hosts/<host>/developerMode`.
- The switch has no exit codes: an entry fails (exitCode 1) when its output holds `Error:` or `% Unrecognized`,
  `Incomplete`, `Ambiguous`, `Wrong` or `Too many`, and the job stops there.
- Changes are in the running configuration only; `save`, then its prompts as further entries, keeps them.
- Jobs run one at a time per switch and are kept in memory, so a facet restart loses them. `getFile`, `putFile`,
  `checkHealth` and `enrollHost` do not apply.
- Claude's login is a local user on the switch (OpenBao `hosts/<host>/claude`) with Management level and the SSH
  service type.

## Jobs

Every `run` is a job on the host, so nothing is lost when a tool call ends, Claude Code moves it to the
background, or the server restarts. The entries run in one shell, in order, and the job stops after the first
entry that fails; facet checks every entry parses before anything runs. A supervisor process runs the entries
shell and does the bookkeeping, so nothing an entry does (traps, `exec`, `exit`) can lose the record.

**Linux**

1. One SSH command writes the entries and two scripts into `~/.facet/jobs/<jobName>/` (mode 700), checks every
   entry with `<shell> -n` (`bash -O extglob -n` on bash hosts), and refuses to start if any entry does not parse.
2. The supervisor (`runner.sh`) starts in its own session (`setsid -f`, stdin and terminal detached), restores the
   caller's umask, and runs the entries shell (`entries.sh`). That shell starts in Claude's home with no positional
   parameters, sources each entry with its stdout, stderr, and exit code going to `<n>.stdout`, `<n>.stderr`,
   `<n>.exit`, and stops after the first entry that exits non-zero. Shell state, including options like `set -e`,
   carries from entry to entry.
3. When the entries shell ends, the supervisor records the exit code of an entry that ended it without being
   recorded (`exit`, `exec`, a fatal signal) and writes `finished`. An entry's `trap ... EXIT` runs when the entries
   shell ends, after the entry's output capture has closed, so whatever the trap prints is not in the job's output.
4. facet reads the folder over SFTP, checking whether the supervisor is alive before listing the folder.

`cancelJob` first confirms the recorded pid is still this job's supervisor (its `/proc/<pid>/cmdline` names the
job), so a pid reused after a reboot is never signalled. It then sends SIGTERM to the job's process group (the
stopped entry records 143) and, if any of the group remains after 10 seconds, SIGKILL. A command run through sudo
sits in its own group: sudo passes SIGTERM on to it but cannot pass on SIGKILL.

**Windows** (Windows PowerShell 5.1)

1. One WinRM call writes the entries (UTF-8 with a byte-order mark, which 5.1 needs), the entries script, and the
   supervisor into `%LOCALAPPDATA%\facet\jobs\<jobName>\` of Claude's profile, parses every entry with the
   PowerShell parser, and starts the supervisor through `Win32_Process.Create` (hidden). A process started inside
   the WinRM shell would be killed when the shell closes; one started through WMI is not.
2. The supervisor (`runner.ps1`) starts the entries script in a separate PowerShell with no window, stdin closed,
   stderr redirected (only then does PowerShell's host write error records to the standard error handle), and its
   working folder in Claude's profile, and waits for it. Anything written outside an entry lands in `entries.log`.
3. The entries script sets the console encoding to UTF-8 and dot-sources each entry in one session. For each entry
   it points the process's standard error handle at `<n>.stderr`, so native programs write their stderr straight
   there and PowerShell's own error records follow; native stderr never becomes a PowerShell error record, so
   `$ErrorActionPreference = 'Stop'` cannot kill a program for writing progress there. Output objects (an error
   record emitted as output included) are formatted as text into `<n>.stdout`, as is `Write-Host`; warnings,
   verbose, and debug records go to `<n>.stderr`. Output written to the console directly (`Out-Host`,
   `$Host.UI`, `[Console]::WriteLine`) is not captured.
4. An entry fails (exit 1) when an error escapes it: a `throw`, or any error under
   `$ErrorActionPreference = 'Stop'`. Other PowerShell errors are reported on stderr without failing it, as in
   PowerShell. Otherwise its exit code is the last native program's `$LASTEXITCODE`. `break` or `continue` at an
   entry's top level ends that entry. `exit N` ends the entry with N (PowerShell ends only the dot-sourced file),
   so only a non-zero N stops the job.
5. facet polls the job with short WinRM calls (one snapshot returns the state, texts, sizes, and the exact output
   ranges it shows), so a wait never holds up a cancel or a file transfer to the same host.

`cancelJob` confirms the supervisor's pid still names the job, stops the entries' process tree at once (Windows has
no polite stop for a console process tree; the stopped entry shows -1), and lets the supervisor record the finish.
A supervisor that has not started 60 seconds after `Win32_Process.Create` is stopped and its folder removed, so a
failed start never runs later.

A cached WinRM shell idle for more than 5 minutes is checked with the host before reuse and replaced when the host
has dropped it (its idle timeout is 2 hours; a reboot drops it too). A command interrupted by a transport failure is
never resent, since it may have run.

**Both**

Starting a job prunes that host's jobs that finished more than 7 days ago, and lost jobs whose folders are that old.
A job ID is `<host>/<jobName>`; facet keeps no job records of its own.

Each stream comes back as at most `outputLimit` bytes: whole, or its start and end around a
`[facet: N bytes omitted]` marker, with the full size and path in `stdoutTruncated` or `stderrTruncated`. Output
that is not valid UTF-8 comes back with replacement characters and a `stdoutInvalidUTF8` or `stderrInvalidUTF8` flag.

`wait` stops at 1500 seconds: Claude Code aborts a stdio tool call that sends nothing for 30 minutes, and facet sends
no progress notifications, since one that arrives after the result makes Claude Code drop the server's connection.

## Files

`getFile` and `putFile` move one file; a folder is archived with `run` first. A remote path is absolute (a drive
path on Windows) or relative to Claude's home (`~/` works); a local path must be absolute. Neither replaces an
existing file without `overwrite`. Both directions write a temporary file and move it into place whole, so a failed
transfer leaves the old file (or nothing), and sizes are checked before the move. Missing local folders are
created; a remote folder must exist.

| | Linux without `sudo` | Linux with `sudo` | Windows |
|---|---|---|---|
| `getFile` | SFTP as Claude's account | `stat` then `cat` as root, streamed over the SSH channel | 256 KiB base64 chunks over WinRM |
| `putFile` | SFTP to a temporary name beside the target, renamed over it; an existing file keeps its mode | SFTP into `~/.facet/uploads`, then as root into a temporary file beside the target, renamed over it; an existing file keeps its owner and mode, a new one is `root:root 644` | chunks into a temporary file beside the target, which takes the existing file's ACL and is moved over it |

A symlink is followed to the file it names, on both systems. On Windows an overwrite uses `File.Replace`, which
swaps the file in one step and keeps the target's ACL and attributes; a download fails if the file's size or write
time changed during the transfer. On Windows, `sudo` is refused (Claude's account is an
administrator), and a share path is refused: a WinRM session cannot reach another machine (no second hop).

## Health

`checkHealth(host)` runs one probe on the host and judges what it reports. The probe is a bash script passed to
`bash -c` over SSH (the service list travels base64-encoded as its one argument) or a PowerShell script with the list
as a parameter over WinRM; it changes nothing on the host and takes about 2 seconds plus the slowest URL.

| Reading | Linux | Windows | Limits |
|---|---|---|---|
| CPU | busy share of `/proc/stat` over 2 seconds; load from `/proc/loadavg`, left out in a container (lxcfs shows the node's load there) | busy share of the raw `_Total` processor counter over 2 seconds | 90% busy is a warning |
| Memory | `MemAvailable` against `MemTotal`; swap from `SwapTotal` and `SwapFree` | available bytes against visible memory; page files as swap | memory 90% warning, 97% critical; swap 80% warning |
| Disks | every local file system `df -l` lists, less tmpfs, overlay, squashfs, and FUSE; use is figured as `df` does, so reserved blocks count as used | every fixed drive | 85% warning, 95% critical |
| Failed units | systemd units in the failed state that the inventory doesn't check, listed for information | - | none: they do not change the status |

Each service in the inventory names one thing to check, or a list that must all pass:

| Identifier | Checked on Linux | Checked on Windows | Healthy |
|---|---|---|---|
| a name | a Docker container (`sudo docker inspect`, matched by exact name, only while `docker.service` is active, since its socket would start a stopped daemon) or a systemd unit (`foo` means `foo.service`) | a service, by Name or DisplayName | container running, and `healthy` when it has a healthcheck (`starting` is a warning; a restart in the last 10 minutes is a warning); unit `active` (`activating` and `reloading` are warnings; a unit cycling through `auto-restart` is critical); a timer is a warning when the unit it triggers last failed; a mount is critical when its file system doesn't answer `statfs` within 5 seconds; service `Running` (a pending state is a warning) |
| `http://...`, `https://...` | `curl` on the host (no URL globbing), 10 second limit | `HttpWebRequest` on the host, 10 second limit | any answer below 400; redirects are not followed and certificates are not checked |
| `tcp/N`, `udp/N` | `ss` shows a listener on the local port | `Get-NetTCPConnection` or `Get-NetUDPEndpoint` | something listens |

A name that matches nothing, or matches both a container and a unit (two services on Windows), is critical, as is a
check that cannot run: the host lacks the tool (`curl`, `ss`), or docker or systemd fails or takes more than 10
seconds to answer (the check names the error rather than calling the name missing). A Docker port published through docker-proxy listens whether or
not the container's process does, so a port check there proves only that the container's ports are mapped.

The report gives every item its status, the host's status as the worst of them, and `problems`: each item that is not
ok, in words. A probe that does not report everything it was asked for is an error, never a partial report.

## Enrollment

`enrollHost(host, ownerCredential)` sets up Claude's account. `ownerCredential` is the OpenBao path of the owner's login
for the host, which must be `hosts/<host>/owner` (for example `hosts/alpha/owner`); it is used once and kept, except where noted. The owner's password only ever
travels as data (stdin for sudo, PSRP parameters on Windows), never as a command.

| Host | What enrollment does | Saved as |
|---|---|---|
| Linux, no domain | Logs in with the owner's secret (a Linux administrator, or on Proxmox the `root@pam` login, which is the Linux root) and runs an uploaded script as root, directly or through `sudo -S` with the owner's password on stdin: installs `sudo` with `apt-get` when missing (Proxmox VE ships without it), creates the local `claude` account with a new ed25519 key as its only authorized key, and installs `/etc/sudoers.d/claude` (`NOPASSWD: ALL`) after `visudo -c`. Then logs in as `claude` and checks `sudo -n` gives root. | `hosts/<host>/claude`, user `claude`, the private key |
| Windows domain controller, given the owner's domain admin login | Over WinRM: creates the domain account `claude`, or resets its password to rotate or repair it, in the one OU named `Service Accounts` (moving it there if needed; no such OU is an error), with a password that never expires (the domain's passwords expire), in Domain Admins and, when it exists, Server Admins (the group the Linux domain members admit). Logs in as it and checks it is an elevated administrator, saves it, then deletes the owner's secret. | `hosts/<domain>/claude`, user `claude@<domain>`, the password |
| Windows domain member | Nothing to create; logs in with the domain secret at `hosts/<domain>/claude` and checks it is an elevated administrator. | (that secret must already exist) |
| Linux domain member | Through the owner's login as root: checks sssd resolves `claude@<domain>` to the same account as `claude`, creates its home with `mkhomedir_helper` when the host never made one (a host joined without `pam_mkhomedir`), and installs `/etc/sudoers.d/claude`. Then logs in with the domain password and checks the home is writable (jobs live there) and `sudo -n` gives root. | (that secret must already exist) |
| Windows, no domain | With the owner's administrator login over WinRM: creates (or resets) a local `claude` administrator and sets `LocalAccountTokenFilterPolicy` so a local administrator is elevated over WinRM. Logs in as it and checks. | `hosts/<host>/claude`, user `claude`, the password |

A host key never seen before is trusted and appended to `known_hosts` during Linux enrollment; this is the only
place facet accepts an unknown key, and a changed key is refused there too. Running enrollment again replaces
Claude's key or password.

## Lab settings

The lab's own details are not in this repository. `%LOCALAPPDATA%\facet\settings.json` names the lab folder,
`{"labFolder": "<path>"}`, and that folder holds two files:

| File | Holds |
|---|---|
| `inventory.yaml` | the hosts, in the format below |
| `services.yaml` | the addresses of the services facet and ammolite use: OpenBao, Zabbix (URL and login path), Grafana (URL, provisioning host and dashboard folder), the SonicWall, the ammolite site, and qBittorrent, Radarr, Sonarr, Prowlarr and Plex (each its URL and the OpenBao path of its credential) |

`labExample/`, beside this README, is a lab folder with invented hosts. A missing settings file, lab folder, file, or
field is an error that names it; facet does not start without them. On the owner's machines the lab folder is `lab/`
in the private operations repository.

## Inventory

`inventory.yaml`, in the lab folder, maps host name to fields; Claude keeps it. A duplicate name, an unknown field, or a
missing required field is an error.

| Field | Hosts | Meaning |
|---|---|---|
| `address` | all | DNS name or IP; for SSH it must match the host's `known_hosts` entry |
| `os` | all | `linux`, `windows`, `comware` (an HPE 1920 switch), `sonicos` (the firewall, reached through the sonicwall tools), or `appliance` (listed only; facet has no access to it) |
| `shell` | linux | `bash` or `sh`: the shell that runs entries |
| `domain` | linux, windows, optional | the AD domain the host is joined to |
| `purpose` | all, optional | what the host is for |
| `services` | linux, windows, optional | label to what `checkHealth` checks: one identifier or a list (see Health) |

Claude's login is the OpenBao secret `hosts/<domain>/claude` for a domain member and `hosts/<host>/claude` otherwise, with fields `username` and `password`. A Linux secret holds an OpenSSH ed25519 private key or a password; a Windows secret holds a password. SSH
checks host keys against `%USERPROFILE%\.ssh\known_hosts` and refuses unknown or changed keys. WinRM uses HTTP on
port 5985 with NTLM and message encryption.

## SonicWall

The `sonicwall*` tools work on the SonicWall at the address `services.yaml` gives, an **NSA 2600** on **SonicOS
Enhanced 6.5.4.11-97n**, over its REST API (`https://<address>/api/sonicos`).

### Tools

| Tool | Endpoint | Returns |
|---|---|---|
| `sonicwallSystemInfo` | `version` | model, serial, firmware, uptime, last change |
| `sonicwallListDHCPReservations` | `dhcp-server/ipv4` (static scopes) | name, IP, MAC, enabled, comment, DNS servers (primary, secondary, tertiary, or `inherit`) |
| `sonicwallListAddressObjects` | `address-objects/ipv4` | name, zone, address (host, CIDR, range, or null for an unaddressed interface's objects) |
| `sonicwallListAddressGroups` | `address-groups/ipv4` | member objects and member groups |
| `sonicwallListServiceObjects` | `service-objects` | protocol and ports (`TCP 80`, `UDP 9200-9201`, `ICMP echo-request`) |
| `sonicwallListServiceGroups` | `service-groups` | member services and member groups |
| `sonicwallListNATPolicies` | `nat-policies/ipv4` | interfaces, original and translated source, destination, service |
| `sonicwallListAccessRules` | `access-rules/ipv4` | zones, action, source, source port, destination, service, priority, logging |
| `sonicwallListPortForwards` | NAT policies, services, addresses, access rules | every forward resolved through groups to ports and host addresses, with the WAN rules that allow it; the WAN ports in use, sorted; overlapping ranges |
| `sonicwallCheckPorts` | as `sonicwallListPortForwards` | whether a TCP or UDP range is free on the WAN, and what uses it if not |

`sonicwallListPortForwards` counts a NAT policy as a forward when it remaps the destination. A loopback (translated
source not original) republishes an inbound forward to the LAN and takes no port of its own; disabled
forwards take none either. Only NAT forwards are counted, not services the firewall itself listens on.

References to other objects come back as names; a group's name is marked `[group]`, and the write tools take
references in the same form. A response in a shape the flattening does not know is an error, not a guess.

Each object type also has create, modify and delete tools (`sonicwallCreateAddressObject`,
`sonicwallModifyNATPolicy`, `sonicwallDeleteDHCPReservation`, and so on). NAT policies and access rules are identified by
name (the API uses UUIDs), so a create refuses a name that is already taken. DHCP reservations are
identified by IP; the IP and MAC cannot be modified, only deleted and created again.

### How a change runs

SonicOS stages API writes in a pending configuration until `POST config/pending` commits them. Every
create, modify, and delete is one transaction:

1. Refuse to start if the session already has pending changes.
2. Make the writes, then commit.
3. Any error before the commit discards everything staged (`DELETE config/pending`).
4. Read the item back and compare it with what was written. A difference raises `DivergenceError` (the
   MCP tools report `DIVERGENCE`); the change stays committed so the difference can be inspected.

A delete is confirmed by reading the item again and getting "not found".

### Publishing a host (the Ammolite pattern)

| Piece | Ammolite | Settings |
|---|---|---|
| Address object | `Ammolite` | LAN, host |
| Service object | `Ammolite Web` | TCP 1996 |
| NAT inbound | `Ammolite Inbound` | any to any interfaces; source any; destination `WAN Interface IP [group]`; translated destination the host; translated source and service original |
| NAT loopback | `Ammolite Loopback` | as inbound, with source `LAN Subnets [group]`, translated source `WAN Interface IP [group]`, source port remap on |
| Access rule | `Ammolite Inbound` | WAN to LAN, allow, source any, destination `WAN Interface IP [group]`, logging on |
| DHCP reservation | `Ammolite` | the host's IP and MAC, the LAN's DNS server and domain, 1440 minutes |

NAT policies created through the API match Ammolite's field for field. An access rule created through the
API differs in two places: SonicOS turns logging off unless it is set (the tools always set it), and the
priority is `auto` where Ammolite's is manual 18.

### SonicOS 6.5.4 API behaviour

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

### Existing configuration

The SonicWall's existing configuration is described with the lab's own details, in the lab folder's README.
- A NAT policy that remaps the destination must keep its outbound interface `any`: SonicOS refuses the
  commit otherwise ("Cannot set Outbound Interface for Destination Remap"). Only the inbound interface
  (X1 for the WAN, X0 for the LAN) can narrow a forward or a loopback.

## Zabbix

The `zabbix*` tools work on the lab's Zabbix server (Zabbix 8.0, at the address `services.yaml` gives) through its
JSON-RPC API, logged in per call as Claude's Zabbix user. Open problems, disabled alerts and unsupported items are
worklists.

| Tool | Does |
|---|---|
| `zabbixListProblems` | Open problems, filtered by host, minimum severity, name, acknowledged, suppressed; sorted by severity, start or host. Each row has the event and trigger IDs, hosts, severity, start, acknowledged, `suppressedUntil`, whether Zabbix allows closing it by hand, and its history of actions and messages |
| `zabbixResolveProblems` | Settles problems with a disposition (below) |
| `zabbixListDisabledAlerts` | Alerts disabled on hosts, with who disabled each and when from the audit log; sorted by when (oldest first), host or severity |
| `zabbixEnableAlerts` | Turns disabled alerts back on, all or none |
| `zabbixListUnsupportedItems` | Enabled items and discovery rules on monitored hosts that Zabbix cannot collect, with the error, the template each comes from, when it last had a value, and the enabled alerts that read it; sorted by host or template |
| `zabbixFindItems` | Numeric items on monitored hosts, filtered by host, name, key or units, with retention and last value |
| `zabbixGetHistory` | Writes items' values over a time range to a local CSV file and returns per-item counts, minimum, maximum, average, first and last times |

| Disposition | Zabbix action | Reason |
|---|---|---|
| `acknowledged` | acknowledge plus message; the problem stays open | required, written to the problem's history |
| `suppressed` | suppress until `suppressUntil` (ISO 8601 with offset, or `indefinitely`) plus message | required |
| `fixed` | close plus message; refused, with nothing done, when any problem's alert does not allow manual close (most template alerts close only when their condition clears) | required |
| `falsePositive` | disables the problem's alert on its host, or with `allHosts` every host's copy | none: Zabbix keeps none, and the alert shows in `zabbixListDisabledAlerts` |

**Data for charts.** `zabbixGetHistory` writes to a file rather than returning values, since a week of one-minute data
is about 10,000 rows per item; charts are drawn from the file. One row per value (`raw`: time, itemID, host, name,
units, value) or per hour (`hourly`, from trends: min, avg, max in place of value); `auto` is raw when the whole range
is still in raw history (the global housekeeping override, 90 days here, or the item's own setting) and hourly
otherwise. Many template items store a value only when it changes (with a periodic heartbeat), so raw series are
uneven in time and are drawn as steps. Times are UTC ISO 8601.

Every write is read back: a reason that does not appear in the problem's history, or an alert whose status did not
change, is an error.

A disabled alert should be a temporary condition, so `zabbixListDisabledAlerts` is reviewed like the problem list.
It leaves out alerts that discovery disabled because what they watched is gone (a removed disk or interface): nobody
decided those, and Zabbix deletes them itself. `who` and `when` come from the audit log and are null once it no longer
holds the change. Problems of disabled alerts stay open in Zabbix but are hidden from `zabbixListProblems`, as in
Zabbix's own UI.

An unsupported item is monitoring that does not work, and any alert reading it can never fire, so
`zabbixListUnsupportedItems` is reviewed the same way; the fix is usually in the template (a Strata clone) rather than
on the host. Items discovery no longer finds are left out, as Zabbix deletes them itself. The template is found by
walking each item's (or, for a discovered item, its prototype's) template chain to the top; items made by nested
discovery (Proxmox guests' filesystems) show origin `nestedDiscovery`, since the API does not link a discovered
prototype back to its template.

**All hosts.** A copy of an alert is found through the template it comes from: an inherited trigger's template
trigger, or a discovered trigger's prototype and that prototype's template. A discovered copy must also have the same
name, since one prototype makes an alert per discovered thing (each Windows service, each disk): `allHosts` on a
StateRepository problem disables StateRepository on every Windows host, not every service alert. Only the copies that
exist now are disabled; hosts added later get the alert enabled. An alert made by nested discovery (a discovery rule
that a discovery made, as the Proxmox template's per-node disks are) cannot be traced to its template through the API,
so `allHosts` refuses it, and such alerts are never counted as another alert's copies.

## Grafana

The `grafana*` tools work on Grafana (at the address `services.yaml` gives) as its service account
`facet` (Editor), whose token is in OpenBao at `services/grafana/facetToken`. Every host ships its logs to Loki through
Alloy, labelled `host` and `job` and, per source, `unit`, `filename`, `container`, `level` and so on; the tools query
Loki through Grafana's data source proxy, so Grafana's login is the only one involved.

| Tool | Does |
|---|---|
| `grafanaListLogSources` | Per host and job: the number of streams and every value of the other labels, optionally narrowed to some hosts or jobs; the first step to finding where a host's or service's logs are |
| `grafanaLabelValues` | The values one label takes, optionally within a stream selector |
| `grafanaQueryLogs` | Lines for a LogQL log query, grouped by stream with nanosecond UTC times; at most `limit` lines (up to 5000), newest or oldest first, with `limitReached` |
| `grafanaQueryLogMetrics` | Time series for a LogQL metric query (`count_over_time`, `rate`, `sum by`), one point per `step`; refused above 20000 points |
| `grafanaListDataSources` | Data sources with each one's health check; a failed check is reported for that source |
| `grafanaListDashboards` | Dashboards with UID, title, folder, tags and URL, by title search or tag |
| `grafanaGetDashboard` | Writes a dashboard's JSON as Grafana serves it (without `id`) to a local file, with its version, folder and provisioning file |
| `grafanaDeployDashboards` | Copies dashboard files to the provisioning folder on Grafana's host and waits until Grafana serves exactly their content |
| `grafanaRemoveDashboards` | Deletes provisioned dashboards' files on Grafana's host and waits until Grafana drops them |
| `grafanaListAnnotations` | Annotations in a time range, by tags (all must match) or dashboard |
| `grafanaCreateAnnotation` | Marks a moment or a span with text and tags, organisation-wide or on one dashboard or panel; read back |
| `grafanaDeleteAnnotation` | Deletes one annotation |

**Dashboards are files.** The dashboards live in the operations repo (`monitoring/grafana/dashboards`), and
Grafana loads them from the provisioning host and folder that `services.yaml` names
every 30 seconds with UI and API changes refused, so git is their history. A change is: edit the repo file, then
`grafanaDeployDashboards` with its path. The tool checks each file (a `uid` and `title`, no `id`, and a UID that is
either new or already loaded from a file of the same name), copies it over SSH as root, sets `root:grafana 0644`, and
polls Grafana until it serves exactly that content (Grafana's own `id` and `version` aside), failing after 2 minutes.
A UID that belongs to a dashboard made in Grafana is refused rather than shadowed. `grafanaGetDashboard` is for
reading what Grafana holds: Grafana returns the fields in its own order and counts `version` per reload, so a repo
dashboard is edited in the repo file, not re-exported.

A log query given to `grafanaQueryLogMetrics`, or a metric query given to `grafanaQueryLogs`, is refused and names the
other tool. Times in every facet tool that takes a range (`zabbixGetHistory` too) are an ISO 8601 time with its offset
or a duration back from now (`15m`, `6h`, `7d`, `2w`); `end` defaults to now.

## Media stack

The `qbittorrent*`, `radarr*`, `sonarr*`, `prowlarr*`, `arr*` and `plex*` tools work on the media server's apps
through their own web APIs over HTTPS, at the addresses `services.yaml` gives (qBittorrent and the arrs behind
magnetite's nginx reverse proxy, Plex on its own port), never over SSH. Each takes its credential from the OpenBao path
`services.yaml` names beside its address: qBittorrent's Web UI login (`username`, `password`), each arr's `apiKey`, and
the Plex server owner's `token`. Nothing a tool returns carries one: download client settings leave out passwords,
qBittorrent's preferences leave out every password, and Prowlarr's search results leave out download links, which
carry its key.

### qBittorrent

| Tool | Does |
|---|---|
| `qbittorrentListTorrents` | Torrents with hash, state, progress, ratio, sizes, seeds and peers, times and paths; by state filter, category (`""` for none), tag or part of the name |
| `qbittorrentTorrentDetails` | One torrent with its files, trackers, seeding time and share limits |
| `qbittorrentAddTorrents` | Adds magnet links or torrent URLs, optionally into an existing category, a save path and tags, or stopped |
| `qbittorrentDeleteTorrents` | Deletes torrents, with or without their files, and waits until qBittorrent drops them; one unknown hash and nothing is deleted |
| `qbittorrentStopTorrents`, `qbittorrentStartTorrents` | Stops or starts torrents |
| `qbittorrentRecheckTorrents`, `qbittorrentReannounceTorrents` | Rechecks downloaded data, or announces to the trackers now |
| `qbittorrentSetCategory` | Moves torrents into an existing category |
| `qbittorrentSetShareLimits` | Ratio, seeding and inactive seeding limits per torrent (-2 global, -1 none) |
| `qbittorrentListCategories`, `qbittorrentCreateCategory` | Categories and their save paths; a new one |
| `qbittorrentTransferInfo` | Version, connection status, speeds, totals, global ratio, free space, DHT nodes, listening port and interface |
| `qbittorrentGetPreferences`, `qbittorrentSetPreferences` | Preferences without passwords; changes read back. The Web UI's login and access settings (`web_ui_*`, `bypass_*`, passwords) are refused: a wrong value locks every client out |

### Radarr, Sonarr and Prowlarr

| Tool | Does |
|---|---|
| `arrSystemStatus` | Version and health checks of radarr, sonarr or prowlarr; for radarr and sonarr also disks and root folders |
| `arrQueue`, `arrRemoveFromQueue` | What radarr or sonarr is downloading or waiting to import, with its messages; removing items, optionally from qBittorrent and the blocklist |
| `arrHistory` | Grabs, imports (with imported and source paths), failures and deletions, newest first; by download (torrent hash) or event type |
| `arrSearchMissing` | Searches for every monitored missing film or episode |
| `arrRunCommand`, `arrCommandStatus` | Any command by name with its options, waiting up to 2 minutes; a command's status |
| `arrManualImportPreview`, `arrManualImport` | The files in a folder the app would import and what it matched them to; importing chosen files to chosen episodes or film, with quality, languages, release group and download taken from the app's own preview |
| `arrDownloadClients` | Download clients and their settings, without passwords |
| `radarrListMovies`, `radarrMovieDetails` | Films with IDs, monitored, file and quality, path, size and profile; narrowed by title, missing or monitored; one film with its history |
| `radarrLookupMovie`, `radarrAddMovie` | Films to add by title or ID; adding one by TMDB ID (root folder and profile named unless there is exactly one of each) |
| `radarrSetMoviesMonitored`, `radarrSearchMovies`, `radarrDeleteMovie` | Monitoring, searching, and removing a film, optionally with its files |
| `sonarrListSeries`, `sonarrSeriesDetails` | Series with episode files against wanted and total; narrowed by title, monitored or incomplete; one series by season |
| `sonarrListEpisodes`, `sonarrMissingEpisodes` | A series' episodes in Sonarr's numbering with their files; every monitored aired episode without a file |
| `sonarrLookupSeries`, `sonarrAddSeries` | Series to add by title or ID; adding one by TVDB ID |
| `sonarrSearch` | Searches a series, a season or particular episodes |
| `sonarrSetEpisodesMonitored`, `sonarrSetSeriesMonitored`, `sonarrDeleteSeries` | Monitoring episodes or series, and removing a series, optionally with its files |
| `prowlarrListIndexers`, `prowlarrSetIndexerEnabled`, `prowlarrTestIndexers` | Indexers with their failures; enabling and disabling one; testing them all |
| `prowlarrSearch`, `prowlarrGrab` | Searching the indexers, most seeded first; sending a result to the download client |
| `prowlarrApplications` | The apps Prowlarr syncs its indexers to |

### Plex

| Tool | Does |
|---|---|
| `plexServerStatus` | Name, version, sign-in, transcode sessions and running scans |
| `plexListLibraries` | Libraries with type, agent, folders, item count and last scan |
| `plexSearch`, `plexRecentlyAdded` | Items by title; what was added last, across libraries or in one |
| `plexShowEpisodes` | A show's episodes as Plex numbers them, in its ordering, with each episode's files and the show's TMDB, TVDB and IMDb IDs |
| `plexSetShowOrdering` | The episode order a show follows: `libraryDefault`, `tmdbAiring`, `tvdbAired`, `tvdbDVD` or `tvdbAbsolute` |
| `plexEditEpisode` | An episode's own title, summary, air date and picture, locked so a refresh keeps them; for one Plex's list has no entry for |
| `plexRefreshLibrary`, `plexRefreshMetadata` | Scans a library or one folder of it; refreshes an item's metadata |
| `plexNowPlaying` | What is playing, by whom, where, how far in, and whether it is transcoded |

Plex's numbering of a show can differ from Sonarr's (aired, DVD or absolute order, from TheTVDB or The Movie
Database). Files imported for a show are numbered the way `plexShowEpisodes` shows it, which is what people watch.

### Which episode a file is

| Tool | Does |
|---|---|
| `plexEpisodeOrderings` | The episode lists Plex offers for a show by its TheTVDB ID (The Movie Database's aired order and its named groups, Plex's own, TheTVDB's deprecated ones), with their sizes; the show need not be in the library |
| `plexOrderedEpisodes` | One of those lists as Plex would number it: season, episode, title, air date, summary |
| `mediaIdentifyEpisodes` | Which episode each video in a folder on the media host is, judged by content: its text subtitles against each episode's title and summary, and frames spread through it against each episode's still. Every file gets a different episode, with a score, the runner-up and whether the match is confident |

The lists come from Plex's own metadata service (`metadata.provider.plex.tv`), read with the Plex token. The evidence
is gathered on the host the files are on (the one qBittorrent's address names) by a probe run with its `python3`,
`ffmpeg` and `curl`: the English text subtitle stream, and a 64-bit difference hash of 48 frames, each trimmed of
letterbox or pillarbox bars, compared with the same hash of each episode's still. Results are cached on the host per
file, so a folder too large for one call is finished by calling again. A title said in the body of a file counts; one
said only in its opening or closing is the recap or the teaser of a neighbour. The file's own number only breaks near
ties, and `confident` is judged on content alone; a file that is not confident is looked at before it is named.

## Secrets: OpenBao

Claude's secrets live in OpenBao (at the address `services.yaml` gives, KV v2 at `secret/`). `facetClient.secretStore` logs in with this
workstation's AppRole on first use, keeps the client token in memory until shortly before its lease ends, and logs in
again after that. Every secret is a set of fields; a login has `username`, `password`, and `comment`, and a private key
is stored in `password`. TLS is verified against the system trust store (the lab's CA). A failure is an error that names the
reason (unreachable, sealed, login or permission denied, not found, malformed); nothing falls back to another source,
and only transient failures (connection errors, HTTP 500, 502, 504) are retried, twice.

| Path | Holds |
|---|---|
| `hosts/<host>/claude` | Claude's login on the inventory host `<host>`; a domain member shares the domain account at `hosts/<domain>/claude` (`hosts/lab.example.test/claude`) |
| `hosts/<host>/owner` | the owner's login, for `enrollHost` only |
| `hosts/<host>/zabbixPsk` | the host's Zabbix agent pre-shared key |
| `services/<target>` | a service login or token; `<target>` is its former Credential Manager target with every character outside `A-Za-z0-9._-/` replaced by `_` (`sonicwall/192.0.2.1` is `services/sonicwall/192.0.2.1`), made by `servicePath` in `secretStore.py` |

The one local secret is the AppRole credential in Windows Credential Manager under `openbao/approle/<workstation>`:
user name is the role ID, password is the secret ID. The MCP servers that read secrets (facet, ammolite,
fordite) take no settings for it: the address comes from `services.yaml` and the entry name is `workstationName` (`workstation` on
every machine; it only names the local entry) in `secretStore.py`.

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
```

Tests: the Linux runner, launcher, and health probe scripts run under Git for Windows' bash, and the Windows job,
transfer, and health probe scripts run under this machine's Windows PowerShell 5.1 (jobs start hidden through
`Win32_Process.Create`, as they do remotely):

```powershell
cd python
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user facet -- <this folder>\.venv\Scripts\python.exe -m facetMcp
```

## Reloading

Claude Code cannot restart an MCP server by itself; only the user can, through `/mcp`. So the process Claude Code
starts is a small front (`front.py`) that holds the connection and runs facet's tools in a worker process
(`python -m facetMcp.worker`), passing every call to it. `reloadFacet` starts a new worker on the code now on disk,
swaps it in, stops the old one, and publishes the tools-changed event on Claude Code's `subscriptions/listen` stream
(the only place a 2026-07-28 connection delivers it), so added and changed tools are callable without `/mcp`. It is refused while other facet calls are running (a job a call started keeps running on its
host either way). If the new worker fails to start, the old one keeps serving and the error returned ends with the
new worker's stderr, such as a traceback. Two things still need `/mcp`: a change to `front.py` itself, and changed
server instructions, which Claude Code reads only when it connects.

The log is `%LOCALAPPDATA%\facet\logs\facet-<date>.log`, one file per day that every running facet appends to,
kept 90 days. It records hosts, job IDs, and
states, never command text or output.
