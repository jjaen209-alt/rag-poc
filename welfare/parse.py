"""복지 API XML 파싱과 청크 생성."""

import re
import xml.etree.ElementTree as ET

import config

SPLIT_LIMIT = config.CHUNK_SIZE * 2


def _t(el: ET.Element, tag: str) -> str:
    n = el.find(tag)
    return (n.text or "").strip() if n is not None and n.text else ""


def parse_list(xml: str) -> tuple[int, list[dict]]:
    root = ET.fromstring(xml)
    total = int(_t(root, "totalCount") or 0)
    items = [
        {
            "serv_id": _t(i, "servId"),
            "name": _t(i, "servNm"),
            "ctpv": _t(i, "ctpvNm"),
            "sgg": _t(i, "sggNm"),
            "link": _t(i, "servDtlLink"),
        }
        for i in root.findall("servList")
    ]
    return total, [i for i in items if i["serv_id"]]


def parse_detail(xml: str) -> dict:
    root = ET.fromstring(xml)
    contacts = []
    for c in root.findall("inqplCtadrList"):
        name, cn = _t(c, "wlfareInfoReldNm"), _t(c, "wlfareInfoReldCn")
        if name or cn:
            contacts.append(f"{name} {cn}".strip())
    return {
        "serv_id": _t(root, "servId"),
        "name": _t(root, "servNm"),
        "ctpv": _t(root, "ctpvNm"),
        "sgg": _t(root, "sggNm"),
        "dept": _t(root, "bizChrDeptNm"),
        "life_tags": _t(root, "lifeNmArray"),
        "household_tags": _t(root, "trgterIndvdlNmArray"),
        "theme_tags": _t(root, "intrsThemaNmArray"),
        "digest": _t(root, "servDgst"),
        "target": _t(root, "sprtTrgtCn"),
        "criteria": _t(root, "slctCritCn"),
        "benefit": _t(root, "alwServCn"),
        "apply_method": _t(root, "aplyMtdCn"),
        "contacts": contacts,
        "links": [],  # 복지로 상세 링크는 목록 응답에서 채운다 (ingest)
        "begin_ymd": _t(root, "enfcBgngYmd"),
        "end_ymd": _t(root, "enfcEndYmd"),
        "updated_ymd": _t(root, "lastModYmd"),
    }


def normalize_sgg(sgg: str) -> str:
    """시군구가 아닌 값("-", 교육청 등)은 빈값(광역)으로 본다."""
    sgg = (sgg or "").strip()
    return sgg if len(sgg) >= 2 and sgg[-1] in "구군시" and not sgg.endswith("교육청") else ""


def infer_sgg(ctpv: str, dept: str) -> str:
    """목록의 시군구가 비어 있어도 담당부서가 "시도 OO구 …"이면 그 OO구 서비스로 본다."""
    parts = dept.split()
    if len(parts) >= 2 and parts[0] == ctpv and len(parts[1]) >= 2 and parts[1][-1] in "구군시":
        return parts[1]
    return ""


def is_active(end_ymd: str, today: str) -> bool:
    return not end_ymd or end_ymd == "99991231" or end_ymd >= today


def split_text(text: str, limit: int = SPLIT_LIMIT) -> list[str]:
    """문장/줄 경계에서 limit 글자 이하로 나눈다."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    pieces = [p for p in re.split(r"(?<=[.!?。])\s+|\n+", text) if p]
    out, cur = [], ""
    for p in pieces:
        while len(p) > limit:  # 경계 없는 긴 문자열은 강제로 자른다
            if cur:
                out.append(cur)
                cur = ""
            out.append(p[:limit])
            p = p[limit:]
        if cur and len(cur) + 1 + len(p) > limit:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}".strip()
    if cur:
        out.append(cur)
    return out


def build_chunks(svc: dict) -> list[tuple[str, str]]:
    region = f"{svc['ctpv']} {svc['sgg']}".strip()
    overview = "\n".join(x for x in (svc.get("digest"), svc.get("target")) if x)
    sections = [
        ("개요·지원대상", overview),
        ("선정기준", svc.get("criteria", "")),
        ("급여", svc.get("benefit", "")),
        ("신청방법", svc.get("apply_method", "")),
    ]
    out = []
    for section, body in sections:
        for piece in split_text(body or ""):
            out.append((section, f"[{region}] {svc['name']} · {section}\n{piece}"))
    return out


def evidence_text(svc: dict) -> str:
    return "\n".join([svc.get("target", ""), svc.get("criteria", ""), svc.get("benefit", ""), svc.get("apply_method", "")])
