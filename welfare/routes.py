"""복지 찾기 API: GET /api/regions, POST /api/find (NDJSON 스트림).

상황 텍스트는 저장하지 않고, 어떤 로그에도 남기지 않는다(예외 내용도 노출·기록하지 않는다).
"""

import json
import threading
from pathlib import Path
from typing import Literal

import anthropic
import numpy as np
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import config
import ratelimit
from welfare import agent, db
from welfare.retrieval import WelfareRetriever

router = APIRouter()
MAX_USER_CHARS = 300
MAX_ASSISTANT_CHARS = 500
MAX_MESSAGES = 3

_lock = threading.Lock()
_state: dict = {}


def _reset_state() -> None:
    _state.clear()


def get_data() -> dict:
    """DB만 읽는다(모델 로드 없음). 지역 목록처럼 가벼운 요청은 이것만 쓴다."""
    if "data" not in _state:
        with _lock:
            if "data" not in _state:
                path = Path(config.WELFARE_DB_PATH)
                if not path.exists():
                    raise HTTPException(503, "복지 데이터가 아직 준비되지 않았습니다.")
                conn = db.connect(path)
                meta, matrix = db.load_index(conn)
                _state["data"] = {"services": db.load_services(conn), "regions": db.regions(conn),
                                  "meta": meta, "matrix": matrix}
                conn.close()
    return _state["data"]


def get_engine() -> dict:
    """임베딩 모델과 Claude 클라이언트를 첫 요청에서 지연 초기화한다."""
    data = get_data()
    if "engine" not in _state:
        with _lock:
            if "engine" not in _state:
                from fastembed import TextEmbedding

                config.MODEL_CACHE.mkdir(parents=True, exist_ok=True)
                model = TextEmbedding(model_name=config.EMBED_MODEL, cache_dir=str(config.MODEL_CACHE))
                embed = lambda t: np.array(list(model.embed([t])), dtype=np.float32)[0]  # noqa: E731
                _state["engine"] = {"client": anthropic.Anthropic(),
                                    "retriever": WelfareRetriever(data["meta"], data["matrix"], embed)}
    return _state["engine"]


class Region(BaseModel):
    ctpv: str = Field(min_length=1, max_length=40)
    sgg: str | None = Field(default=None, max_length=40)


class Msg(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_ASSISTANT_CHARS)


class FindRequest(BaseModel):
    region: Region
    messages: list[Msg] = Field(min_length=1, max_length=MAX_MESSAGES)


def _validate(body: FindRequest, regions: dict[str, list[str]]) -> None:
    def bad(msg: str):
        raise HTTPException(422, msg)

    if body.region.ctpv not in regions:
        bad("지원하지 않는 지역입니다.")
    if body.region.sgg and body.region.sgg not in regions[body.region.ctpv]:
        bad("지원하지 않는 시군구입니다.")
    for i, m in enumerate(body.messages):
        if m.role != ("user" if i % 2 == 0 else "assistant"):
            bad("대화 순서가 올바르지 않습니다.")
        if not m.content.strip():
            bad("내용을 입력하세요.")
        if m.role == "user" and len(m.content) > MAX_USER_CHARS:
            bad(f"상황 설명은 {MAX_USER_CHARS}자 이하로 입력하세요.")
    if body.messages[-1].role != "user":
        bad("마지막 메시지는 사용자 메시지여야 합니다.")


def _event(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False) + "\n"


@router.get("/api/regions")
def regions():
    return {"regions": get_data()["regions"]}


@router.post("/api/find")
def find(body: FindRequest, request: Request):
    data = get_data()
    _validate(body, data["regions"])
    ratelimit.check_limits(ratelimit.client_ip(request))
    engine = get_engine()
    region = {"ctpv": body.region.ctpv, "sgg": body.region.sgg or None}
    messages = [{"role": m.role, "content": m.content.strip()} for m in body.messages]

    def stream():
        try:
            for ev in agent.run(engine["client"], engine["retriever"], data["services"], region, messages):
                yield _event(ev)
        except Exception:  # 예외 메시지에 사용자 입력이 담길 수 있어 내용을 버린다
            yield _event({"type": "error", "message": agent.GENERIC_ERROR})

    return StreamingResponse(stream(), media_type="application/x-ndjson")
