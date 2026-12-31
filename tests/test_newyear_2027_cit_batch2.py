"""2027 사업연도 — 지급이자 손금불산입·과소자본·재해손실세액공제·지점세(2027.1.1. 시행본 대조).

법인세법 제28조·제58조·제96조·제98조제1항제1호·제2호와 국제조세조정에 관한 법률 제22조가 2026.12.22. 공포 개정
(법률 제22148호·제22146호)에서 그대로라 2027 사업연도를 받는다. 계산은 2026과 같고 2027 결과에만 대조 기록이 붙는다.
"""
import json
from datetime import date
from pathlib import Path

import pytest

from korean_tax_calc_mcp import kst
from tests._helpers import call
from tests.test_newyear_2027_cit_adjust import norm, shift

CALLS = json.loads((Path(__file__).parent / "data" / "blend_sweep_calls.json").read_text(encoding="utf-8"))
TOOLS = {
    "nonbusiness_interest_disallowance": "법률 제22148호",
    "disaster_loss_credit": "법률 제22148호",
    "branch_profits_tax": "법률 제22148호",
    "thin_capitalization": "법률 제22146호",
}


@pytest.mark.parametrize("tool", list(TOOLS))
def test_2027_same_as_2026(tool):
    args = CALLS[tool]
    r26 = call(tool, shift(args, 2026 - args["year"]))
    r27 = call(tool, shift(args, 2027 - args["year"]))
    assert "error" not in r26 and "error" not in r27, (r26, r27)
    assert norm(r26) == norm(r27)
    assert "대조" not in r26
    rec = " ".join(r27["대조"])
    assert TOOLS[tool] in rec and "2026-12-24" in rec


def test_repeat_notice_does_not_break_the_year_comparison():
    """같은 프로세스에서 2026 본보기 입력이 먼저 불려 반복 알림('안내')이 붙어도 2026·2027 비교는 계산만 본다."""
    tool = "nonbusiness_interest_disallowance"
    args = CALLS[tool]
    call(tool, args)
    call(tool, args)
    r26 = call(tool, args)
    r27 = call(tool, shift(args, 2027 - args["year"]))
    assert "안내" in r26
    assert norm(r26) == norm(r27)


def test_year_limit_is_isolated_between_concurrent_calls():
    """연도 상한은 호출마다 따로(ContextVar) — 한 호출이 넓힌 상한이 동시에 도는 다른 스레드·다른 태스크에 새지 않는다."""
    import asyncio
    import threading

    from korean_tax_calc_mcp.engine import inputs

    seen = {}

    async def earlier_task():
        seen["task"] = inputs.year_limit()

    async def main():
        task = asyncio.ensure_future(earlier_task())      # 넓히기 전에 시작된 다른 호출
        with inputs.years_to(2027):
            thread = threading.Thread(target=lambda: seen.update(thread=inputs.year_limit()))
            thread.start()
            thread.join()
            await task
            seen["inside"] = inputs.year_limit()
        seen["after"] = inputs.year_limit()

    asyncio.run(main())
    assert seen == {"task": 2026, "thread": 2026, "inside": 2027, "after": 2026}


@pytest.mark.parametrize("tool", list(TOOLS))
def test_2028_blocked(tool):
    try:
        r = call(tool, shift(CALLS[tool], 2028 - CALLS[tool]["year"]))
    except Exception:
        return
    assert "error" in r, r


def test_nonbusiness_interest_case_input_2027():
    cases = json.loads((Path(__file__).parent / "data" / "r5_corp_adjust_calls.json").read_text(encoding="utf-8"))
    args = next(c["args"] for c in cases if c["tool"] == "nonbusiness_interest_disallowance")
    r26 = call("nonbusiness_interest_disallowance", shift(args, 2026 - args["year"]))
    r27 = call("nonbusiness_interest_disallowance", shift(args, 2027 - args["year"]))
    assert "error" not in r27, r27
    assert norm(r26) == norm(r27) and "제28조" in " ".join(r27["대조"])


def test_thin_cap_2027_hand_value(monkeypatch):
    # 국조법 제22조: 차입금 30억 중 출자금액 10억의 2배(20억) 초과분 10억 → 이자 3억 × 10/30 = 1억
    a = {"equity": 1_000_000_000, "borrowings": 3_000_000_000, "total_interest": 300_000_000}
    r27 = call("thin_capitalization", {**a, "year": 2027})
    assert r27["결과"]["손금불산입 이자"] == 100_000_000
    assert "제22조" in " ".join(r27["대조"]) and "시행령" in " ".join(r27["대조"])
    assert "대조" not in call("thin_capitalization", {**a, "year": 2026})
    monkeypatch.setattr(kst, "today", lambda: date(2026, 12, 31))     # year 생략 = 오늘이 속하는 해
    assert "대조" not in call("thin_capitalization", a)               # year 생략 = 2026


def test_disaster_loss_2027_hand_value():
    # 법인세법 제58조: 자산상실비율 30%(20% 이상) → 산출세액 1억 × 30% = 3,000만(상실 자산가액 한도 안)
    r = call("disaster_loss_credit", {"year": 2027, "current_tax": 100_000_000,
                                      "assets": [{"구분": "사업용", "장부가액": 1_000_000_000, "상실액": 300_000_000}]})
    assert r["결과"]["재해손실세액공제"] == 30_000_000
    assert "제58조" in " ".join(r["대조"])


def test_nonbusiness_interest_2027_by_fiscal_start_only():
    # year 없이 개시일만 2027이어도 2027 사업연도 — 대조 기록이 붙어야 함. 2026 개시는 붙지 않음
    def run(y):
        return call("nonbusiness_interest_disallowance", {
            "loans": [{"interest": 50_000_000, "principal": 1_000_000_000, "days": 365}],
            "advances": [{"대상": "대표이사", "이름": "갑", "사유": "업무무관대여",
                          "movements": [{"일자": f"{y}-03-01", "증감": 300_000_000}]}],
            "fiscal_start": f"{y}-01-01", "fiscal_end": f"{y}-12-31"})
    r27, r26 = run(2027), run(2026)
    assert "error" not in r27 and "error" not in r26, (r27, r26)
    assert "대조" in r27 and "대조" not in r26
    assert norm(r27) == norm(r26)
