"""사업연도별 법인세율·한도와 산출세액. 각 법인세 계산이 이 표를 참조한다."""

import math
from datetime import date

from ..errors import NoYearTable
from ..exact import exact as _x
from ..exact import tier
from ..rate_table import rate_names, rate_years, select_rate, year_values, known_rate


def _tiers(raw):
    """JSON의 열린 마지막 구간을 기존 누진표의 무한대 상한으로 복원한다."""
    return [(math.inf if limit is None else limit, rate) for limit, rate in raw]


def _year(y):
    """사업연도별 세율·한도를 종전 사전의 순서와 자료형으로 돌려준다."""
    # 직접 호출에서 첫 수록 연도 전에도 종전 기본값을 적용했다.
    at = max(y, rate_years("cit.annual_years").start)
    result = {}
    for name in rate_names("cit_year"):
        row = select_rate(name, at)
        if row is None:
            continue
        key = name.split(".", 1)[1]
        value = row.value
        if key in ("세율", "세율_소규모", "접대비_수입", "접대비_수입_법"):
            value = _tiers(value)
        elif key == "기부금_명칭":
            value = tuple(value)
        elif key == "최저한세":
            value["일반"] = _tiers(value["일반"])
        result[key] = value
    return result


YEAR = {y: _year(y) for y in rate_years("cit.annual_years")}
# 2027 시행본 대조를 마친 항목은 그때 확인한 사업연도 표를 고정해서 쓴다.
VERIFIED_2027_TABLE_YEAR = known_rate("cit.linked_tax_year", 2027).value
_T_OLD, _T_25, _T_24, _T_26 = (YEAR[y]["세율"] for y in (2016, 2018, 2023, 2026))
_REV_OLD, _REV_NEW, _REV_2020 = (YEAR[y]["접대비_수입"] for y in (2016, 2021, 2020))
_MIN_TAX = YEAR[2016]["최저한세"]


def _tier(amount, tiers):
    """누진 구간 세액(부동소수 누적 그대로 — exact.tier 참고). 호출 쪽이 won()으로 원 미만 반올림."""
    return tier(amount, tiers, float_accumulate=True)


def months_in(start, end):
    """역에 따른 월수, 1월 미만 일수는 1월."""
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    n, y, m = 0, a.year, a.month
    while True:
        n += 1; m += 1
        if m > 12: y, m = y + 1, 1
        try: nxt = date(y, m, a.day)
        except ValueError: nxt = date(y, m + 1, 1) if m < 12 else date(y + 1, 1, 1)
        if nxt > b: return n


def corp_tax(base, year, months=12, small_rental=False):
    """법인세 산출세액(제55조). 1년 미만: {(과세표준×12/월수)×세율}×월수/12. small_rental=제60조의2①1호 법인.
    원 미만은 절사(세액의 원 미만 처리 규정은 없어 최종 금액에서만 버림 — 종전 반올림을 0.25.5에서 고침. 국고금 관리법 제47조는 과세표준 1원 미만·납부할 때 10원 미만). 분수로 계산해 부동소수 오차 없이 내림."""
    tiers = YEAR[year]["세율_소규모" if small_rental and "세율_소규모" in YEAR[year] else "세율"]
    return math.floor(tier(_x(base) * 12 / months, tiers) * months / 12)


# 임대보증금 간주익금의 정기예금이자율 — 법인세법 시행규칙 제6조(조세특례제한법 시행규칙 제59조제4항이 이 조를 가리킴).
# 부가가치세법 시행규칙 제47조·소득세법 시행규칙 제23조의 이율과 지금까지 값은 같지만 근거가 다른 표라 따로 둔다.
# 값: 각 연도 12월 31일 기준 시행본(조회일 2026-12-26). 2026·2027.1.1. 시행본도 1천분의 31.
# 적용: 개정 규칙 부칙이 '그 해 1월 1일 전에 개시한 사업연도는 종전 규정'(2020 제774호 부칙 제6조, 2021 제844호 제5조, 2023 제965호 제5조,
#   2024 제1041호 제3조, 2025 제1112호 제5조) — 사업연도 개시일이 속하는 연도의 이율. 2018·2019는 그 해 3월 개정(2018.3.21. 제671호 →1.8%,
#   2019.3.20. 제730호 →2.1%)의 부칙 제2조 '그 해 1월 1일 이후 개시하는 사업연도분부터'(조회 2026-12-26).
#   2016·2017은 해 중간 개정(2016.11.2. 제575호 2.5%→1.8%, 2017.10.31. 제639호 1.8%→1.6%)이고 두 부칙에는 시행일과 기부금 적용례뿐 이율 적용례가 없다 —
#   표 값은 그 해 연말 시행본이고, 사업연도가 그 시행일 전에 끝나면 종전 이율일 수 있어 주의로 알린다(CORP_DEEMED_RENT_MIDYEAR).
#   2026년은 이율 개정이 없어 앞 해 이율 그대로(2026.1.2. 개정은 부령 이름만 바뀜). 2022년은 개정 없음(2022.3.17. 시행본도 2021.10.28. 시행본의 1천분의 12).
CORP_DEEMED_RENT_RATE = year_values("cit.deemed_rent")
CORP_DEEMED_RENT_MIDYEAR = {
    2016: "2016년 이율 1천분의 18은 2016.11.2. 시행 개정(법인세법 시행규칙 제575호)의 값 — 그 부칙에 이율 적용례가 없어, 사업연도가 2016.11.1. 이전에 끝나면 종전 1천분의 25일 수 있음. 해당하면 rate=0.025로 다시 계산해 비교",
    2017: "2017년 이율 1천분의 16은 2017.10.31. 시행 개정(법인세법 시행규칙 제639호)의 값 — 그 부칙에 이율 적용례가 없어, 사업연도가 2017.10.30. 이전에 끝나면 종전 1천분의 18일 수 있음. 해당하면 rate=0.018로 다시 계산해 비교",
}


def require_year(year):
    if year not in YEAR:
        raise NoYearTable(f"{year} 사업연도 세율·한도표 없음 — 법제처 efYd={year}1231 원문 대조 후 calc_cit.YEAR에 추가해야 계산함(추정 계산 안 함)")
