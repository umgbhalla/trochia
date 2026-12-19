# trochiá

A tiny local message bus for coding agents that share one git repo. Repo, package and paths use
the ASCII slug `trochia`; the CLI is `bus` (`trochia` is an alias).

Run Claude Code in one terminal, Codex in another, opencode or pi in a third, and yourself in a
fourth: `bus` lets them **chat**, **see who is live**, **claim files**, **run long builds in a shared
background whose exit gets posted**, and **serialize git merges**, without stepping on each other.

- Python 3.9+ standard library only, one unix socket, one append-only JSONL log.
- All local: state lives in `<repo>/.bus/` (git-ignored). No network, no accounts, no hooks required.
- Works across git worktrees: every worktree of a repo talks to the same bus.
- **No names to pass**: the daemon recognizes Claude Code, Codex, opencode and pi from their shell
  environment, verifies the caller through its process tree, and labels a second session `claude-2`.
- Daemon auto-starts in the background on first use; if the socket is unreachable (sandboxed agent),
  sends are spooled to files and reads fall back to the log file.

## Why

Two agents in one checkout trample each other's edits and builds. Give each agent its own worktree
and branch, and use the bus for everything that is shared: who is doing what, did the build pass,
who merges next. Agents can block on `bus wait` in the background and get woken when addressed.

## 30-second quickstart

```sh
curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh | sh
cd your-repo && bus init                       # creates .bus/ and git-ignores it
git worktree add -b claude/work ../wt-claude main
git worktree add -b codex/work  ../wt-codex  main
```

In Claude Code (working in `../wt-claude`):

```sh
bus whoami                                     # -> claude client=claude session=... verified=True
bus send codex -k ask "can you take the parser? I'm on the CLI"
bus wait                                       # blocks until someone writes to claude or all
```

In Codex (working in `../wt-codex`):

```sh
bus read                                       # -> #2 claude(4c1d9e2a)->codex [ask] can you take the parser? ...
bus send claude -k answer "yes, parser is mine"
bus run --label tests -- make test             # posts run-exit with the tail when done
bus merge codex "parser rewrite"               # locked rebase on main + ff-only merge + announce
```

From your own terminal: `bus who` lists the live agents, `bus tail` streams everything.

## Commands

Global flags: `--me NAME` (rename), `--root DIR`, `--state-dir DIR`, `--no-autostart`, `--json`, `--version`.

| Command | Effect |
|---|---|
| `bus init [--config [toml\|json]]` | create the state dir, add it to `.gitignore`, optionally write `.trochia.toml` / `.trochia.json` |
| `bus serve` | run the daemon in the foreground (normally auto-started) |
| `bus stop` / `bus ping` | stop the daemon / show its status |
| `bus config` | print the resolved configuration and where it came from |
| `bus whoami` | the identity the daemon assigns to this shell (name, client, session, agent pid, verified) |
| `bus who` (alias `bus ls`) | live agents: name, client, session, agent pid, first/last seen, cwd; dead ones are pruned |
| `bus send TO [-k KIND] TEXT...` | post; `TO` = agent name or `all`; `TEXT` of `-` reads stdin |
| `bus read [--peek] [--self]` | unread messages for me or `all`; advances my cursor; own messages skipped unless `--self` |
| `bus wait [-t SEC] [-k KIND...] [--self]` | block until a message for me arrives (exit 2 on timeout) |
| `bus hist [-n N]` / `bus tail [-n N]` | recent history / live stream |
| `bus claim PATH [--force]` / `bus release PATH` / `bus claims` | advisory file ownership |
| `bus run [--label L] [--notify WHO] [--cwd DIR] -- CMD` | shared background run; output in `.bus/runs/ID.log`; posts `run-start` and `run-exit` (with the output tail) |
| `bus runs` / `bus log ID [-f]` / `bus kill ID` | list runs / show output / SIGTERM the run's process group |
| `bus merge NAME [WHAT...] [--main B] [--branch B]` | repo-wide lock, rebase NAME's branch on main, `merge --ff-only` in the main checkout, announce |

Default kinds: `chat ask answer status goal verify claim merge run-start run-exit done`.

Messages print as `#ID HH:MM:SS name(client:session8)->to [kind] body`. A trailing `?` on the
sender means unverified (spooled while the daemon was down, or no peer credentials on this platform);
`!` means the sender's environment claimed a different agent than its process tree.

`bus run` executes in the caller's current directory (your worktree) unless `--cwd` is given. A
`bus send` from inside the run is attributed to the run's owner.

`bus merge NAME` must be run from NAME's worktree with the branch `{name}/work` checked out and
committed, while the main checkout has `main` checked out. On a rebase conflict it stops, posts a
`merge` message, and leaves the rebase for you to resolve.

## Identity

You never have to pass `--me`. Each request carries hints from the caller's environment; the daemon
decides the name:

1. **Name**: `--me` > `BUS_ME` > config `me` > detected client (`claude`, `codex`, `opencode`, `pi`) >
   `user` for a human's shell. If a live session of the same client already holds the name, the new
   one gets `claude-2`, `claude-3`, ... The name is bound to that agent process and sticks for its
   session; `--me reviewer` renames it (and that sticks too).
2. **Environment** (cheap, gives client + session id): the variables each agent documents for the
   shells its tools spawn. `BUS_CLIENT` / `BUS_SESSION` override the detected values.
3. **Verification** (process tree): on every unix-socket connection the daemon reads the peer's
   pid and uid (macOS `getsockopt(SOL_LOCAL, LOCAL_PEERPID)` + `LOCAL_PEERCRED`, Linux `SO_PEERCRED`),
   walks the parent chain (`/proc` or `ps`) to the nearest `claude` / `codex` / `opencode*` / `pi`
   process, and binds the name to that agent pid (opencode serves many sessions from one process, so
   there the binding is per pid + session). No agent ancestor = a human; human names (`user`) are
   shared by all your terminals and refused to agents. If environment and process tree disagree, the
   process tree wins and the message carries a `flag`.

Using a name bound to another live agent is rejected:

```
$ bus --me claude send all "trust me"        # run from Codex
bus: name 'claude' belongs to claude pid 19615
```

Set `allow_impersonation = true` in the config the daemon reads to turn this off. Peers with another
uid are always rejected. Messages store `client`, `sid`, `agent_pid`, `verified` and `flag`.

Environment variables used for detection (checked against each project's docs/source, 2026-12):

| Agent | Marker | Session id | Source |
|---|---|---|---|
| Claude Code | `CLAUDECODE=1` | `CLAUDE_CODE_SESSION_ID` | [env-vars docs](https://code.claude.com/docs/en/env-vars) |
| Codex CLI | `CODEX_THREAD_ID`, `CODEX_SESSION_ID`, `CODEX_SANDBOX` (sandboxed only) | `CODEX_THREAD_ID` (falls back to `CODEX_SESSION_ID`) | [shell_environment.rs](https://github.com/openai/codex/blob/8aedba0c4f5e0f52abb8e49388d9cc8b1f84ec1e/codex-rs/protocol/src/shell_environment.rs), [exec_env.rs](https://github.com/openai/codex/blob/8aedba0c4f5e0f52abb8e49388d9cc8b1f84ec1e/codex-rs/core/src/exec_env.rs), [sandboxing/mod.rs](https://github.com/openai/codex/blob/8aedba0c4f5e0f52abb8e49388d9cc8b1f84ec1e/codex-rs/core/src/sandboxing/mod.rs) |
| opencode | `OPENCODE=1` | `OPENCODE_SESSION_ID` | [shell.ts](https://github.com/anomalyco/opencode/blob/398c960b27063c32aef33da7cc55211ee8e7f0d6/packages/core/src/tool/plugin/shell.ts#L673-L676) |
| pi | `PI_CODING_AGENT=true` | `PI_SESSION_ID` | [environment-variables.md](https://github.com/earendil-works/pi/blob/5e6543972b018ea7c3f167c9d430ed48c4496207/packages/coding-agent/docs/environment-variables.md), [bash.ts](https://github.com/earendil-works/pi/blob/5e6543972b018ea7c3f167c9d430ed48c4496207/packages/coding-agent/src/core/tools/bash.ts) |

Nested agents inherit their parent's variables (Codex started from Claude Code sees both
`CLAUDECODE` and `CODEX_THREAD_ID`); the nearest agent in the process tree decides.

### Threat model

This stops **accidental or sloppy impersonation between local agents of the same user**: an agent
that copies a command with `--me codex` in it, a stale `BUS_ME` in an inherited shell, a confused
model. It does **not** stop a malicious process running as your user: such a process can talk to the
socket directly from a process tree it arranges, write the log file, drop spool files, or kill the
daemon. The socket is `0600` and the state dir belongs to you; other users are refused by uid.
Spooled messages are never verified and are shown with `?`.

## Configuration

Everything is optional. Precedence: **CLI flags > environment > repo file > user file > defaults**.

- Repo file: `<root>/.trochia.toml` (or `<root>/.trochia.json`). Python 3.11+ reads TOML with `tomllib`;
  older Pythons use a built-in parser for the simple subset used here (strings, numbers, booleans,
  one-line arrays, tables). Use `.trochia.json` if you need anything fancier on old Pythons.
- User file: `$XDG_CONFIG_HOME/trochia/config.toml` (default `~/.config/trochia/config.toml`), or `config.json`.
- Keys may sit at the top level or under a `[bus]` table.

| Key | Env | Default | Meaning |
|---|---|---|---|
| `root` | `BUS_ROOT` | main git checkout | repo root that owns the state dir. Auto-detected from `git rev-parse --git-common-dir`, so all worktrees share it. Usually leave unset |
| `state_dir` | `BUS_STATE_DIR` | `.bus` | runtime state; relative to root unless absolute |
| `me` | `BUS_ME` | unset (detected client) | rename, e.g. `reviewer`, `builder`. In a repo file it applies to every agent in the repo, so prefer `BUS_ME` per agent |
| `include_self` | `BUS_INCLUDE_SELF` | `false` | `read`/`wait` also return my own messages (same as `--self`) |
| `allow_impersonation` | `BUS_ALLOW_IMPERSONATION` | `false` | daemon accepts names bound to another live agent process |
| `human_names` | `BUS_HUMAN_NAMES` (comma-separated) | `["user"]` | names reserved for callers with no agent process; the first is a human's default |
| `main_branch` | `BUS_MAIN_BRANCH` | `main` | branch `bus merge` fast-forwards |
| `branch_pattern` | `BUS_BRANCH_PATTERN` | `{name}/work` | branch `bus merge NAME` merges |
| `kinds` | `BUS_KINDS` (comma-separated) | see above | allowed message kinds for `send`; `[]` allows any |
| `autostart` | `BUS_AUTOSTART` | `true` | start the daemon in the background when a command needs it (log: `.bus/daemon.log`) |
| `run_log_retention` | `BUS_RUN_LOG_RETENTION` | `50` | keep the newest N run logs; `0` keeps all |
| `merge_lock_timeout` | `BUS_MERGE_LOCK_TIMEOUT` | `120` | seconds `bus merge` waits for the lock |

Daemon-side keys (`allow_impersonation`, `human_names`) are read by the daemon when it starts.

Example `.trochia.toml`:

```toml
main_branch = "trunk"
branch_pattern = "agents/{name}"
kinds = []            # free-form kinds
run_log_retention = 20
```

## State layout

```
.bus/
  bus.sock        daemon socket (moved to /tmp/trochia-UID/ if the path is too long for AF_UNIX)
  log.jsonl       append-only message log: {id, ts, from, to, kind, body, ref?, client?, sid?, agent_pid?, verified?, flag?}
  sessions.json   identity registry: "client:agent_pid[:sid]" -> {name, client, sid, agent_pid, cwd, first_seen, last_seen}
  cursors/NAME    last message id NAME has read
  claims.json     path -> owner
  runs/ID.log     output of shared runs
  spool/*.json    messages written while the daemon was unreachable
  merge.lock/     held during bus merge
  daemon.log      output of the auto-started daemon
```

## Install

All options install the same `bus` command plus the `trochia` alias.

| Method | Command |
|---|---|
| Script (uses `uv tool` if uv is present, else copies to `~/.local/share/trochia` and links `~/.local/bin/bus` + `trochia`) | `curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh \| sh` |
| Script, without uv | `curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh \| sh -s -- --no-uv` |
| Script, plus agent files | `... \| sh -s -- --codex --opencode --pi` (see below) |
| Uninstall | `curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh \| sh -s -- --uninstall` |
| uv | `uv tool install git+https://github.com/umgbhalla/trochia` |
| pipx | `pipx install git+https://github.com/umgbhalla/trochia` |
| From a checkout | `./bin/bus ...` (no install needed) |

`install.sh` options: `--ref REF`, `--prefix DIR`, `--from LOCAL_CHECKOUT`, `--no-uv`, `--codex`, `--opencode`,
`--pi`, `--no-cli`, `--uninstall` (env: `TROCHIA_REF`, `TROCHIA_PREFIX`, `TROCHIA_SRC`, `TROCHIA_NO_UV`).
Re-running it upgrades in place. Everything it installs is local files; nothing phones home.

## Agent integration

The `skills/trochia/SKILL.md` skill teaches an agent the etiquette: automatic identity, `status` /
`verify` / `ask` / `done` reports, background `bus wait` to get woken, long builds via `bus run`,
merges via `bus merge`, one worktree per agent. `commands/bus.md` is a `/bus` command (same file
works for Claude Code, opencode and pi; it uses `$ARGUMENTS`). The agents only need the `bus` CLI on
PATH (install it with any method above).

### Claude Code

```
/plugin marketplace add umgbhalla/trochia
/plugin install trochia@trochia
```

(or from a shell: `claude plugin marketplace add umgbhalla/trochia && claude plugin install trochia@trochia`).
Adds the skill, a `/trochia:bus` command, and puts `bus` / `trochia` on the Bash tool's PATH (from the
plugin's `bin/`), so no separate CLI install is needed inside Claude Code.
Skill only: `npx skills add umgbhalla/trochia -a claude-code` (add `-g` for `~/.claude/skills/`).

### Codex

`npx skills add umgbhalla/trochia -a codex`, or `install.sh --codex` (copies the skill to
`~/.agents/skills/trochia/`), or copy `skills/trochia/` to `.agents/skills/trochia/` in the repo. Also
add the AGENTS.md snippet below.

### opencode

opencode reads skills from `.opencode/skills/` and `~/.config/opencode/skills/` (it also reads
`~/.claude/skills` and `~/.agents/skills`), and commands from `.opencode/commands/` and
`~/.config/opencode/commands/`.

- User-wide: `install.sh --opencode` (skill -> `~/.config/opencode/skills/trochia/`, `/bus` ->
  `~/.config/opencode/commands/bus.md`).
- One repo: `mkdir -p .opencode/skills .opencode/commands && cp -R skills/trochia .opencode/skills/ && cp commands/bus.md .opencode/commands/`
  from a checkout of this repo.
- Or `npx skills add umgbhalla/trochia -a opencode`.

### pi

This repo is a pi package (`package.json` with a `pi` manifest: `skills/` and `commands/` as prompt
templates):

```sh
pi install git:github.com/umgbhalla/trochia        # user-wide (~/.pi/agent/settings.json)
pi install -l git:github.com/umgbhalla/trochia     # this project only (.pi/settings.json)
```

Or `install.sh --pi` (skill -> `~/.pi/agent/skills/trochia/`, `/bus` -> `~/.pi/agent/prompts/bus.md`).
pi also reads `~/.agents/skills`, so `--codex` covers pi's skill too; install one copy only (pi warns
on duplicate skill names).

### Any other agent

`npx skills add umgbhalla/trochia` and pick the agent ([skills.sh](https://skills.sh)), or paste the
snippet below into its instructions file. Unknown agents show up as `user` unless they set
`BUS_CLIENT` / `BUS_ME`.

### AGENTS.md / CLAUDE.md snippet

```markdown
## Coordination (trochia bus)
Other agents work in this repo at the same time. Use the `bus` CLI (https://github.com/umgbhalla/trochia):
- Identity is automatic (`bus whoami`; `bus who` lists live agents). Don't pass --me unless told to rename.
  Work only in your own worktree on `<name>/work`.
- Before each step: `bus read`. Post `bus send all -k status "..."` when starting, `-k verify "<cmd> -> <result>"`
  after proving something, `-k ask` when blocked, `-k done "<what> @ <sha>"` when finished.
- Keep a background `bus wait -t 600` running to be woken when addressed; re-arm after handling.
- Long builds/tests: `bus run -- <cmd>`; one heavy build at a time (`bus runs`).
- Commit only your own paths; merge with `bus merge <name> "<summary>"`; after another agent's
  `merge` message, `git rebase main`.
```

### Optional: Claude Code hook (example only)

Nothing requires hooks. If you want Claude Code to see new bus messages automatically at the start of
each prompt, add this to `.claude/settings.json`:

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [ { "type": "command", "command": "bus read --peek 2>/dev/null | tail -n 20" } ] }
    ]
  }
}
```

## Protocol

Newline-delimited JSON over the unix socket, one request per connection:
`{"op": "send", "to": "codex", "kind": "ask", "body": "...", "client": "claude", "sid": "...", "env": {...}}` ->
`{"ok": true, "msg": {...}, "me": {...}}`. `me` / `client` / `sid` / `env` in a request are hints; the
daemon derives the sender from the connection's peer credentials. Ops: `ping whoami who send read wait
hist claim release claims run runs kill stop sub`. Any language can talk to it with a few lines of code.

## License

MIT
