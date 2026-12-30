"""CSV export of contacts."""
import csv
import io

from app.auth import require_login
from app.db import connect


def export_contacts_csv(session):
    """Download the contacts as a CSV file."""
    require_login(session)
    con = connect()
    rows = con.execute("SELECT id, name, email, phone FROM contacts ORDER BY name").fetchall()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["id", "name", "email", "phone"])
    for row in rows:
        writer.writerow([row["id"], row["name"], row["email"], row["phone"]])
    return out.getvalue()
