#!/usr/bin/env python3
"""Genera borradores promocionales de eventos o artículos de tendencias."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

# Regla común de salida: primero en generación y antes de cada envío.
import sys as _output_guard_sys
_output_guard_root = next(p for p in Path(__file__).resolve().parents if (p / "bot_output_guard.py").is_file())
_output_guard_sys.path.insert(0, str(_output_guard_root))
from bot_output_guard import generation_messages, validate_text, validate_draft
from generation_control import guarded_post, GenerationUnavailable
from bot_image_guard import original_image as prepare_image, upload_image, validate_article_html, original_candidates as _safe_image_candidates
from xml.etree import ElementTree
from zoneinfo import ZoneInfo
from urllib.parse import quote_plus, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

TRENDS_API = "https://trends.theroberts.io/api/trends"
OPENAI_API = "https://api.openai.com/v1/chat/completions"
POSTS_API = "/api/v1/posts"
FAYLIB_EVENTS_PAGE = "https://www.faylib.org/events"
FAYLIB_EVENTS_API = "https://www.faylib.org/eeventcaldata"
FAYLIB_TIMEZONE = ZoneInfo("America/Chicago")
FAYETTEVILLE_FLYER_FEED = "https://fayettevilleflyer.com/feed/"


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"No se definió {name}")
    return value


def fetch_trends(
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


def parse_event_datetime(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=FAYLIB_TIMEZONE
    )


def fetch_events(days: int = 90) -> list[dict]:
    if days < 1:
        raise ValueError("--event-days debe ser mayor que cero")
    now = datetime.now(FAYLIB_TIMEZONE)
    response = requests.get(
        FAYLIB_EVENTS_API,
        params={
            "event_type": "0",
            "req": json.dumps(
                {
                    "private": False,
                    "date": now.date().isoformat(),
                    "days": days,
                },
                separators=(",", ":"),
            ),
        },
        headers={"User-Agent": "FayettevilleArticleResearch/1.0"},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list):
        raise RuntimeError("El feed de eventos de Faylib devolvió un formato inesperado")

    events = []
    for event in payload:
        if not isinstance(event, dict):
            continue
        end_value = str(event.get("event_end") or event.get("raw_end_time") or "")
        try:
            event_end = parse_event_datetime(end_value)
        except ValueError:
            continue
        if event_end >= now:
            events.append(event)
    events.sort(
        key=lambda item: parse_event_datetime(
            str(item.get("event_end") or item.get("raw_end_time"))
        )
    )
    return events


def fetch_local_news(lookback_hours: int = 72) -> list[dict]:
    if lookback_hours < 1:
        raise ValueError("--lookback-hours debe ser mayor que cero")
    response = requests.get(
        FAYETTEVILLE_FLYER_FEED,
        headers={"User-Agent": "FayettevilleLocalNewsBot/1.0"},
        timeout=30,
    )
    response.raise_for_status()
    try:
        root = ElementTree.fromstring(response.content)
    except ElementTree.ParseError as error:
        raise RuntimeError(
            "El feed RSS de Fayetteville Flyer devolvió XML inválido"
        ) from error

    cutoff = datetime.now(timezone.utc).timestamp() - lookback_hours * 3600
    stories = []
    for item in root.findall("./channel/item"):
        title = item.findtext("title", default="").strip()
        url = item.findtext("link", default="").strip()
        parsed_url = urlsplit(url)
        if (
            not title
            or parsed_url.scheme != "https"
            or parsed_url.hostname != "fayettevilleflyer.com"
        ):
            continue
        published = item.findtext("pubDate", default="").strip()
        try:
            published_at = parsedate_to_datetime(published)
            if published_at.tzinfo is None:
                published_at = published_at.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError, OverflowError):
            continue
        if published_at.timestamp() < cutoff:
            continue

        description = item.findtext("description", default="")
        excerpt = BeautifulSoup(description, "html.parser")
        summary = excerpt.get_text(" ", strip=True).split(" The post ", 1)[0].strip()
        categories = [
            category.text.strip()
            for category in item.findall("category")
            if category.text and category.text.strip()
        ]
        stories.append(
            {
                "title": title,
                "url": url,
                "summary": summary[:2000],
                "published_at": published_at.astimezone(timezone.utc).isoformat(),
                "categories": categories,
                "id": item.findtext("guid", default=url).strip(),
            }
        )
    return stories


def load_nwaonline_notes(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(
            f"No existe {path}. Crea un JSON con notas originales, tema y URL "
            "de referencia; consulta README.md."
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path} no contiene JSON válido: {error}") from error
    if not isinstance(payload, list):
        raise ValueError(f"{path} debe contener una lista de notas")

    notes = []
    for index, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"La nota {index} debe ser un objeto JSON")
        topic = item.get("topic")
        text = item.get("notes")
        source_url = item.get("source_url")
        if (
            not isinstance(topic, str)
            or not isinstance(text, str)
            or not isinstance(source_url, str)
        ):
            raise ValueError(
                f"La nota {index} necesita topic, notes y source_url como texto"
            )
        topic = topic.strip()
        text = text.strip()
        source_url = source_url.strip()
        parsed_url = urlsplit(source_url)
        hostname = (parsed_url.hostname or "").lower()
        if not topic or not text:
            raise ValueError(f"La nota {index} necesita topic y notes no vacíos")
        if len(topic) > 500 or len(text) > 12_000:
            raise ValueError(
                f"La nota {index} supera el máximo de 500 caracteres para topic "
                "o 12.000 para notes"
            )
        if (
            parsed_url.scheme != "https"
            or parsed_url.username is not None
            or parsed_url.password is not None
            or not (hostname == "nwaonline.com" or hostname.endswith(".nwaonline.com"))
        ):
            raise ValueError(
                f"La nota {index} necesita una URL HTTPS de nwaonline.com"
            )
        notes.append(
            {
                "topic": topic,
                "notes": text,
                "source_url": source_url,
            }
        )
    return notes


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


def event_source(event: dict) -> dict:
    description = event.get("long_description") or event.get("description") or ""
    text = BeautifulSoup(str(description), "html.parser").get_text(" ", strip=True)
    image_name = str(event.get("event_image") or event.get("image") or "").strip()
    image_url = ""
    if image_name:
        image_url = validate_image_candidates(
            [f"https://faylib.libnet.info/images/events/faylib/{image_name}"],
            FAYLIB_EVENTS_PAGE,
        )
    return {
        "url": str(event.get("url") or FAYLIB_EVENTS_PAGE),
        "title": str(event.get("title") or "").strip(),
        "image_url": image_url,
        "text": text[:12000],
        "event": {
            "date": event.get("datestring"),
            "time": event.get("time_string"),
            "location": event.get("location"),
            "room": event.get("venues"),
            "registration_url": event.get("reg_url"),
        },
    }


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
            "url": slugify(title),
            "photo_link": photo_link,
            "info": category.title(),
            "tag_1": tag_1,
            "tag_2": tag_2,
        },
        timeout=30,
    )
    if response.status_code >= 400:
        if response.status_code in (401, 403):
            _publisher_sessions.clear()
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
    api_key = required_env("OPENAI_API_KEY")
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
The HTML content must contain 6-10 paragraphs and 2-4 h2 headings. Do not include
markdown, citations inside the article, or a source list in content_html.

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


def make_event_draft(event: dict, source: dict, publication_category: str) -> dict:
    api_key = required_env("OPENAI_API_KEY")
    event_details = source.get("event", {})
    prompt = f"""Create a careful English promotional community-news article for
Fayetteville The People's Voice about the supplied upcoming Fayetteville Public
Library event. Use only the supplied event facts. Do not invent speakers, dates,
prices, registration requirements, quotes, or benefits. Make clear that the
article promotes an event and include a useful call to action when a registration
URL is supplied. Do not copy source wording. Return valid JSON with exactly these
keys: title, title_2, subtitle, tag_1, tag_2, content_html, fact_check_notes.
title must be the full headline. title_2 must be no more than 90 characters.
subtitle must be one factual sentence of no more than 220 characters.
tag_1 and tag_2 must each be a relevant hashtag.
content_html must contain 4-7 paragraphs and 1-3 h2 headings. Do not use markdown,
citations, or a source list in content_html.

Event title: {event.get('title', '')}
Date: {event_details.get('date', '')}
Time: {event_details.get('time', '')}
Location: {event_details.get('location', '')}
Room: {event_details.get('room', '')}
Registration URL: {event_details.get('registration_url', '')}
Description: {source.get('text', '')}
Editorial category: {publication_category}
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
                    "content": "You are a careful local-news editor promoting verified community events.",
                },
                {"role": "user", "content": prompt},
            ]),
        },
        timeout=120,
    )
    response.raise_for_status()
    draft = json.loads(response.json()["choices"][0]["message"]["content"])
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
    return draft


def make_nwaonline_draft(note: dict, publication_category: str) -> dict:
    api_key = required_env("OPENAI_API_KEY")
    prompt = f"""Write an original, careful English local-news draft with
Fayetteville, Arkansas, as its primary coverage area, using only the
user-authored factual notes below. These notes must be original summaries, not
copied text from NWA Online. Do not access, reproduce, or closely paraphrase any
NWA Online article. Do not invent names, dates, quotes, statistics, events,
causes, or other details not stated in the notes.

First decide whether the notes establish a direct connection to Fayetteville.
Include a story about another place or a state/national issue only when the notes
establish a concrete, direct effect on Fayetteville residents, institutions,
schools, public services, local economy, transportation, or public safety.
Generic relevance to Arkansas or the United States is not enough. If the notes
do not establish this local connection, set is_relevant to false and explain
why in relevance_reason; the article fields may be empty. Otherwise set
is_relevant to true and write the article. If the notes do not support a complete
article, explain the uncertainty in fact_check_notes instead of filling gaps.

Return valid JSON with exactly these keys: is_relevant, relevance_reason, title,
title_2, subtitle, tag_1, tag_2, content_html, fact_check_notes. is_relevant
must be a boolean and relevance_reason must be a string. title must be an
original full headline. title_2 must be no more than 90 characters. subtitle
must be one factual sentence of no more than 220 characters. tag_1 and tag_2
must each be a relevant hashtag. content_html must contain 4-7 paragraphs and
1-3 h2 headings. Do not use markdown, citations, or a source list in
content_html.

User-written topic: {note["topic"]}
Editorial category: {publication_category}
User-authored factual notes:
{note["notes"]}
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
                    "content": "You are a careful local-news editor. Accuracy and original wording are essential.",
                },
                {"role": "user", "content": prompt},
            ]),
        },
        timeout=120,
    )
    response.raise_for_status()
    draft = json.loads(response.json()["choices"][0]["message"]["content"])
    required = {
        "is_relevant",
        "relevance_reason",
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
    if (
        not isinstance(draft["is_relevant"], bool)
        or not isinstance(draft["relevance_reason"], str)
        or not draft["relevance_reason"].strip()
    ):
        raise RuntimeError("El modelo devolvió un filtro geográfico inválido")
    if not draft["is_relevant"]:
        return draft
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
    return draft


def make_local_news_draft(story: dict, publication_category: str) -> dict:
    api_key = required_env("OPENAI_API_KEY")
    prompt = f"""Write an original, careful English local-news draft focused on
Fayetteville, Arkansas. Use only the headline and short RSS excerpt below;
do not access or reproduce the linked article. Do not invent names, dates,
quotes, statistics, events, causes, or other details not stated in the RSS
metadata. Rewrite in original language and do not closely paraphrase the
headline or excerpt.

Return is_relevant=false if the item is not directly about Fayetteville or does
not establish a concrete local connection, or if the supplied metadata does not
contain enough verified facts to write a useful article without speculation.
Otherwise return is_relevant=true and write an original article. For stories
about other Northwest Arkansas cities, include them only when the RSS metadata
explicitly establishes that Fayetteville residents, organizations, schools,
public services, businesses, or officials are involved, or that the event has a
direct effect on Fayetteville. A passing mention of Fayetteville, or general
regional interest, is not enough. Exclude stories about other cities with no
specific Fayetteville connection.

Return valid JSON with exactly these keys: is_relevant, relevance_reason, title,
title_2, subtitle, tag_1, tag_2, content_html, fact_check_notes. is_relevant
must be a boolean; relevance_reason must be a string. If is_relevant is false,
article fields may be empty. Otherwise title must be an original full headline;
title_2 must be no more than 90 characters; subtitle must be one factual
sentence of no more than 220 characters; tag_1 and tag_2 must each be a relevant
hashtag. content_html must contain 4-7 paragraphs and 1-3 h2 headings. Do not
use markdown, citations, or a source list in content_html.

Publisher: {story.get('publisher', 'Fayetteville Flyer')}
Editorial category: {publication_category}
Published: {story.get('published_at', '')}
RSS categories: {", ".join(story.get('categories', []))}
RSS headline: {story["title"]}
RSS excerpt: {story["summary"]}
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
                    "content": "You are a careful Fayetteville local-news editor. Never invent facts.",
                },
                {"role": "user", "content": prompt},
            ]),
        },
        timeout=120,
    )
    response.raise_for_status()
    draft = json.loads(response.json()["choices"][0]["message"]["content"])
    required = {
        "is_relevant",
        "relevance_reason",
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
    if (
        not isinstance(draft["is_relevant"], bool)
        or not isinstance(draft["relevance_reason"], str)
        or not draft["relevance_reason"].strip()
    ):
        raise RuntimeError("El modelo devolvió un filtro geográfico inválido")
    if not draft["is_relevant"]:
        return draft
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
    return draft


def slugify(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return value[:90] or "draft"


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
    parser.add_argument(
        "--source",
        choices=("events", "trends", "nwaonline", "localnews"),
        default="events",
        help="Fuente: eventos, tendencias, notas manuales NWA o RSS local de Fayetteville",
    )
    parser.add_argument("--engine", default="bing")
    parser.add_argument("--country", default="US")
    parser.add_argument("--region", default="all")
    parser.add_argument(
        "--category",
        help="Categoría editorial del artículo",
    )
    parser.add_argument(
        "--nwa-notes",
        type=Path,
        help="JSON con notas factuales originales y enlaces de referencia de NWA Online",
    )
    parser.add_argument(
        "--lookback-hours",
        type=int,
        default=72,
        help="Antigüedad máxima de noticias RSS locales (predeterminado: 72 horas)",
    )
    parser.add_argument(
        "--trend-category",
        default="health",
        choices=("all", "news", "sports", "technology", "entertainment", "health", "business", "lifestyle"),
        help="Categoría usada para buscar tendencias en Pulse Trends",
    )
    parser.add_argument("--period", default="day")
    parser.add_argument(
        "--event-days",
        type=int,
        default=90,
        help="Días futuros que se consultan en el calendario de Faylib",
    )
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Revisar la fuente continuamente y evitar artículos duplicados",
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
        help="Estado usado para controlar el límite diario",
    )
    parser.add_argument("--output", type=Path, help="Directorio donde guardar borradores")
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Publicar directamente en el sitio público; sin esta opción solo guarda borradores",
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
        args.category = args.category or (
            "local-news" if args.source in ("nwaonline", "localnews") else "community"
        )
        if args.source == "nwaonline":
            if args.nwa_notes is None:
                raise ValueError("--source nwaonline requiere --nwa-notes")
            if args.publish:
                raise ValueError(
                    "El modo nwaonline solo genera borradores; no publica "
                    "directamente en NWA Online"
                )
        args.state = args.state or (
            Path("creator_state_localnews.json")
            if args.source == "localnews"
            else (
                Path("creator_state_nwaonline.json")
                if args.source == "nwaonline"
                else Path("creator_state.json")
            )
        )
        args.output = args.output or (
            Path("drafts/localnews")
            if args.source == "localnews"
            else (
                Path("drafts/nwaonline")
                if args.source == "nwaonline"
                else Path("drafts")
            )
        )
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
        state.setdefault("processed_events", [])
        state.setdefault("processed_nwaonline", [])
        state.setdefault("processed_localnews", [])
        processed_trends = set(state["processed_trends"])
        processed_events = set(state["processed_events"])
        processed_nwaonline = set(state["processed_nwaonline"])
        processed_localnews = set(state["processed_localnews"])

        while True:
            try:
                if args.source == "events":
                    items = fetch_events(args.event_days)
                elif args.source == "trends":
                    items = fetch_trends(
                        args.engine,
                        args.country,
                        args.region,
                        args.trend_category,
                        args.period,
                    )
                elif args.source == "localnews":
                    items = fetch_local_news(args.lookback_hours)
                else:
                    items = load_nwaonline_notes(args.nwa_notes)
            except requests.RequestException as error:
                if not args.watch:
                    raise
                print(f"ERROR consultando {args.source}: {error}")
                print(f"Reintentando en {args.interval_minutes} minutos.")
                time.sleep(args.interval_minutes * 60)
                continue
            if args.source == "nwaonline" and not items:
                print(
                    f"Sin notas en {args.nwa_notes}; este modo solo revisa ese "
                    "archivo y no escanea nwaonline.com. Agrega una nota original "
                    "con topic, source_url y notes."
                )
            elif args.source == "localnews" and not items:
                print(
                    "No se encontraron noticias RSS recientes de Fayetteville "
                    f"Flyer en las últimas {args.lookback_hours} horas."
                )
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
                f"Fuente: {args.source} | categoría: {args.category} | límite diario: "
                f"{'sin límite' if args.watch else args.daily_limit} | "
                f"disponibles hoy: {'continuas' if args.watch else remaining}"
            )
            created = 0
            for item in items:
                if created >= requested:
                    break
                if args.source == "events":
                    item_key = str(item.get("id") or item.get("url") or "").strip()
                    label = str(item.get("title") or "evento sin título")
                    if not item_key:
                        print(f"OMITIDO evento sin identificador: {label}")
                        continue
                    if args.watch and item_key in processed_events:
                        continue
                elif args.source == "trends":
                    links = item.get("links", {})
                    source_url = links.get("article")
                    label = str(item.get("query") or "tendencia sin título")
                    if not source_url:
                        print(f"OMITIDO sin fuente original: {label}")
                        continue
                    item_key = f"{item.get('query', '')}|{source_url}".strip().lower()
                    if args.watch and item_key in processed_trends:
                        continue
                elif args.source == "localnews":
                    source_url = item["url"]
                    label = item["title"]
                    item_key = str(item.get("id") or source_url).strip().lower()
                    if args.watch and item_key in processed_localnews:
                        continue
                else:
                    source_url = item["source_url"]
                    label = item["topic"]
                    item_key = source_url.lower()
                    if args.watch and item_key in processed_nwaonline:
                        continue
                try:
                    if args.source == "events":
                        source = event_source(item)
                    elif args.source == "trends":
                        source = article_source(source_url)
                    elif args.source == "localnews":
                        source = {
                            "url": source_url,
                            "title": item["title"],
                            "image_url": "",
                            "text": item["summary"],
                            "published_at": item["published_at"],
                            "categories": item["categories"],
                        }
                        if args.publish:
                            source["image_url"] = article_source(source_url)["image_url"]
                    else:
                        source = {
                            "url": source_url,
                            "title": item["topic"],
                            "image_url": "",
                            "text": item["notes"],
                            "origin": "user-authored-notes",
                        }
                    if args.publish and not source["image_url"]:
                        print(
                            f"OMITIDO sin imagen real verificable: {label}"
                        )
                        continue
                    draft = (
                        make_event_draft(item, source, args.category)
                        if args.source == "events"
                        else (
                            make_draft(item, [source], args.country, args.category)
                            if args.source == "trends"
                            else (
                                make_nwaonline_draft(item, args.category)
                                if args.source == "nwaonline"
                                else make_local_news_draft(
                                    {
                                        **item,
                                        "publisher": "Fayetteville Flyer",
                                    },
                                    args.category,
                                )
                            )
                        )
                    )
                    if args.source in ("nwaonline", "localnews") and not draft["is_relevant"]:
                        print(
                            f"OMITIDO fuera de cobertura o sin datos suficientes: {label} "
                            f"({draft['relevance_reason']})"
                        )
                        if args.source == "nwaonline":
                            processed_nwaonline.add(item_key)
                            state["processed_nwaonline"] = sorted(processed_nwaonline)[-1000:]
                        else:
                            processed_localnews.add(item_key)
                            state["processed_localnews"] = sorted(processed_localnews)[-1000:]
                        args.state.write_text(
                            json.dumps(state, indent=2) + "\n",
                            encoding="utf-8",
                        )
                        continue
                    record = {
                        "created_at": datetime.now(timezone.utc).isoformat(),
                        "category": args.category,
                        "source_type": args.source,
                        "sources": [source],
                        "draft": draft,
                    }
                    if args.source == "events":
                        record["event"] = item
                    elif args.source == "trends":
                        record["trend"] = item
                        record["google_trends_url"] = google_trends_url(
                            str(item.get("query", "")), args.country
                        )
                    elif args.source == "localnews":
                        record["local_news"] = {
                            "publisher": "Fayetteville Flyer",
                            "title": item["title"],
                            "source_url": source_url,
                            "published_at": item["published_at"],
                            "categories": item["categories"],
                        }
                    else:
                        record["nwaonline_reference"] = {
                            "topic": item["topic"],
                            "source_url": source_url,
                        }
                    args.output.mkdir(parents=True, exist_ok=True)
                    path = args.output / f"{slugify(draft['title'])}.json"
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
                            item,
                        )
                        print(f"ARTÍCULO PUBLICADO: {article_id}")
                    created += 1
                    state["created"] = int(state.get("created", 0)) + 1
                    if args.source == "events":
                        processed_events.add(item_key)
                    elif args.source == "trends":
                        processed_trends.add(item_key)
                    elif args.source == "localnews":
                        processed_localnews.add(item_key)
                    else:
                        processed_nwaonline.add(item_key)
                    state["processed_trends"] = sorted(processed_trends)[-1000:]
                    state["processed_events"] = sorted(processed_events)[-1000:]
                    state["processed_nwaonline"] = sorted(processed_nwaonline)[-1000:]
                    state["processed_localnews"] = sorted(processed_localnews)[-1000:]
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
                        if status == 429 or (status in (401, 403) and "/api/v1/auth/login" in endpoint):
                            _publisher_sessions.clear()
                            print(f"HTTP {status} en {__import__('urllib.parse', fromlist=['urlsplit']).urlsplit(endpoint).hostname or 'servicio remoto'}; se detiene este ciclo y se reintentará en la próxima revisión.")
                            break
                        if status in (401, 403):
                            print(
                                f"OMITIDO fuente no accesible (HTTP {status}): "
                                f"{label}"
                            )
                            continue
                    print(f"ERROR en {label}: {error}")
            if not args.watch:
                return 0 if created else 1
            print(f"Sincronización terminada; próximo intento en {args.interval_minutes} minutos.")
            time.sleep(args.interval_minutes * 60)
    except (requests.RequestException, OSError, ValueError, RuntimeError) as error:
        print(f"Error de configuración o consulta: {error}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
