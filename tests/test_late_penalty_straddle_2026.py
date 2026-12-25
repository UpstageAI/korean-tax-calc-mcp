"""법정납부기한은 2026.6.30. 이전, 고지 없는 납부는 2026.7.1. 이후 — 날짜 세기의 적용례가 없어 두 방식 금액을 함께 보인다.

원문: 국세기본법 제47조의4①1호 2026.6.2. 시행본 "법정납부기한의 다음 날부터 납부일까지의 기간(납부고지일부터 납부고지서에 따른 납부기한까지의 기간은 제외한다)",
2026.10.2. 시행본 "법정납부기한의 다음 날부터 납부고지일(납부고지일 전에 납부한 경우에는 그 납부일)의 전날까지의 기간"(법률 제21212호, 부칙 제1조 단서 2026.7.1. 시행).
부칙 제3조·제4조는 2026.6.30. 이전에 지정납부기한이 지난 경우만 종전 규정으로 둔다. 제47조의5①2호도 같은 문언.
"""
from tests._helpers import call_raw

M = 1_000_000


def test_self_payment_straddling_shows_both_readings():
    r = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2026-06-01", "until": "2026-07-01"})
    assert r["결과"]["일수"] == 29 and r["결과"]["가산세"] == 63_800
    assert r["결과"]["달리_볼_때"]["일수"] == 30 and r["결과"]["달리_볼_때"]["가산세"] == 66_000
    assert "적용례 원문 미확인" in str(r["주의"]) and "종전 규정으로 보면 30일·66,000원" in str(r["주의"])
    w = call_raw("withholding_late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2026-06-10", "until": "2026-07-10"})
    assert w["결과"]["일수"] == 29 and w["결과"]["가산세"] == 363_800
    assert w["결과"]["달리_볼_때"]["일수"] == 30 and w["결과"]["달리_볼_때"]["가산세"] == 366_000 and "적용례 원문 미확인" in str(w["주의"])


def test_no_second_reading_when_not_straddling_or_noticed():
    for a in ({"due": "2026-06-01", "until": "2026-06-30"},                    # 납부도 시행 전
              {"due": "2026-07-10", "until": "2026-08-10"},                    # 기한도 시행 후
              {"due": "2026-06-01", "until": "2026-07-01", "notice": True}):   # 고지분 — 두 규정 모두 고지일 전날까지
        r = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, **a})
        assert "달리_볼_때" not in r["결과"], a
    for a in ({"due": "2026-06-10", "until": "2026-06-30"}, {"due": "2026-07-10", "until": "2026-08-10"},
              {"due": "2026-06-10", "until": "2026-07-10", "notice_due": "2026-08-10", "paid_on": "2026-08-10"}):
        w = call_raw("withholding_late_payment_penalty", {"unpaid_tax": 10 * M, **a})
        assert "달리_볼_때" not in w["결과"], a


def test_exclusion_zeroes_second_reading():
    r = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2026-06-01", "until": "2026-07-01", "exclusion": "6호"})
    assert r["결과"]["가산세"] == 0 and r["결과"]["달리_볼_때"]["가산세"] == 0 and r["결과"]["달리_볼_때"]["적용 제외 전 금액"] == 66_000
    assert "적용 제외·중복 배제 전 금액으로는 종전 규정으로 보면" in str(r["주의"])


def test_pre2020_accrual_gets_no_straddle_reading():
    """2020.1.1. 전 성립분은 종전 규정(끝날 포함)으로만 계산 — 걸친 경우의 두 방식 표시 대상이 아니다."""
    a = {"unpaid_tax": 10 * M, "due": "2020-01-10", "until": "2026-07-10", "accrued_on": "2019-12-31"}
    w = call_raw("withholding_late_payment_penalty", a)
    assert "달리_볼_때" not in w["결과"] and "적용례 원문 미확인" not in str(w.get("주의"))
