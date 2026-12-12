"""SQLite 벡터 저장소. 임베딩은 float32 BLOB으로 저장하고 numpy로 코사인 유사도를 계산한다."""

import sqlite3

import numpy as np

from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id        INTEGER PRIMARY KEY,
    title     TEXT NOT NULL,
    dept      TEXT,
    url       TEXT UNIQUE,
    wrt_ymd   TEXT,
    content   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    id          INTEGER PRIMARY KEY,
    doc_id      INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content     TEXT NOT NULL,
    embedding   BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def reset(conn: sqlite3.Connection) -> None:
    conn.executescript("DELETE FROM chunks; DELETE FROM documents;")
    conn.commit()


def insert_document(conn: sqlite3.Connection, doc: dict) -> int:
    cur = conn.execute(
        "INSERT OR IGNORE INTO documents (title, dept, url, wrt_ymd, content) VALUES (?,?,?,?,?)",
        (doc["title"], doc.get("dept"), doc["url"], doc["wrt_ymd"], doc["content"]),
    )
    return cur.lastrowid if cur.rowcount else 0


def insert_chunk(conn: sqlite3.Connection, doc_id: int, idx: int, text: str, vec: np.ndarray) -> None:
    conn.execute(
        "INSERT INTO chunks (doc_id, chunk_index, content, embedding) VALUES (?,?,?,?)",
        (doc_id, idx, text, vec.astype(np.float32).tobytes()),
    )


def load_index(conn: sqlite3.Connection):
    """모든 청크를 (메타 리스트, 임베딩 행렬)로 로드. PoC 규모라 메모리에 올려도 충분하다."""
    rows = conn.execute(
        """SELECT c.id, c.chunk_index, c.content, c.embedding,
                  d.title, d.url, d.wrt_ymd
           FROM chunks c JOIN documents d ON d.id = c.doc_id
           ORDER BY c.id"""
    ).fetchall()
    if not rows:
        return [], np.zeros((0, 0), dtype=np.float32)
    matrix = np.vstack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
    meta = [
        {
            "chunk_id": r["id"],
            "chunk_index": r["chunk_index"],
            "content": r["content"],
            "title": r["title"],
            "url": r["url"],
            "wrt_ymd": r["wrt_ymd"],
        }
        for r in rows
    ]
    return meta, matrix


def counts(conn: sqlite3.Connection) -> tuple[int, int]:
    d = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    c = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    return d, c
