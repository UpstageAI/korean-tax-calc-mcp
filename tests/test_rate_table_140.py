"""9c44355의 조세지원·소득세 도구에서 옮긴 적용 기간, 세액과 안내를 대조한다."""
import json
from datetime import date, timedelta
from importlib.resources import files

import pytest

from korean_tax_calc_mcp.engine import calc_incentive as inc
from korean_tax_calc_mcp.engine import verified2027
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, select_rate


@pytest.mark.parametrize("name,kind,first,last,article", [
    ("incentive.startup_venture_expired", "date", date(2028, 1, 1), None, "제6조제2항"),
    ("incentive.eic_credit_years", "year", 2018, 2026, "제29조의7"),
    ("wht_capgains.asset_tax_years", "year", 2016, 2027, "제104조"),
])
def test_new_series_matches_original_interval(name, kind, first, last, article):
    group, item = name.split(".")
    path = files("korean_tax_calc_mcp") / "data" / "rates" / (group + ".json")
    spec = json.loads(path.read_text(encoding="utf-8"))[item]
    assert spec["kind"] == kind and spec["basis"].strip()
    assert rate_bounds(name) == (first, last)
    step = timedelta(days=1) if kind == "date" else 1
    assert select_rate(name, first - step) is None
    row = select_rate(name, first)
    assert row.start == first and row.value is True and article in row.source
    if last is None:
        assert select_rate(name, date.max) == row
    else:
        assert select_rate(name, last) == row
        assert select_rate(name, last + step) is None


@pytest.mark.parametrize("name,first,last", [
    ("incentive.startup_rates", date(2016, 1, 1), date(2026, 12, 31)),
    ("incentive.startup_venture_rate", date(2016, 1, 1), date(2026, 12, 31)),
    ("incentive.rural_tax_pct", 2016, 2027),
    ("incentive.iec_formula", 2023, 2027),
    ("incentive.eic_deferral_cohort", 2018, 2019),
    ("incentive.investment_main", 2020, 2026),
    ("incentive.fy_transition", date(2026, 1, 2), date(2027, 12, 31)),
    ("adj_inhgift.revised_kinship", date(2025, 3, 14), None),
    ("wht_capgains.multi_house", date(2018, 4, 1), date(2027, 12, 31)),
])
def test_reused_boundaries_match_original_literals(name, first, last):
    assert rate_bounds(name) == (first, last)


@pytest.mark.parametrize("founded,venture,year,expected", [
    ("2015-12-31", "", 2016, "founded_on — 2016.1.1."),
    ("2016-01-01", "", 2016, "대상 아님"),
    ("2026-12-31", "2026-12-31", 2026, "제2항(창업벤처중소기업)"),
    ("2026-12-31", "2027-01-01", 2027, "venture_confirmed_on — 2027.1.1."),
    ("2027-01-01", "", 2027, "founded_on — 2016.1.1."),
    ("2025-01-01", "2028-01-01", 2027, "venture_confirmed_on — 2027.1.1."),
])
def test_founding_and_venture_confirmation_are_checked_separately(founded, venture, year, expected):
    result = inc.startup_tax_reduction(founded, "수도권과밀억제권역", year, year,
                                       10_000_000, 100_000_000, venture_confirmed_on=venture)
    if "문제" in result:
        assert result["문제"][0].startswith(expected)
    else:
        assert result["결과"]["적용"] == expected


@pytest.mark.parametrize("tool,year,first_problem", [
    (inc.employment_increase_credit, 2017, "year=2017 — 2018~2026"),
    (inc.employment_increase_credit, 2018, "headcounts —"),
    (inc.employment_increase_credit, 2026, "headcounts —"),
    (inc.employment_increase_credit, 2027, "year=2027 — 고용증대"),
    (inc.integrated_employment_credit, 2022, "통합고용세액공제는 2023"),
    (inc.integrated_employment_credit, 2023, "headcounts —"),
    (inc.integrated_employment_credit, 2027, "headcounts —"),
    (inc.integrated_employment_credit, 2028, "year=2028 — 2023~2027"),
    (inc.integrated_investment_credit, 2019, "year=2019 — 2020~2026"),
    (inc.integrated_investment_credit, 2020, "investments —"),
    (inc.integrated_investment_credit, 2026, "investments —"),
    (inc.integrated_investment_credit, 2027, "year=2027 — 2027.1.1."),
])
def test_credit_year_precedes_input_validation(tool, year, first_problem):
    assert tool(year, "중소기업", [])["문제"][0].startswith(first_problem)


@pytest.mark.parametrize("tool,year_arg,args", [
    ("wage_income_tax", "year", {"gross_pay": 40_000_000}),
    ("deemed_bonus_resettlement", "year", {"gross_pay": 40_000_000, "tax_base": 20_000_000, "bonus": 5_000_000}),
    ("retirement_income_tax", "retire_year", {"income": 50_000_000, "years_of_service": 10}),
    ("dividend_tax_credit", "year", {"other_base": 20_000_000, "financial_14": 30_000_000, "grossup": 0}),
    ("foreign_worker_flat_tax", "year", {"first_work_date": "2020-06-01", "taxable_pay": 60_000_000}),
    ("foreign_expert_income_reduction", "year", {"first_work_date": "2020-06-01", "gross_pay": 60_000_000,
                                                  "category": "연구원", "category_requirements_met": True}),
])
def test_income_verification_note_by_year(call, tool, year_arg, args):
    prior = call(tool, {**args, year_arg: 2026})
    current = call(tool, {**args, year_arg: 2027})
    assert "결과" in prior and "결과" in current
    assert verified2027.LIMIT not in prior.get("대조", [])
    assert current["대조"][-1] == verified2027.LIMIT


@pytest.mark.parametrize("year,work_date,tax", [
    (2026, None, 2430), (2027, None, 2430), (2027, "2018-12-31", 3780),
    (2026, "2027-01-01", 2430), (2026, "2028-01-01", None), (2028, None, None),
])
def test_daily_worker_payment_and_work_years(call, year, work_date, tax):
    out = call("daily_worker_withholding", {"daily_wage": 240_000, "year": year, "work_date": work_date})
    if tax is None:
        assert out["error"] == "소득세 연도표 없음: 2028"
    else:
        assert out["결과"]["원천징수세액"] == tax


@pytest.mark.parametrize("day,kin", [
    ("2025-03-13", "6촌 이내 혈족·4촌 이내 인척"), ("2025-03-14", "4촌 이내 혈족·3촌 이내 인척"),
    ("2025-02-30", "2025.3.14. 이후 증여는 4촌 이내 혈족·3촌 이내 인척, 그 전 증여는 6촌 이내 혈족·4촌 이내 인척"),
])
def test_unknown_gift_relation_uses_date_or_both_rules(call, day, kin):
    out = call("gift_tax", {"gift_date": day, "gift_value": 40_000_000, "relation": "미상"})
    assert out["허용값"]["기타친족"].startswith(kin)


@pytest.mark.parametrize("day,first_problem", [
    ("2018-03-31", "heavy_multi_home=True·designated_area=True, 2018.4.1. 전 양도"),
    ("2018-04-01", "heavy_multi_home=True: 중과 기간 양도"),
])
def test_designated_house_transfer_day_changes_error(call, day, first_problem):
    out = call("capital_gains_tax", {"base": 12_345_678, "asset_type": "주택", "acquisition_date": "2014-01-01",
                                     "transfer_date": day, "heavy_multi_home": True, "designated_area": True})
    assert out["문제"][0].startswith(first_problem)


@pytest.mark.parametrize("day,tax", [
    ("2015-12-31", None), ("2016-01-01", 771_851), ("2027-12-31", 740_740), ("2028-01-01", None),
])
def test_house_tax_supports_original_transfer_years(call, day, tax):
    out = call("capital_gains_tax", {"base": 12_345_678, "asset_type": "주택", "acquisition_date": "2014-01-01",
                                     "transfer_date": day})
    if tax is None:
        assert out["문제"][0].startswith(f"transfer_date={day} — 2016~2027 양도분만 지원")
    else:
        assert out["결과"]["산출세액"] == tax
