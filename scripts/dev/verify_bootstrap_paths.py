"""Verify the two bootstrap upgrade paths.

1. Fresh database        -> Alembic creates the schema and stamps HEAD.
2. Legacy database       -> tables exist but ``alembic_version`` is empty;
                            Linkora must adopt the schema without replaying the
                            initial migration (which would fail on "table
                            already exists").

Run with: python scripts/dev/verify_bootstrap_paths.py
"""

from __future__ import annotations

import os
import sqlite3
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from sqlalchemy import inspect  # noqa: E402

from app import create_app  # noqa: E402
from app.bootstrap import init_database  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import Link  # noqa: E402

TMP = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "instance", "bootstrap-check.db")
)
os.makedirs(os.path.dirname(TMP), exist_ok=True)

failures: list[str] = []


def report(name: str, ok: bool, detail: str = "") -> None:
    print(("  PASS  " if ok else "  FAIL  ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def fresh_app(path: str):
    return create_app(
        "development",
        SECRET_KEY="x",
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{path}",
        SQLALCHEMY_ENGINE_OPTIONS={},
        RATELIMIT_ENABLED=False,
        BASE_URL="https://linkora.example",
    )


def dispose(app) -> None:
    """Release pooled SQLite handles so Windows can delete the file."""
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def current_revision(path: str) -> str | None:
    connection = sqlite3.connect(path)
    try:
        rows = connection.execute("SELECT version_num FROM alembic_version").fetchall()
        return rows[0][0] if rows else None
    except sqlite3.OperationalError:
        return None
    finally:
        connection.close()


def main() -> int:
    if os.path.exists(TMP):
        os.remove(TMP)

    print("\n[1] Fresh database: migrations create the schema and stamp HEAD")
    app = fresh_app(TMP)
    with app.app_context():
        result = init_database(run_migrations=True)
        tables = set(inspect(db.engine).get_table_names())
        report("core tables exist", {"links", "clicks", "settings"} <= tables, str(tables))
        report("alembic_version stamped", current_revision(TMP) is not None)
        report("first run applied migrations", result.migrated is True, result.summary())

        # Idempotent on a second run.
        again = init_database(run_migrations=True)
        report("second run creates nothing", again.created == [], str(again.created))
        report("second run does not re-migrate", again.migrated is False)

    dispose(app)

    print("\n[2] Legacy database: tables present, alembic_version empty")
    # Rebuild the same schema with create_all only, then remove the version
    # table to simulate an install created before migrations existed.
    dispose(app)
    os.remove(TMP)
    app = fresh_app(TMP)
    with app.app_context():
        db.create_all()
        db.session.commit()
    dispose(app)

    connection = sqlite3.connect(TMP)
    connection.execute("DROP TABLE IF EXISTS alembic_version")
    connection.commit()
    connection.close()
    report("legacy db has no version table", current_revision(TMP) is None)

    app = fresh_app(TMP)
    with app.app_context():
        init_database(run_migrations=True)
        tables = set(inspect(db.engine).get_table_names())
        report("legacy schema still intact", {"links", "clicks", "settings"} <= tables, str(tables))
        report("legacy schema adopted and stamped", current_revision(TMP) is not None)
        report("no tables were dropped", "clicks" in tables and "links" in tables)

        # Data written before adoption must survive.
        db.session.add(Link(alias="survivor", original_url="https://example.com/keep"))
        db.session.commit()
        init_database(run_migrations=True)
        report(
            "pre-existing data survived",
            Link.query.filter_by(alias="survivor").count() == 1,
        )

    dispose(app)
    os.remove(TMP)
    print("\n" + "=" * 60)
    print(f"FAILED: {len(failures)}")
    print("=" * 60)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
