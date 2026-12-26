"""상가 임대소득 도구의 계약별 임대료·보증금 적수와 사업장 총수입금액을 계산한다."""

from calendar import monthrange
from datetime import date
from fractions import Fraction

from .. import inputs as _chk
from ..exact import exact as _x, floor_won as _floor


# 소득세법 시행규칙 제23조제1항 정기예금이자율(영 제53조제3항제1호 산식) — 연도별 시행본 대조(법제처, 2026-11-15).
# 부칙: 각 개정령 제2조 "이 규칙 시행일이 속하는 과세기간에 발생하는 소득분부터 적용"(2016~2019), 2020년부터는
# "시행일이 속하는 과세기간 전에 발생한 소득분은 종전 규정"(제781호 부칙 제7조, 제848호 제5조, 제966호 제4조, 제1052호 제3조, 제1124호 제6조)
# → 개정된 해의 귀속분 전체에 새 율. 2022년은 개정 없음(1.2% 유지), 2026.1.2. 개정(재정경제부령 제1호)은 부처 이름만 바꿈.
INCOME_DEEMED_RENT_RATE = {
    2016: 0.018,  # 기획재정부령 제556호
    2017: 0.016,  # 제604호
    2018: 0.018,  # 제670호
    2019: 0.021,  # 제731호
    2020: 0.018,  # 제781호
    2021: 0.012, 2022: 0.012,  # 제848호
    2023: 0.029,  # 제966호
    2024: 0.035,  # 제1052호
    2025: 0.031, 2026: 0.031,  # 제1124호, 2026.7.1. 시행본 같은 율
}


def _rental_money(row, key):
    value = row.get(key, 0)
    _chk.need(type(value) is int and value >= 0, f"{key}: 0 이상의 정수(원 또는 적수)를 입력하세요")
    return value


def _rental_ratio(key, value):
    try:
        if isinstance(value, str) and value.strip().endswith("%"):
            ratio = _x(value.strip()[:-1]) / 100
        else:
            _chk.need(not isinstance(value, bool), f"{key}: 비율을 입력하세요")
            ratio = _x(value)
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        raise ValueError(f"{key}: 0~1 사이 소수 또는 백분율을 입력하세요") from None
    _chk.need(0 <= ratio <= 1, f"{key}: 0~1 사이 소수 또는 백분율을 입력하세요")
    return ratio


def _rental_dates(row, start_key, end_key):
    _chk.need(start_key in row and end_key in row, f"{start_key}·{end_key}을 함께 입력하세요")
    start, end = _chk.to_date(start_key, row[start_key]), _chk.to_date(end_key, row[end_key])
    _chk.need(start <= end, f"{start_key}은 {end_key}보다 늦을 수 없습니다")
    return start, end


def _rental_prepaid(prepaid, contract, year):
    if contract is None:
        _chk.need(not prepaid, "선세금 안분에는 계약시작일·계약종료일이 필요합니다")
        return 0, 0, 0
    start, end = contract
    first = start.year * 12 + start.month
    last = end.year * 12 + end.month
    # 시행규칙 제21조. 같은 달에 끝나는 계약은 개시월 하나만 산입한다.
    if first != last and end.day != monthrange(end.year, end.month)[1]:
        last -= 1
    months = last - first + 1
    current = max(0, min(last, year * 12 + 12) - max(first, year * 12 + 1) + 1)
    return months, current, _floor(prepaid, current, div=months)


def _rental_deposit(row, year_bounds, contract, days):
    """귀속연도의 보증금 적수와 보증금 잔액이 양수인 일수."""
    deposit = _rental_money(row, "보증금")
    direct = _rental_money(row, "보증금_적수")
    if "보증금변동" not in row:
        product = direct if "보증금_적수" in row else deposit * days
        _chk.need(not product or days > 0, "양수인 보증금 적수에는 귀속연도 중 임대일수가 필요합니다")
        return product, days if product else 0
    _chk.need(not {"보증금", "보증금_적수", "임대일수"} & row.keys(),
              "보증금변동은 보증금·보증금_적수·임대일수와 함께 입력할 수 없습니다")
    changes = row["보증금변동"]
    _chk.need(isinstance(changes, list) and changes, "보증금변동은 비어 있지 않은 구간 목록이어야 합니다")
    periods = []
    for change in changes:
        _chk.need(isinstance(change, dict) and "보증금" in change, "보증금변동 구간마다 보증금이 필요합니다")
        start, end = _rental_dates(change, "시작일", "종료일")
        if contract:
            _chk.need(contract[0] <= start <= end <= contract[1], "보증금변동 구간은 계약기간 안이어야 합니다")
        periods.append((start, end, _rental_money(change, "보증금")))
    product = deposit_days = 0
    previous_end = None
    for start, end, amount in sorted(periods):
        _chk.need(previous_end is None or start > previous_end, "보증금변동 구간이 겹칩니다")
        previous_end = end
        if amount:
            duration = _rental_overlap((start, end), year_bounds)
            product += amount * duration
            deposit_days += duration
    return product, deposit_days


def _rental_overlap(period, year_bounds):
    start, end = period
    jan, dec = year_bounds
    return max(0, (min(end, dec) - max(start, jan)).days + 1)


def _rental_area_ratio(row):
    area_keys = {"임대면적", "건축물_연면적", "임대가능면적"} & row.keys()
    if "임대면적비율" in row:
        _chk.need(not area_keys, "임대면적비율과 면적 입력 중 하나를 선택하세요")
        return _rental_ratio("임대면적비율", row["임대면적비율"])
    if not area_keys:
        return 1
    _chk.need(len(area_keys) == 2 and "임대면적" in row,
              "임대면적과 건축물_연면적 또는 임대가능면적 중 하나를 입력하세요")
    total_key = "건축물_연면적" if "건축물_연면적" in row else "임대가능면적"
    try:
        _chk.need(not any(isinstance(row[key], bool) for key in area_keys), "면적은 숫자로 입력하세요")
        area, total = _x(row["임대면적"]), _x(row[total_key])
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        raise ValueError("면적은 유한한 수로 입력하세요") from None
    _chk.need(total > 0 and 0 <= area <= total, "임대면적은 0 이상이며 양수인 전체 면적 이하여야 합니다")
    return area / total


def _commercial_lease(row, index, year_bounds, estimated):
    _chk.need(isinstance(row, dict), "계약은 키와 값으로 이루어진 객체여야 합니다")
    name = row.get("이름", f"계약 {index}")
    _chk.need(isinstance(name, str), "이름은 문자열이어야 합니다")
    rent = _rental_money(row, "임대료_당기")
    prepaid = _rental_money(row, "선세금")
    cost = _rental_money(row, "건설비")
    direct_cost = _rental_money(row, "건설비상당액_적수")
    paid = _rental_money(row, "지급보증금")
    sublease = row.get("전대여부", False)
    _chk.need(type(sublease) is bool, "전대여부는 true 또는 false로 입력하세요")
    _chk.need(sublease or not {"지급보증금", "전대면적비율"} & row.keys(),
              "지급보증금·전대면적비율 입력에는 전대여부=true가 필요합니다")

    contract = None
    if {"계약시작일", "계약종료일"} & row.keys():
        contract = _rental_dates(row, "계약시작일", "계약종료일")
    year = year_bounds[0].year
    months, current, allocated = _rental_prepaid(prepaid, contract, year)
    days = _rental_overlap(contract or year_bounds, year_bounds)
    if "임대일수" in row:
        days = row["임대일수"]
        _chk.int_range("임대일수", days, 0, _rental_overlap(year_bounds, year_bounds))
    product, deposit_days = _rental_deposit(row, year_bounds, contract, days)
    area_ratio = _rental_area_ratio(row)
    if sublease:
        sublease_ratio = _rental_ratio("전대면적비율", row.get("전대면적비율", 1))
        product = max(0, product - paid * days * sublease_ratio)

    cost_basis = cost_product = 0
    if not estimated and not sublease and deposit_days:
        cost_basis = cost * area_ratio
        cost_product = direct_cost if "건설비상당액_적수" in row else cost_basis * deposit_days
    return {
        "이름": name, "월임대료": rent, "선세금_총액": prepaid,
        "선세금_총월수": months, "선세금_당기월수": current, "선세금_당기귀속": allocated,
        "보증금_적수": product, "건설비상당액": cost_basis, "건설비상당액_적수": cost_product,
    }


def _rental_output_number(value):
    """정확 연산이 끝난 중간값을 JSON 숫자로 표시한다."""
    if isinstance(value, Fraction):
        return int(value) if value.denominator == 1 else float(value)
    return value


def commercial_rental_income(year, leases, financial_income=0, estimated=False, rate=None):
    """개인 비주택 임대 사업장 한 곳의 총수입금액과 계산 내역."""
    _chk.need(type(year) is int, "year: 귀속연도를 정수로 입력하세요")
    # 2027: 제24조·제25조(비주택 부분)·시행령 제48조·제51조·제53조·시행규칙 제21조가 2027.1.1. 시행본에서 그대로(대조일 2026-12-24).
    # 시행규칙 제23조 정기예금이자율만 2027년분 공포 전 — 간주임대료가 생기는데 rate가 없으면 계산하지 않음
    _chk.supported_year("year", year, 2027)
    _chk.need(isinstance(leases, list) and leases, "leases: 비어 있지 않은 계약 목록을 입력하세요")
    _chk.need(type(financial_income) is int and financial_income >= 0, "financial_income: 0 이상의 정수를 입력하세요")
    _chk.need(type(estimated) is bool, "estimated: true 또는 false로 입력하세요")
    rate_pending = rate is None and year not in INCOME_DEEMED_RENT_RATE
    interest = Fraction(0) if rate_pending else _rental_ratio("rate", INCOME_DEEMED_RENT_RATE[year] if rate is None else rate)
    year_bounds = date(year, 1, 1), date(year, 12, 31)
    days = _rental_overlap(year_bounds, year_bounds)
    rows = []
    for index, lease in enumerate(leases, 1):
        try:
            rows.append(_commercial_lease(lease, index, year_bounds, estimated))
        except ValueError as exc:
            raise ValueError(f"계약 {index}: {exc}") from None

    deposit = sum(row["보증금_적수"] for row in rows)
    cost = sum(row["건설비상당액_적수"] for row in rows)
    adjusted = max(0, deposit - cost)
    _chk.need(not (rate_pending and adjusted > 0),
              f"rate: {year}년 귀속 정기예금이자율(소득세법 시행규칙 제23조제1항)은 대조일(2026-12-24) 현재 공포 전 — 통상 그 해 3월 시행규칙 개정으로 정함. "
              "보증금 적수가 건설비 상당액 적수를 넘어 간주임대료가 생기는 경우라 계산하지 않음. 이자율이 공포된 뒤 rate에 넣으면 계산")
    before_financial = _floor(adjusted, interest, div=days)
    financial = 0 if estimated else financial_income
    deemed = max(0, before_financial - financial)
    rent = sum(row["월임대료"] for row in rows)
    prepaid = sum(row["선세금_당기귀속"] for row in rows)
    notes = ["건설비는 토지가액·재평가차액 제외, 자본적 지출 포함 금액입니다."]
    if any(row["건설비상당액_적수"] > row["보증금_적수"] for row in rows):
        notes.append("건설비 상당액 적수가 보증금 적수를 초과하는 계약이 있어 사업장 단위로 통산했습니다.")
    if any("보증금변동" in lease and lease.get("지급보증금") for lease in leases):
        notes.append("전대 지급보증금은 계약과 귀속연도가 겹치는 기간 동안 일정한 금액으로 계산합니다. "
                     "계약기간을 생략하면 귀속연도 전체를 적용합니다.")
    return (
        {"총수입금액_합계": rent + prepaid + deemed, "월임대료_합계": rent,
         "선세금_귀속액_합계": prepaid, "간주임대료": deemed, "적용_정기예금이자율": None if rate_pending else float(interest)},
        {"연_일수": days, "추계여부": estimated,
         "보증금_적수_합계": _rental_output_number(deposit), "건설비상당액_적수_합계": _rental_output_number(cost),
         "차감후_보증금_적수": _rental_output_number(adjusted), "금융수익_차감전_간주임대료": before_financial,
         "차감_금융수익": financial,
         "계약별": [{key: _rental_output_number(value) for key, value in row.items()} for row in rows]},
        notes,
    )
