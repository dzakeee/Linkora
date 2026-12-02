# Linkora

URL shortener dengan **custom alias wajib**, analitik klik, QR code, dan masa
berlaku link. Dibangun dengan Flask dan dirancang untuk berjalan sepenuhnya di
**free tier**: Render (hosting), Neon PostgreSQL (database), GitHub (source
control). Total biaya: **Rp0**.

```
GitHub Repository
      |
      v
Render Free Web Service  -->  Flask + Gunicorn  -->  Neon PostgreSQL Free
```

---

## Daftar Isi

- [Fitur](#fitur)
- [Arsitektur](#arsitektur)
- [Development Lokal](#development-lokal)
- [Environment Variables](#environment-variables)
- [Deployment ke Render + Neon](#deployment-ke-render--neon)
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
| Bahasa | Python 3.11+ |
| Framework | Flask 3 + Flask Blueprints |
| ORM | SQLAlchemy 2 + Flask-SQLAlchemy |
| Migrasi | Flask-Migrate (Alembic) |
| Server produksi | Gunicorn |
| Database produksi | PostgreSQL (Neon) |
| Database lokal | SQLite |
| Form/CSRF | Flask-WTF |
| Rate limiting | Flask-Limiter |
| QR | `qrcode` + Pillow |
| Chart | Chart.js (di-host lokal, CSP-compliant) |
| Frontend | Jinja2, HTML, CSS, JavaScript vanilla |
| Testing | pytest |

### Blueprints

| Blueprint | Prefix | Akses | Tanggung jawab |
| --- | --- | --- | --- |
| `public` | `/` | Publik | Landing page, `/about`, `/healthz`, `/qr/<alias>.<fmt>`, `/robots.txt`, dan catch-all `/<alias>` |
| `auth` | `/auth` | Publik | Login, logout |
| `admin` | `/admin` | Wajib login | Dashboard, CRUD link, analitik, pengaturan, JSON API |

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
python scripts/generate_password_hash.py "PasswordKamuYangKuat"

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
> `fcntl`). Di Windows gunakan `python run.py`, sedangkan di Render gunakan
> `gunicorn run:app`. Perilaku aplikasi identik.

---

## Environment Variables

| Variable | Wajib | Contoh | Keterangan |
| --- | --- | --- | --- |
| `SECRET_KEY` | **Ya** (produksi) | hasil `secrets.token_urlsafe(64)` | Menandatangani cookie sesi. Tanpa ini, sesi tidak aman. |
| `DATABASE_URL` | **Ya** (produksi) | `postgresql://user:pw@ep-xxx-pooler.ap-southeast-1.aws.neon.tech/linkora?sslmode=require` | Kosong = SQLite lokal. |
| `ADMIN_USERNAME` | **Ya** | `admin` | Username administrator. |
| `ADMIN_PASSWORD_HASH` | **Ya** | hasil `scripts/generate_password_hash.py` | Hash Werkzeug, **bukan** password mentah. |
| `BASE_URL` | Disarankan | `https://linkora.onrender.com` | Basis short URL publik. Kosong = diturunkan dari request. |
| `APP_ENV` | Tidak | `production` | `development` / `testing` / `production`. |
| `TZ` | Tidak | `Asia/Jakarta` | Zona waktu tampilan. |
| `SKIP_DB_BOOTSTRAP` | Tidak | `1` | Lewati migrasi otomatis saat startup. |
| `PORT` | Tidak | diisi Render | Port bind; hanya dipakai `python run.py`. |

`FLASK_ENV=production` juga didukung sebagai alias `APP_ENV`.

### Normalisasi URL database

`DATABASE_URL` dari Neon biasanya berbentuk `postgresql://...` atau
`postgres://...`. Linkora otomatis:

- mengganti skema menjadi `postgresql+psycopg://` (driver psycopg 3),
- memaksa `sslmode=require`,
- membuang parameter query yang tidak dikenal driver.

Untuk endpoint **pooler** Neon (`-pooler` di hostname), Linkora menonaktifkan
server-side prepared statements (`prepare_threshold=None`) karena PgBouncer
dalam mode transaksi tidak mendukungnya.

---

## Deployment ke Render + Neon

Ringkasan langkah; detail operasional ada di [DEPLOYMENT.md](DEPLOYMENT.md).

### 1. Neon (database PostgreSQL gratis)

1. Daftar di <https://neon.tech> dengan GitHub atau email. **Tanpa kartu kredit.**
2. **Create project** → pilih region terdekat (mis. `AWS ap-southeast-1` / Singapore)
   dan PostgreSQL 16. Free tier default sudah cukup.
3. Di **Connection Details**, pilih branch `main`, database `neondb`
   (atau buat sendiri bernama `linkora`).
4. Salin connection string **pooled** (hostname mengandung `-pooler`) —
   ini yang terbaik untuk aplikasi web. Bentuknya:

   ```
   postgresql://<user>:<password>@ep-xxxx-pooler.<region>.aws.neon.tech/linkora?sslmode=require
   ```

   Simpan sebagai `DATABASE_URL` di Render (langkah 3 di bawah). Jangan
   commit ke Git.

### 2. GitHub

```powershell
git init -b main
git add .
git commit -m "Linkora: URL shortener platform"
git remote add origin https://github.com/<username>/Linkora.git
git push -u origin main
```

Pastikan `.env` **tidak** ikut ter-commit (sudah dilindungi `.gitignore`).

### 3. Render (hosting gratis)

Pilih salah satu cara:

**Cara A — Blueprint (paling cepat)**

1. Push repo ke GitHub.
2. Render Dashboard → **New** → **Blueprint** → pilih repo.
3. Render membaca `render.yaml`, lalu meminta nilai untuk variabel `sync: false`.
4. Isi `SECRET_KEY`, `DATABASE_URL`, `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`,
   dan (opsional) `BASE_URL`.
5. Klik **Apply**.

**Cara B — Manual**

1. Render Dashboard → **New** → **Web Service** → hubungkan repo.
2. Isi:
   - **Runtime:** Python
   - **Plan:** Free
   - **Build Command:** `pip install --upgrade pip && pip install -r requirements.txt`
   - **Start Command:** `gunicorn run:app --workers 1 --threads 4 --timeout 60`
   - **Health Check Path:** `/healthz`
3. Tambahkan environment variables dari tabel di atas.
4. Klik **Create Web Service**.

> **Penting:** pilih plan **Free**. Jangan menambahkan kartu pembayaran atau
> mengaktifkan auto-upgrade.

### 4. Set `BASE_URL`

Setelah service aktif, salin URL publiknya (mis.
`https://linkora-xxxx.onrender.com`) dan set sebagai `BASE_URL` di Render →
Environment → simpan (Render akan redeploy otomatis). Ini memastikan short URL
dan QR code selalu berisi domain publik, bukan `localhost`.

### 5. Inisialisasi database

Tidak perlu langkah manual. Saat container pertama kali start, `run.py`
menjalankan Alembic (`alembic upgrade head`) secara otomatis dan idempotent.
Skema yang sudah ada tidak akan pernah di-drop.

Verifikasi:

```powershell
curl https://linkora-xxxx.onrender.com/healthz
# {"status":"ok","service":"Linkora","database":{"database":"up","tables":["clicks","links","settings"],"error":null}}
```

---

## Verifikasi Pasca-Deploy

Jalankan smoke test otomatis terhadap URL publik:

```powershell
python scripts/smoke_test.py https://linkora-xxxx.onrender.com admin "PasswordKamu"
```

Script ini memverifikasi 52 pemeriksaan, termasuk:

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

---

## Update Aplikasi

```powershell
# 1. Ubah kode
# 2. Jalankan test lokal
.\.venv\Scripts\python.exe -m pytest -q

# 3. Commit dan push -> Render redeploy otomatis
git add -A
git commit -m "Deskripsi perubahan"
git push
```

Jika mengubah model database, buat migrasi:

```powershell
python -m flask --app run.py db migrate -m "deskripsi perubahan"
python -m flask --app run.py db upgrade
git add migrations/
git commit -m "Tambah migrasi: deskripsi perubahan"
git push
```

Migrasi akan diterapkan otomatis saat Render menyalakan container baru.

---

## Memantau Kuota Free Tier

### Neon (Free)

Anda dapat melihat pemakaian di **Neon Console → Project → Usage**.

| Batasan | Nilai (free tier) |
| --- | --- |
| Storage | 0.5 GB per project |
| Compute | 191.9 jam aktif per bulan (≈ 1 CU selama sebulan penuh) |
| Project | 1 project |
| Branch | 10 branch |
| Riwayat restore | 6 jam |
| Skala otomatis | **Nonaktif** pada free tier (compute di-suspend saat idle) |

Yang perlu diperhatikan:

- Neon **men-suspend compute** setelah idle. Request pertama setelah suspend
  memerlukan ~0.5–1 detik tambahan (cold start). Ini normal dan tidak berbiaya.
- Jika jam kompute habis, database di-suspend sampai bulan berikutnya.
- **Tidak ada biaya otomatis**: free tier tidak melakukan upgrade sendiri.

### Render (Free)

Lihat **Render Dashboard → Service → Metrics** (CPU, memory, bandwidth).

| Batasan | Nilai (free tier) |
| --- | --- |
| Jam layanan | 750 jam/bulan per workspace |
| Bandwidth | 100 GB/bulan |
| Build pipeline | 500 menit/bulan |
| Sleep | Service tidur setelah 15 menit tanpa trafik |
| Cold start | ~30–60 detik setelah tidur |
| Disk | Ephemeral (hilang saat restart) |

Konsekuensi desain:

- **QR code tidak disimpan ke disk** — selalu dibuat saat diminta, sehingga
  ephemeral disk tidak jadi masalah.
- **Database tidak di filesystem Render** — semua data ada di Neon.
- Service tidur → permintaan pertama lambat. Gunakan UptimeRobot (gratis) untuk
  ping `/healthz` setiap 10 menit bila ingin selalu hangat. Perlu diingat bahwa
  ping terus-menerus ikut memakan 750 jam layanan bulanan.

---

## Keamanan

| Kontrol | Implementasi |
| --- | --- |
| Autentikasi admin | Username + hash password dari environment variables; tidak ada akun di database |
| Password hashing | Werkzeug `pbkdf2:sha256` |
| Session | Cookie `HttpOnly`, `SameSite=Lax`, `Secure` di produksi, umur 7 hari |
| CSRF | Flask-WTF pada semua form; logout hanya menerima POST |
| Rate limiting | 10/menit login, 240/menit redirect, 120/jam pembuatan link, 60/jam edit |
| Validasi URL | Hanya `http`/`https`; menolak `javascript:`, `data:`, `file:`, dsb. |
| SSRF/infra protection | Menolak hostname loopback, privat, link-local, dan `169.254.169.254` |
| Open redirect | Parameter `next` hanya menerima path relatif same-origin |
| Duplicate alias | Perbandingan case-insensitive + constraint `UNIQUE` di database |
| Alias reserved | Alias tidak boleh menimpa route sistem (`admin`, `static`, ...) |
| Self-redirect | URL tujuan tidak boleh menunjuk domain Linkora sendiri |
| Security headers | CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, HSTS (saat HTTPS) |
| Proxy | `ProxyFix` dengan 1 hop dipercaya (sesuai Render) |
| Error handling | Halaman kustom 400/403/404/410/429/500 tanpa membocorkan stack trace |
| Logging | Login gagal, pembuatan/penghapusan link tercatat di stdout |

**Yang tidak pernah terjadi:** `SECRET_KEY`, `DATABASE_URL`, dan
`ADMIN_PASSWORD_HASH` tidak ditampilkan di UI, tidak masuk log, dan tidak
tersimpan di repository.

---

## Testing

```powershell
# Seluruh suite
.\.venv\Scripts\python.exe -m pytest -q

# Per file
.\.venv\Scripts\python.exe -m pytest tests/test_validators.py -v
.\.venv\Scripts\python.exe -m pytest tests/test_admin.py -v

# Smoke test HTTP terhadap server yang berjalan
python scripts/smoke_test.py http://127.0.0.1:5000 admin "PasswordKamu"

# Verifikasi jalur bootstrap database (fresh vs legacy)
python scripts/verify_bootstrap_paths.py
```

| File | Cakupan |
| --- | --- |
| `tests/test_validators.py` | Normalisasi URL, skema berbahaya, host privat, validasi alias |
| `tests/test_public.py` | Home, redirect, expiry, 404/410, health, QR, security headers |
| `tests/test_auth.py` | Login/logout, proteksi route, open-redirect, cookie |
| `tests/test_admin.py` | CRUD, duplikat alias, search/filter/sort, analitik, settings |
| `tests/test_bootstrap.py` | Idempotensi migrasi, stamping Alembic, ketahanan data |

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
│   ├── public/               # Blueprint publik + catch-all redirect
│   ├── static/               # CSS, JS, Chart.js (lokal), favicon
│   └── templates/            # Jinja2: base, public, admin, auth, errors
├── migrations/               # Alembic
├── scripts/
│   ├── generate_password_hash.py    # Hash password + SECRET_KEY
│   ├── smoke_test.py                # Uji end-to-end via HTTP
│   ├── verify_bootstrap_paths.py    # Uji jalur migrasi
│   ├── check_persistence.py         # Cek data setelah restart
│   └── dump_routes.py               # Debug: tampilkan URL map
├── tests/                    # pytest
├── run.py                    # Entry point gunicorn + bootstrap DB
├── render.yaml               # Render Blueprint (plan: free)
├── requirements.txt
├── pytest.ini
├── .env.example
└── .gitignore
```

---

## Lisensi

Proyek pribadi. Gunakan sesuai kebutuhan.
