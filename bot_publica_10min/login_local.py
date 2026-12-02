"""Formulario local de un solo uso para renovar la sesión del bot."""

from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
import http.cookiejar
import os
from pathlib import Path
import secrets
import subprocess
import sys
import urllib.parse
import urllib.request

from inspect_panel import BASE, SameOrigin, parse
from admin_account import save_account


PRIVATE = Path(__file__).resolve().parent / ".private"
TOKEN = secrets.token_urlsafe(24)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def page(self, body, code=200):
        content = ("<!doctype html><meta charset='utf-8'><title>Sesión del bot</title>"
                   "<main style='max-width:28rem;margin:4rem auto;font:1rem sans-serif'>"
                   + body + "</main>").encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
        self.end_headers()
        self.wfile.write(content)

    def valid(self):
        return self.path == "/" + TOKEN

    def do_GET(self):
        if not self.valid():
            self.send_error(404)
            return
        self.page("<h1>Renovar sesión del bot</h1>"
                  "<p>La cuenta se guarda en account.txt privado para renovar el acceso automáticamente.</p>"
                  "<form method='post'><label>Correo de administrador<br><input name='email' type='email' required autocomplete='username'></label><br><br>"
                  "<label>Contraseña<br><input name='password' type='password' required autocomplete='current-password'></label><br><br>"
                  "<button>Iniciar sesión</button></form>")

    def do_POST(self):
        if not self.valid():
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError("Formulario inválido")
            fields = urllib.parse.parse_qs(self.rfile.read(size).decode(), strict_parsing=True)
            email, password = fields["email"][0], fields["password"][0]
            if not email or not password:
                raise ValueError("Faltan datos")
            cookies_path = PRIVATE / "session.cookies"
            cookies = http.cookiejar.MozillaCookieJar(str(cookies_path))
            opener = urllib.request.build_opener(SameOrigin(), urllib.request.HTTPCookieProcessor(cookies))
            login = opener.open(BASE + "/auth/login", timeout=30).read().decode()
            csrf = parse(login).csrf
            if not csrf:
                raise RuntimeError("No se encontró el formulario del sitio")
            data = urllib.parse.urlencode({"email": email, "password": password,
                                            "csrf_token": csrf}).encode()
            request = urllib.request.Request(BASE + "/auth/login", data=data,
                                             headers={"Referer": BASE + "/auth/login", "Origin": BASE})
            opener.open(request, timeout=30).close()
            with opener.open(BASE + "/admin/users", timeout=30) as response:
                if urllib.parse.urlsplit(response.url).path != "/admin/users":
                    raise RuntimeError("El sitio no aceptó el inicio de sesión")
            os.umask(0o077)
            PRIVATE.mkdir(mode=0o700, exist_ok=True)
            cookies.save(ignore_discard=True)
            cookies_path.chmod(0o600)
            save_account(email, password)
        except Exception:
            self.page("<h1>No se pudo iniciar sesión</h1><p>Comprueba las credenciales e inténtalo de nuevo.</p>"
                      f"<a href='/{escape(TOKEN)}'>Volver</a>", 400)
            return
        self.page("<h1>Sesión renovada</h1><p>Se está comprobando el artículo pendiente y arrancando el bot. Ya puedes cerrar esta ventana.</p>")
        self.server.done = True


if __name__ == "__main__":
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 1
        server.done = False
        print(f"http://127.0.0.1:{server.server_port}/{TOKEN}", flush=True)
        while not server.done:
            server.handle_request()
    result = subprocess.run([sys.executable, str(Path(__file__).with_name("bot.py")), "--reconcile"],
                            timeout=600)
    if result.returncode:
        print("No se pudo reconciliar el artículo pendiente; el servicio sigue detenido.", flush=True)
        raise SystemExit(result.returncode)
    result = subprocess.run(["systemctl", "--user", "start", "bot-publica-10min.service"],
                            timeout=30)
    if result.returncode:
        print("No se pudo iniciar el servicio del bot.", flush=True)
        raise SystemExit(result.returncode)
    print("Servicio iniciado.", flush=True)
