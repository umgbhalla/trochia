#!/bin/sh
# trochia (trochiá) installer. Local only: installs the `bus` CLI (and a `trochia` alias) for the
# current user, and optionally the agent skill/command files.
#
#   curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh | sh
#   curl -fsSL .../install.sh | sh -s -- --codex --opencode --pi
#   curl -fsSL .../install.sh | sh -s -- --uninstall
#
# Options (or env):
#   --uninstall          remove what this script installed
#   --no-uv              do not use `uv tool install` even if uv is present (TROCHIA_NO_UV=1)
#   --ref REF            git ref to install (TROCHIA_REF, default main)
#   --prefix DIR         install prefix (TROCHIA_PREFIX, default ~/.local) -> DIR/bin/bus
#   --from DIR           install from a local checkout instead of GitHub (TROCHIA_SRC)
#   --codex              skill -> ~/.agents/skills/trochia (Codex; opencode and pi read it too)
#   --opencode           skill + /bus command -> ~/.config/opencode/{skills/trochia,commands/bus.md}
#   --pi                 skill + /bus prompt -> ~/.pi/agent/{skills/trochia,prompts/bus.md}
#   --no-cli             only install the agent files
set -eu

REPO="umgbhalla/trochia"
REF="${TROCHIA_REF:-main}"
PREFIX="${TROCHIA_PREFIX:-$HOME/.local}"
SRC="${TROCHIA_SRC:-}"
NO_UV="${TROCHIA_NO_UV:-}"
UNINSTALL="" CODEX="" OPENCODE="" PI="" NO_CLI=""

while [ $# -gt 0 ]; do
  case "$1" in
    --uninstall) UNINSTALL=1 ;;
    --no-uv) NO_UV=1 ;;
    --ref) REF="$2"; shift ;;
    --prefix) PREFIX="$2"; shift ;;
    --from) SRC="$2"; shift ;;
    --codex) CODEX=1 ;;
    --opencode) OPENCODE=1 ;;
    --pi) PI=1 ;;
    --no-cli) NO_CLI=1 ;;
    -h|--help) sed -n '2,20p' "$0" 2>/dev/null || true; exit 0 ;;
    *) echo "install.sh: unknown option $1" >&2; exit 1 ;;
  esac
  shift
done

BIN="$PREFIX/bin"
SHARE="$PREFIX/share/trochia"
OC_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/opencode"
PI_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
AGENTS_SKILLS="$HOME/.agents/skills"
say() { printf 'trochia: %s\n' "$*"; }

remove_shim() {
  for n in bus trochia; do
    if [ -L "$BIN/$n" ] && [ "$(readlink "$BIN/$n")" = "$SHARE/bin/$n" ]; then rm -f "$BIN/$n"; fi
  done
  rm -rf "$SHARE"
}

# remove a file/dir only if it is ours (mentions trochia)
remove_ours() {
  [ -e "$1" ] || return 0
  if grep -rqs "trochia" "$1"; then rm -rf "$1"; say "removed $1"; fi
}

if [ -n "$UNINSTALL" ]; then
  if command -v uv >/dev/null 2>&1 && uv tool list 2>/dev/null | grep -q '^trochia '; then
    uv tool uninstall trochia && say "removed uv tool trochia"
  fi
  remove_shim
  remove_ours "$AGENTS_SKILLS/trochia"
  remove_ours "$OC_DIR/skills/trochia"; remove_ours "$OC_DIR/commands/bus.md"
  remove_ours "$PI_DIR/skills/trochia"; remove_ours "$PI_DIR/prompts/bus.md"
  say "uninstalled (repo state dirs like .bus/ are left alone)"
  exit 0
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fetch_src() {  # sets SRCDIR to a directory holding the repo files
  if [ -n "$SRC" ]; then SRCDIR="$SRC"; return; fi
  command -v curl >/dev/null 2>&1 || { say "curl is required"; exit 1; }
  curl -fsSL "https://codeload.github.com/$REPO/tar.gz/$REF" | tar -xz -C "$tmp" --strip-components=1
  SRCDIR="$tmp"
}
SRCDIR=""

if [ -z "$NO_CLI" ]; then
  command -v python3 >/dev/null 2>&1 || { say "python3 >= 3.9 is required"; exit 1; }
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || { say "python3 >= 3.9 is required"; exit 1; }
  if [ -z "$NO_UV" ] && command -v uv >/dev/null 2>&1; then
    if [ -n "$SRC" ]; then target="$SRC"; else target="git+https://github.com/$REPO@$REF"; fi
    remove_shim
    uv tool install --force --quiet "$target"
    say "installed with uv tool ($target): bus, trochia"
    command -v bus >/dev/null 2>&1 || say "note: add $(uv tool dir --bin 2>/dev/null || echo ~/.local/bin) to PATH"
  else
    fetch_src
    rm -rf "$SHARE"
    mkdir -p "$SHARE" "$BIN"
    cp -R "$SRCDIR/trochia" "$SRCDIR/bin" "$SHARE/"
    find "$SHARE" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
    chmod +x "$SHARE/bin/bus" "$SHARE/bin/trochia"
    ln -sf "$SHARE/bin/bus" "$BIN/bus"
    ln -sf "$SHARE/bin/trochia" "$BIN/trochia"
    say "installed $BIN/bus and $BIN/trochia -> $SHARE/bin/"
    case ":$PATH:" in *":$BIN:"*) ;; *) say "note: add $BIN to PATH" ;; esac
    "$BIN/bus" --version
  fi
fi

put_skill() {  # put_skill DESTDIR
  mkdir -p "$1"; rm -rf "$1/trochia"; cp -R "$SRCDIR/skills/trochia" "$1/trochia"; say "skill -> $1/trochia"
}
put_cmd() {  # put_cmd DESTDIR
  mkdir -p "$1"; cp "$SRCDIR/commands/bus.md" "$1/bus.md"; say "/bus command -> $1/bus.md"
}
if [ -n "$CODEX$OPENCODE$PI" ]; then
  [ -n "$SRCDIR" ] || fetch_src
  if [ -n "$CODEX" ]; then put_skill "$AGENTS_SKILLS"; fi
  if [ -n "$OPENCODE" ]; then put_skill "$OC_DIR/skills"; put_cmd "$OC_DIR/commands"; fi
  if [ -n "$PI" ]; then put_skill "$PI_DIR/skills"; put_cmd "$PI_DIR/prompts"; fi
fi
