"""One transaction per authenticated request, including post-commit file cleanup."""

from contextlib import nullcontext

from flask import (
    g,
    has_request_context,
)

from backend.database import connection as new_connection


def connection():
    if has_request_context() and getattr(g, "db", None):
        return nullcontext(g.db)
    return new_connection()


def finish_transaction(success):
    db = g.pop("db", None)
    if db:
        try:
            db.__exit__(None if success else RuntimeError, None, None)
        except Exception:
            if g.get("remove_on_rollback"):
                g.remove_on_rollback()
            raise
        if not success and g.get("remove_on_rollback"):
            g.remove_on_rollback()
        if success and g.get("remove_on_commit"):
            g.remove_on_commit()
