"""지방세 일반 신고·납부 가산세의 MCP 입력과 도구 목록."""

from datetime import date
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field, StrictBool

from ..engine import errors
from ..engine.calc_local_penalty import calculate
from ..engine.calc_local_withholding_penalty import ROUNDING
from . import Tool
from ._common import Won


# 지방세기본법 제7조. 지방소득세는 개인·법인 세목 표기도 받는다.
LOCAL_TAXES = {
    "취득세", "등록면허세", "레저세", "담배소비세", "지방소비세", "주민세", "지방소득세",
    "개인지방소득세", "법인지방소득세", "재산세", "자동차세", "지역자원시설세", "지방교육세",
}


def local_tax_penalty(
    tax: Annotated[str, Field(description="지방세 세목. 예: 취득세, 재산세, 지방소득세")],
    principal: Annotated[Won, Field(description="신고·납부할 본세액(원). 가산세·이자상당액 제외")],
    reported_tax: Annotated[Won, Field(description="최초 신고 본세액(원). 미신고 또는 부과고지는 0")],
    paid_tax: Annotated[Won, Field(description="한 차례 납부한 본세액(원). 미납은 0")],
    payment_due: Annotated[date, Field(description="특례·연장 반영 후 실제 납부기한(YYYY-MM-DD)")],
    *,
    filing_due: Annotated[date | None, Field(description="신고납부 세목의 실제 법정신고기한(YYYY-MM-DD). 부과고지는 생략")] = None,
    filed_on: Annotated[date | None, Field(description="최초 신고일(YYYY-MM-DD). 미신고는 생략")] = None,
    paid_on: Annotated[date | None, Field(description="실제 납부일(YYYY-MM-DD)")] = None,
    as_of: Annotated[date | None, Field(description="계산 기준일 YYYY-MM-DD(기본 실제 납부일, 미납 시 필수)")] = None,
    fraud: Annotated[StrictBool, Field(description="사기나 그 밖의 부정행위 해당 여부")] = False,
    fraud_tax: Annotated[Won | None, Field(description="과소신고 본세 중 부정행위 해당액(원)")] = None,
    amended_on: Annotated[date | None, Field(description="과소신고액 전액을 바로잡은 수정신고일(YYYY-MM-DD)")] = None,
    foreknown: Annotated[StrictBool | None, Field(description="조사 개시를 알고 결정·경정을 미리 알았는지 여부. 미확인은 감면 전 금액을 표시")] = None,
    notice: Annotated[StrictBool, Field(description="해당 미납 본세에 대한 납세고지 여부")] = False,
    notice_on: Annotated[date | None, Field(description="납세고지일(YYYY-MM-DD)")] = None,
    notice_due: Annotated[date | None, Field(description="고지서의 실제 납부기한(YYYY-MM-DD)")] = None,
    notice_amount: Annotated[Won | None, Field(description="해당 납세고지서별·세목별 세액(원)")] = None,
    accrued_on: Annotated[date | None, Field(description="본세 납세의무 성립일(YYYY-MM-DD)")] = None,
    decision_on: Annotated[date | None, Field(description="종전 규정의 부과결정일(YYYY-MM-DD)")] = None,
    special_case: Annotated[str | None, Field(description="개별 감면·면제 등 일반 산식을 적용할 수 없는 사유")] = None,
) -> dict:
    """Calculate Korean local tax penalties for nonfiling, underreporting and late payment (지방세 가산세).
    언제: 지방세 신고납부·부과고지 세목의 무신고·과소신고·납부지연가산세를 계산할 때.
    입력: 연장·휴일을 반영한 2020년 이후 실제 기한을 넣는다. 부과고지는 filing_due를 비우고 payment_due에 고지서 납부기한을 넣는다. 미납은 as_of가 필수다. 법령 확인 기준일은 2026.12.26.이다 — 법정신고기한·신고일·수정신고일이 그 뒤인 무신고·과소신고가산세와 신고 감면은 '개정 여부 미확인' 주의와 함께 계산하고(이 도구에 반영해 둔 시행 예정 개정이 있으면 그 시행일부터는 계산하지 않음), 납부지연가산세의 그 뒤 기간분은 예상액으로 나눠 낸다. 복수 납부·부분 수정 등 특례는 별도 판정, 지방소득세 특별징수는 withholding_late_payment_penalty(tax='local')."""
    tax = tax.strip()
    if "특별징수" in tax:
        return {"판정 필요": ["지방세기본법 제56조는 withholding_late_payment_penalty(tax='local')로 계산하세요."]}
    if special_case:
        return {"판정 필요": ["개별 특례·별도 판정 대상입니다. 일반 가산세 합계를 산출하지 않습니다."]}
    if tax not in LOCAL_TAXES:
        return errors.error(f"tax={tax!r} — 지방세기본법 제7조의 지방세 세목명을 넣으세요. 다음 중 하나: {', '.join(sorted(LOCAL_TAXES))}")
    if tax == "취득세" and filing_due is None:
        return errors.error("취득세의 법정신고기한(filing_due)이 필요합니다.")
    if tax == "재산세" and (filing_due or not notice):
        return errors.error("재산세는 부과고지 세목입니다. notice=true로 넣고 filing_due를 비우세요.")
    if notice and filing_due is None:
        if notice_due and notice_due != payment_due:
            return errors.error("부과고지 세목의 payment_due와 고지서 납부기한은 같아야 합니다.")
        notice_due = payment_due
    try:
        result = calculate(
            tax=tax, principal=principal, reported_tax=reported_tax, paid_tax=paid_tax,
            filing_due=filing_due, filed_on=filed_on, payment_due=payment_due, paid_on=paid_on,
            as_of=as_of, notice=notice, notice_on=notice_on, notice_due=notice_due, notice_amount=notice_amount,
            accrued_on=accrued_on, fraud=fraud, fraud_tax=fraud_tax, amended_on=amended_on,
            foreknown=foreknown, decision_on=decision_on,
        )
    except ValueError as exc:
        return errors.error(str(exc), kind=errors.exception_kind(exc))
    from ..engine.calc_deadline import outside_note_for
    주의 = [ROUNDING]
    표_밖 = outside_note_for(filing_due, payment_due, notice_due)
    if 표_밖:
        주의.append(f"{표_밖} — 입력한 기한이 휴일인지 이 도구가 다 확인하지 못함")
    if result.get("신고가산세_법령확인"):
        주의.append(result["신고가산세_법령확인"])
    return {"결과": result, "근거": "지방세기본법 제53조~제55조·제57조, 시행령 제34조·제36조", "주의": 주의 if len(주의) > 1 else ROUNDING}


TOOLS = (
    Tool(
        fn=local_tax_penalty, group="local_tax",
        ko="지방세 무신고·과소신고·납부지연 가산세와 기한 후 신고·수정신고 감면",
        en="Local tax penalties for nonfiling, underreporting and late payment, including filing relief",
        sample={"tax": "취득세", "principal": 1000000, "reported_tax": 1000000, "paid_tax": 1000000,
                "filing_due": "2026-04-30", "filed_on": "2026-04-30",
                "payment_due": "2026-04-30", "paid_on": "2026-05-05"},
        options={"annotations": ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                               idempotent_hint=True, open_world_hint=False)},
    ),
)
