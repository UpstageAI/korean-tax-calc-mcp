"""지급연도별 원천징수와 일용근로 세액, 납부지연·지급명세서 가산세를 계산한다."""

from datetime import timedelta

from ..calc_vat import late_payment_rate_segments
from ..errors import NoYearTable
from ..exact import exact as _x, floor_won as _floor
from ..periods import months_elapsed_counting_first_day as _civil_months_elapsed, same_day_years_later
from ..rate_table import rate_rows, rate_years
from ._data import income_value
from .rates import _NOYEAR, _y


def daily_worker_tax(daily_wage, year=_NOYEAR, work_days=1):
    """같은 일급을 한 번에 지급할 때 일별 국세를 더한 뒤 1천원 미만 소액부징수를 판단한다(제86조·제134조③).
    일용 근로소득공제(제47조②): 1일 10만(~2018) → 15만(2018.12.31. 개정, 2019.1.1. 시행)."""
    if type(work_days) is not int or work_days < 1:
        raise ValueError("근로일수(work_days)는 1 이상의 정수여야 합니다.")
    ded = income_value("income.daily_deduction", int(_y(year)))
    daily_tax = _floor(max(0, daily_wage - ded), 0.06, 0.45)
    payment_tax = daily_tax * work_days
    return payment_tax if payment_tax >= 1_000 else 0


def withholding_late_penalty(unpaid, days, start=None):
    """원천징수 등 납부지연가산세(국기법 제47조의5①): 3% + 일수분, 한도 10%(납부고지 전 기간 기준 — 2020.1.1.~ 고지 후 기간 포함 50%).
    일수분 이율: start(법정납부기한 다음 날) 주면 국기령 제27조의4 이율 변경일로 안분(1만분의 3 → 10만분의 25 → 10만분의 22)."""
    if start:
        daily = sum(_x(unpaid) * _x(r) * n for n, r in late_payment_rate_segments(start, days))
    else:
        daily = _x(unpaid) * _x(0.00022) * days
    return _floor(min(_x(unpaid) * _x(0.03) + daily, _x(unpaid) * _x(0.10)))


WL_AMEND_DATE = rate_rows("income_withholding.pre_notice")[0].start.isoformat()   # 법률 제21212호(2025.12.23.) 제47조의5 개정규정 시행일(부칙 제1조 단서)
# 법률 제22143호(2026.12.22.) — 제47조의5①2호 '납부고지일의 전날(고지 전 납부는 그 납부일)까지', 3호 '납부일까지 경과한 개월 수'.
# 부칙 제5조: 2호는 시행 이후 법정납부기한이 도래하는 경우부터, 3호는 시행 이후 지정납부기한이 도래하는 경우부터.
WL_2027_DATE = rate_rows("income_withholding.pre_notice_due")[0].start.isoformat()


def withholding_late_penalty_full(unpaid, due, until, notice_due=None, paid_on=None, dunning_fee=0, notice_amount=None, pre2020=False, old_pre_rule=False):
    """원천징수 등 납부지연가산세(국기법 제47조의5) — 납부고지 전후, 2026.7.1. 개정(법률 제21212호) 반영. 날짜는 date.
    until: 고지 없이 납부했으면 납부일, 납부고지가 있었으면 납부고지일(notice_due·paid_on 함께).
    고지 전(1호 3% + 2호 일수분, 합계 10% 한도): until이 2026.7.1. 이후면 개정 — 2호 '납부고지일(납부일)의 전날까지',
      그 전이면 종전 — 납부일까지(고지가 있으면 '납부고지일부터 납부고지서에 따른 납부기한까지' 제외라 고지일 전날까지).
    고지 후(지정납부기한 다음 날부터 납부일): 부칙 제4조 — 2026.6.30. 이전에 지정납부기한이 지났으면 종전(2호 일수분, ④ 5년),
      아니면 개정 3호(월 1만분의 67 × 경과 개월 수, ④ 5년 = 60개월) + 4호 독촉비용, ⑤ 고지서별·세목별 150만원 미만이면 고지 후분 없음.
    전체 한도 미납세액 50%. 1일 이율은 영 제27조의4(이율 변경일 안분, late_payment_rate_segments)."""
    new_pre = income_value("income_withholding.pre_notice", until) and not old_pre_rule      # old_pre_rule: 고지 전 일수를 종전 규정(납부일 포함)으로 — 걸친 경우의 비교 금액용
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
    due_2027 = income_value("income_withholding.pre_notice_due", due)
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
        old_post = not income_value("income_withholding.post_notice", notice_due)          # 부칙 제4조: 2026.6.30. 이전에 지정납부기한 경과
        out["고지후_규정"] = "종전" if old_post else "개정"
        고지세액 = notice_amount if notice_amount is not None else unpaid + _floor(pre)
        out["납부고지서_세액"] = 고지세액
        # ⑤ 소액 기준: 2020.1.1.~2021.12.31. 100만원 미만, 2022.1.1.부터 150만원 미만(법률 제18586호).
        # 부칙 제7조: 시행 전 100만원 이상 150만원 미만 체납분의 '그 미납기간에 대하여 납세의무가 성립한' 가산세는 종전 — 가산세는 1일마다
        # 성립(제21조②11호나목)하므로 2021.12.31.까지의 날만 종전(100만원 기준)으로 부과하고 2022.1.1.부터의 날은 150만원 기준으로 없음.
        old, revised = rate_rows("income_withholding.small_notice")
        cut = revised.start
        split = notice_due < cut and old.value <= 고지세액 < revised.value
        소액기준 = old.value if notice_due < cut else revised.value
        out["소액기준"] = 소액기준
        if 고지세액 < 소액기준:
            out["150만원미만_제외"] = True
        else:
            five = same_day_years_later(notice_due, 5)
            if split:
                out["소액기준_분할"] = "2021.12.31.까지 100만원 기준(종전, 법률 제18586호 부칙 제7조), 2022.1.1.부터 150만원 기준 — 2022.1.1. 이후 날은 가산세 없음"
                five = min(five, cut - timedelta(days=1))
            if old_post:
                pd = max(0, (min(paid_on, five) - notice_due).days)
                post = sum(u * _x(r) * n for n, r in late_payment_rate_segments((notice_due + timedelta(days=1)).isoformat(), pd))
                out["고지후_일수"] = pd
            else:
                include_paid = income_value("income_withholding.post_month_end", notice_due)
                last = paid_on if include_paid else paid_on - timedelta(days=1)
                out["고지후_끝날"] = "납부일" if include_paid else "납부일 전날"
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
    daily = rate_rows("income_withholding.daily_statement")[0]
    if daily_worker and (paid_on is None or paid_on >= daily.start.isoformat()):
        return _floor(amount, daily.value[1 if within_3m else 0])
    old, revised = rate_rows("income_withholding.statement")
    ordinary = old if due_date and due_date < revised.start.isoformat() else revised
    return _floor(amount, ordinary.value[1 if within_3m else 0])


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
WITHHOLDING_BUSINESS_2PCT_FROM = next(row.start for row in rate_rows("income_withholding.rates") if row.value["사업"] == 0.02)
# 지급연도 범위. 2027: 2027.1.1. 시행본의 제129조는 ①3호만 바뀌었고 나머지 호·②는 2026 시행본과 같음(시행본 대조 2026-12-24)
WITHHOLDING_YEARS = rate_years("income_withholding.rates")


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
    kind = WITHHOLDING_ALIASES.get(kind, kind)
    if kind in WITHHOLDING_BUSINESS_3PCT:
        return 0.03
    if kind not in WITHHOLDING_RATES:
        raise ValueError(f"입력 확인 필요 — 소득 종류 '{kind}'은(는) 지원하지 않음. 허용: {', '.join(withholding_kinds())}")
    return income_value("income_withholding.rates", int(year)).get(kind, WITHHOLDING_RATES[kind])


def withholding_tax(kind, amount, year=_NOYEAR):
    """분리 세율 원천징수세액(소득세분, 지방소득세 별도). 소득처분 배당 → '배당'(14%), 기타소득 처분 → '기타'(20%,
    필요경비 없음). 상여 처분은 기본세율 재정산(deemed_bonus_resettlement).
    한 소득자·한 번 지급분의 원천징수세액이 곧 국고에 내는 금액이라 10원 미만 버림(국고금 관리법 제47조제1항, 원천세과-240·법인22601-2481 — engine/rounding.py)."""
    return _floor(amount, withholding_rate(kind, year)) // 10 * 10
