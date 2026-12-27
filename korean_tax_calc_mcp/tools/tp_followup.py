"""국제거래 정상가격 조정 뒤 처리의 MCP 입력."""

from typing import Annotated, Literal

from pydantic import Field, StrictInt

from ..engine import errors
from ..engine import calc_tp_followup as _t
from . import Tool
from ._common import CalendarDate, _READ_ONLY


def tp_adjustment_followup(
    adjustment: Annotated[StrictInt, Field(gt=0, description="정상가격 조정으로 내국법인의 익금에 산입된 금액(원)")],
    basis: Annotated[Literal["신고", "결정·경정"], Field(description="내국법인이 신고한 조정(신고)인지, 과세당국이 결정·경정한 조정인지")],
    start_date: Annotated[CalendarDate, Field(description="신고: 과세표준 및 세액을 신고한 날. 결정·경정: 임시유보 처분 통지서를 받은 날 — 임시유보를 하지 않는 경우(exclusion)는 결정·경정한 날(YYYY-MM-DD). 2021-01-01~2027-12-31")],
    counterparty: Annotated[Literal["출자한 법인", "주주", "그 밖"], Field(description="거래 상대방 국외특수관계인 — 내국법인이 출자한 법인(자회사), 내국법인의 주주(모회사), 그 밖")],
    returned: Annotated[StrictInt, Field(ge=0, description="국외특수관계인이 반환이자를 더해 기한 안에 반환하는 금액(원). 없으면 0")] = 0,
    fiscal_year_end: Annotated[CalendarDate | None, Field(description="반환이자용: 거래일이 속하는 사업연도 종료일")] = None,
    return_date: Annotated[CalendarDate | None, Field(description="이전소득금액 반환일 — 반환이자 계산에 쓰고, 반환 확인서 제출기한보다 늦으면 오류")] = None,
    interest_rate: Annotated[float | None, Field(ge=0, lt=1, description="반환이자용: 재정경제부령으로 정하는 이자율(연, 소수) — 조문 MCP에서 시행규칙 확인")] = None,
    exclusion: Annotated[Literal["", "처분 요청서 제출", "폐업", "부과제척기간 4개월 내 만료", "신고 때 바로 처분 선택"], Field(description="임시유보 처분 적용 배제 사유(시행령 제25조제1항 — 처음부터 임시유보를 하지 않는 경우만. 임시유보 뒤에 생긴 처분 요청서 제출·폐업(제2항)은 다루지 않음). 없으면 빈 문자열. '부과제척기간 4개월 내 만료'는 assessment_period_end와 함께")] = "",
    map_notice_date: Annotated[CalendarDate | None, Field(description="상호합의절차 결과를 통보받은 날 — map_start_date와 함께 넣음. 90일 이내에 개시됐는데 아직 통보 전이면 기한이 정해지지 않아 오류")] = None,
    map_start_date: Annotated[CalendarDate | None, Field(description="상호합의절차 개시일 — 임시유보 처분 통지서를 받은 날부터 90일 이내면 확인서 기한을 결과 통보일부터 셈")] = None,
    assessment_period_end: Annotated[CalendarDate | None, Field(description="부과제척기간 만료일 — exclusion='부과제척기간 4개월 내 만료'일 때 결정·경정한 날부터 4개월 이내인지 확인(만료일 자체는 제척기간 도구·조문 MCP에서 확인)")] = None,
    transfer_notice_date: Annotated[CalendarDate | None, Field(description="과세당국이 결정·경정하면서 임시유보를 하지 않는 경우: 이전소득금액통지서를 받은 날 — 그 날부터 90일 안에 반환 확인서를 내면 처분이 없었던 것으로 봄")] = None,
    correlative_notice_date: Annotated[CalendarDate | None, Field(description="체약상대국 과세조정에 대한 상호합의 종결 통보를 받은 날(대응조정 신청기한 계산, 선택)")] = None,
) -> dict:
    """What follows a Korean transfer-pricing adjustment: provisional reserve, the 90-day repatriation certificate, repatriation interest, deemed dividend or capital contribution (이전가격 조정 뒤 처리).
    언제: 정상가격 조정으로 익금산입한 뒤 임시유보, 이전소득금액 반환 확인서 기한, 반환이자, 반환되지 않은 금액의 소득처분(배당·출자의 증가), 대응조정 신청기한이 필요할 때.
    입력: 익금산입액 → adjustment, 신고/결정·경정 → basis, 기준일 → start_date, 상대방 → counterparty, 반환 금액 → returned.
    결과: 임시유보 금액, 반환 확인서 제출기한(90일, 휴일이면 다음 날), 내지 않은 금액의 처분, 과세당국 통지 기한(15일), 반환이자, 임시유보 배제 때의 바로 처분.
    예: 10억원 경정, 2026-03-10 통지서 수령, 상대방 주주 → 확인서 기한 2026-06-08, 반환 4억원이면 나머지 6억원은 배당. 자회사면 출자의 증가.
    정상가격 계산은 arm_length_range 등 이전가격 도구, 경정청구 기한은 refund_claim_deadline, 배당의 원천징수는 withholding 도구. 국외특수관계인 해당 여부는 조문 MCP(korean-tax-mcp)."""
    try:
        r = _t.tp_adjustment_followup(adjustment, basis, start_date, counterparty, returned, fiscal_year_end, return_date, interest_rate, exclusion, map_notice_date, map_start_date, assessment_period_end, transfer_notice_date)
        if correlative_notice_date is not None:
            r["결과"]["대응조정 수정신고·경정청구"] = _t.correlative_adjustment_due(correlative_notice_date)
        return r
    except ValueError as exc:
        return errors.error(str(exc), kind=errors.exception_kind(exc))


TOOLS = (
    Tool(
        fn=tp_adjustment_followup, group="international",
        ko="이전가격 조정 뒤 처리 — 임시유보, 반환 확인서 기한(90일), 반환이자, 미반환 금액의 배당·출자의 증가, 대응조정 신청기한",
        en="After a transfer-pricing adjustment: provisional reserve, repatriation certificate deadline, interest, deemed dividend or contribution",
        sample={"adjustment": 1_000_000_000, "basis": "결정·경정", "start_date": "2026-03-10", "counterparty": "주주"},
        options=_READ_ONLY,
    ),
)
