"""자동차세 연납 뒤 이전·말소 환급액과 환급가산금의 MCP 입력."""

import re
from datetime import date
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import BeforeValidator, Field, SkipValidation, StrictInt

from ..engine.calc_vehicle_prepaid_refund import vehicle_prepaid_refund
from . import Tool


def _calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("YYYY-MM-DD 형식의 날짜를 입력하세요.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]


def vehicle_tax_prepaid_refund(
    year: Annotated[StrictInt | None, Field(description="확정된 과세기간의 적용연도")] = None,
    period_start: Annotated[CalendarDate | None, Field(description="과세기간 첫날(YYYY-MM-DD)")] = None,
    period_end: Annotated[CalendarDate | None, Field(description="과세기간 끝날(YYYY-MM-DD)")] = None,
    owned_start: Annotated[CalendarDate | None, Field(description="이 소유자의 귀속 첫날(YYYY-MM-DD)")] = None,
    owned_end: Annotated[CalendarDate | None, Field(description="이 소유자의 귀속 끝날(YYYY-MM-DD)")] = None,
    period_tax: Annotated[StrictInt | None, Field(description="과세기간 전체의 기준 본세(원)")] = None,
    paid_tax: Annotated[StrictInt | None, Field(description="한꺼번에 낸 연세액 중 이 과세기간의 기납부 본세(원)")] = None,
    truncate_unit: Annotated[SkipValidation[int] | None, Field(description="확정된 부과액 버림 단위(1원 또는 10원)")] = None,
    confirmed_basis: Annotated[str | None, Field(description="과세기간·귀속일·본세·버림 단위를 확인한 조문 근거")] = None,
    paid_on: Annotated[CalendarDate | None, Field(description="연세액 납부일(YYYY-MM-DD)")] = None,
    event_date: Annotated[CalendarDate | None, Field(description="소유권이전등록일·양도일 또는 사용을 폐지한 날(YYYY-MM-DD)")] = None,
    end_date: Annotated[CalendarDate | None, Field(description="충당일 또는 지급결정(예정)일(YYYY-MM-DD)")] = None,
) -> dict:
    """Refund of prepaid annual vehicle tax after transfer or deregistration, with refund interest (자동차세 연납 환급가산금).
    언제: 자동차세 연세액을 한꺼번에 낸 뒤 차를 팔거나 폐차해 돌려받는 일할 환급액과 가산금을 구할 때.
    입력: vehicle_tax_proration과 같은 확정 입력에 납부일, 이전등록일(양도일·사용폐지일), 지급결정일을 더한다. 미확인 값은 생략한다.
    가산금은 이전등록일 등의 다음 날부터, 납부일이 더 늦으면 납부일 다음 날부터 계산한다. 이율표 범위는 2015-03-06~2027-12-31이다(2027년 구간은 한계 표시)."""
    try:
        return vehicle_prepaid_refund(
            paid_on=paid_on, event_date=event_date, end_date=end_date,
            year=year, period_start=period_start, period_end=period_end,
            owned_start=owned_start, owned_end=owned_end, period_tax=period_tax,
            paid_tax=paid_tax, truncate_unit=truncate_unit, confirmed_basis=confirmed_basis,
        )
    except ValueError as exc:
        return {"error": str(exc)}


TOOLS = (
    Tool(
        fn=vehicle_tax_prepaid_refund, group="local_tax",
        ko="자동차세 연납 환급 — 한꺼번에 낸 뒤 이전·말소 때 일할 환급액, 지방세환급가산금, 지급결정일 기준 합계",
        en="Refund of prepaid annual vehicle tax after transfer or deregistration with local tax refund interest",
        sample={
            "year": 2026, "period_start": "2026-01-01", "period_end": "2026-12-31",
            "owned_start": "2026-01-01", "owned_end": "2026-06-30", "period_tax": 365_000,
            "paid_tax": 365_000, "truncate_unit": 10, "confirmed_basis": "예시에서 확정한 귀속기간과 본세 기준",
            "paid_on": "2026-01-31", "event_date": "2026-07-01", "end_date": "2026-07-31",
        },
        options={"annotations": ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False,
        )},
    ),
)
