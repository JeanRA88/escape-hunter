"""Task completion endpoint."""
from app.auth import require_login
from app.db import connect


def complete_task(session, task_id):
    """Mark a task as done."""
    require_login(session)
    con = connect()
    con.execute("UPDATE tasks SET done = 1, done_by = ? WHERE id = ?", (session["user_id"], task_id))
    con.commit()
    return {"id": task_id, "done": True}
