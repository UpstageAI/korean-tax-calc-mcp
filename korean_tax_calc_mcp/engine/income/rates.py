"""근로소득과 종합소득의 공제·기본세율. 퇴직소득세도 같은 연도별 구간표를 쓴다."""

import math

from ..errors import NoYearTable
from ..exact import exact as _x, floor_won as _floor, tier


# 종합소득세 기본세율(소득세법 제55조①) — 귀속연도별(각 개정 부칙: 시행 전 발생 소득·개시 과세기간은 종전). knowledge/16 '소득세 연도표'
_R2016 = [(12_000_000, 0.06), (46_000_000, 0.15), (88_000_000, 0.24), (150_000_000, 0.35), (math.inf, 0.38)]
_R2017 = _R2016[:4] + [(500_000_000, 0.38), (math.inf, 0.40)]                                   # 2016.12.20. 개정: 5억 초과 40%
_R2018 = _R2016[:4] + [(300_000_000, 0.38), (500_000_000, 0.40), (math.inf, 0.42)]             # 2017.12.19. 개정: 3억 40%, 5억 42%
_R2021 = _R2016[:4] + [(300_000_000, 0.38), (500_000_000, 0.40), (1_000_000_000, 0.42), (math.inf, 0.45)]  # 2020.12.29. 개정: 10억 초과 45%
_R2023 = [(14_000_000, 0.06), (50_000_000, 0.15), (88_000_000, 0.24), (150_000_000, 0.35),
          (300_000_000, 0.38), (500_000_000, 0.40), (1_000_000_000, 0.42), (math.inf, 0.45)]   # 2022.12.31. 개정: 1,400만·5,000만
RATES = {2016: _R2016, 2017: _R2017, 2018: _R2018, 2019: _R2018, 2020: _R2018, 2021: _R2021, 2022: _R2021,
         2023: _R2023, 2024: _R2023, 2025: _R2023, 2026: _R2023}  # 2026: 2026.9.30. 시행본까지 변경 없음


def _y(year):
    if year not in RATES: raise NoYearTable(f"소득세 연도표 없음: {year}")
    return year


def _tier(x, tiers):
    """누진 구간 세액을 분수로 정확히(0.7 같은 세율을 7/10으로) — 부동소수 곱의 절사 오차(2,900,000×70% → 2,029,999) 방지.
    호출 쪽이 int()로 원 미만을 버린다(exact.tier)."""
    return tier(x, tiers)


class _NoYear:
    """연도를 안 넣은 호출을 잡는 표시 — 엔진은 기본 연도를 두지 않는다(겉 도구가 정해 넘긴다)."""
    def __repr__(self): return "연도 없음"
    def _stop(self, *a, **k): raise TypeError("연도(year)를 넣지 않음 — 엔진 함수는 기본 연도가 없으니 호출하는 쪽에서 연도를 넘겨야 함")
    __int__ = __index__ = __hash__ = __eq__ = __lt__ = __le__ = __gt__ = __ge__ = __add__ = __sub__ = __radd__ = __rsub__ = _stop


_NOYEAR = _NoYear()


def earned_deduction(gross, year=_NOYEAR):
    """근로소득공제(소득세법 제47조①): 구간표 2016~2026 동일. 한도 2,000만은 2019.12.31. 개정(2020 귀속~), 그 전 한도 없음."""
    t = [(5_000_000, 0.70), (15_000_000, 0.40), (45_000_000, 0.15), (100_000_000, 0.05), (math.inf, 0.02)]
    d = _tier(gross, t)
    return int(min(d, 20_000_000) if _y(year) >= 2020 else d)


def income_tax(base, year=_NOYEAR): return int(_tier(base, RATES[_y(year)]))


def income_tax_expr(x: str, year=_NOYEAR) -> str:
    """기본세율(제55조①) 세액을 엑셀 식(계산식 문법)으로 — x는 과세표준 이름. 그 연도 구간표 전부를 중첩 IF로,
    각 구간 누적세액은 숫자로 넣는다(값은 income_tax와 같음). 0 이하는 0."""
    tiers = RATES[_y(year)]
    def fmt(v):
        return str(int(v)) if float(v).is_integer() else repr(v)
    parts, prev, acc = [], 0, 0
    for cap, r in tiers:
        term = (f"{x}*{r}" if prev == 0 else f"{fmt(acc)}+({x}-{prev})*{r}")
        parts.append((cap, term))
        if cap != math.inf:
            acc += (cap - prev) * r
            prev = cap
    expr = parts[-1][1]
    for cap, term in reversed(parts[:-1]):
        expr = f"IF({x}<={cap},{term},{expr})"
    return f"IF({x}<=0,0,ROUNDDOWN({expr},0))"


def earned_tax_credit(calc_tax, gross, reduced_tax=0, year=_NOYEAR):
    """근로소득세액공제(제59조): 산출 130만 이하 55%, 초과 71.5만+30%(2016~2026 동일). 한도는 총급여 구간별.
    한도 ②: 2016~2022 귀속 3구간(7천만 초과 max(50만, 66만 − 초과분/2)), 2023 귀속~ 1억2천만 초과 구간 신설
    (max(20만, 50만 − 초과분/2), 2022.12.31. 개정 부칙 제15조: 시행 전 개시 과세기간 종전).
    감면(중소기업 취업자 등)이 있으면 공제액 × (1 − 감면세액/산출세액)(원 미만 절사)."""
    _y(year)                                   # 총급여 구간과 상관없이 연도가 없으면 멈춘다
    calc_tax, gross = _x(calc_tax), _x(gross)
    c = calc_tax * _x(0.55) if calc_tax <= 1_300_000 else 715_000 + (calc_tax - 1_300_000) * _x(0.30)
    if gross <= 33_000_000: cap = 740_000
    elif gross <= 70_000_000: cap = max(660_000, 740_000 - (gross - 33_000_000) * _x(0.008))
    elif _y(year) <= 2022 or gross <= 120_000_000: cap = max(500_000, 660_000 - (gross - 70_000_000) / 2)
    else: cap = max(200_000, 500_000 - (gross - 120_000_000) / 2)
    v = min(c, cap)
    return _floor(v, 1 - _x(reduced_tax) / calc_tax) if reduced_tax and calc_tax else _floor(v)


def sme_youth_reduction(calc_tax, gross, reduced_gross, rate=0.9, cap=2_000_000):
    """중소기업 취업자 감면(조특법 제30조): 산출세액 × 감면대상 총급여/총급여 × 감면율, 연 200만 한도."""
    return min(_floor(calc_tax, reduced_gross, rate, div=gross), cap)
