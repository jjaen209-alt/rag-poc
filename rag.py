"""검색 + 답변 로직. UI와 분리해 CLI/테스트에서도 재사용한다."""

from collections.abc import Iterator

import anthropic
import numpy as np
from fastembed import TextEmbedding

import config

SYSTEM_PROMPT = """당신은 통일부 보도자료를 근거로 답하는 질의응답 도우미입니다.
규칙:
- 아래 <context>에 있는 내용만 근거로 답하세요. 외부 지식이나 추측으로 보충하지 마세요.
- 근거가 부족하거나 관련 내용이 없으면 "제공된 자료에서 해당 내용을 찾지 못했습니다."라고 답하세요.
- 답변 문장 끝에 근거 번호를 [1], [2] 형태로 표시하세요.
- 한국어로 간결하게 답하세요."""


class Retriever:
    def __init__(self, meta: list[dict], matrix: np.ndarray, embedder: TextEmbedding):
        self.meta = meta
        self.matrix = matrix  # (N, dim), 행 단위 정규화됨
        self.embedder = embedder

    def search(
        self,
        question: str,
        top_k: int,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[dict]:
        """코사인 유사도 top-k. date_from/date_to(YYYYMMDD)로 작성일 범위를 좁힐 수 있다."""
        if not self.meta:
            return []
        q = np.array(list(self.embedder.embed([question])), dtype=np.float32)[0]
        q /= np.linalg.norm(q)
        scores = self.matrix @ q
        if date_from or date_to:
            mask = np.array(
                [
                    (not date_from or m["wrt_ymd"] >= date_from) and (not date_to or m["wrt_ymd"] <= date_to)
                    for m in self.meta
                ]
            )
            scores = np.where(mask, scores, -np.inf)
        top = np.argsort(-scores)[:top_k]
        return [{**self.meta[i], "score": float(scores[i])} for i in top if np.isfinite(scores[i])]


def build_context(hits: list[dict]) -> str:
    blocks = []
    for n, h in enumerate(hits, 1):
        blocks.append(f"[{n}] ({h['wrt_ymd']}) {h['content']}")
    return "<context>\n" + "\n\n".join(blocks) + "\n</context>"


def stream_answer(client: anthropic.Anthropic, question: str, hits: list[dict]) -> Iterator[str]:
    user = f"{build_context(hits)}\n\n질문: {question}"
    with client.messages.stream(
        model=config.CLAUDE_MODEL,
        max_tokens=800,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user}],
    ) as stream:
        yield from stream.text_stream
