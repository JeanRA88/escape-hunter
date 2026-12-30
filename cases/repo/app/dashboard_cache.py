"""Contact counters for the dashboard, cached per account."""
from app import cache
from app.auth import current_account
from app.db import connect


def contact_count(session):
    """How many contacts the caller's account has."""
    account_id = current_account(session)
    key = f"contact_count:{account_id}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    con = connect()
    row = con.execute("SELECT count(*) AS n FROM contacts WHERE account_id = ?", (account_id,)).fetchone()
    cache.put(key, row["n"])
    return row["n"]
