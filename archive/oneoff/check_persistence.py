"""Verify database state persists across process restarts.

Run while the app is running (reads are safe alongside it):
    python archive/oneoff/check_persistence.py [db_path]
"""

from __future__ import annotations

import os
import sqlite3
import sys

DB = sys.argv[1] if len(sys.argv) > 1 else os.path.join("instance", "linkora-dev.db")

if not os.path.exists(DB):
    print(f"Database not found: {DB}")
    raise SystemExit(1)

connection = sqlite3.connect(DB)
try:
    tables = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
    ]
    print("Tables:", ", ".join(tables))

    version = connection.execute("SELECT * FROM alembic_version").fetchall()
    print("Alembic version:", version)

    links = connection.execute(
        "SELECT alias, click_count FROM links ORDER BY alias"
    ).fetchall()
    print("Links:", links)

    clicks = connection.execute("SELECT COUNT(*) FROM clicks").fetchone()[0]
    print("Click rows:", clicks)
finally:
    connection.close()
