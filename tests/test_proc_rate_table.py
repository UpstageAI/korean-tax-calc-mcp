"""절차·가산세 표의 시행 경계와 기준판 계산기에 쓰이던 값·자료형."""
import json
from datetime import date, timedelta
from importlib.resources import files

import pytest

from korean_tax_calc_mcp import tools_procedure as proc
from korean_tax_calc_mcp.engine import calc_amend_timing as timing
from korean_tax_calc_mcp.engine import calc_deadline as deadline
from korean_tax_calc_mcp.engine import calc_local_penalty as local
from korean_tax_calc_mcp.engine import calc_local_withholding_penalty as withholding
from korean_tax_calc_mcp.engine import calc_multiyear as ledger
from korean_tax_calc_mcp.engine import calc_nofiling_penalty as nofiling
from korean_tax_calc_mcp.engine import calc_tax_crime_fine as crime
from korean_tax_calc_mcp.engine import rate_table
from korean_tax_calc_mcp.engine.inputs import years_to
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, rate_names, select_rate

DAY = timedelta(days=1)


def test_every_procedure_row_and_both_ends():
    directory = files("korean_tax_calc_mcp") / "data" / "rates"
    for path in directory.iterdir():
        if not (path.name.startswith("proc_") and path.name.endswith(".json")):
            continue
        tables = json.loads(path.read_text(encoding="utf-8"))
        group = path.name[:-5]
        assert rate_names(group) == tuple(f"{group}.{key}" for key in tables)
        for item, spec in tables.items():
            name = f"{group}.{item}"
            assert spec["basis"].strip() and spec["kind"] in ("year", "date")
            as_date = spec["kind"] == "date"
            step = DAY if as_date else 1
            previous = None
            for raw in spec["rows"]:
                assert type(raw["start"]) is (str if as_date else int)
                start = date.fromisoformat(raw["start"]) if as_date else raw["start"]
                assert select_rate(name, start - step) == previous
                row = select_rate(name, start)
                assert row.start == start and type(row.start) is (date if as_date else int)
                assert row.source == raw["source"] and row.source.strip()
                # JSON 문자열로 비교하면 true와 1, 1과 1.0, 배열과 객체도 구별한다.
                assert json.dumps(row.value, ensure_ascii=False) == json.dumps(raw["value"], ensure_ascii=False)
                if previous is not None:
                    assert previous.start < row.start and previous.value != row.value
                previous = row
            assert previous is not None
            if "through" in spec:
                end = date.fromisoformat(spec["through"]) if as_date else spec["through"]
                assert end >= previous.start
                assert select_rate(name, end) == previous
                assert select_rate(name, end + step) is None


@pytest.mark.parametrize("start, last, names", [
    ("2009-08-09", None, "proc_deadline.civil_saturday"),
    ("2015-01-01", "2019-12-31", "proc_filing.before_revised_due"),
    ("2016-01-01", None, "proc_payment.due proc_payment.withholding_due proc_local.withholding_due "
                         "proc_deadline.limitation_due proc_deadline.claim_event"),
    ("2018-01-01", None, "proc_filing.interim_filed proc_filing.interim_due"),
    ("2019-01-01", None, "proc_filing.education_note"),
    ("2019-01-01", "2019-02-11", "proc_crime.missing_offenses"),
    ("2019-01-01", "2019-12-31", "proc_deadline.offshore_uncertain"),
    ("2020-01-01", None, "proc_payment.accrued proc_payment.withholding_accrued proc_filing.prior_amend "
                         "proc_local.filing_due proc_local.payment_due"),
    ("2020-12-22", None, "proc_filing.e_service_repeal"),
    ("2022-02-15", None, "proc_payment.daily_22"),
    ("2023-01-01", None, "proc_deadline.holding_event proc_deadline.holding_five proc_deadline.holding_end"),
    ("2023-03-14", None, "proc_local.gift_debt"),
    ("2025-01-01", None, "proc_deadline.increase_notice"),
    ("2025-01-01", "2025-12-31", "proc_deadline.carry_claim"),
    ("2026-01-01", None, "proc_filing.fake_invoice"),
    ("2026-02-05", None, "proc_local.recapture"),
    ("2026-06-30", "2026-06-30", "proc_payment.notice_boundary"),
    ("2026-07-01", None, "proc_payment.notice_revised proc_payment.paid_after_notice "
                         "proc_payment.payment_due_revised proc_payment.payment_end"),
    ("2027-01-01", None, "proc_payment.include_payment proc_deadline.limitation_revised"),
])
def test_applicability_dates(start, last, names):
    first = date.fromisoformat(start)
    for name in names.split():
        assert select_rate(name, first - DAY) is None
        assert select_rate(name, first).value is True
        if last:
            end = date.fromisoformat(last)
            assert select_rate(name, end).value is True
            assert select_rate(name, end + DAY) is None


def test_repeal_row_turns_an_applicable_rule_off(tmp_path, monkeypatch):
    directory = tmp_path / "data" / "rates"
    directory.mkdir(parents=True)
    spec = {"basis": "신고 연도", "kind": "year", "rows": [
        {"start": 2025, "value": True, "source": "시험용 신설"},
        {"start": 2026, "value": False, "source": "시험용 폐지"},
    ]}
    (directory / "filing_example.json").write_text(json.dumps({"active": spec}), encoding="utf-8")
    monkeypatch.setattr(rate_table, "files", lambda _: tmp_path)
    assert [rate_table.rate_applies("filing_example.active", y) for y in (2024, 2025, 2026)] == [False, True, False]


def test_2015_regime_by_tax_event_and_order():
    january = ["종합소득세", "법인세", "부가가치세"]
    july = ["양도소득세", "퇴직소득세", "청산소득_법인세", "상속세", "증여세", "개별소비세등", "증권거래세", "수입_부가가치세등"]
    assert list(nofiling.TAX_TYPES) == january + july
    assert (nofiling.FIRST_DUE, nofiling.SPLIT_UNTIL) == (date(2015, 1, 1), date(2017, 1, 1))
    for tax in january + july:
        start = date(2015, 1 if tax in january else 7, 1)
        definition = nofiling.TAX_TYPES[tax]
        assert type(definition) is tuple and definition[0] == start
        for event, regime in ((start - DAY, "old"), (start, "2015")):
            problems = []
            assert nofiling._rule(date(2016, 12, 31), tax, event, problems)[0] == regime
            assert not problems


@pytest.mark.parametrize("filing, expected", [
    (date(2019, 12, 31), [(1, 50, "가목"), (6, 20, "나목")]),
    (date(2020, 1, 1), [(1, 50, "가목"), (3, 30, "나목"), (6, 20, "다목")]),
    (date(2026, 12, 31), [(1, 50, "가목"), (3, 30, "나목"), (6, 20, "다목")]),
    (date(2027, 1, 1), [("1주일", 75, "가목"), (1, 50, "나목"), (3, 30, "다목"), (6, 20, "라목")]),
])
def test_late_relief_follows_filing_date(filing, expected):
    due = date(2019, 11, 29)
    assert nofiling.late_relief_raw(due, filing) == [
        (due + 7 * DAY if span == "1주일" else deadline.after_months(due, span), percent, label)
        for span, percent, label in expected
    ]


@pytest.mark.parametrize("filed, prior, expected", [
    ("2019-12-31", None, .5), ("2020-01-01", None, .9), ("2020-01-01", "2019-12-31", .5),
    ("2020-01-02", "2020-01-01", .9),
])
def test_prior_amendment_keeps_old_relief(filed, prior, expected):
    out = proc.underreporting_penalty_impl(1_000_000, False, "수정신고", "2019-12-20", filed, False, prior,
                                          None, False, None, None)
    assert type(out["결과"]["감면율"]) is float
    assert out["결과"]["감면율"] == expected
    assert out["결과"]["감면액"] == round(100_000 * expected)


def test_amendment_bands_and_dates():
    expected = ((1, 90, "가목"), (3, 75, "나목"), (6, 50, "다목"), (12, 30, "라목"), (18, 20, "마목"), (24, 10, "바목"))
    assert timing.AMEND_RELIEF == expected
    assert timing.FIRST_DUE == date(2021, 1, 1)
    assert timing.RATE_22_FROM == date(2022, 2, 15)
    old = select_rate("proc_filing.amend_relief", date(2019, 12, 31)).value
    new = select_rate("proc_filing.amend_relief", date(2020, 1, 1)).value
    assert old == [[6, .5], [12, .2], [24, .1]]
    assert new == [[months, pct / 100] for months, pct, _ in expected]


@pytest.mark.parametrize("day, s_tax, corp", [
    ("2017-01-01", "제81조제8항·제13항", "제76조제1항"), ("2018-01-01", "제81조제8항·제115조", "제76조제1항"),
    ("2019-01-01", "제81조제8항·제115조", "제75조의3"), ("2020-01-01", "제81조의5", "제75조의3"),
])
def test_overlap_articles(day, s_tax, corp):
    note = nofiling._overlap_note(date.fromisoformat(day))
    assert s_tax in note and corp in note


@pytest.mark.parametrize("name, year, expected", [
    ("proc_payment.assumed", 2020, ("개정 추정", "개정")),
    ("proc_payment.withholding_assumed", 2020, ("종전 추정", "개정")),
    ("proc_local.withholding_due_estimate", 2024, ("종전 추정", "개정")),
])
def test_accrual_assumptions_by_due_date(name, year, expected):
    start = date(year, 1, 1)
    change = date(year + 1, 1, 1) if name == "proc_payment.assumed" else date(year, 1, 11)
    assert select_rate(name, start - DAY) is None
    assert select_rate(name, start).value == select_rate(name, change - DAY).value == expected[0]
    assert select_rate(name, change).value == expected[1]


def test_local_daily_rate_keeps_cause_day_and_splits_only_the_period_amendment():
    for due, before in [(date(2018, 12, 30), "0.0003"), (date(2018, 12, 31), "0.00025")]:
        last = date(2022, 6, 7)
        a, b = withholding.daily_rate_segments(due, (last - due).days)
        assert (a["시작"], a["끝"], a["이율"]) == ((due + DAY).isoformat(), "2022-06-06", before)
        assert (b["시작"], b["일수"], b["이율"]) == ("2022-06-07", 1, "0.00022")


def test_local_payment_rates_caps_and_notice_date():
    assert local.PAYMENT_RULES == (
        (date(2020, 1, 1), "0.75", None, None, None, None),
        (date(2024, 1, 1), "0.75", "0.03", "0.0066", 60, 450_000),
    )
    assert type(withholding.SMALL_NOTICE) is int and withholding.SMALL_NOTICE == 450_000
    assert withholding.MONTHLY_RATE == "0.0066"
    assert select_rate("proc_local.withholding_accrued", date(2023, 12, 31)) is None
    assert select_rate("proc_local.withholding_accrued", date(2024, 1, 1)).value == {
        "monthly": "0.0066", "months": 60, "small_notice": 450_000, "total_cap": "0.5",
    }
    for notice, amount in [(date(2024, 12, 31), 0), (date(2025, 1, 1), 6_600)]:
        out = withholding.local_withholding_penalty(1_000_000, date(2024, 11, 28), date(2024, 12, 2),
                                                   notice_due=notice, paid_on=notice + DAY)
        assert out["2호의2분"] == amount


def test_claim_periods_and_carryforward_end():
    for name, first, value in [
        ("proc_deadline.claim_months", date(2015, 1, 1), 60),
        ("proc_local.claim_due", date(2021, 1, 1), 60),
        ("proc_local.claim_known", date(2021, 1, 1), 90),
        ("proc_local.limitation", date(2021, 1, 1), {"일반": 5, "무신고": 7, "부정행위": 10}),
    ]:
        assert select_rate(name, first - DAY) is None
        assert select_rate(name, first).value == value
    assert select_rate("proc_deadline.increase_period", date(2024, 12, 31)).value == {"days": 90}
    assert select_rate("proc_deadline.increase_period", date(2025, 1, 1)).value == {"months": 3}
    assert select_rate("proc_deadline.carry_extension", date(2025, 12, 30)).value == "2025-12-31"
    assert select_rate("proc_deadline.carry_extension", date(2025, 12, 31)) is None


def test_calendar_names_and_years():
    assert deadline.labor_day_name(date(2025, 11, 10)) == "근로자의 날"
    assert deadline.labor_day_name(date(2025, 11, 11)) == "노동절"
    assert (10, 9) not in deadline._fixed_holidays(2012)
    assert deadline._fixed_holidays(2013)[10, 9] == "한글날"
    assert (5, 1) not in deadline._fixed_holidays(2025) and (7, 17) not in deadline._fixed_holidays(2025)
    assert deadline._fixed_holidays(2026)[5, 1] == "노동절"
    assert deadline._fixed_holidays(2026)[7, 17] == "제헌절"
    assert select_rate("proc_payment.stamp", 2018) is None
    assert select_rate("proc_payment.stamp", 2019).value is True


def test_crime_editions_by_notice_and_act():
    for name in ("proc_crime.notice", "proc_crime.act"):
        for day, edition in [("2014-06-30", "T1"), ("2019-02-11", "T1"), ("2019-02-12", "T2"),
                             ("2026-02-26", "T2"), ("2026-02-27", "T3")]:
            rule = select_rate(name, date.fromisoformat(day)).value
            assert rule == {"edition": edition, "articles_15_16": edition != "T1"}
    assert crime._table(date(2014, 6, 29)) == "T1"
    offense = [{"offense": "제15조제1항"}]
    args = dict(notice_date="2019-02-12", act_date="2019-02-11")
    assert "결과" in crime.settlement(offense, **args)
    assert "error" in crime.settlement(offense, table_basis="행위일", **args)


def test_loss_year_and_last_supported_calculation_year():
    assert rate_bounds("proc_multiyear.ledger_year") == (ledger.YEAR_MIN, ledger.YEAR_MAX) == (2016, 2026)
    assert select_rate("proc_multiyear.ledger_year", 2026).value is True
    assert select_rate("proc_multiyear.ledger_year", 2027) is None
    assert rate_bounds("proc_multiyear.loss_years") == (2009, None)
    assert select_rate("proc_multiyear.loss_years", 2008) is None
    assert [ledger._carry_years(y) for y in (2009, 2019, 2020)] == [10, 10, 15]
    assert select_rate("proc_multiyear.equity_basis", 2020).value.startswith("구 국제조세조정")
    assert select_rate("proc_multiyear.equity_basis", 2021).value.startswith("국제조세조정")
    for end in (2026, 2027):
        with years_to(end):
            assert "결과" in ledger.loss_carryforward_ledger([{"year": end, "income": 0}])
            rejected = ledger.loss_carryforward_ledger([{"year": end + 1, "income": 0}])
            assert rejected["문제"] == [f"years[0].year={end + 1} — 2016~{end}"]
