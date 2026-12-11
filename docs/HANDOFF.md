# LINKORA — HANDOFF

Status per **12 Desember 2026, 00:30 WIB**. Baca ini dulu sebelum menyentuh kode; isinya
kondisi nyata (bukan rencana) + di mana riwayat kerjanya. Ringkas: **produksi live** di
`https://linkora-dzaky12.vercel.app` (DB Neon `up`, 3 tabel), `pytest` 260 lulus,
`ruff check` bersih, smoke test publik **54/54 lulus**.

---

## 1. Di mana riwayat lengkapnya

Sesi kerja panjang (427 pesan, 3 Des 2026) sudah diekspor ke markdown:

```
.hermes-context/linkora-main-session.md/local-cf3380711094517004f9f7ab0dfb69fe4df97453371a700b0181ca705dcdd50e-pahami-proyek-di-direktori-ini.md
```

Isi file itu: seluruh percakapan + tool call. **Spesifikasi awal dari user (32.098 karakter,
judul "LINKORA — FULL PROJECT CLEANUP, UI/UX REDESIGN, BUG FIXES & VERCEL PRODUCTION SETUP")
ada di dalamnya** — cari heading itu kalau butuh detail requirement desain/fitur.

Sesi aslinya juga masih hidup lagi (tidak lagi kena refusal kredensial):

```
hermes --resume local-cf3380711094517004f9f7ab0dfb69fe4df97453371a700b0181ca705dcdd50e
```

Sesi lanjutan (chat baru, 11 Des) yang sudah membaca handoff ini:
`local-8750ed9edf0b3ddaa566daf8794a3768cfb00778350121b93909171e9cce7b21`
— judul "Linkora — lanjut dari handoff", workspace `Linkora`.

Kalau butuh detail historis yang tidak ada di ringkasan ini, baca transcript di atas —
jangan tanya ulang ke user.

---

## 2. Identitas proyek

- **Linkora** = URL shortener single-admin. Alias custom **wajib** (tidak ada alias acak),
  click analytics, QR on-demand, masa berlaku link, dashboard admin.
- Repo: `https://github.com/dzakeee/Linkora` (branch `main`)
- Lokal: `D:/Apps & Tools/Dev/Linkora`
- **Produksi (live): `https://linkora-dzaky12.vercel.app`** — Vercel project `linkora`,
  region `sin1`, DB Neon PostgreSQL.
- Deploy lama: `https://linkora-ten-theta.vercel.app` — **sudah mati** (`DEPLOYMENT_NOT_FOUND`)
- Stack: Python 3.13, Flask 3 (app factory), SQLAlchemy 2 + Flask-Migrate/Alembic,
  PostgreSQL/Neon (lokal pakai SQLite `instance/linkora-dev.db`), Flask-WTF (CSRF),
  Flask-Limiter, psycopg 3, qrcode + Pillow, Jinja2 + CSS/JS vanilla, Chart.js lokal.
- Blueprint: `public` (paket `app/web`, sengaja bukan folder `public` — Vercel membuang folder
  bernama public), `auth` di `/auth`, `admin` di `/admin`. Catch-all `<alias>` didaftarkan
  **paling akhir** supaya tidak menimpa route lain.

---

## 3. Status terverifikasi (bukan asumsi)

| Item | Status |
|---|---|
| Test suite | **260 passed** — `pytest -q`, 60,8 detik (dijalankan 11 Des 21:55) |
| Commit terakhir | `3218456` "Archive the Render tooling, regroup scripts, and harden the backend" (3 Des 03:24) |
| Working tree | **38 modified (+3762 / −1696) + 1 deleted + 6 untracked = 45 entri — BELUM DI-COMMIT** |
| Deploy publik | `GET /` → **404 `DEPLOYMENT_NOT_FOUND`** (project Vercel-nya sudah tidak ada, bukan sekadar down) |

Untracked: `app/static/fonts/`, `app/static/img/og-card.svg`, `app/templates/_flashes.html`,
`app/templates/_icons.html`, `app/templates/layouts/`.

---

## 4. Isi working tree = kerjaan terakhir yang kepotong

Permintaan terakhir user: **"web nya dalam bahasa inggris aja"**. Yang sudah dikerjakan:

- Semua template diterjemahkan ke English (`<html lang="en">`), termasuk error pages
  (400/403/404/410/429/500/503/generic), terms, about, login, dashboard, forms.
- Template direstrukturisasi: `base.html` sekarang cuma kerangka dokumen (head/SEO/OG, skip
  link, toast outlet); shell dipindah ke `app/templates/layouts/public.html` dan
  `layouts/console.html`. Partial baru: `_icons.html`, `_flashes.html`. `_stat_card.html` dihapus.
- String Python yang tampil ke user (flash, validasi, pesan error) diterjemahkan; test yang
  meng-assert copy lama ikut disesuaikan (`tests/test_admin.py`, `test_auth.py`, `test_helpers.py`,
  `test_public.py`, `test_validators.py`).
- Design system: `app/static/css/linkora.css` (2.220 baris), font self-hosted
  (Newsreader + IBM Plex Sans/Mono, `app/static/fonts/`), `og-card.svg`, Chart.js + `linkora.js` dirapikan.

Saat itu `pytest` sudah hijau (260), lalu langkah berikutnya — **visual QA: restart server
lokal, login, ambil screenshot** — belum sempat jalan karena turn terputus. Jadi yang belum
adalah *verifikasi visual*, bukan perbaikan test.

---

## 5. Produksi: apa yang sudah jalan (verified 12 Des 2026)

Semua poin di bawah ini sudah dieksekusi dan diverifikasi, bukan rencana:

- **Commit** `4aebdb7` di `main` (parent `5c715f2` redesign UI). Push ke GitHub sukses.
- **Deploy** `vercel deploy --prod --yes` → `READY`, production URL
  `https://linkora-dzaky12.vercel.app`.
- **`/healthz` → 200** dengan `{"database":{"database":"up","tables":["clicks","links","settings"]}}`.
- **Halaman publik 200**: `/`, `/about`, `/terms`, `/auth/login`, `/robots.txt`, CSS, font.
  Alias tak dikenal → **404** halaman custom (bukan 500).
- **Smoke test publik 54/54 lulus** (`scripts/dev/smoke_test.py <url>`): login, create/edit,
  redirect, alias duplikat ditolak, alias reserved ditolak, expiry → 410, QR SVG, search/filter,
  CSRF aktif, halaman analytics, settings tidak membocorkan secret, logout mengunci dashboard.
- **DB Neon ter-migrasi**: alembic `c4fb82360606`, 1 link + 1 click (data dari smoke test).
- **Env produksi**: `BASE_URL` sudah diarahkan ke URL produksi yang baru (sebelumnya masih
  menunjuk domain lama yang mati → short link & QR akan salah domain).

### Tiga jebakan yang sudah kena dan cara menghindarinya

1. **Jangan taruh `[project]` di `pyproject.toml`.** Vercel memperlakukan file itu sebagai
   manifes dependensi lalu **melewati `requirements.txt`** → build "sukses" tapi runtime
   `ModuleNotFoundError: No module named 'flask'` (500 `FUNCTION_INVOCATION_FAILED`).
   Konfigurasi Ruff sekarang di `ruff.toml`; `requirements.txt` satu-satunya sumber instalasi.
2. **Deployment Protection level project.** Default `ssoProtection` =
   `all_except_custom_domains`; karena project ini belum punya custom domain, **semua** URL
   (termasuk production) membalas `302 Protected by Vercel Authentication`. Sudah diubah ke
   `deploymentType: "preview"` (production publik, preview tetap terkunci). Ubah lewat
   `PATCH /v9/projects/{id}` (`ssoProtection`) — CLI tidak punya flag-nya.
3. **`BASE_URL` ikut URL lama.** Ganti env setiap kali domain produksi berubah, kalau tidak
   short link, QR, dan OG metadata menunjuk host yang sudah mati.

### Sisa pekerjaan (opsional, tidak memblokir)

1. **Domain `linkora.com`** — belum pernah dipasang. Setelah dipasang: update `BASE_URL`,
   biarkan `ssoProtection` di `preview`, lalu jalankan smoke test ke domain final.
2. **Rate limit di serverless** masih `memory://` (counter per-instance, hanya deterrent).
   Set `RATELIMIT_STORAGE_URI=rediss://...` (Upstash) di env produksi kalau butuh proteksi
   brute-force yang sebenarnya.
3. **Visual QA ulang di HP asli** sudah dilakukan via screenshot 390×844 (overflow 0), tapi
   belum dicoba di perangkat fisik.

---

## 6. Perintah harian (shell = git-bash/MSYS, bukan PowerShell)

```bash
cd "D:/Apps & Tools/Dev/Linkora"

# test
.venv/Scripts/python.exe -m pytest -q

# server lokal (port 5000; pakai PORT=5001 kalau bentrok)
.venv/Scripts/python.exe run.py

# migrasi DB
.venv/Scripts/python.exe -m flask --app run.py db upgrade

# lint/format
.venv/Scripts/python.exe -m ruff check .
```

Env lokal dari `.env` (contoh lengkap di `.env.example`). DB dev: `instance/linkora-dev.db`.
Kredensial deploy: `.linkora-secrets` (jangan pernah di-commit; `.gitignore` sudah menutup `.env*`).

---

## 7. Aturan tetap dari user (jangan dilanggar)

- **Kerjakan, jangan bikin rencana.** User tidak mau checklist/rekomendasi — kode, test, deploy.
- Jangan bangun ulang backend; fondasi app factory/blueprint/service dipertahankan.
- Prioritas: **stability > correctness > maintainability > cosmetics**.
- Local-first; cloud sync/backup ditolak (kecuali DB produksi Neon untuk deploy).
- Desain: modern, minimalis, premium, editorial, hierarchy kuat. Hindari AI slop: dashboard
  penuh kartu, gradient/glassmorphism berlebihan, radius besar di semua elemen, ikon dekoratif.
- Bahasa: UI produk **English**; komunikasi dengan user **Bahasa Indonesia**.

---

## 8. Jebakan yang sudah kena (jangan diulang)

- **`config.yaml` harus tetap punya `model.api_key: ${HERMES_CUSTOM_API_PLAN_VIKEY_AI_API_KEY}`.**
  Kalau baris itu dihapus, semua chat Hermes yang lahir saat baris itu ada (termasuk sesi Linkora
  3 Des) langsung mati dengan `launch_credentials_unavailable[model.api_key]` — chat lama tidak
  akan pernah pindah key sendiri, dan `/retry` atau ganti model tidak menolong. Nilainya
  referensi env var, secret-nya tetap di `.env`.
- Folder template bernama `public` bikin Vercel membuangnya → pakai `app/web`.
- Catch-all alias harus didaftarkan terakhir, kalau tidak `/admin` dan `/static` ketimpa.
- Alur status link: tidak ada = 404, nonaktif/kedaluwarsa = 410, DB error = 503 (retryable), bukan 500.
- Repo: `archive/` menyimpan tooling Render yang sudah dipensiunkan — jangan dihidupkan lagi.