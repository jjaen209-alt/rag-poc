"""단일 RAG 에이전트: Claude가 검색 도구를 직접 호출하고, 구조화된 답변을 제출한다.

워크플로우 (docs/agent-workflow.md 참고)
    질문 -> [Claude 판단] -> search_docs 호출 (필요하면 검색어/날짜를 바꿔 반복)
         -> 결과 검토 -> submit_answer (found / answer / citations) 로 구조화 출력

run() 은 UI가 진행 상황을 보여줄 수 있도록 이벤트(dict)를 하나씩 yield 한다.
"""

from collections.abc import Iterator

import anthropic

import config
import rag

MAX_STEPS = 4  # 마지막 단계에서는 submit_answer 를 강제한다

SYSTEM = """당신은 통일부 보도자료 검색 에이전트입니다. 사실을 묻는 질문에는 반드시 search_docs 도구로 먼저 근거를 찾습니다.

규칙:
- 첫 검색 결과가 부족하면 검색어를 바꾸거나 날짜 범위(date_from/date_to)를 좁혀 다시 검색할 수 있습니다. 같은 검색어를 반복하지 마세요.
- 검색 결과에 있는 내용만 근거로 답하세요. 외부 지식이나 추측으로 보충하지 마세요.
- 결과에 관련 내용이 없으면 found=false 로 제출하고, answer 에는 "제공된 자료에서 해당 내용을 찾지 못했습니다."라고 쓰세요.
- 인사말이나 자료와 무관한 질문에는 검색하지 말고 바로 found=false 로 짧게 안내하세요.
- 답변은 한국어로 간결하게 쓰고, 근거로 쓴 결과의 번호를 문장 끝에 [1], [2] 형태로 표시하세요.
- 마지막에는 반드시 submit_answer 도구로 최종 답변을 제출하세요."""

TOOLS = [
    {
        "name": "search_docs",
        "description": (
            "통일부 보도자료 청크를 의미 기반으로 검색한다. 결과는 번호가 붙은 청크 목록이다. "
            "특정 기간의 자료를 찾을 때는 date_from/date_to 로 작성일 범위를 지정한다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "검색어 또는 질문 (한국어 자연어)"},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 6, "description": "가져올 청크 수 (기본 4)"},
                "date_from": {"type": "string", "description": "작성일 시작, YYYYMMDD (선택)"},
                "date_to": {"type": "string", "description": "작성일 끝, YYYYMMDD (선택)"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "submit_answer",
        "description": "검색 결과를 바탕으로 최종 답변을 구조화해 제출한다. 대화를 끝내는 마지막 호출이다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "found": {"type": "boolean", "description": "검색 결과에서 답의 근거를 찾았는지"},
                "answer": {"type": "string", "description": "한국어 답변. 근거 번호를 [1] 형태로 포함"},
                "citations": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "답변에 실제로 사용한 검색 결과 번호 목록",
                },
            },
            "required": ["found", "answer", "citations"],
        },
    },
]


def _compact(hit: dict, n: int) -> dict:
    return {
        "n": n,
        "title": hit["title"],
        "wrt_ymd": hit["wrt_ymd"],
        "url": hit["url"],
        "content": hit["content"],
        "score": hit["score"],
    }


def _clean_date(value) -> str | None:
    v = "".join(ch for ch in str(value or "") if ch.isdigit())
    return v if len(v) == 8 else None


def run(
    client: anthropic.Anthropic,
    retriever: rag.Retriever,
    question: str,
    default_top_k: int = config.DEFAULT_TOP_K,
) -> Iterator[dict]:
    registry: dict[int, dict] = {}  # chunk_id -> 번호가 매겨진 출처
    messages: list[dict] = [{"role": "user", "content": question}]

    for step in range(MAX_STEPS):
        kwargs = dict(
            model=config.CLAUDE_MODEL,
            max_tokens=1024,
            system=SYSTEM,
            tools=TOOLS,
            messages=messages,
        )
        if step == MAX_STEPS - 1:
            kwargs["tool_choice"] = {"type": "tool", "name": "submit_answer"}
        resp = client.messages.create(**kwargs)

        uses = [b for b in resp.content if b.type == "tool_use"]
        messages.append({"role": "assistant", "content": resp.content})

        if not uses:  # 도구 없이 텍스트만 온 경우: 제출 도구를 쓰도록 한 번 유도
            messages.append({"role": "user", "content": "submit_answer 도구로 최종 답변을 제출하세요."})
            continue

        results = []
        for use in uses:
            if use.name == "submit_answer":
                yield _finalize(use.input, registry)
                return
            if use.name == "search_docs":
                args = use.input or {}
                query = str(args.get("query", "")).strip()[:200]
                top_k = max(1, min(int(args.get("top_k") or default_top_k), 6))
                date_from, date_to = _clean_date(args.get("date_from")), _clean_date(args.get("date_to"))
                hits = retriever.search(query, top_k, date_from, date_to) if query else []
                lines = []
                for h in hits:
                    entry = registry.setdefault(h["chunk_id"], _compact(h, len(registry) + 1))
                    entry["score"] = max(entry["score"], h["score"])
                    lines.append(f"[{entry['n']}] ({h['wrt_ymd']}) {h['content']}")
                yield {
                    "type": "step",
                    "tool": "search_docs",
                    "query": query,
                    "date_from": date_from,
                    "date_to": date_to,
                    "results": [
                        {"n": registry[h["chunk_id"]]["n"], "title": h["title"], "score": h["score"]} for h in hits
                    ],
                }
                body = "\n\n".join(lines) if lines else "검색 결과가 없습니다."
                results.append({"type": "tool_result", "tool_use_id": use.id, "content": body})
            else:
                results.append(
                    {"type": "tool_result", "tool_use_id": use.id, "content": "알 수 없는 도구입니다.", "is_error": True}
                )
        messages.append({"role": "user", "content": results})

    yield {"type": "final", "found": False, "answer": "답변을 완성하지 못했습니다. 질문을 바꿔 다시 시도해 주세요.", "citations": []}


def _finalize(data: dict, registry: dict[int, dict]) -> dict:
    by_n = {e["n"]: e for e in registry.values()}
    found = bool(data.get("found"))
    answer = str(data.get("answer", "")).strip()
    cited = []
    for n in data.get("citations") or []:
        if isinstance(n, int) and n in by_n and by_n[n] not in cited:
            cited.append(by_n[n])
    return {
        "type": "final",
        "found": found,
        "answer": answer or "제공된 자료에서 해당 내용을 찾지 못했습니다.",
        "citations": sorted(cited, key=lambda e: e["n"]) if found else [],
        "retrieved": len(registry),
    }
