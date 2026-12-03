"""국세기본법 시행령 제43조의3제1항제1호 환급분의 기본이율 계산."""
from datetime import date, timedelta

from .date_basis import days_overlap
from .inputs import need
from .rounding import pay_amount

_DAY = timedelta(days=1)
# 시행규칙 제19조의3과 제967호·제1044호·제1122호 부칙 제1조·제3조.
# 기간별 기본이율은 연 천분율 정수로 보관한다.
_RATE_PERIODS = (
    (date.min, date(2023, 3, 19), None),
    (date(2023, 3, 20), date(2024, 3, 21), 29),
    (date(2024, 3, 22), date(2025, 3, 20), 35),
    (date(2025, 3, 21), date(2026, 12, 31), 31),
    (date(2027, 1, 1), date.max, None),
)
BASIS = (
    "국세기본법 제52조제1항·제2항",
    "국세기본법 시행령 제43조의3제1항제1호 및 제2항 본문",
    "국세기본법 시행규칙 제19조의3 및 기획재정부령 제967호·제1044호·제1122호 부칙 제1조·제3조",
    "국고금 관리법 제47조제1항",
)
_UNKNOWN = "○○○"


def national_tax_refund_interest(
    refund_amount: int, payments: list[tuple[date, int]], end_date: date
) -> dict:
    need(refund_amount > 0, "refund_amount는 양의 정수 원이어야 합니다.")
    need(all(amount > 0 for _, amount in payments), "납부액은 양의 정수 원이어야 합니다.")
    need(sum(amount for _, amount in payments) >= refund_amount, "납부액 합계가 환급 원금보다 적습니다.")
    need(all(paid_on <= end_date for paid_on, _ in payments), "납부일은 계산 종료일 이하여야 합니다.")

    remaining = refund_amount
    weighted_sum = 0
    unknown_rate = False
    allocations = []
    for paid_on, paid_amount in sorted(payments, key=lambda payment: payment[0], reverse=True):
        principal = min(remaining, paid_amount)
        # 같은 날 종료되면 기산일부터 종료일까지의 일수는 0이다.
        start = paid_on + _DAY if paid_on < date.max else None
        segments = []
        if start is not None:
            for period_start, period_end, rate in _RATE_PERIODS:
                days = days_overlap(start, end_date, period_start, period_end)
                if not days:
                    continue
                segments.append({
                    "시작일": max(start, period_start).isoformat(),
                    "종료일": min(end_date, period_end).isoformat(),
                    "일수": days,
                    "연이율": rate / 1000 if rate is not None else _UNKNOWN,
                })
                if rate is None:
                    unknown_rate = True
                else:
                    weighted_sum += principal * rate * days
        allocations.append({
            "납부일": paid_on.isoformat(),
            "환급원금": principal,
            "기산일": start.isoformat() if start is not None else _UNKNOWN,
            "구간": segments,
        })
        remaining -= principal
        if not remaining:
            break

    result = {
        "환급원금": refund_amount,
        "계산종료일": end_date.isoformat(),
        "국세환급가산금": _UNKNOWN if unknown_rate else pay_amount(weighted_sum // (365 * 1000)),
        "납부별내역": allocations,
        "산식": "구간별 환급원금 × 연이율 × 일수 ÷ 365를 합산한 뒤 10원 미만 버림",
    }
    if unknown_rate:
        result["확인 필요"] = "○○○는 이율 적용표 범위(2023-03-20~2026-12-31) 밖의 구간입니다."
    return result
