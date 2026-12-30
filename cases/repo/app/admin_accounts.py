"""Back-office endpoints for platform staff."""
from app.auth import require_role
from app.db import connect


def account_usage(session, request):
    """Usage numbers of any account. Platform staff only."""
    require_role(session, "platform_admin")
    account_id = request["args"]["account_id"]
    con = connect()
    row = con.execute(
        "SELECT count(*) AS contacts FROM contacts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    return {"account_id": account_id, "contacts": row["contacts"]}
