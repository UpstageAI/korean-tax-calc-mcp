"""지방세 부과 제척기간·경정청구 기한·환급가산금 — 지방세기본법 제38조·제50조·제62조, 시행령 제19조·제43조."""

from datetime import date

import pytest

from korean_tax_calc_mcp.engine import calc_local_procedure as proc
from korean_tax_calc_mcp.engine import calc_refund_interest as interest
from korean_tax_calc_mcp.tools import local_tax_procedure as tool

D = date.fromisoformat


@pytest.mark.parametrize(("case", "special", "years", "expiry"), [
    ("일반", False, 5, "2027-05-31"),
    ("무신고", False, 7, "2029-05-31"),
    ("부정행위", False, 10, "2032-05-31"),
    ("무신고", True, 10, "2032-05-31"),
])
def test_limitation_years_for_filed_tax(case, special, years, expiry):
    out = proc.assessment_limitation(D("2022-05-31"), "신고납부", case, special)
    assert out["결과"]["제척기간(년)"] == years
    assert out["결과"]["부과할 수 있는 날"].startswith("2022-06-01")
    assert out["결과"]["만료일"] == expiry


def test_limitation_from_accrual_date_rolls_expiry_on_sunday():
    out = proc.assessment_limitation(D("2021-06-01"), "납세의무성립일")
    assert out["결과"]["부과할 수 있는 날"].startswith("2021-06-01")
    assert out["결과"]["만료일(역법)"].startswith("2026-05-31")
    assert out["결과"]["만료일"] == "2026-06-01"
    assert "시행령 제19조제1항제2호" in out["근거"]


def test_limitation_rolls_filing_due_on_weekend():
    # 2022-04-30은 토요일, 5월 1일은 일요일 — 기한은 5월 2일, 부과할 수 있는 날은 5월 3일
    out = proc.assessment_limitation(D("2022-04-30"), "신고납부")
    assert out["결과"]["부과할 수 있는 날"].startswith("2022-05-03")
    assert out["결과"]["만료일(역법)"].startswith("2027-05-02")
    assert "제24조제1항" in out["근거"]


def test_limitation_special_collection_basis():
    out = proc.assessment_limitation(D("2023-03-10"), "특별징수")
    assert "시행령 제19조제2항제1호" in out["근거"]
    assert out["결과"]["만료일(역법)"].startswith("2028-03-10")


@pytest.mark.parametrize(("base", "start", "years", "raw_end"), [
    ("2023-02-28", "신고납부", 5, "2028-02-29"),        # 기산일 3월 1일, 만료 연도가 윤년
    ("2023-03-01", "납세의무성립일", 5, "2028-02-29"),
    ("2024-02-29", "납세의무성립일", 5, "2029-02-28"),  # 기산일 2월 29일, 만료 연도에 해당일 없음
    ("2024-02-28", "신고납부", 5, "2029-02-28"),        # 기산일 2월 29일
])
def test_limitation_leap_day_boundaries(base, start, years, raw_end):
    out = proc.assessment_limitation(D(base), start)
    assert out["결과"]["제척기간(년)"] == years
    assert out["결과"]["만료일(역법)"].startswith(raw_end)


def test_claim_five_years_across_leap_day():
    out = proc.refund_claim_deadline("통상", D("2023-02-28"))
    assert out["결과"]["경정청구_기한"] == "2028-02-29"
    last_day = proc.refund_claim_deadline("결정경정", D("2023-02-28"), D("2028-02-29"))
    assert last_day["결과"]["경정청구_기한"] == "2028-02-29"


@pytest.mark.parametrize("kwargs", [
    {"base_date": D("2020-12-31")},
    {"base_date": D("2023-03-10"), "start": "특별징수", "case": "무신고"},
    {"base_date": D("2023-03-10"), "start": "특별징수", "case": "무신고", "inherited_gift_or_nominee": True},
    {"base_date": D("2022-06-01"), "start": "납세의무성립일", "case": "무신고"},
    {"base_date": D("2022-05-31"), "case": "일반", "inherited_gift_or_nominee": True},
])
def test_limitation_rejects_unsupported(kwargs):
    with pytest.raises(ValueError):
        proc.assessment_limitation(**kwargs)


def test_claim_ordinary_five_years():
    out = proc.refund_claim_deadline("통상", D("2022-05-31"))
    assert out["결과"]["경정청구_기한"] == "2027-05-31"


def test_claim_after_assessment_is_ninety_days():
    out = proc.refund_claim_deadline("결정경정", D("2022-05-31"), D("2024-03-04"))
    assert out["결과"]["90일 기한"] == "2024-06-03"   # 6월 2일 일요일 → 다음 날
    assert out["결과"]["경정청구_기한"] == "2024-06-03"


def test_claim_after_assessment_capped_by_five_years():
    out = proc.refund_claim_deadline("결정경정", D("2022-05-31"), D("2027-04-01"))
    assert out["결과"]["90일 기한"] == "2027-06-30"
    assert out["결과"]["경정청구_기한"] == "2027-05-31"


def test_claim_after_assessment_known_after_five_years():
    out = proc.refund_claim_deadline("결정경정", D("2021-05-31"), D("2026-07-01"))
    assert out["결과"]["경정청구_기한"] is None


def test_claim_subsequent_event_without_due_date():
    out = proc.refund_claim_deadline("후발적", known_on=D("2025-01-10"))
    assert out["결과"]["경정청구_기한"] == "2025-04-10"
    assert "제50조제2항" in out["근거"]


def test_claim_special_collection_label():
    out = proc.refund_claim_deadline("통상", D("2023-03-10"), special_collection=True)
    assert "특별징수세액 납부기한(적용)" in out["결과"]
    assert "제6항" in out["근거"]


@pytest.mark.parametrize("kwargs", [
    {"kind": "통상"},
    {"kind": "결정경정", "due_date": D("2022-05-31")},
    {"kind": "통상", "due_date": D("2020-06-01")},
])
def test_claim_rejects_missing_or_old(kwargs):
    with pytest.raises(ValueError):
        proc.refund_claim_deadline(**kwargs)


def test_local_interest_matches_national_base_rate():
    pay = [(D("2024-03-21"), 3_650_000)]
    local = interest.local_tax_refund_interest(3_650_000, pay, D("2025-03-21"))
    national = interest.national_tax_refund_interest(3_650_000, pay, D("2025-03-21"))
    # 3,650,000 × (0.035 × 364 + 0.031 × 1) ÷ 365 = 127,710
    assert local["지방세환급가산금"] == 127_710 == national["국세환급가산금"]


def test_local_interest_one_and_half():
    out = interest.local_tax_refund_interest(3_650_000, [(D("2024-03-21"), 3_650_000)], D("2025-03-21"), one_and_half=True)
    assert out["지방세환급가산금"] == 191_565
    assert out["지방세환급가산금(10원 미만 버림)"] == 191_560


def test_local_interest_outside_rate_table_is_not_calculated():
    out = interest.local_tax_refund_interest(1_000_000, [(D("2015-03-04"), 1_000_000)], D("2024-01-01"))
    assert out["지방세환급가산금"] == "○○○"
    assert "확인 필요" in out


def test_tools_return_errors_instead_of_raising():
    assert "error" in tool.local_assessment_limitation(D("2019-01-01"))
    assert "error" in tool.local_refund_claim_deadline("통상")
    bad = tool.local_tax_refund_interest(
        2_000_000, [tool.LocalTaxPayment(paid_on="2024-05-01", amount=1_000_000)], D("2024-12-31"))
    assert "error" in bad


def test_tool_refund_interest_allocates_from_last_payment():
    out = tool.local_tax_refund_interest(
        1_500_000,
        [tool.LocalTaxPayment(paid_on="2024-04-01", amount=1_000_000),
         tool.LocalTaxPayment(paid_on="2024-07-01", amount=1_000_000)],
        D("2024-12-31"))
    rows = out["결과"]["납부별내역"]
    assert [r["환급원금"] for r in rows] == [1_000_000, 500_000]
    assert rows[0]["기산일"] == "2024-07-02"
    assert "제62조제3항" in out["주의"][0]
