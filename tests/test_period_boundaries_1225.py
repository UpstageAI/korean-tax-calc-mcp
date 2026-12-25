"""기간 경계 — 국세청 회신·민법 기간 계산과 맞춘 값(2026-12-25 재점검)."""
from datetime import date

import pytest

from tests._helpers import call, dumps
from korean_tax_calc_mcp.engine import calc_cit, calc_income
from korean_tax_calc_mcp.engine.calc_capgains import full_years, held_years
from korean_tax_calc_mcp.engine.calc_housing_holding import housing_holding_tax

M = 1_000_000


@pytest.mark.parametrize("acquired, transferred, years", [
    ("2024-05-01", "2026-04-29", 1), ("2024-05-01", "2026-04-30", 2), ("2024-05-01", "2026-05-01", 2),
    ("2016-02-29", "2019-02-27", 2), ("2016-02-29", "2019-02-28", 3), ("2019-03-01", "2020-02-28", 0), ("2019-03-01", "2020-02-29", 1),
])
def test_held_years_counts_the_first_day(acquired, transferred, years):
    # 재산46014-205(2002.12.18.), 사전-2020-법령해석재산-0604(2020.11.17.): 보유기간은 초일을 산입
    assert held_years(date.fromisoformat(acquired), date.fromisoformat(transferred)) == years


def test_full_years_is_unchanged():
    assert full_years(date(2024, 5, 1), date(2026, 4, 30)) == 1


def test_short_term_rate_ends_on_the_last_day_of_the_second_year():
    a = {"base": 100 * M, "asset_type": "주택", "acquisition_date": "2024-05-01"}
    assert call("capital_gains_tax", {**a, "transfer_date": "2026-04-29"})["결과"]["산출세액"] == 60 * M      # 1년 이상 2년 미만 60%
    assert "기본세율" in call("capital_gains_tax", {**a, "transfer_date": "2026-04-30"})["결과"]["적용_세율"]


def test_long_term_deduction_and_note_at_the_boundary():
    a = {"asset_type": "토지", "acquisition_date": "2023-04-01", "transfer_price": 500 * M, "acquisition_price": 300 * M}
    r = call("capital_gains_income", {**a, "transfer_date": "2026-03-31"})
    assert r["결과"]["보유기간_년"] == 3 and r["결과"]["장기보유특별공제액"] == 12 * M      # 3년 6%
    assert "재산46014-205" in dumps(r["판단"])
    r = call("capital_gains_income", {**a, "transfer_date": "2026-03-30"})
    assert r["결과"]["보유기간_년"] == 2 and r["결과"]["장기보유특별공제액"] == 0 and "보유기간 경계" not in dumps(r)


def test_living_there_the_whole_time_equals_the_holding_period():
    r = call("capital_gains_income", {"asset_type": "주택", "acquisition_date": "2018-05-01", "transfer_date": "2026-04-30", "transfer_price": 2_000 * M,
                                      "acquisition_price": 900 * M, "one_house": True, "exempt_met": True, "residence_start": "2018-05-01"})
    assert r["결과"]["보유기간_년"] == r["결과"]["거주기간_년"] == 8
    assert "거주기간 경계" in dumps(r["판단"])


def test_major_shareholder_one_year():
    a = {"transfer_date": "2026-03-09", "market": "코스피", "major_shareholder": True, "sme": False, "gain": 100 * M}
    assert "1년 이상" in dumps(call("stock_capital_gains_tax", {**a, "acquisition_date": "2025-03-10"})["판단"])
    assert "1년 미만" in dumps(call("stock_capital_gains_tax", {**a, "acquisition_date": "2025-03-11"})["판단"])


@pytest.mark.parametrize("start, under3", [("2023-03-01", False), ("2023-03-02", True)])
def test_unlisted_stock_three_years_from_opening(start, under3):
    r = call("unlisted_stock_valuation", {"valuation_date": "2026-03-01", "business_start": start, "shares": 100_000, "net_asset": 800 * M,
                                          "incomes": [{"사업연도": y, "순손익액": 120 * M} for y in (2025, 2024, 2023)]})
    assert ("3년 미만" in dumps(r)) is under3


def test_unlisted_stock_three_years_without_a_leap_day():
    r = call("unlisted_stock_valuation", {"valuation_date": "2024-02-01", "business_start": "2021-02-01", "shares": 100_000, "net_asset": 800 * M,
                                          "incomes": [{"사업연도": y, "순손익액": 120 * M} for y in (2023, 2022, 2021)]})
    assert (date(2024, 2, 1) - date(2021, 2, 1)).days / 365.25 < 3      # 1,095일 — 전에는 3년 미만으로 봄
    assert "3년 미만" not in dumps(r)


@pytest.mark.parametrize("paid, due", [("2019-11-01", "2020-01-28"), ("2024-05-02", "2024-07-25"), ("2026-08-01", "2026-10-26")])
def test_reverse_charge_due_date_skips_holidays(paid, due):
    # 2020-01-25(토, 설날)·26(일)·27(대체공휴일) → 28일
    r = call("vat_reverse_charge", {"year": int(paid[:4]), "items": [{"공급자": "국내사업장_없음", "대가": 10 * M, "지급일": paid, "용도": "면세"}]})
    assert r["결과"]["항목별"][0]["기한_적용"] == due


def test_month_end_dates_do_not_crash_or_overcount():
    assert calc_cit._date_sub_months(date(2026, 5, 31), 3) == date(2026, 2, 28)
    months = calc_income._service_months_ceil
    assert months(date(2023, 1, 31), date(2023, 2, 28)) == 1 and months(date(2023, 1, 31), date(2023, 3, 1)) == 2
    assert months(date(2023, 1, 1), date(2023, 12, 31)) == 12 and months(date(2023, 1, 1), date(2024, 1, 1)) == 13


@pytest.mark.parametrize("acquired, noted", [("2021-06-02", True), ("2021-06-01", False), ("2021-06-03", False)])
def test_housing_holding_tax_tells_when_the_first_day_decides(acquired, noted):
    r = housing_holding_tax(2026, homes=[{"year": 2026, "home_id": "가", "official_price": 1_700 * M, "acquisition_date": acquired}],
                            one_household_one_home=True, birth_date="1980-01-01", assessment={"year": 2026, "source": "명세서", "property_tax_credit": 0})
    assert ("보유기간 경계" in r) is noted
    assert r["결과"]["장기보유공제율_pct"] == (20 if acquired == "2021-06-01" else 0)


def test_residence_boundary_note_cites_the_ruling():
    # 서면인터넷방문상담4팀-82(2006.1.19.): 거주기간은 전입일부터 전출일까지, 초일 산입
    r = call("capital_gains_income", {"asset_type": "주택", "acquisition_date": "2018-05-01", "transfer_date": "2026-04-30", "transfer_price": 2_000 * M,
                                      "acquisition_price": 900 * M, "one_house": True, "exempt_met": True, "residence_start": "2018-05-01"})
    note = [j for j in r["판단"] if j["항목"] == "거주기간 경계"][0]
    assert "4팀-82" in note["근거"] and "확인하지 못" not in note["결론"]


def test_inheritance_spouse_missing_fields_are_named():
    r = call("inheritance_tax", {"year": 2026, "estate_value": 3_000 * M, "spouse": {"legal_share": 0.6}})
    assert r["error"].startswith("입력 확인 필요") and "actual" in r["문제"][0] and "KeyError" not in dumps(r)
    r = call("inheritance_tax", {"year": 2026, "estate_value": 3_000 * M, "spouse": {"legal_share": "3/5", "actual": 0}, "children": 1})
    assert r["결과"]["상속공제_합계"] == 1_000 * M      # 배우자 최소 5억 + 일괄 5억
