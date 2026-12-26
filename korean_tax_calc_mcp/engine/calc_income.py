"""소득세·원천세 계산(2016~2026 귀속 연도표, 기본 2025 귀속) — 국세청 연말정산·중소기업 취업자 감면 안내 예시로 검증. 작성 Mia(윤승미)
플레이북: knowledge/14_소득세_원천세_연말정산_조사포인트.md. 2026 귀속 변경분은 표 추가 후 적용.
"""
from calendar import monthrange
from datetime import date
from fractions import Fraction
import json
import math
import os

from .. import vocab
from . import inputs as _chk
from .calc_deadline import period_last_day
from .errors import NoYearTable
from .exact import exact as _x, floor_won as _floor, round_won as _round, tier
from .inputs import supported_year
from .periods import months_elapsed_counting_first_day as _civil_months_elapsed


def _load_income_rules():
    """personal_income_rules.json 로드. 항목형 소득 입력 처리 규칙."""
    path = os.path.join(os.path.dirname(__file__), "..", "data", "personal_income_rules.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _process_income_items(year, income_items, rules):
    """income_items: [{kind, amount}] → 처리 후 소득금액, wage_only_gross, 항목별 처리 내역.

    반환: {"income": Effective 소득금액, "wage_only_gross": 총급여(근로소득만 있을 때) or None,
           "processing": [{kind, amount, 처리, 반영금액, 근거}]}
    """
    if not income_items:
        return {"income": 0, "wage_only_gross": None, "processing": []}

    VALID_KINDS = set(rules["rules"].keys())
    요약 = {k: 0 for k in VALID_KINDS}
    processing = []
    근로소득만_총급여 = None  # 근로소득 항목만 있고 다른 항목 없으면 총급여 저장

    for item in income_items:
        kind = item["kind"]
        amount = int(item["amount"])
        if kind not in VALID_KINDS:
            raise ValueError(f"지원하지 않는 income_items kind='{kind}' — 허용: {sorted(VALID_KINDS)}")
        요약[kind] += amount
        processing.append({"kind": kind, "amount": amount, "처리": "", "반영금액": 0, "근거": ""})

    # 이자·배당 합산 분리과세 판단 (제14조③6호)
    이자합계 = 요약["이자"]
    배당합계 = 요약["배당"]
    이자배당합계 = 이자합계 + 배당합계
    separate_이자배당 = 이자배당합계 > 0 and 이자배당합계 <= rules["rules"]["이자"]["분리과세_기준금액"]

    # 기타소득 분리과세 판단 (제14조③8호)
    기타금액 = 요약["기타소득금액"]
    separate_기타 = 기타금액 > 0 and 기타금액 <= rules["rules"]["기타소득금액"]["분리과세_기준금액"]

    # 사적연금 기준금액 (연도별)
    사적연금금액 = 요약["사적연금"]
    if year <= 2023:
        사적연금한도 = rules["rules"]["사적연금"]["분리과세_기준금액_2023이하"]
    else:
        사적연금한도 = rules["rules"]["사적연금"]["분리과세_기준금액_2024이상"]
    separate_사적연금 = 사적연금금액 > 0 and 사적연금금액 <= 사적연금한도

    # 전통주 비과세 한도 (제12조2호라목, 시행령 제9조의2)
    전통주금액 = 요약["전통주_제조소득_농어촌"]
    전통주한도 = rules["rules"]["전통주_제조소득_농어촌"]["비과세_한도금액"]
    전통주비과세 = 전통주금액 > 0 and 전통주금액 <= 전통주한도

    # 근로소득 공제 — 근로소득만 있는지에 따라 wage_only_gross 판단
    근로소득금액 = 요약["근로_총급여"]
    근로소득공제액 = 0
    근로소득공제후 = 0
    if 근로소득금액 > 0:
        근로소득공제액 = earned_deduction(근로소득금액, min(year, 2026))   # 제47조①: 2027.1.1. 시행본도 2026과 같음
        근로소득공제후 = 근로소득금액 - 근로소득공제액
        total_other = sum(요약[k] for k in VALID_KINDS if k not in ("근로_총급여", "이자", "배당", "비과세", "공적연금_과세제외"))
        total_other += (이자합계 if not separate_이자배당 else 0) + (배당합계 if not separate_이자배당 else 0)
        total_other += (사적연금금액 if not separate_사적연금 else 0)
        total_other += (기타금액 if not separate_기타 else 0)
        if total_other == 0:
            근로소득만_총급여 = 근로소득금액  # 근로소득만 있음

    # 소득금액 계산
    소득 = 0

    # 1) 이자·배당
    if separate_이자배당:
        for proc in processing:
            if proc["kind"] in ("이자", "배당"):
                proc["처리"] = f"분리과세(소득세법 제14조③6호, 이자·배당 합계 2천만 이하)"
                proc["반영금액"] = 0
                proc["근거"] = "소득세법 제14조③6호"
        # 소득에는 포함 안 함
    else:
        for proc in processing:
            if proc["kind"] == "이자":
                if 이자합계 > 0:
                    proc["처리"] = "종합과세(이자·배당 합계 2천만 초과)"
                    proc["반영금액"] = proc["amount"]
                    proc["근거"] = "소득세법 제14조③6호"
                    소득 += proc["amount"]
            elif proc["kind"] == "배당":
                if 배당합계 > 0:
                    proc["처리"] = "종합과세(이자·배당 합계 2천만 초과)"
                    proc["반영금액"] = proc["amount"]
                    proc["근거"] = "소득세법 제14조③6호"
                    소득 += proc["amount"]

    # 2) 근로소득
    if 근로소득금액 > 0:
        for proc in processing:
            if proc["kind"] == "근로_총급여":
                proc["처리"] = f"근로소득공제(제47조①) {근로소득공제액:,}원 → 근로소득금액 {근로소득공제후:,}원"
                proc["반영금액"] = 근로소득공제후
                proc["근거"] = "소득세법 제47조①"
                소득 += 근로소득공제후

    # 3) 사업소득
    if 요약["사업소득금액"] > 0:
        for proc in processing:
            if proc["kind"] == "사업소득금액":
                proc["처리"] = "사업소득금액(필요경비 차감 후) 그대로 합산"
                proc["반영금액"] = 요약["사업소득금액"]
                proc["근거"] = "소득세법 제19조"
                소득 += 요약["사업소득금액"]

    # 4)·5) 연금소득 — 연금소득공제는 종합과세되는 연금소득 합계(공적연금 + 종합과세 사적연금)에
    #   한 번만 적용(소득세법 제47조의2①, 한도 900만원). 항목별 반영금액은 금액 비율로 나눔.
    공적연금금액 = 요약["공적연금"]
    종합_사적연금 = 사적연금금액 if (사적연금금액 > 0 and not separate_사적연금) else 0
    연금합계 = 공적연금금액 + 종합_사적연금
    연금공제 = _pension_deduction(연금합계) if 연금합계 > 0 else 0
    연금_대상 = [proc for proc in processing
               if proc["kind"] == "공적연금" or (proc["kind"] == "사적연금" and 종합_사적연금 > 0)]
    남은공제 = 연금공제
    for i, proc in enumerate(연금_대상):
        몫 = 남은공제 if i == len(연금_대상) - 1 else (연금공제 * proc["amount"] // 연금합계 if 연금합계 else 0)
        남은공제 -= 몫
        proc["반영금액"] = proc["amount"] - 몫
        합계문 = (f"연금소득공제(제47조의2①)는 종합과세 연금소득 합계 {연금합계:,}원에 한 번 적용 → 공제 {연금공제:,}원"
                 f"(한도 900만원), 이 항목 몫 {몫:,}원 → {proc['반영금액']:,}원")
        if proc["kind"] == "공적연금":
            proc["처리"] = 합계문
            proc["근거"] = "소득세법 제47조의2①"
        else:
            proc["처리"] = f"종합과세(분리과세 기준 {'1,200만' if year <= 2023 else '1,500만'} 초과) — " + 합계문
            proc["근거"] = "소득세법 제14조③9호다목, 제47조의2①"
    소득 += 연금합계 - 연금공제

    if 사적연금금액 > 0 and separate_사적연금:
        for proc in processing:
            if proc["kind"] == "사적연금":
                proc["처리"] = f"분리과세 선택(기본 분리, {'1,200만' if year <= 2023 else '1,500만'} 이하)"
                proc["반영금액"] = 0
                proc["근거"] = "소득세법 제14조③9호다목"

    # 6) 기타소득
    if 기타금액 > 0:
        if separate_기타:
            for proc in processing:
                if proc["kind"] == "기타소득금액":
                    proc["처리"] = f"분리과세 선택(기본 분리, 300만 이하)"
                    proc["반영금액"] = 0
                    proc["근거"] = "소득세법 제14조③8호"
        else:
            for proc in processing:
                if proc["kind"] == "기타소득금액":
                    proc["처리"] = f"종합과세(300만 초과)"
                    proc["반영금액"] = 기타금액
                    proc["근거"] = "소득세법 제14조③8호"
                    소득 += 기타금액

    # 7) 양도소득금액
    if 요약["양도소득금액"] > 0:
        for proc in processing:
            if proc["kind"] == "양도소득금액":
                # 양도소득은 분류과세(제4조①3호) — 종합소득에 합산하지 않지만 기본공제의 '소득금액 합계액'에는 들어감
                proc["처리"] = "양도소득금액 — 종합소득과 별도(양도소득, 분류과세)지만 기본공제 판정용 소득금액 합계에 포함"
                proc["반영금액"] = 요약["양도소득금액"]
                proc["근거"] = "소득세법 제50조①2호·3호(소득금액 합계액), 제4조①3호"
                소득 += 요약["양도소득금액"]

    # 8) 퇴직소득금액
    if 요약["퇴직소득금액"] > 0:
        for proc in processing:
            if proc["kind"] == "퇴직소득금액":
                # 퇴직소득은 분류과세(제4조①2호) — 종합소득에 합산하지 않지만 기본공제의 '소득금액 합계액'에는 들어감
                proc["처리"] = "퇴직소득금액 — 종합소득과 별도(퇴직소득, 분류과세)지만 기본공제 판정용 소득금액 합계에 포함"
                proc["반영금액"] = 요약["퇴직소득금액"]
                proc["근거"] = "소득세법 제50조①2호·3호(소득금액 합계액), 제4조①2호"
                소득 += 요약["퇴직소득금액"]

    # 9) 전통주 제조소득
    if 전통주금액 > 0:
        if 전통주비과세:
            for proc in processing:
                if proc["kind"] == "전통주_제조소득_농어촌":
                    proc["처리"] = f"비과세(수도권 밖 읍·면 제조, 연 {전통주한도//10000}만 이하)"
                    proc["반영금액"] = 0
                    proc["근거"] = "소득세법 제12조2호라목, 시행령 제9조의2"
        else:
            for proc in processing:
                if proc["kind"] == "전통주_제조소득_농어촌":
                    proc["처리"] = f"비과세 한도({전통주한도//10000}만) 초과 → 전액 과세(질의회신 소득세과-1354) — {전통주금액:,}원 전액 종합 합산"
                    proc["반영금액"] = 전통주금액
                    proc["근거"] = "소득세법 제12조2호라목, 시행령 제9조의2, 제14조①, 질의회신 소득세과-1354"
                    소득 += 전통주금액

    # 10) 비과세
    if 요약["비과세"] > 0:
        for proc in processing:
            if proc["kind"] == "비과세":
                proc["처리"] = "비과세 → 소득금액 0"
                proc["반영금액"] = 0
                proc["근거"] = "소득세법 제12조"

    # 11) 공적연금_과세제외 (소득세법 시행령 제40조 — 소득공제 받지 않은 기여금 기초 연금)
    과세제외금액 = 요약.get("공적연금_과세제외", 0)
    if 과세제외금액 > 0:
        for proc in processing:
            if proc["kind"] == "공적연금_과세제외":
                proc["처리"] = "과세 제외 — 소득공제 받지 않은 기여금 기초 연금 (소득세법 시행령 제40조)"
                proc["반영금액"] = 0
                proc["근거"] = "소득세법 시행령 제40조"

    return {
        "income": 소득,
        "wage_only_gross": 근로소득만_총급여,
        "processing": processing,
    }


# 쟁점 데이터는 korean_tax_calc_mcp/data/issues.json에서 읽음 (SPEC r1d §1 — 하드코딩 금지)
def _load_issues():
    path = os.path.join(os.path.dirname(__file__), "..", "data", "issues.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)

# 종합소득세 기본세율(소득세법 제55조①) — 귀속연도별(각 개정 부칙: 시행 전 발생 소득·개시 과세기간은 종전). knowledge/16 '소득세 연도표'
_R2016 = [(12_000_000, 0.06), (46_000_000, 0.15), (88_000_000, 0.24), (150_000_000, 0.35), (math.inf, 0.38)]
_R2017 = _R2016[:4] + [(500_000_000, 0.38), (math.inf, 0.40)]                                   # 2016.12.20. 개정: 5억 초과 40%
_R2018 = _R2016[:4] + [(300_000_000, 0.38), (500_000_000, 0.40), (math.inf, 0.42)]             # 2017.12.19. 개정: 3억 40%, 5억 42%
_R2021 = _R2016[:4] + [(300_000_000, 0.38), (500_000_000, 0.40), (1_000_000_000, 0.42), (math.inf, 0.45)]  # 2020.12.29. 개정: 10억 초과 45%
_R2023 = [(14_000_000, 0.06), (50_000_000, 0.15), (88_000_000, 0.24), (150_000_000, 0.35),
          (300_000_000, 0.38), (500_000_000, 0.40), (1_000_000_000, 0.42), (math.inf, 0.45)]   # 2022.12.31. 개정: 1,400만·5,000만
RATES = {2016: _R2016, 2017: _R2017, 2018: _R2018, 2019: _R2018, 2020: _R2018, 2021: _R2021, 2022: _R2021,
         2023: _R2023, 2024: _R2023, 2025: _R2023, 2026: _R2023}  # 2026: 2026.9.30. 시행본까지 변경 없음


PRESCHOOL_INSTITUTIONS = ("유치원", "어린이집", "체육시설", "학원")      # 2027 지급분 교육비_취학전의 지급처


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
    elif _y(year) <= 2022: cap = max(500_000, 660_000 - (gross - 70_000_000) / 2)
    elif gross <= 120_000_000: cap = max(500_000, 660_000 - (gross - 70_000_000) / 2)
    else: cap = max(200_000, 500_000 - (gross - 120_000_000) / 2)
    v = min(c, cap)
    return _floor(v, 1 - _x(reduced_tax) / calc_tax) if reduced_tax and calc_tax else _floor(v)


def sme_youth_reduction(calc_tax, gross, reduced_gross, rate=0.9, cap=2_000_000):
    """중소기업 취업자 감면(조특법 제30조): 산출세액 × 감면대상 총급여/총급여 × 감면율, 연 200만 한도."""
    return min(_floor(calc_tax, reduced_gross, rate, div=gross), cap)


def daily_worker_tax(daily_wage, year=_NOYEAR, work_days=1):
    """같은 일급을 한 번에 지급할 때 일별 국세를 더한 뒤 1천원 미만 소액부징수를 판단한다(제86조·제134조③).
    일용 근로소득공제(제47조②): 1일 10만(~2018) → 15만(2018.12.31. 개정, 2019.1.1. 시행)."""
    if type(work_days) is not int or work_days < 1:
        raise ValueError("근로일수(work_days)는 1 이상의 정수여야 합니다.")
    ded = 100_000 if _y(year) <= 2018 else 150_000
    daily_tax = _floor(max(0, daily_wage - ded), 0.06, 0.45)
    payment_tax = daily_tax * work_days
    return payment_tax if payment_tax >= 1_000 else 0


def withholding_late_penalty(unpaid, days, start=None):
    """원천징수 등 납부지연가산세(국기법 제47조의5①): 3% + 일수분, 한도 10%(납부고지 전 기간 기준 — 2020.1.1.~ 고지 후 기간 포함 50%).
    일수분 이율: start(법정납부기한 다음 날) 주면 국기령 제27조의4 이율 변경일로 안분(1만분의 3 → 10만분의 25 → 10만분의 22)."""
    if start:
        from .calc_vat import late_payment_rate_segments
        daily = sum(_x(unpaid) * _x(r) * n for n, r in late_payment_rate_segments(start, days))
    else:
        daily = _x(unpaid) * _x(0.00022) * days
    return _floor(min(_x(unpaid) * _x(0.03) + daily, _x(unpaid) * _x(0.10)))


WL_AMEND_DATE = "2026-07-01"   # 법률 제21212호(2025.12.23.) 제47조의5 개정규정 시행일(부칙 제1조 단서)
# 법률 제22143호(2026.12.22.) — 제47조의5①2호 '납부고지일의 전날(고지 전 납부는 그 납부일)까지', 3호 '납부일까지 경과한 개월 수'.
# 부칙 제5조: 2호는 시행 이후 법정납부기한이 도래하는 경우부터, 3호는 시행 이후 지정납부기한이 도래하는 경우부터.
WL_2027_DATE = "2027-01-01"


def withholding_late_penalty_full(unpaid, due, until, notice_due=None, paid_on=None, dunning_fee=0, notice_amount=None, pre2020=False, old_pre_rule=False):
    """원천징수 등 납부지연가산세(국기법 제47조의5) — 납부고지 전후, 2026.7.1. 개정(법률 제21212호) 반영. 날짜는 date.
    until: 고지 없이 납부했으면 납부일, 납부고지가 있었으면 납부고지일(notice_due·paid_on 함께).
    고지 전(1호 3% + 2호 일수분, 합계 10% 한도): until이 2026.7.1. 이후면 개정 — 2호 '납부고지일(납부일)의 전날까지',
      그 전이면 종전 — 납부일까지(고지가 있으면 '납부고지일부터 납부고지서에 따른 납부기한까지' 제외라 고지일 전날까지).
    고지 후(지정납부기한 다음 날부터 납부일): 부칙 제4조 — 2026.6.30. 이전에 지정납부기한이 지났으면 종전(2호 일수분, ④ 5년),
      아니면 개정 3호(월 1만분의 67 × 경과 개월 수, ④ 5년 = 60개월) + 4호 독촉비용, ⑤ 고지서별·세목별 150만원 미만이면 고지 후분 없음.
    전체 한도 미납세액 50%. 1일 이율은 영 제27조의4(이율 변경일 안분, late_payment_rate_segments)."""
    from datetime import date, timedelta
    from .calc_vat import late_payment_rate_segments
    amend = date.fromisoformat(WL_AMEND_DATE)
    new_pre = until >= amend and not old_pre_rule      # old_pre_rule: 고지 전 일수를 종전 규정(납부일 포함)으로 — 걸친 경우의 비교 금액용
    noticed = notice_due is not None
    if pre2020:
        # 2020.1.1. 전 납세의무 성립분(법률 제16841호 부칙 제21조): 종전 제47조의5① — 3% + "납부기한의 다음 날부터 자진납부일 또는 납세고지일까지" 일수분, 10% 한도.
        # 고지 후분·50% 한도·④⑤는 없음(고지 후는 구 국세징수법 가산금·중가산금 대상 — 여기서 계산하지 않음).
        days0 = (until - due).days
        u0 = _x(unpaid)
        q1 = u0 * _x(0.03)
        q2 = sum(u0 * _x(r) * n for n, r in late_payment_rate_segments((due + timedelta(days=1)).isoformat(), days0)) if days0 > 0 else _x(0)
        c10 = u0 * _x(0.10)
        return {"고지전_규정": "2019년 이전 성립분(종전)", "일수": max(days0, 0), "3%분": _floor(q1), "일수분": _floor(q2), "한도_10%": _floor(c10),
                "한도_적용": q1 + q2 > c10, "고지후_규정": "구 국세징수법 가산금(계산 안 함)" if noticed else None, "고지후분": 0, "고지후_일수": 0,
                "경과_개월": 0, "독촉비용": 0, "150만원미만_제외": False, "납부고지서_세액": None, "소액기준": None,
                "한도_50%": _floor(u0 * _x(0.5)), "50%한도_적용": False, "가산세": _floor(min(q1 + q2, c10))}
    y2027 = date.fromisoformat(WL_2027_DATE)
    due_2027 = due >= y2027
    days = (until - due).days - (1 if (noticed if due_2027 else (new_pre or noticed)) else 0)
    start = (due + timedelta(days=1)).isoformat()
    u = _x(unpaid)
    p1 = u * _x(0.03)
    p2 = sum(u * _x(r) * n for n, r in late_payment_rate_segments(start, days)) if days > 0 else _x(0)
    cap10 = u * _x(0.10)
    pre = min(p1 + p2, cap10)
    out = {"고지전_규정": "2027 개정" if due_2027 else ("개정" if new_pre else "종전"), "일수": max(days, 0), "3%분": _floor(p1), "일수분": _floor(p2),
           "한도_10%": _floor(cap10), "한도_적용": p1 + p2 > cap10, "고지후_규정": None, "고지후분": 0, "고지후_일수": 0,
           "경과_개월": 0, "독촉비용": 0, "150만원미만_제외": False, "납부고지서_세액": None, "소액기준": None}
    post = _x(0)
    if noticed and paid_on > notice_due:
        old_post = notice_due < amend          # 부칙 제4조: 2026.6.30. 이전에 지정납부기한 경과
        out["고지후_규정"] = "종전" if old_post else "개정"
        고지세액 = notice_amount if notice_amount is not None else unpaid + _floor(pre)
        out["납부고지서_세액"] = 고지세액
        # ⑤ 소액 기준: 2020.1.1.~2021.12.31. 100만원 미만, 2022.1.1.부터 150만원 미만(법률 제18586호).
        # 부칙 제7조: 시행 전 100만원 이상 150만원 미만 체납분의 '그 미납기간에 대하여 납세의무가 성립한' 가산세는 종전 — 가산세는 1일마다
        # 성립(제21조②11호나목)하므로 2021.12.31.까지의 날만 종전(100만원 기준)으로 부과하고 2022.1.1.부터의 날은 150만원 기준으로 없음.
        cut = date(2022, 1, 1)
        split = notice_due < cut and 1_000_000 <= 고지세액 < 1_500_000
        소액기준 = 1_000_000 if notice_due < cut else 1_500_000
        out["소액기준"] = 소액기준
        if 고지세액 < 소액기준:
            out["150만원미만_제외"] = True
        else:
            try: five = notice_due.replace(year=notice_due.year + 5)
            except ValueError: five = notice_due.replace(year=notice_due.year + 5, day=28)
            if split:
                out["소액기준_분할"] = "2021.12.31.까지 100만원 기준(종전, 법률 제18586호 부칙 제7조), 2022.1.1.부터 150만원 기준 — 2022.1.1. 이후 날은 가산세 없음"
                five = min(five, cut - timedelta(days=1))
            if old_post:
                pd = max(0, (min(paid_on, five) - notice_due).days)
                post = sum(u * _x(r) * n for n, r in late_payment_rate_segments((notice_due + timedelta(days=1)).isoformat(), pd))
                out["고지후_일수"] = pd
            else:
                last = paid_on if notice_due >= y2027 else paid_on - timedelta(days=1)
                out["고지후_끝날"] = "납부일" if notice_due >= y2027 else "납부일 전날"
                months = _civil_months_elapsed(notice_due + timedelta(days=1), last, cap=60)
                post = u * _x(0.0067) * months
                out["경과_개월"] = months
        out["고지후분"] = _floor(post)
        if out["고지후_규정"] == "개정" and not out["150만원미만_제외"]:
            out["독촉비용"] = dunning_fee
            post += dunning_fee
    cap50 = u * _x(0.5)
    out["한도_50%"] = _floor(cap50)
    out["50%한도_적용"] = pre + post > cap50
    out["가산세"] = _floor(min(pre + post, cap50))
    return out


def payment_statement_penalty(amount, within_3m=False, due_date=None, daily_worker=False, paid_on=None):
    """지급명세서 미제출(소득세법 제81조의11, 2019년 이전 제81조①).
    - 제출기한이 2018.1.1. 이후: 1%, 기한 후 3개월 내 0.5%(2016.12.20. 개정, 부칙 제7조)
    - 제출기한이 2017.12.31. 이전(due_date 지정): 2%, 3개월 내 1%
    - 일용근로소득 지급명세서(daily_worker, 2021.7.1. 이후 지급분 — 2021.3.16. 개정 부칙 제2조): 0.25%, 기한 후 1개월 내 0.125%(within_3m=기한 후 제출 감면 구간 여부)"""
    if daily_worker and (paid_on is None or paid_on >= "2021-07-01"):
        return _floor(amount, 0.00125 if within_3m else 0.0025)
    if due_date and due_date < "2018-01-01":
        return _floor(amount, 0.01 if within_3m else 0.02)
    return _floor(amount, 0.005 if within_3m else 0.01)


# ── 퇴직소득세(소득세법 제48조·제55조②) — 근속연수공제는 2023.1.1. 시행 개정표, 그 전은 구표 ─────
def retirement_service_deduction(years, retire_year=_NOYEAR):
    """근속연수공제(제48조①1호). 근속연수는 1년 미만 절상한 정수.
    2023.1.1. 이후 퇴직: 5년 이하 100만×n, 10년 이하 500만+200만×(n−5), 20년 이하 1,500만+250만×(n−10), 초과 4,000만+300만×(n−20).
    2022.12.31. 이전 퇴직: 5년 이하 30만×n, 10년 이하 150만+50만×(n−5), 20년 이하 400만+80만×(n−10), 초과 1,200만+120만×(n−20)."""
    n = years
    if retire_year <= 2022:
        if n <= 5: return 300_000 * n
        if n <= 10: return 1_500_000 + 500_000 * (n - 5)
        if n <= 20: return 4_000_000 + 800_000 * (n - 10)
        return 12_000_000 + 1_200_000 * (n - 20)
    if n <= 5: return 1_000_000 * n
    if n <= 10: return 5_000_000 + 2_000_000 * (n - 5)
    if n <= 20: return 15_000_000 + 2_500_000 * (n - 10)
    return 40_000_000 + 3_000_000 * (n - 20)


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
RETIREMENT_NEW_RULE_SHARE = {2016: Fraction(20, 100), 2017: Fraction(40, 100), 2018: Fraction(60, 100), 2019: Fraction(80, 100)}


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


# ── 원천징수세율(소득세법 제129조①②, 2025.1.1. 시행 법률 제20615호 기준) ─────────────────
WITHHOLDING_RATES = {
    "이자": 0.14, "비영업대금": 0.25, "온투업이자": 0.14,          # ①1호 라·나목
    "배당": 0.14, "출자공동사업자배당": 0.25,                        # ①2호 나·가목
    "사업": 0.03, "외국인직업운동가": 0.20,                          # ①3호
    "기타": 0.20, "기타_연금외수령등": 0.15, "기타_복권3억초과분": 0.30,  # ①6호 라·나·가목
    "봉사료": 0.05, "일용근로": 0.06,                                # ①8호·①4호 단서
    "비실명": 0.45,                                                  # ②2호
}

# 도구 설명에 쓰인 짧은 이름 → 세율표 키
WITHHOLDING_ALIASES = {"일용": "일용근로"}

# 제129조①3호 단서 가목·나목(법률 제22151호, 2026.12.22. 공포·2027.1.1. 시행) — 2027.1.1. 이후 지급분부터 사업소득 본문은 2%,
# 아래 네 가지는 3%(부칙 제16조: "이 법 시행 이후 원천징수의무자가 소득을 지급하는 경우부터"). 2026년까지 지급분은 모두 사업소득 3%.
WITHHOLDING_BUSINESS_3PCT = {
    "의료보건": "제129조①3호가목(대통령령으로 정하는 의료보건 용역)",
    "보험모집": "제129조①3호나목1)(보험가입자 모집 실적에 따른 모집수당 등)",
    "방문판매": "제129조①3호나목2)(방문판매·후원방문판매 판매수당·후원수당 등)",
    "음료배달": "제129조①3호나목3)(음료품 계약배달 판매수당 등)",
}
WITHHOLDING_BUSINESS_2PCT_FROM = 2027
# 지급연도 범위. 2027: 2027.1.1. 시행본의 제129조는 ①3호만 바뀌었고 나머지 호·②는 2026 시행본과 같음(시행본 대조 2026-12-24)
WITHHOLDING_YEARS = range(2016, 2028)


def withholding_kinds():
    return list(WITHHOLDING_RATES) + list(WITHHOLDING_BUSINESS_3PCT) + list(WITHHOLDING_ALIASES)


def withholding_rate(kind, year=_NOYEAR):
    """원천징수세율 지급연도별(소득세법 제129조). 2016~2027 중 변경:
    비실명 38%(~2017) → 40%(2018, 2017.12.19. 개정) → 42%(2019, 2018.12.31. 개정) → 45%(2023, 2022.12.31. 개정) — 모두 '시행 이후 지급분'.
    외국인직업운동가 20%: 2019.1.1. 이후 지급분(2018.12.31. 신설, 그 전은 사업소득 3%).
    온투업이자 14%: 2020.1.1. 이후 지급분(2018.12.31. 신설, 부칙 제14조①; 그 전은 비영업대금 25%).
    사업 3% → 2%: 2027.1.1. 이후 지급분(2026.12.22. 개정, 부칙 제16조). 의료보건·보험모집·방문판매·음료배달은 2027년에도 3%(그 전에는 사업 3%와 같음).
    이자·배당 14%, 비영업대금 25%, 기타 20%, 봉사료 5%, 일용 6%는 변동 없음."""
    if year not in WITHHOLDING_YEARS:
        raise NoYearTable(f"원천징수세율 연도표 없음: {year} (지원 2016~2027)")
    y = year
    kind = WITHHOLDING_ALIASES.get(kind, kind)
    if kind in WITHHOLDING_BUSINESS_3PCT:
        return 0.03
    if kind not in WITHHOLDING_RATES:
        raise ValueError(f"입력 확인 필요 — 소득 종류 '{kind}'은(는) 지원하지 않음. 허용: {', '.join(withholding_kinds())}")
    if kind == "비실명": return 0.38 if y <= 2017 else 0.40 if y == 2018 else 0.42 if y <= 2022 else 0.45
    if kind == "외국인직업운동가" and y <= 2018: return WITHHOLDING_RATES["사업"]
    if kind == "온투업이자" and y <= 2019: return WITHHOLDING_RATES["비영업대금"]
    if kind == "사업" and y >= WITHHOLDING_BUSINESS_2PCT_FROM: return 0.02
    return WITHHOLDING_RATES[kind]


def withholding_tax(kind, amount, year=_NOYEAR):
    """분리 세율 원천징수세액(소득세분, 지방소득세 별도). 소득처분 배당 → '배당'(14%), 기타소득 처분 → '기타'(20%,
    필요경비 없음). 상여 처분은 기본세율 재정산(deemed_bonus_resettlement).
    한 소득자·한 번 지급분의 원천징수세액이 곧 국고에 내는 금액이라 10원 미만 버림(국고금 관리법 제47조제1항, 원천세과-240·법인22601-2481 — engine/rounding.py)."""
    return _floor(amount, withholding_rate(kind, year)) // 10 * 10


# ── 비거주자·외국법인 원천징수(소득세법 제156조 / 법인세법 제98조) ──────────────────
DOMESTIC_WH_RATES = {
    "이자": 0.20, "배당": 0.20, "사용료": 0.20, "인적용역": 0.20, "기타": 0.20,
}
DOMESTIC_WH_BASIS = {
    "이자": "소득세법 제156조①1호 / 법인세법 제98조①1호",
    "배당": "소득세법 제156조①2호 / 법인세법 제98조①2호",
    "사용료": "소득세법 제156조①6호 / 법인세법 제98조①6호",
    "인적용역": "소득세법 제156조①4호 / 법인세법 제98조①4호",
    "기타": "소득세법 제156조①8호 / 법인세법 제98조①8호",
}
# 2018.12.31. 개정(2019.1.1. 시행) 전 호 배치 — 이자·배당·사용료·기타는 3호(채권이자 14%는 3호 단서), 인적용역은 2호. 세율은 같음
DOMESTIC_WH_BASIS_OLD = {
    "이자": "소득세법 제156조①3호 / 법인세법 제98조①3호",
    "배당": "소득세법 제156조①3호 / 법인세법 제98조①3호",
    "사용료": "소득세법 제156조①3호 / 법인세법 제98조①3호",
    "인적용역": "소득세법 제156조①2호 / 법인세법 제98조①2호",
    "기타": "소득세법 제156조①3호 / 법인세법 제98조①3호",
}


# 조세조약 대상조세 조문에 한국의 지방소득세(주민세)가 들어 있는지 — 법인세법 제98조의7①·소득세법 제156조의8①(이자·배당·사용료)
# 각 조약 대상조세 조문 국문 원문 대조(국세법령정보시스템, 2026-11-04). 조문 번호는 조약마다 다름 — 한미 조약은 제1조(2026-11-15 원문 확인).
# 표에 없는 나라는 treaty_includes_local_tax로 지정.
TREATY_COVERS_LOCAL_TAX = {
    "일본": True, "중국": True, "독일": True, "영국": True, "프랑스": True, "싱가포르": True,
    "네덜란드": True, "캐나다": True, "호주": True, "베트남": True,
    "미국": False,   # 한미조약 제1조(대상조세) (a): 소득세 및 법인세만 — 제2조는 일반적 정의
}
_TREATY_COUNTRY_ALIAS = {
    "JP": "일본", "JPN": "일본", "JAPAN": "일본", "CN": "중국", "CHN": "중국", "CHINA": "중국", "중화인민공화국": "중국",
    "DE": "독일", "DEU": "독일", "GERMANY": "독일", "GB": "영국", "UK": "영국", "GBR": "영국", "UNITEDKINGDOM": "영국",
    "FR": "프랑스", "FRA": "프랑스", "FRANCE": "프랑스", "SG": "싱가포르", "SGP": "싱가포르", "SINGAPORE": "싱가포르",
    "NL": "네덜란드", "NLD": "네덜란드", "NETHERLANDS": "네덜란드", "CA": "캐나다", "CAN": "캐나다", "CANADA": "캐나다",
    "AU": "호주", "AUS": "호주", "AUSTRALIA": "호주", "오스트레일리아": "호주", "VN": "베트남", "VNM": "베트남", "VIETNAM": "베트남",
    "US": "미국", "USA": "미국", "UNITEDSTATES": "미국", "미합중국": "미국",
}


def treaty_covers_local_tax(country):
    """거주지국 → 조약 대상조세에 지방소득세(주민세) 포함 여부(True/False), 표에 없으면 None."""
    k = str(country or "").replace(" ", "").replace(".", "")
    return TREATY_COVERS_LOCAL_TAX.get(_TREATY_COUNTRY_ALIAS.get(k.upper(), k))


def _match(issue_match, *, income_kind, treaty_rate, related_party):
    """issues.json 쟁점의 match 필드와 실제 사실 관계 비교. AND 조건 — 적힌 키는 모두 만족해야 True."""
    if "income_kind" in issue_match:
        ik = issue_match["income_kind"]
        if isinstance(ik, list):
            if income_kind not in ik: return False
        elif income_kind != ik:
            return False
    if "treaty_rate_given" in issue_match:
        if (treaty_rate is not None) != issue_match["treaty_rate_given"]:
            return False
    if "related_party" in issue_match:
        if related_party != issue_match["related_party"]:
            return False
    return True


def nonresident_withholding(income_kind, amount, recipient_type, residence_country,
                            treaty_rate=None, bond_interest=False, related_party=False, treaty_includes_local_tax=None,
                            service_location: str | None = None, year: int | None = None,
                            net_of_tax: bool = False, payer_bears_local_tax: bool = False,
                            treaty_covered_taxes_article: str | None = None):
    """비거주자·외국법인 국내원천소득 원천징수. 적용세율 = min(국내세율, 조약 제한세율).
    net_of_tax=True이면 amount를 세금 공제 후 약정 순액으로 보고 과세표준 = 약정액 ÷ (1 − 원천징수세율)로 역산(법인세법 기본통칙 98-0…2).
    payer_bears_local_tax=True이면 지방소득세분까지 세율에 더해 역산(유추 — 국이22601-403 요지). 과세표준은 원 미만 버림, 세액은 역산 전 분수에서 계산해 마지막에만 절사.
    treaty_covered_taxes_article은 근거 문구에 쓸 조약 대상조세 조문 번호(예: '제2조') — 생략하면 확인된 나라(미국 제1조)만 번호를 쓰고 그 밖은 번호 없이 표기.
    domestic_rate는 소득세법 제156조(비거주자)·법인세법 제98조(외국법인)에 따르며, 수취인 구분(개인/법인)과
    관계없이 소득 종류 기준 동일 세율. 조약_rate 미지정 시 국내세율만 적용.
    채권이자(bond_interest=True, income_kind='이자')는 국가·지방자치단체·내국법인 발행 채권 이자로
    소득세법 제156조①1호가목·법인세법 제98조①1호가목 특례 14% 적용.
    related_party=True이면 수취인이 국외지배주주일 가능성을 고려하여 과소자본 쟁점(국제조세조정에 관한 법률 제22조)을 함께 표시한다.
    service_location='국외'이고 income_kind='인적용역'이면 국내원천소득이 아님(소득세법 제119조제6호·법인세법 제93조제6호) — 적용세율 0.
    service_location='국내'이면 현행 20% 적용. None이면 현행(20% + 쟁점 표시). 인적용역이 아닌 소득에 service_location을 주면 무시."""
    # service_location — 인적용역 제공 장소(선택 입력, 기본값 None = 현행 동작)
    from . import nonresident_issues as NI
    side = 0 if recipient_type == "개인" else 1   # 근거: 개인 → 소득세법, 법인 → 법인세법
    _k = str(residence_country or "").replace(" ", "").replace(".", "")
    country_kr = _TREATY_COUNTRY_ALIAS.get(_k.upper(), _k)
    covered = NI.covered_taxes_phrase(country_kr, treaty_covered_taxes_article)
    if payer_bears_local_tax:
        net_of_tax = True       # 지방소득세까지 부담 = 순액 약정
    old = year is not None and year <= 2018     # 지급 연도 2018년까지는 개정 전 호 배치
    판단_목록 = []
    if service_location == "국외" and income_kind == "인적용역":
        domestic = 0.0
        basis = ("소득세법 제119조제6호 / 법인세법 제93조제6호 — 국내원천 인적용역소득 = 국내에서 제공하는 인적용역"
                 if side == 0 else
                 "법인세법 제93조제6호 — 국내원천 인적용역소득 = 국내에서 제공하는 인적용역")
        applicable = 0.0
        wh_amount = 0
        local_income_tax = 0
        note = ""
        판단_목록.append("국외에서 제공한 인적용역은 국내원천소득이 아님 — 다만 조세조약이 국외 제공 용역을 국내 발생으로 보는 경우 "
                     + ("3% 단서는 2016.12.20. 개정(2017.1.1. 시행)으로 신설 — 2016.12.31. 이전에 국외에서 제공한 용역에는 없음(법률 제14389호 부칙 경과조치: 지급일이 아닌 용역 제공일 기준, 조약 확인)"
                        if year == 2016 else
                        "제156조제1항제2호 단서 3%(조약 확인) — 2016.12.31. 이전에 국외에서 제공한 용역이면 단서 없음(법률 제14389호 부칙 경과조치, 용역 제공일 기준)" if year == 2017 else
                        "제156조제1항제2호 단서 3%(조약 확인)" if old else "제156조제1항제4호 단서 3%(조약 확인)"))
    elif service_location == "국내" and income_kind == "인적용역":
        pass  # 현행 그대로 — 아래에서 domestic 설정
    else:
        if service_location is not None and income_kind != "인적용역":
            판단_목록.append(f"service_location은 인적용역 소득에서만 의미 — {income_kind}에는 적용하지 않음")

    if service_location == "국외" and income_kind == "인적용역":
        pass  # 위에서 domestic=0, applicable=0, wh_amount=0, local_income_tax=0, basis, note, 판단목록 설정 완료
    elif bond_interest and income_kind == "이자":
        domestic = 0.14
        basis = (("소득세법 제156조①3호 단서", "법인세법 제98조①3호 단서") if old else
                 ("소득세법 제156조①1호가목", "법인세법 제98조①1호가목"))[side] + " (국가·지방자치단체·내국법인 발행 채권 이자)"
    else:
        domestic = DOMESTIC_WH_RATES[income_kind]
        basis = (DOMESTIC_WH_BASIS_OLD if old else DOMESTIC_WH_BASIS)[income_kind].split(" / ")[side]
        if old:
            basis += " (2018.12.31. 개정 전 호)"
        if year is not None and year >= 2027 and side == 1 and income_kind == "기타":
            # 법인세법 제98조①8호가 2027.1.1.부터 가·나·다목으로 나뉨(법률 제17652호) — 그 밖의 기타소득 20%는 다목
            basis = "법인세법 제98조①8호다목"
            판단_목록.append("2027.1.1. 이후 지급분 — 법인세법 제98조제1항제8호가 가목(제93조제10호차목 소득 15%)·나목(가상자산소득)·다목(그 밖의 기타소득 20%)으로 나뉨"
                         "(법률 제17652호, 2027.1.1. 시행. 법률 제22148호 부칙 제9조: 2027~2028년에는 다목의 '가목 및 나목'을 '가목'으로 봄). "
                         "이 도구의 '기타'는 다목 20%만 계산 — 가목 15%와 가상자산소득은 계산하지 않음")
    applicable = min(domestic, treaty_rate) if treaty_rate is not None else domestic
    note = ""
    포함 = None
    if treaty_rate is not None and income_kind in ("이자", "배당", "사용료"):
        포함 = treaty_includes_local_tax if treaty_includes_local_tax is not None else treaty_covers_local_tax(residence_country)
    if 포함:
        cap = _x(domestic) * _x(1.1)
        combined = min(_x(treaty_rate), cap)
        applicable = float(combined)
        national = combined / _x(1.1)            # 국세분 세율
        note = (f" · 조약 대상조세에 지방소득세(주민세) 포함 — 제한세율 {float(treaty_rate)*100:g}%와 국내세율에 지방소득세 10%를 반영한 "
                f"{float(cap)*100:g}% 중 낮은 {applicable*100:g}%가 국세+지방소득세 합계 상한(국세분 = 지급액 × {applicable*100:g}% × 10/11) "
                + ("법인세법 제98조의7①2호 · 지방세법 제103조의52①" if side else "소득세법 제156조의8①2호 · 지방세법 제103조의18①"))
    else:
        national = _x(applicable)
        if treaty_rate is not None and treaty_rate > domestic and service_location != "국외":
            note = " · 조약세율이 국내세율보다 높아 국내세율 적용"
        if 포함 is False and treaty_includes_local_tax is None:
            note += (f" · 조약 대상조세에 지방소득세 없음({covered}) — 지방소득세 10% 별도("
                     + ("법인세법 제98조의7①1호 · 지방세법 제103조의52①" if side else "소득세법 제156조의8①1호 · 지방세법 제103조의18①") + ")")
    # 과세표준 — 순액 약정이면 역산(법인세법 기본통칙 98-0…2). 분수로 계산하고 마지막 금액에서만 절사
    역산 = None
    base_exact = _x(amount)
    if net_of_tax:
        den_rate = national + (national / 10 if payer_bears_local_tax else 0)
        if den_rate >= 1:
            raise ValueError("역산할 수 없음 — 원천징수세율이 100% 이상")
        base_exact = _x(amount) / (1 - den_rate)
        역산 = {
            "산식": "과세표준 = 지급하기로 약정한 금액 ÷ (1 − 원천징수세율)",
            "역산에_쓴_세율": float(den_rate),
            "세율_구성": (f"국세분 {float(national)*100:g}% + 지방소득세분 {float(national/10)*100:g}%" if payer_bears_local_tax
                      else f"국세분 {float(national)*100:g}%(지방소득세는 수취인 부담으로 봄)"),
            "원_단위_세액": {"원천징수세액": math.floor(base_exact * national), "지방소득세": math.floor(base_exact * national / 10)},
            "근거": "법인세법 기본통칙 98-0…2" + (" · 국이22601-403(1991.7.19. 요지 — 제세에는 주민세도 포함)" if payer_bears_local_tax else ""),
            "확신도": ("유추 — 지방소득세분을 세율에 더해 역산하는 산식은 국이22601-403 요지에서 추론(회신 본문 산식 미확인)" if payer_bears_local_tax
                    else "확인함 — 통칙 98-0…2 산식") + ("" if side else " / 비거주자(개인)에 이 통칙 산식을 쓰는 것은 유추"),
            "끝수": "과세표준은 원 미만 버림(통칙에 끝수 규정 없음 — 마지막 금액에서만 절사), 세액은 역산 전 분수에서 계산해 10원 미만 버림(국고금 관리법 제47조제1항 — 납부하는 금액). 원 단위 값은 '원_단위_세액'",
        }
    wh_amount = math.floor(base_exact * national) // 10 * 10
    local_income_tax = _floor(wh_amount, 0.10) // 10 * 10
    base = math.floor(base_exact)

    # 쟁점 부착 — issues.json match 필드 기반(SPEC r1f §1) + 소득 종류별 절차·시기 쟁점(nonresident_issues)
    _issues = _load_issues().get("nonresident_withholding", [])
    issues: list[dict] = [NI.pointer_issue()]     # 첫 줄 — 판단은 조문 MCP로
    for it in _issues:
        m = it.get("match")
        if m is None:
            continue  # match 없는 쟁점은 부착하지 않음
        if _match(m, income_kind=income_kind, treaty_rate=treaty_rate, related_party=related_party):
            issues.append(it)
    if income_kind == "사용료":
        issues += NI.royalty_issues(side, treaty_rate is not None, base, net_of_tax, payer_bears_local_tax)
    else:
        issues += NI.common_issues(side, income_kind, treaty_rate is not None, net_of_tax, payer_bears_local_tax)

    # 수취인 송금액 — 순액 약정이면 약정한 금액(통칙 98-0…2 "제세를 공제한 금액을 지급하도록" 약정한 그 금액)이지 과세표준 − 세액이 아니다.
    # 과세표준(원 미만 버림)과 세액(10원 미만 버림)의 끝수 때문에 과세표준 − 세액은 약정 순액과 몇 원 다르다 → '끝수_차이'로 따로 낸다.
    total_tax = wh_amount + local_income_tax
    if not net_of_tax:
        remit = amount - total_tax                                  # 수취인 부담: 지급액 − 세액
    elif payer_bears_local_tax:
        remit = amount                                              # 지방소득세까지 지급자 부담: 약정 순액 그대로
    else:
        remit = amount - local_income_tax                           # 국세분만 지급자 부담: 지방소득세는 수취인 몫에서 차감
    ret = {
        "국내세율": domestic,
        "조약세율": treaty_rate,
        "적용세율": applicable,
        "원천징수세액": wh_amount,
        "지방소득세": local_income_tax,
        "합계": total_tax,
        "수취인_송금액": remit,
        "근거": basis + (f" · 조세조약 제한세율 {treaty_rate*100:.0f}%" if treaty_rate else "") + note
              + (" · 순액 약정 역산(법인세법 기본통칙 98-0…2)" if net_of_tax else ""),
        "쟁점": issues,
    }
    if net_of_tax:
        gap = base - total_tax - remit                              # 0 이상(과세표준에서 버린 1원 미만 < 세액에서 버린 끝수 + 1)
        ret = {"약정_순액": amount, "과세표준": base} | ret | {"역산": 역산}
        ret["끝수_차이"] = gap
        ret["끝수_설명"] = (
            ("수취인 송금액은 약정 순액 " if payer_bears_local_tax else "수취인 송금액은 약정 순액 − 지방소득세(수취인 부담) = ") + f"{remit:,}원. "
            + (f"과세표준은 원 미만(국고금 관리법 제47조제2항), 세액은 10원 미만(같은 조 제1항, 지방소득세는 지방세기본법 제59조 준용)을 버려 과세표준 − 세액 합계({base - total_tax:,}원)가 "
               f"송금액과 {gap:,}원 다르다 — 그 {gap:,}원은 송금하지도 납부하지도 않는 끝수이고, 지급자가 실제로 내는 돈은 송금액 + 세액 합계 = {remit + total_tax:,}원"
               if gap else
               f"과세표준 − 세액 합계({base - total_tax:,}원)와 같다(끝수 없음). 지급자가 실제로 내는 돈은 송금액 + 세액 합계 = {remit + total_tax:,}원"))
        판단_목록.append(f"순액 약정: 약정 순액 {amount:,}원 → 과세표준 {base:,}원(÷ (1 − {float(den_rate)*100:g}%)). "
                     + ("지방소득세까지 지급자 부담 — 유추" if payer_bears_local_tax else "법인세(소득세)만 지급자 부담, 지방소득세는 수취인 몫에서 차감")
                     + ". 서식(export_workbook)에 넣을 때는 amount에 과세표준을 넣어 net_of_tax 없이 계산한 결과를 쓴다")
    ret["지방소득세_근거"] = NI.local_tax_basis(side, 포함)
    ret["한계"] = [NI.POINTER, NI.POINTER_EN,
                 "끝수: 원천징수세액·지방소득세는 한 번 지급분을 납부하는 금액이라 10원 미만 버림(국고금 관리법 제47조제1항, 지방세기본법 제59조 준용, 원천세과-240·법인22601-2481). 여러 건을 한꺼번에 지급하면 소득자별로 더한 뒤 버림",
                 "조약 제한세율·요건은 내장하지 않음 — treaty_rate가 없으면 국내세율로 계산하며, 제한세율 상한은 korean-tax-mcp treaty_withholding_rates·tax_treaty로 확인해 넣는다"]
    if 판단_목록:
        ret["판단"] = 판단_목록
    return ret | ({"조약_대상조세_지방소득세": {True: "포함 — 제한세율이 국세+지방소득세 합계 상한", False: "미포함 — 지방소득세 10% 별도"}.get(
        포함, f"'{residence_country}' 조약 확인 필요 — 표에 없어 미포함으로 계산. 조약의 대상조세 조문에 주민세·지방소득세가 있으면 treaty_includes_local_tax=True")}
        if treaty_rate is not None and income_kind in ("이자", "배당", "사용료") else {})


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
    # 법률 제16834호 부칙 제3조·제14조: 지급일과 관계없이 퇴직일 기준.
    **dict.fromkeys(range(2016, 2020), (3, 0)),
    **dict.fromkeys(range(2020, 2027), (3, 2)),
}
_EXEC_SERVICE_START = date(2012, 1, 1)
_EXEC_SPLIT_DATE = date(2020, 1, 1)
_EXEC_2019_END = date(2019, 12, 31)
_EXEC_2011_END = date(2011, 12, 31)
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
                pre_2013 = _service_months_ceil(hire, date(2012, 12, 31))
            else:
                # 연속 근무를 전제로 2013년 이후 근무월수를 먼저 차감한다.
                post_2012 = _service_months_ceil(date(2013, 1, 1), retire)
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


# ── 특별세액공제 ────────────────────────────────────────────────────
_KNOWN_KINDS = {
    "보장성보험", "장애인전용보장성보험",
    "의료비", "안경", "산후조리원",
    "미숙아·선천성이상아", "난임시술", "미용성형·건강증진",
    "교육비_취학전", "교육비_초중고", "교복", "체험학습",
    "교육비_대학", "대입전형료", "교육비_대학원",
    "직업훈련", "학자금상환", "직계비속학자금대출지급",
    "특수교육비", "발달재활서비스",
    "예체능학원_초등저학년",
}


# ── persons.relation 허용값 · 동의어 ────────────────────────────────────────
# 특별세액공제에서 인식하는 relation 값. 이 밖은 '문제'로 거부하고 계산하지 않는다.
ALLOWED_RELATIONS = (
    "본인", "배우자", "직계비속", "입양자", "형제자매", "직계존속",
    "위탁아동", "수급자",
)
# 문항 표현 그대로 들어오는 값을 허용값으로 매핑. 매핑에도 없는 값은 거부.
RELATION_SYNONYMS = {
    "자녀": "직계비속",
    "아들": "직계비속",
    "딸": "직계비속",
    "부모": "직계존속",
    "모친": "직계존속",
    "부친": "직계존속",
    "어머님": "직계존속",
    "아버님": "직계존속",
    "엄마": "직계존속",
    "아빠": "직계존속",
}


def _validate_relations(persons):
    """persons 목록의 relation을 검증·정규화한다.

    반환: (문제가 있으면 문제 문자열 목록, 없으면 None).
    동의어는 허용값으로 매핑하고, 매핑에도 없는 값은 거부한다."""
    problems = []
    for p in persons:
        rel = p.get("relation", "")
        if rel in ALLOWED_RELATIONS:
            continue
        canon = RELATION_SYNONYMS.get(rel)
        if canon is not None:
            p["relation"] = canon  # 동의어 → 정식값 치환
            continue
        problems.append(
            f"persons[{persons.index(p)}].relation='{rel}'은(는) 허용값이 아님 "
            f"— 허용: {', '.join(ALLOWED_RELATIONS)}"
        )
    return problems if problems else None


def _is_basic_dependent(p, 기본공제대상자_map):
    """기본공제대상자 판정 (basic_dependent 오버라이드 지원)."""
    if p.get("basic_dependent") is not None:
        return p["basic_dependent"]
    rel = p["relation"]
    if rel == "본인":
        return True
    if not p.get("income_ok", True):
        return False
    if p.get("disabled", False):
        return True
    if rel == "배우자":
        return True
    if rel in ("직계비속", "입양자"):
        return p["age"] <= 20
    if rel == "형제자매":
        return p["age"] <= 20 or p["age"] >= 60
    if rel == "직계존속":
        return p["age"] >= 60
    # 위탁아동·수급자 등: 나이 무관
    return True


def _age_at_year_start(p, year=None):
    """과세기간 개시일(1월 1일) 현재 만 나이.

    제59조의4②2호나목(2024~)·제12조3호머목2) "과세기간 개시일 현재 6세 이하" 판정용.
    age_at_year_start가 있으면 그 값, birth_date(YYYY-MM-DD)와 year가 있으면 1월 1일 기준 계산,
    둘 다 없으면 age(과세기간 종료일 현재 만 나이)를 그대로 쓴다 — 종료일 6세 이하면 개시일에도 6세 이하,
    8세 이상이면 개시일에도 7세 이상이라 결론이 같다. 종료일 7세는 개시일 6세·7세가 갈리므로
    special_tax_credit 입력 검사에서 age_at_year_start 또는 birth_date를 묻는다.
    """
    if p.get("age_at_year_start") is not None:
        return int(p["age_at_year_start"])
    bd = p.get("birth_date")
    if bd and year:
        by, bm, bdd = (int(x) for x in str(bd)[:10].split("-"))
        return year - by - (1 if (bm, bdd) > (1, 1) else 0)
    return int(p.get("age", 0))


def special_tax_credit(
    year: int,
    earner_type: str,
    total_salary: int,
    persons: list,
    expenses: list,
    wage_computed_tax: int = None,
    monthly_rent_credit: int = 0,
    donation_credit: int = 0,
    special_income_deduction: int = 0,
):
    """근로소득자 특별세액공제(보험료·의료비·교육비)와 표준세액공제 비교.

    연도별 한도·대상(소득세법 제59조의4, 시행령 제118조의5·제118조의6):
      의료비 — 일반(1호) 연 700만원. 특정(2호): 본인·종료일 65세 이상·장애인(전 연도),
        중증질환자 등(2018~), 개시일 현재 6세 이하(2024~). 미숙아·선천성이상아 20%(2022~),
        난임 20%(2017~2021)·30%(2022~). 안경·콘택트렌즈 1명당 연 50만원, 산후조리원 출산 1회 200만원(2019~).
      교육비 — 1명당 연 한도(같은 person 지출 합산): 취학전·초중고 300만원(교복 50만원·체험학습
        30만원(2017~) 포함), 대학생 900만원. 대입전형료 2023~. 부양가족 소득요건 2025년까지.
        초등 저학년(종료일 9세 미만·2학년 이하) 예체능학원·체육시설 수강료 2026~(1호마목, 300만원 한도에 합산).
    """
    problems = []

    # ── 입력 검사 ──────────────────────────────────────────────────────────
    if earner_type != "근로":
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"earner_type='{earner_type}'은(는) 지원하지 않음 — '근로'만 계산"]}

    if year < 2016 or year > 2027:      # 2027: 제59조의4는 제3항제1호라목(취학 전 아동 학원)만 개정 — engine/verified2027.py
        problems.append(f"year={year}은(는) 지원 범위(2016~2027) 밖")

    # 본인 수 검사
    본인_list = [p for p in persons if p.get("relation") == "본인"]
    if len(본인_list) == 0:
        problems.append("본인(relation='본인')이 없음")
    elif len(본인_list) > 1:
        problems.append("본인(relation='본인')이 2명 이상")

    # name 중복 검사
    names_seen = {}
    for p in persons:
        n = p.get("name", "")
        if n in names_seen:
            problems.append(f"name 중복: '{n}'")
        names_seen[n] = names_seen.get(n, 0) + 1

    # expense.person 존재 검사 + reimbursed 검증 + 모르는 kind 검사
    person_names = {p["name"] for p in persons}
    for i, e in enumerate(expenses):
        k = e.get("kind", "")
        if k not in _KNOWN_KINDS:
            problems.append(f"지출 {i+1}: kind='{k}'은(는) 지원하지 않음 — 다음 중 하나: {', '.join(sorted(_KNOWN_KINDS))}")
            continue
        pn = e.get("person", "")
        if pn not in person_names:
            problems.append(f"지출 {i+1}: person='{pn}'이(가) persons 목록에 없음")
        amt = e.get("amount", 0)
        if isinstance(amt, bool) or not isinstance(amt, int):
            problems.append(f"지출 {i+1}: amount={amt!r} — 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
            continue
        reb = e.get("reimbursed", 0)
        if isinstance(reb, bool) or not isinstance(reb, int):
            problems.append(f"지출 {i+1}: reimbursed={reb!r} — 보전받은 금액을 원 단위 정수로 넣으세요(없으면 0)")
            continue
        if reb > amt:
            problems.append(f"지출 {i+1}: reimbursed({e.get('reimbursed', 0)}) > amount({e.get('amount', 0)})")

    # 6세 이하 의료비(2024~, 제59조의4②2호나목)는 과세기간 개시일 기준 — 종료일 7세는 개시일 6세·7세가 갈림
    if not problems and vocab.rule("특별세액공제_의료비", year).get("6세이하_특정"):
        _pd = {p.get("name"): p for p in persons}
        for i, e in enumerate(expenses):
            if e.get("kind") not in ("의료비", "안경", "미숙아·선천성이상아"):
                continue
            p = _pd.get(e.get("person"), {})
            if (p.get("relation") != "본인" and p.get("age") == 7
                    and p.get("age_at_year_start") is None and not p.get("birth_date")):
                problems.append(
                    f"지출 {i+1}: person='{p.get('name')}' age=7(과세기간 종료일 현재) — 의료비 6세 이하 특정지출"
                    f"(제59조의4②2호나목, 2024~)은 과세기간 개시일 현재 나이로 판정. "
                    f"age_at_year_start(1월 1일 현재 만 나이) 또는 birth_date(YYYY-MM-DD)를 넣을 것")

    # 초등 저학년 예체능학원(2026~, 제59조의4③1호마목): 종료일 현재 9세 미만 또는 2학년 이하
    if not problems and vocab.rule("특별세액공제_교육비", year).get("초등저학년_예체능"):
        _pd = {p.get("name"): p for p in persons}
        for i, e in enumerate(expenses):
            if e.get("kind") != "예체능학원_초등저학년":
                continue
            p = _pd.get(e.get("person"), {})
            if p.get("age", 0) >= 9 and p.get("school_grade") is None:
                problems.append(
                    f"지출 {i+1}: person='{p.get('name')}' age={p.get('age')} — 예체능학원 교육비(제59조의4③1호마목)는 "
                    f"과세기간 종료일 현재 9세 미만 또는 2학년 이하 초등학생만 해당. school_grade(학년)를 넣을 것")

    # 2027.1.1. 이후 지급하는 취학 전 아동 교육비: 학원은 '예능을 교습하는 학원으로서 대통령령으로 정하는 학원'만(제59조의4③1호라목, 법률 제22151호 부칙 제22조).
    # 대통령령이 공포되기 전이라 학원 지급분은 계산하지 않는다 — 지급처(institution)를 받아 그 경우만 막는다.
    if not problems and year >= 2027:
        for i, e in enumerate(expenses):
            if e.get("kind") != "교육비_취학전" or e.get("paid_before_2027"):
                continue
            inst = e.get("institution")
            if inst not in PRESCHOOL_INSTITUTIONS:
                problems.append(f"지출 {i+1}: 교육비_취학전 — 2027.1.1. 이후 지급분은 지급처 institution({'·'.join(PRESCHOOL_INSTITUTIONS)})이 필요함"
                                "(학원은 예능 학원으로서 대통령령으로 정하는 학원만 공제 — 제59조의4제3항제1호라목 개정). "
                                "2026.12.31.까지 지급한 교육비면 paid_before_2027=true(종전 규정, 부칙 제22조)")
            elif inst == "학원":
                problems.append(f"지출 {i+1}: 교육비_취학전(학원) — 2027.1.1. 이후 지급분은 '예능을 교습하는 학원으로서 대통령령으로 정하는 학원'만 공제 대상인데 "
                                "그 대통령령이 대조일(2026-12-24) 현재 공포되지 않아 계산하지 않음. 유치원·어린이집·체육시설 지급분은 나눠 넣으면 계산")

    if problems:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": problems}

    # persons.relation 검증·정규화 (동의어 매핑, 허용값 밖은 거부)
    rel_problems = _validate_relations(persons)
    if rel_problems:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": rel_problems}

    persons_dict = {p["name"]: p for p in persons}

    # ── 기본공제대상자 판정 (보험료용) ──────────────────────────────────────
    기본공제대상자 = {}
    for p in persons:
        기본공제대상자[p["name"]] = _is_basic_dependent(p, 기본공제대상자)

    # ── 보험료 (제59조의4①) ──────────────────────────────────────────────
    일반대상 = 0
    장애인전용대상 = 0
    for e in expenses:
        k = e["kind"]
        pn = e["person"]
        if k == "보장성보험":
            if 기본공제대상자.get(pn, False):
                일반대상 += e["amount"]
        elif k == "장애인전용보장성보험":
            p = persons_dict.get(pn, {})
            if not p.get("disabled", False):
                problems.append(f"장애인전용보장성보험: person='{pn}'은(는) 장애인이 아님")
                continue
            if 기본공제대상자.get(pn, False):
                장애인전용대상 += e["amount"]
            else:
                problems.append(f"장애인전용보장성보험: person='{pn}'은(는) 기본공제대상자 아님")

    if problems:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": problems}

    voc_p = vocab.rule("특별세액공제_보험료", year)
    일반한도 = voc_p["그룹_한도"]
    장애인한도 = voc_p["그룹_한도"]
    일반대상 = min(일반대상, 일반한도)
    장애인전용대상 = min(장애인전용대상, 장애인한도)
    일반공제액 = _floor(일반대상, voc_p["일반_율"])
    장애인전용공제액 = _floor(장애인전용대상, voc_p["장애인전용_율"])
    보험료공제 = 일반공제액 + 장애인전용공제액

    # ── 의료비 (제59조의4②) ──────────────────────────────────────────────
    의료비일반 = 0       # 1호 후보 (일반 지출)
    의료비특정 = 0       # 2호 후보 (특정 지출)
    의료비미숙아 = 0     # 3호 후보 (2022~)
    의료비난임 = 0       # 4호 후보 (2022~), 3호 (2017~2021), 2호 (2016)

    voc_m = vocab.rule("특별세액공제_의료비", year)
    문턱 = total_salary * voc_m["문턱_비율"]
    일반한도_m = voc_m["일반_한도"]
    안경한도 = voc_m["안경_한도"]

    def _의료비_특정대상(p):
        """제59조의4②2호 대상자 여부.
        본인 / 과세기간 종료일 현재 65세 이상 / 장애인 / 중증질환자·희귀난치성질환자·결핵환자(2018~,
        2017.12.19 개정) / 과세기간 개시일 현재 6세 이하(2024~). 2016~2017 중증질환자는 1호 일반."""
        if p.get("relation") == "본인":
            return True
        if voc_m.get("6세이하_특정") and _age_at_year_start(p, year) <= 6:
            return True
        severe = p.get("severe_illness", False) and voc_m.get("중증_특정", False)
        return p.get("age", 0) >= 65 or p.get("disabled", False) or severe

    안경_사람별 = {}
    for e in expenses:
        k = e["kind"]
        pn = e["person"]
        amount = max(0, e["amount"] - e.get("reimbursed", 0))

        # 미숙아·선천성이상아 의료비는 2022년부터 3호(20%)로 따로 공제. 그 전에는 일반 의료비와 같이 1·2호로 분류.
        if k == "미숙아·선천성이상아" and not voc_m.get("미숙아_율", 0):
            k = "의료비"

        if k == "의료비":
            if _의료비_특정대상(persons_dict.get(pn, {})):
                의료비특정 += amount
            else:
                의료비일반 += amount

        elif k == "안경":
            # 1명당 연 50만원(영 제118조의5①4호) — 사람별로 모은 뒤 아래에서 한도 적용·분류
            안경_사람별[pn] = 안경_사람별.get(pn, 0) + amount

        elif k == "산후조리원":
            if not voc_m.get("산후조리", False):
                continue
            if not 기본공제대상자.get(pn, False):
                continue
            상한 = voc_m.get("산후조리_총급여_상한")
            if 상한 is not None and total_salary > 상한:
                continue
            의료비일반 += min(amount, voc_m["산후조리_한도"])

        elif k == "미숙아·선천성이상아":
            의료비미숙아 += amount

        elif k == "난임시술":
            의료비난임 += amount

        elif k == "미용성형·건강증진":
            pass  # 공제 제외

    # 안경·콘택트렌즈: 기본공제대상자(나이·소득 무관) 1명당 연 50만원 한도 후, 사람에 따라 1호·2호 분류
    의료비_한도판단 = []
    for pn, 합 in 안경_사람별.items():
        인정 = min(합, 안경한도)
        if 합 > 안경한도:
            의료비_한도판단.append({"항목": "안경", "결론": (
                f"'{pn}' 안경·콘택트렌즈 합계 {합:,}원 → 1명당 연 {안경한도:,}원 한도로 {인정:,}원 인정"
                "(같은 person의 지출을 합산)"), "근거": "소득세법 시행령 제118조의5①4호"})
        if _의료비_특정대상(persons_dict.get(pn, {})):
            의료비특정 += 인정
        else:
            의료비일반 += 인정

    # 미달액 순서로 1호→2호→3호→4호 공제대상 계산
    미달액 = max(0, 문턱 - 의료비일반)
    h1_target = min(max(0, 의료비일반 - 문턱), 일반한도_m)

    h2_target = max(0, 의료비특정 - 미달액)
    미달액 = max(0, 미달액 - 의료비특정)

    h3_target = max(0, 의료비미숙아 - 미달액)
    미달액 = max(0, 미달액 - 의료비미숙아)

    h4_target = max(0, 의료비난임 - 미달액)

    미숙아율 = voc_m.get("미숙아_율", 0)
    난임율 = voc_m.get("난임_율", 0)
    의료비공제 = _floor((_x(h1_target) + h2_target) * _x(0.15) +
                       _x(h3_target) * _x(미숙아율) + _x(h4_target) * _x(난임율))

    # ── 교육비 (제59조의4③) ──────────────────────────────────────────────
    교육비대상합계 = 0
    사람별 = []
    교육비_한도판단 = []
    voc_e = vocab.rule("특별세액공제_교육비", year)
    체험할아이면 = voc_e.get("체험학습", False)
    학자금상환이면 = voc_e.get("학자금상환", False)
    대입전형료이면 = voc_e.get("대입전형료", False)
    초등저학년예체능이면 = voc_e.get("초등저학년_예체능", False)  # 2026~ 1호마목
    부양가족소득요건 = voc_e.get("부양가족_소득요건", True)  # 2026~ false

    취학전초중고한도 = voc_e["취학전초중고_한도"]
    대학한도 = voc_e["대학_한도"]

    for p in persons:
        name = p["name"]
        rel = p["relation"]
        age = p["age"]
        disabled = p.get("disabled", False)
        income_ok = p.get("income_ok", True)

        person_total = 0
        취학전초중고합 = 0  # 취학전+초중고 (교복·체험학습은 따로 모아 1명당 한도 적용 후 300만원 한도에 합산)
        교복합 = 0
        체험합 = 0
        대학합 = 0
        for e in expenses:
            if e["person"] != name:
                continue
            kind = e["kind"]
            amount = max(0, e["amount"] - e.get("reimbursed", 0) - e.get("tax_exempt_subsidy", 0))

            # 본인 외 제외 항목
            if kind in ("교육비_대학원", "직업훈련"):
                if rel == "본인":
                    person_total += amount
                continue
            if kind == "학자금상환":
                if 학자금상환이면 and rel == "본인":
                    person_total += amount
                continue
            if kind == "직계비속학자금대출지급":
                continue  # 2017~ 공제 제외
            if kind == "특수교육비":
                if disabled:
                    person_total += amount
                continue
            if kind == "발달재활서비스":
                if disabled and age < 18:
                    person_total += amount
                continue
            if rel == "직계존속" and kind not in ("특수교육비", "발달재활서비스"):
                continue

            # 부양가족 소득 요건 (2026~ 폐지)
            if rel != "본인" and rel in ("배우자", "직계비속", "입양자", "위탁아동", "형제자매"):
                if 부양가족소득요건 and not income_ok:
                    continue

            _교육종류 = ("교육비_취학전", "교육비_초중고", "교복", "체험학습",
                         "교육비_대학", "대입전형료", "특수교육비", "발달재활서비스")
            if rel == "본인":
                if kind in _교육종류:
                    person_total += amount
            elif rel in ("배우자", "직계비속", "입양자", "위탁아동", "형제자매"):
                # 한도는 모두 학생 1명당 연 금액 — 항목별이 아니라 사람별로 합산한 뒤 적용
                if kind == "교복":
                    교복합 += amount
                elif kind == "체험학습":
                    if 체험할아이면:
                        체험합 += amount
                elif kind in ("교육비_취학전", "교육비_초중고"):
                    취학전초중고합 += amount
                elif kind == "예체능학원_초등저학년":
                    if 초등저학년예체능이면 and (age < 9 or (p.get("school_grade") is not None
                                                            and int(p["school_grade"]) <= 2)):
                        취학전초중고합 += amount
                elif kind in ("교육비_대학", "대입전형료"):
                    if kind == "대입전형료" and not 대입전형료이면:
                        continue
                    대학합 += amount

        if rel != "본인":
            # 교복 1명당 연 50만원(영 제118조의6①4호), 체험학습 1명당 연 30만원(같은 항 6호, 2017~)
            교복인정 = min(교복합, voc_e["교복_한도"])
            체험인정 = min(체험합, voc_e["체험학습_한도"])
            # 취학전·초중고(교복·체험학습 포함) 1명당 연 300만원, 대학생 1명당 연 900만원(법 제59조의4③1호 단서)
            초중고인정 = min(취학전초중고합 + 교복인정 + 체험인정, 취학전초중고한도)
            대학인정 = min(대학합, 대학한도)
            person_total += 초중고인정 + 대학인정
            for _항목, _합, _인정, _한도 in (("교복", 교복합, 교복인정, voc_e["교복_한도"]),
                                             ("체험학습", 체험합, 체험인정, voc_e["체험학습_한도"]),
                                             ("교육비_대학", 대학합, 대학인정, 대학한도)):
                if _합 > _한도:
                    교육비_한도판단.append({"항목": _항목, "결론": (
                        f"'{name}' {_항목} 합계 {_합:,}원 → 1명당 연 {_한도:,}원 한도로 {_인정:,}원 인정"
                        "(같은 person의 지출을 합산. person이 같으면 같은 사람으로 봄)"),
                        "근거": "소득세법 제59조의4③1호 단서, 시행령 제118조의6①4·6호"})

        사람별.append({"name": name, "대상액": person_total, "한도": None, "공제대상": person_total})
        교육비대상합계 += person_total

    교육비공제 = _floor(교육비대상합계, voc_e["율"])

    # ── 합계 · 한도 · 표준세액공제 비교 ──────────────────────────────────
    특별합계 = 보험료공제 + 의료비공제 + 교육비공제

    한도초과액 = 0
    한도반영 = 특별합계
    if wage_computed_tax is not None:
        한도초과액 = max(0, 특별합계 + monthly_rent_credit - wage_computed_tax)
        한도반영 = max(0, 특별합계 - 한도초과액)

    항목별합계 = 한도반영 + donation_credit + monthly_rent_credit
    표준세액공제 = 130000
    표준적용가능 = special_income_deduction == 0
    if 표준적용가능:
        선택 = "항목별" if 항목별합계 >= 표준세액공제 else "표준세액공제"
    else:
        선택 = "항목별"

    적용세액공제 = 항목별합계 if 선택 == "항목별" else 표준세액공제

    # ── 판단_목록 ──────────────────────────────────────────────────────────
    판단 = list(교육비_한도판단) + list(의료비_한도판단)
    for e in expenses:
        k = e["kind"]
        pn = e["person"]
        p = persons_dict.get(pn, {})
        rel = p.get("relation")
        age = p.get("age", 0)
        disabled = p.get("disabled", False)

        if k == "보장성보험":
            if not 기본공제대상자.get(pn, False):
                판단.append({"항목": k, "결론": "기본공제대상자 아님 — 보험료 공제 제외",
                             "근거": "소득세법 제50조①"})
        elif k == "장애인전용보장성보험":
            if not p.get("disabled", False):
                판단.append({"항목": k, "결론": "장애인이 아닌 사람의 장애인전용보장성보험 — 오류 처리됨",
                             "근거": "소득세법 제59조의4①1호"})
            elif not 기본공제대상자.get(pn, False):
                판단.append({"항목": k, "결론": "기본공제대상자 아님 — 보험료 공제 제외",
                             "근거": "소득세법 제50조①"})
        elif k == "산후조리원":
            if not voc_m.get("산후조리", False):
                판단.append({"항목": k, "결론": f"{year}년 산후조리원 공제 대상 아님",
                             "근거": "소득세법 시행령 제118조의5①7호"})
            elif voc_m.get("산후조리_총급여_상한") is not None and total_salary > voc_m["산후조리_총급여_상한"]:
                판단.append({"항목": k, "결론": f"총급여 {total_salary:,}원이 상한 {voc_m['산후조리_총급여_상한']:,}원 초과 — 산후조리원 공제 제외",
                             "근거": "소득세법 시행령 제118조의5①7호, 부칙"})
        elif k == "체험학습":
            if not 체험할아이면:
                판단.append({"항목": k, "결론": f"{year}년 체험학습 공제 대상 아님",
                             "근거": "소득세법 시행령 제118조의6①6호"})
        elif k == "학자금상환":
            if not 학자금상환이면:
                판단.append({"항목": k, "결론": f"{year}년 학자금상환 공제 대상 아님",
                             "근거": "소득세법 제59조의4③2호라목"})
        elif k == "대입전형료":
            if not 대입전형료이면:
                판단.append({"항목": k, "결론": f"{year}년 대입전형료 공제 대상 아님",
                             "근거": "소득세법 제59조의4③1호가목, 시행령 제118조의6①7호"})
        elif k == "예체능학원_초등저학년":
            if not 초등저학년예체능이면:
                판단.append({"항목": k, "결론": f"{year}년 초등학생 예체능학원·체육시설 수강료 공제 대상 아님(2026~)",
                             "근거": "소득세법 제59조의4③1호마목"})
            elif rel not in ("배우자", "직계비속", "입양자", "위탁아동", "형제자매"):
                판단.append({"항목": k, "결론": "직계비속등(1호) 대상 항목 — 공제 제외",
                             "근거": "소득세법 제59조의4③1호마목"})
            elif not (age < 9 or (p.get("school_grade") is not None and int(p["school_grade"]) <= 2)):
                판단.append({"항목": k, "결론": f"'{pn}' 종료일 현재 9세 이상·3학년 이상 — 공제 제외",
                             "근거": "소득세법 제59조의4③1호마목"})
            else:
                판단.append({"항목": k, "결론": (
                    "예능학원(학원법 시행령 별표 2 예능분야)·체육시설의 월 단위·주 1회 이상 교습과정 수강료만 해당. "
                    "취학전·초중고 1명당 연 300만원 한도에 합산"),
                    "근거": "소득세법 제59조의4③1호마목, 시행령 제118조의6⑩"})
        elif k == "직계비속학자금대출지급":
            판단.append({"항목": k, "결론": "직계비속등이 학자금 대출로 낸 교육비 — 공제 제외(2017~)",
                         "근거": "소득세법 제59조의4③1호 단서"})
        elif k == "미용성형·건강증진":
            판단.append({"항목": k, "결론": "미용·성형·건강증진 의료비 — 공제 제외",
                         "근거": "소득세법 시행령 제118조의5②"})
        elif k == "의료비":
            # 의료비는 소득·나이 무관 공제대상(제59조의4② 괄호)
            if (p.get("severe_illness") and not voc_m.get("중증_특정", False) and p.get("relation") != "본인"
                    and not (age >= 65 or disabled)):
                판단.append({"항목": k, "결론": f"{year}년은 중증질환자 등 의료비가 특정의료비(2호)가 아님 — 2018년부터(2017.12.19 개정). 일반 의료비(1호, 연 700만원 한도)로 계산",
                             "근거": "소득세법 제59조의4②1호(2017.12.19 개정 전)"})
            if voc_m.get("6세이하_특정") and p.get("relation") != "본인" and _age_at_year_start(p, year) <= 6 \
                    and not (p.get("age", 0) >= 65 or p.get("disabled") or p.get("severe_illness")):
                판단.append({"항목": k, "결론": f"'{pn}' 과세기간 개시일 현재 {_age_at_year_start(p, year)}세(6세 이하) — 특정의료비(2호, 한도 없음)",
                             "근거": "소득세법 제59조의4②2호나목(2024~)"})
        elif k == "미숙아·선천성이상아":
            if not voc_m.get("미숙아_율", 0):
                판단.append({"항목": k, "결론": f"{year}년은 미숙아·선천성이상아 의료비 별도 공제율(20%) 전 — 일반·특정 의료비(15%)로 분류",
                             "근거": "소득세법 제59조의4②3호(2022~)"})
        elif k == "교육비_대학원":
            if rel != "본인":
                판단.append({"항목": k, "결론": "본인 외 대학원 교육비 — 공제 제외",
                             "근거": "소득세법 제59조의4③1호 단서·2호나목"})
        elif k == "직업훈련":
            if rel != "본인":
                판단.append({"항목": k, "결론": "본인 외 직업훈련 교육비 — 공제 제외",
                             "근거": "소득세법 제59조의4③2호다목"})
        elif k == "발달재활서비스":
            if disabled and age >= 18:
                판단.append({"항목": k, "결론": "발달재활서비스: 종료일 현재 18세 이상 — 공제 제외",
                             "근거": "소득세법 제59조의4③3호나목"})
        elif k == "특수교육비":
            if not disabled:
                판단.append({"항목": k, "결론": "장애인이 아닌 사람의 특수교육비 — 공제 제외",
                             "근거": "소득세법 제59조의4③3호가·다목"})
        elif k in ("교육비_취학전", "교육비_초중고", "교육비_대학", "교육비_대학원", "교복", "체험학습", "대입전형료"):
            # company subsidy 판단
            employer_subsidy = e.get("employer_subsidy", 0)
            tax_exempt_subsidy = e.get("tax_exempt_subsidy", 0)
            if employer_subsidy > 0:
                판단.append({"항목": k, "결론": f"회사 지급 학자금 {employer_subsidy:,}원은 근로소득으로 과세되므로 교육비에서 차감하지 않음(시행령 제118조의6②은 소득세·증여세 비과세 학자금·장학금만 제외)",
                             "근거": "소득세법 시행령 제118조의6②"})
            if tax_exempt_subsidy > 0:
                판단.append({"항목": k, "결론": f"비과세 학자금·장학금 {tax_exempt_subsidy:,}원 차감",
                             "근거": "소득세법 시행령 제118조의6②"})

    # 교육비 지출이 하나라도 있으면 employer_subsidy 입력 여부와 무관하게 규칙을 항상 표기
    _교육비_종류 = ("교육비_취학전", "교육비_초중고", "교육비_대학", "교육비_대학원",
                   "교복", "체험학습", "대입전형료", "특수교육비", "발달재활서비스")
    if any(e.get("kind") in _교육비_종류 for e in expenses) and 교육비대상합계 > 0:
        판단.append({"항목": "교육비(일반)", "결론": (
            "회사·학교 등에서 받은 학자금·보조금: 근로소득으로 과세된 것은 교육비에서 차감하지 않음, "
            "소득세·증여세 비과세인 장학금·학자금만 차감(시행령 제118조의6②). "
            "차감 전 금액을 amount에 넣고 보조금은 employer_subsidy/tax_exempt_subsidy에 넣을 것"
        ), "근거": "소득세법 시행령 제118조의6②"})

    return {
        "결과": {
            "보험료_세액공제": 보험료공제,
            "의료비_세액공제": 의료비공제,
            "교육비_세액공제": 교육비공제,
            "특별세액공제_합계": 특별합계,
            "한도초과액": 한도초과액,
            "특별세액공제_한도반영": 한도반영,
            "표준세액공제": 표준세액공제,
            "항목별_합계": 항목별합계,
            "표준세액공제_적용가능": 표준적용가능,
            "선택": 선택,
            "적용_세액공제": 적용세액공제,
        },
        "계산": {
            "보험료": {
                "일반_대상액": 일반대상,
                "장애인전용_대상액": 장애인전용대상,
                "일반_공제액": 일반공제액,
                "장애인전용_공제액": 장애인전용공제액,
            },
            "의료비": {
                "문턱": 문턱,
                "일반": 의료비일반,
                "특정": 의료비특정,
                "미숙아": 의료비미숙아,
                "난임": 의료비난임,
                "1호_공제대상": h1_target,
                "2호_공제대상": h2_target,
                "3호_공제대상": h3_target,
                "4호_공제대상": h4_target,
                "공제율": {"1호": 0.15, "2호": 0.15,
                           "3호": 미숙아율 if 미숙아율 else None,
                           "4호": 난임율 if 난임율 else None},
            },
            "교육비": {"사람별": 사람별, "공제대상_합계": 교육비대상합계},
            "기본공제대상자": 기본공제대상자,
        },
        "판단": 판단,
        "근거": "소득세법 제59조의4①②③⑨, 제61조①, 시행령 제118조의4·제118조의5·제118조의6·제119조의3",
    }


# ── 종합소득 인적공제(소득세법 제50조·제51조·제53조, 영 제106조) ────────────────────


# 배우자·부양가족 기본공제 소득 요건(소득세법 제50조①2호·3호): (소득금액 합계액 한도, 근로소득만 있을 때 총급여액 한도)
#   2026 귀속까지 100만원·500만원, 2027.1.1. 이후 과세기간부터 300만원·750만원
#   (법률 제22151호, 2026.12.22. 공포. 부칙 제20조: 시행 전의 과세기간에 대한 기본공제는 종전 규정)
DEPENDENT_INCOME_LIMITS_FROM_2027 = (3_000_000, 7_500_000)


def dependent_income_limits(year):
    return DEPENDENT_INCOME_LIMITS_FROM_2027 if year >= 2027 else (1_000_000, 5_000_000)


def personal_deduction(year, taxpayer, persons):
    """종합소득 인적공제(기본공제·추가공제). 소득세법 제50조·제51조·제53조.

    입력:
      year: 귀속연도(2016~2027). 2027 귀속부터 배우자·부양가족 소득 요건이 소득금액 300만원(근로소득만 있으면 총급여 750만원) 이하
        (제50조①2호·3호, 법률 제22151호 부칙 제20조 — 시행 전 과세기간은 종전 100만원·500만원)
      taxpayer: {sex, birth_year, has_spouse, household_head(False), comprehensive_income, disabled(False)}
      persons: [{name, relation, birth_year, income(0), wage_only_gross(없으면 생략), disabled(False), cohabiting(True),
                 income_items([{kind, amount}])}] — income_items가 있으면 income/wage_only_gross 대신 사용.
        relation: 배우자|직계존속|직계비속|입양자|형제자매|수급자|위탁아동 (동의어: 아들·딸·자녀→직계비속, 부친·모친·부모→직계존속 등)
    결과: {"기본공제", "추가공제", "공제 전 합계", "인적공제", "사람별": [{name, 기본공제(bool), 사유(str|null), 추가공제:[{항목, 금액}], 소득처리내역(선택)}]}
    """
    if year < 2016 or year > 2027:
        return {"error": f"입력 확인 필요 — 계산하지 않음", "문제": [f"year={year}은(는) 지원 범위(2016~2027) 밖"]}
    소득한도, 총급여한도 = dependent_income_limits(year)

    # main의 RELATION_SYNONYMS로 정규화 후 허용값 검사
    for i, p in enumerate(persons):
        rel = p.get("relation", "")
        if rel in RELATION_SYNONYMS:
            p["relation"] = RELATION_SYNONYMS[rel]  # 동의어 → 정식값 치환
            rel = p["relation"]
        if rel not in ALLOWED_RELATIONS or rel == "본인":
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"persons '{p.get('name', '?')}': relation '{rel}' 허용값 아님 — 허용: {', '.join(a for a in ALLOWED_RELATIONS if a != '본인')}"]}

    # birth_year 누락 검증 — KeyError 대신 명확한 오류 문장
    if "birth_year" not in taxpayer:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"taxpayer: birth_year 필요 — 기본공제 본인 나이 계산용"]}
    for i, p in enumerate(persons):
        if "birth_year" not in p:
            rel = p.get("relation", "?")
            name = p.get("name", "")
            label = f"persons[{i}]" + (f" ({name})" if name else "") + f" ({rel}): birth_year 필요"
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [label]}

    # income_items 처리: rules 로드
    rules = _load_income_rules()

    # 사람별 소득 처리 — 입력 dict를 복사해 내부 값(_effective_income 등)을 덧붙이지 않음
    persons_copy = [dict(p) for p in persons]
    for p in persons_copy:
        income_items = p.get("income_items")
        # income_items 없이 income 또는 wage_only_gross만 오면 오류 (옛 금액 입력 거절)
        if income_items is None:
            if "income" in p or p.get("wage_only_gross") is not None:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"{p['name']}: 부양가족 소득은 income_items로 종류별로 넣어 주세요. "
                                 f"예: [{{\"kind\": \"이자\", \"amount\": 10000000}}] "
                                 f"근로소득만 있으면 {{\"kind\": \"근로_총급여\", ...}}"]}
            p["_effective_income"] = 0
            p["_wage_only_gross"] = None
            p["_income_processing"] = None
        else:
            if "income" in p or p.get("wage_only_gross") is not None:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"{p['name']}: income과 income_items를 함께 입력할 수 없음 — 둘 중 하나만 사용"]}
            try:
                result = _process_income_items(year, income_items, rules)
            except ValueError as e:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [str(e)]}
            p["_effective_income"] = result["income"]
            p["_wage_only_gross"] = result["wage_only_gross"]
            p["_income_processing"] = result["processing"]

    # 본인
    본인_name = "본인"

    def age(p):
        return year - p["birth_year"]

    def income_ok(p):
        """소득 요건: _effective_income ≤ 소득한도(2026까지 100만, 2027부터 300만). _wage_only_gross가 있으면 추가로 ≤ 총급여한도(500만 / 750만) 필요.
        (근로소득만 있는 경우 총급여가 한도 이하면 소득금액과 관계없이 요건 충족,
        총급여가 한도를 넘으면 소득금액이 한도 이하라도 소득 요건 불충족 — 종전 판정 그대로)"""
        inc = p.get("_effective_income", 0)
        wog = p.get("_wage_only_gross")
        if inc <= 소득한도:
            # income 요건 충족. wage_only_gross가 있으면 추가 확인
            if wog is not None:
                return wog <= 총급여한도
            return True
        if wog is not None and wog <= 총급여한도:
            return True
        return False

    def age_ok(rel, a, disabled):
        """나이 요건 충족 여부. disabled면 나이 요건 면제."""
        if disabled:
            return True
        if rel == "배우자" or rel == "수급자" or rel == "위탁아동":
            return True  # 나이 요건 없음
        if rel == "직계존속":
            return a >= 60
        if rel in ("직계비속", "입양자"):
            return a <= 20
        if rel == "형제자매":
            return a <= 20 or a >= 60
        return False

    def cohabiting_ok(rel, p):
        """동거 요건: 형제자매·수급자는 cohabiting=True 필요.
        직계존속은 별거해도 인정(제53조③). 그 외 동거 요건 없음."""
        if rel in ("형제자매", "수급자"):
            return bool(p.get("cohabiting", True))
        return True  # 나머지 관계는 동거 요건 없음

    # 기본공제 대상자 판정
    기본공제대상자 = {}  # name → bool
    사람별_detail = []  # 출력 순서: 본인(맨 앞) + persons 순서

    # 본인: 항상 기본공제 대상
    기본공제대상자[본인_name] = True
    사람별_detail.append({
        "name": 본인_name,
        "기본공제": True,
        "사유": None,
        "추가공제": [],
        "_is_self": True,
        "_relation": None,
        "_p": {"birth_year": taxpayer["birth_year"], "disabled": taxpayer.get("disabled", False),
               "income": 0, "wage_only_gross": None},
    })

    for p in persons_copy:
        rel = p["relation"]
        a = age(p)
        ok_income = income_ok(p)
        ok_age = age_ok(rel, a, p.get("disabled", False))
        ok_cohab = cohabiting_ok(rel, p)

        name = p["name"]
        if ok_income and ok_age and ok_cohab:
            기본공제대상자[name] = True
            사유 = None
        else:
            기본공제대상자[name] = False
            # 사유 구성
            사유_parts = []
            if not ok_income:
                inc = p.get("_effective_income", 0)
                wog = p.get("_wage_only_gross")
                if wog is not None:
                    if inc > 소득한도:
                        사유_parts.append(f"소득금액 {소득한도 // 10_000:,}만원 초과")
                    사유_parts.append(f"총급여 {wog:,}원 > {총급여한도 // 10_000:,}만원")
                else:
                    사유_parts.append(f"소득금액 {소득한도 // 10_000:,}만원 초과")
            if not ok_age and not p.get("disabled", False):
                if rel == "직계존속":
                    사유_parts.append(f"직계존속 {a}세(60세 미만)")
                elif rel in ("직계비속", "입양자"):
                    사유_parts.append(f"{rel} {a}세(20세 초과)")
                elif rel == "형제자매":
                    사유_parts.append(f"형제자매 {a}세(20세 초과 & 60세 미만)")
            if not ok_cohab:
                if rel == "형제자매":
                    사유_parts.append("형제자매 동거 아님")
                elif rel == "수급자":
                    사유_parts.append("수급자 동거 아님")
            사유 = ", ".join(사유_parts) if 사유_parts else None

        사람별_detail.append({
            "name": name,
            "기본공제": 기본공제대상자[name],
            "사유": 사유,
            "추가공제": [],
            "_is_self": False,
            "_relation": rel,
            "_p": p,
        })

    # --- 추가공제 ---
    # 경로우대 100만: 기본공제대상자 & 70세 이상
    # 장애인 200만: 기본공제대상자 & disabled (본인도 가능)
    # 부녀자 50만: 본인 여성 & 종합소득 ≤ 3천만 & (has_spouse 또는 (배우자 없음 + household_head + 기본공제대상 부양가족 1명 이상(배우자 제외)))
    # 한부모 100만: 배우자 없음 & 기본공제대상 직계비속/입양자 1명 이상. 부녀자와 중복 시 한부모만.

    경로우대_대상 = set()
    장애인_대상 = set()
    부녀자_대상 = False
    한부모_대상 = False

    # 경로우대·장애인은 모든 기본공제대상자 대상 (본인 포함)
    for entry in 사람별_detail:
        name = entry["name"]
        if not 기본공제대상자.get(name, False):
            continue
        p = entry["_p"]
        a = age(p) if not entry["_is_self"] else (year - taxpayer["birth_year"])
        disabled = p.get("disabled", False) if not entry["_is_self"] else taxpayer.get("disabled", False)
        if a >= 70:
            경로우대_대상.add(name)
        if disabled:
            장애인_대상.add(name)

    # 부녀자 요건
    spend = taxpayer.get("comprehensive_income", 0)
    sex = taxpayer.get("sex", "남")
    has_spouse = taxpayer.get("has_spouse", False)
    hh = bool(taxpayer.get("household_head", False))

    if sex == "여" and spend <= 30_000_000:
        if has_spouse:
            부녀자_대상 = True
        elif not has_spouse and hh:
            # 배우자 없는 기본공제대상 부양가족(배우자 제외) 1명 이상
            fam_deps = [e for e in 사람별_detail
                        if not e["_is_self"] and e["_relation"] != "배우자" and 기본공제대상자.get(e["name"], False)]
            if len(fam_deps) >= 1:
                부녀자_대상 = True

    # 한부모 요건: 배우자 없음 & 기본공제대상 직계비속/입양자 1명 이상
    if not has_spouse:
        child_deps = [e for e in 사람별_detail
                      if not e["_is_self"] and e["_relation"] in ("직계비속", "입양자") and 기본공제대상자.get(e["name"], False)]
        if len(child_deps) >= 1:
            한부모_대상 = True

    # 사람별 추가공제 구성
    for entry in 사람별_detail:
        name = entry["name"]
        if not 기본공제대상자.get(name, False):
            continue
        extra = []
        if name in 경로우대_대상:
            extra.append({"항목": "경로우대", "금액": 1_000_000})
        if name in 장애인_대상:
            extra.append({"항목": "장애인", "금액": 2_000_000})
        if entry["_is_self"] and 부녀자_대상 and not 한부모_대상:
            extra.append({"항목": "부녀자", "금액": 500_000})
        if entry["_is_self"] and 한부모_대상:
            extra.append({"항목": "한부모", "금액": 1_000_000})
        entry["추가공제"] = extra

    기본공제_금액 = sum(1_500_000 for e in 사람별_detail if 기본공제대상자.get(e["name"], False))
    추가공제_금액 = sum(e["금액"] for entry in 사람별_detail for e in entry["추가공제"])

    공제전합계 = 기본공제_금액 + 추가공제_금액
    인적공제 = min(공제전합계, spend)  # 제51조④: comprehensive_income 초과분 없음

    # 사람별 출력: 본인 맨 앞, 추가공제 항목 정리, 소득처리내역 포함
    결과_사람별 = []
    for entry in 사람별_detail:
        name = entry["name"]
        추가목록 = [{"항목": e["항목"], "금액": e["금액"]} for e in entry["추가공제"]]
        사람별항목 = {
            "name": name,
            "기본공제": 기본공제대상자.get(name, False),
            "사유": entry["사유"],
            "추가공제": 추가목록,
        }
        # 소득처리내역(income_items 사용 시)
        p = entry.get("_p", {})
        if p.get("_income_processing") is not None:
            사람별항목["소득처리내역"] = p["_income_processing"]
        결과_사람별.append(사람별항목)

    return {
        "결과": {
            "기본공제": 기본공제_금액,
            "추가공제": 추가공제_금액,
            "공제 전 합계": 공제전합계,
            "인적공제": 인적공제,
            "사람별": 결과_사람별,
        },
        "근거": "소득세법 제50조·제51조·제53조",
    }


# ── 연금소득금액(소득세법 제20조의3·제14조③9호·제47조의2·제64조의4) ────────────────────


# 연금소득금액 2027 귀속: 제20조의3·제14조제3항제9호·제47조의2·제64조의4·제40조와 시행령 제40조가 2027.1.1. 시행본에서 그대로
# (법률 제22151호 대조, 대조일 2026-12-24 — 제14조제3항은 제8호가목만 바뀜). 그래서 이 함수만 2027을 받는다.
PENSION_YEAR_MAX = 2027


def pension_income(year, public_pension=0, private_pension=0,
                   retirement_source_pension=0, medical_withdrawal=0,
                   private_choice="분리", public_pension_detail=None):
    """연금소득금액 계산. 소득세법 제20조의3·제14조③9호·제47조의2·제64조의4·제40조.

    입력:
      year: 귀속연도(2016~2027)
      public_pension: 공적연금 과세분(2002년 이후 기여분 기준 금액). public_pension_detail 사용 시 0이어야 함.
      private_pension: 연금계좌 연금수령분 중 퇴직소득 재원·의료목적 인출 외
      retirement_source_pension: 퇴직소득 재원 연금수령 (항상 분리과세)
      medical_withdrawal: 의료목적·부득이한 사유 인출 (항상 분리과세)
      private_choice: "분리"|"종합" (기본 "분리")
      public_pension_detail: {수령액, 환산소득_2002이후, 환산소득_전체, 과세제외기여금?(기본 0)}.
        공적연금 과세분 = max(0, int(수령액 × 환산소득_2002이후 ÷ 환산소득_전체) − 과세제외기여금) (소득세법 시행령 제40조①, 국민연금 기준).
    결과: {"총연금액", "분리과세연금소득", "연금소득공제", "연금소득금액", 안내(선택), 근거}
    """
    if year < 2016 or year > PENSION_YEAR_MAX:
        return {"error": f"입력 확인 필요 — 계산하지 않음", "문제": [f"year={year}은(는) 지원 범위(2016~{PENSION_YEAR_MAX}) 밖"]}

    # public_pension_detail 처리
    if public_pension_detail is not None:
        if public_pension != 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["public_pension과 public_pension_detail을 함께 입력할 수 없음 — 둘 중 하나만 사용"]}
        수령액 = int(public_pension_detail["수령액"])
        환산소득_2002이후 = int(public_pension_detail["환산소득_2002이후"])
        환산소득_전체 = int(public_pension_detail["환산소득_전체"])
        과세제외기여금 = int(public_pension_detail.get("과세제외기여금", 0))
        if 환산소득_전체 <= 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["환산소득_전체 ≤ 0 불가능"]}
        if 환산소득_2002이후 > 환산소득_전체:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["환산소득_2002이후 > 환산소득_전체 불가능"]}
        # 공적연금 과세분 = max(0, int(수령액 × 환산소득_2002이후 ÷ 환산소득_전체) − 과세제외기여금) (소득세법 시행령 제40조①)
        public_pension = max(0, int(수령액 * 환산소득_2002이후 / 환산소득_전체) - 과세제외기여금)

    # 분리과세 기준: 2023년 이하 12,000,000, 2024년 이상 15,000,000
    separate_threshold = 12_000_000 if year <= 2023 else 15_000_000

    # 항상 분리과세연금소득: retirement_source_pension, medical_withdrawal
    always_separate = retirement_source_pension + medical_withdrawal

    # private_pension 처리
    included_private = 0
    private_separate = 0
    if private_pension > 0:
        if private_pension <= separate_threshold and private_choice == "분리":
            private_separate = private_pension
        else:
            included_private = private_pension

    # 총연금액 = public_pension + 포함된 private_pension
    총연금액 = public_pension + included_private

    # 분리과세연금소득 = 항상 분리 + 선택된 분리 private
    분리과세연금소득 = always_separate + private_separate

    # 연금소득공제(제47조의2)
    연금소득공제 = _pension_deduction(총연금액)

    연금소득금액 = 총연금액 - 연금소득공제

    # 안내: year ≥ 2023이고 총연금액에 private_pension이 포함되면
    안내 = None
    if year >= 2023 and included_private > 0:
        안내 = f"사적연금 {included_private:,}원은 종합과세 대신 15% 분리 세액계산 선택 가능(제64조의4)"

    return {
        "결과": {
            "총연금액": 총연금액,
            "분리과세연금소득": 분리과세연금소득,
            "연금소득공제": 연금소득공제,
            "연금소득금액": 연금소득금액,
        },
        "안내": 안내,
        "근거": "소득세법 제20조의3·제14조③9호·제47조의2·제64조의4",
    }


def _pension_deduction(total_pension):
    """연금소득공제(제47조의2): 350만 이하 전액 / 700만 이하 350만+(초과분×40%) /
    1,400만 이하 490만+(초과분×20%) / 초과 630만+(초과분×10%), 최대 9,000,000,
    총연금액을 넘지 않음."""
    if total_pension <= 0:
        return 0
    if total_pension <= 3_500_000:
        ded = total_pension
    elif total_pension <= 7_000_000:
        ded = 3_500_000 + _floor(total_pension - 3_500_000, 0.40)
    elif total_pension <= 14_000_000:
        ded = 4_900_000 + _floor(total_pension - 7_000_000, 0.20)
    else:
        ded = 6_300_000 + _floor(total_pension - 14_000_000, 0.10)
    ded = int(ded)
    return min(ded, 9_000_000, total_pension)



# ── 자녀세액공제(소득세법 제59조의2) 귀속연도표 2016~2026 ────────────────────────
# 각 기간은 law_article(as_of 그해 12/31) 본문과 article_addenda 부칙으로 대조했다.
#  · 2016: ①1명 15만·2명 30만·3명 이상 30만+2명 초과 1명당 30만, ②6세 이하 2명 이상 1명 초과 1명당 15만,
#          ③출생·입양 1명당 30만 (2015.5.13 개정, 부칙 제2조 "2014년 과세기간에 발생한 소득분부터").
#  · 2017: ③을 첫째 30만·둘째 50만·셋째 이상 70만으로 (2016.12.20 개정, 부칙 제1조 2017.1.1 시행·
#          제2조① 시행 이후 발생 소득분부터, 제13조 시행 전 출산·입양분은 종전 규정).
#  · 2018: ② 6세 이하 추가공제 삭제 (2017.12.19 개정, 부칙 제1조 2018.1.1 시행·제2조① 시행 이후 발생 소득분부터).
#  · 2019: ① 7세 이상(7세 미만 취학아동 포함)으로 한정 (2017.12.19 부칙 제1조 단서 3호 "제59조의2제1항 … 2019년 1월 1일",
#          2018.12.31 개정으로 취학아동 문구 추가, 부칙 제1조 2019.1.1 시행·제2조① 시행 이후 발생 소득분부터).
#  · 2020: 취학아동 문구 삭제 — 7세 이상 (2019.12.31 개정, 부칙 제1조 2020.1.1 시행·제2조① 시행 이후 발생 소득분부터).
#  · 2023: 8세 이상 (2022.12.31 개정, 부칙 제16조 "이 법 시행 전에 개시한 과세기간 … 연령기준은 종전의 규정").
#  · 2024: 손자녀 포함, 2명 35만·3명 이상 35만+1명당 30만 (2023.12.31 개정, 부칙 제3조① 손자녀(각 호 외의 부분)는
#          "이 법 시행 이후 종합소득과세표준을 신고하거나 소득세를 결정하거나 연말정산하는 경우부터",
#          제3조② 금액(제2호·제3호)은 "이 법 시행일이 속하는 과세기간분부터").
#  · 2025: 1명 25만·2명 55만·3명 이상 55만+1명당 40만 (2024.12.31 개정, 부칙 제7조 "시행일이 속하는 과세기간분부터").
#  · 2026: 본문 13세 이상 (2026.4.21 개정, 부칙 제2조① "시행일이 속하는 과세기간분부터"), 다만 부칙 제2조②1호
#          "2026년 … 과세기간분: 9세 이상", 제2조③ "2017년 … 출생한 공제대상자녀 및 손자녀에 대해서는 제2항을 적용하지 아니한다"
#          → 2017년생은 본문 13세 기준.
#  · 2027: ③ 출산·입양 공제 삭제 (2026.12.22 개정 법률 제22151호, 부칙 제1조 2027.1.1 시행·제21조 "이 법 시행 전에 출산하거나
#          입양 신고한 공제대상자녀에 대한 세액공제에 관하여는 … 종전의 규정" → 2027 귀속부터 출산·입양 공제 없음). ①은 그대로이고
#          연령은 2026.4.21 부칙 제2조②2호 "2027년 … 과세기간분: 10세 이상"(2017년생은 제2조③으로 본문 13세 이상).
#          2028 귀속(11세)·2029 귀속(12세)은 부칙에 있으나 그해 적용 개정을 대조하기 전이라 연도표에 넣지 않음.
CHILD_CREDIT_YEARS = range(2016, 2028)
CHILD_BIRTH_CREDIT_UNTIL = 2026

_CHILD_REL = {"자녀": "자녀", "아들": "자녀", "딸": "자녀", "직계비속": "자녀", "입양자": "자녀", "위탁아동": "자녀",
              "손자녀": "손자녀", "손자": "손자녀", "손녀": "손자녀"}
_ORDER_WORDS = {"첫째": 1, "둘째": 2, "셋째": 3, "셋째 이상": 3, "넷째": 4, "다섯째": 5}


def _child_basic_amounts(year):
    """① 인원별 금액 (1명, 2명, 2명 초과 1명당) 과 근거."""
    if year <= 2023:
        return (150_000, 300_000, 300_000), "소득세법 제59조의2①1~3호(2015.5.13 개정: 15만·30만·30만+초과 1명당 30만)"
    if year == 2024:
        return (150_000, 350_000, 300_000), "소득세법 제59조의2①1~3호(2023.12.31 개정, 부칙 제3조②: 15만·35만·35만+초과 1명당 30만)"
    return (250_000, 550_000, 400_000), "소득세법 제59조의2①1~3호(2024.12.31 개정, 부칙 제7조: 25만·55만·55만+초과 1명당 40만)"


def _child_basic_amount(year, n):
    (one, two, extra), _ = _child_basic_amounts(year)
    if n <= 0:
        return 0
    if n == 1:
        return one
    return two + extra * (n - 2)


def _child_age_rule(year, birth_year):
    """① 연령 하한과 근거. None이면 연령 제한 없음."""
    if year <= 2018:
        return None, "2016~2018 귀속: ① 연령 요건 없음(2019.1.1 시행 개정 전)"
    if year == 2019:
        return 7, "2019 귀속: ① 7세 이상(7세 미만의 취학아동 포함) — 2017.12.19 부칙 제1조 단서 3호·2018.12.31 개정"
    if year <= 2022:
        return 7, "2020~2022 귀속: ① 7세 이상 — 2019.12.31 개정(취학아동 문구 삭제)"
    if year <= 2025:
        return 8, "2023~2025 귀속: ① 8세 이상 — 2022.12.31 개정, 부칙 제16조"
    if year == 2026 and birth_year == 2017:
        return 13, ("2026 귀속 2017년생: 본문 13세 이상 적용 — 2026.4.21 개정 부칙 제2조③"
                    "(2017년 출생 공제대상자녀·손자녀는 제2조② 경과 연령 미적용)")
    if year == 2026:
        return 9, "2026 귀속: 부칙(2026.4.21) 제2조②1호 9세 이상(본문 13세 이상의 경과 기준)"
    if birth_year == 2017:
        return 13, ("2027 귀속 2017년생: 본문 13세 이상 적용 — 2026.4.21 개정 부칙 제2조③"
                    "(2017년 출생 공제대상자녀·손자녀는 제2조② 경과 연령 미적용)")
    return 10, "2027 귀속: 부칙(2026.4.21) 제2조②2호 10세 이상(본문 13세 이상의 경과 기준)"


def child_tax_credit(year, children, settlement_date=None):
    """자녀세액공제(소득세법 제59조의2) 귀속연도 2016~2026.

    children: [{name?, relation?, age?|birth_date?|birth_year?, basic_deduction, born_or_adopted_this_year?, order?, school_enrolled?}]
    나이: 과세기간 종료일 현재 만 나이 = 귀속연도 − 출생연도(제53조④·⑤).
    settlement_date: 신고·결정·연말정산일(YYYY-MM-DD) — 2023년 이전 귀속분에 손자녀가 있을 때만 필요(2023.12.31 부칙 제3조①).
    """
    if year not in CHILD_CREDIT_YEARS:
        raise NoYearTable(f"자녀세액공제 연도표 없음: {year} (지원 2016~2027)")
    if not isinstance(children, list):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["children은 목록이어야 함"]}
    문제 = []
    sd = None
    if settlement_date is not None:
        try:
            from datetime import date as _d
            sd = _d.fromisoformat(str(settlement_date))
        except ValueError:
            문제.append(f"settlement_date 형식 오류: {settlement_date!r} (YYYY-MM-DD)")
    rows = []
    for i, ch in enumerate(children):
        name = ch.get("name") or f"자녀{i + 1}"
        rel_in = ch.get("relation", "자녀")
        rel = _CHILD_REL.get(str(rel_in).strip())
        if rel is None:
            문제.append(f"{name}: relation '{rel_in}' 허용값 아님(자녀·입양자·위탁아동·손자녀)")
            continue
        bd = ch.get("basic_deduction")
        if not isinstance(bd, bool):
            문제.append(f"{name}: basic_deduction(기본공제대상자 여부, true/false) 필요")
            continue
        by = None
        if ch.get("birth_date") is not None:
            try:
                from datetime import date as _d
                by = _d.fromisoformat(str(ch["birth_date"])).year
            except ValueError:
                문제.append(f"{name}: birth_date 형식 오류(YYYY-MM-DD)")
                continue
        if ch.get("birth_year") is not None:
            if by is not None and by != ch["birth_year"]:
                문제.append(f"{name}: birth_date와 birth_year 불일치"); continue
            by = ch["birth_year"]
        age = ch.get("age")
        if by is not None:
            if by > year:
                문제.append(f"{name}: 출생연도 {by}가 귀속연도 {year}보다 뒤"); continue
            if age is not None and age != year - by:
                문제.append(f"{name}: age {age}와 출생연도 {by}(→ {year - by}세) 불일치 — age는 과세기간 종료일 현재 만 나이"); continue
            age = year - by
        if age is None:
            문제.append(f"{name}: age(과세기간 종료일 현재 만 나이) 또는 birth_date 필요"); continue
        if isinstance(age, bool) or not isinstance(age, int) or age < 0:
            문제.append(f"{name}: age는 0 이상 정수"); continue
        if by is None:
            by = year - age
        born = ch.get("born_or_adopted_this_year", False)
        if not isinstance(born, bool):
            문제.append(f"{name}: born_or_adopted_this_year는 true/false"); continue
        order = ch.get("order")
        if isinstance(order, str):
            order = _ORDER_WORDS.get(order.strip())
            if order is None:
                문제.append(f"{name}: order 허용값 아님(1·2·3 또는 첫째·둘째·셋째 이상)"); continue
        if order is not None and (isinstance(order, bool) or not isinstance(order, int) or order < 1):
            문제.append(f"{name}: order는 1 이상 정수"); continue
        if born and bd and rel == "자녀" and 2017 <= year <= CHILD_BIRTH_CREDIT_UNTIL and order is None:
            문제.append(f"{name}: 해당 과세기간 출생·입양 자녀 — order(첫째 1·둘째 2·셋째 이상 3) 필요(제59조의2③, 2017 귀속~)")
            continue
        school = ch.get("school_enrolled")
        if year == 2019 and rel == "자녀" and bd and age == 6 and school is None:
            문제.append(f"{name}: 2019 귀속 6세 — 7세 미만 취학아동 여부 school_enrolled(true/false) 필요(2018.12.31 개정 제59조의2①)")
            continue
        if rel == "손자녀" and bd and year <= 2023:
            if sd is None:
                문제.append(f"{name}: {year} 귀속 손자녀 — 손자녀 포함은 2024.1.1 이후 신고·결정·연말정산분부터(2023.12.31 부칙 제3조①). "
                          "settlement_date(신고·결정·연말정산일) 필요")
                continue
            if year <= 2022 and sd.year >= 2024:
                문제.append(f"{name}: {year} 귀속 손자녀를 2024년 이후 신고·결정하는 경우 — 부칙 제3조① 적용 범위를 이 도구는 판단하지 않음")
                continue
        rows.append({"name": name, "rel": rel, "bd": bd, "age": age, "by": by, "born": born, "order": order,
                     "school": bool(school)})
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}

    판단 = []
    대상_1 = []
    대상_6세 = []
    출산 = []
    for r in rows:
        if not r["bd"]:
            판단.append({"항목": r["name"], "결론": "제외 — 기본공제대상자 아님", "금액": 0,
                       "근거": "소득세법 제59조의2①", "이유": "공제대상자녀는 기본공제대상자에 해당하는 자녀(손자녀)"})
            continue
        이유 = []
        if r["rel"] == "손자녀" and year <= 2023 and sd.year < 2024:
            포함 = False
            이유.append(f"손자녀 — {sd.isoformat()} 신고·결정·연말정산분은 2024.1.1 전이라 제외(2023.12.31 부칙 제3조①)")
            기준, 연령근거 = None, ""
        else:
            기준, 연령근거 = _child_age_rule(year, r["by"])
            if 기준 is None:
                포함 = True
            elif r["age"] >= 기준:
                포함 = True
            elif year == 2019 and r["school"] and r["age"] < 7:
                포함 = True
                이유.append("7세 미만 취학아동")
            else:
                포함 = False
            이유.append(연령근거 + f" — {r['age']}세")
            if r["rel"] == "손자녀" and year == 2023:
                이유.append(f"손자녀 — {sd.isoformat()} 신고·결정·연말정산분이라 포함(2023.12.31 부칙 제3조①)")
        if 포함:
            대상_1.append(r["name"])
        if year <= 2017 and r["rel"] == "자녀" and r["age"] <= 6:
            대상_6세.append(r["name"])
        출산금액 = 0
        if r["born"]:
            if r["rel"] != "자녀":
                이유.append("출산·입양 공제(③)는 공제대상자녀만 — 손자녀 제외")
            elif year > CHILD_BIRTH_CREDIT_UNTIL:
                이유.append("출산·입양 공제(③) 없음 — 제59조의2③ 삭제(2026.12.22 개정 법률 제22151호, 2027.1.1 시행). "
                          "부칙 제21조는 시행 전 출산·입양 신고분만 종전 규정")
            else:
                if year == 2016:
                    출산금액 = 300_000
                else:
                    출산금액 = {1: 300_000, 2: 500_000}.get(r["order"], 700_000)
                출산.append({"이름": r["name"], "순서": r["order"], "금액": 출산금액})
        판단.append({"항목": r["name"],
                   "결론": ("①인원 포함" if 포함 else "①인원 제외") + (f", ③출산·입양 {출산금액:,}원" if 출산금액 else ""),
                   "금액": 출산금액, "근거": "소득세법 제59조의2·제53조④⑤", "이유": "; ".join(이유)})

    n1 = len(대상_1)
    기본분 = _child_basic_amount(year, n1)
    _, 기본근거 = _child_basic_amounts(year)
    추가분 = 150_000 * (len(대상_6세) - 1) if year <= 2017 and len(대상_6세) >= 2 else 0
    출산분 = sum(x["금액"] for x in 출산)
    합계 = 기본분 + 추가분 + 출산분
    근거 = [기본근거]
    if year <= 2017:
        근거.append("소득세법 제59조의2②(6세 이하 2명 이상, 1명 초과 1명당 15만 — 2017.12.19 삭제, 2018 귀속부터 없음)")
    else:
        근거.append("제59조의2② 6세 이하 추가공제: 2017.12.19 삭제(부칙 제1조 2018.1.1 시행) — 적용 없음")
    if year > CHILD_BIRTH_CREDIT_UNTIL:
        근거.append("소득세법 제59조의2③ 출산·입양: 삭제(2026.12.22 개정 법률 제22151호, 부칙 제1조 2027.1.1 시행·제21조 시행 전 출산·입양 신고분은 종전) "
                  "— 2027 귀속 출산·입양분 적용 없음")
        근거.append("2027 귀속 대조: 제59조의2①은 2027.1.1. 시행본이 2026 시행본과 같음(법률 제22151호 2026.12.22. 공포, 대조일 2026-12-24)")
    else:
        근거.append("소득세법 제59조의2③ 출산·입양: " + ("1명당 30만(2015.5.13 개정)" if year == 2016 else
                                                 "첫째 30만·둘째 50만·셋째 이상 70만(2016.12.20 개정, 부칙 제13조)"))
    if year >= 2024:
        근거.append("손자녀 포함(2023.12.31 개정 제59조의2① 각 호 외의 부분)")
    근거.append("나이: 과세기간 종료일 현재, 그 나이에 해당하는 날이 있으면 해당(제53조④·⑤)")
    # ── 계산식 단계 (export_workbook 살아 있는 수식) — 인원·출산 순서는 판단 결과를 입력으로 ──
    (금1, 금2, 금초과), _ = _child_basic_amounts(year)
    계산식_입력 = [
        {"이름": "대상인원", "값": n1, "설명": "①인원 포함 자녀 — " + (", ".join(대상_1) or "없음") + " (기본공제대상·연령 요건 판정, 제59조의2①)"},
        {"이름": "금액_1명", "값": 금1, "설명": 기본근거},
        {"이름": "금액_2명", "값": 금2, "설명": "2명일 때 금액(같은 호)"},
        {"이름": "금액_초과1명당", "값": 금초과, "설명": "2명 초과 1명당 금액(같은 호)"},
        {"이름": "육세이하인원", "값": len(대상_6세) if year <= 2017 else 0,
         "설명": ("6세 이하 자녀 — " + (", ".join(대상_6세) or "없음")) if year <= 2017 else "제59조의2② 2017.12.19 삭제 — 2018 귀속부터 0"},
        {"이름": "육세이하_추가단가", "값": 150_000 if year <= 2017 else 0, "설명": "② 6세 이하 2명 이상이면 1명 초과 1명당 15만(2017 귀속까지)"},
    ]
    출산_이름 = []
    for k, x in enumerate(출산, 1):
        계산식_입력.append({"이름": f"출산입양{k}", "값": x["금액"],
                         "설명": f"{x['이름']} — ③ 출산·입양" + (f" {x['순서']}째" if x.get("순서") else "") + " 공제액(제59조의2③)"})
        출산_이름.append(f"출산입양{k}")
    if not 출산_이름:
        계산식_입력.append({"이름": "출산입양없음", "값": 0, "설명": "해당 과세기간 출산·입양 공제 대상 없음"})
        출산_이름.append("출산입양없음")
    계산식 = [
        {"이름": "기본분", "식": "IF(대상인원<=0,0,IF(대상인원<=1,금액_1명,금액_2명+금액_초과1명당*(대상인원-2)))", "값": 기본분,
         "설명": "① 1명·2명·2명 초과 1명당 금액"},
        {"이름": "추가분", "식": "MAX(육세이하인원-1,0)*육세이하_추가단가", "값": 추가분, "설명": "② 6세 이하 추가공제"},
        {"이름": "출산분", "식": "+".join(출산_이름), "값": 출산분, "설명": "③ 출산·입양 공제 합계"},
        {"이름": "자녀세액공제", "식": "기본분+추가분+출산분", "값": 합계, "설명": "①+②+③"},
    ]
    산식 = (f"① 대상 {n1}명 → {기본분:,}원" + (f" + ② 6세 이하 {len(대상_6세)}명 → {추가분:,}원" if year <= 2017 else "")
          + f" + ③ 출산·입양 {len(출산)}명 → {출산분:,}원 = {합계:,}원")
    return {
        "결과": {"자녀세액공제": 합계, "기본분_①": 기본분, "6세이하_추가_②": 추가분, "출산입양_③": 출산분,
               "①대상_인원": n1, "①대상": 대상_1, "6세이하_인원": len(대상_6세) if year <= 2017 else 0,
               "출산입양_내역": 출산, "귀속연도": year},
        "판단": 판단, "산식": 산식, "근거": " / ".join(근거),
        "계산식_입력": 계산식_입력, "계산식": 계산식,
        "주의": ["종합소득산출세액을 넘는 공제액 처리(제61조)·다른 세액공제와의 적용순서·근로소득세액공제 한도는 계산하지 않음",
               "아동수당 수급 여부는 제59조의2 요건이 아님(연령 기준으로만 판정)",
               "부부가 같은 자녀를 함께 공제할 수 없음 — 기본공제를 받는 사람에게만 basic_deduction=true로 입력"],
    }


# 제126조의2 귀속연도별 기본한도(만원), 전통시장·대중교통 공제율(%), 증가분 공제율(%).
_CARD_YEAR_RULES = {
    2016: ((300, 300, 300), 30, 30, 0),
    2017: ((300, 300, 200), 30, 30, 0),
    2018: ((300, 250, 200), 40, 40, 0),
    2019: ((300, 250, 200), 40, 40, 0),
    2020: ((330, 280, 230), 40, 40, 0),
    2021: ((300, 250, 200), 40, 40, 10),
    2022: ((300, 250, 200), 40, 40, 20),
    2023: ((300, 250, 250), 40, 80, 0),
    2024: ((300, 250, 250), 40, 40, 10),
    2025: ((300, 250, 250), 40, 40, 0),
    2026: ((300, 250, 250), 40, 40, 0),
    # 2027: 법률 제22152호(2026.12.22. 공포, 2027.1.1. 시행) — 제2항제2호(대중교통이용분 40%) 삭제, 문화체육사용분 30%의 총급여 7천만원 요건 삭제,
    # 제11항제1호 추가한도는 전통시장·문화체육 합계 100만원(총급여 7천만원 이하 200만원). 제10항 기본한도는 그대로.
    # 부칙 제68조: 시행 전 사용분은 종전 규정 — 2027.1.1. 이후 사용분(2027 귀속)부터.
    2027: ((300, 250, 250), 40, None, 0),
}
CARD_YEAR_MAX = 2027
CARD_TRANSIT_UNTIL = 2026     # 대중교통이용분 구분은 2026.12.31. 사용분까지
CARD_VERIFIED_2027 = [
    "조세특례제한법 제126조의2제2항·제11항 — 2027.1.1. 이후 사용분: 대중교통이용분 구분 삭제(결제수단별 15%·30%), 문화체육사용분 30%를 총급여와 관계없이 적용, "
    "추가한도는 전통시장·문화체육 합계 100만원(총급여 7천만원 이하 200만원)(대조: 법률 제22152호 2026.12.22. 공포, 부칙 제68조, 대조일 2026-12-24)",
    "제126조의2제1항(최저사용금액 25%)·제10항(기본한도·자녀등 가산) — 2027.1.1. 시행본이 2026 시행본과 같음(같은 대조)",
    "대조일 뒤에 공포되는 개정(통상 2~3월의 시행령 개정 포함)은 반영 전 — korean-tax-mcp law_article(as_of=해당일)로 확인",
]

# (구분, 집계 키 접미사, 시작월, 종료월, 공제율). 원장과 집계의 기간 구획을 공유한다.
_CARD_PERIODS = {
    2020: (
        ("신용카드", "_3월", 3, 3, 30),
        ("신용카드", "_4_7월", 4, 7, 80),
        ("직불현금", "_3월", 3, 3, 60),
        ("직불현금", "_4_7월", 4, 7, 80),
        ("문화체육", "_3월", 3, 3, 60),
        ("문화체육", "_4_7월", 4, 7, 80),
        ("전통시장", "_3_7월", 3, 7, 80),
        ("대중교통", "_3_7월", 3, 7, 80),
    ),
    2022: (("대중교통", "_하반기", 7, 12, 80),),
    2023: (
        ("전통시장", "_4_12월", 4, 12, 50),
        ("문화체육", "_4_12월", 4, 12, 40),
    ),
}
_CARD_CULTURE_START = {
    "도서공연": (2018, 7),
    "박물관미술관": (2019, 7),
    "신문": (2021, 1),
    "영화관": (2023, 7),
    # 법률 제20618호 부칙 제23조
    "체육시설": (2025, 7),
}
_CARD_EXCLUDED = {
    "신차", "국외사용", "세금공과금", "보험료", "학교교육비", "상품권",
    "리스", "금융수수료", "월세세액공제", "기부금세액공제", "면세점",
    "사업비용", "체육강습입회비",
}
_CARD_SPECIAL = ("전통시장", "대중교통", "문화체육")
_CARD_MILLION = 1_000_000


def _card_error(problem, needed):
    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [problem], "필요 입력": [needed]}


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
    if nature in _CARD_EXCLUDED or (nature == "중고차" and year == 2016):
        return None, 0, f"{nature} 사용분은 해당 연도 공제 대상 아님"
    if nature == "중고차":
        amount = _floor(_x(amount) * 10 / 100)
    if not amount:
        return None, 0, None

    start = _CARD_CULTURE_START.get(category) if culture_allowed else None
    group = "문화체육" if start is not None and year >= start[0] else category
    periods = _CARD_PERIODS.get(year, ())
    month_required = (
        year == 2020
        or any(period_group == group for period_group, *_ in periods)
        or (start is not None and start[0] == year and start[1] > 1)
    )
    if month is None and month_required:
        raise ValueError(f"{year}년 {category} 사용분은 시기별 공제율·도입 시기가 달라 사용월(1~12)이 필수입니다")
    if category == "대중교통" and year > CARD_TRANSIT_UNTIL:
        group = "신용카드" if method == "신용카드" else "직불현금"
    elif category not in ("전통시장", "대중교통") and (
        start is None or (year, month or 1) < start
    ):
        group = "신용카드" if method == "신용카드" else "직불현금"
    for period_group, suffix, first, last, _ in periods:
        if group == period_group and month is not None and first <= month <= last:
            return group + suffix, amount, None
    return group, amount, None


def credit_card_deduction(year, gross_pay, items=None, summary=None,
                          prior_year_total=None, prior_year_market=None, eligible_children=0):
    """조특법 제126조의2의 신용카드등사용금액 소득공제(2016~2027)."""
    if type(year) is not int:
        return _card_error("year는 정수여야 합니다", "귀속연도 (2016~2027)")
    try:
        supported_year("year", year, CARD_YEAR_MAX)
    except ValueError as exc:
        return _card_error(str(exc), "귀속연도 (2016~2027)")
    for name, value in (
        ("gross_pay", gross_pay), ("eligible_children", eligible_children),
        ("prior_year_total", prior_year_total), ("prior_year_market", prior_year_market),
    ):
        if value is None and name in ("prior_year_total", "prior_year_market"):
            continue
        if type(value) is not int or value < 0:
            return _card_error(f"{name}은(는) 0 이상의 정수여야 합니다", name)
    if year == 2022 and prior_year_total is not None and prior_year_market is not None:
        if prior_year_market > prior_year_total:
            return _card_error("직전연도 전통시장 사용액이 직전연도 전체 사용액보다 큽니다",
                               "prior_year_total 및 prior_year_market 확인")
    if (items is None) == (summary is None):
        return _card_error("items와 summary 중 하나만 입력하세요", "항목별 원장 items 또는 기간별 집계 summary")

    limits, market_rate, transit_rate, growth_rate = _CARD_YEAR_RULES[year]
    low_pay = gross_pay <= 70_000_000
    culture_allowed = (low_pay and year >= 2018) or year >= 2027
    rates = {"신용카드": 15, "직불현금": 30, "전통시장": market_rate}
    if transit_rate is not None:
        rates["대중교통"] = transit_rate
    if year >= 2018:
        rates["문화체육"] = 30
    periods = _CARD_PERIODS.get(year, ())
    rates.update({group + suffix: rate for group, suffix, _, _, rate in periods})
    amounts = dict.fromkeys(rates, 0)
    excluded = []
    warnings = []
    if summary is not None:
        if not isinstance(summary, dict):
            return _card_error("summary는 집계 객체여야 합니다", "summary")
        for key, value in summary.items():
            if key == "대중교통" and year > CARD_TRANSIT_UNTIL:
                return _card_error("2027년 사용분부터 대중교통이용분 구분이 없습니다(제126조의2제2항제2호 삭제, 법률 제22152호) — 결제수단에 따라 신용카드 또는 직불현금에 더해 입력하세요",
                                   ", ".join(rates))
            if key not in rates:
                return _card_error(f"{year}년 summary에서 사용할 수 없는 키입니다. {key}", ", ".join(rates))
            if type(value) is not int or value < 0:
                return _card_error(f"summary의 {key} 금액은 0 이상의 정수여야 합니다", f"summary.{key}")
            if key.startswith("문화체육") and value and not culture_allowed:
                return _card_error("문화체육 특례 미적용분은 결제수단별로 입력하세요", "신용카드 또는 직불현금 사용액")
            amounts[key] = value
        if year == 2020 and not any(amounts[g + s] for g, s, *_ in periods):
            warnings.append("2020년 기본 키는 1~2월 및 8~12월분입니다. 3~7월분은 기간 키에 나누어 입력하세요.")
        if year == 2022 and amounts["대중교통"] and not amounts["대중교통_하반기"]:
            warnings.append("2022년 대중교통 기본 키는 1~6월분입니다. 7~12월분은 대중교통_하반기에 입력하세요.")
        if year == 2023 and any(
            amounts[g] and not amounts[g + s] for g, s, *_ in periods
        ):
            warnings.append("2023년 전통시장·문화체육 기본 키는 1~3월분입니다. 4~12월분은 해당 기간 키에 입력하세요.")
    else:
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

    threshold = _floor(_x(gross_pay) * 25 / 100)
    total = sum(amounts.values())
    calculated = {key: _x(amounts[key]) * rate / 100 for key, rate in rates.items()}
    remaining = threshold
    reduction = Fraction(0)
    for key, rate in sorted(rates.items(), key=lambda bucket: bucket[1]):
        take = min(remaining, amounts[key])
        reduction += _x(take) * rate / 100
        remaining -= take

    growth = Fraction(0)
    if total > threshold and growth_rate:
        comparisons = [("prior_year_total", total, prior_year_total)]
        if year == 2022:
            comparisons.append(("prior_year_market", amounts["전통시장"], prior_year_market))
        for name, current, prior in comparisons:
            if prior is None:
                warnings.append(f"{name}이 생략되어 해당 소비증가분 공제를 계산에서 제외했습니다.")
            else:
                growth += max(0, current - _x(prior) * 105 / 100) * _x(growth_rate) / 100

    pay_band = 0 if low_pay else 1 if gross_pay <= 120_000_000 else 2
    base_limit = limits[pay_band] * 10_000
    if year <= 2017 or (year <= 2022 and low_pay):
        base_limit = min(base_limit, _floor(_x(gross_pay) * 20 / 100))
    if year >= 2026:
        # 법률 제21223호 부칙 제47조에 따라 2026년 귀속부터 적용.
        base_limit += min(eligible_children, 2) * (500_000 if low_pay else 250_000)
    elif eligible_children:
        warnings.append("자녀등 기본한도 가산은 2026년 귀속부터 적용합니다.")

    special = {group: sum(value for key, value in calculated.items()
                          if key.split("_", 1)[0] == group)
               for group in _CARD_SPECIAL if group in rates and (group != "문화체육" or culture_allowed)}
    growth_addition = min(growth, _CARD_MILLION)
    if year >= 2027:
        # 제11항제1호(2026.12.22. 개정): 전통시장·문화체육 합계 100만원, 총급여 7천만원 이하 200만원
        special_limit = (2 if low_pay else 1) * _CARD_MILLION
        available_addition = min(sum(special.values()), special_limit)
    elif year >= 2023:
        special_limit = (3 if low_pay else 2) * _CARD_MILLION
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
    if year == 2016:
        limitations.append("2014~2016년 상반기 한시 추가공제율 특례는 과거 기간별 사용액이 필요해 반영하지 않습니다.")
    verified = {"대조": list(CARD_VERIFIED_2027)} if year >= 2027 else {}
    if year >= 2027 and items is not None and any(
            isinstance(item, dict) and item.get("구분") == "대중교통" for item in items):
        warnings.append("2027년 사용분부터 대중교통이용분 40% 구분이 없어 결제수단별 공제율(신용카드 15%, 그 밖 30%)로 계산했습니다.")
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
            "구분별_사용액": amounts,
            "구분별_산출공제액": {key: _floor(value) for key, value in calculated.items()},
            "최저사용금액_차감액": _floor(reduction),
            "소비증가분_공제액": _floor(growth),
            "한도적용전_공제액": before_limits,
            "기본한도": base_limit,
            "추가한도": additional_limit,
            "제외_항목": excluded,
        },
        "판단": [f"{year}년 귀속 공제율 및 한도 적용",
                 "최저사용금액 초과" if total > threshold else "최저사용금액 이하로 공제액 0원"],
        "산식": ["최저사용금액 = 총급여액 × 25%",
                 "한도적용전 공제액 = 구분별 산출공제액 합계 − 낮은 공제율부터 계산한 차감액 + 소비증가분 공제액",
                 "소득공제액 = 기본한도 내 공제액 + 기본한도 초과액 중 추가한도 내 공제액"],
        "주의": warnings,
        "한계": limitations,
    }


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
