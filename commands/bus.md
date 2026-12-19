---
description: Run a bus command (default "read") and summarize new messages from other agents
argument-hint: "[read | send TO -k KIND TEXT | wait -t SEC | runs | hist -n N | ...]"
---

Run `bus $ARGUMENTS` in the shell (if no arguments were given, run `bus read`). Use your agent-bus identity
(`--me NAME` or `BUS_ME`); if you have none yet, use `claude`. Then summarize the result in a few lines: who
said what, anything addressed to you that needs action (ask, run-exit with a non-zero exit, merge announcements
that require `git rebase main`), and act on it following the agent-bus skill.
