"""2027 귀속 인적공제 — 소득세법 제50조제1항제2호·제3호(법률 제22151호, 2026.12.22. 공포·2027.1.1. 시행) 대조.

배우자·부양가족 소득 요건: 소득금액 합계액 100만원 → 300만원, 근로소득만 있을 때 총급여액 500만원 → 750만원.
부칙 제20조: 시행 전의 과세기간(2026 귀속까지)은 종전 규정.
"""
import json

import pytest

from korean_tax_calc_mcp.engine import calc_income
from tests._helpers import call

TAXPAYER = {"sex": "남", "birth_year": 1980, "has_spouse": True, "comprehensive_income": 80_000_000}


def person(items, **kw):
    return {"name": "배우자", "relation": "배우자", "birth_year": 1982, "income_items": items, **kw}


def run(year, items):
    r = call("personal_deduction", {"year": year, "taxpayer": TAXPAYER, "persons": [person(items)]})
    return r, r["사람별"][1]


@pytest.mark.parametrize("items, ok26, ok27", [
    ([{"kind": "사업소득금액", "amount": 1_000_000}], True, True),
    ([{"kind": "사업소득금액", "amount": 1_000_001}], False, True),
    ([{"kind": "사업소득금액", "amount": 3_000_000}], False, True),
    ([{"kind": "사업소득금액", "amount": 3_000_001}], False, False),
    ([{"kind": "근로_총급여", "amount": 5_000_000}], True, True),
    ([{"kind": "근로_총급여", "amount": 5_000_001}], False, True),
    ([{"kind": "근로_총급여", "amount": 7_500_000}], False, True),
    ([{"kind": "근로_총급여", "amount": 7_500_001}], False, False),
    # 근로소득금액 150만(총급여 500만) + 사업소득금액 150만 = 300만 → 2027은 충족, 1원 넘으면 불충족
    ([{"kind": "근로_총급여", "amount": 5_000_000}, {"kind": "사업소득금액", "amount": 1_500_000}], False, True),
    ([{"kind": "근로_총급여", "amount": 5_000_000}, {"kind": "사업소득금액", "amount": 1_500_001}], False, False),
    ([{"kind": "양도소득금액", "amount": 2_500_000}], False, True),
])
def test_dependent_income_threshold_by_year(items, ok26, ok27):
    _, p26 = run(2026, items)
    r27, p27 = run(2027, items)
    assert p26["기본공제"] is ok26 and p27["기본공제"] is ok27
    assert r27["결과"]["기본공제"] == (3_000_000 if ok27 else 1_500_000)


def test_reason_text_follows_year():
    _, p26 = run(2026, [{"kind": "사업소득금액", "amount": 4_000_000}])
    _, p27 = run(2027, [{"kind": "사업소득금액", "amount": 4_000_000}])
    assert "100만원 초과" in p26["사유"] and "300만원 초과" in p27["사유"]
    _, w27 = run(2027, [{"kind": "근로_총급여", "amount": 8_000_000}])
    assert "750만원" in w27["사유"]


def test_2027_record_and_unchanged_parts():
    persons = [person([]), {"name": "모친", "relation": "직계존속", "birth_year": 1950, "income_items": [], "disabled": True},
               {"name": "딸", "relation": "직계비속", "birth_year": 2015, "income_items": []}]
    r27 = call("personal_deduction", {"year": 2027, "taxpayer": TAXPAYER, "persons": persons})
    r26 = call("personal_deduction", {"year": 2026, "taxpayer": TAXPAYER, "persons": persons})
    # 기본공제 150만 × 4명, 추가공제 경로우대 100만 + 장애인 200만 — 금액은 그대로
    assert r27["결과"]["기본공제"] == 6_000_000 and r27["결과"]["추가공제"] == 3_000_000
    assert {k: v for k, v in r27["결과"].items() if k != "사람별"} == {k: v for k, v in r26["결과"].items() if k != "사람별"}
    t = json.dumps(r27["대조"], ensure_ascii=False)
    assert "법률 제22151호" in t and "부칙 제20조" in t and "300만원" in t and "2026-12-24" in t
    assert "대조" not in r26


def test_2028_blocked_and_limits_table():
    with pytest.raises(Exception):
        call("personal_deduction", {"year": 2028, "taxpayer": TAXPAYER, "persons": []})
    assert calc_income.dependent_income_limits(2026) == (1_000_000, 5_000_000)
    assert calc_income.dependent_income_limits(2027) == (3_000_000, 7_500_000)
    assert 2027 not in calc_income.RATES


M = 1_000_000


@pytest.mark.parametrize("kw", [{"gross_pay": 50 * M}, {"gross_pay": 130 * M}, {"gross_pay": 80 * M, "tax_base": 50 * M}])
def test_wage_income_tax_2027_equals_2026(kw):
    r27, r26 = call("wage_income_tax", {"year": 2027, **kw}), call("wage_income_tax", {"year": 2026, **kw})
    assert r27["결과"] == r26["결과"]
    assert "법률 제22151호" in json.dumps(r27["대조"], ensure_ascii=False) and "대조" not in r26


def test_wage_income_tax_2027_hand_value():
    # 총급여 5,000만: 근로소득공제 350만+400만+450만+(500만×5%=25만) = 1,225만 → 근로소득금액 3,775만
    # 과세표준 3,625만 → 84만 + (3,625만−1,400만)×15% = 417.75만
    # 근로소득세액공제 71.5만 + (417.75만−130만)×30% = 157.825만, 한도 max(66만, 74만 − 1,700만×0.8%) = 66만 → 66만
    r = call("wage_income_tax", {"year": 2027, "gross_pay": 50 * M})["결과"]
    assert r["근로소득금액"] == 37_750_000 and r["산출세액"] == 4_177_500 and r["근로소득세액공제"] == 660_000
    assert r["결정세액(참고)"] == 4_177_500 - 660_000 - 130_000


def test_deemed_bonus_resettlement_2027_equals_2026_and_2028_blocked():
    kw = {"gross_pay": 60 * M, "tax_base": 40 * M, "bonus": 20 * M}
    r27, r26 = call("deemed_bonus_resettlement", {"year": 2027, **kw}), call("deemed_bonus_resettlement", {"year": 2026, **kw})
    assert r27["결과"] == r26["결과"] and "제67조" in json.dumps(r27["대조"], ensure_ascii=False) and "대조" not in r26
    for tool, a in (("wage_income_tax", {"gross_pay": 50 * M}), ("deemed_bonus_resettlement", kw)):
        with pytest.raises(Exception):
            call(tool, {"year": 2028, **a})
