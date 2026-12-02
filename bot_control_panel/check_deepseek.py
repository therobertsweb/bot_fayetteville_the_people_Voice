#!/usr/bin/env python3
"""Small DeepSeek API check; never publishes or stores generated content."""
import argparse
import json
import os
import subprocess

from shared_env import load_shared_env


def post(url, key, payload):
    # curl connects reliably on machines where Python's urllib TLS connection
    # is reset by this endpoint. The key goes through stdin, never argv.
    config = '\n'.join((
        'url = ' + json.dumps(url),
        'request = "POST"',
        'header = ' + json.dumps('Authorization: Bearer ' + key),
        'header = "Content-Type: application/json"',
        'data = ' + json.dumps(json.dumps(payload)),
        'silent',
        'show-error',
        'max-time = 30',
        'write-out = "\\n%{http_code}"',
    )) + '\n'
    try:
        result = subprocess.run(['curl', '--config', '-'], input=config,
                                text=True, capture_output=True, timeout=35,
                                check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError('No se pudo conectar con DeepSeek.') from None
    if result.returncode:
        raise RuntimeError('No se pudo conectar con DeepSeek.')
    try:
        body, status = result.stdout.rsplit('\n', 1)
        status = int(status)
    except (ValueError, TypeError):
        raise RuntimeError('DeepSeek devolvió una respuesta inválida.') from None
    if status >= 400:
        raise RuntimeError(f'DeepSeek respondió HTTP {status}.')
    try:
        return json.loads(body)
    except ValueError:
        raise RuntimeError('DeepSeek devolvió una respuesta JSON inválida.') from None


def check(search=False):
    load_shared_env()
    key = os.getenv('DEEPSEEK_API_KEY', '').strip()
    if not key:
        raise RuntimeError('Falta DEEPSEEK_API_KEY en el .env común.')
    model = os.getenv('DEEPSEEK_MODEL', 'deepseek-flash').strip() or 'deepseek-flash'
    result = post('https://api.deepseek.com/chat/completions', key,
                  {'model': model, 'reasoning_effort': 'none', 'max_tokens': 16,
                   'messages': [{'role': 'user', 'content': 'Reply with the single word OK.'}]})
    choices = result.get('choices') or []
    if not choices or not (choices[0].get('message', {}).get('content') or '').strip():
        raise RuntimeError('DeepSeek no devolvió texto en Chat Completions.')
    output = {'chat': 'ok', 'model': model}
    if search:
        found = post('https://api.deepseek.com/v1/tools/search', key,
                     {'query': 'DeepSeek API documentation', 'count': 1,
                      'need_content': False})
        if not isinstance(found.get('results'), list):
            raise RuntimeError('DeepSeek no devolvió la lista de resultados de búsqueda.')
        output['search'] = 'ok'
        output['search_results'] = len(found['results'])
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--search', action='store_true', help='Probar también la API de búsqueda (tiene costo).')
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.search), ensure_ascii=False))
    except RuntimeError as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()
