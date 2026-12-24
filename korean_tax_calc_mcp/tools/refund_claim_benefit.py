"""경정청구 실익 한 장 — 기한, 환급 본세, 환급가산금, 뒤따르는 지방소득세 환급의 MCP 입력."""

import re
from datetime import date
from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictInt

from ..engine import calc_refund_claim_benefit as _benefit
from . import Tool


def _calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("YYYY-MM-DD 형식의 날짜를 입력하세요.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]


class ClaimPayment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paid_on: Annotated[CalendarDate, Field(description="납부일(YYYY-MM-DD). 중간예납·원천징수로 낸 세액은 법정신고기한 만료일")]
    amount: Annotated[StrictInt, Field(gt=0, description="그날 납부한 금액(원)")]


def _pairs(payments: list[ClaimPayment] | None) -> list[tuple[date, int]] | None:
    return [(p.paid_on, p.amount) for p in payments] if payments else None


def refund_claim_benefit(
    tax: Annotated[Literal["소득세", "법인세", "부가가치세"], Field(description="경정청구하는 국세 세목")],
    refund_amount: Annotated[StrictInt, Field(gt=0, description="경정으로 줄어드는 본세 = 돌려받을 국세(원)")],
    payments: Annotated[list[ClaimPayment], Field(min_length=1, description="당초 신고분의 납부 내역. 분할납부는 각 건")],
    due_date: Annotated[CalendarDate, Field(description="국세 법정신고기한(YYYY-MM-DD, 법령상 날짜)")],
    claim_date: Annotated[CalendarDate, Field(description="경정청구일 또는 청구할 예정일(YYYY-MM-DD)")],
    end_date: Annotated[CalendarDate, Field(description="예상 지급결정일 또는 충당일(YYYY-MM-DD), 2022-01-01 이후")],
    kind: Annotated[Literal["통상", "후발적"], Field(description="통상 = 법정신고기한이 지난 후 5년 / 후발적 = 사유가 발생한 것을 안 날부터 3개월(지방세는 90일)")] = "통상",
    event_date: Annotated[CalendarDate | None, Field(description="후발적: 사유가 발생한 것을 안 날(YYYY-MM-DD)")] = None,
    local_refund_amount: Annotated[StrictInt | None, Field(gt=0, description="함께 줄어드는 지방소득세(원). 소득세·법인세만. 생략하면 지방소득세는 계산하지 않음")] = None,
    local_payments: Annotated[list[ClaimPayment] | None, Field(description="지방소득세 납부 내역")] = None,
    local_due_date: Annotated[CalendarDate | None, Field(description="지방소득세 법정신고기한(YYYY-MM-DD), 2021-01-01 이후")] = None,
    local_end_date: Annotated[CalendarDate | None, Field(description="지방소득세 예상 지급결정일. 생략하면 end_date")] = None,
) -> dict:
    """Refund claim benefit in one sheet: deadline check, tax refund, refund interest, linked local income tax (경정청구 실익).
    언제: 경정청구를 하면 언제까지 가능하고 본세·환급가산금·지방소득세까지 모두 얼마를 돌려받는지 한 번에 볼 때.
    입력: 세목, 줄어드는 본세, 납부 내역, 법정신고기한, 청구일, 예상 지급결정일. 지방소득세는 감소액·납부 내역·신고기한을 넣으면 함께 계산한다.
    기한이 지났으면 청구 불가와 까닭을 낸다. 이율표 범위는 2015-03-06~2027-12-31이며(2027년 구간은 한계 표시) 그 밖의 구간은 ○○○로 둔다. 청구 요건은 판정하지 않는다."""
    try:
        return _benefit.refund_claim_benefit(
            tax, refund_amount, _pairs(payments), due_date, claim_date, end_date, kind, event_date,
            local_refund_amount, _pairs(local_payments), local_due_date, local_end_date)
    except ValueError as exc:
        return {"error": str(exc)}


TOOLS = (
    Tool(
        fn=refund_claim_benefit, group="vat",
        ko="경정청구 실익 한 장 — 청구 기한 판정, 환급 본세, 국세환급가산금, 뒤따르는 지방소득세 환급과 가산금 합계",
        en="Refund claim benefit sheet: deadline check, refund of tax, refund interest and linked local income tax refund",
        sample={"tax": "소득세", "refund_amount": 3650000, "due_date": "2024-05-31", "claim_date": "2026-06-01",
                "end_date": "2026-07-31", "payments": [{"paid_on": "2024-05-31", "amount": 5000000}]},
        options={"annotations": ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                                idempotent_hint=True, open_world_hint=False)},
    ),
)
