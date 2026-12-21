"""일반 상가 건축물과 과세 구분이 확인된 토지의 재산세 본세."""

from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import Field, StrictInt

from ..engine.exact import floor_won
from . import Tool

# 지방세법 제111조제1항제1호·제2호다목. (초과 하한, 하한 세액, 한계세율).
# 첫 행은 과표 0원부터 적용한다. 법률 제21308호 부칙 제1조, 2026년 6월 1일 기준.
_ARTICLE_111_BRACKETS = {
    "일반 상가 건축물": ((0, 0, "0.0025"),),
    "종합합산 토지": ((0, 0, "0.002"), (50_000_000, 100_000, "0.003"),
                   (100_000_000, 250_000, "0.005")),
    "별도합산 토지": ((0, 0, "0.002"), (200_000_000, 400_000, "0.003"),
                   (1_000_000_000, 2_800_000, "0.004")),
    "분리과세 농지·임야": ((0, 0, "0.0007"),),
    "분리과세 골프장·고급오락장": ((0, 0, "0.04"),),
    "분리과세 그 밖의 토지": ((0, 0, "0.002"),),
}

# 제114조에 따른 6월 1일 기준. 2026-12-21에 2027-01-01 시행본 제111조·제122조와
# 대통령령 제36878호 제109조·제118조를 대조했다. 제109조제1항제2호의 연도 특례는 주택분이다.
# 각 연도의 공정시장가액비율, 세부담상한 배율 및 적용 세율표.
_RULES = {
    2026: ("0.70", "1.50", _ARTICLE_111_BRACKETS),
    2027: ("0.70", "1.50", _ARTICLE_111_BRACKETS),
}

AssetClass = Literal[
    "일반 상가 건축물", "종합합산 토지", "별도합산 토지",
    "분리과세 농지·임야", "분리과세 골프장·고급오락장", "분리과세 그 밖의 토지",
]


def nonresidential_property_tax(
    year: Annotated[StrictInt, Field(description="과세연도(2026·2027년, 해당 연도 6월 1일 기준)")],
    asset_class: Annotated[AssetClass, Field(description="과세기준일에 확인한 건축물 또는 토지의 법정 과세 구분")],
    standard_value: Annotated[StrictInt, Field(gt=0, description="시가표준액(원). 상가는 부속토지를 뺀 건물분, 종합·별도합산 토지는 같은 납세자·지자체·과세구분의 합계, 분리과세는 해당 토지 가액")],
    prior_tax_equivalent: Annotated[StrictInt | None, Field(ge=0, description="시행령 제118조에 따라 확인한 직전 연도 본세 상당액(원). 생략하면 상한 전 산출세액까지만 계산")] = None,
) -> dict:
    """Commercial building and land property tax under Korean standard rates (상가·토지 재산세).
    언제: 일반 상가 건물분이나 토지의 재산세 본세를 구할 때 사용합니다. 건물과 부속토지는 따로 계산합니다.
    입력: 과세연도, 제106조에 따라 확인한 과세 구분, 시가표준액, 직전 연도 본세 상당액(선택).
    분리과세 농지·임야는 제111조제1항제1호다목1)의 전·답·과수원·목장용지 및 임야를 포함합니다.
    시가표준액에서 과세표준, 적용 구간과 본세를 산출합니다. 도시지역분·부가세목, 감면·조례 특례는 별도입니다.
    """
    if year not in _RULES:
        return {"error": "2026·2027년분의 상가·토지 재산세만 지원합니다."}
    ratio, burden_ratio, by_asset = _RULES[year]
    base = floor_won(standard_value, ratio)
    brackets = by_asset[asset_class]
    lower, fixed, rate = next(row for row in reversed(brackets) if row[0] == 0 or base > row[0])
    gross = fixed + floor_won(base - lower, rate)
    cap = None if prior_tax_equivalent is None else floor_won(prior_tax_equivalent, burden_ratio)
    basis = ["지방세법 제4조·제106조·제110조·제111조·제113조·제114조·제122조",
             "법률 제21308호 부칙 제1조, 지방세법 시행령 제109조제1항제1호·제118조"]
    if year == 2027:
        basis.append("2026-12-21 확인: 지방세법 2027-01-01 시행본(제21308호), "
                     "대통령령 제36878호 부칙 제1조·제2조 및 2026-12-03 시행본")
    return {
        "결과": {
            "과세구분": asset_class, "시가표준액": standard_value, "공정시장가액비율": ratio,
            "과세표준": base, "구간_하한": lower, "기본세액": fixed, "한계세율": rate,
            "재산세_산출세액": gross, "본세_세부담상한액": cap,
            "재산세_본세": None if cap is None else min(gross, cap),
        },
        "as_of": f"{year}-06-01",
        "근거": basis,
        "주의": "상가 건물분은 고급오락장 등 중과 대상에서 제외된 일반 건물입니다. 본세 상한 적용에는 직전 연도 본세 상당액이 필요합니다. 도시지역분·지방교육세·지역자원시설세는 별도입니다.",
    }


TOOLS = (
    Tool(fn=nonresidential_property_tax, group="local_tax",
         ko="일반 상가 건물분 및 토지 재산세(2026·2027년) — 시가표준액, 토지 과세 구분별 세율, 세부담상한 전후 본세",
         en="Property tax on commercial buildings and land (2026–2027), using assessed values, land classifications and the tax burden cap",
         sample={"year": 2026, "asset_class": "일반 상가 건축물", "standard_value": 100_000_000,
                 "prior_tax_equivalent": 150_000},
         options={"annotations": ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                                idempotent_hint=True, open_world_hint=False)}),
)
