"""A tiny in-process cache shared by every account."""
_STORE = {}


def get(key):
    return _STORE.get(key)


def put(key, value):
    _STORE[key] = value
