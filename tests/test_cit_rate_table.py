"""법인세 사업연도표의 자료형·범위와 신고일·수령일 등 각 적용례의 경계를 확인한다."""
import json
from datetime import date, timedelta
from fractions import Fraction
from importlib.resources import files
from math import inf

import pytest

from korean_tax_calc_mcp.engine import calc_cit as cit
from korean_tax_calc_mcp.engine.cit import dividends, filing
from korean_tax_calc_mcp.engine.errors import NoYearTable
from korean_tax_calc_mcp.engine.rate_table import rate_rows, select_rate


@pytest.mark.parametrize("group", ["cit", "cit_year", "cit_expense", "cit_minimum", "cit_dividend"])
def test_rows_match_schema_and_include_both_endpoints(group):
    path = files("korean_tax_calc_mcp") / "data" / "rates" / (group + ".json")
    for item, spec in json.loads(path.read_text(encoding="utf-8")).items():
        name = f"{group}.{item}"
        assert spec["basis"].strip() and spec["kind"] in ("year", "date")
        is_date = spec["kind"] == "date"
        step = timedelta(days=1) if is_date else 1
        previous = None
        for row, raw in zip(rate_rows(name), spec["rows"], strict=True):
            assert row.source == raw["source"] and row.source.strip()
            assert type(raw["start"]) is (str if is_date else int)
            assert type(row.start) is (date if is_date else int)
            assert (row.start.isoformat() if is_date else row.start) == raw["start"]
            # JSON 표현으로 비교하면 중첩 값의 1, 1.0, true도 구별된다.
            assert json.dumps(row.value) == json.dumps(raw["value"])
            if previous is not None:
                assert previous.start < row.start and previous.value != row.value
            assert select_rate(name, row.start - step) == previous
            assert select_rate(name, row.start) == row
            previous = row
        assert previous is not None
        if "through" in spec:
            end = date.fromisoformat(spec["through"]) if is_date else spec["through"]
            assert select_rate(name, end) == previous
            assert select_rate(name, end + step) is None


@pytest.mark.parametrize("year", range(2016, 2027))
def test_annual_caps_rates_and_legacy_shapes(year):
    row = cit.YEAR[year]
    bands = (0.10, 0.20, 0.22) if year < 2018 else (0.10, 0.20, 0.22, 0.25)
    if 2023 <= year <= 2025:
        bands = (0.09, 0.19, 0.21, 0.24)
    ceilings = [200_000_000, 20_000_000_000]
    if year >= 2018:
        ceilings.append(300_000_000_000)
    assert row["세율"] == list(zip([*ceilings, inf], bands, strict=True))
    if year >= 2025:
        assert row["세율_소규모"] == row["세율"][1:]
    else:
        assert "세율_소규모" not in row
    assert all(type(rate) is float for _, rate in row["세율"])
    assert row["접대비_기본"] == {"중소": 24_000_000 if year < 2020 else 36_000_000, "일반": 12_000_000}
    assert type(row["접대비_기본"]["중소"]) is int
    assert row["접대비_임대법인_50"] is (year >= 2017)
    assert row.get("승용차_상각한도_임대") == (4_000_000 if year >= 2017 else None)
    assert row.get("승용차_유지한도_임대") == (5_000_000 if year >= 2017 else None)
    assert row["승용차_유지한도"] == (10_000_000 if year < 2020 else 15_000_000)
    assert row.get("승용차_번호판요건") is (True if year >= 2024 else None)
    assert row["적격증빙_기준"] == (10_000 if year < 2021 else 30_000)
    assert row["기부금_명칭"] == (("법정", "지정") if year < 2023 else ("특례", "일반"))
    assert row["기부금_이월기간"] == (5 if year < 2018 else 10)
    assert row["기부금_이월우선"] is (year >= 2019)
    assert row["기부금_결손금한도"] is (year >= 2021)
    assert row["기부금_사회적기업_비율"] == (None if year < 2018 else 0.2 if year < 2026 else 0.3)
    assert row.get("전통시장등_비율") == (None if year < 2023 else 0.1 if year < 2025 else 0.2)
    assert cit.ent_term(year) == row["접대비_명칭"] == ("접대비" if year < 2024 else "기업업무추진비")


def test_exported_tables_keep_their_keys_and_order():
    assert list(cit.YEAR) == list(range(2016, 2027))
    assert select_rate("cit.linked_tax_year", 2027).value == 2026
    assert select_rate("cit.linked_tax_year", 2028) is None
    with pytest.raises(NoYearTable, match="2027 사업연도 세율·한도표 없음"):
        cit.require_year(2027)
    assert cit._year(2028)["전통시장등_비율"] == 0.20
    assert "전통시장등_비율" not in cit._year(2029)
    assert list(cit.YEAR[2020])[-3:] == ["접대비_수입_법", "승용차_상각한도_임대", "승용차_유지한도_임대"]
    assert cit.YEAR[2020]["접대비_수입_법"] == cit._REV_NEW
    for actual, rates in [(cit._REV_OLD, (.002, .001, .0003)), (cit._REV_2020, (.0035, .0025, .0006)),
                          (cit._REV_NEW, (.003, .002, .0003))]:
        assert actual == list(zip([10_000_000_000, 50_000_000_000, inf], rates, strict=True))
    assert list(cit.CORP_DEEMED_RENT_RATE.items()) == list(enumerate(
        [.018, .016, .018, .021, .018, .012, .012, .029, .035, .031, .031], 2016))
    assert list(cit._EXCLUSION_FROM.items()) == [
        ("소득공제법인", 19000101), ("감면법인", 19000101), ("신탁재산", 20210101),
        ("재평가적립금감액", 20240101), ("자본준비금감액", 20240101), ("감자등의제배당", 20240101)]
    assert cit._MARKET_BY_FILING == (
        (date(2026, 1, 1), 2026, ("전통시장", "지역사랑상품권"), "법률 제21223호 부칙 제31조"),
        (date(2024, 1, 1), 2023, ("전통시장",), "법률 제19936호 부칙 제35조"))


@pytest.mark.parametrize("day,ratio,listed,holding,elect,expected", [
    (20181231, .31, True, True, False, .8), (20190101, .31, True, True, False, .9),
    (20191231, .4, True, True, False, .9), (20200101, .4, True, True, False, 1.0),
    (20191231, .3, True, False, False, .3), (20200101, .3, True, False, False, .5),
    (20191231, .5, False, False, False, .3), (20200101, .5, False, False, False, .5),
    (20221231, .2, True, False, False, .3), (20230101, .2, True, False, False, .8),
    (20261231, .3, True, True, True, .9), (20270101, .3, True, True, True, .8),
])
def test_dividend_uses_receipt_day_and_includes_exact_thresholds(day, ratio, listed, holding, elect, expected):
    _, rate = dividends._dividend_rule_and_rate(
        "지주회사" if holding else "일반", day, ratio, {"listed": listed, "subsidiary": holding}, elect, False)
    assert type(rate) is float and rate == expected


@pytest.mark.parametrize("day,end,rate,kinds", [
    ("2023-12-31", "2023-12-31", 0, ()),
    ("2024-01-01", "2023-12-31", .1, ("전통시장",)),
    ("2025-12-31", "2025-09-30", .1, ("전통시장",)),
    ("2026-01-01", "2025-09-30", .2, ("전통시장", "지역사랑상품권")),
    ("2026-08-01", "2026-05-11", .2, ("전통시장", "지역사랑상품권")),
    ("2026-08-01", "2026-05-12", .2, ("전통시장", "지역사랑상품권", "온누리상품권")),
])
def test_market_depends_on_filing_day_and_fiscal_end(day, end, rate, kinds):
    for due in (False, True):
        rule = cit.market_regime(date.fromisoformat(day), date.fromisoformat(end), statutory_due=due)
        assert (rule["비율"], rule["대상"]) == (rate, kinds)
        assert type(rule["비율"]) is type(rate)


@pytest.mark.parametrize("year,wage_rule,monthly", [
    (2019, "없음", 3_000_000), (2020, "중소중견", 3_000_000),
    (2023, "중소중견", 3_000_000), (2024, "원천징수", 5_000_000), (2027, "원천징수", 5_000_000)])
def test_expat_year_applies_to_wages_and_monthly_limit(year, wage_rule, monthly):
    item = {"급여": 10_000_000, "귀속": "본사", "국외근로_개월": 1, "국외근로_유형": "건설·선박"}
    result = cit.expat_cost_recharge({"year": year, "items": [item]})
    assert cit._파견인건비_특례_시대(year) == wage_rule
    assert result["결과"]["합계"]["근로자_비과세"] == monthly
    assert cit.expat_cost_recharge({"year": 2028, "items": [item]}) == {"error": "입력 오류: year은 2016~2027", "오류 종류": "범위 밖"}


def test_filing_uses_start_date_for_audit_and_original_deadline_for_transition():
    for fs, active in [("2019-10-31", True), ("2019-11-01", False)]:
        out = filing.corporate_filing_obligations({"year": 2019, "assets": 12_000_000_000, "fy_start": fs})
        assert out["결과"]["외부감사"]["대상"] is active
    for end, due in [("2020-09-30", "2020-12-31"), ("2020-10-01", "2021-04-30")]:
        details, _, _ = filing._foreign_investment_deadline(True, date.fromisoformat(end), date(2020, 1, 1))
        assert details["기한(이월 전)"] == due
    assert filing.corporate_filing_obligations({"year": 2028}) == {"error": "입력 오류: year은 2016~2027", "오류 종류": "범위 밖"}


def test_loss_limit_and_car_caps():
    assert [cit.loss_limit_ratio(y, False) for y in (2017, 2018, 2019, 2022, 2023)] == [.8, .7, .6, .6, .8]
    assert cit.car_depreciation_cap(date(2026, 12, 31), None)[0] == 8_000_000
    for kind, cap in [("전기", 10_000_000), ("수소", 10_000_000), ("그밖", 7_000_000)]:
        assert cit.car_depreciation_cap(date(2027, 1, 1), kind)[0] == cap
    rates = rate_rows("cit_expense.overdraft")
    assert [(r.start, Fraction(r.value)) for r in rates] == [
        (date(2016, 1, 1), Fraction(69, 1000)), (date(2016, 3, 7), Fraction(46, 1000))]


@pytest.mark.parametrize("group,start,through", [
    ("annual_years", 2016, 2026), ("nonbusiness_years", 2016, 2027), ("dividend_years", 2016, 2027),
    ("inventory_years", 2016, 2027), ("expat_years", 2016, 2027), ("filing_years", 2016, 2027),
    ("correction_years", 2021, 2026),
])
def test_supported_years_at_both_edges(group, start, through):
    name = "cit." + group
    assert select_rate(name, start - 1) is None and select_rate(name, through + 1) is None
    assert select_rate(name, start).value is True and select_rate(name, through).value is True


@pytest.mark.parametrize("name,day", [
    ("cit_expense.plate_registration", "2024-01-01"), ("cit_expense.plate_spending", "2024-01-01"),
    ("cit_expense.employee_housing", "2020-01-01"), ("cit_expense.mine_units", "2026-02-27"),
    ("cit_expense.other_intangible", "2025-02-28"), ("cit.foreign_participation", "2023-01-01"),
    ("cit.penalty_notice_day", "2027-01-01"), ("cit.penalty_exclude_last", "2026-07-01"),
    ("cit.penalty_accrual_proxy", "2020-01-01"),
])
def test_date_of_newly_applicable_rule(name, day):
    at = date.fromisoformat(day)
    assert select_rate(name, at - timedelta(days=1)) is None
    assert select_rate(name, at).value is True


@pytest.mark.parametrize("suffix", ["filed", "due"])
def test_carry_and_social_donation_by_filing_or_original_due_date(suffix):
    for key, start, value in [
        ("donation_carry", date(2020, 1, 1), True),
        ("donation_social", date(2019, 1, 1), .2),
        ("credit_carry", date(2021, 1, 1), True),
    ]:
        name = f"cit_expense.{key}_{suffix}"
        assert select_rate(name, start - timedelta(days=1)) is None
        assert select_rate(name, start).value == value
        assert type(select_rate(name, start).value) is type(value)


def test_minimum_tax_code_changes_and_order():
    for name, first in [("revised_reliefs", 2020), ("startup_full_exemption", 2019),
                        ("revised_codes", 2027), ("credit_carry", 2020), ("unexpired_carry", 2020)]:
        assert select_rate("cit_minimum." + name, first - 1) is None
        assert select_rate("cit_minimum." + name, first).value is True
    assert select_rate("cit_minimum.income_order", 2019).value == ["105", "106", "114", "117", "113"]
    assert select_rate("cit_minimum.income_order", 2020).value == ["106", "105", "114", "117", "113"]
