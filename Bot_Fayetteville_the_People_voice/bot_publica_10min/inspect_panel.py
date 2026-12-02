"""Inicio de sesión local e inspección de solo lectura; no publica artículos."""
import getpass
import argparse
from html.parser import HTMLParser
import http.cookiejar
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'bot_control_panel'))
from admin_account import ACCOUNT, read_account, save_account

BASE = "https://fayettevillethepeoplevoice.com"


class SameOrigin(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if (parsed.scheme, parsed.netloc) != ("https", "fayettevillethepeoplevoice.com"):
            raise RuntimeError("Redirección a otro sitio rechazada.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class PanelParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms = []
        self.links = []
        self.form = None
        self.csrf = None
        self.password = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.form = {"action": attrs.get("action", ""),
                         "method": attrs.get("method", "get"), "fields": []}
            self.forms.append(self.form)
        if tag == "input" and attrs.get("name") == "csrf_token":
            self.csrf = attrs.get("value")
        if tag == "input" and attrs.get("type") == "password":
            self.password = True
        if tag in ("input", "select", "textarea", "button") and self.form is not None:
            self.form["fields"].append({key: attrs[key] for key in
                                        ("name", "type", "id") if key in attrs})
        if tag == "a" and "href" in attrs:
            url = urllib.parse.urlsplit(urllib.parse.urljoin(BASE, attrs["href"]))
            if url.netloc == "fayettevillethepeoplevoice.com":
                # No guardar parámetros que puedan contener tokens de sesión.
                self.links.append(url.path)

    def handle_endtag(self, tag):
        if tag == "form":
            self.form = None


def parse(html):
    parser = PanelParser()
    parser.feed(html)
    return parser


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--save-account', action='store_true', help='Guardar la cuenta administradora para renovar el acceso automáticamente')
    args = parser.parse_args()
    os.umask(0o077)
    folder = Path(__file__).resolve().parent / ".private"
    folder.mkdir(mode=0o700, exist_ok=True)
    folder.chmod(0o700)
    cookies_path = folder / "session.cookies"
    cookies = http.cookiejar.MozillaCookieJar(str(cookies_path))
    if cookies_path.exists():
        cookies.load(ignore_discard=True)
    opener = urllib.request.build_opener(
        SameOrigin(), urllib.request.HTTPCookieProcessor(cookies))

    def read(path, data=None):
        request = urllib.request.Request(BASE + path, data=data,
                                         headers={"User-Agent": "PublicationBot/0.1"})
        if data is not None:
            request.add_header("Referer", BASE + path)
            request.add_header("Origin", BASE)
        with opener.open(request, timeout=30) as response:
            return response.read().decode("utf-8"), response.url

    account = read_account(ACCOUNT, allow_empty=True)
    html, url = read("/post/posts")
    if args.save_account or parse(html).password or urllib.parse.urlsplit(url).path.startswith("/auth/"):
        cookies.clear()
        login, _ = read("/auth/login")
        token = parse(login).csrf
        if not token:
            raise RuntimeError("No se encontró el token de inicio de sesión.")
        email = account['email'] if account else input("Correo de administrador: ").strip()
        password = account['password'] if account else getpass.getpass("Contraseña (se guardará en account.txt privado): ")
        data = urllib.parse.urlencode({"email": email, "password": password,
                                       "csrf_token": token}).encode()
        read("/auth/login", data)
        html, url = read("/post/posts")
        admin, admin_url = read('/admin/users')
        if urllib.parse.urlsplit(admin_url).path != '/admin/users':
            raise RuntimeError('La cuenta no tiene acceso administrador')
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(admin, 'html.parser')
        profile = soup.select_one('a[href^="/auth/profile/"]')
        identifier = profile['href'].rstrip('/').split('/')[-1] if profile else None
        card = next((card for card in soup.select('.user-card') if identifier and
                     card.select_one(f'a[href="/admin/users/{identifier}/posts"]')), None)
        role = card.select_one('.user-role') if card else None
        if not role or role.get_text(' ', strip=True).casefold() != 'admin':
            raise RuntimeError('La cuenta administradora no se pudo verificar')
        save_account(email, password, ACCOUNT)
        del password, data
    panel = parse(html)
    if panel.password or urllib.parse.urlsplit(url).path.startswith("/auth/"):
        raise RuntimeError("No se pudo acceder al panel. Comprueba la cuenta y sus permisos.")
    output = folder / "panel_structure.json"
    output.write_text(json.dumps({"url": url, "forms": panel.forms,
                                  "links": sorted(set(panel.links))}, indent=2), encoding="utf-8")
    output.chmod(0o600)
    # Conservar la sesión permite continuar inspeccionando sin pedir la contraseña.
    cookies.save(ignore_discard=True)
    cookies_path.chmod(0o600)

    def save_page(name, content):
        destination = folder / name
        destination.write_text(content, encoding="utf-8")
        destination.chmod(0o600)

    save_page("posts.html", html)
    # Solo consultas GET de páginas conocidas; nunca seguir borrar/cerrar sesión.
    paths = ["/categories?category=Community", "/categories?category=Events"]
    paths.extend(sorted({link for link in panel.links
                         if link.startswith("/post/update/")})[:2])
    manifest = []
    for index, path in enumerate(paths):
        content, final_url = read(path)
        if parse(content).password or urllib.parse.urlsplit(final_url).path.startswith("/auth/"):
            raise RuntimeError("La sesión ha caducado durante la inspección.")
        filename = f"page_{index}.html"
        save_page(filename, content)
        manifest.append({"file": filename, "url": final_url})
    save_page("pages.json", json.dumps(manifest, indent=2))
    cookies.save(ignore_discard=True)
    print(f"Inspección guardada en {output}. No se publicó ningún artículo.")
    print("Sesión y páginas guardadas en .private con permisos privados. No compartas esa carpeta.")
    if args.save_account or account:
        print(f'Cuenta privada configurada en {ACCOUNT}. El bot podrá renovar su acceso automáticamente.')


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, urllib.error.URLError, TimeoutError) as exc:
        # No imprimir respuestas del servidor ni credenciales.
        print(f"No se completó la inspección ({type(exc).__name__}). Revisa acceso y conexión.")
        raise SystemExit(1)
