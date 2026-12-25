"""납부지연가산세 — 조문 대조에서 빠져 있던 것(국세기본법 제5조제1항, 제47조의4제3항~제6항·제9항, 법률 제21212호 부칙 제1조·제3조·제4조)."""
from tests._helpers import call_raw

M = 1_000_000


def test_scope_notes_and_addendum_citation():
    r = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2024-01-25", "until": "2025-03-10"})
    scope = " ".join(r["다루지 않는 경우"])
    assert "인지세" in scope and "제9항" in scope and "제3항" in scope and "제6항" in scope and "주의" not in r
    new = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2026-03-31", "until": "2026-07-10"})
    assert "부칙 제1조 단서" in new["판단"][0]["근거"]
    a = call_raw("tax_accrual_date", {"tax": "납부지연가산세(지정납부기한 후 월분)", "base_date": "2026-06-30"})
    assert "부칙 제3조(제47조의4)·제4조(제47조의5)" in a["error"] and "withholding_late_payment_penalty" in a["error"]
    ok = call_raw("tax_accrual_date", {"tax": "납부지연가산세(지정납부기한 후 월분)", "base_date": "2026-07-01"})
    assert "부칙 제3조·제4조" in str(ok)


def test_due_in_table_weekday_is_not_shifted():
    r = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2026-03-31", "until": "2026-04-30"})["결과"]
    assert r["일수"] == 30 and "법정납부기한(적용)" not in r
