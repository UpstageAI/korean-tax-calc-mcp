""" 비영업용 승용자동차 소유분 표준세액."""

from datetime import date
from fractions import Fraction
from typing import TYPE_CHECKING, Any

from . import calc_deadline as DL
from .errors import NoYearTable
from .verified2027 import YEAR_2027_START
from .rate_table import year_values
from .inputs import need

# 지방세법 제127조·제151조 및 시행령 제125조제6항.
# 제128조제3항·제4항 산식은 법률 제21308호 부칙 제1조·제16조에 따라 2026년분부터 적용.
# 2026-12-21에 2027년 두 시행본의 제127조·제151조와 시행령 제122조·제123조를 대조.
# 2026-12-26: 제127조·제128조·제150조·제151조(2027-01-01·09-09 시행본)와 시행령 제122조·제123조·제125조(2027-09-16 기준 조회)가
# 2026-12-26 기준 시행본과 글자가 같음을 확인 — 연납 신고납부기간·산식(제128조제3항)과 이자율 100분의 5(시행령 제125조제6항)를 2027년에도 쓴다.
# 제128조제3항·제4항 개정규정은 2026.1.1. 이후 납세의무 성립분부터(법률 제21308호 부칙 제1조·제16조).
_YEAR_TABLE = year_values("vat_local.passenger")
for _rates in _YEAR_TABLE.values():
    _rates["cc_rates"] = tuple(map(tuple, _rates["cc_rates"]))
_PASSENGER_RATES = _YEAR_TABLE[2026]
_PREPAY_PERCENT = year_values("vat_local.prepay_percent")
_LUMP_LIMIT = 100_000      # 제128조제4항: 연세액 10만원 이하
_VERIFIED_2027 = "2026-12-26"
_PREPAY_END_DAYS = {1: 31, 3: 31, 6: 30, 9: 30}


def vehicle_tax(year: int, electric: bool, displacement_cc: int | None,
                age_start: date | None, prepay_month: int | None) -> dict:
    rates = _YEAR_TABLE.get(year)
    if rates is None:
        raise NoYearTable("자동차세 연도표는 2026·2027년분만 지원합니다.")
    if age_start is not None:
        need(age_start.year <= year, "차령기산일은 과세연도 말 이하여야 합니다.")

    verified_2027 = year == YEAR_2027_START.year
    basis = ["지방세법 제128조제1항", "지방세법 제150조제7호·제151조제1항제7호"]
    if verified_2027:
        basis.extend(["지방세법 2027-01-01·09-09 시행본(법률 제21308호·제21901호), "
                      "제21308호 부칙 제1조 및 제21901호 부칙 제1조·제6조",
                      f"지방세법 시행령 대통령령 제36878호 시행본(제122조·제123조·제125조, {_VERIFIED_2027} 조회)"])
    result: dict[str, Any] = {"과세연도": year}
    if electric:
        need(displacement_cc in (None, 0), "전기 승용차는 배기량을 생략하거나 0으로 입력하세요.")
        base = rates["electric_tax"]
        age_rates = (0, 0)
        basis.extend(["지방세법 제127조제1항제3호", "지방세법 시행령 제123조제2호"])
        calculation = ["전기 승용차 정액 100,000원"]
    else:
        need(isinstance(displacement_cc, int) and displacement_cc > 0, "배기량(cc)은 양의 정수여야 합니다.")
        need(age_start is not None, "배기량 기준 차량은 차령기산일이 필요합니다.")
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert age_start is not None  # 바로 위 need에서 확인
        cc_rate = next((rate for limit, rate in rates["cc_rates"] if displacement_cc <= limit), rates["over_rate"])
        base = displacement_cc * cc_rate
        second_age = year - age_start.year + 1
        ages = (second_age - (age_start.month > 6), second_age)
        age_rates = tuple(rates["age_rate"] * max(0, min(age, rates["age_max"]) - 2) for age in ages)
        result.update({"cc당_세액": cc_rate, "제1기_차령": ages[0], "제2기_차령": ages[1]})
        basis.extend(["지방세법 제127조제1항제1호·제2호", "지방세법 시행령 제122조제2항"])
        calculation = [f"{displacement_cc:,}cc × {cc_rate}원 = {base:,}원"]

    first, second = (Fraction(base * (100 - rate), 200) for rate in age_rates)
    annual = first + second
    education_rate = Fraction(rates["education_rate"], 100)
    result.update({
        "경감_전_연세액": base,
        "제1기_경감률(%)": age_rates[0],
        "제2기_경감률(%)": age_rates[1],
        "제1기분_자동차세": int(first),
        "제2기분_자동차세": int(second),
        "자동차세_연세액": int(annual),
        "지방교육세율(%)": rates["education_rate"],
        "지방교육세_연세액": int(annual * education_rate),
        "공제_전_합계": int(annual) + int(annual * education_rate),
    })
    notes_extra = []
    rate_2027_note = (f"2027년 연납·일괄 부과 공제는 {_VERIFIED_2027} 조회 기준 시행본(지방세법 제128조제3항·제4항 2027-01-01·09-09 시행본, 시행령 제125조제6항 이자율 100분의 5)으로 계산했습니다. "
                      "그 뒤 시행령이 개정되면 이자율이 달라질 수 있으니 조문 MCP에서 확인하세요.")
    lump_rate = _PREPAY_PERCENT.get(year)
    if annual <= _LUMP_LIMIT and lump_rate is not None:
        # 제128조제4항: 제1기분을 부과할 때 전액을 부과·징수할 수 있고, 이 경우 제2기분 세액 × 이자율을 공제한 금액이 연세액
        lump_discount = second * Fraction(lump_rate, 100)
        lump_after = annual - lump_discount
        result["제1기_일괄부과_시"] = {
            "공제율(%)": lump_rate,
            "공제액": int(lump_discount),
            "자동차세_연세액": int(lump_after),
            "지방교육세": int(lump_after * education_rate),
            "합계": int(lump_after) + int(lump_after * education_rate),
        }
        calculation.append(f"연세액 10만원 이하 — 제1기분 부과 때 전액을 부과하면 공제 = 제2기분 세액 × {lump_rate}%")
        basis.extend(["지방세법 제128조제4항", "지방세법 시행령 제125조제6항"])
        notes_extra.append("연세액이 10만원 이하라 지방자치단체가 제1기분을 부과할 때 전액을 부과·징수할 수 있습니다(지방세법 제128조제4항 — '할 수 있다'). "
                           "그렇게 부과된 경우의 금액을 '제1기_일괄부과_시'에 함께 냈습니다. 실제로 일괄 부과됐는지는 고지서로 확인하세요.")
        if verified_2027:
            notes_extra.append(rate_2027_note)
    if age_start is not None and age_start.year == year and not electric:
        notes_extra.append("차령기산일이 과세연도 안에 있습니다. 그 해에 신규등록한 차량이면 수시 부과 대상입니다"
                           "(지방세법 제128조제2항제1호 '수시로 부과할 수 있다') — 등록 뒤 기간의 금액은 vehicle_tax_proration으로 확인하세요. 이 결과는 1년 내내 소유한 경우의 금액입니다.")
    calculation.extend([
        f"각 기분은 경감 전 연세액 ÷ 2 × (1 − 경감률). 제1기 {age_rates[0]}%, 제2기 {age_rates[1]}% 경감",
        f"지방교육세는 납부할 자동차세의 {rates['education_rate']}%",
    ])

    if prepay_month is not None:
        need(prepay_month in _PREPAY_END_DAYS, "연납 신고납부월은 1·3·6·9월 중 하나여야 합니다.")
        prepay_rate = _PREPAY_PERCENT.get(year)
        need(prepay_rate is not None,
             f"{year}년 연납 이자율(지방세법 시행령 제125조제6항)과 신고납부기간(지방세법 제128조제3항)을 아직 대조하지 않았습니다. "
             "공제 전 세액은 prepay_month를 생략해 계산하고, 연납 조문은 조문 MCP(korean-tax-mcp)에서 확인하세요.")
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert prepay_rate is not None  # 바로 위 need에서 확인
        year_end = date(year, 12, 31)
        due = date(year, prepay_month, _PREPAY_END_DAYS[prepay_month])
        days = (year_end - due).days
        if prepay_month in (1, 3):
            denominator = (year_end - date(year, 1, 1)).days + 1
            discount_base = annual
            base_name = "연세액"
        else:
            denominator = (year_end - date(year, 6, 30)).days
            discount_base = second
            base_name = "제2기분 세액"
        discount = discount_base * Fraction(days * prepay_rate, denominator * 100)
        annual_after = annual - discount
        applied, roll_note, outside = DL.local_due(due, "연납 신고납부기간 말일")
        result.update({
            "연납_납부기한": applied.isoformat(),
            **({"연납_납부기한(이월 전)": due.isoformat()} if applied != due else {}),
            "연납_공제일수": days,
            "연납_기준일수": denominator,
            "연납_공제율(%)": prepay_rate,
            "자동차세_연납공제액": int(discount),
            "자동차세_공제_후_연세액": int(annual_after),
            "지방교육세_공제_후_연세액": int(annual_after * education_rate),
            "공제_후_연간_합계": int(annual_after) + int(annual_after * education_rate),
        })
        if verified_2027 and rate_2027_note not in notes_extra:
            notes_extra.append(rate_2027_note)
        calculation.append(f"연납 공제 = {base_name} × {days}/{denominator} × {prepay_rate}%")
        if roll_note:
            notes_extra.append(roll_note)
            if prepay_month != 6:        # 6월 연납 공제식에는 일수가 없다(제128조제3항 표)
                alt_days = (year_end - applied).days
                alt_after = annual - discount_base * Fraction(alt_days * prepay_rate, denominator * 100)
                result["달리_볼_때"] = {
                    "보는_방법": f"공제 일수를 넘어간 납부기한({applied.isoformat()})의 다음 날부터 12월 31일까지로 셀 때 — 기본값은 조문에 적힌 말일({due.isoformat()})의 다음 날부터",
                    "연납_공제일수": alt_days,
                    "자동차세_연납공제액": int(annual - alt_after),
                    "자동차세_공제_후_연세액": int(alt_after),
                    "지방교육세_공제_후_연세액": int(alt_after * education_rate),
                    "공제_후_연간_합계": int(alt_after) + int(alt_after * education_rate),
                }
                notes_extra.append(
                    f"연납 공제액은 두 가지로 볼 수 있습니다. 기본값(결과의 `자동차세_연납공제액`)은 조문에 적힌 신고납부기간 말일({due.isoformat()})의 다음 날부터 "
                    f"12월 31일까지 {days}일로 센 금액이고, `달리_볼_때`는 휴일로 넘어간 납부기한({applied.isoformat()})의 다음 날부터 {alt_days}일로 센 금액입니다. "
                    "까닭: 조문은 '납부기한의 다음 날부터'라고만 적고(지방세법 제128조제3항, 시행령 제125조제3항), 기한 특례(지방세기본법 제24조제1항)가 "
                    "공제 계산의 시작점까지 바꾸는지는 조문 원문에 없습니다. 원문이 정하지 않아 조문에 적힌 날짜를 기본값으로 두었습니다. "
                    "실제 공제액과 납부할 금액은 납부서(위택스·지방자치단체)로 확인하세요.")
        if outside:
            notes_extra.append(outside)
        basis.extend(["지방세법 제128조제3항", "지방세법 시행령 제125조제3항·제6항", "법률 제21308호 부칙 제1조·제16조"])

    return {"결과": result, "근거": " · ".join(basis), "계산": calculation, "주의": [
        "연중 계속 소유한 비영업용 승용자동차의 표준 산출세액입니다(그 해에 신규등록한 차량은 수시 부과 대상). 신규등록·말소·승계취득, 비과세·감면 대상 전환, 영업용·비영업용 전환에 따른 수시 부과(지방세법 제128조제2항)와 "
        "일할 계산·환급, 조례 세율(자동차세 제127조제3항, 지방교육세 제151조제2항)·비과세·감면은 적용 범위 밖입니다.",
        "지방교육세는 비영업용 승용자동차 자동차세의 납세의무자가 냅니다. 국가, 지방자치단체, 「초·중등교육법」에 따라 학교를 경영하는 학교법인(목적사업에 직접 사용하는 자동차만)은 "
        "납세의무자에서 빠지므로(지방세법 제150조제7호) 그 경우 지방교육세를 빼고 보세요 — 이 도구는 판정하지 않습니다.",
        "금액은 각각 원 미만을 버려 표시하고, 합계는 표시한 자동차세와 지방교육세를 더한 값입니다. 두 기분 세액의 합과 연세액, 공제액과 공제 후 세액은 각각 버려 1원 차이가 날 수 있습니다. 고지 단계의 10원 미만 끝수 처리는 별도입니다.",
        "연납 납부기한은 신고납부기간 말일이 토·일, 공휴일·대체공휴일이면 그 다음 날입니다(지방세기본법 제24조제1항). 공제 후 연간 합계에는 이미 납부한 기분도 포함됩니다.",
        *notes_extra,
    ]}
