#!/bin/sh
# agent-bus installer. Local only: installs the `bus` CLI for the current user.
#
#   curl -fsSL https://raw.githubusercontent.com/umgbhalla/agent-bus/main/install.sh | sh
#   curl -fsSL .../install.sh | sh -s -- --uninstall
#
# Options (or env):
#   --uninstall          remove what this script installed
#   --no-uv              do not use `uv tool install` even if uv is present (AGENT_BUS_NO_UV=1)
#   --ref REF            git ref to install (AGENT_BUS_REF, default main)
#   --prefix DIR         install prefix (AGENT_BUS_PREFIX, default ~/.local) -> DIR/bin/bus
#   --from DIR           install from a local checkout instead of GitHub (AGENT_BUS_SRC)
set -eu

REPO="umgbhalla/agent-bus"
REF="${AGENT_BUS_REF:-main}"
PREFIX="${AGENT_BUS_PREFIX:-$HOME/.local}"
SRC="${AGENT_BUS_SRC:-}"
NO_UV="${AGENT_BUS_NO_UV:-}"
UNINSTALL=""

while [ $# -gt 0 ]; do
  case "$1" in
    --uninstall) UNINSTALL=1 ;;
    --no-uv) NO_UV=1 ;;
    --ref) REF="$2"; shift ;;
    --prefix) PREFIX="$2"; shift ;;
    --from) SRC="$2"; shift ;;
    -h|--help) sed -n '2,14p' "$0" 2>/dev/null || true; exit 0 ;;
    *) echo "install.sh: unknown option $1" >&2; exit 1 ;;
  esac
  shift
done

BIN="$PREFIX/bin"
SHARE="$PREFIX/share/agent-bus"
MARK="agent-bus-shim"
say() { printf 'agent-bus: %s\n' "$*"; }

remove_shim() {
  if [ -L "$BIN/bus" ] && [ "$(readlink "$BIN/bus")" = "$SHARE/bin/bus" ]; then rm -f "$BIN/bus"; fi
  rm -rf "$SHARE"
}

if [ -n "$UNINSTALL" ]; then
  if command -v uv >/dev/null 2>&1 && uv tool list 2>/dev/null | grep -q '^agent-bus '; then
    uv tool uninstall agent-bus && say "removed uv tool agent-bus"
  fi
  remove_shim
  say "uninstalled (repo state dirs like .bus/ are left alone)"
  exit 0
fi

command -v python3 >/dev/null 2>&1 || { say "python3 >= 3.9 is required"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || { say "python3 >= 3.9 is required"; exit 1; }

if [ -z "$NO_UV" ] && command -v uv >/dev/null 2>&1; then
  if [ -n "$SRC" ]; then target="$SRC"; else target="git+https://github.com/$REPO@$REF"; fi
  remove_shim
  uv tool install --force --quiet "$target"
  say "installed with uv tool ($target)"
  command -v bus >/dev/null 2>&1 || say "note: add $(uv tool dir --bin 2>/dev/null || echo ~/.local/bin) to PATH"
  exit 0
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if [ -n "$SRC" ]; then
  cp -R "$SRC/agent_bus" "$SRC/bin" "$tmp/"
else
  command -v curl >/dev/null 2>&1 || { say "curl is required"; exit 1; }
  curl -fsSL "https://codeload.github.com/$REPO/tar.gz/$REF" | tar -xz -C "$tmp" --strip-components=1
fi
rm -rf "$SHARE"
mkdir -p "$SHARE" "$BIN"
cp -R "$tmp/agent_bus" "$tmp/bin" "$SHARE/"
find "$SHARE" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
chmod +x "$SHARE/bin/bus"
ln -sf "$SHARE/bin/bus" "$BIN/bus"
say "installed $BIN/bus -> $SHARE/bin/bus"
case ":$PATH:" in *":$BIN:"*) ;; *) say "note: add $BIN to PATH" ;; esac
"$BIN/bus" --version
