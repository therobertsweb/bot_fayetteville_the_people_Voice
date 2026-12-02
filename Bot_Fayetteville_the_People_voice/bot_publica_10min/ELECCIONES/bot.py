"""Collect election sources and create original English-language articles."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests
from ELECCIONES import noticias, oficial, boletin
from ELECCIONES.common import ROOT, Fetcher, Store, canonical, now
from ELECCIONES import articles, publishing
from ELECCIONES.accounts import read_accounts, assignments, DESKS


def config_read(path):
    config = json.loads(Path(path).read_text())
    if not 5 <= config['interval_minutes'] <= 1440 or not 1 <= config['max_age_days'] <= 365:
        raise ValueError('Intervalo o antigüedad fuera de rango')
    identifiers = set()
    for source in config['sources']:
        if source['id'] in identifiers or source['type'] not in ('rss', 'official'):
            raise ValueError('Fuente duplicada o tipo desconocido')
        identifiers.add(source['id'])
        if not canonical(source['url']).startswith('https://'):
            raise ValueError('Las fuentes deben usar HTTPS')
    return config


def cycle(store, config, fetcher, mode, output, delay=1):
    errors, added = 0, 0
    for source in config['sources']:
        if not source['enabled'] or mode == 'boletin':
            continue
        if mode == 'noticias' and source['type'] != 'rss' or mode == 'oficial' and source['type'] != 'official':
            continue
        try:
            body = fetcher.get(source['url'])
            with store.db:
                count = (noticias.collect(source, body, store, config['max_age_days']) if source['type'] == 'rss'
                         else oficial.collect(source, body, store))
            added += count
            print(now(), source['id'], 'OK; updates:', count, flush=True)
        except (requests.RequestException, ValueError, KeyError, noticias.ET.ParseError) as exc:
            errors += 1
            status = getattr(getattr(exc, 'response', None), 'status_code', None)
            reason = 'HTTP ' + str(status) if status else type(exc).__name__
            with store.db:
                store.health(source['id'], error=reason)
            print(now(), source['id'], 'ERROR:', reason, flush=True)
        time.sleep(delay)
    count = boletin.generate(store, config, output)
    print(now(), 'Briefing:', count, 'stories; updates:', added, 'source errors:', errors, flush=True)
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bot', choices=('todos', 'noticias', 'oficial', 'boletin'), default='todos')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--once', action='store_true')
    mode.add_argument('--watch', action='store_true')
    mode.add_argument('--check-accounts', action='store_true', help='Verify every assigned account without creating articles')
    parser.add_argument('--publish', action='store_true', help='Create and publish original English election articles')
    parser.add_argument('--accounts', type=Path, default=ROOT / 'users.txt')
    parser.add_argument('--limit', type=int, default=1, help='Maximum articles per desk per cycle')
    parser.add_argument('--config', type=Path, default=ROOT / 'fuentes.json')
    parser.add_argument('--data-dir', type=Path, default=ROOT / '.private')
    parser.add_argument('--output', type=Path, default=ROOT / 'salida')
    args = parser.parse_args()
    if not 1 <= args.limit <= 5:
        parser.error('--limit must be between 1 and 5')
    os.umask(0o077)
    args.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    with (args.data_dir / (args.bot + '.lock')).open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('This election desk is already running')
        groups = None
        if args.publish or args.check_accounts:
            # The shared assignment file is updated under the same lock as collection.
            with (args.data_dir / 'collector.lock').open('a') as shared:
                fcntl.flock(shared, fcntl.LOCK_EX)
                groups = assignments(read_accounts(args.accounts), args.data_dir / 'account-assignments.json')
        if args.check_accounts:
            failures = 0
            for desk, accounts in groups.items():
                for index, account in enumerate(accounts, 1):
                    client = publishing.Client(account, args.data_dir)
                    try:
                        identifier = client.login()
                        print(desk, 'account', index, 'OK; user ID:', identifier, flush=True)
                    except publishing.DeliveryError as exc:
                        failures += 1
                        print(desk, 'account', index, str(exc), flush=True)
                    finally:
                        client.close()
            return int(bool(failures))
        store = Store(args.data_dir / 'elecciones.sqlite3')
        fetcher = Fetcher()
        try:
            while not stop.is_set():
                config = config_read(args.config)
                with (args.data_dir / 'collector.lock').open('a') as shared:
                    fcntl.flock(shared, fcntl.LOCK_EX)
                    errors = cycle(store, config, fetcher, args.bot, args.output)
                    desks = DESKS if args.bot == 'todos' else (args.bot,)
                    for desk in desks:
                        candidates = articles.build(store, config, desk)
                        for candidate in candidates:
                            from ELECCIONES.common import atomic_write
                            atomic_write(args.output / 'articles' / (candidate['payload']['url'] + '.json'),
                                         json.dumps(candidate, ensure_ascii=False, indent=2) + '\n')
                        if args.publish:
                            try:
                                publishing.deliver(store, candidates, desk, groups[desk], args.data_dir,
                                                   args.output / 'articles', args.limit)
                            except publishing.DeliveryError as exc:
                                errors += 1
                                print(now(), desk, 'Delivery error:', str(exc), flush=True)
                from ELECCIONES.common import atomic_write
                atomic_write(args.data_dir / ('elecciones_' + args.bot + '-status.json'),
                             json.dumps(dict(checked_at=now(), errors=errors, publishing=args.publish, language='en')))
                if args.once:
                    return 1 if errors else 0
                print(now(), 'Next check in', config['interval_minutes'], 'minutes.', flush=True)
                stop.wait(config['interval_minutes'] * 60)
        finally:
            fetcher.session.close()
            store.close()
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, OSError) as exc:
        print('Could not run:', str(exc), file=sys.stderr)
        raise SystemExit(1)
