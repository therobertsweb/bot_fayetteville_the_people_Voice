"""Editar cuentas configuradas sin devolver contraseñas al navegador."""
import fcntl
import hashlib
import hmac
import http.cookiejar
import json
import os
from pathlib import Path
import tempfile

import requests

import catalog
import responses
from admin_account import read_account, save_account

ADMIN_BOTS = {'bot_publica_10min', 'codex-publica-bot', 'welcome_bot'}


def source(name, entry):
    root, argv = Path(entry['cwd']), entry['argv']
    def option(flag, default):
        return argv[argv.index(flag) + 1] if flag in argv else default
    if name in ADMIN_BOTS:
        if name in ('bot_publica_10min', 'codex-publica-bot'):
            if name == 'codex-publica-bot':
                publisher = catalog.monitor.registry_read().get('bot_publica_10min')
                root = Path(publisher['cwd']) if publisher else catalog.DESKTOP / 'bot_publica_10min'
            return dict(kind='admin', path=root / 'account.txt', cookie_path=root / '.private/session.cookies',
                        persistent=True, minimum=1, maximum=1)
        return dict(kind='admin', path=root / '.private/session.cookies', minimum=1, maximum=1)
    if name in ('bot_diferenciador', 'responder-comentario'):
        config_path = root / option('--config', 'config.json')
        config = json.loads(config_path.read_text())
        if config.get('accounts_file'):
            return dict(kind='file', path=(config_path.parent / config['accounts_file']).resolve(), minimum=2, maximum=50)
        return dict(kind='config', path=config_path, minimum=2, maximum=50)
    if '--accounts' in argv:
        return dict(kind='file', path=(root / option('--accounts', 'accounts.txt')).resolve(), minimum=3 if name.startswith('elecciones_') else 1, maximum=50)
    if '--publisher-account' in argv or name == 'publisher_Experience':
        return dict(kind='file', path=(root / option('--publisher-account', 'publisher_account.txt')).resolve(), minimum=1, maximum=1)
    raise ValueError('Este bot no tiene un editor de cuentas disponible')


def _load(name, entry):
    info = source(name, entry)
    path = info['path']
    content = path.read_bytes() if path.exists() else b''
    if info['kind'] == 'admin':
        saved = read_account(path, allow_empty=True) if info.get('persistent') else None
        records = [saved or dict(email=entry.get('admin_email', ''), password='')]
        if name == 'welcome_bot':
            config_path = Path(entry['cwd']) / 'config.json'
            config_bytes = config_path.read_bytes()
            records[0]['email'] = json.loads(config_bytes)['admin_account']['email']
            content += config_bytes
        content += entry.get('admin_email', '').encode()
    elif info['kind'] == 'config':
        data = json.loads(content)
        records = [dict(email=row['email'], password=row.get('_password') or entry.get('env', {}).get(row.get('password_env', ''), ''), original=row)
                   for row in data.get('accounts', [])]
        # Las contraseñas de configuración pueden estar en el registro privado.
        content += json.dumps(entry.get('env', {}), sort_keys=True).encode()
    else:
        records = []
        for line in content.decode('utf-8-sig').splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            email, separator, password = line.strip().partition('|')
            if not separator:
                raise ValueError('El archivo de cuentas tiene un formato inválido')
            records.append(dict(email=email.strip(), password=password.strip()))
    return info, content, records


def version(info, content, secret):
    return hmac.new(secret.encode(), str(info['path']).encode() + b'\0' + content, hashlib.sha256).hexdigest()


def view(name, secret):
    entry = catalog.spec(name)
    info, content, records = _load(name, entry)
    shared, shared_active = [], []
    for other, candidate in catalog.monitor.registry_read().items():
        if other == name or other not in catalog.NAMES:
            continue
        try:
            if source(other, candidate)['path'].resolve() == info['path'].resolve():
                shared.append(catalog.NAMES[other][0])
                if catalog.running(candidate):
                    shared_active.append(catalog.NAMES[other][0])
        except (OSError, ValueError, KeyError, IndexError):
            continue
    return dict(kind=info['kind'], version=version(info, content, secret), minimum=info['minimum'], maximum=info['maximum'],
                persistent=bool(info.get('persistent')),
                active=bool(catalog.running(entry)) or bool(shared_active), shared_with=shared, shared_active=shared_active,
                accounts=[dict(id=str(index), email=row['email'], has_password=bool(row['password'])) for index, row in enumerate(records)])


def atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            file.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _admin_session(email, password):
    client = responses.Moderation(email=email, password=password)
    try:
        client.login()
        page = client.page('GET', '/admin/users')
        profile = page.select_one('a[href^="/auth/profile/"]')
        identifier = profile['href'].rstrip('/').split('/')[-1] if profile else None
        card = next((card for card in page.select('.user-card') if identifier and
                     card.select_one(f'a[href="/admin/users/{identifier}/posts"]')), None)
        role = card.select_one('.user-role') if card else None
        if not role or role.get_text(' ', strip=True).casefold() != 'admin':
            raise ValueError('La cuenta no tiene acceso administrador confirmado')
        jar = http.cookiejar.MozillaCookieJar()
        for cookie in client.session.cookies:
            jar.set_cookie(cookie)
        # Serializar mediante CookieJar sin guardar nunca la contraseña.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'session.cookies'
            jar.save(str(path), ignore_discard=True, ignore_expires=True)
            return path.read_text()
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else None
        if code == 429:
            raise ValueError('El sitio limitó temporalmente los accesos (HTTP 429). La cuenta no se guardó; espera unos minutos antes de volver a guardar. No es una confirmación de contraseña incorrecta.') from None
        if code is not None and code >= 500:
            raise ValueError('El sitio no está disponible temporalmente. La cuenta no se guardó; vuelve a intentarlo cuando se recupere.') from None
        raise ValueError('El sitio rechazó el acceso administrador (HTTP ' + str(code) + '). La cuenta no se guardó.') from None
    except (requests.RequestException, RuntimeError, ValueError):
        raise ValueError('No se pudo confirmar el acceso administrador. Revisa el correo, la contraseña y la conexión.') from None
    finally:
        client.session.close()


def save(name, payload, secret):
    if not isinstance(payload, dict) or not isinstance(payload.get('accounts'), list):
        raise ValueError('Datos de cuentas inválidos')
    with (catalog.monitor.REGISTRY.parent / 'control.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        bots = catalog.monitor.registry_read()
        if name not in bots:
            raise ValueError('Bot desconocido')
        entry = bots[name]
        if catalog.running(entry):
            raise ValueError('Detén el bot antes de cambiar sus cuentas')
        info, content, previous = _load(name, entry)
        affected = {name}
        for other, candidate in bots.items():
            if other not in catalog.NAMES or other == name:
                continue
            try:
                shared = source(other, candidate)['path'].resolve() == info['path'].resolve()
            except (OSError, ValueError, KeyError, IndexError):
                continue
            if shared:
                if catalog.running(candidate):
                    raise ValueError('Detén también ' + catalog.NAMES[other][0] + ': comparte estas cuentas')
                affected.add(other)
        supplied_version = payload.get('version')
        if not isinstance(supplied_version, str) or not hmac.compare_digest(supplied_version, version(info, content, secret)):
            raise ValueError('Las cuentas cambiaron. Recarga la pestaña antes de guardar')
        rows = payload['accounts']
        if not info['minimum'] <= len(rows) <= info['maximum']:
            raise ValueError(f"Configura entre {info['minimum']} y {info['maximum']} cuentas")
        saved, used_ids, emails = [], set(), set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError('Cuenta inválida')
            email, password, identifier = row.get('email'), row.get('password', ''), row.get('id')
            if not isinstance(email, str) or not isinstance(password, str):
                raise ValueError('Correo o contraseña inválidos')
            email = email.strip()
            if '@' not in email or len(email) > 254 or any(c in email for c in '\r\n\0| '):
                raise ValueError('Introduce un correo válido')
            if len(password) > 1024 or any(c in password for c in '\r\n\0') or password != password.strip():
                raise ValueError('La contraseña contiene caracteres o espacios no admitidos')
            old = None
            if identifier is not None:
                if not isinstance(identifier, str) or not identifier.isdigit() or int(identifier) >= len(previous) or identifier in used_ids:
                    raise ValueError('Identificador de cuenta inválido')
                used_ids.add(identifier)
                old = previous[int(identifier)]
            if not password and old and (info['kind'] != 'admin' or info.get('persistent')):
                password = old['password']
            if not password:
                raise ValueError('Introduce la contraseña de las cuentas nuevas o de la cuenta administradora')
            if email.casefold() in emails:
                raise ValueError('No repitas el mismo correo en varias cuentas')
            emails.add(email.casefold())
            saved.append(dict(email=email, password=password, original=old.get('original', {}) if old else {}))
        if info['kind'] == 'admin':
            cookies = _admin_session(saved[0]['email'], saved[0]['password'])
            cookie_path = info.get('cookie_path', info['path'])
            if info.get('persistent'):
                save_account(saved[0]['email'], saved[0]['password'], info['path'])
            atomic_text(cookie_path, cookies)
            # Forzar que el CLI use esta sesión recién validada, incluso en el
            # mismo segundo que el archivo de cookies anterior.
            curl_cookies = '\n'.join('\t'.join('0' if index == 4 and not field else field for index, field in enumerate(line.split('\t')))
                                     if len(line.split('\t')) == 7 else line for line in cookies.splitlines()) + '\n'
            atomic_text(cookie_path.with_name('bot.cookies'), curl_cookies)
            entry['admin_email'] = saved[0]['email']
            if name == 'welcome_bot':
                path = Path(entry['cwd']) / 'config.json'
                config = json.loads(path.read_text())
                config['admin_account']['email'] = saved[0]['email']
                config['session_cookies'] = str(info['path'])
                atomic_text(path, json.dumps(config, ensure_ascii=False, indent=2) + '\n')
        elif info['kind'] == 'config':
            config = json.loads(info['path'].read_text())
            config['accounts'] = [{**row['original'], 'email': row['email'], '_password': row['password']}
                                  for row in saved]
            atomic_text(info['path'], json.dumps(config, ensure_ascii=False, indent=2) + '\n')
        else:
            atomic_text(info['path'], ''.join(row['email'] + '|' + row['password'] + '\n' for row in saved))
        entry['panel_visible'] = True
        for target in affected:
            bots[target]['panel_visible'] = True
        catalog.write_registry(bots)
        report = json.loads(catalog.VERIFICATION.read_text()) if catalog.VERIFICATION.exists() else {'bots': {}}
        for target in affected:
            report.setdefault('bots', {})[target] = dict(ok=info['kind'] == 'admin', credentials_updated=True)
        atomic_text(catalog.VERIFICATION, json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    return 'Cuenta administradora actualizada y sesión renovada.' if info['kind'] == 'admin' else 'Cuentas guardadas. Se usarán en el próximo arranque.'
