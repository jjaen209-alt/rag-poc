"""요청 제한 (서버리스 인스턴스별 메모리 기준의 best-effort). Claude 비용 남용을 막는다."""

import os
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

PER_IP_LIMIT = int(os.environ.get("PER_IP_LIMIT", "15"))  # 윈도우당 IP별 요청 수
WINDOW_SEC = int(os.environ.get("WINDOW_SEC", "600"))  # 10분
DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", "300"))  # 인스턴스당 하루 요청 수

hits_by_ip: dict[str, deque] = defaultdict(deque)
daily = {"day": "", "count": 0}


def reset() -> None:
    hits_by_ip.clear()
    daily.update(day="", count=0)


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


def check_limits(ip: str) -> None:
    now = time.time()
    q = hits_by_ip[ip]
    while q and now - q[0] > WINDOW_SEC:
        q.popleft()
    if len(q) >= PER_IP_LIMIT:
        raise HTTPException(429, f"요청이 너무 많습니다. {WINDOW_SEC // 60}분 뒤에 다시 시도하세요.")
    today = time.strftime("%Y-%m-%d")
    if daily["day"] != today:
        daily.update(day=today, count=0)
    if daily["count"] >= DAILY_LIMIT:
        raise HTTPException(429, "오늘 사용 가능한 요청 수를 모두 사용했습니다. 내일 다시 시도하세요.")
    q.append(now)
    daily["count"] += 1
