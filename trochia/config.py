"""Configuration: CLI flags > env (BUS_*) > repo file > user file > defaults.

Repo file:  <root>/.trochia.toml  (or <root>/.trochia.json)
User file:  $XDG_CONFIG_HOME/trochia/config.toml (default ~/.config/trochia/)
            (or config.json in the same directory)
Keys may sit at the top level or under a [bus] table.
"""
import json, os, subprocess

DEFAULT_KINDS = ["chat", "ask", "answer", "status", "goal", "verify", "claim",
                 "merge", "run-start", "run-exit", "done"]

DEFAULTS = {
    "root": None,                 # repo root (auto: main checkout shared by all worktrees)
    "state_dir": ".bus",          # runtime state, relative to root unless absolute
    "me": None,                   # identity override; unset = detected client (claude, codex, ...)
    "main_branch": "main",        # branch that `trochia merge` fast-forwards
    "branch_pattern": "{name}/work",  # per-agent branch merged by `trochia merge NAME`
    "kinds": list(DEFAULT_KINDS), # allowed message kinds; [] = allow any
    "autostart": True,            # start the daemon in the background when needed
    "run_log_retention": 50,      # keep the newest N run logs; 0 = keep all
    "merge_lock_timeout": 120,    # seconds `trochia merge` waits for the repo-wide lock
    "include_self": False,        # read/wait also return my own messages
    "allow_impersonation": False, # daemon: accept names bound to another live agent process
    "human_names": ["user"],      # names reserved for callers with no agent ancestor (humans)
    # terminal multiplexer integration (see trochia/mux.py; only Rex is supported today)
    "mux": "auto",                # auto | rex | none   (auto: rex when the caller runs in a Rex block)
    "mux_label": False,           # label verified agent panes "bus:<name>"
    "mux_host_daemon": False,     # autostart the daemon in a labeled mux window instead of hidden
    "mux_daemon_session": "",     # rex session for the daemon window: "" = caller's session, else a label
    "mux_tail": True,             # with a hosted daemon: split a `trochia tail` pane under it
    "run_mode": "background",     # background | mux   (`trochia run --rex` overrides per call)
    "run_window": "bus:runs",     # label of the mux window that collects visible runs
    "nudge": "off",               # off | optin | all: type a one-line notice into idle agent panes
    "nudge_kinds": ["ask", "goal", "answer", "verify", "run-exit"],
    "nudge_broadcast": False,     # messages to "all" also nudge
    "nudge_min_interval": 120,    # seconds between nudges per agent (doubles while ignored)
    "nudge_max_per_hour": 10,
    "nudge_settle_ms": 1500,      # agent state must be idle this long before a nudge
    "nudge_require_empty_prompt": True,  # skip unless the agent's input line is recognizably empty
    "nudge_skip_focused": False,  # skip the pane that is focused in the active window
    "nudge_template": "trochia: {n} new message(s) for {me} from {senders} [{kinds}]. Run: trochia read",
    # per client: regex that finds the input line in the pane, and regex it must match when empty
    "nudge_prompt_line": {"codex": "^\u203a", "claude": "^(\u276f|>)( |$)"},
    "nudge_empty_prompt": {"codex": "^\u203a\\s*(Ask Codex to do anything)?$", "claude": "^(\u276f|>)\\s*$"},
}

ENV = {k: "BUS_" + k.upper() for k in DEFAULTS}


def _scalar(v):
    v = v.strip()
    if v[:1] in ("'", '"'):
        q = v[0]
        end = v.find(q, 1)
        s = v[1:end if end > 0 else None]
        return s.replace('\\"', '"').replace("\\n", "\n") if q == '"' else s
    if v in ("true", "false"):
        return v == "true"
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        return v


def _strip_comment(line):
    q = None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in ("'", '"'):
            q = ch
        elif ch == "#":
            return line[:i]
    return line


def mini_toml(text):
    """Tiny TOML subset for Python < 3.11: key = string|int|bool|[array], [tables]."""
    out, cur = {}, None
    for raw in text.splitlines():
        line = _strip_comment(raw).strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = out.setdefault(line[1:-1].strip(), {})
            continue
        k, eq, v = line.partition("=")
        if not eq:
            continue
        k, v = k.strip().strip('"'), v.strip()
        if v.startswith("["):
            inner = v[1:v.rfind("]")]
            val = [_scalar(x) for x in _split_items(inner)]
        else:
            val = _scalar(v)
        (cur if cur is not None else out)[k] = val
    return out


def _split_items(s):
    items, buf, q = [], "", None
    for ch in s:
        if q:
            buf += ch
            if ch == q:
                q = None
        elif ch in ("'", '"'):
            q = ch; buf += ch
        elif ch == ",":
            if buf.strip():
                items.append(buf)
            buf = ""
        else:
            buf += ch
    if buf.strip():
        items.append(buf)
    return items


def load_file(path):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return {}
    if path.endswith(".json"):
        d = json.loads(data.decode())
    else:
        try:
            import tomllib  # Python 3.11+
            d = tomllib.loads(data.decode())
        except ImportError:
            d = mini_toml(data.decode())
    if isinstance(d.get("bus"), dict):
        d = {**{k: v for k, v in d.items() if k != "bus"}, **d["bus"]}
    return {k: v for k, v in d.items() if k in DEFAULTS}


def _first_file(directory, names):
    for n in names:
        p = os.path.join(directory, n)
        if os.path.exists(p):
            return p
    return None


def user_config_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "trochia")
    return _first_file(d, ["config.toml", "config.json"]) or os.path.join(d, "config.toml")


def repo_config_path(root):
    return _first_file(root, [".trochia.toml", ".trochia.json"])


def _coerce(key, val):
    default = DEFAULTS[key]
    if isinstance(val, str):
        if isinstance(default, bool):
            return val.strip().lower() in ("1", "true", "yes", "on")
        if isinstance(default, int):
            return int(val)
        if isinstance(default, list):
            return [x.strip() for x in val.split(",") if x.strip()]
        if isinstance(default, dict):
            return dict(default, **json.loads(val))
    if isinstance(default, dict) and isinstance(val, dict):
        return dict(default, **val)
    return val


def git_main_root(cwd=None):
    """Main checkout of the repo containing cwd (shared by all worktrees), or None."""
    cwd = cwd or os.getcwd()
    try:
        common = subprocess.check_output(["git", "-C", cwd, "rev-parse", "--git-common-dir"],
                                         text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    common = os.path.abspath(os.path.join(cwd, common))
    if os.path.basename(common) == ".git":
        return os.path.dirname(common)
    return common  # bare repo: state lives inside it


def resolve(cli=None):
    """Return the merged config dict plus derived paths."""
    cli = {k: v for k, v in (cli or {}).items() if v is not None}
    env = {k: _coerce(k, os.environ[e]) for k, e in ENV.items() if os.environ.get(e) not in (None, "")}
    upath = user_config_path()
    user = load_file(upath)
    root = cli.get("root") or env.get("root") or user.get("root") or git_main_root() or os.getcwd()
    root = os.path.abspath(os.path.expanduser(root))
    rpath = repo_config_path(root)
    repo = load_file(rpath) if rpath else {}
    cfg = dict(DEFAULTS)
    for layer in (user, repo, env, cli):
        for k, v in layer.items():
            cfg[k] = _coerce(k, v)
    cfg["root"] = root
    sd = os.path.expanduser(cfg["state_dir"])
    cfg["state"] = sd if os.path.isabs(sd) else os.path.join(root, sd)
    cfg["files"] = {"user": upath if os.path.exists(upath) else None, "repo": rpath}
    return cfg
