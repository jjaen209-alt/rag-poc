# 통일부 보도자료 RAG PoC

공공데이터포털의 통일부 보도자료를 청크로 임베딩해 SQLite에 저장하고,
질문과 관련된 청크를 검색해 그 청크만 근거로 Claude가 답하는 로컬 RAG PoC입니다.

```
ingest.py: API 수집 → 청킹 → fastembed 임베딩 → SQLite(rag.db)
app.py   : Streamlit 채팅 → 질문 임베딩 → 코사인 top-k → Claude 답변
```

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

`rag.db`는 용량/재현성 때문에 저장소에 포함하지 않습니다. `ingest.py`로 다시 만드세요.
