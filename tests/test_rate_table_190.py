"""c8786b5에 남아 있던 연도·날짜 경계(27곳)와 조문 문구를 표 및 계산 결과와 대조한다."""
import json
from datetime import date, timedelta
from importlib.resources import files

import pytest

from korean_tax_calc_mcp.engine import calc_foreign_worker, calc_tp_screen
from korean_tax_calc_mcp.engine.cit.depreciation import reverse_deemed_repair
from korean_tax_calc_mcp.engine.cit.minimum_tax import min_tax_adjust
from korean_tax_calc_mcp.engine.cit.nonbusiness_interest import nonbusiness_interest_judge
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, rate_rows, select_rate
from korean_tax_calc_mcp.server_tools.audit import _tunnel_fy


_REPAIR_OLD = "법인세법 제23조①, 시행령 제26조②·⑥·⑦·⑨·제31조①~③"
_REPAIR_NEW = "법인세법 제23조①·④2호, 시행령 제26조②·⑥·⑦·⑨·제31조②·③"


@pytest.mark.parametrize("name,kind,rows,end,source", [
    ("intl_filings.statement_transition_note", "year", [(2019, True)], 2019, "법률 제17651호 부칙 제5조"),
    ("intl_filings.renumbered_penalty_articles", "date", [(date(2023, 1, 1), True)], None, "제90조·제91조"),
    ("cit_expense.deemed_repair_citation", "year", [(1, _REPAIR_OLD), (2019, _REPAIR_NEW)], None, "법인세법 제23조"),
    ("cit_expense.interest_order_citation", "year", [(1, "법인세법 제28조⑤"), (2019, "법인세법 제28조③")], None, "법인세법 제28조"),
    ("cit_minimum.credit_form_note", "year", [(1, True)], 2025, "별지 제8호서식(갑)"),
])
def test_rate_rows_and_boundaries(name, kind, rows, end, source):
    group, item = name.split(".")
    path = files("korean_tax_calc_mcp") / "data" / "rates" / (group + ".json")
    spec = json.loads(path.read_text(encoding="utf-8"))[item]
    assert spec["kind"] == kind and spec["basis"].strip()
    assert rate_bounds(name) == (rows[0][0], end)
    actual = rate_rows(name)
    assert [(row.start, row.value) for row in actual] == rows
    step = timedelta(days=1) if kind == "date" else 1
    previous = None
    for row, (start, value) in zip(actual, rows):
        assert type(row.start) is type(start) and type(row.value) is type(value)
        assert source in row.source
        assert select_rate(name, start - step) == previous
        assert select_rate(name, start) == row
        previous = row
    if end is not None:
        assert select_rate(name, end) == actual[-1]
        assert select_rate(name, end + step) is None


@pytest.mark.parametrize("origin,notice", [(2014, False), (2015, True), (2016, False)])
def test_foreign_credit_last_expired_balance(call, origin, notice):
    out = call("individual_foreign_tax_credit", {
        "year": 2022, "calculated_tax": 100_000, "total_income": 500_000,
        "countries": [{"country": "미국", "foreign_income": 300_000, "foreign_tax": 0}],
        "carryforward": [{"country": "미국", "year": origin, "amount": 10_000}],
    })
    assert any(s.startswith("해석 공백 — 2015년 발생분") for s in out["주의"]) is notice


@pytest.mark.parametrize("year,dates,notice", [
    (2018, {}, False), (2019, {}, True), (2020, {}, False),
    (2019, {"fy_start": "2019-01-01"}, False), (2019, {"fy_end": "2019-12-31"}, False),
])
def test_statement_assumed_fiscal_year(call, year, dates, notice):
    out = call("international_transaction_statement", {
        "year": year, "parties": [{"name": "A", "sales": {"inventory": 600_000_000}}], **dates,
    })
    assert any(s.startswith("사업연도를 역년으로 보고 제출기한을 정함") for s in out["주의"]) is notice


@pytest.mark.parametrize("request_date,explanation,notice", [
    ("2022-12-31", "2023-01-01", True), ("2023-01-01", "2022-12-31", True),
    ("2023-01-01", "2023-01-01", False),
])
def test_overseas_reporting_article_numbers(call, request_date, explanation, notice):
    out = call("overseas_reporting_obligations", {
        "request_date": request_date, "explanation_notice": explanation, "explanation_for": "해외금융계좌",
    })
    assert any(s.startswith("근거의 제90조·제91조는") for s in out["주의"]) is notice


@pytest.mark.parametrize("year,article", [(2018, _REPAIR_OLD), (2019, _REPAIR_NEW)])
def test_deemed_repair_citation(year, article):
    out = reverse_deemed_repair(year, "정액법", acquisition_cost=100_000_000, booked_depreciation=20_000_000,
                               observed_disallowed=0, prior_book_value=100_000_000, useful_life=5,
                               periodic_repair=True, accumulated_dep_begin=0)
    assert out["근거"] == f"{article} ({year}년 사업연도)"


@pytest.mark.parametrize("start,article", [("2018-12-31", "법인세법 제28조⑤"), ("2019-01-01", "법인세법 제28조③")])
def test_interest_order_at_fiscal_start(start, article):
    _, calculation, _, _ = nonbusiness_interest_judge([], fiscal_start=start)
    assert calculation["순위_근거"] == article + ", 시행령 제55조(채권자불분명 → 비실명 → 건설자금 → 업무무관)"


@pytest.mark.parametrize("year,notice", [(2025, True), (2026, False)])
def test_minimum_tax_form_note(year, notice):
    out = min_tax_adjust(year, net_income=100_000_000, income_add=0, income_deduct=0)
    assert "error" not in out
    assert ("연도_주의" in out) is notice


@pytest.mark.parametrize("year,citation", [(2020, "구 국제조세조정에 관한 법률 제11조"), (2021, "국제조세조정에 관한 법률 제16조")])
def test_corporate_filing_articles(call, year, citation):
    out = call("corporate_filing_obligations", {"year": year, "related_goods": 600_000_000})
    item = next(item for item in out["판단"] if item["항목"] == "국제거래명세서")
    assert item["근거"].startswith(citation)


@pytest.mark.parametrize("year,passed", [(2020, False), (2021, True)])
def test_screen_year_passed_to_arm_length_range(year, passed):
    rows = [{"company_id": name, "company_name": name, "year": year, "country": "KR", "industry_code": "46539", "currency": "KRW",
             "revenue": 1_000, "operating_profit": profit, "total_assets": 800}
            for name, profit in [("A", 50), ("B", 60)]]
    party = {"name": "분석대상", "is_resident": True, "years": {year: {"revenue": 100, "operating_profit": 3}}}
    out = calc_tp_screen.comparable_screen(rows=rows, tested_party=party, analysis_years=[year], tested_year=year)
    inputs = out["arm_length_range_입력"]
    assert ("year" in inputs) is passed
    if passed:
        assert inputs["year"] == year


def test_tunnelling_fiscal_end_lower_bound():
    _, _, _, error = _tunnel_fy("2015-12-31", None)
    assert "2016.1.1." in str(error["문제"])
    assert _tunnel_fy("2016-01-01", None) == ("2016-01-01", None, [], None)


@pytest.mark.parametrize("year,verified", [(2026, False), (2027, True)])
@pytest.mark.parametrize("tool,args", [
    ("income_tax", {"base": 70_000_000}),
    ("local_comprehensive_income_tax", {"tax_base": 70_000_000}),
    ("financial_income_aggregate", {"items": [{"kind": "예금이자", "amount": 3_000_000}]}),
    ("corporate_filing_obligations", {"related_goods": 600_000_000}),
])
def test_verified_year_record(call, year, verified, tool, args):
    out = call(tool, {"year": year, **args})
    assert "결과" in out
    assert ("대조" in out) is verified


@pytest.mark.parametrize("year,mapped", [(2025, 2025), (2026, 2026), (2027, 2026), (2028, 2028)])
def test_foreign_worker_income_table_year(year, mapped):
    assert calc_foreign_worker.income_year(year) == mapped


@pytest.mark.parametrize("year,notice", [(2026, False), (2027, True), (2028, True), (2029, True)])
def test_property_tax_notice_extends_past_verified_year(call, year, notice):
    out = call("residential_property_tax", {
        "year": year, "official_price": 300_000_000, "one_household_one_home": True,
        "prior_official_price": 280_000_000, "taxed_before_2024": False,
    })
    assert any(s.startswith("2027~2029년분은") for s in out["주의"]) is notice


@pytest.mark.parametrize("day,verified", [("2026-12-31", False), ("2027-01-01", True)])
def test_gift_and_recapture_dates(call, day, verified):
    gift = call("foreign_gift_tax", {"gift_date": day, "gift_value": 500_000_000})
    assert ("2027년_적용_규정" in gift["판단"]) is verified
    out = call("inheritance_tax", {
        "year": 2023, "death_date": "2023-03-02", "estate_value": 30_000_000_000,
        "business_farm_deduction": 25_000_000_000, "recapture": {"reason": "자산 처분", "event_on": "2025-03-20",
                                                          "assessed_on": day, "justified": False, "disposal_ratio": 0.45},
    })
    notes = out["결과"]["가업상속 사후관리 추징"]["확인 필요"]
    assert any(s.startswith("2027년 부과분은") for s in notes) is verified


@pytest.mark.parametrize("year,verified", [(2026, False), (2027, True)])
def test_vehicle_tax_verified_basis(call, year, verified):
    out = call("vehicle_ownership_tax", {"year": year, "electric": True})
    assert ("지방세법 2027-01-01·09-09 시행본" in out["근거"]) is verified


@pytest.mark.parametrize("day,verified", [("2026-12-31", False), ("2027-01-01", True)])
def test_vat_supply_date(call, day, verified):
    out = call("vat_period_due", {"on": day})
    assert any(s.startswith("2027년 날짜 —") for s in out["주의"]) is verified


@pytest.mark.parametrize("day,verified", [("2026-03-10", False), ("2026-12-31", True), ("2027-12-31", True)])
def test_followup_includes_calculated_deadlines(call, day, verified):
    out = call("tp_adjustment_followup", {"adjustment": 100_000_000, "basis": "결정·경정",
                                         "start_date": day, "counterparty": "주주"})
    assert any(s.startswith("국제조세조정에 관한 법률 제6조·제12조·제13조는") for s in out["주의"]) is verified


@pytest.mark.parametrize("end,verified", [("2026-12-31", False), ("2027-01-01", True)])
def test_followup_latest_date_boundary(call, end, verified):
    """가장 늦은 날이 딱 2026-12-31 / 2027-01-01 — '>='를 '>'로 바꾸면 잡힌다."""
    out = call("tp_adjustment_followup", {"adjustment": 100_000_000, "basis": "결정·경정", "start_date": "2026-09-01",
                                         "counterparty": "주주", "exclusion": "부과제척기간 4개월 내 만료",
                                         "assessment_period_end": end})
    assert any(s.startswith("국제조세조정에 관한 법률 제6조·제12조·제13조는") for s in out["주의"]) is verified


def test_income_2027_uses_2026_table_year():
    """2027 귀속은 2026년 연도표 — income_precheck.support의 through를 늘리면 이 시험이 깨져 _Y27을 함께 보게 한다."""
    from korean_tax_calc_mcp.audit.agents.precheck import income
    assert income._Y27({"귀속연도": 2027}) == (2027, 2026)
