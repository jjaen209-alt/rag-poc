"""수집 -> 청킹 -> 임베딩 -> SQLite 저장. 최초 1회 (또는 재구축 시) 실행한다.

    python ingest.py            # DOC_COUNT건 수집해 DB 재구축
    python ingest.py --count 20
"""

import argparse
import datetime as dt
import os
import re
from urllib.parse import unquote

import numpy as np
import requests
from fastembed import TextEmbedding

import config
import db


def clean(text: str) -> str:
    text = (text or "").replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    text = re.sub(r"\.{3}$|…$", "", text).strip()  # API가 잘라 보낸 말줄임 제거
    return text


def fetch_documents(count: int) -> list[dict]:
    key = os.environ.get("DATA_GO_KR_KEY")
    if not key:
        raise SystemExit("DATA_GO_KR_KEY가 rag-poc/.env에 없습니다.")
    params = {
        "ServiceKey": unquote(key),  # 인코딩된 키를 requests가 다시 인코딩하므로 먼저 풀어준다
        "pageNo": 1,
        "numOfRows": count,
        "bgng_ymd": "20230101",
        "end_ymd": dt.date.today().strftime("%Y%m%d"),
    }
    r = requests.get(config.API_URL, params=params, timeout=60)
    r.raise_for_status()
    data = r.json()
    if data.get("resultCode") != "0":
        raise SystemExit(f"API 오류: {data.get('resultCode')} {data.get('resultMsg')}")
    items = data.get("items") or []
    if isinstance(items, dict):
        items = [items]
    docs = []
    for it in items:
        content = clean(it.get("cn", ""))
        title = clean(it.get("sj", ""))
        if not title or len(content) < 30:
            continue
        docs.append(
            {
                "title": title,
                "dept": None if it.get("dept") in (None, "None", "") else it["dept"],
                "url": it.get("url") or f"unikorea:{title}",
                "wrt_ymd": it.get("wrt_ymd", ""),
                "content": content,
            }
        )
    return docs


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """글자 수 기준 슬라이딩 윈도우. 문장 경계(공백)에서 자르려고 시도한다."""
    if len(text) <= size:
        return [text]
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = text.rfind(" ", start + size // 2, end)
            if cut != -1:
                end = cut
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=config.DOC_COUNT)
    args = ap.parse_args()

    print(f"[1/4] 공공데이터포털에서 보도자료 {args.count}건 수집 중...")
    docs = fetch_documents(args.count)
    print(f"      수집 {len(docs)}건 (본문 30자 미만 제외)")

    print("[2/4] 청킹...")
    plan = []  # (doc, [chunk_text...])
    for d in docs:
        # 제목을 각 청크 앞에 붙여 검색 품질을 높인다
        parts = chunk_text(d["content"], config.CHUNK_SIZE, config.CHUNK_OVERLAP)
        plan.append((d, [f"[{d['title']}] {p}" for p in parts]))
    total = sum(len(c) for _, c in plan)
    print(f"      청크 {total}개")

    print(f"[3/4] 임베딩 ({config.EMBED_MODEL}) - 첫 실행 시 모델 다운로드 약 220MB")
    model = TextEmbedding(model_name=config.EMBED_MODEL)
    texts = [t for _, chunks in plan for t in chunks]
    vecs = np.array(list(model.embed(texts)), dtype=np.float32)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)  # 정규화 -> 내적 = 코사인 유사도

    print("[4/4] SQLite 저장...")
    conn = db.connect()
    db.reset(conn)
    i = 0
    for d, chunks in plan:
        doc_id = db.insert_document(conn, d)
        if not doc_id:  # url 중복
            i += len(chunks)
            continue
        for idx, text in enumerate(chunks):
            db.insert_chunk(conn, doc_id, idx, text, vecs[i])
            i += 1
    conn.commit()
    n_docs, n_chunks = db.counts(conn)
    print(f"완료: 문서 {n_docs}건, 청크 {n_chunks}개 -> {config.DB_PATH.name}")


if __name__ == "__main__":
    main()
