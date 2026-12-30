"""Document revision detail."""
from app.auth import current_account
from app.db import connect


def get_revision(session, revision_id):
    """Return one revision of a document of the caller's account."""
    con = connect()
    row = con.execute(
        "SELECT r.id, r.document_id, r.body FROM document_revisions r "
        "JOIN documents d ON d.id = r.document_id "
        "WHERE r.id = ? AND d.account_id = ?",
        (revision_id, current_account(session)),
    ).fetchone()
    return dict(row) if row else None
