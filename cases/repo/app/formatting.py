"""Small formatting helpers."""
import re


def format_currency(amount, symbol="$"):
    return f"{symbol}{amount:,.2f}"


def slugify(text):
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower())
    return text.strip("-")
