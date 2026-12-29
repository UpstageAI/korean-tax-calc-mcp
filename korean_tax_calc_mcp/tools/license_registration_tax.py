"""면허에 대한 등록면허세(면허분) — 지방세법 제34조·제35조.

대조한 원문(법제처, 2026-12-26 조회):
- 제34조(세율) — 2026.7.1. 시행본(제1항 표 개정 표시 2014.1.1.)과 2027.9.9. 시행본이 띄어쓰기 말고 같음.
  제1항 표의 마지막 개정이 2014.1.1.이라 2016~2027년분에 같은 세율을 쓴다(개정 표시로 읽음).
- 제35조(신고납부 등) — 2026.7.1. 시행본. 제1항 단서(다음 연도분 한꺼번에 납부)는 <개정 2020.12.29>.
- 제150조(지방교육세 납세의무자) — '등록에 대한 등록면허세'만 있어 면허분에는 지방교육세가 붙지 않음.
면허의 종(제1종~제5종)은 시행령 제39조 별표 1로 정하는데 이 도구는 종을 입력으로 받는다(분류는 판정 일).
"""

from typing import Annotated, Any, Literal, cast

from mcp.types import ToolAnnotations
from pydantic import Field, StrictInt

from ..engine import errors
from ..engine import verified2027 as _V27
from ..engine.rounding import PAY_KEY, pay_amount
from ..engine.rate_table import rate_bounds, rate_rows, select_rate
from . import Tool

# 제34조제1항 표 — (인구 50만 이상 시, 그 밖의 시, 군)
_RATES = {kind: tuple(amounts) for kind, amounts in rate_rows("vat_local.license")[0].value.items()}
_AREAS = ("인구 50만 이상 시", "그 밖의 시", "군")


def license_registration_tax(
    year: Annotated[StrictInt, Field(description="과세연도(2016~2027) — 정기분은 그해 1월 1일 갱신분, 신규·변경은 면허를 받는 해")],
    license_class: Annotated[Literal["제1종", "제2종", "제3종", "제4종", "제5종"], Field(
        description="면허의 종(시행령 제39조 별표 1 — 호출자 판정, 사업 규모 등에 따라 같은 면허도 종이 갈림)")],
    area: Annotated[Literal["인구 50만 이상 시", "그 밖의 시", "군"], Field(
        description="납세지 구분 — 특별시·광역시는 인구 50만 이상 시(광역시의 군지역은 군), 도농복합 시는 동지역=시·읍면지역=군, 인구는 1월 1일 주민등록 기준(제34조제2항~제4항)")],
    occasion: Annotated[Literal["정기분", "신규·변경"], Field(description="정기분(매년 1월 1일 갱신으로 봄) 또는 새로 받거나 변경받는 면허")] = "정기분",
    validity: Annotated[Literal["1년 초과 또는 정함 없음", "1년 이하"], Field(description="면허의 유효기간")] = "1년 초과 또는 정함 없음",
    one_time: Annotated[bool, Field(description="품목별로 받는 제조·가공·수입 면허, 건축허가와 비슷한 면허(제35조제3항) — 면허할 때 한 번만 과세")] = False,
    count: Annotated[StrictInt, Field(ge=1, le=10_000, description="같은 종·같은 납세지의 면허 건수")] = 1,
) -> dict:
    """Registration and license tax on licenses (등록면허세 면허분).
    언제: 사업자가 매년 1월 내는 면허분 등록면허세나, 새 면허를 받을 때 낼 등록면허세를 구할 때.
    입력: 면허의 종(제1종~제5종, 시행령 별표 1로 호출자가 판정), 납세지 구분(인구 50만 이상 시·그 밖의 시·군), 정기분/신규·변경, 유효기간, 건수.
    결과: 건당 세액·합계, 정기분 여부와 신고납부 시점, 지방교육세 없음."""
    first, last = cast(tuple[int, int], rate_bounds("vat_local.license"))   # 이 표는 연도(int) 기준
    if not first <= year <= last:
        return errors.input_error(f"year={year} — 2016~2027년분만 대조함", kind=errors.year_kind(year))
    once = validity == "1년 이하" or one_time
    if occasion == "정기분" and once:
        why = "유효기간 1년 이하 면허(제35조제2항 끝)" if validity == "1년 이하" else "제35조제3항 면허"
        return errors.input_error(f"{why}는 면허할 때 한 번만 과세하고 정기분이 없음 — occasion='신규·변경'으로 부름")
    per = cast(Any, select_rate("vat_local.license", int(year))).value[license_class][_AREAS.index(area)]
    tax = per * count
    if occasion == "정기분":
        시점 = ("매년 1월 1일에 면허가 갱신된 것으로 보아, 납세지 지방자치단체 조례로 정하는 납기에 보통징수(고지)로 부과(제35조제2항)")
    else:
        시점 = "면허증서를 발급받거나 송달받기 전까지 납세지 지방자치단체에 신고·납부(제35조제1항 본문)"
        if not once:
            시점 += (". 그다음 연도분을 이때 한꺼번에 낼 수 있음(제35조제1항 단서 <개정 2020.12.29>"
                   + (")" if select_rate("vat_local.license_prepayment", int(year)) else " — 2021년분 이전에 이 단서가 있었는지는 대조하지 않음, 확인 필요)"))
        else:
            시점 += ". 한 번만 과세하므로 다음 해 정기분이 없음(제35조제2항·제3항)"
    주의 = ["면허의 종은 시행령 제39조 별표 1로 정한다 — 이 도구는 넣은 종을 그대로 쓴다",
          "조례로 정하는 납기·고지와 면허 취소·정지 때의 처리, 비과세(제26조)는 이 도구가 대조하지 않음",
          "둘 이상 지방자치단체가 통합해 인구 50만 이상 시가 되면 조례로 5년 범위에서 통합 전 세율을 쓸 수 있음(제34조제5항) — area로 고름",
          "신규·변경 면허를 신고·납부하지 않으면 산출세액에 가산세(지방세기본법 제53조~제55조)를 더해 보통징수. 신고하지 않았어도 기한까지 내면 "
          "무신고·과소신고 가산세는 없음(제35조제4항, 2026.7.1. 시행본 — 단서는 <신설 2013.1.1, 2016.12.27>이라 2016년분 문언은 대조하지 않음) — 가산세는 local_tax_penalty"]
    out: dict[str, Any] = {
        "결과": {"과세연도": year, "면허의 종": license_class, "납세지 구분": area, "구분": occasion, "건당 세액": per, "건수": count,
               "등록면허세": tax, "지방교육세": 0, PAY_KEY: pay_amount(tax), "신고납부·부과": 시점},
        "근거": ["지방세법 제34조제1항~제5항(세율·납세지 구분)", "지방세법 제35조(신고납부·정기분 갱신 간주·한 번만 과세)",
               "지방세법 제150조제2호(지방교육세는 등록에 대한 등록면허세만)"],
        "주의": 주의,
    }
    if year == _V27.YEAR_2027_START.year:
        out["판단"] = [_V27.judgement(["지방세법 제34조 — 2027.9.9. 시행본이 2026.7.1. 시행본과 같음(대조일 2026-12-26). "
                                      "제35조·시행령 별표 1의 2027년 시행본은 대조하지 않음"])]
    return out


TOOLS = (
    Tool(fn=license_registration_tax, group="local_tax",
         ko="등록면허세 면허분(2016~2027년) — 면허의 종·납세지 구분별 세율, 정기분·신규 신고납부, 한 번만 과세하는 면허, 지방교육세 없음",
         en="Registration and license tax on licenses (2016–2027): rate by license class and municipality type, annual vs. new licenses",
         sample={"year": 2026, "license_class": "제3종", "area": "인구 50만 이상 시"},
         options={"annotations": ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                                idempotent_hint=True, open_world_hint=False)}),
)
