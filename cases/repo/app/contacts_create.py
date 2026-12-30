"""Contact creation endpoint."""
from app.auth import require_login
from app.db import connect


def create_contact(session, request):
    """Create a contact from the posted JSON."""
    require_login(session)
    body = request["json"]
    con = connect()
    cursor = con.execute(
        "INSERT INTO contacts (account_id, name, email, owner_id) VALUES (?, ?, ?, ?)",
        (body["account_id"], body["name"], body.get("email"), session["user_id"]),
    )
    con.commit()
    return {"id": cursor.lastrowid}
