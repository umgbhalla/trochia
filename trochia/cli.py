"""trochia (bus): tiny local chat + shared background shell for coding agents, over a unix socket.

Runtime state lives in <root>/.bus/ (git-ignored):
  bus.sock        daemon socket (newline-delimited JSON request/response)
  log.jsonl       append-only message log (source of truth)
  cursors/<who>   last message id read by <who>
  claims.json     path -> owner
  runs/<id>.log   output of shared background runs
  spool/*.json    fallback inbox when a client cannot reach the socket
  merge.lock/     repo-wide lock held by `bus merge`
  sessions.json   identity registry: agent process -> name
  daemon.log      output of an auto-started daemon

Message: {id, ts, from, to, kind, body, ref?, client?, sid?, agent_pid?, verified?, flag?};
to = agent name or "all". `from` is decided by the daemon from the caller's process ancestry
(see trochia/ident.py), not taken from the request.
"""
import argparse, asyncio, glob, hashlib, json, os, signal, socket, subprocess, sys, time, uuid

from trochia import __version__, DISPLAY_NAME, ident
from trochia.config import DEFAULTS, ENV, resolve

C = None  # resolved config
P = {}    # derived paths


def setup(cfg):
    global C
    C = cfg
    st = cfg["state"]
    P.update(state=st, log=os.path.join(st, "log.jsonl"), cur=os.path.join(st, "cursors"),
             runs=os.path.join(st, "runs"), spool=os.path.join(st, "spool"),
             claims=os.path.join(st, "claims.json"), lock=os.path.join(st, "merge.lock"),
             dlog=os.path.join(st, "daemon.log"), sessions=os.path.join(st, "sessions.json"))
    sock = os.path.join(st, "bus.sock")
    if len(sock.encode()) > 100:  # AF_UNIX path limit (~104 on macOS)
        d = "/tmp/trochia-%d" % os.getuid()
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


def for_me(m, who, include_self=False):
    return (include_self or m.get("from") != who) and m.get("to") in (who, "all")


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
IDENT_OPS = ("send", "read", "wait", "claim", "release", "run", "stop", "whoami")


class Reject(Exception):
    pass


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
        try:
            with open(P["sessions"]) as f:
                self.sessions = json.load(f)  # key "client:agent_pid[:sid]" -> entry
        except (OSError, ValueError):
            self.sessions = {}
        self.humans = {}  # name -> entry, for callers with no agent ancestor
        self.prune()

    # ------------------------------------------------------------ identity
    def save_sessions(self):
        tmp = P["sessions"] + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.sessions, f, indent=1)
        os.replace(tmp, P["sessions"])

    def live(self, e):
        """Is the agent process behind a registry entry still the same kind of agent?"""
        pid = e.get("agent_pid")
        if not pid or not ident.pid_alive(pid):
            return False
        return ident.agent_of(pid) == e.get("client")

    def prune(self):
        dead = [k for k, e in self.sessions.items() if not self.live(e)]
        for k in dead:
            del self.sessions[k]
        cutoff = time.time() - 86400
        for n in [n for n, e in self.humans.items() if e["t"] < cutoff]:
            del self.humans[n]
        if dead:
            self.save_sessions()
        return dead

    def holder(self, name, key):
        """Who else holds `name`: a live agent entry other than `key`, or a human (key None)."""
        for k, e in list(self.sessions.items()):
            if e["name"] == name and k != key:
                if self.live(e):
                    return e
                del self.sessions[k]
        if key is not None and (name in self.humans or name in (C.get("human_names") or [])):
            return {"client": "human", "agent_pid": None}
        return None

    def identify(self, req, writer):
        """Decide who is calling from peer credentials + process ancestry; the request's
        me/client/sid are only hints. Raises Reject."""
        want = (req.get("me") or "").strip() or None
        hint, hint_sid = req.get("client"), req.get("sid")
        cands = req.get("env") or {}
        cwd = req.get("cwd")
        allow = bool(C.get("allow_impersonation"))
        if want == "bus":
            raise Reject("name 'bus' is reserved for the daemon")
        sock = writer.get_extra_info("socket")
        pid, uid = ident.peer_cred(sock) if sock is not None else (None, None)
        if uid is not None and uid != os.getuid():
            raise Reject("peer uid %s is not the daemon's uid %s" % (uid, os.getuid()))
        if pid is None:  # no peer credentials on this platform: trust the request, mark unverified
            return {"name": want or hint or "user", "client": hint, "sid": hint_sid,
                    "agent_pid": None, "verified": False}
        runs = {r["pid"]: r for r in self.runs.values() if r["code"] is None}
        hit = ident.find_agent(pid, stop=set(runs))
        default, flag = None, None
        if hit and hit[2]:  # a `bus run` child acts for the run's owner
            r = runs[hit[1]]
            client, apid, sid, default = r.get("client"), r.get("agent_pid"), r.get("sid"), r["who"]
        elif hit:
            client, apid = hit[0], hit[1]
            sid = cands.get(client)
            if hint == client and hint_sid:
                sid = hint_sid
            if (cands or hint) and client not in cands and hint != client:
                flag = "env says %s, process is %s" % (hint or ",".join(sorted(cands)), client)
        else:
            client, apid, sid = None, None, None
            if cands or hint:
                flag = "env says %s, no agent process found" % (hint or ",".join(sorted(cands)))
        t = now()
        if not client:  # a human's shell (or an unrecognized program)
            name = want or default or (C.get("human_names") or ["user"])[0]
            h = self.holder(name, None)
            if h and not allow:
                raise Reject("name %r belongs to %s pid %s" % (name, h["client"], h["agent_pid"]))
            e = self.humans.setdefault(name, {"name": name, "client": "human", "sid": None, "agent_pid": None,
                                              "first_seen": t})
            e.update(last_seen=t, t=time.time(), cwd=cwd or e.get("cwd"), peer_pid=pid)
            return {"name": name, "client": None, "sid": None, "agent_pid": None, "verified": True, "flag": flag}
        key = "%s:%s" % (client, apid) + (":%s" % sid if client in ident.MULTI_SESSION and sid else "")
        ent = self.sessions.get(key)
        if want:
            h = self.holder(want, key)
            if h and not allow:
                if h["client"] == "human":
                    raise Reject("name %r is reserved for humans (no agent process)" % want)
                raise Reject("name %r belongs to %s pid %s" % (want, h["client"], h["agent_pid"]))
            name = want
        elif ent:
            name = ent["name"]
        elif default:
            name = default
        else:
            name, n = client, 1
            while self.holder(name, key):
                n += 1
                name = "%s-%d" % (client, n)
        ent = ent or {"first_seen": t}
        ent.update(name=name, client=client, sid=sid, agent_pid=apid, cwd=cwd or ent.get("cwd"), last_seen=t)
        self.sessions[key] = ent
        self.save_sessions()
        return {"name": name, "client": client, "sid": sid, "agent_pid": apid, "verified": True, "flag": flag}

    def who(self):
        self.prune()
        rows = [dict(e, live=True) for e in self.sessions.values()]
        rows += [dict(e, live=True) for e in self.humans.values()]
        return sorted(rows, key=lambda e: e["first_seen"])

    async def post(self, frm, to, kind, body, ref=None, meta=None):
        m = {"id": self.next_id, "ts": now(), "from": frm or "user", "to": to or "all",
             "kind": kind or "chat", "body": body}
        if ref is not None:
            m["ref"] = ref
        for k in ("client", "sid", "agent_pid", "verified", "flag"):
            v = (meta or {}).get(k)
            if v is not None and v != "":
                m[k] = v
        self.next_id += 1
        self.msgs.append(m)
        with open(P["log"], "a") as f:
            f.write(json.dumps(m) + "\n")
        async with self.cond:
            self.cond.notify_all()
        for q in list(self.subs):
            q.put_nowait(m)
        return m

    def unread(self, who, include_self=False):
        c = get_cursor(who)
        return [m for m in self.msgs if m["id"] > c and for_me(m, who, include_self)]

    def save_claims(self):
        tmp = P["claims"] + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.claims, f, indent=1)
        os.replace(tmp, P["claims"])

    async def run(self, me, cmd, cwd, label, notify):
        who = me["name"]
        prune_runs()
        rid = "r" + uuid.uuid4().hex[:6]
        logp = os.path.join(P["runs"], rid + ".log")
        lf = open(logp, "wb")
        env = dict(os.environ, BUS_ME=who or "user", BUS_ROOT=C["root"], BUS_STATE_DIR=P["state"])
        proc = await asyncio.create_subprocess_shell(
            cmd, cwd=cwd or C["root"], stdout=lf, stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.DEVNULL, start_new_session=True, env=env)
        self.runs[rid] = {"id": rid, "who": who, "cmd": cmd, "label": label, "cwd": cwd or C["root"],
                          "pid": proc.pid, "start": now(), "code": None, "log": logp,
                          "client": me.get("client"), "sid": me.get("sid"), "agent_pid": me.get("agent_pid")}
        await self.post(who, "all", "run-start", "[%s] %s" % (rid, label or cmd), ref=rid, meta=me)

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
        me, who = None, None
        if op in IDENT_OPS:
            try:
                me = self.identify(req, writer)
            except Reject as e:
                return {"ok": False, "error": str(e)}
            who = me["name"]
        inc = bool(req.get("self"))
        if op == "ping":
            return {"ok": True, "version": __version__, "pid": os.getpid(), "next_id": self.next_id,
                    "runs": len(self.runs), "root": C["root"], "state": P["state"], "sock": P["sock"]}
        if op == "whoami":
            return {"ok": True, "me": me}
        if op == "who":
            return {"ok": True, "sessions": self.who()}
        if op == "send":
            m = await self.post(who, req.get("to"), req.get("kind"), req.get("body", ""), req.get("ref"), meta=me)
            return {"ok": True, "msg": m, "me": me}
        if op == "read":
            ms = self.unread(who, inc)
            if ms and not req.get("peek"):
                set_cursor(who, ms[-1]["id"])
            return {"ok": True, "msgs": ms, "me": me}
        if op == "wait":
            deadline = time.time() + float(req.get("timeout", 300))
            kinds = req.get("kinds")
            while True:
                ms = self.unread(who, inc)
                hit = [m for m in ms if m["kind"] in kinds] if kinds else ms
                if hit:
                    set_cursor(who, ms[-1]["id"])
                    return {"ok": True, "msgs": ms, "me": me}
                left = deadline - time.time()
                if left <= 0:
                    return {"ok": True, "msgs": [], "timeout": True, "me": me}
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
            await self.post(who, "all", "claim", "claimed " + p, meta=me)
            return {"ok": True}
        if op == "release":
            p = req["path"]
            if self.claims.get(p) == who or req.get("force"):
                self.claims.pop(p, None)
                self.save_claims()
                await self.post(who, "all", "claim", "released " + p, meta=me)
                return {"ok": True}
            return {"ok": False, "error": "%s not held by %s" % (p, who)}
        if op == "claims":
            return {"ok": True, "claims": self.claims}
        if op == "run":
            r = await self.run(me, req["cmd"], req.get("cwd"), req.get("label"), req.get("notify"))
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
                    meta = {"client": r.get("client"), "sid": r.get("sid"), "verified": False}
                    await self.post(r.get("from"), r.get("to"), r.get("kind"), r.get("body", ""), r.get("ref"), meta)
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
            "from trochia.cli import main; main()" % pkg_parent)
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


def hints():
    """Identity hints sent with every request; the daemon verifies them."""
    client, sid = ident.detect_client()
    try:
        cwd = os.getcwd()
    except OSError:
        cwd = None
    return {"me": C.get("me"), "client": client, "sid": sid, "env": ident.env_candidates(), "cwd": cwd}


def my_name():
    """Best local guess of my name (file fallback when the daemon is unreachable)."""
    return C.get("me") or ident.detect_client()[0] or (C.get("human_names") or ["user"])[0]


def call(req, timeout=None):
    if req.get("op") in IDENT_OPS:
        req = dict(hints(), **req)
    autostart()
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(timeout)
    s.connect(P["sock"])
    s.sendall((json.dumps(req) + "\n").encode())
    f = s.makefile()
    line = f.readline()
    s.close()
    return json.loads(line) if line else {"ok": False, "error": "no response"}


def label(m):
    """name(client:sid8), plus '?' when the sender was not verified and '!' when its env lied."""
    frm = m.get("from", "?")
    client = m.get("client")
    tag = ":".join(x for x in (client if client and client != frm else None, (m.get("sid") or "")[:8] or None) if x)
    out = frm + ("(%s)" % tag if tag else "")
    if m.get("verified") is False:
        out += "?"
    if m.get("flag"):
        out += "!"
    return out


def fmt(m, color=True):
    frm = m.get("from", "?")
    c = "90" if frm == "bus" else str(31 + int(hashlib.md5(frm.encode()).hexdigest(), 16) % 6)
    head = "#%s %s %s->%s [%s]" % (m["id"], m["ts"][11:], label(m), m["to"], m.get("kind"))
    if color and sys.stdout.isatty() and not os.environ.get("NO_COLOR"):
        head = "\033[%sm%s\033[0m" % (c, head)
    return "%s %s" % (head, m.get("body", ""))


def spool_send(to, kind, body):
    ensure_dirs()
    client, sid = ident.detect_client()
    p = os.path.join(P["spool"], "%.6f-%s.json" % (time.time(), uuid.uuid4().hex[:4]))
    with open(p + ".tmp", "w") as f:
        json.dump({"from": my_name(), "to": to, "kind": kind, "body": body, "client": client, "sid": sid}, f)
    os.replace(p + ".tmp", p)


def file_read(me, peek=False, include_self=False):
    c = get_cursor(me)
    ms = [m for m in load_log() if m["id"] > c and for_me(m, me, include_self)]
    if ms and not peek:
        set_cursor(me, ms[-1]["id"])
    return ms


def send(to, kind, body, ref=None, quiet=False):
    """Post a message; spool it if the daemon is unreachable."""
    try:
        r = call({"op": "send", "to": to, "kind": kind, "body": body, "ref": ref}, 5)
    except OSError as e:
        spool_send(to, kind, body)
        if not quiet:
            print("(spooled: socket unavailable: %s)" % e)
        return None
    if not r.get("ok"):
        die(r.get("error", "rejected"))
    if not quiet:
        print(fmt(r["msg"]))
    return r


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
        send("all", "merge", "merging %s: %s" % (branch, what), quiet=True)
        try:
            print(git("rebase", main))
        except RuntimeError as e:
            send("all", "merge", "merge of %s stopped: rebase on %s conflicted" % (branch, main), quiet=True)
            die("%s\nresolve (git rebase --continue / --abort) and rerun `bus merge %s`" % (e, name))
        try:
            print(git("merge", "--ff-only", branch, cwd=root))
        except RuntimeError as e:
            send("all", "merge", "merge of %s into %s failed (not fast-forward?)" % (branch, main), quiet=True)
            die(str(e))
        sha = git("rev-parse", "--short", "HEAD", cwd=root)
        send("all", "merge", "merged %s -> %s @ %s: %s. Others: git rebase %s" % (branch, main, sha, what, main), quiet=True)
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
CONFIG_TEMPLATE = '''# trochia repo config. Precedence: CLI flags > BUS_* env > this file > ~/.config/trochia/config.toml
# Every key is optional; the values below are the defaults.

# state_dir = ".bus"               # runtime state (socket, log, runs); relative to the repo root
# me = "reviewer"                  # identity override (unset: detected client name, e.g. claude, codex-2)
#                                  # (a repo-wide `me` applies to every agent here; prefer BUS_ME per agent)
# include_self = false             # read/wait also return my own messages
# allow_impersonation = false      # daemon accepts names bound to another live agent process
# human_names = ["user"]           # names reserved for callers with no agent process (humans)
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
        name = ".trochia.json" if a.config == "json" else ".trochia.toml"
        p = os.path.join(root, name)
        if os.path.exists(p):
            done.append(p + " exists, left alone")
        else:
            with open(p, "w") as f:
                if name.endswith(".json"):
                    json.dump({k: v for k, v in DEFAULTS.items() if k not in ("root", "me")}, f, indent=2)
                    f.write("\n")
                else:
                    f.write(CONFIG_TEMPLATE)
            done.append("wrote " + p)
    for d in done:
        print("bus init: " + d)
    print("next: bus send all -k status 'hello'; bus who; bus wait   (identity is automatic; BUS_ME renames)")


# ---------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(prog="bus", description="%s: local chat + shared background shell for coding agents." % DISPLAY_NAME)
    ap.add_argument("--me", help="rename yourself (env BUS_ME, config me); default: detected client, e.g. claude, codex-2")
    ap.add_argument("--root", help="repo root (env BUS_ROOT; default: main git checkout)")
    ap.add_argument("--state-dir", help="state dir (env BUS_STATE_DIR; default .bus)")
    ap.add_argument("--no-autostart", action="store_true", help="never start the daemon implicitly")
    ap.add_argument("--json", action="store_true", help="raw JSON output where supported")
    ap.add_argument("-V", "--version", action="version", version="%s %s" % (DISPLAY_NAME, __version__))
    sp = ap.add_subparsers(dest="cmd", metavar="COMMAND")
    sp.required = True
    sp.add_parser("serve", help="run the daemon in the foreground")
    sp.add_parser("stop", help="stop the daemon")
    sp.add_parser("ping", help="daemon status")
    sp.add_parser("config", help="show the resolved configuration")
    i = sp.add_parser("init", help="create the state dir, git-ignore it, optionally write a config file")
    i.add_argument("--config", nargs="?", const="toml", choices=["toml", "json"], help="also write .trochia.toml (or .trochia.json)")
    s = sp.add_parser("send", help="post a message: bus send TO [-k KIND] TEXT... ('-' = stdin)")
    s.add_argument("to"); s.add_argument("body", nargs="*")
    s.add_argument("-k", "--kind", default="chat"); s.add_argument("--ref")
    r = sp.add_parser("read", help="unread messages for me; advances my cursor")
    r.add_argument("--peek", action="store_true")
    r.add_argument("--self", action="store_true", help="include my own messages (skipped by default)")
    w = sp.add_parser("wait", help="block until a message for me arrives (exit 2 on timeout)")
    w.add_argument("-t", "--timeout", type=float, default=300); w.add_argument("-k", "--kinds", nargs="*")
    w.add_argument("--self", action="store_true", help="include my own messages (skipped by default)")
    sp.add_parser("who", aliases=["ls"], help="list live agents (name, client, session, pid, cwd)")
    sp.add_parser("whoami", help="show the identity the daemon assigns to this shell")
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
    if a.cmd == "ls":
        a.cmd = "who"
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
        print(json.dumps(call({"op": "stop"}, 5)))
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
            r = send(a.to, a.kind, body, a.ref, quiet=a.json)
            if a.json:
                out(r)
            return
        if a.cmd in ("read", "wait"):
            req = {"op": a.cmd, "self": bool(a.self or cfg.get("include_self"))}
            if a.cmd == "read":
                req["peek"] = a.peek
            else:
                req["timeout"] = a.timeout
                req["kinds"] = a.kinds
            r = call(req, None)
            if a.json:
                return out(r)
            if not r.get("ok"):
                die(r.get("error", "rejected"))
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
        if a.cmd == "whoami":
            r = call({"op": "whoami"}, 10)
            if a.json or not r.get("ok"):
                print(json.dumps(r, indent=1))
                sys.exit(0 if r.get("ok") else 1)
            m = r["me"]
            print("%s client=%s session=%s agent_pid=%s verified=%s%s" % (
                m["name"], m.get("client") or "human", m.get("sid") or "-", m.get("agent_pid") or "-",
                m.get("verified"), (" flag=" + m["flag"]) if m.get("flag") else ""))
            return
        if a.cmd == "who":
            r = call({"op": "who"}, 10)
            if a.json:
                return out(r)
            rows = [("NAME", "CLIENT", "SESSION", "PID", "FIRST", "LAST", "CWD")]
            for e in r["sessions"]:
                rows.append((e["name"], e.get("client") or "-", (e.get("sid") or "-")[:8], str(e.get("agent_pid") or "-"),
                             e["first_seen"][11:], e["last_seen"][11:], e.get("cwd") or "-"))
            w = [max(len(x[i]) for x in rows) for i in range(6)]
            for x in rows:
                print("  ".join(x[i].ljust(w[i]) for i in range(6)) + "  " + x[6])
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
            r = call({"op": a.cmd, "path": a.path, "force": a.force}, 5)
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
            r = call({"op": "run", "cmd": cmd, "cwd": cwd, "label": a.label, "notify": a.notify}, 10)
            if a.json:
                return out(r)
            if not r.get("ok"):
                die(r.get("error", "rejected"))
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
                ms = file_read(my_name(), getattr(a, "peek", False), bool(a.self or cfg.get("include_self")))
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
