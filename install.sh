#!/bin/sh
# trochia (trochiá) installer. Local only: installs the `trochia` CLI for the current user, a `bus`
# alias when no other `bus` is on PATH, and optionally the agent skill/command files.
#
#   curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh | sh
#   curl -fsSL .../install.sh | sh -s -- --codex --opencode --pi
#   curl -fsSL .../install.sh | sh -s -- --uninstall
#
# Options (or env):
#   --uninstall          remove what this script installed
#   --no-uv              do not use `uv tool install` even if uv is present (TROCHIA_NO_UV=1)
#   --ref REF            git ref to install (TROCHIA_REF, default main)
#   --prefix DIR         install prefix (TROCHIA_PREFIX, default ~/.local) -> DIR/bin/trochia
#   --no-alias           do not install the `bus` alias
#   --force-alias        install the `bus` alias even if another `bus` is on PATH (replaces DIR/bin/bus)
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
UNINSTALL="" CODEX="" OPENCODE="" PI="" NO_CLI="" NO_ALIAS="" FORCE_ALIAS=""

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
    --no-alias) NO_ALIAS=1 ;;
    --force-alias) FORCE_ALIAS=1 ;;
    -h|--help) sed -n '2,23p' "$0" 2>/dev/null || true; exit 0 ;;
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

realpath_() { python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1" 2>/dev/null || echo "$1"; }

# is $1 a trochia executable (our alias, our launcher, or a uv/pipx entry point of trochia)?
is_ours() {
  [ -e "$1" ] || return 1
  case "$(realpath_ "$1")" in */trochia/bin/*|*/trochia) return 0 ;; esac
  head -c 4096 "$1" 2>/dev/null | grep -q "trochia"
}

remove_alias() {  # remove_alias DIR: drop DIR/bus if it is ours
  if [ -e "$1/bus" ] || [ -L "$1/bus" ]; then
    if is_ours "$1/bus"; then rm -f "$1/bus"; say "removed alias $1/bus"; fi
  fi
}

# install_alias TARGET LINKDIR: LINKDIR/bus -> TARGET unless another `bus` is on PATH or in LINKDIR
install_alias() {
  [ -z "$NO_ALIAS" ] || return 0
  other=""
  found=$(command -v bus 2>/dev/null || true)
  if [ -n "$found" ] && ! is_ours "$found"; then other="$found"; fi
  if [ -z "$other" ] && { [ -e "$2/bus" ] || [ -L "$2/bus" ]; } && ! is_ours "$2/bus"; then other="$2/bus"; fi
  if [ -n "$other" ] && [ -z "$FORCE_ALIAS" ]; then
    say "warning: another \`bus\` exists ($other); skipped the bus alias. Use \`trochia\`, or rerun with --force-alias"
    return 0
  fi
  mkdir -p "$2"
  rm -f "$2/bus"
  ln -s "$1" "$2/bus"
  say "alias $2/bus -> $1"
}

remove_shim() {
  for n in bus trochia; do
    if [ -L "$BIN/$n" ] && case "$(readlink "$BIN/$n")" in "$SHARE"/*) true ;; *) false ;; esac; then rm -f "$BIN/$n"; fi
  done
  rm -rf "$SHARE"
}

# remove a file/dir only if it is ours (mentions trochia)
remove_ours() {
  [ -e "$1" ] || return 0
  if grep -rqs "trochia" "$1"; then rm -rf "$1"; say "removed $1"; fi
}

if [ -n "$UNINSTALL" ]; then
  if command -v uv >/dev/null 2>&1; then
    remove_alias "$(python3 -c 'import os, sys; print(os.path.normpath(sys.argv[1]))' "$(uv tool dir --bin 2>/dev/null || echo "$BIN")")"
    if uv tool list 2>/dev/null | grep -q '^trochia '; then uv tool uninstall trochia && say "removed uv tool trochia"; fi
  fi
  remove_alias "$BIN"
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
    uv tool install --force --reinstall --quiet "$target"
    UVBIN=$(python3 -c 'import os, sys; print(os.path.normpath(sys.argv[1]))' "$(uv tool dir --bin 2>/dev/null || echo "$HOME/.local/bin")")
    say "installed with uv tool ($target): $UVBIN/trochia"
    install_alias "$UVBIN/trochia" "$UVBIN"
    case ":$PATH:" in *":$UVBIN:"*) ;; *) say "note: add $UVBIN to PATH" ;; esac
    "$UVBIN/trochia" --version
  else
    fetch_src
    rm -rf "$SHARE"
    mkdir -p "$SHARE" "$BIN"
    cp -R "$SRCDIR/trochia" "$SRCDIR/bin" "$SRCDIR/board" "$SHARE/"
    find "$SHARE" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
    rm -f "$SHARE/bin/bus"  # v0.2 launcher; the alias is a symlink to trochia now
    chmod +x "$SHARE/bin/trochia"
    ln -sf "$SHARE/bin/trochia" "$BIN/trochia"
    say "installed $BIN/trochia -> $SHARE/bin/trochia"
    install_alias "$SHARE/bin/trochia" "$BIN"
    case ":$PATH:" in *":$BIN:"*) ;; *) say "note: add $BIN to PATH" ;; esac
    "$BIN/trochia" --version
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
