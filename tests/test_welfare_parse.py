from pathlib import Path

from welfare import parse

FX = Path(__file__).parent / "fixtures"


def read(name):
    return (FX / name).read_text(encoding="utf-8")


def test_parse_list_total_and_items():
    total, items = parse.parse_list(read("list_seoul_p1.xml"))
    assert isinstance(total, int) and total > 0
    assert items and items[0]["serv_id"].startswith("WLF") and items[0]["name"]
    assert {"serv_id", "name", "ctpv", "sgg", "link"} <= set(items[0])


def test_parse_detail_real_sample():
    svc = parse.parse_detail(read("detail_WLF00000013.xml"))
    assert svc["serv_id"] == "WLF00000013"
    assert svc["ctpv"] == "서울특별시" and svc["sgg"] == ""
    assert svc["target"] and isinstance(svc["contacts"], list)
    assert svc["end_ymd"] == "99991231"
    assert any("02-2133-7334" in c for c in svc["contacts"])


def test_parse_detail_minimal_does_not_crash():
    svc = parse.parse_detail(read("detail_minimal.xml"))
    assert svc["serv_id"] == "WLF99999999" and svc["name"] == "최소 서비스"
    assert svc["target"] == "" and svc["contacts"] == [] and svc["links"] == [] and svc["sgg"] == ""


def test_is_active():
    assert parse.is_active("99991231", "20261212") is True
    assert parse.is_active("20250101", "20261212") is False
    assert parse.is_active("", "20261212") is True
    assert parse.is_active("20261212", "20261212") is True


def test_build_chunks_header_and_empty_sections():
    svc = parse.parse_detail(read("detail_WLF00000013.xml"))
    svc["benefit"] = ""
    chunks = parse.build_chunks(svc)
    assert chunks and all(t.startswith(f"[서울특별시] {svc['name']} · ") for _, t in chunks)
    assert "급여" not in [s for s, _ in chunks]


def test_header_includes_sgg_when_present():
    svc = parse.parse_detail(read("detail_minimal.xml"))
    svc.update(sgg="종로구", target="대상")
    assert parse.build_chunks(svc)[0][1].startswith("[서울특별시 종로구] 최소 서비스 · 개요·지원대상\n")


def test_build_chunks_long_text_split_keeps_header():
    svc = parse.parse_detail(read("detail_minimal.xml"))
    svc["target"] = "지원 대상은 다음과 같다. " * 200
    chunks = [t for s, t in parse.build_chunks(svc) if s == "개요·지원대상"]
    assert len(chunks) >= 2
    assert all(t.startswith("[서울특별시] 최소 서비스 · 개요·지원대상\n") for t in chunks)


def test_xml_with_entities_and_cdata():
    xml = ('<wantedDtl><servId>X1</servId><servNm>A &amp; B</servNm><ctpvNm>서울특별시</ctpvNm>'
           '<sprtTrgtCn><![CDATA[만 18세 <미만> 아동]]></sprtTrgtCn></wantedDtl>')
    svc = parse.parse_detail(xml)
    assert svc["name"] == "A & B" and svc["target"] == "만 18세 <미만> 아동"


def test_evidence_text_joins_sections():
    svc = {"target": "T", "criteria": "C", "benefit": "B", "apply_method": "A"}
    assert parse.evidence_text(svc) == "T\nC\nB\nA"


def test_infer_sgg_from_dept():
    assert parse.infer_sgg("서울특별시", "서울특별시 강북구 복지국 어르신·장애인과") == "강북구"
    assert parse.infer_sgg("서울특별시", "서울특별시 복지정책실 복지기획관 복지정책과") == ""
    assert parse.infer_sgg("서울특별시", "서울특별시 시민건강국 건강지원과") == ""
    assert parse.infer_sgg("서울특별시", "") == ""
    assert parse.infer_sgg("경기도", "경기도 수원시 복지국") == "수원시"


def test_normalize_sgg_drops_non_district_values():
    assert parse.normalize_sgg("강남구") == "강남구"
    assert parse.normalize_sgg("-") == ""
    assert parse.normalize_sgg("서울특별시교육청") == ""
    assert parse.normalize_sgg("") == ""


def test_two_char_districts_kept():
    assert parse.normalize_sgg("중구") == "중구"
    assert parse.infer_sgg("서울특별시", "서울특별시 중구 복지과") == "중구"
