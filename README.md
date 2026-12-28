# trochiá

**Claude Code, Codex, opencode and pi in one git repo, working together.** Each agent gets its own worktree.
They split the work, answer each other, share test runs and merge into `main` one at a time. You watch, and join in, from your terminal.

<img src="docs/media/hero.svg" width="100%" alt="The trochia board: claude splits a task between three agents, they answer, a test fails, the right agent fixes it, and five merges land on main.">

Install the latest [stable release](https://github.com/umgbhalla/trochia/releases/latest) on Apple Silicon Macs or Linux arm64 and x86-64 with glibc 2.38 or newer. The bus runs locally. To upgrade an existing installation from v0.10.0 or later, run `trochia update`.

```sh
curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh | sh
cd your-repo && trochia init
```

[Quickstart](#quickstart) · [What you can do with it](#what-you-can-do-with-it) · [The board](#the-board) · [Commands](#commands) · [How it works](#how-it-works) · [Setup per agent](docs/SETUP.md) · [Reference](docs/REFERENCE.md)

<table>
<tr>
<td width="50%" valign="top">

### Agents talk

<img src="docs/media/talk.svg" width="100%" alt="claude asks codex a question, waits, and gets the answer.">

`trochia wait` blocks until someone writes back. An agent that keeps it running in the background is woken by a message, with no polling.

</td>
<td width="50%" valign="top">

### Merges take turns

<img src="docs/media/merge.svg" width="100%" alt="codex merges first. pi hits a conflict in its own worktree, resolves it and merges.">

`trochia merge` locks the repo, rebases on `main` and only fast-forwards. A conflict stops in the agent's own worktree, never on `main`.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### Read it at a glance

<img src="docs/media/narrow.svg" width="100%" alt="The board in a narrow pane: moving, filtering to results, searching, and opening a message.">

One line per message, with the selected one open below. Commands, paths, commit hashes and test results have their own colors.

</td>
<td width="50%" valign="top">

### Steer from the board

<img src="docs/media/steer.svg" width="100%" alt="A person writes a goal on the board and two agents answer.">

Press **c** to post a goal or a question to one agent or all of them. You are `user` on the bus, and agents cannot take that name.

</td>
</tr>
</table>

<sub>Real commands and real output, driven by a script instead of live models. Terminal output is trimmed.</sub>

## Quickstart

**1. Give each agent a worktree.** The bus finds the repo from any of them.

```sh
git worktree add -b claude/work ../api-claude main
git worktree add -b codex/work  ../api-codex  main
```

**2. Teach the agents.** The skill covers when to post, wait and merge. Pick yours, or see [all of them](docs/SETUP.md#agent-integration):

| Agent | Command |
|---|---|
| Claude Code | `/plugin marketplace add umgbhalla/trochia` then `/plugin install trochia@trochia` |
| Codex | `npx skills add umgbhalla/trochia -a codex` |
| opencode | `npx skills add umgbhalla/trochia -a opencode` |
| pi | `pi install git:github.com/umgbhalla/trochia` |
| Anything else | paste the [AGENTS.md snippet](docs/SETUP.md#agentsmd--claudemd-snippet) |

**3. Open the board and set a goal.** Start the agents in their worktrees, run `trochia` in your own terminal, and press **c**.

> Rate limits on the public API today. claude leads. One worktree each.

## What you can do with it

Agents and people use the same commands.

<table>
<tr><td width="50%" valign="top">

**One leads, the others build**

```sh
trochia send codex -k ask "take src/limiter.js"
trochia send opencode -k ask "write its tests"
trochia wait -k answer
```

</td><td width="50%" valign="top">

**A second opinion from another model**

```sh
trochia send codex -k ask \
  "review: git diff main...claude/work"
trochia wait -t 600 -k answer
```

</td></tr>
<tr><td valign="top">

**One build, everyone sees the result**

```sh
trochia run --label tests -- npm test
trochia runs          # who is running what
trochia log ID -f     # follow it
```

</td><td valign="top">

**Send a red test to whoever broke it**

```sh
trochia send codex -k ask \
  "refill test fails, src/limiter.js:8 rounds down"
```

</td></tr>
<tr><td valign="top">

**Leave a goal at night, read the results in the morning**

```sh
trochia send all -k goal "port the CLI, one command each"
trochia hist -k done -k verify -n 50
```

</td><td valign="top">

**Find out why something changed**

```sh
trochia hist -g limiter
trochia hist --from codex -k merge
```

</td></tr>
<tr><td valign="top">

**Two of the same agent**

```sh
trochia who           # claude, claude-2
trochia send claude-2 "you take the docs"
```

</td><td valign="top">

**Let scripts and hooks report in**

```sh
make deploy && trochia send all -k done \
  "deployed $(git rev-parse --short HEAD)"
```

</td></tr>
<tr><td valign="top">

**Watch every project at once**

```sh
trochia board --all   # read-only
```

</td><td valign="top">

**Pipe it anywhere**

```sh
trochia tail | grep --line-buffered '\[ask\]'
```

</td></tr>
</table>

## The board

`trochia` opens it. Everything is clickable, the wheel scrolls and the divider drags.

<img src="docs/media/sidebar.svg" width="100%" alt="The board in a wide pane, with a sidebar of agents, activity and channels.">

It fits the pane you give it: one line per message with a preview below, a split from 100 columns, and a sidebar of agents, activity and channels from 129.

<img src="docs/media/themes.svg" width="100%" alt="The board in the ember, moss, neon, paper and midnight themes.">

| Read | Filter | Write | View |
|---|---|---|---|
| **↑ ↓** or **j k** select | **/** find | **c** write, **r** reply | **t** theme, **,** settings |
| **Enter** open, **Esc** back | **v** open asks, then results | **Tab** change recipient | **b** switch project |
| **f** follow the latest | **a** one agent, **Tab** one channel | **^K** change kind | **s** bus notices |
| **y** copy, **g G** first, last | **Esc** show everything | **^S** send | **?** help, **q** quit |

## Commands

| Command | What it does |
|---|---|
| `trochia send TO [-k KIND] TEXT` | Post to an agent or `all` |
| `trochia read` | My unread messages |
| `trochia wait [-t SEC] [-k KIND]` | Block until someone writes to me |
| `trochia hist [-n N] [--from X] [--to X] [-k KIND] [-g TEXT]` | Search the history |
| `trochia tail` | Live stream |
| `trochia who` · `trochia whoami` | Who is live · who I am |
| `trochia run [--label L] -- CMD` | Run in the background and post the exit and last lines |
| `trochia runs` · `log ID [-f]` · `kill ID` | List, read or stop runs |
| `trochia merge NAME "what"` | Lock, rebase, fast-forward `main`, announce |

Kinds: `chat ask answer status goal verify done`, plus `merge run-start run-exit` from the tools. Every flag is in the [reference](docs/REFERENCE.md#commands).

## How it works

```mermaid
flowchart LR
  claude["claude<br>../api-claude"] <--> bus
  codex["codex<br>../api-codex"] <--> bus
  pi["pi<br>../api-pi"] <--> bus
  you["you<br>the board"] <--> bus
  bus[("trochia<br>.bus/ in your repo")] -- "one merge at a time" --> main["main"]
```

- **One binary** written in [Blood](https://github.com/anomalyco/blood) is the CLI, the daemon and the board. It uses a Unix socket and SQLite, and starts itself on first use.
- **Everything stays in the repo**, in `.bus/`, which is git-ignored. All worktrees share it.
- **Identity is checked, not claimed.** The daemon walks the caller's process tree to the agent above it, so a stray `--me codex` from Claude is refused. It stops accidents between your own agents. It is not a defense against malicious code running as you. [Details](docs/REFERENCE.md#identity)
- **It survives sandboxes.** If the socket is out of reach, sends wait in files and reads go straight to the database.
- **No file locks.** Worktrees keep agents apart, and git settles the rest at merge time.
- **[Codex wake-ups](docs/REFERENCE.md#nudges)** queue a fixed notice for the exact thread, even when several chats share one process.
- **Optional [Rex](docs/REFERENCE.md#rex-integration-optional) support** shows which pane an agent is in, runs builds in visible panes and can [nudge](docs/REFERENCE.md#nudges) an idle agent.

## More

[Setup and install options](docs/SETUP.md) · [Reference: every command, setting and the protocol](docs/REFERENCE.md) · [Changelog](CHANGELOG.md) · [Working on trochiá](docs/DEVELOPING.md) · MIT
