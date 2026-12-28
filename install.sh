#!/bin/sh
# trochia (trochiá) installer. Installs a verified stable binary, a `bus`
# alias when no other `bus` is on PATH, and optionally the agent skill/command files.
#
#   curl -fsSL https://raw.githubusercontent.com/umgbhalla/trochia/main/install.sh | sh
#   curl -fsSL .../install.sh | sh -s -- --codex --opencode --pi
#   curl -fsSL .../install.sh | sh -s -- --uninstall
#
# Options (or env):
#   --uninstall          remove what this script installed
#   --ref REF            build a git ref from source (TROCHIA_REF, requires Blood)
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
REF="${TROCHIA_REF:-}"
PREFIX="${TROCHIA_PREFIX:-$HOME/.local}"
SRC="${TROCHIA_SRC:-}"
UNINSTALL="" CODEX="" OPENCODE="" PI="" NO_CLI="" NO_ALIAS="" FORCE_ALIAS=""

while [ $# -gt 0 ]; do
  case "$1" in
    --uninstall) UNINSTALL=1 ;;
    --no-uv) ;;  # accepted for old command lines
    --ref) REF="$2"; shift ;;
    --prefix) PREFIX="$2"; shift ;;
    --from) SRC="$2"; shift ;;
    --codex) CODEX=1 ;;
    --opencode) OPENCODE=1 ;;
    --pi) PI=1 ;;
    --no-cli) NO_CLI=1 ;;
    --no-alias) NO_ALIAS=1 ;;
    --force-alias) FORCE_ALIAS=1 ;;
    -h|--help) sed -n '2,22p' "$0" 2>/dev/null || true; exit 0 ;;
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

# is $1 a trochia executable (our binary, our alias, or an older Python entry point)?
is_ours() {
  if [ -L "$1" ]; then case "$(readlink "$1")" in */trochia|trochia) return 0 ;; esac; fi
  [ -e "$1" ] && head -c 4096 "$1" 2>/dev/null | grep -q "trochia"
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

# versions before 0.7 were a uv tool or a Python copy in $SHARE
remove_python_version() {
  if command -v uv >/dev/null 2>&1 && uv tool list 2>/dev/null | grep -q '^trochia '; then
    uv tool uninstall trochia >/dev/null 2>&1 && say "removed the Python version (uv tool)"
  fi
  if [ -d "$SHARE" ]; then
    if [ -L "$BIN/trochia" ]; then rm -f "$BIN/trochia"; fi
    rm -rf "$SHARE"
  fi
}

# remove a file/dir only if it is ours (mentions trochia)
remove_ours() {
  [ -e "$1" ] || return 0
  if grep -rqs "trochia" "$1"; then rm -rf "$1"; say "removed $1"; fi
}

if [ -n "$UNINSTALL" ]; then
  remove_alias "$BIN"
  remove_python_version
  rm -f "$BIN/trochia"
  remove_ours "$AGENTS_SKILLS/trochia"
  remove_ours "$OC_DIR/skills/trochia"; remove_ours "$OC_DIR/commands/bus.md"
  remove_ours "$PI_DIR/skills/trochia"; remove_ours "$PI_DIR/prompts/bus.md"
  say "uninstalled (repo state dirs like .bus/ are left alone)"
  exit 0
fi

tmp=$(mktemp -d)
stage=""
trap 'rm -rf "$tmp"; if [ -n "$stage" ]; then rm -f "$stage"; fi' EXIT
release="https://github.com/$REPO/releases"
fetch() {
  curl -qfsSL --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 120 --retry 2 -o "$2" "$1"
}

# Resolve latest once. Pin both the executable and optional skill files to the same tag.
stable() {
  fetch "$release/latest/download/SHA256SUMS" "$tmp/sums"
  REF=$(awk '$2 ~ /^trochia-v[0-9]+[.][0-9]+[.][0-9]+-/ {split($2,a,"-"); print a[2]; exit}' "$tmp/sums")
  [ -n "$REF" ] || { say "invalid stable release manifest"; exit 1; }
  [ -z "$NO_CLI" ] || return 0
  case "$(uname -sm)" in
    'Darwin arm64') target=macos-arm64 ;;
    'Linux x86_64') target=linux-x86_64 ;;
    'Linux aarch64'|'Linux arm64') target=linux-arm64 ;;
    *) say "no binary for $(uname -sm). Use --ref $REF to build from source"; exit 1 ;;
  esac
  asset="trochia-$REF-$target"
  expected=$(awk -v asset="$asset" '$2 == asset {print $1}' "$tmp/sums")
  [ "${#expected}" -eq 64 ] || { say "missing or duplicate checksum for $asset"; exit 1; }
  say "downloading $asset"
  fetch "$release/download/$REF/$asset" "$tmp/trochia.bin"
  if command -v sha256sum >/dev/null 2>&1; then
    actual=$(sha256sum "$tmp/trochia.bin")
  else
    actual=$(shasum -a 256 "$tmp/trochia.bin")
  fi
  [ "${actual%% *}" = "$expected" ] || { say "SHA-256 mismatch for $asset"; exit 1; }
  chmod 755 "$tmp/trochia.bin"
  [ "$("$tmp/trochia.bin" --version)" = "trochiá ${REF#v}" ] || { say "cannot run $asset or version mismatch"; exit 1; }
}

fetch_src() {  # sets SRCDIR to a directory holding the repo files
  if [ -n "$SRC" ]; then SRCDIR="$SRC"; return; fi
  command -v curl >/dev/null 2>&1 || { say "curl is required"; exit 1; }
  fetch "https://codeload.github.com/$REPO/tar.gz/$REF" "$tmp/src.tar.gz"
  tar -xzf "$tmp/src.tar.gz" -C "$tmp" --strip-components=1
  SRCDIR="$tmp"
}
SRCDIR=""

if [ -z "$SRC$REF" ]; then
  stable
elif [ -z "$NO_CLI" ]; then
  command -v blood >/dev/null 2>&1 || PATH="$PATH:$HOME/.blood/bin"
  command -v blood >/dev/null 2>&1 || { say "Blood is required: https://github.com/anomalyco/blood#get-started"; exit 1; }
  fetch_src
  say "building"
  if ! (cd "$SRCDIR" && blood pkg fetch && blood build trochia.main --release -o "$tmp/trochia.bin") >"$tmp/build.log" 2>&1; then
    cat "$tmp/build.log" >&2
    exit 1
  fi
fi

if [ -z "$NO_CLI" ]; then
  mkdir -p "$BIN"
  # rename into place: a running daemon keeps its old file
  stage=$(mktemp "$BIN/.trochia.XXXXXXXX")
  cp "$tmp/trochia.bin" "$stage"
  chmod 755 "$stage"
  remove_python_version
  mv -f "$stage" "$BIN/trochia"
  stage=""
  say "installed $BIN/trochia"
  install_alias "$BIN/trochia" "$BIN"
  case ":$PATH:" in *":$BIN:"*) ;; *) say "note: add $BIN to PATH" ;; esac
  "$BIN/trochia" --version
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
