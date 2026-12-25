"""해외 자산 신고·자료 제출 의무 한 장의 MCP 입력."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt

from ..engine import calc_overseas_reporting as _o
from . import Tool
from .tax_accrual import _READ_ONLY, CalendarDate

Won = Annotated[StrictInt, Field(ge=0)]


def overseas_reporting_obligations(
    fiscal_end: Annotated[CalendarDate, Field(description="과세기간·사업연도 종료일(YYYY-MM-DD, 개인은 12-31). 2022-01-01~2027-12-31")],
    account_peak: Annotated[Won, Field(description="그 해 매월 말일 해외금융계좌 잔액 합계 중 가장 큰 금액(원). 없으면 0")] = 0,
    direct_investment: Annotated[StrictBool, Field(description="외국환거래법상 해외직접투자를 했는지(해외현지법인·해외지점 등)")] = False,
    ownership: Annotated[float, Field(ge=0, le=1, description="해외직접투자를 받은 법인의 직접·간접 지분율(소수, 10%는 0.1)")] = 0.0,
    real_estate_acquired: Annotated[Won, Field(description="해외부동산등 취득가액(원)")] = 0,
    real_estate_disposed: Annotated[Won, Field(description="해외부동산등 처분가액(원)")] = 0,
    trust_value: Annotated[Won, Field(description="해외신탁재산 가액(원, 시가). 해외신탁을 설정하지 않았으면 0")] = 0,
    trust_controlled: Annotated[StrictBool, Field(description="위탁자가 해외신탁재산을 실질적으로 통제하는 등 요건을 충족하는지 — 조문 MCP에서 확인")] = False,
    explanation_notice: Annotated[CalendarDate | None, Field(description="출처 소명 요구(통지)를 받은 날(선택) — 소명기한 계산. 소명 요구 대상(지분 10% 이상 해외직접투자 등)이 있을 때만")] = None,
    fiscal_start: Annotated[CalendarDate | None, Field(description="과세기간·사업연도 개시일(선택, 기본은 종료일 1년 전 다음 날) — 해외신탁명세는 2025-01-01 이후 개시분부터")] = None,
    tax_due_date: Annotated[CalendarDate | None, Field(description="관련 세금의 법정신고기한(선택) — 넣으면 역외거래 부과제척기간 만료일을 함께 냄")] = None,
    tax_case: Annotated[Literal["일반", "무신고", "부정행위"], Field(description="제척기간용: 일반(과소신고) / 무신고 / 부정행위")] = "일반",
) -> dict:
    """One sheet of Korean reporting duties for overseas assets: foreign financial accounts, outbound direct investment, overseas real estate and foreign trusts, with due dates and penalties (해외 자산 신고 의무).
    언제: 해외 계좌·현지법인·부동산·신탁을 가진 거주자·내국법인이 어떤 신고·명세서를 언제까지 내야 하고 안 내면 어떻게 되는지 한 번에 볼 때. 역외 세금의 제척기간도 함께.
    입력: 과세기간 종료일 → fiscal_end, 계좌 월말 잔액 최고 → account_peak, 해외직접투자 → direct_investment·ownership, 부동산 → real_estate_acquired·real_estate_disposed, 신탁 → trust_value.
    결과: 자료별 의무(있음/없음)·판단·기한(휴일이면 다음 날)·불이행 때 과태료와 출처 소명, 소명기한(90일), 역외거래 부과제척기간.
    예: 2026년 계좌 최고 6억원 → 2027-06-01~06-30 신고. 12월 결산 해외현지법인·부동산 3억원 취득 → 명세 제출기한 2027-06-30.
    계좌 과태료 금액은 overseas_account_reporting, 현지법인 서식은 overseas_subsidiary_statement, 외국환 신고는 foreign_exchange_reporting. 요건은 조문 MCP(korean-tax-mcp)."""
    try:
        if tax_due_date is None and tax_case != "일반":
            raise ValueError("tax_case는 tax_due_date(관련 세금의 법정신고기한)를 넣을 때만")
        r = _o.overseas_reporting_obligations(fiscal_end, account_peak, direct_investment, ownership, real_estate_acquired, real_estate_disposed,
                                              trust_value, trust_controlled, explanation_notice, fiscal_start)
        if tax_due_date is not None:
            from ..tools_procedure import assessment_limitation_impl
            lim = assessment_limitation_impl(tax_due_date.isoformat(), tax_case, True, False, False, None)
            if "error" in lim:
                return lim
            res = lim.get("결과", lim)
            r["결과"]["역외거래 부과제척기간"] = {k: res[k] for k in ("제척기간(년)", "기산일", "만료일") if k in res} | {"근거": "국세기본법 제26조의2 — 자세한 계산은 assessment_limitation(offshore=true)"}
        return r
    except ValueError as exc:
        return {"error": str(exc)}


TOOLS = (
    Tool(
        fn=overseas_reporting_obligations, group="international",
        ko="해외 자산 신고 의무 한 장 — 해외금융계좌·해외직접투자·해외부동산·해외신탁의 대상, 기한, 과태료, 출처 소명, 역외 제척기간",
        en="Overseas asset reporting duties on one sheet: accounts, direct investment, real estate, trusts, penalties and limitation period",
        sample={"fiscal_end": "2026-12-31", "account_peak": 600_000_000, "direct_investment": True, "ownership": 1.0, "real_estate_acquired": 300_000_000},
        options=_READ_ONLY,
    ),
)
