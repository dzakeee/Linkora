# Linkora

URL shortener dengan **custom alias wajib**, analitik klik, QR code, dan masa
berlaku link. Dibangun dengan Flask dan berjalan sepenuhnya di **free tier**:
Vercel Hobby (hosting) dan Neon PostgreSQL (database). Total biaya: **Rp0**,
dan **tanpa kartu kredit**.

**Live:** <https://linkora-ten-theta.vercel.app>

```
GitHub Repository
      |
      v
Vercel Hobby (serverless)  -->  Flask  -->  Neon PostgreSQL Free
```

---

## Daftar Isi

- [Fitur](#fitur)
- [Arsitektur](#arsitektur)
- [Development Lokal](#development-lokal)
- [Environment Variables](#environment-variables)
- [Deployment](#deployment)
- [Verifikasi Pasca-Deploy](#verifikasi-pasca-deploy)
- [Update Aplikasi](#update-aplikasi)
- [Memantau Kuota Free Tier](#memantau-kuota-free-tier)
- [Keamanan](#keamanan)
- [Testing](#testing)
- [Struktur Proyek](#struktur-proyek)

---

## Fitur

| Fitur | Keterangan |
| --- | --- |
| **Custom alias wajib** | Pengguna menentukan alias sendiri. Tidak ada alias acak otomatis. |
| **Tolak alias duplikat** | Pemeriksaan unik tanpa membedakan huruf besar/kecil. |
| **Link management** | Buat, edit, aktif/nonaktifkan, dan hapus link. |
| **Dashboard** | Ringkasan total link, klik, link aktif/kedaluwarsa, dan grafik 30 hari. |
| **Click analytics** | Jumlah klik, perangkat, browser, sistem operasi, dan referrer. |
| **QR Code** | PNG dan SVG, dapat diunduh, dibuat saat diminta (tidak disimpan). |
| **Link expiration** | Tanggal kedaluwarsa opsional dengan preset cepat. |
| **Search & filter** | Cari berdasarkan alias/URL/judul, filter status, dan pengurutan. |
| **Halaman 404 & 410** | Halaman kustom untuk alias tidak ditemukan dan link kedaluwarsa. |
| **Responsive UI** | Dark theme, mobile-first, tanpa framework CSS eksternal. |
| **Health check** | `/healthz` melaporkan status proses dan koneksi database. |

---

## Arsitektur

### Stack

| Lapisan | Teknologi |
| --- | --- |
| Bahasa | Python 3.13 (Vercel) / 3.11+ (lokal) |
| Framework | Flask 3 + Flask Blueprints |
| ORM | SQLAlchemy 2 + Flask-SQLAlchemy |
| Migrasi | Flask-Migrate (Alembic) |
| Database | PostgreSQL (Neon) dengan driver psycopg 3 |
| Hosting | Vercel Hobby (serverless Python) |
| Form/CSRF | Flask-WTF |
| Rate limiting | Flask-Limiter |
| QR | `qrcode` + Pillow |
| Chart | Chart.js (di-host lokal, CSP-compliant) |
| Frontend | Jinja2, HTML, CSS, JavaScript vanilla |
| Testing | pytest |

### Blueprints

| Blueprint | Prefix | Akses | Tanggung jawab |
| --- | --- | --- | --- |
| `public` (paket `app/web`) | `/` | Publik | Landing page, `/about`, `/healthz`, `/qr/<alias>.<fmt>`, `/robots.txt`, dan catch-all `/<alias>` |
| `auth` | `/auth` | Publik | Login, logout |
| `admin` | `/admin` | Wajib login | Dashboard, CRUD link, analitik, pengaturan, JSON API |

> **Catatan penamaan:** paket Python-nya bernama `app/web`, bukan
> `app/public`. Vercel membuang direktori bernama `public/` dari bundle fungsi
> (dianggap folder aset statis), yang menyebabkan `ModuleNotFoundError`. Nama
> blueprint tetap `public`, jadi endpoint dan `url_for` tidak berubah.

### Alur request

```mermaid
flowchart TD
    A[Request masuk] --> B{Path?}
    B -->|/healthz| C[Health check: proses + DB]
    B -->|/auth/*| D[Login / logout]
    B -->|/admin/*| E{Sesi admin valid?}
    E -->|Tidak| F[Redirect ke login]
    E -->|Ya| G[Dashboard / CRUD / Analitik]
    B -->|/qr/alias.png| H[Generate QR saat diminta]
    B -->|/alias| I[Alias ada?]
    I -->|Tidak| J[404 halaman kustom]
    I -->|Ya, tidak aktif/kedaluwarsa| K[410 halaman kustom]
    I -->|Ya, aktif| L[Catat klik + redirect 302]
```

### Model data

| Tabel | Kolom penting |
| --- | --- |
| `links` | `alias` (unik), `original_url`, `title`, `expires_at`, `is_active`, `click_count` |
| `clicks` | `link_id` (cascade delete), `clicked_at`, `referrer`, `device_type`, `browser`, `os_name` |
| `settings` | `key` (PK), `value` |

> **Privasi:** tidak ada kolom IP address. Analitik hanya menyimpan atribut
> turunan yang tidak mengidentifikasi individu.

### Perilaku serverless

| Aspek | Penanganan |
| --- | --- |
| Filesystem read-only | SQLite fallback diarahkan ke `/tmp` via `SQLITE_PATH`; folder instance dibuat best-effort |
| Migrasi tidak dijalankan saat request | Diterapkan sekali dari mesin operator via `scripts/db/migrate_remote.py` (request tetap cepat, tidak ada race antar instance) |
| Cold start / database suspend | Alias lookup yang gagal mengembalikan **503** (dapat dicoba lagi), bukan 500 |
| Koneksi database | `pool_pre_ping`, `pool_recycle=280`, `prepare_threshold=None` untuk endpoint PgBouncer Neon |
| Aset statis | Dilayani Flask dari `app/static` dengan header cache `max-age=3600` |

---

## Development Lokal

```powershell
# 1. Virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Dependencies
pip install -r requirements.txt

# 3. Konfigurasi
Copy-Item .env.example .env

# 4. Buat hash password admin + secret key
python scripts/security/generate_password_hash.py "PasswordKamuYangKuat"

# 5. Salin output ke .env (ADMIN_PASSWORD_HASH dan SECRET_KEY)

# 6. Buat skema database (SQLite otomatis bila DATABASE_URL kosong)
python -m flask --app run.py db upgrade

# 7. (Opsional) isi data contoh
python -m flask --app run.py seed-demo

# 8. Jalankan
python run.py
```

Buka <http://127.0.0.1:5000>. Login di `/auth/login`.

> **Catatan Windows:** `gunicorn` hanya berjalan di Linux/macOS (butuh modul
> `fcntl`). Di Windows gunakan `python run.py`. Untuk menguji jalur serverless
> secara lokal, gunakan `vercel dev`.

---

## Environment Variables

| Variable | Wajib | Contoh | Keterangan |
| --- | --- | --- | --- |
| `SECRET_KEY` | **Ya** | hasil `secrets.token_urlsafe(64)` | Menandatangani cookie sesi. |
| `DATABASE_URL` | **Ya** | `postgresql://user:pw@ep-xxx-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require` | Endpoint **pooler** Neon. |
| `ADMIN_USERNAME` | **Ya** | `admin` | Username administrator. |
| `ADMIN_PASSWORD_HASH` | **Ya** | hasil `scripts/security/generate_password_hash.py` | Hash Werkzeug, **bukan** password mentah. |
| `BASE_URL` | Disarankan | `https://linkora-ten-theta.vercel.app` | Basis short URL publik. |
| `APP_ENV` | Tidak | `production` | `development` / `testing` / `production`. |
| `SKIP_DB_BOOTSTRAP` | Tidak | `1` | Lewati migrasi otomatis saat startup (wajib `1` di Vercel). |
| `SQLITE_PATH` | Tidak | `/tmp/linkora.db` | Lokasi fallback SQLite (diatur otomatis oleh `wsgi.py`). |

> `TZ` **tidak dapat** diatur di Vercel: nama tersebut direservasi platform.
> Aplikasi sudah memakai `Asia/Jakarta` sebagai default.

### Normalisasi URL database

`DATABASE_URL` dari Neon berbentuk `postgresql://...`. Linkora otomatis:

- mengganti skema menjadi `postgresql+psycopg://` (driver psycopg 3),
- memaksa `sslmode=require`,
- membuang parameter query yang tidak dikenal driver.

Untuk endpoint **pooler** Neon (`-pooler` di hostname), Linkora menonaktifkan
server-side prepared statements (`prepare_threshold=None`) karena PgBouncer
dalam mode transaksi tidak mendukungnya.

---

## Deployment

Ringkasan langkah; detail lengkap ada di [DEPLOYMENT.md](DEPLOYMENT.md).

### 1. Neon (database PostgreSQL gratis)

1. Daftar di <https://neon.tech> dengan GitHub atau email. **Tanpa kartu kredit.**
2. **Create project** → region `AWS ap-southeast-1` (Singapore), PostgreSQL 16+.
3. **Connection Details** → **aktifkan toggle "Connection pooling"** (hostname
   harus mengandung `-pooler`) → salin string termasuk `?sslmode=require`.

### 2. GitHub

```powershell
git init -b main
git add .
git commit -m "Linkora: URL shortener platform"
git remote add origin https://github.com/<username>/Linkora.git
git push -u origin main
```

### 3. Secrets lokal (gitignored)

Buat `.linkora-secrets` dari template, lalu isi. File ini **tidak pernah**
masuk Git, log, atau chat.

```powershell
Copy-Item .linkora-secrets.example .linkora-secrets
.\.venv\Scripts\python.exe scripts\setup_secrets.py
.\.venv\Scripts\python.exe scripts\check_secrets.py   # laporan ter-redaksi
```

### 4. Migrasi database

```powershell
.\.venv\Scripts\python.exe scripts\migrate_remote.py
```

### 5. Deploy ke Vercel

```powershell
# Autentikasi sekali saja
vercel login

# Deploy otomatis: link project, push env vars, deploy,
# pin BASE_URL, verifikasi publik
.\.venv\Scripts\python.exe scripts\deploy_vercel.py
```

Konfigurasi Vercel ada di `vercel.json` (menggunakan bentuk `services`,
region **sin1** Singapore, entrypoint `wsgi:app`).

> **Penting:** jangan commit `pyproject.toml`. `vercel build` membuatnya dari
> interpreter lokal; jika `requires-python` menunjuk versi tanpa wheel
> `psycopg-binary` (mis. 3.14), build remote akan gagal. Sudah masuk
> `.gitignore`.

---

## Verifikasi Pasca-Deploy

```powershell
# 54 pemeriksaan end-to-end terhadap URL publik
.\.venv\Scripts\python.exe scripts\smoke_test.py https://linkora-ten-theta.vercel.app

# Status deploy dan log runtime
.\.venv\Scripts\python.exe scripts\show_vercel_logs.py
.\.venv\Scripts\python.exe scripts\check_remote_db.py
```

Smoke test memverifikasi:

1. Homepage dapat dibuka melalui internet.
2. Login administrator berhasil (dan password salah ditolak).
3. Dashboard dapat dibuka.
4. Custom short link dapat dibuat.
5. Alias duplikat ditolak.
6. Short URL dapat dibuka dari jaringan internet.
7. Redirect menuju original URL dengan benar.
8. Click analytics bertambah.
9. QR code PNG/SVG dapat diunduh.
10. Expiration bekerja (respons 410).
11. Edit dan delete bekerja.
12. Halaman 404 kustom tampil.
13. Tidak ada kebocoran `SECRET_KEY` atau password hash ke halaman web.

Kredensial dibaca dari `.linkora-secrets`, jadi password tidak perlu diketik di
command line. Suite bersifat idempoten (alias unik per run).

---

## Update Aplikasi

```powershell
# 1. Uji lokal
.\.venv\Scripts\python.exe -m pytest -q

# 2. Deploy
.\.venv\Scripts\python.exe scripts\deploy_vercel.py --skip-migrate
```

Jika mengubah model database:

```powershell
python -m flask --app run.py db migrate -m "deskripsi perubahan"
.\.venv\Scripts\python.exe scripts\migrate_remote.py   # terapkan ke Neon
git add migrations/
git commit -m "Tambah migrasi: deskripsi perubahan"
```

Opsional: hubungkan repo GitHub agar setiap push otomatis deploy
(`vercel git connect`).

---

## Memantau Kuota Free Tier

### Vercel Hobby

Pantau di **Vercel Dashboard → Usage**.

| Batasan | Nilai (Hobby) |
| --- | --- |
| Function invocations | 1.000.000 / bulan |
| Active CPU | 4 CPU-jam / bulan |
| Provisioned memory | 360 GB-jam / bulan |
| Fast data transfer | 100 GB / bulan |
| Build time | 45 menit per deployment |
| Deployments per hari | 100 |
| Deployment protection | Diaktifkan (Vercel Authentication) |

Jika kuota habis, fitur dijeda sampai siklus berikutnya; tidak ada tagihan
otomatis karena tidak ada metode pembayaran terpasang.

### Neon Free

Pantau di **Neon Console → Project → Usage**.

| Batasan | Nilai (free tier) |
| --- | --- |
| Storage | 0.5 GB per project |
| Compute | 191.9 jam aktif / bulan |
| Project | 1 |
| Riwayat restore | 6 jam |
| Auto-scaling | Nonaktif (compute di-suspend saat idle) |

Neon men-suspend compute setelah idle; request pertama sesudahnya menambah
~0.5–1 detik. Ini normal dan tidak berbiaya.

---

## Keamanan

| Kontrol | Implementasi |
| --- | --- |
| Autentikasi admin | Username + hash password dari environment variables; tidak ada akun di database |
| Password hashing | Werkzeug `pbkdf2:sha256` |
| Session | Cookie `HttpOnly`, `SameSite=Lax`, `Secure` di produksi, umur 7 hari |
| CSRF | Flask-WTF pada semua form (SSL-strict); logout hanya menerima POST |
| Rate limiting | 10/menit login, 240/menit redirect, 120/jam pembuatan link, 60/jam edit |
| Validasi URL | Hanya `http`/`https`; menolak `javascript:`, `data:`, `file:`, dsb. |
| SSRF/infra protection | Menolak hostname loopback, privat, link-local, dan `169.254.169.254` |
| Open redirect | Parameter `next` hanya menerima path relatif same-origin |
| Duplicate alias | Perbandingan case-insensitive + constraint `UNIQUE` di database |
| Alias reserved | Alias tidak boleh menimpa route sistem (`admin`, `static`, ...) |
| Self-redirect | URL tujuan tidak boleh menunjuk domain Linkora sendiri |
| Security headers | CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, HSTS |
| Error handling | Halaman kustom 400/403/404/410/429/500/503 tanpa membocorkan stack trace |
| Logging | Login gagal, pembuatan/penghapusan link tercatat di stdout |

**Yang tidak pernah terjadi:** `SECRET_KEY`, `DATABASE_URL`, dan
`ADMIN_PASSWORD_HASH` tidak ditampilkan di UI, tidak masuk log, dan tidak
tersimpan di repository.

---

## Testing

```powershell
# Seluruh suite unit/integration (169 test)
.\.venv\Scripts\python.exe -m pytest -q

# Per file
.\.venv\Scripts\python.exe -m pytest tests/test_validators.py -v
.\.venv\Scripts\python.exe -m pytest tests/test_admin.py -v

# Verifikasi konfigurasi serverless (offline)
.\.venv\Scripts\python.exe scripts\verify_vercel_build.py

# Verifikasi jalur bootstrap database (fresh vs legacy)
.\.venv\Scripts\python.exe scripts\verify_bootstrap_paths.py

# End-to-end terhadap URL publik (54 pemeriksaan)
.\.venv\Scripts\python.exe scripts\smoke_test.py https://linkora-ten-theta.vercel.app
```

| File | Cakupan |
| --- | --- |
| `tests/test_validators.py` | Normalisasi URL, skema berbahaya, host privat, validasi alias |
| `tests/test_public.py` | Home, redirect, expiry, 404/410/503, health, QR, security headers |
| `tests/test_auth.py` | Login/logout, proteksi route, open-redirect, cookie |
| `tests/test_admin.py` | CRUD, duplikat alias, search/filter/sort, analitik, settings |
| `tests/test_bootstrap.py` | Idempotensi migrasi, stamping Alembic, ketahanan data |
| `tests/test_deployment.py` | Guard free-plan, bentuk payload deploy, redaksi secret |

---

## Struktur Proyek

```
Linkora/
├── app/
│   ├── __init__.py           # Application factory
│   ├── config.py             # Konfigurasi + normalisasi DATABASE_URL
│   ├── extensions.py         # db, migrate, csrf, limiter
│   ├── models.py             # Link, Click, Setting
│   ├── validators.py         # Validasi URL & alias
│   ├── analytics.py          # Klasifikasi UA & agregasi seri waktu
│   ├── helpers.py            # Auth guard, BASE_URL, security headers
│   ├── bootstrap.py          # Inisialisasi DB idempotent + healthcheck
│   ├── errors.py             # Tipe error aplikasi
│   ├── qr.py                 # Generator QR PNG/SVG
│   ├── admin/                # Blueprint administrasi
│   ├── auth/                 # Blueprint autentikasi
│   ├── web/                  # Blueprint publik + catch-all redirect
│   ├── static/               # CSS, JS, Chart.js (lokal), favicon
│   └── templates/            # Jinja2: base, web, admin, auth, errors
├── migrations/               # Alembic
├── scripts/
│   ├── deployment_secrets.py        # Baca kredensial (tanpa pernah mencetak)
│   ├── setup_secrets.py             # Input kredensial interaktif
│   ├── check_secrets.py             # Laporan kesiapan ter-redaksi
│   ├── migrate_remote.py            # Migrasi ke Neon
│   ├── deploy_vercel.py             # Orkestrasi deployment Vercel
│   ├── smoke_test.py                # Uji end-to-end via HTTP (54 cek)
│   ├── verify_vercel_build.py       # Validasi konfigurasi serverless
│   ├── verify_bootstrap_paths.py    # Uji jalur migrasi DB
│   ├── generate_password_hash.py    # Hash password + SECRET_KEY
│   ├── show_vercel_logs.py          # Log runtime Vercel (mudah dibaca)
│   ├── diagnose_login.py            # Debug kegagalan login
│   ├── check_remote_db.py           # Skema Neon terkini
│   └── dump_routes.py               # Debug: tampilkan URL map
├── tests/                    # pytest
├── run.py                    # Entry point gunicorn (self-hosted)
├── wsgi.py                   # Entry point serverless (Vercel)
├── vercel.json               # Konfigurasi Vercel (services, sin1)
├── requirements.txt
├── .python-version           # 3.13
├── .linkora-secrets.example  # Template kredensial (yang asli gitignored)
├── pytest.ini
├── .env.example
└── .gitignore
```

---

## Lisensi

Proyek pribadi. Gunakan sesuai kebutuhan.
