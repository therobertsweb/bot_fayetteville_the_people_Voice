"""Normalize editorial plain text before escaping it for its output context."""
import html


def decode_entities(value):
    """Decode nested HTML entities, including repeatedly escaped RSS titles."""
    while True:
        decoded = html.unescape(value)
        if decoded == value:
            return value
        value = decoded


def normalize_article_text(draft):
    # HTML content must retain its markup and escaped text/attribute values.
    return {key: decode_entities(value) if key in {
        "title", "title_2", "subtitle", "meta_description", "tag_1", "tag_2"
    } and isinstance(value, str) else value for key, value in draft.items()}


def publication_text(draft):
    """Avoid the site's repeated encoding of straight apostrophes in titles."""
    result = normalize_article_text(draft)
    for key in ("title", "title_2"):
        if isinstance(result.get(key), str):
            result[key] = result[key].replace("'", "’")
    return result
