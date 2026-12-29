"""branch_profits_tax(지점세) · emigration_exit_tax(국외전출세) — Claude 작성(2026-11-14).

조문 대조(법제처 DRF 연혁본, 각 연말 시행본):
  · 법인세법 제96조 — 2016(20160125)~2026(20260701) 연말 시행본 11개. 제2항제1호가목 문언(2019 시행본·2021 시행본), 제2항제4호 인용 조문
    (2020 시행본까지 국조법 제14조, 2021 시행본부터 제22조), 제3항 인용 세율(2018 시행본까지 제98조제1항제3호, 2019 시행본부터 제2호)만 바뀜.
  · 법인세법 제98조제1항 — 2016(20160125)·2018(20181101)·2019(20190101)·2026(20260701) 시행본: 인용 세율은 모두 100분의 20.
  · 법인세법 시행령 제134조 — 2016(20161129)~2026(20261001) 연말 시행본: 2021 시행본에서 '대차대조표'→'재무상태표'만 바뀜.
  · 소득세법 제118조의9~제118조의18 — 2017(20170701, 조문 없음)·2018(20180921)~2026(20260701) 연말 시행본, 2027.1.1. 시행 예정본(법률 제21221호),
    부칙 2016.12.20. 제14389호 제1조·제9조, 2017.12.19. 제15225호 제9조, 2018.12.31. 제16104호 제1조 단서·제13조, 2025.12.23. 제21221호 제1조제2호·제8조.
  · 소득세법 시행령 제178조의8~제178조의12 — 2018(20181023)·2020(20201210)·2026(20261001) 시행본, 부칙 2017.2.3. 제27829호 제1조, 2019.2.12. 제29523호 제8조.
"""
from __future__ import annotations

from datetime import date
from fractions import Fraction
from itertools import permutations
from math import ceil

from . import errors, verified2027
from .rate_table import rate_bounds, rate_rows, select_rate, known_rate
from .calc_deadline import month_end_plus, outside_note_for, roll
from .periods import period_end_excluding_first_day, same_day_years_later
from .inputs import numeric_bool_issue

# 끝수 규칙·근거는 engine/rounding.py 한 곳에 둔다(국고금 관리법 제47조, 시행령 제109조의2제1항).
from .rounding import ROUNDING_BASIS, ROUNDING_NOTE, pay_amount  # noqa: E402,F401

# ── 지점세 ────────────────────────────────────────────────────────────────────

STAT_RATE = rate_rows("intl_transfer.branch_rate")[0].value   # 법인세법 제96조③ → 제98조①3호(2016~2018 시행본)·①2호(2019~2026 시행본) — 모두 100분의 20


def _bp_labels(year: int) -> dict:
    return known_rate("intl_transfer.branch_labels", ceil(year)).value


def branch_profits_tax(year: int, pe_income: int, corporate_tax: int, credits_reductions: int = 0, penalties_additional: int = 0,
                       local_income_tax: int = 0, thin_cap_disallowed: int = 0, capital_begin: int = 0, capital_end: int = 0,
                       untaxed_retained_prior: int = 0, treaty_allows_branch_tax: bool = False, treaty_branch_rate: float | None = None,
                       residence_country_taxes_korean_branches: bool = True, treaty_basis: str = "소득금액",
                       remitted_profit: int | None = None, prior_year_taxable: int | None = None, pe_closed: bool = False) -> dict:
    first, last = rate_bounds("intl_transfer.branch_labels")
    if not first <= year <= last:   # 2027: 제96조·제98조제1항제2호·영 제134조가 2027.1.1. 시행본에서 그대로
        raise errors.OutOfRange("year는 2016~2027")
    for k, v in (("corporate_tax", corporate_tax), ("credits_reductions", credits_reductions), ("penalties_additional", penalties_additional),
                 ("local_income_tax", local_income_tax), ("thin_cap_disallowed", thin_cap_disallowed)):
        if v < 0:
            raise ValueError(f"{k}는 0 이상(원)")
    if treaty_basis not in ("소득금액", "송금액"):
        raise ValueError("treaty_basis는 '소득금액' 또는 '송금액'")
    if treaty_branch_rate is not None and not 0 <= treaty_branch_rate <= 1:
        raise ValueError("treaty_branch_rate는 0~1 사이 소수(예: 0.05)")
    lab = _bp_labels(year)
    basis = ["법인세법 제96조제1항·제2항·제3항", "법인세법 시행령 제134조"]
    limits = ["조세조약이 지점세를 허용하는지, 조약 세율·과세 기준(소득금액·송금액)은 입력값을 그대로 씀 — tax_treaty(조문 MCP)로 해당 국가 조약의 지점세 조항을 확인",
              "제96조제1항 단서(거주지국이 그 나라에 있는 우리나라 법인의 국외사업장에 추가 과세하지 않으면 제외)는 입력값 residence_country_taxes_korean_branches로만 판정",
              "미과세누적유보소득(시행령 제134조제3항)은 직전 사업연도 종료일 현재 금액을 입력받음 — 도구가 과거 연도 합계를 다시 계산하지 않음",
              ROUNDING_NOTE]
    if not treaty_allows_branch_tax:
        return {"결과": {"지점세": 0, "과세 여부": "과세 안 함", "사유": "제96조제1항은 '조세조약에 따라' 추가 납부 — 조약이 지점세를 허용하지 않는다고 입력됨"},
                "근거": "법인세법 제96조제1항", "연도별": lab, "한계": limits}
    if not residence_country_taxes_korean_branches:
        return {"결과": {"지점세": 0, "과세 여부": "과세 안 함", "사유": "제96조제1항 단서 — 거주지국이 그 나라에 있는 우리나라 법인의 국외사업장에 추가 과세하지 않는다고 입력됨"},
                "근거": "법인세법 제96조제1항 단서", "연도별": lab, "한계": limits}
    rate = known_rate("intl_transfer.branch_rate", ceil(year)).value if treaty_branch_rate is None else treaty_branch_rate
    rate_src = lab["세율 인용"] if treaty_branch_rate is None else "조세조약 세율(입력값, 제96조제3항 후단)"
    if pe_closed:
        capital_end = 0   # 시행령 제134조⑥ 의제사업연도 종료일 자본금상당액 0
    calc = {}
    if treaty_basis == "송금액":
        if remitted_profit is None or prior_year_taxable is None:
            raise ValueError("송금액 기준이면 remitted_profit(실제 송금 이윤)과 prior_year_taxable(직전 사업연도 과세대상소득금액)이 필요")
        if remitted_profit < 0 or prior_year_taxable < 0:
            raise ValueError("remitted_profit·prior_year_taxable은 0 이상")
        within = min(remitted_profit, prior_year_taxable)
        over = max(0, remitted_profit - prior_year_taxable)
        over_taxed = min(over, max(0, untaxed_retained_prior))
        base = within + over_taxed
        calc = {"실제 송금 이윤": remitted_profit, "직전 사업연도 과세대상소득금액": prior_year_taxable, "초과 송금액": over,
                "초과분 중 과세(미과세누적유보소득 한도)": over_taxed, "과세대상 송금액": base}
        basis.append("법인세법 시행령 제134조제5항" + ("·제7항" if pe_closed else ""))
        limits.append("송금액 기준: 실제로 송금되는 이윤에 조약 세율을 적용한다는 회신(재국조46017-216, 2001.12.29.)은 있으나, 직전 사업연도 과세대상소득금액을 넘는 송금액을 "
                      "미과세누적유보소득 한도로 과세하는 시행령 제134조제5항 산식을 다룬 해석례는 근거 없음 — 국세법령정보시스템 검색('지점세 송금액 직전 사업연도 과세대상소득금액 초과', 2026-11-15), "
                      "서면질의 필요. 이 도구는 문언 그대로 계산")
        if pe_closed:
            limits.append("의제사업연도는 미송금 이윤 상당액을 종료일에 전액 송금한 것으로 봄(시행령 제134조제7항) — remitted_profit에 포함해 넣어야 함")
    else:
        tax_item1 = corporate_tax - credits_reductions + penalties_additional
        a = pe_income - tax_item1 - local_income_tax - thin_cap_disallowed
        inc = max(0, capital_end - capital_begin)
        dec = max(0, capital_begin - capital_end)
        if pe_income < 0:
            loss = -pe_income
            excess = dec - loss
            base = min(excess, max(0, untaxed_retained_prior)) if excess > 0 else 0
            calc = {"결손금": loss, "자본금상당액감소액": dec, "감소액 중 결손금 초과분": max(0, excess), "과세대상소득금액": base}
            basis.append("법인세법 시행령 제134조제4항")
        else:
            neg = max(0, -untaxed_retained_prior)
            neg_used = min(neg, max(0, a - inc))
            reinvest = inc + neg_used
            add = min(dec, max(0, untaxed_retained_prior))
            base = max(0, a - reinvest + add)
            calc = {"각 사업연도 소득금액": pe_income,
                    "제2항제1호 법인세 등": tax_item1, "제2항제2호 법인지방소득세": local_income_tax,
                    f"제2항제4호 {lab['과소자본 손금불산입']} 손금불산입액": thin_cap_disallowed,
                    "자본금상당액증가액": inc, "미과세누적유보소득(음수) 공제액": neg_used, "제2항제3호 재투자 등 공제 합계": reinvest,
                    "자본금상당액감소액 합산액(미과세누적유보소득 한도)": add, "과세대상소득금액": base}
        if pe_closed:
            basis.append("법인세법 시행령 제134조제6항")
    tax = int(Fraction(int(base)) * Fraction(str(rate)))   # 과세표준 1원 미만·세액 원 미만 버림
    return {"결과": {"지점세": tax, "납부할 금액(10원 미만 버림)": pay_amount(tax), "과세대상 금액": int(base), "세율": rate, "세율 근거": rate_src, "과세 기준": treaty_basis, "과세 여부": "과세"},
            "계산": calc, "근거": "·".join(basis) + f"·{lab['세율 인용'] if treaty_branch_rate is None else '조세조약'}",
            "연도별": lab, "한계": limits,
            "다음 단계": ["조문 MCP tax_treaty(country=거주지국, keyword='지점')로 조약의 지점세·세율 확인", "법인세 산출세액은 corporate_tax로 먼저 계산"]}


# ── 국외전출세 ─────────────────────────────────────────────────────────────────

BASIC_DED = 2_500_000          # 제118조의10④ 연 250만원 (2018~2026 시행본 같음)
_PROGRESSIVE = rate_rows("intl_transfer.exit_progressive")[0]
_PROG_START = _PROGRESSIVE.start  # 2018.12.31. 제16104호 부칙 제1조·제13조① — 이후 출국분부터 누진(3억 이하 20%, 초과 25%)
_SME_PROG_START = rate_bounds("intl_transfer.exit_sme_progressive")[0]  # 같은 부칙 제1조 단서 — 중소기업 주식등 부분은 2020.1.1. 시행
# 2025.12.23. 법률 제21221호 부칙 제1조제2호(제118조의9~제118조의18: 2027.1.1. 시행)·제8조("2027년 1월 1일 이후 거주자가 출국하는 경우부터 적용").
# 2027.1.1. 시행 예정본(법제처 2026-11-15 조회, 원자료 raw_wp2) 대조:
#   · 제118조의9제1항: 대상에 제94조제1항제3호다목 주식등(국외주식등)을 더함. 대주주 판정(제2호)에서는 다목 주식등을 뺌.
#   · 제118조의11: 제1호 제94조제1항제3호가목·나목, 제4호다목·라목 주식등 — 3억원 이하 20%, 초과 6천만원 + 초과액 25%(종전과 같음)
#                  제2호 제94조제1항제3호다목 주식등 — 중소기업 주식등 10%, 그 밖의 주식등 20%.
#   · 제118조의10제2항~제5항은 그대로(연 250만원 공제), 제118조의12~제118조의18은 '국외전출자 국내주식등' → '국외전출자 주식등' 용어만.
#   · 시행령 제178조의8제2항(대통령령 제36129호, 2026.2.27., 2027.1.1. 시행): 국외주식등 중 ① 출국 당시 양도가액 합계 5억원 이하인 것,
#     ② 외국인근로자가 소유한 것, ③ 그 배우자·20세 이하 직계비속이 외국인근로자의 국내 근로 시작 전에 취득한 것은 대상에서 뺌.
#     제178조의9제2항제3호: 국외주식등 시가는 제178조의3에 따라 산정.
_FOREIGN = rate_rows("intl_transfer.exit_foreign")[0]
_NEW_START = _FOREIGN.start
_FIRST, _LAST = rate_bounds("intl_transfer.exit_supported")      # 2027.1.1. 시행 예정본까지 대조 — 그 뒤 출국분은 계산하지 않음
_FOREIGN_FLOOR = _FOREIGN.value["floor"]    # 시행령 제178조의8제2항제1호


def _prog(base: int, rule=_PROGRESSIVE.value) -> int:
    """제118조의11(2019.1.1. 이후 출국분): 3억원 이하 20%, 초과 6천만원 + 초과액×25%."""
    if base <= rule["threshold"]:
        return base * rule["lower_pct"] // 100
    return rule["base_tax"] + (base - rule["threshold"]) * rule["upper_pct"] // 100


def _d(s, name):
    try:
        return date.fromisoformat(str(s))
    except ValueError:
        raise ValueError(f"{name}={s!r} — YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)")


def _split_tax(groups: list) -> dict:
    """세율이 다른 묶음의 과세표준·세액. groups = [(이름, 양도소득금액, 세액함수)] — 앞에 둔 묶음부터 연 250만원을 공제(기본 결과).
    양도차손은 다른 세율 묶음의 양도소득금액 비율로 나눠 공제(제118조의18제1항 → 제102조제2항, 시행령 제167조의2제1항제2호).
    연 250만원(제118조의10제4항)을 어느 묶음에서 먼저 빼는지는 문언이 없어 순서별 세액 범위를 함께 돌려준다."""
    pos = [(n, g, f) for n, g, f in groups if g > 0]
    loss = sum(-g for _, g, _ in groups if g < 0)
    total = sum(g for _, g, _ in pos)
    if not pos or loss >= total:
        return {"과세표준": 0, "산출세액": 0, "묶음": [], "범위": None, "차손": loss}
    net = [(n, Fraction(g) * (total - loss) / total, f) for n, g, f in pos]

    def run(order):
        left, rows, tax = Fraction(BASIC_DED), [], 0
        for n, g, f in order:
            d = min(left, g)
            left -= d
            b = int(g - d)          # 과세표준 1원 미만 버림
            x = f(b)
            rows.append({"구분": n, "양도소득금액(차손 통산 후)": int(g), "기본공제": int(d), "과세표준": b, "세액": x})
            tax += x
        return rows, tax

    rows, tax = run(net)
    alts = sorted({run(list(o))[1] for o in permutations(net)}) if len(net) > 1 else [tax]
    return {"과세표준": sum(r["과세표준"] for r in rows), "산출세액": tax, "묶음": rows,
            "범위": {"최소": alts[0], "최대": alts[-1]} if alts[0] != alts[-1] else None, "차손": loss}


def _refund(d, event, reason, deferred, result, amount):
    within = same_day_years_later(d, 5)
    out = {"사유": reason, "사유 발생일": event.isoformat(), "5년 만료일": within.isoformat(),
           "근거": "소득세법 제118조의17제1항·제2항"}
    key = "납부유예 취소액" if deferred else "환급액"
    if event > within or result["납세의무"] != "있음":
        out.update({key: 0, "신청기한": None, "환급가산금 가산": False,
                    "판정": "출국일부터 5년 경과" if event > within else "국외전출세 납세의무 없음"})
        if event > within and reason == "재입국" and result["납세의무"] == "있음":
            rule = rate_rows("intl_transfer.exit_return_basis")[0]
            if event >= rule.start:
                out["실제 양도 시 취득가액 안내"] = (
                    f"{rule.source}. 국외전출세를 납부하고 5년 후 재입국한 거주자가 실제 양도할 때 "
                    "양도가액이 출국 때 양도가액 이상이면 출국 때 양도가액을 취득가액으로 함 — "
                    "stock_capital_gains_tax의 exit_* 입력으로 계산")
            else:
                out["실제 양도 시 취득가액 안내"] = (
                    f"재입국일 {event.isoformat()} — {rule.source}는 {rule.start.isoformat()} 이후 재입국분부터라 "
                    "실제 양도할 때 취득가액은 제97조제1항(실지거래가액)")
        return out

    end = same_day_years_later(event, 1)
    out.update({"신청기한": roll(end)["날짜"].isoformat(), "신청인": "상속인" if reason == "상속" else "국외전출자"})
    if note := outside_note_for(end):
        out["기한 확인"] = note
    if event > _LAST:
        out.update({key: None, "판정": "사유 발생일 시행본 확인 필요. 신청기한은 마지막 대조본 기준"})
        return out
    penalty_rule = select_rate("intl_transfer.exit_refund_penalty", event)
    # 제3항은 '납부한 세액을 환급하는 경우'에 한정한다.
    excluded = result["보유현황 미신고 가산"] if penalty_rule and not deferred else 0
    if amount is None:
        amount = result["납부할 세액(감면·공제 전)"] if deferred else result["납부할 금액(10원 미만 버림)"]
        out["계산 전제"] = "입력한 대상 주식 전부에 사유가 발생했고 별도 감면·공제 없이 전액 유예 또는 납부한 경우"
    elif not 0 <= amount <= result["납부할 세액(감면·공제 전)"]:
        raise ValueError("refund_tax_amount는 0 이상, 입력한 주식의 출국 때 산출세액과 가산액 합계 이하여야 함")
    exclusion_from = rate_bounds("intl_transfer.exit_refund_penalty")[0]
    if not deferred and result["보유현황 미신고 가산"] and event < exclusion_from <= roll(end)["날짜"]:
        out["시행 전후 신청"] = ("표시 금액은 사유 발생일 기준. 법률 제18578호 부칙 제1조에 별도의 환급 적용례가 없어 "
                           "시행 전 사유로 시행 후 신청·환급하는 경우 가산액 제외 여부 확인 필요")
    out.update({key: max(0, amount - excluded), "가산액 환급 제외": min(amount, excluded),
                "환급가산금 가산": not deferred and reason == "재입국" and amount > excluded,
                "근거": out["근거"] + ("·제3항·제4항, " + penalty_rule.source if penalty_rule else "·제3항(종전)")})
    return out


def reentry_acquisition_price(departure_date: str, reentry_date: str, transfer_date: str, transfer_price, acquisition_price,
                              exit_transfer_price, exit_tax_paid) -> tuple[int, dict]:
    """소득세법 제118조의17제5항(법률 제22151호 신설, 부칙 제15조: 2027.1.1. 이후 재입국분부터) — 쓸 취득가액과 판단 한 줄.

    국외전출세(제118조의15)를 납부한 국외전출자가 출국일부터 5년 후 재입국해 거주자로서 실제 양도하고,
    실제 양도가액이 출국 때 양도가액(제118조의10제1항) 이상이면 출국 때 양도가액을 취득가액으로 한다(제97조제1항에도 불구하고).
    """
    if transfer_price is None or acquisition_price is None:
        raise ValueError("exit_* 입력(재입국 후 양도의 취득가액 조정)은 transfer_price·acquisition_price와 함께 — gain만으로는 계산하지 않음")
    if exit_transfer_price is None or exit_tax_paid is None or not departure_date or not reentry_date:
        raise ValueError("exit_departure_date·exit_reentry_date·exit_transfer_price·exit_tax_paid를 함께 입력")
    d = _d(departure_date, "exit_departure_date")
    back = _d(reentry_date, "exit_reentry_date")
    sold = _d(transfer_date, "transfer_date")
    if back <= d:
        raise ValueError("exit_reentry_date는 exit_departure_date 뒤여야 함")
    if sold < back:
        raise ValueError("transfer_date가 재입국일 전 — 제118조의17제5항은 재입국한 거주자의 양도(출국 중 양도는 emigration_exit_tax_after_sale)")
    rule = rate_rows("intl_transfer.exit_return_basis")[0]
    within = same_day_years_later(d, 5)
    base = {"항목": "취득가액(재입국 후 양도)", "근거": "소득세법 제97조제1항·제118조의17제5항, 법률 제22151호 부칙 제15조"}
    if back < rule.start:
        why = f"재입국일 {back.isoformat()} — 제118조의17제5항은 {rule.start.isoformat()} 이후 재입국분부터(부칙 제15조)"
    elif back <= within:
        why = (f"재입국일 {back.isoformat()}이 출국일부터 5년({within.isoformat()}까지) 안 — 제5항 대상 아님. "
               "양도 없이 재입국했으면 제118조의17제1항제1호 환급 대상")
    elif not exit_tax_paid:
        why = "국외전출세를 납부하지 않음(납부유예 중 등) — 제5항은 제118조의15에 따라 납부한 국외전출자만"
    elif transfer_price < exit_transfer_price:
        why = f"실제 양도가액 {transfer_price:,}원이 출국 때 양도가액 {exit_transfer_price:,}원보다 낮음 — 제5항 대상 아님"
    else:
        return exit_transfer_price, {**base, "결론": (
            f"출국 때 양도가액 {exit_transfer_price:,}원을 취득가액으로 함(실제 취득가액 {acquisition_price:,}원 대신). "
            f"출국일 {d.isoformat()}, 재입국일 {back.isoformat()}(5년 만료 {within.isoformat()} 뒤), 실제 양도가액이 출국 때 양도가액 이상")}
    return acquisition_price, {**base, "결론": why + f" — 실제 취득가액 {acquisition_price:,}원(제97조제1항)"}


def emigration_exit_tax(departure_date: str, residence_years_in_10: float, major_shareholder: bool, holdings: list,
                        holdings_reported: bool = True, unreported_face_value: int = 0, manager_reported: bool = False,
                        foreign_worker_exempt: bool = False, refund_reason: str | None = None,
                        refund_event_date: str | None = None, deferred: bool = False, refund_tax_amount: int | None = None) -> dict:
    d = _d(departure_date, "departure_date")
    departure = _departure_tax(d, residence_years_in_10, major_shareholder, holdings, holdings_reported,
                               unreported_face_value, manager_reported, foreign_worker_exempt)
    if refund_reason is None and refund_event_date is None and not deferred and refund_tax_amount is None:
        return departure
    if refund_reason not in ("재입국", "증여", "상속") or refund_event_date is None:
        raise ValueError("refund_reason(재입국·증여·상속)과 refund_event_date(사유 발생일)를 함께 입력")
    event = _d(refund_event_date, "refund_event_date")
    if event < d:
        raise ValueError("refund_event_date는 출국일 이후여야 함")
    for holding, row in zip(holdings, departure.get("종목", [])):
        if row.get("대상") != "제외" and holding.get("sale_date") and _d(holding["sale_date"], "sale_date") <= event:
            raise ValueError("환급 사유 발생 전에 양도한 종목이 있음. 입력 전체에 대한 환급을 계산할 수 없음")
    departure["결과"]["재전입 등 환급 계산"] = _refund(d, event, refund_reason, deferred, departure["결과"], refund_tax_amount)
    return departure


def _departure_tax(d, residence_years_in_10, major_shareholder, holdings, holdings_reported,
                   unreported_face_value, manager_reported, foreign_worker_exempt):
    if d < _FIRST:
        return {"결과": {"납세의무": "없음", "사유": "국외전출세(소득세법 제118조의9~제118조의18)는 2018.1.1. 이후 출국하는 경우부터 적용(2016.12.20. 법률 제14389호 부칙 제1조·제9조)"},
                "근거": "소득세법 부칙(2016.12.20. 제14389호) 제1조·제9조"}
    if select_rate("intl_transfer.exit_supported", d) is None:
        raise errors.OutOfRange("2028.1.1. 이후 출국분은 계산하지 않음 — 2027.1.1. 시행 예정본(법률 제21221호·대통령령 제36129호)까지만 대조")
    if not holdings:
        raise ValueError("holdings에 출국 당시 소유한 국내주식등을 1건 이상 넣어야 함")
    reasons = []
    if residence_years_in_10 < 5:
        reasons.append(f"출국일 10년 전부터 출국일까지 국내 주소·거소 기간 합계 {residence_years_in_10}년 — 5년 미만(제118조의9제1항제1호)")
    if not major_shareholder:
        reasons.append("출국일이 속하는 연도의 직전 연도 종료일 현재 대주주가 아님(제118조의9제1항제2호, 시행령 제178조의8 → 제167조의8제1항)")
    if reasons:
        return {"결과": {"납세의무": "없음", "사유": reasons}, "근거": "소득세법 제118조의9제1항"}
    foreign_rule = select_rate("intl_transfer.exit_foreign", d)
    new = foreign_rule is not None
    notes, limits = [], []
    foreign_mv = 0
    for i, h in enumerate(holdings):
        issue = numeric_bool_issue(h, ("market_value", "acquisition_cost"), f"holdings[{i}]")
        if issue:
            raise ValueError(issue)
        if h.get("foreign"):
            try:
                foreign_mv += int(h["market_value"])
            except (KeyError, TypeError, ValueError):
                raise ValueError(f"holdings[{i}]에 market_value(출국일 시가)와 acquisition_cost(필요경비)를 원 단위로")
    foreign_in = new and foreign_mv > foreign_rule.value["floor"] and not foreign_worker_exempt
    if foreign_mv and not new:
        notes.append("국외주식등(제94조제1항제3호다목)은 2027.1.1. 이후 출국분부터 대상(법률 제21221호 부칙 제8조) — 이 출국일에는 계산에서 뺌")
    elif foreign_mv and not foreign_in:
        notes.append("국외주식등 제외 — " + ("외국인근로자 등이 소유한 국외주식등(시행령 제178조의8제2항제2호·제3호, 입력값)" if foreign_worker_exempt else
                                       f"출국 당시 국외주식등 양도가액 합계 {foreign_mv:,}원이 5억원 이하(시행령 제178조의8제2항제1호)"))
    rows, price, cost = [], 0, 0
    gains = {"일반": 0, "중소": 0, "국외중소": 0, "국외일반": 0}
    for i, h in enumerate(holdings):
        try:
            mv, ac = int(h["market_value"]), int(h["acquisition_cost"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"holdings[{i}]에 market_value(출국일 시가)와 acquisition_cost(필요경비)를 원 단위로")
        if mv < 0 or ac < 0:
            raise ValueError(f"holdings[{i}] 금액은 0 이상")
        sme, foreign = bool(h.get("sme", False)), bool(h.get("foreign", False))
        g = mv - ac
        row = {"종목": h.get("name", f"{i + 1}"), "양도가액(출국일 시가)": mv, "필요경비": ac, "양도소득금액": g, "중소기업": sme}
        if foreign:
            row["국외주식등"] = True
            if not foreign_in:
                row["대상"] = "제외"
                rows.append(row)
                continue
        rows.append(row)
        price += mv
        cost += ac
        gains[("국외중소" if sme else "국외일반") if foreign else ("중소" if sme else "일반")] += g
    if not any(r.get("대상") != "제외" for r in rows):
        return {"결과": {"납세의무": "없음", "사유": notes}, "종목": rows, "근거": "소득세법 제118조의9제1항, 시행령 제178조의8제2항"}
    gain = price - cost
    progressive = select_rate("intl_transfer.exit_progressive", d)
    sme_progressive = select_rate("intl_transfer.exit_sme_progressive", d)
    flat = select_rate("intl_transfer.exit_flat", d)

    def progressive_tax(base):
        return _prog(base, progressive.value)

    if progressive is None:
        sp = _split_tax([("주식등", gain, lambda b: b * flat.value // 100)])
        regime = "2018.1.1.~2018.12.31. 출국분 — 과세표준의 100분의 20(2018 시행본 제118조의11)"
        single_rate = flat.value / 100
    elif sme_progressive is None and gains["중소"] != 0:
        # 2019년 출국분: 중소기업 주식등은 종전 20%, 그 밖의 주식등은 누진(부칙 제1조 단서)
        sp = _split_tax([("그 밖의 주식등(3억원 이하 20%·초과 25%)", gains["일반"], progressive_tax), ("중소기업 주식등(20%)", gains["중소"], lambda b: b * flat.value // 100)])
        regime = "2019.1.1.~2019.12.31. 출국분 — 중소기업 주식등은 100분의 20, 그 밖의 주식등은 3억원 이하 20%·초과 25%(2018.12.31. 제16104호 부칙 제1조 단서)"
        gen_base = next((r["과세표준"] for r in sp["묶음"] if r["구분"].startswith("그 밖")), 0)
        single_rate = progressive.value["lower_pct"] / 100 if gen_base <= progressive.value["threshold"] else None
    elif new and (gains["국외중소"] != 0 or gains["국외일반"] != 0):
        sp = _split_tax([("제118조의11제1호 주식등(3억원 이하 20%·초과 25%)", gains["일반"] + gains["중소"], progressive_tax),
                         ("제2호나목 국외 그 밖의 주식등(20%)", gains["국외일반"], lambda b: b * foreign_rule.value["other_pct"] // 100),
                         ("제2호가목 국외 중소기업 주식등(10%)", gains["국외중소"], lambda b: b * foreign_rule.value["sme_pct"] // 100)])
        regime = ("2027.1.1. 이후 출국분 — 제94조제1항제3호가목·나목, 제4호다목·라목 주식등은 3억원 이하 20%·초과 25%, "
                  "같은 항 제3호다목 주식등은 중소기업 10%·그 밖 20%(법률 제21221호 제118조의11, 부칙 제8조)")
        single_rate = None
    else:
        sp = _split_tax([("주식등", gain, progressive_tax)])
        regime = (("2019.1.1. 이후 출국분" if sme_progressive is None else "2020.1.1. 이후 출국분" if not new else "2027.1.1. 이후 출국분(법률 제21221호)")
                  + " — 3억원 이하 20%, 초과 6천만원 + 초과액×25%(제118조의11)")
        single_rate = progressive.value["lower_pct"] / 100 if sp["과세표준"] <= progressive.value["threshold"] else None
    base, tax = sp["과세표준"], sp["산출세액"]
    if len(sp["묶음"]) > 1 or (sp["차손"] and len([g for g in gains.values() if g]) > 1):
        notes.append("세율이 다른 주식등의 양도차손은 다른 세율 주식등의 양도소득금액 비율로 나눠 공제(제118조의18제1항이 준용하는 제102조제2항, 시행령 제167조의2제1항제2호)")
    if sp["범위"]:
        limits.append("세율이 다른 주식등이 섞일 때 연 250만원(제118조의10제4항)을 어느 쪽에서 먼저 빼는지 — 근거 없음(제118조의18제1항 준용 조문에 제103조 없음, "
                      "국세법령정보시스템 검색 '국외전출세 중소기업 주식 기본공제 250만원 세율' 2026-11-15 해당 문서 없음), 서면질의 필요. "
                      f"이 결과는 위 '세율 묶음' 순서대로 공제한 {tax:,}원이고, 순서에 따라 {sp['범위']['최소']:,}원~{sp['범위']['최대']:,}원")
    if new:
        limits.append("2027.1.1. 이후 출국분은 2026.11.15. 조회한 시행 예정본(법률 제21221호, 대통령령 제36129호) 기준 — 시행 전에 다시 개정되면 달라짐")
    penalty = 0
    penalty_rate = select_rate("intl_transfer.exit_penalty", d)
    if penalty_rate and not holdings_reported:
        if unreported_face_value < 0:
            raise ValueError("unreported_face_value는 0 이상")
        penalty = unreported_face_value * penalty_rate.value // 100
        notes.append(f"보유현황 미신고·누락 — 액면금액(출자가액) {unreported_face_value:,}원 × 100분의 2 = {penalty:,}원을 산출세액에 더함(제118조의15제4항, 2019.1.1. 이후 출국분)")
    elif not holdings_reported:
        notes.append("2018년 출국분에는 보유현황 미신고 가산(제118조의15제4항)이 없음 — 2018.12.31. 제16104호 부칙 제13조①")
    due = month_end_plus(d, 3)
    filing = {"납세관리인·보유현황 신고": f"출국일 전날({(date.fromordinal(d.toordinal() - 1)).isoformat()})까지(제118조의15제1항)",
              "과세표준 신고·납부": f"출국일이 속하는 달의 말일부터 3개월 이내 — {due.isoformat()}(제118조의15제2항·제3항)"}
    manager_extension = manager_reported and select_rate("intl_transfer.exit_manager", d) is not None
    if manager_extension:
        filing["과세표준 신고·납부"] += (f" / 납세관리인을 신고했으면 제110조제1항의 양도소득과세표준 확정신고 기간 내 — {d.year + 1}.5.1.~5.31."
                                    f"(말일이 공휴일·토요일·일요일이면 {roll(date(d.year + 1, 5, 31))['날짜'].isoformat()}, 2019.1.1. 이후 출국분)")
    _out = outside_note_for(due, date(d.year + 1, 5, 31) if manager_extension else due)
    if _out:
        filing["확인"] = _out
    result = {"납세의무": "있음", "양도가액 합계": price, "필요경비 합계": cost, "양도소득금액": gain, "기본공제": min(BASIC_DED, max(0, gain)),
              "과세표준": base, "산출세액": tax, "보유현황 미신고 가산": penalty, "납부할 세액(감면·공제 전)": tax + penalty,
              "납부할 금액(10원 미만 버림)": pay_amount(tax + penalty), "세율 구간": regime}
    if len(sp["묶음"]) > 1:
        result["세율 묶음"] = sp["묶음"]
    if sp["범위"]:
        result["기본공제 순서에 따른 산출세액 범위"] = sp["범위"]
    later = {
        "조정공제(제118조의12)": "출국 후 실제 양도가액이 출국일 시가보다 낮으면 (출국일 시가 − 실제 양도가액) × 제118조의11 세율을 산출세액에서 공제"
                          + (f" — 이 입력의 세율은 {int(single_rate * 100)}%" if single_rate is not None else
                             " — 과세표준이 3억원을 넘거나 세율이 다른 주식등이 섞이면 20%·25%(국외주식등은 10%·20%) 중 어느 세율을 쓰는지: 근거 없음"
                             "(제118조의12제1항은 '제118조의11에 따른 세율'이라고만 함, 국세법령정보시스템 검색 2026-11-15 해당 문서 없음), 서면질의 필요 — "
                             "차액에 낮은 세율을 곱한 금액과 높은 세율을 곱한 금액 사이"),
        "외국납부세액공제(제118조의13)": "외국에 낸 세액 × (출국일 시가[조정공제 대상이면 실제 양도가액] − 필요경비) ÷ (실제 양도가액 − 필요경비), 한도는 산출세액 − 조정공제액. "
                                  "외국이 산출세액에 외국납부세액공제를 허용하거나 취득가액을 출국일 시가로 조정해 주면 적용 안 함",
        "비거주자 국내원천소득 세액공제(제118조의14)": "실제 양도가 비거주자 국내원천소득으로 국내에서 과세되면 그 원천징수 세액(제156조)을 산출세액 − 조정공제액 한도로 공제, 이때 외국납부세액공제는 적용 안 함",
        "경정청구": "위 공제는 실제 양도한 날부터 2년 이내 경정청구(제118조의15제5항 — 2019.1.1. 이후 양도분, 시행령 제178조의10·제178조의11제4항)",
        "취득가액": "2019년 이후 시행본에는 출국일 시가를 취득가액으로 다시 보는 문언이 없음(2019.1.1.·2026.7.1.·2027.1.1. 시행본 제118조의9~제118조의18, 2026.7.1. 시행본 전문에서 '국외전출자'를 든 조문은 이 절뿐) — "
                 "실제 양도 때의 이중과세는 위 조정공제·외국납부세액공제·비거주자 국내원천소득 세액공제로 조정. 2018 시행본 제118조의15제4항은 국외전출세를 납부하면 출국일 시가로 양도하고 다시 취득한 것으로 봄",
    }
    deferral = {
        "요건": "납세담보 제공(시행령 인용 조문: 2018 시행본 국세기본법 제29조, 2026 시행본 국세징수법 제18조)과 납세관리인 신고를 모두 갖추고 신청(제118조의16제1항, 시행령 제178조의12제1항)",
        "기간": "출국일부터 실제 양도할 때까지. 5년(국외유학이면 10년, 시행령 제178조의12제2항) 이내 양도하지 않으면 5년이 되는 날이 속하는 달의 말일부터 3개월 이내 납부(제118조의16제2항)",
        "실제 양도 시": "양도일이 속하는 달의 말일부터 3개월 이내 납부(제118조의16제3항, 2018.1.1. 이후 출국분)",
        "이자상당액": "유예세액 × 신고기한 다음 날부터 납부일까지 일수 × 납부유예 신청일 현재 국세기본법 시행령 제43조의3제2항 이자율(시행령 제178조의12제3항)",
        "신청": "과세표준신고서와 함께 납부유예신청서 제출(시행령 제178조의12제4항)",
    }
    refund = "출국일부터 5년 이내 양도 없이 재입국해 거주자가 되거나, 거주자에게 증여하거나, 상속되면 사유 발생일부터 1년 이내 환급·유예 취소 신청(제118조의17). " \
             "보유현황 미신고 가산액은 환급하지 않음(제118조의17제3항, 2021.12.8. 신설), 증여·상속 환급에는 환급가산금 없음"
    limits += ["대주주 해당 여부(시행령 제167조의8제1항의 지분율·시가총액 기준)는 입력값으로 받음 — 연도별 기준은 이 도구가 판정하지 않음",
               "출국일 시가(시행령 제178조의9: 거래가액, 산정 어려우면 상장주식 기준시가·비상장주식 매매사례가액→기준시가)와 필요경비(제97조)는 입력값",
               "양도소득금액은 입력 주식등 전체를 합산해 계산(제118조의10제3항) — 종목별 손익 통산 방법은 문언 그대로 합계",
               "감면세액·세액공제(제118조의15제3항)는 반영하지 않음",
               ROUNDING_NOTE]
    return {"결과": result, "종목": rows, "신고·납부": filing, "실제 양도 후 조정": later, "납부유예": deferral, "재전입 등 환급": refund,
            "주의": notes, "근거": "소득세법 제118조의9~제118조의11·제118조의15·제118조의16, 시행령 제178조의8·제178조의9·제178조의12", "한계": limits}


# ── 국외전출세 — 출국 뒤 실제 양도 때 공제·납부유예 이자상당액 ─────────────────────
# 제118조의12(조정공제)·제118조의13(외국납부세액공제)·제118조의14(비거주자 국내원천소득 세액공제)·제118조의15제5항(경정청구)·
# 제118조의16(납부유예)·시행령 제178조의12제3항(이자상당액) — 위 emigration_exit_tax의 '실제 양도 후 조정'·'납부유예'와 같은 대조본.
# 2018년 출국분의 취득가액 의제는 출국 때 납부 여부로, 경정청구 가능 여부는 종목별 실제 양도일로 판정한다.

def _rate_candidates(d: date, h: dict, r: dict) -> tuple[int, ...]:
    """조정공제(제118조의12제1항 '제118조의11에 따른 세율')에 쓸 수 있는 세율(%) — 문언으로 하나로 갈리지 않으면 둘."""
    sme, foreign = bool(h.get("sme")), bool(h.get("foreign"))
    foreign_rule = select_rate("intl_transfer.exit_foreign", d)
    if foreign_rule and foreign:
        return (foreign_rule.value["sme_pct" if sme else "other_pct"],)
    if d < _PROG_START or (sme and d < _SME_PROG_START):
        return (known_rate("intl_transfer.exit_flat", d).value,)
    묶음 = r["결과"].get("세율 묶음")
    # 누진 묶음은 emigration_exit_tax가 늘 첫 묶음으로 둔다(2019 혼합: 그 밖의 주식등, 2027 혼합: 제118조의11제1호 주식등)
    base = 묶음[0]["과세표준"] if 묶음 else r["결과"]["과세표준"]
    rule = known_rate("intl_transfer.exit_progressive", d).value
    return (rule["lower_pct"],) if base <= rule["threshold"] else (rule["lower_pct"], rule["upper_pct"])


def _interest(amount: int, due: date, applied_on: date, paid_on: date) -> dict:
    from .calc_refund_interest import _RATE_PERIODS, RATE_RANGE
    rate = next((rt for s, e, rt in _RATE_PERIODS if s <= applied_on <= e), None)
    if rate is None:
        raise errors.OutOfRange(f"deferral_applied_on={applied_on.isoformat()} — 이자율 표({RATE_RANGE}) 밖이라 계산하지 않음(확인 필요). "
                         "신청일 현재 이율(국세기본법 시행규칙 제19조의3)은 그날 시행 중인 판으로 정하는데, 2028년 이후 시행본은 아직 대조하지 않음 — "
                         "2027년 출국분은 신청일(과세표준 신고 때)이 보통 2028년이라 여기에 걸림")
    days = (paid_on - due).days      # 신고기한 다음 날부터 납부일까지
    if days < 0:
        raise ValueError("paid_on은 출국 신고기한 이후여야 함")
    return {"유예세액": amount, "일수": days, "이자율(연)": f"{rate / 10:.1f}%", "이자상당액": amount * rate * days // (1000 * 365)}


def emigration_exit_tax_after_sale(departure_date: str, residence_years_in_10: float, major_shareholder: bool, holdings: list,
                                   holdings_reported: bool = True, unreported_face_value: int = 0, manager_reported: bool = False,
                                   foreign_worker_exempt: bool = False, deferred: bool = False, deferral_applied_on: str | None = None,
                                   paid_on: str | None = None) -> dict:
    d = _d(departure_date, "departure_date")
    if d < _FIRST:
        raise errors.OutOfRange("2018년 출국분은 계산하지 않음 — 2018 시행본은 국외전출세를 내면 출국일 시가로 다시 취득한 것으로 보고(제118조의15제4항), "
                         "실제 양도 후 경정청구(제118조의15제5항)는 2019.1.1. 이후 양도분부터라 적용 관계 대조 전(확인 필요)")
    r = emigration_exit_tax(departure_date, residence_years_in_10, major_shareholder, holdings, holdings_reported, unreported_face_value,
                            manager_reported, foreign_worker_exempt)
    if r["결과"].get("납세의무") != "있음":
        return r
    tax, penalty = r["결과"]["산출세액"], r["결과"]["보유현황 미신고 가산"]
    sold = []
    for i, (h, row) in enumerate(zip(holdings, r["종목"])):
        issue = numeric_bool_issue(h, ("sale_price", "foreign_tax"), f"holdings[{i}]")
        if issue:
            raise ValueError(issue)
        if h.get("sale_price") is None:
            continue
        if row.get("대상") == "제외":
            raise ValueError(f"holdings[{i}]는 국외전출세 대상에서 빠진 주식등 — 실제 양도 공제 대상 아님")
        try:
            sp = int(h["sale_price"])
            sd = _d(h["sale_date"], f"holdings[{i}].sale_date")
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f"holdings[{i}]: sale_price(실제 양도가액, 원)와 sale_date(실제 양도일 YYYY-MM-DD)를 함께 — {e}")
        if sd < d:
            raise ValueError(f"holdings[{i}].sale_date는 출국일 이후여야 함")
        ft, wh = int(h.get("foreign_tax", 0) or 0), int(h.get("nonresident_withholding", 0) or 0)
        if sp < 0 or ft < 0 or wh < 0:
            raise ValueError(f"holdings[{i}] 금액은 0 이상")
        sold.append((i, h, row, sp, sd, ft, wh))
    if not sold:
        raise ValueError("holdings 중 실제 양도한 종목에 sale_price·sale_date를 넣어야 함")

    old_departure = d < _PROG_START
    claim_start = rate_bounds("intl_transfer.exit_sale_claim")[0]
    claim_sales = [item for item in sold if item[4] >= claim_start]
    early_sales = len(claim_sales) < len(sold)

    def run(pick, sales):
        조정 = []
        for i, h, row, sp, sd, ft, wh in sales:
            mv, ac = row["양도가액(출국일 시가)"], row["필요경비"]
            rate = pick(_rate_candidates(d, h, r))
            조정.append(max(0, mv - sp) * rate // 100 if sp < mv else 0)
        조정합 = min(sum(조정), tax)
        한도 = tax - 조정합
        외국, 비거주 = 0, 0
        foreign_credit_pending = False
        lines = []
        for (i, h, row, sp, sd, ft, wh), adj in zip(sales, 조정):
            mv, ac = row["양도가액(출국일 시가)"], row["필요경비"]
            line = {"종목": row["종목"], "출국일 시가": mv, "실제 양도가액": sp, "양도일": sd.isoformat(), "조정공제": adj}
            if wh:
                line["비거주자 세액공제(원천징수세액)"] = wh
                비거주 += wh
                if ft:
                    line["외국납부 주의"] = "원천징수세액 공제(제118조의14)를 하면 외국납부세액공제는 하지 않음(같은 조 제2항) — 넣은 외국 납부세액은 쓰지 않음"
            elif ft:
                기준 = sp if sp < mv else mv
                if sd < claim_start and sp == ac:
                    line["외국납부세액공제"] = None
                    line["외국납부 주의"] = "제118조의13①의 분모(실제 양도가액 − 필요경비)가 0. 당시 법령에 별도 산식이 없어 확인 필요"
                    foreign_credit_pending = True
                elif sd >= claim_start and sp <= ac:
                    line["외국납부세액공제"] = 0
                    line["외국납부 주의"] = "실제 양도가액 − 필요경비가 0 이하 — 계산식의 분모가 없어 공제 0"
                else:
                    c = max(0, ft * (기준 - ac) // (sp - ac))
                    line["외국납부세액공제"] = c
                    외국 += c
            lines.append(line)
        공제_외 = min(외국 + 비거주, 한도)
        after = tax - 조정합 - 공제_외 + penalty
        out = {"산출세액": tax, "조정공제": 조정합, "외국납부세액공제·비거주자 세액공제": 공제_외,
               "한도(산출세액 − 조정공제)": 한도, "공제 뒤 세액(미신고 가산 포함)": after, "공제 합계": 조정합 + 공제_외, "종목별": lines}
        if 외국 + 비거주 > 한도:
            out["한도 적용"] = f"외국납부·비거주자 공제 {외국 + 비거주:,}원 → 한도 {한도:,}원"
        if foreign_credit_pending and 공제_외 < 한도:
            out["외국납부세액공제·비거주자 세액공제"] = out["공제 합계"] = out["공제 뒤 세액(미신고 가산 포함)"] = None
            out["확인"] = "분모가 0인 종목의 외국납부세액공제에 따라 합계와 공제 뒤 세액이 달라짐"
        return out

    lo, hi = run(min, sold), run(max, sold)
    두결과 = lo != hi
    result = {"출국 때 산출세액": tax, "보유현황 미신고 가산": penalty, "두_결과": 두결과, "낮은_세율": lo, "높은_세율": hi}
    판단 = {"조정공제 세율": ("과세표준이 3억원을 넘어 조정공제에 20%·25% 중 어느 세율을 쓰는지 문언으로 갈리지 않음(제118조의12제1항 '제118조의11에 따른 세율') — "
                         "낮은 세율·높은 세율 두 결과, 서면질의 필요(확인 필요)" if 두결과 else "세율이 하나로 정해짐"),
          "외국납부세액공제": "외국 납부세액 × (출국일 시가[실제 양도가액이 낮으면 실제 양도가액] − 필요경비) ÷ (실제 양도가액 − 필요경비), "
                        "조정공제 뒤 산출세액 한도(제118조의13). 비거주자 국내원천소득으로 원천징수된 종목은 제118조의14 공제만 하고 외국납부세액공제는 하지 않음"}
    if old_departure:
        판단["2018년 출국분"] = ("법률 제16104호 부칙 제13조①은 출국일, ②는 실제 양도일 기준. "
                           "2018년 제118조의11의 세율은 20%. 제118조의12~14의 조정·외국납부·비거주자 공제식은 "
                           "1.1. 시행본(MST 199742)과 9.21. 시행본(MST 202803)에서 같음")
        reacquired = not deferred and tax > 0
        result["출국분 납부 시 재취득가액"] = [
            {"종목": row["종목"], "재취득가액": row["양도가액(출국일 시가)"] if reacquired else None,
             "실제 양도가액과 재취득가액 차액": sp - row["양도가액(출국일 시가)"] if reacquired else None}
            for _, _, row, sp, _, _, _ in sold]
        판단["취득가액"] = ("2018년 판 제118조의15④는 제3항에 따라 납부하면 출국 당시 양도가액으로 양도하고 다시 취득한 것으로 봄. "
                       "납부유예 중에는 재취득을 확정하지 않음. 이 금액은 실제 양도 시 취득가액이며 출국세 공제식의 원래 필요경비와 구분")
        if early_sales:
            applications = []
            for item, line in zip(sold, lo["종목별"]):
                sale_day = item[4]
                application = select_rate("intl_transfer.exit_sale_application", sale_day)
                if application is None:
                    continue
                end = period_end_excluding_first_day(sale_day, application.value["months"])
                applications.append({**line, "경정청구 기한": None, "세액공제 신청기한": roll(end)["날짜"].isoformat(),
                                     "확인": outside_note_for(end) or "세액공제신청서의 실제 제출 여부는 확인 필요",
                                     "근거": f"소득세법 MST {application.value['law_mst']}. {application.source}"})
            result["종전 양도분"] = applications
            판단["세액공제 신청"] = ("구 시행령 제178조의10에 따라 실제 양도일부터 3개월 이내에 세액공제신청서를 "
                               "납세지 관할 세무서장에게 제출(국세정보통신망 제출 가능). 종목별 공제액은 합계 한도 적용 전 금액")
            if claim_sales:
                # 혼합 입력의 기존 두 세율 칸은 경정청구 대상 양도분만 담는다.
                result["전체 양도분"] = lo
                result["낮은_세율"] = run(min, claim_sales)
                result["높은_세율"] = run(max, claim_sales)
                판단["계산 범위"] = "낮은·높은 세율 칸은 2019.1.1. 이후 양도분. 전체 양도분은 모든 종목의 공제에 산출세액 한도를 한 번 적용"
            else:
                판단["계산 범위"] = "입력한 2018년 양도분 전체의 공제와 공제 뒤 세액"
    first_sale = min(x[4] for x in sold)
    if not deferred:
        claim = []
        for i, h, row, sp, sd, ft, wh in claim_sales:
            end = same_day_years_later(sd, 2)
            due = roll(end)["날짜"]
            c = {"종목": row["종목"], "경정청구 기한": due.isoformat()}
            if outside_note_for(end):
                c["확인"] = outside_note_for(end)
            claim.append(c)
        result["경정청구"] = claim
        판단["경정청구"] = "이미 낸 국외전출세에서 위 공제를 받으려면 실제 양도한 날부터 2년 이내 경정청구(제118조의15제5항, 시행령 제178조의10·제178조의11제4항) — 공제 합계가 돌려받을 세액"
        if early_sales:
            판단["경정청구"] = "2019.1.1. 이후 양도 종목만 제118조의15제5항의 2년 기한을 계산함. 2018년 양도에는 이 조항 적용 전"
    else:
        need_dates = [n for n, v in (("deferral_applied_on", deferral_applied_on), ("paid_on", paid_on)) if not v]
        if need_dates:
            raise ValueError(f"deferred=true면 {', '.join(need_dates)}도 — 이자상당액은 납부유예 신청일 현재 이자율로 신고기한 다음 날부터 납부일까지(시행령 제178조의12제3항)")
        ap, pd = _d(deferral_applied_on, "deferral_applied_on"), _d(paid_on, "paid_on")
        if not d <= ap <= pd:
            raise ValueError("deferral_applied_on은 출국일과 paid_on 사이여야 함(납부유예신청서는 출국 뒤 과세표준신고서와 함께 — 시행령 제178조의12제4항)")
        # 납부유예는 납세관리인 신고가 요건(시행령 제178조의12제1항제2호)이라 신고기한은 제110조제1항 확정신고 기간(출국한 해의 다음 연도 5.1.~5.31.) — 제118조의15제2항 괄호
        nominal = month_end_plus(d, 3) if old_departure else date(d.year + 1, 5, 31)
        exit_due = roll(nominal)["날짜"]
        due_basis = ("2018년 판 제118조의15제2항, 출국한 달 말일부터 3개월" if old_departure else
                     "납세관리인을 신고했으므로 제110조제1항 확정신고 기간 말일(제118조의15제2항 괄호, 국세기본법 제5조 이월)")
        pay_due = month_end_plus(first_sale, 3)
        if early_sales:
            pay_due = roll(pay_due)["날짜"]
        full = tax + penalty
        result["납부유예"] = {
            "출국분 신고기한": f"{exit_due.isoformat()} — {due_basis}"
                         + (f". {outside_note_for(nominal)}" if outside_note_for(nominal) else ""),
            "실제 양도 때 납부기한": f"양도일이 속하는 달의 말일부터 3개월 — {pay_due.isoformat()}(제118조의16제3항, 가장 이른 양도일 기준)",
            "이자상당액(제118조의15제3항 금액 — 출국 때 낼 세액 기준)": _interest(full, exit_due, ap, pd),
            "이자상당액(공제 뒤 세액 기준, 낮은 세율)": (_interest(lo["공제 뒤 세액(미신고 가산 포함)"], exit_due, ap, pd)
                                             if lo["공제 뒤 세액(미신고 가산 포함)"] is not None else None),
        }
        if early_sales:
            result["납부유예"]["공제 뒤 이자상당액"] = lo.get("확인", "입력한 모든 양도분을 반영한 공제 뒤 세액 기준의 이자상당액을 함께 표시")
            판단["납부유예 신청"] = "구 시행령 제178조의11②·제178조의12④에 따라 양도소득과세표준신고서 및 납부계산서와 납부유예신청서를 함께 제출"
        if 두결과:
            result["납부유예"]["이자상당액(공제 뒤 세액 기준, 높은 세율)"] = _interest(hi["공제 뒤 세액(미신고 가산 포함)"], exit_due, ap, pd)
        판단["이자상당액"] = ("제118조의15제3항에 따른 금액(산출세액 − 감면·세액공제, 미신고 가산 포함) × 신고기한 다음 날부터 납부일까지 일수 × 납부유예 신청일 현재 "
                         "국세기본법 시행령 제43조의3제2항 본문 이자율(시행령 제178조의12제3항, 1년 365일). 실제 양도 뒤 공제(조정공제 등)도 '세액공제액'으로 보아 줄어든 금액에 곱하는지 "
                         "문언으로 갈리지 않아 두 기준을 함께 적음(확인 필요)")
        if ap > exit_due:
            result["납부유예"]["신청일 주의"] = (f"납부유예 신청일 {ap.isoformat()}이 신고기한 {exit_due.isoformat()} 뒤 — 신청서는 과세표준신고서를 낼 때 함께 냄"
                                         "(시행령 제178조의12제4항). 기한 뒤 신청이 받아들여지는지는 이 도구가 판단하지 않음(확인 필요)")
        if len(sold) < sum(1 for x in r["종목"] if x.get("대상") != "제외"):
            result["납부유예"]["주의"] = ("일부 종목만 양도함 — 위 이자상당액은 유예세액 전부 기준. 일부 양도 때 낼 유예세액을 나누는 방법은 "
                                       "소득세법 제118조의16·시행령 제178조의10·제178조의12에 없어 계산하지 않음(확인 필요 — 서면질의)")
        if pd >= verified2027.YEAR_2027_START:  # 신청일(ap)은 위에서 납부일(pd) 이전 또는 당일로 확인했다.
            판단["이자율"] = "2027년 이율은 대조일 현재 시행 중인 시행규칙 제19조의3 이율(개정 공포 없음) — 시행규칙 개정 시행일부터 달라질 수 있음"
    return {"결과": result, "판단": 판단, "출국 때 계산": r["결과"],
            "근거": "소득세법 제118조의12~제118조의16, 시행령 제178조의10~제178조의12, 국세기본법 시행령 제43조의3제2항·시행규칙 제19조의3",
            "한계": ["실제 양도가액·양도일·외국 납부세액·원천징수세액은 입력값. 외국이 외국납부세액공제를 허용하거나 취득가액을 출국일 시가로 조정해 주면 제118조의13 공제는 적용 안 함(입력하지 말 것)",
                    "조정공제 합계는 산출세액까지, 외국납부·비거주자 공제는 산출세액 − 조정공제까지",
                    "일부 종목만 양도한 경우의 유예세액 안분, 재전입 환급(제118조의17)은 계산하지 않음"] + r["한계"]}
