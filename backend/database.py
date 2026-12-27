import os
import re
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
SCHEMA_PATH = PROJECT_DIR / "schema-v3.sql"
SCHEMA_MIGRATIONS = (
    (3, PROJECT_DIR / "schema-v3.sql"),
    (4, PROJECT_DIR / "schema-v4.sql"),
    (5, PROJECT_DIR / "schema-v5.sql"),
    (6, PROJECT_DIR / "schema-v6.sql"),
    (7, PROJECT_DIR / "schema-v7.sql"),
    (8, PROJECT_DIR / "schema-v8.sql"),
    (9, PROJECT_DIR / "schema-v9.sql"),
    (10, PROJECT_DIR / "schema-v10.sql"),
)


def database_url():
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    if os.getenv("PGHOST") and os.getenv("PGDATABASE"):
        # Let libpq handle the credentials, including reserved URL characters.
        return ""
    raise RuntimeError("Set DATABASE_URL or PGHOST + PGDATABASE for the intended database.")


_POSITIONAL_PARAMETER = re.compile(r"\?")
_NAMED_PARAMETER = re.compile(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)")


def adapt_query(query):
    """Translate the compact SQL parameter style used by the API to psycopg."""
    query = _NAMED_PARAMETER.sub(r"%(\1)s", query)
    return _POSITIONAL_PARAMETER.sub("%s", query)


class DatabaseSession:
    def __init__(self):
        self._connection = None

    def __enter__(self):
        self._connection = psycopg.connect(database_url(), row_factory=dict_row)
        return self

    def __exit__(self, error_type, _error, _traceback):
        try:
            if error_type is None:
                self._connection.commit()
            else:
                self._connection.rollback()
        finally:
            self._connection.close()

    def execute(self, query, parameters=None):
        query = adapt_query(query)
        if parameters is None:
            return self._connection.execute(query)
        return self._connection.execute(query, parameters)

    def executemany(self, query, parameter_sets):
        cursor = self._connection.cursor()
        cursor.executemany(adapt_query(query), parameter_sets)
        return cursor

    def execute_sql_file(self, path):
        sql = Path(path).read_text(encoding="utf-8")
        return self._connection.execute(sql)


def connection():
    return DatabaseSession()


def migrate_database(retries=1, retry_delay=2):
    """Apply each schema migration once, guarded by schema_migrations.version."""
    last_error = None
    for attempt in range(retries):
        try:
            with connection() as db:
                db.execute("SELECT pg_advisory_xact_lock(%s)", (8520260713,))
                db.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version INTEGER PRIMARY KEY,
                        applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
                for version, schema_path in SCHEMA_MIGRATIONS:
                    applied = db.execute(
                        "SELECT 1 FROM schema_migrations WHERE version = %s",
                        (version,),
                    ).fetchone()
                    if applied:
                        continue
                    if not schema_path.is_file():
                        raise RuntimeError(f"Schema file not found: {schema_path}")
                    db.execute_sql_file(schema_path)
                    if version == 6:
                        from backend.coordinates import gcj02_to_wgs84
                        from backend.events import import_legacy

                        for trip in db.execute(
                            "SELECT * FROM trips WHERE deleted_at IS NULL"
                        ).fetchall():
                            import_legacy(db, trip, gcj02_to_wgs84)
                    db.execute(
                        "INSERT INTO schema_migrations (version) VALUES (%s)",
                        (version,),
                    )
            return
        except psycopg.OperationalError as error:
            last_error = error
            if attempt + 1 < retries:
                time.sleep(retry_delay)
    raise last_error
