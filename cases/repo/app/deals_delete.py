"""Deal deletion endpoint."""
from app.auth import assert_owned
from app.db import connect


def delete_deal(session, deal_id):
    """Delete a deal."""
    con = connect()
    assert_owned(con, "deals", deal_id, session)
    con.execute("DELETE FROM deals WHERE id = ?", (deal_id,))
    con.commit()
    return {"deleted": deal_id}
