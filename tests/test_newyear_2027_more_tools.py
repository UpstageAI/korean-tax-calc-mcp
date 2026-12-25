"""2027년을 받게 한 도구(인정이자·임원 퇴직소득·연금계좌·특수관계·여러 해 표·재산평가·일감몰아주기) — 쓰는 조문이 2027.1.1. 시행본에서 그대로."""
import json

import pytest

from tests._helpers import call

M = 1_000_000
PEOPLE = {"갑": {"구분": "개인"}, "수혜": {"구분": "법인"}, "특관": {"구분": "법인"}}


def dumps(x):
    return json.dumps(x, ensure_ascii=False)


CASES = [
    ("deemed_interest", {"movements": [{"date": "2026-01-01", "amount": 1000 * M}], "year_end": "2026-12-31", "rate_mode": "당좌선택"}),
    ("executive_retirement_limit", {"retire_date": "2026-12-31", "hire_date": "2022-01-01", "retirement_pay": 100 * M, "avg_pay_final": 60 * M}),
    ("related_judge", {"a": "갑", "b": "특관", "on": "2026-12-31", "people": PEOPLE, "family": [], "stakes": [["갑", "특관", 0.4]]}),
    ("stock_basis_income_tax", {"transfer_date": "2026-05-01", "shares": 100_000, "prior_year_income": 50 * M, "book_net_asset": 700 * M}),
    ("inheritance_gift_valuation", {"kind": "증여", "valuation_date": "2026-05-01", "supplementary_value": 300 * M,
                                    "market_values": [{"대상": "해당재산", "종류": "매매", "가액": 420 * M, "날짜": "2026-04-01"}]}),
    ("unlisted_stock_valuation", {"valuation_date": "2026-10-01", "shares": 100_000, "net_asset": 800 * M,
                                  "incomes": [{"사업연도": y, "순손익액": 60 * M} for y in (2025, 2024, 2023)]}),
    ("tunnelling_gift_nts", {"size": "일반", "op_income": 10_000 * M, "taxable_income": 10_000 * M, "tax": 0, "sales_total": 100_000 * M,
                             "sales_by_corp": {"A": 40_000 * M}, "relations": {"직접": 0.1}, "fiscal_year_end": "2026-12-31"}),
]


def shift(x, d):
    if isinstance(x, dict):
        return {k: (v + d if k in ("사업연도", "year") else shift(v, d)) for k, v in x.items()}
    if isinstance(x, list):
        return [shift(v, d) for v in x]
    if isinstance(x, str) and x[:2] == "20" and x[4:5] == "-":
        return f"{int(x[:4]) + d}{x[4:]}"
    return x


def numbers(x):
    if isinstance(x, dict):
        return [n for v in x.values() for n in numbers(v)]
    if isinstance(x, list):
        return [n for v in x for n in numbers(v)]
    return [x] if isinstance(x, (int, float)) and not 2010 <= x <= 2035 else []


@pytest.mark.parametrize("tool, args", CASES, ids=[c[0] for c in CASES])
def test_2027_matches_2026(tool, args):
    r26, r27 = call(tool, args), call(tool, shift(args, 1))
    assert "error" not in r26 and "error" not in r27, r27
    assert numbers(r26.get("결과", r26)) == numbers(r27.get("결과", r27)) or tool == "related_judge"
    assert "대조" not in r26 and "2026-12-24" in dumps(r27["대조"])
    assert "error" in call(tool, shift(args, 2))


def test_values_by_hand():
    # 10억 × 4.6%
    r = call("deemed_interest", shift(CASES[0][1], 1))
    assert r["결과"]["시가이자"] == 46 * M and "1,000분의 46" in dumps(r["대조"])
    # 2022.1.~2027.12. 72개월, 6,000만 ÷ 10 × 72/12 × 2배
    r = call("executive_retirement_limit", {**CASES[1][1], "retire_date": "2027-12-31"})
    assert r["결과"]["임원_퇴직소득_한도액"] == 72 * M


def test_pension_limit_uses_receipt_year():
    a = {"birth_date": "1968-01-01", "join_date": "2014-01-15", "start_request_date": "2026-01-01", "balance_at_period_start": 100 * M,
         "withdrawal": 20 * M, "contributions_total": 60 * M, "contributions_not_deducted": 0, "investment_income": 40 * M}
    y26, y27 = (call("pension_account_withdrawal", {**a, "year": y}) for y in (2026, 2027))
    assert y27["계산"]["연금수령연차"] == y26["계산"]["연금수령연차"] + 1 and "대조" in y27
    n = y27["계산"]["연금수령연차"]
    assert y27["계산"]["연금수령한도"] == 100 * M * 12 // (10 * (11 - n))      # 평가액 ÷ (11 − 연차) × 120%


def test_loss_ledger_and_schedule_reach_2027():
    r = call("loss_carryforward_ledger", {"sme": False, "years": [{"year": 2026, "income": -500 * M}, {"year": 2027, "income": 400 * M}]})
    assert r["계산"]["연도별"][1]["공제액"] == 320 * M and r["결과"]["기말_결손금_잔액"] == 180 * M and "대조" in r     # 한도 80%
    r = call("tax_adjustment_schedule", {"years": [{"year": 2027, "book_income": 300 * M, "adjustments": []}]})
    assert r["결과"]["산출세액"] == call("corporate_tax", {"base": 300 * M, "year": 2027})["결과"]["산출세액"] == 40 * M
    assert "제20조제3호" in dumps(r["대조"])
    assert "error" in call("loss_carryforward_ledger", {"years": [{"year": 2028, "income": 1}]})


def test_provision_ledger_2026_unchanged_and_2027():
    a = {"valid_years": 2, "usage_pattern": [0.3, 0.4, 0.1], "expected_usage_rate": 1.0, "cost_ratio": 0.5}
    r26 = call("provision_reserve_ledger", {**a, "grants": [{"year": 2026, "amount": 200 * M}]})
    assert r26["결과"]["유보_기말"] == 70 * M and "2027년_이후_예정" in r26["계산"] and "대조" not in r26
    r27 = call("provision_reserve_ledger", {**a, "grants": [{"year": 2026, "amount": 200 * M}, {"year": 2027, "amount": 200 * M}]})
    # 2026분 1억 − 3,000만 − 4,000만 = 3,000만, 2027분 1억 − 3,000만 = 7,000만
    assert r27["결과"]["유보_기말"] == 100 * M and "2028년_이후_예정" in r27["계산"] and "대조" in r27


def test_unlisted_2027_notes_overseas_listing():
    r = call("unlisted_stock_valuation", shift(CASES[5][1], 1))
    assert "제2항제4호 신설" in dumps(r["대조"])
