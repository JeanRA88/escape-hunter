"""Date helpers."""
from datetime import date, timedelta


def start_of_week(day=None):
    day = day or date.today()
    return day - timedelta(days=day.weekday())


def is_overdue(due_on, today=None):
    return due_on < (today or date.today())
