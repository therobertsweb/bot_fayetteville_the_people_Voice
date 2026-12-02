"""Comprobar configuración, acceso y fuentes sin generar ni publicar contenido."""
import contextlib
from concurrent.futures import ThreadPoolExecutor, as_completed
import http.cookiejar
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import catalog
from generation_control import generation_api_key
from shared_env import load_shared_env

def entry_for(name):
    entries = catalog.monitor.registry_read()
    definition = next(row for row in catalog.BOTS if row[0] == name)
    _, folder, script, args = definition
    entry = entries.get(name, dict(argv=[sys.executable, '-u', script, *args], env={}))
    entry['cwd'] = str(catalog.DESKTOP / folder)
    entry['argv'][0] = catalog.interpreter(entry) or sys.executable
    return entry

def check(name):
    entry = entry_for(name)
    root = Path(entry['cwd'])
    os.environ.update(entry.get('env', {}))
    load_shared_env(root.relative_to(catalog.DESKTOP).as_posix(), override_scope=True)
    os.environ.update(entry.get('env', {}))
    os.chdir(root)
    sys.path.insert(0, str(root))
    script = next(arg for arg in entry['argv'] if arg.endswith('.py'))
    options = entry['argv']
    def value(flag, default):
        return options[options.index(flag)+1] if flag in options else default
    if name in ('bot_publica_10min', 'codex-publica-bot'):
        script = 'site_adapter.py'
    module_spec = importlib.util.spec_from_file_location('verified_bot', root / script)
    module = importlib.util.module_from_spec(module_spec)
    sys.modules[module_spec.name] = module
    module_spec.loader.exec_module(module)
    import requests
    if name.startswith('elecciones_'):
        from ELECCIONES.accounts import read_accounts, assignments
        from ELECCIONES.publishing import Client
        groups = assignments(read_accounts(root / value('--accounts', 'users.txt')), root / '.private/account-assignments.json')
        accounts = groups[name.removeprefix('elecciones_')]
        for account in accounts:
            client = Client(account, root / '.private')
            try:
                client.login()
            finally:
                client.close()
        return dict(access=True, configuration=True, authenticated_accounts=len(accounts))
    if name not in ('bot_diferenciador', 'responder-comentario', 'welcome_bot', 'bot_publica_10min', 'codex-publica-bot'):
        from dotenv import load_dotenv
        load_dotenv(root / value('--env-file', '.env'))
        if name == 'publisher_Experience':
            load_dotenv(root.parent / 'publisher_Library' / '.env')
        load_dotenv(catalog.DESKTOP / '.env')
        # Consulta de solo lectura: validar la clave y el acceso al modelo.
        provider = os.getenv('TEXT_GENERATION_PROVIDER', '').strip().lower()
        if provider == 'deepseek':
            key = os.getenv('DEEPSEEK_API_KEY', '').strip()
            if not key:
                raise RuntimeError('Falta DEEPSEEK_API_KEY')
            model = os.getenv('DEEPSEEK_MODEL', 'deepseek-flash')
            result = requests.get('https://api.deepseek.com/models',
                                  headers={'Authorization': 'Bearer ' + key}, timeout=30)
            result.raise_for_status()
            if not any(item.get('id') == model for item in result.json().get('data', [])):
                raise RuntimeError('El modelo DeepSeek configurado no está disponible')
        elif not provider:
            key = generation_api_key()
            model = os.getenv('OPENAI_MODEL', 'gpt-4o-mini')
            result = requests.get('https://api.openai.com/v1/models/' + __import__('urllib.parse', fromlist=['quote']).quote(model, safe=''),
                                  headers={'Authorization': 'Bearer ' + key}, timeout=30)
            result.raise_for_status()
            if result.json().get('id') != model:
                raise RuntimeError('El modelo configurado no está disponible')
        else:
            generation_api_key()
    if name in ('bot_diferenciador', 'responder-comentario'):
        config = module.load_config(root / value('--config', 'config.json'))
        site = module.Site(config['base_url'])
        page = site.login(config['accounts'][0])
        for template in config['reply_templates']:
            module.validate_text(template)
        site.account_name(page)
        return dict(access=True, configuration=True, configured_accounts=len(config['accounts']), authenticated_accounts=1)
    if name == 'welcome_bot':
        config = module.load_config(root / 'config.json')
        import responses
        client = responses.Moderation(session_cookies=config.get('session_cookies'))
        client.login()
        module.message(dict(author='Usuario', body='Comentario de prueba'), config)
        return dict(access=True, configuration=True)
    if name in ('bot_publica_10min', 'codex-publica-bot'):
        # Leer el panel sin actualizar cookies ni la base de datos del bot.
        from publication_stats import publisher_cookies
        # Both scheduling CLIs use the shared reviewed_adapter in 10min.
        source = publisher_cookies(catalog.DESKTOP / 'bot_publica_10min')
        # MozillaCookieJar and curl serialize session expiry differently.
        # Reuse the reader which normalizes session cookies and checks admin role.
        import responses
        client = responses.Moderation(session_cookies=str(source))
        try:
            client.login()
        finally:
            client.session.close()
        return dict(access=True, configuration=True)
    if name in ('bot_negativos', 'comment_v004'):
        accounts = module.read_accounts(root / value('--accounts', 'accounts.txt'))
        client = requests.Session()
        base = os.getenv('SITE_BASE_URL', 'https://fayettevillethepeoplevoice.com')
        payload = module.login(client, base, accounts[0].email, accounts[0].password)
        result = client.get(base+'/api/v1/posts',params={'page':1},timeout=30)
        result.raise_for_status()
        if 'data' not in result.json():
            raise RuntimeError('Lista de artículos inválida')
        generation_api_key()
        return dict(access=True, configuration=True, source=True, configured_accounts=len(accounts), authenticated_accounts=1)
    if name in ('publisher_forbes', 'publisher_propublica'):
        items = module.fetch_stories(value('--feed-url', module.FEED_URL))
        if not items:
            raise RuntimeError('El RSS del medio no contiene artículos')
        if not any(flag in options for flag in ('--send-drafts', '--publish')):
            return dict(access=True, configuration=True, source=True, items=len(items), mode='local')
        client = module.DraftClient(value('--base-url', 'https://fayettevillethepeoplevoice.com'),
                                    root / value('--publisher-account', 'publisher_account.txt'))
        account = client.login()
        return dict(access=True, configuration=True, source=True, items=len(items), mode='site_draft', **account)
    account = root / value('--publisher-account', 'publisher_account.txt')
    if name == 'publisher_Experience':
        client = module.DraftClient(account)
        client.login()
        events = module.fetch_events(client.client, days=3)
        return dict(access=True, configuration=True, source=True, items=len(events))
    email, password = module.read_account(account)
    client = requests.Session()
    base = value('--base-url', 'https://fayettevillethepeoplevoice.com')
    response = client.post(base+'/api/v1/auth/login',json=dict(email=email,password=password),timeout=30)
    response.raise_for_status()
    if not response.json().get('access_token'):
        raise RuntimeError('La API no devolvió token')
    generation_api_key()
    if name in ('publisher_forbes', 'publisher_propublica'):
        items = module.fetch_stories(value('--feed-url', module.FEED_URL))
    elif name == 'publisher_conspiration':
        items = module.fetch_stories(module.FEED_URL)
    elif name == 'publicher_localnews':
        items = module.fetch_local_news(72)
    elif name == 'publisher_Library':
        items = module.fetch_events(3)
    else:
        items = module.fetch_trends(value('--engine','bing'),value('--country','US'),value('--region','all'),
                                   value('--trend-category','health'),value('--period','day'))
    return dict(access=True, configuration=True, source=True, items=len(items))

def worker(name):
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            result = check(name)
        result.update(ok=True)
    except Exception as exc:
        import requests
        code = getattr(getattr(exc, 'response', None), 'status_code', None)
        if isinstance(exc, requests.RequestException):
            host = __import__('urllib.parse',fromlist=['urlsplit']).urlsplit(getattr(getattr(exc,'request',None),'url','')).hostname
            issue = 'HTTP '+str(code)+' en '+str(host) if code else 'Fallo de conexión: '+type(exc).__name__
        else:
            issue = type(exc).__name__ + ': ' + str(exc)[:160]
        result = dict(ok=False, error=issue)
    print(json.dumps(result))

def main(names):
    path = BASE / 'private' / 'bot-verification.json'
    report = json.loads(path.read_text()) if path.exists() else {'bots': {}}
    report['checked_at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    def run(name):
        # Space out authentication checks across this shared site/IP.
        time.sleep(15)
        entry = entry_for(name)
        result = subprocess.run([entry['argv'][0], '-B', __file__, '--worker', name],env={**os.environ,**entry.get('env',{})},
                                capture_output=True,text=True,timeout=150)
        try:
            checked = json.loads(result.stdout.strip())
            checked['checked_at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
            if checked.get('ok') and not name.startswith('elecciones_') and name not in ('bot_diferenciador', 'responder-comentario', 'welcome_bot', 'bot_publica_10min', 'codex-publica-bot'):
                checked['generation_access'] = True
            return name, checked
        except ValueError:
            return name, dict(ok=False,error='La comprobación no devolvió resultado')
    # All bots use the same site/IP. Avoid concurrent login bursts.
    with ThreadPoolExecutor(max_workers=1) as pool:
        tasks = {pool.submit(run, name): name for name in names}
        for task in as_completed(tasks):
            try:
                name, result = task.result()
                report['bots'][name] = result
                print(name, json.dumps(result), flush=True)
            except Exception as exc:
                name = tasks[task]
                report['bots'][name] = dict(ok=False, error='Comprobación incompleta: ' + type(exc).__name__)
                print(name, report['bots'][name]['error'], flush=True)
    import app
    app.private_json(path, report)

if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--worker':
        worker(sys.argv[2])
    else:
        names = sys.argv[1:] or list(catalog.NAMES)
        if set(names) - catalog.NAMES.keys():
            raise SystemExit('Bot desconocido')
        main(names)
