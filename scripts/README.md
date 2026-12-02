# scripts/

Tooling operator untuk Linkora. Semua script dijalankan dari root repository
dengan interpreter venv:

```bash
.venv/Scripts/python.exe scripts/<grup>/<nama>.py
```

Tidak ada script yang pernah mencetak credential: nilai rahasia dibaca dari
`.linkora-secrets` (gitignored) dan hanya host/prefix yang ditampilkan.

## Pembagian grup

| Grup | Isi | Kapan dipakai |
| --- | --- | --- |
| `lib/` | `deployment_secrets.py` (parser file rahasia + redaksi), `env_builder.py` (menyusun env var produksi, generate `SECRET_KEY` & hash password di mesin lokal) | Diimpor oleh grup lain; tidak dijalankan langsung |
| `deploy/` | `deploy_vercel.py` (orkestrasi deploy penuh), `show_vercel_logs.py` (log runtime), `verify_vercel_build.py` (validasi konfigurasi serverless, offline) | Setiap kali deploy atau mendiagnosis deploy |
| `db/` | `migrate_remote.py` (terapkan Alembic ke Neon), `check_remote_db.py` (skema Neon terkini) | Setelah mengubah model/migrasi |
| `security/` | `setup_secrets.py` (isi rahasia interaktif), `check_secrets.py` (laporan ter-redaksi), `generate_password_hash.py` (hash password + SECRET_KEY) | Saat setup mesin operator atau ganti password admin |
| `dev/` | `smoke_test.py` (uji end-to-end via HTTP), `verify_bootstrap_paths.py` (jalur migrasi fresh vs legacy), `diagnose_login.py` (debug kegagalan login), `dump_routes.py` (URL map) | Verifikasi lokal & QA |

## Alur deploy yang benar

```
scripts/security/setup_secrets.py   (sekali, isi .linkora-secrets)
        |
scripts/db/migrate_remote.py        (skema Neon; serverless tidak migrasi saat request)
        |
scripts/deploy/deploy_vercel.py     (env vars + deploy production)
        |
scripts/dev/smoke_test.py <url>     (verifikasi publik)
```

## Arsip

Tooling Render yang sudah tidak dipakai ada di `../archive/render/` (lihat
README di sana) dan generator sekali pakai di `../archive/oneoff/`. Keduanya
di luar test suite aktif dan CI.
