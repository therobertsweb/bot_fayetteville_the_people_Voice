#!/usr/bin/env python3
"""Move continuous operation from the timer to a persistent tmux session."""
from pathlib import Path
import os
import subprocess
import sys

root = Path(__file__).resolve().parent
unit = Path.home() / ".config" / "systemd" / "user" / "theroberts-tmux.service"
unit.parent.mkdir(parents=True, exist_ok=True)
text = (root / "theroberts-tmux.service").read_text().replace("@PROJECT@", str(root.parent)).replace("@PYTHON@", sys.executable)
unit.write_text(text)
os.chmod(unit, 0o600)
subprocess.run(["systemd-analyze", "--user", "verify", str(unit)], check=True)
subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
subprocess.run(["systemctl", "--user", "disable", "--now", "theroberts-editorial.timer"], check=True)
subprocess.run(["systemctl", "--user", "stop", "theroberts-editorial.service"], check=True)
subprocess.run(["systemctl", "--user", "enable", "--now", "theroberts-tmux.service"], check=True)
print("Bot continuo instalado en tmux; temporizador anterior desactivado.")
print("Para ver la sesión: tmux attach -t theroberts-bot")
