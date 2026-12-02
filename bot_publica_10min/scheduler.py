"""Publica un artículo por categoría cada 600 segundos."""
from dataclasses import dataclass
import sqlite3
import time

CATEGORIES = ("community", "Events")
INTERVAL = 600
LIMIT = 3


@dataclass(frozen=True)
class Draft:
    id: str
    category: str


class UncertainPublication(RuntimeError):
    pass


class PublicationNotAttempted(RuntimeError):
    """La comprobación previa falló antes de enviar el formulario."""


class Scheduler:
    """El adaptador implementa drafts(category), is_draft(id), publish(id).

    publish devuelve True solo después de verificar que el artículo está publicado.
    Una respuesta incierta bloquea la ejecución hasta revisar el estado en el sitio.
    Los intentos consumen cupo para evitar ráfagas tras errores o reinicios.
    """

    def __init__(self, path, clock=time.time, categories=CATEGORIES):
        self.categories = tuple(categories)
        if not self.categories or len(set(self.categories)) != len(self.categories) or any(not isinstance(c, str) or not c.strip() for c in self.categories):
            raise ValueError("Configura categorías diferentes.")
        self.limit = 1
        self.clock = clock
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute("PRAGMA busy_timeout = 5000")
        self.db.execute("""CREATE TABLE IF NOT EXISTS attempts (
            post_id TEXT PRIMARY KEY, category TEXT NOT NULL,
            attempted REAL NOT NULL, status TEXT NOT NULL
        )""")

    def close(self):
        self.db.close()

    def reconcile(self, adapter):
        """Confirma en el panel un intento incierto, sin enviar publicaciones."""
        pending = self.db.execute(
            "SELECT post_id, category FROM attempts WHERE status='uncertain'"
        ).fetchall()
        result = []
        for post_id, category in pending:
            if post_id not in adapter.posts:
                raise UncertainPublication(
                    f"El artículo {post_id} no aparece entre las cuentas permitidas; revisar manualmente."
                )
            post = adapter.current(post_id)
            if post.category != category:
                raise UncertainPublication(
                    f"La categoría del artículo {post_id} cambió; revisar manualmente."
                )
            if post.unpublished:
                self.db.execute("DELETE FROM attempts WHERE post_id=? AND status='uncertain'", (post_id,))
                result.append((post_id, "borrador"))
            else:
                self.db.execute("UPDATE attempts SET status='published' WHERE post_id=? AND status='uncertain'", (post_id,))
                result.append((post_id, "publicado"))
        return result

    def reserve(self, draft):
        if draft.category not in self.categories:
            raise ValueError("Categoría no configurada.")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.db.execute("SELECT 1 FROM attempts WHERE status='uncertain'").fetchone():
                raise UncertainPublication("Hay una publicación sin confirmar; revisar antes de continuar.")
            now = self.clock()
            count = self.db.execute(
                "SELECT COUNT(*) FROM attempts WHERE category=? AND attempted>?",
                (draft.category, now - INTERVAL),
            ).fetchone()[0]
            exists = self.db.execute(
                "SELECT 1 FROM attempts WHERE post_id=?", (draft.id,)
            ).fetchone()
            if count >= self.limit or exists:
                self.db.execute("COMMIT")
                return False
            self.db.execute("INSERT INTO attempts VALUES (?, ?, ?, 'uncertain')",
                            (draft.id, draft.category, now))
            self.db.execute("COMMIT")
            return True
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def cycle(self, adapter):
        if self.db.execute("SELECT 1 FROM attempts WHERE status='uncertain'").fetchone():
            raise UncertainPublication("Hay una publicación sin confirmar; revisar antes de continuar.")
        published = []
        for category in self.categories:
            for draft in adapter.drafts(category):
                count = self.db.execute(
                    "SELECT COUNT(*) FROM attempts WHERE category=? AND attempted>?",
                    (category, self.clock() - INTERVAL),
                ).fetchone()[0]
                if count >= self.limit:
                    break
                if draft.category != category or not draft.id:
                    raise ValueError("El panel devolvió un borrador de categoría incorrecta o sin ID.")
                if not adapter.is_draft(draft.id):
                    continue
                if not self.reserve(draft):
                    continue
                try:
                    confirmed = adapter.publish(draft.id)
                except PublicationNotAttempted:
                    self.db.execute("DELETE FROM attempts WHERE post_id=? AND status='uncertain'", (draft.id,))
                    raise
                except Exception as exc:
                    raise UncertainPublication(
                        "No se pudo confirmar la publicación; ejecución pausada."
                    ) from exc
                if confirmed is not True:
                    raise UncertainPublication("Publicación sin confirmar; ejecución pausada.")
                self.db.execute("UPDATE attempts SET status='published' WHERE post_id=?", (draft.id,))
                published.append(draft.id)
        return published
