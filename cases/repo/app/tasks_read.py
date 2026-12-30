"""Task detail endpoint."""
from app.auth import require_login
from app.db import connect


def get_task(session, task_id):
    """Return one task with its due date."""
    require_login(session)
    con = connect()
    row = con.execute("SELECT id, title, due_on, done FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return dict(row) if row else None
