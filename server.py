"""FastAPI 백엔드 (Render 배포용). Streamlit 앱과 같은 rag.py / rag.db를 재사용한다.

    uvicorn server:app --host 0.0.0.0 --port 8000
"""

import json
import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

import anthropic
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastembed import TextEmbedding
from pydantic import BaseModel, Field

import agent
import config
import db
import rag

# 공개 엔드포인트가 Claude 비용을 쓰므로 남용을 막는다.
PER_IP_LIMIT = int(os.environ.get("PER_IP_LIMIT", "15"))  # 윈도우당 IP별 요청 수
WINDOW_SEC = int(os.environ.get("WINDOW_SEC", "600"))  # 10분
DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", "500"))  # 하루 전체 요청 수
MAX_QUESTION_CHARS = 300

# 기본은 vercel.app 과 localhost 만 허용. 배포 후 ALLOWED_ORIGINS 로 정확한 도메인을 지정해 좁힌다.
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
ALLOWED_ORIGIN_REGEX = None if ALLOWED_ORIGINS else r"https://[a-z0-9-]+\.vercel\.app|http://(localhost|127\.0\.0\.1):\d+"

state: dict = {}
hits_by_ip: dict[str, deque] = defaultdict(deque)
daily = {"day": "", "count": 0}


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = db.connect()
    meta, matrix = db.load_index(conn)
    conn.close()
    embedder = TextEmbedding(model_name=config.EMBED_MODEL, cache_dir=str(config.MODEL_CACHE))
    state["retriever"] = rag.Retriever(meta, matrix, embedder)
    state["client"] = anthropic.Anthropic()
    state["docs"] = len({m["url"] for m in meta})
    yield


app = FastAPI(title="RAG PoC API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=ALLOWED_ORIGIN_REGEX,
    allow_methods=["GET", "POST"],
    allow_headers=["content-type"],
)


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
    r: rag.Retriever = state["retriever"]
    return {
        "docs": state["docs"],
        "chunks": len(r.meta),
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
    retriever: rag.Retriever = state["retriever"]

    def stream():  # NDJSON: step* -> final  (오류 시 error)
        try:
            for ev in agent.run(state["client"], retriever, question, body.top_k):
                yield event(ev)
        except anthropic.APIError as e:
            yield event({"type": "error", "message": f"답변 생성 중 오류가 발생했습니다: {type(e).__name__}"})

    return StreamingResponse(stream(), media_type="application/x-ndjson")
