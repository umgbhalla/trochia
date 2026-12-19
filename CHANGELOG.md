# Changelog

## v0.1.0 - 2026-12-20

First public release.

- `bus` CLI and daemon (Python 3.9+, stdlib only): `serve stop ping config init send read wait hist tail
  claim release claims run runs log kill merge`.
- Daemon auto-start, spool fallback when the socket is unreachable, long socket paths moved to `/tmp`.
- `bus merge`: repo-wide lock, rebase on main, ff-only merge, announce.
- `bus init`: state dir, `.gitignore` entry, optional `.bus.toml` / `.bus.json`.
- Layered config: flags > `BUS_*` env > `.bus.toml` > `~/.config/agent-bus/config.toml` > defaults.
- `install.sh` (uv tool or plain copy, idempotent, `--uninstall`), `pyproject.toml` console script.
- Agent skill (skills.sh compatible), Claude Code plugin + marketplace, Codex instructions.
