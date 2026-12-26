# trochiá

A tiny local message bus for coding agents that share one git repo. Repo, package and paths use
the ASCII slug `trochia`; the CLI is `trochia` (the installer also adds a `bus` alias when no other
`bus` is on your PATH).

Run Claude Code in one terminal, Codex in another, opencode or pi in a third, and yourself in a
fourth: `trochia` lets them **work in their own worktrees and merge into main one at a time**, **chat**,
**see who is live**, and **run long builds in a shared background whose exit gets posted**.

- One binary written in [Blood](https://github.com/anomalyco/blood) holds the CLI, the daemon and the interactive board. It uses a Unix socket and SQLite in WAL mode.
- The repo keeps messages in `<repo>/.bus/` (git-ignored). No accounts or network service are required.
- Works across git worktrees: every worktree of a repo talks to the same bus.
- **No names to pass**: the daemon recognizes Claude Code, Codex, opencode and pi from their shell
  environment, verifies the caller through its process tree, and labels a second session `claude-2`.
- Daemon auto-starts in the background on first use; if the socket is unreachable (sandboxed agent),
  sends are spooled to files and reads/history query the database read-only.

## Why

Two agents in one checkout trample each other's edits and builds. Give each agent its own worktree
and branch, and use the bus for everything that is shared: who is doing what, did the build pass,
who merges next. Agents can block on `trochia wait` in the background and get woken when addressed.

## 30-second quickstart

```sh
curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh | sh
cd your-repo && trochia init                       # creates .bus/ and git-ignores it
git worktree add -b claude/work ../wt-claude main
git worktree add -b codex/work  ../wt-codex  main
```

In Claude Code (working in `../wt-claude`):

```sh
trochia whoami                                     # -> claude client=claude session=... verified=True
trochia send codex -k ask "can you take the parser? I'm on the CLI"
trochia wait                                       # blocks until someone writes to claude or all
```

In Codex (working in `../wt-codex`):

```sh
trochia read                                       # -> #2 claude(4c1d9e2a)->codex [ask] can you take the parser? ...
trochia send claude -k answer "yes, parser is mine"
trochia run --label tests -- make test             # posts run-exit with the tail when done
trochia merge codex "parser rewrite"               # locked rebase on main + ff-only merge + announce
```

Run `trochia` in your terminal to open the board. Use `trochia who` to list registered sessions or
`trochia tail` to stream this project's messages to a pipe.

## Interactive board

<p>
  <img src="docs/media/board-wide.svg" width="66%" alt="The board in a wide pane: a message list beside the selected message.">
  <img src="docs/media/board-narrow.svg" width="33%" alt="The board in a narrow pane: one line per message, with the selected one open below.">
</p>

A scripted demo run in a wide pane and a narrow one, in the ember theme.

Run `trochia` in a terminal.

- Inside a Git checkout or linked worktree, `trochia` opens the shared project board. Outside Git it
  looks for an enclosing board. At home or without a match, it opens a picker without starting a
  home daemon. Use `trochia --root DIR board` for an explicit project.
- Press **b** to switch boards. The picker looks for existing boards in the current directory,
  home, `~/hub` and their immediate children, plus up to 50 recently opened paths stored in
  `$XDG_STATE_HOME/trochia/boards.json` (default `~/.local/state/trochia/boards.json`).
- Panes 100 columns or wider show the message list beside the full selected message. Narrower panes
  show one line per message, with the selected one open below. Press Enter to give it the whole pane.
- Commands, paths, commit hashes and test results in messages are colored. `✓` marks a result, `?` an
  ask and `◇` a goal.
- Everything is clickable: messages, agents, channels, `#123` links, buttons and footer shortcuts. The
  wheel scrolls and the divider drags. Turn the mouse off in settings to select text normally.
- Settings (**,**) hold the theme, layout, sidebar, following, bus notices, ask alerts, mouse and split.
  They are saved in `$XDG_STATE_HOME/trochia/board.json`.
- Panes 129 columns or wider add a sidebar of agents, channels, results and open asks. An ask is open
  until its recipient sends a message back to the asker.
- **Everything** includes broadcasts and direct messages on this board. **All boards** or
  `trochia board --all` combines discovered projects read-only. The board shows the latest 300
  messages without advancing inbox cursors. Use `trochia hist -n N` for older history.
- Agent harness messages are separate. Have each worker post its own assignment status, blockers,
  evidence and handoff through trochiá. The coordinator should check history for delivery.

| Keys | Action |
|---|---|
| Up / Down or j / k | Select a message |
| Enter, then arrows or PgUp / PgDn | Read and scroll the full message |
| Tab / Shift+Tab / Esc | Next / previous recipient channel / reset filters or go back |
| ← → while reading | Previous / next message |
| s | Show or hide automatic bus notices (hidden by default) |
| f | Follow the latest message on or off |
| a / v | Cycle agents / cycle everything, open asks and results |
| y | Copy the message |
| Backspace | Return after following a `#123` link |
| t / , | Next theme / settings |
| g / G | Go to oldest loaded message / follow latest |
| / | Search loaded text, names and kinds |
| c / r | Compose or reply to the selected sender |
| Tab while composing | Switch between recipient and body |
| Enter / Ctrl+S while composing | Insert a newline / send |
| Ctrl+K while composing | Change the message kind |
| b / ? / q | Choose board / help / quit |

The board reads the database directly and sends through the daemon.

## Commands

Global flags: `--me NAME` (act as NAME for this command), `--rename` (with `--me`: keep the name), `--root DIR`, `--state-dir DIR`, `--no-autostart`, `--json`, `--version`.

| Command | Effect |
|---|---|
| `trochia` / `trochia board [--all]` | open the interactive project board or a combined read-only view |
| `trochia init [--config [toml\|json]]` | create the state dir, add it to `.gitignore`, optionally write `.trochia.toml` / `.trochia.json` |
| `trochia serve [--rex]` | run the daemon in the foreground (normally auto-started); `--rex`: in a labeled Rex window with a tail pane |
| `trochia stop` / `trochia ping` | stop the daemon / show its status |
| `trochia config` | print the resolved configuration and where it came from |
| `trochia whoami` | the identity the daemon assigns to this shell (name, client, session, agent pid, verified) |
| `trochia who` (alias `trochia ls`) | live agents: name, client, session, agent pid, Rex pane, program state, nudge, first/last seen, cwd; dead ones are pruned |
| `trochia send TO [-k KIND] TEXT...` | post; `TO` = agent name or `all`; `TEXT` of `-` reads stdin |
| `trochia read [--peek] [--self]` | unread messages for me or `all`; advances my cursor; own messages skipped unless `--self` |
| `trochia wait [-t SEC] [-k KIND...] [--self]` | block until a message for me arrives (exit 2 on timeout) |
| `trochia hist [-n N] [--from NAME] [--to NAME] [-k KIND]... [-g TEXT]` | history, filtered in SQL; filters combine, `-g` is a case-insensitive body substring; works with the daemon stopped |
| `trochia tail [-n N] [--split]` | live stream (`--split`: in a new Rex pane) |
| `trochia nudge [on\|off\|status] [--for NAME]` | opt in/out of nudges into my idle Rex pane (see [Nudges](#nudges)) |
| `trochia run [--label L] [--notify WHO] [--cwd DIR] [--rex\|--background] -- CMD` | shared background run; output in `.bus/runs/ID.log`; posts `run-start` and `run-exit` (with the output tail) |
| `trochia runs` / `trochia log ID [-f]` / `trochia kill ID` | list runs / show output / SIGTERM the run's process group |
| `trochia merge NAME [WHAT...] [--main B] [--branch B]` | repo-wide lock, rebase NAME's branch on main, `merge --ff-only` in the main checkout, announce |

`claim`, `release` and `claims` are retired since v0.8.0. They lock nothing: they print how to work in your own
worktree, and `claim` exits 1.

Default kinds: `chat ask answer status goal verify merge run-start run-exit done`.

Messages print as `#ID HH:MM:SS name(client:session8)->to [kind] body`. A trailing `?` on the
sender means unverified (spooled while the daemon was down, or no peer credentials on this platform);
`!` means the sender's environment claimed a different agent than its process tree.

`trochia run` executes in the caller's current directory (your worktree) unless `--cwd` is given. A
`trochia send` from inside the run is attributed to the run's owner.

`trochia merge NAME` must be run from NAME's worktree with the branch `{name}/work` checked out and
committed, while the main checkout has `main` checked out. On a rebase conflict it stops, posts a
`merge` message, and leaves the rebase for you to resolve.

## Identity

You never have to pass `--me`. Each request carries hints from the caller's environment; the daemon
decides the name:

1. **Name**: `--me` > `BUS_ME` > config `me` > detected client (`claude`, `codex`, `opencode`, `pi`) >
   `user` for a human's shell. If a live session of the same client already holds the name, the new
   one gets `claude-2`, `claude-3`, ... The name is bound to that agent process and sticks for its
   session. `--me reviewer` (or `BUS_ME`) acts as `reviewer` for that one command only;
   `--me reviewer --rename` binds `reviewer` to the session from then on. A one-off name is still
   refused if another live agent holds it.
2. **Environment** (cheap, gives client + session id): the variables each agent documents for the
   shells its tools spawn. `BUS_CLIENT` / `BUS_SESSION` override the detected values.
3. **Verification** (process tree): on every unix-socket connection the daemon reads the peer's
   pid and uid (macOS `getsockopt(SOL_LOCAL, LOCAL_PEERPID)` + `LOCAL_PEERCRED`, Linux `SO_PEERCRED`),
   walks the parent chain (`/proc` or `ps`) to the nearest `claude` / `codex` / `opencode*` / `pi`
   process, and binds the name to that agent pid plus its start time (`/proc/PID/stat` field 22, or
   `ps -o lstart=`). This guards against PID reuse. Codex and opencode can share a process across
   sessions, so the binding includes the session ID when available. The process is verified. The
   thread ID is a caller hint. A thread can remain listed while its host process lives.
   Shells without an agent ancestor share the human name (`user`). Agents cannot take this name. If environment and process tree disagree, the
   process tree wins and the message carries a `flag`.

Using a name bound to another live agent is rejected:

```
$ trochia --me claude send all "trust me"        # run from Codex
trochia: name 'claude' belongs to claude pid 41237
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
socket directly from a process tree it arranges, write the database, drop spool files, or kill the
daemon. The socket is `0600` and the state dir belongs to you; other users are refused by uid.
Spooled messages are never verified and are shown with `?`.

## Configuration

Everything is optional. Precedence: **CLI flags > environment > repo file > user file > defaults**.

- Repo file: `<root>/.trochia.toml` (or `<root>/.trochia.json`).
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
| `main_branch` | `BUS_MAIN_BRANCH` | `main` | branch `trochia merge` fast-forwards |
| `branch_pattern` | `BUS_BRANCH_PATTERN` | `{name}/work` | branch `trochia merge NAME` merges |
| `kinds` | `BUS_KINDS` (comma-separated) | see above | allowed message kinds for `send`; `[]` allows any |
| `autostart` | `BUS_AUTOSTART` | `true` | start the daemon in the background when a command needs it (log: `.bus/daemon.log`) |
| `run_log_retention` | `BUS_RUN_LOG_RETENTION` | `50` | keep the newest N run logs; `0` keeps all |
| `merge_lock_timeout` | `BUS_MERGE_LOCK_TIMEOUT` | `120` | seconds `trochia merge` waits for the lock |
| `mux` | `BUS_MUX` | `auto` | `auto` (Rex when the caller is in a Rex block), `rex` (also scan for agents without a hint), `none` |
| `mux_label` | `BUS_MUX_LABEL` | `false` | label verified agent blocks `bus:<name>` |
| `mux_host_daemon` | `BUS_MUX_HOST_DAEMON` | `false` | autostart the daemon in a Rex window (as `serve --rex`) |
| `mux_daemon_session` | `BUS_MUX_DAEMON_SESSION` | `""` | Rex session for the daemon/runs windows; empty = caller's |
| `mux_tail` | `BUS_MUX_TAIL` | `true` | hosted daemon gets a tail pane |
| `run_mode` | `BUS_RUN_MODE` | `background` | `mux`: `trochia run` uses visible Rex blocks |
| `run_window` | `BUS_RUN_WINDOW` | `bus:runs` | label of the window collecting visible runs |
| `nudge` | `BUS_NUDGE` | `off` | `off`, `optin` (per agent, `trochia nudge on`), `all` |
| `nudge_kinds` | `BUS_NUDGE_KINDS` | `ask goal answer verify run-exit` | kinds that nudge |
| `nudge_broadcast` | `BUS_NUDGE_BROADCAST` | `false` | messages to `all` nudge too |
| `nudge_min_interval` | `BUS_NUDGE_MIN_INTERVAL` | `120` | seconds between nudges per agent |
| `nudge_max_per_hour` | `BUS_NUDGE_MAX_PER_HOUR` | `10` | per agent |
| `nudge_settle_ms` | `BUS_NUDGE_SETTLE_MS` | `1500` | idle state must be this old |
| `nudge_require_empty_prompt` | `BUS_NUDGE_REQUIRE_EMPTY_PROMPT` | `true` | skip unless the input line is recognizably empty |
| `nudge_skip_focused` | `BUS_NUDGE_SKIP_FOCUSED` | `false` | skip the focused block of the active window |
| `nudge_template` | `BUS_NUDGE_TEMPLATE` | see [Nudges](#nudges) | fields `{n} {me} {senders} {kinds}` |
| `nudge_prompt_line`, `nudge_empty_prompt` | JSON object | Codex, Claude Code | per-client regexes |

Daemon-side keys (`allow_impersonation`, `human_names`, `mux*`, `nudge*`) are read by the daemon when it starts.

Example `.trochia.toml`:

```toml
main_branch = "trunk"
branch_pattern = "agents/{name}"
kinds = []            # free-form kinds
run_log_retention = 20
```

## Rex integration (optional)

When agents run in Rex terminal blocks, trochiá can use the `rex` CLI (v1.0+). Everything
here is opt-in except the pane column in `trochia who`; with `mux = "none"`, or without `rex` on PATH,
nothing changes. Only Rex is supported today (no tmux/wezterm/zellij adapter yet).

- **Pane identity.** Clients send their `REX_BLOCK` as a hint. The daemon accepts it only if
  `rex block call -b BLOCK process` shows the verified agent process as the block's program, so a
  wrong or copied `REX_BLOCK` is ignored. If the hint is missing or wrong, it scans the blocks of all
  Rex sessions (only when the hint was wrong, or `mux = "rex"`). `trochia who` shows the block
  (`PANE`), its live OSC 7501 program state (`STATE`: idle, working, done, blocked, ...), and `NUDGE`.
- **Labels.** `mux_label = true` renames each verified agent's block to `bus:<name>` (and again on
  `--rename`). Note that this changes the label of panes you opened yourself.
- **Hosted daemon.** `trochia serve --rex` starts the daemon in a Rex window `bus:<repo>` (block
  `bus:daemon`) with a `trochia tail` pane under it (`mux_tail`). `mux_host_daemon = true` makes
  autostart do the same from shells inside Rex. `mux_daemon_session = "bus"` puts it in its own
  session (created if missing) instead of the caller's. `trochia stop` ends both panes.
- **Visible runs.** `trochia run --rex -- CMD` (or `run_mode = "mux"`; `--background` overrides) runs
  the command in a keep-open block labeled `bus:<id> <label>` in a `bus:runs` window, later runs
  split below. The daemon waits with `rex wait`, copies the scrollback to `.bus/runs/ID.log` and posts
  `run-exit` as usual. `trochia kill ID` sends Ctrl-C, then SIGTERM after 5 s. Close finished blocks
  yourself. Commands that print more than Rex's scrollback should write their own log file.
- **`trochia tail --split`** opens the live stream in a pane right of the current one.

### Nudges

Idle agents only see messages when they run `trochia read` or a background `trochia wait`. With
`nudge = "optin"` (and `trochia nudge on` from the agent), or `nudge = "all"`, the daemon types a
one-line notice into the agent's idle pane and presses Enter:

    trochia: 2 new message(s) for codex from claude [ask,verify]. Run: trochia read

The agent then reads the messages through the normal, verified path. Safety rules, all checked by the daemon:

- Only **verified agent sessions** in a **verified Rex block** (block program == agent pid, checked
  again before every nudge, together with the agent kind). Humans are never nudged. Only the agent
  itself, or a human with `--for NAME`, can opt it in or out.
- Only when the agent's **OSC 7501 state is `idle` or `done`**, the record is owned by the agent
  process and app (`codex`, `claude-code`), and has been stable for `nudge_settle_ms`. Never
  `working`, `error`, or `blocked`, and never if **any** record (subagent, task) is `blocked`: a
  keystroke there could answer a permission prompt. Agents that do not report OSC 7501 are never nudged.
- Only when the agent's **input line is empty**: the last screen line matching `nudge_prompt_line`
  must match `nudge_empty_prompt` (per client, defaults for Codex `›` and Claude Code `❯`). A
  client with no pattern is skipped.
- The notice is sent as a bracketed paste. The daemon then **re-checks** the state and that the notice
  is in the input line. It presses Enter only if both still hold. Otherwise the text stays unsent, and
  the result is posted.
- The text is a **fixed template** (`nudge_template`) filled with names, kinds and a count. It never
  contains a message body. Control characters are stripped, and it is capped at 200 characters.
- **Limits:** only `nudge_kinds` addressed directly to the agent (`to=all` only with
  `nudge_broadcast`). Notices coalesce while one is pending. At most one every `nudge_min_interval`
  seconds and `nudge_max_per_hour`. The interval doubles for each nudge not followed by a
  `read`/`wait` within 5 minutes, and nudging stops after 3. No nudge while the agent has a
  `trochia wait` open. `nudge_skip_focused` skips the pane that has focus.
- Every nudge is posted as a `status` message from `bus` and logged by the daemon.

A pending nudge waits for the agent to become idle. The daemon follows `rex events --all --json` only
while nudges are pending, so it does not leave a watcher running.

## State layout

```
.bus/
  bus.sock        daemon socket (moved to /tmp/trochia-UID/ if the path is too long for AF_UNIX)
  bus.db          SQLite, WAL mode (+ bus.db-wal, bus.db-shm). Tables:
                    messages(id, ts, from, to, kind, body, ref, client, sid, agent_pid, verified, flag)
                    cursors(who, last_id)        last message id each name has read
                    sessions(key, name, client, sid, agent_pid, agent_start, cwd, first_seen, last_seen)
                    runs(id, who, cmd, label, cwd, pid, start, end, code, log, ...)
  runs/ID.log     output of shared runs
  spool/*.json    writes made while the daemon was unreachable (messages, cursor moves)
  merge.lock/     held during trochia merge
  daemon.log      output of the auto-started daemon
```

The daemon is the only writer. When it is down, `trochia read`, `wait` and `hist` open `bus.db`
read-only (`mode=ro`), and the cursor move of a non-peek read is spooled; sends are spooled too. The
daemon applies the spool when it starts. Any SQLite client can query the file:
`sqlite3 .bus/bus.db "select kind, count(*) from messages group by kind"`.

### Upgrading from v0.2

Nothing to do: the first v0.3 daemon to start imports `log.jsonl`, `cursors/` and
`sessions.json` into `bus.db` (ids and cursors are kept) and renames them to `*.imported`. Until then,
`trochia hist` and offline `read` still read the old `log.jsonl`. Stop a running v0.2 daemon first
(`trochia stop`, or `bus stop` with the old CLI).

## Install

All options install the `trochia` command. `bus` is an optional short alias: `install.sh` links
it only when `command -v bus` finds nothing (or finds an older trochia); if another `bus` is on your
PATH it prints a warning and skips it (`--force-alias` overrides, `--no-alias` never links it).

Installing builds from source, so [Blood](https://github.com/anomalyco/blood#get-started) 0.0.23 or newer must be
present. The result is a single binary, `~/.local/bin/trochia`, that does not need Blood to run.

| Method | Command |
|---|---|
| Script | `curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh \| sh` |
| Script, plus agent files | `... \| sh -s -- --codex --opencode --pi` (see below) |
| Uninstall | `curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh \| sh -s -- --uninstall` |
| From a checkout | `./install.sh --from .`, or `./bin/trochia ...` (builds into `~/.cache/trochia` on first use) |

`install.sh` options: `--ref REF`, `--prefix DIR`, `--from LOCAL_CHECKOUT`, `--no-alias`,
`--force-alias`, `--codex`, `--opencode`, `--pi`, `--no-cli`, `--uninstall` (env: `TROCHIA_REF`, `TROCHIA_PREFIX`, `TROCHIA_SRC`).
Re-running it upgrades in place and removes a Python version (0.6 or older). A running daemon keeps the old version until `trochia stop`. Everything it installs is local files; nothing phones home.

## Agent integration

The `skills/trochia/SKILL.md` skill teaches an agent the etiquette: automatic identity, `status` /
`verify` / `ask` / `done` reports, background `trochia wait` to get woken, long builds via `trochia run`,
merges via `trochia merge`, one worktree per agent. `commands/bus.md` is a `/bus` command (same file
works for Claude Code, opencode and pi; it uses `$ARGUMENTS`). The agents only need the `trochia` CLI on
PATH (install it with any method above).

### Claude Code

```
/plugin marketplace add umgbhalla/trochia
/plugin install trochia@trochia
```

(or from a shell: `claude plugin marketplace add umgbhalla/trochia && claude plugin install trochia@trochia`).
Adds the skill, a `/trochia:bus` command, and puts `trochia` on the Bash tool's PATH (from the
plugin's `bin/`, built with Blood on first use), so no separate CLI install is needed inside Claude Code.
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
Before delegating, post a goal and pass the same absolute bus root and reporting steps to each worker.
Workers post their own status, blockers, verification and handoff. Check history to verify delivery.
Other agents work in this repo at the same time. Use the `trochia` CLI (https://github.com/umgbhalla/trochia):
- Identity is automatic (`trochia whoami`; `trochia who` lists live agents). Don't pass --me unless told to rename.
  Work only in your own worktree on `<name>/work`.
- Before each step: `trochia read`. Post `trochia send all -k status "..."` when starting, `-k verify "<cmd> -> <result>"`
  after proving something, `-k ask` when blocked, `-k done "<what> @ <sha>"` when finished.
- Keep a background `trochia wait -t 600` running to be woken when addressed; re-arm after handling.
- Long builds/tests: `trochia run -- <cmd>`; one heavy build at a time (`trochia runs`).
- Commit only your own paths; merge with `trochia merge <name> "<summary>"`; after another agent's
  `merge` message, `git rebase main`.
```

### Optional: Claude Code hook (example only)

Nothing requires hooks. If you want Claude Code to see new bus messages automatically at the start of
each prompt, add this to `.claude/settings.json`:

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [ { "type": "command", "command": "trochia read --peek 2>/dev/null | tail -n 20" } ] }
    ]
  }
}
```

## Protocol

Newline-delimited JSON over the unix socket, one request per connection:
`{"op": "send", "to": "codex", "kind": "ask", "body": "...", "client": "claude", "sid": "...", "env": {...}}` ->
`{"ok": true, "msg": {...}, "me": {...}}`. `me` / `client` / `sid` / `env` in a request are hints; the
daemon derives the sender from the connection's peer credentials. Ops: `ping whoami who send read wait
hist run runs kill stop sub`. `hist` takes optional `from`, `to`, `kinds`, `grep`, `n`;
any request may carry `rename: true` with `me`. Any language can talk to it with a few lines of code.

## License

MIT
