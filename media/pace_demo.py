#!/usr/bin/env python3
"""Run ./demo.sh and pace its output so a terminal recording is readable."""
from __future__ import annotations

import os
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
GREEN = "\033[32m"
RED = "\033[31m"
CYAN = "\033[36m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"


def colorize(line: str) -> str:
    stripped = line.rstrip("\n")
    if stripped.endswith("PASS") or stripped == "OVERALL: PASS":
        return f"{GREEN}{stripped}{RESET}\n"
    if stripped.endswith("FAIL") or stripped.startswith("OVERALL: FAIL"):
        return f"{RED}{stripped}{RESET}\n"
    if stripped.startswith("===") or stripped.startswith("----") or stripped.startswith("===="):
        return f"{CYAN}{stripped}{RESET}\n"
    return line


def delay_for(line: str) -> float:
    s = line.strip()
    if s.startswith("TEST ") or s.startswith("----") or s.startswith("===="):
        return 0.55
    if "OVERALL" in s or s.endswith("PASS") or s.endswith("FAIL"):
        return 0.45
    if s.startswith("==="):
        return 0.7
    if not s:
        return 0.08
    return 0.16


def main() -> int:
    os.chdir(ROOT)
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        [os.path.join(ROOT, "demo.sh")],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
        cwd=ROOT,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(colorize(line))
        sys.stdout.flush()
        time.sleep(delay_for(line))
    return proc.wait()


if __name__ == "__main__":
    sys.exit(main())
