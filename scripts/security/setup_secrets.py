"""Interactively collect deployment credentials into ``.linkora-secrets``.

This is the recommended alternative to hand-editing the file: input is hidden
(as you type) and validated, and nothing is printed back or echoed to the
terminal. The values go straight into the gitignored file.

Run:
    python scripts/security/setup_secrets.py

Press Enter on any prompt to keep the existing value.
"""

from __future__ import annotations

import getpass
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from scripts.lib.deployment_secrets import SECRETS_PATH  # noqa: E402

TEMPLATE = """# Local secrets for Linkora deployment.
#
# GITIGNORED. Read only by scripts on this machine. Never committed.

RENDER_API_KEY={render_api_key}

DATABASE_URL={database_url}

ADMIN_USERNAME={admin_username}
ADMIN_PASSWORD={admin_password}
"""


def read_existing() -> dict[str, str]:
    values = {
        "RENDER_API_KEY": "",
        "DATABASE_URL": "",
        "ADMIN_USERNAME": "admin",
        "ADMIN_PASSWORD": "",
    }
    if not os.path.exists(SECRETS_PATH):
        return values
    with open(SECRETS_PATH, encoding="utf-8-sig") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, value = stripped.partition("=")
            if key.strip() in values:
                values[key.strip()] = value.strip()
    return values


def prompt(question: str, current: str, *, secret: bool = False, hint: str = "") -> str:
    """Ask for a value, keeping the current one when the answer is blank."""
    marker = "(sudah terisi, Enter untuk pertahankan)" if current else "(kosong)"
    print(f"\n{question}")
    print(f"  status sekarang: {marker}")
    if hint:
        for line in hint.splitlines():
            print(f"  {line}")

    if secret:
        answer = getpass.getpass("  nilai: ").strip()
    else:
        answer = input("  nilai: ").strip()

    return answer or current


def validate_database_url(url: str) -> str | None:
    """Return an error message, or None when the URL looks usable."""
    if not url:
        return None  # still empty is allowed at this stage; reported at the end
    if not url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        return "harus diawali postgresql:// atau postgres://"
    if "neon.tech" in url and "-pooler" not in url:
        return (
            "ini endpoint langsung Neon, bukan pooled.\n"
            "  Disarankan: aktifkan 'Connection pooling' di Neon lalu salin ulang.\n"
            "  (Linkora tetap bisa jalan, tapi pooled lebih tahan idle disconnect.)"
        )
    return None


def validate_api_key(key: str) -> str | None:
    if not key:
        return None
    if not key.startswith("rnd_"):
        return "Render API key biasanya diawali 'rnd_' - periksa kembali"
    if len(key) < 20:
        return "terlalu pendek untuk sebuah Render API key"
    return None


def main() -> int:
    print("=" * 66)
    print("Linkora - Setup Deployment Secrets")
    print("=" * 66)
    print(f"File tujuan: {SECRETS_PATH}")
    print("\nInput disembunyikan saat diketik dan TIDAK dicetak kembali.")
    print("Tekan Enter tanpa mengisi apa pun untuk mempertahankan nilai lama.")

    values = read_existing()

    values["RENDER_API_KEY"] = prompt(
        "[1/3] RENDER_API_KEY",
        values["RENDER_API_KEY"],
        secret=True,
        hint=(
            "Ambil dari: https://dashboard.render.com/u/settings#api-keys\n"
            "Create API Key -> nama 'linkora-deploy' -> role Owner"
        ),
    )
    warning = validate_api_key(values["RENDER_API_KEY"])
    if warning:
        print(f"\n  PERHATIAN: {warning}")
        if input("  Lanjutkan saja? (y/N): ").strip().lower() != "y":
            return 1

    values["DATABASE_URL"] = prompt(
        "[2/3] DATABASE_URL",
        values["DATABASE_URL"],
        secret=True,
        hint=(
            "Ambil dari: https://console.neon.tech -> Connection Details\n"
            "PENTING: aktifkan toggle 'Connection pooling' sebelum menyalin,\n"
            "sehingga hostname mengandung '-pooler'."
        ),
    )
    warning = validate_database_url(values["DATABASE_URL"])
    if warning:
        print(f"\n  PERHATIAN: {warning}")
        if input("  Lanjutkan saja? (y/N): ").strip().lower() != "y":
            return 1

    values["ADMIN_USERNAME"] = prompt(
        "[3a] ADMIN_USERNAME", values["ADMIN_USERNAME"] or "admin"
    )

    values["ADMIN_PASSWORD"] = prompt(
        "[3b] ADMIN_PASSWORD (min 12 karakter)",
        values["ADMIN_PASSWORD"],
        secret=True,
        hint="Password login admin Linkora. Hanya dipakai untuk membuat hash lokal.",
    )

    # --- Final validation ------------------------------------------------
    problems = []
    if not values["RENDER_API_KEY"]:
        problems.append("RENDER_API_KEY kosong")
    if not values["DATABASE_URL"]:
        problems.append("DATABASE_URL kosong")
    if not values["ADMIN_USERNAME"]:
        problems.append("ADMIN_USERNAME kosong")
    if len(values["ADMIN_PASSWORD"]) < 12:
        problems.append(
            f"ADMIN_PASSWORD terlalu pendek ({len(values['ADMIN_PASSWORD'])} karakter, minimal 12)"
        )

    if problems:
        print("\nBelum bisa dilanjutkan:")
        for problem in problems:
            print("  - " + problem)
        print("\nTidak ada yang ditulis. Jalankan ulang script ini setelah menyiapkan nilainya.")
        return 1

    with open(SECRETS_PATH, "w", encoding="utf-8") as handle:
        handle.write(TEMPLATE.format(**values))

    try:  # best effort on Windows; on Unix the umask applies
        os.chmod(SECRETS_PATH, 0o600)
    except OSError:
        pass

    print("\n" + "=" * 66)
    print("Secrets tersimpan.")
    print("=" * 66)
    print(f"  RENDER_API_KEY  : {values['RENDER_API_KEY'][:8]}...")
    print(f"  ADMIN_USERNAME  : {values['ADMIN_USERNAME']}")
    print(f"  ADMIN_PASSWORD  : terisi ({len(values['ADMIN_PASSWORD'])} karakter)")
    print("\nLangkah berikutnya:")
    print("  python archive/render/deploy_render.py --status")
    print("  python archive/render/deploy_render.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
