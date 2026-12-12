# 통일부 보도자료 RAG PoC

공공데이터포털의 통일부 보도자료를 청크로 임베딩해 SQLite에 저장하고,
질문과 관련된 청크를 검색해 그 청크만 근거로 Claude가 답하는 로컬 RAG PoC입니다.

```
ingest.py : API 수집 → 청킹 → fastembed 임베딩 → SQLite(rag.db)
agent.py  : Claude 에이전트 (search_docs 도구 호출 + submit_answer 구조화 출력)
server.py : FastAPI (API + web/ 정적 UI 서빙) → Vercel 배포
web/      : 정적 채팅 UI
app.py    : (로컬용) Streamlit 채팅 UI
```

워크플로우 설계: [docs/agent-workflow.md](docs/agent-workflow.md)

## 준비

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements-streamlit.txt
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

## 배포 (Vercel 단일 프로젝트)

`server.py`(FastAPI)가 API(`/api/*`)와 채팅 UI(`web/`)를 같은 도메인에서 서빙합니다.
Vercel이 루트의 `server.py`를 FastAPI 함수로 인식하고, `requirements.txt`(가벼운 서버용)를 설치합니다.

- 환경변수: `ANTHROPIC_API_KEY` 하나만 등록합니다 (`rag.db`를 그대로 쓰므로 `DATA_GO_KR_KEY`는 불필요).
- 임베딩 모델(약 220MB)은 첫 요청 때 `/tmp`로 내려받습니다. 인스턴스가 새로 뜬 뒤 첫 요청은 느릴 수 있습니다.
- Python 함수 번들 한도는 500MB입니다 (의존성 약 170MB + `rag.db`).
- Streamlit UI(`app.py`)는 로컬 전용이며 `requirements-streamlit.txt`로 설치합니다.

로컬 실행:

```bash
.venv\Scripts\python -m uvicorn server:app --port 8000     # http://127.0.0.1:8000
.venv\Scripts\streamlit run app.py                         # (선택) Streamlit UI
```

---

## 복지·지원금 찾기 (Welfare Finder)

지역을 고르고 상황을 적으면, 서울시 복지서비스(한국사회보장정보원 지자체복지서비스 API 395건)에서 Claude 에이전트가
**해당 가능 / 확인 필요 / 해당 안 됨**으로 판정하고 원문 근거와 신청 방법을 보여줍니다. 설계: `docs/superpowers/specs/2026-12-12-welfare-finder-design.md`,
흐름: `docs/welfare-agent-workflow.md`.

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m welfare.ingest --ctpv 서울특별시     # 수집(재개 가능, 하루 호출 상한 900). 결과: welfare.db (커밋됨)
uvicorn server:app --port 8000                  # http://localhost:8000/welfare.html
python -m pytest -q                             # 단위 테스트 (네트워크 없음)
python -m welfare.eval.run_eval                 # 골든 시나리오 14개 (실제 Claude 호출)
```

- 수집에는 `.env`의 `DATA_GO_KR_KEY`, 서비스에는 `ANTHROPIC_API_KEY`가 필요합니다. 원본 XML 캐시(`data/raw/`)는 커밋하지 않습니다.
- 안티목표: 자격이 불확실한데 단정하지 않기. 소득·재산 기준은 계산하지 않고 항상 "확인 필요". 서버가 지어낸 서비스 ID를 제거하고, 근거 인용이 원문에 없으면 `likely`를 `check`로 강등합니다.
- 개인정보: 입력한 상황은 저장하거나 로그에 남기지 않습니다(답변 생성을 위해 Anthropic API로 전송됩니다).

### AWS Lightsail 배포 (2026-12-12)

- 서울 리전 Lightsail Ubuntu 24.04, 2GB($12/월), `http://43.203.252.0/welfare.html`. 임베딩 모델은 설치 때 미리 받아 첫 요청 지연이 없다(요청당 약 16초).
- 만드는 법: `deploy/lightsail-launch.sh.template`의 `<...>`를 채워 인스턴스 생성 시 "Launch script"에 넣는다. 서비스는 systemd(`welfare`)로 80포트에서 실행되고, 요청 로그는 남기지 않는다(`--no-access-log`).
- 알려진 한계: HTTPS가 없다(도메인·인증서 필요). 요청 제한은 인스턴스 메모리 기준이고, 비용 상한은 Anthropic 콘솔의 월 사용 한도로 건다.
- 코드 갱신: 인스턴스에서 `cd /home/app/rag-poc && sudo -u app git pull` 후 `sudo systemctl restart welfare` (저장소가 비공개라 읽기 키를 다시 등록해야 한다).
