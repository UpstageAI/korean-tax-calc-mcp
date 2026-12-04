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
    year: Annotated[StrictInt, Field(description="과세연도(2023~2026년), 과세기준일은 해당 연도 6월 1일")],
    *,
    homes: Annotated[list[HousingHome] | None, Field(description="같은 납세자가 보유한 국내 일반주택 전체. 공시가격은 원 단위")] = None,
    assessment: Annotated[HousingAssessment | None, Field(description="같은 연도 주택분 계산명세서의 과세표준·재산세 공제·상한 차감액(원). 미확인 항목은 생략")] = None,
    house_count: Annotated[Positive | None, Field(description="세율 판정용 일반주택 수. 주택 목록으로 계산할 때는 생략 가능")] = None,
    one_household_one_home: Annotated[StrictBool | None, Field(description="6월 1일 기준 일반 1세대 1주택 요건의 확인 결과. 미확인이면 생략")] = None,
    birth_date: Annotated[date | None, Field(description="생년월일(YYYY-MM-DD). 과세기준일 현재 만 나이 계산에 사용")] = None,
    age: Annotated[Nonnegative | None, Field(description="과세기준일 현재 만 나이(년)")] = None,
    holding_years: Annotated[Nonnegative | None, Field(description="과세기준일 현재 만 보유연수(년)")] = None,
    as_of: Annotated[date | None, Field(description="과세기준일(YYYY-MM-DD). 생략하면 과세연도 6월 1일")] = None,
    scope: Annotated[str, Field(description="과세 대상. 개인 일반주택을 지원")] = "개인 일반주택",
    request: Annotated[str, Field(description="요청 업무. 산출내역을 지원하며 고지세액·세부담상한 판정은 담당자 확인")] = "산출내역",
) -> dict:
    """Calculate individual comprehensive real estate holding tax on housing and rural surtax in KRW (주택분 종부세).
    개인 일반주택의 주택분 보유세 중 종합부동산세(종부세) 산출내역을 계산합니다.
    언제: 2023~2026년 6월 1일 기준으로 재산세 공제와 1세대 1주택 고령자·장기보유 공제를 반영할 때 사용합니다.
    입력: homes에 주택별 공시가격과 지분을 넣거나 assessment에 명세서 과세표준을 넣고 house_count를 지정하세요.
    금액은 원 단위이며 one_household_one_home은 확인된 요건, age·holding_years는 과세기준일의 만 나이·만 보유연수입니다.
    결과: 미확인 재산세 공제액·상한 차감액은 필요자료로 표시합니다. 토지·법인·특례 판정, 세부담상한 자체 계산과 고지세액 확정은 지원 밖입니다.
    """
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
