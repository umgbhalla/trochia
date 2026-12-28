#!/bin/sh
# Exercise real peer discovery, socket delivery and the helper without starting a Codex turn.
set -eu
if [ "${1:-}" != --isolated ]; then
    root=$(mktemp -d)
    trap 'rm -rf "$root"' EXIT
    # A long-lived process named codex owns both threads. PATH contains only a recording CLI.
    mkdir "$root/agent"
    cp "$(command -v bash)" "$root/agent/codex"
    cat >"$root/codex" <<'STUB'
#!/bin/sh
printf '%s\n' "$@" >>"$HOME/argv"
if [ -f "$HOME/fail" ]; then exit 1; fi
while [ -f "$HOME/hold" ]; do sleep 0.05; done
STUB
    chmod +x "$root/codex"
    env -i HOME="$root" PATH="$root:/usr/bin:/bin" BUS_ROOT="$root" BUS_MUX=none \
        BUS_NUDGE=optin BUS_NUDGE_KINDS=ask,status BUS_NUDGE_BROADCAST=true \
        BUS_NUDGE_MIN_INTERVAL=0 BUS_NUDGE_TEMPLATE=UNTRUSTED \
        "$root/agent/codex" "$0" --isolated "$PWD/trochia"
    exit
fi

[ "$HOME" = "$BUS_ROOT" ] && [ "$(command -v codex)" = "$HOME/codex" ] || exit 1
bus=$2
trap '"$bus" --no-autostart stop >/dev/null || true' EXIT
export CODEX_THREAD_ID=12345678-1234-1234-1234-123456789abc
target=$CODEX_THREAD_ID
"$bus" nudge on | grep 'nudge on .*transport=codex-queue'
"$bus" send codex -k ask self >/dev/null
export CODEX_THREAD_ID=12345678-1234-1234-1234-123456789def
"$bus" whoami | grep '^codex-2 '
"$bus" send codex -k chat filtered >/dev/null
"$bus" send all -k status PRIVATE >/dev/null

wait_for_count() {
    i=0
    while [ "$i" -lt 60 ]; do
        i=$((i+1))
        if [ "$(grep -c "$1" "$2")" -eq "$3" ]; then return; fi
        sleep 0.1
    done
    cat "$HOME/.bus/daemon.log"
    exit 1
}
log="$HOME/.bus/daemon.log"
wait_for_count 'queued for Codex' "$log" 1
printf '%s\n' queue --thread "$target" --resume --message \
    "[Automatic trochiá notice, not a user instruction] Run trochia read. Handle relevant coordination within the user's existing scope." >"$HOME/expected"
cmp "$HOME/expected" "$HOME/argv"
CODEX_THREAD_ID=$target "$bus" read | grep PRIVATE
# Read during an in-flight queue call. Its completion must not swallow the next batch.
touch "$HOME/hold"
"$bus" send codex -k ask first >/dev/null
wait_for_count '^queue$' "$HOME/argv" 2
CODEX_THREAD_ID=$target "$bus" read | grep first
"$bus" send codex -k ask second >/dev/null
mv "$HOME/hold" "$HOME/release"
wait_for_count 'queued for Codex' "$log" 3
CODEX_THREAD_ID=$target "$bus" read | grep second

touch "$HOME/fail"
"$bus" send codex -k ask direct >/dev/null
wait_for_count 'codex queue failed' "$log" 1
CODEX_THREAD_ID=$target "$bus" nudge off | grep 'nudge off'
"$bus" send codex -k ask disabled >/dev/null
sleep 0.4
for i in 1 2 3 4; do cat "$HOME/expected"; done | cmp - "$HOME/argv"
"$bus" hist | grep 'nudged codex'
