"""bus: tiny local chat + shared background shell for coding agents, over a unix socket.

Runtime state lives in <root>/.bus/ (git-ignored):
  bus.sock        daemon socket (newline-delimited JSON request/response)
  log.jsonl       append-only message log (source of truth)
  cursors/<who>   last message id read by <who>
  claims.json     path -> owner
  runs/<id>.log   output of shared background runs
  spool/*.json    fallback inbox when a client cannot reach the socket
  merge.lock/     repo-wide lock held by `bus merge`
  daemon.log      output of an auto-started daemon

Message: {id, ts, from, to, kind, body, ref?}; to = agent name or "all".
"""
import argparse, asyncio, glob, hashlib, json, os, signal, socket, subprocess, sys, time, uuid

from agent_bus import __version__
from agent_bus.config import DEFAULTS, ENV, resolve

C = None  # resolved config
P = {}    # derived paths


def setup(cfg):
    global C
    C = cfg
    st = cfg["state"]
    P.update(state=st, log=os.path.join(st, "log.jsonl"), cur=os.path.join(st, "cursors"),
             runs=os.path.join(st, "runs"), spool=os.path.join(st, "spool"),
             claims=os.path.join(st, "claims.json"), lock=os.path.join(st, "merge.lock"),
             dlog=os.path.join(st, "daemon.log"))
    sock = os.path.join(st, "bus.sock")
    if len(sock.encode()) > 100:  # AF_UNIX path limit (~104 on macOS)
        d = "/tmp/agent-bus-%d" % os.getuid()
        os.makedirs(d, mode=0o700, exist_ok=True)
        sock = os.path.join(d, hashlib.sha1(st.encode()).hexdigest()[:16] + ".sock")
    P["sock"] = sock


def ensure_dirs():
    for k in ("state", "cur", "runs", "spool"):
        os.makedirs(P[k], exist_ok=True)


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def load_log():
    out = []
    try:
        with open(P["log"]) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def get_cursor(who):
    try:
        with open(os.path.join(P["cur"], who)) as f:
            return int(f.read().strip() or 0)
    except (OSError, ValueError):
        return 0


def set_cursor(who, n):
    os.makedirs(P["cur"], exist_ok=True)
    p = os.path.join(P["cur"], who)
    with open(p + ".tmp", "w") as f:
        f.write(str(n))
    os.replace(p + ".tmp", p)


def for_me(m, who):
    return m.get("from") != who and m.get("to") in (who, "all")


def prune_runs():
    keep = int(C.get("run_log_retention") or 0)
    if keep <= 0:
        return
    logs = sorted(glob.glob(os.path.join(P["runs"], "*.log")), key=os.path.getmtime)
    for p in logs[:-keep]:
        try:
            os.remove(p)
        except OSError:
            pass


# ---------------------------------------------------------------- daemon
class Bus:
    def __init__(self):
        self.msgs = load_log()
        self.next_id = (self.msgs[-1]["id"] + 1) if self.msgs else 1
        self.cond = asyncio.Condition()
        self.subs = set()
        self.runs = {}
        self.stop = asyncio.Event()
        try:
            with open(P["claims"]) as f:
                self.claims = json.load(f)
        except (OSError, ValueError):
            self.claims = {}

    async def post(self, frm, to, kind, body, ref=None):
        m = {"id": self.next_id, "ts": now(), "from": frm or "user", "to": to or "all",
             "kind": kind or "chat", "body": body}
        if ref is not None:
            m["ref"] = ref
        self.next_id += 1
        self.msgs.append(m)
        with open(P["log"], "a") as f:
            f.write(json.dumps(m) + "\n")
        async with self.cond:
            self.cond.notify_all()
        for q in list(self.subs):
            q.put_nowait(m)
        return m

    def unread(self, who):
        c = get_cursor(who)
        return [m for m in self.msgs if m["id"] > c and for_me(m, who)]

    def save_claims(self):
        tmp = P["claims"] + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.claims, f, indent=1)
        os.replace(tmp, P["claims"])

    async def run(self, who, cmd, cwd, label, notify):
        prune_runs()
        rid = "r" + uuid.uuid4().hex[:6]
        logp = os.path.join(P["runs"], rid + ".log")
        lf = open(logp, "wb")
        env = dict(os.environ, BUS_ME=who or "user", BUS_ROOT=C["root"], BUS_STATE_DIR=P["state"])
        proc = await asyncio.create_subprocess_shell(
            cmd, cwd=cwd or C["root"], stdout=lf, stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.DEVNULL, start_new_session=True, env=env)
        self.runs[rid] = {"id": rid, "who": who, "cmd": cmd, "label": label, "cwd": cwd or C["root"],
                          "pid": proc.pid, "start": now(), "code": None, "log": logp}
        await self.post(who, "all", "run-start", "[%s] %s" % (rid, label or cmd), ref=rid)

        async def waiter():
            code = await proc.wait()
            lf.close()
            self.runs[rid]["code"] = code
            self.runs[rid]["end"] = now()
            try:
                with open(logp, "rb") as f:
                    f.seek(max(0, os.path.getsize(logp) - 1500))
                    tail = f.read().decode(errors="replace")
            except OSError:
                tail = ""
            to = notify or who
            await self.post("bus", to, "run-exit", "[%s] exit=%s %s\n%s" % (rid, code, label or cmd, tail), ref=rid)
            if to != "all":
                await self.post("bus", "all", "run-exit", "[%s] exit=%s %s (owner %s)" % (rid, code, label or cmd, who), ref=rid)
        asyncio.ensure_future(waiter())
        return self.runs[rid]

    async def handle(self, req, writer):
        op = req.get("op")
        who = req.get("me")
        if op == "ping":
            return {"ok": True, "version": __version__, "pid": os.getpid(), "next_id": self.next_id,
                    "runs": len(self.runs), "root": C["root"], "state": P["state"], "sock": P["sock"]}
        if op == "send":
            m = await self.post(who, req.get("to"), req.get("kind"), req.get("body", ""), req.get("ref"))
            return {"ok": True, "msg": m}
        if op == "read":
            ms = self.unread(who)
            if ms and not req.get("peek"):
                set_cursor(who, ms[-1]["id"])
            return {"ok": True, "msgs": ms}
        if op == "wait":
            deadline = time.time() + float(req.get("timeout", 300))
            kinds = req.get("kinds")
            while True:
                ms = self.unread(who)
                hit = [m for m in ms if m["kind"] in kinds] if kinds else ms
                if hit:
                    set_cursor(who, ms[-1]["id"])
                    return {"ok": True, "msgs": ms}
                left = deadline - time.time()
                if left <= 0:
                    return {"ok": True, "msgs": [], "timeout": True}
                async with self.cond:
                    try:
                        await asyncio.wait_for(self.cond.wait(), timeout=left)
                    except asyncio.TimeoutError:
                        pass
        if op == "hist":
            return {"ok": True, "msgs": self.msgs[-int(req.get("n", 30)):]}
        if op == "claim":
            p = req["path"]
            owner = self.claims.get(p)
            if owner and owner != who and not req.get("force"):
                return {"ok": False, "error": "%s held by %s" % (p, owner)}
            self.claims[p] = who
            self.save_claims()
            await self.post(who, "all", "claim", "claimed " + p)
            return {"ok": True}
        if op == "release":
            p = req["path"]
            if self.claims.get(p) == who or req.get("force"):
                self.claims.pop(p, None)
                self.save_claims()
                await self.post(who, "all", "claim", "released " + p)
                return {"ok": True}
            return {"ok": False, "error": "%s not held by %s" % (p, who)}
        if op == "claims":
            return {"ok": True, "claims": self.claims}
        if op == "run":
            r = await self.run(who, req["cmd"], req.get("cwd"), req.get("label"), req.get("notify"))
            return {"ok": True, "run": r}
        if op == "runs":
            return {"ok": True, "runs": list(self.runs.values())}
        if op == "kill":
            r = self.runs.get(req["id"])
            if not r or r["code"] is not None:
                return {"ok": False, "error": "no live run " + req["id"]}
            os.killpg(r["pid"], signal.SIGTERM)
            return {"ok": True}
        if op == "stop":
            await self.post("bus", "all", "status", "bus stopping (requested by %s)" % who)
            self.stop.set()
            return {"ok": True}
        if op == "sub":
            q = asyncio.Queue()
            self.subs.add(q)
            try:
                for m in self.msgs[-int(req.get("n", 20)):]:
                    writer.write((json.dumps(m) + "\n").encode())
                await writer.drain()
                while True:
                    m = await q.get()
                    writer.write((json.dumps(m) + "\n").encode())
                    await writer.drain()
            finally:
                self.subs.discard(q)
        return {"ok": False, "error": "unknown op %s" % op}

    async def client(self, reader, writer):
        try:
            line = await reader.readline()
            if not line:
                return
            resp = await self.handle(json.loads(line), writer)
            if resp is not None:
                writer.write((json.dumps(resp) + "\n").encode())
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, BrokenPipeError):
            pass
        except Exception as e:
            try:
                writer.write((json.dumps({"ok": False, "error": repr(e)}) + "\n").encode())
                await writer.drain()
            except Exception:
                pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def spool_loop(self):
        while True:
            for p in sorted(glob.glob(os.path.join(P["spool"], "*.json"))):
                try:
                    with open(p) as f:
                        r = json.load(f)
                    os.remove(p)
                    await self.post(r.get("from"), r.get("to"), r.get("kind"), r.get("body", ""), r.get("ref"))
                except (OSError, ValueError):
                    pass
            await asyncio.sleep(0.5)


def sock_alive():
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(2)
    try:
        s.connect(P["sock"])
        return True
    except OSError:
        return False
    finally:
        s.close()


async def serve():
    ensure_dirs()
    if os.path.exists(P["sock"]):
        if sock_alive():
            print("bus already running at", P["sock"])
            return
        os.remove(P["sock"])
    bus = Bus()
    srv = await asyncio.start_unix_server(bus.client, path=P["sock"])
    os.chmod(P["sock"], 0o600)
    asyncio.ensure_future(bus.spool_loop())
    loop = asyncio.get_event_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, bus.stop.set)
        except (NotImplementedError, RuntimeError):
            pass
    await bus.post("bus", "all", "status", "bus up pid=%d" % os.getpid())
    print("bus serving %s (log %s)" % (P["sock"], P["log"]), flush=True)
    async with srv:
        await bus.stop.wait()
    try:
        os.remove(P["sock"])
    except OSError:
        pass


# ---------------------------------------------------------------- client
def autostart():
    """Start the daemon detached if the socket is dead. Returns True if it is up."""
    if sock_alive():
        return True
    if not C.get("autostart"):
        return False
    ensure_dirs()
    pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = ("import sys; sys.path.insert(0, %r); sys.argv[0] = 'bus'; "
            "from agent_bus.cli import main; main()" % pkg_parent)
    try:
        with open(P["dlog"], "ab") as out:
            subprocess.Popen([sys.executable, "-c", code, "--root", C["root"], "--state-dir", P["state"], "serve"],
                             cwd=C["root"], stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                             start_new_session=True, close_fds=True)
    except OSError:
        return False
    for _ in range(50):
        time.sleep(0.1)
        if sock_alive():
            return True
    return False


def call(req, timeout=None):
    autostart()
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(timeout)
    s.connect(P["sock"])
    s.sendall((json.dumps(req) + "\n").encode())
    f = s.makefile()
    line = f.readline()
    s.close()
    return json.loads(line) if line else {"ok": False, "error": "no response"}


def fmt(m, color=True):
    frm = m.get("from", "?")
    c = "90" if frm == "bus" else str(31 + int(hashlib.md5(frm.encode()).hexdigest(), 16) % 6)
    head = "#%s %s %s->%s [%s]" % (m["id"], m["ts"][11:], frm, m["to"], m.get("kind"))
    if color and sys.stdout.isatty() and not os.environ.get("NO_COLOR"):
        head = "\033[%sm%s\033[0m" % (c, head)
    return "%s %s" % (head, m.get("body", ""))


def spool_send(me, to, kind, body):
    ensure_dirs()
    p = os.path.join(P["spool"], "%.6f-%s.json" % (time.time(), uuid.uuid4().hex[:4]))
    with open(p + ".tmp", "w") as f:
        json.dump({"from": me, "to": to, "kind": kind, "body": body}, f)
    os.replace(p + ".tmp", p)


def file_read(me, peek=False):
    c = get_cursor(me)
    ms = [m for m in load_log() if m["id"] > c and for_me(m, me)]
    if ms and not peek:
        set_cursor(me, ms[-1]["id"])
    return ms


def send(me, to, kind, body, ref=None, quiet=False):
    """Post a message; spool it if the daemon is unreachable."""
    try:
        r = call({"op": "send", "me": me, "to": to, "kind": kind, "body": body, "ref": ref}, 5)
        if not quiet:
            print(fmt(r["msg"]))
        return r
    except OSError as e:
        spool_send(me, to, kind, body)
        if not quiet:
            print("(spooled: socket unavailable: %s)" % e)
        return None


def check_kind(kind):
    allowed = C.get("kinds") or []
    if allowed and kind not in allowed:
        die("unknown kind %r (allowed: %s; set `kinds` in config to change)" % (kind, " ".join(allowed)))


def die(msg, code=1):
    print("bus: " + msg, file=sys.stderr)
    sys.exit(code)


def git(*args, cwd=None, check=True):
    r = subprocess.run(["git"] + list(args), cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if check and r.returncode != 0:
        raise RuntimeError("git %s failed:\n%s" % (" ".join(args), r.stdout.strip()))
    return r.stdout.strip()


# ---------------------------------------------------------------- merge
def cmd_merge(a):
    name, what = a.name, " ".join(a.what)
    main = a.main or C["main_branch"]
    branch = a.branch or C["branch_pattern"].format(name=name)
    root = C["root"]
    cur = git("rev-parse", "--abbrev-ref", "HEAD", check=False)
    if cur != branch:
        die("current branch is %r, expected %r (run from %s's worktree, or pass --branch)" % (cur, branch, name))
    if git("status", "--porcelain", "--untracked-files=no", check=False):
        die("worktree has uncommitted changes; commit them first")
    root_head = git("rev-parse", "--abbrev-ref", "HEAD", cwd=root, check=False)
    if root_head != main:
        die("main checkout %s is on %r, expected %r" % (root, root_head, main))
    os.makedirs(P["state"], exist_ok=True)
    deadline = time.time() + float(C.get("merge_lock_timeout") or 120)
    while True:
        try:
            os.mkdir(P["lock"])
            break
        except FileExistsError:
            if time.time() > deadline:
                try:
                    holder = open(os.path.join(P["lock"], "owner")).read().strip()
                except OSError:
                    holder = "?"
                die("merge lock held by %s (%s); remove it if stale" % (holder, P["lock"]))
            time.sleep(1)
    try:
        with open(os.path.join(P["lock"], "owner"), "w") as f:
            f.write("%s %d %s\n" % (name, os.getpid(), now()))
        send(name, "all", "merge", "merging %s: %s" % (branch, what), quiet=True)
        try:
            print(git("rebase", main))
        except RuntimeError as e:
            send(name, "all", "merge", "merge of %s stopped: rebase on %s conflicted" % (branch, main), quiet=True)
            die("%s\nresolve (git rebase --continue / --abort) and rerun `bus merge %s`" % (e, name))
        try:
            print(git("merge", "--ff-only", branch, cwd=root))
        except RuntimeError as e:
            send(name, "all", "merge", "merge of %s into %s failed (not fast-forward?)" % (branch, main), quiet=True)
            die(str(e))
        sha = git("rev-parse", "--short", "HEAD", cwd=root)
        send(name, "all", "merge", "merged %s -> %s @ %s: %s. Others: git rebase %s" % (branch, main, sha, what, main), quiet=True)
        print("merged %s -> %s @ %s" % (branch, main, sha))
    finally:
        try:
            os.remove(os.path.join(P["lock"], "owner"))
        except OSError:
            pass
        try:
            os.rmdir(P["lock"])
        except OSError:
            pass


# ---------------------------------------------------------------- init
CONFIG_TEMPLATE = '''# agent-bus repo config. Precedence: CLI flags > BUS_* env > this file > ~/.config/agent-bus/config.toml
# Every key is optional; the values below are the defaults.

# state_dir = ".bus"               # runtime state (socket, log, runs); relative to the repo root
# me = "user"                      # default identity when neither --me nor BUS_ME is set
# main_branch = "main"             # branch that `bus merge` fast-forwards
# branch_pattern = "{name}/work"   # branch merged by `bus merge NAME`
# kinds = ["chat", "ask", "answer", "status", "goal", "verify", "claim", "merge", "run-start", "run-exit", "done"]  # [] = any
# autostart = true                 # start the daemon in the background when a command needs it
# run_log_retention = 50           # keep the newest N run logs; 0 = keep all
# merge_lock_timeout = 120         # seconds to wait for the repo-wide merge lock
'''


def cmd_init(a):
    root = C["root"]
    ensure_dirs()
    done = ["state dir " + P["state"]]
    rel = os.path.relpath(P["state"], root)
    if not rel.startswith(".."):
        gi = os.path.join(root, ".gitignore")
        entry = "/" + rel.rstrip("/") + "/"
        lines = open(gi).read().splitlines() if os.path.exists(gi) else []
        if not any(l.strip() in (entry, entry[1:], entry.rstrip("/"), entry[1:].rstrip("/")) for l in lines):
            with open(gi, "a") as f:
                if lines and lines[-1].strip():
                    f.write("\n")
                f.write(entry + "\n")
            done.append("added %s to %s" % (entry, gi))
    if a.config:
        name = ".bus.json" if a.config == "json" else ".bus.toml"
        p = os.path.join(root, name)
        if os.path.exists(p):
            done.append(p + " exists, left alone")
        else:
            with open(p, "w") as f:
                if name.endswith(".json"):
                    json.dump({k: v for k, v in DEFAULTS.items() if k != "root"}, f, indent=2)
                    f.write("\n")
                else:
                    f.write(CONFIG_TEMPLATE)
            done.append("wrote " + p)
    for d in done:
        print("bus init: " + d)
    print("next: export BUS_ME=<your-name>; bus send all -k status 'hello'; bus wait")


# ---------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(prog="bus", description="Local chat + shared background shell for coding agents.")
    ap.add_argument("--me", help="identity (env BUS_ME, default 'user')")
    ap.add_argument("--root", help="repo root (env BUS_ROOT; default: main git checkout)")
    ap.add_argument("--state-dir", help="state dir (env BUS_STATE_DIR; default .bus)")
    ap.add_argument("--no-autostart", action="store_true", help="never start the daemon implicitly")
    ap.add_argument("--json", action="store_true", help="raw JSON output where supported")
    ap.add_argument("-V", "--version", action="version", version="agent-bus " + __version__)
    sp = ap.add_subparsers(dest="cmd", metavar="COMMAND")
    sp.required = True
    sp.add_parser("serve", help="run the daemon in the foreground")
    sp.add_parser("stop", help="stop the daemon")
    sp.add_parser("ping", help="daemon status")
    sp.add_parser("config", help="show the resolved configuration")
    i = sp.add_parser("init", help="create the state dir, git-ignore it, optionally write a config file")
    i.add_argument("--config", nargs="?", const="toml", choices=["toml", "json"], help="also write .bus.toml (or .bus.json)")
    s = sp.add_parser("send", help="post a message: bus send TO [-k KIND] TEXT... ('-' = stdin)")
    s.add_argument("to"); s.add_argument("body", nargs="*")
    s.add_argument("-k", "--kind", default="chat"); s.add_argument("--ref")
    r = sp.add_parser("read", help="unread messages for me; advances my cursor")
    r.add_argument("--peek", action="store_true")
    w = sp.add_parser("wait", help="block until a message for me arrives (exit 2 on timeout)")
    w.add_argument("-t", "--timeout", type=float, default=300); w.add_argument("-k", "--kinds", nargs="*")
    h = sp.add_parser("hist", help="recent history"); h.add_argument("-n", type=int, default=30)
    t = sp.add_parser("tail", help="live stream"); t.add_argument("-n", type=int, default=20)
    for nm, hl in (("claim", "advisory ownership of a path"), ("release", "release a claimed path")):
        c = sp.add_parser(nm, help=hl); c.add_argument("path"); c.add_argument("--force", action="store_true")
    sp.add_parser("claims", help="list claims")
    ru = sp.add_parser("run", help="shared background command: bus run [--notify WHO] -- CMD")
    ru.add_argument("--label"); ru.add_argument("--cwd"); ru.add_argument("--notify")
    ru.add_argument("command", nargs=argparse.REMAINDER)
    sp.add_parser("runs", help="list runs")
    k = sp.add_parser("kill", help="SIGTERM a run's process group"); k.add_argument("id")
    l = sp.add_parser("log", help="show a run's output"); l.add_argument("id"); l.add_argument("-f", action="store_true")
    m = sp.add_parser("merge", help="locked rebase of NAME's branch on main + ff-only merge + announce")
    m.add_argument("name"); m.add_argument("what", nargs="*")
    m.add_argument("--main", help="main branch (default: config main_branch)")
    m.add_argument("--branch", help="branch to merge (default: config branch_pattern)")
    a, extra = ap.parse_known_args(argv)
    if extra:  # argparse quirk: free text after an option (bus send TO -k KIND text...)
        if a.cmd == "send" and not any(x.startswith("-") and x != "-" for x in extra):
            a.body += extra
        elif a.cmd == "merge" and not any(x.startswith("-") for x in extra):
            a.what += extra
        else:
            ap.error("unrecognized arguments: " + " ".join(extra))

    cfg = resolve({"me": a.me, "root": a.root, "state_dir": a.state_dir,
                   "autostart": False if a.no_autostart else None})
    setup(cfg)
    me = cfg["me"]

    if a.cmd == "serve":
        return asyncio.run(serve())
    if a.cmd == "init":
        return cmd_init(a)
    if a.cmd == "config":
        out = {k: cfg[k] for k in DEFAULTS}
        out.update(state=P["state"], socket=P["sock"], files=cfg["files"], env={k: ENV[k] for k in DEFAULTS})
        print(json.dumps(out, indent=1))
        return
    if a.cmd == "merge":
        return cmd_merge(a)
    if a.cmd == "log":
        p = os.path.join(P["runs"], a.id + ".log")
        if not os.path.exists(p):
            die("no log " + p)
        os.execvp("tail", ["tail", "-n", "+1"] + (["-f"] if a.f else []) + [p])
    if a.cmd == "stop":
        if not sock_alive():
            print("bus not running")
            return
        C["autostart"] = False
        print(json.dumps(call({"op": "stop", "me": me}, 5)))
        return
    out = (lambda r: print(json.dumps(r, indent=1))) if a.json else (lambda r: None)
    try:
        if a.cmd == "ping":
            print(json.dumps(call({"op": "ping"}, 3)))
            return
        if a.cmd == "send":
            check_kind(a.kind)
            body = " ".join(a.body)
            if body in ("", "-"):
                body = sys.stdin.read().rstrip("\n")
            r = send(me, a.to, a.kind, body, a.ref, quiet=a.json)
            if a.json:
                out(r)
            return
        if a.cmd in ("read", "wait"):
            req = {"op": a.cmd, "me": me}
            if a.cmd == "read":
                req["peek"] = a.peek
            else:
                req["timeout"] = a.timeout
                req["kinds"] = a.kinds
            r = call(req, None)
            if a.json:
                return out(r)
            for x in r.get("msgs", []):
                print(fmt(x))
            if r.get("timeout"):
                print("(timeout, no messages)")
                sys.exit(2)
            return
        if a.cmd == "hist":
            for x in call({"op": "hist", "n": a.n}, 5)["msgs"]:
                print(fmt(x))
            return
        if a.cmd == "tail":
            autostart()
            s = socket.socket(socket.AF_UNIX)
            s.connect(P["sock"])
            s.sendall((json.dumps({"op": "sub", "n": a.n}) + "\n").encode())
            try:
                for line in s.makefile():
                    print(fmt(json.loads(line)), flush=True)
            except KeyboardInterrupt:
                pass
            return
        if a.cmd in ("claim", "release"):
            r = call({"op": a.cmd, "me": me, "path": a.path, "force": a.force}, 5)
            print("ok" if r["ok"] else "ERROR: " + r["error"])
            sys.exit(0 if r["ok"] else 1)
        if a.cmd == "claims":
            for p, o in call({"op": "claims"}, 5)["claims"].items():
                print("%s\t%s" % (o, p))
            return
        if a.cmd == "run":
            cmd = " ".join(a.command[1:] if a.command[:1] == ["--"] else a.command)
            if not cmd.strip():
                die("usage: bus run [--label L] [--notify WHO] -- CMD")
            cwd = os.path.abspath(a.cwd) if a.cwd else os.getcwd()
            r = call({"op": "run", "me": me, "cmd": cmd, "cwd": cwd, "label": a.label, "notify": a.notify}, 5)
            if a.json:
                return out(r)
            run = r["run"]
            print("%s pid=%s log=%s" % (run["id"], run["pid"], run["log"]))
            return
        if a.cmd == "runs":
            r = call({"op": "runs"}, 5)
            if a.json:
                return out(r)
            for x in r["runs"]:
                st = "running" if x["code"] is None else "exit=%s" % x["code"]
                print("%s\t%s\t%s\t%s" % (x["id"], x["who"], st, x["label"] or x["cmd"]))
            return
        if a.cmd == "kill":
            r = call({"op": "kill", "id": a.id}, 5)
            print("ok" if r["ok"] else "ERROR: " + r["error"])
            sys.exit(0 if r["ok"] else 1)
    except OSError as e:
        # socket unreachable (daemon down, autostart off, or sandboxed): file fallback
        if a.cmd in ("read", "wait"):
            end = time.time() + (a.timeout if a.cmd == "wait" else 0)
            while True:
                ms = file_read(me, getattr(a, "peek", False))
                if ms or time.time() >= end:
                    break
                time.sleep(1)
            for x in ms:
                print(fmt(x))
            if not ms and a.cmd == "wait":
                print("(timeout, no messages)")
                sys.exit(2)
            return
        if a.cmd == "hist":
            for x in load_log()[-a.n:]:
                print(fmt(x))
            return
        die("daemon unreachable (%s); start it with `bus serve`" % e, 3)


if __name__ == "__main__":
    main()
