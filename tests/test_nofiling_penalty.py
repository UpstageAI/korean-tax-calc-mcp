"""무신고가산세 — 국세기본법 제47조의2·제48조제2항제2호(법률 제21987호, 2026-10-02 시행본 대조)."""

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


@pytest.mark.parametrize(("kind", "expected"), [("일반", 2_000_000), ("부정행위", 4_000_000), ("역외_부정행위", 6_000_000)])
def test_rate_by_kind(kind, expected):
    out = run(unfiled_tax=10_000_000, kind=kind)
    assert out["결과"]["가산세"] == expected


@pytest.mark.parametrize(("kind", "revenue", "expected"), [
    ("일반", 5_000_000_000, 3_500_000),       # 1만분의 7 = 3,500,000 > 세액 20% 2,000,000
    ("일반", 1_000_000_000, 2_000_000),       # 700,000 < 2,000,000
    ("부정행위", 5_000_000_000, 7_000_000),   # 1만분의 14 = 7,000,000 > 4,000,000
    ("역외_부정행위", 1_000_000_000, 6_000_000),
])
def test_revenue_floor_for_books_or_corporation(kind, revenue, expected):
    out = run(unfiled_tax=10_000_000, kind=kind, books_or_corporation=True, revenue=revenue)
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


def test_relief_before_verified_text_is_not_calculated():
    out = run(unfiled_tax=3_000_000, due="2026-07-25", late_filed_on="2026-08-10")
    assert out["결과"]["가산세"] == 600_000
    assert "확인 필요" in out["판단"][0]["결론"]


@pytest.mark.parametrize("kw", [
    {"unfiled_tax": 1_000_000, "due": "2020-12-31"},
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
