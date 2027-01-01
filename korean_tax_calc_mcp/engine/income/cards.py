"""신용카드 소득공제 도구의 연도표와 원장·집계 입력, 최저사용금액 및 한도 계산을 담는다."""

from fractions import Fraction

from .. import errors
from ..exact import exact as _x, floor_won as _floor
from ..inputs import supported_year
from ..rate_table import rate_rows, rate_years
from . import card_basis
from ._data import income_value


# 제126조의2 귀속연도별 기본한도(만원), 전통시장·대중교통 공제율(%), 증가분 공제율(%).
def _card_year_rules():
    rules = {}
    for year in rate_years("income_cards.annual"):
        row = income_value("income_cards.annual", year)
        rules[year] = (tuple(row["기본한도_만원"]), row["시장율"], row["교통율"], row["증가율"])
    return rules


_CARD_YEAR_RULES = _card_year_rules()
CARD_YEAR_MAX = max(_CARD_YEAR_RULES)
CARD_TRANSIT_UNTIL = max(y for y, rule in _CARD_YEAR_RULES.items() if rule[2] is not None)     # 대중교통이용분 구분은 2026.12.31. 사용분까지
CARD_VERIFIED_2027 = [
    "조세특례제한법 제126조의2제2항·제11항 — 2027.1.1. 이후 사용분: 대중교통이용분 구분 삭제(결제수단별 15%·30%), 문화체육사용분 30%를 총급여와 관계없이 적용, "
    "추가한도는 전통시장·문화체육 합계 100만원(총급여 7천만원 이하 200만원)(대조: 법률 제22152호 2026.12.22. 공포, 부칙 제68조, 대조일 2026-12-24)",
    "제126조의2제1항(최저사용금액 25%)·제10항(기본한도·자녀등 가산) — 2027.1.1. 시행본이 2026 시행본과 같음(같은 대조)",
    "대조일 뒤에 공포되는 개정(통상 2~3월의 시행령 개정 포함)은 반영 전 — korean-tax-mcp law_article(as_of=해당일)로 확인",
]

# (구분, 집계 키 접미사, 시작월, 종료월, 공제율). 원장과 집계의 기간 구획을 공유한다.
_CARD_PERIODS = {row.start: tuple(tuple(period) for period in row.value)
                 for row in rate_rows("income_cards.periods") if row.value}
_CARD_CULTURE_START = {}
for _category in ("도서공연", "박물관미술관", "신문", "영화관", "체육시설"):
    _start = rate_rows("income_cards." + _category)[0].start
    _CARD_CULTURE_START[_category] = (_start.year, _start.month)
_CARD_EXCLUDED = {
    "신차", "국외사용", "세금공과금", "보험료", "학교교육비", "상품권",
    "리스", "금융수수료", "월세세액공제", "기부금세액공제", "면세점",
    "사업비용", "체육강습입회비",
}
_CARD_SPECIAL = ("전통시장", "대중교통", "문화체육")
_CARD_MILLION = 1_000_000


def _card_error(problem, needed):
    return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": [problem], "필요 입력": [needed]})


def _card_item_bucket(item, year, culture_allowed):
    """검증한 원장 한 줄을 (집계 키, 인정 금액, 제외 사유)로 변환한다."""
    user = item.get("사용자", "본인")
    nature = item.get("항목성격", "일반")
    category = item.get("구분", "일반")
    method = item.get("수단")
    amount = item.get("금액")
    month = item.get("사용월")
    for key, value, choices in (
        ("사용자", user, ("본인", "배우자", "직계존속", "직계비속", "형제자매", "기타")),
        ("항목성격", nature, ("일반", "병원비", "취학전학원", "교복", "중고차", *_CARD_EXCLUDED)),
        ("구분", category, ("일반", "전통시장", "대중교통", *_CARD_CULTURE_START)),
        ("수단", method, ("신용카드", "직불카드", "현금영수증", "선불카드")),
    ):
        if value not in choices:
            raise ValueError(f"{key}은(는) 다음 중 하나여야 합니다. {', '.join(sorted(choices))}")
    if type(amount) is not int or amount < 0:
        raise ValueError("금액은 0 이상의 정수여야 합니다")
    if month is not None and (type(month) is not int or not 1 <= month <= 12):
        raise ValueError("사용월은 1~12 사이 정수여야 합니다")
    for key in ("사용자_소득초과", "타인_기본공제"):
        if type(item.get(key, False)) is not bool:
            raise ValueError(f"{key}는 참 또는 거짓이어야 합니다")
    if "설명" in item and not isinstance(item["설명"], str):
        raise ValueError("설명은 문자열이어야 합니다")

    if user in ("형제자매", "기타"):
        return None, 0, f"{user} 사용분은 공제 대상 아님(제126조의2③)"
    if item.get("사용자_소득초과") or item.get("타인_기본공제"):
        return None, 0, "가족 합산 요건 미충족(소득 요건 또는 타인 기본공제)"
    if nature in _CARD_EXCLUDED or (nature == "중고차" and income_value("income_cards.used_car_excluded", year)):
        return None, 0, f"{nature} 사용분은 해당 연도 공제 대상 아님"
    if nature == "중고차":
        amount = _floor(_x(amount) * 10 / 100)
    if not amount:
        return None, 0, None

    start = _CARD_CULTURE_START.get(category) if culture_allowed else None
    group = "문화체육" if start is not None and year >= start[0] else category
    periods = _CARD_PERIODS.get(year, ())
    month_required = (
        income_value("income_cards.all_months", year)
        or any(period_group == group for period_group, *_ in periods)
        or (start is not None and start[0] == year and start[1] > 1)
    )
    if month is None and month_required:
        raise ValueError(f"{year}년 {category} 사용분은 시기별 공제율·도입 시기가 달라 사용월(1~12)이 필수입니다")
    if ((category == "대중교통" and year > CARD_TRANSIT_UNTIL)
            or (category not in ("전통시장", "대중교통") and (start is None or (year, month or 1) < start))):
        group = "신용카드" if method == "신용카드" else "직불현금"
    for period_group, suffix, first, last, _ in periods:
        if group == period_group and month is not None and first <= month <= last:
            return group + suffix, amount, None
    return group, amount, None


def _card_summary(year, summary, amounts, periods, culture_allowed, warnings):
    if not isinstance(summary, dict):
        return _card_error("summary는 집계 객체여야 합니다", "summary")
    for key, value in summary.items():
        if key == "대중교통" and year > CARD_TRANSIT_UNTIL:
            return _card_error("2027년 사용분부터 대중교통이용분 구분이 없습니다(제126조의2제2항제2호 삭제, 법률 제22152호) — 결제수단에 따라 신용카드 또는 직불현금에 더해 입력하세요",
                               ", ".join(amounts))
        if key not in amounts:
            return _card_error(f"{year}년 summary에서 사용할 수 없는 키입니다. {key}", ", ".join(amounts))
        if type(value) is not int or value < 0:
            return _card_error(f"summary의 {key} 금액은 0 이상의 정수여야 합니다", f"summary.{key}")
        if key.startswith("문화체육") and value and not culture_allowed:
            return _card_error("문화체육 특례 미적용분은 결제수단별로 입력하세요", "신용카드 또는 직불현금 사용액")
        amounts[key] = value
    if income_value("income_cards.all_months", year) and not any(amounts[g + s] for g, s, *_ in periods):
        warnings.append("2020년 기본 키는 1~2월 및 8~12월분입니다. 3~7월분은 기간 키에 나누어 입력하세요.")
    if income_value("income_cards.market_growth", year) and amounts["대중교통"] and not amounts["대중교통_하반기"]:
        warnings.append("2022년 대중교통 기본 키는 1~6월분입니다. 7~12월분은 대중교통_하반기에 입력하세요.")
    if income_value("income_cards.spring_increase", year) and any(
        amounts[g] and not amounts[g + s] for g, s, *_ in periods
    ):
        warnings.append("2023년 전통시장·문화체육 기본 키는 1~3월분입니다. 4~12월분은 해당 기간 키에 입력하세요.")


def _card_items(year, items, amounts, culture_allowed, excluded):
    if not isinstance(items, list):
        return _card_error("items는 항목 목록이어야 합니다", "items")
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict):
            return _card_error(f"items {index}번째 항목은 객체여야 합니다", "items")
        try:
            key, amount, reason = _card_item_bucket(item, year, culture_allowed)
        except ValueError as exc:
            needed = "해당 항목의 사용월 (1~12)" if "필수입니다" in str(exc) else f"items {index}번째 항목"
            return _card_error(str(exc), needed)
        if reason:
            excluded.append({"설명": item.get("설명", item.get("항목성격", "사용분")),
                             "금액": item["금액"], "사유": reason})
        elif key is not None:
            amounts[key] += amount


def _card_threshold_reduction(threshold, amounts, rates):
    remaining = threshold
    reduction = Fraction(0)
    for key, rate in sorted(rates.items(), key=lambda bucket: bucket[1]):
        take = min(remaining, amounts[key])
        reduction += _x(take) * rate / 100
        remaining -= take
    return reduction


def _card_base_limit(year, gross_pay, low_pay, limits, eligible_children, warnings):
    pay_band = 0 if low_pay else 1 if gross_pay <= 120_000_000 else 2
    base_limit = limits[pay_band] * 10_000
    pay_cap = income_value("income_cards.pay_cap", year)
    if pay_cap == "전체" or (pay_cap == "저급여" and low_pay):
        base_limit = min(base_limit, _floor(_x(gross_pay) * 20 / 100))
    child_limit = income_value("income_cards.child_limit", year)
    if child_limit:
        # 법률 제21223호 부칙 제47조에 따라 2026년 귀속부터 적용.
        base_limit += min(eligible_children, child_limit["자녀수"]) * child_limit["저급여" if low_pay else "그밖"]
    elif eligible_children:
        warnings.append("자녀등 기본한도 가산은 2026년 귀속부터 적용합니다.")
    return base_limit


def credit_card_deduction(year, gross_pay, items=None, summary=None,
                          prior_year_total=None, prior_year_market=None, eligible_children=None):
    """조특법 제126조의2의 신용카드등사용금액 소득공제(2016~2027). eligible_children이 None이면 0명으로 계산하고 그 전제를 알린다."""
    children_omitted = eligible_children is None
    if children_omitted:
        eligible_children = 0
    if type(year) is not int:
        return _card_error("year는 정수여야 합니다", "귀속연도 (2016~2027)")
    try:
        supported_year("year", year, CARD_YEAR_MAX)
    except ValueError as exc:
        return _card_error(errors.problem_text(exc), "귀속연도 (2016~2027)")
    for name, value in (
        ("gross_pay", gross_pay), ("eligible_children", eligible_children),
        ("prior_year_total", prior_year_total), ("prior_year_market", prior_year_market),
    ):
        if value is None and name in ("prior_year_total", "prior_year_market"):
            continue
        if type(value) is not int or value < 0:
            return _card_error(f"{name}은(는) 0 이상의 정수여야 합니다", name)
    if income_value("income_cards.market_growth", year) and prior_year_total is not None and prior_year_market is not None:
        if prior_year_market > prior_year_total:
            return _card_error("직전연도 전통시장 사용액이 직전연도 전체 사용액보다 큽니다",
                               "prior_year_total 및 prior_year_market 확인")
    if (items is None) == (summary is None):
        return _card_error("items와 summary 중 하나만 입력하세요", "항목별 원장 items 또는 기간별 집계 summary")

    limits, market_rate, transit_rate, growth_rate = _CARD_YEAR_RULES[year]
    low_pay = gross_pay <= 70_000_000
    culture = income_value("income_cards.culture", year)
    culture_allowed = culture and (low_pay or income_value("income_cards.culture_all_pay", year))
    rates = {"신용카드": 15, "직불현금": 30, "전통시장": market_rate}
    if transit_rate is not None:
        rates["대중교통"] = transit_rate
    if culture:
        rates["문화체육"] = 30
    periods = _CARD_PERIODS.get(year, ())
    rates.update({group + suffix: rate for group, suffix, _, _, rate in periods})
    amounts = dict.fromkeys(rates, 0)
    excluded = []
    warnings = []
    if summary is not None:
        error = _card_summary(year, summary, amounts, periods, culture_allowed, warnings)
    else:
        error = _card_items(year, items, amounts, culture_allowed, excluded)
    if error:
        return error

    threshold = _floor(_x(gross_pay) * 25 / 100)
    total = sum(amounts.values())
    calculated = {key: _x(amounts[key]) * rate / 100 for key, rate in rates.items()}
    reduction = _card_threshold_reduction(threshold, amounts, rates)

    growth = Fraction(0)
    if total > threshold and growth_rate:
        comparisons = [("prior_year_total", total, prior_year_total)]
        if income_value("income_cards.market_growth", year):
            comparisons.append(("prior_year_market", amounts["전통시장"], prior_year_market))
        for name, current, prior in comparisons:
            if prior is None:
                warnings.append(f"{name}이 생략되어 해당 소비증가분 공제를 계산에서 제외했습니다.")
            else:
                growth += max(0, current - _x(prior) * 105 / 100) * _x(growth_rate) / 100

    base_limit = _card_base_limit(year, gross_pay, low_pay, limits, eligible_children, warnings)

    special = {group: sum(value for key, value in calculated.items()
                          if key.split("_", 1)[0] == group)
               for group in _CARD_SPECIAL if group in rates and (group != "문화체육" or culture_allowed)}
    growth_addition = min(growth, _CARD_MILLION)
    combined = income_value("income_cards.combined_limit", year)
    if combined is not None:
        special_limit = combined[0 if low_pay else 1]
        available_addition = min(sum(special.values()), special_limit)
    else:
        special_limit = len(special) * _CARD_MILLION
        available_addition = sum(min(value, _CARD_MILLION) for value in special.values())
    additional_limit = special_limit + (_CARD_MILLION if growth_rate else 0)
    before_limits = _floor(sum(calculated.values()) - reduction + growth)
    basic = min(before_limits, base_limit)
    additional = min(before_limits - basic, _floor(available_addition + growth_addition))

    limitations = [
        "일용근로자가 아닌 거주 근로소득자를 전제로 합니다.",
        "생계 요건, 지정 사업자 여부, 근로제공 기간과 자녀등 가산 요건은 확인한 뒤 입력하세요.",
        "체육시설 이용료와 강습비 등이 함께 청구된 경우 법정 기준에 따른 적격 이용료를 확인한 뒤 입력하세요.",
    ]
    if income_value("income_cards.historic_limit_note", year):
        limitations.append("2014~2016년 상반기 한시 추가공제율 특례는 과거 기간별 사용액이 필요해 반영하지 않습니다.")
    limitations.append(card_basis.COMBINED_CAP_NOTE)
    verified = {"대조": list(CARD_VERIFIED_2027)} if transit_rate is None else {}
    if transit_rate is None and items is not None and any(
            isinstance(item, dict) and item.get("구분") == "대중교통" for item in items):
        warnings.append("2027년 사용분부터 대중교통이용분 40% 구분이 없어 결제수단별 공제율(신용카드 15%, 그 밖 30%)로 계산했습니다.")
    if children_omitted and (note := card_basis.no_children_note(year, gross_pay, base_limit)):
        warnings.append(note)
    return {
        **verified,
        "결과": {
            "신용카드등_소득공제금액": basic + additional,
            "기본공제액": basic,
            "추가공제액": additional,
            "최저사용금액": threshold,
            "총_공제대상_사용금액": total,
        },
        "계산": {
            "총급여": gross_pay,
            "구분별_사용액": amounts,
            "구분별_공제율": {key: f"{rate}%" for key, rate in rates.items()
                        if culture_allowed or key.split("_", 1)[0] != "문화체육"},
            "구분별_산출공제액": {key: _floor(value) for key, value in calculated.items()},
            "최저사용금액_차감액": _floor(reduction),
            "소비증가분_공제액": _floor(growth),
            "한도적용전_공제액": before_limits,
            "기본한도": base_limit,
            "추가한도": additional_limit,
            "제외_항목": excluded,
            "적용_조문": card_basis.used_articles(
                year, gross_pay, amounts, rates, threshold=threshold, growth=growth, children=eligible_children,
                additional=additional, special_addition=available_addition, growth_addition=growth_addition),
        },
        "판단": [f"{year}년 귀속 공제율 및 한도 적용",
                 "최저사용금액 초과" if total > threshold else "최저사용금액 이하로 공제액 0원"],
        "산식": ["최저사용금액 = 총급여액 × 25%",
                 "한도적용전 공제액 = 구분별 산출공제액 합계 − 낮은 공제율부터 계산한 차감액 + 소비증가분 공제액",
                 "소득공제액 = 기본한도 내 공제액 + 기본한도 초과액 중 추가한도 내 공제액"],
        "주의": warnings,
        "한계": limitations,
    }
