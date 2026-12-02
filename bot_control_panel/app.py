#!/usr/bin/env python3
"""Panel local de FTPV; los bots solo se activan por una acción explícita."""
import argparse
import ipaddress
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import threading
import time
from urllib.parse import urlsplit

from flask import Flask, jsonify, redirect, render_template, request, session
from flask.sessions import SecureCookieSessionInterface
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.serving import make_server

import catalog
import responses
import publication_stats
import bot_accounts
import service_bots

BASE = Path(__file__).resolve().parent
PRIVATE = BASE / 'private'
SETTINGS = PRIVATE / 'settings.json'
POOL = ThreadPoolExecutor(max_workers=1)
JOBS, REMOTE, PREVIEWS = {}, {}, {}
LOCK = threading.RLock()
ATTEMPTS = {}
PUBLICATION_STATS = publication_stats.Statistics()

class TunnelSessionInterface(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return request.is_secure or super().get_cookie_secure(app)

class LocalProxyHeaders:
    """Solo confiar en el protocolo reenviado por el túnel del mismo equipo."""
    def __init__(self, application):
        self.application = application
        self.proxy = ProxyFix(application, x_for=0, x_proto=1, x_host=0, x_port=0, x_prefix=0)

    def __call__(self, environ, start_response):
        try:
            local = ipaddress.ip_address(environ.get('REMOTE_ADDR', '')).is_loopback
        except ValueError:
            local = False
        local = local or getattr(environ.get('werkzeug.socket'), 'family', None) == socket.AF_UNIX
        handler = self.proxy if local else self.application
        return handler(environ, start_response)

def private_json(path, data):
    path.parent.mkdir(mode=0o700, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    temporary.replace(path)

def settings():
    return json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}

def initialize():
    catalog.bootstrap()
    if not SETTINGS.exists():
        password = secrets.token_urlsafe(15)
        private_json(SETTINGS, dict(secret=secrets.token_hex(32), password_hash=generate_password_hash(password)))
        path = PRIVATE / 'acceso.txt'
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write('Usuario: admin\nContraseña: ' + password + '\n')
    source = catalog.DESKTOP / 'bot_publica/.private/bot.cookies'
    if not source.exists():
        source = source.with_name('session.cookies')
    data = settings()
    if source.exists() and not data.get('moderation'):
        data['moderation'] = dict(session_cookies=str(source))
        private_json(SETTINGS, data)

def audit(action, bot='', **details):
    event = dict(timestamp=datetime.now(timezone.utc).isoformat(), action=action, bot=bot, **details)
    fd = os.open(PRIVATE / 'audit.jsonl', os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, 'a') as f:
        f.write(json.dumps(event, ensure_ascii=False) + '\n')

def redact(text):
    values = []
    shared_env = catalog.DESKTOP / '.env'
    if shared_env.exists():
        values.extend(l.split('=', 1)[1].strip().strip('\"\'') for l in shared_env.read_text().splitlines()
                      if '=' in l and any(k in l.split('=', 1)[0].upper() for k in ('KEY', 'SECRET', 'TOKEN', 'PASSWORD')))
    for entry in catalog.monitor.registry_read().values():
        values.extend(v for k, v in entry.get('env', {}).items() if any(s in k.upper() for s in ('KEY', 'SECRET', 'TOKEN', 'PASSWORD')))
        root = Path(entry['cwd'])
        p = root / '.env'
        if p.exists():
            values.extend(l.split('=', 1)[1].strip().strip('\"\'') for l in p.read_text().splitlines() if '=' in l and any(k in l.split('=', 1)[0].upper() for k in ('KEY', 'SECRET', 'TOKEN', 'PASSWORD')))
        for filename in ('account.txt', 'accounts.txt', 'publisher_account.txt', 'users.txt'):
            p = root / filename
            if p.exists():
                values.extend(l.partition('|')[2].strip() for l in p.read_text().splitlines() if '|' in l)
    values.append(settings().get('moderation', {}).get('password', ''))
    for value in sorted(set(values), key=len, reverse=True):
        if value:
            text = text.replace(value, '[oculto]')
    text = re.sub(r'(?i)(Bearer\s+)[^\s\"\']+', r'\1[oculto]', text)
    text = re.sub(r'(?i)((?:password|api_key|access_token|secret)[\"\']?\s*[:=]\s*[\"\']?)[^\s\"\',}]+', r'\1[oculto]', text)
    return text

def logs(name):
    entry = catalog.spec(name)
    unit = catalog.SYSTEMD_UNITS.get(name)
    if unit:
        import subprocess
        try:
            result = subprocess.run(['journalctl', '--user', '-u', unit, '-n', '120', '--no-pager'], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            result = None
        if result and result.returncode == 0 and result.stdout.strip() and '-- No entries --' not in result.stdout:
            return redact(result.stdout)[-24000:]
    args = ['tmux', '-S', entry['socket']]
    result = catalog.monitor.command(args + ['list-panes', '-s', '-t', '=' + name, '-F', '#{pane_id}'])
    chunks = []
    for pane in result.splitlines():
        chunks.append(catalog.monitor.command(args + ['capture-pane', '-p', '-J', '-t', pane, '-S', '-120']))
    return redact('\n'.join(chunks))[-24000:]

def submit(fn, action, bot=''):
    identifier = secrets.token_urlsafe(16)
    with LOCK:
        # Evitar repetir una eliminación/arranque mientras su trabajo sigue pendiente.
        if any(j['status'] in ('queued', 'running') and j['action'] == action and j['bot'] == bot for j in JOBS.values()):
            raise ValueError('Esta operación ya está en curso')
        JOBS[identifier] = dict(id=identifier, status='queued', action=action, bot=bot, result=None)
    def run():
        JOBS[identifier]['status'] = 'running'
        try:
            result = fn()
            JOBS[identifier].update(status='done', result=result)
            audit(action, bot, status='done')
        except Exception as exc:
            # No mostrar respuestas HTTP ni trazas que puedan contener credenciales.
            message = redact(str(exc)) if isinstance(exc, (ValueError, RuntimeError)) else 'Fallo de conexión o del proceso; consulta los registros'
            JOBS[identifier].update(status='error', error=message[:600])
            audit(action, bot, status='error', detail=message[:600])
    POOL.submit(run)
    return identifier

def create_app(test_config=None):
    app = Flask(__name__)
    public_urls = settings().get('public_urls', [])
    public_hosts = [urlsplit(url).hostname for url in public_urls if urlsplit(url).hostname]
    app.config.update(SECRET_KEY=settings().get('secret', secrets.token_hex(32)), SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE='Strict', MAX_CONTENT_LENGTH=32768,
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=12), PANEL_HOSTS=public_hosts)
    if test_config:
        app.config.update(test_config)
        app.config['PANEL_HOSTS'] = list(set(public_hosts + test_config.get('PANEL_HOSTS', [])))
    app.session_interface = TunnelSessionInterface()
    app.wsgi_app = LocalProxyHeaders(app.wsgi_app)

    @app.before_request
    def protect():
        # Evita DNS rebinding y peticiones cruzadas. Acceso local por defecto.
        host = request.host.split(':')[0].lower()
        saved_hosts = {urlsplit(url).hostname for url in settings().get('public_urls', [])}
        allowed = {'localhost', '127.0.0.1', *app.config.get('PANEL_HOSTS', []), *saved_hosts}
        if host not in allowed:
            return jsonify(error='Host no autorizado'), 403
        if request.path not in ('/login',) and not request.path.startswith('/static/') and not session.get('authenticated'):
            if request.path.startswith('/api/'):
                return jsonify(error='Inicia sesión'), 401
            return redirect('/login')
        if request.method == 'POST' and request.path != '/login':
            if not secrets.compare_digest(request.headers.get('X-CSRF-Token', ''), session.get('csrf', '!')):
                return jsonify(error='Sesión inválida; recarga el panel'), 403
            if request.headers.get('Origin') and request.headers['Origin'] != request.host_url.rstrip('/'):
                return jsonify(error='Origen inválido'), 403

    @app.after_request
    def headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        return response

    @app.errorhandler(ValueError)
    def validation(exc):
        return jsonify(error=redact(str(exc))), 400

    @app.errorhandler(Exception)
    def failure(exc):
        from werkzeug.exceptions import HTTPException
        if isinstance(exc, HTTPException):
            return jsonify(error=exc.description), exc.code
        app.logger.error('Fallo de operación: %s', type(exc).__name__)
        return jsonify(error='La operación falló. Consulta el registro del bot o vuelve a cargar.'), 500

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        error = ''
        if request.method == 'POST':
            if not secrets.compare_digest(request.form.get('csrf', ''), session.get('login_csrf', '!')):
                return 'Recarga el formulario de acceso', 403
            origin = request.headers.get('Origin')
            if origin and origin not in ('null', request.host_url.rstrip('/')):
                return 'Origen inválido', 403
            address = request.remote_addr
            recent = [t for t in ATTEMPTS.get(address, []) if time.time() - t < 300]
            if len(recent) >= 10:
                return render_template('login.html', error='Espera cinco minutos antes de volver a intentarlo', csrf=session.get('login_csrf')), 429
            ATTEMPTS[address] = recent + [time.time()]
            if request.form.get('username') == 'admin' and check_password_hash(settings().get('password_hash', ''), request.form.get('password', '')):
                session.clear()
                session.update(authenticated=True, csrf=secrets.token_urlsafe(32))
                session.permanent = True
                ATTEMPTS.pop(address, None)
                return redirect('/')
            error = 'Usuario o contraseña incorrectos'
        session.setdefault('login_csrf', secrets.token_urlsafe(32))
        return render_template('login.html', error=error, csrf=session['login_csrf'])

    @app.get('/')
    def index():
        return render_template('index.html', csrf=session['csrf'])

    @app.post('/api/logout')
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.get('/api/bots')
    def bots():
        entries = catalog.visible_bots()
        pids = catalog.running_many(entries)
        listed = [catalog.summary(k, v, pids[k]) for k, v in entries.items()]
        listed.extend(service_bots.summary(name) for name in service_bots.SERVICES)
        return jsonify(bots=listed, moderation=bool(settings().get('moderation')))

    @app.route('/api/publication-stats', methods=['GET', 'POST'])
    def publication_counts():
        entry = catalog.spec(publication_stats.BOT)
        return jsonify(PUBLICATION_STATS.snapshot(entry['cwd'], force=request.method == 'POST'))

    @app.get('/api/bots/<name>/accounts')
    def get_accounts(name):
        return jsonify(bot_accounts.view(name, app.secret_key))

    @app.post('/api/bots/<name>/accounts')
    def save_accounts(name):
        catalog.spec(name)
        payload = request.get_json()
        secret = app.secret_key
        return jsonify(job=submit(lambda: bot_accounts.save(name, payload, secret), 'accounts', name)), 202

    @app.post('/api/bots/<name>/<action>')
    def control(name, action):
        if action not in ('start', 'stop', 'restart'):
            raise ValueError('Acción desconocida')
        if name in service_bots.SERVICES:
            operation = lambda: service_bots.control(action, name)
        else:
            catalog.spec(name)
            operation = lambda: catalog.control(action, name)
        return jsonify(job=submit(operation, action, name)), 202

    @app.get('/api/jobs/<identifier>')
    def job(identifier):
        if identifier not in JOBS:
            return jsonify(error='Operación desconocida'), 404
        return jsonify(JOBS[identifier])

    @app.get('/api/bots/<name>/logs')
    def terminal(name):
        if name in service_bots.SERVICES:
            return jsonify(text=redact(service_bots.logs(name))[-24000:])
        catalog.spec(name)
        try:
            output = logs(name)
        except RuntimeError:
            output = 'Este bot todavía no tiene una sesión de tmux.'
        return jsonify(text=output)

    @app.get('/api/bots/<name>/responses')
    def history(name):
        local = responses.local_history(name)
        cached = [r for r in REMOTE.values() if r['bot'] == name]
        represented = {(r['article'], responses.normalize(r['text'])) for r in cached}
        local = [r for r in local if (r['article'], responses.normalize(r['text'])) not in represented]
        post_ids, _ = responses.known_ids(name)
        return jsonify(responses=responses.analyze(cached + local), known_posts=sorted(post_ids, reverse=True),
                       note='El historial de algunas versiones solo conserva IDs. Carga un artículo para consultar sus textos en el sitio.')

    @app.get('/api/bots/<name>/options')
    def options(name):
        return jsonify(catalog.options(name))

    @app.post('/api/bots/<name>/options')
    def save_options(name):
        result = catalog.save_options(name, request.json)
        audit('options', name)
        return jsonify(message=result)

    CONFIG_FIELDS = {'categories', 'max_articles', 'max_replies_per_run', 'interval_seconds', 'login_interval_seconds',
                     'watch_seconds', 'reply_templates', 'article_urls', 'comment_selector', 'welcome_template', 'reply_template', 'excerpt_length'}

    def config_file(name):
        entry = catalog.spec(name)
        argv = entry['argv']
        filename = argv[argv.index('--config') + 1] if '--config' in argv else 'config.json'
        path = (Path(entry['cwd']) / filename).resolve()
        if not path.is_relative_to(Path(entry['cwd']).resolve()):
            raise ValueError('Configuración fuera de la carpeta del bot')
        return path

    @app.get('/api/bots/<name>/config')
    def get_config(name):
        path = config_file(name)
        if not path.exists():
            return jsonify(fields={})
        data = json.loads(path.read_text())
        return jsonify(fields={k: v for k, v in data.items() if k in CONFIG_FIELDS})

    @app.post('/api/bots/<name>/config')
    def save_config(name):
        if catalog.running(catalog.spec(name)):
            raise ValueError('Detén el bot antes de editar su configuración')
        payload = request.json.get('fields', {})
        if not isinstance(payload, dict) or set(payload) - CONFIG_FIELDS:
            raise ValueError('Campo no permitido')
        path = config_file(name)
        data = json.loads(path.read_text())
        for k, v in payload.items():
            if k not in data:
                raise ValueError('Este bot no utiliza ese campo')
            if type(data[k]) is int and (type(v) is not int or v < 1):
                raise ValueError(k + ': debe ser un entero positivo')
            if isinstance(data[k], list) and (not isinstance(v, list) or not all(isinstance(i, str) and i.strip() for i in v)):
                raise ValueError(k + ': usa una línea de texto por elemento')
            if isinstance(data[k], str) and (not isinstance(v, str) or not v.strip()):
                raise ValueError(k + ': introduce texto')
            if k in ('categories', 'reply_templates') and not v:
                raise ValueError(k + ': añade al menos un elemento')
            if k == 'reply_templates':
                for text in v:
                    catalog.validate_text(text)
            if k in ('welcome_template', 'reply_template'):
                catalog.validate_text(v)
            if k == 'article_urls':
                for url in v:
                    responses.safe_url(url)
            data[k] = v
        private_json(path, data)
        audit('config', name)
        return jsonify(message='Configuración guardada')

    @app.post('/api/articles')
    def articles():
        page = int(request.json.get('page', 1))
        if not 1 <= page <= 10000:
            raise ValueError('Página inválida')
        return jsonify(job=submit(lambda: responses.articles(page), 'articles', str(page))), 202

    @app.post('/api/bots/<name>/sync')
    def sync(name):
        catalog.spec(name)
        post_id = int(request.json.get('post_id', 0))
        def run():
            rows = responses.remote_history(name, post_id)
            for k in list(REMOTE):
                if REMOTE[k]['bot'] == name and REMOTE[k]['post_id'] == post_id:
                    del REMOTE[k]
            for row in rows:
                REMOTE[(name, row['comment_id'])] = row
            return dict(count=len(rows))
        return jsonify(job=submit(run, 'sync', name)), 202

    @app.get('/api/settings')
    def get_settings():
        data = settings()
        welcome = catalog.DESKTOP / 'welcome_bot/bot_BienvenidaFTPV/config.json'
        config = json.loads(welcome.read_text()) if welcome.exists() else json.loads(welcome.with_name('config.example.json').read_text())
        return jsonify(moderation_email=data.get('moderation', {}).get('email', ''), moderation_configured=bool(data.get('moderation')),
                       welcome=dict(email=config['admin_account']['email'], display_name=config['admin_account']['display_name'],
                                    role_selector=config['role_selector'], admin_role_selector=config['admin_role_selector'],
                                    welcome_template=config['welcome_template'], reply_template=config['reply_template']))

    @app.post('/api/settings')
    def save_settings():
        payload = request.json
        data = settings()
        kind = payload.get('kind')
        if kind == 'password':
            password = payload.get('password', '')
            if len(password) < 12:
                raise ValueError('Usa una contraseña de al menos 12 caracteres')
            data['password_hash'] = generate_password_hash(password)
            private_json(SETTINGS, data)
        elif kind == 'moderation':
            if '@' not in payload.get('email', '') or not payload.get('password'):
                raise ValueError('Indica correo y contraseña de la cuenta de moderación')
            data['moderation'] = dict(email=payload['email'].strip(), password=payload['password'])
            private_json(SETTINGS, data)
        elif kind == 'welcome':
            entry = catalog.spec('welcome_bot')
            if catalog.running(entry):
                raise ValueError('Detén el bot de bienvenida antes de cambiar su cuenta')
            path = Path(entry['cwd']) / 'config.json'
            config = json.loads((path if path.exists() else path.with_name('config.example.json')).read_text())
            for field in ('role_selector', 'admin_role_selector', 'welcome_template', 'reply_template'):
                if not payload.get(field, '').strip():
                    raise ValueError('Completa todos los campos de bienvenida')
                config[field] = payload[field].strip()
                if field in ('welcome_template', 'reply_template'):
                    catalog.validate_text(config[field])
            if '@' not in payload.get('email', ''):
                raise ValueError('Correo inválido')
            config['admin_account'] = dict(email=payload['email'].strip(), display_name=payload.get('display_name') or 'FTPV', password_env='FTPV_ADMIN_PASSWORD')
            registry = catalog.monitor.registry_read()
            if payload.get('password'):
                registry['welcome_bot']['env']['FTPV_ADMIN_PASSWORD'] = payload['password']
            if not registry['welcome_bot']['env'].get('FTPV_ADMIN_PASSWORD') and not config.get('session_cookies'):
                raise ValueError('Configura la contraseña administradora')
            private_json(path, config)
            catalog.write_registry(registry)
        else:
            raise ValueError('Configuración desconocida')
        audit('settings', kind)
        return jsonify(ok=True)

    @app.post('/api/bots/<name>/delete-preview')
    def delete_preview(name):
        identifier = int(request.json.get('comment_id', 0))
        row = REMOTE.get((name, identifier))
        if not row:
            raise ValueError('Carga el comentario desde el sitio antes de eliminarlo')
        credentials = settings().get('moderation')
        if not credentials:
            raise ValueError('Configura la cuenta de moderación en Ajustes')
        def run():
            moderation = responses.Moderation(**credentials)
            try:
                moderation.login()
                moderation.verify(row)
                moderation.locate(row)
            finally:
                moderation.session.close()
            token = secrets.token_urlsafe(24)
            PREVIEWS[token] = dict(row=dict(row), expires=time.time() + 300)
            return dict(token=token, text=row['text'], comment_id=identifier)
        return jsonify(job=submit(run, 'delete-preview', name)), 202

    @app.post('/api/delete')
    def delete():
        token = request.json.get('token', '')
        preview = PREVIEWS.pop(token, None)
        if not preview or preview['expires'] < time.time():
            raise ValueError('La confirmación caducó; comprueba el comentario otra vez')
        row = preview['row']
        credentials = settings().get('moderation')
        def run():
            moderation = responses.Moderation(**credentials)
            try:
                moderation.login()
                result = moderation.delete(row)
            finally:
                moderation.session.close()
            REMOTE.pop((row['bot'], row['comment_id']), None)
            audit('delete-comment', row['bot'], comment_id=row['comment_id'], post_id=row['post_id'], text_hash=responses.key(row['text']))
            return result
        return jsonify(job=submit(run, 'delete', row['bot'])), 202

    return app

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--tcp', action='store_true', help='Habilitar explícitamente el acceso TCP local')
    parser.add_argument('--unix-socket', type=Path, default=PRIVATE / 'panel.sock')
    parser.add_argument('--allow-host', action='append', default=[])
    args = parser.parse_args()
    initialize()
    application = create_app({'PANEL_HOSTS': args.allow_host})
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    if args.tcp:
        server = make_server(args.host, args.port, application, threaded=True)
        address = f'http://{args.host}:{args.port}'
    else:
        path = args.unix_socket.resolve()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.exists():
            if not stat.S_ISSOCK(path.stat().st_mode):
                parser.exit(1, 'La ruta del socket ya contiene un archivo; no se modificó.\n')
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                connection.connect(str(path))
            except ConnectionRefusedError:
                pass  # Socket de una ejecución anterior; Werkzeug lo sustituye.
            else:
                parser.exit(1, 'El panel ya está escuchando en este socket.\n')
            finally:
                connection.close()
        server = make_server('unix://' + str(path), 0, application, threaded=True)
        os.chmod(path, 0o600)
        address = 'socket local ' + str(path)
    print(f'Panel listo: {address}. Credenciales: {PRIVATE / "acceso.txt"}', flush=True)
    server.serve_forever()
