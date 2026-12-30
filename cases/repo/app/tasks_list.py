"""Task lists."""
from app.auth import current_account
from app.db import connect


def list_tasks(session, only_open=True):
    """Tasks of the caller's account."""
    con = connect()
    query = "SELECT id, title, due_on FROM tasks WHERE account_id = ?"
    if only_open:
        query += " AND done = 0"
    return con.execute(query + " ORDER BY due_on", (current_account(session),)).fetchall()


def count_open_tasks(session):
    """How many open tasks the caller's account has."""
    con = connect()
    row = con.execute(
        "SELECT count(*) AS n FROM tasks WHERE account_id = ? AND done = 0",
        (current_account(session),),
    ).fetchone()
    return row["n"]
