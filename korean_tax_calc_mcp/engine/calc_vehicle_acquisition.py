"""차량 유상승계취득의 표준세율 계산. 원문은 tests/fixtures/vehicle_acquisition."""

from datetime import date
from typing import TYPE_CHECKING, Any, NamedTuple

from .rate_table import rate_bounds, select_rate, year_values
from .exact import trunc_won
from .rounding import LOCAL_ROUNDING_BASIS, ROUNDING_BASIS, pay_amount
from . import verified2027 as V27

_START, _END = rate_bounds("vat_acquisition.vehicle_scope")
# 2027년 취득분: 지방세법 2027.1.1. 시행본은 제93조·제103조의3만 달라지고(가상자산소득·국외전출 관련) 취득세 조문은 그대로다.
# 농어촌특별세법(법률 제22147호)은 제4조제4호·제11호의2만, 지방세특례제한법(법률 제22158호)은 제8조·제13조·제35조의2·제129조·제131조의2만 바뀜.
_2027_BASIS = "2027년 취득분 대조: " + "; ".join([
    "지방세법 제4조·제9조·제10조~제10조의5·제12조~제15조·제17조·제124조·제150조·제151조 — 2027.1.1. 시행본이 2026 시행본과 같음"
    f"(2027.1.1. 시행본은 제93조·제103조의3만 달라짐, 대조일 {V27.VERIFIED_ON_TEXT})",
    V27.no_pending("지방세법 시행령", "제4조·제4조의3·제18조~제18조의4·제23조"),
    V27.same("농어촌특별세법", "제4조제10호의2·제12호"),
    V27.same("지방세특례제한법", "제22조의2·제177조의2"),
    V27.no_pending("지방세특례제한법 시행령"),
]) + ". " + V27.LIMIT

_LOCAL = "지방세법(2026-01-01 시행, 법률 제21308호)"
_DECREE = "지방세법 시행령(2026-01-01 시행, 대통령령 제36043호)"
_RURAL = "농어촌특별세법(2026-01-01 적용, 2025-01-01 시행 법률 제20615호 제4조제10호의2, 2026년 개정본 같은 문언)"
_VALUE = f"{_LOCAL} 제10조·제10조의3제1항·제10조의5제1항제2호, {_DECREE} 제18조제1항·제2항"
_STANDARD = f"{_LOCAL} 제4조제2항·제10조의5제1항제2호, {_DECREE} 제4조제1항제3호·제4조의3"
_EXCEPTION = f"{_LOCAL} 제10조의5제2항, {_DECREE} 제18조의3제1항·제2항"
_EDUCATION = f"{_LOCAL} 제150조제1호·제7호, 제151조제1항제1호·제7호"
_RURAL_EXEMPT = f"{_RURAL}, {_LOCAL} 제124조"
_MINIMUM = f"{_LOCAL} 제17조제1항"
_MINIMUM_EXEMPT_WON = 500_000

# 표준세율은 천분율. 차종과 용도는 시행령 제23조에 따라 확인한 값이다.
_RATES = {
    ("승용", "비영업용"): (70, "가목 본문", "제1항"),
    ("경형 승용", "비영업용"): (40, "가목 단서", "제1항·제2항"),
    ("기타 자동차", "비영업용"): (50, "다목1) 본문", "제4항"),
    ("경형 기타 자동차", "비영업용"): (40, "다목1) 단서", "제2항·제4항"),
    ("승용", "영업용"): (40, "다목2)", "제5항"),
    ("경형 승용", "영업용"): (40, "다목2)", "제2항·제5항"),
    ("기타 자동차", "영업용"): (40, "다목2)", "제5항"),
    ("경형 기타 자동차", "영업용"): (40, "다목2)", "제2항·제5항"),
}


class FamilyReliefRule(NamedTuple):
    two_child_percent: int
    two_child_cap: int
    three_child_cap: int
    full_exemption_threshold: int
    limited_exemption_percent: int


# 법률 제20632호 부칙 제1조·제2조. 두 자녀 경감은 2025년 이후 납세의무 성립분.
# 제22조의2의 일몰은 2027년 말이나 일반 매매 세율과 함께 검증한 연도만 계산한다.
# 2027: 제22조의2제1항~제3항 문언(2027.12.31.까지 취득·등록)이 2026 시행본과 같음 — 법률 제22158호 대조.
_FAMILY_RULES = {year: FamilyReliefRule(**values) for year, values in year_values("vat_acquisition.vehicle_family").items()}
_FAMILY_RULE_2026 = _FAMILY_RULES[2026]
_FAMILY_BASIS = "지방세특례제한법 제22조의2제1항·제2항, 제177조의2제1항, 법률 제20632호 부칙 제1조·제2조"
_FAMILY_RURAL = "농어촌특별세법 제4조제12호 및 같은 법 시행령 제4조제7항제5호"


def _family_reduction(tax: int, family: str, vehicle: str, rule: FamilyReliefRule) -> tuple[int, str]:
    # 취득세 신고서(지방세법 시행규칙 별지 제3호)는 원 단위 감면세액을 산출세액에서 차감한다.
    capped = vehicle == "그 밖의 승용"
    if family == "2자녀":
        reduction = trunc_won(tax, rule.two_child_percent, div=100)
        if capped:
            return min(reduction, rule.two_child_cap), "50% 경감, 70만원 한도"
        return reduction, "50% 경감"
    if capped:
        return min(tax, rule.three_child_cap), "140만원 한도 감면"
    if tax <= rule.full_exemption_threshold:
        return tax, "200만원 이하 전액 면제"
    return trunc_won(tax, rule.limited_exemption_percent, div=100), "최소납부세제 적용, 85% 감면"


def calculate(
    acquired_on: date,
    cause: str,
    vehicle_type: str,
    use: str,
    acquisition_price: int | None,
    standard_value: int | None,
    price_basis: str | None,
    standard_value_basis: str | None,
    price_reported: bool | None,
    standard_case: bool | None,
    confirmed_family_relief: str | None = None,
    relief_vehicle_class: str | None = None,
) -> dict:
    result: dict[str, Any] = {
        "상태": "입력 확인 필요",
        "과세표준": None,
        "채택_가액_종류": None,
        "채택_가액_근거": None,
        "세율": None,
        "취득세": None,
        "지방교육세": {"상태": "판정 필요", "금액": None},
        "농어촌특별세": {"상태": "판정 필요", "금액": None},
        "납부_합계": None,
        "필요한_추가_입력": [],
        "확인할_조": [],
        "적용_규칙_시행구간": None,
    }
    out: dict[str, Any] = {"결과": result, "근거": [], "as_of": acquired_on.isoformat()}

    out["감면_요건_확인"] = {
        "서버": "korean-tax-mcp", "도구": "law_article", "law_name": "지방세특례제한법",
        "article": "22의2", "as_of": acquired_on.strftime("%Y%m%d"),
        "안내": "취득일 기준 자녀 수·양육 목적·등록 명의·기존 감면 차량·차종 및 추징 요건을 확인하세요.",
    }

    review: list[str] = []
    if select_rate("vat_acquisition.vehicle_scope", acquired_on) is None:
        review.extend([_VALUE, _STANDARD, f"{_LOCAL} 제12조제1항제2호", _EDUCATION, _RURAL_EXEMPT])
    if cause.strip() != "매매":
        review.extend([f"{_LOCAL} 제10조의2·제10조의5", f"{_DECREE} 제18조의3·제18조의4"])
    rate_rule = _RATES.get((vehicle_type.strip(), use.strip()))
    if rate_rule is None:
        review.extend([f"{_LOCAL} 제12조제1항제2호", f"{_DECREE} 제23조"])
    if standard_case is False:
        review.extend([_EXCEPTION, f"{_LOCAL} 제9조·제13조·제14조·제15조", _EDUCATION,
                       "지방세특례제한법의 해당 차량 감면 조항", "농어촌특별세법 제4조·제5조"])
    if review:
        result["상태"] = "지원 범위 밖"
        result["확인할_조"] = list(dict.fromkeys(review))
        return out

    result["적용_규칙_시행구간"] = {"시작일": date(acquired_on.year, 1, 1).isoformat(),
                             "종료일": date(acquired_on.year, 12, 31).isoformat()}
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert rate_rule is not None  # None이면 위 review에 담겨 이미 반환됨
    rate, subparagraph, decree_paragraph = rate_rule
    rate_basis = f"{_LOCAL} 제12조제1항제2호{subparagraph}, {_DECREE} 제23조{decree_paragraph}"
    out["근거"] = [_VALUE, _STANDARD, _EXCEPTION, rate_basis, _MINIMUM, _EDUCATION, _RURAL_EXEMPT]
    if V27.in_2027(acquired_on):
        out["근거"].append(_2027_BASIS)

    required = result["필요한_추가_입력"]
    if standard_case is None:
        required.append("standard_case")
    if price_reported is not False:
        if acquisition_price is None:
            required.extend(["acquisition_price", "price_basis"])
            if price_reported is None:
                result["입력_안내"] = "신고가액이 실제로 없으면 price_reported=false를 입력하세요."
        elif not (price_basis or "").strip():
            required.append("price_basis")
    elif acquisition_price is not None:
        result["입력_안내"] = "신고가액과 신고가액 없음이 함께 입력되었습니다. 가액 또는 신고 여부를 정정하세요."
        required.extend(["acquisition_price", "price_reported"])
    if standard_value is None:
        required.append("standard_value")
    if not (standard_value_basis or "").strip():
        required.append("standard_value_basis")
    if confirmed_family_relief or relief_vehicle_class:
        if confirmed_family_relief not in ("2자녀", "3자녀 이상"):
            required.append("confirmed_family_relief")
        passenger = vehicle_type.strip() in ("승용", "경형 승용")
        eligible_classes = ("그 밖의 승용", "7~10인승 승용") if passenger else ("15인승 이하 승합", "1톤 이하 화물")
        if relief_vehicle_class not in eligible_classes:
            required.append("relief_vehicle_class")
            result["감면_차종_안내"] = list(eligible_classes)
    if required:
        result["필요한_추가_입력"] = list(dict.fromkeys(required))
        return out

    # standard_value·standard_value_basis는 위에서 None/공백이면 필요한_추가_입력에 담겨 이미 반환됨
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert standard_value is not None and standard_value_basis is not None
    evidence: str | None
    if acquisition_price is None or acquisition_price < standard_value:
        tax_base, adopted, evidence = standard_value, "시가표준액", standard_value_basis
    else:
        tax_base, adopted, evidence = acquisition_price, "사실상취득가격", price_basis
    tax = 0 if tax_base <= _MINIMUM_EXEMPT_WON else trunc_won(tax_base, rate, div=1000)
    rural_basis = _RURAL_EXEMPT
    if confirmed_family_relief:
        before_relief = tax
        # confirmed_family_relief가 참이면 relief_vehicle_class가 허용 목록에 없을 때 위에서 이미 반환됨
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert relief_vehicle_class is not None
        reduction, method = _family_reduction(
            tax, confirmed_family_relief, relief_vehicle_class, _FAMILY_RULES[acquired_on.year],
        )
        tax -= reduction
        result.update({
            "감면_전_취득세": before_relief, "감면액": reduction,
            "감면_후_취득세": tax, "감면_계산": method, "감면_구분": confirmed_family_relief,
            "감면_차종": relief_vehicle_class,
        })
        rural_basis = f"{_RURAL_EXEMPT}, {_FAMILY_RURAL}"
        out["근거"].extend([_FAMILY_BASIS, _FAMILY_RURAL])
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert evidence is not None  # 사실상취득가격 쪽은 price_basis가 공백 아님이 위에서 확인됨
    result.update({
        "상태": "계산 완료",
        "과세표준": tax_base,
        "채택_가액_종류": adopted,
        "채택_가액_근거": evidence.strip(),
        "세율": rate / 1000,
        "취득세": tax,
        "면세점_적용": tax_base <= _MINIMUM_EXEMPT_WON,
        "지방교육세": {"상태": "비적용", "금액": 0, "근거": _EDUCATION},
        "농어촌특별세": {"상태": "비적용", "금액": 0, "근거": rural_basis},
        "납부_합계": pay_amount(tax),
    })
    out["끝수"] = f"{LOCAL_ROUNDING_BASIS}, {ROUNDING_BASIS}"
    return out
