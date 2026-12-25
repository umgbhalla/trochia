"""Run the real interactive client and daemon in a disposable home directory."""
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import struct
import subprocess
import tempfile
import termios
import time
import unittest
from unittest.mock import patch

from trochia import board_build, cli, config, ident


class IdentityTests(unittest.TestCase):
    def test_shared_process_distinct_threads_and_legacy_session(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli, "C", None), patch.object(cli, "P", {}):
            cli.setup(config.resolve({"root": tmp, "state_dir": tmp}))
            with patch.object(ident, "peer_cred", return_value=(100, os.getuid())), \
                    patch.object(ident, "find_agent", return_value=("codex", 42, False)), \
                    patch.object(ident, "proc_start", return_value="start"), \
                    patch.object(ident, "pid_alive", return_value=True), \
                    patch.object(ident, "agent_of", return_value="codex"):
                writer = unittest.mock.Mock()
                bus = cli.Bus()
                req = {"client": "codex", "sid": "parent"}
                self.assertEqual(bus.identify(req, writer)["name"], "codex")
                bus.db.execute("UPDATE sessions SET key='codex:42'")
                bus.db.close()
                bus = cli.Bus()
                self.addCleanup(bus.db.close)
                self.assertEqual(bus.identify(dict(req, sid="worker"), writer)["name"], "codex-2")
                self.assertEqual(bus.identify(req, writer)["name"], "codex")
                self.assertEqual(len(bus.who()), 2)


@unittest.skipUnless(shutil.which("blood"), "Blood compiler unavailable")
class InteractiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.exe = str(Path(__file__).resolve().parents[1] / "bin" / "trochia")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("BUS_", "REX_", "XDG_"))}
        cache = Path(board_build.binary()).parents[2]
        self.env.update(HOME=str(self.home), BUS_MUX="none", XDG_CACHE_HOME=str(cache))
        self.root = self.home / "hub" / "example"
        self.root.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.cli("send", "all", "first message")
        self.addCleanup(self.cli, "stop")

    def cli(self, *args):
        return subprocess.check_output([self.exe, *args], env=self.env, text=True, cwd=self.root, timeout=10)

    def start(self, directory):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(directory)
            os.execve(self.exe, [self.exe], self.env)
        self.addCleanup(self.close)
        self.resize(80, 16)

    def resize(self, cols, rows):
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def close(self):
        if self.pid:
            try:
                os.kill(self.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            os.waitpid(self.pid, 0)
        os.close(self.fd)

    def expect(self, token, keys=b""):
        if keys:
            os.write(self.fd, keys)
        end = time.monotonic() + 6
        data = b""
        while time.monotonic() < end:
            if select.select([self.fd], [], [], .2)[0]:
                chunk = os.read(self.fd, 65536)
                if not chunk:
                    break
                data += chunk
                if token.encode() in data:
                    return data
        self.fail("Missing %r in %r" % (token, data[-1200:]))

    def test_home_picker_all_projects_and_send(self):
        self.start(self.home)
        self.expect("Choose a board")
        self.assertFalse((self.home / ".bus").exists())
        self.expect("first message", b"\r")
        self.expect("Choose a board", b"b")
        self.expect("live", b"\x1b[B\r")
        self.expect("recipient", b"c")
        self.expect("world", b"\x1b[200~hello\r\nworld\x1b[201~")
        self.expect("world", b"\x13")
        history = json.loads(self.cli("--json", "hist"))
        self.assertEqual(history["msgs"][-1]["body"], "hello\nworld")
        self.assertFalse((self.home / ".bus").exists())
        self.expect("\x1b[?1049l", b"q")
        self.assertEqual(os.waitpid(self.pid, 0)[1], 0)
        self.pid = None

    def test_nested_live_history_search_detail_and_resize(self):
        nested = self.root / "nested"
        nested.mkdir()
        self.start(nested)
        self.expect("first message")
        self.cli("send", "other", "second\nmessage")
        self.expect("second")
        self.expect("to all", b"\t")
        self.expect("all recipients", b"\x1b")
        self.expect("matches", b"/")
        self.expect("1 match", b"first")
        self.expect("scroll", b"\r\r")
        self.resize(22, 4)
        self.expect("Enlarge pane")
        self.resize(65, 12)
        self.expect("scroll")
        self.expect("\x1b[?1049l", b"\x03")
