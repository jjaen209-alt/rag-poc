# 단일 에이전트 워크플로우 설계

## 개요

통일부 보도자료 RAG를 **단일 에이전트**로 구현했다. Claude가 직접 검색 도구를 호출하고
(Tool Calling), 마지막에 구조화된 JSON으로 답을 제출한다(구조화 출력).

| 요소 | 구현 |
|---|---|
| 데이터 파이프라인 | 공공데이터포털 API 수집 → 정제 → 청킹 → 임베딩 → SQLite 벡터DB (`ingest.py`) |
| 도구 1 `search_docs` | 의미 검색. `query`, `top_k`, `date_from`, `date_to` (`agent.py`, `rag.Retriever.search`) |
| 도구 2 `submit_answer` | 구조화 출력: `found`, `answer`, `citations[]` |
| 루프 | 최대 4단계. 마지막 단계는 `submit_answer`를 강제 |

## 워크플로우

```mermaid
flowchart TD
    Q["사용자 질문"] --> A{"Claude 판단<br/>(tool_choice: auto)"}
    A -- "자료와 무관한 질문/인사" --> S
    A -- "사실 질문" --> T["search_docs 호출<br/>query · top_k · 날짜 범위"]
    T --> V[("SQLite 벡터DB<br/>코사인 유사도 + 날짜 필터")]
    V --> R["번호 붙은 청크 반환<br/>[1] [2] ..."]
    R --> C{"근거가 충분한가?"}
    C -- "부족 (검색어/기간 조정)" --> T
    C -- "충분하거나 없음 확정" --> S["submit_answer<br/>found · answer · citations"]
    L{"4단계 도달?"} -. "강제" .-> S
    S --> O["구조화 출력 → UI<br/>답변 + 근거 청크"]
    T -.-> L
```

## 구조화 출력 스키마

```json
{
  "found": true,
  "answer": "한국어 답변. 근거 번호 [1] 포함",
  "citations": [1, 2]
}
```

서버(`agent._finalize`)는 `citations`를 실제 검색된 청크 번호로 검증해
(존재하지 않는 번호는 제거) 제목/작성일/본문과 함께 UI로 돌려준다.
`found=false`이면 근거를 노출하지 않는다.

## 시스템 구성

```mermaid
flowchart LR
    U["브라우저<br/>web/index.html"] -- "POST /api/ask<br/>NDJSON 스트림 (같은 도메인)" --> API
    subgraph API["FastAPI server.py (Vercel 함수)"]
        direction TB
        RL["요청 제한<br/>IP별·일일·질문 길이"] --> AG["agent.run()"]
        AG <--> TL["search_docs"]
        TL --> DB[("rag.db")]
    end
    AG <--> CL["Claude API"]
    API -- "step* → final" --> U
```

## 이벤트 스트림 (서버 → UI)

| type | 내용 |
|---|---|
| `step` | 검색 한 번 (`query`, `date_from`, `date_to`, 결과 번호/유사도) |
| `final` | 구조화 답변 (`found`, `answer`, `citations[]`) |
| `error` | API 오류 메시지 |

## 한계 / 개선

- 본문이 API가 주는 약 500자 요약이라 청크가 적다. 원문/첨부 접근이 가능하면 OCR·NLP 전처리를 추가한다.
- 단일 에이전트(도구 2개)다. 도구를 늘리거나 다중 에이전트로 확장할 수 있다.
