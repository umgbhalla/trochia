import os
import pty
import termios
import unittest
from unittest.mock import patch

from trochia.terminal import Terminal


class TerminalTest(unittest.TestCase):
    def setUp(self):
        self.master, self.slave = pty.openpty()
        self.original = termios.tcgetattr(self.slave)
        self.open_patch = patch('trochia.terminal.os.open', return_value=os.dup(self.slave))
        self.open_patch.start()
        self.term = Terminal().__enter__()

    def tearDown(self):
        self.term.__exit__(None, None, None)
        self.open_patch.stop()
        os.close(self.master)
        os.close(self.slave)

    def test_input_and_fragmented_sequences(self):
        os.write(self.master, b'ab\x13\x03\t\x7f\r\x1b[A\x1b[5~\x1b[H')
        self.assertEqual([self.term.read(.2) for _ in range(10)], [
            ('text', 'a'), ('text', 'b'), ('ctrl+s', ''), ('ctrl+c', ''),
            ('tab', ''), ('backspace', ''), ('enter', ''), ('up', ''),
            ('pgup', ''), ('home', '')])
        os.write(self.master, b'\x1b')
        self.assertIsNone(self.term.read(.01))
        os.write(self.master, b'[B\xe2')
        self.assertEqual(self.term.read(.1), ('down', ''))
        self.assertIsNone(self.term.read(.01))
        os.write(self.master, b'\x82\xac')
        self.assertEqual(self.term.read(.1), ('text', '€'))
        os.write(self.master, b'\x1b')
        self.assertEqual(self.term.read(.2), ('esc', ''))

    def test_fragmented_paste(self):
        os.write(self.master, b'\x1b[200~hello\nwo')
        self.assertIsNone(self.term.read(.01))
        os.write(self.master, b'rld\x1b[20')
        self.assertIsNone(self.term.read(.01))
        os.write(self.master, b'1~x')
        self.assertEqual(self.term.read(.1), ('text', 'hello\nworld'))
        self.assertEqual(self.term.read(.1), ('text', 'x'))

    def test_draw_and_restore(self):
        os.read(self.master, 1024)
        self.term.draw('\x1b[31mhello\x1b[0m\nworld')
        output = os.read(self.master, 1024)
        self.assertIn(b'\x1b[?7l\x1b[H', output)
        self.assertIn(b'\x1b[31mhello\x1b[0m\x1b[K\r\nworld\x1b[K\x1b[J', output)
        self.term.__exit__(None, None, None)
        restored = termios.tcgetattr(self.slave)
        # macOS can set the transient PENDIN flag when canonical mode returns.
        restored[3] &= ~getattr(termios, "PENDIN", 0)
        self.original[3] &= ~getattr(termios, "PENDIN", 0)
        self.assertEqual(restored, self.original)
        self.assertIn(b'\x1b[?1049l', os.read(self.master, 1024))


if __name__ == '__main__':
    unittest.main()
