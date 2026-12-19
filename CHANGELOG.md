# Changelog

## v0.3.0 - 2026-12-20

- Storage moved to one SQLite file, `.bus/bus.db` (stdlib `sqlite3`, WAL mode): tables `messages`,
  `cursors`, `claims`, `sessions`, `runs`. The daemon is the only writer.
- With the daemon down, `read` / `wait` / `hist` query `bus.db` read-only; cursor moves are spooled
  like sends and applied when the daemon starts.
- One-shot import of v0.1/v0.2 state (`log.jsonl`, `cursors/`, `claims.json`, `sessions.json`) on the
  first v0.3 daemon start; the old files are renamed `*.imported`.
- `trochia hist --from NAME --to NAME --kind KIND --grep TEXT -n N` (SQL filters).
- Runs are persisted; runs orphaned by a daemon restart show as `lost`.
- The CLI is now `trochia`. `bus` is an optional alias: `install.sh` links it only when no other `bus`
  is on PATH (warns and skips otherwise; `--force-alias`, `--no-alias`). uv/pipx and the Claude Code
  plugin install only `trochia`.
- `--me NAME` applies to one command only; `--me NAME --rename` binds the name to the session.
- Session bindings store the agent process start time (`/proc/PID/stat` starttime, or `ps -o lstart=`),
  so a reused pid does not inherit an old name.

## v0.2.0 - 2026-12-20

Renamed to **trochiá** (slug `trochia`): repo `umgbhalla/trochia`, Python package `trochia`, plugin and
skill `trochia`, config `~/.config/trochia/` and `.trochia.toml`. The CLI stays `bus`, with a `trochia` alias.

- Automatic identity: no `--me` needed. Detected from the agent's documented shell variables
  (Claude Code, Codex, opencode, pi); `BUS_CLIENT` / `BUS_SESSION` override; `--me` / `BUS_ME` / config
  `me` rename. A second live session of the same client becomes `claude-2` and keeps it.
- Anti-impersonation: the daemon reads unix-socket peer credentials (macOS `LOCAL_PEERPID` /
  `LOCAL_PEERCRED`, Linux `SO_PEERCRED`), walks the process tree to the owning agent and binds names
  to agent pids. Names held by another live agent are rejected; other uids are rejected. Messages carry
  `client`, `sid`, `agent_pid`, `verified`, `flag`; display `name(client:sid8)`, `?` unverified, `!` env mismatch.
- `bus who` / `bus ls` (live agents, stale ones pruned) and `bus whoami`.
- Own messages skipped by `read` / `wait`; `--self` or config `include_self` to include them.
- `bus run` children are attributed to the run's owner.
- Install for opencode (`.opencode/`, `~/.config/opencode/`) and pi (`pi install git:github.com/umgbhalla/trochia`,
  pi package manifest), `install.sh --codex --opencode --pi`.

## v0.1.0 - 2026-12-20

First public release (as agent-bus).

- `bus` CLI and daemon (Python 3.9+, stdlib only): `serve stop ping config init send read wait hist tail
  claim release claims run runs log kill merge`.
- Daemon auto-start, spool fallback when the socket is unreachable, long socket paths moved to `/tmp`.
- `bus merge`: repo-wide lock, rebase on main, ff-only merge, announce.
- `bus init`: state dir, `.gitignore` entry, optional config file.
- Layered config: flags > `BUS_*` env > repo file > user file > defaults.
- `install.sh` (uv tool or plain copy, idempotent, `--uninstall`), `pyproject.toml` console script.
- Agent skill (skills.sh compatible), Claude Code plugin + marketplace, Codex instructions.
