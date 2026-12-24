"""개인 결손금 소급공제 환급과 소급공제 뒤 경정의 MCP 입력과 도구 목록."""

import re
from datetime import date
from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import BeforeValidator, Field, StrictBool, StrictInt

from ..engine import calc_loss_carryback as _calc
from . import Tool


def _calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("YYYY-MM-DD 형식의 날짜를 입력하세요.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]
Won = Annotated[StrictInt, Field(ge=0)]
_READ_ONLY = {"annotations": ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                             idempotent_hint=True, open_world_hint=False)}


def _with_2027(r: dict, kind: str, year: int) -> dict:
    """2027 결손 연도의 정상 결과에 대조 기록을 붙인다."""
    if year == 2027 and isinstance(r, dict) and "error" not in r:
        r = {**r, "대조": _calc.verified_2027(kind)}
    return r


def personal_loss_carryback_refund(
    year: Annotated[StrictInt, Field(description="결손금이 발생한 과세기간(2017~2027)")],
    loss: Annotated[StrictInt, Field(gt=0, description="그 과세기간 중소기업 사업소득의 결손금(원, 부동산임대업 결손금 제외)")],
    prior_base: Annotated[Won, Field(description="직전 과세기간 종합소득과세표준(원)")],
    prior_decided_tax: Annotated[Won, Field(description="직전 과세기간 그 중소기업 사업소득에 부과된 종합소득 결정세액(원) — 환급 한도")],
    carryback: Annotated[StrictInt | None, Field(gt=0, description="소급공제 받으려는 결손금(원). 비우면 결손금과 직전 과세표준 중 작은 금액")] = None,
    prior_all_business: Annotated[StrictBool, Field(description="직전 과세기간 종합소득이 전부 그 중소기업 사업소득이면 true. false면 계산하지 않고 안내")] = False,
) -> dict:
    """Net operating loss carryback refund of prior-year income tax for a sole proprietor SME (개인 결손금 소급공제).
    언제: 전년도에 소득세를 낸 개인사업자(중소기업)가 올해 적자가 나서 이월공제 대신 전년도 세금을 돌려받을 수 있는지 볼 때.
    입력: 결손 과세기간, 결손금, 직전 과세표준, 직전 결정세액(한도)을 넣는다. 직전 종합소득이 전부 그 사업소득인 경우만 계산한다. 법인은 loss_carryback_refund."""
    try:
        return _with_2027(_calc.personal_refund(year, loss, prior_base, prior_decided_tax,
                                                carryback=carryback, prior_all_business=prior_all_business), "개인", year)
    except ValueError as exc:
        return {"error": str(exc)}


def loss_carryback_reassessment(
    kind: Annotated[Literal["법인", "개인"], Field(description="법인(법인세법 제72조) / 개인(소득세법 제85조의2)")],
    year: Annotated[StrictInt, Field(description="결손금이 발생한 사업연도·과세기간(2017~2027)")],
    original_refund: Annotated[StrictInt, Field(gt=0, description="당초 결손금 소급공제 환급세액(원)")],
    carryback: Annotated[StrictInt, Field(gt=0, description="당초 소급공제받은 결손금(원)")],
    loss: Annotated[StrictInt | None, Field(gt=0, description="당초 결손금 전체(원) — 결손금 감소를 계산할 때 필요")] = None,
    reduced_loss: Annotated[StrictInt | None, Field(gt=0, description="결손 연도 경정으로 감소된 결손금액(원). new_prior_base와 함께 넣지 않음")] = None,
    new_prior_base: Annotated[Won | None, Field(description="경정 후 직전 연도 과세표준(원). reduced_loss와 함께 넣지 않음")] = None,
    new_prior_limit: Annotated[Won | None, Field(description="경정 후 한도(원) — 법인: 직전 산출세액 − 공제·감면세액 / 개인: 직전 그 중소기업 사업소득에 부과된 결정세액")] = None,
    notified_on: Annotated[CalendarDate | None, Field(description="당초 환급세액 통지일(YYYY-MM-DD) — 이자상당액 계산용, 2022-02-15 이후만")] = None,
    billed_on: Annotated[CalendarDate | None, Field(description="징수세액 고지일(YYYY-MM-DD) — 이자상당액 계산용")] = None,
) -> dict:
    """Recalculate a loss carryback refund after reassessment: additional refund or clawback with interest (결손금 소급공제 뒤 경정).
    언제: 소급공제로 환급받은 뒤 결손금이 줄었거나 직전 연도 과세표준·세액이 경정되어 더 돌려받거나 되돌려 낼 금액을 구할 때.
    입력: 당초 환급세액·소급공제 결손금과, 결손금 감소액(reduced_loss) 또는 경정 후 직전 과세표준·한도(new_prior_base·new_prior_limit) 중 하나를 넣는다. 징수분은 통지일·고지일을 넣으면 이자상당액(1일 10만분의 22)을 더한다."""
    try:
        return _with_2027(_calc.reassessment(kind, year, original_refund, carryback, loss=loss, reduced_loss=reduced_loss,
                                             new_prior_base=new_prior_base, new_prior_limit=new_prior_limit,
                                             notified_on=notified_on, billed_on=billed_on), kind, year)
    except ValueError as exc:
        return {"error": str(exc)}


TOOLS = (
    Tool(
        fn=personal_loss_carryback_refund, group="income",
        ko="개인 결손금 소급공제 환급 — 중소기업을 경영하는 거주자가 직전 과세기간 소득세에서 돌려받는 금액과 이월할 결손금",
        en="Loss carryback refund of prior-year income tax for a sole proprietor SME, with loss left to carry forward",
        sample={"year": 2025, "loss": 30000000, "prior_base": 80000000, "prior_decided_tax": 12000000,
                "prior_all_business": True},
        options=_READ_ONLY,
    ),
    Tool(
        fn=loss_carryback_reassessment, group="corporate",
        ko="결손금 소급공제 뒤 경정 — 결손금 감소나 직전 연도 과세표준 변경에 따른 추가 환급·징수세액과 이자상당액(법인·개인)",
        en="Loss carryback after reassessment: additional refund or clawback with interest (corporate and individual)",
        sample={"kind": "법인", "year": 2025, "original_refund": 4500000, "carryback": 50000000,
                "new_prior_base": 400000000, "new_prior_limit": 56000000},
        options=_READ_ONLY,
    ),
)
