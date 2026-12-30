"""Deal list endpoint."""
from app.auth import require_login
from app.db import connect


def list_deals(session, request):
    """Deals of an account, optionally filtered by stage."""
    require_login(session)
    account_id = request["args"].get("account_id")
    stage = request["args"].get("stage", "open")
    con = connect()
    return con.execute(
        "SELECT id, title, amount FROM deals WHERE account_id = ? AND stage = ?",
        (account_id, stage),
    ).fetchall()
