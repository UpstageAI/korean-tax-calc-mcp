"""납세의무 성립 — 국세기본법 제21조제2항제11호나목 2027.1.1. 시행본(법률 제22143호) 대조."""
from datetime import date

from korean_tax_calc_mcp.engine import tax_accrual as A
from tests._helpers import dumps


def test_daily_late_payment_accrues_when_due_passes_from_2027():
    # 2027.1.1. 시행본: '법정납부기한이 경과하는 때와 그 후 1일마다' — 기한 2027-03-31(수) → 첫날분 2027-04-01 0시
    r = A.accrual("납부지연가산세(일수분)", date(2027, 3, 31))
    assert r["성립일"] == "2027-04-01" and r["성립시기"].startswith("법정납부기한이 경과하는 때와")
    assert "2027.1.1. 시행본(법률 제22143호" in dumps(r["판단"]) and "대조하지 않았으므로" not in dumps(r)
    # 기한이 토·일이면 다음 날로 넘긴 뒤 경과: 2027-07-31(토) → 8.2.(월) 기한 → 8.3. 0시
    assert A.accrual("납부지연가산세(일수분)", date(2027, 7, 31))["성립일"] == "2027-08-03"


def test_daily_late_payment_before_2027_unchanged():
    # 종전: 기한 다음 날 하루치는 그날이 지난 때 — 2026-06-01 → 6.3. 0시
    r = A.accrual("납부지연가산세(일수분)", date(2026, 6, 1))
    assert r["성립일"] == "2026-06-03" and r["성립시기"].startswith("법정납부기한 경과 후 1일마다")


def test_due_2026_12_31_straddles():
    r = A.accrual("납부지연가산세(일수분)", date(2026, 12, 31))
    assert r["성립일"] == "2027-01-02" and "확인 필요" in dumps(r["판단"]) and "2027-01-01" in dumps(r["판단"])
