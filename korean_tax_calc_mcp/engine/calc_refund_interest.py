"""국세기본법 시행령 제43조의3제1항제1호 환급분의 기본이율 계산."""
from datetime import date, timedelta

from .date_basis import days_overlap
from .inputs import need
from .rounding import LOCAL_ROUNDING_BASIS, pay_amount
from . import verified2027 as V27

_DAY = timedelta(days=1)
# 시행규칙 제19조의3과 제967호·제1044호·제1122호 부칙 제1조·제3조.
# 기간별 기본이율은 연 천분율 정수로 보관한다.
_RATE_PERIODS = (
    (date.min, date(2023, 3, 19), None),
    (date(2023, 3, 20), date(2024, 3, 21), 29),
    (date(2024, 3, 22), date(2025, 3, 20), 35),
    (date(2025, 3, 21), V27.YEAR_2027_END, 31),
    (date(2028, 1, 1), date.max, None),
)
# 2027년 구간: 이율은 시행규칙이 정하고 연도별 값이 아니라 개정될 때까지 그대로 적용된다.
# 대조일 현재 시행규칙 제19조의3(연 1천분의 31)에 공포된 시행 예정 개정이 없어 2027.12.31.까지 같은 이율로 계산하고,
# 2027.1.1. 이후 일수가 들어가면 결과에 한계를 붙인다(그동안 이율 개정 시행일: 2023.3.20.·2024.3.22.·2025.3.21.).
_RATE_TABLE_RANGE = "2023-03-20~2027-12-31"
_RATE_2027_NOTE = (
    "2027.1.1. 이후 기간은 대조일 현재 시행 중인 이율(연 1천분의 31)로 계산함 — "
    + "; ".join([V27.same("국세기본법", "제52조"), V27.no_pending("국세기본법 시행령", "제43조의3"),
                 V27.no_pending("국세기본법 시행규칙", "제19조의3")]) + ". 이율은 시행규칙 개정 시행일부터 달라지므로 "
    + V27.LIMIT
)


_LOCAL_2027_NOTE = "지방세환급가산금은 같은 이율을 그대로 씀 — " + "; ".join([
    V27.no_pending("지방세기본법", "제62조"), V27.no_pending("지방세기본법 시행령", "제43조")])


def _note_2027(result: dict, allocations: list, *, local: bool = False) -> None:
    """2027.1.1. 이후 일수가 들어간 계산이면 한계를 붙인다."""
    for allocation in allocations:
        for segment in allocation["구간"]:
            if segment["종료일"] >= V27.YEAR_2027_START.isoformat() and segment["연이율"] != _UNKNOWN:
                result["한계"] = [_RATE_2027_NOTE] + ([_LOCAL_2027_NOTE] if local else [])
                return
BASIS = (
    "국세기본법 제52조제1항·제2항",
    "국세기본법 시행령 제43조의3제1항제1호 및 제2항 본문",
    "국세기본법 시행규칙 제19조의3 및 기획재정부령 제967호·제1044호·제1122호 부칙 제1조·제3조",
    "국고금 관리법 제47조제1항",
)
_UNKNOWN = "○○○"


def _accrue(refund_amount: int, payments: list[tuple[date, int]], end_date: date):
    """마지막 납부부터 환급 원금을 배정해 (원금×천분율×일수 합, 이율 미확인 여부, 납부별 내역)을 돌려준다."""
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
    return weighted_sum, unknown_rate, allocations


def national_tax_refund_interest(
    refund_amount: int, payments: list[tuple[date, int]], end_date: date
) -> dict:
    weighted_sum, unknown_rate, allocations = _accrue(refund_amount, payments, end_date)

    result = {
        "환급원금": refund_amount,
        "계산종료일": end_date.isoformat(),
        "국세환급가산금": _UNKNOWN if unknown_rate else pay_amount(weighted_sum // (365 * 1000)),
        "납부별내역": allocations,
        "산식": "구간별 환급원금 × 연이율 × 일수 ÷ 365를 합산한 뒤 10원 미만 버림",
    }
    if unknown_rate:
        result["확인 필요"] = f"○○○는 이율 적용표 범위({_RATE_TABLE_RANGE}) 밖의 구간입니다."
    _note_2027(result, allocations)
    return result


# 지방세기본법 시행령 제43조제2항: 이율은 국세기본법 시행령 제43조의3제2항 본문의 기본이자율을 그대로 쓴다.
LOCAL_BASIS = (
    "지방세기본법 제62조제1항",
    "지방세기본법 시행령 제43조제1항제1호·제2항",
    "국세기본법 시행령 제43조의3제2항 본문, 시행규칙 제19조의3",
    LOCAL_ROUNDING_BASIS,
)


def local_tax_refund_interest(
    refund_amount: int, payments: list[tuple[date, int]], end_date: date, *, one_and_half: bool = False
) -> dict:
    """지방세환급가산금 — 착오납부·이중납부·경정·취소 환급(시행령 제43조제1항제1호)의 납부일 다음 날부터 계산.

    one_and_half: 불복 결정·판결로 환급하면서 확정일부터 40일 이후에 지급하는 경우(제2항 단서, 기본이자율의 1.5배).
    """
    weighted_sum, unknown_rate, allocations = _accrue(refund_amount, payments, end_date)
    if one_and_half:
        weighted_sum = weighted_sum * 3
        divisor = 365 * 1000 * 2
    else:
        divisor = 365 * 1000
    amount = weighted_sum // divisor
    result = {
        "환급원금": refund_amount,
        "계산종료일": end_date.isoformat(),
        "적용이율": "기본이자율의 1.5배(시행령 제43조제2항 단서)" if one_and_half else "기본이자율",
        "지방세환급가산금": _UNKNOWN if unknown_rate else amount,
        "지방세환급가산금(10원 미만 버림)": _UNKNOWN if unknown_rate else pay_amount(amount),
        "납부별내역": allocations,
        "산식": "구간별 환급원금 × 연이율 × 일수 ÷ 365를 합산(1.5배 적용 시 합계 × 1.5)한 뒤 원 미만 버림",
    }
    if unknown_rate:
        result["확인 필요"] = f"○○○는 이율 적용표 범위({_RATE_TABLE_RANGE}) 밖의 구간입니다."
    _note_2027(result, allocations, local=True)
    return result
