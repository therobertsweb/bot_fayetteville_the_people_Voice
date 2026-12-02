#!/usr/bin/env python3
"""Bot independiente: API para artículos y formularios web para comentarios."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import random
import unicodedata
from email.utils import parsedate_to_datetime
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

# Regla común de salida: primero en generación y antes de cada envío.
import sys as _output_guard_sys
_output_guard_root = next(p for p in Path(__file__).resolve().parents if (p / "bot_output_guard.py").is_file())
_output_guard_sys.path.insert(0, str(_output_guard_root))
from bot_output_guard import generation_messages, validate_text, validate_draft
from generation_control import generation_api_key, guarded_post, GenerationUnavailable

import requests
from dotenv import load_dotenv

API_POSTS = "/api/v1/posts"
API_POST_DETAIL = "/api/v1/posts/{post_id}"
API_COMMENT_DRAFT = "/api/v1/posts/{post_id}/comments"
API_COMMENT_PUBLISH = "/api/v1/comments/{draft_id}/publish"


@dataclass(frozen=True)
class Article:
    id: int
    title: str
    slug: str


@dataclass(frozen=True)
class Account:
    email: str
    password: str


class ApiAuthError(RuntimeError):
    """Authentication failed or the API temporarily rejected a login."""


class RejectedComment(RuntimeError):
    """The server explicitly rejected draft creation; no draft exists."""


class PacedSession(requests.Session):
    """Shared pacing across accounts; never automatically retry a write."""
    next_request = 0.0
    interval = 2.0

    def request(self, *args, **kwargs):
        time.sleep(max(0, PacedSession.next_request - time.monotonic()))
        try:
            response = super().request(*args, **kwargs)
        finally:
            PacedSession.next_request = time.monotonic() + self.interval
        if response.status_code == 429:
            value = response.headers.get("Retry-After", "60")
            try:
                wait = float(value)
            except ValueError:
                try:
                    wait = parsedate_to_datetime(value).timestamp() - time.time()
                except (ValueError, TypeError, OverflowError):
                    wait = 60
            PacedSession.next_request = time.monotonic() + max(60, wait)
            response.raise_for_status()
        return response


def comment_key(comment: str) -> str:
    normalized = "".join(c for c in unicodedata.normalize("NFKC", comment).casefold()
                         if c.isalnum())
    return hashlib.sha256(normalized.encode()).hexdigest()


def read_journal(path: Path | None) -> dict:
    if path is None or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("El estado debe ser un objeto JSON")
    return data


def write_journal(path: Path, data: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_state(path: Path) -> set[int]:
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {int(post_id) for post_id in data.get("processed_post_ids", [])}
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise ValueError(f"No se pudo leer el estado {path}: {error}") from error


def save_state(path: Path, processed_post_ids: set[int]) -> None:
    data = read_journal(path)
    data["processed_post_ids"] = sorted(processed_post_ids)
    write_journal(path, data)


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"No se definió {name}")
    return value


def api_articles(session: requests.Session, base_url: str) -> list[Article]:
    articles: list[Article] = []
    seen_ids: set[int] = set()
    page = 1
    while True:
        response = session.get(
            f"{base_url}{API_POSTS}",
            params={"page": page},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        items = payload.get("data") if isinstance(payload, dict) else payload
        if isinstance(items, dict):
            items = items.get("items") or items.get("posts") or []
        if not isinstance(items, list):
            raise ValueError(f"La API de artículos devolvió un formato inesperado en la página {page}")
        for item in items:
            if not isinstance(item, dict):
                continue
            article_id = item.get("id") or item.get("post_id")
            if article_id is None:
                continue
            article_id = int(article_id)
            if article_id in seen_ids:
                continue
            title = item.get("title") or ""
            slug = item.get("slug") or item.get("url") or ""
            articles.append(Article(article_id, title, slug))
            seen_ids.add(article_id)
        total_pages = payload.get("pages") if isinstance(payload, dict) else None
        if total_pages is None:
            if not items:
                return articles
            break
        if page >= int(total_pages):
            return articles
        page += 1
    return articles


def read_requested_slugs(path: Path) -> set[str]:
    values = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().rstrip("/")
        if line and not line.startswith("#"):
            values.add(line.rsplit("/", 1)[-1])
    return values


def read_accounts(path: Path) -> list[Account]:
    accounts = []
    seen_emails = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        if "|" not in value:
            raise ValueError(
                f"{path}:{line_number} debe tener el formato email|password"
            )
        email, password = (part.strip() for part in value.split("|", 1))
        if not email or not password:
            raise ValueError(f"{path}:{line_number} contiene una cuenta incompleta")
        if email.casefold() not in seen_emails:
            accounts.append(Account(email, password))
            seen_emails.add(email.casefold())
    if not accounts:
        raise ValueError(f"No hay cuentas en {path}")
    return accounts


def login(session: requests.Session, base_url: str, email: str, password: str) -> int:
    response = session.post(
        f"{base_url}/api/v1/auth/login",
        json={"email": email, "password": password},
        timeout=30,
    )
    if response.status_code in (401, 429):
        try:
            message = response.json().get("error", {}).get("message", "")
        except ValueError:
            message = ""
        suffix = f": {message}" if message else ""
        raise ApiAuthError(f"Login rechazado para {email} (HTTP {response.status_code}){suffix}")
    response.raise_for_status()
    data = response.json()
    token = data.get("access_token")
    if not token:
        raise RuntimeError("La API no devolvió un token de acceso")
    user_id = data.get("user", {}).get("id")
    if user_id is None:
        raise RuntimeError(f"La API no devolvió el ID de usuario para {email}")
    session.headers.update({"Authorization": f"Bearer {token}"})
    session.token_expires_at = time.monotonic() + max(1, int(data.get("expires_in", 900)) - 60)
    return int(user_id)


def article_content(session: requests.Session, base_url: str, article: Article) -> tuple[str, str]:
    response = session.get(
        f"{base_url}{API_POST_DETAIL.format(post_id=article.id)}",
        timeout=30,
    )
    response.raise_for_status()
    data = response.json().get("data", {})
    title = data.get("title")
    content = data.get("content")
    if not title or not content:
        raise RuntimeError(f"No se pudo extraer el artículo {article.id}")
    return title, content


def make_comment(title: str, body: str) -> str:
    angle = random.choice(["Ask a specific question", "Discuss a practical implication",
                           "Reflect on one concrete detail", "Explain what deserves follow-up"])
    api_key = generation_api_key()
    response = guarded_post(
        "https://api.openai.com/v1/chat/completions",
        sender=PacedSession().post,
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            "temperature": 0.7,
            "messages": generation_messages([
                {
                    "role": "system",
                    "content": (
                        "Write one brief, respectful, and relevant comment in English about "
                        "the article. Use only information from the article, do not invent "
                        "facts, and return only the comment. Do not mention that you are a "
                        "bot or an AI."
                    ),
                },
                {"role": "user", "content": f"Approach: {angle}. Avoid generic praise.\nTitle: {title}\n\nArticle:\n{body[:12000]}"},
            ]),
        },
        timeout=90,
    )
    response.raise_for_status()
    comment = (response.json()["choices"][0]["message"]["content"] or "").strip()
    if not comment:
        raise RuntimeError("La API de OpenAI devolvió un comentario vacío")
    return validate_text(comment[:5000])


def normalize_email(value: str | None) -> str:
    return (value or "").strip().lower()


def article_comment_authors(
    session: requests.Session,
    base_url: str,
    article: Article,
    known_comments: set[str] | None = None,
) -> set[int]:
    response = session.get(
        f"{base_url}{API_COMMENT_DRAFT.format(post_id=article.id)}",
        params={"page": 1},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise RuntimeError(
            f"La API de comentarios devolvió un formato inesperado para el artículo {article.id}"
        )
    if known_comments is not None:
        known_comments.update(comment_key(item["content"]) for item in payload["data"]
                              if isinstance(item, dict) and isinstance(item.get("content"), str))
    authors = {
        int(item["author_id"])
        for item in payload["data"]
        if isinstance(item, dict) and item.get("author_id") is not None
    }
    total_pages = int(payload.get("pages", 1))
    for page in range(2, total_pages + 1):
        response = session.get(
            f"{base_url}{API_COMMENT_DRAFT.format(post_id=article.id)}",
            params={"page": page},
            timeout=30,
        )
        response.raise_for_status()
        page_payload = response.json()
        if not isinstance(page_payload, dict) or not isinstance(page_payload.get("data"), list):
            raise RuntimeError(
                f"La API de comentarios devolvió un formato inesperado para el artículo {article.id}"
            )
        if known_comments is not None:
            known_comments.update(comment_key(item["content"]) for item in page_payload["data"]
                                  if isinstance(item, dict) and isinstance(item.get("content"), str))
        authors.update(
            int(item["author_id"])
            for item in page_payload["data"]
            if isinstance(item, dict) and item.get("author_id") is not None
        )
    return authors


def publish_comment(
    session: requests.Session,
    base_url: str,
    article: Article,
    comment: str,
    refresh_auth=None,
) -> None:
    comment = validate_text(comment)
    def authenticated_post(url, payload):
        response = session.post(url, json=payload, timeout=30)
        if response.status_code == 401 and refresh_auth is not None:
            refresh_auth()
            response = session.post(url, json=payload, timeout=30)
        return response

    draft_response = authenticated_post(
        f"{base_url}{API_COMMENT_DRAFT.format(post_id=article.id)}",
        {"content": comment},
    )
    if draft_response.status_code >= 400:
        error_type = RejectedComment if draft_response.status_code in (400, 401, 403, 404, 422) else RuntimeError
        raise error_type(
            f"Comment draft request failed (HTTP {draft_response.status_code}): "
            f"{_api_error(draft_response)}"
        )
    draft_id = draft_response.json().get("data", {}).get("id")
    if not draft_id:
        raise RuntimeError("The comment API did not return a draft ID")
    published_response = authenticated_post(
        f"{base_url}{API_COMMENT_PUBLISH.format(draft_id=draft_id)}",
        {},
    )
    if published_response.status_code >= 400:
        raise RuntimeError(
            f"Comment publish request failed (HTTP {published_response.status_code}): "
            f"{_api_error(published_response)}"
        )


def _api_error(response: requests.Response) -> str:
    try:
        error = response.json().get("error", {})
        return error.get("message", response.text[:300])
    except (ValueError, AttributeError):
        return response.text[:300]


def process_articles(
    session: requests.Session,
    base_url: str,
    articles: list[Article],
    accounts: list[Account],
    publish: bool,
    fixed_comment: str | None,
    delay: float,
    processed_post_ids: set[int],
    state_path: Path | None,
    account_sessions: dict | None = None,
    account_user_ids: dict | None = None,
    failed_accounts: set | None = None,
) -> int:
    account_sessions = account_sessions if account_sessions is not None else {}
    account_user_ids = account_user_ids if account_user_ids is not None else {}
    failed_accounts = failed_accounts if failed_accounts is not None else set()
    journal = read_journal(state_path)
    known_comments = set(journal.get("comment_hashes", []))
    reservations = journal.get("reserved_authors", {})
    completed = 0

    def get_account_session(account_index: int) -> requests.Session:
        if account_index in failed_accounts:
            raise ApiAuthError("Cuenta omitida tras un fallo anterior")
        candidate = accounts[account_index]
        candidate_session = account_sessions.get(account_index)
        if candidate_session is not None:
            expiry = getattr(candidate_session, "token_expires_at", None)
            if isinstance(expiry, (int, float)) and time.monotonic() >= expiry:
                login(candidate_session, base_url, candidate.email, candidate.password)
            return candidate_session
        candidate_session = PacedSession()
        try:
            account_user_ids[account_index] = login(
                candidate_session,
                base_url,
                candidate.email,
                candidate.password,
            )
        except ApiAuthError as error:
            failed_accounts.add(account_index)
            print(f"CUENTA OMITIDA: {error}", file=sys.stderr)
            raise
        account_sessions[account_index] = candidate_session
        return candidate_session

    for article in articles:
        if article.id in processed_post_ids:
            continue
        try:
            existing_authors = article_comment_authors(session, base_url, article, known_comments)
            reserved = set(reservations.get(str(article.id), []))
            for account_index in range(len(accounts)):
                if account_index not in account_user_ids and account_index not in failed_accounts:
                    try:
                        get_account_session(account_index)
                    except ApiAuthError:
                        continue
            rejected_indices = journal.get("rejected_401_accounts", {}).get(str(article.id), [])
            for rejected_index in rejected_indices:
                if rejected_index in account_user_ids:
                    reserved.discard(account_user_ids[rejected_index])
            if rejected_indices and publish and state_path:
                reservations[str(article.id)] = sorted(reserved)
                journal["rejected_401_accounts"].pop(str(article.id), None)
                journal["reserved_authors"] = reservations
                write_journal(state_path, journal)
            if not account_user_ids:
                raise ApiAuthError("No hay cuentas disponibles para verificar comentarios")
            missing_indices = [
                idx for idx, account in enumerate(accounts)
                if idx in account_user_ids and account_user_ids[idx] not in existing_authors
            ]
            if not missing_indices and len(account_user_ids) == len(accounts):
                processed_post_ids.add(article.id)
                if state_path and publish:
                    save_state(state_path, processed_post_ids)
                completed += 1
                continue

            missing_indices = [idx for idx in missing_indices if account_user_ids[idx] not in reserved]
            random.shuffle(missing_indices)
            if missing_indices:
                title, body = article_content(session, base_url, article)
            for account_index in missing_indices:
                account = accounts[account_index]
                account_session = get_account_session(account_index)
                comment = fixed_comment or make_comment(title, body)
                key = comment_key(comment)
                if key in known_comments:
                    print("OMITIDO: comentario repetido; no se publica ni se vuelve a generar")
                    continue
                known_comments.add(key)
                print(f"\n{article.id} - {title}\nAccount {account_index + 1}: {account.email}\n{comment}")
                if publish:
                    # Reserve before writing: a timeout must not cause a duplicate on restart.
                    reserved.add(account_user_ids[account_index])
                    reservations[str(article.id)] = sorted(reserved)
                    if state_path:
                        journal = read_journal(state_path)
                        journal.update(comment_hashes=sorted(known_comments), reserved_authors=reservations)
                        write_journal(state_path, journal)
                    try:
                        publish_comment(account_session, base_url, article, comment,
                                        refresh_auth=lambda: login(account_session, base_url, account.email, account.password))
                    except RejectedComment:
                        reserved.discard(account_user_ids[account_index])
                        reservations[str(article.id)] = sorted(reserved)
                        known_comments.discard(key)
                        if state_path:
                            journal.update(comment_hashes=sorted(known_comments), reserved_authors=reservations)
                            write_journal(state_path, journal)
                        raise
                    existing_authors.add(account_user_ids[account_index])
                    print("PUBLICADO")
                else:
                    print("PREVISUALIZACIÓN: no se publicó")
                if delay > 0:
                    time.sleep(max(0, delay))

            required_authors = set(account_user_ids.values())
            if publish and len(account_user_ids) == len(accounts) and required_authors <= existing_authors:
                processed_post_ids.add(article.id)
                if state_path and publish:
                    save_state(state_path, processed_post_ids)
            completed += 1
        except GenerationUnavailable:
            raise
        except (requests.RequestException, RuntimeError, KeyError, ApiAuthError) as error:
            if isinstance(error, requests.HTTPError) and error.response is not None and error.response.status_code == 429:
                raise
            print(f"ERROR en {article.slug}: {error}", file=sys.stderr)
    return completed


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("SITE_BASE_URL", "http://127.0.0.1:5001"))
    parser.add_argument("--urls", type=Path, help="Archivo con URLs/slugs; si se omite usa todos los artículos de la API")
    parser.add_argument(
        "--accounts",
        type=Path,
        default=Path("accounts.txt"),
        help="Archivo con cuentas en formato email|password",
    )
    parser.add_argument("--list-api", action="store_true", help="Mostrar los artículos disponibles en la API y salir")
    parser.add_argument("--publish", action="store_true", help="Publicar; por defecto solo previsualiza")
    parser.add_argument("--comment", help="Usar este comentario fijo en vez de llamar a OpenAI")
    parser.add_argument("--delay", type=float, default=5, help="Segundos entre comentarios")
    parser.add_argument("--watch", action="store_true", help="Buscar artículos nuevos continuamente")
    parser.add_argument("--state", type=Path, default=Path("processed.json"), help="Archivo de artículos ya procesados")
    parser.add_argument("--request-interval", type=float, default=2, help="Pausa mínima entre peticiones HTTP (segundos)")
    args = parser.parse_args()
    if args.delay < 0 or args.request_interval < 0:
        parser.error("Los intervalos no pueden ser negativos")
    PacedSession.interval = args.request_interval
    state_lock = None
    if args.publish:
        state_lock = args.state.with_suffix(args.state.suffix + ".lock").open("a")
        try:
            fcntl.flock(state_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Ya existe una instancia usando este historial")
    base_url = args.base_url.rstrip("/")
    print("Modo: PUBLICAR" if args.publish else "Modo: PREVISUALIZACIÓN")

    try:
        session = PacedSession()
        articles = api_articles(session, base_url)
        if args.list_api:
            for article in articles:
                print(f"{article.id}\t{article.slug}\t{article.title}")
            return 0
        if args.urls:
            requested = read_requested_slugs(args.urls)
            articles = [article for article in articles if article.slug in requested]
        if not articles and not args.watch:
            raise ValueError("No se encontraron artículos para procesar")
        if not args.accounts.exists():
            raise ValueError(
                f"No se encontró {args.accounts}. Crea ese archivo con una cuenta por línea "
                "en formato email|password."
            )
        accounts = read_accounts(args.accounts)
        processed_post_ids = load_state(args.state)
    except (OSError, ValueError, requests.RequestException, RuntimeError) as error:
        print(f"Error de configuración o conexión: {error}", file=sys.stderr)
        return 2

    account_sessions, account_user_ids, failed_accounts = {}, {}, set()
    while True:
        try:
            articles = [article for article in articles if article.id not in processed_post_ids]
            if articles:
                print(f"Auditando {len(articles)} artículos para comprobar todas las cuentas...")
                process_articles(
                    session,
                    base_url,
                    articles,
                    accounts,
                    args.publish,
                    args.comment,
                    args.delay,
                    processed_post_ids,
                    args.state,
                    account_sessions, account_user_ids, failed_accounts,
                )
            elif args.watch:
                print("No hay artículos nuevos. Próxima búsqueda en 10 minutos.")
        except (requests.RequestException, RuntimeError, ValueError) as error:
            print(f"Error durante la búsqueda: {error}", file=sys.stderr)
        if not args.watch:
            break
        time.sleep(600)
        try:
            articles = api_articles(session, base_url)
            if args.urls:
                requested = read_requested_slugs(args.urls)
                articles = [article for article in articles if article.slug in requested]
        except (OSError, requests.RequestException, ValueError) as error:
            articles = []
            print(f"Error al consultar artículos nuevos: {error}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
