"""혼성금융상품 거래에 따른 지급이자 — 손금불산입·익금산입 금액과 이자 상당액(금액만).

근거:
- 2021.1.1. 전에 지급한 이자분: 구 국제조세조정에 관한 법률 제15조의3(2020.12.22. 전부개정 전), 구 시행령 제28조의4
  — 지급한 사업연도에 손금불산입(제1항), 손금에 넣었다가 뒤에 안 경우 적정기간 종료일이 속하는 사업연도에 익금산입·이자상당액(제3항).
  법률 제17651호 부칙 제24조: 이 법 시행 전에 지급한 이자분은 제25조제2항의 개정규정에도 불구하고 종전 법률 제15조의3에 따른다.
- 2021.1.1. 이후 개시 사업연도에 지급한 이자: 국제조세조정에 관한 법률 제25조제2항, 시행령 제58조·제59조
  — 적정기간 종료일이 속하는 사업연도에 익금산입, 이자 상당액을 그 사업연도 법인세에 더해 납부.
이자 상당액 율(1일): 1만분의 3(2019.2.11.까지) → 10만분의 25(2019.2.12.~) → 10만분의 22(2022.2.15.~, 대통령령 제32423호 부칙 제8조 — 그 뒤 납부분은 날짜로 나눔).
2019.2.11.까지 기간의 나눔: 구 제15조의3 분은 대통령령 제29525호 부칙 제7조(2019.2.12. 이후 납부·부과하면 그 전일까지는 종전 1만분의 3).
제15조의3은 법률 제15221호로 신설(2018.1.1. 시행, 부칙 제2조: 2018.1.1. 이후 개시 과세연도분부터), 시행령 제28조의4는 대통령령 제28643호로 신설(2018.2.13. 공포·시행, 이 조의 적용례 없음).
혼성금융상품·국외특수관계인 해당 여부, 상대국에서 과세되지 않은 금액은 조문 MCP(korean-tax-mcp)에서 확인한 값을 받는다.
"""
from typing import TYPE_CHECKING
from datetime import date, timedelta
from fractions import Fraction

from . import errors
from .rate_table import rate_bounds, rate_rows, select_rate
from .inputs import need
from .verified2027 import YEAR_2027_START

NEW_FROM = rate_rows("intl_tp.hybrid_payment")[-1].start          # 법률 제17651호 시행
_DAILY_30, _DAILY_25, _DAILY_22 = rate_rows("intl_tp.daily_rate")
RATE_25_FROM = _DAILY_25.start     # 1일 10만분의 25(대통령령 제29525호)
RATE_22_FROM = _DAILY_22.start     # 1일 10만분의 22(대통령령 제32423호)
_FIRST, _LAST = rate_bounds("intl_tp.hybrid_payment")
OLD_FROM = rate_bounds("intl_tp.hybrid_period")[0]         # 구 제15조의3 신설(법률 제15221호 부칙 제1조·제2조)
DECREE_FROM = rate_rows("intl_tp.hybrid_payment")[1].start      # 구 시행령 제28조의4 신설(대통령령 제28643호)
OLD = "구 제15조의3(2021.1.1. 전 지급분 — 법률 제17651호 부칙 제24조)"
NEW = "제25조제2항(2021.1.1. 이후 개시 사업연도 지급분)"


def _month_end_after(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    first_next = date(d.year + y + (m + 1) // 12, (m + 1) % 12 + 1, 1)
    return first_next - timedelta(days=1)


def _untaxed_ratio(dividend, untaxed):
    """과세되지 않은 금액의 비율(시행령 제59조제1항·제2항, 구 시행령 제28조의4제3항·제4항). → (Fraction, 설명)"""
    taxed = dividend - untaxed
    if untaxed == 0:
        return Fraction(0), "상대방 배당소득이 모두 과세소득에 포함됨 — 과세되지 않은 금액 없음"
    if taxed == 0:
        return Fraction(1), "상대방 배당소득 전부가 과세소득에 포함되지 않음 — 전체 금액"
    if taxed * 10 < dividend:
        return Fraction(untaxed, dividend), f"과세소득에 포함된 금액 {taxed:,}원이 배당소득 {dividend:,}원의 10% 미만 — 포함되지 않은 {untaxed:,}원"
    return Fraction(0), f"과세소득에 포함된 금액 {taxed:,}원이 배당소득 {dividend:,}원의 10% 이상 — 과세되지 않은 금액의 범위에 들지 않음"


def _interest_charge(regime, tax_difference, fiscal_end, inclusion_fy_end, payment_date):
    """이자 상당액. → (금액 | None, 계산 dict, 확인할 것 list). 구 제도에서 2022.2.15. 이후 기간이 있으면 두 율을 함께 보인다."""
    start, end = fiscal_end + timedelta(days=1), inclusion_fy_end
    payment_rate = select_rate("intl_tp.interest_payment", payment_date)
    split_2019 = payment_rate is not None and payment_rate.value["split_2019"]
    if start < RATE_25_FROM:
        # 원문(2026-12-26 대조): 구 시행령 제28조의4제7항제2호(2018.2.13.·2019.1.1. 시행본)는 1일 1만분의 3.
        # 대통령령 제29525호 부칙 제7조: 이 영 시행(2019.2.12.) 이후 납부 또는 부과하는 경우 제28조의4제7항 이자상당액 기간 중 시행일 전일까지는
        # 같은 항 제2호의 개정규정에도 불구하고 종전 규정(1만분의 3). 그 전에 납부했으면 개정 전이라 전 기간 1만분의 3.
        cut = min(end, RATE_25_FROM - timedelta(days=1))
        if not split_2019:
            segs = [(start, end, _DAILY_30.value)]
        else:
            segs = [(start, cut, _DAILY_30.value)] + ([(RATE_25_FROM, end, _DAILY_25.value)] if end >= RATE_25_FROM else [])
        total = sum(Fraction(tax_difference * ((b - a).days + 1) * r, 100_000) for a, b, r in segs)
        return int(total), {"기간": f"{start.isoformat()}~{end.isoformat()}(손금에 산입한 사업연도의 다음 사업연도 개시일 ~ 익금에 산입한 사업연도 종료일)",
                            "구간": [{"기간": f"{a.isoformat()}~{b.isoformat()}", "일수": (b - a).days + 1, "율": f"1일 10만분의 {r}",
                                     "금액": f"{tax_difference:,} × {(b - a).days + 1} × {r}/100,000"} for a, b, r in segs],
                            "납부일": payment_date.isoformat(),
                            "근거": ("납부일이 2019.2.12. 전 — 대통령령 제29525호 개정 전이라 전 기간 1일 1만분의 3(구 시행령 제28조의4제7항제2호)" if not split_2019
                                   else "2019.2.11.까지 1일 1만분의 3, 2019.2.12.부터 10만분의 25 — 대통령령 제29525호 부칙 제7조")}, []
    segs = []
    if regime == "신" and payment_rate and payment_rate.value["split_2022"] and end >= RATE_22_FROM:
        if start < RATE_22_FROM:
            segs.append((start, RATE_22_FROM - timedelta(days=1), _DAILY_25.value))
        segs.append((max(start, RATE_22_FROM), end, _DAILY_22.value))
    else:
        segs.append((start, end, _DAILY_25.value))
    total = sum(Fraction(tax_difference * ((b - a).days + 1) * r, 100_000) for a, b, r in segs)
    계산 = {"기간": f"{start.isoformat()}~{end.isoformat()}(손금에 산입한 사업연도의 다음 사업연도 개시일 ~ 익금에 산입한 사업연도 종료일)",
           "구간": [{"기간": f"{a.isoformat()}~{b.isoformat()}", "일수": (b - a).days + 1, "율": f"1일 10만분의 {r}",
                    "금액": f"{tax_difference:,} × {(b - a).days + 1} × {r}/100,000"} for a, b, r in segs],
           "납부일": payment_date.isoformat()}
    확인 = []
    return int(total), 계산, 확인


def hybrid_instrument_interest(paid_on: date, fiscal_start: date, fiscal_end: date, interest_paid: int, dividend_untaxed: int,
                               dividend_received: int | None = None, period_end: date | None = None, inclusion_fy_end: date | None = None,
                               already_deducted: bool = False, tax_difference: int | None = None, payment_date: date | None = None) -> dict:
    payment = select_rate("intl_tp.hybrid_payment", paid_on)
    errors.require_range(payment is not None, f"paid_on은 {_FIRST.isoformat()}~{_LAST.isoformat()} — 구 제15조의3은 2018.1.1. 시행(법률 제15221호)이라 그 전 지급분은 대상 아님")
    need(fiscal_start <= paid_on <= fiscal_end, "paid_on은 fiscal_start~fiscal_end(이자를 지급한 사업연도) 안")
    period = select_rate("intl_tp.hybrid_period", fiscal_start)
    errors.require_range(period is not None, "fiscal_start가 2018.1.1. 전 — 구 제15조의3은 2018.1.1. 이후 개시하는 과세연도분부터 적용(법률 제15221호 부칙 제2조)이라 그 전 개시 사업연도의 지급이자는 대상 아님")
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert payment is not None and period is not None  # 위 require_range에서 None이면 이미 예외
    need((fiscal_end - fiscal_start).days <= 365, "fiscal_start~fiscal_end는 1년 이하")
    need(type(interest_paid) is int and interest_paid > 0, "interest_paid(지급한 이자등, 원)는 양의 정수")
    dividend = interest_paid if dividend_received is None else dividend_received
    need(type(dividend) is int and dividend > 0, "dividend_received(상대방이 받은 배당소득 금액, 원)는 양의 정수")
    need(type(dividend_untaxed) is int and 0 <= dividend_untaxed <= dividend, "dividend_untaxed는 0 이상 dividend_received 이하의 정수(원)")
    need(tax_difference is None or (type(tax_difference) is int and tax_difference >= 0), "tax_difference(법인세액의 차액, 원)는 0 이상의 정수")
    if period_end is not None:
        need(fiscal_end < period_end <= fiscal_end + timedelta(days=731),
             "period_end(적정기간 종료일)는 지급한 사업연도 종료일 뒤, 그 종료일부터 12개월 이내에 개시하는 상대방 사업연도의 종료일(시행령 제58조)")
    if inclusion_fy_end is not None:
        need(period_end is not None, "inclusion_fy_end를 넣으면 period_end(적정기간 종료일)도 함께")
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert period_end is not None  # 바로 위 need에서 확인
        need(period_end <= inclusion_fy_end < period_end + timedelta(days=366), "inclusion_fy_end는 적정기간 종료일이 속하는 내국법인 사업연도의 종료일")
    if payment_date is not None:
        need(inclusion_fy_end is not None and payment_date > inclusion_fy_end, "payment_date(이자 상당액 납부일)는 inclusion_fy_end(익금산입 사업연도 종료일) 뒤 — inclusion_fy_end와 함께 넣음")

    비율, 비율설명 = _untaxed_ratio(dividend, dividend_untaxed)
    금액 = int(Fraction(interest_paid) * 비율)
    판단 = [{"항목": "과세되지 않은 금액", "결론": 비율설명 + f" → {interest_paid:,}원 × {비율.numerator:,}/{비율.denominator:,} = {금액:,}원" if 비율 else 비율설명,
             "근거": "국제조세조정에 관한 법률 시행령 제59조제1항·제2항(2021.1.1. 전 지급분은 구 시행령 제28조의4제3항·제4항)"}]
    주의 = ["혼성금융상품·국외특수관계인 해당 여부, 상대국에서 배당소득으로 취급되어 과세되지 않은 금액은 조문 MCP(korean-tax-mcp)에서 확인한 값으로 넣음 — 이 도구는 금액만 계산",
            "원 미만은 버림(손금불산입·익금산입액, 이자 상당액)",
            "10% 판정을 배당소득 금액 기준으로 함 — 구 시행령 제28조의4제3항제2호는 '배당소득의 100분의 10', 시행령 제59조제1항제2호는 '이자등의 10퍼센트'라 dividend_received를 이자와 다르게 넣으면 두 기준이 갈릴 수 있음. 조문 MCP에서 확인"]

    def one(regime):
        if regime == "구" and not already_deducted:
            r = {"적용": OLD, "처리": "이자를 지급한 사업연도에 손금불산입", "사업연도": f"{fiscal_start.isoformat()}~{fiscal_end.isoformat()}",
                 "금액": 금액, "소득처분": "기타사외유출" if 금액 else None}
            return r, ["손금불산입한 뒤 적정기간 안에 상대국에서 배당소득의 10% 이상이 과세소득에 포함되면 적정기간 종료일이 속하는 사업연도에 같은 금액을 손금산입할 수 있음(구 제15조의3제2항, 구 시행령 제28조의4제5항)"], []
        r = {"적용": OLD if regime == "구" else NEW, "처리": "적정기간 종료일이 속하는 사업연도에 익금산입", "금액": 금액, "소득처분": "기타사외유출" if 금액 else None,
             "적정기간 종료일": period_end.isoformat() if period_end else None,
             "사업연도 종료일": inclusion_fy_end.isoformat() if inclusion_fy_end else None, "이자 상당액": None}
        주, 확 = [], []
        if regime == "구":
            주.append("손금에 넣었다가 뒤에 구 제15조의3제1항에 해당하는 것을 안 경우(같은 조 제3항) — 넣은 대로")
        if not 금액:
            return r, 주, 확
        if tax_difference is None or inclusion_fy_end is None:
            확.append("이자 상당액은 tax_difference(지급 사업연도에 이 금액을 손금에 넣지 않았다면 생겼을 법인세액의 차액)와 period_end·inclusion_fy_end를 넣어야 계산함")
            return r, 주, 확
        pay = payment_date or _month_end_after(inclusion_fy_end, 3)
        if payment_date is None:
            주.append(f"이자 상당액 납부일을 넣지 않아 익금산입 사업연도의 법인세 신고기한({pay.isoformat()}, 종료일이 속하는 달의 말일부터 3개월 — 법인세법 제60조, 휴일 연장은 보지 않음)으로 봄")
        r["이자 상당액"], r["이자 상당액 계산"], c = _interest_charge(regime, tax_difference, fiscal_end, inclusion_fy_end, pay)
        if regime == "구" and r["이자 상당액"] is not None and inclusion_fy_end >= RATE_22_FROM:
            c.append("2021.1.1. 전 지급분은 종전 법률 제15조의3과 종전 시행령(1일 10만분의 25)으로 계산함 — 2022.2.15. 개정(10만분의 22, 부칙 제8조)은 '법 제25조제2항 후단' 이자 상당액에 관한 것이라 넣지 않았음(해석). 조문 MCP에서 확인")
        확 += c
        return r, 주, 확

    if not payment.value["decree"]:
        주의.append("구 시행령 제28조의4는 2018.2.13. 공포·시행(대통령령 제28643호, 이 조의 적용례 없음) — 그 전 지급분도 지급 사업연도 소득금액을 그 영으로 계산함(해석). 조문 MCP에서 확인")
    if payment.value["old"]:
        regimes = ["구"]
        판단.append({"항목": "적용 조문", "결론": f"지급일 {paid_on.isoformat()} — 2021.1.1. 전에 지급한 이자분이라 종전 법률 제15조의3", "근거": "법률 제17651호 부칙 제24조"})
    elif period.value == "신":
        regimes = ["신"]
        판단.append({"항목": "적용 조문", "결론": f"사업연도 개시일 {fiscal_start.isoformat()} — 2021.1.1. 이후 개시 사업연도라 제25조", "근거": "법률 제17651호 부칙 제2조"})
    else:
        regimes = ["구", "신"]
        판단.append({"항목": "적용 조문", "결론": f"확인 필요 — 2021.1.1. 전에 개시한 사업연도({fiscal_start.isoformat()} 개시) 안에서 2021.1.1. 이후({paid_on.isoformat()}) 지급한 이자. "
                     "부칙 제2조(2021.1.1. 이후 개시 과세연도분부터)로 보면 종전 제15조의3, 부칙 제24조('시행 전에 지급한 이자분'만 종전)로 보면 제25조 — 두 경우를 함께 보임",
                     "근거": "법률 제17651호 부칙 제2조·제24조"})
    rows = {rg: one(rg) for rg in regimes}
    확인 = []
    if len(regimes) == 1:
        결과, 주, 확 = rows[regimes[0]]
        주의 += 주
        확인 += 확
    else:
        결과 = {"경우별": {("종전 제15조의3: " + rows["구"][0]["처리"]): rows["구"][0], ("제25조: " + rows["신"][0]["처리"]): rows["신"][0]}}
        for rg in regimes:
            주의 += [x for x in rows[rg][1] if x not in 주의]
            확인 += [x for x in rows[rg][2] if x not in 확인]
        확인.insert(0, "2021.1.1. 전 개시 사업연도 안의 2021년 지급분에 종전 제15조의3과 제25조 중 어느 것을 적용하는지")
    if "신" in regimes:
        주의.append("제25조제3항(2022.12.31. 신설)의 혼성금융상품 거래 자료 제출, 과태료는 이 도구가 다루지 않음")
    if paid_on >= YEAR_2027_START or (inclusion_fy_end is not None and inclusion_fy_end >= YEAR_2027_START):
        주의.append("국제조세조정에 관한 법률 제25조는 2027.1.1. 시행본(2026.12.22. 개정)에서 바뀌지 않음(2026.12.26. 조문 이력 대조) — 시행령 제58조·제59조도 2026.12.26. 현재 시행예정 개정이 없음(조문 이력 대조). 2027년에 시행령 개정이 공포되면 그 적용례를 조문 MCP에서 확인")
    out = {"결과": 결과, "판단": 판단, "주의": 주의,
           "근거": "국제조세조정에 관한 법률 제25조, 시행령 제58조·제59조, 법률 제17651호 부칙 제2조·제24조, 대통령령 제32423호 부칙 제8조"
                   + ("; 구 국제조세조정에 관한 법률 제15조의3, 구 시행령 제28조의4" if "구" in regimes else "")}
    if 확인:
        out["확인할 것"] = 확인
    return out
