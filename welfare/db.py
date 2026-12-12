"""복지서비스 SQLite 저장소. 임베딩은 float32 BLOB, 검색은 numpy 코사인."""

import json
import sqlite3
from pathlib import Path

import numpy as np

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS services (
    serv_id TEXT PRIMARY KEY, name TEXT NOT NULL, ctpv TEXT NOT NULL DEFAULT '', sgg TEXT NOT NULL DEFAULT '',
    dept TEXT, life_tags TEXT, household_tags TEXT, theme_tags TEXT, digest TEXT,
    target TEXT, criteria TEXT, benefit TEXT, apply_method TEXT,
    contacts TEXT, links TEXT, begin_ymd TEXT, end_ymd TEXT, updated_ymd TEXT,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    serv_id TEXT NOT NULL REFERENCES services(serv_id) ON DELETE CASCADE,
    section TEXT NOT NULL, content TEXT NOT NULL, embedding BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wchunks_serv ON chunks(serv_id);
"""

_TEXT = ["name", "ctpv", "sgg", "dept", "life_tags", "household_tags", "theme_tags", "digest",
         "target", "criteria", "benefit", "apply_method", "begin_ymd", "end_ymd", "updated_ymd"]


def connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or config.WELFARE_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def upsert_service(conn: sqlite3.Connection, svc: dict, commit: bool = True) -> None:
    conn.execute("DELETE FROM chunks WHERE serv_id = ?", (svc["serv_id"],))
    values = [svc.get(k) or "" for k in _TEXT]
    conn.execute(
        f"INSERT OR REPLACE INTO services (serv_id, {', '.join(_TEXT)}, contacts, links, active) "
        f"VALUES (?, {', '.join('?' * len(_TEXT))}, ?, ?, ?)",
        [svc["serv_id"], *values, json.dumps(svc.get("contacts") or [], ensure_ascii=False),
         json.dumps(svc.get("links") or [], ensure_ascii=False), 1 if svc.get("active", True) else 0],
    )
    if commit:
        conn.commit()


def insert_chunk(conn: sqlite3.Connection, serv_id: str, section: str, content: str, embedding: np.ndarray,
                 commit: bool = True) -> None:
    conn.execute(
        "INSERT INTO chunks (serv_id, section, content, embedding) VALUES (?, ?, ?, ?)",
        (serv_id, section, content, np.asarray(embedding, dtype=np.float32).tobytes()),
    )
    if commit:
        conn.commit()


def load_index(conn: sqlite3.Connection) -> tuple[list[dict], np.ndarray]:
    rows = conn.execute(
        "SELECT c.id AS chunk_id, c.serv_id, c.section, c.content, c.embedding, s.ctpv, s.sgg "
        "FROM chunks c JOIN services s ON s.serv_id = c.serv_id WHERE s.active = 1 ORDER BY c.id"
    ).fetchall()
    if not rows:
        return [], np.zeros((0, 384), dtype=np.float32)
    matrix = np.vstack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows]).copy()
    matrix /= np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-12)
    meta = [{k: r[k] for k in ("chunk_id", "serv_id", "section", "content", "ctpv", "sgg")} for r in rows]
    return meta, matrix


def _row_to_service(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["contacts"] = json.loads(d["contacts"] or "[]")
    d["links"] = json.loads(d["links"] or "[]")
    d["active"] = bool(d["active"])
    return d


def load_services(conn: sqlite3.Connection) -> dict[str, dict]:
    rows = conn.execute("SELECT * FROM services WHERE active = 1").fetchall()
    return {r["serv_id"]: _row_to_service(r) for r in rows}


def regions(conn: sqlite3.Connection) -> dict[str, list[str]]:
    out: dict[str, set] = {}
    for r in conn.execute("SELECT ctpv, sgg FROM services WHERE active = 1 AND ctpv != ''"):
        out.setdefault(r["ctpv"], set())
        if r["sgg"]:
            out[r["ctpv"]].add(r["sgg"])
    return {k: sorted(v) for k, v in sorted(out.items())}
