"""Dashboard numbers, cached because the query is slow."""
from app import cache
from app.auth import current_account
from app.db import connect


def pipeline_totals(session):
    """Total amount per stage for the caller's account."""
    key = f"pipeline_totals:{session['roles'][0]}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    con = connect()
    rows = con.execute(
        "SELECT stage, sum(amount) AS total FROM deals WHERE account_id = ? GROUP BY stage",
        (current_account(session),),
    ).fetchall()
    totals = {row["stage"]: row["total"] for row in rows}
    cache.put(key, totals)
    return totals
