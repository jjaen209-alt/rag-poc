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

`rag.db`(약 0.5MB)는 Streamlit Cloud 배포를 위해 저장소에 포함합니다. 데이터를 갱신하려면 `ingest.py`를 다시 실행하세요.

## Streamlit Community Cloud 배포

Secrets(앱 설정 > Secrets)에 아래를 등록합니다. 최상위 키는 환경변수로도 노출되어 `config.py`가 그대로 읽습니다.

```toml
ANTHROPIC_API_KEY = "..."
```

배포 환경에서는 `rag.db`를 그대로 사용하므로 `DATA_GO_KR_KEY`는 필요 없습니다(재수집할 때만 필요).
