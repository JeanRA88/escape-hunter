"""Contact lists and search."""
from app.auth import current_account, require_login
from app.db import connect


def recent_contacts(session, limit=20):
    """The latest contacts of the caller's account."""
    con = connect()
    return con.execute(
        "SELECT id, name FROM contacts WHERE account_id = ? ORDER BY created_at DESC LIMIT ?",
        (current_account(session), limit),
    ).fetchall()


def search_contacts(session, term):
    """Search contacts by name."""
    require_login(session)
    con = connect()
    return con.execute(
        "SELECT id, name, email FROM contacts WHERE name LIKE ? ORDER BY name",
        (f"%{term}%",),
    ).fetchall()
