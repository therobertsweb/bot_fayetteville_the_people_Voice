"""Confirmar envíos antiguos del publicador horario sin publicar artículos."""
import fcntl
import json
from pathlib import Path
import sqlite3
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'bot_publica_10min'))
from reviewed_adapter import Client


def main():
    private = Path(__file__).resolve().parent.parent / 'bot_publica/.private'
    with (private / 'bot.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with sqlite3.connect(private / 'state.sqlite3') as db:
            pending = db.execute("SELECT post_id, category FROM attempts WHERE status='uncertain'").fetchall()
            client = Client()
            confirmed = []
            for identifier, category in pending:
                posts = client.api('GET', f'/admin/posts?cursor={int(identifier)-1}&limit=1')['data']
                post = next((p for p in posts if p['id'] == int(identifier)), None)
                if not post or post.get('categories') != category or type(post.get('published')) is not bool:
                    raise RuntimeError(f'No se pudo verificar el artículo {identifier}; se conserva el bloqueo')
                # Un artículo histórico pendiente no pertenece a la nueva cola revisada.
                # Solo se desbloquea si el sitio confirma que YA está publicado.
                if not post['published']:
                    raise RuntimeError(f'El artículo histórico {identifier} sigue en borrador; requiere revisión')
                confirmed.append(identifier)
            if confirmed:
                stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
                backup = sqlite3.connect(private / f'state-before-reconcile-{stamp}.sqlite3')
                try:
                    db.backup(backup)
                finally:
                    backup.close()
                for identifier in confirmed:
                    db.execute("UPDATE attempts SET status='published' WHERE post_id=? AND status='uncertain'", (identifier,))
            print(json.dumps({'confirmed_published': confirmed}))


if __name__ == '__main__':
    main()
