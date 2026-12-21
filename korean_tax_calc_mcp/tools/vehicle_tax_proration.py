"""조문에서 확인한 귀속기간으로 자동차세 소유분 본세를 정산한다."""

import re
from datetime import date
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import BeforeValidator, Field, SkipValidation, StrictInt

from ..engine.calc_vehicle_tax_proration import prorate_vehicle_tax
from . import Tool


def _calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("YYYY-MM-DD 형식의 날짜를 입력하세요.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]


def vehicle_tax_proration(
    year: Annotated[StrictInt | None, Field(description="확정된 과세기간의 적용연도")] = None,
    period_start: Annotated[CalendarDate | None, Field(description="과세기간 첫날(YYYY-MM-DD)")] = None,
    period_end: Annotated[CalendarDate | None, Field(description="과세기간 끝날(YYYY-MM-DD)")] = None,
    owned_start: Annotated[CalendarDate | None, Field(description="이 소유자의 귀속 첫날(YYYY-MM-DD)")] = None,
    owned_end: Annotated[CalendarDate | None, Field(description="이 소유자의 귀속 끝날(YYYY-MM-DD)")] = None,
    period_tax: Annotated[StrictInt | None, Field(description="과세기간 전체의 기준 본세(원)")] = None,
    paid_tax: Annotated[StrictInt | None, Field(description="같은 정산 건의 기납부 본세(원). 미납이면 0")] = None,
    truncate_unit: Annotated[SkipValidation[int] | None, Field(description="확정된 부과액 버림 단위(1원 또는 10원)")] = None,
    confirmed_basis: Annotated[str | None, Field(description="조문에서 기간·귀속일·금액·버림 기준을 확인한 근거")] = None,
) -> dict:
    """Prorate vehicle ownership tax and calculate the amount due or refundable (자동차세 일할 계산).
    언제: 신규·이전·말소 때 한 소유자의 귀속기간에 대한 자동차세 본세를 정산할 때 사용합니다.
    입력: 조문에서 확인한 과세기간과 귀속기간의 첫날·끝날, 기간 전체 본세, 기납부 본세, 버림 단위와 근거입니다.
    첫날과 끝날을 모두 포함합니다. 이전은 양도인과 양수인을 따로 호출하세요.
    확인하지 못한 입력은 생략하세요. 필요한 항목이 있으면 미확인으로, 계산되면 부과액·추가납부액·환급액을 반환합니다.
    """
    try:
        return prorate_vehicle_tax(
            year=year, period_start=period_start, period_end=period_end,
            owned_start=owned_start, owned_end=owned_end, period_tax=period_tax,
            paid_tax=paid_tax, truncate_unit=truncate_unit, confirmed_basis=confirmed_basis,
        )
    except ValueError as exc:
        return {"error": str(exc)}


TOOLS = (
    Tool(
        fn=vehicle_tax_proration, group="local_tax",
        ko="자동차세 일할 계산 — 신규·이전·말소 때 확인된 귀속기간과 기납부 본세로 부과액·추가납부액·환급액 정산",
        en="Prorated vehicle ownership tax, additional payment and refund for confirmed dates and principal paid",
        sample={
            "year": 2026, "period_start": "2026-01-01", "period_end": "2026-12-31",
            "owned_start": "2026-12-30", "owned_end": "2026-12-31", "period_tax": 100_000,
            "paid_tax": 0, "truncate_unit": 10, "confirmed_basis": "예시에서 확정한 귀속기간과 본세 기준",
        },
        options={"annotations": ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False,
        )},
    ),
)
