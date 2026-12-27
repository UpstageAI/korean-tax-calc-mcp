"""법인세 신고에 쓰는 퇴직연금·대손충당금·기부금·결손금 한도와 가산세·세액공제를 계산한다."""

from .. import errors
from ..rate_table import rate_applies, rate_bounds, rate_rows
from ..calc import won
from ..exact import exact as _x
from ..exact import round_won as _round
from .rates import YEAR


def pension(estimate, book_reserve, reserve_disallowed, deposits_end, prior_reserve, prior_disallowed, withdrawn, booked, dc_reserve=0):
    """퇴직연금부담금 조정(시행령 제44조의2④, 별지 제33호). 신고조정 기준.
    ⑥ 누적한도 = 추계액 − (장부 충당금 − DC 설정분 − 충당금 부인누계)
    ⑦ 이미 손금산입 = 기초 충당금 등 − 부인누계 − 기중 수령·해약
    ⑧ 한도 = ⑥ − ⑦, ⑨ 손금산입대상 = 기말 예치금 − ⑦, ⑩ = min(⑧, ⑨), ⑫ = ⑩ − 회사계상"""
    cum = estimate - (book_reserve - dc_reserve - reserve_disallowed)
    already = prior_reserve - prior_disallowed - withdrawn
    limit, target = cum - already, deposits_end - already
    allowed = max(0, min(limit, target))
    return {"누적한도": cum, "이미손금산입": already, "한도": limit, "손금산입대상": target, "손금산입범위": allowed,
            "조정": allowed - booked,  # 음수 = 손금불산입(유보), 양수 = 추가 손금산입(△유보, 신고조정)
            }


def bad_debt_allowance(receivables, loss_rate, set_amount, prior_disallowed=0):
    """대손충당금 한도(법인세법 제34조, 시행령 제61조②): 채권잔액 × max(1%, 대손실적률). 한도초과 손금불산입(유보).
    전기 한도초과액은 당기 충당금 환입으로 손금 추인(△유보, 총액법 가정)."""
    limit = won(receivables * max(0.01, loss_rate))
    return {"한도": limit, "한도초과(유보)": max(0, set_amount - limit), "전기초과 추인(△유보)": prior_disallowed}


def donation(base_income, carried_loss, special, general, special_carry=0, general_carry=0, sme=True, social_enterprise=False,
             year=None, carry_first=None, social_ratio=None):
    """기부금 손금산입 한도(법인세법 제24조). base_income=기준소득금액(기부금 손금산입 전 소득, 양도손익 제외).
    year=None(종전 호출): 결손금 차감 비중소 기준소득 80% 한도, 이월분 먼저, 사회적기업 20%.
    year 지정: 연도표 — 결손금 차감 한도는 2021 이후 개시 사업연도만(제13조 한도율 60%/80%, 그 전은 전액 차감),
    이월분 먼저 공제는 2019 사업연도부터(그 전은 당기분 먼저, 남은 한도에서 이월분), 사회적기업 일반한도율은 연도별(2017 이전 없음→10%, 2018~2025 20%, 2026~ 30%).
    carry_first·social_ratio: 신고일로 고른 값(도구가 filing_date·fy_end로 정함) — None이면 연도표."""
    _cf, _sr = carry_first, social_ratio
    if year is None:
        cap_ratio, carry_first = (1.0 if sme else 0.8), True
        social_ratio = YEAR[2018]["기부금_사회적기업_비율"] if _sr is None else (_sr or None)   # 종전 호출: 20%(2018~2025 표)
    else:
        y = YEAR[year]
        cap_ratio = loss_limit_ratio(year, sme) if y["기부금_결손금한도"] else 1.0
        carry_first, social_ratio = y["기부금_이월우선"], y["기부금_사회적기업_비율"]
        if _cf is not None:
            carry_first = _cf
        if _sr is not None:
            social_ratio = _sr or None
    loss = min(carried_loss, base_income * cap_ratio)

    def use(carry, cur, lim):
        if carry_first:
            c = min(carry, lim); return c, min(cur, lim - c)
        u = min(cur, lim); return min(carry, lim - u), u
    sp_limit = won(max(0, (base_income - loss) * 0.5))          # 한도는 원 단위로 먼저 확정 — 한도와 한도초과가 지출액과 맞도록
    sp_carry_used, sp_used = use(special_carry, special, sp_limit)
    gen_limit = won(max(0, (base_income - loss - sp_carry_used - sp_used) * (social_ratio if social_enterprise and social_ratio else 0.1)))
    gen_carry_used, gen_used = use(general_carry, general, gen_limit)
    return {"특례한도": won(sp_limit), "일반한도": won(gen_limit),
            "이월분 손금산입": won(sp_carry_used + gen_carry_used),
            "한도초과(기타사외유출)": won(special - sp_used + general - gen_used),
            "차기이월": {"특례": won(special - sp_used + special_carry - sp_carry_used), "일반": won(general - gen_used + general_carry - gen_carry_used)}}


def loss_limit_ratio(year, sme):
    """이월결손금 공제 한도(법인세법 제13조① 단서, 사업연도 개시일 기준): 중소기업 등 100%.
    그 외 — 2017 이전 80%, 2018 70%, 2019~2022 60%, 2023 이후 80% (법제처 efYd 2016~2025 원문 대조, 2026-09-30)."""
    if sme: return 1.0
    early, transition, reduced, restored = rate_rows("cit.loss_ratio")
    if year <= transition.start - 1:
        return early.value
    if year == transition.start:
        return transition.value
    return reduced.value if year <= restored.start - 1 else restored.value


def late_payment_penalty(tax, due, until, notice=False, pre2020=None):
    """납부지연가산세 일수분(국세기본법 제47조의4①1호, 영 제27조의4): 1일 1만분의 3 → 2019.2.12.부터 10만분의 25
    → 2022.2.15.부터 10만분의 22. 시행일 전 기간분은 종전 이율 — 부칙 원문 대조(법제처 2019.2.12.·2022.2.15. 시행본, 2026-11-15):
      대통령령 제29534호 부칙 제9조 "이 영 시행 전에 납부기한이 지났거나 환급받은 경우로서 이 영 시행 이후 납부 또는 부과하는 경우 … 이 영 시행일 전일까지의
      기간에 대한 이자율은 … 종전의 규정에 따른다", 대통령령 제32424호 부칙 제6조 "이 영 시행일 전의 기간분 … 종전의 규정 … 이 영 시행 이후의 기간분 … 개정규정"
    — 기간을 나눠 각각의 율 적용(calc_vat.late_payment_rate_segments). due=법정납부기한, until=납부일·고지일.
    일수 끝점(납세의무 성립일 기준 — pre2020=2020.1.1. 전 성립, None이면 due가 2020.1.1. 전인지로 봄):
      2020.1.1. 전 성립분: 구 제47조의4①1호 "납부기한의 다음 날부터 자진납부일 또는 납세고지일까지" — 끝날 포함(법률 제16097호 부칙 제11조).
      2020.1.1. 이후 성립분: 제47조의4①1호(법률 제16097호) "법정납부기한의 다음 날부터 납부일까지의 기간(납세고지일부터 납세고지서에 따른
        납부기한까지의 기간은 제외)" — 납부고지(notice=True)면 고지일 제외, 자진납부면 납부일 포함.
      until이 2026.7.1. 이후(법률 제21212호): "납부고지일(납부고지일 전에 납부한 경우에는 그 납부일)의 전날까지" — 끝날 제외.
      법정납부기한이 2027.1.1. 이후(법률 제22143호, 부칙 제5조①): "납부고지일의 전날(납부고지일 전에 납부한 경우에는 그 납부일)까지"
        — 자진납부는 납부일 포함, 납부고지는 고지일 전날까지."""
    from datetime import date as _d
    from datetime import timedelta

    from ..calc_vat import late_payment_rate_segments
    d0, b = _d.fromisoformat(due), _d.fromisoformat(until)
    if b < d0:
        raise ValueError(f"until={until}이 법정납부기한 due={due}보다 앞섬 — 납부일·고지일은 납부기한 이후 날짜")
    if pre2020 is None:
        pre2020 = not rate_applies("cit.penalty_accrual_proxy", d0)
    a = d0 + timedelta(days=1)
    days = max(0, (b - a).days + 1)
    if rate_applies("cit.penalty_notice_day", d0):
        if notice:
            days = max(0, days - 1)
    elif not pre2020 and (rate_applies("cit.penalty_exclude_last", b) or notice):
        days = max(0, days - 1)
    seg = late_payment_rate_segments(a.isoformat(), days) if days else []
    n = {r: k for k, r in seg}
    out = {"일수": days}
    if n.get(0.0003):
        out["0.03%일수"] = n[0.0003]
    out.update({"0.025%일수": n.get(0.00025, 0), "0.022%일수": n.get(0.00022, 0),
                "가산세": _round(sum(_x(tax) * _x(r) * k for k, r in seg))})
    return out


def accounting_correction_credit(correction_year, overpaid_tax, available_tax,
                                prior_amended_tax=0):
    """제58조의3 대상 과납액 한 건의 수정신고 우선공제와 사업연도별 이월."""
    first, last = rate_bounds("cit.correction_years")
    if not first <= correction_year <= last:
        raise errors.OutOfRange("경정 사업연도는 2021~2026년 지원")
    if not available_tax:
        raise ValueError("경정 사업연도부터 연속된 공제 전 법인세액을 입력")
    if any(type(amount) is not int or amount < 0
           for amount in (overpaid_tax, prior_amended_tax, *available_tax)):
        raise ValueError("세액은 0 이상의 정수(원)로 입력")
    limit = overpaid_tax // 5
    initial_credit = min(limit, prior_amended_tax)
    balance = overpaid_tax - initial_credit
    rows = []
    for year, tax in enumerate(available_tax, correction_year):
        credit = min(tax, limit, balance)
        rows.append({"사업연도": year, "기초잔액": balance, "공제전_법인세액": tax,
                     "공제액": credit, "공제후_법인세액": tax - credit,
                     "이월잔액": balance - credit})
        balance -= credit
    return {"사업연도별_한도": limit, "수정신고_우선공제": initial_credit,
            "수정신고_공제후세액": prior_amended_tax - initial_credit,
            "사업연도별": rows, "이월잔액": balance}
