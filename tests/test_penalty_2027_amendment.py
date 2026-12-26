"""국세기본법 법률 제22143호(2026.12.22. 공포, 2027.1.1. 시행) 가산세 개정 — 경계일 시험.
- 제48조제2항제2호: 기한 후 신고 1주일 이내 75% 신설(부칙 제6조 — 시행 이후 기한 후 신고분부터).
- 제47조의4제1항제1호·제47조의5제1항제2호: '납부고지일의 전날(고지 전 납부는 그 납부일)까지'(부칙 제5조① — 시행 이후 법정납부기한 도래분부터).
- 제47조의5제1항제3호: '납부일까지 경과한 개월 수'(부칙 제5조② — 시행 이후 지정납부기한 도래분부터)."""
import pytest
from _helpers import call as c

M = 1_000_000


@pytest.mark.parametrize(("due", "filed", "penalty", "rate"), [
    ("2026-12-25", "2026-12-31", 300_000, "50%"),   # 시행 전 신고 — 6일째여도 종전 1개월 50%
    ("2026-12-25", "2027-01-01", 150_000, "75%"),   # 시행일 신고, 기한 뒤 7일째 — 75%
    ("2026-12-28", "2027-01-04", 150_000, "75%"),   # 7일째(1주일의 마지막 날)
    ("2026-12-28", "2027-01-05", 300_000, "50%"),   # 8일째 — 나목 50%
    ("2027-01-25", "2027-02-25", 300_000, "50%"),   # 1개월의 마지막 날
    ("2027-01-25", "2027-02-26", 420_000, "30%"),
    ("2027-01-25", "2027-04-26", 420_000, "30%"),   # 3개월의 말일 4.25.(일) → 4.26.까지(국세기본법 제4조·민법 제161조)
    ("2027-01-25", "2027-04-27", 480_000, "20%"),
    ("2027-01-25", "2027-07-26", 480_000, "20%"),   # 6개월의 말일 7.25.(일) → 7.26.까지
])
def test_late_filing_relief_week_tier(due, filed, penalty, rate):
    r = c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": due, "late_filed_on": filed})
    assert r["결과"]["가산세"] == penalty and r["결과"]["감면율"] == rate, r


def test_late_filing_after_six_months_no_relief_2027():
    r = c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": "2027-01-25", "late_filed_on": "2027-07-27"})
    assert r["결과"]["가산세"] == 600_000 and "감면율" not in r["결과"]


def test_relief_basis_names_amendment_only_from_2027():
    old = c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": "2026-12-25", "late_filed_on": "2026-12-31"})
    new = c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": "2026-12-25", "late_filed_on": "2027-01-01"})
    assert "22143" not in old["근거"] and "제48조제2항제2호가목" in old["근거"]
    assert "22143" in new["근거"] and "제48조제2항제2호가목" in new["근거"]


@pytest.mark.parametrize(("due", "until", "notice", "days", "penalty"), [
    ("2026-12-31", "2027-01-10", False, 9, 19_800),    # 기한이 시행 전 — 납부일 전날까지(법률 제21212호 그대로)
    ("2027-01-25", "2027-02-04", False, 10, 22_000),   # 기한이 시행 이후 — 납부일까지
    ("2027-01-25", "2027-02-04", True, 9, 19_800),     # 납부고지 — 고지일 전날까지
    ("2027-01-25", "2027-01-25", False, 0, 0),
    ("2027-01-25", "2027-01-26", False, 1, 2_200),
    ("2027-01-25", "2027-01-26", True, 0, 0),
])
def test_late_payment_days_by_statutory_due(due, until, notice, days, penalty):
    r = c("late_payment_penalty", {"unpaid_tax": 10 * M, "due": due, "until": until, "notice": notice})
    assert (r["결과"]["일수"], r["결과"]["가산세"]) == (days, penalty), r


def test_late_payment_judgment_cites_2027_law():
    r = c("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2027-01-25", "until": "2027-02-04"})
    assert "22143" in r["판단"][0]["근거"]
    r = c("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2026-12-31", "until": "2027-01-10"})
    assert "21212" in r["판단"][0]["근거"]


def wl(**kw):
    return c("withholding_late_payment_penalty", kw)


def test_withholding_days_by_statutory_due():
    # 기한 2026-12-10: 3% 300,000 + 9일(납부일 전날까지) × 2,200 = 319,800
    assert wl(unpaid_tax=10 * M, due="2026-12-10", until="2026-12-20")["결과"]["가산세"] == 319_800
    # 기한 2027-01-11: 3% 300,000 + 10일(납부일까지) × 2,200 = 322,000
    r = wl(unpaid_tax=10 * M, due="2027-01-11", until="2027-01-21")
    assert (r["결과"]["일수"], r["결과"]["가산세"]) == (10, 322_000)
    assert "22143" in r["판단"][0]["근거"]


def test_withholding_post_notice_months_by_designated_due():
    # 지정납부기한 2027-02-26(금), 납부 2027-03-26: 2.27.~3.26.(납부일 포함) 1개월 → 10,000,000 × 0.67% = 67,000
    # 고지 전: 300,000 + 29일(고지일 2.10. 전날까지) × 2,200 = 363,800 → 합계 430,800
    r = wl(unpaid_tax=10 * M, due="2027-01-11", until="2027-02-10", notice_due="2027-02-26", paid_on="2027-03-26")
    g = r["결과"]
    assert (g["일수"], g["경과_개월"], g["고지후분"], g["가산세"]) == (29, 1, 67_000, 430_800), r
    # 하루 일찍 내면 1개월이 차지 않음
    g = wl(unpaid_tax=10 * M, due="2027-01-11", until="2027-02-10", notice_due="2027-02-26", paid_on="2027-03-25")["결과"]
    assert (g["경과_개월"], g["가산세"]) == (0, 363_800)
    # 지정납부기한 2026-12-31(시행 전 도래): 1.1.~1.30.(납부일 전날까지)라 1개월 미달
    # 고지 전: 300,000 + 20일(고지일 12.1. 전날까지) × 2,200 = 344,000
    g = wl(unpaid_tax=10 * M, due="2026-11-10", until="2026-12-01", notice_due="2026-12-31", paid_on="2027-01-31")["결과"]
    assert (g["일수"], g["경과_개월"], g["가산세"]) == (20, 0, 344_000)
