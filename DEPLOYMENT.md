# DEPLOYMENT.md — Linkora ke Render + Neon (Rp0)

Panduan operasional langkah demi langkah. Semua layanan di dokumen ini punya
**free tier permanen tanpa kartu kredit**.

> **PENTING:** Jangan pernah menempelkan password, connection string, atau
> `SECRET_KEY` ke dalam chat, issue, atau commit. Nilai rahasia hanya dimasukkan
> langsung ke dashboard Render.

---

## Ringkasan Alur

```mermaid
flowchart LR
    A[1. Neon\nbuat project gratis] --> B[2. Salin\nconnection string]
    B --> C[3. GitHub\npush source code]
    C --> D[4. Render\nNew Web Service]
    D --> E[5. Isi env vars\n+ DATABASE_URL]
    E --> F[6. Deploy\nbuild & start]
    F --> G[7. Set BASE_URL\nke URL publik]
    G --> H[8. Verifikasi\nsmoke test]
```

Perkiraan waktu: 15–25 menit. Tidak ada langkah berbayar.

---

## Prasyarat

| Kebutuhan | Cara memenuhi |
| --- | --- |
| Akun GitHub | <https://github.com/signup> (gratis) |
| Akun Neon | <https://neon.tech> — daftar dengan GitHub (gratis, tanpa kartu) |
| Akun Render | <https://render.com> — daftar dengan GitHub (gratis, tanpa kartu) |
| Python 3.11+ | <https://python.org> |
| Git | <https://git-scm.com> |

**Jika proses berhenti karena memerlukan login/OAuth:** selesaikan login
tersebut di browser, lalu lanjutkan ke langkah berikutnya. Tidak ada tool yang
dapat melakukan login atas nama Anda.

---

## Langkah 1 — Buat Database Neon

1. Buka <https://console.neon.tech> → **Sign up** dengan akun GitHub.
2. Klik **Create project** dan isi:

   | Field | Nilai yang disarankan |
   | --- | --- |
   | Project name | `linkora` |
   | Region | `AWS ap-southeast-1` (Singapore) — terdekat dari Indonesia |
   | PostgreSQL version | 16 (default) |

3. Setelah project dibuat, buka **Connection Details** (atau **Dashboard → Connect**).
4. Pilih **Branch:** `main`, **Database:** `neondb`, **Role:** default.
5. **Penting:** aktifkan toggle **Connection pooling**. Hostname akan berubah
   menjadi mengandung `-pooler`. Ini yang harus dipakai Linkora.
6. Salin connection string. Bentuknya:

   ```
   postgresql://neondb_owner:AbCdEf123456@ep-cool-name-123456-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require
   ```

   > Simpan di tempat aman untuk sementara (password manager). Jangan commit ke Git.

### Verifikasi koneksi (opsional, dari komputer sendiri)

```powershell
.\.venv\Scripts\python.exe -c "
import os
os.environ['DATABASE_URL'] = '<tempel-connection-string-di-sini-jangan-disimpan>'
from sqlalchemy import create_engine, text
from app.config import normalize_database_url
url = normalize_database_url(os.environ['DATABASE_URL'])
engine = create_engine(url, connect_args={'connect_timeout': 10})
print('driver:', url.split('://')[0])
with engine.connect() as c:
    print('server:', c.execute(text('SELECT version()')).scalar()[:60])
"
```

Output yang diharapkan: `driver: postgresql+psycopg` dan versi PostgreSQL.

### Batasan Neon Free

- 1 project, 10 branch, 0.5 GB storage.
- 191.9 jam compute/bulan; compute **di-suspend saat idle** (ini normal).
- Riwayat point-in-time restore 6 jam.
- Tidak ada auto-scale dan tidak ada biaya otomatis.

---

## Langkah 2 — Push ke GitHub

```powershell
cd "D:\Apps & Tools\Dev\Linkora"

# Pastikan .env tidak ikut ter-commit
git status --short | Select-String '\.env$'
# (tidak boleh ada output)

git init -b main
git add .
git commit -m "Linkora: URL shortener platform (Flask + Neon + Render)"
```

Buat repository baru di <https://github.com/new>:

- **Repository name:** `Linkora`
- **Visibility:** Public atau Private (keduanya gratis dan keduanya **bisa**
  di-deploy ke Render free tier)
- Jangan centang "Add a README" (repo sudah punya)

```powershell
git remote add origin https://github.com/<USERNAME>/Linkora.git
git push -u origin main
```

Jika diminta autentikasi, gunakan **Personal Access Token** (Settings →
Developer settings → Tokens (classic) → scope `repo`), bukan password akun.

---

## Langkah 3 — Deploy di Render

### Opsi A — Blueprint (disarankan)

Repo sudah menyertakan `render.yaml`, jadi Render dapat mengonfigurasi
segalanya otomatis.

1. Buka <https://dashboard.render.com> → **New** → **Blueprint**.
2. Hubungkan akun GitHub bila diminta, lalu pilih repository `Linkora`.
3. Render menampilkan service `linkora` dan meminta nilai untuk variabel yang
   ditandai `sync: false`. Isi:

   | Key | Nilai |
   | --- | --- |
   | `SECRET_KEY` | hasil `python scripts/generate_password_hash.py` (baris `SECRET_KEY=`) |
   | `DATABASE_URL` | connection string **pooled** dari Neon (langkah 1) |
   | `ADMIN_USERNAME` | username pilihan Anda, mis. `admin` |
   | `ADMIN_PASSWORD_HASH` | hasil `python scripts/generate_password_hash.py` (baris `ADMIN_PASSWORD_HASH=`) |
   | `BASE_URL` | biarkan **kosong** untuk sekarang |

4. Plan harus menunjukkan **Free**. Klik **Apply**.

### Opsi B — Web Service manual

1. <https://dashboard.render.com> → **New** → **Web Service** → pilih repo.
2. Isi konfigurasi:

   | Field | Nilai |
   | --- | --- |
   | Name | `linkora` |
   | Region | Singapore |
   | Branch | `main` |
   | Runtime | Python 3 |
   | **Instance Type** | **Free** |
   | Build Command | `pip install --upgrade pip && pip install -r requirements.txt` |
   | **Start Command** | `gunicorn run:app --workers 1 --threads 4 --timeout 60` |
   | Health Check Path | `/healthz` |

3. **Environment → Add Environment Variable**, tambahkan satu per satu:

   ```text
   PYTHON_VERSION            3.11.9
   APP_ENV                   production
   TZ                        Asia/Jakarta
   SKIP_DB_BOOTSTRAP         0
   PYTHONUNBUFFERED          1
   SECRET_KEY                <hasil generate>
   DATABASE_URL              <neon pooled connection string>
   ADMIN_USERNAME            admin
   ADMIN_PASSWORD_HASH       <hasil generate>
   BASE_URL                  (kosongkan dulu)
   ```

4. **Create Web Service**.

> **Jangan** memilih plan Starter/Standard, dan jangan menambahkan kartu
> pembayaran. Free tier cukup untuk Linkora.

### Membaca build log

Build pertama memakan 2–5 menit. Yang harus terlihat:

```
==> Running build command 'pip install --upgrade pip && pip install -r requirements.txt'
Successfully installed Flask-3.0.3 ... gunicorn-22.0.0 ... psycopg-3.2.3 ...
==> Build successful 🎉
==> Running 'gunicorn run:app ...'
[INFO] in bootstrap: Created missing tables: links, settings, clicks      <- jika DB baru
[INFO] in migration: Running upgrade  -> c4fb82360606, initial schema ...  <- jika DB baru
[INFO] in bootstrap: init-database alembic upgrade applied
==> Your service is live 🎉
```

Setelah deploy pertama, log berikutnya hanya akan berisi `init-database nothing
to do` — bukti bahwa migrasi tidak dijalankan ulang dan data tidak disentuh.

### Jika build gagal

| Gejala di log | Penyebab | Perbaikan |
| --- | --- | --- |
| `ModuleNotFoundError: No module named 'fcntl'` | Menjalankan `python run.py` alih-alih gunicorn | Pastikan Start Command = `gunicorn run:app ...` |
| `psycopg.OperationalError: connection ... timeout` | `DATABASE_URL` salah atau compute Neon suspended | Cek connection string; buka Neon console untuk membangunkan compute |
| `sslmode` / SSL required | Parameter query hilang | Salin ulang connection string lengkap dengan `?sslmode=require` |
| `relation "links" already exists` | Skema ada tapi `alembic_version` kosong | Sudah ditangani otomatis (Linkora mengadopsi skema dan stamping HEAD). Jika masih terjadi, set `SKIP_DB_BOOTSTRAP=1` sekali, lalu jalankan migrasi manual |
| `prepared statement ... does not exist` | Memakai endpoint pooler tanpa menonaktifkan prepared statements | Sudah ditangani otomatis. Pastikan `DATABASE_URL` mengandung `-pooler` agar terdeteksi |
| Build sukses tapi service tidak hidup | Health check gagal | Pastikan path health check `/healthz` (bukan `/`) |

Verifikasi cepat setelah perbaikan:

```powershell
curl https://<nama-service>.onrender.com/healthz
```

---

## Langkah 4 — Set `BASE_URL`

1. Salin URL publik dari Render, mis. `https://linkora-abcd.onrender.com`.
2. Render Dashboard → service → **Environment** → edit `BASE_URL` → simpan.
3. Render akan redeploy otomatis (± 1 menit).

Mengapa penting: `BASE_URL` menentukan isi short URL di dashboard dan payload
QR code. Tanpa itu Linkora menurunkannya dari header request, yang tetap benar
tetapi kurang eksplisit dan bisa keliru bila ada custom domain di depan proxy.

---

## Langkah 5 — Verifikasi

```powershell
$BASE = "https://linkora-abcd.onrender.com"

# 1. Health check
curl "$BASE/healthz"

# 2. Homepage
curl -I "$BASE/"

# 3. Dashboard harus meminta login
curl -I "$BASE/admin/"

# 4. Uji end-to-end lengkap (52 pemeriksaan)
python scripts/smoke_test.py $BASE admin "PasswordKamu"
```

Output akhir yang diharapkan:

```
PASSED: 52    FAILED: 0
```

### Checklist manual

- [ ] Homepage terbuka di browser (bukan hanya curl).
- [ ] Login admin berhasil di `/auth/login`.
- [ ] Dashboard menampilkan statistik dan grafik.
- [ ] Link baru dengan custom alias dapat dibuat.
- [ ] Alias duplikat ditolak dengan pesan jelas.
- [ ] Membuka short URL dari perangkat/jaringan lain berhasil redirect.
- [ ] Jumlah klik bertambah setelah mengunjungi short URL.
- [ ] QR code dapat diunduh (PNG) dan berisi URL publik.
- [ ] Link dengan kedaluwarsa kemarin menampilkan halaman 410.
- [ ] Edit mengubah tujuan redirect.
- [ ] Delete menghapus link dan riwayat kliknya.
- [ ] Restart service (Render → Manual Deploy → Restart) lalu pastikan data
      masih ada.
- [ ] Tidak ada error kritis di log Render.

---

## Update Aplikasi

```powershell
# 1. Test lokal dulu
.\.venv\Scripts\python.exe -m pytest -q

# 2. Push
git add -A
git commit -m "Deskripsi perubahan"
git push
```

Render mem-build ulang otomatis. Migrasi baru diterapkan saat startup.

### Menambah migrasi saat model berubah

```powershell
python -m flask --app run.py db migrate -m "tambah kolom X"
python -m flask --app run.py db upgrade
git add migrations/ app/models.py
git commit -m "Migrasi: tambah kolom X"
git push
```

---

## Rollback

1. **Kode:** Render Dashboard → **Events** → pilih deploy sebelumnya → **Rollback**.
2. **Database:** Alembic mendukung downgrade, tetapi untuk data produksi lebih
   aman restore dari Neon branching/point-in-time (6 jam terakhir pada free tier).

---

## Pemantauan Kuota

| Layanan | Halaman pemantauan |
| --- | --- |
| Neon | <https://console.neon.tech> → project → **Usage** |
| Render | Dashboard → service → **Metrics** |

Rekomendasi agar tetap dalam free tier:

- Pantau **compute hours** Neon. Suspended compute tidak menagih jam.
- Pantau **bandwidth** Render. Sebagian besar trafik Linkora hanya redirect
  302 (payload sangat kecil), jadi 100 GB/bulan sangat longgar.
- Jangan mengaktifkan fitur berbayar apa pun di kedua dashboard.
- Jika ingin menghangatkan service, gunakan UptimeRobot gratis dengan interval
  ≥ 10 menit, dan sadari bahwa ini memakan 750 jam layanan bulanan.

---

## Checklist Zero-Cost

- [ ] Render: plan **Free**, tanpa kartu pembayaran terpasang.
- [ ] Neon: project free tier, tanpa kartu pembayaran.
- [ ] GitHub: repo publik/privat gratis.
- [ ] Tidak ada domain berbayar — memakai subdomain `*.onrender.com`.
- [ ] Tidak ada layanan pihak ketiga berbayar (analytics, CDN, dsb.).
- [ ] Auto-upgrade / auto-scaling tidak diaktifkan.
