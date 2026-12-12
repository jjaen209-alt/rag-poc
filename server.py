"""FastAPI 앱 (Vercel 서버리스 / 로컬 공용). API(/api/*)와 정적 채팅 UI(web/)를 같은 도메인에서 서빙한다.

    uvicorn server:app --port 8000      # 로컬: http://127.0.0.1:8000
"""

import json
import os
import threading
import time
from collections import defaultdict, deque

import anthropic
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastembed import TextEmbedding
from pydantic import BaseModel, Field

import agent
import config
import db
import rag

# 공개 엔드포인트가 Claude 비용을 쓰므로 남용을 막는다. (서버리스 인스턴스별 메모리 기준의 best-effort)
PER_IP_LIMIT = int(os.environ.get("PER_IP_LIMIT", "15"))  # 윈도우당 IP별 요청 수
WINDOW_SEC = int(os.environ.get("WINDOW_SEC", "600"))  # 10분
DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", "300"))  # 인스턴스당 하루 요청 수
MAX_QUESTION_CHARS = 300

state: dict = {}
state_lock = threading.Lock()
hits_by_ip: dict[str, deque] = defaultdict(deque)
daily = {"day": "", "count": 0}


def get_state() -> dict:
    """서버리스에서는 lifespan 대신 첫 요청에서 지연 초기화한다 (임베딩 모델 로드 포함)."""
    if "retriever" not in state:
        with state_lock:
            if "retriever" not in state:
                conn = db.connect()
                meta, matrix = db.load_index(conn)
                conn.close()
                config.MODEL_CACHE.mkdir(parents=True, exist_ok=True)
                embedder = TextEmbedding(model_name=config.EMBED_MODEL, cache_dir=str(config.MODEL_CACHE))
                state["docs"] = len({m["url"] for m in meta})
                state["client"] = anthropic.Anthropic()
                state["retriever"] = rag.Retriever(meta, matrix, embedder)
    return state


app = FastAPI(title="RAG PoC")


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    top_k: int = Field(default=config.DEFAULT_TOP_K, ge=1, le=8)


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


def check_limits(ip: str) -> None:
    now = time.time()
    q = hits_by_ip[ip]
    while q and now - q[0] > WINDOW_SEC:
        q.popleft()
    if len(q) >= PER_IP_LIMIT:
        raise HTTPException(429, f"요청이 너무 많습니다. {WINDOW_SEC // 60}분 뒤에 다시 시도하세요.")
    today = time.strftime("%Y-%m-%d")
    if daily["day"] != today:
        daily.update(day=today, count=0)
    if daily["count"] >= DAILY_LIMIT:
        raise HTTPException(429, "오늘 사용 가능한 요청 수를 모두 사용했습니다. 내일 다시 시도하세요.")
    q.append(now)
    daily["count"] += 1


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/info")
def info():
    s = get_state()
    return {
        "docs": s["docs"],
        "chunks": len(s["retriever"].meta),
        "embed_model": config.EMBED_MODEL.split("/")[-1],
        "llm": config.CLAUDE_MODEL,
    }


def event(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False) + "\n"


@app.post("/api/ask")
def ask(body: AskRequest, request: Request):
    check_limits(client_ip(request))
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "질문을 입력하세요.")
    s = get_state()

    def stream():  # NDJSON: step* -> final  (오류 시 error)
        try:
            for ev in agent.run(s["client"], s["retriever"], question, body.top_k):
                yield event(ev)
        except anthropic.APIError as e:
            yield event({"type": "error", "message": f"답변 생성 중 오류가 발생했습니다: {type(e).__name__}"})

    return StreamingResponse(stream(), media_type="application/x-ndjson")


# 정적 채팅 UI. API 라우트보다 뒤에 마운트해야 /api/* 가 가려지지 않는다.
app.mount("/", StaticFiles(directory=str(config.BASE_DIR / "web"), html=True), name="web")
