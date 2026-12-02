"""CLI: --check consulta; --reconcile verifica intentos pendientes; --once/--run publican."""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
import time

from scheduler import INTERVAL, Scheduler, UncertainPublication
from reviewed_adapter import Client, PRIVATE, SiteAdapter
from reviewed_adapter import AdminAccessError
from requests import RequestException


def log(message):
    print(datetime.now(timezone.utc).isoformat(timespec="seconds"), message, flush=True)


def main():
    import copyright_guard
    copyright_guard.require_runtime_clearance(__file__)
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--reconcile", action="store_true")
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--run", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    with (PRIVATE / "bot.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Ya hay un bot ejecutándose.")
        scheduler = Scheduler(PRIVATE / "state.sqlite3", categories=("inicial",))
        adapter = SiteAdapter(Client(), progress=log)
        log("Solo cuentas admin y advertiser; un artículo por categoría cada 10 minutos.")
        try:
            while True:
                try:
                    counts = adapter.refresh()
                    if args.run:
                        recovered = scheduler.reconcile(adapter)
                        if recovered:
                            log('Reconciliación por lectura: ' + json.dumps(recovered))
                except (AdminAccessError, RequestException, UncertainPublication) as exc:
                    if not args.run:
                        raise
                    log(f'ERROR de acceso: {exc}. El bot sigue activo; volverá a leer account.txt en 10 minutos.')
                    for _ in range(INTERVAL // 60):
                        time.sleep(60)
                    continue
                scheduler.categories = adapter.categories
                log("Borradores: " + json.dumps(counts))
                if args.reconcile:
                    log("Reconciliación: " + json.dumps(scheduler.reconcile(adapter)))
                    return
                if args.check:
                    for category in counts:
                        log(f"Próximos {category}: " + ", ".join(d.id for d in adapter.drafts(category)[:scheduler.limit]))
                    return
                if not any(counts.values()):
                    if not args.run:
                        log("Sin borradores disponibles. Bot detenido.")
                        return
                    log("Sin borradores disponibles; se seguirá revisando cada 10 minutos.")
                try:
                    published = scheduler.cycle(adapter)
                except UncertainPublication:
                    if not args.run:
                        raise
                    log('Publicación sin confirmar; se consultará su estado antes de enviar otro artículo.')
                    published = []
                log("Publicaciones confirmadas: " + json.dumps(published))
                if args.once:
                    return
                log("Próxima revisión en 10 minutos. Para detener: Ctrl+C o SIGTERM.")
                # Esperar desde el final del lote evita comprimir intervalos por latencia.
                for _ in range(INTERVAL // 60):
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
