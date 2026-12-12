import numpy as np
import pytest

from welfare import db


def svc(serv_id="S1", ctpv="서울특별시", sgg="종로구", active=True, **kw):
    base = dict(
        serv_id=serv_id, name=f"서비스{serv_id}", ctpv=ctpv, sgg=sgg, dept="복지과",
        life_tags="", household_tags="", theme_tags="", digest="요약",
        target="지원대상", criteria="선정기준", benefit="급여", apply_method="방문",
        contacts=[], links=[], begin_ymd="20200101", end_ymd="99991231",
        updated_ymd="20260101", active=active,
    )
    base.update(kw)
    return base


def emb():
    return np.ones(384, dtype=np.float32)


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "w.db")


def test_upsert_replaces_chunks(conn):
    db.upsert_service(conn, svc())
    db.insert_chunk(conn, "S1", "개요·지원대상", "a", emb())
    db.insert_chunk(conn, "S1", "급여", "b", emb())
    meta, matrix = db.load_index(conn)
    assert len(meta) == 2 and matrix.shape == (2, 384)
    db.upsert_service(conn, svc())
    meta, matrix = db.load_index(conn)
    assert len(meta) == 0 and matrix.shape[0] == 0


def test_load_index_excludes_inactive(conn):
    db.upsert_service(conn, svc("A", active=False))
    db.insert_chunk(conn, "A", "급여", "x", emb())
    db.upsert_service(conn, svc("B"))
    db.insert_chunk(conn, "B", "급여", "y", emb())
    meta, _ = db.load_index(conn)
    assert [m["serv_id"] for m in meta] == ["B"]
    assert list(db.load_services(conn)) == ["B"]


def test_regions_excludes_empty_sgg_and_inactive(conn):
    db.upsert_service(conn, svc("A", sgg="종로구"))
    db.upsert_service(conn, svc("B", sgg=""))
    db.upsert_service(conn, svc("C", ctpv="부산광역시", sgg="중구", active=False))
    assert db.regions(conn) == {"서울특별시": ["종로구"]}


def test_contacts_roundtrip(conn):
    db.upsert_service(conn, svc(contacts=["02-120"], links=["http://x"]))
    s = db.load_services(conn)["S1"]
    assert s["contacts"] == ["02-120"] and s["links"] == ["http://x"] and s["active"] is True


def test_index_rows_are_normalized(conn):
    db.upsert_service(conn, svc())
    db.insert_chunk(conn, "S1", "급여", "x", emb())
    _, matrix = db.load_index(conn)
    assert np.allclose(np.linalg.norm(matrix, axis=1), 1.0)
