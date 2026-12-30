"""Login, roles and ownership checks. The account (tenant) always comes from the server-side session."""


class Forbidden(Exception):
    pass


def require_login(session):
    if not session or "user_id" not in session:
        raise Forbidden("login required")


def current_account(session):
    """The account of the logged-in user. Never read it from the request."""
    require_login(session)
    return session["account_id"]


def require_role(session, role):
    require_login(session)
    if role not in session.get("roles", ()):
        raise Forbidden(f"{role} role required")


def assert_owned(con, table, row_id, session):
    """Raise Forbidden unless the row exists and belongs to the caller's account."""
    if table not in ("contacts", "deals", "documents"):
        raise ValueError("unknown table")
    row = con.execute(f"SELECT account_id FROM {table} WHERE id = ?", (row_id,)).fetchone()
    if row is None or row["account_id"] != current_account(session):
        raise Forbidden("not found")
