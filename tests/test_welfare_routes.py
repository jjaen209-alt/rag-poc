import json
import logging

import pytest
from fastapi.testclient import TestClient

import ratelimit
import server
from welfare import agent as welfare_agent
from welfare import routes

SECRET = "저는 34세 한부모이고 비밀스러운 사정이 있습니다"


class FakeData:
    data = {"services": {}, "regions": {"서울특별시": ["강남구", "종로구"]}, "meta": [], "matrix": None}


@pytest.fixture
def client(monkeypatch):
    ratelimit.reset()
    monkeypatch.setattr(routes, "get_data", lambda: FakeData.data)
    monkeypatch.setattr(routes, "get_engine", lambda: {"client": object(), "retriever": object()})

    def fake_run(c, r, services, region, messages):
        yield {"type": "step", "tool": "search_services", "query": "q", "results": []}
        yield {"type": "result", "summary": "ok", "profile": {}, "cards": []}

    monkeypatch.setattr(welfare_agent, "run", fake_run)
    return TestClient(server.app)


def body(text="한부모입니다", sgg="강남구", ctpv="서울특별시", messages=None):
    return {"region": {"ctpv": ctpv, "sgg": sgg},
            "messages": messages if messages is not None else [{"role": "user", "content": text}]}


def test_regions_lists_only_indexed(client):
    r = client.get("/api/regions")
    assert r.status_code == 200 and r.json() == {"regions": {"서울특별시": ["강남구", "종로구"]}}


def test_find_streams_events_in_order(client):
    r = client.post("/api/find", json=body())
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in r.text.splitlines()]
    assert [e["type"] for e in events] == ["step", "result"]


def test_find_allows_missing_sgg(client):
    assert client.post("/api/find", json=body(sgg=None)).status_code == 200


def test_find_rejects_unindexed_region_422(client):
    assert client.post("/api/find", json=body(ctpv="부산광역시", sgg=None)).status_code == 422


def test_find_rejects_unknown_sgg_422(client):
    assert client.post("/api/find", json=body(sgg="해운대구")).status_code == 422


@pytest.mark.parametrize("messages", [
    [],
    [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}, {"role": "user", "content": "c"},
     {"role": "assistant", "content": "d"}],
    [{"role": "assistant", "content": "a"}],
    [{"role": "user", "content": "a"}, {"role": "user", "content": "b"}],
    [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}],
])
def test_find_rejects_bad_messages(client, messages):
    assert client.post("/api/find", json=body(messages=messages)).status_code == 422


@pytest.mark.parametrize("text", ["   ", "", "가" * 301])
def test_find_rejects_empty_and_long_text(client, text):
    assert client.post("/api/find", json=body(text=text)).status_code == 422


def test_find_accepts_valid_followup(client):
    msgs = [{"role": "user", "content": "한부모"}, {"role": "assistant", "content": "자녀 나이는요?"},
            {"role": "user", "content": "7살"}]
    assert client.post("/api/find", json=body(messages=msgs)).status_code == 200


def test_find_rate_limited_429(client, monkeypatch):
    monkeypatch.setattr(ratelimit, "PER_IP_LIMIT", 2)
    codes = [client.post("/api/find", json=body()).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_situation_text_not_logged(client, monkeypatch, caplog):
    def boom(c, r, services, region, messages):
        raise RuntimeError(messages[-1]["content"])
        yield

    monkeypatch.setattr(welfare_agent, "run", boom)
    with caplog.at_level(logging.DEBUG):
        r = client.post("/api/find", json=body(text=SECRET))
    assert SECRET not in caplog.text and SECRET not in r.text
    assert json.loads(r.text.splitlines()[-1])["type"] == "error"


def test_find_503_when_db_missing(monkeypatch, tmp_path):
    import config

    ratelimit.reset()
    routes._reset_state()
    monkeypatch.setattr(config, "WELFARE_DB_PATH", tmp_path / "missing.db")
    c = TestClient(server.app)
    assert c.post("/api/find", json=body()).status_code == 503
    assert c.get("/api/regions").status_code == 503


def test_existing_endpoints_still_work(monkeypatch):
    ratelimit.reset()
    c = TestClient(server.app)
    assert c.get("/api/health").json() == {"status": "ok"}
    assert c.post("/api/ask", json={"question": ""}).status_code == 422
    monkeypatch.setattr(server, "get_state", lambda: {"client": None, "retriever": None})
    monkeypatch.setattr(server.agent, "run", lambda *a, **k: iter([{"type": "final", "answer": "x"}]))
    r = c.post("/api/ask", json={"question": "질문"})
    assert r.status_code == 200 and json.loads(r.text.splitlines()[0])["type"] == "final"
