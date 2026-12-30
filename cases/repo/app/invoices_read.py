"""Invoice detail endpoint."""
from app.auth import Forbidden, current_account
from app.db import connect


def get_invoice(session, invoice_id):
    """Return one invoice of the caller's account."""
    con = connect()
    row = con.execute(
        "SELECT id, account_id, number, total, status FROM invoices WHERE id = ?",
        (invoice_id,),
    ).fetchone()
    if row is None:
        raise Forbidden("not found")
    if row["account_id"] != current_account(session):
        raise Forbidden("not found")
    return {"id": row["id"], "number": row["number"], "total": row["total"], "status": row["status"]}
