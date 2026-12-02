"""Diagnostic: create the app and print its URL map.

Run with: .venv\\Scripts\\python.exe scripts\\dump_routes.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from app import create_app  # noqa: E402

app = create_app(os.environ.get("APP_ENV", "development"))
print("APP OK")
for rule in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
    methods = ",".join(sorted(rule.methods - {"HEAD", "OPTIONS"}))
    print(f"{rule.rule:40} {methods:12} {rule.endpoint}")
