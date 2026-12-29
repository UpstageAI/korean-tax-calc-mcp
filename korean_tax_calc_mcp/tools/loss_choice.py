"""결손금 소급공제와 이월공제 비교."""

from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import Field, StrictBool, StrictInt

from ..engine import verified2027 as _V27
from ..engine.calc_loss_carryback import verified_2027 as _verified_2027
from ..engine.calc_loss_choice import carryback_vs_carryforward as _calc
from . import Tool
from ._common import Won


def loss_carryback_vs_carryforward(
    kind: Annotated[Literal["법인", "개인"], Field(description="법인(법인세법 제72조) / 개인(소득세법 제85조의2)")],
    year: Annotated[StrictInt, Field(description="결손금이 발생한 사업연도·과세기간(2017~2027)")],
    loss: Annotated[StrictInt, Field(gt=0, description="그 연도 결손금(원). 개인은 부동산임대업 결손금 제외")],
    prior_base: Annotated[Won, Field(description="직전 연도 과세표준(원)")],
    future_bases: Annotated[list[Won], Field(min_length=1, max_length=15, description="다음 연도부터 차례로, 이월결손금 공제 전 예상 과세표준(원) — 가정값")],
    prior_credits: Annotated[Won, Field(description="법인: 직전 사업연도 공제·감면세액(원)")] = 0,
    prior_decided_tax: Annotated[Won | None, Field(description="개인: 직전 과세기간 그 중소기업 사업소득에 부과된 결정세액(원) — 환급 한도")] = None,
    carryback_options: Annotated[list[Won] | None, Field(description="더 비교할 소급공제 금액(원) 목록, 최대 8개")] = None,
    discount_rate_pct: Annotated[float, Field(ge=0, le=30, description="현재가치 계산용 연 할인율(%). 0이면 단순 합계")] = 0.0,
    stays_sme: Annotated[StrictBool, Field(description="법인: 앞으로도 중소기업(이월공제 한도 100%)이면 true")] = True,
) -> dict:
    """Compare carrying a net operating loss back for a refund versus forward against projected income, including partial splits (결손금 소급공제 대 이월공제).
    언제: 적자가 난 중소기업이 직전 연도 세금을 돌려받을지, 결손금을 이월해 뒤에 공제할지, 일부만 소급할지 세금 효과를 비교할 때.
    입력: 결손금, 직전 과세표준, 앞으로의 예상 과세표준을 넣는다. 후보별 환급세액·연도별 이월공제 절감액·합계·현재가치를 돌려준다. 요건은 판정하지 않는다."""
    r = _calc(kind=kind, year=year, loss=loss, prior_base=prior_base, future_bases=future_bases,
              prior_credits=prior_credits, prior_decided_tax=prior_decided_tax,
              carryback_options=carryback_options, discount_rate_pct=discount_rate_pct, stays_sme=stays_sme)
    if year == _V27.YEAR_2027_START.year and isinstance(r, dict) and "error" not in r:   # 2027 결손 연도 — 소급공제·이월공제 조문이 그대로인 대조 기록
        rec = _verified_2027(kind)
        carry = (_V27.same("법인세법", "제13조제1항(이월결손금 공제 기간·한도)") if kind == "법인"
                 else _V27.same("소득세법", "제45조제3항 각 호 외의 부분·제1호(이월결손금 공제 기간 15년·사업소득 결손금 공제 순서) — "
                                           "제2호(부동산임대업 범위)·제6항(인용 항) 문구 개정은 이 비교에 쓰지 않음"))
        r = {**r, "대조": rec[:-1] + [carry, rec[-1]]}
    return r


TOOLS = (
    Tool(
        fn=loss_carryback_vs_carryforward, group="corporate",
        ko="결손금 소급공제 대 이월공제 비교 — 전액 이월·최대 소급·일부 소급 후보별 환급세액, 연도별 이월공제 절감액, 합계와 현재가치(법인·개인)",
        en="Loss carryback versus carryforward: refund, year-by-year carryforward savings, total and present value per option (corporate and individual)",
        sample={"kind": "법인", "year": 2023, "loss": 300_000_000, "prior_base": 500_000_000,
                "future_bases": [100_000_000, 150_000_000, 400_000_000]},
        options={"annotations": ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False,
        )},
    ),
)
