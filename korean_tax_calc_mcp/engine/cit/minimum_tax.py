"""최저한세 조정계산서의 감면 코드, 적용 배제 순서와 이월액을 계산한다."""

import math
from dataclasses import dataclass

from .. import errors
from ..rate_table import rate_applies, rate_bounds, rate_row_from_first
from ..calc import won
from ..exact import floor_won as _floor
from ..exact import tier
from .rates import _MIN_TAX, VERIFIED_2027_TABLE_YEAR, YEAR, _tier, corp_tax, require_year


def min_tax(base_before_incentives, sme=True, grace_year=0, year=None):
    """최저한세(조특법 제132조①): 감면 전 과세표준 × 중소 7%(졸업 후 1~3년 8%, 4~5년 9%), 일반 100억 이하 10%, 1천억 이하 12%, 초과 17%. 원 미만 절사.
    year 지정 시 연도표(YEAR[year]['최저한세']) 사용 — 2016~2025 원문 동일. year=None은 같은 값(종전 호출 유지)."""
    if year is not None: require_year(year)
    t = _MIN_TAX if year is None else YEAR[year]["최저한세"]
    # 원 미만 절사(세액의 원 미만 처리 규정은 없어 최종 금액에서만 버림 — 종전 반올림을 0.25.5에서 고침)
    if sme: return _floor(base_before_incentives, t["중소"])
    if grace_year: return _floor(base_before_incentives, t["유예1_3"] if grace_year <= 3 else t["유예4_5"])
    return math.floor(tier(base_before_incentives, t["일반"]))


def apply_min_tax(calc_tax, reductions_subject, reductions_exempt, min_tax_amt):
    """감면 적용 후 세액이 최저한세 미달 시 최저한세 대상 감면을 배제. → (인정 감면, 배제액)."""
    after = calc_tax - reductions_subject
    cut = max(0, min_tax_amt - after)
    allowed = max(0, reductions_subject - cut)
    return {"최저한세대상 감면 인정": allowed, "배제": reductions_subject - allowed,
            "결정세액": max(0, calc_tax - allowed - reductions_exempt)}


def _load_code_table():
    """cit_credit_codes.json 로드 → {코드: 항목} 맵. 모듈 수준 캐시."""
    import json as _json
    import os as _os
    if hasattr(_load_code_table, "_cache"):
        return _load_code_table._cache
    p = _os.path.join(_os.path.dirname(__file__), "..", "..", "data", "cit_credit_codes.json")
    with open(p, encoding="utf-8") as f:
        data = _json.load(f)
    tbl = {e["코드"]: e for e in data["코드"]}
    _load_code_table._cache = tbl
    return tbl


# 최저한세 적용대상 감면(조특법 제132조①4호)의 연도별 차이 — 코드표는 2026.3.20. 개정 별지 제8호서식(갑) 한 벌이므로
# 그 전 사업연도에는 묶음을 바꿔 읽는다(부칙: 법률 제16009호·제16835호 제2조① "시행 이후 개시하는 과세연도분부터").
#  - 2019년 이전 개시: 제99조의9·제121조의8·제121조의9·제121조의17·제121조의20·제121조의21 감면은 적용대상이 아님(2020년 개시부터 4호에 추가)
#  - 2019년 이전 개시: 제12조의2·제121조의22 감면은 100% 감면 연도도 적용대상(100% 연도 제외는 2020년 개시부터)
#  - 2018년 이전 개시: 제6조 감면은 100% 감면 연도·제7항 추가감면도 적용대상(제외 괄호는 2019년 개시부터)
_MINTAX_NOT_SUBJECT_TO_2019 = {(99, 9), (121, 8), (121, 9), (121, 17), (121, 20), (121, 21)}
_MINTAX_ALL_SUBJECT_TO_2019 = {(12, 2), (121, 22)}


# 2027.1.1. 이후 개시 과세연도 — 조세특례제한법 제132조① 개정(법률 제22152호, 부칙 제34조).
#  - 4호에 제63조의2·제104조의24 추가(가목: 100% 감면 과세연도는 제외) → 종전 적용제외 코드가 100% 연도가 아니면 적용대상
#  - 3호에서 종전 제29조의2·제29조의3 삭제(부칙 제34조②는 시행 전 개시 과세연도만 종전 규정) → 이월분 취급이 원문만으로 정해지지 않아 계산하지 않음
MINTAX_2027_NEWLY_SUBJECT = {"109": "제63조의2(본사의 수도권 밖 이전)", "11F": "제104조의24(해외진출기업의 국내복귀)", "11H": "제104조의24(해외진출기업의 국내복귀)"}
MINTAX_2027_UNSETTLED = ("14S", "14X", "18J")


def _code_table_for_year(year):
    """사업연도(개시 연도)에 맞게 감면 코드의 최저한세 적용대상·제외 묶음을 바꾼 코드표 사본과 바뀐 코드 목록."""
    tbl = _load_code_table()
    바뀜 = []
    out = {}
    종전감면 = not rate_applies("cit_minimum.revised_reliefs", year)
    종전창업 = not rate_applies("cit_minimum.startup_full_exemption", year)
    for code, e in tbl.items():
        art = tuple(e.get("조문순서", [0, 0])[:2])
        묶음 = e.get("묶음")
        new = 묶음
        if 묶음 in ("대상감면", "제외감면"):
            if 종전감면 and art in _MINTAX_NOT_SUBJECT_TO_2019:
                new = "제외감면"
            elif 종전감면 and art in _MINTAX_ALL_SUBJECT_TO_2019:
                new = "대상감면"
            elif 종전창업 and art == (6, 0):
                new = "대상감면"
        if new != 묶음:
            out[code] = {**e, "묶음": new}
            바뀜.append(f"{code}({e.get('구분', '')[:20]}…): {묶음} → {new}")
        else:
            out[code] = e
    return out, 바뀜


def _min_tax_rate(sme, grace_year, year):
    """최저한세율(소수). sme면 중소, grace_year 1~3이면 유예1_3, 4~5면 유예4_5, 아니면 일반 구간표에서 과세표준 기준 상단 세율."""
    t = YEAR[year]["최저한세"]
    if sme:
        return t["중소"]
    if grace_year:
        return t["유예1_3"] if grace_year <= 3 else t["유예4_5"]
    return None  # 일반은 과세표준별 구간 → _tier로 계산


def _min_tax_amount(base, sme, grace_year, year, months):
    """최저한세 금액(원). months < 12면 연 환산(corp_tax와 같은 식)."""
    if months >= 12:
        if sme or grace_year:
            rate = _min_tax_rate(sme, grace_year, year)
            return won(base * rate)
        return won(_tier(base, YEAR[year]["최저한세"]["일반"]))
    # 연 환산: 과세표준 × 12/월수 → 세율 → × 월수/12
    if sme or grace_year:
        rate = _min_tax_rate(sme, grace_year, year)
        return won(_tier(base * 12 / months, [(math.inf, rate)]) * months / 12)
    return won(_tier(base * 12 / months, YEAR[year]["최저한세"]["일반"]) * months / 12)


def _highest_bracket_rate(base, tiers):
    prev = 0
    top = 0.0
    for cap, r in tiers:
        if base > prev:
            top = r
        prev = cap
    return top


def _top_rate_for_base(base, year, months):
    """과세표준(연 환산 시)에 걸린 가장 높은 구간 세율(float) — 법인세율 표."""
    if months < 12:
        base = base * 12 / months
    tiers = YEAR[year]["세율"]
    return _highest_bracket_rate(base, tiers)


def _min_tax_top_rate(base, year, months):
    """최저한세 세율 표시: 과세표준(연 환산 시)에 걸린 가장 높은 최저한세 구간 세율(float)."""
    if months < 12:
        base = base * 12 / months
    tiers = YEAR[year]["최저한세"]["일반"]
    return _highest_bracket_rate(base, tiers)


def _exclude_order_codegen(codes, code_tbl):
    """코드 목록(소득/세액 항목)을 법정 배제 순서로 정렬: 조문순서 오름차순 → 번호 오름차순. 같은 공제 코드는 당기분 먼저, 이월분은 발생연도 내림차순(나중 발생분부터 배제)."""
    enriched = []
    for c in codes:
        ct = code_tbl.get(c["코드"])
        if ct is None:
            continue
        order = tuple(ct["조문순서"])
        enriched.append((order, ct["번호"], c))
    enriched.sort(key=lambda x: (x[0], x[1]))
    return [e[2] for e in enriched]


@dataclass(frozen=True)
class _IncomeAdjustments:
    income_add: int
    income_deduct: int
    reserve: int
    special_depreciation: int
    donation_excess: int
    donation_carryover: int
    loss_carryforward: int
    nontaxable: int
    nontaxable_mt: int
    exclusion_mt: int
    income_deduction: int
    income_deduction_mt: int

    def by_form_line(self):
        return {
            "105": self.reserve, "106": self.special_depreciation,
            "114": self.exclusion_mt, "113": self.nontaxable_mt, "117": self.income_deduction_mt,
        }


def _check_income_adjustments(amounts, 문제, sme, grace_year, months):
    # ── 입력 확인 ──
    if amounts.reserve + amounts.special_depreciation + amounts.exclusion_mt > amounts.income_deduct:
        문제.append(f"income_deduct={amounts.income_deduct:,} — 손금산입(103)은 그 안에 든 준비금(105) {amounts.reserve:,} + 특별상각(106) {amounts.special_depreciation:,} + 최저한세 대상 익금불산입·손금산입(114) {amounts.exclusion_mt:,}의 합계 이상이어야 함. 103 전체 금액을 넣거나 105·106·114를 확인하세요")
    if amounts.nontaxable_mt > amounts.nontaxable:
        문제.append(f"nontaxable_mt={amounts.nontaxable_mt:,} — 최저한세 대상 비과세(113)는 비과세소득(nontaxable, 112) {amounts.nontaxable:,}을 넘을 수 없음. 112에 비과세소득 전체를 넣으세요")
    if amounts.income_deduction_mt > amounts.income_deduction:
        문제.append(f"income_deduction_mt={amounts.income_deduction_mt:,} — 최저한세 대상 소득공제(117)는 소득공제(income_deduction, 116) {amounts.income_deduction:,}을 넘을 수 없음. 116에 소득공제 전체를 넣으세요")
    if sme and grace_year != 0:
        문제.append("sme=True면 grace_year는 0이어야 함")
    if not (1 <= months <= 12):
        문제.append(f"months={months} — 사업연도 월수는 1~12(1년 미만 사업연도면 그 월수)")


def _adjust_credit_codes_for_2027(코드표, year, reductions, 문제, 코드표_연도변경, credits):
    if rate_applies("cit_minimum.revised_codes", year):
        # 조세특례제한법 제132조① 개정(법률 제22152호, 부칙 제34조①: 2027.1.1. 이후 개시하는 과세연도부터)
        코드표 = dict(코드표)
        for rd in reductions:
            코드 = rd.get("code", "")
            if 코드 in MINTAX_2027_NEWLY_SUBJECT and 코드 in 코드표:
                전액 = rd.get("full_exemption")
                if not isinstance(전액, bool):
                    문제.append(f"reductions 코드 {코드}({코드표[코드]['구분']}) — 2027.1.1. 이후 개시 과세연도부터 {MINTAX_2027_NEWLY_SUBJECT[코드]} 감면이 최저한세 적용대상이 되고, "
                                "법인세의 100분의 100을 감면받는 과세연도만 제외됨(조세특례제한법 제132조①4호·가목, 법률 제22152호 부칙 제34조①). "
                                "이 과세연도가 100% 감면 연도인지 full_exemption(true/false)으로 넣으세요")
                elif not 전액:
                    코드표[코드] = {**코드표[코드], "묶음": "대상감면"}
                    코드표_연도변경.append(f"{코드}({코드표[코드].get('구분', '')[:20]}…): 제외감면 → 대상감면(2027 개시분부터, 100% 감면 연도 아님 — 개정 서식의 코드는 공포 전이라 종전 코드로 표시)")
        for 항목 in list(reductions) + list(credits):
            코드 = 항목.get("code", "")
            if 코드 in MINTAX_2027_UNSETTLED:
                문제.append(errors.RangeProblem(f"코드 {코드}({코드표.get(코드, {}).get('구분', '')}) — 2027 사업연도에는 계산하지 않음: 조세특례제한법 제132조①3호에서 종전 제29조의2·제29조의3이 빠졌고"
                            "(두 조는 2027.1.1.부터 다른 내용의 조문), 부칙 제34조②는 시행 전에 개시한 과세연도만 종전 규정에 따르도록 정함. "
                            "종전 규정에 따라 이월된 이 공제가 2027.1.1. 이후 개시 과세연도에 최저한세 적용대상인지는 법률 원문만으로 정해지지 않음"
                            "(부칙 제46조·제47조·제69조는 공제·이월공제를 종전 규정에 따르게 할 뿐) — 예규·개정 서식 확인 뒤 판단"))
    return 코드표


def _check_credit_codes(reductions, 코드표, 문제, credits, year, carry10, sme):
    codes_used = set()
    red_codes = []
    cred_codes = []
    for rd in reductions:
        코드 = rd.get("code", "")
        if 코드 not in 코드표:
            문제.append(f"reductions 코드 {코드!r} — 최저한세조정계산서(별지 제4호서식) 감면 코드표에 없는 코드. 서식의 세액감면 코드(예: 중소기업 특별세액감면)로 넣으세요 — 이 연도 코드표는 오류의 '허용값'")
            continue
        ct = 코드표[코드]
        if ct["묶음"] not in ("제외감면", "대상감면"):
            if ct["묶음"] == "참고":
                문제.append(f"reductions 코드 {코드}({ct['구분']}) — 최저한세조정계산서에 참고로만 적는 코드라 따로 넣지 않음(외국납부세액공제 세부 줄 189·1E5는 101 외국납부세액공제에 합산)")
            else:
                문제.append(f"{코드}는 세액공제 코드 — reductions가 아니라 credits에 넣을 것(감면 아님)")
            continue
        if 코드 in codes_used:
            문제.append(f"reductions 코드 {코드} 중복 — 같은 코드는 한 번만, 금액을 합쳐 넣으세요")
            continue
        codes_used.add(코드)
        red_codes.append(코드)
    for cr in credits:
        코드 = cr.get("code", "")
        if 코드 not in 코드표:
            문제.append(f"credits 코드 {코드!r} — 최저한세조정계산서(별지 제4호서식) 공제 코드표에 없는 코드. 서식의 세액공제 코드(예: 통합투자세액공제 13W)로 넣으세요 — 이 연도 코드표는 오류의 '허용값'")
            continue
        ct = 코드표[코드]
        if ct["묶음"] not in ("제외공제", "대상공제"):
            if ct["묶음"] == "참고":
                문제.append(f"credits 코드 {코드}({ct['구분']}) — 최저한세조정계산서에 참고로만 적는 코드라 따로 넣지 않음(외국납부세액공제 세부 줄 189·1E5는 101 외국납부세액공제에 합산)")
            else:
                문제.append(f"{코드}는 세액감면 코드 — credits가 아니라 reductions에 넣을 것(공제 아님)")
            continue
        if 코드 in codes_used:
            문제.append(f"credits 코드 {코드} 중복 — 같은 코드가 reductions·credits에 두 번 있음. 한 번만, 금액을 합쳐 넣으세요")
            continue
        codes_used.add(코드)
        cred_codes.append(코드)
        # carryforward 검증
        for cf in (cr.get("carryforward") or []):
            cy = cf.get("year")
            ca = cf.get("amount")
            if cy is not None and (ca is None or ca < 0):
                문제.append(f"credits {코드} carryforward(year={cy})의 amount={ca!r} — 이월 세액공제액(0원 이상)을 넣으세요(이월공제기간 10년 안 발생분)")
                continue
            if cy is not None and (ca is None or ca >= 0):
                if cy < year - 10 or cy >= year:
                    문제.append(f"credits {코드} carryforward.year={cy} — 이월분 발생 사업연도는 {year - 10}~{year - 1}(직전 10년 안, 조세특례제한법 제144조①)이어야 함. "
                                "당기 발생분은 current에 넣으세요")
                else:
                    # 조세특례제한법 제144조① 이월공제기간 — 2020.12.29. 개정(법률 제17759호) 전: 5년(창업 중소기업 제5조 7년·제10조 10년, 제10조①1호 10년),
                    # 개정 후 10년. 부칙 제35조: 2021.1.1. 이후 신고분부터 / 제51조: 시행 전에 종전 기간이 지난 세액은 종전 규정
                    # (서면-2022-법인-1779: 12월 결산 2015년 발생분은 10년). period=종전 규정의 기간(5·7·10, 기본 5).
                    old = cf.get("period", 5)
                    new_period = rate_applies("cit_minimum.credit_carry", year) if carry10 is None else carry10   # 부칙 제35조: 2021.1.1. 이후 신고분 — 도구가 신고일로 정해 넘김
                    if old not in (5, 7, 10):
                        문제.append(f"carryforward.period={old} — 종전 이월공제기간은 5·7·10 중 하나(2020.12.29. 개정 전 조세특례제한법 제144조①)")
                    elif not new_period and cy < year - old:
                        문제.append(f"이월공제기간 경과 — {cy} 사업연도 발생분은 {year} 사업연도에 공제할 수 없음(당시 조세특례제한법 제144조①: {old}년, {cy + old} 사업연도까지). "
                                    "창업 중소기업의 제5조(7년)·제10조(10년), 제10조①1호(10년) 세액이면 carryforward에 period를 넣는다")
                    elif new_period and cy + old <= rate_bounds("cit_minimum.unexpired_carry")[0] - 1 and cy + old < year:   # 이 사업연도가 종전 기간 안이면(비역년 2019 개시 등) 아직 지나지 않음
                        문제.append(f"이월공제기간 경과 — {cy} 사업연도 발생분은 종전 {old}년이 2021.1.1. 전에 지나 10년으로 늘어나지 않음"
                                    f"(조세특례제한법 법률 제17759호 부칙 제51조, {cy + old} 사업연도까지). 종전 기간이 7·10년인 세액이면 carryforward에 period를 넣는다")
        # current 음수 검증은 아래에서
    # sme 여부 검증: 적용제외 코드
    if sme:
        for 코드 in list(codes_used):
            ct = 코드표.get(코드)
            if ct and ct["코드"] in ("13L", "10E", "13M"):
                문제.append(f"코드 {ct['코드']}({ct['구분']}) — sme=True(중소기업)인데 최저한세 적용대상 코드. 중소기업이면 적용제외 코드(16A·10D·16B)로, 중소기업이 아니면 sme=False로 넣으세요")
    if not sme:
        for 코드 in list(codes_used):
            ct = 코드표.get(코드)
            if ct and ct["코드"] in ("16A", "10D", "16B"):
                문제.append(f"코드 {ct['코드']}({ct['구분']}) — sme=False(중소기업 아님)인데 최저한세 적용제외 코드. 중소기업이 아니면 적용대상 코드(13L·10E·13M)로, 중소기업이면 sme=True로 넣으세요")
    return codes_used, red_codes, cred_codes


def _check_exclusion_order(exclusion_order, amounts, 문제, 코드표, red_codes, cred_codes):
    # exclusion_order 검증
    if exclusion_order:
        ex_set = set()
        for eo in exclusion_order:
            if eo in ("105", "106", "114", "113", "117"):
                항목금액 = amounts.by_form_line().get(eo, 0)
                if 항목금액 <= 0:
                    문제.append(f"exclusion_order {eo} — 이 항목 금액이 0이라 배제할 것이 없음. 금액이 있는 항목만 넣으세요")
                continue
            if eo not in 코드표:
                문제.append(f"exclusion_order {eo!r} — 코드표에 없는 코드. 105·106·114·113·117 또는 reductions·credits에 넣은 최저한세 대상 코드만")
                continue
            ct = 코드표[eo]
            if ct["묶음"] not in ("대상감면", "대상공제"):
                문제.append(f"exclusion_order {eo} — 최저한세 적용 대상이 아닌 코드(적용제외·참고)는 배제 순서에 넣지 않음")
                continue
            if ct["묶음"] == "대상감면" and eo not in red_codes:
                문제.append(f"exclusion_order {eo} — reductions에 없는 감면 코드. reductions에 넣은 코드만 순서에 넣으세요")
                continue
            if ct["묶음"] == "대상공제" and eo not in cred_codes:
                문제.append(f"exclusion_order {eo} — credits에 없는 공제 코드. credits에 넣은 코드만 순서에 넣으세요")
                continue
            if eo in ex_set:
                문제.append(f"exclusion_order {eo} 중복 — 한 번만 넣으세요")
                continue
            ex_set.add(eo)


def _check_nonnegative_amounts(amounts, 문제, reductions, credits):
    # 음수 검증 (net_income 제외)
    for name, val in [("income_add", amounts.income_add), ("income_deduct", amounts.income_deduct),
                      ("reserve", amounts.reserve), ("special_depreciation", amounts.special_depreciation),
                      ("donation_excess", amounts.donation_excess), ("donation_carryover", amounts.donation_carryover),
                      ("loss_carryforward", amounts.loss_carryforward), ("nontaxable", amounts.nontaxable),
                      ("nontaxable_mt", amounts.nontaxable_mt), ("exclusion_mt", amounts.exclusion_mt),
                      ("income_deduction", amounts.income_deduction), ("income_deduction_mt", amounts.income_deduction_mt)]:
        if val < 0:
            문제.append(f"{name}={val:,} — 음수일 수 없음(0원 이상). 줄어드는 금액은 해당 차감 칸(손금산입 등)에 양수로 넣으세요")
    for rd in reductions:
        if rd.get("amount", 0) < 0:
            문제.append(f"reductions {rd.get('code', '')} 감면세액 amount={rd.get('amount')} — 0원 이상으로 넣으세요")
    for cr in credits:
        if cr.get("current", 0) < 0:
            문제.append(f"credits {cr.get('code', '')} 당기 세액공제 current={cr.get('current')} — 0원 이상으로 넣으세요")
        for cf in (cr.get("carryforward") or []):
            if cf.get("amount", 0) < 0:
                문제.append(f"credits {cr.get('code', '')} 이월 세액공제 amount={cf.get('amount')} — 0원 이상으로 넣으세요")


def _subject_tax_totals(reductions, 코드표, credits):
    # 대상 감면·공제 합계
    대상감면합계 = 0
    for rd in reductions:
        코드 = rd.get("code", "")
        ct = 코드표.get(코드)
        if ct and ct["묶음"] == "대상감면":
            대상감면합계 += rd.get("amount", 0)
    대상공제합계 = 0
    for cr in credits:
        코드 = cr.get("code", "")
        ct = 코드표.get(코드)
        if ct and ct["묶음"] == "대상공제":
            대상공제합계 += cr.get("current", 0)
            for cf in (cr.get("carryforward") or []):
                대상공제합계 += cf.get("amount", 0)
    return 대상감면합계, 대상공제합계


def _ordered_exclusions(year, credits, reductions, 코드표, exclusion_order):
    # 배제 순서 구성
    # 법정 순서: (2의2) 106 → 105 → 114, (3) 대상 공제, (4) 대상 감면, (5) 117 → 113
    # 105·106·114·113·117은 서식 줄 번호이지 감면·공제 코드가 아니므로 코드표로 정렬하지 않는다.
    소득맵 = {"106": "특별상각 및 특례자산 감가상각비", "105": "준비금",
              "114": "최저한세 적용대상 익금불산입·손금산입",
              "113": "최저한세 적용대상 비과세소득", "117": "최저한세 적용대상 소득공제"}
    # 2019년 이전 개시 사업연도: 영 제126조⑤2호(준비금)가 2의2호(특별상각 등)보다 앞 — 2호는 2020.2.11. 삭제
    소득순서 = rate_row_from_first("cit_minimum.income_order", year).value
    # 대상 공제·감면 정렬
    대상공제목록 = [cr for cr in credits
                    if 코드표.get(cr.get("code", ""), {}).get("묶음") == "대상공제"]
    대상감면목록 = [rd for rd in reductions
                    if 코드표.get(rd.get("code", ""), {}).get("묶음") == "대상감면"]
    대상공제정렬 = _exclude_order_codegen(
        [{"코드": cr.get("code", ""), "현재": cr.get("current", 0),
          "이월": [(cf.get("year", 0), cf.get("amount", 0)) for cf in (cr.get("carryforward") or [])]}
         for cr in 대상공제목록], 코드표)
    대상감면정렬 = _exclude_order_codegen(
        [{"코드": rd.get("code", ""), "amount": rd.get("amount", 0)} for rd in 대상감면목록], 코드표)

    # exclusion_order 우선 적용
    우선배제 = []
    남은대상공제 = list(대상공제정렬)
    남은대상감면 = list(대상감면정렬)
    남은소득 = dict((c, 소득맵[c]) for c in 소득순서 if c in ("105", "106", "114", "113", "117"))
    # exclusion_order 항목 처리
    if exclusion_order:
        for eo in exclusion_order:
            if eo in ("106", "105", "114", "117", "113"):
                if eo in 남은소득:
                    우선배제.append(("소득", eo, 남은소득.pop(eo)))
            else:
                ct = 코드표.get(eo, {})
                if ct.get("묶음") in ("대상공제", "제외공제"):
                    # 세액공제 — 당기/이월 찾기 (내부 형식으로 변환)
                    cr_found = None
                    for cr in credits:
                        if cr.get("code") == eo:
                            cr_found = cr
                            break
                    if cr_found:
                        우선배제.append(("공제", eo, {
                            "코드": eo,
                            "현재": cr_found.get("current", 0),
                            "이월": [(cf.get("year", 0), cf.get("amount", 0))
                                     for cf in (cr_found.get("carryforward") or [])]}))
                elif ct.get("묶음") in ("대상감면", "제외감면"):
                    rd_found = None
                    for rd in reductions:
                        if rd.get("code") == eo:
                            rd_found = rd
                            break
                    if rd_found:
                        우선배제.append(("감면", eo, {"코드": eo, "amount": rd_found.get("amount", 0)}))
    # 법정 순서로 이어가기: (2의2) 106→105→114 → 대상공제 → 대상감면 → (5) 117→113
    법정배제 = []
    소득_2의2 = [c for c in 소득순서 if c in ("106", "105", "114")]   # 2019년 이전 개시분은 105(2호 준비금) 먼저
    소득_5 = ["117", "113"]
    for c in 소득_2의2:
        if c in 남은소득:
            법정배제.append(("소득", c, 남은소득[c]))
    for cr in 남은대상공제:
        법정배제.append(("공제", cr.get("코드"), cr))
    for rd in 남은대상감면:
        법정배제.append(("감면", rd.get("코드"), rd))
    for c in 소득_5:
        if c in 남은소득:
            법정배제.append(("소득", c, 남은소득[c]))
    # 순서 결합: 우선배제 → 법정배제 (이미 배제된 건 건너뜀)
    모두배제 = []
    배제된코드 = set()
    for 항목 in 우선배제:
        모두배제.append(항목)
        배제된코드.add(항목[1])
    for 항목 in 법정배제:
        if 항목[1] not in 배제된코드:
            모두배제.append(항목)
            배제된코드.add(항목[1])
    return 모두배제, 소득맵


def _apply_shortfall_exclusions(
    year, 모두배제, 소득맵, 코드표, min_tax_amt, after_tax, amounts,
    c118_2, 세율연도, months, 대상감면합계, 대상공제합계, 조정감
):
    # 미달액 채우기
    남은미달 = min_tax_amt - after_tax
    총소득배제 = 0
    총감면배제 = 0
    총공제배제 = 0
    배제내역목록 = []
    이월미공제목록 = []

    for 항목 in 모두배제:
        종류 = 항목[0]
        코드 = 항목[1]
        if 종류 == "소득":
            항목금액 = amounts.by_form_line().get(코드, 0)
            if 항목금액 <= 0 or 남은미달 <= 0:
                continue
            ct = 코드표.get(코드, {})
            # 이분 탐색: X만큼 추가 → corp_tax(base + 총소득배제 + X) - 남은 감면 - 남은 공제 ≥ min_tax_amt
            # X 상한 = 항목금액. 전부 배제해도 모자라면 항목 전부를 배제하고 남은 미달을 다음 항목으로 넘긴다.
            # mid=0이 조건을 만족하면 best=0(찾음). 못 찾았을 때만 항목금액 전부로 대체.
            lo, hi = 0, 항목금액
            best = 0
            found = False
            while lo <= hi:
                mid = (lo + hi) // 2
                시험세액 = corp_tax(max(0, c118_2 + 총소득배제 + mid), 세율연도, months)
                if 시험세액 - (대상감면합계 - 총감면배제) - (대상공제합계 - 총공제배제) >= min_tax_amt:
                    best = mid
                    found = True
                    hi = mid - 1
                else:
                    lo = mid + 1
            if not found:
                best = 항목금액
            if best <= 0:
                continue
            총소득배제 += best
            조정감["준비금" if 코드 == "105" else
                   "특별상각" if 코드 == "106" else
                   "익금불산입손금산입" if 코드 == "114" else
                   "비과세" if 코드 == "113" else
                   "소득공제"] += best
            처리 = {"105": "손금불산입(유보)", "106": "손금불산입(유보)",
                    "114": "익금산입·손금불산입", "113": "과세표준에 포함(적용 배제)",
                    "117": "과세표준에 포함(적용 배제)"}.get(코드, "")
            배제내역목록.append({"코드": 코드, "구분": 소득맵.get(코드, ct.get("구분", "")),
                                 "배제액": best, "처리": 처리})
            # 남은미달 재계산 (한 번만)
            현재세액 = corp_tax(max(0, c118_2 + 총소득배제), 세율연도, months)
            현재후 = 현재세액 - (대상감면합계 - 총감면배제) - (대상공제합계 - 총공제배제)
            남은미달 = max(0, min_tax_amt - 현재후)
        elif 종류 == "감면":
            rd = 항목[2]
            금액 = rd.get("amount", 0)
            if 금액 <= 0 or 남은미달 <= 0:
                continue
            배제액 = min(금액, 남은미달)
            총감면배제 += 배제액
            조정감["감면세액"] += 배제액
            ct = 코드표.get(코드, {})
            배제내역목록.append({"코드": 코드, "구분": ct.get("구분", ""),
                                 "배제액": 배제액, "처리": "소멸(이월 없음)"})
            남은미달 -= 배제액
        elif 종류 == "공제":
            cr = 항목[2]
            현재분 = cr.get("현재", 0)
            이월분 = sorted(cr.get("이월", []), key=lambda x: x[0], reverse=True)
            총공제금액 = 현재분 + sum(cf[1] for cf in 이월분)
            if 총공제금액 <= 0 or 남은미달 <= 0:
                continue
            # 당기분 먼저 배제
            배제액 = 0
            잔여 = 남은미달
            if 현재분 > 0:
                d = min(현재분, 잔여)
                배제액 += d
                잔여 -= d
                당기배제 = d
            else:
                당기배제 = 0
            이월배제내역 = []
            for cf in 이월분:
                if 잔여 <= 0:
                    break
                d = min(cf[1], 잔여)
                배제액 += d
                잔여 -= d
                이월배제내역.append((cf[0], d))
            if 배제액 > 0:
                총공제배제 += 배제액
                조정감["세액공제"] += 배제액
                ct = 코드표.get(코드, {})
                통합처리 = "이월(조세특례제한법 제144조)"
                # 배제내역: 당기+이월 합쳐서 한 줄 (이월_미공제는 연도별)
                배제내역목록.append({"코드": 코드, "구분": ct.get("구분", ""),
                                     "배제액": 배제액, "처리": 통합처리})
                if 당기배제 > 0:
                    이월미공제목록.append({"코드": 코드, "발생연도": year, "금액": 당기배제})
                for cy, amt in 이월배제내역:
                    이월미공제목록.append({"코드": 코드, "발생연도": cy, "금액": amt})
                남은미달 -= 배제액

    # ⑤ 조정 후
    adj_base = c118_2 + 총소득배제
    adj_tax = corp_tax(max(0, adj_base), 세율연도, months)
    adj_reductions = 대상감면합계 - 총감면배제
    adj_credits = 대상공제합계 - 총공제배제
    adj_after = adj_tax - adj_reductions - adj_credits
    조정 = {"과세표준": adj_base, "세율": _top_rate_for_base(adj_base, 세율연도, months),
            "산출세액": adj_tax, "감면세액": adj_reductions, "세액공제": adj_credits,
            "차감세액": adj_after}
    return 조정, 배제내역목록, 이월미공제목록


def _apply_exempt_credits(이월미공제, reductions, 코드표, 조정, after_tax, credits, year):
    적용제외감면 = 적용제외공제 = 0
    # ── 적용제외 ──
    for rd in reductions:
        코드 = rd.get("code", "")
        ct = 코드표.get(코드, {})
        if ct.get("묶음") == "제외감면":
            적용제외감면 += rd.get("amount", 0)
    차감세액 = (조정["차감세액"] if 조정 else after_tax)
    # 적용제외 공제의 한도와 이월(0.39.0): 조세특례제한법 제144조①에 적힌 공제(제10조 연구·인력개발비 등)는 납부할 세액이 없어 공제받지 못한 부분도 10년 이월.
    #   순서는 법인세법 제59조① — 감면, 이월되지 않는 공제, 이월되는 공제(이월분 먼저, 먼저 발생한 것부터 — 제144조②).
    #   외국납부(101)·재해손실(102)·동업기업 배분액(12D)은 종전처럼 한도 없이 차감(각 규정의 한도·이월은 따로 계산).
    _CARRY_EXEMPT = ("16A", "10D", "16B", "10A", "10B", "10C")
    남은세액 = max(0, 차감세액 - 적용제외감면)
    제외공제_적용 = {}
    이월미공제 = list(이월미공제 or [])
    for cr in credits:
        코드 = cr.get("code", "")
        ct = 코드표.get(코드, {})
        if ct.get("묶음") == "제외공제" and 코드 not in _CARRY_EXEMPT:
            amt = cr.get("current", 0) + sum(cf.get("amount", 0) for cf in (cr.get("carryforward") or []))
            적용제외공제 += amt
            제외공제_적용[코드] = amt
            남은세액 = max(0, 남은세액 - amt)
    for cr in credits:
        코드 = cr.get("code", "")
        if 코드표.get(코드, {}).get("묶음") != "제외공제" or 코드 not in _CARRY_EXEMPT:
            continue
        lots = sorted(((cf.get("year", 0), cf.get("amount", 0)) for cf in (cr.get("carryforward") or [])), key=lambda x: x[0]) + [(year, cr.get("current", 0))]
        used_total = 0
        for yr, amt in lots:
            used = min(남은세액, amt)
            남은세액 -= used
            used_total += used
            if amt - used > 0:
                이월미공제.append({"코드": 코드, "발생연도": yr, "금액": amt - used})
        적용제외공제 += used_total
        제외공제_적용[코드] = used_total
    적용제외차감후세액 = 남은세액
    return 적용제외감면, 적용제외공제, 적용제외차감후세액, 제외공제_적용, 이월미공제


def _excluded_amount(배제내역, 코드):
    배제 = 0
    for bn in 배제내역:
        if bn["코드"] == 코드:
            배제 = bn["배제액"]
            break
    return 배제


def _credit_form_rows(reductions, 코드표, 배제내역, credits, 제외공제_적용):
    # ── 별지8 ──
    별지8 = {}
    for rd in reductions:
        코드 = rd.get("code", "")
        if 코드 not in 코드표:
            continue
        ct = 코드표[코드]
        if ct["묶음"] in ("제외감면", "대상감면"):
            amount = rd.get("amount", 0)
            if ct["묶음"] == "제외감면":
                별지8[코드] = {"대상세액": amount, "감면세액": amount}
            else:
                배제 = _excluded_amount(배제내역, 코드)
                별지8[코드] = {"대상세액": amount, "감면세액": amount - 배제}
    for cr in credits:
        코드 = cr.get("code", "")
        if 코드 not in 코드표:
            continue
        ct = 코드표[코드]
        if ct["묶음"] in ("제외공제", "대상공제"):
            current = cr.get("current", 0)
            carryforward = cr.get("carryforward") or []
            이월합계 = sum(cf.get("amount", 0) for cf in carryforward)
            총공제 = current + 이월합계
            if ct["묶음"] == "제외공제":
                적용 = 제외공제_적용.get(코드, 총공제)
                별지8[코드] = {"대상세액": 총공제, "감면세액": 적용}
                if 적용 != 총공제 or 이월합계:
                    별지8[코드].update({"전기이월액": 이월합계, "당기발생액": current, "공제세액": 적용})
            else:
                배제 = _excluded_amount(배제내역, 코드)
                별지8[코드] = {"전기이월액": 이월합계, "당기발생액": current, "공제세액": 총공제 - 배제}
    return 별지8


def _minimum_tax_bases(net_income, amounts):
    # ── ② 감면 후 ──
    c101 = net_income
    c102 = amounts.income_add
    c103 = amounts.income_deduct
    c104 = c101 + c102 - c103
    c105 = amounts.reserve
    c106 = amounts.special_depreciation
    c107 = c104 + c105 + c106
    c108 = amounts.donation_excess
    c109 = amounts.donation_carryover
    c110_2 = c104 + c108 - c109  # ② 110
    c111 = amounts.loss_carryforward
    c112 = amounts.nontaxable
    c113 = amounts.nontaxable_mt
    c114 = amounts.exclusion_mt
    c115_2 = c110_2 - c111 - c112  # ② 115
    c116 = amounts.income_deduction
    c117 = amounts.income_deduction_mt
    c118_2 = c115_2 - c116  # ② 118

    # ③ 최저한세
    c110_3 = c107 + c108 - c109  # ③ 110
    c115_3 = c110_3 - c111 - c112 + c113 + c114  # ③ 115
    c118_3 = c115_3 - c116 + c117  # ③ 118
    return c118_2, c118_3


def min_tax_adjust(
    year, sme=True, grace_year=0, months=12, *,
    net_income, income_add, income_deduct,
    reserve=0, special_depreciation=0,
    donation_excess=0, donation_carryover=0,
    loss_carryforward=0, nontaxable=0, nontaxable_mt=0,
    exclusion_mt=0, income_deduction=0, income_deduction_mt=0,
    reductions=None, credits=None, exclusion_order=None, carry10=None,
):
    """최저한세 조정(조세특례제한법 제132조제1항, 시행령 제126조제5항, 미공제 이월 제144조).
    반환: {결과, 계산, 근거} — 도구에서 _ok로 감싼다.
    결과 키: 감면전_산출세액(감면 등을 모두 배제했을 때의 산출세액, corp_tax(max(0,③118), year, months)),
    감면전_산출세액 < 최저한세이면 server.py minimum_tax_adjustment가 판단에 "최저한세가 산출세액보다 큼" 항목을 추가."""
    amounts = _IncomeAdjustments(
        income_add=income_add, income_deduct=income_deduct, reserve=reserve,
        special_depreciation=special_depreciation, donation_excess=donation_excess,
        donation_carryover=donation_carryover, loss_carryforward=loss_carryforward,
        nontaxable=nontaxable, nontaxable_mt=nontaxable_mt, exclusion_mt=exclusion_mt,
        income_deduction=income_deduction, income_deduction_mt=income_deduction_mt
    )
    문제 = []
    _check_income_adjustments(amounts, 문제, sme, grace_year, months)
    # 2027 사업연도: 법인세법 제55조·조세특례제한법 제132조① 각 호 외의 부분(최저한세율)·시행령 제126조가 2027.1.1. 시행본에서 그대로 — 세율표는 늘리지 않고 2026 표로 계산
    세율연도 = min(year, VERIFIED_2027_TABLE_YEAR)
    코드표, 코드표_연도변경 = _code_table_for_year(year)
    reductions = reductions or []
    credits = credits or []
    코드표 = _adjust_credit_codes_for_2027(코드표, year, reductions, 문제, 코드표_연도변경, credits)
    codes_used, red_codes, cred_codes = _check_credit_codes(
        reductions, 코드표, 문제, credits, year, carry10, sme
    )
    _check_exclusion_order(exclusion_order, amounts, 문제, 코드표, red_codes, cred_codes)
    _check_nonnegative_amounts(amounts, 문제, reductions, credits)
    if 문제:
        fields = {}
        if any("코드표에 없는 코드" in x for x in 문제):     # 다시 부를 때 한 번에 맞히도록 이 연도 코드표를 함께
            빼기 = set(MINTAX_2027_UNSETTLED) if rate_applies("cit_minimum.revised_codes", year) else set()     # 2027에 계산을 거절하는 코드는 싣지 않음
            fields["허용값"] = {"reductions": {k: v["구분"] for k, v in 코드표.items() if v["묶음"] in ("제외감면", "대상감면") and k not in 빼기},
                          "credits": {k: v["구분"] for k, v in 코드표.items() if v["묶음"] in ("제외공제", "대상공제") and k not in 빼기}}
        return errors.input_error(*문제, **fields)

    c118_2, c118_3 = _minimum_tax_bases(net_income, amounts)

    # 산출세액
    base_tax = max(0, c118_2)
    calc_tax = corp_tax(base_tax, 세율연도, months)
    # 최저한세
    min_tax_amt = _min_tax_amount(c118_3, sme, grace_year, 세율연도, months)

    대상감면합계, 대상공제합계 = _subject_tax_totals(reductions, 코드표, credits)

    after_tax = calc_tax - 대상감면합계 - 대상공제합계
    미달 = after_tax < min_tax_amt

    조정감 = {"준비금": 0, "특별상각": 0, "익금불산입손금산입": 0, "소득공제": 0, "비과세": 0,
              "세액공제": 0, "감면세액": 0}
    조정 = None
    배제내역 = []
    이월미공제 = []

    if 미달:
        모두배제, 소득맵 = _ordered_exclusions(year, credits, reductions, 코드표, exclusion_order)
        조정, 배제내역, 이월미공제 = _apply_shortfall_exclusions(
            year, 모두배제, 소득맵, 코드표, min_tax_amt, after_tax, amounts,
            c118_2, 세율연도, months, 대상감면합계, 대상공제합계, 조정감
        )

    적용제외감면, 적용제외공제, 적용제외차감후세액, 제외공제_적용, 이월미공제 = _apply_exempt_credits(
        이월미공제, reductions, 코드표, 조정, after_tax, credits, year
    )

    별지8 = _credit_form_rows(reductions, 코드표, 배제내역, credits, 제외공제_적용)

    공제감면세액총계 = 적용제외감면 + 적용제외공제
    if 조정:
        공제감면세액총계 += 조정["감면세액"] + 조정["세액공제"]
    else:
        공제감면세액총계 += 대상감면합계 + 대상공제합계

    감면전_산출세액 = corp_tax(max(0, c118_3), 세율연도, months)
    결과 = {
        "최저한세_미달": 미달,
        "과세표준": {"감면후": c118_2, "최저한세": c118_3},
        "세율": {"감면후": _top_rate_for_base(c118_2, 세율연도, months),
                 "최저한세": _min_tax_rate(sme, grace_year, 세율연도) if (sme or grace_year) else _min_tax_top_rate(c118_3, 세율연도, months)},
        "산출세액": {"감면후": calc_tax, "최저한세": min_tax_amt},
        "최저한세": min_tax_amt,
        "감면전_산출세액": 감면전_산출세액,
        "감면세액": 대상감면합계,
        "세액공제": 대상공제합계,
        "감면후세액": after_tax,
        "조정감": 조정감,
        "조정": 조정,
        "차감세액": 조정["차감세액"] if 조정 else after_tax,
        "배제_내역": 배제내역,
        "이월_미공제": 이월미공제,
        "최저한세_적용제외": {"감면세액": 적용제외감면, "세액공제": 적용제외공제},
        "적용제외_차감후세액": 적용제외차감후세액,
        "별지8": 별지8,
        "공제감면세액_총계": 공제감면세액총계,
    }
    쓴_코드_변경 = [b for b in 코드표_연도변경 if b.split("(")[0] in codes_used]
    if 쓴_코드_변경:
        결과["연도별_적용대상_변경"] = {
            "내용": 쓴_코드_변경,
            "근거": "조세특례제한법 제132조①4호(사업연도 개시일 시행본) — 2019년 이전 개시분은 제99조의9·제121조의8·9·17·20·21 감면이 적용대상 아님, "
                    "제12조의2·제121조의22는 100% 감면 연도도 적용대상, 2018년 이전 개시분은 제6조 100% 감면·제7항 추가감면도 적용대상"
                    "(법률 제16009호·제16835호 부칙 제2조①)"}
    if rate_applies("cit_minimum.credit_form_note", year):
        결과["연도_주의"] = "세액공제(제132조①3호) 목록의 연도별 차이는 반영하지 않음 — 코드표는 2026.3.20. 개정 별지 제8호서식(갑) 기준"
    return 결과
