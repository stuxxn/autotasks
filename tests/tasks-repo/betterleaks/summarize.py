"""Helper for the run phase; imported by task.py as a sibling module."""


def shout(text: str) -> str:
    """Return ``text`` in caps with an exclamation mark."""
    return text.upper() + "!"
