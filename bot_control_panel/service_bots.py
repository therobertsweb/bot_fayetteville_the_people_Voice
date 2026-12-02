"""LaunchAgent-backed bots shown alongside the tmux bots in the panel."""
import json
import os
from pathlib import Path
import subprocess
import sys

PROJECT = Path(__file__).resolve().parent.parent
SERVICES = {
    'bot_people': ('Personas desaparecidas', 'MissingPersons', 'missing-persons', 'bot_people'),
    'gazette': ('Gazette', 'Gazette', 'gazette', 'gazette'),
}


def _service(name):
    if name not in SERVICES:
        raise ValueError('Bot desconocido')
    return SERVICES[name]


def _runtime(name):
    return Path.home() / 'Library/Application Support/FayettevillePeopleVoice' / _service(name)[1]


def _registered(name):
    label = 'com.fayettevillepeoplevoice.' + _service(name)[2]
    for domain in (f'gui/{os.getuid()}', f'user/{os.getuid()}'):
        result = subprocess.run(['launchctl', 'print', domain + '/' + label],
                                capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            return True
    return False


def summary(name):
    label, _, _, folder = _service(name)
    active = _registered(name)
    status_file = _runtime(name) / 'data/worker-status.json'
    warnings = []
    if status_file.exists():
        try:
            state = json.loads(status_file.read_text())
            if state.get('status') in ('error', 'delivery_errors'):
                warnings.append('El último ciclo tuvo errores; consulta Actividad.')
        except (OSError, ValueError):
            warnings.append('No se pudo leer el estado del último ciclo.')
    return dict(id=name, name=label, group='Servicios', active=active, pids=[],
                status='Programado' if active else 'Detenido', warnings=warnings,
                folder=folder, live=True, kind='service')


def control(action, name):
    _, _, _, folder = _service(name)
    if action not in ('start', 'stop', 'restart'):
        raise ValueError('Acción desconocida')
    # install updates the runtime and registers the recurring service.
    command = 'stop' if action == 'stop' else 'install'
    result = subprocess.run([sys.executable, str(PROJECT / folder / 'service.py'), command],
                            cwd=PROJECT, capture_output=True, text=True, timeout=90)
    if result.returncode:
        raise RuntimeError('No se pudo cambiar el servicio; consulta Actividad.')
    return {'start': 'Servicio iniciado', 'stop': 'Servicio detenido',
            'restart': 'Servicio reiniciado'}[action] + ': ' + name


def logs(name):
    _service(name)
    data = _runtime(name) / 'data'
    chunks = []
    for filename in ('worker-status.json', 'service.stdout.log', 'service.stderr.log'):
        path = data / filename
        if path.exists():
            chunks.append(filename + '\n' + path.read_text(errors='replace')[-8000:])
    return '\n\n'.join(chunks) or 'Todavía no hay actividad registrada.'
