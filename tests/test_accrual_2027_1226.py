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


def test_due_before_2026_12_31_has_no_straddle_note():
    # 기한 12.30.이면 경과하는 때(12.31. 0시)가 시행 전 — 종전·새 문언 모두 첫날분은 2027.1.1. 0시라 알림 없음
    for d, want in ((date(2026, 12, 30), "2027-01-01"), (date(2026, 12, 29), "2026-12-31")):
        r = A.accrual("납부지연가산세(일수분)", d)
        assert r["성립일"] == want and "확인 필요" not in dumps(r["판단"])
    assert "2026-12-31(목) 0시" not in dumps(A.accrual("납부지연가산세(일수분)", date(2026, 12, 30)))


def test_corp_deemed_rent_midyear_note_2016_2017():
    from korean_tax_calc_mcp.tools_cit import corporate_deemed_rent_income_impl as f
    rentals = [{"구분": "비주택", "보증금": 1_000_000_000, "건설비": 0}]
    for y, want in ((2016, "제575호"), (2017, "제639호")):
        r = f(y, rentals, 0, None, True, True)
        assert want in dumps(r.get("주의", "")), r
    assert "주의" not in f(2018, rentals, 0, None, True, True)
    assert "주의" not in f(2016, rentals, 0, 0.025, True, True)
