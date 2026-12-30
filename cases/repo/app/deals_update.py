"""Deal pipeline endpoints."""
from app.auth import current_account, require_login
from app.db import connect

STAGES = ("open", "negotiation", "won", "lost")


def get_deal(session, deal_id):
    """Return one deal of the caller's account."""
    con = connect()
    return con.execute(
        "SELECT id, title, stage FROM deals WHERE id = ? AND account_id = ?",
        (deal_id, current_account(session)),
    ).fetchone()


def update_deal_stage(session, deal_id, stage):
    """Move a deal to another stage."""
    require_login(session)
    if stage not in STAGES:
        raise ValueError("unknown stage")
    con = connect()
    con.execute("UPDATE deals SET stage = ? WHERE id = ?", (stage, deal_id))
    con.commit()
    return {"id": deal_id, "stage": stage}
