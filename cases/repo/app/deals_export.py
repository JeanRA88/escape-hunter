"""CSV export of deals."""
import csv
import io

from app.auth import current_account
from app.db import connect


def export_deals_csv(session):
    """Download the deals of the caller's account as a CSV file."""
    con = connect()
    rows = con.execute(
        "SELECT id, title, amount, stage FROM deals WHERE account_id = ? ORDER BY id",
        (current_account(session),),
    ).fetchall()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["id", "title", "amount", "stage"])
    for row in rows:
        writer.writerow([row["id"], row["title"], row["amount"], row["stage"]])
    return out.getvalue()
