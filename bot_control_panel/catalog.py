"""Catálogo privado y controles que reutilizan el monitor existente."""
import ast
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

BASE = Path(__file__).resolve().parent
DESKTOP = BASE.parent
sys.path.insert(0, str(BASE / 'monitoring'))
sys.path.insert(0, str(DESKTOP))
import monitor
from bot_output_guard import validate_text

NAMES = {
    'elecciones_noticias': ('Election News · English', 'Elections'),
    'elecciones_oficial': ('Official Election Updates · English', 'Elections'),
    'elecciones_boletin': ('Election Briefing · English', 'Elections'),
    'bot_diferenciador': ('Diferenciador', 'Respuestas'),
    'responder-comentario': ('AuthorResponder', 'Respuestas'),
    'comment_v004': ('Comentarios V004', 'Comentarios'),
    'bot_negativos': ('Comentarios negativos', 'Comentarios'),
    'publisher_conspiration': ('Conspiración · The People’s Voice', 'Publicadores'),
    'publisher_forbes': ('Forbes · Temas polémicos', 'Publicadores'),
    'publisher_propublica': ('ProPublica · Investigación', 'Publicadores'),
    'welcome_bot': ('Bienvenida FTPV', 'Respuestas'),
    'codex-publica-bot': ('Publicación por hora', 'Publicadores'),
    'bot_publica_10min': ('Publicación cada 10 minutos', 'Publicadores'),
    'publicher_localnews': ('Noticias locales', 'Publicadores'),
    'publisher_Experience': ('Experiencias y eventos', 'Publicadores'),
    'publisher_Library': ('Biblioteca y comunidad', 'Publicadores'),
    'publisher_business': ('Business', 'Publicadores'),
    'publisher_entretainment': ('Entertainment', 'Publicadores'),
    'publisher_health': ('Health', 'Publicadores'),
    'publisher_politics': ('Lifestyle', 'Publicadores'),
}

BOTS = [
    *[(f'elecciones_{desk}', 'bot_publica_10min/ELECCIONES', 'bot.py', ['--bot', desk, '--watch', '--publish', '--accounts', 'users.txt']) for desk in ('noticias', 'oficial', 'boletin')],
    ('bot_diferenciador', 'bot_Diferenciadorcomment_number/bot_digerenciador', 'bot.py', ['--config', 'config.json', '--live', '--watch']),
    ('responder-comentario', 'bot_AuthorResponder', 'bot.py', ['--config', 'config.json', '--live', '--watch']),
    ('comment_v004', 'comment_V004', 'bot.py', ['--accounts', 'accounts.txt', '--publish', '--watch', '--request-interval', '5', '--delay', '15']),
    ('bot_negativos', 'bot_negativo/comment_botramdon', 'negative_bot.py', ['--accounts', 'accounts.txt', '--publish', '--watch']),
    ('welcome_bot', 'welcome_bot/bot_BienvenidaFTPV', 'bot.py', ['--config', 'config.json', '--live', '--watch']),
    ('codex-publica-bot', 'bot_publica', 'bot.py', ['--run']),
    ('bot_publica_10min', 'bot_publica_10min', 'bot.py', ['--run']),
    ('publicher_localnews', 'publisher_localnews', 'article_creator.py', ['--source', 'localnews', '--lookback-hours', '72', '--watch', '--interval-minutes', '5', '--limit', '10', '--publish', '--publisher-account', 'publisher_account.txt']),
    ('publisher_Experience', 'bot_eventsfayetteville/publisher_Experience', 'event_bot.py', ['--watch', '--interval-minutes', '60', '--limit', '5']),
    ('publisher_Library', 'publisher_Library', 'article_creator.py', ['--source', 'events', '--category', 'community', '--watch', '--publish', '--publisher-account', 'publisher_account.txt']),
    ('publisher_business', 'publisher_business', 'article_creator.py', ['--category', 'business', '--trend-category', 'business', '--watch', '--publish', '--publisher-account', 'publisher_account.txt']),
    ('publisher_entretainment', 'publisher_entertainment', 'article_creator.py', ['--category', 'Entertainment', '--trend-category', 'entertainment', '--watch', '--publish', '--publisher-account', 'publisher_account.txt']),
    ('publisher_health', 'publisher_health', 'article_creator.py', ['--category', 'health', '--trend-category', 'health', '--watch', '--publish', '--publisher-account', 'publisher_account.txt']),
    ('publisher_politics', 'publisher_business', 'article_creator.py', ['--category', 'Lifestyle', '--trend-category', 'lifestyle', '--state', 'creator_state_lifestyle.json', '--output', 'drafts/lifestyle', '--watch', '--publish', '--publisher-account', 'publisher_account.txt']),
    ('publisher_conspiration', 'conspiration_bot/publisher_conspiration', 'article_creator.py', ['--env-file', '../../.env', '--publisher-account', '../publisher_entertainment/publisher_account.txt', '--category', 'Opinion', '--publish', '--watch', '--limit', '1', '--interval-minutes', '60']),
    ('publisher_forbes', 'bot_forbes', 'article_creator.py', ['--send-drafts', '--publisher-account', '../publisher_business/publisher_account.txt', '--image-url', 'https://fayettevillethepeoplevoice.com/static/assets/img/180x180.png', '--env-file', '../.env', '--category', 'business', '--watch', '--limit', '1', '--interval-minutes', '60']),
    ('publisher_propublica', 'bot_propublica', 'article_creator.py', ['--send-drafts', '--publisher-account', '../publisher_business/publisher_account.txt', '--image-url', 'https://fayettevillethepeoplevoice.com/static/assets/img/180x180.png', '--env-file', '../.env', '--category', 'news', '--watch', '--limit', '1', '--interval-minutes', '60']),
]

PREFLIGHT = {}
# Los bots fundamentales conservan sus controles aunque caduque su acceso.
ESSENTIAL_BOTS = {'bot_publica_10min'}
SYSTEMD_UNITS = {
    **{f'elecciones_{desk}': f'elecciones-{desk}.service' for desk in ('noticias', 'oficial', 'boletin')},
    'bot_publica_10min': 'bot-publica-10min.service',
    'publisher_forbes': 'bot-forbes-collector.service',
    'publisher_propublica': 'bot-propublica-collector.service',
}
SYSTEMD_UNITS.update({name: 'ftpv-' + name + '.service' for name in NAMES if name not in SYSTEMD_UNITS})
VERIFICATION = BASE / 'private' / 'bot-verification.json'

def keep_visible(name, entry):
    return name in ESSENTIAL_BOTS or entry.get('panel_visible') is True or bool(entry.get('copyright_hold'))

def verification():
    try:
        data = json.loads(VERIFICATION.read_text())
        return data.get('bots', {})
    except (OSError, ValueError):
        return {}

def bootstrap():
    bots = monitor.registry_read()
    active = running_many(bots)
    default_socket = next(iter(monitor.sockets()), f'/tmp/tmux-{os.getuid()}/default')
    for name, folder, script, args in BOTS:
        root = DESKTOP / folder
        if not (root / script).is_file():
            continue
        shared_python = DESKTOP / '.venv/bin/python'
        preferred_python = str(shared_python) if shared_python.is_file() else sys.executable
        entry = bots.setdefault(name, dict(socket=default_socket, cwd=str(root), argv=[preferred_python, '-u', script, *args], env={}))
        # Corregir rutas antiguas sin perder opciones ni credenciales guardadas.
        entry['cwd'] = str(root)
        entry['argv'][0] = preferred_python if shared_python.is_file() else (interpreter(entry) or entry['argv'][0])
        if name.startswith('elecciones_') or name in ('publisher_forbes', 'publisher_propublica'):
            entry.setdefault('panel_visible', True)
        if name == 'publisher_politics':
            for flag, value in (('--state', 'creator_state_lifestyle.json'), ('--output', 'drafts/lifestyle')):
                if flag not in entry['argv']:
                    entry['argv'].extend([flag, value])
        PREFLIGHT[name] = [] if active.get(name) else preflight(entry)
    write_registry(bots)
    return visible_bots(bots)

def interpreter(entry):
    return shutil.which(entry['argv'][0], path=entry.get('env', {}).get('PATH', os.environ.get('PATH')))

def preflight(entry):
    """Comprobar dependencias y flags con --help; nunca activar el bot."""
    argv = entry['argv']
    script_index = next((i for i, arg in enumerate(argv) if arg.endswith('.py')), None)
    if script_index is None:
        return ['No se encuentra el programa']
    try:
        result = subprocess.run([*argv[:script_index + 1], '--help'], cwd=entry['cwd'],
                                env={**os.environ, **entry.get('env', {}), 'PYTHONDONTWRITEBYTECODE': '1'},
                                capture_output=True, text=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired):
        return ['No se pudo comprobar el programa y sus dependencias']
    if result.returncode:
        return ['El programa no carga; revisa sus dependencias']
    flags = set(re.findall(r'--[a-z][a-z0-9-]*', result.stdout))
    if any(arg.startswith('--') and arg.split('=', 1)[0] not in flags for arg in argv[script_index + 1:]):
        return ['El comando contiene opciones que el bot no admite']
    return []

def visible_bots(bots=None):
    """Una entrada por bot principal; las copias quedan fuera del panel."""
    bots = monitor.registry_read() if bots is None else bots
    checked = verification()
    result, seen = {}, set()
    for name in NAMES:
        if name not in bots:
            continue
        if not keep_visible(name, bots[name]) and (checked.get(name, {}).get('ok') is not True or readiness(name, bots[name])):
            continue
        key = identity(bots[name])
        if key not in seen:
            result[name] = bots[name]
            seen.add(key)
    return result

def write_registry(bots):
    monitor.REGISTRY.parent.mkdir(mode=0o700, exist_ok=True)
    tmp = monitor.REGISTRY.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(bots, f, indent=2)
    tmp.replace(monitor.REGISTRY)

def spec(name):
    bots = monitor.registry_read()
    if name not in bots:
        raise ValueError('Bot desconocido')
    return bots[name]

def identity(specification):
    """Distinguir categoría/configuración; ignorar flags de ritmo y publicación."""
    argv = specification['argv']
    script = next((a for a in argv if a.endswith('.py')), '')
    path = (Path(specification['cwd']) / script).resolve()
    keys = ('--category', '--trend-category', '--config', '--source', '--bot')
    options = tuple((k, argv[argv.index(k) + 1]) for k in keys if k in argv and argv.index(k) + 1 < len(argv))
    return str(path), options

def running(specification):
    if platform.system() == 'Darwin':
        matches = {name: entry for name, entry in monitor.registry_read().items()
                   if entry['cwd'] == specification['cwd'] and entry['argv'] == specification['argv']
                   and entry['socket'] == specification['socket']}
        found = _darwin_running_many(matches)
        return sorted({pid for pids in found.values() for pid in pids})
    matches = []
    for pid, info in monitor.processes().items():
        if not info['name'].startswith('python'):
            continue
        try:
            argv = Path(f'/proc/{pid}/cmdline').read_bytes().decode().rstrip('\0').split('\0')
            cwd = str(Path(f'/proc/{pid}/cwd').resolve())
            if identity(dict(argv=argv, cwd=cwd)) == identity(specification):
                matches.append(pid)
        except (OSError, UnicodeError):
            continue
    return matches

def running_many(entries):
    """Read processes once for the entire panel, instead of once per bot."""
    if platform.system() == 'Darwin':
        return _darwin_running_many(entries)
    wanted = {}
    result = {name: [] for name in entries}
    for name, entry in entries.items():
        wanted.setdefault(identity(entry), []).append(name)
    for pid, info in monitor.processes().items():
        if not info['name'].startswith('python'):
            continue
        try:
            argv = Path(f'/proc/{pid}/cmdline').read_bytes().decode().rstrip('\0').split('\0')
            cwd = str(Path(f'/proc/{pid}/cwd').resolve())
            for name in wanted.get(identity(dict(argv=argv, cwd=cwd)), []):
                result[name].append(pid)
        except (OSError, UnicodeError):
            continue
    return result

def _darwin_running_many(entries):
    """On macOS tmux owns the bot pane; /proc is unavailable."""
    result = {name: [] for name in entries}
    for sock in {entry['socket'] for entry in entries.values()}:
        try:
            output = subprocess.run(
                ['tmux', '-S', sock, 'list-panes', '-a', '-F',
                 '#{session_name}\t#{pane_pid}\t#{pane_current_command}\t#{pane_dead}'],
                capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if output.returncode:
            continue
        for line in output.stdout.splitlines():
            fields = line.split('\t')
            if len(fields) != 4:
                continue
            session, pid, command, dead = fields
            if dead != '0' or not command.lower().startswith('python'):
                continue
            for name, entry in entries.items():
                if name == session and entry['socket'] == sock:
                    result[name].append(int(pid))
    return result

def readiness(name, entry):
    root = Path(entry['cwd'])
    argv = entry['argv']
    problems = []
    script = next((x for x in argv if x.endswith('.py')), '')
    if not (root / script).is_file():
        problems.append('No se encuentra el programa')
    if not interpreter(entry):
        problems.append('No se encuentra el intérprete de Python')
    if ((DESKTOP / 'bot_publica_10min/AUDITORIA/politica.json').is_file() and script
            and (root / script).resolve().is_relative_to(DESKTOP.resolve())):
        from bot_publica_10min import copyright_guard
        reason = copyright_guard.reason_for(root / script)
        if reason:
            problems.append('Pausa por derechos: ' + reason)
    for flag in ('--config', '--accounts', '--publisher-account', '--env-file'):
        if flag in argv:
            index = argv.index(flag) + 1
            if index >= len(argv) or not (root / argv[index]).is_file():
                problems.append('Falta el archivo de ' + flag[2:])
    if name in ('publisher_forbes', 'publisher_propublica') and any(flag in argv for flag in ('--send-drafts', '--publish')):
        if '--image-url' not in argv or argv.index('--image-url') + 1 >= len(argv) or not argv[argv.index('--image-url') + 1].startswith('https://'):
            problems.append('Falta una imagen HTTPS propia o licenciada')
        if '--publisher-account' not in argv and not (root / 'publisher_account.txt').is_file():
            problems.append('Falta el archivo de publisher-account')
    return problems + PREFLIGHT.get(name, [])

def summary(name, entry, pids=None):
    label, group = NAMES.get(name, (name.replace('_', ' ').capitalize(), 'Variantes'))
    pids = running(entry) if pids is None else pids
    warnings = readiness(name, entry)
    status = 'Activo' if pids else 'Sin configurar' if warnings else 'Detenido'
    if not name.startswith('elecciones_') and keep_visible(name, entry) and verification().get(name, {}).get('ok') is not True:
        warnings.append('La última comprobación no confirmó el acceso administrador. Renueva la sesión en Cuentas y vuelve a activar el bot.' if name in ESSENTIAL_BOTS else 'Las cuentas cambiaron. El próximo arranque utilizará las credenciales guardadas; comprueba el acceso en el registro de actividad.')
        if status == 'Detenido':
            status = 'Revisar acceso'
    live = any(x in entry['argv'] for x in ('--live', '--send-drafts', '--publish', '--run', '--once')) or 'event_bot.py' in entry['argv'] and not any(x in entry['argv'] for x in ('--scan-only', '--local-only'))
    if name.startswith('elecciones_'):
        state_path = DESKTOP / 'bot_publica_10min/ELECCIONES/.private' / (name + '-status.json')
        try:
            state = json.loads(state_path.read_text())
            if state.get('errors'):
                warnings.append('La última ronda registró errores; consulta Actividad.')
                if pids:
                    status = 'Activo con incidencias'
        except (OSError, ValueError):
            pass
    if entry.get('copyright_hold'):
        status = 'Pausa por derechos'
        warnings.append(entry['copyright_hold'])
    return dict(id=name, name=label, group=group, active=bool(pids), pids=pids,
                status=status,
                warnings=warnings, folder=str(Path(entry['cwd']).relative_to(DESKTOP)),
                live=live)

def control(action, name):
    if action not in ('start', 'stop', 'restart'):
        raise ValueError('Acción desconocida')
    entry = spec(name)
    if action != 'stop':
        if entry.get('copyright_hold'):
            raise ValueError('Pausa por derechos: ' + entry['copyright_hold'])
        if name in NAMES and not keep_visible(name, entry) and verification().get(name, {}).get('ok') is not True:
            raise ValueError('Este bot no tiene una comprobación válida de acceso y configuración')
        PREFLIGHT[name] = preflight(entry)
        problems = readiness(name, entry)
        if problems:
            raise ValueError('Configura este bot antes de activarlo: ' + '; '.join(dict.fromkeys(problems)))
    unit = SYSTEMD_UNITS.get(name)
    if unit:
        try:
            loaded = subprocess.run(['systemctl', '--user', 'show', '--property=LoadState', '--value', unit],
                                    capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            loaded = None
        if loaded and loaded.returncode == 0 and loaded.stdout.strip() == 'loaded':
            result = subprocess.run(['systemctl', '--user', action, unit],
                                    capture_output=True, text=True, timeout=30)
            if result.returncode:
                raise RuntimeError('systemd no pudo cambiar el estado del bot; consulta journalctl --user')
            return {'start': 'Bot iniciado', 'stop': 'Bot detenido', 'restart': 'Bot reiniciado'}[action] + ': ' + name
    # El monitor comparte bloqueo entre CLI y panel. Identifica también variantes
    # del mismo comando para evitar duplicarlas al cambiar el ritmo de ejecución.
    original = monitor.bot_processes
    monitor.bot_processes = running
    try:
        return monitor.control(action, name)
    finally:
        monitor.bot_processes = original

def options(name):
    entry = spec(name)
    argv = entry['argv']
    script = next(x for x in argv if x.endswith('.py'))
    tree = ast.parse((Path(entry['cwd']) / script).read_text())
    fields = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr != 'add_argument':
            continue
        flags = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith('--')]
        if not flags:
            continue
        flag = flags[0]
        kw = {k.arg: k.value for k in node.keywords}
        def literal(k, fallback=None):
            try:
                return ast.literal_eval(kw[k])
            except (KeyError, ValueError, TypeError):
                return fallback
        kind = 'boolean' if literal('action') == 'store_true' else 'number' if isinstance(kw.get('type'), ast.Name) and kw['type'].id in ('int', 'float') else 'text'
        value = literal('default', '')
        if flag in argv:
            value = True if kind == 'boolean' else argv[argv.index(flag) + 1]
        elif kind == 'boolean':
            value = False
        fields.append(dict(flag=flag, type=kind, help=literal('help', ''), choices=literal('choices', []), value=value))
    return dict(fields=fields, mode=entry.get('panel_mode', 'live' if any(x in argv for x in ('--live', '--send-drafts', '--publish', '--run', '--once')) or script == 'event_bot.py' and '--scan-only' not in argv and '--local-only' not in argv else 'observe'))

def save_options(name, payload):
    entry = spec(name)
    if running(entry):
        raise ValueError('Detén el bot antes de cambiar su modo u opciones')
    definitions = {f['flag']: f for f in options(name)['fields']}
    supplied = payload.get('values', {})
    if not isinstance(supplied, dict) or set(supplied) - definitions.keys():
        raise ValueError('Opción desconocida')
    mode = payload.get('mode')
    if mode not in ('observe', 'live'):
        raise ValueError('Modo inválido')
    argv = entry['argv']
    start = next(i for i, a in enumerate(argv) if a.endswith('.py'))
    command = argv[:start + 1]
    values = {f: supplied.get(f, d['value']) for f, d in definitions.items()}
    # Modo de observación conserva solo lectura/previsualización, según cada CLI.
    for flag in ('--live', '--send-drafts', '--publish', '--run'):
        if flag in definitions:
            values[flag] = mode == 'live'
    if '--check' in definitions and '--run' in definitions:
        values['--check'] = mode == 'observe'
        once = bool(supplied.get('--once', False)) and mode == 'live'
        values['--once'] = once
        values['--run'] = mode == 'live' and not once
    if mode == 'observe' and '--scan-only' in definitions:
        values['--scan-only'] = True
    if mode == 'live' and '--scan-only' in definitions:
        values['--scan-only'] = False
    # Los modos de comprobación son excluyentes con publicación.
    if mode == 'live' and any(values.get(f) for f in ('--check-account', '--check-accounts', '--list-api')) or mode == 'live' and values.get('--check') and '--run' not in definitions:
        for flag in ('--live', '--send-drafts', '--publish', '--run'):
            if flag in definitions:
                values[flag] = False
        mode = 'observe'
    if name.startswith('elecciones_'):
        values['--bot'] = name.removeprefix('elecciones_')
        values['--watch'] = True
        values['--once'] = False
        values['--check-accounts'] = False
    for flag, value in values.items():
        definition = definitions[flag]
        if definition['type'] == 'boolean':
            if type(value) is not bool:
                raise ValueError(f'{flag}: valor inválido')
            if value:
                command.append(flag)
            continue
        if value is None or value == '':
            continue
        text = str(value)
        if len(text) > 5000 or '\0' in text:
            raise ValueError('Valor demasiado largo o inválido')
        if definition['choices'] and text not in [str(v) for v in definition['choices']]:
            raise ValueError(f'{flag}: selecciona una opción válida')
        if flag == '--comment':
            validate_text(text)
        if definition['type'] == 'number':
            try:
                float(text)
            except ValueError:
                raise ValueError(f'{flag}: introduce un número')
        if flag == '--base-url' and text.rstrip('/') != 'https://fayettevillethepeoplevoice.com':
            raise ValueError('La dirección del sitio debe ser FTPV')
        if flag in ('--config', '--state', '--output', '--accounts', '--publisher-account', '--urls', '--env-file', '--data-dir'):
            path = (Path(entry['cwd']) / text).resolve()
            # Conspiración reutiliza dos archivos de su publisher original.
            allowed = { (DESKTOP / 'conspiration_bot/publisher_entertainment' / filename).resolve()
                       for filename in ('.env', 'publisher_account.txt') } if name == 'publisher_conspiration' and flag in ('--env-file', '--publisher-account') else set()
            if name in ('publisher_forbes', 'publisher_propublica') and flag in ('--env-file', '--publisher-account'):
                filename = '.env' if flag == '--env-file' else 'publisher_account.txt'
                allowed.add((DESKTOP / 'publisher_business' / filename).resolve())
            if name.startswith('elecciones_') and flag == '--accounts':
                allowed.add((DESKTOP / 'bot_publica_10min/users.txt').resolve())
            if not path.is_relative_to(Path(entry['cwd']).resolve()) and path not in allowed:
                raise ValueError('Los archivos deben pertenecer a la carpeta del bot')
        command.extend([flag, text])
    entry['argv'] = command
    entry['panel_mode'] = mode
    bots = monitor.registry_read()
    bots[name] = entry
    write_registry(bots)
    return 'Opciones guardadas. Se usarán en el próximo arranque.'
