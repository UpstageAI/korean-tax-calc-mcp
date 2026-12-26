"""국외전출세 출국 뒤 실제 양도(소득세법 제118조의12~제118조의16) — 손계산 대조.

출국 때: 양도소득금액 8억 − 250만 = 과세표준 797,500,000, 산출 = 6천만 + 497,500,000 × 25% = 184,375,000.
"""
from korean_tax_calc_mcp import server as S

M = 1_000_000
F = S.emigration_exit_tax_after_sale


def _h(**kw):
    h = {"name": "A", "market_value": 1000 * M, "acquisition_cost": 200 * M, "sale_price": 800 * M, "sale_date": "2026-03-10"}
    h.update(kw)
    return [h]


def test_adjustment_two_rates_and_foreign_credit():
    r = F(departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True, holdings=_h(foreign_tax=50 * M))["결과"]
    lo, hi = r["낮은_세율"], r["높은_세율"]
    assert r["출국 때 산출세액"] == 184_375_000 and r["두_결과"] is True
    assert (lo["조정공제"], hi["조정공제"]) == (40 * M, 50 * M)                 # (10억 − 8억) × 20% / 25%
    assert lo["외국납부세액공제·비거주자 세액공제"] == 50 * M                       # 50M × (8억 − 2억) ÷ (8억 − 2억)
    assert (lo["공제 뒤 세액(미신고 가산 포함)"], hi["공제 뒤 세액(미신고 가산 포함)"]) == (94_375_000, 84_375_000)
    assert r["경정청구"][0]["경정청구 기한"] == "2028-03-10"                     # 양도일부터 2년(2028.3.10. 금)


def test_single_rate_when_base_under_300m_and_foreign_ratio():
    h = [{"name": "B", "market_value": 300 * M, "acquisition_cost": 100 * M, "sale_price": 350 * M, "sale_date": "2026-01-15", "foreign_tax": 10 * M}]
    r = F(departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True, holdings=h)["결과"]
    lo = r["낮은_세율"]
    assert r["두_결과"] is False and lo["조정공제"] == 0                          # 실제 양도가액이 시가보다 높음
    # 외국납부: 10M × (시가 3억 − 1억) ÷ (실제 3.5억 − 1억) = 8,000,000
    assert lo["종목별"][0]["외국납부세액공제"] == 8 * M


def test_nonresident_withholding_replaces_foreign_credit_and_limit():
    r = F(departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True,
          holdings=_h(foreign_tax=50 * M, nonresident_withholding=200 * M))["결과"]["낮은_세율"]
    assert "외국납부세액공제" not in r["종목별"][0]
    assert r["외국납부세액공제·비거주자 세액공제"] == r["한도(산출세액 − 조정공제)"] == 184_375_000 - 40 * M


def test_deferral_interest_both_bases():
    r = F(departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True, holdings=_h(),
          deferred=True, deferral_applied_on="2026-05-20", paid_on="2026-09-30")["결과"]["납부유예"]
    full = r["이자상당액(제118조의15제3항 금액 — 출국 때 낼 세액 기준)"]
    # 납세관리인 신고 → 신고기한 = 2026.5.31.(일) → 6.1.(월). 다음 날부터 2026.9.30.까지 121일, 신청일 현재 연 3.1%
    assert r["출국분 신고기한"].startswith("2026-06-01")
    assert (full["일수"], full["이자율(연)"], full["이자상당액"]) == (121, "3.1%", 184_375_000 * 31 * 121 // 365000)
    assert "주의" not in r
    assert r["이자상당액(공제 뒤 세액 기준, 낮은 세율)"]["유예세액"] == 184_375_000 - 40 * M


def test_refuses_2018_departure_and_missing_sale():
    assert "2018" in str(F(departure_date="2018-06-30", residence_years_in_10=8, major_shareholder=True, holdings=_h()))
    h = [{"name": "A", "market_value": 1000 * M, "acquisition_cost": 200 * M}]
    assert "sale_price" in str(F(departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True, holdings=h))
    assert "deferral_applied_on" in str(F(departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True, holdings=_h(), deferred=True))


def test_claim_deadline_outside_holiday_table_is_flagged():
    c = F(departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True, holdings=_h())["결과"]["경정청구"][0]
    assert "공휴일표" in c["확인"]


def test_deferral_dates_checked_and_partial_sale_warned():
    base = dict(departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True, deferred=True)
    assert "사이" in str(F(holdings=_h(), deferral_applied_on="2027-01-01", paid_on="2026-09-30", **base))
    h = _h() + [{"name": "B", "market_value": 100 * M, "acquisition_cost": 50 * M}]
    r = F(holdings=h, deferral_applied_on="2026-05-20", paid_on="2026-09-30", **base)["결과"]["납부유예"]
    assert "일부 종목만" in r["주의"]


def test_withholding_and_foreign_tax_together_is_explained():
    r = F(departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True,
          holdings=_h(foreign_tax=50 * M, nonresident_withholding=10 * M))["결과"]["낮은_세율"]["종목별"][0]
    assert "제118조의14" in r["외국납부 주의"]


def test_followups_holiday_table_late_application_and_2028_rate():
    r = S.emigration_exit_tax(departure_date="2027-11-30", residence_years_in_10=8, major_shareholder=True, manager_reported=True,
                              holdings=[{"market_value": 1000 * M, "acquisition_cost": 200 * M}])
    assert "공휴일표" in r["신고·납부"]["확인"]
    late = F(departure_date="2025-06-30", residence_years_in_10=8, major_shareholder=True, holdings=_h(), deferred=True,
             deferral_applied_on="2026-07-10", paid_on="2026-09-30")["결과"]["납부유예"]
    assert "신고기한 2026-06-01 뒤" in late["신청일 주의"]
    e = F(departure_date="2027-03-31", residence_years_in_10=8, major_shareholder=True, holdings=_h(sale_date="2028-03-10"), deferred=True,
          deferral_applied_on="2028-05-20", paid_on="2028-06-30")
    assert "2028년 이후 시행본" in str(e)
    d27 = F(departure_date="2027-03-31", residence_years_in_10=8, major_shareholder=True, holdings=_h(sale_date="2027-12-10"), deferred=True,
            deferral_applied_on="2027-12-01", paid_on="2028-06-30")["결과"]["납부유예"]
    assert "공휴일표" in d27["출국분 신고기한"]
