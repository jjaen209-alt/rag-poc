"""지역 필터를 먼저 적용한 뒤 서비스 단위로 묶어 검색한다."""

from collections.abc import Callable

import numpy as np


def region_match(svc_ctpv: str, svc_sgg: str, ctpv: str, sgg: str | None) -> bool:
    if svc_ctpv != ctpv:
        return False
    return not sgg or svc_sgg == "" or svc_sgg == sgg


class WelfareRetriever:
    def __init__(self, meta: list[dict], matrix: np.ndarray, embed_query: Callable[[str], np.ndarray]):
        self.meta = meta
        self.matrix = matrix  # (N, dim), 행 단위 정규화됨
        self.embed_query = embed_query

    def search(self, query: str, ctpv: str, sgg: str | None, k: int = 8) -> list[dict]:
        if not query.strip() or not self.meta:
            return []
        idx = [i for i, m in enumerate(self.meta) if region_match(m["ctpv"], m["sgg"], ctpv, sgg)]
        if not idx:
            return []
        q = np.asarray(self.embed_query(query), dtype=np.float32)
        q = q / max(float(np.linalg.norm(q)), 1e-12)
        scores = self.matrix[idx] @ q
        best: dict[str, dict] = {}
        for pos in np.argsort(-scores):
            m = self.meta[idx[pos]]
            hit = best.setdefault(
                m["serv_id"],
                {"serv_id": m["serv_id"], "score": round(float(scores[pos]), 4), "sections": [], "snippet": m["content"]},
            )
            hit["sections"].append(m["section"])
        return list(best.values())[:k]
