# facet

The base layer for reaching the home lab's hosts. The caller names a host and what to run there; facet picks the
transport and Claude's login from the inventory, so connection details never reach the conversation. Servers for
deeper work on one product (the SonicWall, later Active Directory) sit beside it and can import `facetClient`.

| Package | Role |
|---|---|
| `python/facetClient` | Credential Manager access (`credentials.py`), the inventory (`inventory.py`), SSH connections (`sshConnection.py`), jobs on Linux hosts (`linuxJobs.py`), bounded output decoding (`jobOutput.py`), file transfer with Linux hosts (`linuxFiles.py`), and enrollment (`linuxEnrollment.py`) |
| `python/facetMcp` | The `facet` MCP server |

## Tools

| Tool | Does |
|---|---|
| `listHosts` | The inventory, with each host's transport, credential entry, and whether that entry exists |
| `run` | Starts a job of shell entries on one or more hosts in parallel and waits up to `wait` seconds for it |
| `getJob` | A job's state and output, waiting up to `wait` seconds for it to finish |
| `listJobs` | The jobs kept on a host |
| `cancelJob` | Stops a running job |
| `getFile` | Copies a file from a host to this workstation |
| `putFile` | Copies a file from this workstation to a host |
| `enrollHost` | Gives Claude its own account on a Linux host, using the owner's stored login once |

Linux hosts only so far; Windows (WinRM) is next.

## Jobs

Every `run` is a job on the host, so nothing is lost when a tool call ends, Claude Code moves it to the
background, or the server restarts:

1. One SSH command writes the entries and two scripts into `~/.facet/jobs/<jobName>/` (mode 700), checks every
   entry with `<shell> -n` (`bash -O extglob -n` on bash hosts), and refuses to start if any entry does not parse.
2. The supervisor (`runner.sh`) starts in its own session (`setsid -f`, stdin and terminal detached), restores the
   caller's umask, and runs the entries shell (`entries.sh`). That shell starts in Claude's home with no positional
   parameters, sources each entry with its stdout, stderr, and exit code going to `<n>.stdout`, `<n>.stderr`,
   `<n>.exit`, and stops after the first entry that exits non-zero. Shell state, including options like `set -e`,
   carries from entry to entry.
3. When the entries shell ends, the supervisor records the exit code of an entry that ended it without being
   recorded (`exit`, `exec`, a fatal signal) and writes `finished`. Entries run outside the supervisor's shell, so
   their traps and `exec` cannot stop the bookkeeping.
4. facet reads the folder over SFTP. It checks whether the supervisor is alive before listing the folder:
   `cancelled` gives cancelled, `finished` and the exit codes give completed or failed, and an unfinished job is
   running while its supervisor lives and lost otherwise.

`cancelJob` first confirms that the recorded pid is still this job's supervisor (its `/proc/<pid>/cmdline` names
the job), so a pid reused after a reboot is never signalled. It then sends SIGTERM to the job's process group
(the stopped entry records 143) and, if any of the group is still there after 10 seconds, SIGKILL. A command run
through sudo sits in its own group: sudo passes SIGTERM on to it but cannot pass on SIGKILL.

Starting a job prunes that host's jobs that finished more than 7 days ago, and lost jobs whose folders are that old.

A job ID is `<host>/<jobName>`; facet keeps no job records of its own.

Each stream comes back as at most `outputLimit` bytes: whole, or its start and end around a
`[facet: N bytes omitted]` marker, with the full size and path in `stdoutTruncated` or `stderrTruncated`. Output
that is not valid UTF-8 comes back with replacement characters and a `stdoutInvalidUTF8` or `stderrInvalidUTF8` flag.

`wait` stops at 1500 seconds: Claude Code aborts a stdio tool call that sends nothing for 30 minutes, and facet sends
no progress notifications, since one that arrives after the result makes Claude Code drop the server's connection.

## Files

`getFile` and `putFile` move one file; a folder is archived with `run` first. A remote path is absolute or relative
to Claude's home (`~/` works); a local path must be absolute. Neither replaces an existing file without `overwrite`.

| | Without `sudo` | With `sudo` |
|---|---|---|
| `getFile` | SFTP as Claude's account | `stat` then `cat` as root, streamed over the SSH channel |
| `putFile` | SFTP to a temporary name beside the target, then renamed over it; an existing file keeps its mode | SFTP into `~/.facet/uploads`, then as root into a temporary file beside the target, renamed over it; an existing file keeps its owner and mode, a new one is `root:root 644` |

Both directions write a temporary file and move it into place whole, so a failed transfer leaves the old file (or
nothing). A remote symlink is followed to the file it names. Missing local folders are created; a remote folder
must exist. Sizes are checked before the file moves into place.

## Enrollment

`enrollHost(host, ownerCredential)` sets up Claude's account on a Linux host that is not in a domain.
`ownerCredential` names the owner's Credential Manager entry for the host: `ssh/<address>`, or
`proxmoxProvision/<address>`, whose `root@pam` is the Linux root (any other realm or a domain account is refused).

1. Logs in with the owner's entry. A host key never seen before is trusted and appended to `known_hosts`; this is the
   only place facet accepts an unknown key, and a changed key is refused here too.
2. Uploads a setup script and runs it as root: directly for root, otherwise through `sudo -S` with the owner's
   password on stdin. The script runs with stdin closed, so the password is never read as a command.
3. As root: installs `sudo` with `apt-get` when it is missing (Proxmox VE ships without it), creates the local
   `claude` account if needed, makes a new ed25519 key its only authorized key, and installs
   `/etc/sudoers.d/claude` (`NOPASSWD: ALL`) after `visudo -c` passes.
4. Logs in as `claude` with the new key and checks that `sudo -n` gives root.
5. Saves the private key as `claude/<address>` (user `claude`).

Running it again replaces the key. The owner's entry stays; removing it is part of the credential cleanup, since
other scripts in operations still use it.

## Inventory

`operations/hosts/inventory.yaml` maps host name to fields; Claude keeps it. A duplicate name, an unknown field, or a
missing required field is an error.

| Field | Hosts | Meaning |
|---|---|---|
| `address` | all | DNS name or IP; for SSH it must match the host's `known_hosts` entry |
| `os` | all | `linux`, `windows`, `sonicos` (the firewall, which facet refers to the sonicwall MCP), or `appliance` (listed only; facet has no access to it) |
| `shell` | linux | `bash` or `sh`: the shell that runs entries |
| `domain` | linux, windows, optional | the AD domain the host is joined to |
| `purpose` | all, optional | what the host is for |

Claude's login is the Credential Manager entry `claude/<domain>` for a domain member and `claude/<address>`
otherwise. A Linux entry holds an OpenSSH ed25519 private key (or a password); its user name is the account. SSH
checks host keys against `%USERPROFILE%\.ssh\known_hosts` and refuses unknown or changed keys.

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
```

Tests (the runner and launcher scripts run under Git for Windows' bash):

```powershell
cd python
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user facet --env facetInventory=<operations>\hosts\inventory.yaml -- <this folder>\.venv\Scripts\python.exe -m facetMcp
```

The log is `%LOCALAPPDATA%\facet\logs\facet.log`, rotated daily and kept 90 days. It records hosts, job IDs, and
states, never command text or output.
