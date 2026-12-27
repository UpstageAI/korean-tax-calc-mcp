"""소득세 연도표의 지원 범위, 개정 전후 금액·기준일과 기존 엔진의 자료형."""
import json
import math
from datetime import date, timedelta
from fractions import Fraction
from importlib.resources import files

import pytest

from korean_tax_calc_mcp.audit.agents.precheck import income as audit
from korean_tax_calc_mcp.engine import calc_income as income
from korean_tax_calc_mcp.engine.rate_table import rate_rows, rate_years, select_rate
from korean_tax_calc_mcp.server_tools import business_income, employment_income, financial_income


def test_income_tables_at_every_boundary():
    directory = files("korean_tax_calc_mcp") / "data" / "rates"
    for path in directory.iterdir():
        if not (path.name.startswith("income") and path.name.endswith(".json")):
            continue
        for item, spec in json.loads(path.read_text(encoding="utf-8")).items():
            name = f"{path.name[:-5]}.{item}"
            assert spec["basis"].strip()
            assert spec["kind"] in {"year", "date"}
            parse = date.fromisoformat if spec["kind"] == "date" else int
            step = timedelta(days=1) if spec["kind"] == "date" else 1
            previous = None
            for raw in spec["rows"]:
                assert type(raw["start"]) is (str if spec["kind"] == "date" else int)
                start = parse(raw["start"])
                assert previous is None or previous.start < start
                assert select_rate(name, start - step) == previous
                row = select_rate(name, start)
                assert row.start == start and row.source.strip() == raw["source"]
                # 직렬화한 값으로 정수 1, 실수 1.0, 참을 구별한다.
                assert json.dumps(row.value, ensure_ascii=False) == json.dumps(raw["value"], ensure_ascii=False)
                assert previous is None or row.value != previous.value
                previous = row
            assert previous is not None
            if "through" in spec:
                end = parse(spec["through"])
                assert select_rate(name, end) == previous
                assert select_rate(name, end + step) is None
                if spec["kind"] == "year":
                    assert rate_years(name) == range(spec["rows"][0]["start"], end + 1)


@pytest.mark.parametrize("year,top,lower,anonymous,athlete,p2p,business", [
    (2016, .38, 12_000_000, .38, .03, .25, .03),
    (2017, .40, 12_000_000, .38, .03, .25, .03),
    (2018, .42, 12_000_000, .40, .03, .25, .03),
    (2019, .42, 12_000_000, .42, .20, .25, .03),
    (2020, .42, 12_000_000, .42, .20, .14, .03),
    (2021, .45, 12_000_000, .42, .20, .14, .03),
    (2022, .45, 12_000_000, .42, .20, .14, .03),
    (2023, .45, 14_000_000, .45, .20, .14, .03),
    (2026, .45, 14_000_000, .45, .20, .14, .03),
    (2027, .45, 14_000_000, .45, .20, .14, .02),
])
def test_income_and_withholding_rates(year, top, lower, anonymous, athlete, p2p, business):
    brackets = income.RATES[min(2026, year)]
    assert type(brackets) is list
    assert brackets[0] == (lower, .06) and brackets[-1] == (math.inf, top)
    assert all(type(pair) is tuple and type(pair[1]) is float for pair in brackets)
    assert all(type(cap) is int for cap, _ in brackets[:-1])
    for kind, expected in zip(("비실명", "외국인직업운동가", "온투업이자", "사업"), (anonymous, athlete, p2p, business)):
        actual = income.withholding_rate(kind, year)
        assert type(actual) is float and actual == expected


def test_exported_year_tables_preserve_keys_order_and_units():
    assert list(income.RATES) == list(range(2016, 2027))
    assert income.RATES[2019] is income._R2018
    assert income.RATES[2026] is income._R2023
    assert list(income.RETIREMENT_NEW_RULE_SHARE.items()) == [
        (year, Fraction(n, 5)) for n, year in enumerate(range(2016, 2020), 1)
    ]
    assert all(type(rate) is Fraction for rate in income.RETIREMENT_NEW_RULE_SHARE.values())
    assert list(income.INCOME_DEEMED_RENT_RATE.items()) == list(zip(range(2016, 2027), [
        .018, .016, .018, .021, .018, .012, .012, .029, .035, .031, .031,
    ]))
    assert list(income._EXEC_RETIREMENT_MULTIPLIERS.items()) == [
        (year, (3, 0) if year < 2020 else (3, 2)) for year in range(2016, 2027)
    ]
    assert list(income._CARD_PERIODS) == [2020, 2022, 2023]
    assert income._CARD_PERIODS[2022] == (("대중교통", "_하반기", 7, 12, 80),)
    assert list(income._CARD_CULTURE_START.items()) == [
        ("도서공연", (2018, 7)), ("박물관미술관", (2019, 7)), ("신문", (2021, 1)),
        ("영화관", (2023, 7)), ("체육시설", (2025, 7)),
    ]


@pytest.mark.parametrize("year,limits,market,transit,growth", [
    (2016, (300, 300, 300), 30, 30, 0), (2017, (300, 300, 200), 30, 30, 0),
    (2018, (300, 250, 200), 40, 40, 0), (2019, (300, 250, 200), 40, 40, 0),
    (2020, (330, 280, 230), 40, 40, 0), (2021, (300, 250, 200), 40, 40, 10),
    (2022, (300, 250, 200), 40, 40, 20), (2023, (300, 250, 250), 40, 80, 0),
    (2024, (300, 250, 250), 40, 40, 10), (2025, (300, 250, 250), 40, 40, 0),
    (2026, (300, 250, 250), 40, 40, 0), (2027, (300, 250, 250), 40, None, 0),
])
def test_card_annual_rules(year, limits, market, transit, growth):
    assert income._CARD_YEAR_RULES[year] == (limits, market, transit, growth)


@pytest.mark.parametrize("year,age,age_2017,amounts", [
    (2016, None, None, (150000, 300000, 300000)), (2018, None, None, (150000, 300000, 300000)),
    (2019, 7, 7, (150000, 300000, 300000)), (2020, 7, 7, (150000, 300000, 300000)),
    (2023, 8, 8, (150000, 300000, 300000)), (2024, 8, 8, (150000, 350000, 300000)),
    (2025, 8, 8, (250000, 550000, 400000)), (2026, 9, 13, (250000, 550000, 400000)),
    (2027, 10, 13, (250000, 550000, 400000)),
])
def test_child_amounts_and_birth_cohort(year, age, age_2017, amounts):
    assert income._child_age_rule(year, 2016)[0] == age
    assert income._child_age_rule(year, 2017)[0] == age_2017
    assert income._child_basic_amounts(year)[0] == amounts


def test_grandchild_depends_on_settlement_date_for_same_income_year():
    children = [{"relation": "손자녀", "basic_deduction": True, "age": 10}]
    for settled, expected in [("2023-12-31", 0), ("2024-01-01", 150000)]:
        assert income.child_tax_credit(2023, children, settled)["결과"]["기본분_①"] == expected


def test_payment_work_and_income_years_are_distinct():
    result = employment_income._daily_worker_withholding_calc(200000, 2019, "2018-12-31", 1)
    assert result["결과"]["근로소득공제(1일)"] == 100000
    assert result["결과"]["원천징수세액"] == 2700
    assert select_rate("income.birth_cutoff", 2024).value == "2021-01-01"
    assert select_rate("income_precheck.birth_cutoff", 2025) is None
    assert select_rate("income.pregnancy", 2026) is None
    assert select_rate("income.pregnancy", 2027).value is True


@pytest.mark.parametrize("year,rate,cap,age,term", [
    (2017, .7, 1500000, 29, 3), (2018, .9, 1500000, 34, 5),
    (2022, .9, 1500000, 34, 5), (2023, .9, 2000000, 34, 5),
])
def test_sme_check(year, rate, cap, age, term):
    rule = audit._sme_rule(year)
    assert rule == {"한도": cap, "청년율": rate, "청년기간": term, "청년상한": age}
    assert type(rule["청년율"]) is float


@pytest.mark.parametrize("year,preferential,income_limit,cap", [
    (2017, None, None, 7500000), (2018, .12, 40000000, 7500000),
    (2021, .12, 45000000, 7500000), (2023, .17, 45000000, 7500000),
    (2024, .17, 45000000, 10000000), (2027, .17, 45000000, 14000000),
])
def test_rent_credit_check(year, preferential, income_limit, cap):
    rule = audit._rent_rule(year)
    assert type(rule) is tuple
    assert (rule[3], rule[5], rule[6]) == (preferential, income_limit, cap)


@pytest.mark.parametrize("paid,expected", [
    ((2018, 12), date(2019, 2, 28)), ((2019, 1), date(2019, 4, 10)),
    ((2019, 12), date(2020, 1, 31)), ((2020, 1), date(2020, 4, 30)),
    ((2021, 6), date(2021, 7, 31)), ((2021, 7), date(2021, 8, 31)),
])
def test_daily_statement_deadline_by_payment_month(paid, expected):
    assert audit._daily_due(*paid) == expected


@pytest.mark.parametrize("year,home", [
    (2016, (85, 300000000)), (2017, (60, 300000000)), (2018, (60, 300000000)),
    (2019, (40, 200000000)), (2027, (40, 200000000)), (2028, None),
])
def test_small_home_cutoffs(year, home):
    assert business_income._소형주택_제외기준(year) == home


def test_registration_application_and_change_notice():
    for day, allowed in [("2020-07-10", True), ("2020-07-11", False)]:
        for attr in ("등록신청일", "단기에서_변경신고일"):
            house = {"임대유형": "단기", "등록신청일": "2019-01-01", attr: day}
            assert business_income._등록임대_판정(2020, house, "주택")[0] is allowed


def test_religious_income_exports_keep_types_and_open_final_period():
    assert [(start, end, amount, per_child) for start, end, amount, per_child, _ in financial_income._종교인_보육_월한도] == [
        (2018, 2023, 100000, False), (2024, 2025, 200000, False), (2026, None, 200000, True),
    ]
    assert all(isinstance(row, tuple) for row in financial_income._종교인_식사대_월한도)


def test_last_supported_year_and_missing_table_messages():
    assert income.pension_income(2027)["결과"]["연금소득금액"] == 0
    assert income.pension_income(2028)["문제"] == ["year=2028은(는) 지원 범위(2016~2027) 밖"]
    with pytest.raises(income.NoYearTable, match=r"^원천징수세율 연도표 없음: 2028 \(지원 2016~2027\)$"):
        income.withholding_rate("사업", 2028)
    with pytest.raises(ValueError):
        rate_years("income_withholding.small_notice")
    with pytest.raises(ValueError):
        rate_years("income.earned_cap")
    assert rate_rows("income_retirement.transition")[-1].value == 80


@pytest.mark.parametrize("name,first,last", [
    ("income.welfare_exclusion", 2021, None),
    ("income.invention_other", 2016, 2016),
    ("income.invention_related", 2024, None),
    ("income.loan_related", 2024, None),
    ("income.foreign_talent", 2025, None),
    ("income.researcher_related", 2021, None),
    ("income.unwithheld_interest", 2016, 2016),
    ("income.religious_tax", 2018, None),
    ("income.small_rent_exempt", 2016, 2018),
    ("income.resident_rent", 2027, None),
    ("income.retired_invention_separate", 2020, None),
    ("income.penalty_separate", 2020, None),
    ("income.art_business", 2021, None),
    ("income.gaming_midyear", 2016, 2016),
    ("income.misc_expense_note", 2018, 2018),
    ("income.foster_care", 2027, None),
    ("income.dividend_payment_note", 2024, 2024),
    ("income_business.fixed_asset", 2018, None),
    ("income_business.current_revenue", 2019, None),
    ("income_business.prior_asset", 2020, None),
    ("income_business.service_group_b", 2023, None),
    ("income_business.pending_rate", 2027, 2027),
    ("income_business.all_registered", 2019, 2019),
    ("income_business.registration_transition", 2020, 2020),
    ("income_cards.all_months", 2020, 2020),
    ("income_cards.used_car_excluded", 2016, 2016),
    ("income_cards.market_growth", 2022, 2022),
    ("income_cards.spring_increase", 2023, 2023),
    ("income_cards.culture", 2018, None),
    ("income_cards.culture_all_pay", 2027, None),
    ("income_precheck.rent_youth", 2027, None),
    ("income_withholding.athlete_contract", 2019, 2024),
    ("income_withholding.daily_work_date_note", 2019, 2019),
    ("income_withholding.foreign_corp_other", 2027, None),
])
def test_old_applicability_windows(name, first, last):
    for year in range(2015, 2029):
        row = select_rate(name, year)
        if year >= first and (last is None or year <= last):
            assert row.value is True
        else:
            assert row is None


@pytest.mark.parametrize("name,day,before,after", [
    ("income_business.rental_term", "2020-08-18", 4, 10),
    ("income.slot_floor", "2016-07-01", 5000000, 2000000),
    ("income.racing_floor", "2016-07-01", {"정액기준": None, "배수기준상한": None}, {"정액기준": 100000, "배수기준상한": 2000000}),
    ("income_withholding.small_business", "2024-07-01", None, True),
    ("income_withholding.pre_notice", "2026-07-01", None, True),
    ("income_withholding.post_notice", "2026-07-01", None, True),
    ("income_withholding.pre_notice_due", "2027-01-01", None, True),
    ("income_withholding.post_month_end", "2027-01-01", None, True),
    ("income_withholding.small_notice", "2022-01-01", 1000000, 1500000),
    ("income_withholding.statement", "2018-01-01", [.02, .01], [.01, .005]),
    ("income_withholding.daily_statement", "2021-07-01", None, [.0025, .00125]),
    ("income.dividend_business_year_check", "2029-01-01", None, True),
    ("income_precheck.excluded_industries", "2025-02-28", None, ["통관", "가상자산", "수의", "부동산 임대", "부동산임대"]),
])
def test_old_date_cutoffs(name, day, before, after):
    at = date.fromisoformat(day)
    for target, expected in [(at - timedelta(days=1), before), (at, after)]:
        row = select_rate(name, target)
        actual = row.value if row else None
        assert actual == expected and type(actual) is type(expected)


@pytest.mark.parametrize("name,year,expected", [
    ("income.earned_cap", 2019, None), ("income.earned_cap", 2020, 20000000),
    ("income.earned_credit_high_band", 2023, {"총급여": 120000000, "최저한도": 200000, "기본한도": 500000}),
    ("income.pension_threshold", 2023, 12000000), ("income.pension_threshold", 2024, 15000000),
    ("income.dependent_limits", 2026, [1000000, 5000000]), ("income.dependent_limits", 2027, [3000000, 7500000]),
    ("income.preschool_institution", 2026, False), ("income.preschool_institution", 2027, True),
    ("income.birth_exemption", 2023, None), ("income.birth_exemption", 2024, "전액·월한도"), ("income.birth_exemption", 2025, "전액"),
    ("income.art_expense_bands", 2020, {"구간한도": 100000000, "기본율": .9, "초과율": .8, "기본경비": 90000000}),
    ("income_business.home_price", 2022, 900000000), ("income_business.home_price", 2023, 1200000000),
    ("income_business.expensive_pair", 2026, 1200000000),
    ("income_business.estimate_multiplier", 2019, {"간편장부대상자": 2.6, "복식부기의무자": 3.2}),
    ("income_business.estimate_multiplier", 2020, {"간편장부대상자": 2.8, "복식부기의무자": 3.4}),
    ("income_cards.pay_cap", 2017, "전체"), ("income_cards.pay_cap", 2018, "저급여"), ("income_cards.pay_cap", 2023, None),
    ("income_cards.child_limit", 2026, {"자녀수": 2, "저급여": 500000, "그밖": 250000}),
    ("income_cards.combined_limit", 2023, [3000000, 2000000]), ("income_cards.combined_limit", 2027, [2000000, 1000000]),
    ("income_child.birth", 2016, [300000]), ("income_child.birth", 2017, [300000, 500000, 700000]), ("income_child.birth", 2027, None),
    ("income_child.young_extra", 2017, 150000), ("income_child.young_extra", 2018, None),
])
def test_old_year_values(name, year, expected):
    row = select_rate(name, year)
    actual = row.value if row else None
    assert actual == expected and type(actual) is type(expected)


def test_retirement_service_deduction_each_band():
    for years, old, revised in [(5, 1500000, 5000000), (10, 4000000, 15000000),
                                (20, 12000000, 40000000), (21, 13200000, 43000000)]:
        assert income.retirement_service_deduction(years, 2022) == old
        assert income.retirement_service_deduction(years, 2023) == revised


@pytest.mark.parametrize("year,included", [(2015, True), (2028, False)])
def test_pension_item_helper_at_outer_years(year, included):
    result = income._process_income_items(year, [{"kind": "사적연금", "amount": 13000000}], income._load_income_rules())
    assert (result["income"] > 0) is included
