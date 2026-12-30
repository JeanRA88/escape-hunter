"""Shared view of a document history."""
from app.auth import require_login
from app.db import connect
from app.documents import ensure_document


def shared_history(session, document_id):
    """Revisions of a document, for the share dialog."""
    require_login(session)
    con = connect()
    ensure_document(con, document_id)
    return con.execute(
        "SELECT id, author_id, created_at FROM document_revisions WHERE document_id = ? ORDER BY created_at",
        (document_id,),
    ).fetchall()
