"""국제조세 시행본의 선택 기준, 원 단위·율의 타입과 경과규정."""
import json
from datetime import date, timedelta
from fractions import Fraction
from importlib.resources import files

import pytest

from korean_tax_calc_mcp.engine import calc_branch_exit as exit_tax
from korean_tax_calc_mcp.engine import calc_cfc as cfc
from korean_tax_calc_mcp.engine import calc_foreign as fx
from korean_tax_calc_mcp.engine import calc_foreign_worker as worker
from korean_tax_calc_mcp.engine import calc_hybrid_interest as hybrid
from korean_tax_calc_mcp.engine import calc_intl_statement as statement
from korean_tax_calc_mcp.engine import calc_overseas_reporting as reporting
from korean_tax_calc_mcp.engine import calc_overseas_sub as sub
from korean_tax_calc_mcp.engine import offshore_scope, tp_era
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, rate_names, rate_rows, select_rate


def _assert_typed(actual, expected):
    assert type(actual) is type(expected)
    if isinstance(expected, dict):
        assert list(actual) == list(expected)
        for key, value in expected.items():
            _assert_typed(actual[key], value)
    elif isinstance(expected, list):
        assert len(actual) == len(expected)
        for value, wanted in zip(actual, expected):
            _assert_typed(value, wanted)
    else:
        assert actual == expected


@pytest.mark.parametrize("group", ["intl_cfc", "intl_filings", "intl_tp", "intl_transfer", "intl_worker"])
def test_every_effective_row_and_inclusive_end(group):
    data = files("korean_tax_calc_mcp") / "data" / "rates" / (group + ".json")
    specs = json.loads(data.read_text(encoding="utf-8"))
    assert rate_names(group) == tuple(f"{group}.{item}" for item in specs)
    for key, spec in specs.items():
        name = f"{group}.{key}"
        assert spec["basis"].strip() and spec["kind"] in ("date", "year")
        parse = date.fromisoformat if spec["kind"] == "date" else int
        step = timedelta(days=1) if spec["kind"] == "date" else 1
        previous = None
        rows = rate_rows(name)
        assert len(rows) == len(spec["rows"])
        for raw, row in zip(spec["rows"], rows):
            assert row.start == parse(raw["start"])
            assert row.source == raw["source"] and row.source.strip()
            _assert_typed(row.value, raw["value"])
            if previous is not None:
                assert previous.start < row.start
                assert previous.value != row.value
            assert select_rate(name, row.start - step) == previous
            assert select_rate(name, row.start) == row
            previous = row
        end = parse(spec["through"]) if "through" in spec else None
        assert rate_bounds(name) == (rows[0].start, end)
        if end is not None:
            assert select_rate(name, end) == rows[-1]
            assert select_rate(name, end + step) is None


@pytest.mark.parametrize("year, expected", [
    (2016, Fraction(3, 20)), (2021, Fraction(3, 20)), (2022, Fraction(7, 40)),
    (2023, Fraction(21, 125)), (2025, Fraction(21, 125)), (2026, Fraction(7, 40)),
])
def test_cfc_legacy_threshold(year, expected):
    rate = cfc._기준세율(year)
    assert type(rate) is Fraction and rate == expected


@pytest.mark.parametrize("year, attribution, filing, expected", [
    (2024, None, None, False), (2025, None, None, None), (2026, None, None, None),
    (2027, None, None, True), (2025, date(2025, 12, 31), None, False),
    (2025, date(2026, 1, 1), None, None), (2026, date(2027, 1, 1), None, True),
    (2026, date(2027, 1, 1), date(2026, 12, 31), False),
    (2024, date(2025, 1, 1), date(2027, 1, 1), True),
])
def test_cfc_filing_takes_precedence(year, attribution, filing, expected):
    assert cfc._개정_적용(year, attribution, filing) is expected


@pytest.mark.parametrize("start, sale, change, retained, small, post, caps", [
    ("2016-01-01", None, "변경신고", "최대주주 아닌 경우만", "1개월", False, (500000, 1000000)),
    ("2018-01-01", "즉시", "3개월", "최대주주 아닌 경우만", "1개월", False, (500000, 1000000)),
    ("2019-01-01", "즉시", "3개월", "최대주주 아닌 경우만", "1개월", False, (1000000, 2000000)),
    ("2019-05-03", "즉시", "3개월", "사후보고", "1개월", False, (1000000, 2000000)),
    ("2021-06-18", "7영업일", "3개월", "사후보고", "1개월", False, (1000000, 2000000)),
    ("2022-01-03", "3개월", "3개월", "사후보고", "1개월", False, (2000000, 3000000)),
    ("2023-07-04", "3개월", "회계기간 후 5월", "3개월", "3개월", True, (2000000, 3000000)),
    ("2025-02-10", "3개월", "회계기간 후 5월", "3개월", None, True, (3000000, None)),
])
def test_exchange_regulations(start, sale, change, retained, small, post, caps):
    rule = fx.fx_rule(date.fromisoformat(start))
    assert list(rule) == ["retained", "transfer_post", "small", "change", "sale", "sale_basis", "annual"]
    assert (rule["sale"], rule["change"], rule["retained"], rule["small"]) == (sale, change, retained, small)
    assert rule["transfer_post"] is post
    assert type(rule["annual"]) is tuple and rule["annual"] == caps


@pytest.mark.parametrize("end, filer, old, deadline, edition", [
    ("2020-09-30", "법인", True, "2020-12-31", 0),
    ("2020-10-01", "법인", False, "2021-04-30", 20210316),
    ("2020-01-01", "개인", False, "2020-07-31", 20210316),
    ("2021-08-31", "법인", False, "2022-02-28", 20210316),
    ("2021-09-01", "법인", False, "2022-03-31", 20220318),
])
def test_subsidiary_uses_old_filing_deadline_before_choosing_form(end, filer, old, deadline, edition):
    out = sub.statement(int(end[:4]), filer=filer, fy_end=end)
    assert out["종전"] is old
    assert out["결과"]["제출기한(이월 전)"] == deadline
    assert out["서식판"] == edition


@pytest.mark.parametrize("editions, expected", [
    (statement.STATEMENT_EDITIONS, (20230320, 20220318, 20210316, 20180319, 20170317, 20160406)),
    (statement.TP_FORM_EDITIONS, (20230320, 20210316, 20200313, 20150313)),
])
def test_form_constants_keep_descending_order_and_fallback(editions, expected):
    assert type(editions) is tuple
    assert tuple(code for _, code in editions) == expected
    previous = 0
    for start, code in reversed(editions):
        assert type(start) is date and int(start.strftime("%Y%m%d")) == code
        assert statement._edition(editions, start - timedelta(days=1)) == previous
        assert statement._edition(editions, start) == code
        previous = code
    assert statement._edition(editions, None) == 0


@pytest.mark.parametrize("year, rate, deadline, period, kept", [
    (2016, 17, None, 5, False), (2017, 19, 2018, 5, False), (2018, 19, 2018, 5, False),
    (2019, 19, 2021, 5, False), (2021, 19, 2021, 5, False), (2022, 19, 2023, 5, False),
    (2023, 19, 2023, 20, False), (2024, 19, 2026, 20, True), (2026, 19, 2026, 20, True),
    (2027, 21, 2029, 20, True),
])
def test_flat_tax_keeps_calendar_dates_types_and_key_order(year, rate, deadline, period, kept):
    assert list(worker.FLAT_TEXT) == list(range(2016, 2028))
    row = worker.FLAT_TEXT[year]
    assert list(row) == ["rate", "start_deadline", "period", "tax_year_limit", "welfare_kept", "law"]
    assert (row["start_deadline"], row["period"]) == (date(deadline, 12, 31) if deadline else None, period)
    assert row["welfare_kept"] is kept
    assert type(row["rate"]) is int and row["rate"] == rate
    assert worker.flat_tax(year, 100000)["소득세"] == 1000 * rate


@pytest.mark.parametrize("day, material, durations", [
    ("2018-01-01", False, [(24, 50)]),
    ("2018-01-02", False, [(25, 50), (61, 50)]),
    ("2019-01-01", False, [(120, 50)]),
    ("2020-01-01", True, [(36, 70), (24, 50)]),
    ("2022-12-31", True, [(37, 70), (24, 50)]),
    ("2023-01-01", True, [(120, 50)]),
])
def test_expert_first_day_and_resumed_exemption(day, material, durations):
    result = worker.expert_windows(date.fromisoformat(day), sobujang=material)
    assert [(b - a + 1, pct) for a, b, pct, _ in result["구간"]] == durations


def test_hybrid_daily_rate_transitions_keep_days_and_old_regime():
    charge = hybrid._interest_charge
    for regime, start, end, payment, total in [
        ("구", date(2019, 2, 10), date(2019, 2, 12), date(2019, 2, 13), 55),
        ("신", date(2022, 2, 13), date(2022, 2, 15), date(2022, 2, 16), 47),
        ("구", date(2022, 2, 13), date(2022, 2, 15), date(2022, 2, 16), 50),
    ]:
        amount, _, _ = charge(regime, 100000, start, end, payment)
        assert type(amount) is int and amount == total


def test_trust_caps_and_offshore_transactions_have_different_bases():
    assert reporting._TRUST_CAP == ((date(2025, 1, 1), 100000000), (date(2027, 1, 1), 1000000000))
    for year, cap in [(2026, 100000000), (2027, 1000000000)]:
        output = reporting.overseas_reporting_obligations(
            date(2025, 12, 31), ["해외신탁명세"], 20000000000, violation_date=date(year, 1, 1),
        )
        assert f"= {cap:,}원" in output["결과"]["신고·제출 기한"][0]["과태료"]
    assert offshore_scope.LIMIT_ALL_OFFSHORE_FROM == date(2019, 1, 1)
    new = offshore_scope.PENALTY_ALL_OFFSHORE_FROM
    assert new == date(2020, 1, 1)
    for trade, due, pct in [(new - timedelta(days=1), new, 40), (new, new, 60), (None, new, None)]:
        assert offshore_scope.penalty_offshore("국외자산·용역", trade, due)[0] == pct


def test_exit_tax_progression_rates_and_tp_editions():
    assert exit_tax._PROG_START == date(2019, 1, 1)
    assert exit_tax._SME_PROG_START == date(2020, 1, 1)
    assert exit_tax._NEW_START == date(2027, 1, 1)
    assert exit_tax._prog(300000000) == 60000000
    assert exit_tax._prog(300000004) == 60000001
    assert exit_tax._FOREIGN_FLOOR == 500000000
    assert tuple(tp_era.era(y) for y in [2019, 2020, 2021, None]) == ("2016~2019", "2020", "2021~", "2021~")


@pytest.mark.parametrize("name, start, before, after", [
    ("intl_filings.statement_months", "2021-01-01", None, 6),
    ("intl_filings.statement_transition", "2021-01-01", None, 6),
    ("intl_filings.fdi_transition", "2021-01-01", None, 6),
    ("intl_filings.limitation_transition", 2019, None, True),
    ("intl_transfer.corporate_prepaid", 2021, None, True),
    ("intl_transfer.gift_marriage", 2024, None, True),
    ("intl_transfer.gift_credit", "2021-02-17", None, True),
    ("intl_transfer.gift_foreign_deposits", 2017, True, None),
    ("intl_cfc.average_income", 2022, None, True),
    ("intl_cfc.dividend_exclusion", 2023, None, True),
    ("intl_cfc.stock_dividend", 2027, None, True),
    ("intl_cfc.deemed_dividend", 2027, None, True),
    ("intl_tp.notice", "2021-01-01", None, 3),
    ("intl_tp.hybrid_period", "2021-01-01", "구", "신"),
    ("intl_tp.daily_rate", "2019-02-12", 30, 25),
    ("intl_tp.daily_rate", "2022-02-15", 25, 22),
    ("intl_transfer.estate_supported", 2028, True, None),
    ("intl_transfer.branch_rate", 2028, 0.20, None),
    ("intl_filings.fx_supported", "2028-01-01", True, None),
    ("intl_filings.trust_cap", "2030-01-01", 1000000000, None),
])
def test_migrated_limits_and_applicability(name, start, before, after):
    if isinstance(start, str):
        start, step = date.fromisoformat(start), timedelta(days=1)
    else:
        step = 1
    for at, expected in [(start - step, before), (start, after)]:
        row = select_rate(name, at)
        _assert_typed(row.value if row is not None else None, expected)


def test_transfer_and_followup_articles_at_renumbering():
    for year, ho, joint in [(2018, (4, 5), "⑤3호"), (2019, (5, 7), "⑥3호")]:
        row = select_rate("intl_transfer.withholding", year).value
        assert (row["property"], row["securities"]) == ho
        assert select_rate("intl_transfer.gift_joint", year).value["paragraph"] == joint
    for day, current, immediate in [
        ("2021-02-16", False, False), ("2021-02-17", True, False),
        ("2023-02-27", True, False), ("2023-02-28", True, True),
    ]:
        value = select_rate("intl_tp.adjustment", date.fromisoformat(day)).value
        assert value == {"current_articles": current, "immediate": immediate}
    for kind in ["dividend", "disposal"]:
        assert select_rate(f"intl_cfc.{kind}_label", 2019).value == "이월익금"
        assert select_rate(f"intl_cfc.{kind}_label", 2020).value == "익금에 산입하지 아니하는 소득"


@pytest.mark.parametrize("opening_year, closing_day, open_rate, close_rate", [
    (2022, "2023-03-31", 1750, 1680),
    (2025, "2026-06-30", 1680, 1750),
])
def test_cfc_noncalendar_period_compares_opening_and_closing_years(opening_year, closing_day, open_rate, close_rate):
    output = cfc.cfc_deemed_dividend(
        opening_year, [10000000000], [1700000000], [[1.0]], fy_end=closing_day,
        distributable={"unappropriated_retained_earnings": 3000000000, "dividends": 0,
                       "mandatory_reserves": 0, "previously_taxed_undistributed": 0},
    )
    result = output["결과"]
    assert result["기준세율_만분율"] == open_rate
    assert result["종료연도_기준세율_만분율"] == close_rate
    assert result["저세율_판정_기준시점_갈림"] is True
