"""결손금을 소급공제로 돌려받을지 이월해 뒤에 공제할지 — 후보별 세금 효과 비교.
새 세율·한도를 두지 않고 기존 계산을 불러 쓴다.
- 소급공제 환급: 법인세법 제72조·시행령 제110조(calc_incentive.loss_carryback_refund), 소득세법 제85조의2·시행령 제149조의2(calc_loss_carryback.personal_refund)
- 이월공제: 법인세법 제13조제1항(한도는 calc_cit.loss_limit_ratio), 소득세법 제45조제3항
- 세율: calc_cit.YEAR(법인세법 제55조), calc_income.RATES(소득세법 제55조)
이월공제 기간은 2020년 이후 발생분 15년, 그 전 10년(calc.py의 이월결손금 계산과 같은 기준).
앞으로의 과세표준은 사용자가 넣은 가정이고, 연도표가 없는 해는 가장 최근 표로 계산해 결과에 밝힌다.
"""

from fractions import Fraction

from . import errors
from . import calc_cit as CC
from . import calc_income as INC
from .calc_incentive import loss_carryback_refund as _corp_refund
from .rate_table import rate_applies, rate_row_from_first, select_rate
from .calc_loss_carryback import _tax, personal_refund as _personal_refund

MAX_CANDIDATES = 8


def _int(value, name, problems, positive=False):
    if isinstance(value, bool) or not isinstance(value, int) or value < (1 if positive else 0):
        problems.append(f"{name}: {'1' if positive else '0'} 이상의 원 단위 정수로 입력하세요.")
        return False
    return True


def _table_year(kind, year):
    years = CC.YEAR if kind == "법인" else INC.RATES
    return year if year in years else max(years)


def _tiers(kind, year):
    return CC.YEAR[year]["세율"] if kind == "법인" else INC.RATES[year]


def _refund(kind, year, loss, prior_base, prior_credits, prior_decided_tax, x):
    if x == 0:
        return 0, None
    if kind == "법인":
        r = _corp_refund(year, loss, prior_base, prior_credits, x, year_max=2027)
    else:
        r = _personal_refund(year, loss, prior_base, prior_decided_tax, carryback=x, prior_all_business=True)
    if "결과" not in r:
        raise ValueError("; ".join(r.get("문제") or r.get("판정 필요") or [str(r)]))
    return r["결과"]["환급세액"], r.get("계산", {}).get("한도만큼_환급받는_최소_소급공제액")


def carryback_vs_carryforward(*, kind, year, loss, prior_base, future_bases, prior_credits=0, prior_decided_tax=None,
                              carryback_options=None, discount_rate_pct=0.0, stays_sme=True):
    problems = []
    if kind not in ("법인", "개인"):
        problems.append("kind: '법인' 또는 '개인'을 입력하세요.")
    if isinstance(year, bool) or not isinstance(year, int) or select_rate("wht_loss.supported", year) is None:
        problems.append(errors.year_problem(year, "year: 결손금이 발생한 연도 2017~2027만 계산합니다(직전 연도 세율표가 2016년부터)."))
    _int(loss, "loss", problems, positive=True)
    _int(prior_base, "prior_base", problems)
    _int(prior_credits, "prior_credits", problems)
    if kind == "개인":
        if prior_decided_tax is None:
            problems.append("prior_decided_tax: 개인은 직전 과세기간 그 중소기업 사업소득에 부과된 결정세액(환급 한도)이 필요합니다.")
        else:
            _int(prior_decided_tax, "prior_decided_tax", problems)
        if prior_credits:
            problems.append("prior_credits: 법인일 때만 입력합니다(개인은 prior_decided_tax).")
    elif prior_decided_tax is not None:
        problems.append("prior_decided_tax: 개인일 때만 입력합니다(법인은 prior_credits).")
    span = rate_row_from_first("wht_loss.choice_span", int(year) if isinstance(year, int) else 0).value
    if not isinstance(future_bases, list) or not future_bases:
        problems.append("future_bases: 다음 연도부터 차례로 이월결손금 공제 전 예상 과세표준(원)을 1개 이상 넣으세요.")
    else:
        if len(future_bases) > span:
            problems.append(f"future_bases: {year}년 발생 결손금의 이월공제 기간은 {span}년 — {span}개까지만 넣으세요.")
        for i, b in enumerate(future_bases, 1):
            _int(b, f"future_bases[{i}]", problems)
    if isinstance(discount_rate_pct, bool) or not isinstance(discount_rate_pct, (int, float)) or not 0 <= discount_rate_pct <= 30:
        problems.append("discount_rate_pct: 0~30 사이의 연 할인율(%)을 입력하세요.")
    if carryback_options is not None and len(carryback_options) > MAX_CANDIDATES:
        problems.append(f"carryback_options: {MAX_CANDIDATES}개까지 넣을 수 있습니다.")
    if problems:
        return errors.input_error(*problems)

    x_max = min(loss, prior_base)
    for x in carryback_options or []:
        if isinstance(x, bool) or not isinstance(x, int) or not 0 <= x <= x_max:
            problems.append(f"carryback_options: {x!r} — 0 이상, 결손금과 직전 과세표준 중 작은 금액({x_max:,}원) 이하로 입력하세요.")
    if problems:
        return errors.input_error(*problems)

    py = year - 1
    try:
        full_refund, cap_min = _refund(kind, year, loss, prior_base, prior_credits, prior_decided_tax, x_max) if x_max else (0, None)
    except ValueError as exc:
        return errors.input_error(str(exc), kind=errors.exception_kind(exc))

    names = {0: "전액 이월"}
    if x_max and full_refund:
        names.setdefault(x_max, "최대 소급공제")
        if cap_min is not None and 0 < cap_min < x_max:
            names.setdefault(cap_min, "환급 한도까지만 소급공제")
        for upper, _rate in _tiers(kind, py):
            x = prior_base - upper if upper != float("inf") else 0
            if 0 < x < x_max:
                names.setdefault(int(x), f"직전 과세표준 {int(upper):,}원 초과 구간만 소급공제")
    for x in carryback_options or []:
        names.setdefault(x, "입력한 금액")

    rate = Fraction(str(discount_rate_pct)) / 100
    latest_used = sorted({year + k for k in range(1, len(future_bases) + 1) if _table_year(kind, year + k) != year + k})

    rows = []
    for x in sorted(names):
        refund, _ = _refund(kind, year, loss, prior_base, prior_credits, prior_decided_tax, x)
        left, saved, pv, detail = loss - x, 0, Fraction(refund), []
        for k, base in enumerate(future_bases, 1):
            y = year + k
            ty = _table_year(kind, y)
            ratio = Fraction(1) if kind == "개인" else Fraction(str(CC.loss_limit_ratio(y, stays_sme)))
            used = min(left, int(base * ratio))
            cut = _tax(kind, base, ty) - _tax(kind, base - used, ty)
            left -= used
            saved += cut
            pv += Fraction(cut) / (1 + rate) ** k
            if used:
                detail.append({"연도": y, "예상_과세표준": base, "이월결손금_공제": used, "줄어드는_세액": cut})
        rows.append({"후보": names[x], "소급공제_결손금": x, "소급공제_환급세액": refund, "이월할_결손금": loss - x,
                     "이월공제로_줄어드는_세액": saved, "세금_효과_합계": refund + saved, "현재가치": int(pv),
                     "기간_뒤_남는_결손금": left, "연도별_이월공제": detail})
    best = max(rows, key=lambda r: (r["현재가치"], r["소급공제_환급세액"]))
    all_forward = next(r for r in rows if r["소급공제_결손금"] == 0)

    notes = [
        "future_bases는 입력한 가정임 — 실제 소득이 다르면 결과가 달라짐. 소급공제 환급은 올해 신고 때 확정되지만 이월공제 효과는 뒤에 소득이 있어야 생김",
        "현재가치는 환급을 지금(0년), k년 뒤 과세표준에서 줄어드는 세액을 k년 뒤로 보고 연 할인율로 나눈 값. 할인율 0이면 단순 합계",
        "중소기업 요건, 기한 내 신고·환급 신청 등 소급공제 요건은 판정하지 않음 — 조문 MCP에서 확인",
        "소급공제 뒤 결손금이 줄거나 직전 연도 세액이 경정되면 환급세액에 이자상당액을 더해 징수될 수 있음(loss_carryback_reassessment)",
    ]
    limits = [
        "후보는 전액 이월, 최대 소급, 환급 한도까지만 소급, 직전 연도 세율 구간 경계, 입력한 금액만 비교함 — 모든 금액을 탐색한 최적값은 아님",
        "지방소득세, 최저한세, 세액공제·감면의 변동, 농어촌특별세는 넣지 않음",
    ]
    if latest_used:
        latest = _table_year(kind, latest_used[0])
        limits.insert(0, f"{latest_used[0]}년{'~' + str(latest_used[-1]) + '년' if len(latest_used) > 1 else ''}은 세율표가 없어 가장 최근 표({latest}년)로 계산함 — 세율이 바뀌면 달라짐")
    if kind == "법인":
        limits.append("이월공제 한도는 " + ("중소기업 100%로 봄(앞으로도 중소기업이라는 가정)" if stays_sme else "일반법인 한도(법인세법 제13조제1항 단서)로 계산")
                      + ". 1년 미만 사업연도, 토지등 양도소득에 대한 법인세는 계산하지 않음")
    else:
        limits.append("개인은 직전 종합소득이 전부 그 중소기업 사업소득이고, 앞으로의 과세표준에서 이월결손금을 전부 뺄 수 있다고 봄(금융소득 등 공제 제한, 추계신고 시 공제 배제는 넣지 않음)")
    if rate_applies("wht_loss.temporary_carryback", year):
        notes.append(f"{year}년 발생 결손금에는 소급공제 한시 특례(당시 조세특례제한법 제8조의4)가 있었음 — 직전 1개 연도 일반 규정만 비교")

    diff = best["현재가치"] - all_forward["현재가치"]
    if best is all_forward:
        verdict = "입력한 가정에서는 전액 이월이 후보 가운데 가장 큼(또는 소급공제로 돌려받을 세액이 없음)"
    else:
        verdict = f"입력한 가정에서는 '{best['후보']}'({best['소급공제_결손금']:,}원 소급)이 후보 가운데 가장 큼 — 전액 이월보다 현재가치 {diff:,}원 많음"
    basis = (["법인세법 제72조제1항", "법인세법 시행령 제110조제1항", "법인세법 제13조제1항", "법인세법 제55조"] if kind == "법인"
             else ["소득세법 제85조의2제1항", "소득세법 시행령 제149조의2제2항", "소득세법 제45조제3항", "소득세법 제55조"])
    return {"결과": {"비교표": rows, "가장_큰_후보": best["후보"], "판단": verdict,
                   "이월공제_기간": f"{year}년 발생분 {span}년({year + span}년까지)", "할인율": f"연 {discount_rate_pct}%"},
            "근거": ", ".join(basis), "한계": limits, "주의": notes}
