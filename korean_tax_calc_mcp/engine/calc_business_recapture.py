"""가업상속공제 사후관리 최초 추징. 상속개시 당시 상속세 계산을 산입 전후로 비교한다."""
from datetime import date, timedelta
from fractions import Fraction

from . import calc_inhgift, calc_refund_interest
from .inputs import need
from .periods import period_end_excluding_first_day


# 기준일별 본문: (사후관리 연수, 기간별 추징률의 상한 연수(미만)·백분율, 근거).
_RULES = {
    2019: (10, ((7, 100), (8, 90), (9, 80), (10, 70)), "구 상증법 제18조제6항제1호, 구 시행령 제15조제13항"),
    2020: (7, ((5, 100), (7, 80)), "구 상증법 제18조제6항제1호, 구 시행령 제15조제15항"),
    2023: (5, (), "상증법 제18조의2제5항, 시행령 제15조제15항"),
}


def _applicable_rules(death, event, confirmed):
    need(2019 <= death.year <= 2026, "가업상속 사후관리 원문 범위는 2019~2026년 상속개시분입니다")
    cohort = 2023 if death.year >= 2023 else 2020 if death.year >= 2020 else 2019
    if confirmed is not None:
        need(cohort <= confirmed <= event.year, "confirmed_rules는 상속개시 당시 또는 이후 사유 발생일까지의 확인된 적용 규정이어야 합니다")
        return confirmed
    transition = ((death.year < 2020 <= event.year) or (death.year < 2023 <= event.year)
                  or (cohort == 2020 and death < date(2020, 2, 11))
                  or (cohort == 2023 and death < date(2023, 2, 28)))
    need(not transition, "개정 경계의 상속입니다. 부칙 적용례 원문 필요 — 해당 상속에 적용할 규정을 확인해 confirmed_rules에 넣으세요")
    return cohort


def _management_period(death, event, years, rules, facts):
    start, rate_end = death, event
    employment = facts.reason == "고용 요건 위반"
    if employment and rules != 2023:
        # 구법 제18조⑥1호라목은 각 연도 말, 마목은 전체기간의 누적 평균으로 위반을 판단한다.
        start = facts.employment_year_end
        need(start is not None and death <= start <= event, "구법 고용 요건은 상속이 개시된 과세기간·사업연도 말일(employment_year_end)이 필요합니다")
        if facts.longest_compliance_end is not None:
            rate_end = facts.longest_compliance_end
            need(start <= rate_end < event, "longest_compliance_end는 상속 과세기간·사업연도 말일부터 위반일 전까지입니다")
    else:
        need(facts.employment_year_end is None and facts.longest_compliance_end is None,
             "employment_year_end·longest_compliance_end는 구법 고용 요건 위반에만 입력합니다")
    last = period_end_excluding_first_day(start, 12 * years)
    if employment and (rules == 2023 or facts.longest_compliance_end is not None):
        need(event == last, "전체기간 고용 요건은 사후관리기간 전체의 평균으로 판단합니다. event_on에 기간 말일을 넣으세요")
    return start, last, rate_end


def business_recapture(original_args, before, death, due, facts, due_before_rollover=None):
    event, assessment = facts.event_on, facts.assessed_on
    need(death <= event, "event_on은 상속개시일 이후여야 합니다")
    need(assessment is None or assessment >= event, "assessed_on은 사유 발생일 이후여야 합니다")
    deduction = original_args["business_farm_deduction"]
    need(0 < deduction <= before["결과"]["상속공제_합계"], "business_farm_deduction에 실제 공제받은 가업상속공제액을 넣으세요")
    rules = _applicable_rules(death, event, facts.confirmed_rules)
    years, bands, basis = _RULES[rules]
    start, last, rate_end = _management_period(death, event, years, rules, facts)
    disposal = facts.reason == "자산 처분"
    need(disposal == (facts.disposal_ratio is not None), "disposal_ratio는 자산 처분일 때만 필수입니다(45%는 0.45)")
    ratio = Fraction(str(facts.disposal_ratio)) if disposal else Fraction(1)
    threshold = Fraction(40, 100)
    if rules != 2023:
        threshold = Fraction(10 if event <= period_end_excluding_first_day(death, 60) else 20, 100)
    if facts.justified:
        decision = "확인된 정당한 사유가 있음"
    elif event > last:
        decision = "사후관리기간 경과"
    elif disposal and ratio < threshold:
        decision = f"처분비율이 {float(threshold):.0%} 미만"
    else:
        decision = "추징 대상"
    rate = 0
    if decision == "추징 대상":
        rate = 100 if rules == 2023 else next(
            (percent for end_year, percent in bands if rate_end < period_end_excluding_first_day(start, end_year * 12)), None)
        need(rate is not None, "구법 추징률 표는 마지막 구간을 '미만'으로 정합니다. 만료일 당일에 적용할 율의 원문 필요")
    inclusion = int(deduction * ratio * rate / 100)
    original = before["결과"]
    revised = calc_inhgift.inheritance_tax(**original_args, recapture_inclusion=inclusion)["결과"] if inclusion else original
    extra = revised["산출세액"] - original["산출세액"]
    assessed = extra if facts.determined_tax is None else facts.determined_tax
    need(decision == "추징 대상" or assessed == 0, "추징 대상이 아닌 경우 determined_tax는 생략하거나 0이어야 합니다")
    days = max(0, (event - due).days) if rules != 2019 else None
    annual = calc_refund_interest.rate_per_thousand_on(assessment) if assessment else None
    interest = total = None
    notes = []
    if rules == 2019:
        notes.append("2019년 시행령의 이자상당액 산식 원문 필요")
        annual = None
    if not assessed or days == 0:
        interest = 0
    elif assessment is None:
        notes.append("부과 당시 이율을 적용하려면 assessed_on(상속세 부과일)이 필요")
    elif annual is None:
        if rules != 2019:
            notes.append(f"부과일이 이자율표 범위({calc_refund_interest.RATE_RANGE}) 밖입니다")
    elif days is not None:
        interest = assessed * annual * days // (365 * 1000)
        if assessment.year == 2027:
            notes.append("2027년 부과분은 국세기본법 시행규칙 제19조의3 이율의 개정 여부를 확인하세요")
    if interest is not None:
        total = assessed + interest
    if days and due_before_rollover is not None and due_before_rollover != due:
        notes.append(f"신고기한이 토·일·공휴일이라 {due_before_rollover.isoformat()}에서 {due.isoformat()}로 이월(국세기본법 제5조)된 날의 다음 날부터 셈 — 이월 전 기한으로 보면 일수가 {(due - due_before_rollover).days}일 많음")
    return {"판정": decision, "사유": facts.reason, "적용 규정 연도": rules, "사후관리 말일": last.isoformat(),
            "가업상속공제액": deduction, "기간별 추징률": rate / 100, "처분비율": facts.disposal_ratio,
            "과세가액 산입액": inclusion, "산입 전 과세가액": original["과세가액"], "산입 후 과세가액": revised["과세가액"],
            "산입 전 산출세액": original["산출세액"], "산입 후 산출세액": revised["산출세액"], "추가 산출세액": extra,
            "이자 계산 기준세액": assessed, "기준세액 근거": "입력한 추징 결정세액" if facts.determined_tax is not None else "추가 산출세액을 결정세액으로 가정",
            "신고기한": due.isoformat(), "이자 기산일": (due + timedelta(days=1)).isoformat() if days is not None else None,
            "사유 발생일": event.isoformat(), "이자 일수": days, "부과일": assessment.isoformat() if assessment else None,
            "부과일 연이율": annual / 1000 if annual is not None else None, "이자상당액": interest, "추징 합계": total,
            "근거": basis + ("·제16항, 국세기본법 시행령 제43조의3제2항 본문" if rules != 2019 else ""),
            "확인 필요": notes}
