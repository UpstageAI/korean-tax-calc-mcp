"""원천징수·양도·주식 묶음의 시행 경계, 기존 계산값과 호환 상수."""
from datetime import date, timedelta
from fractions import Fraction
from importlib.resources import files
import json

import pytest

from korean_tax_calc_mcp.engine import calc, calc_batch0300 as batch, calc_capgains as gains
from korean_tax_calc_mcp.engine import calc_excess_interest as excess, calc_loss_carryback as loss
from korean_tax_calc_mcp.engine import calc_nominee, calc_stock, calc_stock_val as valuation
from korean_tax_calc_mcp.engine import calc_withholding_return as filing
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, rate_names, rate_rows, select_rate


def test_table_shape_and_each_inclusive_boundary():
    directory = files("korean_tax_calc_mcp") / "data" / "rates"
    groups = sorted(p for p in directory.iterdir() if p.name.startswith("wht") and p.name.endswith(".json"))
    assert groups
    for path in groups:
        specs = json.loads(path.read_text(encoding="utf-8"))
        for name in rate_names(path.name[:-5]):
            spec = specs[name.split(".", 1)[1]]
            assert spec["basis"].strip() and spec["kind"] in ("year", "date")
            day = spec["kind"] == "date"
            parse = date.fromisoformat if day else int
            step = timedelta(days=1) if day else 1
            previous = None
            rows = spec["rows"]
            assert rows
            for raw in rows:
                start = parse(raw["start"])
                assert type(raw["start"]) is (str if day else int)
                if previous:
                    assert previous.start < start and previous.value != raw["value"]
                assert select_rate(name, start - step) == previous
                row = select_rate(name, start)
                assert row.start == start and row.source == raw["source"] and row.source.strip()
                # JSON 숫자의 0, 0.0과 false도 구분한다. 중첩된 율·원 단위 금액에 같은 검사를 한다.
                assert json.dumps(row.value) == json.dumps(raw["value"])
                previous = row
            first, end = rate_bounds(name)
            assert first == parse(rows[0]["start"])
            if "through" in spec:
                assert end == parse(spec["through"]) and previous.start <= end
                assert select_rate(name, end) == previous
                assert select_rate(name, end + step) is None
            else:
                assert end is None


def test_filing_history_labels_and_code_order():
    dates = ("2015-03-13 2016-02-25 2016-03-16 2017-03-10 2018-11-26 2019-03-20 2020-03-13 "
             "2021-03-16 2022-03-18 2023-01-01 2023-03-20 2023-12-29 2024-03-22 2025-01-01 "
             "2025-03-21 2026-03-20").split()
    starts = list(map(date.fromisoformat, dates))
    labels = [date.fromisoformat({"2023-01-01": "2022-12-31", "2025-01-01": "2024-12-31"}.get(d, d))
              for d in dates]
    expected = [(start, f"<개정 {d.year}. {d.month}. {d.day}.>") for start, d in zip(starts, labels)]
    assert filing.FORM_HISTORY == expected
    for i, (start, label) in enumerate(expected):
        assert filing.form_for(start)[0] == label
        if i:
            assert filing.form_for(start - timedelta(days=1))[0] == expected[i - 1][1]
    spans = [
        ("A05", "2016-02-25", None), ("A06", "2016-02-25", None),
        ("A43", "2018-01-01", None), ("A44", "2018-01-01", None),
        ("A49", "2021-03-16", None), ("A71", "2022-03-18", "2025-01-01"),
        ("A59", "2023-12-29", None), ("A27", "2026-03-20", None), ("A28", "2026-03-20", None),
    ]
    assert list(filing.CODE_SPAN.items()) == [
        (code, (date.fromisoformat(start), date.fromisoformat(end) if end else None)) for code, start, end in spans
    ]
    for code, (start, stop) in filing.CODE_SPAN.items():
        for day, present in [(start - timedelta(days=1), False), (start, True)]:
            assert (code in [r[0] for r in filing.form_for(day)[1]]) is present
        if stop:
            assert code in [r[0] for r in filing.form_for(stop - timedelta(days=1))[1]]
            assert code not in [r[0] for r in filing.form_for(stop)[1]]


@pytest.mark.parametrize("year, filed, expected", [
    (2025, None, "<개정 2025. 3. 21.>"), (2025, "2026-03-19", "<개정 2025. 3. 21.>"),
    (2025, "2026-03-20", "<개정 2026. 3. 20.>"), (2027, None, "<개정 2026. 3. 20.>"),
    (2028, None, None),
])
def test_filing_year_and_submission_day(year, filed, expected):
    r = filing.withholding_return(year, 1, [{"코드": "A01"}], filed_on=filed)
    if expected:
        assert r["결과"]["적용서식"] == expected
    else:
        assert r["문제"] == ["year=2028 — 귀속연도 2016~2027"]


@pytest.mark.parametrize("assessed, fine, unexplained", [
    ("2021-02-16", 3_650_000_000, 200), ("2021-02-17", 2_000_000_000, 200),
    ("2025-02-27", 2_000_000_000, 200), ("2025-02-28", 1_000_000_000, 100),
    (None, 1_000_000_000, 100),
])
def test_penalty_uses_assessment_day_with_holding_year_fixed(assessed, fine, unexplained):
    r = batch.overseas_account_reporting(2018, [20_000_000_000] * 12, assessed_on=assessed,
                                         unexplained_amount_krw=1000)["결과"]
    assert r["기준금액"] == 500_000_000
    assert type(r["과태료"]) is int and r["과태료"] == fine
    assert r["소명불이행_과태료"] == unexplained


@pytest.mark.parametrize("corrected, pct", [("2020-02-10", 50), ("2020-02-11", 70)])
def test_correction_uses_submission_day_after_old_deadline(corrected, pct):
    r = batch.overseas_account_reporting(2018, [1_000_000_000] * 12, corrected_on=corrected)
    assert r["결과"]["감경비율"] == pct
    assert any("개정 감경표" in s for s in r["판단"]) is (pct == 70)


@pytest.mark.parametrize("year, threshold, window, days", [
    (2017, 1_000_000_000, 2, 183), (2018, 500_000_000, 2, 183), (2019, 500_000_000, 1, 183),
    (2020, 500_000_000, 1, 183), (2021, 500_000_000, 1, 183), (2024, 500_000_000, 1, 183),
    (2025, 500_000_000, 1, 182),
])
def test_reporting_threshold_and_residence_days(year, threshold, window, days):
    r = batch.overseas_account_reporting(year, [2_000_000_000] * 12, overseas_korean_days_in_korea=days)["결과"]
    assert type(r["기준금액"]) is int and r["기준금액"] == threshold
    assert not r["신고의무"] and f"{window}년 전부터 국내 거소 일수 {days}일" in r["면제사유"][0]


@pytest.mark.parametrize("year, paid, expected", [
    (2021, None, 100), (2022, None, None), (2023, None, None), (2024, None, 200),
    (2024, "2023-08-07", 100), (2022, "2023-08-08", 200),
])
def test_treaty_limit_uses_paid_day_before_year_default(year, paid, expected):
    country = dict(country="러시아", foreign_income=1000, foreign_tax=200, treaty_rate=0.1, gross_amount=1000,
                   russia_override=True, tax_paid_on=paid)
    r = batch.individual_foreign_tax_credit(year, 1000, 1000, [country])
    if expected is None:
        assert "납부일(tax_paid_on)이 필요함" in r["문제"][0]
    else:
        assert r["결과"]["외국납부세액공제액"] == expected


@pytest.mark.parametrize("day, rate", [
    ("2017-12-31", .02), ("2018-01-01", .03), ("2025-12-31", .03), ("2026-01-01", .04), ("", .03),
])
def test_invoice_rate_uses_issue_day(day, rate):
    actual = calc.fake_invoice_rate(day)
    assert type(actual) is float and actual == rate


@pytest.mark.parametrize("day, expected", [
    ("2017-12-31", None), ("2018-01-01", .50), ("2020-12-31", .50), ("2021-01-01", None),
    ("2021-05-31", None), ("2021-06-01", .60), ("2027-12-31", .60), ("2028-01-01", None),
])
def test_presale_gaps_and_end(day, expected):
    r = gains._분양권_세율(date.fromisoformat(day), 2, True, False)
    if expected is None:
        assert r["error"] == "지원 안 함 — 분양권 양도 시기"
    else:
        assert type(r[1]) is float and r[1] == expected


def test_multi_house_rates_and_extension_periods():
    assert [(p["부터"].isoformat(), p["까지"].isoformat(), p["2주택"], p["3주택"]) for p in gains._중과_기간] == [
        ("2018-04-01", "2021-05-31", .10, .20), ("2021-06-01", "2027-12-31", .20, .30),
    ]
    assert all(list(p) == ["부터", "까지", "2주택", "3주택", "단기비교", "근거"] for p in gains._중과_기간)
    assert gains._한시배제_12호[:3] == (date(2019, 12, 17), date(2020, 6, 30), 10)
    assert [(a, b) for a, b, _ in gains._한시배제_12호의2] == [
        (date(y, 5, 10), date(y + 1, 5, 9)) for y in range(2022, 2026)
    ]
    assert (gains.rate_year(2026), gains.rate_year(2027), gains.rate_year(2028)) == (2026, 2026, 2028)


@pytest.mark.parametrize("day, floor, premium, kin", [
    ("2017-03-31", None, .30, (6, 4)), ("2017-04-01", .70, .30, (6, 4)),
    ("2018-03-31", .70, .30, (6, 4)), ("2018-04-01", .80, .30, (6, 4)),
    ("2019-12-31", .80, .30, (6, 4)), ("2020-01-01", .80, .20, (6, 4)),
    ("2022-12-31", .80, .20, (6, 4)), ("2023-01-01", .80, 0.0, (4, 3)),
])
def test_valuation_and_kinship(day, floor, premium, kin):
    d = date.fromisoformat(day)
    assert valuation._floor_ratio_inh(d)[0] == floor
    p = valuation._premium(d, True, True, False, True, None)[0]
    assert type(p) is float and p == premium
    assert type(calc_stock._kin_limits(d)) is tuple and calc_stock._kin_limits(d) == kin


@pytest.mark.parametrize("at, previous, current", [
    ("2017-02-07", (True, False, False), (True, True, False)),
    ("2018-02-13", (True, True, False), (False, True, False)),
    ("2026-02-27", (False, True, False), (False, True, True)),
])
def test_nav_only_rules_on_valuation_date(at, previous, current):
    day = date.fromisoformat(at)
    for d, expected in [(day - timedelta(days=1), previous), (day, current)]:
        reasons, _, limited = valuation._net_asset_only_rule(d)
        assert ("3년연속결손" in reasons, "주식80" in reasons, limited) == expected


def test_nominee_transition_checks_both_dates():
    old, new = date(2018, 12, 31), date(2019, 1, 1)
    assert calc_nominee.regime(old, "명의개서해태", old)[0] == "종전"
    assert calc_nominee.regime(new, "명의개서해태", old)[0] == "종전"
    assert calc_nominee.regime(new, "명의개서해태", new)[0] == "신"
    assert calc_nominee.regime(new, "명의신탁", old)[0] == "신"


@pytest.mark.parametrize("name, expected", [
    ("wht_loss.personal_span", [(2008, 5), (2009, 10), (2019, 10), (2020, 15)]),
    ("wht_loss.choice_span", [(2017, 10), (2019, 10), (2020, 15)]),
    ("wht_batch0300.foreign_credit_years", [(2020, 5), (2021, 10)]),
    ("wht_misc.pension_first_year", [("2013-02-28", 6), ("2013-03-01", 1)]),
    ("wht_misc.gift_window", [("2019-02-11", [3, 3]), ("2019-02-12", [6, 3])]),
    ("wht_batch0300.gift_transfer_years", [("2022-12-31", 5), ("2023-01-01", 10)]),
])
def test_old_and_new_periods(name, expected):
    for at, value in expected:
        actual = select_rate(name, date.fromisoformat(at) if isinstance(at, str) else at).value
        assert type(actual) is type(value) and actual == value


def test_carryback_interest_and_verified_years():
    d = date(2022, 2, 15)
    assert (loss.YEAR_FIRST, loss.YEAR_LAST, loss.INTEREST_FROM) == (2017, 2027, d)
    assert loss._interest("개인", 100_000, d - timedelta(days=1), d, []) == {}
    assert loss._interest("개인", 100_000, d, d + timedelta(days=1), [])["이자상당액"] == 22
    old, _, new = rate_rows("wht_batch0300.assessment")
    assert [Fraction(r) for r in old.value["세율"]] == [Fraction(1, 10), Fraction(3, 20), Fraction(1, 5)]
    assert [Fraction(r) for r in new.value["세율"]] == [Fraction(1, 10)]


def test_excess_interest_fiscal_year():
    assert [excess._arts(y)["정상"] for y in (2019, 2020, 2021)] == ["구 제4조", "구 제4조·제4조의2", "제6조·제7조"]
    for y, expected in [(2021, -100), (2022, 0)]:
        r = excess.excess_interest_limits(y, 100, 0, -200, 0)
        assert r["결과"]["조정소득금액"] == expected
    assert (excess.ORDER_40_FROM, excess.DECREE_2025_FROM) == (2025, 2025)


@pytest.mark.parametrize("name, start, through", [
    ("wht_loss.supported", 2017, 2027),
    ("wht_loss.temporary_carryback", 2020, 2021),
    ("wht_loss.offset_year", 2016, 2027),
    ("wht_loss.disaster_year", 2016, 2027),
    ("wht_interest.supported", 2019, 2027),
    ("wht_capgains.supported", "2017-01-01", "2027-12-31"),
    ("wht_capgains.contract_transition", "2026-05-10", "2026-11-09"),
    ("wht_capgains.filing_transition", "2026-05-10", "2026-12-31"),
    ("wht_misc.nominee_supported", "2016-01-01", "2027-12-31"),
])
def test_original_support_and_transition_intervals(name, start, through):
    if isinstance(start, str):
        start, through = date.fromisoformat(start), date.fromisoformat(through)
        unit = timedelta(days=1)
    else:
        unit = 1
    assert select_rate(name, start - unit) is None
    assert select_rate(name, start) == select_rate(name, through)
    assert select_rate(name, start) is not None
    assert select_rate(name, through + unit) is None


@pytest.mark.parametrize("day, status, expected", [
    ("2018-03-31", "", 40.0), ("2018-04-01", "", 80.0),
    ("2023-02-27", "3년연속결손", 100.0), ("2023-02-28", "3년연속결손", 80.0),
    ("2023-02-27", "존속3년", 80.0), ("2023-02-28", "존속3년", 100.0),
])
def test_unlisted_transfer_basis(day, status, expected):
    r = valuation.income_tax_unlisted_basis(day, 10, prior_year_income=0, book_net_asset=1000, status=status)
    assert r["결과"]["1주당_기준시가"] == expected


@pytest.mark.parametrize("day, add, sub", [
    ("2019-02-11", 0, 0), ("2019-02-12", 7, 2),
    ("2020-02-10", 7, 2), ("2020-02-11", 17, 5),
])
def test_valuation_day_controls_income_adjustments(day, add, sub):
    item = {"각사업연도소득": 100, "가산": {"외화평가이익": 7, "27조의2 손금산입": 10},
            "차감": {"외화평가손실": 2, "업무용승용차 한도초과": 3}}
    amount, _, _ = valuation.net_income_from_statement(item, date.fromisoformat(day))
    assert amount == 100 + add - sub


def test_short_house_rates_and_separate_law_changes():
    for at, rates in [("2021-05-31", (.4, None)), ("2021-06-01", (.7, .6))]:
        value = select_rate("wht_capgains.short_house", date.fromisoformat(at)).value
        assert (value["1년미만"], value["2년미만"]) == rates
    for item, start, value in [
        ("wht_capgains.designated_land", "2018-01-01", .20),
        ("wht_capgains.residence_required", "2020-01-01", True),
        ("wht_capgains.designated_contract", "2020-01-01", True),
        ("wht_capgains.long_residence", "2027-01-01", {"양도가액한도": 3_000_000_000, "거주년": 10}),
        ("wht_stock.kotc_exempt", "2018-01-01", True),
        ("wht_stock.foreign_no_preliminary", "2020-01-01", True),
        ("wht_stock.loss_goodwill_excluded", "2018-02-13", True),
    ]:
        day = date.fromisoformat(start)
        assert select_rate(item, day - timedelta(days=1)) is None
        assert select_rate(item, day).value == value
