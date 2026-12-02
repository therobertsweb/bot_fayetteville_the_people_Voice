"""Bloquear texto editorial en otros idiomas antes de enviarlo al sitio."""
import html
from pathlib import Path
import re
import sys
from functools import lru_cache

sys.path.insert(0, str(Path(__file__).resolve().parent / 'language_deps'))
from langdetect import DetectorFactory, detect_langs
from langdetect.lang_detect_exception import LangDetectException

DetectorFactory.seed = 0
SPANISH = re.compile(r'\b(?:noticias|elecciones|bienvenidos|bienvenido|comunidad|salud|entretenimiento|últimas|actualización|información|artículo|borrador)\b', re.I)


@lru_cache(maxsize=256)
def validate_english(value, context=''):
    text = html.unescape(re.sub(r'<[^>]*>', ' ', value))
    text = re.sub(r'https?://\S+', ' ', text)
    text = ' '.join(text.split())
    if SPANISH.search(text):
        raise ValueError('Borrador bloqueado: contiene texto en español; el contenido debe estar en inglés')
    if context and len(re.findall(r'[A-Za-zÀ-ÿ]+', text)) < 10:
        text += '. ' + html.unescape(re.sub(r'<[^>]*>', ' ', context))
    # Photographer names are proper nouns, not foreign-language editorial prose.
    # Short names such as Daniel Schwen otherwise get classified as German.
    text = re.sub(r'\bPhoto:\s*[^/]+/\s*Wikimedia Commons\b', 'Photo credit: Wikimedia Commons', text)
    samples = [text] if context else [text, *re.split(r'(?<=[.!?])\s+', text)]
    for sample in samples:
        # Short labels and proper names cannot be classified reliably.
        if len(re.findall(r'[A-Za-zÀ-ÿ]+', sample)) < 5:
            continue
        try:
            languages = detect_langs(sample)
        except LangDetectException:
            raise ValueError('Borrador bloqueado: no se pudo confirmar el idioma inglés') from None
        if languages[0].lang != 'en':
            raise ValueError('Borrador bloqueado: el contenido debe estar en inglés')
    return value


def validate_english_draft(draft):
    for field in ('title', 'title_2', 'subtitle', 'subtitle_2', 'tag_1', 'tag_2', 'info', 'content_html', 'content'):
        value = draft.get(field)
        if isinstance(value, str) and value.strip():
            context = draft.get('subtitle', '') if field in ('title', 'title_2') else ''
            validate_english(value, context)
    return draft
