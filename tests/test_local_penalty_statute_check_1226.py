"""지방세 가산세 — 조문 원문 대조에서 빠져 있던 안내(금액은 그대로).

지방세기본법 제54조제3항제1호: "신고 당시 소유권에 대한 소송으로 상속재산으로 확정되지 아니하여 과소신고한 경우"(가산세를 부과하지 아니한다)
제55조제1항제1호: "…과소납부분 세액(지방세관계법에 따라 가산하여 납부하여야 할 이자상당액이 있는 경우 그 금액을 더한다)"
제55조제1항제2호: "초과환급분 세액… × 환급받은 날의 다음 날부터 자진납부일 또는 납세고지일까지의 일수"
제56조제2항: "납세고지서별ㆍ세목별 세액이 45만원 미만인 경우에는 같은 항 제3호의 가산세를 적용하지 아니한다."
시행령 제34조: 1일 10만분의 22, 월 1만분의 66.
"""
from tests._helpers import call_raw


def test_underreporting_notes_inheritance_suit_exception():
    r = call_raw("local_tax_penalty", {"tax": "취득세", "principal": 10_000_000, "reported_tax": 6_000_000, "paid_tax": 6_000_000,
                                       "payment_due": "2025-03-31", "filing_due": "2025-03-31", "filed_on": "2025-03-20",
                                       "paid_on": "2025-06-30", "as_of": "2025-06-30"})["결과"]
    assert r["가산세별"]["과소신고가산세"]["금액"] == 400_000
    notes = " ".join(r["판정 필요"])
    assert "제54조제3항제1호" in notes and "이자상당액" in notes and "제55조제1항제2호" in notes
    assert "증여의제이익" not in notes                      # 지방소득세가 아닌 세목


def test_local_income_tax_note_cites_right_paragraphs():
    r = call_raw("local_tax_penalty", {"tax": "지방소득세", "principal": 1_000_000, "reported_tax": 1_000_000, "paid_tax": 1_000_000,
                                       "payment_due": "2025-06-02", "filing_due": "2025-06-02", "filed_on": "2025-05-20",
                                       "paid_on": "2025-07-30", "as_of": "2025-07-30"})["결과"]
    notes = " ".join(r["판정 필요"])
    assert "제54조제3항제2호·제55조제2항" in notes and "과세기간 착오 신고납부(제55조제3항)" in notes
    assert "제54조제3항제1호" not in notes                   # 과소신고가산세가 없으면 붙지 않음


def test_withholding_small_notice_assumption_is_shown():
    args = {"tax": "local", "unpaid_tax": 440_000, "due": "2025-03-10", "until": "2025-05-01", "notice_due": "2025-05-31", "paid_on": "2025-08-01"}
    r = call_raw("withholding_late_payment_penalty", args)
    assert r["결과"]["3호분"] == 5_808                        # 440,000 × 2개월 × 0.66% — 고지서 세액을 미납세액 + 고지 전 가산세로 본 값
    assert "45만원 미만" in str(r["주의"]) and "notice_amount" in str(r["주의"])
    given = call_raw("withholding_late_payment_penalty", args | {"notice_amount": 440_000})
    assert given["결과"]["3호분"] == 0 and "notice_amount로 넣어" not in str(given.get("주의", ""))
    big = call_raw("withholding_late_payment_penalty", args | {"unpaid_tax": 1_000_000})
    assert "notice_amount로 넣어" not in str(big.get("주의", ""))


def test_local_income_tax_paid_on_time_still_notes_excess_refund():
    """초과환급분 가산세(제55조제1항제2호)는 미납·과소납부분(제1호)이 없어도 생길 수 있음 — 지방소득세는 납부지연 항목이 없어도 안내."""
    r = call_raw("local_tax_penalty", {"tax": "지방소득세", "principal": 1_000_000, "reported_tax": 1_000_000, "paid_tax": 1_000_000,
                                       "payment_due": "2025-06-02", "filing_due": "2025-06-02", "filed_on": "2025-05-20",
                                       "paid_on": "2025-05-20", "as_of": "2025-06-30"})["결과"]
    notes = " ".join(r["판정 필요"])
    assert not r["가산세별"] and "제55조제1항제2호" in notes and "이자상당액" not in notes
