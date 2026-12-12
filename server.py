"""FastAPI 앱 (Vercel 서버리스 / 로컬 공용). API(/api/*)와 정적 채팅 UI(web/)를 같은 도메인에서 서빙한다.

    uvicorn server:app --port 8000      # 로컬: http://127.0.0.1:8000
"""

import json
import threading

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
from ratelimit import check_limits, client_ip
from welfare import routes as welfare_routes

MAX_QUESTION_CHARS = 300

state: dict = {}
state_lock = threading.Lock()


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


app.include_router(welfare_routes.router)

# 정적 채팅 UI. API 라우트보다 뒤에 마운트해야 /api/* 가 가려지지 않는다.
app.mount("/", StaticFiles(directory=str(config.BASE_DIR / "web"), html=True), name="web")
