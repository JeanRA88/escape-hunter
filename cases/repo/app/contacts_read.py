"""Contact detail endpoint."""
from app.auth import require_login
from app.db import connect


def get_contact(session, contact_id):
    """Return one contact."""
    require_login(session)
    con = connect()
    row = con.execute(
        "SELECT id, name, email, phone FROM contacts WHERE id = ?",
        (contact_id,),
    ).fetchone()
    return dict(row) if row else None
