"""일반 종합소득분 개인지방소득세 확정신고 계산 도구."""

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field, StrictInt

from ..engine.calc_local_income import local_comprehensive_income_tax as calculate
from . import Tool


def local_comprehensive_income_tax(
    year: Annotated[StrictInt, Field(description="소득 귀속연도(2021~2026년)")],
    *,
    tax_base: Annotated[StrictInt | None, Field(description="확정된 종합소득 과세표준(원). 국세 계산 기록과 택일")] = None,
    national_call: Annotated[dict | None, Field(description="같은 귀속연도 income_tax 호출 기록. tool은 도구명, args는 year·base, data는 원래 응답")] = None,
    income_type: Annotated[str, Field(description="소득 유형. 거주자의 일반 종합소득을 지원")] = "종합소득",
    local_credit: Annotated[StrictInt, Field(description="지방세 적용 요건을 확인한 세액공제액(원)")] = 0,
    local_reduction: Annotated[StrictInt, Field(description="지방세 적용 요건을 확인한 세액감면액(원)")] = 0,
    prepayments: Annotated[list[dict] | None, Field(description="지방세 기납부 내역. year는 귀속연도, kind는 특별징수 또는 수시부과, amount는 금액(원)")] = None,
    request: Annotated[str, Field(description="요청 업무. 확정신고, 분납 또는 분할납부")] = "확정신고",
    filing_date: Annotated[str | None, Field(description="분납 적용 기준인 확정신고일(YYYY-MM-DD). 생략하면 귀속연도 다음 해 5월 정기신고로 계산")] = None,
) -> dict:
    """Calculate Korean individual local income tax on comprehensive income for the final return (개인지방소득세 종합소득분).
    거주자의 개인지방소득세 종합소득분 확정신고를 표준세율로 계산합니다.
    언제: 2021~2026년 귀속 일반 종합소득의 지방세 공제·감면과 기납부액을 반영해 납부액 또는 환급·충당액을 구할 때 사용합니다.
    입력: 확정 과세표준(tax_base) 또는 income_tax 호출 기록(national_call에 tool·args·data) 중 하나를 입력합니다.
    금액은 모두 원 단위 정수입니다. local_credit·local_reduction에는 적용을 확인한 지방세 공제·감면액을 넣으세요.
    prepayments에는 같은 귀속연도 지방세 기납부 내역을 year·kind(특별징수 또는 수시부과)·amount로 입력하세요.
    2023년 1월 1일 이후 확정신고에서 request에 분납 또는 분할납부를 지정하면 납부액이 100만원을 초과할 때 최대 분납 시 회차별 납부액을 제공합니다.
    100만원 이하이면 ‘분납 대상 아님’과 일반 확정신고 결과를 함께 표시합니다. 특별징수 자체 계산, 수정신고, 가산세와 조례 가감세율은 지원 밖입니다.
    """
    return calculate(
        year, tax_base=tax_base, national_call=national_call, income_type=income_type,
        local_credit=local_credit, local_reduction=local_reduction, prepayments=prepayments,
        request=request, filing_date=filing_date,
    )


TOOLS = (
    Tool(
        fn=local_comprehensive_income_tax,
        group="local_tax",
        ko=("개인지방소득세 종합소득분 확정신고 — 지방세 공제·감면, 기납부액과 납부·환급액(2021~2026년, 원 단위). "
            "2023년 1월 1일 이후 확정신고에서 `request`에 `분납` 또는 `분할납부`를 지정하면 납부액이 100만원을 초과할 때 "
            "회차별 납부액을, 100만원 이하일 때 ‘분납 대상 아님’과 확정신고 결과를 함께 표시합니다."),
        en=("Individual local income tax on comprehensive income, including local relief, prepayments and refunds (2021–2026, KRW). "
            "For final returns filed on or after January 1, 2023, set `request` to `분납` or `분할납부` to see each installment "
            "when the amount payable exceeds KRW 1,000,000. At or below that amount, the tool returns the full final return "
            "calculation with `분납 대상 아님` (ineligible for installments)."),
        sample={
            "year": 2025, "tax_base": 20_000_000, "local_credit": 15_000, "local_reduction": 5_000,
            "prepayments": [{"year": 2025, "kind": "특별징수", "amount": 40_000}],
        },
        options={"annotations": ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False,
        )},
    ),
)
