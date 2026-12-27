"""혼성금융상품 지급이자 손금불산입·익금산입 금액의 MCP 입력."""

from typing import Annotated

from pydantic import Field, StrictBool, StrictInt

from ..engine import errors
from ..engine import calc_hybrid_interest as _h
from . import Tool
from ._common import CalendarDate, _READ_ONLY


def hybrid_instrument_interest(
    paid_on: Annotated[CalendarDate, Field(description="이자등을 지급한 날(YYYY-MM-DD), 2018-01-01~2027-12-31 — 2021.1.1. 전 지급분은 종전 제15조의3(법률 제17651호 부칙 제24조), 2018.1.1. 이후 개시 사업연도분만(법률 제15221호 부칙 제2조)")],
    fiscal_start: Annotated[CalendarDate, Field(description="이자를 지급한 내국법인 사업연도의 개시일")],
    fiscal_end: Annotated[CalendarDate, Field(description="이자를 지급한(손금에 산입한) 사업연도의 종료일")],
    interest_paid: Annotated[StrictInt, Field(gt=0, description="혼성금융상품 거래로 국외특수관계인에게 지급한 이자등(원)")],
    dividend_untaxed: Annotated[StrictInt, Field(ge=0, description="상대방이 배당소득으로 받은 금액 중 상대국 과세소득에 포함되지 않은 금액(원) — 조문 MCP·상대국 자료로 확인한 값")],
    dividend_received: Annotated[StrictInt | None, Field(gt=0, description="상대방이 내국법인에게서 받은 배당소득 금액(원). 없으면 interest_paid와 같다고 봄")] = None,
    period_end: Annotated[CalendarDate | None, Field(description="적정기간 종료일 — 지급한 사업연도 종료일부터 12개월 이내에 개시하는 상대방 사업연도의 종료일(시행령 제58조)")] = None,
    inclusion_fy_end: Annotated[CalendarDate | None, Field(description="적정기간 종료일이 속하는 내국법인 사업연도의 종료일 — 이자 상당액 기간의 끝")] = None,
    already_deducted: Annotated[StrictBool, Field(description="2021.1.1. 전 지급분: 손금에 넣었다가 뒤에 해당하는 것을 안 경우(구 제15조의3제3항 — 익금산입·이자상당액). 아니면 지급 사업연도 손금불산입")] = False,
    tax_difference: Annotated[StrictInt | None, Field(ge=0, description="이자 상당액용: 지급 사업연도에 이 금액을 손금에 넣지 않았다면 생겼을 법인세액의 차액(원)")] = None,
    payment_date: Annotated[CalendarDate | None, Field(description="이자 상당액 납부일. 없으면 익금산입 사업연도의 법인세 신고기한으로 봄 — 2022.2.15. 이후 납부면 그날 전후로 율을 나눔")] = None,
) -> dict:
    """Korean anti-hybrid rule on interest paid to a foreign related party: disallowed or added-back amount and the interest charge (혼성금융상품 지급이자).
    언제: 국외특수관계인과의 혼성금융상품(우리는 부채·이자, 상대국은 자본·배당) 이자가 상대국에서 과세되지 않아 손금불산입·익금산입 금액과 이자 상당액이 필요할 때.
    입력: 지급일 → paid_on, 지급 사업연도 → fiscal_start·fiscal_end, 이자 → interest_paid, 상대국 미과세 금액 → dividend_untaxed, 적정기간 종료일 → period_end, 그날이 속하는 사업연도 종료일 → inclusion_fy_end, 법인세액 차액 → tax_difference.
    결과: 적용 조문(2021.1.1. 전 지급분 종전 제15조의3 손금불산입 / 2021.1.1. 이후 개시 사업연도 제25조 익금산입), 금액(이자 × 미과세 비율, 10% 기준), 이자 상당액(1일 10만분의 25 → 2022.2.15.부터 10만분의 22).
    예: 2022년 이자 10억원, 상대국 전액 미과세, 적정기간 종료일 2023-12-31, 법인세액 차액 2억원 → 2023 사업연도 익금산입 10억원, 이자 상당액 2억원 × 365일(2023.1.1.~12.31.) × 22/100,000 = 1,606만원.
    혼성금융상품·국외특수관계인 해당 여부는 조문 MCP(korean-tax-mcp). 과다이자·과소자본과의 적용 순서는 excess_interest_limits."""
    try:
        return _h.hybrid_instrument_interest(paid_on, fiscal_start, fiscal_end, interest_paid, dividend_untaxed, dividend_received,
                                            period_end, inclusion_fy_end, already_deducted, tax_difference, payment_date)
    except ValueError as exc:
        return errors.error(str(exc), kind=errors.exception_kind(exc))


TOOLS = (
    Tool(
        fn=hybrid_instrument_interest, group="international",
        ko="혼성금융상품 지급이자 — 상대국 미과세 금액의 손금불산입(2021.1.1. 전 지급분)·익금산입(제25조)과 이자 상당액",
        en="Anti-hybrid interest: disallowed or added-back amount for interest untaxed abroad, and the daily interest charge",
        sample={"paid_on": "2022-06-30", "fiscal_start": "2022-01-01", "fiscal_end": "2022-12-31", "interest_paid": 1_000_000_000, "dividend_untaxed": 1_000_000_000,
                "period_end": "2023-12-31", "inclusion_fy_end": "2023-12-31", "tax_difference": 200_000_000},
        options=_READ_ONLY,
    ),
)
