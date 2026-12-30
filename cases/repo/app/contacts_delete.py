"""Contact deletion endpoint."""
from app.auth import require_login
from app.db import connect


def delete_contact(session, contact_id):
    """Delete a contact."""
    require_login(session)
    con = connect()
    con.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))
    con.commit()
    return {"deleted": contact_id}
