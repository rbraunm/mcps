# mcps

MCP servers for Claude Code, one folder per server. These are the owner's coding standards; the
servers' own rules follow at the end.

## Privacy
- Do not use the owner's real name anywhere: code, comments, docs, or commit messages. Use "the user" or "the owner".

## Git workflow
- Always work on the `claude` branch. Never commit to or push `main`.
- One commit per logical checkpoint, not per file edit. Commit and push to `claude` at each checkpoint; it is the safety net, so work is never lost.
- No PRs unless the owner explicitly asks for one.
- Code commits list what changed, with no narrative.
- Git is the history: no changelogs, dated entries, or revision tables in files. Documents describe the present.
- Talk before building. Surface forks and decisions before executing. Work one item at a time.

## Code style
- ASCII only in code and comments: no em-dashes, curly quotes, or other non-ASCII characters. Markdown files may use non-ASCII.
- 2-space indentation in all code.
- Python targets 3.14.

### Naming: drinkingCamelCaseWithABBR
Constants, variables, functions, resource names, enums, and files. The first word is fully lowercase (proper nouns, product names, and acronyms included); every later word is capitalized; an acronym is one word and keeps its own casing after the first position.

| Token | First position | Non-first position |
|---|---|---|
| FileNet | `filenetCodeTemplate` | `codeTemplateForFileNet` |
| API | `apiKey` | `validateAPIKey` |
| JSON | `jsonPayload` | `serializeJSONPayload` |
| ID | `idGenerator` | `userID` |

- Adjacent acronyms: only the leading token lowercases (`awsAPIClient`, `dicomSCPServer`).
- Full words, no unnecessary abbreviations: `parameter` not `param`, `definition` not `def`, `message` not `msg`, `request` not `req`.
- Names describe purpose, not type: `customerRecords` not `customerArray`, `isEnabled` not `enabledFlag`.
- Files follow the same rule: `dicomParser.py`, `filenetCodeTemplate.json`.
- Names imposed by a third-party API (framework hooks, fixture names) stay as the API requires.

### Comments
Code carries almost no comments. No narrative comments and none that describe normal code. A comment survives only when it records a *why* the code cannot show and that someone would break the code without knowing. Docstrings meet the same bar: one line, or none when they would only restate the name.

## Code philosophy
- No silent fallbacks. Fail loud and early. A missing required config field, an out-of-domain input, or a failed operation must raise -- do not clamp, coerce, substitute a default, or swallow the error. No second strategy that kicks in when the primary fails. Retries for known transient failures are fine. A crash in development is a gift; a silent wrong answer in production is a disaster.
- Validate at the boundary where bad data enters, ideally at construction time.
- Refactor aggressively. No dead code, deprecated paths, or "just in case" fallbacks. When a representation changes, delete the old one -- do not comment it out or keep it alongside.
- No legacy code without consumers. With no external consumers there is no backward compatibility to preserve; change signatures, rename fields, delete superseded subsystems.
- Derive, don't duplicate. Compute values from the canonical data at the call site; do not store or transmit derivations.
- Avoid small or niche third-party packages; never use third-party code from individual developers with few commits.

## Logging
- Default level informational. Raise it temporarily for testing, then return it to informational.
- 90-day retention with rotation.
- No PII or sensitive information in logs.
- Categories: Informational (application flow), Warnings (non-fatal, with severity), Errors (actionable, contextual), Debug (step-by-step with IDs), Verbose (detailed flow with some IDs).

## Testing
- Tests verify actual behavior. Every assertion must check something that could plausibly be wrong; a trivially-true assertion is decoration, not a test.
- No monkeypatching the code path under test. Test doubles for infrastructure boundaries (network, DB, filesystem) are fine; doubles that replace the logic under test are not.
- No code written to satisfy tests. The code does the right thing and tests verify it. If a refactor changes a signature, update call sites and tests -- do not contort the code to keep a test green.
- No stub tests: no test functions without real assertions. A TODO comment is the honest placeholder.
- No self-comparison tautologies and no duplicate test names.
- Test names match their assertions. Prefer exact and structural assertions over range and existence checks.

## PowerShell
- Target Windows PowerShell 5.1 only (not 7+).
- ASCII only: no em-dashes, no box-drawing characters.
- `Join-Path` takes at most two arguments; nest for deeper paths (the 3+ argument form is 7+ only).
- CRLF line endings.
- `New-Object`, not `::new()`.
- `RNGCryptoServiceProvider`, not `RandomNumberGenerator.Fill()`.
- No external PowerShell modules; no vendored DLLs.
- Functions are PascalCase Verb-Noun with approved verbs and fully capitalized initialisms; parameters and variables are drinkingCamelCaseWithABBR.

## Python
- Invoke as `python`, not `python3`.

## Servers in this repo
- Each folder is one server and its own Python project: `pyproject.toml` with pinned dependencies, the packages and `tests` under `python/`, and its own `.venv`. Its README carries the tool table, setup, the test command, and the `claude mcp add` line that registers it; keep the tool table current as tools land.
- The top-level README lists every server here and the ones kept in other repos.
- stdout is the MCP protocol channel; nothing else prints to it.
- Expected tool failures raise `ToolError` with the reason; any other exception reaches the client with its reason hidden.
- Secrets come from OpenBao, never from tool arguments, environment variables, or the repo.
- Nothing about the lab is committed here: no host names, addresses, or service endpoints. They come from the lab folder `facetClient.labSettings` reads (`%LOCALAPPDATA%\facet\settings.json` names it); `facet/labExample` shows its files with invented hosts. Tests and docs use invented names (`example.test`, 192.0.2.x).
- A setting that differs by machine (a local folder) is a required environment variable named in drinkingCamelCase, set with --env on the server's user-scope claude mcp add line and never committed; the server fails at startup, naming the variable, when it is missing or invalid.
