"""Generate a secure password hash for the ADMIN_PASSWORD_HASH variable.

Usage:
    python scripts/security/generate_password_hash.py "MyStrongPassword"
    python scripts/security/generate_password_hash.py            # prompts (hidden input)

The output is a Werkzeug pbkdf2:sha256 hash that Linkora verifies with
``check_password_hash``. The plaintext password is never written to disk.
"""

from __future__ import annotations

import getpass
import secrets
import sys

from werkzeug.security import generate_password_hash

MIN_LENGTH = 12


def main(argv: list[str]) -> int:
    if len(argv) > 1:
        password = argv[1]
    else:
        password = getpass.getpass("Password administrator: ")
        confirm = getpass.getpass("Ulangi password: ")
        if password != confirm:
            print("Error: password tidak sama.", file=sys.stderr)
            return 1

    if len(password) < MIN_LENGTH:
        print(
            f"Error: password minimal {MIN_LENGTH} karakter.",
            file=sys.stderr,
        )
        return 1

    print("\nADMIN_PASSWORD_HASH=" + generate_password_hash(password, method="pbkdf2:sha256"))
    print("\nSECRET_KEY=" + secrets.token_urlsafe(64))
    print(
        "\nSalin kedua baris di atas ke Render > Environment "
        "(atau ke file .env lokal). Jangan commit nilainya."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
