"""
VMS KPH Sintang Timur — FastAPI Backend
Visitor Management System with QR Code
"""
from fastapi import FastAPI, HTTPException, Query, Header, Request, Body
from fastapi.responses import Response, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime, timedelta

# ── Database backend: MySQL (1Panel) with SQLite fallback ─────────────
# pymysql must be installed. If unavailable, fall back to sqlite3.
# GUARD (2026-10-24): TESTING=1 / VMS_DB_BACKEND=sqlite WAJIB SQLite — pytest pernah
# menulis 12 baris uji ke MySQL PRODUKSI karena backend dipilih tanpa melihat flag ini.
import os as _os
try:
    if _os.environ.get("TESTING") == "1" or _os.environ.get("VMS_DB_BACKEND", "").lower() == "sqlite":
        raise ImportError("mode test/sqlite — MySQL produksi tidak boleh dipakai")
    import pymysql  # noqa: F401
    from database_mysql import get_db, init_db
    print("VMS: Using MySQL backend")
except Exception:
    from database import get_db, init_db
    print("VMS: Using SQLite backend")

import qrcode
import io
import os
import csv
import logging
from pathlib import Path
import urllib.request
import urllib.parse
import threading
import sqlite3
import pymysql
import json
import secrets
from collections import defaultdict, deque
import time
from contextlib import asynccontextmanager

# ── Logging ──────────────────────────────────────────────────
logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("vms")

# Load .env file manually
_env_path = Path(__file__).resolve().parent.parent / ".env"
if _env_path.exists():
    for line in _env_path.read_text().strip().split("\n"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, val = line.split("=", 1)
            os.environ[key.strip()] = val.strip()  # always take latest .env value

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle: init_db saat service naik (pengganti on_event, non-deprecated)."""
    init_db()
    logger.info("VMS started — database ready")
    yield
    logger.info("VMS stopped")


app = FastAPI(title="VMS KPH Sintang Timur", version="1.1.0", lifespan=lifespan)

# ── Rate Limiter (in-memory sliding window) ──────────────────
_ratelimit_store: dict[str, list[float]] = defaultdict(list)
_ratelimit_counter = 0
# FIX 2026-10-24 (audit): versi lama (1) satu bucket per IP utk SEMUA endpoint, (2) prefix
# "/api/visitor" menelan "/api/visitor/" (aturan checkout tak pernah dipakai), (3) default
# 200/HARI, dan (4) uvicorn tanpa --proxy-headers → semua user = 127.0.0.1 = satu bucket global.
# Akibat: 9 Okt 34/63 checkout ditolak 429. Kini: aturan (method, prefix) PALING SPESIFIK dulu,
# bucket per (IP, aturan); IP asli via uvicorn --proxy-headers --forwarded-allow-ips 127.0.0.1.
RATE_LIMITS = [
    # (method|None, prefix, max_req, window_s, nama_bucket)
    ("POST", "/api/admin/login", 10, 60, "admin-login"),   # anti brute-force PIN
    ("POST", "/api/visitor", 20, 60, "checkin"),            # check-in tamu (exact path, lihat _match_rule)
    (None, "/api/visitor/", 120, 60, "visitor-ops"),        # checkout + active + total + today
    (None, "/api/admin/", 180, 60, "admin"),                 # dashboard admin (polling beberapa endpoint)
]
RATE_DEFAULT = (120, 60, "default")


def _match_rule(method: str, path: str):
    for m, prefix, max_req, window, name in RATE_LIMITS:
        if m and m != method:
            continue
        if name == "checkin":
            if path.rstrip("/") == "/api/visitor":
                return max_req, window, name
            continue
        if path.startswith(prefix):
            return max_req, window, name
    return RATE_DEFAULT

@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    # Skip rate limiting during tests
    if os.environ.get("TESTING") == "1":
        return await call_next(request)
    
    client_ip = request.client.host if request.client else "unknown"
    path = request.url.path
    
    # Find matching rate limit (paling spesifik; bucket per IP + aturan)
    max_req, window, rule = _match_rule(request.method, path)

    now = time.time()
    bucket = _ratelimit_store[f"{client_ip}|{rule}"]
    # Prune old entries
    cutoff = now - window
    while bucket and bucket[0] < cutoff:
        bucket.pop(0)
    
    if len(bucket) >= max_req:
        remaining = int(bucket[0] + window - now) if bucket else window
        from fastapi.responses import JSONResponse
        return JSONResponse(
            status_code=429,
            content={"detail": f"Rate limit: {max_req} req/{window}s. Coba lagi {remaining}s"},
            headers={"Retry-After": str(max(remaining, 1))},
        )
    
    bucket.append(now)
    response = await call_next(request)

    # Periodic cleanup: every 500 requests, purge empty IP buckets
    global _ratelimit_counter
    _ratelimit_counter += 1
    if _ratelimit_counter % 500 == 0:
        empty = [k for k, v in _ratelimit_store.items() if not v]
        for k in empty:
            del _ratelimit_store[k]
        if empty:
            logger.debug(f"Rate limit cleanup: removed {len(empty)} stale IPs")

    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://tapak.web.id", "https://www.tapak.web.id"],
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)

QR_DIR = os.path.join(os.path.dirname(__file__), "qr_output")
os.makedirs(QR_DIR, exist_ok=True)

# ── Admin auth: PIN hanya untuk login → session token acak ──
# Hardening 2026-08-02: PIN statis tidak lagi diterima sebagai x-token.
ADMIN_TOKEN = os.getenv("VMS_ADMIN_PIN", "123456")

SESSION_TTL_SECONDS = 12 * 3600  # 12 jam
_admin_sessions: dict[str, float] = {}  # token -> expiry timestamp
# Kunci global login (2026-10-24): >= LOGIN_FAIL_MAX PIN salah dlm LOGIN_FAIL_WINDOW detik → 429
LOGIN_FAIL_MAX = int(os.getenv("VMS_LOGIN_FAIL_MAX", "20"))
LOGIN_FAIL_WINDOW = 15 * 60
_login_failures: deque[float] = deque()


def _issue_session() -> str:
    token = secrets.token_urlsafe(32)
    _admin_sessions[token] = time.time() + SESSION_TTL_SECONDS
    return token


def _session_valid(token: str) -> bool:
    if not token:
        return False
    exp = _admin_sessions.get(token)
    if exp is None:
        return False
    if time.time() > exp:
        _admin_sessions.pop(token, None)
        return False
    return True


# ── Health ──────────────────────────────────────────────────
@app.get("/api/health")
def health():
    return {"status": "ok", "app": "VMS KPH Sintang Timur"}


# ── Telegram Notification ─────────────────────────────────────
def _telegram_notify(nama, institusi, kategori, tujuan, jam):
    """Send notification to admin Telegram (non-blocking, retry once)."""
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_token or not chat_id:
        logger.info("Telegram not configured — skipping notification")
        return

    # Escape Markdown special chars
    def _esc(s):
        for ch in "_*[]()~`>#+-=|{}.!":
            s = s.replace(ch, f"\\{ch}")
        return s

    text = (
        f"🏛️ *TAPAK — Tamu Baru*\n\n"
        f"👤 *{_esc(nama)}*\n"
        f"🏢 {_esc(institusi)}\n"
        f"📂 {_esc(kategori)}\n"
        f"📝 {_esc(tujuan)}\n"
        f"🕐 Masuk: {jam}"
    )

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown"
    }).encode()

    # Retry once on failure
    for attempt in range(2):
        try:
            urllib.request.urlopen(url, data=payload, timeout=5)
            logger.info(f"Telegram notified: {nama} — {institusi}")
            return
        except Exception as e:
            if attempt == 0:
                time.sleep(1)  # brief delay before retry
            else:
                logger.warning(f"Telegram notify failed after retry: {e}")


def _wa_enabled() -> bool:
    """Gateway WA aktif hanya jika WA_ENABLED != 0 DAN punya API key."""
    return os.getenv("WA_ENABLED", "1") != "0" and bool(os.getenv("WAHA_API_KEY", "").strip())


def _wa_send(no_hp: str, message: str) -> bool:
    """Send WhatsApp message via WAHA Gateway.
    Returns True if sent successfully, False otherwise."""
    if not _wa_enabled():
        logger.info("WhatsApp gateway nonaktif (WA_ENABLED=0 / tanpa API key) — skip")
        return False
    waha_url = os.getenv("WAHA_URL", "http://localhost:3000").rstrip("/")
    waha_key = os.getenv("WAHA_API_KEY", "").strip()
    if not no_hp:
        logger.info("No phone number — skipping WA notification")
        return False

    # Format phone: remove leading 0/+62 and normalize to 62xxx@c.us
    def _fmt(ph):
        ph = ph.strip().replace(" ", "").replace("-", "").replace("+", "")
        # Remove WhatsApp formatting characters
        for ch in "()-":
            ph = ph.replace(ch, "")
        if ph.startswith("62"):
            return f"{ph}@c.us"
        elif ph.startswith("0"):
            return f"62{ph[1:]}@c.us"
        elif ph.startswith("8") and len(ph) >= 10:
            return f"62{ph}@c.us"
        return f"{ph}@c.us"

    chat_id = _fmt(no_hp)
    url = f"{waha_url}/api/sendText"
    headers = {
        "X-Api-Key": waha_key,
        "Content-Type": "application/json",
    }
    payload = json.dumps({
        "session": "default",
        "chatId": chat_id,
        "text": message,
    }).encode("utf-8")

    for attempt in range(2):
        try:
            req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
            resp = urllib.request.urlopen(req, timeout=5)
            if resp.status == 200 or resp.status == 201:
                logger.info(f"WA sent to {no_hp}")
                return True
        except Exception as e:
            if attempt == 0:
                time.sleep(1)
            else:
                logger.warning(f"WA send failed after retry to {no_hp}: {e}")
    return False


def _wa_notify_checkin(nama: str, institusi: str, kategori: str, tujuan: str, jam_masuk: str, no_hp: str):
    """Send WhatsApp check-in confirmation to visitor."""
    if not no_hp:
        return

    msg = (
        f"Halo {nama}! 👋\n\n"
        f"Terima kasih sudah berkunjung ke Kantor UPT. KPH Wilayah Sintang Timur.\n\n"
        f"📋 *Detail Kunjungan*\n"
        f"🏢 {institusi}\n"
        f"📂 {kategori}\n"
        f"📝 {tujuan}\n"
        f"🕐 Jam Masuk: {jam_masuk}\n\n"
        f"Silakan menunggu di ruang tamu. Kami siap melayani Anda.\n\n"
        f"📞 *Kontak Kami*\n"
        f"☎️ Telepon: 08219856309\n"
        f"📧 Email: kphsintangtimur-dlhk@kalbarprov.go.id\n"
        f"📍 Alamat: Jl. MT. Haryono KM 5, Kapuas Kanan Hulu, Kec. Sintang, Kab. Sintang, Kalimantan Barat 78616\n\n"
        f"🤖 _Pesan ini dikirim otomatis oleh Rimba Bot. Mohon tidak membalas pesan ini._\n"
        f"_Rimba — UPT. KPH Wilayah Sintang Timur_"
    )
    _wa_send(no_hp, msg)


def _wa_notify_checkout(nama: str, jam_masuk: str, jam_keluar: str, no_hp: str):
    """Send WhatsApp thank-you message after check-out."""
    if not no_hp:
        return

    msg = (
        f"Halo {nama}! 🙏\n\n"
        f"Terima kasih atas kunjungan Anda ke Kantor UPT. KPH Wilayah Sintang Timur.\n\n"
        f"🕐 Masuk: {jam_masuk}\n"
        f"🕑 Keluar: {jam_keluar}\n\n"
        f"Semoga pertemuan kita bermanfaat. Sampai jumpa kembali!\n\n"
        f"📞 *Kontak Kami*\n"
        f"☎️ Telepon: 08219856309\n"
        f"📧 Email: kphsintangtimur-dlhk@kalbarprov.go.id\n"
        f"📍 Alamat: Jl. MT. Haryono KM 5, Kapuas Kanan Hulu, Kec. Sintang, Kab. Sintang, Kalimantan Barat 78616\n\n"
        f"🤖 _Pesan ini dikirim otomatis oleh Rimba Bot. Mohon tidak membalas pesan ini._\n"
        f"_Rimba — UPT. KPH Wilayah Sintang Timur_"
    )
    _wa_send(no_hp, msg)


# ── Visitor (public) ────────────────────────────────────────
@app.post("/api/visitor")
def submit_visitor(data: dict):
    required = ["nama", "institusi", "tujuan"]
    for field in required:
        val = data.get(field, "").strip()
        if not val:
            raise HTTPException(400, f"Field '{field}' wajib diisi")
        if len(val) > 200:
            raise HTTPException(400, f"Field '{field}' maksimal 200 karakter")

    kategori = data.get("kategori", "").strip()
    if not kategori:
        raise HTTPException(400, "Kategori kunjungan wajib dipilih")

    # Validasi kategori terdaftar di database
    conn = get_db()
    exists = conn.execute("SELECT COUNT(*) FROM categories WHERE nama = ?", [kategori]).fetchone()[0]
    if exists == 0:
        conn.close()
        raise HTTPException(400, f"Kategori '{kategori}' tidak valid")

    now = datetime.now()
    tanggal = data.get("tanggal", now.strftime("%Y-%m-%d"))
    jam_masuk = data.get("jam_masuk", now.strftime("%H:%M"))

    # Validasi: tolak tanggal > H+1 (toleransi timezone)
    try:
        tgl = datetime.strptime(tanggal, "%Y-%m-%d")
        max_date = now + timedelta(days=1)
        if tgl.date() > max_date.date():
            raise HTTPException(400, "Tanggal tidak boleh lebih dari besok")
    except ValueError:
        raise HTTPException(400, "Format tanggal tidak valid (YYYY-MM-DD)")

    # Deteksi duplikasi: nama + institusi + tanggal yang sama
    dup_count = conn.execute(
        "SELECT COUNT(*) FROM visitors WHERE nama = ? AND institusi = ? AND tanggal = ?",
        [data["nama"].strip(), data["institusi"].strip(), tanggal]
    ).fetchone()[0]

    cur = conn.execute(
        """INSERT INTO visitors (nama, institusi, tujuan, no_hp, tanggal, jam_masuk, kategori)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [
            data["nama"].strip(),
            data["institusi"].strip(),
            data["tujuan"].strip(),
            data.get("no_hp", "").strip(),
            tanggal,
            jam_masuk,
            kategori,
        ],
    )
    # Portabel SQLite & MySQL (last_insert_rowid() hanya ada di SQLite → 500 sejak migrasi MySQL 2026-10-04)
    visitor_id = cur.lastrowid
    conn.commit()
    conn.close()

    # Kirim notif Telegram (async, non-blocking)
    threading.Thread(
        target=_telegram_notify,
        args=(data["nama"].strip(), data["institusi"].strip(), data.get("kategori", "Lainnya"), data["tujuan"].strip(), jam_masuk),
        daemon=True
    ).start()

    # Kirim WA konfirmasi ke tamu (async, non-blocking)
    no_hp = data.get("no_hp", "").strip()
    if no_hp:
        threading.Thread(
            target=_wa_notify_checkin,
            args=(data["nama"].strip(), data["institusi"].strip(), kategori, data["tujuan"].strip(), jam_masuk, no_hp),
            daemon=True
        ).start()

    return {
        "status": "success",
        "message": "Terima kasih! Data kunjungan Anda telah tercatat." + (" (kunjungan ke-" + str(dup_count + 1) + " hari ini)" if dup_count > 0 else ""),
        "id": visitor_id,
        "duplicate": dup_count > 0,
    }


@app.get("/api/visitor/today")
def visitor_today():
    today = datetime.now().strftime("%Y-%m-%d")
    conn = get_db()
    count = conn.execute(
        "SELECT COUNT(*) FROM visitors WHERE tanggal = ?", [today]
    ).fetchone()[0]
    conn.close()
    return {"tanggal": today, "total": count}


@app.get("/api/visitor/total")
def visitor_total():
    """Public — total semua kunjungan (tanpa auth)"""
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) FROM visitors").fetchone()[0]
    conn.close()
    return {"total": total}


@app.get("/api/visitor/active")
def visitor_active():
    """Tamu 7 hari terakhir yang belum check-out — untuk daftar check-out"""
    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    conn = get_db()
    rows = conn.execute(
        "SELECT id, nama, institusi, tanggal, jam_masuk FROM visitors WHERE tanggal >= ? AND (jam_keluar = '' OR jam_keluar IS NULL) ORDER BY tanggal DESC, jam_masuk DESC",
        [cutoff],
    ).fetchall()
    conn.close()
    # Privasi (ASVS V8 / UU PDP, 2026-10-24): endpoint publik → nama disamarkan
    # ("Suwarno Adi" → "Suw*** A***"); instansi tetap tampil agar tamu mengenali dirinya.
    def _mask(n: str) -> str:
        return " ".join((w[:3] if len(w) > 3 else w[:1]) + "***" for w in (n or "").split())
    return {"data": [{**dict(r), "nama": _mask(r["nama"])} for r in rows]}


@app.put("/api/visitor/{visitor_id}/checkout")
def visitor_checkout(visitor_id: int, data: dict = Body(None)):
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    jam_keluar = now.strftime("%H:%M")
    cutoff = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    conn = get_db()

    # Verifikasi nama wajib (cegah checkout oleh orang lain)
    nama = (data or {}).get("nama", "").strip()
    if not nama:
        conn.close()
        raise HTTPException(400, "Nama wajib diisi untuk check-out")

    # Ambil data visitor SEBELUM update (butuh no_hp, jam_masuk untuk notifikasi)
    row = conn.execute(
        "SELECT no_hp, jam_masuk FROM visitors WHERE id = ? AND tanggal >= ? AND (jam_keluar = '' OR jam_keluar IS NULL) AND nama = ?",
        [visitor_id, cutoff, nama],
    ).fetchone()

    if not row:
        conn.close()
        raise HTTPException(404, "Data tidak ditemukan, lebih dari 7 hari, atau sudah check-out")

    jam_masuk = row["jam_masuk"] or "?"
    no_hp = row["no_hp"] or ""

    # Eksekusi update
    conn.execute(
        "UPDATE visitors SET jam_keluar = ? WHERE id = ? AND tanggal >= ? AND (jam_keluar = '' OR jam_keluar IS NULL) AND nama = ?",
        [jam_keluar, visitor_id, cutoff, nama],
    )
    conn.commit()
    conn.close()

    # Kirim WA ucapan terima kasih (async, non-blocking)
    if no_hp:
        threading.Thread(
            target=_wa_notify_checkout,
            args=(nama, jam_masuk, jam_keluar, no_hp),
            daemon=True
        ).start()

    return {"status": "success", "message": f"Check-out berhasil — jam {jam_keluar}", "jam_keluar": jam_keluar}


# ── Admin ────────────────────────────────────────────────────
def require_admin(x_token: str = Header(None)):
    if not _session_valid(x_token):
        raise HTTPException(401, "Token admin tidak valid atau kedaluwarsa")
    return True


@app.post("/api/admin/login")
def admin_login(data: dict):
    """Login admin — tukar PIN dengan session token (12 jam). Rate-limited 30/60s per IP."""
    pin = (data.get("pin") or "").strip()
    if not pin:
        raise HTTPException(400, "PIN wajib diisi")
    # Hardening ASVS 2026-10-24: kunci global anti brute-force terdistribusi
    # (rate limit per-IP saja bisa diakali banyak IP; PIN 6 digit = 1 juta kombinasi)
    now_ts = time.time()
    while _login_failures and now_ts - _login_failures[0] > LOGIN_FAIL_WINDOW:
        _login_failures.popleft()
    if len(_login_failures) >= LOGIN_FAIL_MAX:
        raise HTTPException(429, "Terlalu banyak percobaan PIN salah. Login dikunci sementara, coba lagi 15 menit lagi.")
    if not secrets.compare_digest(pin.encode(), ADMIN_TOKEN.encode()):
        _login_failures.append(now_ts)
        logger.warning(f"Login admin GAGAL ({len(_login_failures)}/{LOGIN_FAIL_MAX} dlm 15 mnt)")
        raise HTTPException(401, "PIN salah")
    token = _issue_session()
    return {"status": "success", "token": token, "expires_in": SESSION_TTL_SECONDS}


@app.get("/api/admin/sso")
def admin_sso(x_auth_request_email: str = Header(None, alias="X-Auth-Request-Email")):
    """Login admin via SSO Zitadel (2026-10-24).
    Header X-Auth-Request-Email HANYA dipercaya krn: backend bind 127.0.0.1, dan nginx
    (lokasi /api/admin/ di balik auth_request oauth2-proxy-tapak) MENIMPA header ini
    dari hasil auth_request; lokasi /api/ lain mengosongkannya (anti-spoof)."""
    email = (x_auth_request_email or "").strip().lower()
    if os.getenv("VMS_SSO_ENABLED") != "1":
        raise HTTPException(404, "SSO belum diaktifkan")
    if not email:
        raise HTTPException(401, "Sesi SSO tidak ditemukan")
    allowed = {e.strip().lower() for e in os.getenv("VMS_SSO_ADMIN_EMAILS", "").split(",") if e.strip()}
    if allowed and email not in allowed:
        logger.warning(f"SSO ditolak (email tidak terdaftar admin VMS): {email}")
        raise HTTPException(403, "Akun SSO ini bukan admin VMS")
    logger.info(f"Login admin via SSO: {email}")
    return {"status": "success", "token": _issue_session(), "expires_in": SESSION_TTL_SECONDS, "email": email}


@app.post("/api/admin/logout")
def admin_logout(x_token: str = Header(None)):
    if x_token:
        _admin_sessions.pop(x_token, None)
    return {"status": "success"}


@app.delete("/api/admin/visitors/{visitor_id}")
def delete_visitor(visitor_id: int, x_token: str = Header(None)):
    require_admin(x_token)
    conn = get_db()
    conn.execute("DELETE FROM visitors WHERE id = ?", [visitor_id])
    conn.commit()
    if conn.total_changes == 0:
        conn.close()
        raise HTTPException(404, "Data tidak ditemukan")
    conn.close()
    return {"status": "success", "message": f"Data kunjungan #{visitor_id} dihapus"}


@app.put("/api/admin/visitors/{visitor_id}")
def update_visitor(visitor_id: int, data: dict, x_token: str = Header(None)):
    """Update data kunjungan — admin only."""
    require_admin(x_token)

    # Validasi field yang boleh di-update
    allowed = ["nama", "institusi", "kategori", "tujuan", "no_hp", "tanggal", "jam_masuk"]
    updates = {}
    for key in allowed:
        if key in data and data[key] is not None:
            val = str(data[key]).strip()
            if key in ("nama", "institusi", "tujuan") and not val:
                raise HTTPException(400, f"Field '{key}' tidak boleh kosong")
            if len(val) > 200:
                raise HTTPException(400, f"Field '{key}' maksimal 200 karakter")
            if key == "tanggal":
                try:
                    if datetime.strptime(val, "%Y-%m-%d").date() > (datetime.now() + timedelta(days=1)).date():
                        raise HTTPException(400, "Tanggal tidak boleh lebih dari besok")
                except ValueError:
                    raise HTTPException(400, "Format tanggal tidak valid (YYYY-MM-DD)")
            updates[key] = val

    if not updates:
        raise HTTPException(400, "Tidak ada field yang di-update")

    # Validasi kategori jika di-update
    if "kategori" in updates:
        conn = get_db()
        exists = conn.execute(
            "SELECT COUNT(*) FROM categories WHERE nama = ?", [updates["kategori"]]
        ).fetchone()[0]
        if exists == 0:
            conn.close()
            raise HTTPException(400, f"Kategori '{updates['kategori']}' tidak valid")
    else:
        conn = get_db()

    # Cek visitor exists
    existing = conn.execute("SELECT id FROM visitors WHERE id = ?", [visitor_id]).fetchone()
    if not existing:
        conn.close()
        raise HTTPException(404, f"Data kunjungan #{visitor_id} tidak ditemukan")

    # Build SET clause
    set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
    values = list(updates.values()) + [visitor_id]

    conn.execute(f"UPDATE visitors SET {set_clause} WHERE id = ?", values)
    conn.commit()
    conn.close()

    return {"status": "success", "message": f"Data kunjungan #{visitor_id} berhasil diupdate", "fields": list(updates.keys())}


@app.get("/api/admin/stats")
def admin_stats(rng: str = Query("daily", alias="range"), x_token: str = Header(None)):
    require_admin(x_token)
    conn = get_db()
    today = datetime.now()

    if rng == "daily":
        start = today.strftime("%Y-%m-%d")
        total = conn.execute(
            "SELECT COUNT(*) FROM visitors WHERE tanggal = ?", [start]
        ).fetchone()[0]
        label = f"Hari Ini ({start})"
    elif rng == "weekly":
        start = (today - timedelta(days=today.weekday())).strftime("%Y-%m-%d")
        end = today.strftime("%Y-%m-%d")
        total = conn.execute(
            "SELECT COUNT(*) FROM visitors WHERE tanggal BETWEEN ? AND ?",
            [start, end],
        ).fetchone()[0]
        label = f"Minggu Ini ({start} s/d {end})"
    elif rng == "monthly":
        start = today.strftime("%Y-%m-01")
        end = today.strftime("%Y-%m-%d")
        total = conn.execute(
            "SELECT COUNT(*) FROM visitors WHERE tanggal BETWEEN ? AND ?",
            [start, end],
        ).fetchone()[0]
        label = f"Bulan Ini ({start} s/d {end})"
    else:
        conn.close()
        raise HTTPException(400, "range harus daily/weekly/monthly")

    # All-time
    all_time = conn.execute("SELECT COUNT(*) FROM visitors").fetchone()[0]
    conn.close()

    return {
        "range": rng,
        "label": label,
        "total": total,
        "all_time": all_time,
    }


@app.get("/api/admin/chart")
def admin_chart(r: str = Query("daily", alias="range"), x_token: str = Header(None)):
    require_admin(x_token)
    conn = get_db()
    now = datetime.now()

    if r == "daily":
        today = now.strftime("%Y-%m-%d")
        # Group by hour — portabel SQLite & MySQL (fix 2026-10-24: `||` = OR di MySQL +
        # ONLY_FULL_GROUP_BY error 1055 → grafik admin 500 sejak migrasi MySQL)
        rows = conn.execute("""
            SELECT SUBSTR(jam_masuk, 1, 2) AS jam, COUNT(*) AS cnt FROM visitors
            WHERE tanggal = ?
            GROUP BY SUBSTR(jam_masuk, 1, 2)
            ORDER BY jam
        """, [today]).fetchall()
        labels = [f"{h:02d}:00" for h in range(7, 19)]  # 07:00 - 18:00
        data_map = {str(row["jam"]) + ":00": row["cnt"] for row in rows}
        values = [data_map.get(l, 0) for l in labels]

    elif r == "weekly":
        # Last 7 days
        days = []
        values = []
        for i in range(6, -1, -1):
            d = (now - timedelta(days=i)).strftime("%Y-%m-%d")
            # weekday(): 0=Senin … 6=Minggu (fix 2026-10-24: list lama mulai "Min" → label bergeser 1 hari)
            day_name = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"][(now - timedelta(days=i)).weekday()]
            cnt = conn.execute("SELECT COUNT(*) FROM visitors WHERE tanggal = ?", [d]).fetchone()[0]
            days.append(f"{day_name}\n{d[5:]}")
            values.append(cnt)
        labels = days

    elif r == "monthly":
        # Days of current month
        today_str = now.strftime("%Y-%m-%d")
        days = []
        values = []
        for d in range(1, now.day + 1):
            date_str = now.strftime(f"%Y-%m-{d:02d}")
            cnt = conn.execute("SELECT COUNT(*) FROM visitors WHERE tanggal = ?", [date_str]).fetchone()[0]
            days.append(str(d))
            values.append(cnt)
        labels = days

    else:
        conn.close()
        raise HTTPException(400, "range must be daily/weekly/monthly")

    conn.close()
    return {"range": r, "labels": labels, "values": values}


@app.get("/api/admin/visitors")
def admin_visitors(
    tanggal: str = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    x_token: str = Header(None),
):
    require_admin(x_token)
    conn = get_db()

    if tanggal:
        rows = conn.execute(
            "SELECT * FROM visitors WHERE tanggal = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
            [tanggal, limit, offset],
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM visitors ORDER BY created_at DESC LIMIT ? OFFSET ?",
            [limit, offset],
        ).fetchall()

    total_count = conn.execute(
        "SELECT COUNT(*) FROM visitors" + (" WHERE tanggal = ?" if tanggal else ""),
        [tanggal] if tanggal else [],
    ).fetchone()[0]
    conn.close()

    return {
        "data": [dict(r) for r in rows],
        "total": total_count,
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/admin/export")
def admin_export(x_token: str = Header(None)):
    require_admin(x_token)
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM visitors ORDER BY tanggal DESC, created_at DESC"
    ).fetchall()
    conn.close()

    def _csv_safe(val):
        """Cegah formula injection di Excel/LibreOffice (CSV Injection)."""
        s = str(val)
        if s.startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + s
        return s

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Nama", "Institusi", "Kategori", "Tujuan", "No HP", "Tanggal", "Jam Masuk", "Jam Keluar", "Created"])
    for r in rows:
        writer.writerow([
            r["id"], _csv_safe(r["nama"]), _csv_safe(r["institusi"]), _csv_safe(r["kategori"] or "Lainnya"), _csv_safe(r["tujuan"]),
            _csv_safe(r["no_hp"]), r["tanggal"], r["jam_masuk"], r["jam_keluar"] or "",
            r["created_at"],
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8-sig",
        headers={"Content-Disposition": "attachment; filename=vms-visitors.csv"},
    )


# ── Categories CRUD ──────────────────────────────────────────
@app.get("/api/categories")
def list_categories_public():
    """Public — untuk dropdown di form tamu"""
    conn = get_db()
    rows = conn.execute("SELECT id, nama FROM categories ORDER BY nama").fetchall()
    conn.close()
    return {"data": [dict(r) for r in rows]}


@app.get("/api/admin/categories")
def list_categories_admin(x_token: str = Header(None)):
    require_admin(x_token)
    conn = get_db()
    rows = conn.execute("SELECT * FROM categories ORDER BY nama").fetchall()
    conn.close()
    return {"data": [dict(r) for r in rows]}


@app.post("/api/admin/categories")
def create_category(data: dict, x_token: str = Header(None)):
    require_admin(x_token)
    nama = data.get("nama", "").strip()
    if not nama:
        raise HTTPException(400, "Nama kategori wajib diisi")
    if len(nama) > 100:
        raise HTTPException(400, "Nama kategori maksimal 100 karakter")
    conn = get_db()
    try:
        cur = conn.execute("INSERT INTO categories (nama) VALUES (?)", [nama])
        cat_id = cur.lastrowid  # portabel SQLite & MySQL (fix 2026-10-24)
        conn.commit()
    except (sqlite3.IntegrityError, pymysql.IntegrityError):
        conn.close()
        raise HTTPException(409, f"Kategori '{nama}' sudah ada")
    conn.close()
    return {"status": "success", "id": cat_id, "nama": nama}


@app.put("/api/admin/categories/{cat_id}")
def update_category(cat_id: int, data: dict, x_token: str = Header(None)):
    require_admin(x_token)
    nama = data.get("nama", "").strip()
    if not nama:
        raise HTTPException(400, "Nama kategori wajib diisi")
    if len(nama) > 100:
        raise HTTPException(400, "Nama kategori maksimal 100 karakter")
    conn = get_db()
    conn.execute("UPDATE categories SET nama = ? WHERE id = ?", [nama, cat_id])
    conn.commit()
    if conn.total_changes == 0:
        conn.close()
        raise HTTPException(404, "Kategori tidak ditemukan")
    conn.close()
    return {"status": "success", "id": cat_id, "nama": nama}


@app.delete("/api/admin/categories/{cat_id}")
def delete_category(cat_id: int, x_token: str = Header(None)):
    require_admin(x_token)
    conn = get_db()
    # Cek apakah kategori masih dipakai visitor
    nama = conn.execute("SELECT nama FROM categories WHERE id = ?", [cat_id]).fetchone()
    if not nama:
        conn.close()
        raise HTTPException(404, "Kategori tidak ditemukan")
    usage = conn.execute("SELECT COUNT(*) FROM visitors WHERE kategori = ?", [nama[0]]).fetchone()[0]
    if usage > 0:
        conn.close()
        raise HTTPException(409, f"Kategori '{nama[0]}' dipakai oleh {usage} data kunjungan. Pindahkan dulu.")
    conn.execute("DELETE FROM categories WHERE id = ?", [cat_id])
    conn.commit()
    conn.close()
    return {"status": "success", "message": "Kategori dihapus"}


# ── WA — Kirim Pesan ke Visitor ───────────────────────────
@app.post("/api/admin/visitors/{visitor_id}/wa-send")
def wa_send_to_visitor(visitor_id: int, data: dict, x_token: str = Header(None)):
    """Kirim pesan WhatsApp ke pengunjung — admin only."""
    require_admin(x_token)

    if not _wa_enabled():
        raise HTTPException(503, "Gateway WhatsApp nonaktif (WA_ENABLED=0). Hubungi admin sistem.")

    msg = (data.get("message") or "").strip()
    if not msg:
        raise HTTPException(400, "Pesan tidak boleh kosong")
    if len(msg) > 1000:
        raise HTTPException(400, "Pesan maksimal 1000 karakter")

    conn = get_db()
    row = conn.execute(
        "SELECT id, nama, no_hp FROM visitors WHERE id = ?", [visitor_id]
    ).fetchone()
    conn.close()

    if not row:
        raise HTTPException(404, "Visitor tidak ditemukan")

    nama, no_hp = row[1], (row[2] or "").strip()
    if not no_hp:
        raise HTTPException(400, f"'{nama}' tidak memiliki nomor WhatsApp")

    # Gabungkan pesan dengan nama tamu
    full_msg = f"Halo {nama},\n\n{msg}\n\n📞 *Kontak Kami*\n☎️ Telepon: 08219856309\n📧 Email: kphsintangtimur-dlhk@kalbarprov.go.id\n📍 Alamat: Jl. MT. Haryono KM 5, Kapuas Kanan Hulu, Kec. Sintang, Kab. Sintang, Kalimantan Barat 78616\n\n🤖 _Pesan ini dikirim oleh Rimba Bot. Mohon tidak membalas pesan ini._\n—\nUPT. KPH Wilayah Sintang Timur"

    # Kirim synchronously agar response mencerminkan status
    sent = _wa_send(no_hp, full_msg)
    if sent:
        return {"status": "success", "message": f"WA terkirim ke {nama} ({no_hp})"}
    else:
        raise HTTPException(500, f"Gagal mengirim WA ke {no_hp}. Coba beberapa saat lagi.")


# ── QR Code ──────────────────────────────────────────────────
@app.get("/api/qr")
def generate_qr():
    # Gunakan BASE_URL dari env atau default ke IP
    base_url = os.getenv("VMS_BASE_URL", "https://tapak.web.id")
    qr_data = f"{base_url}/"

    img = qrcode.make(qr_data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    # Juga simpan ke file
    qr_path = os.path.join(QR_DIR, "vms-qr.png")
    img.save(qr_path)

    return Response(content=buf.getvalue(), media_type="image/png")


# ── Serve Frontend ───────────────────────────────────────────
@app.get("/qr-download")
def qr_download():
    qr_path = os.path.join(QR_DIR, "vms-qr.png")
    if not os.path.exists(qr_path):
        # Generate dulu
        base_url = os.getenv("VMS_BASE_URL", "https://tapak.web.id")
        img = qrcode.make(f"{base_url}/")
        img.save(qr_path)
    return FileResponse(qr_path, media_type="image/png", filename="tapak-qr.png")
