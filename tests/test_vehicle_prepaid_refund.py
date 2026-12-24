"""자동차세 연납 뒤 이전·말소 환급가산금 — 손계산에 맞춘 시험."""
from tests._helpers import call_raw

BASE = {
    "year": 2026, "period_start": "2026-01-01", "period_end": "2026-12-31",
    "owned_start": "2026-01-01", "owned_end": "2026-06-30", "period_tax": 365_000,
    "paid_tax": 365_000, "truncate_unit": 10, "confirmed_basis": "합성 확정 입력",
    "paid_on": "2026-01-31", "event_date": "2026-07-01", "end_date": "2026-07-31",
}


def run(**kw):
    return call_raw("vehicle_tax_prepaid_refund", {k: v for k, v in {**BASE, **kw}.items() if v is not None})


def test_transfer_after_payment_counts_from_day_after_transfer():
    out = run()
    r = out["결과"]
    # 부과액 365,000 × 181 ÷ 365 = 181,000 → 환급 본세 184,000
    assert r["환급 본세"] == 184_000 == r["환급액"]
    assert r["가산금 기산일"] == "2026-07-02" and r["가산금 기준일"].startswith("2026-07-01")
    # 184,000 × 3.1% × 30일 ÷ 365 = 468.8 → 468원, 10원 미만 버림 460원
    assert r["구간"] == [{"시작일": "2026-07-02", "종료일": "2026-07-31", "일수": 30, "연이율": 0.031}]
    assert r["지방세환급가산금"] == 468 and r["지방세환급가산금(10원 미만 버림)"] == 460
    assert r["환급 합계"] == 184_460
    assert any("제43조제1항제2호" in x for x in out["법령 근거"])


def test_payment_after_transfer_counts_from_day_after_payment():
    # 이전등록 1-20, 납부 1-31(이전 뒤 납부) → 기준일은 납부일, 기산일 2-1
    out = run(owned_end="2026-01-19", event_date="2026-01-20", paid_on="2026-01-31", end_date="2026-03-02")
    r = out["결과"]
    # 부과액 365,000 × 19 ÷ 365 = 19,000 → 환급 346,000. 2-1~3-2 30일: 346,000 × 0.031 × 30 ÷ 365 = 881.5
    assert r["환급 본세"] == 346_000
    assert r["가산금 기산일"] == "2026-02-01" and "단서" in r["가산금 기준일"]
    assert r["지방세환급가산금"] == 881 and r["환급 합계"] == 346_880


def test_same_day_payment_and_transfer_uses_main_clause():
    r = run(paid_on="2026-07-01")["결과"]
    assert r["가산금 기산일"] == "2026-07-02" and "본문" in r["가산금 기준일"]


def test_decision_on_event_day_has_no_interest():
    r = run(end_date="2026-07-01")["결과"]
    assert r["구간"] == [] and r["지방세환급가산금"] == 0 and r["환급 합계"] == 184_000


def test_rate_change_straddle():
    # 2025년: 이전등록 3-10, 지급결정 3-31. 3-11~3-20 10일 3.5%, 3-21~3-31 11일 3.1%
    out = run(year=2025, period_start="2025-01-01", period_end="2025-12-31", owned_start="2025-01-01",
              owned_end="2025-03-09", paid_on="2025-01-31", event_date="2025-03-10", end_date="2025-03-31")
    r = out["결과"]
    # 부과액 365,000 × 68 ÷ 365 = 68,000 → 환급 297,000. 297,000 × (0.035×10 + 0.031×11) ÷ 365 = 562.2
    assert r["환급 본세"] == 297_000
    assert [(s["일수"], s["연이율"]) for s in r["구간"]] == [(10, 0.035), (11, 0.031)]
    assert r["지방세환급가산금"] == 562 and r["환급 합계"] == 297_560


def test_outside_rate_table_is_not_summed():
    y27 = dict(year=2027, period_start="2027-01-01", period_end="2027-12-31", owned_start="2027-01-01",
               owned_end="2027-12-19", paid_on="2027-01-31", event_date="2027-12-20")
    out = run(**y27, end_date="2028-01-10")
    assert out["결과"]["지방세환급가산금"] == "○○○" and out["결과"]["환급 합계"] == "○○○"
    assert "확인 필요" in out


def test_2027_days_carry_the_limit_note():
    out = run(event_date="2026-12-20", owned_end="2026-12-19", end_date="2027-01-10")
    # 부과액 365,000 × 353 ÷ 365 = 353,000 → 환급 12,000. 12-21~1-10 21일: 12,000 × 0.031 × 21 ÷ 365 = 21.4
    assert out["결과"]["환급 본세"] == 12_000 and out["결과"]["지방세환급가산금"] == 21
    assert out["결과"]["환급 합계"] == 12_020 and "한계" in out


def test_no_refund_means_no_interest():
    out = run(paid_tax=181_000)
    assert out["결과"]["환급 본세"] == 0 and out["결과"]["환급 합계"] == 0
    assert out["주의"][0] == "일할 계산 결과 환급액이 없음"


def test_missing_inputs_are_listed_not_guessed():
    out = run(paid_on=None, period_tax=None)
    assert out["상태"] == "미확인" and set(out["필요_입력"]) == {"period_tax", "paid_on"}


def test_input_errors():
    assert "과세기간 안" in run(event_date="2027-01-02", end_date="2027-01-05")["error"]
    assert "end_date" in run(end_date="2026-06-30")["error"]
    assert "end_date" in run(paid_on="2026-08-01")["error"]
