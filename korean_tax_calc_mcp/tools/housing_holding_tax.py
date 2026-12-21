"""개인 일반주택의 주택분 종합부동산세 계산 도구."""

from datetime import date
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field, StrictBool, StrictInt

from ..engine.calc_housing_holding import (
    HousingAssessment, HousingHome, Nonnegative, Positive, housing_holding_tax as calculate,
)
from . import Tool


def housing_holding_tax(
    year: Annotated[StrictInt, Field(description="과세연도(2023~2026), 6월 1일 기준")],
    *,
    homes: Annotated[list[HousingHome] | None, Field(description="납세자 보유 국내 일반주택 전체(공시가격 원)")] = None,
    assessment: Annotated[HousingAssessment | None, Field(description="같은 해 주택분 명세서 과표·재산세 공제·상한 차감액(원). 미확인은 생략")] = None,
    house_count: Annotated[Positive | None, Field(description="세율 판정용 주택 수(homes 사용 시 생략 가능)")] = None,
    one_household_one_home: Annotated[StrictBool | None, Field(description="6월 1일 현재 확인된 1세대 1주택 여부. 미확인은 생략")] = None,
    birth_date: Annotated[date | None, Field(description="기준일 만 나이 계산용 생년월일 YYYY-MM-DD")] = None,
    age: Annotated[Nonnegative | None, Field(description="과세기준일 현재 만 나이(년)")] = None,
    holding_years: Annotated[Nonnegative | None, Field(description="과세기준일 현재 만 보유연수(년)")] = None,
    as_of: Annotated[date | None, Field(description="과세기준일 YYYY-MM-DD(기본 해당 연도 6월 1일)")] = None,
    scope: Annotated[str, Field(description="과세 대상. 개인 일반주택을 지원")] = "개인 일반주택",
    request: Annotated[str, Field(description="요청 업무. 산출내역을 지원하며 고지세액·세부담상한 판정은 담당자 확인")] = "산출내역",
) -> dict:
    """Calculate individual comprehensive real estate holding tax on housing and rural surtax in KRW (주택분 종부세).
    언제: 2023~2026년 6월 1일 기준 개인 일반주택의 종부세와 농어촌특별세를 구할 때.
    입력: homes의 공시가격·지분 또는 assessment의 명세서 과세표준과 주택 수를 넣는다. 고령자·장기보유 공제는 기준일의 만 나이·보유연수와 확인된 1세대 1주택 요건을 쓴다. 재산세 공제액·상한 차감액이 미확인이면 고지세액을 확정할 수 없다."""
    return calculate(
        year, homes=homes, assessment=assessment, house_count=house_count,
        one_household_one_home=one_household_one_home, birth_date=birth_date, age=age,
        holding_years=holding_years, as_of=as_of, scope=scope, request=request,
    )


TOOLS = (
    Tool(
        fn=housing_holding_tax,
        group="local_tax",
        ko="개인 일반주택의 종부세 산출내역과 농어촌특별세(2023~2026년, 원 단위). 검색어 ‘주택분 보유세’",
        en="Housing comprehensive real estate holding tax and rural surtax for individuals (2023–2026, KRW)",
        sample={
            "year": 2025,
            "homes": [{"year": 2025, "home_id": "주택 A", "official_price": 1_700_000_000}],
            "one_household_one_home": True,
            "age": 68,
            "holding_years": 10,
            "assessment": {"year": 2025, "source": "주택분 계산명세서",
                           "property_tax_credit": 100_000, "cap_deduction": 0},
        },
        options={"annotations": ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False,
        )},
    ),
)
