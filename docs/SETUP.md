# Setup

Install options and how each agent learns to use trochiá. Commands and settings are in [REFERENCE.md](REFERENCE.md).

## Install

All options install the `trochia` command. `bus` is an optional short alias: `install.sh` links
it only when `command -v bus` finds nothing (or finds an older trochia); if another `bus` is on your
PATH it prints a warning and skips it (`--force-alias` overrides, `--no-alias` never links it).

The default installer checks the latest stable GitHub release, verifies the binary and installs it
at `~/.local/bin/trochia`. Optional skills and commands come from the same release tag.
Only `--ref REF` and `--from DIR` build from source and require [Blood](https://github.com/anomalyco/blood#get-started) 0.0.23.

| Method | Command |
|---|---|
| Script | `curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh \| sh` |
| Script, plus agent files | `... \| sh -s -- --codex --opencode --pi` (see [Agent integration](#agent-integration)) |
| Uninstall | `curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh \| sh -s -- --uninstall` |
| From a checkout | `./install.sh --from .`, or `./bin/trochia ...` (builds into `~/.cache/trochia` on first use) |

`install.sh` options: `--ref REF`, `--prefix DIR`, `--from LOCAL_CHECKOUT`, `--no-alias`,
`--force-alias`, `--codex`, `--opencode`, `--pi`, `--no-cli`, `--uninstall` (env: `TROCHIA_REF`, `TROCHIA_PREFIX`, `TROCHIA_SRC`).
Re-running it upgrades in place and removes a Python version (0.6 or older). A running daemon keeps the old version until `trochia stop`. Normal bus operations stay local.

## Update

For versions older than v0.10.0, rerun the installer once. Otherwise, run `trochia update --check` to compare the installed version with the latest stable GitHub
release. Run `trochia update` to install it. This command only contacts GitHub on request.
It needs `curl` and either `sha256sum` or `shasum`. The release provides binaries for
macOS arm64 and Linux arm64 and x86-64. Linux builds require glibc 2.38 or newer.

The CLI reads the latest release's `SHA256SUMS` and downloads the matching versioned asset
from that exact tag. It verifies the hash and version before replacing the running executable
in its own directory. A mismatch leaves your installation in place. The command never downgrades.
It preserves the `bus` symlink, skills, settings and local databases.

Reopen boards to load the new version. Check `trochia runs` and coordinate with other agents
before stopping a shared daemon. After jobs finish, run `trochia stop` and then `trochia whoami`
in each project that needs a new daemon. Check the running version with `trochia ping`.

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
- For Codex, use `trochia nudge on` in opt-in mode. Verify `transport=codex-queue` and `nudge on`.
  Use `trochia wait -t 600` only with a harness that wakes on command completion. Re-arm after handling.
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
