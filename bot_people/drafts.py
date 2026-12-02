"""Local draft handoff. This module never sends requests to the publishing site."""
import json
import os
from pathlib import Path
import tempfile

from publisher import article_fields


def enqueue(connection, draft_id, directory):
    row = connection.execute(
        'SELECT case_key, created_at, run_id, article FROM drafts WHERE id=?', (draft_id,)
    ).fetchone()
    if row is None:
        raise ValueError('Borrador no encontrado.')
    case_key, created_at, run_id, encoded = row
    article = json.loads(encoded)
    payload = {
        'schema_version': 1,
        'status': 'draft',
        'draft_id': draft_id,
        'case_key': case_key,
        'created_at': created_at,
        'research_run_id': run_id,
        'review_required': True,
        'title': article['title'],
        'summary': article['summary'],
        'content_html': article_fields(article, 'nwa-missing-person-' + case_key, created_at)['ckeditor'],
        'article': article,
    }
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # The ID is a digest in the database; hash it again before using it as a path.
    import hashlib
    target = directory / (hashlib.sha256(draft_id.encode()).hexdigest()[:24] + '.json')
    content = json.dumps(payload, ensure_ascii=False, indent=2)
    if target.exists() and target.read_text() == content:
        return target
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory,
                                         prefix='.draft-', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target
