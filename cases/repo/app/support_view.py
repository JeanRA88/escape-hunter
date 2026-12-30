"""Read-only view for the support team."""
from app.auth import require_role
from app.db import connect


def contacts_of_account(session, request):
    """Contacts of the account a support ticket is about. Platform staff only."""
    require_role(session, "platform_admin")
    account_id = request["args"]["account_id"]
    con = connect()
    return con.execute(
        "SELECT id, name, email FROM contacts WHERE account_id = ? ORDER BY name LIMIT 100",
        (account_id,),
    ).fetchall()
