# 복지 찾기 에이전트 워크플로우

```mermaid
flowchart LR
    subgraph OFFLINE["수집 (미리 1회)"]
        A[지자체복지서비스 API<br/>목록 + 상세] --> B[원본 XML 캐시]
        B --> C[섹션별 청킹]
        C --> D[fastembed 임베딩]
        D --> E[(welfare.db)]
    end
    subgraph ONLINE["서비스"]
        U[지역 폼 + 자연어 상황] --> API[POST /api/find]
        API --> AG[Claude 에이전트 최대 6단계]
        AG <--> E
        AG --> R[판정 카드]
    end
```

```mermaid
flowchart TD
    S([지역 + 상황]) --> T1[search_services<br/>지역은 서버가 고정]
    T1 --> T2[get_service_detail<br/>검색된 ID만 조회 가능]
    T2 --> Q{정보 부족?}
    Q -- 예, 첫 질문 --> N[need_info 1회] --> S
    Q -- 아니오 --> SUB[submit_result]
    SUB --> V{서버 검증}
    V --> V1[검색 안 된 ID 제거]
    V --> V2[근거 인용 원문 대조]
    V --> V3[missing 있으면 likely를 check로]
    V1 & V2 & V3 --> CARD[카드: 신청방법·문의처·링크는 DB 값]
```
