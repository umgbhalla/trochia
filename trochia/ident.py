"""Who is calling.

Two layers:
  1. Environment (cheap, spoofable): each agent exports documented variables into the shells its
     tools spawn. They give the client name and a session id.
  2. Process ancestry (verification): the daemon reads the peer pid/uid of every unix-socket
     connection and walks the parent chain to the nearest agent process. An agent cannot
     accidentally fake its parent chain. If env and ancestry disagree, ancestry wins.
"""
import os, socket, struct, subprocess, sys

AGENTS = ("claude", "codex", "opencode", "pi")

# client -> (marker vars, session-id vars). Sources (verified 2026-12, see README "Identity"):
#   Claude Code  CLAUDECODE=1, CLAUDE_CODE_SESSION_ID          code.claude.com/docs/en/env-vars
#   Codex CLI    CODEX_THREAD_ID, CODEX_SESSION_ID, CODEX_SANDBOX  codex-rs/protocol/src/shell_environment.rs
#   opencode     OPENCODE=1, OPENCODE_SESSION_ID                packages/core/src/tool/plugin/shell.ts
#   pi           PI_CODING_AGENT=true, PI_SESSION_ID            packages/coding-agent/docs/environment-variables.md
PROBES = {
    "claude": (("CLAUDECODE", "CLAUDE_CODE_SESSION_ID"), ("CLAUDE_CODE_SESSION_ID",)),
    "codex": (("CODEX_THREAD_ID", "CODEX_SESSION_ID", "CODEX_SANDBOX"), ("CODEX_THREAD_ID", "CODEX_SESSION_ID")),
    "opencode": (("OPENCODE", "OPENCODE_SESSION_ID"), ("OPENCODE_SESSION_ID",)),
    "pi": (("PI_CODING_AGENT", "PI_SESSION_ID"), ("PI_SESSION_ID",)),
}
# Agents whose one process serves many sessions (opencode server): bind names per (pid, session).
MULTI_SESSION = ("opencode", "codex")
INTERPRETERS = ("node", "nodejs", "bun", "deno", "python", "python3")


def env_candidates(env=None):
    """{client: session_id or None} for every agent whose variables are present.
    Nested agents inherit their parent's variables, so there can be more than one."""
    e = os.environ if env is None else env
    out = {}
    for name, (marks, sids) in PROBES.items():
        if any(e.get(k) for k in marks):
            out[name] = next((e[k] for k in sids if e.get(k)), None)
    return out


def detect_client(env=None):
    """(client, session) for this process: BUS_CLIENT/BUS_SESSION override, else env probes;
    if several agents' variables are present (nesting), the nearest agent ancestor decides."""
    e = os.environ if env is None else env
    cands = env_candidates(e)
    client = None
    if len(cands) == 1:
        client = next(iter(cands))
    elif cands:
        a = find_agent(os.getpid())
        client = a[0] if a and a[0] in cands else next((c for c in ("codex", "opencode", "pi", "claude") if c in cands))
    sid = cands.get(client) if client else None
    return e.get("BUS_CLIENT") or client, e.get("BUS_SESSION") or sid


# ---------------------------------------------------------------- peer credentials
SOL_LOCAL, LOCAL_PEERCRED, LOCAL_PEERPID = 0, 1, 2  # macOS <sys/un.h>


def peer_cred(sock):
    """(pid, uid) of the process at the other end of a connected AF_UNIX socket, or (None, None)."""
    try:
        if sys.platform.startswith("linux"):
            pid, uid, _gid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            return pid, uid
        if sys.platform == "darwin":
            pid = struct.unpack("i", sock.getsockopt(SOL_LOCAL, LOCAL_PEERPID, 4))[0]
            # struct xucred { u_int cr_version; uid_t cr_uid; short cr_ngroups; gid_t cr_groups[16]; }
            uid = struct.unpack_from("I", sock.getsockopt(SOL_LOCAL, LOCAL_PEERCRED, 76), 4)[0]
            return pid, uid
    except (OSError, struct.error, AttributeError):
        pass
    return None, None


# ---------------------------------------------------------------- process ancestry
def _proc_linux(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            st = f.read()
        ppid = int(st[st.rindex(")") + 2:].split()[1])
        with open("/proc/%d/comm" % pid) as f:
            comm = f.read().strip()
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            argv = [x.decode(errors="replace") for x in f.read().split(b"\0") if x]
        return ppid, comm, argv
    except (OSError, ValueError, IndexError):
        return None


def _ps(*args):
    try:
        return subprocess.run(["ps"] + list(args), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def process_table():
    """{pid: (ppid, comm)} for all processes (one ps call)."""
    t = {}
    for line in _ps("-axo", "pid=,ppid=,comm=").splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            t[int(parts[0])] = (int(parts[1]), parts[2].strip())
    return t


def ancestry(pid, limit=64):
    """[(pid, comm, argv-or-None)] from pid up to (not including) pid 1."""
    chain = []
    if os.path.isdir("/proc/self"):
        while pid and pid > 1 and len(chain) < limit:
            p = _proc_linux(pid)
            if not p:
                break
            chain.append((pid, p[1], p[2]))
            pid = p[0]
        return chain
    t = process_table()
    while pid and pid > 1 and pid in t and len(chain) < limit:
        ppid, comm = t[pid]
        chain.append((pid, comm, None))
        pid = ppid
    return chain


def _argv(pid):
    out = _ps("-o", "args=", "-p", str(pid)).strip()
    return out.split() if out else []


def classify(pid, comm, argv=None):
    """Agent name for one process, or None."""
    b = os.path.basename(comm or "").lower()
    if b in ("claude", "claude.exe"):
        return "claude"
    if b == "codex":
        return "codex"
    if b.startswith("opencode"):
        return "opencode"
    if b == "pi":
        return "pi"
    if b in INTERPRETERS or b.startswith(("python", "node")):
        argv = argv if argv is not None else _argv(pid)
        head = [os.path.basename(x).lower() for x in argv[:1]]
        if head and head[0] == "pi":  # pi sets process.title = "pi"
            return "pi"
        for x in argv[1:2]:
            if "pi-coding-agent" in x or os.path.basename(x) == "pi":
                return "pi"
            if "@anthropic-ai/claude-code" in x:
                return "claude"
            if "@openai/codex" in x:
                return "codex"
            if "opencode" in os.path.basename(x).lower():
                return "opencode"
    return None


def find_agent(pid, stop=None):
    """Walk up from pid. Returns (client, agent_pid, hit) where hit is a pid from `stop` met first
    (e.g. a bus run's process), or None if no agent/stop pid is an ancestor."""
    stop = stop or set()
    for p, comm, argv in ancestry(pid):
        if p in stop:
            return (None, p, True)
        c = classify(p, comm, argv)
        if c:
            return (c, p, False)
    return None


def agent_of(pid):
    """Agent name of one live process (used to detect pid reuse), or None."""
    if os.path.isdir("/proc/self"):
        p = _proc_linux(pid)
        return classify(pid, p[1], p[2]) if p else None
    comm = _ps("-o", "comm=", "-p", str(pid)).strip()
    return classify(pid, comm) if comm else None


def proc_start(pid):
    """Start time of a process as an opaque string (to tell a pid apart from a later reuse), or None.
    Linux: /proc/<pid>/stat field 22 (clock ticks since boot); elsewhere: `ps -o lstart=`."""
    if os.path.isdir("/proc/self"):
        try:
            with open("/proc/%d/stat" % pid) as f:
                st = f.read()
            return st[st.rindex(")") + 2:].split()[19]
        except (OSError, ValueError, IndexError):
            return None
    out = " ".join(_ps("-o", "lstart=", "-p", str(pid)).split())
    return out or None


def pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, TypeError):
        return False
