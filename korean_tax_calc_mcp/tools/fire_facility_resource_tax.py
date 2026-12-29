"""소방분 지역자원시설세 — 건축물(주택의 건축물 부분 포함) 보유분. 지방세법 제146조제3항·제4항.

대조한 원문(법제처, 2026-12-26 조회):
- 제146조 — 2019.6.30. 기준 시행본(2019.1.1. 시행, 소방분이 제2항제1호~제2호의2, 개정 표시 2010.12.27·2014.1.1), 2026.7.1. 시행본(제3항, 개정 표시 2019.12.31),
  2027.9.9. 시행본(2026.7.1. 시행본과 띄어쓰기 말고 같음). 세율표·화재위험 200%·대형 화재위험 300%·과세표준 규정은 세 판이 같은 글이다.
  2019.7.1. 시행 개정(2018.12.31. 공포)은 이 조에 2018.12.31. 개정 표시를 남기지 않아 소방분 글이 바뀌지 않은 것으로 읽었다(추정).
- 시행령 제138조(화재위험·대형 화재위험 건축물), 시행규칙 제75조(겸용·구분 사용 건축물 세액 = X + Y + Z) — 2026년 시행본.
- 제150조(지방교육세 납세의무자)에 지역자원시설세가 없음(2026.7.1. 시행본).
"""

from typing import Annotated, Any, Literal, cast

from mcp.types import ToolAnnotations
from pydantic import Field, StrictInt

from ..engine import errors
from ..engine import verified2027 as _V27
from ..engine.calc_property_tax import _MARKET_RATES, _PRICE_BREAKS
from ..engine.exact import exact, floor_won
from ..engine.rounding import LOCAL_ROUNDING_BASIS, PAY_KEY, ROUNDING_BASIS, pay_amount
from ..engine.rate_table import rate_bounds, rate_rows, select_rate, year_values
from . import Tool

# 제146조제3항제1호 표 — (초과 하한, 하한까지 세액, 한계세율)
_BRACKETS = tuple(map(tuple, rate_rows("vat_local.fire_brackets")[0].value))
_FIRST_YEAR, _LAST_YEAR = cast(tuple[int, int], rate_bounds("vat_local.fire_brackets"))   # 이 표는 연도(int) 기준
_YEARS = range(_FIRST_YEAR, _LAST_YEAR + 1)
_NONHOUSE_RATIO = year_values("vat_local.fire_nonhouse")
_BASIS = ["지방세법 제146조제3항·제4항(2020.1.1. 전에는 제146조제2항·제3항)", "지방세법 시행령 제138조, 시행규칙 제75조",
          "지방세법 제110조제1항(과세표준 = 시가표준액 × 공정시장가액비율), 시행령 제109조"]


def _tax(base: int, brackets=_BRACKETS) -> tuple[int, str]:
    lower, fixed, rate = next(r for r in brackets if base > r[0] or r[0] == 0)
    return fixed + floor_won(base - lower, rate), (f"{fixed:,}원 + {lower:,}원 초과금액 × {int(exact(rate) * 10000)}/10,000" if lower
                                                   else f"과세표준 × {int(exact(rate) * 10000)}/10,000")


def fire_facility_resource_tax(
    year: Annotated[StrictInt, Field(description="과세연도(2016~2027)")],
    building_kind: Annotated[Literal["주택 외 건축물", "주택(건축물 부분)"], Field(
        description="주택 외 건축물(상가·사무실·공장 등) 또는 주택의 건축물 부분(부속토지는 과세하지 않음)")],
    standard_value: Annotated[StrictInt, Field(gt=0, description="건축물 시가표준액(원). 주택은 지방자치단체장이 제4조제2항을 준용해 산정한 건축물 부분 가액")],
    fire_risk: Annotated[Literal["일반", "화재위험", "대형 화재위험"], Field(
        description="건축물 전체의 화재위험 구분(시행령 제138조 — 호출자 판정). 일부만 해당하면 '일반'으로 두고 아래 두 칸에 그 부분 시가표준액")] = "일반",
    fire_risk_value: Annotated[StrictInt | None, Field(ge=0, description="구분 사용하는 1구 건축물 중 화재위험 건축물 부분의 시가표준액(원, 시행규칙 제75조제2항·제3항)")] = None,
    large_fire_risk_value: Annotated[StrictInt | None, Field(ge=0, description="그중 대형 화재위험 건축물 부분의 시가표준액(원)")] = None,
    one_household_one_home: Annotated[bool, Field(description="주택만: 1세대 1주택(공정시장가액비율 특례, 2022~2026년분)")] = False,
    official_price: Annotated[StrictInt | None, Field(gt=0, description="주택만: 주택 공시가격(원) — 1세대 1주택 특례 비율 구간(3억·6억) 판정용")] = None,
    fair_market_ratio: Annotated[float | None, Field(gt=0, le=1, description="공정시장가액비율을 직접 줄 때(0~1). 도구가 대조하지 않은 해(주택 외 2016~2025년, 주택 2016~2020년)에는 꼭 넣음")] = None,
) -> dict:
    """Local resource and facility tax for fire services on buildings (소방분 지역자원시설세).
    언제: 건축물·주택을 가진 사람이 재산세와 함께 고지되는 소방분 지역자원시설세를 구할 때.
    입력: 과세연도, 주택 외 건축물/주택 건축물 부분, 건축물 시가표준액을 넣는다. 화재위험 건축물이면 구분이나 해당 부분 가액을 넣는다.
    계산: 과세표준 = 시가표준액 × 공정시장가액비율, 세액 = 누진세율(1만분의 4~12) × (1 + 화재위험 비중 + 2 × 대형 화재위험 비중)."""
    if year not in _YEARS:
        return errors.input_error(f"year={year} — 2016~2027년분만 대조함", kind=errors.year_kind(year))
    house = building_kind == "주택(건축물 부분)"
    문제 = []
    if not house and (one_household_one_home or official_price is not None):
        문제.append("one_household_one_home·official_price는 주택만")
    if fire_risk != "일반" and (fire_risk_value is not None or large_fire_risk_value is not None):
        문제.append("건축물 전체가 화재위험이면 fire_risk만, 일부만 해당하면 fire_risk='일반'과 부분 가액 두 칸 — 둘을 함께 넣지 않음")
    part = (fire_risk_value or 0) + (large_fire_risk_value or 0)
    if part > standard_value:
        문제.append("fire_risk_value + large_fire_risk_value가 standard_value보다 큼")
    if house and one_household_one_home and official_price is None and fair_market_ratio is None:
        문제.append("1세대 1주택이면 official_price(주택 공시가격)도 — 공정시장가액비율 구간(시행령 제109조제1항제2호 단서)")
    ratio: Any
    ratio_src: Any
    if fair_market_ratio is not None:
        ratio, ratio_src = str(fair_market_ratio), "입력"
    elif house:
        if year not in _MARKET_RATES:
            문제.append(f"{year}년분 주택 공정시장가액비율은 대조 전 — fair_market_ratio를 넣음(확인 필요)")
            ratio = ratio_src = None
        else:
            tiers = _MARKET_RATES[year]
            ratio = tiers[sum(official_price > t for t in _PRICE_BREAKS)] if one_household_one_home and tiers and official_price else "0.60"
            ratio_src = "residential_property_tax와 같은 시행령 제109조제1항제2호 비율" + (
                " — 1세대 1주택 특례(해석: 제146조제4항 단서의 '제110조제1항제2호에 따른 공정시장가액비율'에 같은 호 단서의 1세대 1주택 비율이 들어간다고 읽음)"
                if one_household_one_home and tiers else
                f" — {year}년분은 1세대 1주택 특례 비율이 없어 일반 비율" if one_household_one_home else "")
    elif year in _NONHOUSE_RATIO:
        ratio, ratio_src = _NONHOUSE_RATIO[year], "시행령 제109조제1항제1호(토지·건축물 100분의 70)"
    else:
        문제.append(f"{year}년분 건축물 공정시장가액비율은 대조 전 — fair_market_ratio를 넣음(확인 필요)")
        ratio = ratio_src = None
    if 문제:
        return errors.input_error(*문제)

    base = floor_won(standard_value, ratio)
    x, 식 = _tax(base, cast(Any, select_rate("vat_local.fire_brackets", int(year))).value)
    f_share: Any
    l_share: Any
    if fire_risk == "화재위험":
        f_share, l_share = 1, 0
    elif fire_risk == "대형 화재위험":
        f_share, l_share = 0, 1
    else:
        f_share = exact(fire_risk_value or 0) / exact(standard_value)
        l_share = exact(large_fire_risk_value or 0) / exact(standard_value)
    y = floor_won(x, f_share)
    z = floor_won(2 * x, l_share)
    tax = x + y + z
    단계 = [f"과세표준 = 시가표준액 {standard_value:,} × 공정시장가액비율 {ratio} = {base:,}(원 미만 버림, 제146조제4항·제110조)",
          f"기본 세액 X = {식} = {x:,}(제146조제3항제1호)"]
    if y or z:
        단계.append(f"화재위험 Y = X × 화재위험 부분 비중 = {y:,}, 대형 화재위험 Z = 2X × 대형 부분 비중 = {z:,}"
                  "(제146조제3항제2호·제2호의2 — 전체가 해당하면 200%·300%, 구분 사용이면 시행규칙 제75조제3항 X + Y + Z)")
    근거 = list(_BASIS)
    판단 = []
    if year == _V27.YEAR_2027_START.year:
        판단 = [_V27.judgement(["지방세법 제146조제3항·제4항 — 2027.9.9. 시행본(2027.1.1. 시행 개정 반영 뒤)이 2026.7.1. 시행본과 같음(대조일 2026-12-26)",
                               _V27.no_pending("지방세법 시행령", "제109조·제138조")])]
    주의 = [
        "화재위험·대형 화재위험 건축물 해당 여부(시행령 제138조 — 용도·층수·바닥면적)는 호출자가 판정해 넣는다",
        "조례로 표준세율의 100분의 50 범위에서 가감할 수 있음(제146조제5항) — 이 도구는 표준세율로 계산",
        "소액 징수면제는 이 도구가 대조하지 않음",
        "여러 사람이 함께 가진 건축물의 지분 나누기와 선박은 계산하지 않음",
        "구분 사용 건축물은 1구 기준으로 계산(시행규칙 제75조제3항 '각 구별') — 1동이 여러 구면 구마다 따로 부른다(1동이 둘 이상의 구로 된 경우의 부분 판정은 같은 조 제2항 단서)",
        "과세기준일·납기(재산세와 함께 고지, 제147조)는 대조하지 않음 — 과세연도의 보유 여부는 호출자가 정함",
        "지방교육세는 붙지 않음(제150조 납세의무자에 지역자원시설세가 없음)",
    ]
    if house:
        주의.insert(0, "주택은 건축물 부분만 과세(부속토지 제외) — 주택 공시가격이 아니라 건축물 부분 가액을 standard_value로 넣는다(제146조제4항 단서)")
    return {
        "결과": {"과세연도": year, "건축물 구분": building_kind, "시가표준액": standard_value, "공정시장가액비율": ratio,
               "공정시장가액비율 출처": ratio_src, "과세표준": base, "기본 세액(X)": x, "화재위험 가산(Y)": y, "대형 화재위험 가산(Z)": z,
               "산출세액": tax, PAY_KEY: pay_amount(tax)},
        "단계별_계산": 단계,
        "근거": 근거,
        **({"판단": 판단} if 판단 else {}),
        "주의": 주의,
        "끝수": "과세표준·세액은 원 미만 버림, 낼 때 10원 미만 버림 — " + ROUNDING_BASIS + ", " + LOCAL_ROUNDING_BASIS,
    }


TOOLS = (
    Tool(fn=fire_facility_resource_tax, group="local_tax",
         ko="소방분 지역자원시설세(2016~2027년) — 건축물·주택 건축물 부분의 시가표준액, 공정시장가액비율, 누진세율, 화재위험 200%·대형 300%, 구분 사용 X+Y+Z",
         en="Local resource and facility tax for fire services on buildings (2016–2027): progressive rates, fire-risk 200%/300% and mixed-use split",
         sample={"year": 2026, "building_kind": "주택 외 건축물", "standard_value": 300_000_000, "fire_risk": "화재위험"},
         options={"annotations": ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                                idempotent_hint=True, open_world_hint=False)}),
)
