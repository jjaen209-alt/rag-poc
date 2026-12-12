"""복지서비스 수집: 목록 -> 상세(원본 XML 캐시) -> 파싱 -> 섹션 청크 임베딩 -> SQLite.

재개 가능: data/raw/{servId}.xml 이 있으면 API를 부르지 않는다. 호출 상한에 닿으면 정상 종료한다.
"""

import argparse
import math
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import date
from pathlib import Path

import numpy as np

import config
from welfare import db, parse
from welfare.api import QuotaGuardReached, WelfareClient


def _store(conn, svc: dict, embed: Callable[[list[str]], np.ndarray]) -> bool:
    """서비스와 청크를 한 트랜잭션으로 저장한다. 이미 완전히 저장돼 있으면 건너뛴다(저장했으면 True).

    임베딩을 먼저 계산하고 DB를 건드리므로, 도중에 실패·중단돼도 청크 없는 서비스가 남지 않는다.
    """
    row = conn.execute("SELECT updated_ymd, active, sgg FROM services WHERE serv_id = ?", (svc["serv_id"],)).fetchone()
    chunks = parse.build_chunks(svc) if svc["active"] else []
    if row and row["updated_ymd"] == svc["updated_ymd"] and bool(row["active"]) == svc["active"] and row["sgg"] == svc["sgg"]:
        has = conn.execute("SELECT COUNT(*) FROM chunks WHERE serv_id = ?", (svc["serv_id"],)).fetchone()[0]
        if has or not chunks:
            return False
    vectors = embed([t for _, t in chunks]) if chunks else []
    with conn:  # 실패하면 롤백, 성공하면 한 번에 커밋
        db.upsert_service(conn, svc, commit=False)
        for (section, text), vec in zip(chunks, vectors):
            db.insert_chunk(conn, svc["serv_id"], section, text, vec, commit=False)
    return True


def ingest(
    ctpv: str,
    client: WelfareClient,
    conn,
    embed: Callable[[list[str]], np.ndarray],
    raw_dir: Path,
    today: str,
) -> dict:
    stats = {"listed": 0, "fetched": 0, "cached": 0, "stored": 0, "failed": [], "stopped_by_guard": False}
    raw_dir.mkdir(parents=True, exist_ok=True)
    items: list[dict] = []
    try:
        total, first = parse.parse_list(client.list_page(ctpv, 1))
        items.extend(first)
        for page in range(2, math.ceil(total / 100) + 1):
            items.extend(parse.parse_list(client.list_page(ctpv, page))[1])
    except QuotaGuardReached:
        stats["stopped_by_guard"] = True
    stats["listed"] = len(items)

    for item in items:
        sid = item["serv_id"]
        path = raw_dir / f"{sid}.xml"
        try:
            if path.exists():
                xml, fresh = path.read_text(encoding="utf-8"), False
            else:
                xml, fresh = client.detail(sid), True
            svc = parse.parse_detail(xml)
            if svc["serv_id"] != sid:
                raise ValueError("응답에 서비스 ID가 없음")
        except QuotaGuardReached:
            stats["stopped_by_guard"] = True
            break
        except (ET.ParseError, ValueError, RuntimeError):
            stats["failed"].append(sid)
            continue
        if fresh:
            path.write_text(xml, encoding="utf-8")
            stats["fetched"] += 1
        else:
            stats["cached"] += 1
        svc["ctpv"] = svc["ctpv"] or item["ctpv"]
        svc["sgg"] = parse.normalize_sgg(svc["sgg"] or item["sgg"]) or parse.infer_sgg(svc["ctpv"], svc["dept"])
        svc["links"] = [item["link"]] if item["link"] else []
        svc["active"] = parse.is_active(svc["end_ymd"], today)
        try:
            if _store(conn, svc, embed):
                stats["stored"] += 1
        except Exception:  # 임베딩 등 한 건의 실패가 전체 수집을 멈추지 않게 한다 (다음 실행에서 재시도)
            stats["failed"].append(sid)
    return stats


def _make_embedder() -> Callable[[list[str]], np.ndarray]:
    from fastembed import TextEmbedding

    model = TextEmbedding(config.EMBED_MODEL, cache_dir=str(config.MODEL_CACHE))
    return lambda texts: np.array(list(model.embed(texts)), dtype=np.float32)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctpv", default="서울특별시")
    ap.add_argument("--cap", type=int, default=900)
    args = ap.parse_args()
    client = WelfareClient(config.data_go_kr_key(), cap=args.cap)
    conn = db.connect()
    stats = ingest(args.ctpv, client, conn, _make_embedder(), config.WELFARE_RAW_DIR, date.today().strftime("%Y%m%d"))
    print(f"API 호출 {client.calls}회 / 상한 {args.cap}")
    print({k: (v if k != "failed" else f"{len(v)}건 {v[:10]}") for k, v in stats.items()})
    if stats["stopped_by_guard"]:
        print("호출 상한에 도달해 중단했습니다. 같은 명령을 다시 실행하면 이어서 진행합니다.")


if __name__ == "__main__":
    main()
