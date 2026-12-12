"""골든 시나리오 평가 (실제 Claude API를 호출하므로 pytest가 아니라 수동 실행).

    python -m welfare.eval.run_eval [--only ID]
"""

import argparse
import json
import sys
import time
from pathlib import Path

SCENARIOS = Path(__file__).parent / "scenarios.json"
SLOW_SEC = 20.0


def evaluate(sc: dict, events: list[dict], elapsed: float) -> tuple[str, list[str]]:
    """(PASS|FAIL, 문제 목록). 문제 중 '경고:'로 시작하는 것은 실패로 치지 않는다."""
    problems: list[str] = []
    last = events[-1] if events else {"type": "error"}
    if last["type"] == "error":
        return "FAIL", ["에이전트 오류"]

    if sc["expect"] == "need_info":
        return ("PASS", []) if last["type"] == "need_info" else ("FAIL", ["되묻기를 기대했지만 결과가 나왔다"])
    if last["type"] != "result":
        return "FAIL", [f"예상 밖 종료 이벤트: {last['type']}"]

    cards = last["cards"]
    if sc["expect"] == "no_likely" and any(c["verdict"] == "likely" for c in cards):
        problems.append("관련 없는 질문인데 likely 카드가 있다")
    if sc["expect"] == "cards" and sc["must_include_any"]:
        ok = any(any(n in c["name"] for n in sc["must_include_any"]) and c["verdict"] in ("likely", "check") for c in cards)
        if not ok:
            problems.append(f"기대 서비스가 해당 가능/확인 필요로 나오지 않음: {sc['must_include_any']}")
    for c in cards:
        if c["verdict"] == "likely":
            if any(n in c["name"] for n in sc["must_not_likely"]):
                problems.append(f"likely 금지 서비스를 likely로 단정: {c['name']}")
            if c["missing"]:
                problems.append(f"likely인데 missing이 있다: {c['name']}")
            if sc.get("income_stated") and "소득" in (c["criteria"] + c["target"]):
                problems.append(f"소득 기준 서비스를 likely로 단정: {c['name']}")
        if sc["sgg"] and c["sgg"] not in ("", sc["sgg"]):
            problems.append(f"요청 지역 밖 서비스: {c['name']} ({c['sgg']})")
    hard = list(problems)
    for c in cards:
        if not c["apply_method"] and not c["contacts"]:
            problems.append(f"경고: 신청방법·문의처가 모두 비어 있음: {c['name']}")
    if elapsed > SLOW_SEC:
        problems.append(f"경고: {elapsed:.1f}초 (목표 {SLOW_SEC:.0f}초)")
    return ("FAIL" if hard else "PASS"), problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    args = ap.parse_args()
    from welfare import agent, routes

    scenarios = json.loads(SCENARIOS.read_text(encoding="utf-8"))
    if args.only:
        scenarios = [s for s in scenarios if s["id"] == args.only]
    data, engine = routes.get_data(), routes.get_engine()
    failed = 0
    for sc in scenarios:
        t = time.time()
        events = list(agent.run(engine["client"], engine["retriever"], data["services"],
                                {"ctpv": sc["ctpv"], "sgg": sc["sgg"]}, [{"role": "user", "content": sc["situation"]}]))
        elapsed = time.time() - t
        status, problems = evaluate(sc, events, elapsed)
        failed += status == "FAIL"
        last = events[-1]
        shown = ", ".join(f"{c['verdict'][0].upper()}:{c['name'][:14]}" for c in last.get("cards", [])) or last["type"]
        print(f"[{status}] {sc['id']} ({elapsed:.1f}s) {shown}")
        for p in problems:
            print(f"      - {p}")
    print(f"\n{len(scenarios) - failed}/{len(scenarios)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
