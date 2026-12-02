"""Coordinate generation requests and cooldowns across local bots sharing a key.

Never retries a request. Only key hashes and error codes are written to disk.
A quota error suspends generation for an hour; the next bot then probes once.
"""
import fcntl
import hashlib
import json
import logging
import math
from pathlib import Path
import time
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import requests

STATE = Path(__file__).resolve().parent / 'private/generation-control'
QUOTA_CODES = {'insufficient_quota', 'credit_balance_exhausted', 'billing_hard_limit_reached',
               'organization_spend_limit_exceeded', 'organization_usage_limit_exceeded',
               'project_spend_limit_exceeded'}


class GenerationUnavailable(requests.HTTPError):
    """The generation provider rejected access; stop the current work cycle."""


def retry_after(value, now):
    try:
        result = float(value)
    except (ValueError, TypeError):
        try:
            result = parsedate_to_datetime(value).timestamp() - now
        except (ValueError, TypeError, OverflowError):
            return 60
    return max(60, result) if math.isfinite(result) else 60


def guarded_post(url, *, sender=None, wait_for_cooldown=True, **kwargs):
    if urlsplit(url).hostname != 'api.openai.com':
        raise ValueError('Generation control only accepts the configured OpenAI endpoint')
    authorization = kwargs.get('headers', {}).get('Authorization', '')
    identifier = hashlib.sha256(authorization.encode()).hexdigest()
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = STATE / (identifier + '.json')
    announced = False
    while True:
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
                    code = error.get('code') or error.get('type') or 'rate_limit_exceeded'
                    quota = code in QUOTA_CODES or error.get('type') == 'insufficient_quota'
                    failures = int(saved.get('failures', 0)) + 1
                    delay = max(retry_after(response.headers.get('Retry-After'), now),
                                3600 if quota else min(3600, 60 * 2 ** min(failures - 1, 6)))
                    saved = dict(until=now + delay, code=code, failures=failures)
                    message = ('OpenAI: saldo o cuota agotados; se requiere revisar la facturación'
                               if quota else 'OpenAI: límite temporal de generación')
                else:
                    saved = dict(until=now + 5, code='request_spacing', failures=0)
                temporary = path.with_suffix('.tmp')
                temporary.write_text(json.dumps(saved) + '\n')
                temporary.chmod(0o600)
                temporary.replace(path)
                if response.status_code == 429:
                    raise GenerationUnavailable(f'{message} ({code}); generación aplazada {math.ceil(delay)} segundos.',
                                                response=response)
                return response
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
