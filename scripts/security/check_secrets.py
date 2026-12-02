"""Check whether the local deployment secrets are ready, without revealing them.

Run:
    python scripts/security/check_secrets.py

Prints a status table with values redacted. Safe to paste the output anywhere.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from scripts.lib.deployment_secrets import (  # noqa: E402
    SECRETS_PATH,
    SecretsMissingError,
    is_git_ignored,
    load_secrets,
    secrets_file_exists,
)


def main() -> int:
    print("Secrets file:", SECRETS_PATH)

    if not secrets_file_exists():
        print("  status : MISSING")
        print("\nCreate it with:")
        print("    Copy-Item .linkora-secrets.example .linkora-secrets")
        print("Then open .linkora-secrets and fill in the values.")
        return 1

    print("  status : present")
    print("  ignored by git:", "yes" if is_git_ignored() else "NO - DANGER, fix .gitignore")
    if not is_git_ignored():
        return 2

    try:
        secrets = load_secrets()
    except SecretsMissingError as exc:
        print("\n  incomplete:", exc)
        return 1

    print("\nValues (redacted):")
    print(f"  RENDER_API_KEY       : {secrets.render_key_prefix}")
    print(f"  DATABASE_URL host    : {secrets.database_host}")
    print(f"  DATABASE_URL pooled  : {'yes' if secrets.database_is_pooled else 'no (direct endpoint)'}")
    print(f"  ADMIN_USERNAME       : {secrets.admin_username}")
    print(f"  ADMIN_PASSWORD       : set ({len(secrets.admin_password)} chars)")
    print(f"  RENDER_REGION        : {secrets.render_region}")
    print(f"  RENDER_SERVICE_NAME  : {secrets.render_service_name}")

    print("\nAll required values present.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
