"""확정된 한 과세기간의 소유분 자동차세 본세를 소유자 한 명에 대해 정산한다."""

from typing import TYPE_CHECKING
from datetime import date

from .inputs import need


def prorate_vehicle_tax(
    *,
    year: int | None = None,
    period_start: date | None = None,
    period_end: date | None = None,
    owned_start: date | None = None,
    owned_end: date | None = None,
    period_tax: int | None = None,
    paid_tax: int | None = None,
    truncate_unit: int | None = None,
    confirmed_basis: str | None = None,
) -> dict:
    """기간·귀속일·안분 기준세액·끝수 처리가 확인된 경우에만 호출한다.

    period_tax는 과세기간 전체에 대응하는 하나의 본세 기준액(원),
    paid_tax는 같은 정산 건의 실제 기납부 본세(미납이면 0)다.
    owned_start/end는 이 기간 안에서 해당 소유자에게 귀속된 첫날/끝날이다.
    신규·이전·말소 등록일을 그대로 넣거나 계산기에서 귀속일을 추정하지 않는다.
    truncate_unit은 부과액에서 버릴 끝수의 단위(1원 또는 10원)다.
    confirmed_basis에는 조문 측 확인 근거를 전달한다. 미확정 항목은 생략한다.
    """
    basis = confirmed_basis.strip() if isinstance(confirmed_basis, str) else ""
    required = {
        "year": year, "period_start": period_start, "period_end": period_end,
        "owned_start": owned_start, "owned_end": owned_end, "period_tax": period_tax,
        "paid_tax": paid_tax, "truncate_unit": truncate_unit,
        "confirmed_basis": basis if basis and basis != "미확인" else None,
    }
    missing = [name for name, value in required.items() if value is None]
    if missing:
        return {"상태": "미확인", "필요_입력": missing}
    # missing이 비었으므로 아래 값은 모두 None이 아님
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert period_start is not None and period_end is not None and owned_start is not None and owned_end is not None
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert period_tax is not None and paid_tax is not None

    need(type(year) is int, "year는 확정된 적용연도(정수)여야 합니다.")
    need(all(type(day) is date for day in (period_start, period_end, owned_start, owned_end)),
         "과세기간과 귀속일은 날짜(date)로 입력하세요.")
    need(period_start.year == year == period_end.year,
         "과세기간은 하나의 적용연도 안에 있어야 합니다.")
    need(period_start <= owned_start <= owned_end <= period_end,
         "귀속 첫날과 끝날은 순서대로 과세기간 안에 있어야 합니다.")
    need(type(period_tax) is int and period_tax >= 0, "period_tax는 0원 이상의 정수여야 합니다.")
    need(type(paid_tax) is int and paid_tax >= 0, "paid_tax는 0원 이상의 정수여야 합니다.")
    if type(truncate_unit) is not int or truncate_unit not in (1, 10):
        return {"상태": "미확인", "필요_입력": ["truncate_unit"],
                "안내": "확정된 1원 또는 10원 단위 버림만 계산할 수 있습니다."}

    period_days = (period_end - period_start).days + 1
    owned_days = (owned_end - owned_start).days + 1
    assessed = period_tax * owned_days // (period_days * truncate_unit) * truncate_unit
    balance = assessed - paid_tax
    return {
        "상태": "계산",
        "근거": basis,
        "결과": {
            "적용연도": year,
            "과세기간_시작일": period_start.isoformat(), "과세기간_종료일": period_end.isoformat(),
            "귀속_시작일": owned_start.isoformat(), "귀속_종료일": owned_end.isoformat(),
            "과세기간_일수": period_days, "귀속_일수": owned_days,
            "기간_기준세액": period_tax, "버림_단위": truncate_unit,
            "부과액": assessed, "기납부액": paid_tax,
            "추가납부액": max(balance, 0), "환급액": max(-balance, 0),
        },
    }
