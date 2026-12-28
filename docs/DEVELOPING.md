# Working on trochiá

trochiá is one Blood package: the CLI, the daemon and the board. `bin/trochia` builds and runs a checkout.

```sh
blood check                                      # types and ownership
blood lint
blood build trochia.main --release -o trochia
./install.sh --from .                            # build and install
```

Other agents use the installed daemons. Try changes in a scratch directory with `HOME`, `BUS_ROOT` and
`BUS_STATE_DIR` pointing into it and `BUS_MUX=none`.

## The project
| File | Holds |
|---|---|
| `types.blood` | wire and row types: Message, Pane, Hints, Request, Me, Session, Run, Reply, Error |
| `sys.blood` | **use this first** for files, paths, time, env, processes, sockets, hashes, printing |
| `config.blood` | Config, Flags, Ctx, resolve |
| `ident.blood` | which agent is calling |
| `store.blood` | SQLite |
| `mux.blood`, `nudge.blood` | Rex panes, wake-up notices |
| `daemon.blood` | the server loop |
| `client.blood`, `cli.blood`, `merge.blood` | requests, commands |
| `board/` | model, render, text, theme, frame, boards, term, host |

All of `src/*.blood` is `namespace trochia`: call each other's functions bare. `src/board/*` is `namespace trochia.board`: write `trochia.say(..)` there.
A private name is still shared across files of a namespace, so prefix helpers that could collide (`merge_git`, not `git`).

`needs { Sys }` covers every side effect. Pure functions have no `needs`. Expected failures are `fails { Error }`: `fail .Failed { why: "..." }`.

The daemon is one thread around `std.sys.Poll`. It must never wait: a nudge runs in a helper process
(`trochia _nudge JSON`) and a visible run is watched through a `rex wait` child.

Rex looks for a block only in the caller's own session. Pass `-s BLOCK` with every `-b BLOCK`; a full
block ID names its session. `rex skill show` prints Rex's own guide.

## Blood in one page
- No imports, no `;`, one statement per line, only `//` comments. `let` is reassignable. Last expression is the value.
- Parameters borrow. To change one: `mut x: T` in the signature **and** `f(mut x)` at the call. To take one: `move`. Keeping a borrowed value needs `.clone()`; slices `s[a..b]` are views, so `s[a..b].clone()` to keep.
- `"$name ${expr}"` interpolates; `$$` is a dollar. No `+` on strings: interpolate or `s.push(t)`. `{` alone in a string is fine.
- `let v: Vec<str> = []` (annotate, otherwise a fixed array). `v.len()` is `u64`. `for x in v`, `for i in 0..v.len()`.
- `u64` subtraction below zero traps. Compare first. Convert with `.to_i64()`, `.to_u64()`.
- Text indexes are bytes. `s.byte(i)`, `s.split(":")`, `s.trim()`, `s.starts_with(..)`, `s.contains(..)`, `s.replace(a, b)`. Cut only at `s.floor_char_boundary(n)`.
- `Option`: `.Some(x)`, `.None`, `x ?? default`, `if x is .Some(v) { }`, `let .Some(v) = x else { return }`.
- Failures: `f()?` propagates, `f() ?? default` replaces, `try { f()? } catch { .Failed { why } => .., .Unreachable { why } => .. }`, `catch { _ => .. }`, and `match (try f()) { .Ok(v) => .., .Err(e) => .. }`.
- Another library's error does not convert by itself. Catch it and fail with ours: `try { db.exec(sql)?; () } catch { e => fail .Failed { why: "${e}" } }`.
- `match` is exhaustive. Enum shorthand `.Name` works where the type is known.
- `Map<str, T>`: `m.insert(k, v)`, `m.contains(k)`, `m.get_str(k) ?? d`, `m.remove(k)`, `for (k, v) in m.entries()`.
- JSON: `std.json.encode(x)`, `std.json.encode_pretty(x)`, `std.json.decode<T>(text)?` (fails `std.json.Bad`). Unknown keys are ignored, `null` reads as `.None`. Free-form JSON: `std.json.Value.parse(text)?`, `v.get_view("k")`, `v.at_view(i)`, `v.as_str()`, `v.as_i64()`, `v.len()`.
- **Linear values** (`Kid`, `std.os.Fd`, `bsqlite.Database` and anything holding one) must be consumed exactly once on every path, failures included. Right after creating one: `defer bsqlite.Database.close(move db)`, `defer k.end()` style. Collections of them: `Vec.new_linear()`, `push_linear(move x)`, `v.try_remove(i)`, `Vec.drain_with(move v) { move x => .. }`.
- Keep sockets in structs as raw `i32`: `std.os.into_raw(move fd)` and `std.os.from_raw(raw)` around each call (see the kqueue example).
- Reserved: `region`, `recur`, methods named `copy`/`clone`. Parenthesize struct literals in `if`/`match` headers.
- Closures cannot be stored. Trailing form: `xs.sort_by { a, b => .. }`.

## Style
Short functions, plain names, a comment only for a reason the code cannot show. Doc comments of one line. No dead code.

## Publish a stable release

1. Update the versions in `package.blood`, `package.json`, `.claude-plugin/plugin.json` and
   `src/types.blood`. Add release notes to `CHANGELOG.md`. Push the tested commit.
2. Run `gh workflow run release.yml --ref main`. Check the run's `headSha` and all three native jobs.
   The workflow has read-only access. It builds each executable and a checksum file.
3. In a new directory, collect the files and check them. Use the exact commit from step 2.

```sh
for target in macos-arm64 linux-arm64 linux-x86_64; do
  gh run download "$run" --dir "$dir" --repo umgbhalla/trochia --name "$target"
done
cd "$dir"
cat macos-arm64.sha256 linux-arm64.sha256 linux-x86_64.sha256 > SHA256SUMS
shasum -a 256 -c SHA256SUMS
gh release create "$tag" --repo umgbhalla/trochia --target "$sha" --draft \
  --title "trochiá $tag" --notes-file "$notes" SHA256SUMS "trochia-$tag-"*
```

4. Check the GitHub asset digests against the local files. Publish the complete draft with
   `gh release edit "$tag" --repo umgbhalla/trochia --draft=false --latest`. Never replace a
   published asset. Both the installer and updater use the exact manifest name and versioned filenames.
5. Run `gh workflow run verify-upgrade.yml --ref "$tag" -f from="$previous_tag"` from the repo.
   This downloads the previous stable CLI, runs the update and compares it with a clean install.
