"""지방세 부과 제척기간·경정청구 기한·환급가산금의 MCP 입력과 도구 목록."""

import re
from datetime import date
from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictBool, StrictInt

from ..engine import calc_local_procedure as _proc
from ..engine import calc_refund_interest as _interest
from . import Tool


def _calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("YYYY-MM-DD 형식의 날짜를 입력하세요.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]
_READ_ONLY = {"annotations": ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                             idempotent_hint=True, open_world_hint=False)}


class LocalTaxPayment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paid_on: Annotated[CalendarDate, Field(description="납부일(YYYY-MM-DD)")]
    amount: Annotated[StrictInt, Field(gt=0, description="그날 납부한 금액(원)")]


def local_assessment_limitation(
    base_date: Annotated[CalendarDate, Field(description="기준일(YYYY-MM-DD), 2021-01-01 이후. start에 따라 신고기한·납세의무성립일·특별징수세액 납부기한·추징사유 발생일. 기한이 연장됐으면 연장된 기한")],
    start: Annotated[Literal["신고납부", "납세의무성립일", "특별징수", "추징사유발생일"], Field(description="신고납부 = 신고기한 다음 날부터(취득세·지방소득세 등) / 납세의무성립일 = 부과고지 세목(재산세·자동차세 등)은 성립일부터 / 특별징수 = 납부기한 다음 날부터 / 추징사유발생일 = 신고납부 규정이 없는 비과세·감면 추징")] = "신고납부",
    case: Annotated[Literal["일반", "무신고", "부정행위"], Field(description="일반 5년 / 무신고 7년 / 부정행위(사기 등으로 포탈·환급·감면) 10년")] = "일반",
    inherited_gift_or_nominee: Annotated[StrictBool, Field(description="무신고이면서 상속·증여(부담부 증여 포함) 취득, 명의신탁약정 취득, 타인 명의 주식 취득에 따른 과점주주 간주취득이면 true — 10년")] = False,
) -> dict:
    """Local tax assessment limitation period and expiry date (지방세 부과 제척기간).
    언제: 취득세·재산세·지방소득세 같은 지방세를 언제까지 부과할 수 있는지 만료일을 구할 때.
    입력: 기준일과 기산 방식(start), 부과 성격(case)을 넣는다. 부정행위·무신고 해당 여부는 판정하지 않는다. 국세는 assessment_limitation."""
    try:
        return _proc.assessment_limitation(base_date, start, case, inherited_gift_or_nominee)
    except ValueError as exc:
        return {"error": str(exc)}


def local_refund_claim_deadline(
    kind: Annotated[Literal["통상", "결정경정", "후발적"], Field(description="통상 = 법정신고기한이 지난 후 5년 / 결정경정 = 결정·경정이 있음을 안 날(통지받은 날)부터 90일, 5년 이내로 한정 / 후발적 = 사유가 발생한 것을 안 날부터 90일")] = "통상",
    due_date: Annotated[CalendarDate | None, Field(description="법정신고기한(YYYY-MM-DD, 법령상 날짜), 2021-01-01 이후. 특별징수분은 특별징수세액 납부기한. 후발적은 생략 가능")] = None,
    known_on: Annotated[CalendarDate | None, Field(description="결정경정: 결정·경정이 있음을 안 날(통지받은 날) / 후발적: 사유가 발생한 것을 안 날(YYYY-MM-DD)")] = None,
    special_collection: Annotated[StrictBool, Field(description="특별징수로 낸 지방소득세의 경정청구(제50조제6항)이면 true")] = False,
) -> dict:
    """Local tax refund claim deadline: 5-year, 90-day after assessment, 90-day subsequent claim (지방세 경정청구 기한).
    언제: 지방세를 더 냈거나 환급을 덜 받아 경정청구를 언제까지 할 수 있는지 구할 때.
    입력: 청구 종류(kind)와 법정신고기한, 필요한 경우 안 날을 넣는다. 청구 요건·후발적 사유 해당 여부는 판정하지 않는다. 국세는 refund_claim_deadline."""
    try:
        return _proc.refund_claim_deadline(kind, due_date, known_on, special_collection)
    except ValueError as exc:
        return {"error": str(exc)}


def local_tax_refund_interest(
    refund_amount: Annotated[StrictInt, Field(gt=0, description="가산금을 제외한 지방세환급금(원)")],
    payments: Annotated[list[LocalTaxPayment], Field(min_length=1, description="같은 지방세의 납부 내역. 일시납은 한 건, 분할납부·분할고지는 각 건")],
    end_date: Annotated[CalendarDate, Field(description="충당일 또는 지급결정일(YYYY-MM-DD). 환급금을 지방세에 충당하면 지급결정일")],
    appeal_paid_after_40_days: Annotated[StrictBool, Field(description="불복 결정·판결로 환급하면서 확정일부터 40일 이후에 지급하면 true — 기본이자율의 1.5배")] = False,
) -> dict:
    """Local tax refund interest by effective rate period (지방세환급가산금).
    언제: 착오납부·이중납부, 신고·부과의 경정·취소로 지방세를 돌려받을 때 붙는 가산금을 구할 때.
    입력: 환급 원금, 납부일·납부액 목록, 충당일 또는 지급결정일을 넣는다. 마지막 납부부터 원금을 배정해 각 납부일 다음 날부터 계산한다.
    이율표 범위는 2015-03-06~2027-12-31이다(2027년 구간은 대조일 2026-12-24 현재 시행 이율 기준, 결과에 한계 표시). 자동차세 연납 뒤 일할 환급은 vehicle_tax_prepaid_refund를 쓴다. 특별징수 환급, 감면·법령 개정·환급신고·지방소득세 결정 환급(시행령 제43조제1항제3호~제6호)과 고충민원 환급의 가산 제외(제62조제3항) 판정은 범위 밖이다. 국세는 national_tax_refund_interest."""
    try:
        result = _interest.local_tax_refund_interest(
            refund_amount, [(p.paid_on, p.amount) for p in payments], end_date, one_and_half=appeal_paid_after_40_days)
    except ValueError as exc:
        return {"error": str(exc)}
    return {"결과": result, "근거": " / ".join(_interest.LOCAL_BASIS),
            "주의": ["고충민원 처리로 환급하면 경정청구·불복 결정에 따른 경우가 아닌 한 가산하지 않음(제62조제3항) — 판정하지 않음"]}


TOOLS = (
    Tool(
        fn=local_assessment_limitation, group="local_tax",
        ko="지방세 부과 제척기간 — 일반 5년·무신고 7년·부정행위 10년, 상속·증여 등 무신고 10년, 기산일과 만료일",
        en="Local tax assessment limitation period (5, 7 or 10 years) with start date and expiry date",
        sample={"base_date": "2021-06-01", "start": "납세의무성립일", "case": "일반"},
        options=_READ_ONLY,
    ),
    Tool(
        fn=local_refund_claim_deadline, group="local_tax",
        ko="지방세 경정청구 기한 — 통상 5년, 결정·경정을 안 날부터 90일, 후발적 사유 90일",
        en="Local tax refund claim deadline: 5 years, 90 days after assessment notice, 90-day subsequent claim",
        sample={"kind": "통상", "due_date": "2022-05-31"},
        options=_READ_ONLY,
    ),
    Tool(
        fn=local_tax_refund_interest, group="local_tax",
        ko="지방세환급가산금 — 착오·이중납부, 경정·취소 환급의 납부일 다음 날부터 이율 구간별 계산, 불복 환급 지연 시 1.5배",
        en="Local tax refund interest by rate period from the day after payment, with 1.5x rate for late refunds after appeal",
        sample={"refund_amount": 3650000, "end_date": "2025-03-21",
                "payments": [{"paid_on": "2024-03-21", "amount": 3650000}]},
        options=_READ_ONLY,
    ),
)
