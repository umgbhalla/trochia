"""Connect the Blood board to local history and the existing verified send path."""
import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import time

from . import board_build, boards, cli, config, store
from .terminal import Terminal


def _path(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def _message(m, source=0, label=""):
    # Keep the original sender for replies. Aggregate views are read-only.
    name = m["from"]
    return dict(id=m["id"] * 65536 + source, sender=label + name, to=m["to"],
                kind=m["kind"], time=m["ts"][11:16], body=m["body"],
                mark="!" if m.get("flag") else "?" if m.get("verified") is False else "")


class Reader:
    """Read without changing anyone's inbox cursor, including while offline."""

    def __init__(self, entry):
        self.entry = entry
        self.db = None
        self.last = None
        self.messages = []

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None

    def poll(self):
        try:
            if self.db is None:
                self.db = store.open_ro(os.path.join(self.entry["state"], "bus.db"))
                if self.db is None:
                    return False
                self.db.execute("PRAGMA busy_timeout=100")
            latest = store.last_id(self.db)
            if self.last == latest:
                return False
            self.messages = store.hist(self.db, 300)
            self.last = latest
            return True
        except sqlite3.Error:
            self.close()
            return False


class Board:
    def __init__(self, cfg, explicit, aggregate=False, overrides=None):
        self.overrides = overrides or {}
        self.readers = []
        self.options = []
        self.current = None
        self.label = ""
        self.status = ""
        self.notice = ""
        self.launch = "picker"
        picker = boards.is_picker(cfg, explicit)
        candidates = boards.discover(cfg, explicit)
        if not picker:
            candidates += [x for x in boards.nearby() if x["state"] != candidates[0]["state"]]
        self.options = candidates
        if aggregate and candidates:
            self.open(0)
        elif not picker:
            self.open(1)

    def close(self):
        for reader in self.readers:
            reader.close()
        self.readers.clear()

    def choices(self):
        return (["All boards  ·  read only"] if self.options else []) + [
            "%s   %s" % (entry["label"], _path(entry["root"])) for entry in self.options
        ]

    def open(self, index):
        self.close()
        self.launch = "open"
        self.current = self.options[index - 1] if index else None
        self.notice = ""
        if self.current is None:
            self.readers = [Reader(entry) for entry in self.options]
            self.label = "All boards"
        else:
            entry = self.current
            self.label = entry["label"]
            cfg = config.resolve(dict(self.overrides, root=entry["root"], state_dir=entry["state"]))
            cli.setup(cfg)
            cli.autostart()
            self.readers = [Reader(entry)]
            with contextlib.suppress(OSError):
                boards.remember(entry)
        self.poll()

    def poll(self):
        changed = False
        for reader in self.readers:
            changed |= reader.poll()
        old = self.status
        if self.current:
            self.status = ("live" if os.path.exists(cli.P["sock"]) else "offline") + " · all recipients"
        elif self.readers:
            self.status = "%d projects · read only" % len(self.readers)
        return changed or old != self.status

    def history(self):
        if self.current:
            return [_message(m) for m in self.readers[0].messages]
        items = [(m["ts"], i, m["id"], m) for i, r in enumerate(self.readers) for m in r.messages]
        return [_message(m, i + 1, self.readers[i].entry["label"] + " / ")
                for _, i, _, m in sorted(items)[-300:]]

    def send(self, reply):
        if not self.current:
            return "Choose a project before sending."
        target, body = reply["target"], reply["body"]
        if not target or any(c.isspace() or not c.isprintable() for c in target):
            return "Enter a recipient without spaces."
        if not body.strip():
            return "Write a message first."
        if cli.C["kinds"] and reply["kind"] not in cli.C["kinds"]:
            return "This board does not allow that message kind."
        try:
            result = cli.call(dict(op="send", to=target, body=body, kind=reply["kind"]), 3)
        except (OSError, ValueError) as exc:
            return "Send unconfirmed. Check history before retrying. %s" % exc
        if not result.get("ok"):
            return result.get("error", "Send failed")
        self.poll()
        return ""


def exchange(process, **event):
    process.stdin.write(json.dumps(event, ensure_ascii=False) + "\n")
    process.stdin.flush()
    line = process.stdout.readline()
    if not line:
        raise RuntimeError("Blood board exited unexpectedly")
    return json.loads(line)


def interact(board, process, term):
    key, text = board.launch, ""
    size = term.size()
    deadline = 0
    while True:
        if key:
            reply = exchange(process, key=key, text=text, cols=size[0], rows=size[1],
                             label=board.label, status=board.status, notice=board.notice, read_only=not board.current,
                             boards=board.choices(), messages=board.history() if key in ("open", "refresh", "sent") else [])
            action = reply["action"]
            if action == "quit":
                return
            if action == "switch":
                board.open(reply["index"])
                key, text = "open", ""
                continue
            if action == "send":
                board.notice = board.send(reply)
                key, text = ("redraw" if board.notice else "sent"), ""
                continue
            term.draw(reply["frame"])
        key, text = "", ""
        if time.monotonic() >= deadline:
            deadline = time.monotonic() + 0.5
            if board.poll():
                key = "refresh"
                continue
        if term.size() != size:
            size = term.size()
            key = "redraw"
            continue
        event = term.read(0.15)
        if event:
            board.notice = ""
            key, text = event
            text = text.replace("\r\n", "\n").replace("\r", "\n")


def launch(cfg, explicit=False, aggregate=False, overrides=None):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        cli.die("board needs a terminal. Use 'trochia hist' or 'trochia tail' for pipes.")
    try:
        executable = board_build.binary()
        with contextlib.closing(Board(cfg, explicit, aggregate, overrides)) as board:
            with subprocess.Popen([executable], text=True, encoding="utf-8", stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) as process, Terminal() as term:
                interact(board, process, term)
    except (OSError, RuntimeError, ValueError) as exc:
        cli.die(str(exc))
