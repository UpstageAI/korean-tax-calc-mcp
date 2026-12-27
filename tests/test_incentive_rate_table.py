"""시행일 앞뒤의 행·타입과 기준판의 공제율, 금액, 경과조치."""
import json
from datetime import date, timedelta
from decimal import Decimal
from enum import IntEnum
from fractions import Fraction
from importlib.resources import files

import pytest

from korean_tax_calc_mcp.engine import calc_incentive as inc
from korean_tax_calc_mcp.engine import rate_table
from korean_tax_calc_mcp.engine.rate_table import rate_rows, select_rate


def _unique_keys(pairs):
    assert len(pairs) == len(dict(pairs)), "중복 JSON 키"
    return dict(pairs)


def _assert_value(actual, raw):
    if isinstance(raw, dict) and raw.keys() == {"decimal"}:
        assert isinstance(raw["decimal"], str)
        assert type(actual) is Decimal and actual.as_tuple() == Decimal(raw["decimal"]).as_tuple()
        return
    assert type(actual) is type(raw)
    if isinstance(raw, dict):
        assert actual.keys() == raw.keys()
        for key in raw:
            _assert_value(actual[key], raw[key])
    elif isinstance(raw, list):
        assert len(actual) == len(raw)
        for value, expected in zip(actual, raw):
            _assert_value(value, expected)
    else:
        assert actual == raw


def test_schema_and_every_boundary():
    directory = files("korean_tax_calc_mcp") / "data" / "rates"
    for path in directory.iterdir():
        if not path.name.endswith(".json"):
            continue
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys)
        for item, table in data.items():
            assert table["basis"].strip() and table["rows"]
            assert table["kind"] in {"date", "year"}
            name = path.name[:-5] + "." + item
            is_date = table["kind"] == "date"
            step = timedelta(days=1) if is_date else 1
            previous = None
            previous_value = None
            for raw in table["rows"]:
                assert type(raw["start"]) is (str if is_date else int)
                start = date.fromisoformat(raw["start"]) if is_date else raw["start"]
                if is_date:
                    assert start.isoformat() == raw["start"]
                if previous:
                    assert previous.start < start
                assert select_rate(name, start - step) == previous
                row = select_rate(name, start)
                assert row.start == start
                assert row.source == raw["source"] and row.source.strip()
                _assert_value(row.value, raw["value"])
                encoded = json.dumps(raw["value"], sort_keys=True)
                assert encoded != previous_value
                previous_value, previous = encoded, row
            if "through" in table:
                end = date.fromisoformat(table["through"]) if is_date else table["through"]
                assert previous.start <= end
                assert select_rate(name, end) == previous
                assert select_rate(name, end + step) is None


def test_decimal_and_returned_rows_are_independent(tmp_path, monkeypatch):
    directory = tmp_path / "data" / "rates"
    directory.mkdir(parents=True)
    example = {"basis": "지출일", "kind": "date", "through": "2025-01-31", "rows": [
        {"start": "2025-01-01", "value": {"율": {"decimal": "0.0750"}, "한도": 1000}, "source": "시험용 표"},
    ]}
    (directory / "example.json").write_text(json.dumps({"cap": example}), encoding="utf-8")
    monkeypatch.setattr(rate_table, "files", lambda _: tmp_path)
    at = date(2025, 1, 1)
    row = select_rate("example.cap", at)
    assert type(row.value["율"]) is Decimal
    assert row.value["율"].as_tuple() == Decimal("0.0750").as_tuple()
    assert type(row.value["한도"]) is int
    row.value["한도"] = 0
    assert select_rate("example.cap", at).value["한도"] == 1000
    assert rate_rows("example.cap")[0].value["한도"] == 1000
    with pytest.raises(TypeError):
        select_rate("example.cap", 2025)


def test_integer_year_subclasses_keep_engine_input_semantics():
    class FiscalYear(IntEnum):
        CURRENT = 2026

    expected = inc.rnd_tax_credit(2026, "중소기업", 1000, [500] * 4)
    assert inc.rnd_tax_credit(FiscalYear.CURRENT, "중소기업", 1000, [500] * 4) == expected
    with pytest.raises(TypeError):
        select_rate("incentive.rnd_general", True)


@pytest.mark.parametrize("day, expected", [
    ("2016-12-31", (None, .5, .5, .5)),
    ("2017-01-01", (None, .75, .5, .5)),
    ("2018-05-28", (None, .75, .5, .5)),
    ("2018-05-29", (.5, 1.0, 1.0, .5)),
    ("2025-12-31", (.5, 1.0, 1.0, .5)),
    ("2026-01-01", (.5, .75, .75, .25)),
])
def test_startup_rates_by_founding_day(day, expected):
    at = date.fromisoformat(day)
    cases = [("수도권과밀억제권역", True, 1), ("수도권", True, 3), ("수도권", True, 4), ("수도권", False, 1)]
    rates = tuple(inc._startup_rate(at, region, youth, n)[0] for region, youth, n in cases)
    assert rates == expected
    assert all(type(v) is float for v in rates if v is not None)


@pytest.mark.parametrize("day, expected", [
    ("2017-12-31", "2017년"), ("2018-01-01", "2018.1.1.~5.28."),
])
def test_same_startup_rate_keeps_its_period_label(day, expected):
    rate, reason = inc._startup_rate(date.fromisoformat(day), "수도권 밖", True, 3)
    assert (rate, reason) == (.75, expected + " 청년창업 — 처음 3개 과세연도 75%")


def test_caps_preserve_won_and_their_distinct_bases():
    for day, expected in [("2024-12-31", 600_000_000), ("2025-01-01", 500_000_000)]:
        output = inc.startup_tax_reduction(day, "수도권 밖", 2025, 2025, 600_000_000, 2_000_000_000, youth=True)
        amount = output["결과"]["감면세액"]
        assert type(amount) is int and amount == expected
    for year, expected in [(2017, None), (2018, 95_000_000)]:
        output = inc.sme_special_tax_reduction(year, "소기업", False, "제조업", 600_000_000, 2_000_000_000,
                                               employees_prev=3, employees_now=2)
        assert output["계산"].get("감면한도") == expected


@pytest.mark.parametrize("year, code, sme, small", [
    (2016, "D", 1000, 120), (2017, "E36", 1000, 120),
    (2024, "C20", 1000, 120), (2025, "C20", 1200, 120),
    (2024, "G", 1000, 50), (2025, "G", 1200, 60),
])
def test_size_thresholds(year, code, sme, small):
    assert inc._size_limit(code, year, "중소") == sme * 100_000_000
    assert inc._size_limit(code, year, "소") == small * 100_000_000
    assert all(type(k) is int for table in inc._SIZE_TABLES.values() for k in table["소"])


@pytest.mark.parametrize("first, grace", [(2023, 3), (2024, 5)])
def test_sme_grace_by_first_excess(first, grace):
    output = inc.sme_status(2025, "G", 0, 500_000_000_000, first_exceeded_year=first)
    assert output["계산"]["유예기간"] == f"{first}~{first + grace} 과세연도"


@pytest.mark.parametrize("year, main, temp", [
    (2021, (1, 3, 10, 3, 5, 12, 6, 8, 16), ()),
    (2022, (1, 3, 10, 3, 5, 12, 6, 8, 16), ()),
    (2023, (1, 5, 10, 3, 6, 12, 15, 15, 25), (3, 7, 12, 6, 10, 18)),
    (2024, (1, 5, 10, 3, 6, 12, 15, 15, 25), (1, 7, 12, 3, 8, 14)),
    (2025, (1, 5, 10, 3, 6, 12, 15, 15, 25, 20, 20, 30), (1, 7, 12, 3, 8, 14)),
    (2026, (1, 5, 10, 3, 6, 12, 15, 15, 25, 20, 20, 30), ()),
])
def test_investment_rates_and_compatibility_dicts(year, main, temp):
    def check(kinds, expected, temporary):
        actual = [inc._iic_rate(year, k, size, temporary) for k in kinds for size in ("일반", "중견기업", "중소기업")]
        assert all(type(rate) is Fraction for rate in actual)
        assert actual == [Fraction(pct, 100) for pct in expected]

    kinds = ["일반", "신성장", "국가전략"] + (["반도체"] if year >= 2025 else [])
    check(kinds, main, False)
    if year < 2025:
        assert tuple(inc._IIC_MAIN[year].values()) == (main[:3], main[3:6], main[6:9])
    if temp:
        check(kinds[:2], temp, True)
        assert tuple(inc._IIC_TEMP[year].values()) == (temp[:3], temp[3:])
    else:
        assert year not in inc._IIC_TEMP
    assert inc._IIC_2025["일반"]["졸업 뒤 3년"] == "7.5"
    assert inc._iic_rate(2025, "일반", "졸업 뒤 3년", False) == Fraction(3, 40)


@pytest.mark.parametrize("first, outside_youth", [
    (2018, (4, 8, 12)), (2020, (4, 8, 12)), (2021, (5, 9, 13)),
    (2022, (5, 9, 13)), (2023, (4, 8, 12)), (2024, (4, 8, 12)),
])
def test_employment_unit_amounts_by_first_credit_year(first, outside_youth):
    for size, y_out, y_in, other_out, other_in in zip(
        ("일반", "중견기업", "중소기업"), outside_youth, (4, 8, 11), (0, 4_500_000, 7_700_000), (0, 4_500_000, 7_000_000)
    ):
        assert inc._eic_amt(first, size, True) == (y_out * 1_000_000, other_out)
        assert inc._eic_amt(first, size, False) == (y_in * 1_000_000, other_in)


def test_integrated_employment_comparisons_and_units():
    assert inc._IEC_AMT["중소기업", True] == (15_500_000, 9_500_000)
    assert inc._IEC26_AMT["중소기업", True] == (10_000_000, 7_000_000)
    assert inc._IEC26_AMT["중견기업", False] == (5_000_000, 3_000_000)
    assert inc._IEC26_MIN == {"중견기업": 5, "일반": 10}
    assert inc._IEC27_B["중소기업", False] == (16_000_000, 9_000_000)
    assert inc._IEC27_B["중소기업", True] == (19_000_000, 12_000_000)
    for table in (inc._IEC_AMT, inc._IEC26_AMT, inc._IEC27_B):
        for (size, outside), amounts in table.items():
            assert type(size) is str and type(outside) is bool
            assert type(amounts) is tuple and all(type(a) is int for a in amounts)


@pytest.mark.parametrize("year, current_pct, cap_pct, inc_pct", [
    (2016, 2.5, 3, 40), (2017, 1.5, 3, 30), (2018, 0.5, 2, 25), (2026, 0.5, 2, 25),
])
def test_rnd_general_rate_and_ceiling(year, current_pct, cap_pct, inc_pct):
    for revenue, pct in [(100_000, current_pct), (10_000, cap_pct)]:
        amounts = inc.rnd_tax_credit(year, "일반", 1000, [500] * 4, revenue=revenue)["계산"]
        assert amounts["당기분_공제율"] == pct / 100
        assert amounts["증가분_공제율"] == inc_pct / 100


@pytest.mark.parametrize("year, graduated, rates", [
    (2024, None, (.15, .10)), (2025, 2024, (.15, .10)), (2025, 2025, (.20, .15)),
])
def test_rnd_graduation_cohort(year, graduated, rates):
    for size, expected in zip(("졸업 뒤 3년", "졸업 뒤 4~5년"), rates):
        result = inc.rnd_tax_credit(year, size, 1000, [500] * 4, graduated_year=graduated)
        assert result["계산"]["당기분_공제율"] == expected


@pytest.mark.parametrize("article, first, exempt", [
    ("제19조", 2019, True), ("제99조의9", 2018, True), ("제104조의24", 2018, True),
    ("제18조의3", 2020, True), ("제25조", 2019, True), ("제99조의11", 2020, True),
    ("제118조의2", 2020, True), ("제104조의31", 2021, True), ("제16조의2", 2022, True),
    ("제92조", 2024, True), ("제11조", 2020, False),
])
def test_rural_exemption_reporting_boundaries(article, first, exempt):
    for year, applies in [(first - 1, not exempt), (first, exempt)]:
        articles, notes = inc._rst_decree(year)
        assert (article in articles) == applies
        assert notes[article][0] is applies
        assert notes[article][1].startswith(f"{first} 과세연도분부터")


@pytest.mark.parametrize("start, regime", [
    ("2026-01-01", None), ("2026-01-02", "종전"), ("2026-12-31", "종전"),
    ("2027-01-01", "개정"), ("2027-12-31", "개정"), ("2028-01-01", None),
])
def test_noncalendar_fiscal_year_boundary(start, regime):
    actual, error = inc._fy_2027(2027, start)
    assert actual == regime
    assert error == (None if regime else f"fy_start={start} — 2027년에 끝나거나 시작하는 과세연도의 개시일은 2026.1.2.~2027.12.31.")


def test_iec_recapture_keeps_current_year_return_from_leave_and_law():
    headcounts = [
        {"year": 2023, "total": 33, "youth": 2}, {"year": 2024, "total": 34, "youth": 3},
        {"year": 2025, "total": 35, "youth": 1}, {"year": 2026, "total": 36, "youth": 2},
    ]
    result = inc.integrated_employment_credit(2026, "중견기업", headcounts, returned_from_leave=2)
    assert result["결과"]["추가_납부세액"] == 3_500_000
    assert result["판단"][-1].endswith("(2026.12.31.까지 복직 — 제29조의8제5항)")
    assert result["근거"][-1] == "법률 제21223호 부칙 제34조"
