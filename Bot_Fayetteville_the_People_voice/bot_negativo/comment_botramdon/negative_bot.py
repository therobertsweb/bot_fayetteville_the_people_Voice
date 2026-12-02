#!/usr/bin/env python3
"""Comentarios críticos y respuestas por cuenta, con exclusión de contenido propio."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# Regla común de salida: primero en generación y antes de cada envío.
import sys as _output_guard_sys
_output_guard_root = next(p for p in Path(__file__).resolve().parents if (p / "bot_output_guard.py").is_file())
_output_guard_sys.path.insert(0, str(_output_guard_root))
from bot_output_guard import generation_messages, validate_text, validate_draft

import requests
from generation_control import GenerationUnavailable
from dotenv import load_dotenv

from bot import (Article, AuthenticatedSession, api_articles, login, make_comment, publish_comment,
                 read_accounts, read_requested_slugs)


def identity(value: dict, *, author: bool = False) -> dict[str, str]:
    """Solo IDs y correos: los nombres visibles no identifican una cuenta."""
    result = {}
    if author:
        for key in ("author", "user", "created_by"):
            nested = value.get(key)
            if isinstance(nested, dict):
                result.update(identity(nested))
        for key in ("author_id", "user_id", "created_by_id"):
            if value.get(key) is not None:
                result["id"] = str(value[key])
        for key in ("author_email", "user_email"):
            if value.get(key):
                result["email"] = str(value[key]).strip().casefold()
    else:
        if value.get("id") is not None:
            result["id"] = str(value["id"])
        if value.get("email"):
            result["email"] = str(value["email"]).strip().casefold()
    return result


def ownership(item: dict, current: dict) -> bool | None:
    author = identity(item, author=True)
    common = author.keys() & current.keys()
    if not common:
        return None
    # Cualquier coincidencia excluye el contenido incluso si otro campo difiere.
    return any(author[key] == current[key] for key in common)


def current_identity(session, base_url, payload, email):
    result = {"email": email.strip().casefold()}
    for container in (payload, payload.get("data", {})):
        if isinstance(container, dict):
            for key in ("user", "account"):
                if isinstance(container.get(key), dict):
                    result.update(identity(container[key]))
    if "id" not in result:
        endpoint = os.getenv("API_ME_PATH", "/api/v1/auth/me")
        response = session.get(base_url + endpoint, timeout=30)
        if response.status_code not in (404, 405):
            response.raise_for_status()
            data = response.json()
            data = data.get("data", data)
            if isinstance(data, dict):
                result.update(identity(data.get("user", data)))
    return result


def comments(session, base_url, post_id):
    endpoint = os.getenv("API_COMMENTS_PATH", "/api/v1/posts/{post_id}/comments")
    page = 1
    while True:
        response = session.get(base_url + endpoint.format(post_id=post_id),
                               params={"page": page}, timeout=30)
        response.raise_for_status()
        payload = response.json()
        rows = payload.get("data", [])
        if not isinstance(rows, list):
            raise ValueError("La lista de comentarios debe contener data como lista")
        yield from rows
        if page >= int(payload.get("pages", 1)):
            break
        page += 1


def publish_reply(session, base_url, article, target_id, text):
    text = validate_text(text)
    endpoint = os.getenv("API_REPLY_PATH", "/api/v1/posts/{post_id}/comments")
    parent_field = os.getenv("API_REPLY_PARENT_FIELD", "parent_id")
    response = session.post(base_url + endpoint.format(post_id=article.id, comment_id=target_id),
                            json={"content": text, parent_field: target_id}, timeout=30)
    response.raise_for_status()
    draft_id = response.json().get("data", {}).get("id")
    if draft_id is None:
        raise RuntimeError("La API no devolvió el ID del borrador de respuesta")
    response = session.post(base_url + f"/api/v1/comments/{draft_id}/publish", json={}, timeout=30)
    response.raise_for_status()


def load_actions(path):
    if not path.exists():
        return set()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("version") != 1 or not isinstance(payload.get("actions"), list):
        raise ValueError("Estado incompatible; usa un archivo propio para el bot negativo")
    return set(payload["actions"])


def save_actions(path, actions):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps({"version": 1, "actions": sorted(actions)}, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def process(session, base_url, articles, account, current, args, actions):
    failures = 0
    account_key = current.get("id", account.email.casefold())
    for article in articles:
        try:
            response = session.get(base_url + f"/api/v1/posts/{article.id}", timeout=30)
            response.raise_for_status()
            detail = response.json()["data"]
            own_post = ownership(detail, current)
            if own_post is not False:
                reason = "artículo propio" if own_post else "autor no verificable"
                print(f"OMITIDO {account.email} / artículo {article.id}: {reason}")
                continue
            title, body = detail["title"], detail["content"]
            # Se captura antes de publicar para no responder al comentario recién creado.
            targets = list(comments(session, base_url, article.id)) if args.mode != "comments" else []
            jobs = []
            if args.mode != "replies":
                jobs.append((f"{account_key}:post:{article.id}", None))
            for target in targets:
                if ownership(target, current) is not False:
                    print(f"OMITIDA respuesta a {target.get('id')}: comentario propio o autor no verificable")
                    continue
                if target.get("id") is None or not target.get("content"):
                    continue
                jobs.append((f"{account_key}:post:{article.id}:reply:{target['id']}", target))
            for key, target in jobs:
                if key in actions:
                    continue
                try:
                    text = args.comment or make_comment(title, body, negative=True,
                                                       reply_to=target["content"] if target else None)
                    print(f"\n{account.email} / artículo {article.id}" +
                          (f" / respuesta a {target['id']}" if target else "") + f"\n{text}")
                    if args.publish:
                        if target:
                            publish_reply(session, base_url, article, target["id"], text)
                        else:
                            publish_comment(session, base_url, article, text)
                        actions.add(key)
                        save_actions(args.state, actions)
                        print("PUBLICADO")
                    else:
                        print("PREVISUALIZACIÓN: no se publicó")
                        actions.add(key)
                    time.sleep(max(0, args.delay))
                except GenerationUnavailable:
                    raise
                except (requests.RequestException, RuntimeError, ValueError, KeyError) as error:
                    failures += 1
                    print(f"ERROR {key}: {error}", file=sys.stderr)
        except GenerationUnavailable:
            raise
        except (requests.RequestException, RuntimeError, ValueError, KeyError) as error:
            failures += 1
            print(f"ERROR {account.email} / artículo {article.id}: {error}", file=sys.stderr)
    return failures


def main():
    root = Path(__file__).resolve().parent
    load_dotenv(root / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("SITE_BASE_URL", "http://127.0.0.1:5001"))
    parser.add_argument("--accounts", type=Path, default=root / "accounts.txt")
    parser.add_argument("--urls", type=Path)
    parser.add_argument("--state", type=Path, default=root / "negative_processed.json")
    parser.add_argument("--mode", choices=("both", "comments", "replies"), default=os.getenv("NEGATIVE_MODE", "both"))
    parser.add_argument("--comment", help="Texto fijo para probar sin OpenAI")
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--check", action="store_true", help="Verificar login, autoría y lectura de comentarios sin generar ni publicar")
    parser.add_argument("--delay", type=float, default=float(os.getenv("NEGATIVE_DELAY", "5")))
    parser.add_argument("--interval", type=float, default=float(os.getenv("NEGATIVE_INTERVAL", "600")))
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")
    sessions = []
    failures = 0
    try:
        accounts = read_accounts(args.accounts)
        actions = load_actions(args.state)
        seen_accounts = set()
        for account in accounts:
            session = AuthenticatedSession(base_url, account)
            try:
                payload = login(session, base_url, account.email, account.password)
                current = current_identity(session, base_url, payload, account.email)
                key = current.get("id", current["email"])
                if key in seen_accounts:
                    session.close()
                    continue
                seen_accounts.add(key)
                sessions.append((account, session, current))
            except (requests.RequestException, RuntimeError, ValueError) as error:
                failures += 1
                session.close()
                print(f"CUENTA OMITIDA {account.email}: {error}", file=sys.stderr)
        if not sessions:
            raise ValueError("No hay cuentas disponibles")
        while True:
            for account, session, current in sessions:
                try:
                    articles = api_articles(session, base_url)
                    if args.urls:
                        slugs = read_requested_slugs(args.urls)
                        articles = [article for article in articles if article.slug in slugs]
                    if args.check:
                        if "id" not in current:
                            raise ValueError("El login no devolvió un ID de usuario verificable")
                        print(f"CUENTA OK: {account.email}; ID {current['id']}; {len(articles)} artículos")
                        for article in articles[:1]:
                            detail_response = session.get(base_url + f"/api/v1/posts/{article.id}", timeout=30)
                            detail_response.raise_for_status()
                            if ownership(detail_response.json()["data"], current) is None:
                                raise ValueError("El detalle del artículo no devuelve autor verificable")
                            targets = list(comments(session, base_url, article.id))
                            if any(ownership(target, current) is None for target in targets):
                                raise ValueError("Hay comentarios sin autor verificable")
                            print(f"LECTURA OK: artículo {article.id}; {len(targets)} comentarios")
                        continue
                    failures += process(session, base_url, articles, account, current, args, actions)
                except GenerationUnavailable as error:
                    failures += 1
                    print(str(error), file=sys.stderr, flush=True)
                    break
                except (requests.RequestException, RuntimeError, ValueError, KeyError, OSError) as error:
                    failures += 1
                    print(f"ERROR {account.email}: {error}", file=sys.stderr)
            if args.check or not args.watch:
                return 1 if failures else 0
            time.sleep(max(1, args.interval))
    except (OSError, ValueError, requests.RequestException, RuntimeError, KeyError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0
    finally:
        for _, session, _ in sessions:
            session.close()


if __name__ == "__main__":
    raise SystemExit(main())
