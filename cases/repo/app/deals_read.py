"""Deal detail endpoint."""
from app.auth import Forbidden, current_account
from app.db import connect


def get_deal(session, deal_id):
    """Return one deal."""
    account_id = current_account(session)
    con = connect()
    row = con.execute(
        "SELECT id, account_id, title, amount, stage FROM deals WHERE id = ?",
        (deal_id,),
    ).fetchone()
    if row is None or row["account_id"] != account_id:
        raise Forbidden("not found")
    return dict(row)
