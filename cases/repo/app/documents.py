"""Helpers for documents."""
from app.auth import Forbidden


def ensure_document(con, document_id):
    """Raise Forbidden unless the document exists."""
    row = con.execute("SELECT id FROM documents WHERE id = ?", (document_id,)).fetchone()
    if row is None:
        raise Forbidden("not found")
    return row
