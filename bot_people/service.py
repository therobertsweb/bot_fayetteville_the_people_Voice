"""Install/start/stop the macOS hourly draft worker."""
import argparse
import json
import os
from pathlib import Path
import platform
import plistlib
import subprocess
import sys
import shutil
import sqlite3

ROOT = Path(__file__).resolve().parent
LABEL = 'com.fayettevillepeoplevoice.missing-persons'
RUNTIME = Path.home() / 'Library' / 'Application Support' / 'FayettevillePeopleVoice' / 'MissingPersons'


def launch_domain():
    domains = [f'gui/{os.getuid()}', f'user/{os.getuid()}']
    for domain in domains:
        if subprocess.run(['launchctl', 'print', domain + '/' + LABEL], capture_output=True).returncode == 0:
            return domain
    for domain in domains:
        if subprocess.run(['launchctl', 'print', domain], capture_output=True).returncode == 0:
            return domain
    raise ValueError('No hay una sesión launchd disponible para este usuario.')


def specification(minutes=60):
    if minutes < 15:
        raise ValueError('Usa un intervalo de al menos 15 minutos.')
    shared_python = Path.home() / 'Library/Application Support/FayettevillePeopleVoice/SharedVenv/bin/python'
    if not shared_python.is_file():
        raise ValueError('Falta el Python compartido en Application Support; créalo antes de instalar el servicio.')
    python = str(shared_python)
    return {'Label': LABEL,
            'ProgramArguments': [python, '-u', str(RUNTIME / 'bot.py'), 'cycle'],
            'WorkingDirectory': str(RUNTIME), 'StartInterval': minutes * 60,
            'RunAtLoad': True, 'ProcessType': 'Background',
            'LimitLoadToSessionType': ['Aqua', 'Background'],
            'StandardOutPath': str(RUNTIME / 'data' / 'service.stdout.log'),
            'StandardErrorPath': str(RUNTIME / 'data' / 'service.stderr.log'),
            'EnvironmentVariables': {'PYTHONUNBUFFERED': '1'}, 'Umask': 0o077}


def deploy_runtime():
    RUNTIME.mkdir(parents=True, exist_ok=True)
    RUNTIME.chmod(0o700)
    data = RUNTIME / 'data'
    data.mkdir(exist_ok=True)
    for name in ('bot.py', 'publisher.py', 'draft_api.py', 'drafts.py', 'worker.py', 'recency.py', 'official_sources.py', 'config.json', 'user_password.txt'):
        source = ROOT / name
        if source.exists():
            shutil.copy2(source, RUNTIME / name)
            (RUNTIME / name).chmod(0o600)
    env_source = ROOT.parent / '.env'
    if not env_source.exists():
        env_source = ROOT / '.env'
    if env_source.exists():
        shutil.copy2(env_source, RUNTIME / '.env')
        (RUNTIME / '.env').chmod(0o600)
    # Preserve the existing ledger to avoid re-sending cases after installation.
    source_db = ROOT / 'data' / 'bot.sqlite3'
    if source_db.exists() and not (data / 'bot.sqlite3').exists():
        with sqlite3.connect(source_db) as source, sqlite3.connect(data / 'bot.sqlite3') as target:
            source.backup(target)
    for name in ('runs', 'outbox', 'exports'):
        source = ROOT / 'data' / name
        if source.exists():
            shutil.copytree(source, data / name, dirs_exist_ok=True)
    # Manual commands share the worker's database after installation.
    (ROOT / 'data' / 'service-runtime.json').write_text(json.dumps({'data_dir': str(data)}))


def main():
    parser = argparse.ArgumentParser(description='Servicio de búsqueda y envío a Drafts para macOS')
    parser.add_argument('command', choices=['prepare', 'install', 'status', 'stop', 'start'])
    parser.add_argument('--minutes', type=int, default=60)
    args = parser.parse_args()
    if platform.system() != 'Darwin':
        parser.error('Este instalador requiere macOS.')
    target = Path.home() / 'Library' / 'LaunchAgents' / (LABEL + '.plist')
    domain = launch_domain() if args.command != 'prepare' else f'gui/{os.getuid()}'
    service = domain + '/' + LABEL
    (ROOT / 'data').mkdir(exist_ok=True)
    if args.command in ('prepare', 'install'):
        spec = specification(args.minutes)
        prepared = ROOT / 'data' / (LABEL + '.plist')
        prepared.write_bytes(plistlib.dumps(spec))
        if args.command == 'prepare':
            print(prepared)
            return 0
        loaded = subprocess.run(['launchctl', 'print', service], capture_output=True).returncode == 0
        if loaded:
            subprocess.run(['launchctl', 'bootout', service], check=True)
        deploy_runtime()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(prepared.read_bytes())
        target.chmod(0o600)
        subprocess.run(['launchctl', 'bootstrap', domain, str(target)], check=True)
        print(f'Servicio instalado: cada {args.minutes} minutos; comienza ahora y al iniciar sesión.')
    elif args.command == 'stop':
        subprocess.run(['launchctl', 'bootout', service], check=True)
        # Remove registration so it also stays stopped after the next login.
        target.unlink(missing_ok=True)
        print('Servicio detenido y eliminado del inicio automático.')
    elif args.command == 'start':
        if not target.exists():
            raise ValueError('Ejecuta python3 service.py install para instalar el servicio.')
        subprocess.run(['launchctl', 'bootstrap', domain, str(target)], check=True)
    else:
        result = subprocess.run(['launchctl', 'print', service], capture_output=True, text=True)
        print('Servicio registrado:' if result.returncode == 0 else 'Servicio no registrado.')
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                if line.startswith('\tresource coalition') or line.startswith('\tjetsam coalition'):
                    break
                if any(line.strip().startswith(key) for key in
                       ['state =', 'pid =', 'last exit code =', 'run interval =']):
                    print(line.strip())
        state = RUNTIME / 'data' / 'worker-status.json'
        if state.exists():
            print(state.read_text())
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f'Error de servicio: {exc}', file=sys.stderr)
        sys.exit(1)
