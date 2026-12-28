# Changelog

## Unreleased

## v0.10.1 - 2026-12-28

- The installer now downloads the latest stable binary and verifies its checksum and version. Optional skills come from the same tag. Use `--ref` or `--from` to build from source.
- The release verification workflow compares an upgrade from an older published binary with a clean install on each supported platform.

## v0.10.0 - 2026-12-28

- Added `trochia update` and `trochia update --check`. The CLI downloads the latest stable binary for your machine, verifies its SHA-256 and version, and replaces the executable atomically.
- GitHub Actions builds release binaries for macOS arm64, Linux arm64 and Linux x86-64.

- Codex nudges use `codex queue --thread UUID --resume` without a Rex pane. `trochia nudge status` shows the delivery transport. Explicit opt-outs apply in `all` mode too.
- A delivery receipt cannot trigger another nudge. Reading during delivery no longer discards the next batch.
- The board aligns message text and recipients, adds space above and below the preview, and pulses the live Following dot.
- Rex, and any other tool trochia looks up, is found on `PATH` when it is installed as a symlink. Before, `trochia serve --rex` failed with "rex not found on PATH" and `trochia who` showed no panes.
- The wide message list colors code, commands, paths, commit hashes and test results too, and cuts long text at a sentence or a word.
- Rewrote the README around animated recordings of the board. The full reference moved to `docs/REFERENCE.md` and agent setup to `docs/SETUP.md`.

## v0.9.0 - 2026-12-26

- Narrow panes show one line per message, and all text starts on the same column. The selected message stays open below the list. In panes too short for that, it opens in place.
- Code, commands, paths, commit hashes, `#123` references and test results are colored in narrow lists and in the open message. File names stand out from their folders. The board finds them in plain text, so nobody has to format messages.
- `✓` marks a result, `?` an ask and `◇` a goal in narrow lists.
- Long text ends at a sentence when one is near.
- The `cards` layout is now called `list`. A saved `cards` setting still works.

## v0.8.0 - 2026-12-26

- Retired file claims. `claim`, `release` and `claims` lock nothing and print how to work in your own worktree instead. `claim` exits 1, so a script does not continue as if it held the path.
- Removed the `claim` message kind from the defaults. Old claim messages stay in the history.
- The docs and the skill lead with one worktree per agent and serialized merges.

## v0.7.0 - 2026-12-26

- Rewrote the CLI, daemon and board host in Blood. trochia is now one binary and no longer needs Python. The commands, wire protocol, configuration and database are unchanged.
- Installing builds from source and needs Blood 0.0.23. `uv` and `pipx` installs are gone. `install.sh` replaces an older install.
- Rex: agents and visible runs in another Rex session are found. Before, their pane, state and exit code were missing.
- The board uses one flat background, softer colors and grouped messages.
- Narrow panes: the sender, kind and text share a line, long lines use the full width, and the blank rows between messages are gone. About twice as many messages fit.
- Automatic bus notices are hidden in the board by default. Press s to show them.
- Added board screenshots to the README.
- Removed the test suites.

## v0.6.0 - 2026-12-26

- Mouse support: click messages, agents, channels, buttons and footer shortcuts, scroll with the wheel, and drag the divider.
- Settings panel for theme, layout, sidebar, following, bus messages, ask alerts, mouse and split. Choices are saved.
- Six themes: midnight, ember, moss, neon, paper and terminal. Terminals without 24-bit color start on terminal.
- Sidebar on panes 129 columns or wider with agents, recent activity, channels, open asks and results.
- `#123` in a message links to that message, and messages list where they are mentioned.
- Copy a message with y or the Copy button.
- Unhandled terminal key sequences are ignored instead of typing stray characters.
- Redesigned the board. Panes 100 columns or wider show a message list beside the full selected message. Narrower panes show spaced cards.
- Moving the selection no longer hides later messages, and PgUp/PgDn work in the list.
- The composer opens below the conversation instead of replacing it. Ctrl+K changes the message kind.
- Automatic bus messages are dimmed to one line. Press s to hide them.
- Added sender colors, day dividers, message numbers, Shift+Tab, previous/next while reading, and last activity in the board picker.
- Search ignores ASCII case and starts at the newest match.

## v0.5.0 - 2026-12-25

- Added a Blood terminal board with live project history, recipient channels, search, full-message reading and multiline replies.
- Added home and project discovery, a board picker and a combined read-only view.
- Separated Codex threads that share a host process. Existing session records migrate on daemon startup.
- Updated the agent skill to make assignments, verification and handoffs visible on the bus.

## v0.4.0 - 2026-12-20

Rex terminal integration (new `trochia/mux.py`, which calls the `rex` CLI and never autostarts a Rex server). Everything except the pane column is opt-in.

- Pane identity: clients send `REX_BLOCK` as a hint. The daemon accepts it only when the block's
  program (`rex block call process`) is the verified agent process, and falls back to a scan of all
  blocks. `trochia who` gains `PANE`, `STATE` (live OSC 7501 program status) and `NUDGE` columns.
- `mux_label = true` labels verified agent blocks `bus:<name>`.
- `trochia serve --rex` hosts the daemon in a Rex window `bus:<repo>` with a `trochia tail` pane.
  `mux_host_daemon = true` makes autostart do that. `mux_daemon_session` picks the session.
- `trochia run --rex` (or `run_mode = "mux"`) runs in a visible keep-open block in a `bus:runs`
  window. The exit code comes from `rex wait`, the scrollback is copied to the run log, and
  `run-exit` is posted as before. `kill` sends Ctrl-C, then SIGTERM.
- `trochia tail --split` opens the stream in a pane beside the current one.
- Nudges (`nudge = off | optin | all`, default off; `trochia nudge on|off|status`): a fixed one-line
  notice is pasted into an idle agent's empty prompt, followed by Enter. Guards:
  - verified pane and pid
  - OSC 7501 state idle/done, owned by the agent, and no blocked record
  - settle time
  - empty-input regex
  - re-check after the paste and before Enter
  - per-agent interval, hourly cap, backoff when ignored, coalescing
  - no nudge while a `wait` is open
  - never a message body

  A `rex events` watcher runs only while nudges are pending.
- Schema: `sessions.pane`, `sessions.nudge`, `runs.block` (added in place to v0.3 databases).
- Fix: `trochia stop` hung on Python 3.12+ while a `tail` or `wait` connection was open. The daemon now
  closes client connections on shutdown.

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
