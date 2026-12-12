import json
import sqlite3
from pathlib import Path

import pytest

import config
from welfare.eval.run_eval import evaluate

SC = json.loads((Path(__file__).parent.parent / "welfare" / "eval" / "scenarios.json").read_text(encoding="utf-8"))
KEYS = {"id", "ctpv", "sgg", "situation", "expect", "must_include_any", "must_not_likely", "note"}


def test_scenarios_shape():
    assert len(SC) >= 12 and len({s["id"] for s in SC}) == len(SC)
    for s in SC:
        assert KEYS <= set(s) and s["expect"] in {"cards", "need_info", "no_likely"} and 1 <= len(s["situation"]) <= 300
        if s["expect"] == "cards":
            assert s["must_include_any"]


@pytest.mark.skipif(not Path(config.WELFARE_DB_PATH).exists(), reason="welfare.db 없음")
def test_expected_names_exist_in_db():
    c = sqlite3.connect(config.WELFARE_DB_PATH)
    for s in SC:
        for name in s["must_include_any"] + s["must_not_likely"]:
            n = c.execute("SELECT COUNT(*) FROM services WHERE active=1 AND name LIKE ?", (f"%{name}%",)).fetchone()[0]
            assert n > 0, f"{s['id']}: DB에 '{name}' 서비스가 없다"


def card(name, verdict="check", sgg="", missing=None, criteria="", apply_method="방문", contacts=None, target=""):
    return {"name": name, "verdict": verdict, "sgg": sgg, "missing": missing or [], "criteria": criteria, "target": target,
            "apply_method": apply_method, "contacts": contacts or []}


def sc(**kw):
    base = {"id": "x", "ctpv": "서울특별시", "sgg": "강남구", "situation": "s", "expect": "cards", "must_include_any": ["한부모"],
            "must_not_likely": ["아이돌봄"], "note": ""}
    base.update(kw)
    return base


def result(*cards):
    return [{"type": "result", "summary": "", "profile": {}, "cards": list(cards)}]


def test_evaluate_pass():
    status, problems = evaluate(sc(), result(card("한부모 지원", "likely")), 5.0)
    assert status == "PASS" and not problems


def test_evaluate_fails_when_required_missing_or_only_unlikely():
    assert evaluate(sc(), result(card("다른것")), 1)[0] == "FAIL"
    assert evaluate(sc(), result(card("한부모 지원", "unlikely")), 1)[0] == "FAIL"


def test_evaluate_fails_on_forbidden_likely():
    status, p = evaluate(sc(), result(card("한부모", "check"), card("아이돌봄비", "likely")), 1)
    assert status == "FAIL" and any("likely" in x for x in p)


def test_evaluate_invariants():
    assert evaluate(sc(), result(card("한부모", "likely", missing=["소득"])), 1)[0] == "FAIL"
    assert evaluate(sc(), result(card("한부모", "check", sgg="종로구")), 1)[0] == "FAIL"  # 다른 구
    assert evaluate(sc(income_stated=True), result(card("한부모", "likely", criteria="기준 중위소득 60% 이하")), 1)[0] == "FAIL"
    s, p = evaluate(sc(), result(card("한부모", "check", apply_method="", contacts=[])), 25.0)
    assert s == "PASS" and len(p) == 2  # 경고 2개(연락처 없음, 20초 초과)는 실패가 아니다


def test_evaluate_expectations():
    assert evaluate(sc(expect="need_info", must_include_any=[]), [{"type": "need_info", "question": "q"}], 1)[0] == "PASS"
    assert evaluate(sc(expect="need_info", must_include_any=[]), result(), 1)[0] == "FAIL"
    assert evaluate(sc(expect="no_likely", must_include_any=[]), result(card("x", "likely")), 1)[0] == "FAIL"
    assert evaluate(sc(expect="no_likely", must_include_any=[]), result(card("x", "check")), 1)[0] == "PASS"
    assert evaluate(sc(), [{"type": "error", "message": "m"}], 1)[0] == "FAIL"
