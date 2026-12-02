"""Cola persistente compartida: fuente → OpenAI → Draft de FTPV."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import requests
from generation_control import GenerationUnavailable

from news_drafts import DraftClient, source_slug


def without_reference(body):
    # Aceptar también el formato anterior para recuperar borradores pendientes.
    markers = ('\n<p>Fuente original:', '\n<p><strong>Original source:</strong>')
    position = max(body.rfind(marker) for marker in markers)
    if position < 0:
        raise ValueError('El borrador no contiene la referencia obligatoria')
    return body[:position]


def run_cycle(args, state, provider):
    today = datetime.now(timezone.utc).date().isoformat()
    if state.get('date') != today:
        state.update(date=today, created=0, queued=0, published=0)
    state.setdefault('created', 0)
    state.setdefault('queued', 0)
    provider.save_json(args.state, state)
    sending = args.send_drafts
    completed = 0
    client = None

    def capacity(counter):
        return not args.daily_limit or state[counter] < args.daily_limit

    def send_record(key, entry, record, draft):
        nonlocal client
        if client is None:
            client = DraftClient(args.base_url, args.publisher_account)
            client.login()
        recovering = entry.get('status') == 'sending'
        entry.update(status='sending', slug=source_slug(key))
        provider.save_json(args.state, state)
        image_url = record.get('source_image_url') or args.image_url
        result = client.send(draft, record['category'], key, image_url, recovering=recovering)
        entry.update(status='queued', article_id=result['id'], remote=result)
        entry.pop('last_error', None)
        state['queued'] += 1
        # Guardar el estado primero para que un fallo al guardar la copia no repita el POST.
        provider.save_json(args.state, state)
        record.update(status='queued', draft=draft, remote=result,
                      queued_at=datetime.now(timezone.utc).isoformat())
        provider.save_json(Path(entry['draft_path']), record)
        print(f"ENVIADO A DRAFT: {result['id']} | {key}", flush=True)

    def note_error(key, entry, error):
        # No registrar cuerpos de respuestas ni credenciales en errores de API.
        code = getattr(getattr(error, 'response', None), 'status_code', None)
        message = str(error)[:250] if isinstance(error, GenerationUnavailable) else (f'HTTP {code}' if code else str(error)[:250])
        if entry is not None:
            entry['last_error'] = message
            provider.save_json(args.state, state)
        print(f'ERROR en {key}: {message}', flush=True)

    errors = (OSError, ValueError, KeyError, RuntimeError, requests.RequestException)
    # Enviar borradores anteriores aunque el artículo ya no aparezca en el feed.
    if sending:
        for key, entry in state['articles'].items():
            if completed >= args.limit or not capacity('queued'):
                return completed
            if entry.get('status') not in ('draft', 'sending'):
                continue
            try:
                record = json.loads(Path(entry['draft_path']).read_text(encoding='utf-8'))
                body = record['draft']['content_html']
                unsigned = {**record['draft'], 'content_html': without_reference(body)}
                draft = provider.with_reference(provider.validate_generated(unsigned), key)
                send_record(key, entry, record, draft)
                completed += 1
            except errors as error:
                note_error(key, entry, error)
                # Una avería de acceso no debe agotar el RSS ni generar más contenido pendiente.
                return completed

    if completed >= args.limit or not capacity('created') or (sending and not capacity('queued')):
        print('Límite de la revisión o del día alcanzado.', flush=True)
        return completed
    stories = [s for s in provider.fetch_stories(args.feed_url)
               if provider.controversy_score(s) >= args.min_score]
    stories.sort(key=provider.controversy_score, reverse=True)
    print(f"{provider.SOURCE_NAME}: {len(stories)} temas | {'Draft del sitio' if sending else 'borrador local'}", flush=True)
    for story in stories:
        if completed >= args.limit or not capacity('created') or (sending and not capacity('queued')):
            break
        key = story['url']
        if key in state['articles']:
            continue
        entry = None
        try:
            source = provider.article_source(key, story)
            draft = provider.make_draft(story, source, args.category)
            # La referencia pública y la clave de deduplicación usan la misma URL del feed.
            unsigned = {**draft, 'content_html': without_reference(draft['content_html'])}
            draft = provider.with_reference(provider.validate_generated(unsigned), key)
            path = args.output / (provider.slugify(story['title']) + '-' + hashlib.sha256(key.encode()).hexdigest()[:12] + '.json')
            record = dict(created_at=datetime.now(timezone.utc).isoformat(), category=args.category,
                          story={k: v for k, v in story.items()
                                 if k not in ('source_text', 'image_candidates')},
                          source_url=key, source_scope=source['scope'],
                          source_image_url=source['image_url'], draft=draft, status='draft')
            provider.save_json(path, record)
            entry = dict(draft_path=str(path.resolve()), status='draft')
            state['articles'][key] = entry
            state['created'] += 1
            provider.save_json(args.state, state)
            print(f'BORRADOR GENERADO CON OPENAI: {path}', flush=True)
            if sending:
                send_record(key, entry, record, draft)
            completed += 1
        except errors as error:
            note_error(key, entry, error)
            if isinstance(error, GenerationUnavailable):
                return completed
            if sending and entry is not None:
                return completed
    return completed
