# facet

The base layer for reaching the home lab's hosts. The caller names a host and what to run there; facet picks the
transport and Claude's login from the inventory, so connection details never reach the conversation. Servers for
deeper work on one product (the SonicWall, later Active Directory) sit beside it and can import `facetClient`.

| Package | Role |
|---|---|
| `python/facetClient` | Credential Manager access (`credentials.py`), the inventory (`inventory.py`), SSH connections (`sshConnection.py`), jobs on Linux hosts (`linuxJobs.py`), bounded output decoding (`jobOutput.py`), and file transfer with Linux hosts (`linuxFiles.py`) |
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

Linux hosts only so far; Windows (WinRM) is next.

## Jobs

Every `run` is a job on the host, so nothing is lost when a tool call ends, Claude Code moves it to the
background, or the server restarts:

1. One SSH command writes the entries and a runner script into `~/.facet/jobs/<jobName>/` (mode 700), checks every
   entry with `<shell> -n`, and refuses to start if any entry does not parse.
2. The runner starts in its own session (`setsid`, stdin and terminal detached), sources each entry in one shell
   with its stdout, stderr, and exit code going to `<n>.stdout`, `<n>.stderr`, `<n>.exit`, and stops after the first
   entry that exits non-zero.
3. facet reads the folder over SFTP. The state comes from the files: `finished` and the exit codes give completed or
   failed, `cancelled` gives cancelled, and an unfinished job whose runner process is gone is lost.

`cancelJob` sends SIGTERM to the job's process group (the runner records 143 for the entry it stopped) and SIGKILL
after 10 seconds. Starting a job prunes that host's jobs that finished more than 7 days ago.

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
| `getFile` | SFTP as Claude's account | `cat` as root, streamed over the SSH channel |
| `putFile` | SFTP as Claude's account; the remote folder must exist | SFTP into `~/.facet/uploads`, then `cp` as root: an existing file keeps its owner and mode, a new one is `root:root 644` |

A download lands under a temporary name beside `localPath` and is moved into place whole, so a failed transfer
leaves the old file (or nothing). Missing local folders are created. Sizes are checked after every transfer.

## Inventory

`operations/hosts/inventory.yaml` maps host name to fields; Claude keeps it. A duplicate name, an unknown field, or a
missing required field is an error.

| Field | Hosts | Meaning |
|---|---|---|
| `address` | all | DNS name or IP; for SSH it must match the host's `known_hosts` entry |
| `os` | all | `linux`, `windows`, or `sonicos` (the firewall, which facet refers to the sonicwall MCP) |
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
