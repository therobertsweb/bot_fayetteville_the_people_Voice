"""Load one private workspace .env for Fayetteville bots.

BOT__<folder path>__<name> overrides a common variable for one bot. Values
already exported by the process take precedence over the file.
"""
import json
import os
from pathlib import Path
import sys

WORKSPACE = Path(__file__).resolve().parent.parent
SHARED_ENV = WORKSPACE / '.env'


def _scope():
    script = Path(sys.argv[0]).resolve()
    for candidate in (script.parent, Path.cwd().resolve()):
        try:
            relative = candidate.relative_to(WORKSPACE)
        except ValueError:
            continue
        if relative.parts and relative.parts[0] != 'bot_control_panel':
            return '__'.join(relative.parts)
    return ''


def _values(path):
    result = {}
    if not path.is_file():
        return result
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        value = value.strip()
        if value.startswith('"') and value.endswith('"'):
            try:
                value = json.loads(value)
            except ValueError:
                raise ValueError(f'Valor inválido en .env común: {key}') from None
        elif value.startswith("'") and value.endswith("'"):
            value = value[1:-1]
        result[key] = value
    return result


def load_shared_env(scope=None, path=None, override_scope=False):
    """Set common values, then this bot's overrides, without logging secrets."""
    values = _values(Path(path) if path is not None else SHARED_ENV)
    scope = _scope() if scope is None else scope.replace('/', '__')
    prefix = 'BOT__' + scope + '__' if scope else ''
    exported = set(os.environ)
    for key, value in values.items():
        if not key.startswith('BOT__'):
            os.environ.setdefault(key, value)
    if prefix:
        for key, value in values.items():
            if key.startswith(prefix):
                name = key[len(prefix):]
                if name and (override_scope or name not in exported):
                    os.environ[name] = value
    return bool(values)
