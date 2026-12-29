"""퇴직소득세와 임원 퇴직소득 한도, 근로소득으로 처분된 상여의 재정산을 계산한다."""

from typing import TYPE_CHECKING
import math
from datetime import date, timedelta
from fractions import Fraction

from .. import inputs as _chk
from ..calc_deadline import period_last_day
from ..exact import exact as _x, floor_won as _floor, round_won as _round
from ..rate_table import rate_rows, rate_years
from ._data import income_value
from .rates import RATES, _NOYEAR, _tier, _y, earned_deduction, earned_tax_credit, income_tax


# ── 퇴직소득세(소득세법 제48조·제55조②) — 근속연수공제는 2023.1.1. 시행 개정표, 그 전은 구표 ─────
_FIRST_SERVICE_YEAR = rate_rows("income_retirement.service")[0].start


def retirement_service_deduction(years, retire_year=_NOYEAR):
    """근속연수공제(제48조①1호). 근속연수는 1년 미만 절상한 정수.
    2023.1.1. 이후 퇴직: 5년 이하 100만×n, 10년 이하 500만+200만×(n−5), 20년 이하 1,500만+250만×(n−10), 초과 4,000만+300만×(n−20).
    2022.12.31. 이전 퇴직: 5년 이하 30만×n, 10년 이하 150만+50만×(n−5), 20년 이하 400만+80만×(n−10), 초과 1,200만+120만×(n−20)."""
    n = years
    rule = income_value("income_retirement.service", max(retire_year, _FIRST_SERVICE_YEAR))
    first, base5, over5, base10, over10, base20, over20 = rule
    if n <= 5: return first * n
    if n <= 10: return base5 + over5 * (n - 5)
    if n <= 20: return base10 + over10 * (n - 10)
    return base20 + over20 * (n - 20)


def converted_pay_deduction(conv):
    """환산급여공제(제48조①2호): 800만 이하 100%, 7천만 이하 800만+60%, 1억 이하 4,520만+55%,
    3억 이하 6,170만+45%, 초과 1억5,170만+35%."""
    conv = _x(conv)
    if conv <= 8_000_000: return conv
    if conv <= 70_000_000: return 8_000_000 + (conv - 8_000_000) * _x(0.60)
    if conv <= 100_000_000: return 45_200_000 + (conv - 70_000_000) * _x(0.55)
    if conv <= 300_000_000: return 61_700_000 + (conv - 100_000_000) * _x(0.45)
    return 151_700_000 + (conv - 300_000_000) * _x(0.35)


def retirement_tax_steps(income, years, retire_year=_NOYEAR):
    """퇴직소득세 계산 단계(분수로 정확히 계산, 표시는 원 미만 버림).
    ① 근속연수공제(퇴직소득금액 한도, 제48조①1호) → ② 환산급여 = (금액−①)/근속연수×12(제48조①2호)
    → ③ 환산급여공제(제48조①2호) → ④ 과세표준 = 환산급여 − 환산급여공제 → ⑤ 환산산출세액 = 기본세율(제55조①)(과세표준)
    → ⑥ 산출세액 = 환산산출세액/12×근속연수(제55조②)."""
    if income <= 0 or years <= 0:
        return {"근속연수공제": 0, "환산급여": 0, "환산급여공제": 0, "과세표준": 0, "환산산출세액": 0, "산출세액": 0}
    sd = min(retirement_service_deduction(years, retire_year), income)
    conv = _x(income - sd) / years * 12
    conv_ded = min(converted_pay_deduction(conv), conv)
    base = max(0, conv - converted_pay_deduction(conv))
    conv_tax = _tier(base, RATES[_y(retire_year)])   # 기본세율은 퇴직한 해의 표(제55조②1호 "제1항의 세율")
    return {"근속연수공제": int(sd), "환산급여": int(conv), "환산급여공제": int(conv_ded), "과세표준": int(base),
            "환산산출세액": int(conv_tax), "산출세액": int(conv_tax / 12 * years)}


# 2016~2019년 퇴직 특례 — 법률 제12852호(2014.12.23.) 부칙 제25조: "2016년 1월 1일부터 2019년 12월 31일까지의 기간 동안 퇴직한 경우에는 …
# 제48조제1항·제2항 및 제55조제2항의 개정규정에도 불구하고 퇴직소득 산출세액을 다음 표 … 계산식에 따른 금액으로 한다"
#   2016년 종전 80% + 개정 20% / 2017년 60% + 40% / 2018년 40% + 60% / 2019년 20% + 80%.
# 종전 규정(2015.7.1. 시행본): 제48조제1항 퇴직소득금액의 40% + 근속연수공제(같은 표), 제2항 공제 합계가 퇴직소득금액을 넘으면 퇴직소득금액,
#   제55조제2항 (과세표준 ÷ 근속연수 × 5)에 기본세율 → ÷ 5 × 근속연수.
# 2012.12.31. 이전 근속분: 법률 제11611호(2013.1.1.) 부칙 제22조제2항 — 과세표준 × (2012.12.31.까지 근속연수 ÷ 전체 근속연수)는 종전(2012.8.2. 시행본
#   제55조제2항: 과세표준 ÷ 근속연수에 기본세율 → × 근속연수). 별지 제24호서식(2) <개정 2016.3.16.> 작성방법 라~사: 과세표준안분(× 각 근속연수/정산근속연수),
#   연평균과세표준(÷ 각 근속연수), 2013.1.1. 이후분만 5배 환산, 산출세액(× 각 근속연수), 퇴직연도별 비율.
RETIREMENT_NEW_RULE_SHARE = {row.start: Fraction(row.value, 100)
                             for row in rate_rows("income_retirement.transition")}


def retirement_tax_transition(income, years, retire_year, years_before_2013=0):
    """2016~2019년 퇴직 산출세액 = 종전 규정 세액 × (1 − 비율) + 개정규정 세액 × 비율. 분수로 계산하고 표시·최종 세액만 원 미만 버림."""
    share = RETIREMENT_NEW_RULE_SHARE[retire_year]
    new = retirement_tax_steps(income, years, retire_year)
    if income <= 0 or years <= 0:
        # 퇴직소득금액 0 — 공제는 퇴직소득금액을 한도로 하므로(종전·개정 제48조②) 과세표준·세액 모두 0. 종전규정 표시 항목을 빠짐없이 0으로 채운다.
        zero = {"정률공제": 0, "근속연수공제": 0, "과세표준": 0, "과세표준_2012이전분": 0, "과세표준_2013이후분": 0,
                "연평균과세표준": 0, "산출세액_2012이전분": 0, "산출세액_2013이후분": 0, "산출세액": 0}
        return {"개정규정": new, "종전규정": zero, "개정규정_비율": share, "산출세액": 0}
    rates = RATES[_y(retire_year)]
    flat = _x(income) * 40 / 100
    svc = retirement_service_deduction(years, retire_year)
    ded = min(flat + svc, _x(income))
    base = _x(income) - ded
    y_pre, y_post = years_before_2013, years - years_before_2013
    avg = base / years                                     # 안분 과세표준 ÷ 각 근속연수 = 과세표준 ÷ 정산근속연수
    tax_pre = _tier(avg, rates) * y_pre                    # 2012.12.31. 이전분: 연분연승
    tax_post = _tier(avg * 5, rates) / 5 * y_post          # 2013.1.1. 이후분: 5배 환산
    old_tax = tax_pre + tax_post
    sd = min(svc, income)
    conv = _x(income - sd) / years * 12
    new_exact = _tier(max(0, conv - converted_pay_deduction(conv)), rates) / 12 * years
    total = old_tax * (1 - share) + new_exact * share
    return {"개정규정": new,
            "종전규정": {"정률공제": int(min(flat, _x(income))), "근속연수공제": int(ded - min(flat, _x(income))), "과세표준": int(base),
                       "과세표준_2012이전분": int(base * y_pre / years), "과세표준_2013이후분": int(base * y_post / years),
                       "연평균과세표준": int(avg), "산출세액_2012이전분": int(tax_pre), "산출세액_2013이후분": int(tax_post), "산출세액": int(old_tax)},
            "개정규정_비율": share, "산출세액": int(total)}


def retirement_tax(income, years, retire_year=_NOYEAR):
    """퇴직소득 산출세액. income=퇴직소득금액(비과세 제외), years=근속연수(1년 미만 절상).
    ① 근속연수공제(퇴직소득금액 한도, 제48조②) → ② 환산급여 = (금액−①)/근속연수×12
    → ③ 과세표준 = 환산급여 − 환산급여공제 → ④ 산출세액 = 기본세율(제55조①)(과세표준)/12×근속연수(제55조②).
    원 미만 절사만 적용 — 납부할 금액(10원 미만 버림, 국고금 관리법 제47조제1항)은 도구가 결과에 따로 붙임(engine/rounding.py)."""
    if income <= 0 or years <= 0: return 0
    return retirement_tax_steps(income, years, retire_year)["산출세액"]


# ── 인정상여 귀속연도 연말정산 재정산(소득세법 제135조④·제131조②, 소령 제49조①3호·제196조) ──
def deemed_bonus_resettlement(gross, base, bonus, other_credits=0, prev_decided=None, reduced_tax=0, year=_NOYEAR):
    """상여 처분액을 귀속연도 총급여에 가산해 연말정산을 다시 한 결정세액과 추가 원천징수세액.
    base=당초 과세표준(근로소득공제 차감 후). 근로소득공제만 총급여 증가분으로 재계산하고, 그 밖의
    소득공제·세액공제(other_credits=근로소득세액공제 외 세액공제 합계)는 당초 금액 유지(총급여 연동
    공제가 있으면 수기 보정). prev_decided 미입력 시 당초 결정세액도 같은 방식으로 재계산.
    결정세액 = 산출세액 − 감면 − 근로소득세액공제 − 표준세액공제 − other_credits. 표준세액공제 13만 원(소득세법 제59조의4⑨,
    재정산 때 본인 기본공제·표준세액공제만 적용 — 제137조③)은 other_credits=0일 때 적용(wage_income_tax 결정세액(참고)와 같은 기준,
    산출세액 − 근로소득세액공제 한도). other_credits>0이면 특별세액공제 등을 직접 넣은 것으로 보아 표준세액공제는 더하지 않음(택일).
    prev_decided는 표준세액공제까지 뺀 당초 결정세액(0.25.5)."""
    def decided(g, b):
        t = income_tax(b, year)
        after = max(0, t - reduced_tax - earned_tax_credit(t, g, reduced_tax, year))
        std = min(130_000, after) if not other_credits else 0
        return max(0, after - std - other_credits), std
    g2 = gross + bonus
    b2 = base + bonus - (earned_deduction(g2, year) - earned_deduction(gross, year))
    new, std_new = decided(g2, b2)
    old, std_old = decided(gross, base) if prev_decided is None else (prev_decided, None)
    return {"재정산총급여": g2, "재정산과세표준": b2, "재정산결정세액": new, "당초결정세액": old, "추가원천징수세액": max(0, new - old),
            "표준세액공제": {"재정산": std_new, "당초": std_old if prev_decided is None else "prev_decided에 반영된 것으로 봄"}}


# ── 임원 퇴직소득 한도(소득세법 제22조③④, 소령 제42조의2⑤⑥) ────────────────────────
def _ceil_months(m): return int(math.ceil(m))


def exec_retirement_limit(avg_pay_2019, months_2012_2019, avg_pay_final, months_2020_on):
    """한도 = 2019.12.31.부터 소급 3년 총급여 연평균환산액 × 1/10 × (2012.1.1.~2019.12.31. 근무월수)/12 × 3
           + 퇴직일부터 소급 3년 총급여 연평균환산액 × 1/10 × (2020.1.1. 이후 근무월수)/12 × 2.
    근무월수는 1개월 미만 1개월(제22조④1호). 연평균환산액은 3년 미만이면 해당 근무기간 기준."""
    m1, m2 = _ceil_months(months_2012_2019), _ceil_months(months_2020_on)
    return _floor(_x(avg_pay_2019) * m1 * 3 / 120 + _x(avg_pay_final) * m2 * 2 / 120)


def exec_retirement_excess(retire_income, months_before_2012, months_2012_2019, months_2020_on,
                           avg_pay_2019, avg_pay_final, amount_2011=None):
    """한도초과액(근로소득 간주, 원천징수영수증 ⑮-3). 대상 = 퇴직소득금액(공적연금 일시금 제외) − 2011.12.31. 퇴직 가정액.
    2011 가정액 = 퇴직소득금액 × 2011 이전 근무월수/전체 근무월수(소령§42의2⑥), 임원퇴직급여규정 선택 시 amount_2011."""
    m0, m1, m2 = (_ceil_months(x) for x in (months_before_2012, months_2012_2019, months_2020_on))
    tot = m0 + m1 + m2
    pre = amount_2011 if amount_2011 is not None else (_x(retire_income) * m0 / tot if tot else 0)
    lim = exec_retirement_limit(avg_pay_2019, m1, avg_pay_final, m2)
    return _floor(max(0, retire_income - _x(pre) - lim))


_EXEC_RETIREMENT_MULTIPLIERS = {
    year: tuple(income_value("income_retirement.multiplier", year))
    for year in rate_years("income_retirement.multiplier")
}
_EXEC_SERVICE_START, _EXEC_SPLIT_DATE = (row.start for row in rate_rows("income_retirement.service_period"))
_EXEC_2019_END = _EXEC_SPLIT_DATE - timedelta(days=1)
_EXEC_2011_END = _EXEC_SERVICE_START - timedelta(days=1)
_CONVERTED_SERVICE_START = rate_rows("income_retirement.converted_service")[0].start
_EXEC_MONTH_FIELDS = ("months_before_2012", "months_2012_2019", "months_2020_on")


def _service_months_ceil(start: date, end: date) -> int:
    """양 끝 날짜를 포함한 근무기간. 1개월 미만 끝수는 올림."""
    if start > end:
        return 0
    months = max(1, (end.year - start.year) * 12 + end.month - start.month)
    return months + int(period_last_day(start, months) < end)


def _exec_service_months(retire, hire, stated):
    end_2019 = min(retire, _EXEC_2019_END)
    caps = (
        None,
        _service_months_ceil(_EXEC_SERVICE_START, end_2019),
        _service_months_ceil(_EXEC_SPLIT_DATE, retire),
    )
    if hire is None:
        expected = stated
    else:
        _chk.need(hire <= retire, "hire_date는 retire_date 이하여야 합니다")
        expected = (
            _service_months_ceil(hire, _EXEC_2011_END),
            _service_months_ceil(max(hire, _EXEC_SERVICE_START), end_2019),
            _service_months_ceil(max(hire, _EXEC_SPLIT_DATE), retire),
        )
    for name, value, months, cap in zip(_EXEC_MONTH_FIELDS, stated, expected, caps):
        _chk.need(months is not None, f"hire_date 또는 {name}(근무하지 않았으면 0)이 필요합니다")
        _chk.need(value is None or (type(value) is int and value >= 0),
                  f"{name}는 0 이상의 정수여야 합니다")
        _chk.need(value is None or value == months, f"{name}가 hire_date 기준 {months}개월과 다릅니다")
        _chk.need(cap is None or months <= cap, f"{name}는 해당 구간의 최대 {cap}개월을 넘을 수 없습니다")
    total = _service_months_ceil(hire, retire) if hire is not None else sum(expected)
    _chk.need(total > 0, "근무기간이 0개월입니다. hire_date 또는 근무월수를 확인하세요")
    return expected, total


def _exec_annual_pay(months, average, total_pay, average_field, total_field):
    if not months:
        _chk.need(not average and not total_pay, f"근무월수가 0인 구간의 {average_field}·{total_field}는 생략하거나 0을 넣으세요")
        return _x(0)
    _chk.need(average is not None or total_pay is not None, f"{average_field} 또는 {total_field}가 필요합니다")
    if total_pay is None:
        return _x(average)
    annualized = _x(total_pay) * 12 / min(36, months)
    _chk.need(average is None or average == annualized,
              f"{average_field}와 {total_field}의 연평균환산액이 다릅니다. 둘 중 하나만 넣으세요")
    return annualized


def exec_retirement_limit_detail(
    retire_date: str, retirement_pay: int, *, public_pension_lump_sum: int = 0,
    nontaxable_retirement: int = 0, hire_date: str | None = None,
    months_before_2012: int | None = None, months_2012_2019: int | None = None,
    months_2020_on: int | None = None, avg_pay_2019: int | None = None,
    pay_3y_to_2019: int | None = None, avg_pay_final: int | None = None,
    pay_3y_to_retire: int | None = None, bylaw_amount_2011: int | None = None,
    method_2011: str = "최적", include_tax: bool = False,
    service_years_for_tax: int | None = None,
) -> dict:
    """임원 퇴직소득 한도, 근로소득 전환액 및 선택적 퇴직소득 산출세액."""
    retire = _chk.to_date("retire_date", retire_date)
    _chk.supported_year("retire_date", retire.year)
    hire = _chk.to_date("hire_date", hire_date) if hire_date is not None else None
    for name, value, optional in (
        ("retirement_pay", retirement_pay, False),
        ("public_pension_lump_sum", public_pension_lump_sum, False),
        ("nontaxable_retirement", nontaxable_retirement, False),
        ("avg_pay_2019", avg_pay_2019, True), ("pay_3y_to_2019", pay_3y_to_2019, True),
        ("avg_pay_final", avg_pay_final, True), ("pay_3y_to_retire", pay_3y_to_retire, True),
        ("bylaw_amount_2011", bylaw_amount_2011, True),
    ):
        _chk.need((optional and value is None) or (type(value) is int and value >= 0),
                  f"{name}는 0 이상의 정수(원)여야 합니다")
    (m0, m1, m2), total = _exec_service_months(
        retire, hire, (months_before_2012, months_2012_2019, months_2020_on),
    )
    mult1, mult2 = _EXEC_RETIREMENT_MULTIPLIERS[min(retire.year, 2026)]   # 2027: 제22조③·영 제42조의2가 2027.1.1. 시행본에서 그대로
    avg1 = _exec_annual_pay(m1 if mult2 else m0 + m1, avg_pay_2019, pay_3y_to_2019,
                            "avg_pay_2019", "pay_3y_to_2019")
    avg2 = _exec_annual_pay(m2, avg_pay_final, pay_3y_to_retire, "avg_pay_final", "pay_3y_to_retire")
    limit1, limit2 = avg1 * m1 * mult1 / 120, avg2 * m2 * mult2 / 120
    limit = _floor(limit1 + limit2)

    _chk.need(method_2011 in ("최적", "안분", "규정"), "method_2011은 최적·안분·규정 중 하나를 넣으세요")
    _chk.need(method_2011 != "규정" or bylaw_amount_2011 is not None,
              "method_2011이 규정이면 bylaw_amount_2011이 필요합니다")
    _chk.need(m0 or not bylaw_amount_2011, "2011년 이전 근무월수가 없으면 bylaw_amount_2011은 적용할 수 없습니다")
    ratio_exact = _x(retirement_pay) * m0 / total
    ratio = _floor(ratio_exact)
    apply_bylaw = m0 and (method_2011 == "규정" or
                          (method_2011 == "최적" and bylaw_amount_2011 is not None and bylaw_amount_2011 > ratio))
    selected = bylaw_amount_2011 if apply_bylaw else ratio
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert selected is not None  # apply_bylaw가 참이면 bylaw_amount_2011이 있음(위 need와 조건)
    method = "규정" if apply_bylaw else "안분"
    compared = max(0, retirement_pay - selected)
    excess = max(0, compared - limit)
    corporate = retirement_pay - excess
    income = corporate + public_pension_lump_sum

    tax = None
    if service_years_for_tax is not None:
        _chk.int_range("service_years_for_tax", service_years_for_tax, 1, 60)
    if include_tax:
        years = service_years_for_tax if service_years_for_tax is not None else (total + 11) // 12
        _chk.int_range("service_years_for_tax", years, 1, 60)
        if mult2:
            tax = retirement_tax_steps(income, years, min(retire.year, 2026))
        else:
            if hire is not None:
                pre_2013 = _service_months_ceil(hire, _CONVERTED_SERVICE_START - timedelta(days=1))
            else:
                # 연속 근무를 전제로 2013년 이후 근무월수를 먼저 차감한다.
                post_2012 = _service_months_ceil(_CONVERTED_SERVICE_START, retire)
                pre_2013 = m0 + max(0, m1 - post_2012)
            pre_years = (pre_2013 + 11) // 12
            _chk.need(pre_years <= years, "service_years_for_tax가 2012년 말까지의 근속연수보다 짧습니다")
            tax = retirement_tax_transition(income, years, min(retire.year, 2026), pre_years)
            tax["2012년까지_근속연수"] = pre_years
        tax["근속연수"] = years

    band = "2020년 이후 퇴직 (2012~2019 3배 + 2020~ 2배)" if mult2 else "2016~2019년 퇴직 (3배)"
    warnings = ["비과세 퇴직소득은 retirement_pay에서 이미 제외한 것으로 보고 참고용으로 표시합니다."]
    if mult2:
        warnings.append("해외현지법인 파견 중 국외 지급 급여는 총급여에 포함하고, 시행령 제42조의2제7항의 국내 지급액 초과분 제외 조건을 반영해 입력하세요.")
    if m2:
        warnings.append("퇴직일 소급 총급여의 대상기간은 2020년 이후 근무기간과 36개월 중 짧은 기간입니다.")
    if _round(ratio_exact) != ratio:
        warnings.append(f"2011년 안분액의 원 미만 반올림값은 {_round(ratio_exact):,}원입니다. 계산에는 버림값을 적용했습니다.")
    if include_tax and public_pension_lump_sum:
        warnings.append("연계 세액은 공적연금 일시금을 합산한 최종 퇴직소득금액 기준입니다. 지급처별 원천징수액은 별도로 확인하세요.")
    if include_tax and not mult2 and hire is None:
        warnings.append("경과 규정 세액의 2012년까지 근속연수는 퇴직일까지 연속 근무한 것으로 보아 월수로 산정했습니다.")
    return {
        "결과": {
            "임원_퇴직소득_한도액": limit, "퇴직소득_한도초과액_근로소득": excess,
            "임원_퇴직소득금액_법인분": corporate, "최종_퇴직소득금액": income,
            "공적연금_일시금": public_pension_lump_sum, "근로소득_전환분": excess,
        },
        "계산": {
            "적용_구간": band,
            "근무월수": {"2011이전": m0, "2012_2019": m1, "2020이후": m2, "합계": total},
            "연평균환산급여": {"2019소급": _floor(avg1), "퇴직일소급": _floor(avg2)},
            "구간별_한도": {"2012_2019_3배": _floor(limit1), "2020이후_2배": _floor(limit2)},
            "2011_퇴직가정액": {"안분": ratio, "규정": bylaw_amount_2011, "적용방법": method, "적용금액": selected},
            "한도비교_대상_퇴직급여": compared, "비과세_퇴직소득": nontaxable_retirement,
            "퇴직소득세_연계": tax,
        },
        "판단": [
            f"퇴직일 {retire} 기준 {band}.",
            f"구간별 근무월수 합계 {m0 + m1 + m2}개월, {'입사일부터 통산' if hire is not None else '입력 합계'} {total}개월을 2011년 안분의 분모로 사용합니다.",
            f"2011년 퇴직 가정액은 {method} 방식으로 {selected:,}원을 적용합니다.",
        ],
        "산식": [
            "한도 = 구간별 연평균환산급여 × 근무월수 × 배수 ÷ 120의 합계. 합산 후 원 미만을 버립니다. 구간별 표시액은 각각 원 미만을 버린 값입니다.",
            f"근로소득 전환분 = max(0, {compared:,}원 − {limit:,}원) = {excess:,}원",
            f"최종 퇴직소득금액 = {corporate:,}원 + 공적연금 일시금 {public_pension_lump_sum:,}원 = {income:,}원",
        ],
        "주의": warnings,
    }
