"""2026.12.31.까지 창업한 기업의 2027 과세연도 창업감면(부칙 제40조제1항), 2027년 간주공급 공급시기, 2027년에 결정하는 광구 상각."""
import json

from tests._helpers import call
from tests.test_gaps_medium_g09 import MINE

M = 1_000_000
A = {"tax": 10 * M, "taxable_base": 100 * M}


def startup(**kw):
    return call("startup_tax_reduction", {**A, "year": 2027, **kw})


def dumps(x):
    return json.dumps(x, ensure_ascii=False)


def test_existing_startup_keeps_old_rule_in_2027():
    for founded, region, youth, amount in [("2024-05-01", "수도권 밖", True, 10 * M), ("2024-05-01", "수도권 밖", False, 3 * M),
                                           ("2026-07-01", "수도권", True, 3 * M), ("2026-07-01", "수도권", False, 2_500_000)]:
        r = startup(founded_on=founded, region=region, youth=youth, first_income_year=2026)
        assert r["결과"]["감면세액"] == amount, (founded, region, youth)
        assert "부칙 제40조제1항" in dumps(r["대조"]) and "부칙 제40조제2항" in dumps(r["주의"])
        same = startup(founded_on=founded, region=region, youth=youth, first_income_year=2026, year=2026)
        assert same["결과"] == r["결과"] and "대조" not in same


def test_new_rule_cases_are_still_refused():
    assert "error" in startup(founded_on="2027-01-01", region="수도권 밖", first_income_year=2027)
    assert "error" in startup(founded_on="2025-06-01", region="수도권과밀억제권역", first_income_year=2027, venture_confirmed_on="2027-03-01")


def test_period_ending_in_2026_is_outside_in_2027():
    r = startup(founded_on="2022-03-01", region="수도권 밖", first_income_year=2022)
    assert r["결과"] == {"감면세액": 0, "적용": "감면기간 아님"}


def test_vat_timing_deemed_supply_in_2027():
    r = call("vat_supply_timing", {"period": "2027-1기 확정", "transactions": [
        {"종류": "사업상증여", "증여일": "2027-04-01", "매입세액공제": True, "감가상각": {"구분": "기타", "취득가액": 4 * M, "취득일": "2026-07-01"}}]})
    assert r["결과"]["조회기간_과세표준"] == 3 * M          # 4,000,000 × (1 − 25% × 1)


def test_mine_depreciation_decided_in_2027_uses_revised_formula():
    def run(day):
        return call("depreciation_adjustment", {**MINE, "production_units": {**MINE["production_units"], "prior_cumulative_output": 104_000}, "tax_action_date": day})
    y = run("2027-03-31")
    assert "error" not in y and y["결과"] == run("2026-12-31")["결과"] != run("2026-02-26")["결과"]
    assert "error" in run("2028-01-01")
