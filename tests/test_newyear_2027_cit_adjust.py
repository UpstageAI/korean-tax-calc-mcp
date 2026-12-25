"""2027 사업연도 법인세 세무조정 7개 도구 — 2027.1.1. 시행본 대조(법인세법 법률 제22148호, 2026.12.22. 공포).

쓰는 조문(제19조의2·제23조·제25조제2항·제33조·제34조·제36조~제38조·제18조의2·제42조와 그 시행령·시행규칙)이
2027.1.1. 시행본에서 그대로라 2027 사업연도를 받는다. 계산은 2026과 같아야 하고, 2027 결과에만 대조 기록이 붙는다.
"""
import json
import re
from pathlib import Path

import pytest

from tests._helpers import call

CALLS = json.loads((Path(__file__).parent / "data" / "blend_sweep_calls.json").read_text(encoding="utf-8"))
TOOLS = ["depreciation_adjustment", "retirement_allowance_adjustment", "bad_debt_adjustment", "asset_grant_reserve",
         "dividend_received_deduction", "inventory_valuation_adjustment"]


def shift(o, dy):
    """연도와 날짜를 dy년 옮긴다."""
    if isinstance(o, dict):
        return {k: (v + dy if k == "year" and isinstance(v, int) else shift(v, dy)) for k, v in o.items()}
    if isinstance(o, list):
        return [shift(x, dy) for x in o]
    if isinstance(o, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", o):
        return str(int(o[:4]) + dy) + o[4:]
    return o


def norm(r):
    """연도 숫자와 호출 번호(c1, c2 …)를 지운 비교용 문자열.
    같은 입력을 같은 프로세스에서 또 불렀을 때 붙는 반복 알림('안내': "같은 입력으로 n번째 계산입니다…")도 뺀다 —
    앞선 시험이 같은 본보기 입력을 불렀는지에 따라 붙고 안 붙어 계산 비교와 무관. 다른 내용의 '안내'는 남긴다."""
    s = json.dumps({k: v for k, v in r.items() if k not in ("대조", "호출_id", "엑셀")
                    and not (k == "안내" and isinstance(v, str) and v.startswith("같은 입력으로 "))}, ensure_ascii=False, sort_keys=True, default=str)
    return re.sub(r"20\d\d", "YYYY", s)


@pytest.mark.parametrize("tool", TOOLS)
def test_2027_same_as_2026(tool):
    args = CALLS[tool]
    r26 = call(tool, shift(args, 2026 - args["year"]))
    r27 = call(tool, shift(args, 2027 - args["year"]))
    assert "error" not in r26 and "error" not in r27, (r26, r27)
    assert norm(r26) == norm(r27)
    assert "대조" not in r26
    rec = " ".join(r27["대조"])
    assert "법률 제22148호" in rec and "2026-12-24" in rec and "2027.1.1. 시행본" in rec


def _more():
    """세무조정 묶음 시험 자료(실무 사례 입력)에서 이 도구들의 호출만 뽑는다."""
    out = []
    for name in ("r3_corp_adjust_calls.json", "r5_corp_adjust_calls.json"):
        for i, c in enumerate(json.loads((Path(__file__).parent / "data" / name).read_text(encoding="utf-8"))):
            if c["tool"] in TOOLS:
                out.append(pytest.param(c["tool"], c["args"], id=f"{name[:2]}-{i}-{c['tool']}"))
    return out


@pytest.mark.parametrize("tool, args", _more())
def test_2027_same_as_2026_case_inputs(tool, args):
    r26 = call(tool, shift(args, 2026 - args["year"]))
    r27 = call(tool, shift(args, 2027 - args["year"]))
    assert ("error" in r26) == ("error" in r27), (r26, r27)
    assert norm(r26) == norm(r27)
    if "error" not in r27:
        assert "대조" in r27 and "대조" not in r26


@pytest.mark.parametrize("tool", TOOLS + ["missing_receipt_disallowance"])
def test_2028_blocked(tool):
    args = shift(CALLS[tool], 2028 - CALLS[tool]["year"])
    try:
        r = call(tool, args)
    except Exception:
        return
    assert "error" in r, r


def receipt(year, amount, spent_on, congratulatory=False):
    return call("missing_receipt_disallowance", {"year": year, "items": [
        {"amount": amount, "qualified": False, "congratulatory": congratulatory, "spent_on": spent_on}]})


@pytest.mark.parametrize("amount, cong, want", [
    (30_000, False, 0), (30_001, False, 30_001), (200_000, True, 0), (200_001, True, 200_001)])
def test_missing_receipt_2027_thresholds(amount, cong, want):
    # 영 제41조제1항: 건당 3만원(경조금 20만원) 초과 — 2027.1.1. 시행본에서 그대로
    r27 = receipt(2027, amount, "2027-03-02", cong)
    r26 = receipt(2026, amount, "2026-03-02", cong)
    assert r27["결과"]["손금불산입"] == r26["결과"]["손금불산입"] == want
    assert "대조" in r27 and "대조" not in r26
    assert "제25조제2항" in " ".join(r27["대조"])


def test_depreciation_2027_hand_value():
    # 정액법 5년: 1억 × 0.2 = 2,000만 → 회사계상 3,000만이면 상각부인 1,000만
    r = call("depreciation_adjustment", {"year": 2027, "method": "정액법", "useful_life": 5, "acquisition_cost": 100_000_000,
                                         "accumulated_dep_begin": 0, "booked_depreciation": 30_000_000})
    assert r["결과"]["상각범위액"] == 20_000_000 and r["결과"]["상각부인액"] == 10_000_000
    assert "시행규칙" in " ".join(r["대조"])


def test_dividend_received_2027_hand_value():
    # 제18조의2제1항: 출자비율 50% 이상 100%, 20% 이상 50% 미만 80%, 20% 미만 30%
    r = call("dividend_received_deduction", {"year": 2027, "investees": [
        {"name": "갑", "listed": False, "dividend": 50_000_000, "ratio": 0.6, "received_on": "2027-04-01"},
        {"name": "을", "listed": True, "dividend": 20_000_000, "ratio": 0.25, "received_on": "2027-04-01"},
        {"name": "병", "listed": True, "dividend": 10_000_000, "ratio": 0.05, "received_on": "2027-04-01"}]})
    assert "error" not in r, r
    assert r["결과"]["익금불산입액"] == 50_000_000 + 16_000_000 + 3_000_000


def test_dividend_received_2027_holding_legacy_closed():
    # 지주회사 종전 규정 선택은 2026.12.31.까지 받는 배당 — 2027에 받은 배당은 일반 익금불산입률
    base = {"name": "자", "listed": False, "dividend": 10_000_000, "ratio": 0.45}
    r = call("dividend_received_deduction", {"year": 2027, "company_type": "지주회사", "holding_legacy_election": True,
                                             "investees": [{**base, "received_on": "2027-03-31"}]})
    assert "error" in r or r["결과"]["익금불산입액"] == 8_000_000, r
