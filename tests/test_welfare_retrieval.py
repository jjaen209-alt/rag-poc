import numpy as np

from welfare.retrieval import WelfareRetriever, region_match


def meta(chunk_id, serv_id, ctpv="서울특별시", sgg="", section="급여"):
    return {"chunk_id": chunk_id, "serv_id": serv_id, "section": section, "content": f"c{chunk_id}", "ctpv": ctpv, "sgg": sgg}


def retriever(metas, vecs, q):
    m = np.array(vecs, dtype=np.float32)
    m /= np.linalg.norm(m, axis=1, keepdims=True)
    return WelfareRetriever(metas, m, lambda text: np.array(q, dtype=np.float32))


def test_region_match_rules():
    assert region_match("서울특별시", "종로구", "서울특별시", "종로구")
    assert not region_match("서울특별시", "종로구", "서울특별시", "강남구")
    assert region_match("서울특별시", "종로구", "서울특별시", None)
    assert region_match("서울특별시", "종로구", "서울특별시", "")
    assert region_match("서울특별시", "", "서울특별시", "강남구")
    assert not region_match("부산광역시", "", "서울특별시", None)


def test_filters_region_before_ranking():
    r = retriever([meta(1, "A", sgg="종로구"), meta(2, "B", sgg="강남구")], [[1, 0], [0.6, 0.8]], [1, 0])
    out = r.search("q", "서울특별시", "강남구")
    assert [x["serv_id"] for x in out] == ["B"]


def test_groups_by_service_and_orders_by_best_chunk():
    r = retriever(
        [meta(1, "A", section="급여"), meta(2, "A", section="선정기준"), meta(3, "B")],
        [[0.2, 1], [1, 0.1], [0.6, 0.8]], [1, 0],
    )
    out = r.search("q", "서울특별시", None)
    assert [x["serv_id"] for x in out] == ["A", "B"]
    assert out[0]["score"] > out[1]["score"]
    assert out[0]["sections"] == ["선정기준", "급여"] and out[0]["snippet"] == "c2"


def test_empty_query_and_empty_region_return_empty():
    r = retriever([meta(1, "A")], [[1, 0]], [1, 0])
    assert r.search("   ", "서울특별시", None) == []
    assert r.search("q", "제주특별자치도", None) == []
    assert WelfareRetriever([], np.zeros((0, 2), dtype=np.float32), lambda t: np.zeros(2)).search("q", "서울특별시", None) == []


def test_k_limits_services_not_chunks():
    metas = [meta(i, f"S{i // 2}") for i in range(6)]
    r = retriever(metas, [[1, i * 0.1] for i in range(6)], [1, 0])
    assert len(r.search("q", "서울특별시", None, k=2)) == 2
