"""차량 유상승계취득의 표준세율 계산. 원문은 tests/fixtures/vehicle_acquisition."""

from datetime import date

from .exact import trunc_won
from .rounding import LOCAL_ROUNDING_BASIS, ROUNDING_BASIS, pay_amount

_START = date(2026, 1, 1)
_END = date(2026, 12, 31)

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
) -> dict:
    result = {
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
    out = {"결과": result, "근거": [], "as_of": acquired_on.isoformat()}

    review = []
    if not _START <= acquired_on <= _END:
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

    result["적용_규칙_시행구간"] = {"시작일": _START.isoformat(), "종료일": _END.isoformat()}
    rate, subparagraph, decree_paragraph = rate_rule
    rate_basis = f"{_LOCAL} 제12조제1항제2호{subparagraph}, {_DECREE} 제23조{decree_paragraph}"
    out["근거"] = [_VALUE, _STANDARD, _EXCEPTION, rate_basis, _MINIMUM, _EDUCATION, _RURAL_EXEMPT]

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
    if required:
        result["필요한_추가_입력"] = list(dict.fromkeys(required))
        return out

    if acquisition_price is None or acquisition_price < standard_value:
        tax_base, adopted, evidence = standard_value, "시가표준액", standard_value_basis
    else:
        tax_base, adopted, evidence = acquisition_price, "사실상취득가격", price_basis
    tax = 0 if tax_base <= _MINIMUM_EXEMPT_WON else trunc_won(tax_base, rate, div=1000)
    result.update({
        "상태": "계산 완료",
        "과세표준": tax_base,
        "채택_가액_종류": adopted,
        "채택_가액_근거": evidence.strip(),
        "세율": rate / 1000,
        "취득세": tax,
        "면세점_적용": tax_base <= _MINIMUM_EXEMPT_WON,
        "지방교육세": {"상태": "비적용", "금액": 0, "근거": _EDUCATION},
        "농어촌특별세": {"상태": "비적용", "금액": 0, "근거": _RURAL_EXEMPT},
        "납부_합계": pay_amount(tax),
    })
    out["끝수"] = f"{LOCAL_ROUNDING_BASIS}, {ROUNDING_BASIS}"
    return out
