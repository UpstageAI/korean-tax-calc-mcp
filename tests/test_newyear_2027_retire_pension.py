"""2027 귀속 경계 — 소득세법(법률 제22151호)에서 그대로인 조문만 쓰는 퇴직소득세·연금소득금액.

제22조·제48조·제55조(퇴직), 제20조의3·제14조③9호·제40조·제47조의2·제64조의4(연금)는 2027.1.1. 시행본이 2026 시행본과 같다.
"""
import json

import pytest

from korean_tax_calc_mcp.engine import calc_income
from tests._helpers import call

M = 1_000_000
VERIFIED = "2026-12-24"


def text(x):
    return json.dumps(x, ensure_ascii=False)


@pytest.mark.parametrize(("income", "years"), [(0, 1), (10 * M, 1), (100 * M, 10), (300 * M, 20), (1_000 * M, 30)])
def test_retirement_2027_equals_2026(income, years):
    r27 = call("retirement_income_tax", {"income": income, "years_of_service": years, "retire_year": 2027})
    r26 = call("retirement_income_tax", {"income": income, "years_of_service": years, "retire_year": 2026})
    assert r27["결과"] == r26["결과"]
    assert "법률 제22151호" in text(r27["대조"]) and "제48조" in text(r27["대조"]) and VERIFIED in text(r27["대조"])
    assert "2027년 표" in text(r27["산식"]) and "대조" not in r26


def test_retirement_2027_hand_value():
    # 퇴직급여 1억, 근속 10년: 근속연수공제 1,500만(100만×5 + 200만×5), 환산급여 = 8,500만÷10×12 = 1억 200만
    # 환산급여공제 = 6,170만 + (1억 200만 − 1억)×45% = 6,260만 → 과세표준 3,940만
    # 환산산출세액 = 84만 + (3,940만 − 1,400만)×15% = 465만 → 산출세액 = 465만÷12×10 = 387.5만
    r = call("retirement_income_tax", {"income": 100 * M, "years_of_service": 10, "retire_year": 2027})
    assert r["결과"]["근속연수공제"] == 15 * M and r["결과"]["퇴직소득과세표준"] == 39_400_000
    assert r["결과"]["퇴직소득세"] == 3_875_000


def test_retirement_2028_blocked_and_table_not_extended():
    with pytest.raises(Exception):
        call("retirement_income_tax", {"income": 100 * M, "years_of_service": 10, "retire_year": 2028})
    assert 2027 not in calc_income.RATES


@pytest.mark.parametrize("kw", [
    {"public_pension": 20 * M}, {"private_pension": 15 * M}, {"private_pension": 15 * M + 1},
    {"public_pension": 30 * M, "private_pension": 20 * M, "private_choice": "종합"},
    {"public_pension": 10 * M, "retirement_source_pension": 5 * M, "medical_withdrawal": 1 * M},
])
def test_pension_income_2027_equals_2026(kw):
    r27, r26 = call("pension_income", {"year": 2027, **kw}), call("pension_income", {"year": 2026, **kw})
    assert "법률 제22151호" in text(r27["대조"]) and VERIFIED in text(r27["대조"])
    assert r27["결과"] == r26["결과"] and r27["근거"] == r26["근거"] and "대조" not in r26


def test_pension_income_hand_value_and_2028():
    # 공적연금 2,000만: 연금소득공제 = 630만 + (2,000만 − 1,400만)×10% = 690만 → 연금소득금액 1,310만
    r = call("pension_income", {"year": 2027, "public_pension": 20 * M})
    assert r["결과"]["연금소득공제"] == 6_900_000 and r["결과"]["연금소득금액"] == 13_100_000
    with pytest.raises(Exception):
        call("pension_income", {"year": 2028, "public_pension": 20 * M})
    assert "error" in calc_income.pension_income(2028, public_pension=20 * M)
