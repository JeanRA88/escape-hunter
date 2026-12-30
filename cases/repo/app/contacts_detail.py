"""Contact detail with its owner."""
from app.auth import current_account
from app.db import connect


def get_contact(session, contact_id):
    """Return one contact of the caller's account."""
    con = connect()
    row = con.execute(
        "SELECT id, name, email, owner_id FROM contacts WHERE id = ? AND account_id = ?",
        (contact_id, current_account(session)),
    ).fetchone()
    return dict(row) if row else None
