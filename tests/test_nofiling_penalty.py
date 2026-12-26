"""무신고가산세 — 국세기본법 제47조의2·제48조제2항제2호(2017·2020·2026 시행본 대조)."""

from datetime import date

import pytest

from korean_tax_calc_mcp import server
from korean_tax_calc_mcp.engine.calc_nofiling_penalty import nofiling_penalty as calc

D = date.fromisoformat


def run(**kw):
    kw["due"] = D(kw.get("due", "2026-05-31"))
    if kw.get("late_filed_on"):
        kw["late_filed_on"] = D(kw["late_filed_on"])
    return calc(**kw)


# 역외 60%는 거래 종류·거래일로 갈림 — 여기서는 국제거래로 넣어 율만 본다(시점은 test_offshore_trade_dates_1226)
_INTL = {"역외_부정행위": {"offshore_kind": "국제거래"}}


@pytest.mark.parametrize(("kind", "expected"), [("일반", 2_000_000), ("부정행위", 4_000_000), ("역외_부정행위", 6_000_000)])
def test_rate_by_kind(kind, expected):
    out = run(unfiled_tax=10_000_000, kind=kind, **_INTL.get(kind, {}))
    assert out["결과"]["가산세"] == expected


@pytest.mark.parametrize(("kind", "revenue", "expected"), [
    ("일반", 5_000_000_000, 3_500_000),       # 1만분의 7 = 3,500,000 > 세액 20% 2,000,000
    ("일반", 1_000_000_000, 2_000_000),       # 700,000 < 2,000,000
    ("부정행위", 5_000_000_000, 7_000_000),   # 1만분의 14 = 7,000,000 > 4,000,000
    ("역외_부정행위", 1_000_000_000, 6_000_000),
])
def test_revenue_floor_for_books_or_corporation(kind, revenue, expected):
    out = run(unfiled_tax=10_000_000, kind=kind, books_or_corporation=True, revenue=revenue, **_INTL.get(kind, {}))
    assert out["결과"]["가산세"] == expected
    assert "제2항제1호" in out["근거"]


def test_zero_rated_base_adds_half_percent():
    out = run(unfiled_tax=3_000_000, due="2026-10-26", zero_rated_base=100_000_000)
    assert out["결과"]["가산세"] == 600_000 + 500_000


@pytest.mark.parametrize(("filed", "rate", "penalty"), [
    ("2026-11-26", "50%", 300_000),   # 1개월 이내(끝날 포함)
    ("2026-11-27", "30%", 420_000),
    ("2027-01-26", "30%", 420_000),
    ("2027-01-27", "20%", 480_000),
    ("2027-04-26", "20%", 480_000),
])
def test_late_filing_relief_boundaries(filed, rate, penalty):
    out = run(unfiled_tax=3_000_000, due="2026-10-26", late_filed_on=filed)
    assert out["결과"]["감면율"] == rate
    assert out["결과"]["가산세"] == penalty


def test_no_relief_after_six_months_or_when_foreknown():
    late = run(unfiled_tax=3_000_000, due="2026-10-26", late_filed_on="2027-04-27")
    known = run(unfiled_tax=3_000_000, due="2026-10-26", late_filed_on="2026-11-01", foreknown=True)
    for out in (late, known):
        assert out["결과"]["가산세"] == 600_000
        assert "감면율" not in out["결과"]
        assert out["판단"]


def test_relief_when_due_before_2020_follows_filing_date():
    # 법률 제16841호 부칙 제8조: 2020.1.1. 이후 최초 기한 후 신고면 기한이 그 전이어도 개정 감면율 — 기한 2019-10-31, 신고 2020-01-15(3개월 안) → 30%
    out = run(unfiled_tax=3_000_000, due="2019-10-31", late_filed_on="2020-01-15")
    assert out["결과"]["가산세"] == 420_000 and "부칙 제8조" in str(out["판단"])
    # 부칙 제22조: 2020.1.1. 전 신고는 종전(1개월 50%·6개월 20%) — 기한 2019-05-31, 신고 2019-08-30 → 20%
    old = run(unfiled_tax=3_000_000, due="2019-05-31", late_filed_on="2019-08-30")
    assert old["결과"]["가산세"] == 480_000 and "부칙 제22조" in str(old["판단"])
    assert run(unfiled_tax=3_000_000, due="2019-05-31", late_filed_on="2019-06-28")["결과"]["가산세"] == 300_000
    # 6개월 넘기면 감면 없음
    assert run(unfiled_tax=3_000_000, due="2019-05-31", late_filed_on="2020-02-10")["결과"]["가산세"] == 600_000


@pytest.mark.parametrize(("due", "filed", "penalty"), [
    ("2020-01-28", "2020-02-28", 300_000),     # 1개월 이내 50%
    ("2020-01-28", "2020-04-28", 420_000),     # 3개월 이내 30%
    ("2021-05-31", "2021-11-30", 480_000),     # 6개월 이내 20%
    ("2026-07-25", "2026-08-10", 300_000),
])
def test_relief_from_2020_text(due, filed, penalty):
    out = run(unfiled_tax=3_000_000, due=due, late_filed_on=filed)
    assert out["결과"]["가산세"] == penalty


@pytest.mark.parametrize("due", ["2019-01-01", "2019-05-31", "2020-06-01"])
def test_rates_same_for_older_due_dates(due):
    assert run(unfiled_tax=10_000_000, due=due)["결과"]["가산세"] == 2_000_000
    out = run(unfiled_tax=10_000_000, due=due, kind="부정행위", books_or_corporation=True, revenue=5_000_000_000)
    assert out["결과"]["가산세"] == 7_000_000


def test_older_wording_notes():
    offshore = run(unfiled_tax=10_000_000, due="2019-05-31", kind="역외_부정행위", offshore_kind="국제거래")
    assert offshore["결과"]["가산세"] == 6_000_000
    assert "국제거래" in offshore["판단"][0]["결론"]
    both = run(unfiled_tax=10_000_000, due="2019-05-31", kind="역외_부정행위")     # 2019.12.31.까지 거래분 — 국제거래인지 갈라야 함
    assert [v["가산세"] for v in both["결과"]["경우별"].values()] == [6_000_000, 4_000_000]
    has_note = lambda **kw: any("전자적 용역" in note for note in run(unfiled_tax=1_000_000, **kw)["주의"])
    assert has_note(due="2020-07-27", zero_rated_base=0)
    assert has_note(due="2020-07-27")                       # 영세율과세표준을 넣지 않은 부가가치세 무신고
    assert has_note(due="2020-12-21") and not has_note(due="2020-12-22")
    assert not has_note(due="2021-01-25", zero_rated_base=0)
    assert not has_note(due="2020-06-01", books_or_corporation=True, revenue=1)   # 소득세·법인세 무신고


@pytest.mark.parametrize("kw", [
    {"unfiled_tax": 1_000_000, "due": "2018-12-31"},
    {"unfiled_tax": -1},
    {"unfiled_tax": 1_000_000, "books_or_corporation": True},
    {"unfiled_tax": 1_000_000, "revenue": 5},
    {"unfiled_tax": 1_000_000, "books_or_corporation": True, "revenue": 5, "zero_rated_base": 5},
    {"unfiled_tax": 1_000_000, "late_filed_on": "2026-05-31"},
    {"unfiled_tax": 1_000_000, "kind": "고의"},
])
def test_bad_input_stops_without_amount(kw):
    out = run(**kw)
    assert out["error"] and "결과" not in out


def test_registered_and_found_by_plain_words():
    assert server._entry_catalog.by_name["nofiling_penalty"] == "vat"
    names = [item["도구"] for item in server.find_tool(query="무신고가산세")["결과"]["후보"][:2]]
    assert "nofiling_penalty" in names
