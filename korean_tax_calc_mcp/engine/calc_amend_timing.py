"""수정신고·기한 후 신고를 언제 하느냐에 따른 가산세 비교표.
새 세율·이율을 두지 않고 기존 계산을 날짜마다 불러 나란히 놓는다.
- 과소신고가산세: 국세기본법 제47조의3제1항(일반 10%·부정행위 40%) — calc.penalty_underreport
- 수정신고 감면: 제48조제2항제1호 가~바목(1개월 90%·3개월 75%·6개월 50%·1년 30%·1년 6개월 20%·2년 10%)
- 무신고가산세·기한 후 신고 감면: 제47조의2, 제48조제2항제2호 — calc_nofiling_penalty(2027.1.1. 이후 신고는 1주일 75% 포함)
- 납부지연가산세: 제47조의4제1항제1호, 시행령 제27조의4 — calc_cit.late_payment_penalty
2026-12-24에 2026.10.2. 시행본과 2027.1.1. 시행본(법률 제22143호)을 대조했다. 제48조제2항제1호와 제47조의3은 두 시행본이 같다.
법정신고기한 2021-01-01 이후분만 다룬다(2020.1.1. 전 성립분의 종전 규정과 2019.12.31. 개정 전 감면율이 섞이지 않는 범위).
"""

from datetime import date, timedelta
from . import errors
from .. import kst

from . import calc as K
from . import calc_cit as C
from .calc_deadline import add_months, after_months, effective_due, fmt, outside_note_for, span_end
from .calc_nofiling_penalty import RELIEF_2027_FROM, late_relief_raw, late_relief_table, nofiling_penalty
from .rate_table import rate_applies, rate_rows, select_rate, known_rate
from .calc_vat import late_payment

RATE_22_FROM = rate_rows("proc_payment.daily_22")[0].start   # 시행령 제27조의4: 이날부터 1일 10만분의 22, 그 전 기간분은 10만분의 25

_compare_rule = rate_rows("proc_filing.amend_compare")[0]
FIRST_DUE = _compare_rule.start
_LAST_OLD_FILING = RELIEF_2027_FROM - timedelta(days=1)
MAX_DATES = 12
# 제48조제2항제1호: (법정신고기한이 지난 후 개월 수, 감면율 %, 목)
AMEND_RELIEF = tuple(map(tuple, _compare_rule.value))


def amend_relief_table(due):
    """수정신고 감면 구간 [(마지막 날, 감면율 %, 목)] — 말일이 토요일·공휴일이면 그 다음 날(국세기본법 제4조·민법 제161조)."""
    rule = select_rate("proc_filing.amend_compare", due)
    bands = rule.value if rule else AMEND_RELIEF
    return [(span_end(after_months(due, months))[0], rate, item) for months, rate, item in bands]


def late_relief_bounds(due):
    """기한 후 신고 감면 경계일 — 2026.12.31.까지 신고분(종전 구간)과 2027.1.1. 이후 신고분(1주일 75% 포함)을 이어 붙인다."""
    switch = RELIEF_2027_FROM
    out = []
    for last_day, rate, item in late_relief_table(due, _LAST_OLD_FILING):
        if last_day < switch:
            out.append((last_day, rate, item))
        else:
            if due < _LAST_OLD_FILING:
                out.append((_LAST_OLD_FILING, rate, item + "(2026.12.31.까지 신고분)"))
            break
    for last_day, rate, item in late_relief_table(due, switch):
        if last_day >= switch:
            if out and out[-1][1] == rate and out[-1][0] == _LAST_OLD_FILING:
                out.pop()
            out.append((last_day, rate, item + "(법률 제22143호)"))
    return out


def _relief_on(table, day):
    for last_day, rate, item in table:
        if day <= last_day:
            return rate, item
    return 0, None


def amend_timing_compare(*, additional_tax, due, filing="과소신고", fraud=False, dates=None, as_of=None,
                         foreknown=False, payment_due=None, revenue=None, zero_rated_base=None):
    problems = []
    if isinstance(additional_tax, bool) or not isinstance(additional_tax, int) or additional_tax <= 0:
        problems.append("additional_tax: 추가로 낼 세액을 1원 이상의 정수로 입력하세요.")
    if filing not in ("과소신고", "무신고"):
        problems.append("filing: '과소신고'(수정신고) 또는 '무신고'(기한 후 신고)를 입력하세요.")
    if not isinstance(due, date):
        problems.append("due: 법정신고기한(YYYY-MM-DD)이 필요합니다.")
    elif select_rate("proc_filing.amend_compare", due) is None:
        problems.append(errors.RangeProblem("due: 법정신고기한 2021-01-01 이후분만 비교합니다. 그 전은 underreporting_penalty·late_payment_penalty로 날짜마다 따로 계산하세요."))
    if filing == "과소신고" and (revenue is not None or zero_rated_base is not None):
        problems.append("revenue·zero_rated_base: 무신고(filing='무신고')일 때만 입력합니다.")
    pay_due = payment_due or due
    if isinstance(due, date) and payment_due is not None and payment_due < due:
        problems.append("payment_due: 법정납부기한이 법정신고기한보다 앞일 수 없습니다.")
    if problems:
        return errors.input_error(*problems)

    shifted = []
    기한_표_밖 = [due, pay_due]
    due, note = effective_due(due)
    if note:
        shifted.append(note)
    pay_due, note = effective_due(pay_due, "법정납부기한")
    if note and payment_due is not None:
        shifted.append(note)

    base_day = as_of or kst.today()
    if dates:
        days = sorted(set(dates))
        default_dates = False
    else:
        days = [base_day, add_months(base_day, 1), add_months(base_day, 3)]
        default_dates = True
    if len(days) > MAX_DATES:
        problems.append(f"dates: 한 번에 {MAX_DATES}개까지 비교합니다.")
    early = [fmt(d) for d in days if d <= pay_due]
    if early:
        problems.append(f"{'as_of' if default_dates else 'dates'}: {', '.join(early)} — 법정신고·납부기한({fmt(pay_due)}) 다음 날 이후 날짜만 비교합니다." + (f" {outside_note_for(due, pay_due)}" if outside_note_for(due, pay_due) else ""))
    if problems:
        return errors.input_error(*problems)

    rows, basis = [], []
    for day in days:
        if filing == "과소신고":
            before = K.penalty_underreport(additional_tax, fraud)
            rate, item = (0, None) if foreknown else _relief_on(amend_relief_table(due), day)
            relief = before * rate // 100
            penalty = before - relief
        else:
            r = nofiling_penalty(unfiled_tax=additional_tax, due=due, kind="부정행위" if fraud else "일반",
                                 books_or_corporation=revenue is not None, revenue=revenue,
                                 zero_rated_base=zero_rated_base, late_filed_on=day, foreknown=foreknown)
            if "error" in r:
                return r
            res = r["결과"]
            penalty = res["가산세"]
            before = res.get("감면전_가산세", penalty)
            rate = int(res["감면율"].rstrip("%")) if "감면율" in res else 0
            relief = before - penalty
        late = C.late_payment_penalty(additional_tax, pay_due.isoformat(), day.isoformat(), notice=False, pre2020=False)
        rows.append({"신고·납부일": fmt(day), "감면율": f"{rate}%", "감면전_가산세": before, "감면액": relief,
                     "신고_가산세": penalty, "납부지연_일수": late["일수"], "납부지연가산세": late["가산세"],
                     "가산세_합계": penalty + late["가산세"]})
    first = rows[0]["가산세_합계"]
    for row in rows:
        row["첫_시점보다"] = row["가산세_합계"] - first

    table = amend_relief_table(due) if filing == "과소신고" else late_relief_bounds(due)
    raws = ([after_months(due, m) for m, _, _ in known_rate("proc_filing.amend_compare", due).value] if filing == "과소신고"
            else [r for f in (_LAST_OLD_FILING, RELIEF_2027_FROM) for r, _, _ in late_relief_raw(due, f)])
    넘긴_말일 = {}
    for r in raws:
        end, msg = span_end(r)
        if msg:
            넘긴_말일[end] = msg
    bounds, notes, upcoming = [], shifted, None
    for last_day, rate, item in table:
        bounds.append({"이_날까지": fmt(last_day), "감면율": f"{rate}%", "근거": f"제48조제2항제{'1' if filing == '과소신고' else '2'}호{item}"})
        if upcoming is None and last_day >= days[0]:
            upcoming = len(bounds) - 1
        if last_day >= days[0] and last_day in 넘긴_말일:
            notes.append(f"감면 구간({item})의 마지막 날 {넘긴_말일[last_day]}")
    표_밖 = outside_note_for(*기한_표_밖, *(last_day for last_day, _, _ in table if last_day >= days[0]))
    if 표_밖:
        notes.append(표_밖)
    daily = late_payment(additional_tax, 1, start=(days[-1] + timedelta(days=1)).isoformat())
    old_rate = not rate_applies("proc_payment.daily_22", pay_due + timedelta(days=1))

    if filing == "과소신고":
        basis += ["국세기본법 제47조의3제1항(과소신고가산세)", "제48조제2항제1호(수정신고 감면)"]
    else:
        basis += ["국세기본법 제47조의2(무신고가산세)", "제48조제2항제2호(기한 후 신고 감면"
                  + (", 2027.1.1. 이후 신고는 법률 제22143호 부칙 제6조)" if days[-1] >= RELIEF_2027_FROM else ")")]
    basis.append("제47조의4제1항제1호·시행령 제27조의4(납부지연가산세 1일 10만분의 22"
                 + (", 2022.2.14.까지의 기간분은 10만분의 25)" if old_rate else ")"))
    if rate_applies("proc_payment.include_payment", pay_due):
        basis.append("법률 제22143호 부칙 제5조제1항(법정납부기한 2027.1.1. 이후 — 납부일까지)")

    kind_name = "수정신고" if filing == "과소신고" else "기한 후 신고"
    if foreknown:
        notes.append(f"경정·결정할 것을 미리 알고 낸 {kind_name}로 입력되어 감면을 넣지 않음(제48조제2항제{'1' if filing == '과소신고' else '2'}호 괄호)")
    notes += [
        f"날짜마다 그날 {kind_name}와 함께 추가 세액을 전부 낸다고 가정함. 신고만 하고 납부를 미루면 납부지연가산세는 납부일까지 계속 늘어남",
        "부정행위 해당 여부와 '미리 알았는지'는 입력한 대로 계산함. 수정신고·기한 후 신고를 할 수 있는 때인지(결정·경정 통지 전 등)와 감면 배제 사유는 조문 MCP에서 확인",
    ]
    if default_dates and as_of is None:
        notes.append(f"시점을 넣지 않아 오늘({fmt(base_day)})·1개월 뒤·3개월 뒤로 비교함")
    limits = [
        "역외거래 부정행위(60%)는 과소신고·무신고 모두 다루지 않음. 부정과소신고의 수입금액 기준(제47조의3제2항), 초과환급신고분도 다루지 않음 — 과소신고 쪽 금액은 underreporting_penalty(offshore·fraud_revenue)로",
        "예정·중간신고분을 확정신고기한까지 고친 경우의 50% 감면(제48조제2항제3호)은 다루지 않음",
        "환급받은 세액을 되돌려 내는 경우의 납부지연 기산일(환급받은 날의 다음 날)은 다루지 않음",
    ]
    result = {"비교표": rows, "감면_경계일": bounds, "하루_늦을_때_납부지연": daily}
    if foreknown:
        pass
    elif upcoming is not None:
        nxt = bounds[upcoming + 1]["감면율"] if upcoming + 1 < len(bounds) else "0%"
        result["다가오는_경계"] = f"{bounds[upcoming]['이_날까지']}까지 신고하면 감면 {bounds[upcoming]['감면율']}, 다음 날부터 {nxt}"
    else:
        result["다가오는_경계"] = "감면 기간이 이미 지남 — 늦출수록 납부지연가산세만 늘어남"
    steps = [f"{r['신고·납부일']}: 신고 가산세 {r['감면전_가산세']:,} − 감면 {r['감면액']:,}({r['감면율']}) = {r['신고_가산세']:,}원, "
             f"납부지연 {additional_tax:,} × {r['납부지연_일수']}일 × {'1일 이율(2022.2.14.까지 0.025%, 그 뒤 0.022%)' if old_rate else '0.022%'}"
             f" = {r['납부지연가산세']:,}원 → 합계 {r['가산세_합계']:,}원" for r in rows]
    return {"결과": result, "근거": ", ".join(basis), "계산": {"산식": steps}, "한계": limits, "주의": notes}
