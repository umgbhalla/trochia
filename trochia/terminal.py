"""Small POSIX terminal adapter for the interactive board."""

import os
import select
import signal
import termios
import time
import tty


class Terminal:
    _sequences = {
        b'\x1b[A': 'up', b'\x1b[B': 'down', b'\x1b[C': 'right', b'\x1b[D': 'left',
        b'\x1b[H': 'home', b'\x1b[F': 'end', b'\x1bOH': 'home', b'\x1bOF': 'end',
        b'\x1b[1~': 'home', b'\x1b[4~': 'end', b'\x1b[7~': 'home', b'\x1b[8~': 'end',
        b'\x1b[5~': 'pgup', b'\x1b[6~': 'pgdn',
    }
    _paste_start = b'\x1b[200~'
    _paste_end = b'\x1b[201~'
    _escape_delay = 0.05

    def __init__(self):
        self._fd = None
        self._saved = None
        self._handlers = {}
        self._buffer = bytearray()
        self._paste = None
        self._escape_since = None

    def __enter__(self):
        self._fd = os.open('/dev/tty', os.O_RDWR | os.O_NOCTTY)
        try:
            self._saved = termios.tcgetattr(self._fd)
            tty.setraw(self._fd)
            for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                self._handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, self._signal)
            self._write('\x1b[?1049h\x1b[?25l\x1b[?2004h')
        except BaseException:
            self._restore()
            raise
        return self

    def __exit__(self, *args):
        self._restore()

    def _write(self, value):
        data = value.encode('utf-8')
        while data:
            data = data[os.write(self._fd, data):]

    def _restore(self):
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            os.write(fd, b'\x1b[?7h\x1b[?2004l\x1b[?25h\x1b[?1049l')
        finally:
            try:
                if self._saved is not None:
                    termios.tcsetattr(fd, termios.TCSANOW, self._saved)
            finally:
                os.close(fd)
                for sig, handler in self._handlers.items():
                    signal.signal(sig, handler)
                self._handlers.clear()

    def _signal(self, signum, frame):
        handler = self._handlers.get(signum, signal.SIG_DFL)
        self._restore()
        if callable(handler):
            handler(signum, frame)
        elif handler == signal.SIG_DFL:
            os.kill(os.getpid(), signum)

    def size(self):
        size = os.get_terminal_size(self._fd)
        return size.columns, size.lines

    def draw(self, frame):
        # Disable autowrap so an exact-width row cannot scroll the terminal.
        lines = frame.split('\n')
        self._write('\x1b[?7l\x1b[H' + '\r\n'.join(line + '\x1b[K' for line in lines) + '\x1b[J\x1b[?7h')

    def _parse(self, now):
        if self._paste is not None:
            end = self._buffer.find(self._paste_end)
            if end < 0:
                # Keep enough bytes to recognize a fragmented end marker.
                keep = min(len(self._buffer), len(self._paste_end) - 1)
                if len(self._buffer) > keep:
                    self._paste.extend(self._buffer[:-keep])
                    del self._buffer[:-keep]
                return None
            self._paste.extend(self._buffer[:end])
            del self._buffer[:end + len(self._paste_end)]
            value = self._paste.decode('utf-8', 'replace')
            self._paste = None
            return 'text', value
        if not self._buffer:
            self._escape_since = None
            return None
        data = bytes(self._buffer)
        if data[0] == 27:
            if data.startswith(self._paste_start):
                del self._buffer[:len(self._paste_start)]
                self._paste = bytearray()
                self._escape_since = None
                return self._parse(now)
            for seq, key in self._sequences.items():
                if data.startswith(seq):
                    del self._buffer[:len(seq)]
                    self._escape_since = None
                    return key, ''
            if self._escape_since is None:
                self._escape_since = now
            candidates = (*self._sequences, self._paste_start)
            if any(seq.startswith(data) for seq in candidates) and now - self._escape_since < self._escape_delay:
                return None
            del self._buffer[0]
            self._escape_since = None
            return 'esc', ''
        self._escape_since = None
        controls = {3: 'ctrl+c', 19: 'ctrl+s', 9: 'tab', 10: 'enter', 13: 'enter', 127: 'backspace', 8: 'backspace'}
        if data[0] in controls:
            del self._buffer[0]
            return controls[data[0]], ''
        first = data[0]
        length = 1 if first < 128 else 2 if 194 <= first <= 223 else 3 if 224 <= first <= 239 else 4 if 240 <= first <= 244 else 1
        if len(data) < length:
            return None
        try:
            char = data[:length].decode('utf-8')
        except UnicodeDecodeError:
            length, char = 1, '\ufffd'
        del self._buffer[:length]
        return 'text', char

    def read(self, timeout_seconds):
        deadline = time.monotonic() + max(0, timeout_seconds)
        while True:
            now = time.monotonic()
            event = self._parse(now)
            if event is not None:
                return event
            remaining = deadline - now
            if remaining <= 0:
                return None
            if self._escape_since is not None:
                remaining = min(remaining, max(0, self._escape_delay - (now - self._escape_since)))
            readable, _, _ = select.select([self._fd], [], [], remaining)
            if readable:
                chunk = os.read(self._fd, 4096)
                if not chunk:
                    return None
                self._buffer.extend(chunk)
