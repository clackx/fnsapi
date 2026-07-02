"""Logs each recognized receipt QR and the FNS request built from it to Postgres.

Best-effort: if the database is unreachable or DATABASE_URL isn't set, logging
is silently disabled rather than breaking the QR-scanning flow it observes.
"""
import os

import psycopg2
from psycopg2 import pool
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS receipt_requests_log (
    id SERIAL PRIMARY KEY,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    filename TEXT,
    qr_text TEXT NOT NULL,
    business_xml TEXT
);
"""

_pool = None


def init_db() -> None:
    """Creates the log table if needed and opens a small connection pool.

    Call once at app startup. Safe to call even if Postgres is unreachable -
    logging is just disabled for the rest of the process in that case.
    """
    global _pool
    if not DATABASE_URL:
        print("[db_logger] DATABASE_URL is not set, receipt logging is disabled.", flush=True)
        return
    try:
        _pool = pool.SimpleConnectionPool(1, 5, dsn=DATABASE_URL)
        conn = _pool.getconn()
        try:
            with conn, conn.cursor() as cur:
                cur.execute(_CREATE_TABLE_SQL)
        finally:
            _pool.putconn(conn)
    except psycopg2.Error as e:
        print(f"[db_logger] Could not initialize log table, receipt logging is disabled: {e}", flush=True)
        _pool = None


def log_receipt_request(qr_text: str, business_xml: str | None, filename: str | None) -> None:
    """Best-effort log of a recognized QR and the request built from it. Never raises."""
    if _pool is None:
        return
    conn = None
    try:
        conn = _pool.getconn()
        with conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO receipt_requests_log (filename, qr_text, business_xml) "
                "VALUES (%s, %s, %s)",
                (filename, qr_text, business_xml),
            )
    except psycopg2.Error as e:
        print(f"[db_logger] Failed to log receipt request: {e}", flush=True)
    finally:
        if conn is not None:
            _pool.putconn(conn)
