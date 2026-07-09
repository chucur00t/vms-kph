"""
VMS KPH Sintang Timur — Database
SQLite, auto-create schema on first run.
"""
import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "vms.db")

DEFAULT_CATEGORIES = ["Koordinasi", "Monitoring", "Pelatihan", "Audensi", "Lainnya"]


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS visitors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nama TEXT NOT NULL,
            institusi TEXT NOT NULL,
            tujuan TEXT NOT NULL,
            no_hp TEXT DEFAULT '',
            tanggal TEXT NOT NULL,
            jam_masuk TEXT NOT NULL,
            jam_keluar TEXT DEFAULT '',
            kategori TEXT DEFAULT 'Lainnya',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nama TEXT NOT NULL UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Indexes
    conn.execute("CREATE INDEX IF NOT EXISTS idx_visitors_tanggal ON visitors(tanggal)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_visitors_created_at ON visitors(created_at)")
    conn.commit()

    # Migration: add kategori column if not exists
    try:
        conn.execute("ALTER TABLE visitors ADD COLUMN kategori TEXT DEFAULT 'Lainnya'")
        conn.commit()
    except sqlite3.OperationalError:
        pass

    # Seed default categories if empty
    existing = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    if existing == 0:
        for nama in DEFAULT_CATEGORIES:
            conn.execute("INSERT INTO categories (nama) VALUES (?)", [nama])
        conn.commit()

    conn.close()
    print("✓ Database initialized:", DB_PATH)


if __name__ == "__main__":
    init_db()
