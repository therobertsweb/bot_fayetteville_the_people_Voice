"""Bienvenidas a FTPV desde una cuenta administradora autorizada."""
import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

# Regla común de salida: primero en generación y antes de cada envío.
import sys as _output_guard_sys
_output_guard_root = next(p for p in Path(__file__).resolve().parents if (p / "bot_output_guard.py").is_file())
_output_guard_sys.path.insert(0, str(_output_guard_root))
from bot_output_guard import generation_messages, validate_text, validate_draft

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot_Diferenciadorcomment_number" / "bot_digerenciador"))
from bot import Site, normalize, open_database, publish
import fcntl
import http.cookiejar
import requests
from urllib.parse import urlsplit


def role_of(element, selector):
    roles = element.select(selector)
    values = {normalize(r.get("data-role") or r.get_text(" ", strip=True)).casefold() for r in roles}
    return next(iter(values)) if len(values) == 1 else None


def candidates(page, url, config, excluded):
    result = []
    for thread in page.select(".comments-container .comment-thread"):
        box = thread.select_one(".comment-box")
        if not box or box.find_parent(class_="comment-thread") is not thread:
            continue
        author = box.select_one(".user-info h4")
        body = box.select_one(".comment-body")
        if not author or not body:
            continue
        name = normalize(author.get_text(" ", strip=True))
        text = normalize(body.get_text(" ", strip=True))
        role = role_of(box, config["role_selector"])
        if role is None:
            role = config.get("verified_account_roles", {}).get(name.casefold())
        if role not in {"comenter", "commenter", "author"} or name.casefold() in excluded:
            continue
        key = hashlib.sha256(json.dumps([url, name, text], ensure_ascii=False).encode()).hexdigest()
        result.append(dict(key=key, url=url, author=name, body=text, thread=thread, role=role))
    return result


def message(candidate, config):
    welcome = config["welcome_template"].format(author=candidate["author"])
    identity = re.search(r"\b(bot|robot|autom[aá]tic[oa]|automated|artificial intelligence|inteligencia artificial|\bai\b|\bia\b)\b", candidate["body"], re.I)
    if identity:
        return validate_text(welcome)
    # Una respuesta breve vinculada al texto, sin atribuir opiniones a la cuenta.
    excerpt = candidate["body"][:config["excerpt_length"]]
    if len(candidate["body"]) > len(excerpt):
        excerpt += "…"
    return validate_text(welcome + " " + config["reply_template"].format(author=candidate["author"], excerpt=excerpt))


def load_config(path):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    from urllib.parse import urlsplit
    if urlsplit(config["base_url"]).scheme != "https":
        raise ValueError("La plataforma debe usar HTTPS")
    for key in ("email", "display_name", "password_env"):
        if not isinstance(config["admin_account"].get(key), str) or not config["admin_account"][key].strip():
            raise ValueError(f"Falta admin_account.{key}")
    for key in ("role_selector", "admin_role_selector", "welcome_template", "reply_template"):
        if not isinstance(config.get(key), str) or not config[key].strip():
            raise ValueError(f"Falta {key}")
    for key, default in (("max_articles", 10), ("max_replies_per_run", 5), ("interval_seconds", 300), ("excerpt_length", 160), ("watch_seconds", 900)):
        config.setdefault(key, default)
        if type(config[key]) is not int or config[key] < 1:
            raise ValueError(f"{key} debe ser un entero positivo")
    config["welcome_template"].format(author="Usuario")
    config["reply_template"].format(author="Usuario", excerpt="Comentario")
    config.setdefault("article_urls", [])
    config["database"] = str(Path(path).resolve().parent / config.get("database", "welcome.sqlite3"))
    return config


def run(config, live=False, check_account=False):
    site = Site(config["base_url"])
    db = open_database(config["database"])
    account = dict(config["admin_account"])
    try:
        if live or check_account or config.get("session_cookies"):
            if config.get("session_cookies"):
                jar = http.cookiejar.MozillaCookieJar(config["session_cookies"])
                jar.load(ignore_discard=True, ignore_expires=True)
                # curl escribe 0 para cookies de sesión; MozillaCookieJar lo
                # interpreta como una fecha vencida. Conservar esa semántica.
                for cookie in jar:
                    if cookie.expires == 0:
                        cookie.expires = None
                        cookie.discard = True
                site.session.cookies.update(jar)
                page = site.request("GET", "/admin/users")
                profile = page.select_one('a[href^="/auth/profile/"]')
                user_id = profile["href"].rstrip('/').split('/')[-1] if profile else None
                current = next((card for card in page.select('.user-card') if user_id and card.select_one(f'a[href="/admin/users/{user_id}/posts"]')), None)
                if not current or role_of(current, '.user-role') != 'admin':
                    raise RuntimeError('La sesión guardada ha caducado o no pertenece a un administrador; renueva la sesión del publicador')
                roles, seen, pending = {}, set(), [page]
                while pending:
                    users = pending.pop()
                    for card in users.select('.user-card'):
                        name = card.select_one('h3')
                        role = role_of(card, '.user-role')
                        if name and role:
                            public_name = normalize(name.get_text(' ', strip=True)).casefold()
                            if public_name in roles and roles[public_name] != role:
                                roles[public_name] = 'unknown'
                            else:
                                roles[public_name] = role
                    for link in users.select('a[href]'):
                        href = link['href']
                        if re.fullmatch(r'/admin/users\?page=\d+', href) and href not in seen:
                            seen.add(href)
                            if len(seen) > 100:
                                raise RuntimeError('Demasiadas páginas de usuarios; detener para revisar')
                            pending.append(site.request('GET', href))
                config['verified_account_roles'] = roles
            else:
                page = site.login(account)
                if role_of(page, config["admin_role_selector"]) != "admin":
                    raise RuntimeError("No se pudo confirmar la categoría admin de la cuenta autenticada; revisa admin_role_selector")
            account["display_name"] = site.account_name(page)
            if check_account:
                print("Acceso, categoría admin y nombre público confirmados. No se publicó nada.")
                return
        if db.execute("SELECT 1 FROM replies WHERE status='pending'").fetchone():
            raise RuntimeError("Hay un envío pendiente; revisa el sitio y la base de datos antes de continuar")
        seen = {row[0] for row in db.execute("SELECT key FROM replies")}
        excluded = {normalize(account["display_name"]).casefold()}
        sent = 0
        for url in site.articles(config):
            page = site.request("GET", url)
            for candidate in candidates(page, url, config, excluded):
                if candidate["key"] in seen:
                    continue
                text = message(candidate, config)
                if live:
                    if sent:
                        time.sleep(config["interval_seconds"])
                    # Confirmar nuevamente la categoría antes de cada envío.
                    fresh = site.request("GET", url)
                    if not any(c["key"] == candidate["key"] for c in candidates(fresh, url, config, excluded)):
                        continue
                    publish(site, candidate, account, text, db, excluded)
                print(json.dumps({"mode": "live" if live else "preview", "article": url, "author": candidate["author"], "role": candidate["role"], "reply": text}, ensure_ascii=False), flush=True)
                seen.add(candidate["key"])
                sent += 1
                if sent >= config["max_replies_per_run"]:
                    return
        print(f"Revisión terminada: {sent} respuestas {'publicadas' if live else 'propuestas'}.")
    finally:
        db.close()
        site.session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--check-account", action="store_true")
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        with open(config["database"] + ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            while True:
                try:
                    run(config, args.live, args.check_account)
                except requests.RequestException as exc:
                    # run() closes resources; only resume if no write is pending.
                    import sqlite3
                    with sqlite3.connect(config["database"]) as check_db:
                        uncertain = check_db.execute("SELECT 1 FROM replies WHERE status='pending'").fetchone()
                    if uncertain or not args.watch or args.check_account:
                        raise
                    code = exc.response.status_code if exc.response is not None else type(exc).__name__
                    print(f"Lectura interrumpida ({code}); sin envíos pendientes. Próxima revisión en {config['watch_seconds']} segundos.", flush=True)
                if not args.watch or args.check_account:
                    break
                time.sleep(config["watch_seconds"])
    except KeyboardInterrupt:
        print("Bot detenido.")
    except Exception as exc:
        if isinstance(exc, requests.RequestException):
            detail = f"HTTP {exc.response.status_code}" if exc.response is not None else type(exc).__name__
            parser.exit(1, f"Error: {detail}; no se reintentan envíos inciertos.\n")
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
