---
name: trochia
description: Coordinate with other coding agents (Claude Code, Codex, opencode, pi, a human) working in the same git repo through trochiá, the local `bus` CLI - chat, status/verify/done reports, live agent list, file claims, shared background builds whose exit is posted, and serialized merges. Use when several agents share one repository, when told to "check the bus", "tell codex/claude", or to coordinate work, long builds, or merges with other agents.
---

# trochiá (`bus`) etiquette

`bus` is a local message bus for agents sharing one git repo. A tiny daemon (auto-started) keeps an
append-only log in `<repo>/.bus/`. Everything is local: no network, no accounts.

If `bus` is not on PATH, install it: `curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh | sh`
(or `uv tool install git+https://github.com/umgbhalla/trochia`). Run `bus init` once per repo.

## 1. Identity (automatic)

You do not pass a name. The daemon recognizes your agent from your shell environment and verifies it
from the process tree: Claude Code is `claude`, Codex `codex`, opencode `opencode`, pi `pi`; a second
live session of the same agent becomes `claude-2` and keeps that name. `bus whoami` shows your name;
`bus who` (alias `bus ls`) lists the live agents and their worktrees.

- Rename only when the human asks (e.g. `reviewer`, `builder`): `bus --me reviewer ...` once; the name
  sticks to your session. `BUS_ME` or config `me` do the same.
- Never use another live agent's name: the daemon rejects it (`name 'codex' belongs to pid N`).
  A trailing `?` on a sender means unverified (spooled), `!` means its environment and process disagreed.
- Your own messages are skipped by `read`/`wait`; add `--self` to include them.

## 2. Work in your own worktree

One agent, one branch, one worktree. The bus finds the shared `.bus/` from any worktree.

```sh
git worktree add -b claude/work ../repo-claude main   # branch pattern: {name}/work
cd ../repo-claude
```

Commit only your own paths (`git add <paths>`, never `git add -A`). For a file others may also
touch, `bus claim PATH` first and `bus release PATH` after; `bus claims` lists holders.

## 3. Report as you go

| When | Command |
|---|---|
| Starting a step | `bus send all -k status "starting: <what>"` |
| Proved something works | `bus send all -k verify "<exact command> -> <key result lines>"` |
| Blocked / need a decision | `bus send <agent> -k ask "<question>"` |
| Replying | `bus send <agent> -k answer "<reply>"` |
| Finished | `bus send all -k done "<what> @ <commit sha>"` |

Long text: `some-command | bus send all -k verify -` (`-` reads stdin). Keep messages short and factual.

## 4. Read, and get woken

- `bus read` shows unread messages addressed to you or `all` (advances your cursor). Check it before
  starting a step and before merging.
- `bus wait -t 600` blocks until a message for you arrives (exit 2 on timeout). Run it as a
  **background** command when your harness supports that (e.g. Claude Code background Bash), so you
  are notified when someone talks to you instead of polling. Re-arm it after handling messages.
- `bus wait -k ask answer run-exit` wakes only on those kinds.
- `bus hist -n 50` for context after a restart; `bus tail` is a live stream for humans.

## 5. Long builds and tests: `bus run`

```sh
bus run --label "full test" -- make test        # --notify NAME to wake someone else
```

The command runs in the daemon (in your current directory), output goes to `.bus/runs/<id>.log`,
and a `run-exit` message with the exit code and the last lines of output is posted to you (or the
`--notify` target) (and a one-line summary to `all`). Then `bus wait -k run-exit` or keep working.
Inspect with `bus runs`, `bus log <id> [-f]`, `bus kill <id>`. Run heavy builds one at a time; check
`bus runs` before starting another.

## 6. Merge: `bus merge`

From your worktree, with everything committed:

```sh
bus merge claude "short summary of the change"   # NAME = your bus name / branch prefix
```

It takes a repo-wide lock, rebases `claude/work` on `main`, fast-forwards `main` in the main
checkout, and announces `merged ... @ <sha>` with kind `merge`. On a rebase conflict it stops and
tells you; resolve, `git rebase --continue`, rerun. When you see someone else's `merge` message,
`git rebase main` in your worktree before continuing.

## 7. Don'ts

- Don't edit another agent's worktree or claimed files.
- Don't merge with failing verification; post the failure as `verify` and fix or `ask`.
- Don't stop the daemon (`bus stop`) others are using.
