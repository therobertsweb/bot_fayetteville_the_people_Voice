#!/usr/bin/env python3
"""Start/stop only the project's tmux session."""
from pathlib import Path
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
SESSION = "theroberts-bot"


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "start"
    exists = subprocess.run(["tmux", "has-session", "-t", SESSION], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if mode == "start":
        if not exists:
            command = shlex.join([sys.executable, "-u", str(ROOT / "continuous.py")])
            subprocess.run(["tmux", "new-session", "-d", "-s", SESSION, "-c", str(ROOT.parent), command], check=True)
        print("Sesión tmux activa:", SESSION)
    elif mode == "stop":
        if exists:
            subprocess.run(["tmux", "kill-session", "-t", SESSION], check=True)
    else:
        raise ValueError("Usa start o stop")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
