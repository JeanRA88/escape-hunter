"""Document history endpoint."""
from app.auth import require_login
from app.db import connect


def list_revisions(session, document_id):
    """All the revisions of a document, newest first."""
    require_login(session)
    con = connect()
    return con.execute(
        "SELECT id, author_id, created_at FROM document_revisions WHERE document_id = ? ORDER BY created_at DESC",
        (document_id,),
    ).fetchall()
