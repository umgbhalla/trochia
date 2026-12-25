"""Find local boards without creating runtime state.

Call discover(config.resolve(), explicit=True) when root/state was explicitly
selected. Call remember(cfg) after a board has actually been opened.
"""
import json
import os
import tempfile

from .config import git_main_root

_LIMIT = 50


def _path(path):
    return os.path.abspath(os.path.expanduser(path))


def _entry(root, state):
    root, state = _path(root), _path(state)
    return {"root": root, "state": state, "label": os.path.basename(root.rstrip(os.sep)) or root}


def _registry():
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "trochia", "boards.json")


def _recent():
    try:
        with open(_registry(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    result = []
    for item in data[:_LIMIT]:
        if (isinstance(item, dict) and isinstance(item.get("root"), str)
                and isinstance(item.get("state"), str) and os.path.isabs(item["root"])
                and os.path.isabs(item["state"])):
            result.append(_entry(item["root"], item["state"]))
    return result


def remember(cfg):
    """Record a recently opened board, retaining at most 50 path pairs."""
    entry = _entry(cfg["root"], cfg["state"])
    entries = [entry] + [x for x in _recent() if (x["root"], x["state"]) != (entry["root"], entry["state"])]
    path = _registry()
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".boards-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(entries[:_LIMIT], f)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _exists(state):
    return os.path.isfile(os.path.join(state, "bus.db"))


def _context(cfg, explicit):
    """Return the selected board, or None when browsing is needed."""
    cwd = _path(os.getcwd())
    root, state = _path(cfg["root"]), _path(cfg["state"])
    if explicit:
        return _entry(root, state)
    home = _path(os.path.expanduser("~"))
    if os.path.realpath(cwd) == os.path.realpath(home):
        return None
    git_root = git_main_root(cwd)
    if git_root:
        git_root = _path(git_root)
        if os.path.realpath(root) == os.path.realpath(git_root):
            return _entry(root, state)
        return _entry(git_root, os.path.join(git_root, ".bus"))
    current = cwd
    while os.path.realpath(current) != os.path.realpath(home):
        candidate = os.path.join(current, ".bus")
        if _exists(candidate):
            return _entry(current, candidate)
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return None


def is_picker(cfg, explicit=False):
    """Whether the caller must display a picker, even for one or zero results."""
    return _context(cfg, explicit) is None


def discover(cfg, explicit=False):
    """Return the selected board or nearby candidates; never write state."""
    selected = _context(cfg, explicit)
    return [selected] if selected is not None else nearby()


def nearby():
    """List recent and nearby existing boards regardless of the current Git repo."""
    cwd = _path(os.getcwd())
    home = _path(os.path.expanduser("~"))
    result, seen = [], set()

    def add(item):
        key = (item["root"], item["state"])
        if key not in seen and _exists(item["state"]):
            seen.add(key)
            result.append(item)

    for item in _recent():
        add(item)
    # Scan just each listed directory and its immediate non-symlink children.
    for base in dict.fromkeys((cwd, home, os.path.join(home, "hub"))):
        add(_entry(base, os.path.join(base, ".bus")))
        try:
            with os.scandir(base) as children:
                for child in children:
                    if child.is_dir(follow_symlinks=False):
                        add(_entry(child.path, os.path.join(child.path, ".bus")))
        except OSError:
            pass
    return result
