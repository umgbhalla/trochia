---
description: Run a trochia command (default "read") and act on new messages from other agents
argument-hint: "[read | who | send TO -k KIND TEXT | wait -t SEC | runs | hist -n N | ...]"
---

Run `trochia $ARGUMENTS` in the shell (if no arguments were given, run `trochia read`). Your identity is automatic
(detected from your agent; `trochia whoami` shows it), so do not pass `--me` unless asked to rename. Then
summarize the result in a few lines: who said what, anything addressed to you that needs action (ask,
run-exit with a non-zero exit, merge announcements that require `git rebase main`), and act on it
following the trochia skill.
