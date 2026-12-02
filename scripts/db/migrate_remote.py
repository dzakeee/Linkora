"""Run database migrations against a remote database (Neon).

Serverless deployments (Vercel) do not run migrations at request time, so the
schema is applied deliberately from the operator's machine. This script is
equally valid for a Render or gunicorn deployment.

Credentials come from the gitignored ``.linkora-secrets`` file; nothing is
taken from the command line.

Run:
    python scripts/db/migrate_remote.py            # upgrade to head
    python scripts/db/migrate_remote.py --current  # report the current revision
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from scripts.lib.deployment_secrets import load_secrets  # noqa: E402


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--current", action="store_true", help="report the current revision only"
    )
    args = parser.parse_args(argv[1:])

    secrets = load_secrets()

    # The application factory reads DATABASE_URL from the environment.
    os.environ["DATABASE_URL"] = secrets.database_url
    os.environ["APP_ENV"] = "production"
    os.environ.setdefault("SECRET_KEY", "migration-only-not-used-for-sessions")
    # Skip the startup bootstrap: this script *is* the bootstrap.
    os.environ["SKIP_DB_BOOTSTRAP"] = "1"

    print("=" * 68)
    print("Linkora - remote migration")
    print("=" * 68)
    print(f"  target host : {secrets.database_host}")
    print(f"  pooled      : {secrets.database_is_pooled}")

    from app import create_app  # noqa: E402  (after env is set)
    from app.config import normalize_database_url  # noqa: E402
    from app.extensions import db  # noqa: E402

    app = create_app("production")

    normalized = normalize_database_url(secrets.database_url)
    print(f"  driver      : {normalized.split('://')[0]}")
    print(f"  sslmode     : {'require' if 'sslmode=require' in normalized else 'NOT SET'}")

    with app.app_context():
        from alembic.runtime.migration import MigrationContext
        from alembic.script import ScriptDirectory
        from sqlalchemy import inspect

        from app.extensions import migrate

        script = ScriptDirectory.from_config(migrate.get_config())
        head = script.get_current_head()

        with db.engine.connect() as connection:
            current = MigrationContext.configure(connection).get_current_revision()

        tables_before = sorted(inspect(db.engine).get_table_names())
        print(f"\n  alembic head    : {head}")
        print(f"  current revision: {current}")
        print(f"  tables before   : {tables_before or '(none)'}")

        if args.current:
            return 0

        print("\nApplying migrations...")
        from app.bootstrap import init_database

        result = init_database(run_migrations=True)
        print(f"  {result.summary()}")

        with db.engine.connect() as connection:
            after = MigrationContext.configure(connection).get_current_revision()
        tables_after = sorted(inspect(db.engine).get_table_names())

        print(f"\n  current revision: {after}")
        print(f"  tables after    : {tables_after}")

        # Confirm the schema is usable.
        from sqlalchemy import text

        with db.engine.connect() as connection:
            link_count = connection.execute(
                text("SELECT count(*) FROM links")
            ).scalar()
        print(f"  links table rows: {link_count}")

    print("\nMigration complete.")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
