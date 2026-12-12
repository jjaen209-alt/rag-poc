"""복지 API 클라이언트. 일일 호출 상한 가드가 있다 (재시도도 호출로 센다)."""

import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

import config


class QuotaGuardReached(Exception):
    """하루 호출 상한에 도달했다."""


def _http_get(url: str, params: dict) -> str:
    full = f"{url}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(full, timeout=20) as r:
        return r.read().decode("utf-8")


class WelfareClient:
    def __init__(self, key: str, fetch: Callable[[str, dict], str] | None = None, cap: int = 900):
        self._key = key
        self._fetch = fetch or _http_get
        self.cap = cap
        self.calls = 0

    def _get(self, op: str, **params) -> str:
        url = f"{config.WELFARE_API_BASE}/{op}"
        last: Exception | None = None
        for _ in range(3):
            if self.calls >= self.cap:
                raise QuotaGuardReached(f"호출 상한 {self.cap}회 도달")
            self.calls += 1
            try:
                return self._fetch(url, {"serviceKey": self._key, **params})
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last = e
        raise RuntimeError(f"API 호출 실패({op}): {type(last).__name__}")  # 키가 담긴 URL은 메시지에 넣지 않는다

    def list_page(self, ctpv: str, page: int, rows: int = 100) -> str:
        return self._get("LcgvWelfarelist", ctpvNm=ctpv, pageNo=page, numOfRows=rows)

    def detail(self, serv_id: str) -> str:
        return self._get("LcgvWelfaredetailed", servId=serv_id)
