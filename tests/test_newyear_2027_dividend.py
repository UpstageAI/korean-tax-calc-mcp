"""2027 귀속 금융소득 합산·배당세액공제 — 소득세법 제17조제3항 배당가산율(법률 제21221호 부칙 제1조제2호·제14조)과
법률 제22151호(2026.12.22. 공포, 2027.1.1. 시행) 대조.

가산율은 2027.1.1. 이후 지급받는 배당부터 100분의 11(2026.12.31. 이전 지급분은 100분의 10).
세율표(제55조)·배당세액공제(제56조)·비교과세(제62조)는 그대로다.
"""
import json

import pytest

from korean_tax_calc_mcp import vocab
from korean_tax_calc_mcp.engine import calc_income
from tests._helpers import call

M = 1_000_000
ITEMS = [{"kind": "예금이자", "amount": 10 * M}, {"kind": "상장법인현금배당", "amount": 40 * M}]


def text(x):
    return json.dumps(x, ensure_ascii=False)


def test_grossup_rate_2027_is_11_percent():
    r27 = call("financial_income_aggregate", {"year": 2027, "items": ITEMS})
    r26 = call("financial_income_aggregate", {"year": 2026, "items": ITEMS})
    # 2천만원 초과 배당 3,000만원 × 11% = 330만원(2026은 10% = 300만원)
    assert r27["결과"]["Gross-up"] == 3_300_000 and r26["결과"]["Gross-up"] == 3_000_000
    assert r27["결과"]["합산액"] == 53_300_000
    t = text(r27["대조"])
    assert "법률 제21221호" in t and "부칙 제14조" in t and "법률 제22151호" in t and "2026-12-24" in t
    assert "대조" not in r26


def test_paid_date_splits_rate_across_new_year():
    # 2026.12.31. 이전에 지급받은 배당은 종전 10%(법률 제21221호 부칙 제14조), 2027.1.1. 이후 지급분은 11%
    old = call("financial_income_aggregate", {"year": 2026, "items": [ITEMS[0], {**ITEMS[1], "paid_date": "2026-12-31"}]})
    new = call("financial_income_aggregate", {"year": 2027, "items": [ITEMS[0], {**ITEMS[1], "paid_date": "2027-01-01"}]})
    assert old["결과"]["Gross-up"] == 3_000_000 and new["결과"]["Gross-up"] == 3_300_000
    # 귀속연도와 지급일이 해를 넘기면 지급일이 가산율을 가른다
    late = call("financial_income_aggregate", {"year": 2026, "items": [ITEMS[0], {**ITEMS[1], "paid_date": "2027-01-01"}]})
    early = call("financial_income_aggregate", {"year": 2027, "items": [ITEMS[0], {**ITEMS[1], "paid_date": "2026-12-31"}]})
    assert late["결과"]["Gross-up"] == 3_300_000 and early["결과"]["Gross-up"] == 3_000_000


def test_other_kinds_same_as_2026_except_rate():
    # 가산율만 다르고 구분(이자·배당·분리과세·Gross-up 대상 여부)은 2026과 같다
    items = [{"kind": "예금이자", "amount": 10 * M}, {"kind": "출자공동사업자배당", "amount": 3 * M},
             {"kind": "외국법인배당", "amount": 5 * M}, {"kind": "비실명이자", "amount": 1 * M},
             {"kind": "직장공제회초과반환금", "amount": 30 * M, "contribution_years": 10},
             {"kind": "의제배당_잉여금자본전입", "amount": 2 * M, "source": "이익잉여금"},
             {"kind": "자본준비금감액배당", "amount": 4 * M}, {"kind": "비상장법인현금배당", "amount": 20 * M}]
    r27 = call("financial_income_aggregate", {"year": 2027, "items": items})
    r26 = call("financial_income_aggregate", {"year": 2026, "items": items})
    assert [(x["항목"], x["금액"], x["구분"]) for x in r27["계산"]["항목별"]] == [(x["항목"], x["금액"], x["구분"]) for x in r26["계산"]["항목별"]]
    assert r27["계산"]["Gross-up 기준액"] == r26["계산"]["Gross-up 기준액"]
    assert r27["결과"]["Gross-up"] == int(r27["계산"]["Gross-up 기준액"] * 11 // 100)
    assert r26["결과"]["Gross-up"] == int(r26["계산"]["Gross-up 기준액"] * 10 // 100)


def test_dividend_tax_credit_2027_hand_value():
    r = call("dividend_tax_credit", {"year": 2027, "items": ITEMS, "other_base": 50 * M})
    res = r["결과"]
    # 일반: (2천만 초과 금융소득 3,000만 + Gross-up 330만 + 다른 소득 5,000만 = 8,330만) 기본세율 + 2천만 × 14%
    #   8,330만 → 624만 + (8,330만 − 5,000만) × 24% = 1,423.2만, + 280만 = 1,703.2만
    # 비교: 5,000만 × 14% + 5,000만 기본세율 624만 = 1,324만 → 공제 한도 379.2만, 공제 = min(330만, 379.2만) = 330만
    assert res["Gross-up"] == 3_300_000 and res["일반산출세액"] == 17_032_000 and res["비교산출세액"] == 13_240_000
    assert res["배당세액공제액"] == 3_300_000 and res["공제후세액"] == 13_732_000
    assert "법률 제21221호" in text(r["대조"]) and "제116조의2" in text(r["대조"])


def test_dividend_tax_credit_2027_numbers_equal_2026_rates():
    # 숫자 입력(가산율과 무관) — 세율표·비교과세가 2026과 같아 결과가 같다
    kw = {"grossup": 3 * M, "financial_14": 50 * M, "financial_25": 0, "partner_dividend": 0, "other_base": 120 * M}
    r27, r26 = call("dividend_tax_credit", {"year": 2027, **kw}), call("dividend_tax_credit", {"year": 2026, **kw})
    assert r27["결과"] == r26["결과"] and "대조" not in r26


def test_2028_blocked_and_tables_not_extended():
    for tool, kw in (("financial_income_aggregate", {"items": ITEMS}), ("dividend_tax_credit", {"items": ITEMS, "other_base": 0})):
        with pytest.raises(Exception):
            call(tool, {"year": 2028, **kw})
    assert 2027 not in calc_income.RATES
    assert vocab.rule("상장법인현금배당", 2027)["Gross-up가산율"] == 0.11 and vocab.rule("상장법인현금배당", 2026)["Gross-up가산율"] == 0.1
