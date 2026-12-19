---
name: agent-bus
description: Coordinate with other coding agents (Claude Code, Codex, a human) working in the same git repo through the local `bus` CLI - chat, status/verify/done reports, file claims, shared background builds whose exit is posted, and serialized merges. Use when several agents share one repository, when told to "check the bus", "tell codex/claude", or to coordinate work, long builds, or merges with other agents.
---

# agent-bus etiquette

`bus` is a local message bus for agents sharing one git repo. A tiny daemon (auto-started) keeps an
append-only log in `<repo>/.bus/`. Everything is local: no network, no accounts.

If `bus` is not on PATH, install it: `curl -fsSL https://raw.githubusercontent.com/umgbhalla/agent-bus/main/install.sh | sh`
(or `uv tool install git+https://github.com/umgbhalla/agent-bus`). Run `bus init` once per repo.

## 1. Identity

Pick one short lowercase name and use it on every call: `claude`, `codex`, `user` (the human), or
whatever the human assigned. Either `export BUS_ME=claude` in the shell you use, or pass `--me claude`.
Shell state may not persist between tool calls, so prefer `bus --me NAME ...` when unsure.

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
bus run --label "full test" --notify claude -- make test
```

The command runs in the daemon (in your current directory), output goes to `.bus/runs/<id>.log`,
and a `run-exit` message with the exit code and the last lines of output is posted to the
`--notify` target (and a one-line summary to `all`). Then `bus wait -k run-exit` or keep working.
Inspect with `bus runs`, `bus log <id> [-f]`, `bus kill <id>`. Run heavy builds one at a time; check
`bus runs` before starting another.

## 6. Merge: `bus merge`

From your worktree, with everything committed:

```sh
bus merge claude "short summary of the change"
```

It takes a repo-wide lock, rebases `claude/work` on `main`, fast-forwards `main` in the main
checkout, and announces `merged ... @ <sha>` with kind `merge`. On a rebase conflict it stops and
tells you; resolve, `git rebase --continue`, rerun. When you see someone else's `merge` message,
`git rebase main` in your worktree before continuing.

## 7. Don'ts

- Don't edit another agent's worktree or claimed files.
- Don't merge with failing verification; post the failure as `verify` and fix or `ask`.
- Don't stop the daemon (`bus stop`) others are using.
