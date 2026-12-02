#!/usr/bin/env python3
"""Run one bot cycle every five minutes, surviving individual cycle failures."""
import fcntl
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parent
INTERVAL_SECONDS = 300
LOG = logging.getLogger("theroberts-supervisor")


def cycle_command():
    return [sys.executable, "-u", str(ROOT / "bot.py"), "--auto-publish", "--language", "English", "--limit", "1", "--daily-limit", "144"]


def main():
    os.umask(0o077)
    data = ROOT / "data"
    data.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=[
        logging.StreamHandler(sys.stdout), RotatingFileHandler(data / "continuous.log", maxBytes=5_000_000, backupCount=3)])
    lock = (data / "continuous.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        LOG.error("Ya existe un supervisor continuo; no se iniciará otro")
        return 2
    stop = threading.Event()
    active = None
    def shutdown(signum, frame):
        stop.set()
        if active and active.poll() is None:
            active.terminate()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, shutdown)
    LOG.info("TheRoberts activo en tmux: un ciclo cada 5 minutos, máximo un artículo por ciclo")
    while not stop.is_set():
        start = time.monotonic()
        try:
            active = subprocess.Popen(cycle_command(), cwd=ROOT.parent, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, start_new_session=True)
            def copy_output(process):
                for line in process.stdout:
                    LOG.info("%s", line.rstrip())
            reader = threading.Thread(target=copy_output, args=(active,), daemon=True)
            reader.start()
            try:
                result = active.wait(timeout=1800)
            except subprocess.TimeoutExpired:
                LOG.error("Ciclo detenido por exceder 30 minutos; se conservarán los estados inciertos")
                active.terminate()
                try:
                    result = active.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    active.kill()
                    result = active.wait()
            reader.join(timeout=5)
            LOG.info("Ciclo terminado (código %s)", result)
        except OSError as error:
            LOG.error("No se pudo iniciar el ciclo (%s); se volverá a intentar", type(error).__name__)
        finally:
            active = None
        if stop.is_set():
            break
        delay = max(0, INTERVAL_SECONDS - (time.monotonic() - start))
        LOG.info("Próxima revisión en %.0f segundos", delay)
        stop.wait(delay)
    LOG.info("Supervisor detenido")
    lock.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
