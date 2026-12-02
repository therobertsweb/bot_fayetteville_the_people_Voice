"""Publicación de borradores de cuentas admin y advertiser."""
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, urlencode

from scheduler import CATEGORIES, Draft, PublicationNotAttempted
from publication_policy import ALLOWED_ROLES, merge_roles, user_roles

BASE = "https://fayettevillethepeoplevoice.com"
PRIVATE = Path(__file__).resolve().parent / ".private"


class Links(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = []
        self.next = None
        self.token = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a":
            self.links.append(a.get("href", ""))
            if "next" in a.get("rel", "").split():
                self.next = a.get("href")
        if tag == "input" and a.get("name") == "csrf_token":
            self.token = a.get("value")


@dataclass
class Post:
    id: str
    category: str
    unpublished: bool
    action: str
    token: str
    page: str
    title: str


def plain(value):
    return unescape(re.sub(r"<[^>]+>", "", value)).strip()


def parse_posts(html, page):
    if 'class="manager-post-list"' not in html and 'manager-empty' not in html:
        # Las cuentas vacías usan su propio bloque; el encabezado confirma la vista.
        if "'s posts</h1>" not in html:
            raise RuntimeError("No se reconoce el panel de artículos del usuario.")
    result = []
    for card in re.findall(r'<article\b[^>]*class="manager-post-card"[^>]*>(.*?)</article>', html, re.S):
        category = re.search(r'manager-post-topline">\s*<span>(.*?)</span>', card, re.S)
        form = re.search(r'<form\b[^>]*action="(/admin/post/(\d+)/toggle_publish)"[^>]*>(.*?)</form>', card, re.S)
        title = re.search(r'<h3>(.*?)</h3>', card, re.S)
        if not category or not form:
            raise RuntimeError("Artículo sin categoría o control de publicación reconocible.")
        button = re.search(r'<button\b[^>]*>(.*?)</button>', form[3], re.S)
        label = plain(button[1]) if button else ""
        if label not in ("Publish", "Unpublish"):
            raise RuntimeError("Estado de publicación desconocido.")
        token = Links(form[3]).token
        if not token:
            raise RuntimeError("Falta el token CSRF del artículo.")
        result.append(Post(form[2], plain(category[1]), label == "Publish",
                           form[1], token, page, plain(title[1]) if title else form[2]))
    return result


class Client:
    def __init__(self):
        PRIVATE.mkdir(mode=0o700, exist_ok=True)
        self.cookies = PRIVATE / "bot.cookies"
        source = PRIVATE / "session.cookies"
        if not source.exists():
            source = PRIVATE.parent.parent / "bot_publica" / ".private" / "session.cookies"
        if not source.exists():
            raise RuntimeError("Falta la sesión. Ejecuta python3 inspect_panel.py para iniciar sesión.")
        if not self.cookies.exists() or source.stat().st_mtime > self.cookies.stat().st_mtime:
            rows = []
            for line in source.read_text().splitlines():
                fields = line.split("\t")
                # MozillaCookieJar guarda vacío; curl necesita 0 para cookies de sesión.
                if len(fields) == 7 and fields[4] == "":
                    fields[4] = "0"
                    line = "\t".join(fields)
                rows.append(line)
            self.cookies.touch(mode=0o600)
            self.cookies.write_text("\n".join(rows) + "\n")
        self.cookies.chmod(0o600)
        self.next_request = 0.0

    def request(self, path, data=None):
        if data is not None:
            import copyright_guard
            copyright_guard.require_publication_review(post_id=path.split('/')[3])
        allowed = (r"/admin/users(?:\?page=\d+)?" if data is None else r"(?!)")
        if not (re.fullmatch(allowed, path) or
                (data is None and re.fullmatch(r"/admin/users/\d+/posts(?:\?page=\d+)?", path)) or
                (data is not None and re.fullmatch(r"/admin/post/\d+/toggle_publish", path))):
            raise ValueError("Ruta fuera del alcance del bot.")
        cmd = ["curl", "--silent", "--show-error", "--max-time", "45",
               "--proto", "=https", "--user-agent", "PublicationBot/0.1",
               "--cookie", str(self.cookies), "--cookie-jar", str(self.cookies),
               "--write-out", "\n%{http_code}\n%header{retry-after}", BASE + path]
        if data is not None:
            # El sitio exige Referer HTTPS incluso con una cookie y CSRF válidos.
            cmd.extend(["--data-binary", "@-", "--header", "Content-Type: application/x-www-form-urlencoded",
                        "--referer", BASE + "/admin/users", "--header", "Origin: " + BASE])
        while True:
            time.sleep(max(0, self.next_request - time.monotonic()))
            response = subprocess.run(cmd, input=urlencode(data) if data is not None else None,
                                      text=True, capture_output=True, timeout=55)
            self.next_request = time.monotonic() + 3
            if response.returncode:
                raise RuntimeError("Falló la conexión con el sitio; no se reintenta la publicación.")
            body, code, retry_after = response.stdout.rsplit("\n", 2)
            if code != '429' or data is not None:
                break
            # Repetir únicamente lecturas. Un toggle nunca se envía dos veces.
            delay = 300
            try:
                delay = max(delay, float(retry_after))
            except ValueError:
                try:
                    delay = max(delay, (parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    pass
            print(f"HTTP 429: el sitio limita las consultas. Esperando {delay:.0f} segundos antes de volver a leer.", flush=True)
            self.next_request = time.monotonic() + delay
        if code == "200" or (data is not None and code in ("302", "303")):
            return body
        if code in ('301', '302', '303', '401', '403'):
            raise RuntimeError(f"El panel respondió HTTP {code}: renueva la sesión administradora en Cuentas y comprueba que se guarde correctamente.")
        raise RuntimeError(f"El panel respondió HTTP {code}; revisa sesión y acceso.")


class SiteAdapter:
    def __init__(self, client, categories=None, progress=None):
        self.client = client
        self.categories = tuple(categories) if categories is not None else ()
        self.discover_categories = categories is None
        self.posts = {}
        self.user_pages = {}
        self.progress = progress or (lambda message: None)

    def pages(self, path):
        seen = set()
        root = urlsplit(path).path
        while path:
            if path in seen or len(seen) >= 1000 or urlsplit(path).path != root:
                raise RuntimeError("Paginación inesperada.")
            seen.add(path)
            html = self.client.request(path)
            yield path, html
            path = Links(html).next

    def refresh(self):
        self.posts = {}
        self.user_pages = {}
        users = {}
        for listing, html in self.pages("/admin/users"):
            found = user_roles(html)
            merge_roles(users, found)
            self.user_pages.update({user: listing for user in found})
        eligible = [user for user in sorted(users) if users[user] in ALLOWED_ROLES]
        self.progress(f"Revisando artículos de {len(eligible)} cuentas admin/advertiser.")
        for user in eligible:
            count = 0
            for path, html in self.pages(user):
                for post in parse_posts(html, path):
                    if post.id in self.posts:
                        raise RuntimeError("El inventario cambió durante la paginación; vuelve a consultar.")
                    self.posts[post.id] = post
                    count += post.unpublished
            self.progress(f"Cuenta {user.split('/')[3]} ({users[user]}): {count} borradores.")
        if self.discover_categories:
            self.categories = tuple(sorted({p.category for p in self.posts.values() if p.unpublished}))
        return {category: sum(p.unpublished and p.category == category for p in self.posts.values())
                for category in self.categories}

    def drafts(self, category):
        # IDs ascendentes: procesar primero los artículos más antiguos del inventario.
        return [Draft(p.id, p.category) for p in sorted(self.posts.values(), key=lambda p: int(p.id))
                if p.unpublished and p.category == category]

    def current(self, post_id):
        old = self.posts[post_id]
        html = self.client.request(old.page)
        for post in parse_posts(html, old.page):
            if post.id == post_id:
                return post
        raise RuntimeError("El artículo cambió de página; actualizar inventario antes de publicar.")

    def is_draft(self, post_id):
        post = self.current(post_id)
        return post.unpublished and post.category == self.posts[post_id].category and post.category in self.categories

    def publish(self, post_id):
        try:
            owner = urlsplit(self.posts[post_id].page).path
            listing = self.user_pages[owner]
            if user_roles(self.client.request(listing)).get(owner) not in ALLOWED_ROLES:
                raise RuntimeError("La cuenta ya no tiene rol admin o advertiser confirmado; no se publicará.")
            post = self.current(post_id)
            if not post.unpublished or post.category != self.posts[post_id].category or post.category not in self.categories:
                raise RuntimeError("El estado o categoría cambió; no se enviará la publicación.")
        except Exception as exc:
            raise PublicationNotAttempted(str(exc)) from exc
        # Es un toggle: enviar exactamente una vez y comprobar después. Nunca reintentar.
        self.client.request(post.action, {"csrf_token": post.token})
        confirmed = self.current(post_id)
        return not confirmed.unpublished and confirmed.category == post.category
