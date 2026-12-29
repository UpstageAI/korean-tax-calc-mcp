"""b028ce5의 연도·제공일 경계, 1일 가액과 조문 안내를 표 및 계산 결과와 대조한다."""
import json
from datetime import date, timedelta
from importlib.resources import files

import pytest

from korean_tax_calc_mcp.engine import calc_donation_ind, calc_inhgift
from korean_tax_calc_mcp.engine.calc_branch_exit import emigration_exit_tax_after_sale
from korean_tax_calc_mcp.engine.calc_hybrid_interest import hybrid_instrument_interest
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, rate_rows, select_rate


_EXCHANGE = "금액은 호출자가 원화로 환산해 넣는다. 배당간주금액은 사업연도 종료일의 다음 날부터 60일이 되는 날의 기준환율·재정환율로 환산"
_OLD_FILING = ("특정외국법인 재무제표·법인세 신고서·유보소득 계산 명세서 등을 신고기한까지 제출(구 법 제20조의2, 구 영 제37조 — "
               "2016.1.1.~2020.6.9. 법률·2016.2.5.~2020.8.12. 시행령 시행본 대조)")
_CFC_NOTES = [
    (2016, [_EXCHANGE,
            "실제 배당 때는 이미 배당간주로 과세된 금액을 법인세법 제18조제2호의 이월익금으로 봄(구 법 제20조①, 구 영 제36조의6 — 발생 순서대로), "
            "주식 양도 때는 양도차익 한도로 같음(구 법 제20조②). 실제 배당 시 외국납부세액은 익금산입 과세연도의 외국납부세액으로 보아 경정청구(구 법 제19조②④) — cfc_actual_dividend·cfc_share_disposal",
            _OLD_FILING]),
    (2020, [_EXCHANGE,
            "실제 배당 때 익금에 산입하지 아니하는 소득으로 봄(구 법 제19조의2①, 구 영 제35조 — 발생 순서대로), 주식 양도 때는 양도차익 한도(구 법 제19조의2②). "
            "실제 배당 시 외국납부세액은 경정청구로 공제(구 법 제20조) — cfc_actual_dividend·cfc_share_disposal",
            _OLD_FILING]),
    (2021, [_EXCHANGE + "(영 제67조③)",
            "실제 배당 때 익금불산입·배당소득 제외(법 제32조), 실제 배당 시 외국납부세액은 경정청구로 공제(법 제33조) — cfc_actual_dividend·cfc_share_disposal로 계산",
            "특정외국법인 재무제표·유보소득 계산 명세서 등 제출(법 제34조, 영 제70조)"]),
]


@pytest.mark.parametrize("name,kind,expected,last,source", [
    ("cit_expense.market_year_note", "year", [(2022, True)], 2026, "제136조제6항"),
    ("income_business.volunteer_per_day", "date",
     [(date(2016, 1, 1), 50_000), (date(2024, 2, 29), 80_000)], None, "제34265호 부칙 제18조"),
    ("intl_cfc.deemed_dividend_notes", "year", _CFC_NOTES, 2027, "국제조세조정에 관한 법률"),
])
def test_rows_and_boundaries(name, kind, expected, last, source):
    group, item = name.split(".")
    path = files("korean_tax_calc_mcp") / "data" / "rates" / (group + ".json")
    spec = json.loads(path.read_text(encoding="utf-8"))[item]
    assert spec["kind"] == kind and spec["basis"].strip()
    assert rate_bounds(name) == (expected[0][0], last)
    rows = rate_rows(name)
    assert [(row.start, row.value) for row in rows] == expected
    step = timedelta(days=1) if kind == "date" else 1
    previous = None
    for row, (start, value) in zip(rows, expected):
        assert type(row.start) is type(start) and type(row.value) is type(value)
        assert source in row.source
        assert select_rate(name, start - step) == previous
        assert select_rate(name, start) == row
        previous = row
    if last is None:
        assert select_rate(name, date.max) == rows[-1]
    else:
        assert select_rate(name, last) == rows[-1]
        assert select_rate(name, last + 1) is None


@pytest.mark.parametrize("year,served,amount", [
    (2023, None, 50_000), (2023, "2024-02-29", 50_000),
    (2024, "2024-02-28", 50_000), (2024, "2024-02-29", 80_000),
    (2025, "2024-02-28", 80_000), (2025, None, 80_000),
])
def test_volunteer_day_only_selects_rate_in_transition_year(year, served, amount):
    assert calc_donation_ind.volunteer_per_day(year, served) == amount
    assert calc_donation_ind.volunteer_value(8)["1일_가액"] == 80_000


@pytest.mark.parametrize("year", [2023, 2024, 2025])
def test_invalid_volunteer_day_is_checked_in_every_year(year):
    with pytest.raises(ValueError) as exc:
        calc_donation_ind.volunteer_per_day(year, "2024-02-30")
    assert str(exc.value) == "volunteer.served_on='2024-02-30' — YYYY-MM-DD 형식의 실제 날짜가 필요(예: 2025-03-31)"


def test_missing_volunteer_day_in_transition_year():
    with pytest.raises(ValueError) as exc:
        calc_donation_ind.volunteer_per_day(2024)
    assert str(exc.value) == ("2024년 자원봉사용역은 제공일에 따라 1일 5만원(2024.2.28.까지)·8만원(2.29.부터)으로 갈림 "
                              "— volunteer.served_on(YYYY-MM-DD) 필요")


@pytest.mark.parametrize("year,market,dates,notice", [
    (2021, 1, {}, False), (2022, 1, {}, True), (2026, 1, {}, True), (2027, 1, {}, False),
    (2022, 0, {}, False), (2026, 1, {"filing_date": "2027-03-31"}, False),
    (2026, 1, {"fy_start": "2026-01-01", "fy_end": "2026-12-31"}, False),
])
def test_market_year_note_without_dates(call, year, market, dates, notice):
    result = call("entertainment_limit", {"year": year, "sme": True, "general_revenue": 100_000,
                                          "expensed": 100, "market": market, **dates})
    assert "결과" in result
    assert any(s.startswith("전통시장등 추가한도 비율·대상을") for s in result.get("주의", [])) is notice
    assert ("대조" in result) == (year == 2027)


@pytest.mark.parametrize("year,method,decree", [
    (2019, "제5조", "구 시행령 제3조의2"), (2020, "제5조", "구 시행령 제3조의3"),
    (2021, "제8조", "시행령 제4조"), (None, "제8조", "시행령 제4조"),
])
def test_related_party_articles_and_omitted_year(call, year, method, decree):
    args = {"foreign_related": True, "market_price": 200, "actual_price": 100, "quantity": 1}
    if year is not None:
        args["year"] = year
    normal = call("unfair_transaction", args)
    assert f"국조법 {method}의 산출방법" in normal["판단"][1]
    exception = call("unfair_transaction", {**args, "transaction_type": "무수익자산"})
    assert f", {decree}, 법인세법 제52조" in exception["근거"]


@pytest.mark.parametrize("year,edition", [(2019, 2016), (2020, 2020), (2021, 2021), (2027, 2021)])
def test_cfc_note_order(call, year, edition):
    result = call("cfc_deemed_dividend", {
        "year": year, "fy_end": f"{year}-12-31", "pretax_incomes": [1_000_000_000],
        "taxes_paid": [50_000_000], "ownership_chains": [[1]],
        "distributable": {"unappropriated_retained_earnings": 800_000_000},
    })
    assert result["주의"][:3] == dict(_CFC_NOTES)[edition]


@pytest.mark.parametrize("tool,args", [
    ("loss_carryforward_limit", {"sme": False}),
    ("loss_carryback_refund", {"loss": 100_000, "prior_base": 200_000}),
    ("startup_tax_reduction", {"founded_on": "2024-05-01", "region": "수도권 밖", "first_income_year": 2026,
                               "tax": 10_000_000, "taxable_base": 100_000_000}),
    ("personal_deduction", {"taxpayer": {"sex": "남", "birth_year": 1980, "has_spouse": True,
                                        "comprehensive_income": 10_000_000}, "persons": []}),
    ("pension_income", {"public_pension": 10_000_000}),
])
@pytest.mark.parametrize("year,verified", [(2026, False), (2027, True)])
def test_verification_note_at_year_boundary(call, tool, args, year, verified):
    result = call(tool, {**args, "year": year})
    assert "결과" in result
    assert ("대조" in result) is verified


@pytest.mark.parametrize("day,verified", [("2026-12-31", False), ("2027-01-01", True), ("2027-12-31", True)])
def test_resident_inheritance_and_gift_verification(day, verified):
    estate = calc_inhgift.inheritance_tax(date.fromisoformat(day).year, 100_000_000)
    gift = calc_inhgift.gift_tax(day, 100_000_000, "기타")
    for result in (estate, gift):
        assert ("2027년_적용_규정" in result["판단"]) is verified


@pytest.mark.parametrize("applied,paid,notice", [
    ("2026-05-20", "2026-12-31", False), ("2026-05-20", "2027-01-01", True),
    ("2027-01-01", "2027-01-01", True), ("2026-05-20", "2028-01-01", True),
])
def test_exit_tax_deferral_interest_note(applied, paid, notice):
    result = emigration_exit_tax_after_sale(
        departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True,
        holdings=[{"name": "A", "market_value": 1_000_000_000, "acquisition_cost": 200_000_000,
                   "sale_price": 800_000_000, "sale_date": "2026-03-10"}],
        deferred=True, deferral_applied_on=applied, paid_on=paid)
    assert ("이자율" in result["판단"]) is notice


@pytest.mark.parametrize("paid,end,notice", [
    (date(2026, 12, 31), None, False), (date(2027, 1, 1), None, True),
    (date(2025, 12, 31), date(2026, 12, 31), False), (date(2025, 12, 31), date(2027, 1, 1), True),
    (date(2026, 12, 31), date(2028, 1, 1), True),
])
def test_hybrid_interest_payment_or_inclusion_end(paid, end, notice):
    result = hybrid_instrument_interest(paid, date(paid.year, 1, 1), date(paid.year, 12, 31),
                                        interest_paid=100, dividend_untaxed=100, period_end=end, inclusion_fy_end=end)
    assert any("2027.1.1. 시행본" in s for s in result["주의"]) is notice
