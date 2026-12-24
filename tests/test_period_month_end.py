"""기한 다음 날을 기산일로 하는 기간 — 민법 제157조·제160조(월의 처음부터 기산하면 역에 따라, 아니면 기산일 해당일의 전날)."""

from datetime import date

import pytest

from korean_tax_calc_mcp import server
from korean_tax_calc_mcp.engine import calc_deadline as DL
from korean_tax_calc_mcp.engine.calc_nofiling_penalty import nofiling_penalty

D = date.fromisoformat


@pytest.mark.parametrize(("day", "months", "last"), [
    ("2023-02-28", 60, "2028-02-29"),   # 기산일 3월 1일 → 5년 뒤 2월 말일(윤년)
    ("2024-02-29", 60, "2029-02-28"),
    ("2024-04-30", 3, "2024-07-31"),    # 기산일 5월 1일 → 7월 말일
    ("2024-06-30", 1, "2024-07-31"),
    ("2024-05-31", 1, "2024-06-30"),
    ("2024-03-31", 3, "2024-06-30"),
    ("2024-11-29", 3, "2025-02-28"),    # 기산일 11월 30일 → 2월에 해당일 없음 → 말일
    ("2024-07-25", 1, "2024-08-25"),    # 달 중간은 종전과 같음
    ("2022-05-31", 60, "2027-05-31"),
])
def test_after_months(day, months, last):
    assert DL.after_months(D(day), months) == D(last)


def test_mid_month_and_same_length_results_unchanged():
    for day in ("2024-01-25", "2024-07-25", "2025-03-31", "2025-05-31", "2026-10-26"):
        for months in (1, 3, 6, 12, 60):
            d = D(day)
            if d.day <= 28:
                assert DL.after_months(d, months) == DL.add_months(d, months)


def test_national_limitation_from_february_month_end():
    out = server.assessment_limitation(due_date="2023-02-28")
    assert out["결과"]["만료일(역법)"].startswith("2028-02-29")


def test_national_refund_claim_five_years_from_february_month_end():
    out = server.refund_claim_deadline(kind="통상", due_date="2023-02-28")
    assert "2028-02-29" in str(out["결과"])


def test_late_filing_relief_month_end_due():
    # 법정신고기한 6월 30일(일요일 아님: 2025-06-30 월요일) — 1개월 이내는 7월 31일까지
    args = dict(unfiled_tax=3_000_000, due=D("2025-06-30"))
    assert nofiling_penalty(**args, late_filed_on=D("2025-07-31"))["결과"]["감면율"] == "50%"
    assert nofiling_penalty(**args, late_filed_on=D("2025-08-01"))["결과"]["감면율"] == "30%"
