"""개인의 비주택 임대소득 계산 도구."""

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from ..engine import errors
from ..engine import calc_income, verified2027
from ..engine.inputs import YEAR_MIN
from ..security import mask_secrets
from . import Tool


def input_error(exc):
    return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": [mask_secrets(str(exc))],
            "필요 입력": ["귀속연도(2016~2027)와 오류 항목을 보완한 비주택 계약 목록(2027년 귀속에 간주임대료가 생기면 rate)"]}, errors.exception_kind(exc))


def commercial_rental_income(
    year: Annotated[int, Field(ge=YEAR_MIN, le=2027, description="귀속연도(2016~2027)")],
    leases: Annotated[list[dict], Field(min_length=1, description=(
        "한 임대사업장의 비주택 계약 목록. 이름, 임대료_당기, 선세금, 계약시작일, 계약종료일, "
        "보증금, 보증금_적수, 보증금변동[{시작일, 종료일, 보증금}], 임대일수, 건설비, "
        "임대면적, 건축물_연면적(지하도는 임대가능면적), 임대면적비율, 건설비상당액_적수, "
        "전대여부, 지급보증금, 전대면적비율을 입력할 수 있음"))],
    financial_income: Annotated[int, Field(ge=0, description="장부·증빙으로 확인한 해당 사업장의 보증금 운용 금융수익(원)")] = 0,
    estimated: Annotated[bool, Field(description="추계신고·결정이면 true. 건설비와 금융수익을 차감하지 않음")] = False,
    rate: Annotated[float | str | None, Field(description="정기예금이자율(소수 또는 '3.1%'). 생략 시 귀속연도 법정 이자율. 2027년 귀속은 공포 전이라 간주임대료가 생기면 필수")] = None,
) -> dict:
    """Individual commercial rental gross income, deemed rent and prepaid rent allocation (비주택 임대 총수입금액).
    개인의 비주택 임대 총수입금액. 언제: 상가 등 한 사업장의 당기 임대료, 선세금과 간주임대료를 합산할 때 쓴다.
    입력: year(귀속연도), leases(계약 목록), financial_income(보증금 운용 금융수익), estimated(추계 여부), rate(이자율).
    임대료_당기에는 지급 약정일(약정이 없으면 수령일) 기준 당기 임대료 합계를 넣고, 선세금은 계약 전체 금액과 시작일·종료일을 넣는다.
    임대일수에는 해당 귀속연도에 실제 보증금을 받은 일수를 넣는다. 이 값은 선세금 안분 월수와 별개로 보증금 적수에 우선 적용한다.
    임대일수를 생략하면 귀속연도와 계약기간이 겹치는 일수를 쓰고, 계약기간도 생략하면 해당 연도 전체를 쓴다.
    보증금이 바뀌면 시작일·종료일을 모두 포함하는 보증금변동 구간을 입력한다. 보증금_적수를 직접 입력할 때도 건설비를 적용할 수취 일수를 확인한다.
    사업시설을 포함해 전대하면 전대면적비율에 가액비율을 입력한다.
    개인 주택은 housing_rental_income 또는 housing_deemed_rent_income, 법인은 corporate_deemed_rent_income,
    부가가치세는 vat_deemed_rent. 추계 사업소득 계산은 estimated_business_income에 총수입금액을 한 번만 넘긴다.
    결과: 총수입금액, 당기 임대료·선세금·간주임대료, 적용 이자율 및 계약별 계산 내역.
    2027년 귀속: 간주임대료가 생기지 않으면(보증금 없음, 건설비 상당액 이하) 그대로 답하고, 생기면 rate를 넣어야 계산(2027년 이자율 공포 전).
    """
    try:
        result, details, notes = calc_income.commercial_rental_income(year, leases, financial_income, estimated, rate)
    except ValueError as exc:
        return input_error(exc)
    pending = rate is None and result["적용_정기예금이자율"] is None
    out = {
        "결과": result,
        "근거": "소득세법 제24조·제25조제1항, 시행령 제48조제9호·제51조제3항제1호·"
        "제53조제3항제2호·제4항제2호·제5항~제7항, 시행규칙 제21조·제23조",
        "계산": details,
        "판단": [
            {"항목": "신고 방법", "결론": "추계: 건설비·금융수익 미차감" if estimated else "기장: 건설비·금융수익 차감",
             "근거": "소득세법 시행령 제53조제3항·제4항"},
            {"항목": "정기예금이자율", "결론": "입력값 적용" if rate is not None else
             (f"{year}년 귀속 이자율은 공포 전 — 간주임대료가 생기지 않아 쓰지 않음" if pending else f"{year}년 귀속 연도표 적용"),
             "근거": "소득세법 시행규칙 제23조제1항"},
        ],
        "산식": [
            "선세금 당기 귀속액 = 계약 선세금 × 당기 산입 월수 ÷ 전체 산입 월수(원 미만 버림)",
            "간주임대료 = max(0, 차감 후 보증금 적수 × 이자율 ÷ 연일수의 원 미만 버림 − 차감 금융수익)",
            "총수입금액 = 월임대료 + 당기 귀속 선세금 + 간주임대료",
        ],
        "주의": notes,
        "한계": [
            "한 번에 한 임대사업장을 계산합니다. 사업장이 여럿이면 사업장별 계약·금융수익을 나눠 입력하세요.",
            "건설비는 토지가액·재평가차액을 제외하고 자본적 지출을 포함하세요. "
            "1990년 12월 31일 이전 취득·건설 특례가 적용되면 해당 건설비상당액 적수를 직접 입력하세요.",
            "부가가치세 간주임대료(vat_deemed_rent)는 과세기간별로 계산하며 건설비·금융수익 차감이 없습니다.",
            "추계 사업소득은 estimated_business_income에 industry_group='다', "
            "revenues=[{'구분': '매출', '금액': 총수입금액_합계}]로 전달하세요. 임대수입 구성액은 이미 합계에 포함됩니다.",
        ],
    }
    if year == verified2027.YEAR_2027_START.year:
        out["대조"] = [
            verified2027.same("소득세법", "제24조"),
            "소득세법 제25조제1항 — 주택 소형주택 기한(2029.12.31.) 연장만 개정, 비주택 간주임대료 부분은 같음"
            f"(법률 제22151호, 대조일 {verified2027.VERIFIED_ON_TEXT})",
            f"소득세법 시행령 제48조·제51조·제53조, 시행규칙 제21조 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 {verified2027.VERIFIED_ON_TEXT})",
            "소득세법 시행규칙 제23조제1항(정기예금이자율) — 2027년 귀속분 이자율은 공포 전. 간주임대료가 생기는 경우에는 rate를 넣어야 계산",
            verified2027.LIMIT,
        ]
    return out


TOOLS = (
    Tool(
        fn=commercial_rental_income,
        group="income",
        ko="개인 비주택 임대 총수입금액 — 당기 임대료, 선세금 귀속액, 보증금 간주임대료",
        en="Individual non-residential rental income, including allocated prepaid rent and deemed rent on deposits",
        sample={"year": 2024, "leases": [{"보증금": 300_000_000, "건설비": 183_000_000, "임대일수": 182}]},
        options={"annotations": ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False,
        )},
    ),
)
