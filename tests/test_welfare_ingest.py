import numpy as np
import pytest

from welfare import db
from welfare.api import QuotaGuardReached, WelfareClient
from welfare.ingest import ingest

KEY = "SECRETKEY123"


def embed(texts):
    return np.ones((len(texts), 384), dtype=np.float32)


def make_fetch(n=3, end="99991231", bad=(), log=None):
    ids = [f"WLF{i:08d}" for i in range(1, n + 1)]

    def fetch(url, params):
        if log is not None:
            log.append(url.rsplit("/", 1)[-1])
        if url.endswith("LcgvWelfarelist"):
            body = "".join(
                f"<servList><servId>{i}</servId><servNm>서비스{i}</servNm><ctpvNm>서울특별시</ctpvNm>"
                f"<sggNm>{'종로구' if k % 2 else ''}</sggNm><servDtlLink>http://b/{i}</servDtlLink></servList>"
                for k, i in enumerate(ids)
            )
            return f"<wantedList><totalCount>{n}</totalCount>{body}</wantedList>"
        sid = params["servId"]
        if sid in bad:
            return "<html>not xml"
        return (f"<wantedDtl><servId>{sid}</servId><servNm>서비스{sid}</servNm><ctpvNm>서울특별시</ctpvNm>"
                f"<sprtTrgtCn>대상 {sid}</sprtTrgtCn><alwServCn>급여</alwServCn><enfcEndYmd>{end}</enfcEndYmd>"
                f"<lastModYmd>20260101</lastModYmd></wantedDtl>")

    return fetch


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "w.db")


def run(conn, tmp_path, fetch, cap=900):
    client = WelfareClient(KEY, fetch=fetch, cap=cap)
    return ingest("서울특별시", client, conn, embed, tmp_path / "raw", "20261212"), client


def test_ingest_stores_services_and_chunks(conn, tmp_path):
    stats, _ = run(conn, tmp_path, make_fetch(3))
    assert stats["listed"] == 3 and stats["fetched"] == 3 and stats["stored"] == 3 and not stats["failed"]
    svcs = db.load_services(conn)
    assert len(svcs) == 3
    s = svcs["WLF00000002"]
    assert s["sgg"] == "종로구" and s["links"] == ["http://b/WLF00000002"]  # 목록의 값으로 보강
    meta, matrix = db.load_index(conn)
    assert len(meta) >= 3 and matrix.shape[1] == 384


def test_ingest_is_resumable(conn, tmp_path):
    run(conn, tmp_path, make_fetch(3))
    log = []
    stats, client = run(conn, tmp_path, make_fetch(3, log=log))
    assert stats["fetched"] == 0 and stats["cached"] == 3
    assert "LcgvWelfaredetailed" not in log


def test_guard_stops_cleanly(conn, tmp_path):
    stats, client = run(conn, tmp_path, make_fetch(5), cap=3)
    assert stats["stopped_by_guard"] is True
    assert client.calls == 3
    assert len(db.load_services(conn)) == 2  # 목록 1회 + 상세 2회


def test_ended_service_saved_inactive(conn, tmp_path):
    run(conn, tmp_path, make_fetch(2, end="20250101"))
    assert db.load_services(conn) == {}
    assert db.load_index(conn)[0] == []
    assert conn.execute("SELECT COUNT(*) FROM services WHERE active = 0").fetchone()[0] == 2


def test_one_bad_detail_does_not_abort(conn, tmp_path):
    stats, _ = run(conn, tmp_path, make_fetch(3, bad={"WLF00000002"}))
    assert stats["failed"] == ["WLF00000002"] and stats["stored"] == 2
    assert not (tmp_path / "raw" / "WLF00000002.xml").exists()


def test_key_never_in_raw_cache_or_output(conn, tmp_path):
    stats, _ = run(conn, tmp_path, make_fetch(2))
    assert KEY not in repr(stats)
    for f in (tmp_path / "raw").glob("*.xml"):
        assert KEY not in f.read_text(encoding="utf-8")


def test_quota_guard_class_is_exception():
    c = WelfareClient(KEY, fetch=lambda u, p: "<x/>", cap=0)
    with pytest.raises(QuotaGuardReached):
        c.detail("X")


def test_empty_sgg_inferred_from_dept(conn, tmp_path):
    def fetch(url, params):
        if url.endswith("LcgvWelfarelist"):
            return ("<wantedList><totalCount>1</totalCount><servList><servId>W1</servId><servNm>수리사업</servNm>"
                    "<ctpvNm>서울특별시</ctpvNm></servList></wantedList>")
        return ("<wantedDtl><servId>W1</servId><servNm>수리사업</servNm><ctpvNm>서울특별시</ctpvNm>"
                "<bizChrDeptNm>서울특별시 강북구 복지국 어르신·장애인과</bizChrDeptNm><sprtTrgtCn>x</sprtTrgtCn>"
                "<lastModYmd>20260101</lastModYmd></wantedDtl>")

    run(conn, tmp_path, fetch)
    assert db.load_services(conn)["W1"]["sgg"] == "강북구"
