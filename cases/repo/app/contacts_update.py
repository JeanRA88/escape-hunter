"""Contact update endpoint."""
from app.auth import current_account
from app.db import connect


def rename_contact(session, contact_id, name):
    """Rename a contact of the caller's account."""
    con = connect()
    cursor = con.execute(
        "UPDATE contacts SET name = ? WHERE id = ? AND account_id = ?",
        (name, contact_id, current_account(session)),
    )
    con.commit()
    return {"updated": cursor.rowcount}
