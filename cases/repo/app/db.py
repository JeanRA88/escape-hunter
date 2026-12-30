"""Database access for the CRM."""
import sqlite3


def connect(path="crm.db"):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con
