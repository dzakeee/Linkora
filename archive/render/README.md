# Arsip: tooling deployment Render

**STATUS: TIDAK DIPAKAI.** Render adalah target deployment pertama Linkora. API
Render menolak pembuatan service dengan **HTTP 402 Payment Required** pada akun
ini, bahkan untuk service gratis, sehingga proyek dipindahkan ke **Vercel Hobby
+ Neon PostgreSQL**. Jalur deployment yang aktif ada di `DEPLOYMENT.md`.

Semua isi folder ini disimpan hanya sebagai referensi historis:

| File | Fungsi lama |
| --- | --- |
| `deploy_render.py` | Orkestrasi deploy penuh ke Render Free |
| `render_client.py` | Klien HTTP API Render + guard anti-plan-berbayar |
| `prepare_render_env.py` | Menghasilkan file env untuk diisi manual di dashboard |
| `probe_render_service_creation.py` | Probe diagnostik untuk reproduksi error 402 |
| `diagnose_render_account.py` | Memeriksa plan/koneksi akun Render |
| `render.yaml` | Render Blueprint (alternatif bila bersedia menambah metode bayar) |
| `tests/test_render_client.py` | Test bentuk payload API Render |

Folder ini **tidak** ikut dalam test suite aktif (`pytest.ini` menetapkan
`testpaths = tests`) dan tidak dijalankan CI. Untuk menjalankannya secara
eksplisit:

```bash
.venv/Scripts/python.exe -m pytest archive/render/tests -v
```

Bagian yang masih dipakai jalur Vercel (`build_env_vars`, `parse_database_url`)
sudah diekstrak ke `scripts/env_builder.py` dan diuji di
`tests/test_deployment.py`.
