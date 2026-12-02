"""Share a confirmed site's article image, title and URL through Buffer."""
import json
import logging
import os
import re
import time
import math
from pathlib import Path
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from text_utils import decode_entities

LOG = logging.getLogger("theroberts")
BUFFER_API = "https://api.buffer.com"
MUTATION = """mutation ShareArticle($input: CreatePostInput!) {
  createPost(input: $input) {
    __typename
    ... on PostActionSuccess { post { id status } }
    ... on MutationError { message }
  }
}"""


class BufferRejected(ValueError):
    """Explicit rejection: no post was accepted and retrying later is safe."""


BUFFER_COOLDOWN = Path(__file__).resolve().parent / "data/buffer-cooldown.json"


def buffer_request(session, *args, **kwargs):
    # Failed access applies to all articles, not just the current article.
    saved = json.loads(BUFFER_COOLDOWN.read_text()) if BUFFER_COOLDOWN.exists() else {}
    wait = saved.get("until", 0) - time.time()
    if wait > 0:
        raise BufferRejected(f"Buffer en espera tras HTTP 429; próximo intento en {math.ceil(wait)} segundos")
    response = session.post(*args, **kwargs)
    if response.status_code == 429:
        value = response.headers.get("Retry-After", "3600")
        try:
            wait = float(value)
        except (ValueError, TypeError):
            try:
                wait = parsedate_to_datetime(value).timestamp() - time.time()
            except (ValueError, TypeError, OverflowError):
                wait = 3600
        wait = max(60, wait) if math.isfinite(wait) else 3600
        BUFFER_COOLDOWN.parent.mkdir(parents=True, exist_ok=True)
        temporary = BUFFER_COOLDOWN.with_suffix(".tmp")
        temporary.write_text(json.dumps({"until": time.time() + wait}) + "\n")
        temporary.chmod(0o600)
        temporary.replace(BUFFER_COOLDOWN)
        raise BufferRejected(f"Buffer requiere esperar {math.ceil(wait)} segundos (HTTP 429)")
    return response


def error_message(payload, token):
    messages = []
    if isinstance(payload, dict):
        messages.extend(str(e.get("message", "")) for e in payload.get("errors", []) if isinstance(e, dict))
        data = (payload.get("data") or {}).get("createPost") or {}
        if isinstance(data, dict) and data.get("message"):
            messages.append(str(data["message"]))
    message = " ".join(messages)[:1000]
    for secret in [token] + [os.getenv(k, "") for k in ("OPENAI_API_KEY", "THEROBERTS_EMAIL", "THEROBERTS_PASSWORD")]:
        if secret:
            message = message.replace(secret, "[oculto]")
    message = re.sub(r"\b(?:sk-|eyJ)[A-Za-z0-9_.-]+", "[oculto]", message)
    return message[:300]


def config():
    if os.getenv("BUFFER_ENABLED", "false").lower() not in ("true", "1", "yes"):
        return None
    token = os.getenv("BUFFER_API_KEY", "").strip()
    channels = list(dict.fromkeys(c.strip() for c in os.getenv("BUFFER_CHANNEL_IDS", "").split(",") if c.strip()))
    mode = os.getenv("BUFFER_MODE", "shareNow")
    if not token or not channels:
        raise ValueError("Buffer pendiente: configura BUFFER_API_KEY y BUFFER_CHANNEL_IDS")
    if mode not in ("shareNow", "addToQueue"):
        raise ValueError("BUFFER_MODE admite shareNow o addToQueue")
    return token, channels, mode


def site_url(value, base):
    if not isinstance(value, str) or not value.strip():
        return None
    # A slug is not a confirmed public article route.
    if not value.startswith(("https://", "/")):
        return None
    url = urljoin(base + "/", value)
    if urlparse(url).scheme != "https" or urlparse(url).netloc != urlparse(base).netloc:
        return None
    return url


def metadata(session, draft, publication, base):
    publication = publication if isinstance(publication, dict) else {"id": publication}
    url = site_url(publication.get("url"), base)
    if not url and publication.get("id") is not None:
        response = session.get(base + "/api/articles/preview", params={"limit": 300}, timeout=30)
        response.raise_for_status()
        for item in response.json().get("data", []):
            if str(item.get("id")) == str(publication["id"]):
                url = site_url(item.get("url"), base)
                break
    if not url:
        raise ValueError("Falta la URL pública confirmada del artículo; Buffer esperará")
    response = session.get(url, timeout=30)
    response.raise_for_status()
    if not site_url(response.url, base) or "html" not in response.headers.get("Content-Type", ""):
        raise ValueError("La página pública del artículo no está disponible")
    url = response.url
    soup = BeautifulSoup(response.text, "html.parser")
    heading = soup.find("h1")
    og_title = soup.find("meta", property="og:title")
    title = heading.get_text(" ", strip=True) if heading else (og_title.get("content", "") if og_title else "")
    title = decode_entities(title)
    words = lambda value: set(re.findall(r"[a-z0-9]+", value.lower()))
    a, b = words(decode_entities(draft["title"])), words(title)
    if not title or len(a & b) / max(1, len(a)) < .75:
        raise ValueError("La página no coincide con el artículo publicado")
    image = soup.find("meta", property="og:image")
    image_url = image.get("content", "") if image else ""
    if not image_url:
        body = soup.find("article")
        image = body.find("img") if body else None
        image_url = image.get("src", "") if image else ""
    if not image_url:
        raise ValueError("El artículo todavía no tiene foto principal; Buffer esperará")
    image_url = urljoin(response.url, image_url)
    parsed = urlparse(image_url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("La foto principal necesita una URL HTTPS pública")
    # Unauthenticated request: Buffer must be able to download the same file.
    with requests.get(image_url, stream=True, timeout=30) as image_response:
        image_response.raise_for_status()
        if "image/" not in image_response.headers.get("Content-Type", ""):
            raise ValueError("La foto principal no es un archivo de imagen público")
    return {"title": title, "url": url, "image_url": image_url}


def create_post(session, token, channel, mode, article, service=None):
    content = {
        "channelId": channel, "text": article["title"] + "\n\n" + article["url"],
        "assets": [{"image": {"url": article["image_url"]}}],
        "mode": mode, "schedulingType": "automatic", "needsApproval": False,
        "saveToDraft": False, "aiAssisted": True,
    }
    if service == "facebook":
        content["metadata"] = {"facebook": {"type": "post"}}
    response = buffer_request(session, BUFFER_API, headers={"Authorization": "Bearer " + token},
        json={"query": MUTATION, "variables": {"input": content}}, timeout=45, allow_redirects=False)
    if response.status_code in (400, 401, 403, 429):
        try:
            detail = error_message(response.json(), token)
        except ValueError:
            detail = ""
        raise BufferRejected(f"Buffer rechazó el envío (HTTP {response.status_code}): {detail}")
    if response.status_code != 200:
        raise ValueError("Resultado de Buffer no confirmado")
    result = response.json()
    data = (result.get("data") or {}).get("createPost") or {}
    if data.get("__typename") == "PostActionSuccess" and (data.get("post") or {}).get("id"):
        return data["post"]["id"]
    if not result.get("errors") and data.get("__typename") and "message" in data:
        if "already got this one" in str(data.get("message", "")).lower() or data.get("__typename") == "DuplicateError":
            raise ValueError("Buffer detectó un duplicado; comprobar el historial antes de reenviar")
        raise BufferRejected("Buffer rechazó el contenido: " + error_message(result, token))
    raise ValueError("Buffer no confirmó la creación; verificar antes de reintentar")


def recent_posts(session, token, channels):
    headers = {"Authorization": "Bearer " + token}
    response = buffer_request(session, BUFFER_API, headers=headers, json={"query": "query { account { organizations { id } } }"}, timeout=30)
    response.raise_for_status()
    payload = response.json()
    if payload.get("errors"):
        raise ValueError("No se pudo comprobar el historial de Buffer")
    nodes = []
    query = """query RecentPosts($input: PostsInput!) {
      posts(input: $input, first: 100) {
        edges { node { id text status channelId assets { mimeType } } }
      }
    }"""
    for organization in payload["data"]["account"]["organizations"]:
        response = buffer_request(session, BUFFER_API, headers=headers, json={"query": query, "variables": {"input": {
            "organizationId": organization["id"], "sort": [{"field": "createdAt", "direction": "desc"}],
            "filter": {"channelIds": channels}}}}, timeout=30)
        response.raise_for_status()
        payload = response.json()
        if payload.get("errors"):
            raise ValueError("Buffer no permitió consultar el historial: " + error_message(payload, token))
        nodes.extend(edge["node"] for edge in payload["data"]["posts"]["edges"])
    return nodes


def inspect_posts(db):
    settings = config()
    if not settings:
        raise ValueError("Buffer no está activado")
    urls = set()
    for (publication,) in db.execute("SELECT publication FROM articles WHERE status='published'"):
        data = json.loads(publication)
        if isinstance(data, dict) and data.get("url"):
            urls.add(data["url"])
    with requests.Session() as session:
        posts = recent_posts(session, settings[0], settings[1])
    return [{"id": post["id"], "channel": post["channelId"], "status": post["status"],
             "has_image": any(a.get("mimeType", "").startswith("image/") for a in post.get("assets", []))}
            for post in posts if any(url in post.get("text", "") for url in urls)]


def share_article(db, key, draft, publication, settings):
    token, channels, mode = settings
    pending, states = [], {}
    for channel in channels:
        job = db.execute("SELECT status FROM social_posts WHERE article_key=? AND channel=?", (key, channel)).fetchone()
        states[channel] = job[0] if job else None
        if not job or job[0] in ("rejected", "unknown"):
            pending.append(channel)
    if not pending:
        return False
    base = os.getenv("THEROBERTS_BASE_URL", "https://theroberts.io").rstrip("/")
    with requests.Session() as session:
        session.headers["User-Agent"] = "TheRobertsEditorialResearch/1.0"
        try:
            article = metadata(session, draft, publication, base)
        except (requests.RequestException, ValueError):
            LOG.warning("Redes pendientes: falta página/foto verificable para el artículo %s", key[:12])
            return False
        try:
            posts = recent_posts(session, token, pending)
            services = {c["id"]: c["service"] for c in list_channels(token)}
        except BufferRejected as error:
            LOG.warning("%s; se pospone el envío", error)
            return False
        except (requests.RequestException, ValueError, KeyError):
            LOG.warning("No se pudo verificar el historial/canales de Buffer; se pospone el envío")
            return False
        touched = False
        for channel in pending:
            existing = next((p for p in posts if p.get("channelId") == channel and p.get("text", "").strip() == article["title"] + "\n\n" + article["url"]), None)
            if existing:
                if existing.get("status") in ("scheduled", "sending", "sent") and any(a.get("mimeType", "").startswith("image/") for a in existing.get("assets", [])):
                    db.execute("INSERT INTO social_posts(article_key,channel,status,post_id) VALUES (?,?,'accepted',?) ON CONFLICT(article_key,channel) DO UPDATE SET status='accepted',post_id=excluded.post_id", (key, channel, str(existing["id"])))
                    db.commit()
                    LOG.info("Envío confirmado en el historial de Buffer: %s (%s)", existing["id"], existing["status"])
                    touched = True
                else:
                    db.execute("INSERT INTO social_posts(article_key,channel,status,post_id) VALUES (?,?,'unknown',?) ON CONFLICT(article_key,channel) DO UPDATE SET status='unknown',post_id=excluded.post_id", (key, channel, str(existing["id"])))
                    db.commit()
                    LOG.warning("El artículo existe en Buffer pero requiere revisión; no se creará un duplicado")
                continue
            if states[channel] == "unknown":
                continue
            if channel not in services:
                LOG.warning("El canal configurado no aparece en la cuenta; no se enviará")
                continue
            db.execute("INSERT INTO social_posts(article_key,channel,status) VALUES (?,?,'sending') ON CONFLICT(article_key,channel) DO UPDATE SET status='sending'", (key, channel))
            db.commit()
            try:
                post_id = create_post(session, token, channel, mode, article, service=services[channel])
            except BufferRejected as error:
                db.execute("UPDATE social_posts SET status='rejected' WHERE article_key=? AND channel=?", (key, channel))
                LOG.warning("%s; se revisará en el próximo ciclo", error)
            except (requests.RequestException, ValueError, KeyError):
                db.execute("UPDATE social_posts SET status='unknown' WHERE article_key=? AND channel=?", (key, channel))
                LOG.warning("Envío a Buffer incierto; no se reintentará automáticamente")
            else:
                db.execute("UPDATE social_posts SET status='accepted',post_id=? WHERE article_key=? AND channel=?", (str(post_id), key, channel))
                LOG.info("Buffer aceptó foto, título y enlace: %s", post_id)
            db.commit()
            touched = True
        return touched


def share_pending(db, limit=1):
    try:
        settings = config()
    except ValueError as error:
        LOG.warning("%s", error)
        return 0
    if not settings:
        return 0
    channels = settings[1]
    processed = 0
    scans = 0
    for key, filename, publication in db.execute("SELECT key,draft,publication FROM articles WHERE status='published' ORDER BY created").fetchall():
        if processed >= limit:
            break
        statuses = dict(db.execute("SELECT channel,status FROM social_posts WHERE article_key=?", (key,)).fetchall())
        if not any(statuses.get(c) in (None, "rejected", "unknown") for c in channels):
            continue
        scans += 1
        if scans > max(10, limit * 5):
            break
        try:
            from pathlib import Path
            draft = json.loads(Path(filename).read_text())
            try:
                published = json.loads(publication)
            except (ValueError, TypeError):
                published = {"url": publication}
            if share_article(db, key, draft, published, settings):
                processed += 1
        except (ValueError, OSError):
            LOG.warning("No se pudieron leer los datos de un artículo para compartirlo")
    return processed


def list_channels(token=None):
    token = token or os.getenv("BUFFER_API_KEY", "").strip()
    if not token:
        raise ValueError("Configura BUFFER_API_KEY para consultar tus canales")
    with requests.Session() as session:
        session.headers["Authorization"] = "Bearer " + token
        response = buffer_request(session, BUFFER_API, json={"query": "query { account { organizations { id } } }"}, timeout=30)
        response.raise_for_status()
        payload = response.json()
        if payload.get("errors"):
            raise ValueError("Buffer no permitió consultar la cuenta")
        results = []
        for organization in payload["data"]["account"]["organizations"]:
            query = "query { channels(input: { organizationId: " + json.dumps(organization["id"]) + " }) { id name service } }"
            response = buffer_request(session, BUFFER_API, json={"query": query}, timeout=30)
            response.raise_for_status()
            payload = response.json()
            if payload.get("errors"):
                raise ValueError("Buffer no permitió consultar los canales")
            results.extend(payload["data"]["channels"])
        return results
