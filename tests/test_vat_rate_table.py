"""부가가치세·지방세 표의 시행 경계와 기존 계산기가 쓰는 값·자료형."""
import json
from datetime import date, timedelta
from fractions import Fraction
from importlib.resources import files

import pytest

from korean_tax_calc_mcp.engine import calc_acquisition_house as house
from korean_tax_calc_mcp.engine import calc_property_tax as prop
from korean_tax_calc_mcp.engine import calc_registration_license as registration
from korean_tax_calc_mcp.engine import calc_rent_credit as rent
from korean_tax_calc_mcp.engine import calc_vat as vat
from korean_tax_calc_mcp.engine import calc_vat_simplified_old as old
from korean_tax_calc_mcp.engine import calc_vat_timing as timing
from korean_tax_calc_mcp.engine import calc_vehicle_tax as vehicle
from korean_tax_calc_mcp.engine.calc_building import residual_rate
from korean_tax_calc_mcp.engine.calc_nonprofit import nonprofit_reserve_limit
from korean_tax_calc_mcp.engine.errors import NoYearTable
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, rate_rows, select_rate


@pytest.mark.parametrize("group", ["vat", "vat_timing", "vat_acquisition", "vat_local"])
def test_rows_and_inclusive_bounds(group):
    specs = json.loads((files("korean_tax_calc_mcp") / "data" / "rates" / (group + ".json")).read_text("utf-8"))
    for item, spec in specs.items():
        name = f"{group}.{item}"
        assert spec["basis"].strip() and spec["kind"] in ("date", "year")
        is_date = spec["kind"] == "date"
        step = timedelta(days=1) if is_date else 1
        rows = rate_rows(name)
        assert rows and len(rows) == len(spec["rows"])
        previous = None
        for raw, row in zip(spec["rows"], rows):
            assert type(row.start) is (date if is_date else int)
            assert row.start == (date.fromisoformat(raw["start"]) if is_date else raw["start"])
            assert row.source == raw["source"] and row.source.strip()
            assert select_rate(name, row.start - step) == previous
            assert select_rate(name, row.start) == row
            # JSON 부호화는 1, 1.0, true, "1"을 구별하며 중첩된 값의 타입·순서도 대조한다.
            assert json.dumps(row.value) == json.dumps(raw["value"])
            if previous:
                assert previous.start < row.start and previous.value != row.value
            previous = row
        first, last = rate_bounds(name)
        assert first == rows[0].start
        if last is not None:
            assert last == (date.fromisoformat(spec["through"]) if is_date else spec["through"])
            assert last >= rows[-1].start
            assert select_rate(name, last) == rows[-1]
            assert select_rate(name, last + step) is None


def test_deemed_rent_rate_by_supply_period():
    rates = (.018, .016, .018, .021, .018, .012, .012, .029, .035, .031, .031)
    assert list(vat.DEEMED_RENT_RATE) == list(range(2016, 2027))
    for year, rate in enumerate(rates, 2016):
        actual = vat._deemed_rent_rate(year)
        assert type(actual) is float and actual == rate
    for year in (2015, 2027):
        with pytest.raises(NoYearTable, match=f"{year}년 정기예금이자율"):
            vat._deemed_rent_rate(year)


@pytest.mark.parametrize("period, restaurant, mill, entertainment, limits", [
    ("2017-2", (8, 108), (4, 104), (4, 104), (.35, .60, .40)),
    ("2018-1", (9, 109), (4, 104), (4, 104), (.35, .60, .40)),
    ("2018-2", (9, 109), (4, 104), (4, 104), (.40, .65, .45)),
    ("2019-1", (9, 109), (6, 106), (4, 104), (.40, .65, .45)),
    ("2020-1", (9, 109), (6, 106), (2, 102), (.40, .65, .45)),
    ("2021-2", (9, 109), (6, 106), (2, 102), (.40, .65, .45)),
    ("2022-1", (9, 109), (6, 106), (2, 102), (.50, .75, .55)),
])
def test_deemed_input_by_year_and_half(period, restaurant, mill, entertainment, limits):
    assert vat.deemed_input_rate("음식점", period, base=200_000_000) == restaurant
    assert vat.deemed_input_rate("음식점", period, base=200_000_001) == (8, 108)
    assert vat.deemed_input_rate("제조_떡방앗간등", period) == mill
    assert vat.deemed_input_rate("유흥", period) == entertainment
    cases = [(False, False, 1), (True, True, 100_000_000), (True, False, 200_000_001)]
    assert tuple(vat.deemed_input_limit_ratio(period, *args) for args in cases) == limits


@pytest.mark.parametrize("day, amount, industry_rate, food_credit", [
    ("2018-06-30", 48_000_000, .10, 5_000_000),
    ("2018-07-01", 48_000_000, .10, 10_000_000),
    ("2021-06-30", 48_000_000, .10, 10_000_000),
    ("2021-07-01", 80_000_000, .15, 6_500_000),
    ("2024-06-30", 80_000_000, .15, 6_500_000),
    ("2024-07-01", 104_000_000, .15, 6_500_000),
])
def test_supply_day_and_simplified_annual_cap(day, amount, industry_rate, food_credit):
    assert vat.simplified_threshold(day) == amount
    assert vat.value_added_rate("음식점업", day) == industry_rate
    assert vat.card_sales_credit(500_000_000, day, simplified_food_lodging=True) == food_credit
    assert select_rate("vat.simplified_card_cap", 2018).value == 10_000_000


def test_simplified_transition_and_exemption():
    assert [vat.simplified_exempt_threshold(y) for y in (2017, 2018, 2020, 2021, 2027)] == [
        24_000_000, 30_000_000, 30_000_000, 48_000_000, 48_000_000,
    ]
    with pytest.raises(NoYearTable):
        vat.simplified_exempt_threshold(2028)
    assert old._half({"공급일": "2021-07-01"}, 2020) == "상반기"
    assert old._half({"공급일": "2021-06-30"}, 2021) == "상반기"
    assert old._half({"공급일": "2021-07-01"}, 2021) == "하반기"
    assert old._half({"공급일": "2020-07-01"}, 2021) is None
    assert vat.simplified_tax(110_000, .10, 11_000, "2021-1") == 1_000
    assert vat.simplified_tax(110_000, .10, 11_000, "2021-2") == 1_045


@pytest.mark.parametrize("day, expected", [
    ("2016-12-31", (.005, .001, .003, .01, .005, .01)),
    ("2017-01-01", (.005, .005, .01, .005, .003, .01)),
    ("2018-12-31", (.005, .005, .01, .005, .003, .01)),
    ("2019-01-01", (.003, .003, .005, .005, .003, .005)),
])
def test_invoice_penalties_by_supply_day(day, expected):
    cases = (("지연전송", False), ("지연전송", True), ("미전송", True), ("지연수취", False),
             ("매출처별합계표_예정분확정제출", False), ("신용카드매입공제", False))
    assert tuple(vat.invoice_penalty_rate(kind, day, designated) for kind, designated in cases) == expected


def test_confirmation_filing_and_acquisition_are_distinct():
    assert vat.bad_debt_eligible("2015-01-01", "2019-2")["기간(년)"] == 5
    assert vat.bad_debt_eligible("2015-01-01", "2020-1")["기간(년)"] == 10
    assert vat.late_payment_rate_segments("2019-02-11", 2) == [(1, .0003), (1, .00025)]
    assert vat.late_payment_rate_segments("2022-02-14", 2) == [(1, .00025), (1, .00022)]
    assert vat.e_filing_credit_amount("2026-02-26", "확정") == 10_000
    assert vat.e_filing_credit_amount("2026-02-27", "확정") == 5_000
    assert vat.simplified_electronic_credits(2027, 2_000_000, False, None, 12_000, 100) == (0, 999_900)
    assert vat.simplified_electronic_credits(2028, 2_000_000, False, None, 12_000, 100) == (0, 0)
    start, factor, _ = vat._INVENTORY_CREDIT_ERAS[0]
    assert start == date(2021, 7, 1) and type(factor) is Fraction and factor == Fraction(945, 1000)


@pytest.mark.parametrize("day, era", [
    ("2017-12-31", "2016~2017"), ("2018-01-01", "2018"), ("2018-12-31", "2018"),
    ("2019-01-01", "2019~2021"), ("2021-12-31", "2019~2021"), ("2022-01-01", "2022~"),
])
def test_advance_invoice_depends_on_original_supply_day(day, era):
    supplied = date.fromisoformat(day)
    assert timing._rule17_era(supplied) == era
    issued = supplied - timedelta(days=12)
    invoice = {"발급일": issued, "수령일": issued - timedelta(days=1), "별도기재": False,
               "지급시기": None, "조기환급": True}
    assert timing._special_ok(invoice, supplied, False, False)[0] is (era != "2016~2017")
    invoice["수령일"] = None
    assert timing._special_ok(invoice, supplied, False, False)[0] is (era == "2022~")


@pytest.mark.parametrize("acquired, contracted, expected", [
    ("2020-08-11", "2020-07-11", 5_000_000),
    ("2020-08-12", "2020-07-10", 5_000_000),
    ("2020-08-12", "2020-07-11", 40_000_000),
])
def test_house_acquisition_and_contract_dates(acquired, contracted, expected):
    result = house.calculate(
        "개인 주택 매매", date.fromisoformat(acquired), 500_000_000, True, 2, True, False, False,
        False, None, None, None, None, contract_date=date.fromisoformat(contracted),
    )
    assert result["결과"]["취득세"] == expected


def test_house_and_vehicle_compatibility_tables():
    assert list(house._RATE_TABLE) == [date(2020, 1, 1), date(2025, 1, 1)]
    assert list(house._RELIEF_TABLE) == [date(2025, 1, 1), date(2026, 1, 1)]
    assert all(row == (1_200_000_000, 2_000_000, 3_000_000, 5_000_000) for row in house._RELIEF_TABLE.values())
    for year in (2026, 2027):
        assert vehicle._YEAR_TABLE[year]["cc_rates"] == ((1000, 80), (1600, 140))
        assert vehicle._PREPAY_PERCENT[year] == 5
    assert list(registration.RATES_BY_YEAR[2027].real_estate_rates) == [
        "저당권 설정", "근저당권 설정", "전세권 설정", "가등기", "말소",
    ]
    assert registration.RATES_BY_YEAR[2026].corporate.per_mille == (4, 2, 1)
    assert registration.RATES_BY_YEAR[2027].corporate is None


def test_market_ratios_caps_and_sunset():
    assert list(prop._MARKET_RATES) == list(range(2021, 2030))
    assert prop._MARKET_RATES[2021] is None
    assert prop._MARKET_RATES[2022] == ("0.45",) * 3
    assert all(prop._MARKET_RATES[y] == ("0.43", "0.44", "0.45") for y in range(2023, 2027))
    assert all(prop._MARKET_RATES[y] is None for y in range(2027, 2030))
    assert [(r.large_family_area_limit, r.rent_limit) for r in rent.RULES.values()] == [
        (None, 10_000_000), (None, 10_000_000), (100, 10_000_000), (100, 14_000_000),
    ]
    assert residual_rate("철근콘크리트조", 1900, 2015)[0] == .2
    assert residual_rate("철근콘크리트조", 1900, 2016)[0] == .1
    for year, expected in [(2028, 100), (2029, 50)]:
        result = nonprofit_reserve_limit(year, 0, 0, other_income=100, entity="조특법74")
        assert result["결과"]["기타분_한도"] == expected


@pytest.mark.parametrize("name, start, through", [
    ("vat_local.lease_priority", "2018-01-01", "2027-12-31"),
    ("vat_local.transferred_property", "2023-04-01", "2027-12-31"),
    ("vat_local.transferred_due_date", "2024-01-01", "2027-12-31"),
    ("vat_local.local_lease", "2023-05-04", "2027-12-31"),
    ("vat_acquisition.house_contract_alternative", "2020-08-12", "2024-12-31"),
])
def test_priority_and_transition_start_end(name, start, through):
    first, last = date.fromisoformat(start), date.fromisoformat(through)
    assert select_rate(name, first - timedelta(days=1)) is None
    assert select_rate(name, first).value is True and select_rate(name, last).value is True
    assert select_rate(name, last + timedelta(days=1)) is None


@pytest.mark.parametrize("supply, issue, deductible", [
    ("2019-02-11", "2019-07-26", False),
    ("2019-02-12", "2019-07-26", True),
    ("2022-02-14", "2023-02-01", False),
    ("2022-02-15", "2023-02-01", True),
    ("2022-02-14", "2022-01-01", False),
    ("2022-02-15", "2022-01-01", True),
])
def test_invoice_window_uses_supply_date(supply, issue, deductible):
    actual, _, _ = vat._is_late_invoice_deduction(supply, issue)
    assert actual is deductible


def test_gift_categories_and_housing_land_paragraphs():
    for half, expected in [((2024, 1), "나목(설날·추석·창립기념일·생일 등)"), ((2024, 2), "다목(창립기념일·생일 등)")]:
        assert vat._gift_group("창립기념일·생일", half) == expected
    assert vat._HOUSING_LAND_RULES == (
        ((2016, 1), 5, 10, "제1항·제2항", "제2항"),
        ((2024, 2), 5, 10, "제1항~제3항", "제3항"),
    )
    assert vat._MILEAGE_FROM == "2017-04-01"


@pytest.mark.parametrize("day, expected", [
    ("2026-12-31", None), ("2027-01-01", "법률 제21308호"),
    ("2027-09-08", "법률 제21308호"), ("2027-09-09", "법률 제21901호"),
    ("2027-12-31", "법률 제21901호"), ("2028-01-01", None),
])
def test_registration_edition_by_registration_day(day, expected):
    row = select_rate("vat_local.registration_edition", date.fromisoformat(day))
    assert (row.value if row else None) == expected


def test_local_annual_tables_preserve_units():
    for year in (2026, 2027):
        amounts = select_rate("vat_local.license", year).value
        assert amounts["제1종"] == [67_500, 45_000, 27_000]
        assert amounts["제5종"] == [18_000, 7_500, 4_500]
        rule = select_rate("vat_local.nonresidential", year).value
        assert (rule["market_ratio"], rule["burden_ratio"]) == ("0.70", "1.50")
        assert rule["brackets"]["종합합산 토지"][-1] == [100_000_000, 250_000, "0.005"]
        assert select_rate("vat_local.fire_nonhouse", year).value == "0.70"
        assert select_rate("vat_local.fire_brackets", year).value[0] == [64_000_000, 49_100, "0.0012"]
        family = select_rate("vat_acquisition.vehicle_family", year).value
        assert (family["two_child_percent"], family["two_child_cap"], family["three_child_cap"]) == (50, 700_000, 1_400_000)
    assert select_rate("vat_local.fire_nonhouse", 2025) is None
    assert select_rate("vat_local.fire_nonhouse", 2028) is None
    assert select_rate("vat_local.linked_national_year", 2027).value == 2026


@pytest.mark.parametrize("acquired, presale, expected", [
    ("2020-03-31", False, 16_000_000), ("2020-04-01", False, 18_640_000),
    ("2022-12-31", True, 16_000_000), ("2023-01-01", True, 18_640_000),
])
def test_pre_2020_contract_purchase_windows(acquired, presale, expected):
    result = house.calculate(
        "개인 주택 매매", date.fromisoformat(acquired), 800_000_000, False, 1, False, False, False,
        False, None, None, None, None, contract_date=date(2019, 12, 31), presale=presale,
    )
    assert result["결과"]["취득세"] == expected


def test_legacy_period_and_year_input_handling():
    assert vat.simplified_exempt_threshold(2027.0) == 48_000_000
    with pytest.raises(TypeError) as error:
        vat.simplified_exempt_threshold("2018")
    assert str(error.value) == "'<=' not supported between instances of 'str' and 'int'"
    # 해당 월로 과세기간을 구할 수 있으면 옛 부가세 부품은 날짜 문자열 자체를 비교했다.
    assert vat.simplified_threshold("2021-06-31") == 48_000_000
    assert vat.card_sales_credit(1_000_000_000, "2018-06-31") == 5_000_000
    assert vat.card_sales_credit(1_000_000_000, "2018-07-00") == 5_000_000
