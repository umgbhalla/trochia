import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from trochia import boards


class BoardsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.old = os.getcwd()
        self.addCleanup(os.chdir, self.old)
        os.chdir(self.home)
        self.env = patch.dict(os.environ, {"HOME": self.home, "XDG_STATE_HOME": os.path.join(self.home, "private")})
        self.env.start()
        self.addCleanup(self.env.stop)

    def cfg(self, root=None, state=None):
        root = root or self.home
        return {"root": root, "state": state or os.path.join(root, ".bus")}

    def board(self, root):
        state = os.path.join(root, ".bus")
        os.makedirs(state, exist_ok=True)
        with open(os.path.join(state, "bus.db"), "w"):
            pass
        return state

    def test_home_picker_and_registry_are_read_only(self):
        root = os.path.join(self.home, "hub", "project")
        self.board(root)
        self.assertEqual([x["root"] for x in boards.discover(self.cfg())], [root])
        self.assertFalse(os.path.exists(boards._registry()))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".bus")))

    def test_nested_existing_board_and_explicit_override(self):
        root = os.path.join(self.home, "project")
        state = self.board(root)
        nested = os.path.join(root, "a", "b")
        os.makedirs(nested)
        os.chdir(nested)
        self.assertEqual(boards.discover(self.cfg(nested))[0]["state"], state)
        custom = self.cfg(nested, os.path.join(self.home, "custom"))
        self.assertEqual(boards.discover(custom, explicit=True)[0]["state"], custom["state"])

    def test_git_worktree_uses_main_checkout(self):
        root = os.path.join(self.home, "repo")
        os.mkdir(root)
        subprocess.run(["git", "init", "-q", root], check=True)
        os.chdir(root)
        nested = os.path.join(root, "nested")
        os.mkdir(nested)
        os.chdir(nested)
        self.assertEqual(boards.discover(self.cfg(root))[0]["root"], root)

    def test_recent_custom_state_deduplicated_and_private(self):
        root = os.path.join(self.home, "elsewhere", "project")
        state = os.path.join(self.home, "custom")
        os.makedirs(state)
        with open(os.path.join(state, "bus.db"), "w"):
            pass
        cfg = self.cfg(root, state)
        boards.remember(cfg)
        boards.remember(cfg)
        self.assertEqual(boards.discover(self.cfg()), [boards._entry(root, state)])
        self.assertEqual(os.stat(boards._registry()).st_mode & 0o077, 0)
        with open(boards._registry()) as f:
            self.assertEqual(len(json.load(f)), 1)

    def test_home_always_picks_even_with_own_bus(self):
        self.board(self.home)
        self.assertTrue(boards.is_picker(self.cfg()))
        self.assertEqual(boards.discover(self.cfg())[0]["root"], self.home)
        self.assertFalse(boards.is_picker(self.cfg(), explicit=True))

    def test_nearby_inside_git_lists_other_boards(self):
        repo = os.path.join(self.home, "repo")
        os.mkdir(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        other = os.path.join(self.home, "hub", "other")
        self.board(other)
        os.chdir(repo)
        self.assertFalse(boards.is_picker(self.cfg(repo)))
        self.assertIn(other, [entry["root"] for entry in boards.nearby()])

    def test_home_board_is_not_inherited_by_child(self):
        self.board(self.home)
        child = os.path.join(self.home, "child")
        os.mkdir(child)
        os.chdir(child)
        self.assertTrue(boards.is_picker(self.cfg(child)))

    def test_scan_is_shallow_and_ignores_symlink_children(self):
        deep = os.path.join(self.home, "hub", "a", "b")
        self.board(deep)
        self.assertEqual(boards.discover(self.cfg()), [])


if __name__ == "__main__":
    unittest.main()
