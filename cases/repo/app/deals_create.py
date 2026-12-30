"""Deal creation endpoint."""
from app.auth import current_account
from app.db import connect


def create_deal(session, request):
    """Create a deal in the caller's account."""
    body = dict(request["json"])
    body.pop("account_id", None)   # whatever the client sends here is ignored
    con = connect()
    cursor = con.execute(
        "INSERT INTO deals (account_id, title, amount, stage) VALUES (?, ?, ?, 'open')",
        (current_account(session), body["title"], body.get("amount", 0)),
    )
    con.commit()
    return {"id": cursor.lastrowid}
