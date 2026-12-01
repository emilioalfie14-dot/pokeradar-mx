"""Base de datos SQLite (migrable a PostgreSQL/Supabase: el SQL es estándar)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS stores (
    id INTEGER PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    official_domain TEXT NOT NULL,
    source_type TEXT NOT NULL,
    method TEXT NOT NULL,
    monitoring_status TEXT NOT NULL DEFAULT 'pending',   -- ok | error | blocked | disabled | pending
    interval_seconds INTEGER NOT NULL DEFAULT 600,
    last_run_at TEXT,
    last_success_at TEXT,
    last_error TEXT,
    successful_runs INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    match_key TEXT UNIQUE NOT NULL,      -- llave de deduplicación (gtin:..., exp:...|cat:..., title:...)
    name TEXT NOT NULL,
    category TEXT,
    expansion TEXT,
    priority TEXT NOT NULL DEFAULT 'P3',
    upc TEXT, ean TEXT, sku TEXT,
    official_release_date TEXT,
    image_url TEXT,
    status TEXT NOT NULL DEFAULT 'active',   -- announced | active
    favorite INTEGER NOT NULL DEFAULT 0,
    target_price REAL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_products_priority ON products(priority);
CREATE INDEX IF NOT EXISTS idx_products_ean ON products(ean);

CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY,
    product_id INTEGER REFERENCES products(id),
    store_id INTEGER NOT NULL REFERENCES stores(id),
    external_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    seller TEXT,
    seller_type TEXT,             -- first_party | official_store | marketplace_seller | unknown
    seller_grade TEXT,            -- A..E
    price REAL,
    currency TEXT DEFAULT 'MXN',
    shipping_cost REAL,
    availability TEXT NOT NULL DEFAULT 'unknown',  -- available | out_of_stock | preorder | coming_soon | removed | unknown
    pending_availability TEXT,
    pending_count INTEGER NOT NULL DEFAULT 0,
    missing_runs INTEGER NOT NULL DEFAULT 0,
    image_url TEXT,
    gtin TEXT,
    first_seen TEXT NOT NULL,
    last_checked TEXT NOT NULL,
    last_changed TEXT NOT NULL,
    UNIQUE(store_id, external_id)
);
CREATE INDEX IF NOT EXISTS idx_listings_product ON listings(product_id);
CREATE INDEX IF NOT EXISTS idx_listings_avail ON listings(availability);

CREATE TABLE IF NOT EXISTS watch_urls (
    id INTEGER PRIMARY KEY,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    url TEXT UNIQUE NOT NULL,
    origin TEXT NOT NULL DEFAULT 'manual',   -- manual | sitemap
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY,
    listing_id INTEGER NOT NULL REFERENCES listings(id),
    price REAL NOT NULL,
    timestamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_price_hist ON price_history(listing_id, timestamp);

CREATE TABLE IF NOT EXISTS stock_history (
    id INTEGER PRIMARY KEY,
    listing_id INTEGER NOT NULL REFERENCES listings(id),
    availability TEXT NOT NULL,
    timestamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stock_hist ON stock_history(listing_id, timestamp);

CREATE TABLE IF NOT EXISTS official_announcements (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    expansion TEXT,
    announcement_date TEXT,
    release_date TEXT,
    official_url TEXT UNIQUE NOT NULL,
    products_announced TEXT,      -- JSON list
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY,
    product_id INTEGER REFERENCES products(id),
    store_id INTEGER REFERENCES stores(id),
    listing_id INTEGER REFERENCES listings(id),
    alert_type TEXT NOT NULL,
    priority TEXT,
    message TEXT NOT NULL,
    url TEXT,
    dedupe_key TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'    -- pending | sent | failed
);
CREATE INDEX IF NOT EXISTS idx_alerts_dedupe ON alerts(dedupe_key, timestamp);

CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def sync_stores(conn: sqlite3.Connection, stores_cfg: dict) -> None:
    for code, s in stores_cfg.items():
        status = "pending" if s.get("enabled") else "disabled"
        conn.execute(
            """INSERT INTO stores(code,name,official_domain,source_type,method,monitoring_status,interval_seconds)
               VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(code) DO UPDATE SET
                 successful_runs=CASE WHEN stores.method!=excluded.method THEN 0 ELSE stores.successful_runs END,
                 name=excluded.name, official_domain=excluded.official_domain,
                 source_type=excluded.source_type, method=excluded.method, interval_seconds=excluded.interval_seconds,
                 monitoring_status=CASE WHEN excluded.monitoring_status='disabled' THEN 'disabled'
                                        WHEN stores.monitoring_status='disabled' THEN 'pending'
                                        ELSE stores.monitoring_status END""",
            (code, s["name"], s["official_domain"], s["source_type"], s["method"], status,
             int(s.get("interval_seconds", 600))),
        )


def store_id(conn: sqlite3.Connection, code: str) -> int:
    row = conn.execute("SELECT id FROM stores WHERE code=?", (code,)).fetchone()
    if not row:
        raise KeyError(code)
    return row["id"]


def kv_get(conn, key, default=None):
    row = conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def kv_set(conn, key, value) -> None:
    conn.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, json.dumps(value)))
