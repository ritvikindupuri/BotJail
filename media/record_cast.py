#!/usr/bin/env python3
"""Record media/record.sh with asciinema in a 100x34 PTY."""
from __future__ import annotations

import fcntl
import os
import pty
import select
import signal
import struct
import sys
import termios

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COLS, ROWS = 100, 42
CAST = os.path.join(ROOT, "media", "demo.cast")


def set_winsize(fd: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))


def main() -> int:
    os.chdir(ROOT)
    os.environ["COLUMNS"] = str(COLS)
    os.environ["LINES"] = str(ROWS)
    os.environ["TERM"] = "xterm-256color"
    cmd = [
        "asciinema",
        "rec",
        "--overwrite",
        "--idle-time-limit",
        "3",
        "-c",
        os.path.join(ROOT, "media", "record.sh"),
        CAST,
    ]
    pid, fd = pty.fork()
    if pid == 0:
        set_winsize(sys.stdout.fileno())
        os.execvp(cmd[0], cmd)
    set_winsize(fd)
    try:
        os.kill(pid, signal.SIGWINCH)
    except OSError:
        pass
    while True:
        r, _, _ = select.select([fd], [], [], 0.4)
        if r:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            try:
                os.write(1, data)
            except OSError:
                pass
        else:
            wpid, _status = os.waitpid(pid, os.WNOHANG)
            if wpid == pid:
                break
    try:
        _, status = os.waitpid(pid, 0)
    except ChildProcessError:
        status = 0
    print(f"\nwrote {CAST}", flush=True)
    return os.waitstatus_to_exitcode(status) if status else 0


if __name__ == "__main__":
    sys.exit(main())
