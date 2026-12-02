"""The official JSON API: create drafts only, never publish."""
import json
import secrets
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, urlopen

from publisher import BASE, SameOriginRedirect, SiteError, credentials, article_fields


class DraftAPI:
    def __init__(self):
        self.opener = build_opener(SameOriginRedirect())
        self.token = None
        self.user_id = None

    def request(self, path, payload=None):
        import re
        if payload is not None:
            allowed = path in ('/auth/login', '/posts')
        else:
            allowed = bool(re.fullmatch(r'/posts/\d+|/admin/drafts\?limit=100(?:&cursor=\d+)?', path))
        if not allowed:
            raise SiteError('Operación no permitida: este cliente solo crea y verifica drafts.')
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': 'Mozilla/5.0'}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        data = json.dumps(payload).encode() if payload is not None else None
        if data and len(data) > 256 * 1024:
            raise SiteError('El borrador supera el límite de 256 KiB de la API.')
        try:
            with self.opener.open(Request(BASE + '/api/v1' + path, data=data, headers=headers), timeout=45) as response:
                return json.load(response)
        except HTTPError as exc:
            raise SiteError(f'API de drafts: HTTP {exc.code}. No se reintentó el envío.') from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise SiteError('No se pudo confirmar la respuesta de la API de drafts.') from None

    def upload_image(self, filename, mime, data):
        if not data or len(data) > 5 * 1024 * 1024:
            raise SiteError('La imagen debe tener entre 1 byte y 5 MB.')
        boundary = 'ftpv-' + secrets.token_hex(24)
        body = (f'--{boundary}\r\n'
                f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'
                f'Content-Type: {mime}\r\n\r\n').encode() + data
        body += f'\r\n--{boundary}--\r\n'.encode()
        headers = {'Content-Type': f'multipart/form-data; boundary={boundary}',
                   'Accept': 'application/json', 'User-Agent': 'Mozilla/5.0',
                   'Authorization': 'Bearer ' + self.token}
        try:
            with self.opener.open(Request(BASE + '/api/v1/media/images', data=body,
                                          headers=headers), timeout=45) as response:
                result = json.load(response)
        except HTTPError as exc:
            raise SiteError(f'API de imágenes: HTTP {exc.code}.') from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise SiteError('No se pudo confirmar la carga de la imagen.') from None
        url = result.get('data', {}).get('url')
        if not isinstance(url, str) or not url.startswith('/static/'):
            raise SiteError('La API devolvió una URL de imagen inválida.')
        return url

    def login(self):
        email, password = credentials()
        result = self.request('/auth/login', {'email': email, 'password': password})
        if not result.get('access_token') or not result.get('user', {}).get('can_publish'):
            raise SiteError('La cuenta no tiene el permiso requerido para crear drafts.')
        self.token = result['access_token']
        self.user_id = result['user']['id']

    def find_draft(self, slug):
        cursor = None
        seen = set()
        while True:
            path = '/admin/drafts?limit=100' + (f'&cursor={cursor}' if cursor is not None else '')
            result = self.request(path)
            for item in result.get('data', []):
                if item.get('url') == slug:
                    return self.request('/posts/' + str(int(item['id'])))['data']
            cursor = result.get('next_cursor')
            if cursor is None:
                return None
            if str(cursor) in seen or not str(cursor).isdigit():
                raise SiteError('La paginación de drafts devolvió un cursor inválido.')
            seen.add(str(cursor))


def payload_for(article, case_key, checked_at, photo_link):
    fields = article_fields(article, 'nwa-missing-person-' + case_key, checked_at)
    payload = {'url': fields['url'], 'title': article['title'],
               'content': fields['ckeditor'], 'photo_link': photo_link,
               'title_2': article['summary'], 'title_3': article['title'],
               'subtitle_2': article['summary'], 'info': 'Local News',
               'categories': 'Local News,Community', 'tag_2': 'Missing Persons'}
    if not photo_link or not (photo_link.startswith('https://') or photo_link.startswith('/static/')):
        raise SiteError('draft_photo_link debe ser una URL HTTPS o ruta /static/.')
    for name, limit in {'title': 100, 'title_2': 1000, 'title_3': 1000,
                        'subtitle_2': 2000, 'content': 100000, 'photo_link': 2000}.items():
        if not payload[name] or len(payload[name]) > limit:
            raise SiteError(f'El campo {name} no cumple el límite de la API ({limit}).')
    return payload


def download_image(url, domains):
    parsed = urlsplit(url)
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or parsed.username or parsed.password or not any(
            host == domain or host.endswith('.' + domain) for domain in domains):
        raise SiteError('La imagen no procede de un dominio oficial permitido.')
    request = Request(url, headers={'Accept': 'image/*', 'User-Agent': 'Mozilla/5.0'})
    try:
        with urlopen(request, timeout=30) as response:
            final = urlsplit(response.geturl())
            final_host = (final.hostname or '').lower()
            if final.scheme != 'https' or not any(
                    final_host == domain or final_host.endswith('.' + domain)
                    for domain in domains):
                raise SiteError('La imagen redirigió fuera de un dominio oficial.')
            data = response.read(5 * 1024 * 1024 + 1)
            mime = response.headers.get_content_type()
    except HTTPError as exc:
        raise SiteError(f'No se pudo descargar la imagen oficial (HTTP {exc.code}).') from None
    except (URLError, TimeoutError, OSError):
        raise SiteError('No se pudo descargar la imagen oficial.') from None
    if len(data) > 5 * 1024 * 1024:
        raise SiteError('La imagen oficial supera el límite de 5 MB.')
    signatures = {
        'image/png': data.startswith(b'\x89PNG\r\n\x1a\n'),
        'image/jpeg': data.startswith(b'\xff\xd8\xff'),
        'image/gif': data.startswith((b'GIF87a', b'GIF89a')),
        'image/webp': data.startswith(b'RIFF') and data[8:12] == b'WEBP',
    }
    if mime not in signatures or not signatures[mime]:
        raise SiteError('La URL oficial no devolvió una imagen JPG, PNG, GIF o WebP.')
    extension = {'image/png': 'png', 'image/jpeg': 'jpg',
                 'image/gif': 'gif', 'image/webp': 'webp'}[mime]
    return f'missing-person.{extension}', mime, data


def verify_identity(remote, payload, user_id):
    if remote.get('published') is not False:
        raise SiteError('La API no confirmó que el artículo esté sin publicar.')
    if remote.get('author', {}).get('id') != user_id:
        raise SiteError('El draft no pertenece a la cuenta del bot.')
    if remote.get('url') != payload['url']:
        raise SiteError('El identificador remoto no coincide con el draft enviado.')
    if not isinstance(remote.get('id'), int) or isinstance(remote['id'], bool) or remote['id'] <= 0:
        raise SiteError('La API devolvió un ID de draft inválido.')


def verify(remote, payload, user_id):
    verify_identity(remote, payload, user_id)
    if any(remote.get(key) != payload[key] for key in ('title', 'content', 'photo_link')):
        raise SiteError('El contenido remoto no coincide con el draft enviado.')


def send_draft(connection, draft_id, config, client=None):
    row = connection.execute('SELECT case_key, created_at, article FROM drafts WHERE id=?', (draft_id,)).fetchone()
    if not row:
        raise SiteError('Borrador no encontrado.')
    case_key, checked_at, encoded = row
    from recency import exclusion_reason
    article = json.loads(encoded)
    reason = exclusion_reason(article, config)
    if reason:
        raise SiteError(reason)
    connection.execute('''CREATE TABLE IF NOT EXISTS draft_deliveries (
        case_key TEXT PRIMARY KEY, draft_id TEXT NOT NULL, remote_id INTEGER,
        state TEXT NOT NULL, photo_link TEXT)''')
    columns = {row[1] for row in connection.execute('PRAGMA table_info(draft_deliveries)')}
    if 'photo_link' not in columns:
        connection.execute('ALTER TABLE draft_deliveries ADD COLUMN photo_link TEXT')
    connection.commit()
    previous = connection.execute(
        'SELECT draft_id, remote_id, state, photo_link FROM draft_deliveries WHERE case_key=?',
        (case_key,)).fetchone()
    if previous and previous[0] != draft_id:
        raise SiteError('Este caso ya tiene un draft enviado o pendiente. No se creará otro automáticamente.')
    if previous and previous[2] == 'sent':
        return {'draft_id': draft_id, 'remote_id': previous[1], 'status': 'already_sent'}
    client = client or DraftAPI()
    client.login()
    photo_link = previous[3] if previous else None
    if not photo_link:
        from official_sources import official_photo
        try:
            official_image = official_photo(article)
        except (OSError, URLError, ValueError, KeyError, TypeError):
            raise SiteError('No se pudo verificar la fotografía de la ficha oficial; no se creó el draft.') from None
        if official_image:
            photo_link = client.upload_image(*official_image)
        elif article.get('image_url'):
            filename, mime, image = download_image(article['image_url'], config['domains'])
            photo_link = client.upload_image(filename, mime, image)
        with connection:
            if previous and photo_link:
                connection.execute('UPDATE draft_deliveries SET photo_link=? WHERE case_key=?',
                                   (photo_link, case_key))
    photo_link = photo_link or config['draft_photo_link']
    payload = payload_for(article, case_key, checked_at, photo_link)
    if previous:
        remote = (client.request('/posts/' + str(previous[1]))['data'] if previous[1]
                  else client.find_draft(payload['url']))
        if remote is None:
            raise SiteError('El envío anterior sigue pendiente. No se repitió la creación.')
    else:
        with connection:
            connection.execute('BEGIN IMMEDIATE')
            if connection.execute('SELECT 1 FROM draft_deliveries WHERE case_key=?', (case_key,)).fetchone():
                raise SiteError('Otra ejecución ya está enviando este caso.')
            connection.execute('''INSERT INTO draft_deliveries
                (case_key, draft_id, remote_id, state, photo_link)
                VALUES (?, ?, NULL, ?, ?)''', (case_key, draft_id, 'pending', photo_link))
        result = client.request('/posts', payload)
        remote = result.get('data', {})
        # Retain the confirmed identity even if content verification fails.
        # Recovery can then GET this exact draft without administrative listing.
        verify_identity(remote, payload, client.user_id)
        with connection:
            connection.execute('UPDATE draft_deliveries SET remote_id=? WHERE case_key=?', (remote['id'], case_key))
        remote = client.request('/posts/' + str(remote['id']))['data']
    verify(remote, payload, client.user_id)
    with connection:
        connection.execute('UPDATE draft_deliveries SET remote_id=?, state=? WHERE case_key=?', (remote['id'], 'sent', case_key))
    return {'draft_id': draft_id, 'remote_id': remote['id'], 'status': 'draft_sent', 'published': False}
