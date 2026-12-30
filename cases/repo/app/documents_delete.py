"""Document deletion endpoint."""
from app.auth import assert_owned
from app.db import connect


def delete_document(session, document_id):
    """Delete a document and its revisions."""
    con = connect()
    assert_owned(con, "documents", document_id, session)
    con.execute("DELETE FROM document_revisions WHERE document_id = ?", (document_id,))
    con.execute("DELETE FROM documents WHERE id = ?", (document_id,))
    con.commit()
    return {"deleted": document_id}
