"""부가가치세 과세기간·신고기한 도구의 MCP 입력."""

from typing import Annotated, Literal

from pydantic import Field

from ..engine import errors
from ..engine import vat_period as _vp
from . import Tool
from ._common import CalendarDate, _READ_ONLY


def vat_period_due(
    on: Annotated[CalendarDate, Field(description="기준이 되는 날(YYYY-MM-DD) — 공급시기처럼 어느 과세기간에 드는지 알고 싶은 날. 2016-01-01~2027-12-31")],
    business: Annotated[Literal["일반", "간이"], Field(description="일반과세자(과세기간 1기·2기) 또는 간이과세자(과세기간 1년)")] = "일반",
    opened_on: Annotated[CalendarDate | None, Field(description="사업 개시일(선택, 신규 사업자) — 사업 개시일 전에 사업자등록을 신청했으면 그 신청일")] = None,
    closed_on: Annotated[CalendarDate | None, Field(description="폐업일(선택) — 과세기간이 폐업일에 끝나고 신고기한이 폐업일이 속한 달의 다음 달 25일이 됨")] = None,
    change: Annotated[Literal["", "일반→간이", "간이→일반", "간이포기"], Field(description="on이 속한 해에 과세유형이 바뀌었으면(선택) — 일반→간이: 7.1.~12.31.이 간이과세자 과세기간 / 간이→일반: 1.1.~6.30.이 간이과세자 과세기간(부가가치세법 제5조제4항) / 간이포기: 포기 신고일이 속하는 달의 마지막 날까지 간이, 다음 달 1일부터 일반(제5조제5항). 넣으면 business는 쓰지 않고 on이 어느 쪽 기간인지로 정함")] = "",
    waiver_filed_on: Annotated[CalendarDate | None, Field(description="간이과세 포기 신고일(change='간이포기'일 때, on과 같은 해)")] = None,
) -> dict:
    """VAT taxable period, preliminary/final return periods, due dates and accrual dates for a given day (부가가치세 과세기간·신고기한).
    언제: 어느 날의 거래가 몇 기 예정·확정 신고에 들어가는지, 그 신고기한(토·일·공휴일·대체공휴일·노동절이면 다음 날)과 납세의무 성립일이 언제인지, 신규·폐업 사업자, 과세유형 전환·간이과세 포기가 있는 해의 과세기간이 필요할 때.
    입력: 날짜 → on, 사업자 구분 → business, 신규면 opened_on(사업 개시일 전에 사업자등록을 신청했으면 그 신청일), 폐업이면 closed_on, 유형 전환·간이과세 포기 해면 change(포기는 waiver_filed_on도).
    결과: 과세기간, 예정신고기간(간이과세자는 예정부과기간)과 기한, 확정신고 대상 기간·기한·성립일, 이월 전 날짜, 판단(신규·폐업·예정고지).
    예: 2026-05-20, 일반 → 2026년 제1기, 확정신고 대상 4.1.~6.30., 기한 2026-07-27(7.25.이 토요일), 성립일 2026-06-30. 2026-05-20 폐업 → 과세기간 1.1.~5.20., 기한 2026-06-25.
    공급시기 자체는 vat_supply_timing, 경정청구 기한은 refund_claim_deadline, 부과제척기간은 assessment_limitation. 유형이 바뀌는 요건(간이과세 적용·포기)은 조문 MCP에서 확인한다."""
    try:
        return _vp.vat_period(on, business, opened_on, closed_on, change, waiver_filed_on)
    except ValueError as exc:
        return errors.error(str(exc), kind=errors.exception_kind(exc))


TOOLS = (
    Tool(
        fn=vat_period_due, group="vat",
        ko="부가가치세 과세기간·신고기한 — 예정·확정 신고 기간과 기한(휴일 이월), 성립일, 신규·폐업 사업자의 과세기간",
        en="VAT taxable period, preliminary and final return due dates, accrual dates; first period and closure",
        sample={"on": "2026-05-20", "business": "일반"},
        options=_READ_ONLY,
    ),
)
