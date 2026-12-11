# Linkora

URL shortener dengan **custom alias wajib** (tanpa alias acak), analitik klik,
QR code sesuai permintaan, dan masa berlaku link. Flask 3 + PostgreSQL, berjalan
di free tier Vercel Hobby + Neon.

**Live:** <https://linkora-ten-theta.vercel.app>

```
GitHub repo  →  Vercel Hobby (serverless)  →  Flask  →  Neon PostgreSQL
```

---

## Daftar Isi

- [Status deployment](#status-deployment)
- [Fitur](#fitur)
- [Arsitektur](#arsitektur)
- [Design system](#design-system)
- [Development lokal](#development-lokal)
- [Environment variables](#environment-variables)
- [Rate limiting](#rate-limiting)
- [Settings runtime](#settings-runtime)
- [Analitik: apa yang diukur](#analitik-apa-yang-diukur)
- [Deployment](#deployment)
- [GitHub → Vercel otomatis](#github--vercel-otomatis)
- [Domain custom](#domain-custom)
- [Testing dan CI](#testing-dan-ci)
- [Struktur proyek](#struktur-proyek)
- [Keamanan](#keamanan)
- [Batasan yang diketahui](#batasan-yang-diketahui)

---

## Status deployment

| Aspek | Keadaan |
| --- | --- |
| Hosting aktif | **Vercel Hobby** (serverless Python), region `sin1` (Singapore) |
| Database aktif | **Neon PostgreSQL** (pooled endpoint, `sslmode=require`) |
| Entry point produksi | `wsgi.py` (`services` + rewrite di `vercel.json`) |
| Entry point self-hosted | `run.py` (gunicorn, bootstrap migrasi sekali per proses) |
| Auto-deploy dari GitHub | **Belum aktif** — integrasi Git Vercel belum punya akses ke repo (lihat [bagian ini](#github--vercel-otomatis)) |
| Domain custom | **Belum** — `linkora.com` bukan milik akun ini (lihat [Domain custom](#domain-custom)) |
| Riwayat deployment | Render pernah dicoba dan ditinggalkan karena API-nya menolak pembuatan service dengan HTTP 402. Tooling-nya diarsipkan di `archive/render/` |

---

## Fitur

| Fitur | Keterangan |
| --- | --- |
| **Custom alias wajib** | Alias ditentukan pengguna; tidak ada generator alias acak. |
| **Unik tanpa memandang huruf** | `Dzaky` dan `dzaky` dianggap sama, ditegakkan di aplikasi dan constraint `UNIQUE`. |
| **Kelola link** | Buat, edit, aktif/nonaktifkan, hapus (termasuk riwayat klik). |
| **Short URL ringkas** | Format kanonik `https://<domain>/<alias>` — tanpa prefix `/s/` atau `/r/`. |
| **Dashboard** | Total klik, link aktif/kedaluwarsa, klik 30 hari, grafik harian, link terbaru, paling banyak diklik. |
| **Analitik klik** | Perangkat, browser, OS, referrer — diagregasi SQL dari **seluruh** riwayat klik, bukan hanya baris yang tampil. |
| **QR code** | PNG/SVG dibuat saat diminta dari domain kanonik, tanpa menyimpan berkas. |
| **Masa berlaku** | Tanggal kedaluwarsa opsional + preset cepat (1/7/30 hari, 1 tahun). |
| **Cari, filter, urutkan** | Berdasarkan alias/URL/judul; status aktif, segera kedaluwarsa, kedaluwarsa, nonaktif; urut terbaru/terlama/klik/alias. |
| **Halaman error kustom** | 400/403/404/410/429/500/503 tanpa membocorkan stack trace. |
| **Tema terang & gelap** | Mengikuti preferensi OS; bisa dipaksa lewat tombol dan disimpan sebagai cookie. |
| **Settings runtime** | Nama situs, tagline, dan default masa berlaku benar-benar dibaca aplikasi (bukan tulis-saja). |
| **Health check** | `/healthz` melaporkan proses + status database. |

---

## Arsitektur

### Stack

| Lapisan | Teknologi |
| --- | --- |
| Bahasa | Python 3.13 (`.python-version`), 3.11+ untuk lokal |
| Framework | Flask 3 + Blueprints |
| ORM | SQLAlchemy 2 + Flask-SQLAlchemy |
| Migrasi | Flask-Migrate / Alembic |
| Database | PostgreSQL (Neon) via psycopg 3; SQLite untuk lokal/test |
| Form & CSRF | Flask-WTF |
| Rate limiting | Flask-Limiter (memory atau Redis-compatible) |
| QR | `qrcode` + Pillow |
| Chart | Chart.js, di-host lokal (CSP-safe) |
| Frontend | Jinja2 + CSS/JS vanilla, self-hosted fonts |
| Test | pytest (+ Ruff, GitHub Actions) |

### Blueprint

| Blueprint | Prefix | Akses | Tanggung jawab |
| --- | --- | --- | --- |
| `public` (paket `app/web`) | `/` | Publik | Landing, `/about`, `/terms`, `/healthz`, `/robots.txt`, `/qr/<alias>.<fmt>`, catch-all `/<alias>` |
| `auth` | `/auth` | Publik | Login, logout |
| `admin` | `/admin` | Wajib login | Dashboard, CRUD, analitik, settings, JSON API |

> Paket Python-nya bernama `app/web`, bukan `app/public`: Vercel membuang
> direktori bernama `public/` dari bundle fungsi. Nama blueprint tetap `public`
> sehingga endpoint dan `url_for` tidak berubah.

### Alur request

```
/<alias>  →  ada?  ─ tidak ─→  404
              │
              ├─ nonaktif / kedaluwarsa  →  410
              └─ aktif  →  catat klik  →  302 (tanpa cache)
```

Lookup yang gagal karena database tidak terjangkau menjawab **503**
(retryable), bukan 500. Catch-all `/<alias>` didaftarkan paling akhir sehingga
tidak pernah menimpa `/admin`, `/auth`, `/static`, atau route sistem lain.

### Model data

| Tabel | Kolom penting |
| --- | --- |
| `links` | `alias` (unik), `original_url`, `title`, `notes`, `expires_at`, `is_active`, `click_count` |
| `clicks` | `link_id` (cascade), `clicked_at`, `referrer`, `device_type`, `browser`, `os_name`, `country` |
| `settings` | `key` (PK), `value` |

`country` **selalu NULL**: tidak ada geo-IP lookup dan tidak ada UI yang
menampilkannya seolah data nya ada. Tidak ada kolom alamat IP.

### Perilaku serverless

| Aspek | Penanganan |
| --- | --- |
| Filesystem read-only | Fallback SQLite diarahkan ke `/tmp` lewat `SQLITE_PATH`; folder instance dibuat best-effort |
| Migrasi tidak dijalankan saat request | Diterapkan sekali dari mesin operator (`scripts/db/migrate_remote.py`) |
| Cold start / DB suspend | Alias lookup gagal → 503 |
| Koneksi | `pool_pre_ping`, `pool_recycle=280`, dan `prepare_threshold=None` **hanya** untuk endpoint `-pooler` |
| Aset statis | Disajikan Flask dengan `max-age=3600` |

### Entry point

| File | Dipakai untuk |
| --- | --- |
| `wsgi.py` | Vercel. Tidak menjalankan migrasi saat import; `APP_ENV=production` dipaksa sebelum factory. |
| `run.py` | Self-hosted/gunicorn. Menjalankan bootstrap skema sekali per proses (bisa dilewati dengan `SKIP_DB_BOOTSTRAP=1`). |
| `config.py` (root) | Shim agar `flask --app run.py ...` menemukan konfigurasi yang sama. |

---

## Design system

Arah visual: **"paper & ink"** — permukaan editorial terang sebagai default,
garis rambut (hairline) sebagai pembawa struktur, satu warna sinyal teal tua,
dan motion yang tertahan. Tujuannya produk yang terasa dirancang, bukan
dashboard template.

**Tipografi (self-hosted, CSP `font-src 'self'`)**

| Peran | Font | Berkas |
| --- | --- | --- |
| Display / judul editorial | Newsreader (variable 300–600) | `app/static/fonts/newsreader-var.woff2` |
| UI / body | IBM Plex Sans (variable 400–600) | `ibm-plex-sans-var.woff2` |
| Alias, URL, angka | IBM Plex Mono (400/500) | `ibm-plex-mono-*.woff2` |

Total ±203 KB, latin subset, `font-display: swap`.

**Token** ada di `app/static/css/linkora.css` (`:root` + `[data-theme="dark"]`
+ `prefers-color-scheme`): warna permukaan/ink/sinyal, skala tipe, skala spasial,
radius, satu deklarasi elevasi (bayangan hanya untuk elemen yang benar-benar
mengambang), serta durasi/easing motion.

**Komponen**: tombol (primary/quiet/danger/icon), field + input group + status
inline, chip preset, panel, *ledger* (strip metrik dengan garis pemisah, bukan
kumpulan kartu identik), tabel (berubah menjadi kartu bertumpuk di ≤720px),
badge status, grafik + bar breakdown, toast, dialog konfirmasi, empty state,
skeleton, pagination, breadcrumb.

**Aksesibilitas**: skip link, `aria-current` pada navigasi, label eksplisit,
`aria-live` untuk status alias dan toast, focus ring 2px, kontras AA,
`prefers-reduced-motion`, dan pengecekan keyboard untuk dialog/menu.

**Tema**: default mengikuti OS. Tombol tema menulis cookie `linkora_theme`
(`light`/`dark`) yang dibaca server saat render, sehingga tidak ada kedip tema
dan tidak perlu inline script (CSP tetap `script-src 'self'`).

---

## Development lokal

```bash
# 1. Virtual environment
python -m venv .venv
source .venv/Scripts/activate      # Windows (bash). PowerShell: .\.venv\Scripts\Activate.ps1

# 2. Dependensi
pip install -r requirements.txt -r requirements-dev.txt

# 3. Konfigurasi
cp .env.example .env

# 4. Hash password + SECRET_KEY
python scripts/security/generate_password_hash.py "PasswordKuatKamu"
#    salin ADMIN_PASSWORD_HASH dan SECRET_KEY ke .env

# 5. Skema database (SQLite otomatis bila DATABASE_URL kosong)
python -m flask --app run.py db upgrade

# 6. (Opsional) data contoh + klik sintetis untuk grafik
python -m flask --app run.py seed-demo --clicks 6

# 7. Jalankan
python run.py
```

Buka <http://127.0.0.1:5000>, login dengan kredensial dari langkah 4.

---

## Environment variables

| Variabel | Wajib | Keterangan |
| --- | --- | --- |
| `SECRET_KEY` | ya (produksi) | Kunci sesi Flask; tanpa ini sesi tidak aman. |
| `ADMIN_USERNAME` | ya | Satu-satunya akun admin. |
| `ADMIN_PASSWORD_HASH` | ya | Hash Werkzeug (`pbkdf2:sha256`). Plaintext tidak pernah disimpan. |
| `DATABASE_URL` | produksi | Connection string Neon (pakai hostname `-pooler`). Kosong = SQLite lokal. |
| `BASE_URL` | produksi | URL publik kanonik, dipakai short link + QR. Kosong = diturunkan dari request. |
| `APP_ENV` / `FLASK_ENV` | tidak | `development`/`testing`/`production`. `VERCEL=1` atau `RENDER=1` otomatis dianggap produksi. |
| `TZ` | tidak | Default `Asia/Jakarta`. Dipakai untuk batas hari analitik dan tampilan waktu. |
| `SQLITE_PATH` | tidak | Lokasi fallback SQLite (serverless: `/tmp/...`). |
| `RATELIMIT_STORAGE_URI` | tidak | URI Redis-compatible untuk counter lintas instance. Kosong = `memory://`. |
| `SKIP_DB_BOOTSTRAP` | tidak | `1` untuk melewati bootstrap skema di `run.py`. |
| `TRUSTED_PROXY_COUNT` | tidak | Jumlah hop proxy tepercaya (default 1: Vercel/Render). |

Kredensial deployment (Neon, Vercel) dibaca dari `.linkora-secrets` yang
**gitignored**; tidak ada script yang mencetak nilainya.

---

## Rate limiting

| Storage | Perilaku |
| --- | --- |
| `memory://` (default) | Counter per proses. Di Vercel setiap instance dingin mulai dari nol, jadi limit hanya **soft deterrent**, bukan proteksi brute-force sejati. Aplikasi menulis peringatan ini ke log saat start. |
| Redis-compatible (`rediss://...`) | Counter dibagi antar instance. Set `RATELIMIT_STORAGE_URI` ke endpoint Upstash/Redis (driver `redis` sudah ada di `requirements.txt`). |

Limit yang dipasang: login 10/menit, redirect 240/menit, buat link 60/jam,
edit 120/jam, QR 120/menit, default 300/jam (produksi). Jika URI storage tidak
valid atau drivernya tidak tersedia, aplikasi **tetap boot** dan jatuh ke
memory dengan pesan error yang meredaksi kredensial.

---

## Settings runtime

Halaman **/admin/settings** menyimpan tiga nilai ke tabel `settings`:

| Key | Efek nyata |
| --- | --- |
| `site_title` | Nama situs di header, `<title>`, footer, dan metadata. |
| `site_tagline` | Tagline di footer + meta description/OG. |
| `default_expiry_days` | Mengisi otomatis kolom kedaluwarsa di form link baru (bukan memaksa). |

Dibaca lewat `app/site_settings.py`: cache per proses dengan TTL 30 detik,
invalidasi eksplisit saat disimpan, dan fallback ke default bila database tidak
terbaca (halaman tetap render).

---

## Analitik: apa yang diukur

- **Hari mengikuti `TZ`** (default `Asia/Jakarta`). Klik 02:00 WIB masuk ke hari
  lokal yang benar, bukan hari UTC sebelumnya.
- **Breakdown memakai agregasi SQL atas seluruh klik** link tersebut. Tabel
  "recent clicks" tetap dibatasi 50 baris, tetapi angka perangkat/browser/OS/
  referrer tidak.
- **Tanpa IP, tanpa cookie pengunjung, tanpa skrip pihak ketiga.** Yang
  disimpan hanya atribut turunan: kelas perangkat, browser, OS, host referrer,
  dan waktu.
- **Tanpa geo-IP.** `country` tidak pernah diisi dan tidak ditampilkan.

---

## Deployment

### 1. Neon

Buat project Neon (region Singapore), aktifkan **Connection pooling**, salin
connection string `-pooler` (dengan `?sslmode=require`).

### 2. Secrets lokal

```bash
cp .linkora-secrets.example .linkora-secrets
python scripts/security/setup_secrets.py     # input tersembunyi
python scripts/security/check_secrets.py     # laporan ter-redaksi
```

`RENDER_API_KEY` kini **opsional** (jalur Render sudah diarsipkan). Yang wajib:
`DATABASE_URL`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`.

### 3. Migrasi skema

```bash
python scripts/db/migrate_remote.py
python scripts/db/check_remote_db.py
```

### 4. Deploy

```bash
python scripts/deploy/deploy_vercel.py        # env vars + deploy + verifikasi
# atau, bila env vars sudah ada:
vercel deploy --prod --yes
```

### 5. Verifikasi

```bash
python scripts/dev/smoke_test.py https://linkora-ten-theta.vercel.app
python scripts/deploy/verify_vercel_build.py     # offline, tanpa jaringan
python scripts/dev/verify_bootstrap_paths.py     # jalur migrasi fresh vs legacy
```

---

## GitHub → Vercel otomatis

Targetnya: `commit → push ke main → deployment produksi otomatis`.

Status saat ini: **belum aktif**. Project Vercel `linkora` melaporkan
`Git Repository: Not connected`. Percobaan `vercel git connect` gagal dengan:

```
You need admin or write access to the repository "Linkora" to link it. (400)
```

Artinya akun Vercel yang login tidak punya akses ke repo `dzakeee/Linkora`.
Yang perlu dilakukan pemilik akun (tidak bisa dikerjakan dari CLI):

1. Buka <https://vercel.com/dzaky12/linkora/settings/git>.
2. **Connect Git Repository** → pilih akun GitHub yang memiliki repo
   `dzakeee/Linkora` → izinkan *Vercel GitHub App* untuk repo itu.
3. Set **Production Branch** = `main`, biarkan *automatic deployments* aktif.
4. Verifikasi: push commit ke `main` → deployment baru muncul di tab
   Deployments tanpa menjalankan CLI.

Sampai itu selesai, deployment produksi dilakukan lewat CLI (`vercel deploy
--prod`), yang tetap sah dan tidak mengubah konfigurasi aplikasi.

---

## Domain custom

`linkora.com` **tidak dapat dipakai** untuk instalasi ini:

| Bukti | Hasil |
| --- | --- |
| RDAP Verisign | Terdaftar sejak 2019-02-20, kedaluwarsa 2029-02-20, registrar GMO Internet / Onamae.com (Jepang) |
| Nameserver | `01.dnsv.jp` … `04.dnsv.jp` (ValueDomain) |
| Isi domain | `https://www.linkora.com/` menyajikan situs Next.js yang aktif |
| Vercel | `vercel domains ls` → **0 domain**; `vercel domains inspect linkora.com` → "You don't have access" |
| Pesan Vercel saat menambah domain | "This domain is linked to another Vercel account" |

Verifikasi TXT (`_vercel.linkora.com`) hanya bisa ditambahkan oleh pemilik DNS
domain tersebut, jadi langkah ini **tidak mungkin diselesaikan dari mesin ini**.

Aplikasi sudah siap untuk domain apa pun tanpa perubahan kode:

1. Tambahkan domain di Vercel → ikuti record DNS yang diminta.
2. Set `BASE_URL=https://domain-kamu` di environment Vercel (Production).
3. Redeploy. Short link, QR, canonical `<link>`, dan metadata OG otomatis
   memakai domain itu.
4. Cookie sesi memakai `Secure` di produksi; tidak ada `Domain` yang dipatok,
   jadi berjalan di domain mana pun.

Jangan menambahkan record DNS atau memindahkan nameserver tanpa pemilik domain.

---

## Testing dan CI

```bash
# Seluruh test (260 kasus)
python -m pytest -q

# Lint
python -m ruff check .

# Test arsip Render (tidak ikut suite aktif)
python -m pytest archive/render/tests -q
```

| File | Cakupan |
| --- | --- |
| `tests/test_validators.py` | Normalisasi URL, skema berbahaya, host privat, aturan alias |
| `tests/test_public.py` | Landing, redirect, expiry, 404/410/503, health, QR, security headers |
| `tests/test_auth.py` | Login/logout, proteksi route, open redirect, cookie |
| `tests/test_admin.py` | CRUD, duplikat alias, search/filter/sort, analitik, settings, pagination |
| `tests/test_analytics.py` | Bucket hari per zona waktu, agregasi SQL, klasifikasi UA |
| `tests/test_config.py` | Normalisasi DB, opsi engine pooler, env rate limit, override runtime |
| `tests/test_helpers.py` | Redirect aman, referrer, parsing query integer |
| `tests/test_site_settings.py` | Settings benar-benar terbaca + invalidasi cache |
| `tests/test_cli.py` | `init-db`, `seed-demo` |
| `tests/test_bootstrap.py` | Idempotensi migrasi, stamping Alembic |
| `tests/test_deployment.py` | Secrets loader, redaksi, payload env Vercel/Neon |

Lint dikonfigurasi di `ruff.toml`, bukan `pyproject.toml`: Vercel memperlakukan
`pyproject.toml` berisi tabel `[project]` sebagai manifes dependensi dan
melewati `requirements.txt` (gejalanya `ModuleNotFoundError: No module named
'flask'` di produksi). `requirements.txt` tetap satu-satunya sumber instalasi.

CI: `.github/workflows/ci.yml` menjalankan Ruff, pytest, cek konfigurasi
serverless, dan penjaga agar tidak ada file rahasia yang ter-track — pada setiap
push/PR ke `main`.

---

## Struktur proyek

```
Linkora/
├── app/
│   ├── __init__.py          # application factory + error handler + context
│   ├── config.py            # konfigurasi + normalisasi DATABASE_URL
│   ├── extensions.py        # db, migrate, csrf, limiter
│   ├── models.py            # Link, Click, Setting
│   ├── validators.py        # validasi URL & alias
│   ├── analytics.py         # klasifikasi UA, bucket harian, agregasi SQL
│   ├── site_settings.py     # pembacaan settings + cache
│   ├── helpers.py           # auth guard, URL builder, redirect aman, header
│   ├── bootstrap.py         # init DB idempotent + healthcheck
│   ├── cli.py               # init-db, seed-demo
│   ├── errors.py, qr.py
│   ├── admin/  auth/  web/  # blueprint
│   ├── static/              # css, js, fonts, img, vendor/chart.js
│   └── templates/           # base + layouts/ + web/ + admin/ + auth/ + errors/
├── archive/
│   ├── render/              # tooling Render (tidak dipakai) + test-nya
│   └── oneoff/              # generator sekali pakai
├── migrations/              # Alembic
├── scripts/
│   ├── README.md            # peta script per grup
│   ├── lib/                 # deployment_secrets, env_builder
│   ├── deploy/              # deploy_vercel, show_vercel_logs, verify_vercel_build
│   ├── db/                  # migrate_remote, check_remote_db
│   ├── security/            # setup_secrets, check_secrets, generate_password_hash
│   └── dev/                 # smoke_test, verify_bootstrap_paths, diagnose_login, dump_routes
├── tests/
├── run.py                   # gunicorn / self-hosted
├── wsgi.py                  # Vercel serverless
├── vercel.json              # services + rewrite ke sin1
├── ruff.toml                # konfigurasi Ruff (bukan pyproject: lihat catatan deploy)
├── requirements.txt / requirements-dev.txt
├── .github/workflows/ci.yml
└── DEPLOYMENT.md            # panduan operasional langkah demi langkah
```

---

## Keamanan

| Kontrol | Implementasi |
| --- | --- |
| Autentikasi | Satu admin dari environment; tidak ada akun di database |
| Password | Werkzeug `pbkdf2:sha256`, perbandingan constant-time |
| Sesi | `HttpOnly`, `SameSite=Lax`, `Secure` di produksi, 7 hari |
| CSRF | Flask-WTF di semua form; logout hanya POST |
| Redirect | `next` dan `Referer` hanya menerima path relatif same-origin |
| Validasi URL | Hanya http/https; tolak kredensial tersemat, host privat/loopback/metadata, dan domain sendiri |
| Alias | 3–32 karakter, pola ketat, route sistem direservasi, unik case-insensitive |
| Header | CSP (`script-src 'self'`), `X-Frame-Options: DENY`, `nosniff`, COOP, HSTS saat https |
| Rate limit | Per route; lihat [Rate limiting](#rate-limiting) untuk batasannya |
| Error | Halaman kustom tanpa stack trace; error tak terduga dicatat ke stdout |
| Log | Login gagal dan perubahan link dicatat; tidak ada nilai rahasia yang dicetak |

---

## Batasan yang diketahui

- **Rate limit default** per instance (memory) sampai `RATELIMIT_STORAGE_URI`
  diisi. Pada serverless ini berarti limit bukan jaminan global.
- **Tidak ada geo-IP / laporan negara**; kolom `country` disediakan tetapi tidak
  diisi.
- **Tidak ada registrasi publik, multi-tenant, tim, atau billing.** Satu admin.
- **Auto-deploy GitHub** menunggu otorisasi pemilik akun (lihat di atas).
- **Domain custom** menunggu domain yang benar-benar dimiliki.