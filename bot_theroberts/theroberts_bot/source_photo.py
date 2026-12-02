"""Download the primary photograph from the original source article."""
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from PIL import Image, UnidentifiedImageError

MAX_BYTES = 10_000_000


def public_image_url(value, base):
    url = urljoin(base, value.strip()) if isinstance(value, str) and value.strip() else ""
    parsed = urlparse(url)
    return url if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password else None


def image_url(soup, page_url):
    for attrs in ({"property": "og:image:secure_url"}, {"property": "og:image"}, {"name": "twitter:image"}):
        meta = soup.find("meta", attrs=attrs)
        url = public_image_url(meta.get("content", ""), page_url) if meta else None
        if url:
            return url
    body = soup.select_one(".articlebody, .post-body, [itemprop='articleBody']") or soup.find("main") or soup.find("article")
    for img in body.find_all("img") if body else []:
        url = public_image_url(img.get("data-src") or img.get("src", ""), page_url)
        if url:
            return url
    return None


def download_source_photo(draft, path):
    sources = draft.get("sources") or []
    if not sources:
        raise ValueError("Falta el artículo original para obtener su foto")
    source = sources[0]
    page_url = public_image_url(source.get("url"), source.get("url", ""))
    if not page_url:
        raise ValueError("La fuente original necesita una URL HTTPS")
    # Never send dashboard cookies or credentials to a source or its image host.
    with requests.Session() as session:
        session.headers["User-Agent"] = "TheRobertsEditorialResearch/1.0 (+https://theroberts.io)"
        url = public_image_url(source.get("image_url"), page_url)
        if not url:
            page = session.get(page_url, timeout=30)
            page.raise_for_status()
            url = image_url(BeautifulSoup(page.text, "html.parser"), page.url)
        if not url:
            raise ValueError("El artículo original no tiene foto accesible")
        with session.get(url, timeout=30, stream=True) as response:
            response.raise_for_status()
            if not response.headers.get("Content-Type", "").lower().startswith("image/"):
                raise ValueError("La foto original no es un archivo de imagen")
            content = bytearray()
            for chunk in response.iter_content(65536):
                content.extend(chunk)
                if len(content) > MAX_BYTES:
                    raise ValueError("La foto original supera 10 MB")
    try:
        with Image.open(BytesIO(content)) as photo:
            formats = {"JPEG": (".jpg", "image/jpeg"), "PNG": (".png", "image/png"), "WEBP": (".webp", "image/webp")}
            if photo.format not in formats or photo.width < 320 or photo.height < 180:
                raise ValueError("La foto original no tiene un formato o tamaño adecuado")
            extension, mime = formats[photo.format]
            photo.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError("La foto original está dañada o no es válida") from error
    target = Path(path).with_suffix(extension)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return {"path": str(target), "mime": mime, "image_url": url,
            "source_url": page_url, "publisher": source.get("publisher", "Source")}
