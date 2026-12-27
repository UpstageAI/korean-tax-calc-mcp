"""세무조정 등 시행일표의 경계와 기준판의 값·자료형을 대조한다."""
from datetime import date, timedelta
from importlib.resources import files
import json

import pytest

from korean_tax_calc_mcp.engine import calc_acquisition_general as acquisition
from korean_tax_calc_mcp.engine import calc_business_recapture as recapture
from korean_tax_calc_mcp.engine import calc_corp_local_income as local
from korean_tax_calc_mcp.engine import calc_inhgift as inhgift
from korean_tax_calc_mcp.engine import calc_refund_interest as refund
from korean_tax_calc_mcp.engine.rate_table import rate_applies, rate_bounds, rate_rows, select_rate


DAY = timedelta(days=1)


def test_adj_tables_and_every_boundary():
    directory = files("korean_tax_calc_mcp") / "data" / "rates"
    for group in ("adj", "adj_accrual", "adj_inhgift", "adj_local", "adj_recapture", "adj_refund"):
        specs = json.loads((directory / (group + ".json")).read_text(encoding="utf-8"))
        for item, spec in specs.items():
            name = f"{group}.{item}"
            assert spec["basis"].strip() and spec["kind"] in {"date", "year"}
            is_date = spec["kind"] == "date"
            step = DAY if is_date else 1
            previous = None
            rows = rate_rows(name)
            assert rows and len(rows) == len(spec["rows"])
            for raw, row in zip(spec["rows"], rows):
                assert type(raw["start"]) is (str if is_date else int)
                assert type(row.start) is (date if is_date else int)
                assert row.start == (date.fromisoformat(raw["start"]) if is_date else raw["start"])
                assert row.source == raw["source"] and row.source.strip()
                # JSON 표기는 중첩 값의 정수·실수·불리언과 사전 키 순서까지 구별한다.
                assert json.dumps(row.value) == json.dumps(raw["value"])
                if previous is not None:
                    assert previous.start < row.start and previous.value != row.value
                assert select_rate(name, row.start - step) == previous
                assert select_rate(name, row.start) == row
                previous = row
            first, last = rate_bounds(name)
            assert first == rows[0].start
            if last is not None:
                assert last == (date.fromisoformat(spec["through"]) if is_date else spec["through"])
                assert select_rate(name, last) == rows[-1]
                assert select_rate(name, last + step) is None


@pytest.mark.parametrize("name,first,last", [
    ("adj.settlement", "2019-02-12", None),
    ("adj.overdue_receivables", 2020, None),
    ("adj.related_at_loan", "2021-01-01", None),
    ("adj.voucher_receipt", 2026, None),
    ("adj.receipt_change", "2021-01-01", None),
    ("adj.receipt_review_year", 2020, 2020),
    ("adj.check_treasury_gain", 2027, None),
    ("adj.redemption_premium", "2024-02-29", None),
    ("adj_refund.national_claim", "2021-02-17", None),
    ("adj_refund.local_claim", "2022-01-01", None),
    ("adj_local.merger", "2023-03-14", None),
    ("adj_local.burdened_gift", "2024-01-01", None),
    ("adj_local.resident_site", 2021, 2027),
    ("adj_inhgift.late_filing", "2020-01-01", None),
    ("adj_inhgift.fractional_years", 2016, 2016),
    ("adj_inhgift.gift_year", 2016, 2027),
    ("adj_inhgift.marriage_birth", "2024-01-01", None),
    ("adj_inhgift.prior_gift_expired", "2026-01-01", None),
    ("adj_inhgift.revised_kinship", "2025-03-14", None),
    ("adj_accrual.daily_penalty", "2027-01-01", None),
    ("adj_accrual.designated", "2026-07-01", None),
    ("adj_accrual.collection_due", "2016-01-01", "2027-12-31"),
])
def test_applicable_window(name, first, last):
    if isinstance(first, str):
        first = date.fromisoformat(first)
        last = date.fromisoformat(last) if last else None
    step = DAY if isinstance(first, date) else 1
    assert rate_bounds(name) == (first, last)
    assert not rate_applies(name, first - step)
    assert rate_applies(name, first)
    if last is not None:
        assert rate_applies(name, last)
        assert not rate_applies(name, last + step)


def test_adjustments_when_dates_are_missing():
    def values(item):
        return [(r.start, r.value) for r in rate_rows("adj." + item)]

    assert values("settlement_year") == [(2018, "직전 연도"), (2019, "시행 연도"), (2020, "시행 후")]
    assert values("redemption_year") == [(2024, "전입일 필요"), (2025, "과세")]
    assert values("entertainment_table_year") == [(2027, 2026)]
    market = ["전통시장", "지역사랑상품권", "온누리상품권"]
    assert values("market") == [
        (2023, {"대상": market[:1], "부칙": "법률 19936 부칙§35"}),
        (2025, {"대상": market[:2], "부칙": "법률 21223 부칙§31"}),
        (2026, {"대상": market, "부칙": "법률 21612 부칙§4"}),
    ]
    assert rate_bounds("adj.market") == (2023, 2028)


def test_refund_period_and_assessment_day_rates():
    starts_and_rates = [
        ("2015-03-06", 25), ("2016-03-07", 18), ("2017-03-15", 16), ("2018-03-19", 18),
        ("2019-03-20", 21), ("2020-03-13", 18), ("2021-03-16", 12), ("2023-03-20", 29),
        ("2024-03-22", 35), ("2025-03-21", 31),
    ]
    previous = None
    for start, expected in starts_and_rates:
        day = date.fromisoformat(start)
        # 환급은 구간별 이율, 추징은 부과일 한 날의 이율을 쓴다.
        result = refund.national_tax_refund_interest(100_000, [(day - 2 * DAY, 100_000)], day)
        segments = result["납부별내역"][0]["구간"]
        assert [(s["일수"], s["연이율"]) for s in segments] == [
            (1, "○○○" if previous is None else previous / 1000), (1, expected / 1000),
        ]
        assert refund.rate_per_thousand_on(day - DAY) == previous
        assert type(refund.rate_per_thousand_on(day)) is int
        assert refund.rate_per_thousand_on(day) == expected
        previous = expected
    assert refund.RATE_RANGE == "2015-03-06~2027-12-31"
    assert refund._RATE_PERIODS[0] == (date.min, date(2015, 3, 5), None)
    assert refund._RATE_PERIODS[-1] == (date(2028, 1, 1), date.max, None)
    assert refund.rate_per_thousand_on(date(2027, 12, 31)) == 31
    assert refund.rate_per_thousand_on(date(2028, 1, 1)) is None


def test_local_rate_tables_and_compatibility_constants():
    caps = (200_000_000, 20_000_000_000, 300_000_000_000, None)
    old = tuple(zip(caps, (90, 190, 210, 240)))
    new = tuple(zip(caps, (100, 200, 220, 250)))
    assert local._RATES == (
        (date(2023, 1, 1), {"일반": old}),
        (date(2025, 1, 1), {"일반": old, "소규모": old[1:]}),
        (date(2026, 1, 1), {"일반": new, "소규모": new[1:]}),
    )
    for _, table in local._RATES:
        for bands in table.values():
            assert all((cap is None or type(cap) is int) and type(rate) is int for cap, rate in bands)
    assert (local._FIRST, local._LAST) == (date(2023, 1, 1), date(2027, 12, 31))
    assert local._EMP_FROM == ((date(2025, 1, 1), 3_600_000),)
    assert rate_bounds("adj_local.payroll_exemption") == (date(2025, 1, 1), date(2027, 12, 1))
    assert (acquisition._FIRST, acquisition._LAST) == (date(2023, 3, 14), date(2027, 12, 31))
    assert list(acquisition._RATES) == [date(2023, 3, 14)]
    assert all(type(value) is int for value in acquisition._RATES[acquisition._FIRST].values())
    assert list(acquisition._RATES[acquisition._FIRST].items()) == [
        ("상속_농지", 230), ("상속", 280), ("증여", 350), ("증여_비영리", 280), ("원시취득", 280),
        ("유상_농지", 300), ("유상", 400), ("분할", 230), ("중과기준", 200), ("농특_기준", 200), ("면세점", 500_000),
    ]


@pytest.mark.parametrize("death,event,expected", [
    ("2019-12-31", "2019-12-31", 2019), ("2019-12-31", "2020-01-01", None),
    ("2020-02-10", "2020-02-11", None), ("2020-02-11", "2022-12-31", 2020),
    ("2020-02-11", "2023-01-01", None), ("2023-02-27", "2023-03-01", None),
    ("2023-02-28", "2028-02-28", 2023), ("2026-12-31", "2029-01-01", 2023),
])
def test_recapture_cohort_and_decree_day(death, event, expected):
    death, event = date.fromisoformat(death), date.fromisoformat(event)
    if expected is None:
        with pytest.raises(ValueError, match="부칙 적용례 원문 필요"):
            recapture._applicable_rules(death, event, None)
    else:
        assert recapture._applicable_rules(death, event, None) == expected


def test_recapture_terms_and_rates_by_confirmed_edition():
    assert rate_bounds("adj_recapture.cohort") == (2019, 2026)
    assert list(recapture._RULES.items()) == [
        (2019, (10, ((7, 100), (8, 90), (9, 80), (10, 70)), "구 상증법 제18조제6항제1호, 구 시행령 제15조제13항")),
        (2020, (7, ((5, 100), (7, 80)), "구 상증법 제18조제6항제1호, 구 시행령 제15조제15항")),
        (2023, (5, (), "상증법 제18조의2제5항, 시행령 제15조제15항")),
    ]
    for year, terms in [(2019, (60, 10, 20, None, True, False)), (2020, (60, 10, 20, None, True, True)),
                        (2023, (None, None, 40, 100, False, True))]:
        rule = select_rate("adj_recapture.rules", year).value
        assert (rule["initial_disposal_months"], rule["initial_disposal_percent"], rule["disposal_percent"],
                rule["flat_recapture_percent"], rule["employment_from_year_end"], rule["interest"]) == terms


@pytest.mark.parametrize("year,rate", [(2015, .1), (2016, .1), (2017, .07), (2018, .05), (2019, .03), (2027, .03)])
def test_inheritance_filing_credit_by_opening_year(year, rate):
    result = inhgift.inheritance_tax(year, 3_000_000_000, children=1)["결과"]
    assert result["신고세액공제"] == int(result["산출세액"] * rate)
    assert all(type(r.value) is float for r in rate_rows("adj_inhgift.inheritance_filing_credit"))


def test_late_filing_uses_filing_day_across_inheritance_years():
    args = dict(year=2019, estate_value=2_000_000_000, children=4, seniors=2, minors=[10], filed=False)
    for day, deduction in [("2019-12-31", 500_000_000), ("2020-01-01", 600_000_000)]:
        result = inhgift.inheritance_tax(**args, late_filed_on=day)
        assert result["계산"]["인적공제_적용액"] == deduction
