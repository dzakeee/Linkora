"""Report the live Neon schema (read-only).

Run: python scripts/db/check_remote_db.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from scripts.lib.deployment_secrets import load_secrets  # noqa: E402


def main() -> int:
    secrets = load_secrets(require_all=False)
    if not secrets.database_url:
        print("DATABASE_URL is empty in .linkora-secrets")
        return 1

    os.environ["DATABASE_URL"] = secrets.database_url

    import psycopg

    from scripts.lib.env_builder import parse_database_url

    info = parse_database_url(secrets.database_url)

    print("=" * 68)
    print("Neon PostgreSQL - live schema")
    print("=" * 68)
    print(f"  host     : {info['host']}")
    print(f"  database : {info['database']}")
    print(f"  user     : {info['user']}")

    with psycopg.connect(
        dbname=info["database"],
        user=info["user"],
        password=info["password"],
        host=info["host"],
        port=info["port"],
        sslmode="require",
        connect_timeout=15,
        prepare_threshold=None,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT version()")
            print(f"  version  : {cursor.fetchone()[0].split(',')[0]}")

            cursor.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
            )
            tables = [row[0] for row in cursor.fetchall()]
            print(f"\n  tables ({len(tables)}): {', '.join(tables) or '(none)'}")

            cursor.execute("SELECT version_num FROM alembic_version")
            print(f"  alembic revision : {cursor.fetchone()[0]}")

            for table in ("links", "clicks", "settings"):
                if table in tables:
                    cursor.execute(f"SELECT count(*) FROM {table}")
                    print(f"  {table:<9} rows: {cursor.fetchone()[0]}")

            if "links" in tables:
                cursor.execute(
                    "SELECT column_name, data_type FROM information_schema.columns "
                    "WHERE table_schema='public' AND table_name='links' "
                    "ORDER BY ordinal_position"
                )
                print("\n  links columns:")
                for name, dtype in cursor.fetchall():
                    print(f"    {name:<14} {dtype}")

    print("=" * 68)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
