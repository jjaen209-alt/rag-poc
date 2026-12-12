# 통일부 보도자료 RAG PoC

공공데이터포털의 통일부 보도자료를 청크로 임베딩해 SQLite에 저장하고,
질문과 관련된 청크를 검색해 그 청크만 근거로 Claude가 답하는 로컬 RAG PoC입니다.

```
ingest.py : API 수집 → 청킹 → fastembed 임베딩 → SQLite(rag.db)
agent.py  : Claude 에이전트 (search_docs 도구 호출 + submit_answer 구조화 출력)
server.py : FastAPI 백엔드 (Render)   ← web/ 프론트(Vercel)가 호출
web/      : 정적 채팅 UI (Vercel)
app.py    : (로컬용) Streamlit 채팅 UI
```

워크플로우 설계: [docs/agent-workflow.md](docs/agent-workflow.md)

## 준비

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

`.env` (커밋되지 않음)에 키를 넣습니다.

```
ANTHROPIC_API_KEY=...
DATA_GO_KR_KEY=...      # 공공데이터포털 '통일부 보도자료 조회 서비스' 활용신청 후 발급
```

## 실행

```bash
.venv\Scripts\python ingest.py --count 40   # rag.db 생성 (최초 1회)
.venv\Scripts\streamlit run app.py
```

`rag.db`(약 0.5MB)는 Streamlit Cloud 배포를 위해 저장소에 포함합니다. 데이터를 갱신하려면 `ingest.py`를 다시 실행하세요.

## 배포 (프론트 Vercel + 백엔드 Render)

**백엔드 (Render)**: `render.yaml` 블루프린트 사용. 환경변수 `ANTHROPIC_API_KEY`만 등록합니다
(`rag.db`를 그대로 쓰므로 `DATA_GO_KR_KEY`는 필요 없음). 빌드 때 임베딩 모델을 `.model_cache`에 미리 받습니다.

**프론트 (Vercel)**: Root Directory를 `web`으로 지정하고, `web/config.js`의 `API_BASE`를
Render 서비스 주소로 바꿉니다.

로컬 실행:

```bash
.venv\Scripts\python -m uvicorn server:app --port 8000
.venv\Scripts\python -m http.server 3000 --directory web
```
