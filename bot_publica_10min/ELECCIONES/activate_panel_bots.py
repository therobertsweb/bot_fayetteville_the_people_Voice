"""Start selected panel services without leaving duplicate tmux workers."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'bot_control_panel'))
import catalog

names=sys.argv[1:]
if not names or set(names)-catalog.NAMES.keys():raise SystemExit('Choose known panel bot IDs')
for name in names:
 unit=catalog.SYSTEMD_UNITS[name]
 active=subprocess.run(['systemctl','--user','is-active','--quiet',unit]).returncode==0
 if not active:
  for pid in catalog.running(catalog.spec(name)):
   os.kill(pid,signal.SIGTERM)
  time.sleep(.3)
 result=subprocess.run(['systemctl','--user','enable','--now',unit],capture_output=True,text=True)
 print(name,'started' if result.returncode==0 else 'FAILED',flush=True)
 if result.returncode:print(result.stderr[-500:],flush=True)
