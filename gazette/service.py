"""Install the private Gazette bot runtime and its daily macOS LaunchAgent."""
import argparse
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
LABEL = 'com.fayettevillepeoplevoice.gazette'
RUNTIME = Path.home() / 'Library' / 'Application Support' / 'FayettevillePeopleVoice' / 'Gazette'


def launch_domain():
    choices = [f'gui/{os.getuid()}', f'user/{os.getuid()}']
    for domain in choices:
        if subprocess.run(['launchctl', 'print', domain + '/' + LABEL], capture_output=True).returncode == 0:
            return domain
    for domain in choices:
        if subprocess.run(['launchctl', 'print', domain], capture_output=True).returncode == 0:
            return domain
    raise ValueError('No active launchd user session.')


def specification(minutes=1440):
    if minutes < 60:
        raise ValueError('Use an interval of at least 60 minutes.')
    shared_python = Path.home() / 'Library/Application Support/FayettevillePeopleVoice/SharedVenv/bin/python'
    if not shared_python.is_file():
        raise ValueError('Shared Python is missing from Application Support; create it before installing the service.')
    python = str(shared_python)
    return {'Label': LABEL,
            'ProgramArguments': [python, '-u', str(RUNTIME / 'bot.py'), 'cycle'],
            'WorkingDirectory': str(RUNTIME), 'StartInterval': minutes * 60,
            'RunAtLoad': True, 'ProcessType': 'Background',
            'LimitLoadToSessionType': ['Aqua', 'Background'],
            'StandardOutPath': str(RUNTIME / 'data' / 'service.stdout.log'),
            'StandardErrorPath': str(RUNTIME / 'data' / 'service.stderr.log'),
            'EnvironmentVariables': {'PYTHONUNBUFFERED': '1'}, 'Umask': 0o077}


def deploy():
    RUNTIME.mkdir(parents=True, exist_ok=True)
    RUNTIME.chmod(0o700)
    data = RUNTIME / 'data'
    data.mkdir(exist_ok=True)
    for name in ('bot.py', 'discovery.py', 'draft_client.py', 'worker.py', 'case_notes.json',
                 'config.json', 'user_password.txt'):
        source = ROOT / name
        if source.exists():
            shutil.copy2(source, RUNTIME / name)
            (RUNTIME / name).chmod(0o600)
    source_db = ROOT / 'data' / 'bot.sqlite3'
    if source_db.exists() and not (data / 'bot.sqlite3').exists():
        with sqlite3.connect(source_db) as source, sqlite3.connect(data / 'bot.sqlite3') as target:
            source.backup(target)
    (ROOT / 'data').mkdir(exist_ok=True)
    (ROOT / 'data' / 'service-runtime.json').write_text(json.dumps({'data_dir': str(data)}))


def main():
    parser = argparse.ArgumentParser(description='NWA Gazette daily draft service')
    parser.add_argument('command', choices=('prepare', 'install', 'status', 'stop'))
    parser.add_argument('--minutes', type=int, default=1440)
    args = parser.parse_args()
    if platform.system() != 'Darwin':
        parser.error('macOS is required.')
    target = Path.home() / 'Library' / 'LaunchAgents' / (LABEL + '.plist')
    if args.command == 'prepare':
        path = ROOT / 'data' / (LABEL + '.plist')
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(plistlib.dumps(specification(args.minutes)))
        print(path)
        return 0
    domain = launch_domain()
    service = domain + '/' + LABEL
    if args.command == 'status':
        result = subprocess.run(['launchctl', 'print', service], capture_output=True, text=True)
        print('Registered' if result.returncode == 0 else 'Not registered')
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                if any(line.strip().startswith(key) for key in ('state =', 'last exit code =', 'run interval =')):
                    print(line.strip())
        state = RUNTIME / 'data' / 'worker-status.json'
        if state.exists():
            print(state.read_text())
        return 0
    if args.command == 'stop':
        subprocess.run(['launchctl', 'bootout', service], check=True)
        target.unlink(missing_ok=True)
        print('Stopped')
        return 0
    prepared = ROOT / 'data' / (LABEL + '.plist')
    prepared.parent.mkdir(exist_ok=True)
    prepared.write_bytes(plistlib.dumps(specification(args.minutes)))
    if subprocess.run(['launchctl', 'print', service], capture_output=True).returncode == 0:
        subprocess.run(['launchctl', 'bootout', service], check=True)
    deploy()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(prepared.read_bytes())
    target.chmod(0o600)
    subprocess.run(['launchctl', 'bootstrap', domain, str(target)], check=True)
    print(f'Installed: every {args.minutes} minutes; starts now and at login.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
