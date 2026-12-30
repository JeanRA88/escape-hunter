"""Attachments of a contact."""
from app.auth import current_account
from app.db import connect


def get_attachment(session, attachment_id):
    """Return one attachment of a contact of the caller's account."""
    con = connect()
    row = con.execute(
        "SELECT a.id, a.filename, a.size FROM attachments a "
        "JOIN contacts c ON c.id = a.contact_id "
        "WHERE a.id = ? AND c.account_id = ?",
        (attachment_id, current_account(session)),
    ).fetchone()
    return dict(row) if row else None
