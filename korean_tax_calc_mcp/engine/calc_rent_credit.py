"""근로자 월세액 세액공제(조세특례제한법 제95조의2)."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from . import errors
from .rate_table import rate_bounds, select_rate, year_values

@dataclass(frozen=True)
class RentCreditRule:
    gross_pay_limit: int = 80_000_000
    comprehensive_income_limit: int = 70_000_000
    high_rate_gross_pay_limit: int = 55_000_000
    high_rate_income_limit: int = 45_000_000
    standard_rate: int = 15
    high_rate: int = 17
    rent_limit: int = 10_000_000
    home_value_limit: int = 400_000_000
    large_family_area_limit: int | None = None


# 법제처 시행본 대조 기준일: 2024.12.31., 2025.12.31., 2026.12.3.
# 법률 제19936호 부칙 제1조·제15조(2024.1.1. 이후 지급분).
# 법률 제21223호 부칙 제1조·제17조(2026.1.1. 이후 지급분).
# 대통령령 제36127호 개정 제95조제2항제1호·제5항(다자녀·배우자).
# 2027: 법률 제22152호(2026.12.22. 공포, 2027.1.1. 시행) — 제1항 단서·제2항 후단 한도 1천만원 → 1천400만원(부칙 제55조: 시행 전 지급분은 종전),
# 제1항제2호 신설(대통령령으로 정하는 청년인 근로자가 2027.1.1.~2029.12.31. 지급하는 월세액 17%). 나머지 금액 기준은 그대로.
# 시행령 제95조는 2027.1.1. 시행본이 2026.12.3. 시행본과 같음(대조일 2026-12-24) — 청년의 범위를 정한 규정은 아직 없음.
RULES = {year: RentCreditRule(**values) for year, values in year_values("vat_local.rent_credit").items()}
SPOUSE_EXTRA_FROM = rate_bounds("vat_local.rent_spouse")[0]
VERIFIED_2027 = [
    "조세특례제한법 제95조의2 — 2027.1.1. 시행본: 월세액 한도 1천400만원, 청년 17%(제1항제2호) 신설, 그 밖의 요건·공제율은 2026 시행본과 같음"
    "(대조: 법률 제22152호 2026.12.22. 공포, 부칙 제55조, 대조일 2026-12-24)",
    "조세특례제한법 시행령 제95조 — 2027.1.1. 시행본이 2026.12.3. 시행본과 같음(대조일 2026-12-24). 대조일 뒤 공포되는 개정은 반영 전",
]


def rent_tax_credit(
    *,
    year: int,
    gross_pay: int,
    comprehensive_income: int,
    annual_rent: int,
    homeless_household: bool,
    eligible_claimant: bool,
    eligible_dwelling_type: bool,
    exclusive_area: Decimal,
    standard_value: int,
    address_matches: bool,
    eligible_contract_holder: bool,
    attached_land_within_limit: bool,
    rural_area_exception: bool,
    dependent_children: int,
    head_claimed_rent: int | None,
    spouse_conditions_met: bool,
    youth: bool = False,
) -> dict:
    rule = RULES.get(year)
    if rule is None:
        raise errors.OutOfRange("월세액 세액공제는 2024~2027 귀속만 지원합니다.")
    youth_rule = select_rate("vat_local.rent_youth", int(year)) is not None
    spouse_rule = select_rate("vat_local.rent_spouse", int(year)) is not None
    if youth and not youth_rule:
        raise errors.OutOfRange("youth(청년 17%)는 2027.1.1. 이후 지급분부터입니다(법률 제22152호 제95조의2제1항제2호).")
    if min(gross_pay, annual_rent, standard_value, dependent_children) < 0 or exclusive_area <= 0:
        raise ValueError("총급여·월세액·기준시가·자녀 수는 0 이상이고 전용면적은 0보다 커야 합니다.")
    if head_claimed_rent is not None and (not spouse_rule or head_claimed_rent <= 0):
        raise ValueError("2026 귀속부터의 추가 공제 신청 배우자만 head_claimed_rent에 세대주 월세액을 양수로 넣으세요.")

    area_limit = 100 if rural_area_exception else 85
    if rule.large_family_area_limit is not None and dependent_children >= 3:
        area_limit = rule.large_family_area_limit

    if exclusive_area > area_limit and standard_value == 0:
        raise ValueError("전용면적 기준을 초과하면 주택 기준시가를 입력하세요.")

    reasons = []
    if not homeless_household:
        reasons.append("과세기간 종료일 현재 무주택 세대 요건 미충족")
    if not eligible_claimant:
        reasons.append("세대주·세대원·외국인 등 신청인 요건 미충족")
    if gross_pay == 0 or gross_pay > rule.gross_pay_limit:
        reasons.append("근로소득이 없거나 총급여액 8,000만 원 초과")
    if comprehensive_income > rule.comprehensive_income_limit:
        reasons.append("종합소득금액 7,000만 원 초과")
    if not eligible_dwelling_type:
        reasons.append("공제 대상 주택 유형 요건 미충족")
    if exclusive_area > area_limit and standard_value > rule.home_value_limit:
        reasons.append("주택 규모와 기준시가 요건 모두 미충족")
    if not address_matches:
        reasons.append("임대차계약증서와 주민등록 등 주소 불일치")
    if not eligible_contract_holder:
        reasons.append("거주자 또는 해당 기본공제대상자가 계약을 체결해야 함")
    if not attached_land_within_limit:
        reasons.append("주택 부수토지 면적 요건 미충족")

    limit = rule.rent_limit
    if head_claimed_rent is not None:
        if not spouse_conditions_met:
            reasons.append("세대주와 다른 시·군·자치구 및 동거 친족 무주택 요건 미충족")
        limit = max(0, limit - head_claimed_rent)

    rate = 0
    if not reasons:
        high_rate_applies = (gross_pay <= rule.high_rate_gross_pay_limit
                             and comprehensive_income <= rule.high_rate_income_limit)
        if youth and not high_rate_applies:
            # 제1항제2호: 공제율(15%·17%)이 '대통령령으로 정하는 청년'인지에 달렸는데 그 대통령령이 없다 — 이 경우만 계산하지 않는다
            return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["youth=true — 청년 17%(조세특례제한법 제95조의2제1항제2호, 2027.1.1.~2029.12.31. 지급분)는 '대통령령으로 정하는 청년'이 대상인데, "
                           "대조일(2026-12-24) 현재 그 범위를 정한 시행령이 공포되지 않음(시행령 제95조 2027.1.1. 시행본에 규정 없음). "
                           "총급여 5,500만원·종합소득금액 4,500만원 이하이면 청년 여부와 관계없이 17%이고, 그 밖에는 youth=false로 15% 금액을 볼 수 있음"],
                    "근거": VERIFIED_2027}, errors.OUT_OF_RANGE)
        rate = rule.high_rate if high_rate_applies else rule.standard_rate
    eligible_rent = min(annual_rent, limit) if not reasons else 0
    result = {
        "귀속연도": year,
        "요건충족": not reasons,
        "미충족사유": reasons,
        "연간월세액": annual_rent,
        "법정월세액한도": rule.rent_limit,
        "적용월세액한도": limit,
        "공제대상월세액": eligible_rent,
        "공제율": rate / 100,
        "월세액세액공제": eligible_rent * rate // 100,
        "전용면적기준": area_limit,
        "기준시가한도": rule.home_value_limit,
    }

    law = "조세특례제한법 제95조의2제1항 및 법률 제19936호 부칙 제1조·제15조"
    if youth_rule:
        law = "조세특례제한법 제95조의2제1항(법률 제22152호, 2026.12.22. 개정 — 한도 1천400만원, 부칙 제55조)"
    decree = "조세특례제한법 시행령 제95조제1항부터 제4항까지"
    if spouse_rule:
        decree += " 및 대통령령 제36127호 부칙 제1조"
    basis = [law, decree, "주택법 제2조제6호"]
    if head_claimed_rent is not None:
        basis += [
            "조세특례제한법 제95조의2제2항, 법률 제21223호 부칙 제1조·제17조"
            + ("(합계 한도 1천400만원 — 법률 제22152호)" if youth_rule else ""),
            "조세특례제한법 시행령 제95조제5항",
        ]
    out: dict[str, Any] = {
        "결과": result,
        "산식": f"{eligible_rent:,}원 × {rate}% (원 미만 절사)",
        "근거": basis,
        "주의": ["종합소득산출세액과 다른 공제를 반영하기 전의 월세액 세액공제 계산액입니다."],
    }
    if youth_rule:
        out["대조"] = list(VERIFIED_2027)
        if not reasons and rate == rule.standard_rate:
            out["주의"].append("대통령령으로 정하는 청년인 근로자가 2027~2029년에 지급하는 월세는 17%(제1항제2호) — 청년의 범위를 정한 시행령은 대조일 현재 공포 전이라 15%로 계산함")
    return out
