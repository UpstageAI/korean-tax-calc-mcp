"""지방세기본법 제53조~제57조 일반 규정과 시행령 제34조 (2026-12-26 대조).
현행 법률 제22017호·시행령 제36728호(2026-10-02 시행).
https://www.law.go.kr/LSW/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1031175765
https://www.law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1033812591
https://www.law.go.kr/LSW/lsLinkCommonInfo.do?lsJoLnkSeq=1033461733
"""

from datetime import date, timedelta
from fractions import Fraction

from . import errors
from .calc_deadline import CIVIL_161_FROM, add_months, nonbusiness, roll
from .calc_income import _civil_months_elapsed
from .calc_local_withholding_penalty import daily_rate_segments
from .exact import exact, floor_won
from .rate_table import rate_applies, rate_rows, select_rate
from .verified_note import after_verified_note

# 법률 제16854호 부칙 제1조·제5조·제14조, 제17768호 부칙 제1조제5호·제6조.
FIRST_DATE = rate_rows("proc_local.filing_due")[0].start
_VERIFICATION = rate_rows("proc_local.penalty_verification")[-1]
VERIFIED_THROUGH = date.fromisoformat(_VERIFICATION.value["verified_through"])
# 공포됐지만 시행 전인 개정: PENDING_CHECKED_ON에 제53조~제57조·시행령 제34조를 2027-01-01과 PENDING_CHECKED_UNTIL 기준으로 조회해
# 같은 시행본(2026.10.2.)이 나와 없음(None). 새 개정이 공포되면 사람이 그 시행일을 PENDING_FROM에 넣는다(자동으로 알아내지 않음) —
# 그날부터는 무신고·과소신고가산세와 신고 감면을 계산하지 않는다. 넣을 때 부칙 적용례를 보고 막는 기준 날짜(신고일인지 부과 시점인지)를 정한다.
PENDING_CHECKED_ON = _VERIFICATION.start
PENDING_CHECKED_UNTIL = date.fromisoformat(_VERIFICATION.value["pending_checked_until"])
PENDING_FROM: date | None = None
_CHECKED_ARTICLES = "지방세기본법 제53조~제57조·시행령 제34조"
# (본세 성립일, 제55조 제1·2호 한도, 고지 후 정률, 월 이율, 기간 한도, 소액 제외 기준)
PAYMENT_RULES = tuple((r.start, *r.value) for r in rate_rows("proc_local.payment"))
NEW_LAW_DATE = PAYMENT_RULES[1][0]
LATE_RELIEF = ((1, 50, "가"), (3, 30, "나"), (6, 20, "다"))
AMENDED_RELIEF = ((1, 90, "가"), (3, 75, "나"), (6, 50, "다"), (12, 30, "라"),
                  (18, 20, "마"), (24, 10, "바"))
DAY = timedelta(days=1)


def latest_filing_date(filing_due, filed_on, amended_on):
    return max(d for d in (filing_due, filed_on, amended_on) if d is not None)


def filing_verification_note(items: dict, filing_due, filed_on, amended_on) -> str | None:
    """무신고·과소신고가산세가 계산됐고 그 기준 날짜(법정신고기한·신고일·수정신고일)가 확인 기준일 뒤면 붙일 안내."""
    if filing_due is None or not any(name in items for name in ("무신고가산세", "과소신고가산세")):
        return None
    latest = latest_filing_date(filing_due, filed_on, amended_on)
    if latest <= VERIFIED_THROUGH:
        return None
    if PENDING_FROM is not None:
        known = f"{_CHECKED_ARTICLES}에 {PENDING_FROM.isoformat()} 시행 개정이 공포되어 있음 — 이 날짜는 그 전이라 확인 기준일 현재 규정으로 계산"
    elif latest <= PENDING_CHECKED_UNTIL:
        known = f"{_CHECKED_ARTICLES}에 시행 예정으로 공포된 개정은 {PENDING_CHECKED_ON.isoformat()} 조회 기준 없음"
    else:
        known = None
    return "무신고·과소신고가산세와 신고 감면: 법정신고기한·신고일·수정신고일이 " + after_verified_note(VERIFIED_THROUGH, known)


def _payment_rate_segments(due, until):
    verified_days = (min(until, VERIFIED_THROUGH) - due).days
    segments = daily_rate_segments(due, verified_days) if verified_days > 0 else []
    if until > VERIFIED_THROUGH:
        start = max(due, VERIFIED_THROUGH) + DAY
        last_rate, = daily_rate_segments(VERIFIED_THROUGH - DAY, 1)
        segments.append({**last_rate, "시작": start.isoformat(), "끝": until.isoformat(),
                         "일수": (until - start).days + 1, "예상액": True})
    return segments


def _relief_band(filing_due, relief_date, table):
    # 민법 제160조: 기산일의 대응일 전날 만료, 대응일이 없는 달은 말일 만료.
    start = filing_due + DAY
    for months, percent, letter in table:
        anniversary = add_months(start, months)
        expires = anniversary - DAY if anniversary.day == start.day else anniversary
        if relief_date <= expires:
            return percent, letter, False
        # 기간의 말일이 토요일·공휴일이면 그 다음 날 만료(제23조 — 민법 제161조). 제24조 기한 특례는 신고·납부 '기한'에 붙는 것이라 여기 쓰지 않음.
        if expires < CIVIL_161_FROM:                  # 그 전 민법 제161조 문언은 대조하지 않아 늘리지 않음(국세와 같음)
            continue
        adjusted = roll(expires, labor_day=False)
        if adjusted["표_밖_연도"] and relief_date <= expires + 7 * DAY:     # 표 밖 연도는 설·추석 등을 몰라 말일 뒤 7일 안의 신고만 정하지 않음
            raise errors.OutOfRange(f"감면기간 말일 {expires.isoformat()}이 공휴일표 밖 연도라 휴일로 늘어나는지 확인하지 못함(제23조·민법 제161조) — 감면율을 정하지 않음")
        if relief_date <= adjusted["날짜"]:
            return percent, letter, True
    return 0, "", False


def _filing_charge(late, base, fraud, fraud_tax):
    if late:
        rate, basis = (40, "제53조제2항") if fraud else (20, "제53조제1항")
    elif not fraud:
        rate, basis = 10, "제54조제1항"
    else:
        if fraud_tax is None:
            raise ValueError("부정 과소신고 세액(fraud_tax)이 필요합니다. 구분이 곤란하면 시행령 제33조의 안분액을 확인하세요.")
        ordinary = base - fraud_tax
        return (Fraction(fraud_tax * 40 + ordinary * 10, 100),
                f"{fraud_tax} × 40% + {ordinary} × 10%", "제54조제2항제1호·제2호")
    return Fraction(base * rate, 100), f"{base} × {rate}%", basis


def _filing_penalty(late, base, fraud, fraud_tax, filing_due, relief_date, foreknown, notice, notice_on):
    amount, formula, basis = _filing_charge(late, base, fraud, fraud_tax)
    pending = None
    if relief_date and foreknown is not True:
        if notice and (notice_on is None or relief_date >= notice_on):
            raise ValueError("제49조·제51조에 따른 결정·경정 통지 전의 유효한 신고인지 확인하세요.")
        percent, letter, extended = _relief_band(filing_due, relief_date, LATE_RELIEF if late else AMENDED_RELIEF)
        if percent:
            ref = f"제57조제2항제{2 if late else 1}호{letter}목" + ("(감면기간 말일이 토요일·공휴일이라 다음 날까지 — 제23조·민법 제161조)" if extended else "")
            if foreknown is None:
                pending = f"{ref}. 결정·경정 사전 인지 여부 확인. 감면 요건 충족 시 {percent}% 감면."
            else:
                amount *= Fraction(100 - percent, 100)
                formula = f"({formula}) × (1 − {percent}%)"
                basis += f"·{ref}"
    return amount, formula, f"지방세기본법 {basis}", pending


def calculate(*, tax, principal, reported_tax, paid_tax, filing_due, filed_on, payment_due,
              paid_on, as_of, notice, notice_on, notice_due, notice_amount, accrued_on,
              fraud, fraud_tax, amended_on, foreknown, decision_on):
    items, pending, segments = {}, [], []
    incomplete = False
    gross_relief = False
    payment_total = Fraction(0)
    verified_payment = Fraction(0)
    projected = False

    def add(name, value, formula, basis, capped=False, *, verified=None):
        nonlocal payment_total, verified_payment
        if name.startswith("납부지연가산세"):
            payment_total += value
            verified_payment += value if verified is None else verified
        items[name] = {"금액": floor_won(value), "산식": formula, "근거": basis, "한도_적용": capped}

    if ((payment_due is not None and not rate_applies("proc_local.payment_due", payment_due))
            or (filing_due is not None and not rate_applies("proc_local.filing_due", filing_due))):
        raise errors.OutOfRange("신고·납부기한 2020-01-01 이후분을 지원합니다")
    for label, due in (("신고기한", filing_due), ("납부기한", payment_due), ("고지서 납부기한", notice_due)):
        if due and nonbusiness(due):
            following = roll(due)["날짜"]
            raise ValueError(f"{label} {due}은 휴일입니다. 제24조 특례·연장을 반영한 실제 기한을 확인하세요(통상 {following}).")
    if not 0 <= paid_tax <= principal or reported_tax < 0 or principal < 0:
        raise ValueError("세액은 0 이상, 납부한 본세는 본세액 이하여야 합니다")
    if (paid_on is None) != (paid_tax == 0):
        raise ValueError("납부한 본세가 있으면 실제 납부일을 함께 넣으세요")
    end = as_of or paid_on
    if end is None or any(d > end for d in (paid_on, filed_on, amended_on, notice_on, decision_on) if d):
        raise ValueError("실제 신고·납부·고지·결정일 이후의 계산 기준일(as_of)이 필요합니다")
    if accrued_on and accrued_on > payment_due:
        raise ValueError("본세 성립일은 납부기한 이하여야 합니다")
    if not notice and any(x is not None for x in (notice_on, notice_due, notice_amount, decision_on)):
        raise ValueError("고지 관련 입력이 있으면 notice=true로 넣으세요")
    if notice_on and notice_due and notice_on > notice_due:
        raise ValueError("고지서 납부기한은 고지일 이후여야 합니다")
    if notice_due and notice_due < payment_due:
        raise ValueError("고지서 납부기한이 법정납부기한보다 빠릅니다")
    if decision_on and notice_on and decision_on > notice_on:
        raise ValueError("부과결정일은 그 결정의 납세고지일 이하여야 합니다")
    if filed_on is None and reported_tax:
        raise ValueError("신고한 세액이 있으면 실제 신고일을 넣으세요")
    if filing_due is None and (not notice or any(x is not None for x in (filed_on, amended_on, fraud_tax))):
        raise ValueError("신고납부 세목은 법정신고기한을 넣으세요")
    if amended_on and (filed_on is None or filed_on > filing_due or amended_on <= filing_due):
        raise ValueError("수정신고일은 기한 내 최초신고가 있고 법정신고기한이 지난 경우에 입력하세요")

    if filing_due and end > filing_due:
        late = filed_on is None or filed_on > filing_due
        base = principal if late else max(0, principal - reported_tax)
        if fraud_tax is not None and (late or not fraud or not 0 <= fraud_tax <= base):
            raise ValueError("부정 과소신고 세액은 기한 내 신고의 과소신고액 범위에서 입력하세요")
        if base:
            # 무신고·과소신고가산세와 신고 감면은 법정신고기한·실제 신고일·수정신고일로 정해짐(계산 기준일 as_of와 무관).
            # 그 날짜가 시행 예정 개정의 시행일 이후면 막고, 확인 기준일 뒤일 뿐이면 값을 내고 도구가 주의를 붙인다(filing_dates_after_verified).
            if PENDING_FROM is not None and latest_filing_date(filing_due, filed_on, amended_on) >= PENDING_FROM:
                raise errors.OutOfRange(f"무신고·과소신고가산세와 신고 감면은 법정신고기한·신고일·수정신고일이 {PENDING_FROM} 전인 경우까지 지원합니다"
                                 f"({PENDING_FROM} 시행 개정이 공포되어 있음 — 그날부터의 날짜는 계산하지 않음).")
            try:
                value, formula, basis, relief_note = _filing_penalty(
                    late, base, fraud, fraud_tax, filing_due, filed_on if late else amended_on,
                    foreknown, notice, notice_on,
                )
            except ValueError as exc:
                pending.append(str(exc))
                incomplete = True
            else:
                add("무신고가산세" if late else "과소신고가산세", value, formula, basis)
                if relief_note:
                    gross_relief = True
                    pending.append(relief_note)

    if as_of is None and paid_tax < principal:
        pending.append("미납 잔액은 실제 납부일 현재까지만 계산했습니다. 이후 금액에는 as_of가 필요합니다.")

    if notice and end > payment_due and (paid_tax < principal or (paid_on and paid_on > payment_due)):
        if accrued_on is None:
            pending.append("고지 후 적용 법령을 가르려면 본세 성립일(accrued_on)이 필요합니다. 법률 제17768호 부칙 제6조.")
        if notice_due is None:
            pending.append("고지 후 금액을 계산하려면 고지서 납부기한(notice_due)이 필요합니다.")
        if accrued_on is None or notice_due is None:
            incomplete = True

    rule = select_rate("proc_local.payment", accrued_on) if accrued_on else None
    cap_rate, post_rate, monthly_rate, month_cap, small_notice = rule.value if rule else PAYMENT_RULES[0][1:]
    portions = [(paid_tax, paid_on), (principal - paid_tax, end)]

    if filing_due is not None:
        # 종전 제55조제1항제1호의 일수 종점은 부과결정일, 개정 규정은 납세고지일.
        cutoff = notice_on if post_rate else decision_on
        daily = Fraction(0)
        terms = []
        daily_base = 0
        capped = Fraction(0)
        verified_capped = Fraction(0)
        for amount, until in portions:
            if not amount or until <= payment_due:
                continue
            if notice and (accrued_on is None or cutoff is None):
                incomplete = True
                pending.append("제55조제1항제1호 일수분은 본세 성립일과 적용 규정에 따른 고지일 또는 부과결정일이 필요합니다.")
                continue
            daily_end = min(until, cutoff or until)
            if daily_end <= payment_due:
                continue
            daily_base += amount
            portion_daily = Fraction(0)
            verified_daily = Fraction(0)
            for segment in _payment_rate_segments(payment_due, daily_end):
                charge = amount * segment["일수"] * exact(segment["이율"])
                portion_daily += charge
                if segment.get("예상액"):
                    projected = True
                else:
                    verified_daily += charge
                terms.append(f"{amount} × {segment['일수']}일 × {segment['이율']}")
                segments.append({**segment, "대상세액": amount})
            daily += portion_daily
            capped += min(portion_daily, amount * exact(cap_rate))
            verified_capped += min(verified_daily, amount * exact(cap_rate))
        if terms:
            cap = daily_base * exact(cap_rate)
            add("납부지연가산세_일수분", capped, " + ".join(terms) + f" (미납분별 {cap_rate} 한도, 합계 최대 {floor_won(cap)}원)",
                "지방세기본법 제55조제1항제1호·시행령 제34조", daily > capped, verified=verified_capped)

    if notice and notice_due and end > notice_due:
        overdue = [(amount, until) for amount, until in portions
                   if amount and until > notice_due]
        if overdue and accrued_on and post_rate is None:
            pending.append("2024년 전 본세 성립분의 고지 후 금액은 종전 지방세징수법 가산금·중가산금 적용 여부를 확인하세요.")
            incomplete = True
        if overdue and post_rate:
            post_base = sum(amount for amount, _ in overdue)
            if notice_due >= VERIFIED_THROUGH:
                projected = True
            if notice_amount is not None and notice_amount < post_base:
                raise ValueError("고지서별·세목별 세액은 해당 고지의 미납 본세 이상이어야 합니다")
            add("납부지연가산세_고지후정률", post_base * exact(post_rate), f"{post_base} × 3%",
                "지방세기본법 제55조제1항제3호",
                verified=post_base * exact(post_rate) if notice_due < VERIFIED_THROUGH else 0)
            month_counts = [(amount, _civil_months_elapsed(notice_due + DAY, until - DAY,
                                                           cap=month_cap + 1))
                            for amount, until in overdue]
            if any(months for _, months in month_counts) and notice_amount is None:
                pending.append("제55조제4항 월분 소액 제외 판정에는 납세고지서별·세목별 세액(notice_amount)이 필요합니다.")
                incomplete = True
            if notice_amount is not None and notice_amount >= small_notice:
                amount_months = sum(amount * min(months, month_cap) for amount, months in month_counts)
                verified_amount_months = amount_months
                if any(until > VERIFIED_THROUGH for _, until in overdue):
                    verified_months = _civil_months_elapsed(notice_due + DAY, VERIFIED_THROUGH - DAY, cap=month_cap)
                    verified_amount_months = sum(amount * min(months, verified_months) for amount, months in month_counts)
                    if amount_months > verified_amount_months:
                        projected = True
                add("납부지연가산세_고지후월분", amount_months * exact(monthly_rate),
                    " + ".join(f"{amount} × {min(months, month_cap)}개월 × 0.66%" for amount, months in month_counts),
                    "지방세기본법 제55조제1항제4호·제4항, 시행령 제34조제2항",
                    any(months > month_cap for _, months in month_counts), verified=verified_amount_months * exact(monthly_rate))
            elif notice_amount is not None:
                add("납부지연가산세_고지후월분", 0, f"고지서별·세목별 세액 {notice_amount}원 < {small_notice}원",
                    "지방세기본법 제55조제4항")

    if items:
        pending.append("제57조제1항 기한연장 사유·정당한 사유 및 제2항제3호·제4호 개별 감면 요건을 확인하세요.")
    if "과소신고가산세" in items:
        pending.append("신고 당시 소유권에 대한 소송으로 상속재산으로 확정되지 아니하여 과소신고한 경우에는 과소신고가산세를 부과하지 않습니다(제54조제3항제1호) — 해당 여부는 별도 판정이 필요합니다.")
    if "지방소득세" in tax:
        pending.append("양도소득에 대한 지방소득세의 증여의제이익 변경 예외(제54조제3항제2호·제55조제2항), 지방소득세의 과세기간 착오 신고납부(제55조제3항)와 초과환급신고(제54조제1항)는 별도 판정이 필요합니다.")
    if any(name.startswith("납부지연가산세") for name in items):
        pending.append("지방세관계법에 따라 가산하여 납부할 이자상당액이 있으면 납부지연가산세의 기준 세액에 더합니다(제55조제1항 각 호) — principal에는 이자상당액을 넣지 않으므로(제53조·제54조는 제외) 이 계산에는 빠져 있습니다.")
    if "지방소득세" in tax or any(name.startswith("납부지연가산세") for name in items):
        pending.append("환급받아야 할 세액보다 많이 환급받은 초과환급분의 납부지연가산세(제55조제1항제2호, 환급받은 날의 다음 날부터)는 이 도구가 계산하지 않습니다.")
    if notice and post_rate and any("고지후" in name for name in items):
        pending.append("납세의무자가 지방자치단체·지방자치단체조합이면 고지 후 가산세(제55조제1항제3호·제4호)를 적용하지 않습니다(제55조제5항) — 별도 확인이 필요합니다.")
    # 제55조제1항: 각 호를 합산한 뒤 원 미만을 버린다. 제53조·제54조는 별도 가산세다.
    subtotal = floor_won(payment_total) + sum(
        items[name]["금액"] for name in ("무신고가산세", "과소신고가산세") if name in items
    )
    result = {"세목": tax, "계산기준일": end.isoformat(), "가산세별": items,
            "합계": None if incomplete else subtotal, "합계_기준": "감면 전" if gross_relief else "입력한 일반 요건", "계산된_소계": subtotal,
            "한도_적용": any(item["한도_적용"] for item in items.values()),
            "기간별_이율": segments, "판정 필요": list(dict.fromkeys(pending))}
    filing_note = filing_verification_note(items, filing_due, filed_on, amended_on)
    if filing_note:
        result["신고가산세_법령확인"] = filing_note
    if projected:
        confirmed = floor_won(verified_payment)
        result["납부지연가산세_구분"] = {
            "법령_확인일": VERIFIED_THROUGH.isoformat(), "확인일까지_금액": confirmed,
            "확인일_이후_예상액": floor_won(payment_total) - confirmed,
        }
        result["합계_기준"] = "확인일 이후 예상액 포함"
        result["판정 필요"].append(
            f"법령 확인일({VERIFIED_THROUGH}) 이후분은 마지막 확인 이율과 한도가 유지된다는 가정의 예상액입니다. "
            f"조문 MCP에서 기준일(as_of={end.isoformat()})의 지방세기본법 제55조·시행령 제34조와 부칙을 확인하세요."
        )
    return result
