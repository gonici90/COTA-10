"""Optional persistent cache for complete historical league responses only."""
import json
import logging
import os
import threading
import time
import zlib

import psycopg

_log = logging.getLogger("uvicorn.error")
_lock = threading.Lock()
_ready = False
_retry = 0.0
_URL = os.getenv("DATABASE_URL", "").strip()
_SCHEMA = """
CREATE TABLE IF NOT EXISTS cota10_history_v1 (
    cache_key text PRIMARY KEY,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    payload bytea NOT NULL
)
"""


def _query(sql, args=(), read=False):
    global _ready, _retry
    if not _URL or time.monotonic() < _retry:
        return
    with _lock:
        if time.monotonic() < _retry:
            return
        try:
            with psycopg.connect(_URL, connect_timeout=5, prepare_threshold=None) as conn:
                conn.execute("SET LOCAL statement_timeout = '5s'")
                if not _ready:
                    conn.execute(_SCHEMA)
                cur = conn.execute(sql, args)
                row = cur.fetchone() if read else None
            if not _ready:
                _log.info("COTA10 Postgres ready")
            _ready = True
            return row
        except Exception as exc:
            _ready = False
            _retry = time.monotonic() + 60
            _log.warning("COTA10 Postgres unavailable (%s), using API", type(exc).__name__)


def initialize():
    if _URL:
        _query("SELECT 1")
    else:
        _log.info("COTA10 DATABASE_URL missing, using memory only")


def load(key, ttl):
    row = _query("""SELECT EXTRACT(epoch FROM now()-fetched_at),payload
                    FROM cota10_history_v1 WHERE cache_key=%s
                    AND fetched_at > now() - %s * interval '1 second'""",
                 (json.dumps(key), ttl), True)
    if row:
        try:
            data = json.loads(zlib.decompress(row[1]))
            if isinstance(data, list) and all(isinstance(x, dict) for x in data):
                return max(0, float(row[0])), data
        except (ValueError, zlib.error, TypeError):
            pass


def save(key, rows):
    if not _URL or not rows:
        return
    payload = zlib.compress(json.dumps(rows, separators=(',', ':')).encode())
    _query("""WITH expired AS (
               DELETE FROM cota10_history_v1
               WHERE fetched_at < now() - interval '24 hours' AND cache_key <> %s
                 AND ((NOT starts_with(cache_key, '["stats24",') AND NOT starts_with(cache_key, '["prematch-detail-v1",')) OR fetched_at < now() - interval '400 days')
              )
              INSERT INTO cota10_history_v1(cache_key,payload) VALUES (%s,%s)
              ON CONFLICT (cache_key) DO UPDATE SET
              fetched_at=now(),payload=excluded.payload""",
           (json.dumps(key), json.dumps(key), payload))
