"""Arrancar un recolector con las opciones guardadas en el panel."""
import os
import sys

import catalog


ALLOWED = set(catalog.NAMES)


def main(name):
    if name not in ALLOWED:
        raise ValueError('Servicio de recolector desconocido')
    entry = catalog.spec(name)
    if entry.get('copyright_hold'):
        raise RuntimeError('Publication review is required before starting this bot')
    # The panel checks CLI flags before an explicit start. Repeating --help in
    # every service doubles Python workers at boot and can time out on this VM.
    # Keep static checks here; exec loads the real program and reports failures.
    problems = catalog.readiness(name, entry)
    if problems:
        raise RuntimeError('; '.join(dict.fromkeys(problems)))
    os.chdir(entry['cwd'])
    os.execvpe(entry['argv'][0], entry['argv'], {**os.environ, **entry.get('env', {})})


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Indica el identificador del recolector')
    main(sys.argv[1])
