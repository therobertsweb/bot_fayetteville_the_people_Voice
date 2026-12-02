"""Coordinate generation requests and cooldowns across local bots sharing a key.

Never retries a request. Only key hashes and error codes are written to disk.
A quota error suspends generation for an hour; the next bot then probes once.
"""
import fcntl
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import requests
from shared_env import load_shared_env

load_shared_env()

STATE = Path(__file__).resolve().parent / 'private/generation-control'
QUOTA_CODES = {'insufficient_quota', 'credit_balance_exhausted', 'billing_hard_limit_reached',
               'organization_spend_limit_exceeded', 'organization_usage_limit_exceeded',
               'project_spend_limit_exceeded'}
GEMINI_API = 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions'
DEEPSEEK_API = 'https://api.deepseek.com/chat/completions'
DEEPSEEK_RESPONSES_API = 'https://api.deepseek.com/responses'
OLLAMA_DEFAULT_BASE_URL = 'http://127.0.0.1:11434'


class GenerationUnavailable(requests.HTTPError):
    """The generation provider rejected access; stop the current work cycle."""


def generation_api_key():
    """Allow an alternate primary provider to run without an OpenAI key."""
    key = os.getenv('OPENAI_API_KEY', '').strip()
    if key:
        return key
    if os.getenv('TEXT_GENERATION_PROVIDER', '').lower() in ('ollama', 'gemini', 'copilot', 'deepseek'):
        return 'unused-openai-key'
    raise GenerationUnavailable('Falta OPENAI_API_KEY para generar con OpenAI.')


def retry_after(value, now):
    try:
        result = float(value)
    except (ValueError, TypeError):
        try:
            result = parsedate_to_datetime(value).timestamp() - now
        except (ValueError, TypeError, OverflowError):
            return 60
    return max(60, result) if math.isfinite(result) else 60


def _gemini_fallback(url, sender, kwargs):
    """Use the configured free-tier Gemini project for text completions only."""
    key = os.getenv('GEMINI_API_KEY', '').strip()
    if not key or urlsplit(url).path != '/v1/chat/completions':
        return None
    identifier = hashlib.sha256(('gemini:' + key).encode()).hexdigest()
    path = STATE / (identifier + '.json')
    with (STATE / (identifier + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved = json.loads(path.read_text()) if path.exists() else {}
        now = time.time()
        wait = saved.get('until', 0) - now
        if wait > 0:
            raise GenerationUnavailable(
                f'Gemini: generación aplazada; próximo intento en {math.ceil(wait)} segundos.')
        options = dict(kwargs)
        options['headers'] = dict(kwargs.get('headers', {}), Authorization='Bearer ' + key)
        payload = dict(kwargs.get('json', {}))
        payload['model'] = os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite')
        options['json'] = payload
        response = (sender or requests.post)(GEMINI_API, **options)
        if response.status_code == 429:
            failures = int(saved.get('failures', 0)) + 1
            delay = max(retry_after(response.headers.get('Retry-After'), time.time()),
                        min(3600, 60 * 2 ** min(failures - 1, 6)))
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(until=time.time() + delay,
                                                 code='rate_limit_exceeded', failures=failures)) + '\n')
            temporary.chmod(0o600)
            temporary.replace(path)
            raise GenerationUnavailable(f'Gemini: límite de generación; próximo intento en {math.ceil(delay)} segundos.',
                                        response=response)
        if response.ok:
            if path.exists():
                path.unlink()
            logging.info('Generación de texto completada con Gemini.')
        return response


def _deepseek_fallback(url, sender, kwargs):
    """Use DeepSeek text APIs with an account-scoped pause on billing errors."""
    key = os.getenv('DEEPSEEK_API_KEY', '').strip()
    endpoint = {'/v1/chat/completions': DEEPSEEK_API,
                '/v1/responses': DEEPSEEK_RESPONSES_API}.get(urlsplit(url).path)
    if not key or not endpoint:
        return None
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    identifier = hashlib.sha256(('deepseek:' + key).encode()).hexdigest()
    path = STATE / (identifier + '.json')
    with (STATE / (identifier + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved = json.loads(path.read_text()) if path.exists() else {}
        wait = saved.get('until', 0) - time.time()
        if wait > 0:
            raise GenerationUnavailable(
                f'DeepSeek: generación aplazada; próximo intento en {math.ceil(wait)} segundos.')
        options = dict(kwargs)
        options['headers'] = {'Authorization': 'Bearer ' + key,
                              'Content-Type': 'application/json'}
        payload = dict(kwargs.get('json') or {})
        payload['model'] = os.getenv('DEEPSEEK_MODEL', 'deepseek-flash').strip() or 'deepseek-flash'
        effort = os.getenv('DEEPSEEK_REASONING_EFFORT', 'none').strip().lower()
        if effort not in ('none', 'low', 'high', 'max'):
            raise GenerationUnavailable('DEEPSEEK_REASONING_EFFORT debe ser none, low, high o max.')
        if endpoint == DEEPSEEK_RESPONSES_API:
            payload['reasoning'] = {'effort': effort}
            for tool in payload.get('tools') or []:
                if tool.get('type') == 'web_search' and tool.get('filters'):
                    raise GenerationUnavailable(
                        'DeepSeek no admite los filtros de dominios de esta búsqueda; se conserva la restricción de fuentes.')
        else:
            payload['reasoning_effort'] = effort
        options['json'] = payload
        try:
            response = sender(endpoint, **options) if sender else _deepseek_curl(endpoint, key, payload, options.get('timeout', 60))
        except requests.RequestException as exc:
            raise GenerationUnavailable('No se pudo conectar con DeepSeek.') from exc
        if response.status_code in (402, 429):
            failures = int(saved.get('failures', 0)) + 1
            delay = (3600 if response.status_code == 402 else
                     max(retry_after(response.headers.get('Retry-After'), time.time()),
                         min(3600, 60 * 2 ** min(failures - 1, 6))))
            code = 'insufficient_balance' if response.status_code == 402 else 'rate_limit_exceeded'
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(until=time.time() + delay,
                                                 code=code, failures=failures)) + '\n')
            temporary.chmod(0o600)
            temporary.replace(path)
            reason = 'saldo insuficiente' if response.status_code == 402 else 'límite temporal'
            raise GenerationUnavailable(
                f'DeepSeek: {reason}; próximo intento en {math.ceil(delay)} segundos.',
                response=response)
        if response.ok:
            if path.exists():
                path.unlink()
            logging.info('Generación de texto completada con DeepSeek.')
        return response


def _deepseek_curl(endpoint, key, payload, timeout):
    """Use curl for real DeepSeek calls; keep credentials out of argv and logs."""
    if isinstance(timeout, tuple):
        timeout = sum(timeout)
    timeout = max(1, min(180, int(timeout or 60)))
    with tempfile.TemporaryDirectory(prefix='ftpv-deepseek-') as directory:
        headers_path = Path(directory) / 'headers'
        config = '\n'.join((
            'url = ' + json.dumps(endpoint),
            'request = "POST"',
            'header = ' + json.dumps('Authorization: Bearer ' + key),
            'header = "Content-Type: application/json"',
            'header = "Accept: application/json"',
            'data = ' + json.dumps(json.dumps(payload, ensure_ascii=False)),
            'dump-header = ' + json.dumps(str(headers_path)),
            'silent', 'show-error',
            'max-time = ' + str(timeout),
            'write-out = "\\n%{http_code}"',
        )) + '\n'
        try:
            result = subprocess.run(['curl', '--config', '-'], input=config, text=True,
                                    capture_output=True, timeout=timeout + 5, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise GenerationUnavailable('No se pudo conectar con DeepSeek.') from None
        if result.returncode:
            raise GenerationUnavailable('No se pudo conectar con DeepSeek.')
        try:
            body, status = result.stdout.rsplit('\n', 1)
            status = int(status)
        except (ValueError, TypeError):
            raise GenerationUnavailable('DeepSeek devolvió una respuesta inválida.') from None
        response = requests.Response()
        response.status_code = status
        response._content = body.encode()
        response.url = endpoint
        if headers_path.exists():
            for line in headers_path.read_text(errors='replace').splitlines():
                if ':' in line:
                    name, value = line.split(':', 1)
                    if name.lower() == 'retry-after':
                        response.headers['Retry-After'] = value.strip()
        return response


def _ollama_fallback(url, kwargs):
    """Send text to a local Ollama model without forwarding OpenAI credentials."""
    if urlsplit(url).path != '/v1/chat/completions':
        return None
    model = os.getenv('OLLAMA_MODEL', '').strip()
    if not model:
        raise GenerationUnavailable('Ollama requiere OLLAMA_MODEL con un modelo local instalado.')
    if model.endswith(':cloud'):
        raise GenerationUnavailable('Ollama requiere un modelo local; no se permite un modelo :cloud.')
    base_url = (os.getenv('OLLAMA_BASE_URL') or OLLAMA_DEFAULT_BASE_URL).rstrip('/')
    address = urlsplit(base_url)
    if (address.scheme != 'http' or address.hostname not in ('localhost', '127.0.0.1', '::1')
            or address.username or address.password or address.path or address.query or address.fragment):
        raise GenerationUnavailable('OLLAMA_BASE_URL debe ser un servidor HTTP local.')
    payload = dict(kwargs.get('json') or {})
    payload['model'] = model
    options = {'json': payload, 'timeout': kwargs.get('timeout', 120)}
    try:
        response = requests.post(base_url + '/v1/chat/completions', **options)
    except requests.RequestException as exc:
        raise GenerationUnavailable('No se pudo conectar con Ollama local.') from exc
    if not response.ok:
        raise GenerationUnavailable('Ollama no pudo generar texto; comprueba el modelo local.',
                                    response=response)
    logging.info('Generación de texto completada con Ollama local.')
    return response


def _copilot_fallback(url, kwargs):
    """Generate text through the official Copilot CLI's noninteractive interface."""
    if urlsplit(url).path != '/v1/chat/completions':
        return None
    executable = shutil.which('copilot')
    if not executable:
        raise GenerationUnavailable('GitHub Copilot CLI no está instalado.')
    payload = kwargs.get('json') or {}
    messages = payload.get('messages') or []
    if not messages:
        raise GenerationUnavailable('Copilot necesita mensajes para generar texto.')
    prompt = '\n\n'.join(f"{item.get('role', 'user').upper()}: {item.get('content', '')}"
                         for item in messages if isinstance(item, dict))
    if payload.get('response_format', {}).get('type') == 'json_object':
        prompt += '\n\nReturn only one valid JSON object, without Markdown fences.'
    prompt += '\n\nReturn only the requested final text. Do not use tools.'
    # A stable account-scoped pause prevents several bots from hammering a spent plan.
    account = os.getenv('COPILOT_GITHUB_TOKEN', '') or os.getenv('GH_TOKEN', '') or 'cli-login'
    identifier = hashlib.sha256(('copilot:' + account).encode()).hexdigest()
    path = STATE / (identifier + '.json')
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (STATE / (identifier + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved = json.loads(path.read_text()) if path.exists() else {}
        wait = saved.get('until', 0) - time.time()
        if wait > 0:
            raise GenerationUnavailable(f'Copilot: generación aplazada; próximo intento en {math.ceil(wait)} segundos.')
        command = [executable, '-p', prompt, '--silent', '--no-color', '--no-auto-update',
                   '--no-ask-user', '--no-custom-instructions', '--disable-builtin-mcps',
                   '--deny-tool=shell,write,read,url,memory', '--trust-folder', '--model',
                   os.getenv('COPILOT_MODEL', 'auto')]
        timeout = kwargs.get('timeout', 120)
        if isinstance(timeout, tuple):
            timeout = sum(timeout)
        with tempfile.TemporaryDirectory(prefix='bot-copilot-') as working_dir:
            try:
                result = subprocess.run(command, cwd=working_dir, capture_output=True,
                                        text=True, timeout=timeout,
                                        env=dict(os.environ, COPILOT_ALLOW_ALL='false',
                                                 COPILOT_AUTO_UPDATE='false'))
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise GenerationUnavailable('Copilot no pudo completar la generación de texto.') from exc
        if result.returncode != 0 or not result.stdout.strip():
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'until': time.time() + 300, 'code': 'copilot_unavailable'}) + '\n')
            temporary.chmod(0o600)
            temporary.replace(path)
            raise GenerationUnavailable('Copilot rechazó o no completó la generación; revisa el acceso y la cuota de tu plan.')
        if path.exists():
            path.unlink()
        content = result.stdout.strip()
        if payload.get('response_format', {}).get('type') == 'json_object' and content.startswith('```'):
            lines = content.splitlines()
            if len(lines) >= 3 and lines[-1].strip() == '```':
                content = '\n'.join(lines[1:-1]).strip()
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps({'choices': [{'finish_reason': 'stop',
                                                      'message': {'content': content}}]}).encode()
        response.url = 'copilot-cli'
        logging.info('Generación de texto completada con GitHub Copilot.')
        return response


def guarded_post(url, *, sender=None, wait_for_cooldown=True, **kwargs):
    if urlsplit(url).hostname != 'api.openai.com':
        raise ValueError('Generation control only accepts the configured OpenAI endpoint')
    provider = os.getenv('TEXT_GENERATION_PROVIDER', '').lower()
    if provider == 'ollama':
        alternate = _ollama_fallback(url, kwargs)
        if alternate is None:
            raise GenerationUnavailable('Ollama solo admite solicitudes de texto chat/completions.')
        return alternate
    if provider == 'copilot':
        alternate = _copilot_fallback(url, kwargs)
        if alternate is None:
            raise GenerationUnavailable('Copilot solo admite solicitudes de texto chat/completions.')
        return alternate
    if provider == 'gemini':
        alternate = _gemini_fallback(url, sender, kwargs)
        if alternate is None:
            raise GenerationUnavailable('Gemini requiere GEMINI_API_KEY y una solicitud de chat/completions.')
        return alternate
    if provider == 'deepseek':
        alternate = _deepseek_fallback(url, sender, kwargs)
        if alternate is None:
            raise GenerationUnavailable('DeepSeek requiere DEEPSEEK_API_KEY y una solicitud de texto compatible.')
        return alternate
    authorization = kwargs.get('headers', {}).get('Authorization', '')
    identifier = hashlib.sha256(authorization.encode()).hexdigest()
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = STATE / (identifier + '.json')
    announced = False
    while True:
        use_fallback = False
        with (STATE / (identifier + '.lock')).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            saved = json.loads(path.read_text()) if path.exists() else {}
            now = time.time()
            wait = saved.get('until', 0) - now
            if wait <= 0:
                response = (sender or requests.post)(url, **kwargs)
                now = time.time()
                if response.status_code == 429:
                    try:
                        error = response.json().get('error', {})
                    except (ValueError, AttributeError):
                        error = {}
                    if not isinstance(error, dict):
                        error = {}
                    code = error.get('code') or error.get('type') or 'rate_limit_exceeded'
                    quota = code in QUOTA_CODES or error.get('type') == 'insufficient_quota'
                    failures = int(saved.get('failures', 0)) + 1
                    delay = max(retry_after(response.headers.get('Retry-After'), now),
                                3600 if quota else min(3600, 60 * 2 ** min(failures - 1, 6)))
                    saved = dict(until=now + delay, code=code, failures=failures, quota=quota)
                    message = ('OpenAI: saldo o cuota agotados; se requiere revisar la facturación'
                               if quota else 'OpenAI: límite temporal de generación')
                else:
                    saved = dict(until=now + 5, code='request_spacing', failures=0)
                temporary = path.with_suffix('.tmp')
                temporary.write_text(json.dumps(saved) + '\n')
                temporary.chmod(0o600)
                temporary.replace(path)
                if response.status_code == 429:
                    if quota:
                        use_fallback = True
                    else:
                        raise GenerationUnavailable(f'{message} ({code}); generación aplazada {math.ceil(delay)} segundos.',
                                                    response=response)
                else:
                    return response
            elif saved.get('quota') or saved.get('code') in QUOTA_CODES:
                use_fallback = True
        if use_fallback:
            fallback_error = None
            if os.getenv('OLLAMA_FALLBACK', '').lower() in ('1', 'true', 'yes'):
                try:
                    alternate = _ollama_fallback(url, kwargs)
                    if alternate is not None:
                        return alternate
                except GenerationUnavailable as exc:
                    fallback_error = exc
            if os.getenv('COPILOT_FALLBACK', '').lower() in ('1', 'true', 'yes'):
                try:
                    alternate = _copilot_fallback(url, kwargs)
                    if alternate is not None:
                        return alternate
                except GenerationUnavailable as exc:
                    fallback_error = exc
            try:
                alternate = _gemini_fallback(url, sender, kwargs)
                if alternate is not None:
                    return alternate
            except GenerationUnavailable as exc:
                fallback_error = exc
            if os.getenv('DEEPSEEK_FALLBACK', '').lower() in ('1', 'true', 'yes'):
                try:
                    alternate = _deepseek_fallback(url, sender, kwargs)
                    if alternate is not None:
                        return alternate
                except GenerationUnavailable as exc:
                    fallback_error = exc
            if fallback_error is not None:
                raise fallback_error
            if wait <= 0:
                raise GenerationUnavailable(f'{message} ({code}); generación aplazada {math.ceil(delay)} segundos.',
                                            response=response)
        # Successful calls also reserve a short spacing window. Allow a
        # supervised two-stage draft/audit to finish without discarding its draft.
        if not wait_for_cooldown and saved.get('code') != 'request_spacing':
            response = requests.Response()
            response.status_code = 429
            response.url = url
            raise GenerationUnavailable(f"OpenAI: generación aplazada ({saved.get('code', 'cooldown')}); próximo intento en {math.ceil(wait)} segundos.", response=response)
        if not announced and wait > 10:
            logging.warning('Generación en espera compartida: %s; próximo intento en %s segundos.',
                            saved.get('code', 'cooldown'), math.ceil(wait))
            announced = True
        time.sleep(min(60, max(0, wait)))
