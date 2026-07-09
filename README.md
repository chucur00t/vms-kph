# 🏛️ TAPAK — Buku Tamu Digital KPH Sintang Timur

**Visitor Management System (VMS)** untuk Kantor UPT KPH Wilayah Sintang Timur — check-in tamu, notifikasi Telegram & WhatsApp, QR code, dashboard admin, dan ekspor data.

Dibangun dengan **FastAPI** (Python 3.12), **SQLite**, dan **vanilla JS frontend**.

---

## 🚀 Quick Start

### Prasyarat
- Python 3.12+
- Virtual environment (direkomendasikan)
- [WAHA WhatsApp Gateway](https://waha.devlike.pro/) (opsional, untuk notifikasi WA)

### Instalasi

```bash
# Clone atau masuk ke direktori project
cd /home/ubuntu/vms-kph

# Buat & aktifkan virtual environment
python3.12 -m venv .venv
source .venv/bin/activate

# Install dependensi
pip install -r requirements.txt

# Copy .env.example atau buat .env di root project
cp .env.example .env   # lalu sesuaikan nilai
```

### Konfigurasi Environment (`.env`)

Buat file `.env` di **root project** (`/home/ubuntu/vms-kph/.env`):

```bash
# Admin PIN untuk akses dashboard (default: 123456)
VMS_ADMIN_PIN=123456

# URL publik aplikasi (untuk QR code)
VMS_BASE_URL=https://tapak.web.id

# Telegram Bot — notifikasi check-in
TELEGRAM_BOT_TOKEN=123456:ABC...
TELEGRAM_CHAT_ID=123456789

# WhatsApp Gateway (WAHA) — notifikasi WA ke tamu
WAHA_URL=http://localhost:3000
WAHA_API_KEY=your-api-key
```

### Menjalankan Development

```bash
# Aktifkan venv
source .venv/bin/activate

# Jalankan server
uvicorn backend.main:app --host 0.0.0.0 --port 8002 --reload
```

Buka: `http://localhost:8002` — form tamu otomatis tampil.

---

## 📡 API Endpoints

### 🔓 Public (tanpa auth)

| Method | Path | Deskripsi |
|--------|------|-----------|
| `GET` | `/api/health` | Health check |
| `GET` | `/api/qr` | Generate QR code (PNG) |
| `GET` | `/qr-download` | Download QR code sebagai file |
| `GET` | `/api/categories` | Daftar kategori kunjungan |
| `GET` | `/api/visitor/today` | Jumlah tamu hari ini |
| `GET` | `/api/visitor/total` | Total semua tamu |
| `GET` | `/api/visitor/active` | Tamu 7 hari terakhir belum check-out |
| `POST` | `/api/visitor` | Submit check-in tamu (lihat body di bawah) |
| `PUT` | `/api/visitor/{id}/checkout` | Check-out tamu (perlu `nama` di body) |

**POST /api/visitor — Body:**
```json
{
  "nama": "John Doe",
  "institusi": "DLHK Kalbar",
  "kategori": "Koordinasi",
  "tujuan": "Rapat program kerja",
  "no_hp": "08123456789",
  "tanggal": "2026-07-09",
  "jam_masuk": "09:30"
}
```
`tanggal` dan `jam_masuk` opsional — default ke waktu sekarang.

### 🔒 Admin (perlu `X-Token` header)

Semua endpoint admin memerlukan header:
```
X-Token: <VMS_ADMIN_PIN>
```

| Method | Path | Deskripsi |
|--------|------|-----------|
| `GET` | `/api/admin/stats?range=daily` | Statistik kunjungan (`daily`/`weekly`/`monthly`) |
| `GET` | `/api/admin/chart?range=daily` | Data grafik batang |
| `GET` | `/api/admin/visitors` | List tamu (pagination: `?limit=100&offset=0`) |
| `GET` | `/api/admin/visitors?tanggal=2026-07-09` | Filter tamu per tanggal |
| `GET` | `/api/admin/export` | Export CSV semua data |
| `GET` | `/api/admin/categories` | List kategori (admin) |
| `POST` | `/api/admin/categories` | Tambah kategori `{"nama": "..."}` |
| `PUT` | `/api/admin/categories/{id}` | Edit kategori |
| `DELETE` | `/api/admin/categories/{id}` | Hapus kategori (ditolak jika dipakai) |
| `PUT` | `/api/admin/visitors/{id}` | Update data tamu |
| `DELETE` | `/api/admin/visitors/{id}` | Hapus data tamu |
| `POST` | `/api/admin/visitors/{id}/wa-send` | Kirim WA ke tamu `{"message": "..."}` |

### Rate Limiting

| Prefix | Limit |
|--------|-------|
| `/api/admin/` | 30 req/60s |
| `/api/visitor` | 30 req/60s |
| `/api/visitor/` | 30 req/60s |
| Default | 200 req/hari |

---

## 🗄️ Database

SQLite (`backend/vms.db`), auto-create saat startup.

**Tabel `visitors`:**
| Kolom | Tipe | Keterangan |
|-------|------|------------|
| id | INTEGER PK | Auto-increment |
| nama | TEXT | Nama tamu |
| institusi | TEXT | Asal institusi |
| tujuan | TEXT | Tujuan kunjungan |
| no_hp | TEXT | Nomor WhatsApp |
| tanggal | TEXT | YYYY-MM-DD |
| jam_masuk | TEXT | HH:MM |
| jam_keluar | TEXT | HH:MM (kosong = belum check-out) |
| kategori | TEXT | FK ke categories |
| created_at | TIMESTAMP | Auto |

**Tabel `categories`:**
Default: Koordinasi, Monitoring, Pelatihan, Audensi, Lainnya.

---

## 📦 Deployment (Production)

### Systemd Service

File unit: `/etc/systemd/system/vms.service`

```ini
[Unit]
Description=VMS KPH Sintang Timur — Visitor Management System
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/vms-kph
Environment="VMS_BASE_URL=https://tapak.web.id"
ExecStart=/home/ubuntu/vms-kph/.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8002
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now vms
sudo systemctl status vms
```

### Nginx Reverse Proxy

Aplikasi berjalan di `127.0.0.1:8002`. Nginx (dengan SSL) reverse-proxy ke port tersebut:

```nginx
server {
    server_name tapak.web.id;

    location / {
        proxy_pass http://127.0.0.1:8002;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### Backup Database

Cron job harian pukul 03:00 WIB — menyalin `vms.db` ke `/home/ubuntu/vms-kph/backups/` dengan rotasi 7 hari.

---

## 🔔 Notifikasi

### Telegram
Saat tamu check-in, bot Telegram mengirim notifikasi ke admin via `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`.

### WhatsApp (via WAHA Gateway)
- **Check-in**: tamu menerima konfirmasi WhatsApp otomatis
- **Check-out**: tamu menerima ucapan terima kasih
- **Manual**: admin bisa kirim pesan custom via `POST /api/admin/visitors/{id}/wa-send`

---

## 🏗️ Struktur Project

```
vms-kph/
├── backend/
│   ├── main.py          # FastAPI app — 20 endpoint
│   ├── database.py      # SQLite schema + init_db
│   ├── vms.db           # Database (gitignored)
│   ├── qr_output/       # QR code cache
│   └── requirements.txt # 21 dependensi pinned
├── frontend/
│   ├── index.html       # Halaman utama tamu (PWA-ready)
│   ├── admin.html       # Dashboard admin
│   ├── manifest.json    # PWA manifest
│   ├── favicon.ico
│   ├── icon-192.png
│   ├── icon-512.png
│   └── qr-code.png
├── .env                 # Environment variables (gitignored)
├── .gitignore
├── requirements.txt     # Root — identik dengan backend/
├── README.md            # Dokumentasi ini
└── gen_qr.py            # Script generate QR (standalone)
```

---

## 🔧 Maintenance

```bash
# Restart aplikasi
sudo systemctl restart vms

# Lihat log
sudo journalctl -u vms -f

# Backup manual
python3.12 /home/ubuntu/vms-kph/backup.sh

# Cek status cron backup
hermes cronjob list
```

---

## 📋 Dependensi (21 paket)

| Paket | Versi | Kegunaan |
|-------|-------|----------|
| fastapi | 0.137.1 | Web framework |
| uvicorn | 0.49.0 | ASGI server |
| pydantic | 2.13.4 | Validasi data |
| slowapi | 0.1.10 | Rate limiting |
| qrcode | 8.2 | Generate QR |
| pillow | 12.2.0 | Image processing |

Lihat `requirements.txt` untuk daftar lengkap dengan versi pinned.

---

## 🔐 Keamanan

- `.env` dan `vms.db` sudah di `.gitignore`
- Admin auth via `X-Token` header
- Rate limiting per IP (in-memory sliding window)
- Validasi input: maks 200 karakter, kategori harus terdaftar
- CORS: hanya `tapak.web.id`
- Backup database harian dengan rotasi 7 hari

---

**UPT KPH Wilayah Sintang Timur** — SK 968/MENLHK/2022
