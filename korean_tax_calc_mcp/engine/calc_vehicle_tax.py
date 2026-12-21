""" 비영업용 승용자동차 소유분 표준세액."""

from datetime import date
from fractions import Fraction

from .errors import NoYearTable
from .inputs import need

# 지방세법 제127조·제151조 및 시행령 제125조제6항.
# 제128조제3항·제4항 산식은 법률 제21308호 부칙 제1조·제16조에 따라 2026년분부터 적용.
_PASSENGER_RATES = {
    "cc_rates": ((1000, 80), (1600, 140)),
    "over_rate": 200,
    "electric_tax": 100_000,
    "age_rate": 5,
    "age_max": 12,
    "education_rate": 30,
}
# 2026-12-21에 2027년 두 시행본의 제127조·제151조와 시행령 제122조·제123조를 대조.
# 2027년 연납 기한과 공제일수는 확인 전이다.
_YEAR_TABLE = {2026: _PASSENGER_RATES, 2027: _PASSENGER_RATES}
_PREPAY_PERCENT = {2026: 5}
_PREPAY_END_DAYS = {1: 31, 3: 31, 6: 30, 9: 30}


def vehicle_tax(year: int, electric: bool, displacement_cc: int | None,
                age_start: date | None, prepay_month: int | None) -> dict:
    rates = _YEAR_TABLE.get(year)
    if rates is None:
        raise NoYearTable("자동차세 연도표는 2026·2027년분만 지원합니다.")
    if age_start is not None:
        need(age_start.year <= year, "차령기산일은 과세연도 말 이하여야 합니다.")

    basis = ["지방세법 제128조제1항", "지방세법 제150조제7호·제151조제1항제7호"]
    if year == 2027:
        basis.extend(["지방세법 2027-01-01·09-09 시행본(법률 제21308호·제21901호), "
                      "제21308호 부칙 제1조 및 제21901호 부칙 제1조·제6조",
                      "지방세법 시행령 대통령령 제36878호 시행본 (2026-12-21 확인)"])
    result = {"과세연도": year}
    if electric:
        need(displacement_cc in (None, 0), "전기 승용차는 배기량을 생략하거나 0으로 입력하세요.")
        base = rates["electric_tax"]
        age_rates = (0, 0)
        basis.extend(["지방세법 제127조제1항제3호", "지방세법 시행령 제123조제2호"])
        calculation = ["전기 승용차 정액 100,000원"]
    else:
        need(isinstance(displacement_cc, int) and displacement_cc > 0, "배기량(cc)은 양의 정수여야 합니다.")
        need(age_start is not None, "배기량 기준 차량은 차령기산일이 필요합니다.")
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
        "공제_전_합계": int(annual * (1 + education_rate)),
    })
    calculation.extend([
        f"각 기분은 경감 전 연세액 ÷ 2 × (1 − 경감률). 제1기 {age_rates[0]}%, 제2기 {age_rates[1]}% 경감",
        f"지방교육세는 납부할 자동차세의 {rates['education_rate']}%",
    ])

    if prepay_month is not None:
        need(prepay_month in _PREPAY_END_DAYS, "연납 신고납부월은 1·3·6·9월 중 하나여야 합니다.")
        prepay_rate = _PREPAY_PERCENT.get(year)
        need(prepay_rate is not None,
             f"{year}년 연납 기한과 공제일수는 미확인입니다. 공제 전 세액은 prepay_month를 생략해 계산하세요.")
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
        result.update({
            "연납_납부기한": due.isoformat(),
            "연납_공제일수": days,
            "연납_기준일수": denominator,
            "연납_공제율(%)": prepay_rate,
            "자동차세_연납공제액": int(discount),
            "자동차세_공제_후_연세액": int(annual_after),
            "지방교육세_공제_후_연세액": int(annual_after * education_rate),
            "공제_후_연간_합계": int(annual_after * (1 + education_rate)),
        })
        calculation.append(f"연납 공제 = {base_name} × {days}/{denominator} × {prepay_rate}%")
        basis.extend(["지방세법 제128조제3항", "지방세법 시행령 제125조제3항·제6항", "법률 제21308호 부칙 제1조·제16조"])

    return {"결과": result, "근거": " · ".join(basis), "계산": calculation, "주의": [
        "연중 계속 소유를 전제로 한 표준 산출세액입니다. 신규·이전·말소 일할 부과 및 환급, 조례 세율·비과세·감면은 적용 범위 밖입니다.",
        "금액은 각각 원 미만을 버려 표시합니다. 고지 단계의 10원 미만 끝수 처리와 10만원 이하 자동차세의 제1기 일괄 부과는 별도입니다.",
        "연납은 법 조문에 적힌 월말 기한을 기준으로 계산합니다. 공제 후 연간 합계에는 이미 납부한 기분도 포함됩니다.",
    ]}
