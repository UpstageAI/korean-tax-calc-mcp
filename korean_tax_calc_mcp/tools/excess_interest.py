"""국외특수관계인 지급이자 손금불산입 적용 순서의 MCP 입력."""

from typing import Annotated

from pydantic import Field, StrictBool, StrictInt

from ..engine import calc_excess_interest as _e
from . import Tool
from .tax_accrual import _READ_ONLY

Won = Annotated[StrictInt, Field(ge=0)]


def excess_interest_limits(
    year: Annotated[StrictInt, Field(description="사업연도(2022~2027)")],
    interest_paid: Annotated[Won, Field(description="모든 국외특수관계인에게 지급한 이자·할인료 총액(원)")],
    interest_received: Annotated[Won, Field(description="모든 국외특수관계인에게서 받은 이자수익 총액(원)")],
    income: Annotated[StrictInt, Field(description="각 사업연도의 소득금액(원, 결손이면 음수) — 국조법 제6조·제7조·제22조·제23조·제25조, 법인세법 제28조, 국조법 시행령 제60조의2를 적용하기 전 금액(시행령 제54조제3항제2호)")],
    depreciation: Annotated[Won, Field(description="법인세법 제23조에 따라 손비로 계상한 감가상각비(원)")],
    thin_cap_disallowed: Annotated[Won, Field(description="제22조(과소자본) 손금불산입액(원) — thin_capitalization 결과. 없으면 0")] = 0,
    hybrid_untaxed: Annotated[Won, Field(description="제25조(혼성금융상품)로 이 사업연도에 익금산입할 금액(원) — 조문 MCP에서 확인한 값. 없으면 0")] = 0,
    financial: Annotated[StrictBool, Field(description="금융 및 보험업을 하는 내국법인인지(제24조 적용 배제) — 조문 MCP에서 확인")] = False,
) -> dict:
    """Order of Korean interest-deduction limits on related-party debt: thin capitalization, the 30% earnings-stripping cap and hybrid instruments (지급이자 손금불산입 적용 순서).
    언제: 국외특수관계인 차입금 이자에 과소자본세제·소득 대비 과다이자(조정소득금액의 30%)·혼성금융상품이 겹칠 때 어느 것을 얼마나 적용하는지 정할 때.
    입력: 지급·수취 이자 → interest_paid·interest_received, 소득금액 → income, 감가상각비 → depreciation, 과소자본 손금불산입액 → thin_cap_disallowed.
    결과: 순이자비용, 조정소득금액, 30% 한도, 제24조 손금불산입액, 제22조와 비교해 적용할 규정 하나(같으면 제22조), 소득처분, 그 뒤 적용 순서(제25조 → 정상가격 조정·법인세법 제28조).
    예: 지급이자 50억원, 수취 5억원, 소득 60억원, 감가상각비 20억원 → 순이자비용 45억원, 조정소득금액 125억원, 한도 37.5억원, 손금불산입 7.5억원(기타사외유출).
    과소자본 금액 자체는 thin_capitalization. 국외특수관계인·혼성금융상품 해당 여부는 조문 MCP(korean-tax-mcp)에서 확인."""
    try:
        return _e.excess_interest_limits(year, interest_paid, interest_received, income, depreciation, thin_cap_disallowed, hybrid_untaxed, financial)
    except ValueError as exc:
        return {"error": str(exc)}


TOOLS = (
    Tool(
        fn=excess_interest_limits, group="international",
        ko="지급이자 손금불산입 적용 순서 — 소득 대비 과다이자(조정소득금액 30%) 계산, 과소자본과 비교해 하나만 적용, 혼성금융상품·정상가격 조정 순서",
        en="Order of interest-deduction limits: 30% earnings-stripping cap versus thin capitalization, then hybrids and transfer pricing",
        sample={"year": 2026, "interest_paid": 5_000_000_000, "interest_received": 500_000_000, "income": 6_000_000_000, "depreciation": 2_000_000_000},
        options=_READ_ONLY,
    ),
)
