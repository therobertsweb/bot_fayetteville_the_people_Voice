#!/usr/bin/env python3
"""Install and start the current user's TheRoberts systemd timer."""
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
destination = Path.home() / ".config" / "systemd" / "user"
destination.mkdir(parents=True, exist_ok=True)
for name in ("theroberts-editorial.service", "theroberts-editorial.timer"):
    text = (root / name).read_text().replace("@PROJECT@", str(root.parent)).replace("@PYTHON@", sys.executable)
    target = destination / name
    target.write_text(text)
    os.chmod(target, 0o600)
subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
subprocess.run(["systemctl", "--user", "enable", "--now", "theroberts-editorial.timer"], check=True)
subprocess.run(["systemctl", "--user", "start", "--no-block", "theroberts-editorial.service"], check=True)
print("Timer instalado y activado: theroberts-editorial.timer (cada 10 minutos)")
