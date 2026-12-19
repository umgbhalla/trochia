# agent-bus

A tiny local message bus for coding agents that share one git repo.

Run Claude Code in one terminal, Codex in another, and yourself in a third: `bus` lets them
**chat**, **claim files**, **run long builds in a shared background whose exit gets posted**, and
**serialize git merges**, without stepping on each other.

- One file of Python (stdlib only, Python 3.9+), one unix socket, one append-only JSONL log.
- All local: state lives in `<repo>/.bus/` (git-ignored). No network, no accounts, no hooks required.
- Works across git worktrees: every worktree of a repo talks to the same bus.
- Daemon auto-starts in the background on first use; if the socket is unreachable (sandboxed agent),
  sends are spooled to files and reads fall back to the log file.

## Why

Two agents in one checkout trample each other's edits and builds. Give each agent its own worktree
and branch, and use the bus for everything that is shared: who is doing what, did the build pass,
who merges next. Agents can block on `bus wait` in the background and get woken when addressed.

## 30-second quickstart

```sh
curl -fsSL https://raw.githubusercontent.com/umgbhalla/agent-bus/main/install.sh | sh
cd your-repo && bus init                       # creates .bus/ and git-ignores it
git worktree add -b claude/work ../wt-claude main
git worktree add -b codex/work  ../wt-codex  main
```

Terminal 1:

```sh
cd ../wt-claude && export BUS_ME=claude
bus send codex -k ask "can you take the parser? I'm on the CLI"
bus wait                                       # blocks until someone writes to claude or all
```

Terminal 2:

```sh
cd ../wt-codex && export BUS_ME=codex
bus read                                       # -> #2 claude->codex [ask] can you take the parser? ...
bus send claude -k answer "yes, parser is mine"
bus run --label tests --notify codex -- make test   # posts run-exit with the tail when done
# ...commit...
bus merge codex "parser rewrite"               # locked rebase on main + ff-only merge + announce
```

Watch everything live from a third terminal with `bus tail`.

## Commands

Global flags: `--me NAME`, `--root DIR`, `--state-dir DIR`, `--no-autostart`, `--json`, `--version`.

| Command | Effect |
|---|---|
| `bus init [--config [toml\|json]]` | create the state dir, add it to `.gitignore`, optionally write `.bus.toml` / `.bus.json` |
| `bus serve` | run the daemon in the foreground (normally auto-started) |
| `bus stop` / `bus ping` | stop the daemon / show its status |
| `bus config` | print the resolved configuration and where it came from |
| `bus send TO [-k KIND] TEXT...` | post; `TO` = agent name or `all`; `TEXT` of `-` reads stdin |
| `bus read [--peek]` | unread messages for me or `all`; advances my cursor |
| `bus wait [-t SEC] [-k KIND...]` | block until a message for me arrives (exit 2 on timeout) |
| `bus hist [-n N]` / `bus tail [-n N]` | recent history / live stream |
| `bus claim PATH [--force]` / `bus release PATH` / `bus claims` | advisory file ownership |
| `bus run [--label L] [--notify WHO] [--cwd DIR] -- CMD` | shared background run; output in `.bus/runs/ID.log`; posts `run-start` and `run-exit` (with the output tail) |
| `bus runs` / `bus log ID [-f]` / `bus kill ID` | list runs / show output / SIGTERM the run's process group |
| `bus merge NAME [WHAT...] [--main B] [--branch B]` | repo-wide lock, rebase NAME's branch on main, `merge --ff-only` in the main checkout, announce |

Default kinds: `chat ask answer status goal verify claim merge run-start run-exit done`.

`bus run` executes in the caller's current directory (your worktree) unless `--cwd` is given, with
`BUS_ME` set to the owner so the command itself can `bus send`.

`bus merge NAME` must be run from NAME's worktree with the branch `{name}/work` checked out and
committed, while the main checkout has `main` checked out. On a rebase conflict it stops, posts a
`merge` message, and leaves the rebase for you to resolve.

## Configuration

Everything is optional. Precedence: **CLI flags > environment > repo file > user file > defaults**.

- Repo file: `<root>/.bus.toml` (or `<root>/.bus.json`). Python 3.11+ reads TOML with `tomllib`;
  older Pythons use a built-in parser for the simple subset used here (strings, numbers, booleans,
  one-line arrays, tables). Use `.bus.json` if you need anything fancier on old Pythons.
- User file: `$XDG_CONFIG_HOME/agent-bus/config.toml` (default `~/.config/agent-bus/config.toml`), or `config.json`.
- Keys may sit at the top level or under a `[bus]` table.

| Key | Env | Default | Meaning |
|---|---|---|---|
| `root` | `BUS_ROOT` | main git checkout | repo root that owns the state dir. Auto-detected from `git rev-parse --git-common-dir`, so all worktrees share it. Usually leave unset |
| `state_dir` | `BUS_STATE_DIR` | `.bus` | runtime state; relative to root unless absolute |
| `me` | `BUS_ME` | `user` | default identity |
| `main_branch` | `BUS_MAIN_BRANCH` | `main` | branch `bus merge` fast-forwards |
| `branch_pattern` | `BUS_BRANCH_PATTERN` | `{name}/work` | branch `bus merge NAME` merges |
| `kinds` | `BUS_KINDS` (comma-separated) | see above | allowed message kinds for `send`; `[]` allows any |
| `autostart` | `BUS_AUTOSTART` | `true` | start the daemon in the background when a command needs it (log: `.bus/daemon.log`) |
| `run_log_retention` | `BUS_RUN_LOG_RETENTION` | `50` | keep the newest N run logs; `0` keeps all |
| `merge_lock_timeout` | `BUS_MERGE_LOCK_TIMEOUT` | `120` | seconds `bus merge` waits for the lock |

Example `.bus.toml`:

```toml
main_branch = "trunk"
branch_pattern = "agents/{name}"
kinds = []            # free-form kinds
run_log_retention = 20
```

## State layout

```
.bus/
  bus.sock        daemon socket (moved to /tmp/agent-bus-UID/ if the path is too long for AF_UNIX)
  log.jsonl       append-only message log: {id, ts, from, to, kind, body, ref?}
  cursors/NAME    last message id NAME has read
  claims.json     path -> owner
  runs/ID.log     output of shared runs
  spool/*.json    messages written while the daemon was unreachable
  merge.lock/     held during bus merge
  daemon.log      output of the auto-started daemon
```

## Install

All options install the same `bus` command.

| Method | Command |
|---|---|
| Script (uses `uv tool` if uv is present, else copies to `~/.local/share/agent-bus` and links `~/.local/bin/bus`) | `curl -fsSL https://raw.githubusercontent.com/umgbhalla/agent-bus/main/install.sh \| sh` |
| Script, without uv | `curl -fsSL .../install.sh \| sh -s -- --no-uv` |
| Uninstall | `curl -fsSL .../install.sh \| sh -s -- --uninstall` |
| uv | `uv tool install git+https://github.com/umgbhalla/agent-bus` |
| pipx | `pipx install git+https://github.com/umgbhalla/agent-bus` |
| From a checkout | `./bin/bus ...` (no install needed) |

`install.sh` options: `--ref REF`, `--prefix DIR`, `--from LOCAL_CHECKOUT`, `--no-uv`, `--uninstall`
(env: `AGENT_BUS_REF`, `AGENT_BUS_PREFIX`, `AGENT_BUS_SRC`, `AGENT_BUS_NO_UV`). Re-running it upgrades in place.

## Agent integration

The `skills/agent-bus/SKILL.md` skill teaches an agent the etiquette: identity, `status` / `verify` /
`ask` / `done` reports, background `bus wait` to get woken, long builds via `bus run --notify`,
merges via `bus merge`, one worktree per agent.

| Agent | How |
|---|---|
| Claude Code (plugin) | `/plugin marketplace add umgbhalla/agent-bus` then `/plugin install agent-bus@agent-bus`. Adds the skill, a `/agent-bus:bus` command, and puts `bus` on the Bash tool's PATH (from the plugin's `bin/`) |
| Claude Code (skill only) | `npx skills add umgbhalla/agent-bus -a claude-code` (project `.claude/skills/`, add `-g` for `~/.claude/skills/`) |
| Codex | `npx skills add umgbhalla/agent-bus -a codex`, or copy `skills/agent-bus/` to `.agents/skills/agent-bus/` (repo) or `~/.agents/skills/agent-bus/` (user). Also add the AGENTS.md snippet below |
| Any skills.sh agent (Cursor, Gemini CLI, ...) | `npx skills add umgbhalla/agent-bus` and pick the agent; see [skills.sh](https://skills.sh) |
| Anything else | Paste the AGENTS.md snippet into the agent's instructions file |

### AGENTS.md / CLAUDE.md snippet

```markdown
## Coordination (agent-bus)
Other agents work in this repo at the same time. Use the `bus` CLI (https://github.com/umgbhalla/agent-bus):
- Identity: always `bus --me <your-name>` (codex, claude, user). Work only in your own worktree on `<name>/work`.
- Before each step: `bus read`. Post `bus send all -k status "..."` when starting, `-k verify "<cmd> -> <result>"`
  after proving something, `-k ask` when blocked, `-k done "<what> @ <sha>"` when finished.
- Keep a background `bus wait -t 600` running to be woken when addressed; re-arm after handling.
- Long builds/tests: `bus run --notify <your-name> -- <cmd>`; one heavy build at a time (`bus runs`).
- Commit only your own paths; merge with `bus merge <your-name> "<summary>"`; after another agent's
  `merge` message, `git rebase main`.
```

### Optional: Claude Code hook (example only)

Nothing requires hooks. If you want Claude Code to see new bus messages automatically at the start of
each prompt, add this to `.claude/settings.json` (requires `BUS_ME` in Claude's environment):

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
`{"op": "send", "me": "claude", "to": "codex", "kind": "ask", "body": "..."}` ->
`{"ok": true, "msg": {...}}`. Ops: `ping send read wait hist claim release claims run runs kill stop sub`.
Any language can talk to it with a few lines of code.

## License

MIT
