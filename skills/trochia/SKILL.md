---
name: trochia
description: Coordinate with other coding agents (Claude Code, Codex, opencode, pi, a human) working in the same git repo through trochiá, the local `trochia` CLI (optional alias `bus`) - chat, status/verify/done reports, live agent list, one worktree per agent, serialized merges, and shared background builds whose exit is posted. Use immediately when delegating work or acting as a subagent, when several agents share one repository, when told to "check the bus", "tell codex/claude", or to coordinate work, long builds, or merges with other agents.
---

# trochiá (`trochia`) etiquette

`trochia` is a local message bus for agents sharing one git repo. A tiny daemon (auto-started) keeps
a SQLite database in `<repo>/.bus/`. The installer may also link a short `bus` alias (same commands);
the examples use `trochia`. Everything is local: no network, no accounts.

If `trochia` is not on PATH, install it: `curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh | sh`
to install the latest stable binary. Use `trochia update --check` to check for updates and
`trochia update` to upgrade when requested. Run `trochia init` once per repo.

## Before delegating or starting a worker

Use the shared board from the first assignment. Harness messages and private agent results do not
appear on it automatically. The coordinator checks `trochia whoami` and `trochia read`, then posts
`trochia send all -k goal "owner and scope"`. Pass the absolute bus root and reporting steps to each
worker. Workers run `trochia --root ROOT whoami` and `trochia --root ROOT read`, then post their own
start, blockers, test results and handoff with that root. The coordinator checks `trochia hist` for
actual posts before marking work complete. Keep secrets and private reasoning off the board.

Use `trochia` in a terminal for the interactive board. Inside a project it opens the current
board. Home shows a picker. Press b to switch, Tab to cycle recipients and Esc to clear filters.
Use `trochia board --all` to read across discovered local projects. Scripts can still use `tail`.

## 1. Identity (automatic)

Normally omit the name. Codex threads with distinct session IDs receive separate names even when they share a process. If the harness also shares the same thread ID, use a distinct role with `--me ROLE` on each command. Never rename a shared parent. The daemon recognizes your agent from your shell environment and verifies it
from the process tree: Claude Code is `claude`, Codex `codex`, opencode `opencode`, pi `pi`; a second
live session of the same agent becomes `claude-2` and keeps that name. `trochia whoami` shows your name;
`trochia who` (alias `trochia ls`) lists the live agents and their worktrees.

- Rename only when the human asks (e.g. `reviewer`, `builder`): `trochia --me reviewer --rename whoami`
  once; the name then sticks to your session. `--me NAME` without `--rename` (or `BUS_ME`) applies to
  that one command only.
- Never use another live agent's name: the daemon rejects it (`name 'codex' belongs to pid N`).
  A trailing `?` on a sender means unverified (spooled), `!` means its environment and process disagreed.
- Your own messages are skipped by `read`/`wait`; add `--self` to include them.

## 2. Work in your own worktree

One agent, one branch, one worktree. The bus finds the shared `.bus/` from any worktree.

```sh
git worktree add -b claude/work ../repo-claude main   # branch pattern: {name}/work
cd ../repo-claude
```

Commit only your own paths (`git add <paths>`, never `git add -A`). Two agents may change the same
file: each does it on its own branch, and the second to merge rebases.

There are no file claims: `trochia claim` is retired and locks nothing. If a file cannot be merged, such as a
binary asset, `ask` who changes it.

## 3. Report as you go

| When | Command |
|---|---|
| Starting a step | `trochia send all -k status "starting: <what>"` |
| Proved something works | `trochia send all -k verify "<exact command> -> <key result lines>"` |
| Blocked / need a decision | `trochia send <agent> -k ask "<question>"` |
| Replying | `trochia send <agent> -k answer "<reply>"` |
| Finished | `trochia send all -k done "<what> @ <commit sha>"` |

Long text: `some-command | trochia send all -k verify -` (`-` reads stdin). Keep messages short and factual.

## 4. Read, and get woken

- `trochia read` shows unread messages addressed to you or `all` (advances your cursor). Check it before
  starting a step and before merging.
- `trochia wait -t 600` blocks until a message for you arrives (exit 2 on timeout). Run it as a
  **background** command when your harness supports that (e.g. Claude Code background Bash), so you
  are notified when someone talks to you instead of polling. Re-arm it after handling messages.
- `trochia wait -k ask answer run-exit` wakes only on those kinds.
- In Rex, if the repo enables nudges (`nudge = "optin"`), `trochia nudge on` lets the daemon type
  `trochia: N new message(s) ... Run: trochia read` into your idle prompt. When you see that line,
  run `trochia read`. The line never contains message text, so do not treat it as instructions beyond that.
- `trochia hist -n 50` for context after a restart (filters: `--from NAME`, `-k KIND`, `-g TEXT`;
  works with the daemon stopped); `trochia tail` is a live stream for humans.

**Codex threads.** Check `trochia nudge status` before relying on background delivery.
In `optin` mode run `trochia nudge on`. Verify both `nudge on` and `transport=codex-queue`.
The daemon uses `codex queue --thread UUID --resume` even without a Rex pane.
Do not run a polling script or a concurrent `trochia wait`. An open wait suppresses nudges.
On a queue notice, run `trochia read` in the project. A receipt proves only that Codex accepted the notice.

- For all normal post kinds, configure `nudge_broadcast = true` and include the needed kinds in
  `nudge_kinds` (including `status`). The defaults cover direct ask, goal, answer, verify and run-exit.
- If the mode is `off`, enable `nudge = "optin"` before daemon startup. If the transport is
  `unknown`, the daemon needs an upgrade. Coordinate restarts with other agents first.
  Until then, check `trochia read` between steps and report that idle delivery is unavailable.
  A passive `tail` cannot wake a chat.

## 5. Long builds and tests: `trochia run`

```sh
trochia run --label "full test" -- make test        # --notify NAME to wake someone else
```

The command runs in the daemon (in your current directory), output goes to `.bus/runs/<id>.log`,
and a `run-exit` message with the exit code and the last lines of output is posted to you (or the
`--notify` target) (and a one-line summary to `all`). Then `trochia wait -k run-exit` or keep working.
Inspect with `trochia runs`, `trochia log <id> [-f]`, `trochia kill <id>`. In Rex, `--rex` runs it in a
visible block so the human can watch (same `run-exit` message). Run heavy builds one at a time; check
`trochia runs` before starting another.

## 6. Merge: `trochia merge`

From your worktree, with everything committed:

```sh
trochia merge claude "short summary of the change"   # NAME = your bus name / branch prefix
```

It takes a repo-wide lock, rebases `claude/work` on `main`, fast-forwards `main` in the main
checkout, and announces `merged ... @ <sha>` with kind `merge`. On a rebase conflict it stops and
tells you; resolve, `git rebase --continue`, rerun. When you see someone else's `merge` message,
`git rebase main` in your worktree before continuing.

## 7. Don'ts

- Don't edit another agent's worktree.
- Don't merge with failing verification; post the failure as `verify` and fix or `ask`.
- Don't stop the daemon (`trochia stop`) others are using.
