"""Funciones de generación y publicación reutilizadas del publisher original."""
from __future__ import annotations
import os
import re
from pathlib import Path
import sys
_image_guard_root = next(p for p in Path(__file__).resolve().parents
                         if (p / 'bot_image_guard.py').is_file())
sys.path.insert(0, str(_image_guard_root))
from urllib.parse import urljoin
import requests
from bot_output_guard import validate_draft
from bot_image_guard import prepare_image, upload_image, validate_article_html, validate_image_candidates as _safe_image_candidates

POSTS_API = "/api/v1/posts"

def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"No se definió {name}")
    return value


def validate_image_candidates(candidates: list[str], source_url: str) -> str:
    return _safe_image_candidates(candidates, source_url)


def read_account(path: Path) -> tuple[str, str]:
    if not path.exists():
        raise FileNotFoundError(
            f"No existe la cuenta Publisher {path}. "
            "Crea el archivo con una línea email|password o usa una ruta correcta "
            "con --publisher-account."
        )
    values = [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if len(values) != 1 or "|" not in values[0]:
        raise ValueError(f"{path} debe contener exactamente una cuenta email|password")
    email, password = (part.strip() for part in values[0].split("|", 1))
    if not email or not password:
        raise ValueError(f"{path} contiene una cuenta incompleta")
    return email, password


def publish_article(
    base_url: str,
    account_path: Path,
    draft: dict,
    category: str,
    photo_link: str,
    trend: dict,
) -> int:
    validate_draft(draft)
    if not photo_link:
        raise ValueError(
            "La fuente no proporcionó una imagen real y verificable; "
            "el artículo no se publicará"
        )
    validate_article_html(draft["content_html"])
    clean_image = prepare_image(photo_link)
    email, password = read_account(account_path)
    session = requests.Session()
    login = session.post(
        f"{base_url.rstrip('/')}/api/v1/auth/login",
        json={"email": email, "password": password},
        timeout=30,
    )
    login.raise_for_status()
    login_data = login.json()
    token = login_data.get("access_token")
    if not token:
        raise RuntimeError("La API no devolvió un token para la cuenta Publisher")
    session.headers.update({"Authorization": "Bearer " + token})
    photo_link = upload_image(session, base_url, clean_image)
    title = str(draft["title"]).strip()
    title_2 = str(draft.get("title_2") or short_title(title)).strip()
    subtitle = str(draft["subtitle"]).strip()
    tag_1 = str(draft.get("tag_1") or "").strip()
    tag_2 = str(draft.get("tag_2") or "").strip()
    response = session.post(
        f"{base_url.rstrip('/')}{POSTS_API}",
        json={
            "title": title,
            "title_2": title_2,
            "subtitle": subtitle,
            "subtitle_2": subtitle,
            "content": draft["content_html"],
            "categories": category,
            "url": slugify(title),
            "photo_link": photo_link,
            "info": category.title(),
            "tag_1": tag_1,
            "tag_2": tag_2,
        },
        timeout=30,
    )
    if response.status_code >= 400:
        try:
            message = response.json().get("error", {}).get("message", response.text[:300])
        except ValueError:
            message = response.text[:300]
        raise RuntimeError(f"No se pudo publicar el artículo (HTTP {response.status_code}): {message}")
    data = response.json().get("data", {})
    article_id = data.get("id")
    if article_id is None:
        raise RuntimeError("La API no devolvió el ID del artículo publicado")
    return int(article_id)


def slugify(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return value[:90] or "draft"


def short_title(title: str) -> str:
    short = re.split(r"[:—–-]", title, maxsplit=1)[0].strip()
    return short[:180] or title[:180]
