#!/bin/sh
# Simulate release responses on PATH. Only replace a disposable copy of the actual CLI.
set -eu
export fixture
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
cd_bin="$fixture/custom bin"
mkdir "$cd_bin"
cp ./trochia "$cd_bin/trochia"
ln -s trochia "$cd_bin/bus"
cat > "$fixture/curl" <<'STUB'
#!/bin/sh
set -eu
while [ "$1" != -o ]; do shift; done
case "$3" in
  https://github.com/umgbhalla/trochia/releases/latest/download/SHA256SUMS) cat "$fixture/sums" ;;
  https://github.com/umgbhalla/trochia/releases/download/v99.1.0/trochia-v99.1.0-"$target") cp "$fixture/candidate" "$2" ;;
  *) exit 22 ;;
esac
STUB
chmod +x "$fixture/curl"
export PATH="$fixture:$PATH"
case "$(uname -sm)" in
    'Darwin arm64') target=macos-arm64 ;;
    'Linux x86_64') target=linux-x86_64 ;;
    'Linux aarch64'|'Linux arm64') target=linux-arm64 ;;
    *) exit 1 ;;
esac
export target
cli="$cd_bin/bus"
manifest() {
    hash=$(shasum -a 256 "$fixture/candidate" | cut -d ' ' -f 1)
    echo "$hash  trochia-v$1-$target" > "$fixture/sums"
}
reject() {
    if "$cli" update >"$fixture/out" 2>&1; then echo 'unexpected success'; exit 1; fi
    grep -F "$1" "$fixture/out"
    cmp ./trochia "$cd_bin/trochia"
}
printf '%s\n' '#!/bin/sh' 'echo "trochiá 99.1.0"' > "$fixture/candidate"
manifest 99.1.0-rc1
reject 'invalid or duplicate'
manifest 0.0.1
"$cli" update | grep 'up to date'
manifest 99.1.0
"$cli" update --check | grep "99.1.0 ($target)"
cmp ./trochia "$cd_bin/trochia"
echo 'exit 1' >> "$fixture/candidate"
reject 'SHA-256 mismatch'
printf '%s\n' '#!/bin/sh' 'echo "trochiá 99.1.1"' > "$fixture/candidate"
manifest 99.1.0
reject 'did not report version'
printf '%s\n' '#!/bin/sh' 'echo "trochiá 99.1.0"' > "$fixture/candidate"
manifest 99.1.0
"$cli" update | grep 'Updated'
test -L "$cli"
test "$("$cli" --version)" = 'trochiá 99.1.0'
test -z "$(find "$cd_bin" -name '.trochia.*')"
