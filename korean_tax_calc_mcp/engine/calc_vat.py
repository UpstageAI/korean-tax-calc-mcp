"""부가가치세 계산(2016년 제1기 ~ 2026년 과세기간 연도표, 기본값은 2026년 1기) — 국세청 2026년 1기 확정 신고안내 예시로 검증. 작성 Mia(윤승미)
플레이북: knowledge/13_부가가치세_신고안내_조사포인트.md. 가공 세금계산서 가산세율은 calc.fake_invoice_rate(발급일).
"""

import calendar
import re
from datetime import date, timedelta
from fractions import Fraction

from . import inputs as _chk
from .calc_deadline import add_months, roll

from .errors import NoYearTable
from .rate_table import rate_bounds, rate_rows, select_rate, year_values
from .exact import exact as _x, floor_won as _floor, trunc_won as _trunc


# ── 과세기간·연도표 (2016년 제1기 ~ 2026년 제1기, 법제처 연혁본 원문 대조 — knowledge/16 '부가가치세 연도표') ──
# 과세기간 인자: 'YYYY-1' | 'YYYY-2' | 'YYYY-MM-DD'(그 날이 속한 과세기간). None이면 현행(2026년) 값 — 기존 호출 호환.
_FIRST_YEAR, _LAST_YEAR = rate_bounds("vat.period_years")
VAT_FIRST, VAT_LAST = (_FIRST_YEAR, 1), (_LAST_YEAR, 2)


def _period_end(p) -> str:
    """'YYYY-1'·'YYYY-2' → 그 과세기간 마지막 날 'YYYY-06-30'·'YYYY-12-31'."""
    y, h = _period(p)
    return f"{y}-06-30" if h == 1 else f"{y}-12-31"


def _period(p, *, check_day=False):
    """→ (연도, 기). 'YYYY-1'/'YYYY-2' 또는 'YYYY-MM-DD'."""
    if p is None: return None
    s = str(p).strip()
    try:
        if check_day and _chk.is_impossible_ymd(p, allow_time=False):
            raise ValueError
        if len(s) >= 10: y, h = int(s[:4]), 1 if int(s[5:7]) <= 6 else 2
        else:
            a, b = s.split("-")
            y, h = int(a), int(b)
            if len(a) != 4 or h not in (1, 2): raise ValueError
    except ValueError:
        raise ValueError(f"과세기간 {p!r} — 'YYYY-1'(제1기)·'YYYY-2'(제2기) 또는 그 기간의 날짜 'YYYY-MM-DD'") from None
    if not (VAT_FIRST <= (y, h) <= (max(VAT_LAST[0], _chk.year_limit()), 2)): raise NoYearTable(f"부가가치세 연도표 없음: {p}")
    return (y, h)


def _validate_period(period):
    """period가 'YYYY-1'·'YYYY-2' 형식인지 검증. 아니면 error dict 반환, 맞으면 None."""
    import re
    if not isinstance(period, str) or not re.fullmatch(r"\d{4}-(1|2)", period):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"period '{period}' — 'YYYY-1' 또는 'YYYY-2' 형식(4자리 연도)으로 입력 필요"]}
    return None


def _date(d):
    """날짜 인자('YYYY-MM-DD' 또는 과세기간 'YYYY-h' → 그 과세기간 첫날)."""
    if d is None: return None
    s = str(d)
    if len(s) >= 10: _period(s); return s[:10]
    y, h = _period(s); return f"{y}-{'01' if h == 1 else '07'}-01"


# 간주임대료 정기예금이자율(부가령 제65조①, 부가규칙 제47조). 부칙: "시행일이 속하는 과세기간 신고분부터"
# (2024.3.22.·2025.3.21. 개정은 "시행일이 속하는 과세기간에 임대용역을 공급하는 경우부터") → 해당 연도 제1기부터.
DEEMED_RENT_RATE = year_values("vat.deemed_rent")


def _deemed_rent_rate(year):
    """그 해 정기예금이자율. 시행규칙 제47조 개정(통상 3월)이 공포되지 않은 해는 지난해 이율로 대신하지 않는다."""
    if year not in DEEMED_RENT_RATE:
        raise NoYearTable(f"{year}년 정기예금이자율(부가가치세법 시행규칙 제47조)이 연도표에 없음 — 그 해 이율을 rate로 넣으면 계산(시행규칙은 통상 3월에 개정되어 그 해 제1기부터 적용)")
    return DEEMED_RENT_RATE[year]


def deemed_rent(deposit, days, year_days=None, rate=None, period=None):
    """간주임대료(부가령 제65조): 보증금 × 정기예금이자율 × 과세기간 일수/연 일수. 연 일수는 윤년이면 366, 아니면 365(부가령 제65조①). 이율은 rate > period 연도표 > 현행 3.1%."""
    y = _period(period, check_day=True)[0] if period else 2026
    if year_days is None:
        year_days = 366 if calendar.isleap(y) else 365
    if rate is None: rate = _deemed_rent_rate(y) if period else 0.031
    return _floor(deposit, rate, days, div=year_days)  # 원 미만 절사(분수 계산이라 3,257,999.9999 같은 오차 없음)


def _half_start(period):
    year, half = period
    return date(year, 1 if half == 1 else 7, 1)


def _year_half(day):
    return day.year, 1 if day.month <= 6 else 2


_LAST_OLD_RECEIPT_PERIOD = "{}-{}".format(*_year_half(rate_bounds("vat.simplified_receipt_period")[0] - timedelta(days=1)))


def _date_value(name, day):
    """달력 날짜는 표에서 바로 고르고, 종전 호출자가 허용한 문자열은 같은 순서로 비교한다."""
    if _chk.is_ymd(day):
        row = select_rate(name, date.fromisoformat(day))
        if row is not None:
            return row.value
    rows = rate_rows(name)
    for previous, current in zip(rows, rows[1:]):
        if day < current.start.isoformat():
            return previous.value
    return rows[-1].value


# 시작 과세기간, 도시지역/그 밖 배수, 면세 범위 조문, 겸용주택 판정 항.
_HOUSING_LAND_RULES = tuple(
    (_year_half(row.start), *row.value) for row in rate_rows("vat.housing_land")
)


def _housing_land_error(problem, *fields):
    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [problem], "필요 입력": list(fields)}


def housing_land_rent_split(
    *, period, housing_area, footprint_area, total_land_area, land_value, building_value,
    days, urban_area=True, commercial_area=0.0, housing_footprint_area=None,
    value_basis="기준시가", mode="일괄임대", rent=0, deposit=0, housing_rent=0,
    housing_deposit=0, commercial_rent=0, commercial_deposit=0, commercial_direct_fee=0,
    rate=None,
):
    """주택 부수토지 및 겸용건물 임대 대가의 과세·면세 안분."""
    try:
        period = period.strip()
        if not re.fullmatch(r"[0-9]{4}-[12]", period):
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", period):
                raise ValueError
            date.fromisoformat(period)
        year, half = _period(period)
        _chk.supported_year("period", year)
    except (AttributeError, ValueError):
        return _housing_land_error(
            "period는 2016~2027년의 YYYY-1, YYYY-2 또는 유효한 YYYY-MM-DD로 입력하세요.", "period"
        )

    for field, value, hint in (
        ("housing_area", housing_area, " 순수 상가 임대는 vat_deemed_rent를 사용하세요."),
        ("footprint_area", footprint_area, ""),
        ("total_land_area", total_land_area, " 부수토지가 없는 상시주거용 주택 임대는 면세입니다."),
        ("land_value", land_value, ""),
        ("building_value", building_value, ""),
        ("commercial_area", commercial_area, ""),
    ):
        allow_zero = field == "commercial_area"
        requirement = "0 이상" if allow_zero else "0보다 큰 값"
        try:
            valid = _x(value) >= 0 if allow_zero else _x(value) > 0
        except (TypeError, ValueError, OverflowError):
            valid = False
        if not valid:
            return _housing_land_error(f"{field}는 {requirement}으로 입력하세요.{hint}", field)
    if housing_footprint_area is not None:
        try:
            valid = 0 < _x(housing_footprint_area) <= _x(footprint_area)
        except (TypeError, ValueError, OverflowError):
            valid = False
        if not valid:
            return _housing_land_error(
                "주택 정착면적은 0보다 크고 전체 건물 정착면적 이하여야 합니다.",
                "housing_footprint_area", "footprint_area",
            )

    max_days = (date(year, 7, 1) - date(year, 1, 1)).days if half == 1 else 184
    if type(days) is not int or not 1 <= days <= max_days:
        return _housing_land_error(f"days는 {year}년 제{half}기 중 1~{max_days}일로 입력하세요.", "days")
    if value_basis not in ("감정평가가액", "기준시가", "장부가액", "취득가액"):
        return _housing_land_error("지원하는 안분 가액 기준을 입력하세요.", "value_basis")
    if mode not in ("일괄임대", "분리임대"):
        return _housing_land_error("mode는 일괄임대 또는 분리임대로 입력하세요.", "mode")
    for field, value in (
        ("rent", rent), ("deposit", deposit), ("housing_rent", housing_rent),
        ("housing_deposit", housing_deposit), ("commercial_rent", commercial_rent),
        ("commercial_deposit", commercial_deposit), ("commercial_direct_fee", commercial_direct_fee),
    ):
        if type(value) is not int or value < 0:
            return _housing_land_error(f"{field}는 0 이상의 정수 금액으로 입력하세요.", field)
    if mode == "일괄임대" and any((housing_rent, housing_deposit, commercial_rent, commercial_deposit)):
        return _housing_land_error("일괄임대의 임대료·보증금은 rent와 deposit에 입력하세요.", "mode", "rent", "deposit")
    if mode == "분리임대" and (rent or deposit):
        return _housing_land_error(
            "분리임대의 임대료·보증금은 계약별로 입력하세요.",
            "mode", "housing_rent", "housing_deposit", "commercial_rent", "commercial_deposit",
        )
    if _x(commercial_area) == 0 and (commercial_rent or commercial_deposit):
        return _housing_land_error("상가 계약 금액을 입력하려면 상가 면적이 필요합니다.", "commercial_area")
    rate_pending = False
    if rate is None and year not in DEEMED_RENT_RATE:
        if deposit or housing_deposit or commercial_deposit:
            return _housing_land_error(f"{year}년 정기예금이자율(부가가치세법 시행규칙 제47조)이 연도표에 없습니다. 보증금이 있으면 그 해 이율을 rate로 입력하세요"
                                       "(시행규칙은 통상 3월에 개정되어 그 해 제1기부터 적용).", "rate")
        rate, rate_pending = 0, True   # 보증금이 없어 간주임대료가 생기지 않음
    try:
        applied_rate = _x(_deemed_rent_rate(year) if rate is None else rate)
        if not 0 <= applied_rate <= 1:
            raise ValueError
    except (TypeError, ValueError, OverflowError, ZeroDivisionError):
        return _housing_land_error("rate는 0~1 사이의 정기예금이자율로 입력하세요(예: 0.015).", "rate")

    urban_multiple, rural_multiple, article_range, mixed_paragraph = select_rate(
        "vat.housing_land", _half_start((year, half))
    ).value
    multiple = urban_multiple if urban_area else rural_multiple
    housing, commercial = _x(housing_area), _x(commercial_area)
    footprint, land = _x(footprint_area), _x(total_land_area)
    building = housing + commercial
    all_housing = housing > commercial
    if all_housing:
        housing_land = land
        exempt_limit = max(building, footprint * multiple)
        taxable_building = 0
        decision = (f"주택면적 > 상가면적 → 건물 전체를 주택 임대로 봄(영 제41조{mixed_paragraph}제1호)"
                    if commercial else "상시주거용 단독주택 → 건물 전부 면세")
    else:
        housing_share = housing / building
        housing_land = land * housing_share
        housing_footprint = (footprint * housing_share if housing_footprint_area is None
                             else _x(housing_footprint_area))
        exempt_limit = max(housing, housing_footprint * multiple)
        taxable_building = commercial
        decision = f"주택면적 ≤ 상가면적 → 상가 과세, 주택 면세(영 제41조{mixed_paragraph}제2호)"
    exempt_land = min(housing_land, exempt_limit)
    taxable_land = land - exempt_land
    land_share = _x(land_value) / (_x(land_value) + _x(building_value))
    building_share = 1 - land_share

    deemed = {"전체": None, "주택계약": None, "상가계약": None}
    commercial_supply = 0
    land_area_ratio = taxable_land / land
    land_formula = "안분대상 대가 × 토지가액 비율 × 전체 과세토지면적 / 총토지면적"
    notes = [
        "간주임대료에서 보증금 운용 이자수익을 차감하지 않습니다. 간주임대료와 안분한 토지·건물 공급가액은 각각 원 미만을 버립니다.",
        "지급 약정일이 지난 미수 임대료도 해당 기간 임대료에 포함합니다(시행령 제29조).",
        "시행규칙 제48조제1항의 안분 가액은 예정신고기간 또는 과세기간 종료일 현재 기준시가입니다.",
    ]
    if rate is not None:
        notes.append("입력한 이자율을 적용했습니다. 신고용 계산에서는 해당 기간의 시행규칙 제47조 이자율을 확인하세요.")
    if value_basis != "기준시가":
        notes.append("입력한 가액으로 계산한 결과입니다. 신고용 계산에는 기간 종료일 현재 기준시가를 입력하세요.")
    if mode == "일괄임대":
        deemed["전체"] = deemed_rent(deposit, days, period=period, rate=applied_rate)
        consideration = rent + deemed["전체"]
    else:
        deemed["주택계약"] = deemed_rent(housing_deposit, days, period=period, rate=applied_rate)
        deemed["상가계약"] = deemed_rent(commercial_deposit, days, period=period, rate=applied_rate)
        consideration = housing_rent + deemed["주택계약"]
        commercial_consideration = commercial_rent + deemed["상가계약"]
        if all_housing:
            consideration += commercial_consideration
            if commercial:
                notes.append("분리임대라도 건물 전체를 주택 임대로 보아 두 계약의 대가를 합산하고 부수토지 초과분만 안분 과세합니다.")
        else:
            commercial_supply = commercial_consideration
            taxable_building = 0  # 상가 계약의 건물·토지 대가는 전액과세 공급가액에 포함.
            land_area_ratio = (housing_land - exempt_land) / housing_land
            land_formula = "주택 계약 대가 × 토지가액 비율 × 주택 초과토지면적 / 주택 귀속토지면적"

    land_supply = _floor(consideration, land_share, land_area_ratio)
    building_supply = _floor(consideration, building_share, taxable_building, div=building)
    tax_base = land_supply + building_supply + commercial_supply + commercial_direct_fee
    return {
        "결과": {
            "과세표준_합계": tax_base,
            "건물_과세공급가액": building_supply,
            "토지_과세공급가액": land_supply,
            "상가_전액과세_공급가액": commercial_supply,
            "실지귀속_과세금액": commercial_direct_fee,
            "면세_공급가액": consideration - land_supply - building_supply,
            "부가가치세": _floor(tax_base, 10, div=100),
        },
        "계산": {
            "겸용주택_판정": decision,
            "배수": multiple,
            "주택_귀속토지면적": float(housing_land),
            "주택_부수토지_면세한도": float(exempt_limit),
            "면세_토지면적": float(exempt_land),
            "과세_토지면적": float(taxable_land),
            "간주임대료": deemed,
            "토지비율": float(land_share),
            "건물비율": float(building_share),
            "적용_이자율": None if rate_pending else float(applied_rate),
        },
        "판단": [decision, f"{mode}, 안분 가액 기준: {value_basis}"],
        "산식": [
            "부수토지 면세한도 = max(주택 연면적, 주택 정착면적 × 지역 배수)",
            "간주임대료 = 보증금 × 정기예금이자율 × 임대 일수 / 연간 일수(365 또는 366)",
            f"토지 과세공급가액 = {land_formula}",
            "건물 과세공급가액 = 안분대상 대가 × 건물가액 비율 × 과세건물면적 / 총건물면적",
            "부가가치세 = 과세표준 합계 × 10%",
        ],
        "근거": (
            f"부가가치세법 제26조제1항제12호·제29조제10항·제30조, 시행령 제41조{article_range}·"
            "제65조제1항·제4항, 시행규칙 제47조·제48조"
        ),
        "주의": notes,
        "한계": [
            "상시주거용 주택 및 일정한 면적·보증금의 계약을 대상으로 합니다. 토지임대부 분양주택 특례 및 기간 중 면적·보증금 변동은 별도 검토가 필요합니다.",
            "선불·후불 임대료는 시행령 제65조제5항에 따라 월수로 안분한 후 해당 기간 금액을 입력하세요. "
            "1개월 미만인 개시월은 1개월로 세고, 1개월 미만인 종료월은 빼세요.",
            "일반과세 신고 시 과세 임대료는 증빙에 따라 sales_invoice 또는 sales_other, 과세 간주임대료는 sales_other로 입력하세요. 구성액을 반영했다면 과세표준 합계의 중복 입력을 피하세요.",
        ],
    }


def bad_debt_vat(amount_incl_vat):
    """대손세액(부가법 제45조①): 대손금액(부가세 포함) × 10/110 — 2016~2026 산식 변경 없음."""
    return int(amount_incl_vat * 10 / 110)


def bad_debt_eligible(supply_date, confirmed_period):
    """대손세액공제 기간 요건(부가령 제87조②): 공급일부터 N년이 지난 날이 속하는 과세기간 확정신고기한까지 대손 확정.
    N = 5년(2015.2.3.), 10년(2020.2.11. 개정, 부칙 제5조: 2020년 제1기에 대손 확정되는 분부터)."""
    # confirmed_period를 파싱(연도표 범위 검사 없이)
    s = str(confirmed_period).strip()
    if len(s) >= 10:
        cp_y, cp_h = int(s[:4]), 1 if int(s[5:7]) <= 6 else 2
    else:
        a, b = s.split("-")
        cp_y, cp_h = int(a), int(b)
    periods = rate_rows("vat.bad_debt_years")
    n = next((row.value for row in reversed(periods) if (cp_y, cp_h) >= _year_half(row.start)), periods[0].value)
    last_y = int(supply_date[:4]) + n
    last = (last_y, _period(f"{last_y}{supply_date[4:10]}")[1]) if last_y <= VAT_LAST[0] else (9999, 2)
    return {"공제가능": (cp_y, cp_h) <= last, "기간(년)": n, "근거": "부가령 제87조②" + (" (2020.2.11. 개정 10년)" if n == 10 else " (5년)")}


# 의제매입세액 공제율(부가법 제42조① 표 — 2017.12.19. 법률 개정 전에는 부가령 제84조① 표)
def deemed_input_rate(industry, period=None, individual=True, base=None, sme=True):
    """→ (분자, 분모). industry: '유흥'|'음식점'|'제조_떡방앗간등'|'제조'|'기타'. base=과세기간 과세표준(음식점 개인 2억 이하 특례).
    - 유흥장소 4/104 → 2/102(2019.12.31. 개정, 부칙 제4조: 2020.1.1. 이후 개시 과세기간부터)
    - 음식점 개인 8/108, 과세표준 2억 이하 9/109(2017.12.19. 신설, 2018.1.1. 시행; 일몰 2019→2021→2023→2026.12.31.→2028.12.31.(법률 제22149호) 연장)
    - 음식점 법인 6/106
    - 제조 과자점·도정·제분·떡방앗간 개인 6/106(2018.12.31. 신설, 2019.1.1. 시행) / 제조 중소·개인 4/104 / 그 밖 2/102"""
    year, _ = _period(period, check_day=True) if period else VAT_LAST
    rates = select_rate("vat.deemed_input", year).value
    if industry == "유흥":
        return tuple(rates["entertainment"])
    if industry == "음식점":
        if not individual:
            return tuple(rates["restaurant_corporate"])
        if rates["restaurant_limit"] is not None and base is not None and base <= rates["restaurant_limit"]:
            return tuple(rates["restaurant_preferred"])
        return tuple(rates["restaurant_individual"])
    if industry == "제조_떡방앗간등" and individual and rates["mill"]:
        return tuple(rates["mill"])
    if industry in ("제조", "제조_떡방앗간등") and (individual or sme):
        return tuple(rates["manufacturer"])
    return tuple(rates["other"])


# 의제매입세액 한도율(부가령 제84조② 단서 한시 특례). (시작 과세기간, 법인, 음식점 개인[1억↓, 2억↓, 2억↑], 그 밖 개인[2억↓, 2억↑])
DEEMED_INPUT_LIMIT = [
    (_year_half(row.start), row.value["corporate"], tuple(row.value["restaurant"]), tuple(row.value["other"]))
    for row in rate_rows("vat.deemed_limit")
]


def deemed_input_limit_ratio(period, individual, restaurant, base):
    """한도율: 해당 과세기간 면세농산물 관련 과세표준(base) 구간별."""
    p = _period(period, check_day=True)
    row = [r for r in DEEMED_INPUT_LIMIT if r[0] <= p][-1]
    if not individual: return row[1]
    if restaurant: return row[2][0] if base <= 100_000_000 else row[2][1] if base <= 200_000_000 else row[2][2]
    return row[3][0] if base <= 200_000_000 else row[3][1]


def deemed_input(purchase, base, rate_num=None, rate_den=None, limit_ratio=None, period=None, industry=None, individual=True, sme=True):
    """의제매입세액(부가법 제42조): min(면세농산물 매입, 과세표준 × 한도율) × 공제율.
    공제율·한도율을 직접 주거나, period·industry로 연도표에서 찾음.
    limit_ratio=None이고 base=0이면 한도 없이 purchase 전체를 사용."""
    if rate_num is None: rate_num, rate_den = deemed_input_rate(industry, period, individual, base, sme)
    if limit_ratio is None:
        if base == 0:
            limit_ratio = float('inf')  # 한도 없음
        else:
            limit_ratio = deemed_input_limit_ratio(period, individual, industry == "음식점", base)
    cap = purchase if limit_ratio == float('inf') else min(_x(purchase), _x(base) * _x(limit_ratio))
    return _floor(cap, rate_num, div=rate_den)


def recycled_scrap(base, invoice_purchase, receipt_purchase):
    """재활용폐자원(조특법 제108조): 한도 = 과세표준 × 80% − 세금계산서 매입, 공제 = min(영수증 매입, 한도) × 3/103."""
    limit = max(0, _x(base) * _x(0.8) - invoice_purchase)
    return {"한도": _floor(limit), "공제": _floor(min(receipt_purchase, limit), 3, div=103)}


# 간이과세 — 2021.7.1. 전후 산식이 다름(법률 제17653호 부칙 제10조: 2021.7.1. 전 공급받은 분 종전, 영 제31445호 부칙 제17조)
def simplified_tax(supply_incl_vat, value_added_rate, invoice_purchase_incl_vat, period=None):
    """간이과세자 납부세액(부가법 제63조).
    2021.7.1. 이후: 공급대가 × 업종별 부가가치율 × 10% − 세금계산서 등 수취 공급대가 × 0.5%.
    2021.6.30. 이전(period 지정): 공급대가 × 부가가치율 × 10% − 세금계산서 등 매입세액(공급대가 × 10/110) × 부가가치율(구 제63조③1호)."""
    tax = _floor(supply_incl_vat, value_added_rate, 0.1)
    rule = rate_rows("vat.simplified_purchase")[0]
    if period and _date(period) < rule.start.isoformat():
        return tax - _floor(_floor(invoice_purchase_incl_vat, 10, div=110), value_added_rate)
    return tax - _floor(invoice_purchase_incl_vat, rule.value)


def simplified_threshold(on):
    """간이과세 기준금액(부가법 제61조①, 부가령 제109조①): 직전 연도 공급대가.
    4,800만(~2021.6.30.) → 8,000만(2020.12.22. 법·2021.2.17. 영, 2021.7.1. 적용기간부터) → 1억400만(2024.2.29. 영, 부칙 제10조: 2024.7.1.~ 적용기간부터)."""
    d = _date(on)
    return _date_value("vat.simplified_limit", d)


_EXEMPT_VERIFIED_YEARS = year_values("vat.exempt_verified_year")


def simplified_exempt_threshold(year):
    """간이과세자 납부의무 면제 기준(부가법 제69조①, 과세기간 공급대가 미만).
    2,400만(~2017) → 3,000만(2018.12.31. 개정, 부칙 제6조: 시행 이후 신고분 → 2018 과세기간 확정신고부터) → 4,800만(2020.12.22. 개정, 부칙 제13조: 2021 과세기간부터)."""
    if year not in _EXEMPT_VERIFIED_YEARS:      # 2027: 제69조제1항이 2027.1.1. 시행본에서 그대로(법률 제22149호 대조, 2026-12-24) — 부가가치세 연도표는 늘리지 않음
        _period(f"{year}-1")
    rows = rate_rows("vat.simplified_exempt")
    for current, following in zip(rows, rows[1:]):
        if year <= following.start - 1:
            return current.value
    return rows[-1].value


# 세금계산서 등 가산세율(부가법 제60조). 경과조치가 "공급하는 분"(2016.12.20. 부칙 제5조, 2018.12.31. 부칙 제10조) → 공급일 기준.
def invoice_penalty_rate(kind, supplied_on=None, designated_individual=False):
    """kind: 지연발급·미발급·미발급_종이(전자 의무자가 종이 발급)·지연전송·미전송·지연수취·매출처별합계표_미제출·매출처별합계표_예정분확정제출·
    신용카드매입공제(⑤1호). supplied_on=공급일(없으면 현행). designated_individual=구 제60조②3·4호 단서 '대통령령으로 정하는 개인사업자'(2016년 공급분 0.1%·0.3%)."""
    d = _date(supplied_on) or "2026-12-31"
    rates = _date_value("vat.invoice_penalty", d)
    if designated_individual and kind in ("지연전송", "미전송"):
        return rates["지정개인"][kind]
    return rates["일반"][kind]


def invoice_penalties(supply, kind, supplied_on=None, designated_individual=False):
    """세금계산서 관련 가산세(부가법 제60조②⑤⑥⑦). 공급일 없으면 현행(지연전송 0.3%, 미전송 0.5%, 지연발급 1%, 지연수취 0.5%, 미발급 2%)."""
    return _floor(supply, invoice_penalty_rate(kind, supplied_on, designated_individual))


# 신용카드매출전표 등 발행세액공제(부가법 제46조①)
def card_sales_credit(amount, supplied_on, simplified_food_lodging=False, used_this_year=0):
    """공제율: 1.3%(간이 음식·숙박 2.6%) — 간이 음식·숙박 2.6% 구분은 2020.12.22. 삭제(부칙 제8조: 2021.7.1. 이후 공급분 1.3%).
    한시 1.3%·2.6% 일몰 2016.12.31.→2018→2021→2023→2026.12.31.→2027.12.31.(법률 제22149호, 2026.12.22.) 연장(공백 없음).
    연간 한도: 500만(2016·2017) → 1,000만(2018.12.31. 개정, 부칙 제4조: 시행 이후 신고분 → 2018년 제2기 확정신고분부터, 2027.12.31.까지).
    2028.1.1. 이후 공급분(1%·500만원)은 이 함수가 계산하지 않는다 — 호출자가 연도 범위로 막는다.
    used_this_year = 같은 연도 이미 공제받은 금액."""
    day = _date(supplied_on)
    year = int(day[:4])
    rates = _date_value("vat.card_rate", day)
    rate = rates["food"] if simplified_food_lodging else rates["general"]
    caps = rate_rows("vat.card_cap")
    cap = next((row.value for row in reversed(caps) if (year, day) >= (row.start.year, row.start.isoformat())), caps[0].value)
    return _floor(max(0, min(_x(amount) * _x(rate), cap - used_this_year)))


def late_payment_rate_segments(start, days):
    """납부지연 1일 이자율(국기령 제27조의4): 1만분의 3(~2019.2.11.) → 10만분의 25(2019.2.12.) → 10만분의 22(2022.2.15.).
    경과조치(2019.2.12. 부칙 제9조, 2022.2.15. 부칙 제6조): 시행일 전 기간분은 종전 이율 → 기간 안분. start=기산일(납부기한 다음 날)."""
    from datetime import date, timedelta
    s = date.fromisoformat(start); e = s + timedelta(days=days)
    cuts = [(row.start, row.value) for row in rate_rows("vat.late_interest")]
    out = []
    for i, (c, r) in enumerate(cuts):
        nxt = cuts[i + 1][0] if i + 1 < len(cuts) else date(9999, 1, 1)
        a, b = max(s, c), min(e, nxt)
        if b > a: out.append(((b - a).days, r))
    return out


def late_payment(unpaid, days, start=None):
    """국기법 제47조의4 납부지연. start 없으면 1일 0.022%, 있으면 이율 변경일로 기간 안분."""
    if not start: return _floor(unpaid, 0.00022, days)
    return _floor(sum(_x(unpaid) * _x(r) * n for n, r in late_payment_rate_segments(start, days)))  # 분수로 합한 뒤 원 미만 절사


def cash_sales_statement(unreported): return _floor(unreported, 0.01)  # 부가법 제60조⑧ 현금매출명세서 1%(2016~2026 동일)


# ── 간이과세자 업종별 부가가치율(부가령 제111조②, 2021.2.17. 개정, 2026.6.30. 시행 원문 대조) ──
_INDUSTRY_ROWS = rate_rows("vat.industry_rates")
VALUE_ADDED_RATE = _INDUSTRY_ROWS[-1].value["rates"]
# 주의: 전문·과학 및 기술서비스업 중 인물사진 및 행사용 영상 촬영업은 40%에서 제외(→ 그 밖의 서비스업 30%)

# 2021.6.30. 이전 공급분(영 제31445호 부칙 제17조) — 개정 전 부가령 제111조②(2016.1.1.~2021.6.30. 시행본 동일)
VALUE_ADDED_RATE_OLD = _INDUSTRY_ROWS[0].value["rates"]


def value_added_rate(industry, period=None):
    rule = _date_value("vat.industry_rates", _date(period)) if period else _INDUSTRY_ROWS[-1].value
    if rule["legacy"] and industry not in rule["rates"]:
        raise KeyError(f"{industry}: 2021.7.1. 전 부가가치율 표(구 영 제111조②)의 업종 구분이 아님 — 수기 대사 필요")
    if industry == "인물사진 및 행사용 영상 촬영업" and rule["portrait_rate"] is not None:
        return rule["portrait_rate"]
    return rule["rates"][industry]


def mixed_value_added_rate(parts):
    """공통사용 재화 공급 시 업종별 실지귀속 불명(부가령 제111조⑤): Σ 업종 부가가치율 × 업종 공급대가/총공급대가. parts=[(업종, 공급대가)]."""
    tot = sum(v for _, v in parts)
    return sum(value_added_rate(k) * v / tot for k, v in parts)


# ── 공통매입세액 안분·정산·재계산(부가법 제40·41조, 부가령 제81~83조, 별지 제22호 3·4·5번) ──
def common_input_allocation(common_tax, total_supply, exempt_supply, no_supply_basis=None):
    """안분(부가령 제81조): 불공제 = 공통매입세액 × 면세공급가액/총공급가액(별지22 ⑭ = ⑪×⑬÷⑫).
    ② 전액 공제: 1호 면세비율 5% 미만(공통매입세액 500만원 이상 제외), 2호 공통매입세액 5만원 미만.
    ④ 과세·면세 중 공급가액이 없으면 no_supply_basis=(기준명, 면세분, 총계) — 매입가액→예정공급가액→예정사용면적 순서
       (건물·구축물로 예정사용면적 구분 가능하면 면적 우선). 확정 과세기간에 제82조 정산."""
    if common_tax < 50_000:
        return {"불공제": 0, "근거": "부가령 제81조②2호: 공통매입세액 5만원 미만 전액 공제"}
    if total_supply and exempt_supply and exempt_supply < total_supply:
        ratio = exempt_supply / total_supply
        if ratio < 0.05 and common_tax < 5_000_000:
            return {"불공제": 0, "면세비율": ratio, "근거": "부가령 제81조②1호: 면세비율 5% 미만(공통매입세액 500만원 미만) 전액 공제"}
        return {"불공제": _floor(common_tax, exempt_supply, div=total_supply), "면세비율": ratio, "근거": "부가령 제81조①"}
    if not no_supply_basis:
        return {"불공제": None, "근거": "부가령 제81조④: 공급가액 한쪽이 없음 — 매입가액·예정공급가액·예정사용면적 기준 필요"}
    name, ex, tot = no_supply_basis
    ratio = ex / tot
    return {"불공제": _floor(common_tax, ex, div=tot), "면세비율": ratio, "근거": f"부가령 제81조④({name} 기준), 확정 시 제82조 정산 대상"}


def common_input_settlement(total_common_tax, final_exempt_ratio, already_disallowed):
    """정산(부가령 제82조, 별지22 ⑮~⑲): 불공제 총액 = 총공통매입세액 × 확정 면세비율, 가산(+)·공제(−) = 총액 − 기불공제."""
    total = _floor(total_common_tax, final_exempt_ratio)
    return {"불공제 총액": total, "기불공제": already_disallowed, "가산또는공제": total - already_disallowed}


def elapsed_periods(acquired, current):
    """경과된 과세기간 수(부가령 제83조⑤·제66조②): 취득일이 속한 과세기간 개시일에 취득한 것으로 보고 과세기간(반기) 단위로 셈.
    acquired/current = 'YYYY-MM-DD'(current는 재계산하는 과세기간 안의 날짜)."""
    start = _chk.to_date("취득일", acquired)
    end = _chk.to_date("공급일", current)
    return (end.year - start.year) * 2 + (end.month > 6) - (start.month > 6)


def common_input_recalc(input_tax, asset, acquired, current, prior_ratio, current_ratio):
    """재계산(부가법 제41조, 부가령 제83조, 별지22 ⑳~㉓): 감가상각자산, 면세비율 차이 5% 이상일 때만.
    가산(+)·공제(−) = 매입세액 × [1 − (5% 건물·구축물 | 25% 그 밖) × 경과 과세기간 수] × (당기 면세비율 − 직전 적용 비율).
    경과 과세기간 수 상한: 건물 20, 그 밖 4(제66조② 후단 준용). prior_ratio = 취득 과세기간(또는 마지막 재계산 과세기간) 비율."""
    diff = current_ratio - prior_ratio
    if abs(diff) < 0.05:
        return {"재계산": 0, "근거": "부가령 제83조①: 비율 차이 5% 미만 — 재계산 대상 아님", "차이": diff}
    bldg = asset in ("건물", "구축물")
    n = min(elapsed_periods(acquired, current), 20 if bldg else 4)
    reduce = max(0.0, 1 - (0.05 if bldg else 0.25) * n)
    return {"재계산": _trunc(input_tax, 1 - (_x(0.05) if bldg else _x(0.25)) * n, round(diff, 10)) if reduce > 0 else 0, "경감률": reduce, "경과과세기간": n, "차이": diff,
            "근거": "부가법 제41조, 부가령 제83조②" + ("1호" if bldg else "2호")}


# ── 부가세 판정 도구: 매입세액 공제 판정(부가법 제38조·제39조·제46조, 영 제75조) ──

_VALID_NATURE = {"일반", "접대", "비영업용승용차", "토지관련", "면세사업", "사업무관"}
_VALID_EVIDENCE = {"세금계산서", "신용카드", "현금영수증", "영수증"}
_VALID_SUPPLIER = {"일반과세자", "간이과세자_세금계산서", "간이과세자_영수증"}


def _is_late_invoice_deduction(supply_date, issue_date, 발급특례=True, closed_on=None):
    """발급일 기준 공제 여부 판정(영 제75조3호·7호).
    supply_date·issue_date는 'YYYY-MM-DD'. period='YYYY-1'|'YYYY-2', filing='예정'|'확정'.
    발급특례=True면 발급기한=공급시기 다음 달 10일(법 제34조③), False면 공급시기 당일.
    반환: (공제여부, 판단메시지, 지연수취여부)."""
    from datetime import date
    from .calc_deadline import after_months as _after, roll as _roll

    sd = date.fromisoformat(supply_date)
    id_ = date.fromisoformat(issue_date)

    # 발급기한 계산
    if 발급특례:
        # 공급시기의 다음 달 10일
        m = sd.month + 1
        y = sd.year
        if m > 12:
            m = 1
            y += 1
        발급기한 = date(y, m, 10)
    else:
        # 공급시기 당일
        발급기한 = sd

    # 발급기한이 토·일·공휴일이면 다음 날로 이월(국세기본법 제5조①)
    rolled = _roll(발급기한)
    발급기한 = rolled["날짜"]

    # 확정신고기한 — 공급시기가 속하는 과세기간의 확정신고기한(예정신고에서도 같음, 영 제75조3호·7호)
    # 7.25.·1.25.이 토·일·공휴일이면 그 다음 날이 기한(국세기본법 제5조①) — 그 날 발급받은 것은 '확정신고기한까지'(영 제75조3호)
    _raw = date(sd.year, 7, 25) if sd.month <= 6 else date(sd.year + 1, 1, 25)
    if closed_on:                                        # 폐업한 과세기간의 확정신고기한은 폐업일이 속한 달의 다음 달 25일(법 제49조①)
        cd = date.fromisoformat(closed_on)
        _raw = date(cd.year + (cd.month == 12), cd.month % 12 + 1, 25)
    _r0 = _roll(_raw)
    확정신고기한, _밖 = _r0["날짜"], list(_r0["표_밖_연도"])
    넘김 = "" if 확정신고기한 == _raw else f" — 확정신고기한 {_raw.isoformat()}이 휴일이라 다음 날 {확정신고기한.isoformat()}로 넘어감(국세기본법 제5조①)"
    from .calc_deadline import outside_note as _outside_note
    넘김3 = 넘김 + (" — " + _outside_note(sorted(set(_밖))) if _밖 else "")      # 3호(확정신고기한까지 발급) 판단에 붙일 문장 — 7호의 1년 끝날 이야기는 붙이지 않는다

    # 확정신고기한 뒤 발급분(영 제75조7호)은 공급시기별로 다름:
    #  - 2019.2.11.까지 공급분: 7호 없음 → 확정신고기한 뒤 발급분은 불공제
    #  - 2019.2.12.~2022.2.14. 공급분: 확정신고기한 다음 날부터 6개월 이내(2019.2.12. 신설, 영 제29535호 부칙 제2조 — 시행 이후 공급받는 분부터)
    #  - 2022.2.15. 이후 공급분: 1년 이내(영 제32419호 부칙 제10조 — 시행 전 공급분은 종전)
    window = select_rate("vat.invoice_window", sd)
    if window is None:
        oya, 기간 = 확정신고기한, None
    else:
        oya, 기간 = _after(확정신고기한, window.value["months"]), window.value["label"]
    if 기간:                                             # 기간의 말일이 토·일·공휴일이면 그 다음 날까지(국세기본법 제4조·민법 제161조 — 조세심판 결정례는 제5조①로 설명, 조문 MCP에서 '확정신고기한의 다음날부터 6월 세금계산서 발급 공휴일')
        _r1 = _roll(oya)
        _end = _r1["날짜"]
        _밖 += _r1["표_밖_연도"]
        if _end != oya:
            넘김 += f" — {기간}이 되는 날 {oya.isoformat()}이 휴일이라 {_end.isoformat()}까지(기간의 말일 — 국세기본법 제4조·민법 제161조, 국세기본법 제5조①)"
            oya = _end

    if _밖:                                              # 공휴일표 밖 연도 — 토·일과 날짜 고정 공휴일만 넘겼다는 것을 알린다
        넘김 += " — " + _outside_note(sorted(set(_밖)))
    if id_ < sd and window is None:
        # 제75조8호는 2019.2.12. 신설 — 영 제29535호 부칙 제2조(시행 이후 공급하거나 공급받는 분부터 적용)에 따라 그 전 공급분에는 8호가 없다(2019.2.11. 시행본)
        return False, (f"공급시기({sd.isoformat()}) 전에 발급받은 세금계산서({id_.isoformat()}) — 불공제(법 제39조①2호). 공급시기 전 발급분을 결정·경정 때 공제하는 영 제75조8호는 "
                       "2019.2.12. 이후 공급받는 분부터(영 제29535호 부칙 제2조)라 그 전 공급분에는 없음. 법 제17조에 따라 발급한 때가 공급시기가 되는 경우라면 그 날을 공급시기로 넣어 다시 계산(vat_supply_timing)"), False
    if id_ < sd and window.value["advance_days"] is not None:
        # 영 제32419호(2022.2.15.) 부칙 제10조: 시행 전 공급분은 제75조7호·8호 종전 규정 — 종전 8호(2019.2.12.~2022.2.14. 시행본): 발급일부터 30일 이내
        advance_end = id_ + timedelta(days=window.value["advance_days"])
        if sd <= advance_end:
            return True, ("공급시기 전에 발급받음 — 법 제17조(대가를 받고 발급한 경우 등)에 해당하면 발급한 때가 공급시기라 그대로 공제. 해당하지 않으면 거래사실이 확인되어 "
                          "결정·경정하는 경우에 한해 공제(2022.2.14.까지 공급분은 종전 영 제75조8호 — 공급시기가 발급일부터 30일 이내, 영 제32419호 부칙 제10조)"), False
        return False, (f"공급시기({sd.isoformat()})가 발급일({id_.isoformat()})부터 30일({advance_end.isoformat()})을 넘음 — 불공제(법 제39조①2호, 2022.2.14.까지 공급분은 종전 영 제75조8호의 30일, 영 제32419호 부칙 제10조). "
                       "법 제17조에 따라 발급한 때가 공급시기가 되는 경우라면 그 날을 공급시기로 넣어 다시 계산(vat_supply_timing)"), False
    if id_ < sd:
        # 공급시기 전에 발급받은 것: 법 제17조에 해당하면 발급한 때가 공급시기(정상). 아니면 영 제75조8호 — 공급시기가 발급일부터 6개월 이내 + 결정·경정
        advance_end = _after(id_, window.value["advance_months"])
        if sd <= advance_end:
            return True, ("공급시기 전에 발급받음 — 법 제17조(대가를 받고 발급한 경우 등)에 해당하면 발급한 때가 공급시기라 그대로 공제. 해당하지 않으면 거래사실이 확인되어 "
                          "결정·경정하는 경우에 한해 공제(영 제75조8호 — 공급시기가 발급일부터 6개월 이내)"), False
        return False, (f"공급시기({sd.isoformat()})가 발급일({id_.isoformat()})부터 6개월({advance_end.isoformat()})을 넘음 — 불공제(법 제39조①2호, 영 제75조8호). "
                       "법 제17조에 따라 발급한 때가 공급시기가 되는 경우라면 그 날을 공급시기로 넣어 다시 계산(vat_supply_timing)"), False
    if id_ <= sd or id_ <= 발급기한:
        # 정상: 발급일 = 공급시기 또는 발급일 ≤ 발급기한
        return True, None, False
    elif 발급기한 < id_ <= 확정신고기한:
        # 지연수취(법 제60조⑦1호, 영 제75조3호): 발급기한 < 발급일 ≤ 확정신고기한
        return True, "지연수취 — 가산세 대상(법 제60조⑦1호, 영 제75조3호)" + (넘김3 if (id_ > _raw or _r0["표_밖_연도"]) else ""), True
    elif 확정신고기한 < id_ <= oya:
        # 지연수취(영 제75조7호): 확정신고기한 < 발급일 ≤ 확정신고기한 + 6개월(2022.2.15. 이후 공급분 1년) — 공제는 수정신고·경정청구서 제출 또는 결정·경정이 있어야(7호 각 목)
        return True, f"지연수취 — 가산세 대상(법 제60조⑦), 확정신고기한 뒤 {기간} 이내 발급분 공제는 수정신고·경정청구 또는 결정·경정이 있는 경우에 한함(영 제75조7호)" + 넘김, True
    elif 기간 is None:
        return False, (f"발급일이 확정신고기한({확정신고기한.isoformat()}) 뒤 — 불공제(법 제39조①2호). 확정신고기한 뒤 발급분을 공제하는 영 제75조7호는 "
                       "2019.2.12. 이후 공급받는 분부터(영 제29535호 부칙 제2조)"), False
    else:
        # 불공제(법 제39조①2호, 영 제75조)
        return False, (f"발급일이 확정신고기한({확정신고기한.isoformat()})으로부터 {기간} 초과 — 불공제(법 제39조①2호, 영 제75조7호"
                       + ("; 2022.2.14.까지 공급분은 6개월, 영 제32419호 부칙 제10조" if 기간 == "6개월" else "") + ")" + 넘김), False


def vat_input_tax_deduction(period, filing, items):
    """매입세액 공제 판정(부가법 제38조·제39조·제46조, 영 제75조).
    입력: period='YYYY-1'|'YYYY-2', filing='예정'|'확정', items=[{항목, 증빙, 공급가액?|공급대가?, 성격,
           공급자?, 공급시기?, 발급일?, 발급특례?, 실제공급가액?}].
    결과: {공제매입세액, 불공제매입세액, 지연수취_가산세}, 계산.항목별: [{항목, 세액, 공제세액, 불공제사유?}], 판단: [{항목, 결론, 근거}]."""
    if filing not in ("예정", "확정"):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"filing='{filing}'은(는) 지원하지 않음 — '예정' 또는 '확정'"]}
    pv = _validate_period(period)
    if pv: return pv
    _period(period)

    항목들 = []
    for it in items:
        항목 = it.get("항목", "")
        증빙 = it.get("증빙", "")
        성격 = it.get("성격", "")
        공급자 = it.get("공급자", "일반과세자")
        공급시기 = it.get("공급시기")
        발급일 = it.get("발급일")
        발급특례 = it.get("발급특례", True)
        실제공급가액 = it.get("실제공급가액")
        공급가액 = it.get("공급가액")
        공급대가 = it.get("공급대가")

        문제 = []
        # 음수 금액 검증
        for key, val in (("공급가액", 공급가액), ("공급대가", 공급대가), ("실제공급가액", 실제공급가액)):
            if val is not None and val < 0:
                문제.append(f"항목 '{항목}': {key}={val} — 음수 입력 불가")
        if 증빙 not in _VALID_EVIDENCE:
            문제.append(f"증빙='{증빙}'은(는) 허용값이 아님 — 허용: {sorted(_VALID_EVIDENCE)}")
        if 성격 not in _VALID_NATURE:
            문제.append(f"성격='{성격}'은(는) 허용값이 아님 — 허용: {sorted(_VALID_NATURE)}")
        if 공급자 not in _VALID_SUPPLIER:
            문제.append(f"공급자='{공급자}'은(는) 허용값이 아님 — 허용: {sorted(_VALID_SUPPLIER)}")
        if 공급가액 is None and 공급대가 is None:
            문제.append("공급가액·공급대가 모두 없음 — 하나 이상 입력 필요")
        # 매입세액은 공급받는 시기가 속하는 과세기간의 매출세액에서 공제(법 제38조제2항) — 공급시기가 이 과세기간 뒤면 이 신고의 매입세액이 아님(0.59.1)
        if isinstance(공급시기, str) and len(공급시기) >= 10 and 공급시기[:10] > _period_end(period):
            문제.append(f"항목 '{항목}': 공급시기 {공급시기[:10]}가 과세기간 {period}(~{_period_end(period)}) 뒤 — 매입세액은 공급받는 시기가 속하는 과세기간에 공제"
                        "(부가가치세법 제38조제2항). 공급시기나 period를 확인하세요")
        if 문제:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
        항목들.append(it)

    calc_items = []
    판단 = []
    주의 = []
    공제합계 = 0
    불공제합계 = 0
    지연수취_가산세_합계 = 0

    for it in 항목들:
        항목 = it["항목"]
        증빙 = it["증빙"]
        성격 = it["성격"]
        공급자 = it.get("공급자", "일반과세자")
        공급시기 = it.get("공급시기")
        발급일 = it.get("발급일")
        발급특례 = it.get("발급특례", True)
        실제공급가액 = it.get("실제공급가액")
        공급가액 = it.get("공급가액")
        공급대가 = it.get("공급대가")

        불공제사유 = None
        판단문 = ""
        지연수취 = False
        항목_공급가액 = None  # 지연수취 가산세 계산을 위한 공급가액

        # 1. 성격별 불공제
        if 성격 == "접대":
            불공제사유 = "법 제39조①6호: 접대비 — 매입세액 불공제"
        elif 성격 == "비영업용승용차":
            불공제사유 = "법 제39조①5호: 비영업용 소형승용차(사업용 제외) 관련 매입세액 불공제"
        elif 성격 == "토지관련":
            불공제사유 = "법 제39조①7호·영 제80조: 토지 조성·형질변경 및 철거 목적 건물 취득·철거비 관련 매입세액 불공제"
        elif 성격 == "면세사업":
            불공제사유 = "법 제39조①7호: 면세사업 관련 매입세액 불공제"
        elif 성격 == "사업무관":
            불공제사유 = "법 제39조①4호: 사업과 직접 관련 없는 지출에 대한 매입세액 불공제"

        # 2. 증빙 '영수증'
        if not 불공제사유 and 증빙 == "영수증":
            불공제사유 = "법 제39조①2호 취지: 적격증빙 아닌 영수증 — 매입세액 불공제"

        # 3. 신용카드·현금영수증 + 간이과세자_영수증
        if not 불공제사유 and 증빙 in ("신용카드", "현금영수증") and 공급자 == "간이과세자_영수증":
            불공제사유 = "법 제46조③ 단서·영 제88조⑤: 신규 간이과세자 영수증 발급분 — 매입세액 불공제"
        # 3-2. 간이과세자가 발급한 신용카드매출전표·현금영수증: 2021.6.30.까지 공급분은 전부 불공제
        #      (법 제46조③ 2020.12.22. 개정 전 "일반과세자로부터", 2021.7.1. 시행 — 법률 제17653호 부칙 제1조)
        if not 불공제사유 and 증빙 in ("신용카드", "현금영수증") and 공급자 == "간이과세자_세금계산서":
            if 공급시기:
                전 = 공급시기 < rate_bounds("vat.simplified_receipt")[0].isoformat()
            else:
                전 = period <= _LAST_OLD_RECEIPT_PERIOD      # 공급시기가 없으면 과세기간으로: 2021년 제1기까지는 2021.6.30. 이전 공급
            if 전:
                불공제사유 = ("법 제46조③(2020.12.22. 개정 전): 2021.6.30.까지 공급분은 일반과세자가 발급한 신용카드매출전표·현금영수증만 공제 — "
                          "간이과세자 발급분 매입세액 불공제")

        # 4. 세금계산서 + 공급시기·발급일 있는 경우
        if not 불공제사유 and 증빙 == "세금계산서" and 공급시기 and 발급일:
            폐업일 = it.get("폐업일")
            if 폐업일:
                try:
                    _cd, _sd = date.fromisoformat(str(폐업일)), date.fromisoformat(str(공급시기))
                except ValueError:
                    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"'{항목}': 폐업일='{폐업일}'·공급시기='{공급시기}' — YYYY-MM-DD"]}
                if not (_sd <= _cd and (_sd.year, _sd.month <= 6) == (_cd.year, _cd.month <= 6)):
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"'{항목}': 폐업일({폐업일})은 공급시기({공급시기})와 같은 과세기간 안의 공급시기 이후 날이어야 함 — 폐업한 과세기간의 매입에만 넣음"]}
            공제, msg, 지연수취 = _is_late_invoice_deduction(공급시기, 발급일, 발급특례, str(폐업일) if 폐업일 else None)
            if 공제 is None:
                return {"error": "이 도구가 다루지 않는 경우 — 계산하지 않음", "문제": [f"'{항목}': {msg}"]}
            if msg and "영 제75조8호" in msg and 공제:
                주의.append(f"'{항목}': 공급시기 전에 발급받은 세금계산서 — 법 제17조에 해당하지 않으면 매입세액 공제는 거래사실이 확인되어 세무서장등이 결정·경정하는 경우에 한함(영 제75조8호). "
                          "그 경우 해당 신고에서 바로 공제하지 못함")
            if (지연수취 or not 공제) and 발급일 > 공급시기 and not 폐업일 and not any("폐업한 과세기간" in x for x in 주의):
                주의.append("세금계산서를 늦게 받은 항목의 '확정신고기한'은 7.25.·다음 해 1.25.로 계산 — 폐업한 과세기간의 매입이면 폐업일이 속한 달의 다음 달 25일(법 제49조①)이므로 항목에 폐업일을 넣어 다시 계산")
            if not 공제:
                불공제사유 = msg
            elif msg:
                판단문 = msg
                if "영 제75조7호" in msg:
                    기간 = select_rate("vat.invoice_window", date.fromisoformat(공급시기)).value["label"]
                    주의.append(f"'{항목}': 확정신고기한 뒤 {기간} 안에 발급받은 세금계산서 — 매입세액 공제는 수정신고·경정청구서를 낼 때 함께 제출하거나 "
                              "결정·경정이 있는 경우에 한함(영 제75조7호). 그 절차 없이 해당 신고에서 바로 공제하지 못함. 지연수취 가산세(법 제60조⑦)는 별도")

        # 세액 계산
        if 실제공급가액 is not None:
            세액 = 실제공급가액 * 10 // 100
            if 불공제사유:
                # 다른 불공제 사유가 우선 — 공제세액 0, 착오 기재 문장은 결론 문구로 쓰지 않음
                공제세액 = 0
            else:
                # 실제공급가액으로 공제되는 착오 기재 항목 — 불공제사유는 None, 판단문만 그 문장
                판단문 = "착오 기재 — 그 밖의 증빙으로 실제 거래 확인 시 실제분 공제 (영 제75조2호)"
                공제세액 = 실제공급가액 * 10 // 100
                항목_공급가액 = 실제공급가액
        elif 공급가액 is not None:
            세액 = 공급가액 * 10 // 100
            공제세액 = 세액 if not 불공제사유 else 0
            항목_공급가액 = 공급가액
        else:
            세액 = int(공급대가 * 10 / 110)
            공제세액 = 세액 if not 불공제사유 else 0
            # 공급대가인 경우 공급가액 = 공급대가 × 100/110 (원 미만 버림)
            항목_공급가액 = int(공급대가 * 100 / 110)

        if 불공제사유:
            불공제합계 += 세액 - 공제세액

        공제합계 += 공제세액

        # 지연수취 가산세 계산
        if 지연수취 and 항목_공급가액 is not None:
            rate = invoice_penalty_rate("지연수취", 공급시기)
            지연수취_가산세_합계 += _floor(항목_공급가액, rate)

        calc_items.append({
            "항목": 항목,
            "세액": 세액,
            "공제세액": 공제세액,
            "불공제사유": 불공제사유,
        })
        if 불공제사유 or 판단문:
            if 불공제사유:
                결론 = "불공제"
            else:
                결론 = "공제 — " + 판단문
            판단.append({"항목": 항목, "결론": 결론, "근거": 불공제사유 or 판단문})

    계산 = {
        "항목별": 계산_항목별(calc_items),
    }
    return {"공제매입세액": 공제합계, "불공제매입세액": 불공제합계, "지연수취_가산세": 지연수취_가산세_합계, "계산": 계산, "판단": 판단,
            **({"주의": 주의} if 주의 else {})}


def 계산_항목별(items):
    """계산.항목별 리스트 정리."""
    return [{"항목": it["항목"], "세액": it["세액"], "공제세액": it["공제세액"],
             "불공제사유": it["불공제사유"]} for it in items]


# ── 부가세 판정 도구: 간주공급·판매 과세표준 판정(부가법 제10조, 영 제19조의2·제20조·제66조) ──

_VALID_TRADE = {"판매", "면세전용", "비영업용승용차전용", "타사업장반출", "개인적공급", "사업상증여", "폐업시잔존"}


def _deemed_market_value(자산):
    """감가상각 간주시가 = 취득가액 × (1 − 체감률 × 경과과세기간수), 0 미만 0.
    자산: {구분:'건물'|'구축물'|'기타', 취득가액, 취득일, 공급일}. period: 'YYYY-1'|'YYYY-2'."""
    체감률 = 0.05 if 자산["구분"] in ("건물", "구축물") else 0.25
    n = elapsed_periods(자산["취득일"], 자산["공급일"])
    간주시가 = _floor(자산["취득가액"], 1 - _x(체감률) * n)
    return max(0, 간주시가)


# 영 제19조의2 3호 사용인 선물 구분(평소 말 → 구분)
_GIFT_CAT = {"경조사": "경조사", "설날·추석": "설날·추석", "설날추석": "설날·추석", "명절": "설날·추석", "설날": "설날·추석",
             "추석": "설날·추석", "설": "설날·추석", "창립기념일·생일": "창립기념일·생일", "창립기념일생일": "창립기념일·생일",
             "창립기념일": "창립기념일·생일", "생일": "창립기념일·생일", "기념일": "창립기념일·생일"}


def _gift_group(cat, yh):
    """사용인 1명당 연간 10만원 한도를 따로 세는 묶음(영 제19조의2 3호 각 목).
    2020.10.7. 개정(대통령령 제31087호 부칙 제2조, 시행일이 속하는 과세기간 공급분부터 → 2020년 제2기~): 가목 경조사 / 나목 설날·추석·창립기념일·생일 등.
    2024.11.12. 개정(대통령령 제34993호 부칙 제2조, 시행일이 속하는 과세기간 제공분부터 → 2024년 제2기~): 나목 설날·추석 / 다목 창립기념일·생일 등."""
    if cat == "경조사":
        return "가목(경조사)"
    rule = select_rate("vat.employee_gift", _half_start(yh))
    if rule and rule.value["split"]:
        return "나목(설날·추석)" if cat == "설날·추석" else "다목(창립기념일·생일 등)"
    return "나목(설날·추석·창립기념일·생일 등)"


def vat_deemed_supply_items(period, items):
    """간주공급·판매 과세표준 판정(부가법 제10조, 영 제19조의2·제20조·제66조).
    입력: period, items=[{항목, 거래, 매입세액공제(bool), 금액?|시가?|감가상각?, 사용인_구분?, 인원?, 1인당_연간금액?, 견본_광고선전물?, 취득구분?}].
      취득구분(선택): '자기매입'(기본) | '사업양수'(사업양도로 취득, 양도자가 매입세액 공제받은 재화 — 제10조①2호) | '수출영세율'(영세율 적용받은 재화 — 제10조①3호).
        '사업양수'·'수출영세율'이면 매입세액공제가 False여도 간주공급 대상(시가·감가상각 간주시가 그대로). 양수 재화의 경과 과세기간은 사업을 양도한 자가 당초 취득한 날부터 셈(부가46015-1921, 1999.7.3.) — 취득일에 양도자의 당초 취득일을 입력.
    개인적공급의 10만원 한도는 사용인에게 준 경조사·설날·추석·창립기념일·생일 등 재화(영 제19조의2 3호)에만 — 목별로 사용인 1명당 연간 10만원,
    초과액만 공급. 사용인_구분·인원·1인당_연간금액이 모두 없으면 사업자 본인 사용 등으로 보고 시가 전액 과세.
    결과: {과세표준}, 계산.항목별: [{항목, 거래, 과세표준, 제외사유?}]."""
    pv = _validate_period(period)
    if pv: return pv
    yh = _period(period)
    gift_rule = select_rate("vat.employee_gift", _half_start(yh))

    항목들 = []
    for it in items:
        항목 = it.get("항목", "")
        거래 = it.get("거래", "")
        금액 = it.get("금액")
        시가 = it.get("시가")
        감가상각 = it.get("감가상각")
        인당연액 = it.get("1인당_연간금액")
        반출 = it.get("반출", "국내")  # B4 선택 입력 — '국내'(기본) | '국외'
        if 반출 not in ("국내", "국외"):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"항목 '{항목}': 반출='{반출}' — 허용값: '국내' 또는 '국외'"],
                    "허용값": {"반출": ["국내", "국외"]}}
        문제 = []
        # 음수 금액 검증
        for key, val in (("금액", 금액), ("시가", 시가), ("1인당_연간금액", 인당연액)):
            if val is not None and val < 0:
                문제.append(f"항목 '{항목}': {key}={val} — 음수 입력 불가")
        if 감가상각 is not None:
            if not isinstance(감가상각, dict) or 감가상각.get("취득가액") is not None and 감가상각["취득가액"] < 0:
                문제.append(f"항목 '{항목}': 감가상각.취득가액={감가상각.get('취득가액')} — 음수 입력 불가")
            if isinstance(감가상각, dict):
                for field in ("취득일", "공급일"):
                    if _chk.is_impossible_ymd(감가상각.get(field)):
                        문제.append(f"항목 '{항목}': 감가상각.{field}={감가상각[field]!r} — YYYY-MM-DD 형식의 실제 날짜가 필요")
        인원 = it.get("인원")
        if 인원 is not None and (isinstance(인원, bool) or not isinstance(인원, int) or 인원 < 1):
            문제.append(f"항목 '{항목}': 인원={인원} — 1 이상의 정수(선물 받은 사용인 수)")
        구분 = it.get("사용인_구분")
        if 구분 is not None and _GIFT_CAT.get(str(구분).replace(" ", "")) is None:
            문제.append(f"항목 '{항목}': 사용인_구분='{구분}' — '경조사'|'설날·추석'|'창립기념일·생일' 중 하나(영 제19조의2 3호 각 목)")
        if 거래 == "개인적공급" and (구분 is not None or 인원 is not None or 인당연액 is not None) and gift_rule is None:
            문제.append(f"항목 '{항목}': 사용인 선물 10만원 한도 — 2020.10.7. 개정(초과액만 공급, 목별 한도) 전 과세기간({period})은 "
                      "'10만원 이하의 재화' 문언이라 지원하지 않음(영 제19조의2 3호, 대통령령 제31087호 부칙 제2조)")
        if 문제:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
        if 거래 not in _VALID_TRADE:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"항목 '{항목}': 거래='{거래}'은(는) 지원하지 않음 — 허용: {sorted(_VALID_TRADE)}"]}
        if 거래 == "판매" and it.get("금액") is None:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"항목 '{항목}'(판매): '금액' 입력 필요"]}
        if 거래 == "타사업장반출" and it.get("금액") is None:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"항목 '{항목}'(타사업장반출): '금액' 입력 필요"]}
        if 거래 in ("면세전용", "비영업용승용차전용", "개인적공급", "사업상증여", "폐업시잔존"):
            if it.get("매입세액공제") is None:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"항목 '{항목}'({거래}): '매입세액공제' 입력 필요"]}
            if it.get("시가") is None and it.get("감가상각") is None:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"항목 '{항목}'({거래}): '시가' 또는 '감가상각' 입력 필요"]}
        항목들.append(it)

    calc_items = []
    과세표준합계 = 0
    영세율_과세표준 = 0    # B4: 국외 반출 사업상은 과세거래에서 제외, 영세율 과세표준
    판단 = []
    누계: dict = {}   # 목 → (인원, 이번까지 1인당 연간 누계) — 1인당_연간금액이 없을 때 같은 목 선물을 입력 순서대로 쌓음

    for it in 항목들:
        항목 = it["항목"]
        거래 = it["거래"]
        매입세액공제 = it.get("매입세액공제")
        금액 = it.get("금액")
        시가 = it.get("시가")
        감가상각 = it.get("감가상각")
        인당연액 = it.get("1인당_연간금액")
        견본 = it.get("견본_광고선전물")
        반출 = it.get("반출", "국내")  # B4: '국내'(기본) | '국외'

        과세표준 = 0
        제외사유 = None
        계산항목_영세율 = False  # B4: 반출='국외' + 사업상증여 시 True

        if 거래 == "판매":
            과세표준 = 금액
        elif 거래 == "타사업장반출":
            과세표준 = 금액
        elif 거래 in ("면세전용", "비영업용승용차전용", "개인적공급", "사업상증여", "폐업시잔존"):
            취득구분 = it.get("취득구분", "자기매입")  # 기본: 자기매입
            if 취득구분 not in ("자기매입", "사업양수", "수출영세율"):
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"항목 '{항목}': 취득구분 '{취득구분}' — 허용값: 자기매입, 사업양수, 수출영세율"]}

            # 사업양수·수출영세율은 매입세액공제가 False여도 간주공급 대상 (제10조①2호·3호)
            if not 매입세액공제 and 취득구분 == "자기매입":
                제외사유 = "매입세액 공제받지 않은 재화 — 간주공급 아님 (법 제10조 괄호)"
            else:
                if 감가상각:
                    과세표준 = _deemed_market_value(감가상각)
                else:
                    과세표준 = 시가
                구분 = it.get("사용인_구분")
                인원 = it.get("인원")
                # 취득구분에 따른 근거 표시
                if 취득구분 == "사업양수":
                    판단.append({"항목": 항목, "결론": "사업양수 재화 — 양도자가 매입세액 공제받은 재화(제10조①2호). 경과 과세기간은 사업을 양도한 자가 당초 취득한 날부터 셈 — 취득일에 양도자의 당초 취득일을 입력(부가46015-1921, 1999.7.3.)",
                               "근거": "부가가치세법 제10조①2호"})
                elif 취득구분 == "수출영세율":
                    판단.append({"항목": 항목, "결론": "수출영세율 재화 — 영세율 적용받은 재화(제10조①3호)",
                               "근거": "부가가치세법 제10조①3호"})

                if 거래 == "개인적공급" and (구분 is not None or 인원 is not None or 인당연액 is not None):
                    # 영 제19조의2 3호: 각 목별로 사용인 1명당 연간 10만원 한도, 초과액만 재화의 공급
                    n = 인원 or 1
                    목 = _gift_group(_GIFT_CAT[str(구분).replace(" ", "")], yh) if 구분 is not None else f"목 미입력({항목})"
                    pp = _x(과세표준) / n                       # 이번 선물 1인분
                    if 인당연액 is not None:
                        after = _x(인당연액)
                        if after < pp:
                            return {"error": "입력 확인 필요 — 계산하지 않음",
                                    "문제": [f"항목 '{항목}': 1인당_연간금액 {인당연액:,}원 < 이번 선물 1인분 {float(pp):,.0f}원(시가 ÷ 인원 {n}) — "
                                           "여러 사람 몫 합계면 인원을 넣고, 1인당_연간금액은 이 선물을 포함한 그 목의 1인당 연간 누계"]}
                    else:
                        if 목 in 누계 and 누계[목][0] != n:
                            return {"error": "입력 확인 필요 — 계산하지 않음",
                                    "문제": [f"항목 '{항목}': 같은 목({목}) 선물의 인원이 다름 — 사람별 연간 누계를 1인당_연간금액으로 항목마다 넣어 주세요"]}
                        after = (누계[목][1] if 목 in 누계 else 0) + pp
                    누계[목] = (n, after)
                    before = after - pp
                    면제_1인 = min(pp, max(_x(0), gift_rule.value["cap"] - before))
                    과세표준 = _floor(_x(과세표준) - 면제_1인 * n)
                    식 = (f"1인 연간 누계 {float(before):,.0f} → {float(after):,.0f}원, 10만원 넘는 부분 "
                         f"{float(pp - 면제_1인):,.0f}원 × {n}명")
                    if 과세표준 == 0:
                        제외사유 = f"사용인 1명당 연간 10만원 이하({목}) — 공급 아님 (영 제19조의2 3호; {식})"
                    else:
                        판단.append({"항목": 항목, "결론": f"10만원 초과액만 공급 — {식}",
                                   "근거": f"부가가치세법 시행령 제19조의2 3호 {목}(각 목별 사용인 1명당 연간 10만원)"})
                    if 구분 is None:
                        판단.append({"항목": 항목, "결론": "사용인_구분 미입력 — 이 항목만으로 한도 계산(같은 목 다른 선물과 합산하지 않음)",
                                   "근거": "부가가치세법 시행령 제19조의2 3호(경조사 / 설날·추석 / 창립기념일·생일 등 목별 한도)"})
                elif 거래 == "개인적공급":
                    판단.append({"항목": 항목, "결론": "10만원 한도 적용 안 함 — 사용인에게 준 경조사·설날·추석·창립기념일·생일 등 재화가 아님(사업자 본인·가사 사용 등). "
                                                   "사용인 선물이면 사용인_구분·인원·1인당_연간금액을 넣으세요",
                               "근거": "부가가치세법 제10조④, 시행령 제19조의2 3호"})
                # 견본·광고선전물 제외가 먼저 적용(영 제20조 1호) — 반출='국외'이어도 견본품이면 공급 자체가 아님
                if 거래 == "사업상증여" and 견본:
                    과세표준 = 0
                    제외사유 = "견본·광고선전물 — 공급 아님 (법 제10조⑤ 단서)"

                # B4: 해외 무상 반출 — 사업상증여 + 반출='국외'이고 견본 제외가 아니면 수출로 영세율(법 제21조제2항제1호)
                if 거래 == "사업상증여" and 반출 == "국외" and 제외사유 is None:
                    영세율_과세표준 += 과세표준
                    과세표준 = 0
                    계산항목_영세율 = True
                    판단.append({"항목": 항목, "결론": "외국 반출 — 수출로 영세율(세액 0), 수출신고 필요(법 제21조제2항제1호)",
                               "근거": "부가가치세법 제21조제2항제1호, 시행령 제20조"})

        과세표준합계 += 과세표준
        계산항목 = {"항목": 항목, "거래": 거래, "과세표준": 과세표준}
        if 계산항목_영세율:
            계산항목["영세율"] = True
        if 제외사유:
            계산항목["제외사유"] = 제외사유
            판단.append({"항목": 항목, "결론": "공급 아님(제외)", "근거": 제외사유})
        else:
            판단.append({"항목": 항목, "결론": f"과세표준 {과세표준:,}원", "근거": f"{거래} — 과세표준"})
        calc_items.append(계산항목)

    계산 = {"항목별": calc_items}
    if 판단:
        계산["판단"] = 판단
    return {"과세표준": 과세표준합계, "영세율_과세표준": 영세율_과세표준, "계산": 계산, "판단": 판단}


# ── 일반과세자 부가가치세 신고서(별지 제21호서식) 집계 ──────────────────────────────────────────
# 부품 도구(vat_input_tax_deduction·common_input_tax·vat_bad_debt_credit·vat_card_sales_credit·
# invoice_penalty_bundle·late_payment_penalty)의 결과를 받아 별지 제21호서식 제1쪽 ① 신고내용 순서로 합산.
# 새 세법 판단은 하지 않음 — 불공제·대손·안분·가산세는 입력값을 그대로 사용.

E_FILING_CREDIT = [(row.start.isoformat(), row.value) for row in rate_rows("vat.electronic_filing")]


def e_filing_credit_amount(filed_on: str, kind: str) -> int:
    """전자신고세액공제액(조세특례제한법 제104조의8②, 시행령 제104조의5③④).
    kind='예정'이면 0(③: 확정신고·제67조 신고만), filed_on이 표 범위 이전이면 NoYearTable.
    filed_on = YYYY-MM-DD(신고일). 확정신고 기한 기본값 서버-side에서 넣어 호출."""
    if kind == "예정":
        return 0
    s = str(filed_on)
    last = None
    for threshold, amount in E_FILING_CREDIT:
        if s >= threshold:
            last = amount
    if last is None:
        raise NoYearTable(f"전자신고세액공제 연도표 없음: filed_on={s}(2010-02-18 이전)")
    return last


def default_filed_on(year: int, period: str) -> str:
    """filed_on 생략 시 확정신고 기한(1기 YYYY-07-25, 2기 YYYY+1-01-25)."""
    if period == "1":
        return f"{year}-07-25"
    return f"{year + 1}-01-25"


# 부가가치세법 제63조제4항·제47조제1항, 시행령 제89조제2항.
# 2023.7.1. 이후 공급분부터 적용(법률 제19194호 부칙 제3조).
_INVOICE_ROWS = rate_rows("vat.electronic_invoice")
_INVOICE_ENDS = [row.start - 1 for row in _INVOICE_ROWS[1:]] + [rate_bounds("vat.electronic_invoice")[1]]
SIMPLIFIED_E_INVOICE_CREDIT = [
    (row.start, end, row.value["per_invoice"], row.value["cap"]) for row, end in zip(_INVOICE_ROWS, _INVOICE_ENDS)
]
SIMPLIFIED_E_FILING_BASIS = "조세특례제한법 제104조의8제2항, 시행령 제104조의5제3항·제4항"
SIMPLIFIED_E_INVOICE_BASIS = "부가가치세법 제63조제4항·제6항, 제47조제1항, 시행령 제89조제2항"


def simplified_electronic_credits(year, remaining_tax, e_filing, filed_on, e_invoice_count, e_invoice_credit_used):
    """제44호서식 순서대로 남은 본세에서 공제한다. 발급 건수는 공제 요건을 충족한 건만 받는다."""
    from .inputs import to_date

    if e_invoice_count < 0 or e_invoice_credit_used < 0:
        raise ValueError("전자세금계산서 발급 건수와 기공제액은 0 이상이어야 합니다.")
    filing_credit = 0
    invoice_credit = 0
    if e_filing:
        filing_date = to_date("filed_on", filed_on or default_filed_on(year, "2"))
        filing_credit = min(remaining_tax, e_filing_credit_amount(filing_date.isoformat(), "확정"))
    for first, last, per_invoice, annual_cap in SIMPLIFIED_E_INVOICE_CREDIT:
        if first <= year <= last:
            invoice_credit = min(remaining_tax - filing_credit, e_invoice_count * per_invoice,
                                 max(0, annual_cap - e_invoice_credit_used))
            break
    return filing_credit, invoice_credit


# 원장형 입력 허용 항목 — 공급·매입·세액 각 항목명(명세 1-3 표, 가운뎃점 U+00B7)
_LEDGER_SUPPLY = {  # 공급 항목 → 입력 키
    "세금계산서 발급분": "sales_invoice",
    "매입자발행 세금계산서": "sales_buyer_invoice",
    "신용카드·현금영수증 발행분": "sales_card_cash",
    "기타 매출": "sales_other",
    "간주공급": "deemed_supply",
    "영세율 세금계산서 발급분": "sales_zero_invoice",
    "영세율 기타": "sales_zero_other",
    "예정신고 누락 매출": "prelim_omitted_sales",
}
_LEDGER_PURCHASE = {  # 매입 항목 → 입력 키
    "세금계산서 수취분 일반매입": "purchase_invoice",
    "세금계산서 수취분 고정자산": "purchase_invoice_fixed",
    "예정신고 누락 매입": "prelim_omitted_purchase",
    "매입자발행 세금계산서 수취": "purchase_buyer_invoice",
    "신용카드·현금영수증 수취분": "purchase_card_cash",
}
_LEDGER_TAX = {  # 세액 항목 → 입력 키
    "의제매입세액": "purchase_deemed",
    "그 밖의 공제매입세액": "purchase_other_credit",
    "변제대손세액": "recovered_input",
    "공제받지 못할 매입세액": "nondeductible",
    "공통매입세액 면세사업분": "common_nondeductible",
    "대손세액": "bad_debt_credit",
    "수입분 납부유예": "import_vat_deferred",
}
_LEDGER_ALLOWED = {
    "공급": _LEDGER_SUPPLY,
    "매입": _LEDGER_PURCHASE,
    "세액": _LEDGER_TAX,
}


def validate_ledger_entries(ledger: dict):
    """원장형 입력 항목 검사(명세서 1-3).
    문제 없으면 (집계된 금액 dict, None) 반환, 모르는 항목이 있으면 (None, 오류 dict) 반환.
    오류 dict에는 "문제"(문제 항목 목록)와 "허용값"(공급·매입·세액 각 허용 항목)이 있다."""
    문제_항목 = []
    집계 = {"공급": {}, "매입": {}, "세액": {}}

    for 구분, 허용표 in _LEDGER_ALLOWED.items():
        항목합 = {}
        for 행 in ledger.get(구분, []):
            항목명 = str((행 or {}).get("항목", "")).strip()
            금액 = int((행 or {}).get("금액", 0))
            if 항목명 not in 허용표:
                문제_항목.append(항목명)
                continue
            입력키 = 허용표[항목명]
            항목합[입력키] = 항목합.get(입력키, 0) + 금액
        집계[구분] = 항목합

    if 문제_항목:
        return (None, {
            "error": "입력 확인 필요 — 계산하지 않음",
            "문제": [f"어휘에 없는 원장 항목: {', '.join(문제_항목)}"],
            "허용값": {g: list(m.keys()) for g, m in _LEDGER_ALLOWED.items()},
        })
    return (집계, None)


def vat_return_general(inputs: dict) -> dict:
    """일반과세자 부가가치세 신고서(별지 제21호서식 제1쪽 ① 신고내용) 집계.
    부품 도구 결과를 받아 (30) 차감ㆍ가감하여 납부할 세액(환급세액)까지 합산. 새 세법 판단은 하지 않음."""
    # ── 입력 추출(기본 0) ──
    int(inputs.get("year", 0))   # 숫자가 아니면 여기서 오류(값은 쓰지 않음)
    kind = str(inputs.get("kind", "확정"))
    e_filing_credit_given = int(inputs.get("e_filing_credit", 0))
    sales_invoice = int(inputs.get("sales_invoice", 0))
    sbi_amount = int(inputs.get("sales_buyer_invoice", 0))
    sales_card_cash = int(inputs.get("sales_card_cash", 0))
    sales_other = int(inputs.get("sales_other", 0))
    deemed_supply = int(inputs.get("deemed_supply", 0))
    sales_zero_invoice = int(inputs.get("sales_zero_invoice", 0))
    sales_zero_other = int(inputs.get("sales_zero_other", 0))
    prelim_omitted_sales = int(inputs.get("prelim_omitted_sales", 0))
    bad_debt_credit = int(inputs.get("bad_debt_credit", 0))
    purchase_invoice = int(inputs.get("purchase_invoice", 0))
    import_vat_deferred = int(inputs.get("import_vat_deferred", 0))
    purchase_invoice_fixed = int(inputs.get("purchase_invoice_fixed", 0))
    prelim_omitted_purchase = int(inputs.get("prelim_omitted_purchase", 0))
    pbi_amount = int(inputs.get("purchase_buyer_invoice", 0))
    purchase_card_cash = int(inputs.get("purchase_card_cash", 0))
    purchase_deemed = int(inputs.get("purchase_deemed", 0))
    purchase_other_credit = int(inputs.get("purchase_other_credit", 0))
    recovered_input = int(inputs.get("recovered_input", 0))
    nondeductible = int(inputs.get("nondeductible", 0))
    common_nondeductible = int(inputs.get("common_nondeductible", 0))
    other_credit = int(inputs.get("other_credit", 0))
    card_sales_credit_val = int(inputs.get("card_sales_credit", 0))
    small_biz_reduction = int(inputs.get("small_biz_reduction", 0))
    prelim_refund_pending = int(inputs.get("prepaid_refund_pending", 0))
    prepaid_assessed = int(inputs.get("prepaid_assessed", 0))
    occasional_assessed = int(inputs.get("occasional_assessed", 0))
    prepaid_by_transferee = int(inputs.get("prepaid_by_transferee", 0))
    prepaid_buyer_special = int(inputs.get("prepaid_buyer_special", 0))
    prepaid_by_card_company = int(inputs.get("prepaid_by_card_company", 0))
    penalties = list(inputs.get("penalties", []))
    ledger = inputs.get("ledger")

    # ── ledger 집계(있으면) ──
    if ledger is not None:
        집계, 검증오류 = validate_ledger_entries(ledger)
        if 검증오류:
            return 검증오류
        # ledger로 들어오는 입력 키
        sales_invoice = 집계["공급"].get("sales_invoice", 0)
        sbi_amount = 집계["공급"].get("sales_buyer_invoice", 0)
        sales_card_cash = 집계["공급"].get("sales_card_cash", 0)
        sales_other = 집계["공급"].get("sales_other", 0)
        deemed_supply = 집계["공급"].get("deemed_supply", 0)
        sales_zero_invoice = 집계["공급"].get("sales_zero_invoice", 0)
        sales_zero_other = 집계["공급"].get("sales_zero_other", 0)
        prelim_omitted_sales = 집계["공급"].get("prelim_omitted_sales", 0)
        purchase_invoice = 집계["매입"].get("purchase_invoice", 0)
        purchase_invoice_fixed = 집계["매입"].get("purchase_invoice_fixed", 0)
        prelim_omitted_purchase = 집계["매입"].get("prelim_omitted_purchase", 0)
        pbi_amount = 집계["매입"].get("purchase_buyer_invoice", 0)
        purchase_card_cash = 집계["매입"].get("purchase_card_cash", 0)
        purchase_deemed = 집계["세액"].get("purchase_deemed", 0)
        purchase_other_credit = 집계["세액"].get("purchase_other_credit", 0)
        recovered_input = 집계["세액"].get("recovered_input", 0)
        nondeductible = 집계["세액"].get("nondeductible", 0)
        common_nondeductible = 집계["세액"].get("common_nondeductible", 0)
        bad_debt_credit = 집계["세액"].get("bad_debt_credit", 0)
        import_vat_deferred = 집계["세액"].get("import_vat_deferred", 0)

    # ── 입력 검증 ──
    음수검증대상 = {
        "sales_invoice": sales_invoice, "sales_buyer_invoice": sbi_amount,
        "sales_card_cash": sales_card_cash, "sales_other": sales_other,
        "deemed_supply": deemed_supply, "sales_zero_invoice": sales_zero_invoice,
        "sales_zero_other": sales_zero_other, "prelim_omitted_sales": prelim_omitted_sales,
        "purchase_invoice": purchase_invoice, "purchase_invoice_fixed": purchase_invoice_fixed,
        "prelim_omitted_purchase": prelim_omitted_purchase, "purchase_buyer_invoice": pbi_amount,
        "purchase_card_cash": purchase_card_cash, "purchase_deemed": purchase_deemed,
        "purchase_other_credit": purchase_other_credit, "recovered_input": recovered_input,
        "nondeductible": nondeductible, "common_nondeductible": common_nondeductible,
        "import_vat_deferred": import_vat_deferred, "other_credit": other_credit, "card_sales_credit": card_sales_credit_val,
        "small_biz_reduction": small_biz_reduction, "prepaid_refund_pending": prelim_refund_pending,
        "prepaid_assessed": prepaid_assessed, "occasional_assessed": occasional_assessed,
        "prepaid_by_transferee": prepaid_by_transferee, "prepaid_buyer_special": prepaid_buyer_special,
        "prepaid_by_card_company": prepaid_by_card_company,
    }
    for key, val in 음수검증대상.items():
        if val < 0:
            raise ValueError(f"{key}: 음수 입력 불가({val}) — bad_debt_credit만 음수 허용(회수분)")

    if kind == "예정":
        if prelim_refund_pending != 0 or prepaid_assessed != 0 or occasional_assessed != 0:
            raise ValueError("예정신고에는 예정신고 미환급세액·예정고지세액·수시부과세액을 넣지 않음")

    for p in penalties:
        if not isinstance(p, dict) or "kind" not in p or "amount" not in p:
            raise ValueError("penalties 각 항목은 {kind: 가산세 종류, amount: 0 이상의 원 단위 정수} 꼴로 넣으세요")
        if not isinstance(p["amount"], int) or isinstance(p["amount"], bool) or p["amount"] < 0:
            raise ValueError("penalties amount — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")

    # ── 계산 ──
    # 매출 과세표준: (1)~(4)+(7)
    과세표준 = sales_invoice + sbi_amount + sales_card_cash + sales_other + deemed_supply + prelim_omitted_sales
    영세율_과세표준 = sales_zero_invoice + sales_zero_other

    # (1)~(7) 세액
    세액_1 = sales_invoice * 10 // 100
    세액_2 = sbi_amount * 10 // 100
    세액_3 = sales_card_cash * 10 // 100
    세액_4 = (sales_other + deemed_supply) * 10 // 100
    세액_5 = 0  # 영세율
    세액_6 = 0  # 영세율
    세액_7 = prelim_omitted_sales * 10 // 100
    매출세액_합계 = 세액_1 + 세액_2 + 세액_3 + 세액_4 + 세액_5 + 세액_6 + 세액_7 + (-bad_debt_credit)
    대손세액_가감 = -bad_debt_credit

    # (10)~(14) 매입
    세액_10 = purchase_invoice * 10 // 100
    세액_11 = import_vat_deferred
    세액_12 = purchase_invoice_fixed * 10 // 100
    세액_13 = prelim_omitted_purchase * 10 // 100
    세액_14 = pbi_amount * 10 // 100
    세액_15 = purchase_card_cash * 10 // 100 + purchase_deemed + purchase_other_credit + recovered_input
    매입세액 = 세액_10 - 세액_11 + 세액_12 + 세액_13 + 세액_14 + 세액_15   # (16) = 칸별 세액의 합(서식 산식 그대로)

    # (17) 공제받지 못할 매입세액
    공제받지못할_매입세액 = nondeductible + common_nondeductible
    매입세액_차감계 = 매입세액 - 공제받지못할_매입세액

    납부환급세액 = 매출세액_합계 - 매입세액_차감계

    # (19) 전자신고세액공제
    if e_filing_credit_given:
        efc = e_filing_credit_given
    else:
        efc = 0
    # (1)~(7) 합 = sales_invoice + sbi_amount + sales_card_cash + sales_other + deemed_supply + prelim_omitted_sales + sales_zero_invoice + sales_zero_other
    매출_금액합 = sales_invoice + sbi_amount + sales_card_cash + sales_other + deemed_supply + prelim_omitted_sales + sales_zero_invoice + sales_zero_other
    매입_금액합 = purchase_invoice + purchase_invoice_fixed + prelim_omitted_purchase + pbi_amount + purchase_card_cash
    if 매출_금액합 == 0 and 매입_금액합 == 0 and efc > 0:
        efc = 0
        주의_목록 = ["조세특례제한법 제104조의8② 단서 — 매출가액과 매입가액이 없는 일반과세자는 전자신고세액공제 없음"]
    else:
        주의_목록 = []

    경감공제세액 = other_credit + efc

    # (20) 카드매출전표 발행공제
    카드공제 = card_sales_credit_val

    # (21) 합계
    경감공제_합계 = 경감공제세액 + 카드공제

    # (29) 가산세액 계
    가산세_합계 = sum(int(p["amount"]) for p in penalties)

    # (30) 차감ㆍ가감하여 납부할 세액(환급받을 세액)
    차감_가감_납부세액 = 납부환급세액 - 경감공제_합계 - small_biz_reduction - prelim_refund_pending \
        - prepaid_assessed - occasional_assessed - prepaid_by_transferee - prepaid_buyer_special - prepaid_by_card_company \
        + 가산세_합계
    납부세액 = max(0, 차감_가감_납부세액)
    환급세액 = max(0, -차감_가감_납부세액)

    # ── 결과 ──
    결과 = {
        "과세표준": 과세표준,
        "영세율_과세표준": 영세율_과세표준,
        "매출세액": 세액_1 + 세액_2 + 세액_3 + 세액_4 + 세액_5 + 세액_6 + 세액_7,
        "대손세액_가감": 대손세액_가감,
        "매출세액_합계": 매출세액_합계,
        "매입세액": 매입세액,
        "공제받지못할_매입세액": 공제받지못할_매입세액,
        "매입세액_차감계": 매입세액_차감계,
        "납부환급세액": 납부환급세액,
        "경감공제세액": 경감공제세액,
        "소규모감면세액": small_biz_reduction,
        "예정신고미환급세액": prelim_refund_pending,
        "예정고지세액": prepaid_assessed,
        "수시부과세액": occasional_assessed,
        "기납부세액_기타": prepaid_by_transferee + prepaid_buyer_special + prepaid_by_card_company,
        "가산세액계": 가산세_합계,
        "차가감_납부세액": 차감_가감_납부세액,
        "납부세액": 납부세액,
        "환급세액": 환급세액,
    }

    # ── 서식(0절 표 원문 이름 그대로, ㆍ는 U+318D) ──
    서식 = {
        "(1) 세금계산서 발급분": {"금액": sales_invoice, "세액": 세액_1},
        "(2) 매입자발행 세금계산서": {"금액": sbi_amount, "세액": 세액_2},
        "(3) 신용카드ㆍ현금영수증 발행분": {"금액": sales_card_cash, "세액": 세액_3},
        "(4) 기타(정규영수증 외 매출분)": {"금액": sales_other + deemed_supply, "세액": 세액_4},
        "(5) 영세율 세금계산서 발급분": {"금액": sales_zero_invoice, "세액": 세액_5},
        "(6) 영세율 기타": {"금액": sales_zero_other, "세액": 세액_6},
        "(7) 예정신고 누락분": {"금액": prelim_omitted_sales, "세액": 세액_7},
        "(8) 대손세액 가감": 대손세액_가감,
        "(9) 합계": 매출세액_합계,
        "(10) 일반매입": {"금액": purchase_invoice, "세액": 세액_10},
        "(11) 수출기업 수입분 납부유예": 세액_11,
        "(12) 고정자산매입": {"금액": purchase_invoice_fixed, "세액": 세액_12},
        "(13) 예정신고 누락분": {"금액": prelim_omitted_purchase, "세액": 세액_13},
        "(14) 매입자발행 세금계산서": {"금액": pbi_amount, "세액": 세액_14},
        "(15) 그 밖의 공제매입세액": 세액_15,
        "(16) 합계": 매입세액,
        "(17) 공제받지 못할 매입세액": 공제받지못할_매입세액,
        "(18) 차감계": 매입세액_차감계,
        "납부(환급)세액": 납부환급세액,
        "(19) 그 밖의 경감ㆍ공제세액": 경감공제세액,
        "(20) 신용카드매출전표등 발행공제 등": 카드공제,
        "(21) 합계": 경감공제_합계,
        "(22) 소규모 개인사업자 부가가치세 감면세액": small_biz_reduction,
        "(23) 예정신고 미환급세액": prelim_refund_pending,
        "(24) 예정고지세액": prepaid_assessed,
        "(25) 수시부과세액": occasional_assessed,
        "(26) 사업양수자가 대리납부한 세액": prepaid_by_transferee,
        "(27) 매입자 납부특례에 따라 납부한 세액": prepaid_buyer_special,
        "(28) 신용카드업자가 대리납부한 세액": prepaid_by_card_company,
        "(29) 가산세액 계": 가산세_합계,
        "(30) 차감ㆍ가감하여 납부할 세액(환급받을 세액)": 차감_가감_납부세액,
    }

    단계별 = [
        {"항목": "과세표준((1)~(4)+(7))", "금액": 과세표준,
         "근거": "별지 제21호서식 (1) 세금계산서 발급분 + (2) 매입자발행 + (3) 신용카드·현금영수증 + (4) 기타 + (7) 예정신고 누락분"},
        {"항목": "영세율 과세표준((5)+(6))", "금액": 영세율_과세표준,
         "근거": "별지 제21호서식 (5) 영세율 세금계산서 발급분 + (6) 영세율 기타"},
        {"항목": "매출세액((1)~(7) 세액)", "금액": 세액_1 + 세액_2 + 세액_3 + 세액_4 + 세액_5 + 세액_6 + 세액_7,
         "근거": "각 매출란 공급가액 × 10%(영세율 0%) — 부가가치세법 제37조"},
        {"항목": "대손세액 가감((8))", "금액": 대손세액_가감,
         "근거": "부가가치세법 제45조① 대손세액공제 — 공제분 음수, 회수분 양수"},
        {"항목": "매출세액 합계(㉮ = (1)~(7)+(8))", "금액": 매출세액_합계,
         "근거": "부가가치세법 제37조"},
        {"항목": "매입세액((16) = (10)−(11)+(12)+(13)+(14)+(15))", "금액": 매입세액,
         "근거": "부가가치세법 제38조·제39조"},
        {"항목": "공제받지 못할 매입세액((17))", "금액": 공제받지못할_매입세액,
         "근거": "부가가치세법 제39조 — 부품 도구 판정 결과 그대로"},
        {"항목": "매입세액 차감계(㉯ = (16)−(17))", "금액": 매입세액_차감계,
         "근거": "부가가치세법 제38조"},
        {"항목": "납부(환급)세액(㉰ = ㉮−㉯)", "금액": 납부환급세액,
         "근거": "부가가치세법 제45조·제48조·제49조"},
        {"항목": "경감ㆍ공제세액((19)+(20) = ㉱)", "금액": 경감공제_합계,
         "근거": "부가가치세법 제46조·제48조, 조세특례제한법 제104조의8②"},
        {"항목": "차감ㆍ가감하여 납부할 세액(환급액)((30))", "금액": 차감_가감_납부세액,
         "근거": "부가가치세법 제48조·제49조·제60조, 국고금 관리법 제47조"},
    ]

    근거 = ("부가가치세법 제37조·제38조·제39조·제45조·제46조·제48조·제49조·제60조, "
            "조세특례제한법 제104조의8②, 국고금 관리법 제47조, 별지 제21호서식(2026.3.20.)")

    # ── 원장대조(ledger 있는 경우만) ──
    if ledger is not None:
        대조_항목 = []
        for 구분, 매핑 in _LEDGER_ALLOWED.items():
            for 항목명, 입력키 in 매핑.items():
                원장금액 = 집계[구분].get(입력키, 0)
                대조_항목.append({"항목": 항목명, "금액": 원장금액, "입력키": 입력키})
        원장대조 = {"판정": "일치", "항목": 대조_항목}
    else:
        원장대조 = None

    raw = {
        "결과": 결과,
        "서식": 서식,
        "단계별_계산": 단계별,
        "근거": 근거,
    }
    if 주의_목록:
        raw["주의"] = 주의_목록
    if 원장대조:
        raw["원장대조"] = 원장대조
    return raw


# ── 외화 대가 부가가치세 과세표준 환산 (영 제59조·제95조제3항) ──

def vat_foreign_currency_base(context, items):
    """외화 대가의 부가가치세 과세표준 환산(부가가치세법 제29조제3항제1호 단서, 시행령 제59조 1호·2호 / 대리납부 시행령 제95조제3항 1호·2호).
    context='공급'(기본, 영 제59조)｜'대리납부'(영 제95조제3항). 환율은 사용자 입력(조회하지 않음), 통화 단위 자유.
    반환: {과세표준_합계, 항목별: [{이름, 통화, 외화금액, 환가분: {외화, 원화}, 미환가분: {외화, 환율, 원화}, 과세표준, 적용}], 판단, 근거}"""
    from .exact import trunc_won as _trunc

    if context not in ("공급", "대리납부"):
        raise ValueError(f"context='{context}' — '공급' 또는 '대리납부' 필요")

    결과_항목별 = []
    합계 = 0
    판단 = []

    for idx, item in enumerate(items):
        이름 = item.get("이름")
        외화금액 = item["외화금액"]
        통화 = item.get("통화", "USD")

        if 외화금액 <= 0:
            raise ValueError(f"항목 {idx+1}({이름}): 외화금액({외화금액})은 0보다 커야 함")
        if 통화 is None or 통화 == "":
            통화 = "USD"

        if context == "공급":
            공급시기 = item["공급시기"]
            공급시기_환율 = item.get("공급시기_환율")
            환가 = item.get("환가", [])

            # 환가분: 환가일 < 공급시기인 것만 1호
            환가_원화_합 = 0
            환가_외화_합 = 0
            환가_목록 = []
            미환가_처리 = False

            for h in 환가:
                환가일 = _chk.to_date("환가일", h["환가일"]).isoformat()
                h_외화 = h["외화금액"]
                h_원화 = h["원화금액"]
                if h_외화 <= 0 or h_원화 < 0:
                    raise ValueError(f"항목 {idx+1}({이름}): 환가 항목의 외화금액·원화금액이 음수")
                if 환가일 < 공급시기:
                    # 1호: 공급시기 전 환가 → 환가액 그대로
                    환가_원화_합 += h_원화
                    환가_외화_합 += h_외화
                    환가_목록.append({"외화": h_외화, "원화": h_원화})
                else:
                    # 환가일 >= 공급시기 → 1호 아님, 미환가분으로 처리
                    미환가_처리 = True

            # 환가 외화 합 > 외화금액 → 오류
            if 환가_외화_합 > 외화금액:
                raise ValueError(f"항목 {idx+1}({이름}): 환가 외화 합계({환가_외화_합})가 외화금액({외화금액})보다 큼")

            미환가_외화 = 외화금액 - 환가_외화_합
            미환가_원화 = 0
            적용 = "시행령 제59조 1호"
            미환가_환율 = None

            if 미환가_외화 > 0:
                if 공급시기_환율 is None:
                    raise ValueError(f"항목 {idx+1}({이름}): 미환가분이 있어 공급시기_환율 필요")
                if 공급시기_환율 < 0:
                    raise ValueError(f"항목 {idx+1}({이름}): 공급시기_환율({공급시기_환율}) 음수 불가")
                미환가_원화 = _trunc(미환가_외화, 공급시기_환율)
                미환가_환율 = 공급시기_환율
                if 환가_목록:
                    적용 = "시행령 제59조 1호·2호"
                else:
                    적용 = "시행령 제59조 2호"
                if 미환가_처리:
                    판단.append(f"'{이름}': 공급시기 이후 환가 — 영 제59조 2호(공급시기 환율)")
            elif 환가_목록 and 미환가_외화 == 0:
                if 미환가_처리:
                    적용 = "시행령 제59조 2호"
                    판단.append(f"'{이름}': 공급시기 이후 환가 — 영 제59조 2호(공급시기 환율)")
                else:
                    적용 = "시행령 제59조 1호"

            과세표준 = 환가_원화_합 + 미환가_원화
            결과_항목별.append({
                "이름": 이름,
                "통화": 통화,
                "외화금액": 외화금액,
                "환가분": {"외화": 환가_외화_합, "원화": 환가_원화_합} if 환가_목록 else None,
                "미환가분": {"외화": 미환가_외화, "환율": 미환가_환율, "원화": 미환가_원화} if 미환가_외화 > 0 else None,
                "과세표준": 과세표준,
                "적용": 적용,
            })
            합계 += 과세표준

        else:  # 대리납부 (영 제95조제3항)
            item["지급일"]   # 필수 칸 — 없으면 KeyError
            지급방식 = item.get("지급방식")
            지급일_환율 = item.get("지급일_환율")

            if 지급방식 not in ("원화매입", "보유외화"):
                raise ValueError(f"항목 {idx+1}({이름}): 지급방식='{지급방식}' — '원화매입' 또는 '보유외화' 필요")
            if 지급일_환율 is None:
                raise ValueError(f"항목 {idx+1}({이름}): 지급일_환율 필요")
            if 지급일_환율 < 0:
                raise ValueError(f"항목 {idx+1}({이름}): 지급일_환율({지급일_환율}) 음수 불가")

            과세표준 = _trunc(외화금액, 지급일_환율)
            if 지급방식 == "원화매입":
                적용 = "시행령 제95조 제3항 1호"
            else:
                적용 = "시행령 제95조 제3항 2호"

            결과_항목별.append({
                "이름": 이름,
                "통화": 통화,
                "외화금액": 외화금액,
                "환가분": None,
                "미환가분": None,
                "과세표준": 과세표준,
                "적용": 적용,
            })
            합계 += 과세표준

    근거 = ("부가가치세법 제29조제3항, 시행령 제59조" if context == "공급" else
             "부가가치세법 제29조제3항, 시행령 제95조제3항")
    return {"결과": {"과세표준_합계": 합계, "항목별": 결과_항목별}, "근거": 근거, "판단": 판단}


# ── 국외사업자 용역등 대리납부 (법 제52조) ──

from fractions import Fraction as _Fr
_VAT_RATE = _Fr(1, 10)  # 부가가치세율 10% (float 금지 — 정확한 분수)


def _신고납부기한(지급일):
    """지급일 기준 신고납부기한(법 제52조②·제48조②·제49조② 준용).
    1.1~3.31 → 같은 해 4.25, 4.1~6.30 → 7.25, 7.1~9.30 → 10.25, 10.1~12.31 → 다음 해 1.25.
    기한이 토·일요일, 공휴일·대체공휴일이면 그 다음 날(국세기본법 제5조①).
    반환: (기한_법정, 기한_적용)."""
    from datetime import date
    from .calc_deadline import roll
    y, m, d = map(int, 지급일.split("-"))
    지급 = date(y, m, d)
    if 지급.month <= 3:
        기한 = date(y, 4, 25)
    elif 지급.month <= 6:
        기한 = date(y, 7, 25)
    elif 지급.month <= 9:
        기한 = date(y, 10, 25)
    else:
        기한 = date(y + 1, 1, 25)

    return 기한.isoformat(), roll(기한)["날짜"].isoformat()


def vat_reverse_charge(year, items, taxable_supply=None, exempt_supply=None):
    """국외사업자 용역등 대리납부(부가가치세법 제52조제1항·제2항, 시행령 제95조제1항·제2항).
    year: 사업연도·귀속연도(2016~2027). items: [{이름, 공급자, 대가, 지급일, 용도, ...}].
    taxable_supply·exempt_supply: 용도 '공통' 안분용 과세기간 공급가액.
    반환: {대리납부세액_합계, 항목별: [{이름, 대상, 사유, 과세표준, 세액, 기한_법정, 기한_적용}], 판단, 주의, 근거}"""
    from .exact import trunc_won as _trunc

    first, last = rate_bounds("vat.reverse_charge")
    if not first <= year <= last:      # 2027: 제52조·영 제95조가 2027.1.1. 시행본에서 그대로(engine/verified2027.py)
        raise ValueError(f"year={year} — 2016~2027 필요")

    결과_항목별 = []
    합계 = 0
    판단 = []
    주의 = ["전자적 용역(부가가치세법 제53조의2 간편사업자등록)은 범위 밖 — 별도 확인"]

    for idx, item in enumerate(items):
        이름 = item.get("이름")
        공급자 = item["공급자"]
        대가 = item["대가"]
        지급일 = item["지급일"]
        용도 = item["용도"]

        if 대가 < 0:
            raise ValueError(f"항목 {idx+1}({이름}): 대가({대가}) 음수 불가")
        if 용도 not in ("면세", "과세", "불공제", "공통", "비사업"):
            raise ValueError(f"항목 {idx+1}({이름}): 용도='{용도}' — 허용값: '면세', '과세', '불공제', '공통', '비사업'")

        대상 = True
        사유 = ""
        과세표준 = 대가

        if 공급자 == "국내사업장_있음_귀속":
            대상 = False
            사유 = "국내사업장에 귀속 — 대리납부 대상 아님(제52조제1항제2호 반대해석)"
        elif 공급자 not in ("국내사업장_없음", "국내사업장_있음_비귀속"):
            raise ValueError(f"항목 {idx+1}({이름}): 공급자='{공급자}' — 허용값: '국내사업장_없음', '국내사업장_있음_비귀속', '국내사업장_있음_귀속'")
        elif 용도 == "과세":
            대상 = False
            사유 = "과세사업에 제공 — 대리납부 대상 아님(제52조제1항 괄호)"
        elif 용도 == "면세" or 용도 == "비사업":
            대상 = True
            사유 = "면세사업(비사업) 제공 — 대가 전액 대리납부 대상"
        elif 용도 == "불공제":
            대상 = True
            사유 = "제39조에 따라 매입세액 공제되지 않는 용역등 — 대가 전액 대리납부 대상(제52조제1항)"
        elif 용도 == "공통":
            if taxable_supply is None or exempt_supply is None:
                raise ValueError("공통 사용 안분에 taxable_supply·exempt_supply 필요")
            총공급 = taxable_supply + exempt_supply
            if 총공급 == 0:
                raise ValueError("공통 사용 안분: 총공급가액(taxable_supply + exempt_supply)이 0")
            과세표준 = _trunc(대가, exempt_supply, div=총공급)
            대상 = True
            사유 = f"공통 사용 안분(시행령 제95조제2항): 대가 {대가:,}원 × 면세공급가액 {exempt_supply:,}원 ÷ 총공급가액 {총공급:,}원 = {과세표준:,}원"
            판단.append(f"'{이름}': 공통 사용 안분 — 대가 × 면세공급가액 ÷ (과세+면세 공급가액) = {과세표준:,}원 (시행령 제95조제2항)")
        else:
            raise ValueError(f"항목 {idx+1}({이름}): 용도='{용도}' — 허용값: '면세', '과세', '불공제', '공통', '비사업'")

        if 대상:
            세액 = _trunc(과세표준, _VAT_RATE)
        else:
            세액 = 0

        if _chk.is_impossible_ymd(지급일, allow_time=False):
            raise ValueError(_chk.ymd_error(f"items[{idx}].지급일", 지급일))
        기한_법정, 기한_적용 = _신고납부기한(지급일)
        from .calc_deadline import outside_note_for as _표밖
        if _표밖(date.fromisoformat(기한_법정)) and _표밖(date.fromisoformat(기한_법정)) not in 주의:
            주의.append(_표밖(date.fromisoformat(기한_법정)))

        결과_항목별.append({
            "이름": 이름,
            "대상": 대상,
            "사유": 사유,
            "과세표준": 과세표준,
            "세액": 세액,
            "기한_법정": 기한_법정,
            "기한_적용": 기한_적용,
        })
        합계 += 세액

    근거 = "부가가치세법 제52조제1항·제2항, 시행령 제95조제1항·제2항"
    return {
        "결과": {"대리납부세액_합계": 합계, "항목별": 결과_항목별},
        "판단": 판단,
        "주의": 주의,
        "근거": 근거,
    }


# ── 과세표준 조정: 에누리·환입·할인·장려금·대손, 마일리지등 결제(부가가치세법 제29조③6호·⑤·⑥, 시행령 제61조) ──────────
# 조문 대조(Claude 2026-11-12): 법 제29조⑤⑥은 2016·2017·2026 시행본 동일. 마일리지등 결제 공급가액은 2017.2.7. 개정 영 제61조①9호·10호
# (2017.4.1. 시행 — 대통령령 제27838호 부칙 제1조 단서, 시행 이후 공급분), 2018.2.13.부터 제61조②9호·10호로 이동(내용 같음).
# 2017.3.31.까지는 구 영 제61조④(마일리지 상당액을 공급가액에 포함) — 판례와 문언이 갈려 계산하지 않음.
TAX_BASE_ADJ = {
    "매출에누리": (True, "공급조건에 따라 통상의 대가에서 직접 깎아 준 금액 — 공급가액에 포함하지 않음", "부가가치세법 제29조⑤1호"),
    "환입": (True, "환입된 재화의 가액 — 공급가액에 포함하지 않음(환입된 날이 속하는 과세기간에 차감, 수정세금계산서 작성일 = 환입된 날)",
            "부가가치세법 제29조⑤2호, 시행령 제70조①1호"),
    "도달전파손": (True, "공급받는 자에게 도달하기 전에 파손·훼손·멸실한 재화의 가액 — 공급가액에 포함하지 않음", "부가가치세법 제29조⑤3호"),
    "매출할인": (True, "대가를 약정기일 전에 받아 당초 공급가액에서 할인해 준 금액 — 공급가액에 포함하지 않음", "부가가치세법 제29조⑤6호"),
    "연체이자": (True, "대가 지급 지체로 받는 연체이자 — 공급가액에 포함하지 않음(sales에 들어 있는 금액을 뺌)", "부가가치세법 제29조⑤5호"),
    "보조금": (True, "공급과 직접 관련되지 않는 국고보조금·공공보조금 — 공급가액에 포함하지 않음(sales에 들어 있는 금액을 뺌)", "부가가치세법 제29조⑤4호"),
    "판매장려금": (False, "공급받는 자에게 지급하는 장려금이나 이와 유사한 금액 — 과세표준에서 공제하지 않음", "부가가치세법 제29조⑥"),
    "대손금": (False, "대손금액 — 과세표준에서 공제하지 않음(요건을 갖추면 대손세액공제, 제45조)", "부가가치세법 제29조⑥·제45조①"),
}
_MILEAGE_FROM = rate_bounds("vat.mileage")[0].isoformat()


def _won_ex_vat(v, vat_included):
    return _floor(v, 100, div=110) if vat_included else int(v)


def vat_tax_base_adjustments(period, sales=0, adjustments=None, mileage_sales=None, vat_included=False):
    """과세기간 과세표준 = sales − (공급가액에 포함하지 않는 금액) + 마일리지등 결제 거래의 공급가액.
    sales·adjustments 금액은 공급가액(부가세 제외). mileage_sales의 금액은 vat_included=True면 부가세 포함 결제액(×100/110).
    mileage_sales 항목: {이름?, 공급일, 현금등, 자기적립마일리지, 그외마일리지, 보전금액, 시가?, 자기생산취득재화?, 특수관계_저가보전?}."""
    문제 = []
    try:
        y, h = _period(period)
        if len(str(period)) != 6: raise ValueError
    except ValueError:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"period {period!r} — 'YYYY-1' 또는 'YYYY-2'(2016-1~2027-2)"]}
    p_start, p_end = (f"{y}-01-01", f"{y}-06-30") if h == 1 else (f"{y}-07-01", f"{y}-12-31")
    if not isinstance(sales, int) or sales < 0:
        문제.append("sales — 조정 전 매출 공급가액(원, 0 이상 정수)")
    adjustments, mileage_sales = adjustments or [], mileage_sales or []
    for i, a in enumerate(adjustments):
        k, amt = a.get("종류"), a.get("금액")
        if k not in TAX_BASE_ADJ:
            문제.append(f"adjustments[{i}].종류={k!r} — 허용값: {list(TAX_BASE_ADJ)}")
        if not isinstance(amt, int) or isinstance(amt, bool) or amt < 0:
            문제.append(f"adjustments[{i}].금액 — 원(0 이상 정수, 공급가액 기준)")
        d = a.get("발생일")
        if d is not None:
            try:
                if not _chk.is_ymd(d): raise ValueError
                _date(d)
            except ValueError:
                문제.append(f"adjustments[{i}].발생일={d!r} — YYYY-MM-DD(2016~2026)")
    for i, m in enumerate(mileage_sales):
        d = m.get("공급일")
        try:
            if not _chk.is_ymd(d): raise ValueError
            _date(d)
        except ValueError:
            문제.append(f"mileage_sales[{i}].공급일={d!r} — YYYY-MM-DD(2016~2026) 필요(마일리지등 규정이 2017.4.1. 공급분부터 달라짐)"); continue
        if not (p_start <= str(d) <= p_end):
            문제.append(f"mileage_sales[{i}].공급일={d} — 과세기간 {period}({p_start}~{p_end}) 밖")
        for key in ("현금등", "자기적립마일리지", "그외마일리지", "보전금액", "시가"):
            v = m.get(key, 0)
            if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 0):
                문제.append(f"mileage_sales[{i}].{key} — 원(0 이상 정수)")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}

    항목별, 판단, 차감 = [], [], 0
    for a in adjustments:
        k, amt = a["종류"], a["금액"]
        빼기, 설명, 근거 = TAX_BASE_ADJ[k]
        row = {"종류": k, "이름": a.get("이름", k), "금액": amt, "과세표준_차감": amt if 빼기 else 0, "근거": 근거}
        d = a.get("발생일")
        if 빼기 and d is not None and not (p_start <= str(d) <= p_end):
            row["과세표준_차감"] = 0
            row["사유"] = f"발생일 {d}이 과세기간 {period} 밖 — 그 날이 속하는 과세기간에서 차감"
        else:
            row["사유"] = 설명
        차감 += row["과세표준_차감"]
        항목별.append(row)
        판단.append({"항목": row["이름"], "결론": row["사유"], "근거": 근거})
    마일_근거 = select_rate("vat.mileage_article", y).value
    마일리지, 마일합, 구문언합 = [], 0, 0
    구규정 = False
    for m in mileage_sales:
        cash, own, other = m.get("현금등", 0) or 0, m.get("자기적립마일리지", 0) or 0, m.get("그외마일리지", 0) or 0
        comp, fmv = m.get("보전금액", 0) or 0, m.get("시가")
        name = m.get("이름", "마일리지등 결제 거래")
        if str(m["공급일"]) < _MILEAGE_FROM:
            # 2017.3.31.까지 공급분 — 구 시행령 제61조④(2017.2.7. 대통령령 제27838호로 삭제, 부칙 제1조 단서·제2조: 2017.4.1. 이후 공급분부터 9호·10호).
            # 구 ④ 문언: "적립된 마일리지로 결제하는 경우 해당 마일리지 상당액은 공급가액에 포함". 대법원 2016.8.26. 2015두58959 전원합의체(2009년 1기~2010년 2기분)와
            # 대법원 2023.6.1. 2019두58766(2011년 2기~2016년 1기분): 사전 약정에 따라 적립해 준 포인트를 결제대금에서 깎아 준 금액은 에누리액 → 공급가액 제외.
            구규정 = True
            base = _won_ex_vat(cash, vat_included)
            문언 = _won_ex_vat(cash + own + other, vat_included)
            사유 = ("2017.3.31.까지 공급분 — 사전 약정에 따라 적립된 마일리지 결제액을 에누리액으로 보아 뺀 금액(대법원 2015두58959 전원합의체·2019두58766). "
                    f"구 시행령 제61조④ 문언대로 마일리지 상당액을 넣으면 {문언:,}원")
            마일합 += base; 구문언합 += 문언
            마일리지.append({"이름": name, "공급일": m["공급일"], "현금등": cash, "자기적립마일리지": own, "그외마일리지": other, "보전금액": comp,
                           "공급가액": base, "공급가액_구시행령_문언": 문언, "사유": 사유})
            판단.append({"항목": name, "결론": f"공급가액 {base:,}원 — {사유}",
                       "근거": "부가가치세법 제29조⑤1호(에누리액), 구 부가가치세법 시행령 제61조④(2017.2.7. 대통령령 제27838호로 삭제 전), 대법원 2016.8.26. 선고 2015두58959 전원합의체, 대법원 2023.6.1. 선고 2019두58766"})
            continue
        시가과세 = None
        if m.get("특수관계_저가보전"):
            시가과세 = "특수관계인에게서 부당하게 낮은 금액을 보전받거나 보전받지 않음 — 공급한 재화·용역의 시가(10호 나목)"
        elif other > 0 and comp == 0 and m.get("자기생산취득재화"):
            시가과세 = "자기적립 외 마일리지등 결제분을 보전받지 않고 자기생산·취득재화를 공급 — 공급한 재화의 시가(10호 가목)"
        if 시가과세:
            if fmv is None:
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"'{name}': {시가과세} — 시가 입력 필요"]}
            base = _won_ex_vat(fmv, vat_included)
            사유 = 시가과세
        else:
            base = _won_ex_vat(cash + comp, vat_included)
            사유 = ("마일리지등 외 결제액 + 자기적립 외 마일리지등 결제분에 대해 제3자에게서 보전받는 금액(9호). "
                    "자기적립마일리지등 결제분은 공급가액에 포함하지 않음")
            if other > 0 and comp == 0:
                사유 += " — 자기적립 외 마일리지등 결제분을 보전받지 않음(자기생산·취득재화 공급이면 자기생산취득재화=True로 시가 과세 확인)"
        마일합 += base; 구문언합 += base
        마일리지.append({"이름": name, "공급일": m["공급일"], "현금등": cash, "자기적립마일리지": own, "그외마일리지": other, "보전금액": comp,
                       "공급가액": base, "사유": 사유})
        판단.append({"항목": name, "결론": f"공급가액 {base:,}원 — {사유}", "근거": 마일_근거})
    과세표준 = sales - 차감 + 마일합
    if 과세표준 < 0:
        판단.append({"항목": "과세표준", "결론": "차감액이 매출보다 커서 음수 — 환입·에누리가 당기 매출보다 큰 과세기간(음수 그대로 신고)", "근거": "부가가치세법 제29조①⑤"})
    근거 = "부가가치세법 제29조①·⑤·⑥" + (", 시행령 제70조①1호" if any(a["종류"] == "환입" for a in adjustments) else "") + (f", {마일_근거}" if mileage_sales else "")
    구결과, 구주의 = {}, []
    if 구규정:
        문언과표 = sales - 차감 + 구문언합
        구결과 = {"과세표준_구시행령_문언기준": 문언과표, "매출세액_구시행령_문언기준": _floor(문언과표, 0.1) if 문언과표 > 0 else 0}
        근거 += ", 구 시행령 제61조④(2017.3.31.까지 공급분), 대법원 2015두58959 전원합의체·2019두58766"
        구주의 = ["2017.3.31.까지 공급분은 두 결과를 함께 보여 줌 — 과세표준은 대법원 판결(적립 마일리지 결제액 = 에누리액) 기준, '과세표준_구시행령_문언기준'은 구 시행령 제61조④ 문언(마일리지 상당액 포함) 기준. "
                "적립 약정 없이 제3자가 부여한 포인트(복지포인트 등)는 판결이 에누리액으로 보지 않았으므로 그런 결제액은 현금등에 넣는다(대법원 2019두58766)"]
    return {"결과": {"과세표준": 과세표준, "조정전_매출": sales, "차감_합계": 차감, "마일리지등_거래_공급가액": 마일합, "매출세액": _floor(과세표준, 0.1) if 과세표준 > 0 else 0, **구결과},
            "계산": {"조정_항목별": 항목별, "마일리지등_거래": 마일리지}, "판단": 판단, "근거": 근거,
            "주의": 구주의 + ["장려금을 금전이 아닌 재화로 주면 사업상 증여 여부를 따로 판정(vat_deemed_supply_items)",
                    "자기적립마일리지등 = 당초 공급하고 마일리지등을 적립해 준 그 사업자에게 사용한 것. 여러 사업자가 함께 쓰는 마일리지등은 적립·사용 실적 구분 관리 + 제3자 보전 없음 요건을 모두 갖춰야 함(영 제61조 9호 나목)",
                    "마일리지등 거래의 금액은 sales에 넣지 않는다(이 도구가 공급가액을 따로 계산해 더함)"]}


# 영 제86조③ 및 대통령령 제31445호 부칙 제1조·제15조. 전환일이 아닌 공급받은 날 기준.
_INVENTORY_CREDIT_ERAS = tuple(
    (row.start, Fraction(*row.value["factor"]), row.value["label"])
    for row in reversed(rate_rows("vat.inventory_credit"))
) + ((date.min, None, "종전(2021.7.1. 전 취득: 1 − 업종별 부가가치율)"),)
_INVENTORY_ASSET_YEARS = {"건물·구축물": 10, "기타감가상각자산": 2}


def _simplified_elapsed_periods(acquired_date: date, switch_date: date) -> int:
    """법 제5조: 전환연도 1월 1일부터 전환 전날까지의 단축 과세기간도 1기로 센다."""
    return switch_date.year - acquired_date.year + (switch_date.month > 1)


def _inventory_credit_row(item, index, switched, legacy_rate):
    key = f"items[{index}]"
    _chk.need(isinstance(item, dict), f"{key} — 자산 정보를 객체로 입력하세요")
    name = item.get("항목", f"자산 {index + 1}")
    kind = item.get("구분")
    method = item.get("취득방식", "매입")
    _chk.need(isinstance(name, str), f"{key}.항목 — 문자열을 입력하세요")
    _chk.need(kind in ("재고품", "건설중인자산", *_INVENTORY_ASSET_YEARS),
              f"{key}.구분 — 재고품, 건설중인자산, 건물·구축물, 기타감가상각자산 중 하나를 입력하세요")
    _chk.need(method in ("매입", "자가건설제작"), f"{key}.취득방식 — 매입 또는 자가건설제작을 입력하세요")
    acquired = _chk.to_date(f"{key}.취득일", item.get("취득일"))
    _chk.need(acquired < switched, f"{key}.취득일 — 전환일보다 앞서야 합니다")
    for field in ("취득가액", "매입세액", "경과과세기간수"):
        value = item.get(field)
        _chk.need(value is None or (type(value) is int and value >= 0),
                  f"{key}.{field} — 0 이상의 정수를 입력하세요")

    confirmed = item.get("취득가액_확인",
                         item.get("취득가액") is not None or item.get("매입세액") is not None)
    deductible = item.get("공제대상_매입", True)
    reconverted = item.get("재전환_재고납부미적용", False)
    for field, value in (("취득가액_확인", confirmed), ("공제대상_매입", deductible),
                         ("재전환_재고납부미적용", reconverted)):
        _chk.need(type(value) is bool, f"{key}.{field} — true 또는 false를 입력하세요")

    _, factor, rule = next(row for row in _INVENTORY_CREDIT_ERAS if acquired >= row[0])
    if factor is None:
        _chk.need(legacy_rate is not None,
                  "value_added_rate — 2021-07-01 전 취득 자산의 업종별 부가가치율이 필요합니다")
        factor = 1 - legacy_rate

    years = _INVENTORY_ASSET_YEARS.get(kind)
    elapsed = None
    remaining = Fraction(1)
    if years is not None:
        elapsed = item.get("경과과세기간수")
        if elapsed is None:
            elapsed = _simplified_elapsed_periods(acquired, switched)
        remaining = max(Fraction(0), 1 - Fraction(elapsed, years))

    reason = None
    if not confirmed:
        reason = "장부·세금계산서로 취득가액 미확인(영 제86조②)"
    elif not deductible:
        reason = "매입세액 공제 대상 아님(법 제38조~제43조)"
    elif reconverted:
        reason = "일반→간이 전환 시 재고납부세액 미적용(영 제86조⑤)"
    elif years is not None and switched > add_months(acquired, years * 12):
        reason = f"취득 후 {years}년 초과(영 제86조①제5호)"
    elif not remaining:
        reason = "경과 과세기간에 따른 체감 후 잔액 없음(영 제86조③)"

    field = "취득가액"
    tax_fraction = Fraction(10, 110)
    if kind == "건설중인자산" or (years is not None and method == "자가건설제작"):
        field = "매입세액"
        tax_fraction = Fraction(1)

    amount = 0
    formula = None
    if reason is None:
        base = item.get(field)
        _chk.need(base is not None, f"{key}.{field} — {kind}의 계산에 필요한 금액입니다")
        amount = _floor(base, remaining, tax_fraction, factor)
        formula = f"{name} = {base:,} × {remaining} × {tax_fraction} × {factor} → {amount:,}원"

    return {
        "항목": name, "구분": kind, "취득일": acquired.isoformat(), "적용규정": rule,
        "경과과세기간수": elapsed, "체감계수": float(remaining), "공제계수": float(factor),
        "재고매입세액": amount, "제외사유": reason,
    }, formula


def inventory_input_credit(switch_date, items, value_added_rate=None, switch_reason="기준초과"):
    """간이과세에서 일반과세로 전환할 때의 재고매입세액과 자산별 산출 내역."""
    _chk.supported_year("switch_date", switch_date)
    switched = _chk.to_date("switch_date", switch_date)
    _chk.need(switch_reason in ("기준초과", "간이포기"), "switch_reason — 기준초과 또는 간이포기를 입력하세요")
    _chk.need(switched.day == 1 and (switch_reason == "간이포기" or switched.month == 7),
              "switch_date — 기준초과 전환은 7월 1일, 간이포기 전환은 해당 월 1일입니다")
    _chk.need(isinstance(items, list), "items — 자산 목록을 입력하세요")

    legacy_rate = None
    if value_added_rate is not None:
        try:
            raw = value_added_rate.strip() if isinstance(value_added_rate, str) else value_added_rate
            if isinstance(raw, str) and raw.endswith("%"):
                legacy_rate = _x(raw[:-1].strip()) / 100
            else:
                _chk.need(not isinstance(raw, bool), "숫자 필요")
                legacy_rate = _x(raw)
            _chk.need(0 <= legacy_rate <= 1, "비율 범위 초과")
        except (ValueError, TypeError, ZeroDivisionError):
            raise ValueError("value_added_rate — 0~1 사이의 소수 또는 '20%' 형식으로 입력하세요") from None

    rows, formulas = [], []
    for index, item in enumerate(items):
        row, formula = _inventory_credit_row(item, index, switched, legacy_rate)
        rows.append(row)
        if formula is not None:
            formulas.append(formula)

    end = switched - timedelta(days=1)
    due = roll(end + timedelta(days=25))["날짜"]
    excluded = sum(row["제외사유"] is not None for row in rows)
    return {
        "결과": {
            "재고매입세액_합계": sum(row["재고매입세액"] for row in rows),
            "공제대상_건수": len(rows) - excluded,
            "제외_건수": excluded,
            "공제_귀속시기_안내": (
                f"신고기한({due.isoformat()}) 후 1개월 이내 승인·통지, 미통지 시 승인 간주. "
                "승인일이 속하는 일반과세 예정신고기간 또는 과세기간의 매출세액에서 공제"
            ),
        },
        "계산": {"전환일": switched.isoformat(), "자산별": rows},
        "산식": formulas,
    }
