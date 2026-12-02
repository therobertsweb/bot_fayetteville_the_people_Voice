"""Auditoría diaria del recopilador y recuperación mediante reinicio del servicio."""
from datetime import datetime, timedelta, timezone
import sqlite3
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ELECCIONES.bot import config_read
from ELECCIONES.common import ROOT

SERVICES = tuple('elecciones-' + desk + '.service' for desk in ('noticias', 'oficial', 'boletin'))
MAX_AGE = timedelta(hours=26)
UTC = timezone.utc


def source_issues(config, database, clock=None):
    stamp = clock or datetime.now(UTC)
    enabled = [source for source in config['sources'] if source['enabled']]
    try:
        with sqlite3.connect(database) as db:
            states = {
                row[0]: {'last_success': row[1], 'error': row[2]}
                for row in db.execute('SELECT id, last_success, error FROM sources')
            }
    except sqlite3.Error as exc:
        return ['No se pudo leer el estado de las fuentes: ' + str(exc)]

    issues = []
    for source in enabled:
        state = states.get(source['id'])
        if not state or not state['last_success']:
            issues.append(source['id'] + ': nunca se ha registrado un éxito')
            continue
        try:
            last_success = datetime.fromisoformat(state['last_success'])
            if last_success.tzinfo is None:
                raise ValueError('falta la zona horaria')
            age = stamp - last_success.astimezone(UTC)
        except ValueError:
            issues.append(source['id'] + ': fecha del último éxito inválida')
            continue
        if age > MAX_AGE:
            issues.append(source['id'] + ': último éxito hace más de 26 horas')
        elif age < timedelta(minutes=-5):
            issues.append(source['id'] + ': fecha del último éxito está en el futuro')
        if state['error']:
            issues.append(source['id'] + ': último intento falló (' + state['error'] + ')')
    return issues


def service_active(service):
    return subprocess.run(
        ['systemctl', '--user', 'is-active', '--quiet', service],
        check=False,
    ).returncode == 0


def main():
    try:
        config = config_read(ROOT / 'fuentes.json')
        problems = source_issues(config, ROOT / '.private' / 'elecciones.sqlite3')
    except (OSError, ValueError, KeyError) as exc:
        print('Could not check election sources:', type(exc).__name__, file=sys.stderr)
        return 1
    active = [unit for unit in SERVICES if service_active(unit)]
    inactive = [unit for unit in SERVICES if unit not in active]
    for unit in inactive:
        print('Inactive election service:', unit)
    # Preserve intentional Stop actions in the panel. systemd handles crashes.
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        for unit in active:
            subprocess.run(['systemctl', '--user', 'restart', unit], check=False)
        return 1
    print('Election sources checked; active services:', len(active))
    return 0 if not inactive else 1


if __name__ == '__main__':
    raise SystemExit(main())
