"""Team settings, for the administrators of an account."""
from app.auth import require_role
from app.db import connect


def list_members(session, request):
    """Members of a team. Account administrators only."""
    require_role(session, "account_admin")
    account_id = request["args"]["account_id"]
    con = connect()
    return con.execute(
        "SELECT id, email, role FROM users WHERE account_id = ? ORDER BY email",
        (account_id,),
    ).fetchall()
