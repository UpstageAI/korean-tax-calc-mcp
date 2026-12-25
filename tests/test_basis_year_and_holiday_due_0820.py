"""0.82.0 — 연도를 안 넣었을 때 박힌 옛 연도로 조용히 계산하지 않기, 기한의 휴일 이월.

근거: 소득세법 제129조①3호(법률 제22151호 부칙 제16조 — 2027.1.1. 이후 지급분 사업소득 2%), 제48조①(근속연수공제 2023.1.1. 이후 퇴직분 개정),
제47조②(일용 근로소득공제 2019.1.1. 이후 발생분 15만원), 국세기본법 제5조제1항(기한이 토·일·공휴일이면 그 다음 날),
제2조제2호(세법에 「국제조세조정에 관한 법률」 포함).
"""
from datetime import date

import pytest

import korean_tax_calc_mcp.server as S


def call(name, **kw):
    return getattr(S, name).__wrapped__(**kw)


THIS = date.today().year


def test_withholding_tax_year_omitted_uses_today_and_says_so():
    r = call("withholding_tax", kind="사업", amount=1_000_000)
    assert r["적용 연도"] == THIS
    assert "year" in r["주의"] and f"{THIS}년" in r["주의"]
    same = call("withholding_tax", kind="사업", amount=1_000_000, year=THIS)
    assert r["결과"] == same["결과"] and same["적용 연도"] == THIS
    assert "넣지 않아" not in same["주의"]            # 연도를 넣으면 미루어 봤다는 말이 없다


def test_withholding_tax_year_from_paid_date():
    r = call("withholding_tax", kind="사업", amount=1_000_000, paid_date="2027-01-05")
    assert r["적용 연도"] == 2027 and r["결과"]["원천징수세액"] == 20_000 and r["결과"]["세율"] == 0.02
    assert "지급일 2027-01-05" in r["주의"]
    r = call("withholding_tax", kind="사업", amount=1_000_000, paid_date="2026-12-31")
    assert r["적용 연도"] == 2026 and r["결과"]["원천징수세액"] == 30_000
    with pytest.raises(ValueError):                     # 두 값이 다르면 여전히 막는다
        call("withholding_tax", kind="사업", amount=1_000_000, year=2026, paid_date="2027-01-05")


def test_retirement_year_omitted_and_old_table():
    r = call("retirement_income_tax", income=100_000_000, years_of_service=10)
    assert r["적용 연도(퇴직한 해)"] == THIS and "retire_year" in r["주의"]
    old = call("retirement_income_tax", income=100_000_000, years_of_service=10, retire_year=2022)
    assert old["결과"]["근속연수공제"] == 4_000_000 and old["결과"]["퇴직소득과세표준"] == 46_660_000   # 구표: 5년 초과 10년 이하 150만 + 50만 × (10 − 5)
    new = call("retirement_income_tax", income=100_000_000, years_of_service=10, retire_year=2023)
    assert new["결과"]["근속연수공제"] == 15_000_000 and new["결과"]["퇴직소득과세표준"] == 39_400_000  # 개정표: 500만 + 200만 × (10 − 5)
    assert "주의" not in old or "넣지 않아" not in str(old["주의"])


def test_daily_worker_year_omitted():
    r = call("daily_worker_withholding", daily_wage=200_000)
    assert r["적용 연도(지급연도)"] == THIS and "넣지 않아" in r["주의"]
    r = call("daily_worker_withholding", daily_wage=200_000, work_date="2018-12-20")
    assert r["적용 연도(지급연도)"] == 2018 and r["결과"]["근로소득공제(1일)"] == 100_000 and r["결과"]["원천징수세액"] == 2_700
    r = call("daily_worker_withholding", daily_wage=200_000, year=2026)
    assert r["결과"]["원천징수세액"] == 1_350 and "주의" not in r


def test_thin_cap_and_simplified_year_shown():
    r = call("thin_capitalization", equity=100, borrowings=500, total_interest=50)
    assert r["적용 연도(사업연도)"] == THIS and "넣지 않아" in r["주의"]
    r = call("thin_capitalization", equity=100, borrowings=500, total_interest=50, year=2019)
    assert r["적용 연도(사업연도)"] == 2019 and "제14조" in r["근거"] and "주의" not in r
    r = call("vat_simplified_taxpayer", supply_incl_vat=60_000_000)
    assert r["적용 연도(과세기간)"] == THIS and "넣지 않아" in str(r["주의"])
    r = call("vat_simplified_taxpayer", supply_incl_vat=20_000_000, closed_on="2024-05-10", business_start="2020-01-01")
    assert r["적용 연도(과세기간)"] == 2024 and "2024-05-10" in str(r["주의"])


def test_stock_prelim_due_rolls_over_holiday():
    r = call("stock_capital_gains_tax", transfer_date="2026-08-31", market="비상장", major_shareholder=True, sme=True, gain=100_000_000)
    # 2027-02-28(일) → 3.1.(삼일절) → 3.2.(화)
    assert r["결과"]["예정신고기한"] == "2027-03-02"
    assert r["계산"]["예정신고"]["기한(이월 전)"] == "2027-02-28" and "제5조제1항" in r["계산"]["예정신고"]["근거"]
    r = call("stock_capital_gains_tax", transfer_date="2025-03-10", market="비상장", major_shareholder=True, sme=True, gain=100_000_000)
    # 2025-08-31(일) → 9.1.(월)
    assert r["결과"]["예정신고기한"] == "2025-09-01"
    r = call("stock_capital_gains_tax", transfer_date="2024-03-10", market="비상장", major_shareholder=True, sme=True, gain=100_000_000)
    # 2024-08-31(토) → 9.2.(월)
    assert r["결과"]["예정신고기한"] == "2024-09-02"
    r = call("stock_capital_gains_tax", transfer_date="2023-03-10", market="비상장", major_shareholder=True, sme=True, gain=100_000_000)
    assert r["결과"]["예정신고기한"] == "2023-08-31" and "기한 특례" not in r["계산"]["예정신고"]   # 목요일 — 그대로


def test_overseas_account_due_rolls_over_sunday():
    r = call("overseas_account_reporting", year=2023, month_end_totals_krw=[600_000_000] * 12)
    assert r["결과"]["신고기한"] == "2024-07-01" and r["결과"]["신고기한(이월 전)"] == "2024-06-30"   # 2024-06-30(일)
    assert any("제5조제1항" in x for x in r["주의"])
    r = call("overseas_account_reporting", year=2024, month_end_totals_krw=[600_000_000] * 12)
    assert r["결과"]["신고기한"] == "2025-06-30" and r["결과"]["신고기한(이월 전)"] == "2025-06-30"   # 월요일
    # 이월된 기한 날(7.1.)에 낸 것은 기한 안 — 수정신고 감경 대상이 아니라는 안내
    r = call("overseas_account_reporting", year=2023, month_end_totals_krw=[600_000_000] * 12, corrected_on="2024-07-01")
    assert any("신고기한 이전" in x for x in r["주의"])
    r = call("overseas_account_reporting", year=2023, month_end_totals_krw=[600_000_000] * 12, corrected_on="2024-07-02")
    assert r["결과"]["감경비율"] == 90


def test_overseas_subsidiary_due_rolls_over_sunday():
    from korean_tax_calc_mcp.engine import calc_overseas_sub as O
    r = O.statement(2023, "법인", "2023-12-31", ownership_direct=0.6, equity_investment=500_000_000)
    assert r["결과"]["제출기한"] == "2024-07-01" and r["결과"]["제출기한(이월 전)"] == "2024-06-30"   # 2024-06-30(일)
    assert any("제5조제1항" in x for x in r["판단"])
    r = O.statement(2024, "법인", "2024-12-31", ownership_direct=0.6, equity_investment=500_000_000)
    assert r["결과"]["제출기한"] == "2025-06-30" == r["결과"]["제출기한(이월 전)"]


# ── 검증을 거치는 실제 호출 경로(mcp.call_tool) — 서명·대조 기록·표 밖 연도 ─────────────

from tests._helpers import call_raw, dumps  # noqa: E402


def test_year_can_be_omitted_or_null_through_mcp():
    for tool, args, key in [
        ("retirement_income_tax", {"income": 100_000_000, "years_of_service": 10}, "적용 연도(퇴직한 해)"),
        ("retirement_income_tax", {"income": 100_000_000, "years_of_service": 10, "retire_year": None}, "적용 연도(퇴직한 해)"),
        ("withholding_tax", {"kind": "사업", "amount": 1_000_000, "year": None}, "적용 연도"),
        ("daily_worker_withholding", {"daily_wage": 200_000, "year": None}, "적용 연도(지급연도)"),
    ]:
        r = call_raw(tool, args)
        assert "error" not in r and r[key] == THIS, (tool, r)


def test_daily_worker_2027_from_work_date_keeps_law_check_record():
    by_date = call_raw("daily_worker_withholding", {"daily_wage": 200_000, "work_date": "2027-03-02"})
    by_year = call_raw("daily_worker_withholding", {"daily_wage": 200_000, "year": 2027})
    assert by_date["적용 연도(지급연도)"] == 2027 and by_date["결과"] == by_year["결과"]
    assert by_date["대조"] == by_year["대조"]            # 연도를 날짜로 정해도 2027년 대조 기록이 붙는다
    bad = call_raw("daily_worker_withholding", {"daily_wage": 200_000, "work_date": "2027-13-40"})
    assert "error" in bad


def test_explicit_year_gives_same_amounts_and_no_guess_note():
    a = call_raw("vat_simplified_taxpayer", {"supply_incl_vat": 78_000_000, "value_added_rate": 0.15, "year": 2026})
    assert a["적용 연도(과세기간)"] == 2026 and "넣지 않아" not in dumps(a.get("주의", ""))
    b = call_raw("thin_capitalization", {"equity": 1_000_000_000, "borrowings": 3_000_000_000, "total_interest": 150_000_000, "year": 2025})
    assert b["적용 연도(사업연도)"] == 2025 and "넣지 않아" not in dumps(b.get("주의", ""))


def test_year_or_today_asks_when_today_is_past_supported_range(monkeypatch):
    class Later(date):
        @classmethod
        def today(cls):
            return date(2028, 2, 1)
    monkeypatch.setattr(S, "date", Later)
    with pytest.raises(ValueError):
        S._year_or_today(None, "year", "지급연도")
    assert S._year_or_today(2027, "year", "지급연도") == (2027, None)


def test_due_dates_outside_holiday_table_say_so():
    r = call_raw("overseas_subsidiary_statement", {"year": 2027, "ownership_direct": 0.1, "equity_investment": 100_000_000})
    assert "error" not in r and "내장 공휴일표" in dumps(r)        # 제출기한 2028-06-30은 표 밖
    r = call_raw("overseas_account_reporting", {"year": 2027, "month_end_totals_krw": [600_000_000] * 12})
    assert "error" not in r and "내장 공휴일표" in dumps(r)
    r = call_raw("stock_capital_gains_tax", {"transfer_date": "2027-08-20", "market": "코스피", "major_shareholder": True, "sme": False, "transfer_price": 1_000_000_000, "acquisition_price": 400_000_000, "acquisition_date": "2020-01-01"})
    assert "error" not in r and "내장 공휴일표" in dumps(r)        # 예정신고기한 2028-02-29


def test_international_statement_and_filing_obligation_due_dates_roll():
    # 12월 결산 2023 사업연도 → 2024-06-30(일) → 2024-07-01
    r = call_raw("international_transaction_statement", {"year": 2023, "parties": [{"name": "A", "sales": {"inventory": 600_000_000}}]})
    assert (r["결과"]["제출기한"], r["결과"]["제출기한(이월 전)"]) == ("2024-07-01", "2024-06-30")
    assert "국세기본법 제5조제1항" in dumps(r["판단"])
    r = call_raw("corporate_filing_obligations", {"year": 2023, "assets": 10_000_000_000, "revenue": 10_000_000_000,
                                                   "foreign_direct_investment": True, "related_goods": 600_000_000})
    assert r["결과"]["해외직접투자명세"] == {"대상": True, "기한": "2024-07-01", "기한(이월 전)": "2024-06-30"}
    assert r["결과"]["제출기한"].startswith("2024-07-01") and r["결과"]["제출기한(이월 전)"] == "2024-06-30"
    assert "2024-07-01" in dumps(r["주의"])
    # 휴일이 아니면 두 날짜가 같고 알림이 없다
    r = call_raw("corporate_filing_obligations", {"year": 2024, "assets": 10_000_000_000, "revenue": 10_000_000_000, "foreign_direct_investment": True})
    assert r["결과"]["해외직접투자명세"]["기한"] == r["결과"]["해외직접투자명세"]["기한(이월 전)"] == "2025-06-30"
    assert "다음 날인" not in dumps(r.get("주의", []))
