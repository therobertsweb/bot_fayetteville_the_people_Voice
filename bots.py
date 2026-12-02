#!/usr/bin/env python3
"""Start and manage the Fayetteville bots from one command."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'bot_control_panel'))
import catalog
import service_bots


def entries():
    registry = catalog.monitor.registry_read()
    if not registry:
        catalog.bootstrap()
        registry = catalog.monitor.registry_read()
    return {name: registry[name] for name in catalog.NAMES if name in registry}


def active(name, registry):
    if name in service_bots.SERVICES:
        return service_bots.summary(name)['active']
    return bool(catalog.running(registry[name]))


def action(command, name, registry):
    if name not in registry and name not in service_bots.SERVICES:
        raise ValueError('Bot desconocido: ' + name)
    if command == 'start' and active(name, registry):
        return 'Ya activo: ' + name
    if command == 'stop' and not active(name, registry):
        return 'Ya detenido: ' + name
    if name in service_bots.SERVICES:
        return service_bots.control(command, name)
    return catalog.control(command, name)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Control de los bots de Fayetteville')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('start-all', help='Iniciar todos los bots configurados')
    sub.add_parser('status', help='Mostrar el estado de todos los bots')
    for command in ('start', 'stop', 'restart'):
        sub.add_parser(command, help=command + ' un bot').add_argument('name')
    args = parser.parse_args(argv)
    if args.command == 'start-all':
        catalog.bootstrap()
    registry = entries()
    if args.command == 'status':
        current = catalog.running_many(registry)
        for name in catalog.NAMES:
            if name in registry:
                print(('Activo   ' if current[name] else 'Detenido ') + name)
        for name in service_bots.SERVICES:
            state = service_bots.summary(name)
            print(('Programado ' if state['active'] else 'Detenido   ') + name)
        return 0
    names = [*registry, *service_bots.SERVICES] if args.command == 'start-all' else [args.name]
    command = 'start' if args.command == 'start-all' else args.command
    failures = 0
    for name in names:
        try:
            print(action(command, name, registry), flush=True)
        except (ValueError, RuntimeError, OSError) as exc:
            failures += 1
            print('Error en ' + name + ': ' + str(exc)[:180], file=sys.stderr, flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
