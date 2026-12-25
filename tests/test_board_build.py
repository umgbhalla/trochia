import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from trochia import board_build


class BoardBuildTests(unittest.TestCase):
    def test_missing_compiler_has_actionable_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            source.mkdir()
            (source / "package.blood").write_text('Package { name: "board" }\n')
            with mock.patch.object(board_build, "_source_dir", return_value=source), \
                 mock.patch.object(board_build.shutil, "which", return_value=None), \
                 mock.patch.object(board_build.Path, "home", return_value=Path(tmp)), \
                 mock.patch.dict(os.environ, {"XDG_CACHE_HOME": tmp}):
                with self.assertRaisesRegex(RuntimeError, "Install Blood"):
                    board_build.binary()

    @unittest.skipUnless(shutil.which("blood"), "Blood compiler unavailable")
    def test_build_and_reuse_minimal_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            source.mkdir()
            (source / "package.blood").write_text('Package { name: "board", entry: "board.main" }\n')
            (source / "board.blood").write_text('namespace board\n\npub fn main() -> u8 { 0 }\n')
            with mock.patch.object(board_build, "_source_dir", return_value=source), \
                 mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(Path(tmp) / "cache")}):
                path = board_build.binary()
                self.assertTrue(Path(path).is_absolute())
                subprocess.run([path], check=True)
                with mock.patch.object(board_build.subprocess, "run", side_effect=AssertionError("rebuilt")):
                    self.assertEqual(board_build.binary(), path)
                (source / "board.blood").write_text('namespace board\n\npub fn main() -> u8 { 1 }\n')
                self.assertNotEqual(board_build.binary(), path)
