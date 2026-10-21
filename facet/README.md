# facet

The base layer for reaching the home lab's hosts. The caller names a host and what to run there; facet picks the
transport (SSH for Linux, WinRM for Windows, SSH with a Comware command line for HPE 1920 switches) and Claude's login from the inventory, so connection details never reach
the conversation. Servers for deeper work on one product (the SonicWall, later Active Directory) sit beside it and
can import `facetClient`.

| Package | Role |
|---|---|
| `python/facetClient` | the OpenBao secret store (`secretStore.py`) and the AppRole credential it reads from Credential Manager (`credentials.py`), the inventory (`inventory.py`), connections (`sshConnection.py`, `winrmConnection.py`), jobs (`linuxJobs.py`, `windowsJobs.py`, `comwareJobs.py`), the legacy SSH client the 1920 needs (`legacySSH.py`), bounded output decoding (`jobOutput.py`), file transfer (`linuxFiles.py`, `windowsFiles.py`), health checks (`hostHealth.py`), and enrollment (`linuxEnrollment.py`, `windowsEnrollment.py`) |
| `python/facetMcp` | The `facet` MCP server |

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
for the host, which must be `hosts/<host>/owner` (for example `hosts/onyx/owner`); it is used once and kept, except where noted. The owner's password only ever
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

## Inventory

`inventory.yaml`, beside this README, maps host name to fields; Claude keeps it. A duplicate name, an unknown field, or a
missing required field is an error.

| Field | Hosts | Meaning |
|---|---|---|
| `address` | all | DNS name or IP; for SSH it must match the host's `known_hosts` entry |
| `os` | all | `linux`, `windows`, `comware` (an HPE 1920 switch), `sonicos` (the firewall, which facet refers to the sonicwall MCP), or `appliance` (listed only; facet has no access to it) |
| `shell` | linux | `bash` or `sh`: the shell that runs entries |
| `domain` | linux, windows, optional | the AD domain the host is joined to |
| `purpose` | all, optional | what the host is for |
| `services` | linux, windows, optional | label to what `checkHealth` checks: one identifier or a list (see Health) |

Claude's login is the OpenBao secret `hosts/<domain>/claude` for a domain member and `hosts/<host>/claude` otherwise, with fields `username` and `password`. A Linux secret holds an OpenSSH ed25519 private key or a password; a Windows secret holds a password. SSH
checks host keys against `%USERPROFILE%\.ssh\known_hosts` and refuses unknown or changed keys. WinRM uses HTTP on
port 5985 with NTLM and message encryption.

## Secrets: OpenBao

Claude's secrets live in OpenBao (`corundum`, KV v2 at `secret/`). `facetClient.secretStore` logs in with this
workstation's AppRole on first use, keeps the client token in memory until shortly before its lease ends, and logs in
again after that. Every secret is a set of fields; a login has `username`, `password`, and `comment`, and a private key
is stored in `password`. TLS is verified against the system trust store (AGATE-CA). A failure is an error that names the
reason (unreachable, sealed, login or permission denied, not found, malformed); nothing falls back to another source,
and only transient failures (connection errors, HTTP 500, 502, 504) are retried, twice.

| Path | Holds |
|---|---|
| `hosts/<host>/claude` | Claude's login on the inventory host `<host>`; a domain member shares the domain account at `hosts/<domain>/claude` (`hosts/lab.example.test/claude`) |
| `hosts/<host>/owner` | the owner's login, for `enrollHost` only |
| `hosts/<host>/zabbixPsk` | the host's Zabbix agent pre-shared key |
| `services/<target>` | a service login or token; `<target>` is its former Credential Manager target with every character outside `A-Za-z0-9._-/` replaced by `_` (`sonicwall/192.0.2.1` is `services/sonicwall/192.0.2.1`), made by `servicePath` in `secretStore.py` |

The one local secret is the AppRole credential in Windows Credential Manager under `openbao/approle/<workstation>`:
user name is the role ID, password is the secret ID. The MCP servers that read secrets (facet, sonicwall, ammolite,
fordite) take no settings for it: the address is `openBaoAddress` and the entry name `workstationName` (`workstation` on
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

The log is `%LOCALAPPDATA%\facet\logs\facet.log`, rotated daily and kept 90 days. It records hosts, job IDs, and
states, never command text or output.
