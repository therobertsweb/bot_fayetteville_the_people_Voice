"""CLI: --check consulta; --once publica un lote; --run publica cada hora."""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import time

from scheduler import Scheduler
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'bot_publica_10min'))
from reviewed_adapter import Client, SiteAdapter
PRIVATE = Path(__file__).resolve().parent / '.private'


def log(message):
    print(datetime.now(timezone.utc).isoformat(timespec="seconds"), message, flush=True)


def main():
    import copyright_guard
    copyright_guard.require_runtime_clearance(__file__)
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--run", action="store_true")
    args = parser.parse_args()
    config = json.loads(Path(__file__).with_name("config.json").read_text())
    categories = config["categories"]
    if not isinstance(categories, list):
        raise ValueError("categories debe ser una lista.")
    os.umask(0o077)
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    with (PRIVATE / "bot.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Ya hay un bot ejecutándose.")
        scheduler = Scheduler(PRIVATE / "state.sqlite3", categories=categories)
        adapter = SiteAdapter(Client(), categories=categories)
        log(f"Categorías: {categories}; cupo por categoría: {scheduler.limit}/hora; máximo total: 6/hora.")
        try:
            while True:
                counts = adapter.refresh()
                log("Borradores: " + json.dumps(counts))
                if args.check:
                    for category in counts:
                        log(f"Próximos {category}: " + ", ".join(d.id for d in adapter.drafts(category)[:scheduler.limit]))
                    return
                if not any(counts.values()):
                    if not args.run:
                        log("Categorías configuradas agotadas. Bot detenido.")
                        return
                    log("Sin borradores disponibles; se seguirá revisando cada hora.")
                published = scheduler.cycle(adapter)
                log("Publicaciones confirmadas: " + json.dumps(published))
                if args.once:
                    return
                log("Próxima revisión en una hora. Para detener: Ctrl+C o SIGTERM.")
                # Esperar desde el final del lote evita comprimir intervalos por latencia.
                for _ in range(60):
                    time.sleep(60)
        finally:
            scheduler.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Bot detenido por el usuario.")
    except Exception as exc:
        log(f"Bot detenido: {exc}")
        raise SystemExit(1)
