"""Rotación de cuentas autorizadas; simulación predeterminada, sin publicar."""
import argparse
import fcntl
import hashlib
import json
import os
import random
import sqlite3
import time
import uuid
from pathlib import Path

# Regla común de salida: primero en generación y antes de cada envío.
import sys as _output_guard_sys
_output_guard_root = next(p for p in Path(__file__).resolve().parents if (p / "bot_output_guard.py").is_file())
_output_guard_sys.path.insert(0, str(_output_guard_root))
from bot_output_guard import generation_messages, validate_text, validate_draft
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup


# Etiqueta histórica: solo para excluir respuestas antiguas, nunca para publicar.
LABEL = "[Automated bot reply] "


def normalize(text):
    return " ".join(text.split())


def same_site(base, target):
    url = urljoin(base, target)
    a, b = urlsplit(base), urlsplit(url)
    if (a.scheme, a.netloc) != (b.scheme, b.netloc) or b.username:
        raise ValueError("URL fuera de la plataforma configurada")
    return url.split("#", 1)[0]


class Site:
    def __init__(self, base):
        self.next_request = 0.0
        self.base = base.rstrip("/") + "/"
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "AuthorResponderBot/0.1 (automated community replies)"

    def request(self, method, path, **kwargs):
        url = same_site(self.base, path)
        if method.upper() != "GET":
            kwargs["headers"] = {**kwargs.get("headers", {}), "Referer": self.base, "Origin": self.base.rstrip("/")}
        for _ in range(6):
            time.sleep(max(0, self.next_request - time.monotonic()))
            response = self.session.request(method, url, timeout=30, allow_redirects=False, **kwargs)
            self.next_request = time.monotonic() + 3
            if response.status_code == 429:
                retry = response.headers.get("Retry-After", "1800")
                self.next_request = time.monotonic() + max(1800, int(retry) if retry.isdigit() else 1800)
            response.raise_for_status()
            if not response.is_redirect:
                return BeautifulSoup(response.text, "html.parser")
            url = same_site(self.base, urljoin(url, response.headers["Location"]))
            if response.status_code in (307, 308) and method != "GET":
                raise RuntimeError("Redirección de POST no admitida; revisar la integración")
            method, kwargs = "GET", {}
        raise RuntimeError("Demasiadas redirecciones")

    def login(self, account):
        password = account.get("_password") or os.environ.get(account.get("password_env", ""))
        if not password:
            raise ValueError("Falta la contraseña de una cuenta configurada")
        page = self.request("GET", "/auth/login")
        field = page.select_one('input[name="password"]')
        form = field.find_parent("form") if field else None
        if not form:
            raise RuntimeError("No se encontró el formulario de acceso esperado")
        data = hidden_fields(form)
        data.update(email=account["email"], password=password)
        page = self.request("POST", urljoin(self.base + "auth/login", form.get("action") or ""), data=data)
        if page.select_one('input[name="password"]') or not page.select_one('a[href*="logout"]'):
            raise RuntimeError("No se pudo confirmar el inicio de sesión; revisar credenciales o formulario")
        return page

    def account_name(self, page):
        link = page.select_one('a[href^="/auth/profile/"]')
        if not link:
            raise RuntimeError("No se encontró el perfil de la cuenta autenticada")
        profile = self.request("GET", link["href"])
        username = profile.select_one('input[name="username"]')
        if not username or not username.get("value", "").strip():
            raise RuntimeError("No se pudo identificar el nombre público de la cuenta")
        return username["value"].strip()

    def articles(self, config):
        urls = config.get("article_urls", [])
        if not urls:
            page = self.request("GET", self.base)
            urls = [a["href"] for a in page.select('a[href^="/blog/"]')]
        urls = list(dict.fromkeys(same_site(self.base, u) for u in urls))
        random.shuffle(urls)
        return urls[:config["max_articles"]]


def hidden_fields(form):
    return {i["name"]: i.get("value", "") for i in form.select('input[type="hidden"][name]')}


def read_accounts(path):
    accounts = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        email, separator, password = line.strip().partition("|")
        if not separator or "@" not in email or not password.strip():
            raise ValueError(f"Formato inválido en accounts.txt, línea {number}; usa correo|contraseña")
        accounts.append({"email": email.strip(), "_password": password.strip(), "display_name": f"Cuenta {len(accounts) + 1}"})
    return accounts


def comments(page, url, excluded):
    excluded = {normalize(name).casefold() for name in excluded}
    result = []
    for thread in page.select(".comments-container .comment-thread"):
        box = thread.select_one(".comment-box")
        author = box.select_one(".user-info h4") if box else None
        body = box.select_one(".comment-body") if box else None
        if not author or not body:
            continue
        author, body = normalize(author.get_text(" ", strip=True)), normalize(body.get_text(" ", strip=True))
        if author.casefold() in excluded or body.startswith(LABEL.strip()):
            continue
        key = hashlib.sha256(json.dumps([url, author, body], ensure_ascii=False).encode()).hexdigest()
        result.append(dict(key=key, url=url, author=author, body=body, thread=thread))
    return result


def reply_form(comment):
    # Solo formularios dentro del hilo elegido; nunca el formulario de comentario general.
    forms = [f for f in comment["thread"].select("form")
             if f.find_parent(class_="comment-thread") is comment["thread"]
             and f.select_one("textarea[name]")]
    if len(forms) != 1:
        raise RuntimeError("No se pudo identificar un único formulario de respuesta; hace falta verificar el HTML autenticado")
    form = forms[0]
    if form.get("method", "get").lower() != "post":
        raise RuntimeError("El formulario de respuesta no usa POST")
    fields = form.select("textarea[name]")
    if len(fields) != 1:
        raise RuntimeError("Formulario de respuesta ambiguo")
    parent = hidden_fields(form).get("parent_id", "")
    wrapper = form.find_parent(class_="reply-form-wrapper")
    if not parent.isdigit() or not wrapper or wrapper.get("id") != f"reply-form-{parent}":
        raise RuntimeError("No se pudo confirmar el identificador del comentario padre")
    return form, fields[0]["name"]


def open_database(path):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS replies (key TEXT PRIMARY KEY, article TEXT, account TEXT, text TEXT, status TEXT, created REAL)")
    db.commit()
    return db


def choose(candidates, accounts, db):
    previous = db.execute("SELECT article, account FROM replies ORDER BY created DESC LIMIT 1").fetchone()
    seen = {row[0] for row in db.execute("SELECT key FROM replies")}
    eligible = [c for c in candidates if c["key"] not in seen and (not previous or c["url"] != previous[0])]
    users = [a for a in accounts if not previous or a["email"] != previous[1]]
    if not eligible or not users:
        return None
    article = random.choice(list(dict.fromkeys(c["url"] for c in eligible)))
    return random.choice([c for c in eligible if c["url"] == article]), random.choice(users)


def publish(site, candidate, account, text, db, excluded, expected_count=None, count_selector=".comments-container .comment-box"):
    text = validate_text(text)
    history_key = candidate["key"] if expected_count is None else uuid.uuid4().hex
    # Leer de nuevo con la sesión de la cuenta seleccionada para obtener su CSRF.
    page = site.request("GET", candidate["url"])
    if expected_count is not None and comment_count(page, count_selector) != expected_count:
        raise RuntimeError("El conteo cambió antes de publicar; ejecuta de nuevo para recalcular")
    current = next((c for c in comments(page, candidate["url"], excluded) if c["key"] == candidate["key"]), None)
    if not current:
        raise RuntimeError("El comentario cambió o desapareció")
    account_name = normalize(account.get("display_name", "")).casefold()
    if not account_name:
        raise RuntimeError("Falta el nombre público de la cuenta; no se puede descartar una autorrespuesta")
    if normalize(current["author"]).casefold() == account_name:
        raise RuntimeError("Envío bloqueado: una cuenta no puede responder a su propio comentario")
    form, field = reply_form(current)
    action = same_site(site.base, urljoin(candidate["url"], form.get("action") or ""))
    data = hidden_fields(form)
    data[field] = text
    for button in form.select('button[name][type="submit"], input[name][type="submit"]')[:1]:
        data[button["name"]] = button.get("value", "")
    before = normalize(current["thread"].get_text(" ", strip=True)).count(normalize(text))
    # Guardar antes del POST: una desconexión no debe provocar un segundo envío.
    db.execute("INSERT INTO replies VALUES (?, ?, ?, ?, 'pending', ?)",
               (history_key, candidate["url"], account["email"], text, time.time()))
    db.commit()
    site.request("POST", action, data=data, headers={"Referer": candidate["url"]})
    page = site.request("GET", candidate["url"])
    updated = next((c for c in comments(page, candidate["url"], excluded) if c["key"] == candidate["key"]), None)
    if not updated or normalize(updated["thread"].get_text(" ", strip=True)).count(normalize(text)) <= before:
        raise RuntimeError("Envío sin confirmación visible (posible moderación). Se conserva pending y no se reintenta")
    if expected_count is not None and comment_count(page, count_selector) != expected_count + 1:
        raise RuntimeError("El total no aumentó exactamente en uno; revisar publicación y conteo antes de continuar")
    db.execute("UPDATE replies SET status='confirmed' WHERE key=?", (history_key,))
    db.commit()


def comment_count(page, selector=".comments-container .comment-box"):
    if not page.select_one(".comments-container"):
        raise RuntimeError("No se encontró el contenedor de comentarios; no se puede asumir un total de cero")
    # Incluye cuentas del bot y respuestas: no aplicar exclusiones al total.
    return len(page.select(selector))


def unique_count_plan(counts):
    occupied = set(counts.values())
    kept = set()
    plan = []
    for url, count in sorted(counts.items(), key=lambda item: (item[1], item[0])):
        if count not in kept:
            kept.add(count)
            continue
        target = count + 1
        while target in occupied:
            target += 1
        occupied.add(target)
        plan.append({"article": url, "current": count, "target": target, "replies": target - count})
    return plan


def load_config(path):
    config = json.loads(Path(path).read_text())
    if urlsplit(config["base_url"]).scheme != "https":
        raise ValueError("La plataforma debe usar HTTPS")
    if config.get("accounts_file"):
        config["accounts"] = read_accounts(Path(path).resolve().parent / config["accounts_file"])
    accounts = config["accounts"]
    if len(accounts) < 2 or len({a["email"].casefold() for a in accounts}) != len(accounts):
        raise ValueError("Configura al menos dos cuentas diferentes para la rotación")
    for account in accounts:
        if not account.get("_password") and not all(account.get(k, "").strip() for k in ("email", "display_name", "password_env")):
            raise ValueError("Cada cuenta necesita email, display_name y password_env")
    for key, default in (("max_articles", 10), ("interval_seconds", 300), ("max_replies_per_run", 5), ("login_interval_seconds", 30)):
        config.setdefault(key, default)
        if type(config[key]) is not int or config[key] < 1:
            raise ValueError(f"{key} debe ser un entero positivo")
    if not config.get("reply_templates") or not all(isinstance(t, str) and t.strip() for t in config["reply_templates"]):
        raise ValueError("Añade al menos una respuesta no vacía")
    config.setdefault("database", "bot.sqlite3")
    return config


def run(config, live, check_accounts=False):
    excluded = {a["display_name"].casefold() for a in config["accounts"]}
    public = Site(config["base_url"])
    db = open_database(config["database"])
    sessions = {}
    try:
        if live or check_accounts:
            for index, account in enumerate(config["accounts"], 1):
                if index > 1:
                    time.sleep(config["login_interval_seconds"])
                site = Site(config["base_url"])
                sessions[account["email"]] = site
                page = site.login(account)
                account["display_name"] = site.account_name(page)
                print(f"Cuenta {index}/{len(config['accounts'])}: acceso y perfil confirmados.", flush=True)
            excluded = {a["display_name"].casefold() for a in config["accounts"]}
            if check_accounts:
                print("Verificación de cuentas terminada; no se publicaron respuestas.")
                return
        if db.execute("SELECT 1 FROM replies WHERE status='pending' LIMIT 1").fetchone():
            raise RuntimeError("Hay una publicación pendiente de confirmar; revisa el historial antes de continuar")
        urls = public.articles(config)
        selector = config.get("comment_selector", ".comments-container .comment-box")
        for iteration in range(config["max_replies_per_run"]):
            if iteration and live:
                time.sleep(config["interval_seconds"])
            snapshots = {}
            for url in urls:
                page = public.request("GET", url)
                snapshots[url] = (comment_count(page, selector), comments(page, url, excluded))
            plan = unique_count_plan({url: value[0] for url, value in snapshots.items()})
            if not live:
                print(json.dumps({"mode": "preview", "articles": len(urls), "plan": plan,
                                  "required_replies": sum(item["replies"] for item in plan)}, ensure_ascii=False), flush=True)
                return
            if not plan:
                print("Todos los artículos revisados tienen conteos distintos. Fin.")
                return
            actionable = [item for item in plan if snapshots[item["article"]][1]]
            if not actionable:
                print("Quedan empates sin comentarios elegibles para responder. Fin.")
                return
            item = actionable[0]
            candidate = random.choice(snapshots[item["article"]][1])
            previous = db.execute("SELECT account FROM replies ORDER BY created DESC LIMIT 1").fetchone()
            account = random.choice([a for a in config["accounts"] if not previous or a["email"] != previous[0]])
            text = validate_text(random.choice(config["reply_templates"]).strip())
            print(json.dumps({"mode": "live", "article": candidate["url"], "count": item["current"],
                              "target": item["target"], "account": account["display_name"], "reply": text}, ensure_ascii=False), flush=True)
            publish(sessions[account["email"]], candidate, account, text, db, excluded,
                    expected_count=item["current"], count_selector=selector)
            print("Respuesta y aumento del conteo confirmados.", flush=True)
        print("Límite de respuestas alcanzado; puede haber empates pendientes. Ejecuta de nuevo para revisar.")
    finally:
        db.close()
        public.session.close()
        for site in sessions.values():
            site.session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--live", action="store_true", help="Publicar respuestas automáticamente")
    parser.add_argument("--check-accounts", action="store_true", help="Verificar acceso y perfiles sin publicar")
    parser.add_argument("--watch", action="store_true", help="Revisar de nuevo al terminar cada ciclo")
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        with open(str(Path(config["database"]).resolve()) + ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            while True:
                try:
                    run(config, args.live, args.check_accounts)
                except requests.HTTPError as error:
                    if not args.watch or error.response is None or error.response.status_code != 429:
                        raise
                    retry = error.response.headers.get("Retry-After", "1800")
                    wait = max(1800, int(retry) if retry.isdigit() else 1800)
                    print(f"HTTP 429: pausa de {wait} segundos; se conserva el historial.", flush=True)
                    time.sleep(wait)
                    continue
                if not args.watch or args.check_accounts:
                    break
                print("Ciclo terminado; próxima revisión en 15 minutos.", flush=True)
                time.sleep(900)
    except KeyboardInterrupt:
        print("Bot detenido.")
    except (ValueError, KeyError, OSError, RuntimeError, sqlite3.Error, requests.RequestException) as exc:
        # No mostrar cuerpos de respuestas ni datos de formularios con credenciales.
        if isinstance(exc, requests.RequestException):
            status = f"HTTP {exc.response.status_code}" if exc.response is not None else type(exc).__name__
            message = f"{status}; se detuvo el bot sin reintentar publicaciones."
            if exc.response is not None and exc.response.status_code == 429:
                message += " La plataforma limita temporalmente las solicitudes; espera antes de reiniciar."
                retry_after = exc.response.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    message += f" Retry-After: {retry_after} segundos."
        else:
            message = str(exc)
        parser.exit(1, f"Error: {message}\n")


if __name__ == "__main__":
    main()
