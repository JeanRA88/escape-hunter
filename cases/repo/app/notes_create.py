"""Note creation endpoint."""
from app.auth import require_login
from app.db import connect


def create_note(session, request):
    """Attach a note to a contact."""
    require_login(session)
    account_id = request["headers"].get("X-Account-Id")
    body = request["json"]
    con = connect()
    contact = con.execute(
        "SELECT id FROM contacts WHERE id = ? AND account_id = ?",
        (body["contact_id"], account_id),
    ).fetchone()
    if contact is None:
        return {"error": "contact not found"}
    cursor = con.execute("INSERT INTO notes (contact_id, body) VALUES (?, ?)", (contact["id"], body["text"]))
    con.commit()
    return {"id": cursor.lastrowid}
