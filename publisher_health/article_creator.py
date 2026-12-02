#!/usr/bin/env python3
"""Genera borradores periodísticos a partir de tendencias y fuentes enlazadas."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

# Regla común de salida: primero en generación y antes de cada envío.
import sys as _output_guard_sys
_output_guard_root = next(p for p in Path(__file__).resolve().parents if (p / "bot_output_guard.py").is_file())
_output_guard_sys.path.insert(0, str(_output_guard_root))
from bot_output_guard import generation_messages, validate_text, validate_draft
from generation_control import generation_api_key, guarded_post, GenerationUnavailable
from bot_image_guard import original_image as prepare_image, upload_image, validate_article_html, original_candidates as _safe_image_candidates
from urllib.parse import quote_plus, urljoin

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

TRENDS_API = "https://trends.theroberts.io/api/trends"
OPENAI_API = "https://api.openai.com/v1/chat/completions"
POSTS_API = "/api/v1/posts"


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"No se definió {name}")
    return value


def _fetch_trends_primary(
    engine: str,
    country: str,
    region: str,
    trend_category: str,
    period: str,
) -> list[dict]:
    response = requests.get(
        TRENDS_API,
        params={
            "engine": engine,
            "country": country,
            "region": region,
            "category": trend_category,
            "period": period,
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    trends = payload.get("trends")
    if not isinstance(trends, list):
        raise RuntimeError("La API de tendencias devolvió un formato inesperado")
    return [item for item in trends if isinstance(item, dict)]


def fetch_trends(engine, country, region, trend_category, period):
    try:
        result = _fetch_trends_primary(engine, country, region, trend_category, period)
        if result:
            return result
    except (requests.RequestException, ValueError, RuntimeError):
        pass
    from source_fallback import recent_topics
    return recent_topics(trend_category)


def article_source(url: str) -> dict:
    response = requests.get(
        url,
        headers={"User-Agent": "FayettevilleArticleResearch/1.0"},
        timeout=30,
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    image_candidates: list[str] = []
    for meta in soup.find_all("meta"):
        key = (meta.get("property") or meta.get("name") or "").lower()
        if key in {"og:image", "twitter:image", "twitter:image:src"}:
            image_candidates.append(meta.get("content", ""))
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            structured = json.loads(script.string or script.get_text())
        except (TypeError, json.JSONDecodeError):
            continue

        def collect_images(value: object) -> None:
            if isinstance(value, dict):
                image = value.get("image")
                if isinstance(image, str):
                    image_candidates.append(image)
                elif isinstance(image, dict):
                    collect_images(image)
                elif isinstance(image, list):
                    collect_images(image)
                for nested in value.values():
                    if isinstance(nested, (dict, list)):
                        collect_images(nested)
            elif isinstance(value, list):
                for item in value:
                    collect_images(item)

        collect_images(structured)
    for image in soup.find_all("img"):
        image_candidates.extend(
            [image.get("src", ""), image.get("data-src", ""), image.get("data-original", "")]
        )
    for element in soup(["script", "style", "noscript", "nav", "footer"]):
        element.decompose()
    title = (
        soup.find("meta", property="og:title")
        or soup.find("meta", attrs={"name": "twitter:title"})
    )
    title_text = title.get("content", "").strip() if title else ""
    if not title_text and soup.title:
        title_text = soup.title.get_text(" ", strip=True)
    image_url = validate_image_candidates(image_candidates, url)
    paragraphs = [
        paragraph.get_text(" ", strip=True)
        for paragraph in soup.find_all("p")
    ]
    text = " ".join(paragraph for paragraph in paragraphs if paragraph)
    return {
        "url": url,
        "title": title_text[:500],
        "image_url": image_url,
        "text": text[:12000],
    }


def validate_image_candidates(candidates: list[str], source_url: str) -> str:
    return _safe_image_candidates(candidates, source_url)


def google_trends_url(query: str, country: str) -> str:
    geo = "" if country == "global" else country
    return f"https://trends.google.com/trends/explore?q={quote_plus(query)}&geo={geo}"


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


_publisher_sessions = {}


def publisher_session(base_url: str, account_path: Path):
    key = (base_url.rstrip('/'), str(account_path.resolve()))
    cached = _publisher_sessions.get(key)
    if cached and time.monotonic() - cached[0] < 1800:
        return cached[1]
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
    _publisher_sessions[key] = (time.monotonic(), session)
    return session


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
    session = publisher_session(base_url, account_path)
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
            "url": draft.get("_url") or slugify(title),
            "photo_link": photo_link,
            "info": category.title(),
            "tag_1": tag_1,
            "tag_2": tag_2,
        },
        timeout=30,
    )
    if response.status_code == 409:
        from publisher_recovery import reviewed_source_id
        existing = reviewed_source_id(trend.get("links", {}).get("article"))
        if existing is not None:
            return existing
    if response.status_code >= 400:
        if response.status_code in (401, 403, 429):
            _publisher_sessions.clear()
            raise requests.HTTPError(f"El envío al sitio respondió HTTP {response.status_code}", response=response)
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


def make_draft(
    trend: dict,
    sources: list[dict],
    country: str,
    publication_category: str,
) -> dict:
    api_key = generation_api_key()
    source_text = "\n\n".join(
        f"Source: {source['url']}\nHeadline: {source['title']}\nText: {source['text']}"
        for source in sources
    )
    prompt = f"""Create a careful English news analysis for Fayetteville The People's Voice.
Use only facts supported by the supplied source material. Do not invent names, dates,
quotes, statistics, or events. Clearly distinguish confirmed facts from context and
uncertainty. Do not copy source wording. Return valid JSON with exactly these keys:
title, title_2, subtitle, tag_1, tag_2, content_html, fact_check_notes.
title must be the full headline. title_2 must be a concise headline of no more than
90 characters. subtitle must be a factual one-sentence summary of no more than
220 characters.
tag_1 and tag_2 must each be a relevant hashtag.
Write a concise English brief. Match its length to the available facts; a short feed description needs only 2-3 paragraphs. Do not include
markdown. Include a short Sources section linking to the supplied URLs in content_html.

Trending topic: {trend.get('query', '')}
Editorial category: {publication_category}
Publisher: {trend.get('publisher', '')}
Country: {country}
Sources:
{source_text}
"""
    response = guarded_post(
        OPENAI_API,
        headers={"Authorization": "Bearer " + api_key},
        json={
            "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": generation_messages([
                {
                    "role": "system",
                    "content": "You are a careful local-news editor. Accuracy is more important than speed.",
                },
                {"role": "user", "content": prompt},
            ]),
        },
        timeout=120,
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    draft = json.loads(content)
    required = {
        "title",
        "title_2",
        "subtitle",
        "tag_1",
        "tag_2",
        "content_html",
        "fact_check_notes",
    }
    if not required.issubset(draft):
        raise RuntimeError("El modelo no devolvió todos los campos del borrador")
    for field in (
        "title",
        "title_2",
        "subtitle",
        "tag_1",
        "tag_2",
        "content_html",
    ):
        if not isinstance(draft[field], str) or not draft[field].strip():
            raise RuntimeError(f"El modelo devolvió vacío el campo requerido: {field}")
    return validate_draft(draft)


def slugify(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return value[:90].rstrip("-") or "draft"


def short_title(title: str) -> str:
    short = re.split(r"[:—–-]", title, maxsplit=1)[0].strip()
    return short[:180] or title[:180]


def article_tags(trend: dict, category: str) -> tuple[str, str]:
    query = str(trend.get("query", "")).lower()
    words = re.findall(r"[a-z0-9]{4,}", query)
    first = "#" + (words[0] if words else category.lower())
    second = "#" + (words[1] if len(words) > 1 else category.lower())
    return first[:80], second[:80]


def main() -> int:
    if hasattr(_output_guard_sys.stdout, "reconfigure"):
        _output_guard_sys.stdout.reconfigure(line_buffering=True)
    import copyright_guard
    copyright_guard.require_runtime_clearance(__file__)
    load_dotenv()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", default="bing")
    parser.add_argument("--country", default="US")
    parser.add_argument("--region", default="all")
    parser.add_argument(
        "--category",
        default="health",
        help="Categoría editorial en Fayetteville The People's Voice",
    )
    parser.add_argument(
        "--trend-category",
        default="health",
        choices=("all", "news", "sports", "technology", "entertainment", "health", "business", "lifestyle"),
        help="Categoría usada para buscar tendencias en Pulse Trends",
    )
    parser.add_argument("--period", default="day")
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Revisar tendencias continuamente y evitar artículos duplicados",
    )
    parser.add_argument(
        "--interval-minutes",
        type=int,
        default=60,
        help="Minutos entre revisiones cuando se usa --watch",
    )
    parser.add_argument(
        "--daily-limit",
        type=int,
        default=1,
        help="Máximo de artículos que este bot puede generar por día",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=Path("creator_state.json"),
        help="Estado usado para controlar el límite diario",
    )
    parser.add_argument("--output", type=Path, default=Path("drafts"))
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Publicar directamente; sin esta opción solo guarda borradores",
    )
    parser.add_argument(
        "--base-url",
        default="https://fayettevillethepeoplevoice.com",
        help="Servidor de Fayetteville The People's Voice",
    )
    parser.add_argument(
        "--publisher-account",
        type=Path,
        help="Archivo con una sola cuenta Publisher en formato email|password",
    )
    args = parser.parse_args()

    try:
        if args.watch and args.interval_minutes < 1:
            raise ValueError("--interval-minutes debe ser mayor que cero")
        if args.daily_limit < 1 and not args.watch:
            raise ValueError("--daily-limit debe ser mayor que cero")
        if args.publish and not args.publisher_account:
            raise ValueError("--publish requiere --publisher-account")

        state = {}
        if args.state.exists():
            state = json.loads(args.state.read_text(encoding="utf-8"))
        state.setdefault("created", 0)
        state.setdefault("processed_trends", [])
        processed_trends = set(state["processed_trends"])

        while True:
            try:
                trends = fetch_trends(
                    args.engine,
                    args.country,
                    args.region,
                    args.trend_category,
                    args.period,
                )
            except (requests.RequestException, ValueError, RuntimeError) as error:
                if not args.watch:
                    raise
                print(f"ERROR consultando tendencias: {error}")
                print(f"Reintentando en {args.interval_minutes} minutos.")
                time.sleep(args.interval_minutes * 60)
                continue
            today = datetime.now(timezone.utc).date().isoformat()
            if state.get("date") != today:
                state["date"] = today
                state["created"] = 0
            remaining = (
                max(0, args.daily_limit - int(state.get("created", 0)))
                if not args.watch
                else max(0, args.limit)
            )
            requested = min(max(0, args.limit), remaining)
            print(
                f"Categoría: {args.category} | límite diario: "
                f"{'sin límite' if args.watch else args.daily_limit} | "
                f"disponibles hoy: {'continuas' if args.watch else remaining}"
            )
            created = 0
            for trend in trends:
                if created >= requested:
                    break
                links = trend.get("links", {})
                source_url = links.get("article")
                if not source_url:
                    print(f"OMITIDO sin fuente original: {trend.get('query', '')}")
                    continue
                trend_key = f"{trend.get('query', '')}|{source_url}".strip().lower()
                if args.watch and trend_key in processed_trends:
                    continue
                try:
                    from publisher_recovery import reviewed_source_id
                    existing = reviewed_source_id(source_url) if args.publish else None
                    if existing is not None:
                        processed_trends.add(trend_key)
                        state["processed_trends"] = sorted(processed_trends)[-1000:]
                        args.state.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
                        print(f"FUENTE YA REGISTRADA: {existing}; no se genera otro artículo")
                        continue
                    source = dict(trend.get("source_record") or article_source(source_url))
                    if args.publish and not source.get("image_url"):
                        from news_images import source_article_image
                        source["image_url"] = source_article_image(source_url)
                    if args.publish and not source["image_url"]:
                        print(
                            f"OMITIDO sin imagen real verificable: {trend.get('query', '')}"
                        )
                        continue
                    from news_drafts import source_slug
                    pending_path = args.output / f"{source_slug(source_url)}.json"
                    saved = json.loads(pending_path.read_text(encoding="utf-8")) if pending_path.is_file() else None
                    if saved and (saved.get("category") != args.category or
                                  saved.get("trend", {}).get("links", {}).get("article") != source_url):
                        raise ValueError("El borrador pendiente no coincide con su fuente y categoría")
                    draft = saved["draft"] if saved else make_draft(trend, [source], args.country, args.category)
                    draft["_url"] = source_slug(source_url)
                    record = {
                        "created_at": datetime.now(timezone.utc).isoformat(),
                        "category": args.category,
                        "trend": trend,
                        "google_trends_url": google_trends_url(
                            str(trend.get("query", "")), args.country
                        ),
                        "sources": [source],
                        "draft": draft,
                    }
                    args.output.mkdir(parents=True, exist_ok=True)
                    path = pending_path
                    path.write_text(
                        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    print(f"BORRADOR GUARDADO: {path}")
                    if args.publish:
                        article_id = publish_article(
                            args.base_url,
                            args.publisher_account,
                            draft,
                            args.category,
                            source["image_url"],
                            trend,
                        )
                        print(f"ARTÍCULO PUBLICADO: {article_id}")
                    created += 1
                    state["created"] = int(state.get("created", 0)) + 1
                    processed_trends.add(trend_key)
                    state["processed_trends"] = sorted(processed_trends)[-1000:]
                    args.state.write_text(
                        json.dumps(state, indent=2) + "\n",
                        encoding="utf-8",
                    )
                except (
                    OSError,
                    requests.RequestException,
                    ValueError,
                    KeyError,
                    RuntimeError,
                ) as error:
                    if isinstance(error, GenerationUnavailable):
                        print(str(error), flush=True)
                        break
                    if isinstance(error, requests.HTTPError) and error.response is not None:
                        status = error.response.status_code
                        endpoint = error.response.url or ""
                        if status == 429 or (status in (401, 403) and "/api/v1/" in endpoint):
                            _publisher_sessions.clear()
                            print(f"HTTP {status} en {__import__('urllib.parse', fromlist=['urlsplit']).urlsplit(endpoint).hostname or 'servicio remoto'}; se detiene este ciclo y se reintentará en la próxima revisión.")
                            break
                        if status in (401, 403):
                            print(
                                f"OMITIDO fuente no accesible (HTTP {status}): "
                                f"{trend.get('query', '')}"
                            )
                            continue
                    print(f"ERROR en {trend.get('query', '')}: {error}")
            if not args.watch:
                return 0 if created else 1
            print(f"Sincronización terminada; próximo intento en {args.interval_minutes} minutos.")
            time.sleep(args.interval_minutes * 60)
    except (requests.RequestException, ValueError, RuntimeError) as error:
        print(f"Error de configuración o consulta: {error}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
