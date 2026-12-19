"""Terminal multiplexer adapters: find the pane an agent runs in, label it, read its program
state, type a one-line notice into it, and host the daemon / shared runs in visible panes.

Only Rex (https://rex.sh, `rex` CLI) is implemented; NoneMux is the no-op used everywhere else.
Every call shells out to the CLI with a timeout and `--autostart=false` (never starts a server).
Agent state comes from OSC 7501 program status, which Claude Code and Codex emit; a pane that does
not report it is never nudged (fail closed).
"""
import json, os, re, shutil, subprocess
from datetime import datetime

# OSC 7501 app names reported by each client
CLIENT_APPS = {"claude": "claude-code", "codex": "codex"}
IDLE_STATES = ("idle", "done")


def parse_ts(s):
    """Epoch seconds of an RFC 3339 timestamp with any number of fraction digits, or None."""
    m = re.match(r"(.*T\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)?$", s or "")
    if not m:
        return None
    tz = (m.group(3) or "").replace("Z", "+00:00")
    try:
        return datetime.fromisoformat("%s.%s%s" % (m.group(1), (m.group(2) or "0")[:6].ljust(6, "0"), tz)).timestamp()
    except ValueError:
        return None


def short(pane_id):
    return (pane_id or "-").split(":")[-1][-8:]


class NoneMux:
    name = "none"
    bin = None

    def hint(self, env=None):
        return None

    def locate(self, hint, agent_pid, scan=False):
        return None

    def verify(self, pane, agent_pid):
        return False

    def status(self, pane, agent_pid=None, client=None):
        return {"state": "unknown"}

    def label(self, pane, text):
        return False


class RexMux(NoneMux):
    name = "rex"

    def __init__(self):
        self.bin = shutil.which("rex")

    def argv(self, *args, server=None):
        a = [self.bin, "--autostart=false"] + [str(x) for x in args]  # global flag before any "-- CMD"
        if server and server != os.environ.get("REX_SERVER"):
            a += ["-S", server]
        return a

    def call(self, *args, server=None, timeout=5, text=False):
        """Run one rex command. Returns parsed JSON (or stdout with text=True); None on failure."""
        if not self.bin:
            return None
        try:
            r = subprocess.run(self.argv(*args, server=server), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               stdin=subprocess.DEVNULL, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            return None
        if text:
            return r.stdout if r.returncode == 0 else None
        return loads(r.stdout)

    # ------------------------------------------------------------ identity
    def hint(self, env=None):
        e = os.environ if env is None else env
        b = e.get("REX_BLOCK")
        return {"mux": "rex", "id": b, "server": e.get("REX_SERVER")} if b else None

    def process(self, pane):
        return self.call("block", "call", "-b", pane["id"], "process", server=pane.get("server")) or {}

    def verify(self, pane, agent_pid):
        """Is agent_pid the program running in this block (its foreground, child or their ancestors)?"""
        if not pane or not pane.get("id") or not agent_pid:
            return False
        p = self.process(pane)
        pids = {(p.get(k) or {}).get("pid") for k in ("foreground", "child")}
        pids |= {(a or {}).get("pid") for a in p.get("ancestors") or []}
        return agent_pid in pids

    def locate(self, hint, agent_pid, scan=False):
        """The verified pane of agent_pid: the client's REX_BLOCK hint if it checks out, else (scan=True)
        every block of every session on the server."""
        if hint and hint.get("id"):
            pane = {"mux": "rex", "id": hint["id"], "server": hint.get("server")}
            if self.verify(pane, agent_pid):
                return pane
        if not scan:
            return None
        server = (hint or {}).get("server")
        for s in (self.call("ls", "--json", server=server) or {}).get("sessions") or []:
            blocks = (self.call("block", "ls", "-s", s["session_id"], "--json", server=server) or {}).get("blocks") or []
            for b in blocks:
                pane = {"mux": "rex", "id": b["block_id"], "server": server}
                if self.verify(pane, agent_pid):
                    return pane
        return None

    def label(self, pane, text):
        return self.call("block", "rename", pane["id"], text, server=pane.get("server"), text=True) is not None

    # ------------------------------------------------------------ state
    def status(self, pane, agent_pid=None, client=None):
        """{state, since, app}. state is the root OSC 7501 record's state (idle|done|working|blocked|error),
        "blocked" when any record (subagent/task) is blocked, "foreign" when the record belongs to another
        process or app, "unknown" when the pane reports nothing."""
        r = self.call("block", "call", "-b", pane["id"], "program_status", server=pane.get("server"))
        if r is None:
            return {"state": "unknown", "error": "unreachable"}
        recs = r.get("records") or []
        root = next((x for x in recs if not x.get("id")), None)
        if not root:
            return {"state": "unknown"}
        out = {"state": root.get("state") or "unknown", "since": parse_ts(root.get("updated_at")),
               "app": root.get("effective_app") or root.get("app"), "owner": (root.get("owner") or {}).get("pid")}
        if any(x.get("state") == "blocked" for x in recs):
            out["state"] = "blocked"
        elif agent_pid and out["owner"] != agent_pid:
            out["state"] = "foreign"
        elif client and out["app"] != CLIENT_APPS.get(client, client):
            out["state"] = "foreign"
        return out

    def capture(self, pane, unwrap=False):
        args = ["capture", "-b", pane["id"], "--trim"] + (["--unwrap"] if unwrap else [])
        return self.call(*args, server=pane.get("server"), text=True)

    def prompt_line(self, pane, line_re):
        """The last line of the pane's screen that matches line_re (the agent's input line), or None."""
        text = self.capture(pane)
        if text is None:
            return None
        for line in reversed([l.rstrip() for l in text.splitlines() if l.strip()][-40:]):
            if re.search(line_re, line):
                return line
        return None

    def focused(self, pane):
        """Is this block the focused block of its session's active window?"""
        v = self.call("window", "ls", "-s", pane["id"], "--json", server=pane.get("server")) or {}
        w = next((w for w in v.get("windows") or [] if w.get("window_id") == v.get("active_window_id")), None)
        return bool(w and w.get("focused_block_id") == pane["id"])

    # ------------------------------------------------------------ input
    def paste(self, pane, text):
        """Bracketed paste (when the program enabled it) of text into the block; no Enter."""
        args = json.dumps({"block_id": pane["id"], "event": {"type": "paste", "payload": {"text": text}}})
        return self.call("api", "call", "-s", pane["id"], "block.event", args, server=pane.get("server")) is not None

    def key(self, pane, key):
        return self.call("send-key", "-b", pane["id"], key, server=pane.get("server"), text=True) is not None

    # ------------------------------------------------------------ hosting
    def windows(self, session=None):
        return (self.call(*(["window", "ls", "--json"] + (["-s", session] if session else []))) or {}).get("windows") or []

    def window_by_label(self, label, session=None):
        return next((w for w in self.windows(session) if w.get("label") == label), None)

    def ensure_session(self, label):
        """Session id for a session label, created when missing; None for "" (caller's session)."""
        if not label:
            return None
        for s in (self.call("ls", "--json") or {}).get("sessions") or []:
            if label in (s.get("label"), s.get("session_id")):
                return s["session_id"]
        r = self.call("new", label, "--json")
        return (r or {}).get("session_id") or label

    def run(self, argv, cwd=None, env=None, label=None, keep_open=False, session=None, window=None,
            split=None, anchor=None, ratio=None, direct=False):
        """Start argv in a new block (new window unless window/anchor given). Returns the creation JSON."""
        a = ["run", "--json", "--focus=false"]
        for k, v in (("-c", cwd), ("--label", label), ("-s", session), ("-w", window), ("--split", split),
                     ("-b", anchor), ("--ratio", ratio)):
            if v:
                a += [k, v]
        for k, v in (env or {}).items():
            a += ["--env", "%s=%s" % (k, v)]
        if keep_open:
            a.append("--keep-open")
        if direct:
            a.append("--shell=none")
        return self.call(*(a + ["--"] + list(argv)), timeout=15)

    def rename_window(self, window_id, label):
        return self.call("window", "rename", window_id, label, text=True) is not None

    def close_window(self, window_id):
        return self.call("window", "close", window_id, text=True) is not None

    def child_pid(self, pane):
        return (self.process(pane).get("child") or {}).get("pid")

    def wait_argv(self, pane):
        return self.argv("wait", pane["id"], "--json", server=pane.get("server"))

    def events_argv(self):
        return self.argv("events", "--all", "--json")


def loads(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        return json.loads(s)
    except ValueError:
        try:
            return json.loads(s.splitlines()[0])
        except ValueError:
            return None


NONE = NoneMux()
_REX = None


def rex():
    global _REX
    if _REX is None:
        _REX = RexMux()
    return _REX


def select(cfg, hint=None):
    """Adapter for a pane hint (daemon side) or for this process (client side)."""
    m = (cfg.get("mux") or "auto").lower()
    if m == "none":
        return NONE
    r = rex()
    if not r.bin:
        return NONE
    if m == "rex" or (hint or {}).get("mux") == "rex" or (hint is None and os.environ.get("REX_BLOCK")):
        return r
    return NONE
