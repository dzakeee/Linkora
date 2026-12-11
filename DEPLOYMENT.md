# DEPLOYMENT.md — Linkora ke Vercel Hobby + Neon (Rp0, tanpa kartu)

Panduan operasional langkah demi langkah. Kedua layanan punya **free tier
permanen tanpa kartu kredit**.

## Status per Desember 2026

| Hal | Keadaan |
| --- | --- |
| Hosting produksi | Vercel Hobby, project `dzaky12/linkora`, region `sin1` |
| URL produksi | <https://linkora-ten-theta.vercel.app> |
| Database | Neon PostgreSQL (pooled) |
| Auto-deploy GitHub | **Belum aktif** — integrasi Git Vercel belum punya akses ke repo. Lihat [GitHub → Vercel](#github--vercel-belum-terhubung) |
| Domain `linkora.com` | **Tidak bisa dipakai** — milik pihak lain. Lihat [Domain custom](#domain-custom-status) |
| Render | Arsip. Tooling di `archive/render/`, blueprint di `archive/render/render.yaml` |
| Script deploy | `scripts/deploy/deploy_vercel.py` (jalur lama `scripts/deploy_vercel.py` sudah dipindah) |

> Semua path script di dokumen ini sudah memakai struktur folder baru:
> `scripts/lib/`, `scripts/deploy/`, `scripts/db/`, `scripts/security/`, `scripts/dev/`.

> **PENTING:** Jangan menempelkan password, connection string, atau
> `SECRET_KEY` ke chat, issue, atau commit. Semua nilai rahasia Linkora
> ditulis ke file `.linkora-secrets` yang **gitignored**.

---

## Ringkasan Alur

```mermaid
flowchart LR
    A[1. Neon\nproject gratis] --> B[2. GitHub\npush source code]
    B --> C[3. .linkora-secrets\nisi kredensial]
    C --> D[4. Migrasi\nskema ke Neon]
    D --> E[5. Deploy\nscripts/deploy/deploy_vercel.py]
    E --> F[6. Verifikasi\n54 pemeriksaan]
```

Perkiraan waktu: 15–25 menit.

---

## Prasyarat

| Kebutuhan | Cara memenuhi |
| --- | --- |
| Akun GitHub | <https://github.com/signup> (gratis) |
| Akun Neon | <https://neon.tech> — daftar dengan GitHub (gratis, tanpa kartu) |
| Akun Vercel | <https://vercel.com/signup> — daftar dengan GitHub (**Hobby plan, tanpa kartu**) |
| Python 3.11+ | <https://python.org> |
| Git | <https://git-scm.com> |

**Jika proses berhenti karena memerlukan login/OAuth:** selesaikan login di
browser, lalu lanjutkan. Tidak ada tool yang dapat melakukan login atas nama
Anda.

---

## Langkah 1 — Buat Database Neon

1. Buka <https://console.neon.tech> → **Sign up** dengan GitHub.
2. **Create project**:

   | Field | Nilai |
   | --- | --- |
   | Project name | `linkora` |
   | Region | `AWS ap-southeast-1` (Singapore) |
   | PostgreSQL version | 16 atau lebih baru |

3. Buka **Connection Details**.
4. **Penting:** aktifkan toggle **Connection pooling**. Hostname akan berubah
   mengandung `-pooler` — inilah yang harus dipakai.
5. Salin connection string lengkap (termasuk `?sslmode=require`).
6. Simpan sementara di tempat aman; jangan commit ke Git.

Bentuk yang benar:

```
postgresql://neondb_owner:AbCdEf123456@ep-cool-name-123456-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require
```

### Batasan Neon Free

- 1 project, 10 branch, 0.5 GB storage.
- 191.9 jam compute/bulan; compute **di-suspend saat idle** (normal).
- Riwayat point-in-time restore 6 jam.
- Tidak ada auto-scale, tidak ada biaya otomatis.

---

## Langkah 2 — Push ke GitHub

```powershell
cd "D:\Apps & Tools\Dev\Linkora"

# Pastikan tidak ada file rahasia yang ikut
git status --short | Select-String '\.env$|linkora-secrets$|dashboard\.env$'
# (harus kosong)

git init -b main
git add .
git commit -m "Linkora: URL shortener platform"
git remote add origin https://github.com/<USERNAME>/Linkora.git
git push -u origin main
```

Untuk autentikasi gunakan **Personal Access Token** (scope `repo`), bukan
password akun.

---

## Langkah 3 — Isi Kredensial Lokal

File `.linkora-secrets` adalah sumber tunggal untuk seluruh kredensial
deployment. File ini **gitignored** dan tidak pernah dikirim ke jaringan
selain ke API penyedia layanan yang bersangkutan.

```powershell
Copy-Item .linkora-secrets.example .linkora-secrets

# Cara A: script interaktif (input tersembunyi, tidak dicetak)
.\.venv\Scripts\python.exe scripts\setup_secrets.py

# Cara B: edit .linkora-secrets langsung, lalu
.\.venv\Scripts\python.exe scripts\check_secrets.py
```

Isi yang dibutuhkan:

| Key | Nilai |
| --- | --- |
| `DATABASE_URL` | connection string **pooled** Neon (langkah 1) |
| `ADMIN_USERNAME` | username pilihan, mis. `admin` |
| `ADMIN_PASSWORD` | password login admin, **minimal 12 karakter** |
| `RENDER_API_KEY` | opsional (tidak dipakai di jalur Vercel) |
| `VERCEL_TOKEN` | opsional; jika kosong, gunakan `vercel login` |

`check_secrets.py` mencetak laporan **ter-redaksi** (hanya host database,
prefix key, dan panjang password) sehingga aman dilihat sekilas.

---

## Langkah 4 — Migrasi Skema ke Neon

Vercel bersifat serverless dan tidak menjalankan migrasi saat request (agar
setiap request cepat dan tidak ada race antar instance). Migrasi diterapkan
sekali dari mesin Anda:

```powershell
.\.venv\Scripts\python.exe scripts\migrate_remote.py
```

Output yang diharapkan:

```
  alembic head    : c4fb82360606
  current revision: None
  tables before   : (none)
Applying migrations...
  init-database alembic upgrade applied
  current revision: c4fb82360606
  tables after    : ['alembic_version', 'clicks', 'links', 'settings']
  links table rows: 0
```

Verifikasi kapan saja:

```powershell
.\.venv\Scripts\python.exe scripts\check_remote_db.py
```

---

## Langkah 5 — Deploy ke Vercel

### 5a. Autentikasi

```powershell
vercel login
```

Pilih **Continue with GitHub** → selesaikan di browser. Tim harus berada di
plan **Hobby** (gratis). Cek dengan:

```powershell
vercel teams ls
# kolom Plan harus "hobby"
```

Alternatif tanpa login CLI: buat token di
<https://vercel.com/account/tokens>, lalu tambahkan `VERCEL_TOKEN=...` di
`.linkora-secrets`.

### 5b. Deploy

```powershell
.\.venv\Scripts\python.exe scripts\deploy_vercel.py
```

Script melakukan:

1. Preflight: memastikan `.linkora-secrets` ada dan **gitignored**.
2. Autentikasi Vercel.
3. Migrasi Neon.
4. Link/create project `linkora`.
5. Push 9 environment variables (`SECRET_KEY` dan
   `ADMIN_PASSWORD_HASH` dibuat lokal; password mentah tidak diunggah).
6. Deploy ke production.
7. Set `BASE_URL` ke URL publik hasil deploy, lalu redeploy.
8. Verifikasi `/healthz`, homepage, dan aset statis dari internet.

### 5c. Konfigurasi yang dipakai

`vercel.json` (bentuk `services` yang diwajibkan Vercel CLI 68):

```json
{
  "regions": ["sin1"],
  "services": { "linkora": { "root": ".", "entrypoint": "wsgi:app" } },
  "rewrites": [{ "source": "/(.*)", "destination": { "service": "linkora" } }]
}
```

| Setelan | Nilai |
| --- | --- |
| Entry point | `wsgi.py` → `app` (WSGI callable) |
| Runtime | Python 3.13 (dari `.python-version`) |
| Region | `sin1` (Singapore, dekat Neon) |
| Static | Dilayani Flask dari `app/static` |

> **Catatan penting:** `TZ` tidak dapat diatur di Vercel (nama direservasi
> platform). Aplikasi sudah memakai `Asia/Jakarta` sebagai default.

---

## Verifikasi (Self-Check Wajib)

Setelah deploy sukses — pastikan **tidak** melaporkan sukses sebelum ini lulus:

```powershell
# 54 pemeriksaan end-to-end terhadap URL publik
.\.venv\Scripts\python.exe scripts\smoke_test.py https://<project>.vercel.app

# Status runtime
.\.venv\Scripts\python.exe scripts\show_vercel_logs.py

# Skema & jumlah baris di Neon
.\.venv\Scripts\python.exe scripts\check_remote_db.py
```

Output akhir yang diharapkan:

```
PASSED: 54    FAILED: 0
```

### Checklist manual

- [ ] Homepage terbuka di browser internet (bukan localhost).
- [ ] Login admin berhasil.
- [ ] Dashboard menampilkan statistik dan grafik.
- [ ] Link baru dengan custom alias dapat dibuat.
- [ ] Alias duplikat dan alias reserved ditolak.
- [ ] Membuka short URL dari perangkat lain berhasil redirect.
- [ ] Jumlah klik bertambah setelah kunjungan.
- [ ] QR code dapat diunduh dan berisi URL publik.
- [ ] Link kedaluwarsa menampilkan halaman 410.
- [ ] Edit mengubah tujuan redirect; delete menghapus riwayat klik.
- [ ] **Redeploy → data tetap ada** (dijalankan otomatis oleh smoke test).
- [ ] Tidak ada error kritis di log Vercel.

---

## Update Aplikasi

```powershell
# 1. Uji lokal
.\.venv\Scripts\python.exe -m pytest -q

# 2. Deploy
.\.venv\Scripts\python.exe scripts\deploy_vercel.py --skip-migrate
```

Jika model database berubah:

```powershell
python -m flask --app run.py db migrate -m "deskripsi perubahan"
.\.venv\Scripts\python.exe scripts\migrate_remote.py
git add migrations/
git commit -m "Migrasi: deskripsi perubahan"
git push
.\.venv\Scripts\python.exe scripts\deploy_vercel.py --skip-migrate
```

Opsional: hubungkan repo agar setiap push otomatis deploy.

```powershell
vercel git connect --project linkora
```

---

## Troubleshooting

| Gejala | Penyebab | Perbaikan |
| --- | --- | --- |
| `ModuleNotFoundError: No module named 'app.public'` | Vercel membuang direktori bernama `public/` dari bundle fungsi | Paket sudah dinamai `app/web`; **jangan** mengembalikannya ke `public` |
| Build gagal: `requires-python = "==3.14.*"` | Sisa `pyproject.toml` dari `vercel build` lokal (dibuat dari interpreter mesin lokal) | Hapus `pyproject.toml`; sudah masuk `.gitignore` |
| `psycopg-binary ... has no wheels with a matching Python version tag` | Interpreter di luar 3.8–3.13 | Pastikan `.python-version` berisi `3.13` |
| `The name of your Environment Variable is reserved` | `TZ` direservasi Vercel | Jangan set `TZ`; aplikasi default `Asia/Jakarta` |
| `A variable with the name X already exists` | `vercel env rm` gagal karena beda sintaks CLI | Hapus dengan `vercel env rm X --environment production --confirm-name X` |
| `/healthz` mengembalikan 503/500 | Compute Neon suspended atau `DATABASE_URL` salah | Buka Neon console untuk membangunkan compute; jalankan `check_remote_db.py` |
| Halaman 404 kosong tanpa HTML | Klien mengirim `Accept: */*` dan aplikasi mengira minta JSON | Sudah diperbaiki: perbandingan Accept bersifat strict |
| Login POST → HTTP 400 (CSRF) | HTTPS POST tanpa header `Referer` (Flask-WTF SSL-strict) | Normal untuk browser; saat script, kirim `Referer` |
| Data hilang setelah deploy | Ada kode yang menulis ke filesystem fungsi | Semua state ada di Neon; filesystem Vercel bersifat sementara |

### Diagnostik tersedia

```powershell
.\.venv\Scripts\python.exe scripts\show_vercel_logs.py        # log runtime terbaca
.\.venv\Scripts\python.exe scripts\diagnose_login.py https://host admin <pw>
.\.venv\Scripts\python.exe scripts\check_remote_db.py         # skema Neon
.\.venv\Scripts\python.exe scripts\verify_vercel_build.py     # konfigurasi offline
```

---

## Pemantauan Kuota

| Layanan | Halaman |
| --- | --- |
| Vercel | <https://vercel.com/dashboard> → **Usage** |
| Neon | <https://console.neon.tech> → project → **Usage** |

Rekomendasi agar tetap gratis:

- Pantau **Active CPU** Vercel (4 jam/bulan). Redirect 302 sangat ringan.
- Pantau **compute hours** Neon; compute yang suspended tidak menagih jam.
- Jangan mengaktifkan add-on berbayar di kedua dashboard.
- Tidak ada metode pembayaran terpasang → tidak ada tagihan otomatis.

---

## Checklist Zero-Cost

- [ ] Vercel: plan **Hobby**, tanpa kartu pembayaran.
- [ ] Neon: free tier, tanpa kartu pembayaran.
- [ ] GitHub: repo gratis.
- [ ] Tidak ada domain berbayar — memakai `*.vercel.app`.
- [ ] Tidak ada layanan pihak ketiga berbayar.
- [ ] Auto-upgrade / add-on berbayar tidak diaktifkan.

---

## Catatan Riwayat: Mengapa Bukan Render atau Fly.io

Sempat dicoba sebelum Vercel, keduanya gagal memenuhi syarat "Rp0 tanpa kartu":

**Render** — API-nya menolak pembuatan service dengan `HTTP 402 Payment
Required`, bahkan untuk **static site gratis**. Dibuktikan dengan empat probe
(web service gratis dengan payload lengkap, payload legacy, static site gratis,
dan kontrol plan berbayar) — semuanya 402, sementara `GET /users` dan
`GET /owners` sukses. Ini gate level akun. Diagnostiknya ada di
`archive/render/diagnose_render_account.py` dan `archive/render/probe_render_service_creation.py`.

**Fly.io** — dokumentasi resminya menyatakan free plan **memerlukan kartu**:
tanpa kartu hanya mendapat kredit $1 yang **kedaluwarsa dalam 7 hari**; $5/bulan
hanya diberikan setelah menambahkan kartu. Melanggar syarat tanpa payment
method.

**Vercel Hobby** — dipilih karena bebas kartu dan cukup besar: 1 juta function
invocations, 4 CPU-jam, 360 GB-jam memory, dan 100 GB transfer per bulan.

Tiga bug nyata ditemukan dan diperbaiki selama proses ini (semuanya
terdokumentasi di riwayat commit):

1. `.gitignore` memuat pola `public/` yang membuat Vercel CLI meng-exclude
   `app/public/` dari upload.
2. Vercel bundler membuang direktori bernama `public/` dari bundle fungsi →
   paket dinamai ulang menjadi `app/web`.
3. `wants_json()` memakai perbandingan Accept yang tidak strict, sehingga
   `Accept: */*` membuat halaman 404 kustom tidak tampil.

---

## GitHub → Vercel (belum terhubung)

Project Vercel melaporkan `Git Repository: Not connected`. `vercel git connect`
menolak dengan:

```
You need admin or write access to the repository "Linkora" to link it. (400)
```

Akun Vercel yang login (`dzakyalbartss-8967`, tim `dzaky12`) tidak punya akses
ke repo `dzakeee/Linkora`. Langkah yang hanya bisa dilakukan pemilik akun:

1. Buka <https://vercel.com/dzaky12/linkora/settings/git> → **Connect Git
   Repository**.
2. Pilih akun/organisasi GitHub yang memiliki `dzakeee/Linkora`, izinkan
   *Vercel GitHub App* untuk repo tersebut (atau tambahkan akun Vercel sebagai
   collaborator repo).
3. Set **Production Branch** = `main`; biarkan *automatic deployments* aktif.
4. Push satu commit ke `main` dan pastikan deployment baru muncul tanpa CLI.

Sampai langkah itu selesai, deploy produksi memakai CLI:

```bash
vercel deploy --prod --yes
```

---

## Domain custom (status)

`linkora.com` **tidak dimiliki akun ini** dan tidak dapat diverifikasi:

| Pemeriksaan | Hasil |
| --- | --- |
| RDAP Verisign | terdaftar 2019-02-20, expire 2029-02-20, registrar GMO Internet / Onamae.com |
| Nameserver | `01.dnsv.jp` … `04.dnsv.jp` (ValueDomain) |
| Isi domain | `https://www.linkora.com/` menyajikan situs Next.js aktif |
| `vercel domains ls` | 0 domain di tim `dzaky12` |
| `vercel domains inspect linkora.com` | "You don't have access to the domain" |

Karena record verifikasi (`TXT _vercel.linkora.com`) hanya bisa ditulis oleh
pemilik DNS, langkah ini berhenti di sini secara eksternal. **Jangan** mencoba
memindahkan nameserver atau menambah record ke domain orang lain.

### Memasang domain lain nanti (tanpa ubah kode)

1. Beli/pilih domain yang benar-benar dimiliki, tambahkan di Vercel → ikuti
   record DNS yang diminta Vercel.
2. Set environment variable `BASE_URL=https://domain-kamu` (Production).
3. Redeploy: `vercel deploy --prod --yes`.
4. Verifikasi: `python scripts/dev/smoke_test.py https://domain-kamu`.

Short link, QR, canonical, dan metadata Open Graph mengikuti `BASE_URL`.
Cookie sesi tidak mematok `Domain`, jadi berjalan di domain mana pun.

---

## Rate limiting di produksi

Default `memory://` hanya menghitung per instance. Untuk counter bersama:

```bash
# Upstash Redis contoh; token disimpan di .linkora-secrets, bukan di shell history
RATELIMIT_STORAGE_URI=rediss://default:TOKEN@region.upstash.io:6379
```

Tambahkan sebagai environment variable Vercel (Production). Jika URI tidak valid
atau driver `redis` tidak ada, aplikasi tetap boot, jatuh ke memory, dan menulis
error yang meredaksi kredensial ke log.
