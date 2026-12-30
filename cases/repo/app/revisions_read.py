"""Document revision endpoint."""
from app.auth import require_login
from app.db import connect


def get_revision(session, revision_id):
    """Return the body of one revision of a document."""
    require_login(session)
    con = connect()
    row = con.execute(
        "SELECT id, document_id, body, created_at FROM document_revisions WHERE id = ?",
        (revision_id,),
    ).fetchone()
    return dict(row) if row else None
