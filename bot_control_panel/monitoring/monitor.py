#!/usr/bin/env python3
"""Monitor local con controles explícitos para iniciar y detener bots."""
import argparse
import collections
import datetime as dt
import fcntl
import hashlib
import html
import json
import os
from pathlib import Path
import re
import socket
import shlex
import signal
import stat
import subprocess
import time

BASE = Path(__file__).resolve().parent
REGISTRY = BASE/'private'/'bots.json'
ERROR = re.compile(r'(?i)\b(?:ERROR|Traceback|429|Too Many Requests|Bot detenido|ConnectionResetError)\b')
SUCCESS = re.compile(r'ARTÍCULO PUBLICADO:|^PUBLICADO$|SENT:|Publicaciones confirmadas: \[(?!\])')

def command(args):
    p = subprocess.run(args, capture_output=True, text=True, timeout=10)
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[:200] or 'comando fallido')
    return p.stdout

def sockets(extra=()):
    candidates = set(extra)
    if os.environ.get('TMUX'):
        candidates.add(os.environ['TMUX'].split(',')[0])
    roots = {Path('/tmp'), Path(os.environ.get('TMUX_TMPDIR', '/tmp'))}
    for root in roots:
        for folder in root.glob('tmux-*'):
            try:
                for p in folder.iterdir():
                    if stat.S_ISSOCK(p.stat().st_mode) and p.stat().st_uid == os.getuid():
                        candidates.add(str(p))
            except OSError:
                continue
    return sorted(candidates)

def processes():
    result = {}
    for line in command(['ps', '-eo', 'pid=,ppid=,pcpu=,pmem=,comm=']).splitlines():
        pid, parent, cpu, mem, name = line.split(None, 4)
        result[int(pid)] = dict(parent=int(parent), cpu=float(cpu), memory=float(mem), name=name)
    return result

def descendants(pid, procs):
    found, pending = [], [pid]
    while pending:
        parent = pending.pop()
        for p, info in procs.items():
            if info['parent'] == parent and p not in found:
                found.append(p)
                pending.append(p)
    return found

def safe_error(line):
    # No guardar cuerpos, URLs, usuarios ni credenciales del terminal.
    if re.search(r'429|Too Many Requests', line, re.I): return 'HTTP 429: límite de solicitudes alcanzado'
    if '100 characters' in line: return 'HTTP 400: título supera 100 caracteres'
    if 'inicio de sesión' in line: return 'Inicio de sesión no confirmado'
    if 'cambió de página' in line: return 'Publicador detenido: inventario de artículos cambió'
    if re.search(r'timed out|timeout', line, re.I): return 'Tiempo de espera agotado'
    if re.search(r'Connection|connection', line): return 'Fallo de conexión'
    if '402' in line: return 'HTTP 402 en fuente externa'
    if 'Traceback' in line: return 'Traceback registrado (puede corresponder a interrupción anterior)'
    return 'Error registrado; revisar terminal del bot'

def atomic(path, data):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(data, encoding='utf-8')
    tmp.replace(path)

def registry_read():
    return json.loads(REGISTRY.read_text()) if REGISTRY.exists() else {}

def register_running():
    """Guardar comandos reales sin mostrarlos ni incluirlos en el panel."""
    bots = registry_read()
    procs = processes()
    for sock in sockets():
        for line in command(['tmux', '-S', sock, 'list-panes', '-a', '-F', '#{session_name}\t#{pane_pid}']).splitlines():
            name, pid = line.split('\t')
            if name in ('bot-monitor', 'codex-commentV004'): continue
            for p in descendants(int(pid), procs):
                if not procs[p]['name'].startswith('python'): continue
                argv = Path(f'/proc/{p}/cmdline').read_bytes().decode().rstrip('\0').split('\0')
                if not any(a.endswith('.py') for a in argv): continue
                env = {}
                for item in Path(f'/proc/{p}/environ').read_bytes().decode().split('\0'):
                    k, sep, v = item.partition('=')
                    if sep and (k in ('PATH', 'VIRTUAL_ENV', 'LANG', 'PYTHONPATH') or k.startswith(('OPENAI_', 'SITE_', 'BOT_', 'GOOGLE_', 'GEMINI_'))): env[k] = v
                bots[name] = dict(socket=sock, cwd=str(Path(f'/proc/{p}/cwd').resolve()), argv=argv, env=env)
    REGISTRY.parent.mkdir(mode=0o700, exist_ok=True)
    os.chmod(REGISTRY.parent, 0o700)
    fd = os.open(REGISTRY, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f: json.dump(bots, f, indent=2)
    os.chmod(REGISTRY, 0o600)
    return sorted(bots)

def bot_processes(spec):
    matches = []
    for p, info in processes().items():
        if not info['name'].startswith('python'): continue
        try:
            argv = Path(f'/proc/{p}/cmdline').read_bytes().decode().rstrip('\0').split('\0')
            cwd = str(Path(f'/proc/{p}/cwd').resolve())
            if argv == spec['argv'] and cwd == spec['cwd']: matches.append(p)
        except OSError: continue
    return matches

def control(action, name):
    bots = registry_read()
    if name not in bots: raise RuntimeError('Bot no registrado. Usa --register-running mientras está ejecutándose.')
    spec = bots[name]
    # Bloqueo compartido entre comandos para impedir dos inicios simultáneos.
    with (REGISTRY.parent/'control.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        pids = bot_processes(spec)
        if action in ('stop', 'restart'):
            for pid in pids:
                # Revalidar antes de enviar señal: no matar shells ni toda la sesión.
                if pid in bot_processes(spec):
                    try: os.kill(pid, signal.SIGINT)
                    except ProcessLookupError: pass
            deadline = time.monotonic() + 20
            while bot_processes(spec) and time.monotonic() < deadline: time.sleep(.25)
            if bot_processes(spec): raise RuntimeError('El bot no terminó en 20 segundos; no se forzó su cierre ni se inició otra instancia.')
            if action == 'stop': return 'Bot detenido: '+name
        elif pids: return 'El bot ya está ejecutándose: '+name
        sock = spec['socket']
        # Con -S, tmux no crea la carpeta del socket. /tmp puede quedar vacío
        # tras reiniciar el equipo aunque el registro del bot siga guardado.
        try:
            Path(sock).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError:
            raise RuntimeError('No se pudo preparar la carpeta del socket de tmux; revisa sus permisos') from None
        exists = subprocess.run(['tmux', '-S', sock, 'has-session', '-t', '='+name], capture_output=True).returncode == 0
        args = ['tmux', '-S', sock, 'new-window' if exists else 'new-session', '-d']
        args += ['-t', '='+name] if exists else ['-s', name]
        args += ['-n', 'monitor-control']
        args += ['-c', spec['cwd']]
        for k, v in spec.get('env', {}).items(): args += ['-e', k+'='+v]
        args += [shlex.join(spec['argv'])]
        # Evitar mostrar argumentos/env si tmux rechaza el comando.
        result = subprocess.run(args, capture_output=True, text=True, timeout=10)
        if result.returncode: raise RuntimeError('tmux no pudo iniciar el bot; revisa socket y configuración privada')
        time.sleep(1)
        if not bot_processes(spec): raise RuntimeError('El proceso terminó al iniciar; revisa la ventana monitor-control en tmux.')
        return 'Bot iniciado: '+name

class Monitor:
    def __init__(self, config, output):
        self.config, self.output = config, output
        self.output.mkdir(parents=True, exist_ok=True)
        self.cache = {}
        self.expected = {}
        self.events = collections.deque()
        self.previous = {}
        self.started = time.time()

    def scan(self):
        now = time.time()
        procs = processes()
        rows, issues, seen = [], [], set()
        for sock in sockets(self.config.get('sockets', [])):
            try:
                panes = command(['tmux', '-S', sock, 'list-panes', '-a', '-F', '#{session_name}\t#{pane_id}\t#{pane_pid}\t#{pane_current_path}\t#{pane_dead}'])
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                issues.append(f'No se pudo inspeccionar socket {sock}: {e}')
                continue
            for line in panes.splitlines():
                name, pane, pid, cwd, dead = line.split('\t')
                if name in self.config.get('ignore_sessions', ['codex-commentV004', 'bot-monitor']): continue
                key = sock + ':' + pane
                seen.add(key)
                self.expected[key] = name
                botpids = [p for p in descendants(int(pid), procs) if procs[p]['name'].startswith('python')]
                notes = []
                try:
                    raw = command(['tmux', '-S', sock, 'capture-pane', '-p', '-J', '-t', pane, '-S', '-2000'])
                except (RuntimeError, subprocess.TimeoutExpired):
                    raw = ''
                    notes.append('No se pudo leer terminal')
                lines = raw.rstrip().splitlines()
                digest = hashlib.sha256(raw.encode()).hexdigest()
                old = self.cache.get(key)
                changed = now if old is None or old['digest'] != digest else old['changed']
                # Solapamiento del historial: cuenta solo líneas nuevas, nunca toda la pantalla repetida.
                new = []
                if old is not None:
                    overlap = 0
                    for size in range(min(len(old['lines']), len(lines)), 0, -1):
                        if old['lines'][-size:] == lines[:size]:
                            overlap = size
                            break
                    new = lines[overlap:] if overlap else (lines if digest != old['digest'] else [])
                self.cache[key] = dict(digest=digest, changed=changed, lines=lines)
                for l in new:
                    if ERROR.search(l): self.events.append((now, key, safe_error(l)))
                errors = list(dict.fromkeys(safe_error(l) for l in lines[-100:] if ERROR.search(l)))
                successes = sum(bool(SUCCESS.search(l)) for l in new)
                last_success = old.get('success') if old else None
                if successes: last_success = now
                self.cache[key]['success'] = last_success
                interval = self.config.get('silence_minutes', {}).get(name, 150) * 60
                cpu = sum(procs[p]['cpu'] for p in botpids)
                mem = sum(procs[p]['memory'] for p in botpids)
                state = 'ACTIVO'
                if not botpids or dead == '1': state = 'DETENIDO'
                elif errors: state = 'ADVERTENCIA'; notes.append('Errores en historial; antigüedad no siempre disponible')
                if botpids and now - changed > interval:
                    state = 'ADVERTENCIA'; notes.append('Sin cambios de terminal fuera del intervalo esperado')
                if cpu > self.config.get('cpu_percent', 80) or mem > self.config.get('memory_percent', 25):
                    state = 'ADVERTENCIA'; notes.append('Consumo elevado de recursos')
                category = None
                for p in botpids:
                    try:
                        args = Path(f'/proc/{p}/cmdline').read_bytes().decode().split('\0')
                        if '--category' in args: category = args[args.index('--category') + 1]
                    except (OSError, ValueError, IndexError): pass
                expected_category = self.config.get('expected_categories', {}).get(name)
                if expected_category and category != expected_category:
                    state = 'ADVERTENCIA'; notes.append(f'Categoría esperada {expected_category}; real {category}')
                rows.append(dict(key=key, session=name, socket=sock, pane=pane, cwd=cwd, status=state,
                                 pids=botpids, cpu_percent=round(cpu, 1), memory_percent=round(mem, 1),
                                 seconds_without_output=int(now-changed), recent_errors=errors,
                                 new_successes=successes, last_success_observed=last_success, category=category, notes=notes))
        for key, name in self.expected.items():
            if key not in seen: rows.append(dict(key=key, session=name, status='NO OBSERVABLE', notes=['Sesión desaparecida o servidor inaccesible'], recent_errors=[]))
        window = self.config.get('error_window_seconds', 300)
        while self.events and self.events[0][0] < now-window: self.events.popleft()
        limited = sum('429' in e[2] for e in self.events)
        if limited: issues.append(f'{limited} señales nuevas de HTTP 429 en los últimos {window}s')
        if not rows: issues.append('No se encontraron bots observables; comprobar permisos y sockets')
        # Detectar procesos que comparten estado por defecto.
        dirs = collections.defaultdict(list)
        for r in rows:
            if r.get('pids') and r.get('category'): dirs[r['cwd']].append(r)
        for group in dirs.values():
            if len(group) > 1:
                for r in group:
                    r['status'] = 'ADVERTENCIA'
                    r['notes'].append('Varios publicadores en la misma carpeta: comprobar aislamiento de estado y borradores')
        report = dict(timestamp=dt.datetime.now().astimezone().isoformat(), bots=rows, issues=issues,
                      api='Monitoreo pasivo. 429 indica limitación; no mide solicitudes totales ni capacidad del servidor.',
                      historical_successes='Éxitos del terminal son evidencia local; no verificación remota. Primera lectura no cuenta como evento nuevo.')
        atomic(self.output/'status.json', json.dumps(report, ensure_ascii=False, indent=2))
        table = ''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in
                       [r['session'], r['status'], r.get('cpu_percent', ''), r.get('new_successes', 0), '; '.join(r['recent_errors']+r['notes'])])+'</tr>' for r in rows)
        atomic(self.output/'dashboard.html', '<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="30"><title>Estado de bots</title><style>body{font:16px system-ui;margin:30px;background:#101923;color:#edf3fa}table{border-collapse:collapse;width:100%}td,th{border:1px solid #546477;padding:10px;text-align:left}</style><h1>Estado de bots</h1><p>'+html.escape(report['timestamp'])+'</p><p>'+html.escape(' | '.join(issues))+'</p><table><tr><th>Bot</th><th>Estado</th><th>CPU %</th><th>Éxitos nuevos</th><th>Observaciones</th></tr>'+table+'</table><p>'+html.escape(report['api'])+'</p>')
        current = {r['key']: (r['status'], tuple(r['notes']), tuple(r['recent_errors'])) for r in rows}
        if current != self.previous or issues:
            event = dict(timestamp=report['timestamp'], states={r['session']: r['status'] for r in rows}, issues=issues)
            log = self.output/'alerts.jsonl'
            if log.exists() and log.stat().st_size > 5_000_000: log.replace(self.output/'alerts.previous.jsonl')
            with log.open('a') as f: f.write(json.dumps(event, ensure_ascii=False)+'\n')
            print(json.dumps(event, ensure_ascii=False), flush=True)
        self.previous = current
        return report

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--interval', type=int, default=30)
    parser.add_argument('--config', type=Path, default=BASE/'config.json')
    parser.add_argument('--output', type=Path, default=BASE/'output')
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--register-running', action='store_true')
    actions.add_argument('--list-bots', action='store_true')
    actions.add_argument('--start', metavar='BOT')
    actions.add_argument('--stop', metavar='BOT')
    actions.add_argument('--restart', metavar='BOT')
    args = parser.parse_args()
    if args.register_running:
        print('Bots registrados: '+', '.join(register_running())); return
    if args.list_bots:
        for name in sorted(registry_read()): print(name)
        return
    for action in ('start', 'stop', 'restart'):
        if getattr(args, action):
            print(control(action, getattr(args, action))); return
    if args.interval < 5: parser.error('El intervalo mínimo es 5 segundos')
    config = json.loads(args.config.read_text())
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output/'monitor.lock').open('w') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: parser.error('Ya hay un monitor usando esta salida')
        monitor = Monitor(config, args.output)
        while True:
            try: monitor.scan()
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
                atomic(args.output/'status.json', json.dumps({'timestamp': dt.datetime.now().astimezone().isoformat(), 'monitor_error': str(e)}))
                print('Error de monitor:', e, flush=True)
            if args.once: break
            time.sleep(args.interval)

if __name__ == '__main__':
    try: main()
    except KeyboardInterrupt: pass
