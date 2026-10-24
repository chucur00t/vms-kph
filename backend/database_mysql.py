"""
VMS KPH Sintang Timur — Database MySQL (1Panel MySQL 8.4)
Drop-in replacement for database.py — main.py keeps using conn.execute() style.
"""
import datetime as _dt
import os

import pymysql

# ── MySQL connection config ──────────────────────────────────────────
MYSQL_HOST = os.environ.get("VMS_MYSQL_HOST", "127.0.0.1")
MYSQL_PORT = int(os.environ.get("VMS_MYSQL_PORT", "3306"))
MYSQL_USER = os.environ.get("VMS_MYSQL_USER", "vms_kph")
MYSQL_PASSWORD = os.environ.get("VMS_MYSQL_PASSWORD", "vms_kph_p4ssw0rd")
MYSQL_DATABASE = os.environ.get("VMS_MYSQL_DATABASE", "vms_kph")

DEFAULT_CATEGORIES = ["Koordinasi", "Monitoring", "Pelatihan", "Audensi", "Lainnya"]


def _norm(v):
    """Samakan tipe MySQL dgn format string era SQLite (FIX 2026-10-24).
    PyMySQL mengembalikan kolom TIME sbg timedelta → JSON jadi detik (mis. 36060.0)
    dan tampil salah di UI; DATE/DATETIME dikembalikan sbg string ISO seperti dulu."""
    if isinstance(v, _dt.timedelta):
        s = int(v.total_seconds())
        return f"{s // 3600:02d}:{(s % 3600) // 60:02d}"
    if isinstance(v, _dt.datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, _dt.date):
        return v.isoformat()
    return v


class CursorRow:
    """Row object that supports both tuple-indexed and dict-keyed access.

    MySQL's DictCursor returns dicts (no integer index).
    SQLite returns tuples (no string key).
    This class bridges both so main.py stays untouched.
    """

    __slots__ = ("_data", "_keys")

    def __init__(self, data: tuple, keys: tuple):
        self._data = tuple(_norm(v) for v in data)
        self._keys = keys

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._data[key]
        return self._data[self._keys.index(key)]

    def __len__(self):
        return len(self._data)

    def keys(self):
        return self._keys

    def values(self):
        return self._data

    def items(self):
        return zip(self._keys, self._data)

    def __repr__(self):
        return f"<CursorRow {dict(zip(self._keys, self._data))}>"

    def __eq__(self, other):
        if isinstance(other, CursorRow):
            return self._data == other._data
        return False


class MySQLConnection:
    """Duck-type wrapper: PyMySQL connection with sqlite3-like interface."""

    def __init__(self, conn):
        self._conn = conn
        self._cursor = conn.cursor()
        self._keys: tuple = ()

    # ── Query execution ─────────────────────────────────────────────
    def execute(self, query: str, params: tuple = ()):
        # Support both ? (sqlite) and %s (mysql) placeholders
        q = query.replace("?", "%s")
        self._cursor.execute(q, params)
        # Capture column names for this result set
        self._keys = tuple(d[0] for d in self._cursor.description) if self._cursor.description else ()
        return self

    def executemany(self, query: str, params: list):
        q = query.replace("?", "%s")
        self._cursor.executemany(q, params)
        self._keys = tuple(d[0] for d in self._cursor.description) if self._cursor.description else ()
        return self

    # ── Fetch results ────────────────────────────────────────────────
    def fetchone(self):
        row = self._cursor.fetchone()
        if row is None:
            return None
        # row is a tuple from SSCursor; wrap for dict-keyed access
        return CursorRow(row, self._keys) if self._keys else row

    def fetchall(self):
        rows = self._cursor.fetchall()
        if not rows:
            return []
        return [CursorRow(r, self._keys) if self._keys else r for r in rows]

    @property
    def lastrowid(self):
        return self._cursor.lastrowid

    @property
    def total_changes(self) -> int:
        """MySQL: affected_rows() after DELETE/UPDATE/INSERT."""
        return self._conn.affected_rows()

    # ── Transaction control ─────────────────────────────────────────
    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    # ── Context manager ─────────────────────────────────────────────
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False

    def close(self):
        self._cursor.close()
        self._conn.close()


def get_db() -> MySQLConnection:
    raw = pymysql.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=MYSQL_DATABASE,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.SSCursor,   # server-side, unbuffered
        autocommit=False,    # manual commit (main.py calls conn.commit() explicitly)
    )
    return MySQLConnection(raw)


def init_db():
    conn = get_db()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS visitors (
                id INT PRIMARY KEY AUTO_INCREMENT,
                nama VARCHAR(255) NOT NULL,
                institusi VARCHAR(255) NOT NULL,
                tujuan TEXT NOT NULL,
                no_hp VARCHAR(50) DEFAULT '',
                tanggal DATE NOT NULL,
                jam_masuk TIME NOT NULL,
                jam_keluar TIME DEFAULT NULL,
                kategori VARCHAR(100) DEFAULT 'Lainnya',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS categories (
                id INT PRIMARY KEY AUTO_INCREMENT,
                nama VARCHAR(100) NOT NULL UNIQUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """)

        # Indexes — create only if not exists
        for idx_name, col in [
            ("idx_visitors_tanggal", "tanggal"),
            ("idx_visitors_created_at", "created_at"),
        ]:
            conn.execute("""
                SELECT 1 FROM information_schema.statistics
                WHERE table_schema = %s AND table_name = 'visitors' AND index_name = %s
            """, (MYSQL_DATABASE, idx_name))
            if not conn.fetchone():
                conn.execute(f"CREATE INDEX {idx_name} ON visitors({col})")

        conn.commit()

        # Seed default categories if empty
        conn.execute("SELECT COUNT(*) as cnt FROM categories")
        row = conn.fetchone()
        if row and row[0] == 0:
            for nama in DEFAULT_CATEGORIES:
                conn.execute("INSERT INTO categories (nama) VALUES (%s)", (nama,))
            conn.commit()

        print(f"✓ MySQL database initialized: {MYSQL_DATABASE}")
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
