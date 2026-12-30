"""Weekly numbers shown on the dashboard."""
from app import cache
from app.auth import require_login
from app.db import connect


def weekly_summary(session):
    """Totals of the deals won, per owner. Cached because the query is slow."""
    require_login(session)
    cached = cache.get("weekly_summary")
    if cached is not None:
        return cached
    con = connect()
    rows = con.execute(
        "SELECT owner_id, sum(amount) AS total FROM deals WHERE stage = 'won' GROUP BY owner_id"
    ).fetchall()
    summary = [dict(row) for row in rows]
    cache.put("weekly_summary", summary)
    return summary
