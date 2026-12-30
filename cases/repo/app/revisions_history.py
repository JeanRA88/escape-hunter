"""Document history with an ownership check on the parent document."""
from app.auth import Forbidden, current_account
from app.db import connect


def list_revisions(session, document_id):
    """All the revisions of a document of the caller's account."""
    con = connect()
    document = con.execute(
        "SELECT id FROM documents WHERE id = ? AND account_id = ?",
        (document_id, current_account(session)),
    ).fetchone()
    if document is None:
        raise Forbidden("not found")
    return con.execute(
        "SELECT id, author_id, created_at FROM document_revisions WHERE document_id = ? ORDER BY created_at DESC",
        (document_id,),
    ).fetchall()
