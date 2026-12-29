"""기업업무추진비 한도와 가지급금 인정이자를 계산한다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..engine import calc_cit as C, calc as K, verified2027 as _V27, inputs as _chk
from ..engine.cit.rates import VERIFIED_2027_TABLE_YEAR
from ..engine.rate_table import rate_applies, rate_bounds
from ..engine.exact import exact as _exact, trunc_won as _trunc_won
from ..tools._common import CalendarDate
from ..tools_cit import deemed_interest_impl as _deemed_interest_impl

from ._common import CALC, WON, _ok
from ._year_rules import YEAR_TO_2027, _OVERDRAFT_2027, _dates_2027, _same_text_2027


# list[dict] 인자용 Pydantic 모델 — 입력 검증 강화 (지시서 4)
class Movement(BaseModel):
    date: str       # YYYY-MM-DD
    amount: int     # 원 (대여 +, 회수 -)


class RecipientIncome(BaseModel):
    """법인세법 시행령 제106조제1항제1호 다목 단서를 판정할 사실."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["내국법인", "외국법인", "거주자 개인사업자", "비거주자 개인사업자"] | None = Field(
        default=None, description="귀속자의 구분. 거주지 구분을 모르면 recipient에 법인 또는 개인사업자를 입력")
    included: StrictBool | None = Field(
        default=None, description="분여된 이익이 법인의 각 사업연도 소득 또는 개인의 사업소득을 구성하는지. "
        "외국법인·비거주자는 국내사업장 소득만 해당하며, 국내사업장이 없거나 그곳에 귀속되지 않으면 false. 모르면 생략")
    event_on: CalendarDate | None = Field(default=None, description="소득처분의 기준이 되는 사건 날짜(YYYY-MM-DD). 생략하면 사업연도 종료일")


class Deposit(BaseModel):
    date: str       # YYYY-MM-DD
    amount: int     # 원 (가수금 입금 +, 반환 -)
    offset_blocked: bool = False   # 상환기간·이자율 약정으로 상계 불가
    name: str | None = None   # 가수금 소유자 이름 (동일인 상계용)

class Borrowing(BaseModel):
    borrowed_on: str       # YYYY-MM-DD
    amount: int           # 원
    rate: float           # 이자율(소수)
    repaid_on: str | None = None   # YYYY-MM-DD (상환일, 없으면 계속 보유)
    related: bool = False         # 특수관계인 차입금
    unclear_creditor: bool = False  # 채권자불분명 사채·매입자불분명 채권

class Loan(BaseModel):
    interest: int   # 지급이자(원)
    jeoksu: int | None = None     # 차입금 적수(원·일)
    kind: str | None = None       # 일반|채권자불분명|비실명|건설자금|기업구매자금|금융회사제외차입금
    rate: float | None = None     # 이자율(소수) — 적수 = 이자 ÷ 이자율 × 사업연도 일수
    principal: int | None = None  # 원금(원) — days와 함께 적수 = 원금 × 일수
    days: int | None = None
    withholding: int | None = None  # 채권자불분명·비실명 이자의 원천징수세액(소득처분 분리용)


def _weighted_average_rate(movements, fs, fe, days, borrowings, gajib_jeoksu_before,
                           gajib_jeoksu_after, gupum_jeoksu):
    """가중평균차입이자율 계산(규칙 제43조①). movements의 증가(+) 하나하나를 대여 건으로 보고(날짜순), 감소(-)는 선입선출로 회수
    — 개시일 전 회수도 대여 건 잔액을 줄인다. 대여 건의 이자율 = 대여일 현재 잔액이 있는 차입금(borrowed_on ≤ 대여일 < repaid_on) 중
    related·unclear_creditor가 아닌 것의 Σ(금액×rate) ÷ Σ금액(규칙 제43조①·⑥). 그런 차입금이 없으면 당좌 4.6%(③1·2호).
    대여일부터 사업연도 종료일(그 사업연도에 다 회수되면 회수일)까지 5년 초과면 당좌 4.6%(영 제89조③1호의2, 규칙 제43조④, 민법 기간 계산).
    시가이자 = Σ(대여 건 적수 × 그 건 이자율) ÷ days, deposits 보정 = × (상계 후 적수 ÷ 상계 전 적수). 합계에서 한 번만 원 미만 절사.
    결과: (시가이자(원), 대여건별 목록)."""
    from fractions import Fraction
    from datetime import date as _date
    from ..engine.calc_deadline import add_months
    overdraft = _exact(K.RATE_OVERDRAFT)
    ordered = sorted(movements, key=lambda x: x[0])
    tranches = [{"대여일": d, "대여금액": a, "잔액": a, "회수": []} for d, a in ordered if a > 0]
    for d, a in ordered:
        if a >= 0:
            continue
        left = -a
        for tx in tranches:
            if left <= 0:
                break
            if tx["잔액"] > 0 and tx["대여일"] <= d:
                cut = min(tx["잔액"], left)
                tx["잔액"] -= cut; left -= cut
                tx["회수"].append((_date.fromisoformat(d), cut))
    rows, total = [], Fraction(0)
    for tx in tranches:
        lent = _date.fromisoformat(tx["대여일"])
        eligible = [(Fraction(b.amount), _exact(b.rate)) for b in borrowings
                    if not (b.related or b.unclear_creditor)
                    and _date.fromisoformat(b.borrowed_on) <= lent
                    and (not b.repaid_on or lent < _date.fromisoformat(b.repaid_on))]
        eligible = [(a, r) for a, r in eligible if a > 0]   # 금액 0인 차입금은 가중평균에 들지 않음(0으로 나누던 것)
        if eligible:
            amt = sum(a for a, _ in eligible)
            rate = sum(a * r for a, r in eligible) / amt
            basis = f"가중평균차입이자율(대여일 현재 적격 차입금 {int(amt):,}원, 규칙 제43조①)"
        else:
            rate = overdraft
            basis = "대여일 현재 적격 차입금 없음 — 당좌대출이자율(규칙 제43조③1·2호)"
        # 적수: 개시일 잔액(개시일 전 회수 반영) → 사업연도 중 회수일 불산입, 말일 산입
        amount = tx["대여금액"] - sum(c for dt, c in tx["회수"] if dt < fs)
        cur = max(lent, fs)
        jeoksu = 0
        last_day = fe
        for dt, c in sorted(tx["회수"]):
            if dt < fs:
                continue
            if dt > fe:
                break
            jeoksu += amount * (dt - cur).days
            amount -= c; cur = dt
            if amount == 0:
                last_day = dt
        if amount > 0:
            jeoksu += amount * ((fe - cur).days + 1)
        if add_months(lent, 60) < last_day:
            rate = overdraft
            basis = "대여일부터 5년 초과 — 당좌대출이자율(영 제89조③1호의2, 규칙 제43조④)"
        if jeoksu <= 0:
            continue
        total += Fraction(jeoksu) * rate
        rows.append({"대여일": tx["대여일"], "금액": tx["대여금액"], "적수": jeoksu, "이자율": float(rate),
                     "이자율_근거": basis, "시가이자": f"{float(Fraction(jeoksu) * rate / days):.2f}"})
    market = total / days
    if gupum_jeoksu > 0 and gajib_jeoksu_before > 0:
        market = market * Fraction(gajib_jeoksu_after, gajib_jeoksu_before)
    return _trunc_won(market), rows


# ── 기업업무추진비 기준일(지출분·신고분) ─────────────────────────────────────────────
# 전통시장등 추가한도는 신고일(법률 19936 부칙§35·21223 부칙§31), 온누리상품권은 2026.5.12.이 속하는 사업연도 지출분(21612 부칙§4),
# 2020 수입금액 특례는 2020년 지출분(조특법 제136조④⑤ — 2020년이 두 사업연도에 걸치면 일할), 적격증빙 1만→3만 원은 2021.1.1. 이후 지출분(영 31443 부칙§9).
_FY_START_DESC = "사업연도 개시일 YYYY-MM-DD(year 안). fy_end만 주면 1년 사업연도로 계산"
_FY_END_DESC = "사업연도 종료일 YYYY-MM-DD. 신고기한(종료월 말일부터 3개월)·지출분 부칙 기준"
_FILING_DESC = "실제 신고일 YYYY-MM-DD(기본 fy_end 기준 법정기한). 기한후·수정신고일과 기한의 부칙 구간이 다르면 해석 미확정으로 두 결과를 표시"
_LATE_NOTE = ("근거 없음 — 신고일 {filed}이 법정신고기한 {due} 뒤(기한후·수정신고)이고 두 날짜가 부칙의 다른 구간에 걸침. 쟁점: 부칙의 '과세표준을 신고하는 경우'에 "
              "기한후과세표준신고서·과세표준수정신고서가 드는지(국세기본법 제45조·제45조의3은 세 신고서를 따로 부름). "
              "검색: 국세법령정보시스템 해석·판례·심판(검색어 '시행 이후 과세표준을 신고하는 경우 기한후신고 포함', '신고하는 분부터 수정신고 경정청구 개정규정 적용', "
              "'부칙 적용례 신고하는 분부터 당초 신고 수정신고' 등, 2026-11-14·2026-11-15) — 직접 답한 것 없음(기준-2025-법규법인-0059는 정기신고만 다룸). "
              "확정하려면 서면질의 필요. 결과는 입력한 신고일 기준, 신고기한 기준 결과는 '{key}'에 함께 적음")


def _late_due(fe, filing_date):
    """filing_date가 법정신고기한 뒤면 신고기한(date), 아니면 None."""
    if not filing_date:
        return None
    from ..engine import date_basis as DB
    due = DB.corp_filing_due(fe)
    return due if DB.to_date("filing_date", filing_date) > due else None


def _ent_2027():
    """2027 사업연도 기업업무추진비 계산에 붙이는 대조 기록 — 한도 조문이 그대로인 것을 읽고 확인."""
    return [
        "법인세법 제25조제2항·제4항(적격증빙·기본한도·수입금액별 한도)·제5항 — 2027.1.1. 시행본이 2026 시행본과 같음"
        f"(제4항제1호 계산식 그림의 줄바꿈만 다름. 대조: {_V27.ACTS['법인세법']} 2026.12.22. 공포, 대조일 {_V27.VERIFIED_ON_TEXT})",
        _V27.same("조세특례제한법", "제136조(문화비·전통시장등 추가한도 각 100분의 20, 2028.12.31. 이전 지출분)"),
        "법인세법 시행령 제41조·제42조, 조세특례제한법 시행령 제130조 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음"
        f"(대조일 {_V27.VERIFIED_ON_TEXT})",
        _V27.LIMIT]


def _ent_dates(year, fy_start, fy_end, filing_date, market_used: bool, revenue_used: bool) -> dict:
    """기업업무추진비 도구 공통 — 날짜가 있으면 신고일·지출일로 전통시장등 비율·대상과 2020 일할을 고르고, 없으면 종전(사업연도 표) 그대로 + 경계 연도 주의."""
    from ..engine import date_basis as DB
    out: dict[str, Any] = {"주의": [], "기준": None, "regime": None, "days_2020": None}
    if fy_start is None and fy_end is None and filing_date is None:
        if market_used and rate_applies("cit_expense.market_year_note", year):
            out["주의"].append(f"전통시장등 추가한도 비율·대상을 {year} 사업연도 표로 골랐음 — 부칙은 신고일(2024.1.1.·2026.1.1. 이후 신고분)과 "
                             "온누리상품권은 2026.5.12.이 속하는 사업연도 지출분 기준이라, 사업연도가 역년과 다르거나 신고일이 다르면 fy_start·fy_end·filing_date를 넣는다")
        if revenue_used and year in (2019, 2020):
            out["주의"].append("2020 수입금액 특례(조특법 제136조④)를 역년 사업연도로 적용 — 2020년이 두 사업연도에 걸치면 일할(같은 조 ⑤)이라 fy_start·fy_end를 넣는다")
        return out
    fs, fe, _ = DB.fiscal_year(year, fy_start, fy_end)
    filed, est = DB.filing_day(fe, filing_date)
    reg = C.market_regime(filed, fe)
    out["regime"] = reg
    out["regime_due"] = None
    _due = _late_due(fe, filing_date)
    if _due is not None and market_used:
        reg_d = C.market_regime(_due, fe, statutory_due=True)
        if (reg_d["비율"], tuple(reg_d["대상"])) != (reg["비율"], tuple(reg["대상"])):
            out["regime_due"] = reg_d
            out["주의"].append(_LATE_NOTE.format(filed=filed.isoformat(), due=_due.isoformat(), key="신고기한기준_결과")
                             + f" — 신고기한 기준 전통시장등 비율 {reg_d['비율']}·대상 {', '.join(reg_d['대상']) or '없음'}({reg_d['부칙']})")
    out["기준"] = {"사업연도": f"{fs.isoformat()}~{fe.isoformat()}", "신고일": filed.isoformat() + (" (신고기한 추정)" if est else ""),
                 "전통시장등_비율": reg["비율"], "전통시장등_대상": list(reg["대상"]), "전통시장등_부칙": reg["부칙"]}
    d20 = DB.days_overlap(fs, fe, *cast(Any, rate_bounds("cit_expense.revenue_proration")))
    if d20:
        out["days_2020"] = (d20, (fe - fs).days + 1)
        out["기준"]["2020년_일수"] = f"{d20}/{(fe - fs).days + 1}"
    if market_used and rate_applies("cit_expense.market_spending_end", fe):
        out["주의"].append("조특법 제136조⑥은 2028.12.31. 이전 지출분만 — 그 뒤 지출분은 전통시장등 금액에서 빼고 넣는다")
    return out


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    def entertainment_limit(year: YEAR_TO_2027, sme: Annotated[bool, Field(description="중소기업 여부")],
                            general_revenue: WON,
                            expensed: WON,
                            related_revenue: WON = 0,
                            culture: WON = 0,
                            months: Annotated[int, Field(description="사업연도 월수(1~12)")] = 12,
                            market: Annotated[int, Field(description="전통시장(및 조특법 제136조제6항의 대상 — 지역사랑상품권·온누리상품권)에서 지출한 기업업무추진비(원) — 일반한도의 일정 비율 안에서 추가한도. 대상 성격은 신고일·사업연도로 갈리므로 해당 성격만 합쳐 넣는다", ge=0)] = 0,
                            fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
                            fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None,
                            filing_date: Annotated[str | None, Field(description=_FILING_DESC)] = None) -> dict:
        """Entertainment expense limit and non-deductible excess for corporate tax (기업업무추진비 한도).
    기업업무추진비(접대비) 한도와 한도초과액. 언제: 법인세 세무조정에서 기업업무추진비 손금불산입액을 구할 때.
입력: 사업연도(2016~2027, 개시일이 속하는 해, 2023년까지는 '접대비') → year, 수입금액(일반, 중단사업부문 매출 포함 기업회계 매출액) → general_revenue, 특수관계인 수입 → related_revenue, 중소기업 여부 → sme, 지출액(접대비) → expensed, 문화비 → culture, 전통시장등 지출 → market, 사업연도 월수 → months,
  사업연도 개시일·종료일 → fy_start·fy_end, 신고일 → filing_date(선택).
기준일: 전통시장등 추가한도는 2024.1.1. 이후 신고분 10%(전통시장, 법률 제19936호 부칙 제35조), 2026.1.1. 이후 신고분 20%(지역사랑상품권 포함, 법률 제21223호 부칙 제31조),
  온누리상품권은 2026.5.12.이 속하는 사업연도 지출분부터(법률 제21612호 부칙 제4조). 2020 수입금액 특례는 2020년에 속하는 일수로 일할(조특법 제136조제5항).
  날짜를 주지 않으면 사업연도 표(역년 가정)로 고르고 경계 연도면 주의를 붙인다.
  2027 사업연도는 법인세법 제25조와 조특법 제136조가 2026.12.22. 개정(법률 제22148호·제22152호)에서 그대로라 2026과 같은 한도로 계산하고 대조 기록을 붙인다.
결과: 한도·한도초과액(손금불산입)·근거(법인세법 제25조, 시행령 제42조), 날짜를 주면 기준(신고일·비율·대상·2020년 일수). 기업업무추진비 한도와 한도초과액 계산; 접대비가 한도를 넘는가 확인할 때 쓴다."""
        _chk.int_range("months", months, 1, 12, "사업연도 월수 ")
        dd = _ent_dates(year, fy_start, fy_end, filing_date, market > 0, (general_revenue + related_revenue) > 0)
        reg = dd["regime"]
        # 2027 사업연도: 제25조제4항(기본한도·수입금액별 한도)·조특법 제136조제3항·제6항이 그대로 — 2026 연도표 값으로 계산(법인세 연도표는 늘리지 않음)
        table_year = min(year, VERIFIED_2027_TABLE_YEAR)
        r = C.entertain(table_year, sme, general_revenue, related_revenue, expensed, culture=culture, months=months, market=market,
                        days_2020=dd["days_2020"], market_ratio=None if reg is None else reg["비율"])
        basis = "법인세법 제25조, 시행령 제42조" + (f", 조세특례제한법 제136조⑥({reg['부칙']})" if reg and market else "") + (", 조세특례제한법 제136조④⑤(2020년 일수 일할)" if dd["days_2020"] else "")
        extra = {}
        if dd.get("regime_due"):
            _rd = dd["regime_due"]
            _alt = C.entertain(table_year, sme, general_revenue, related_revenue, expensed, culture=culture, months=months, market=market,
                               days_2020=dd["days_2020"], market_ratio=_rd["비율"])
            extra["신고기한기준_결과"] = {"전통시장등_비율": _rd["비율"], "부칙": _rd["부칙"], **({k: _alt[k] for k in ("한도", "한도초과액") if k in _alt})}
        if dd["기준"]:
            extra["계산"] = {"전통시장등비율": reg["비율"]}
            extra["기준"] = dd["기준"]
        if dd["주의"]:
            extra["주의"] = dd["주의"]
        if year == _V27.YEAR_2027_START.year:
            extra["대조"] = _ent_2027()
        return _ok(r, basis, **extra)

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("법인세법", "제52조"), _same_text_2027("법인세법 시행령", "제88조제3항·제89조"), _V27.same("국제조세조정에 관한 법률", "제7조"), _V27.no_pending("국제조세조정에 관한 법률 시행규칙", "제3조"), _OVERDRAFT_2027])
    def deemed_interest(movements: Annotated[list[Movement], Field(description="가지급금 증감 목록 [{date:'YYYY-MM-DD', amount:원(대여 +, 회수 -)}]")],
                        year_end: Annotated[str, Field(description="사업연도 종료일(YYYY-MM-DD)")],
                        market_rate: Annotated[float, Field(description="시가 이자율(소수, 예: 0.046 = 4.6%). 가중평균차입이자율 원칙, 예외 시 당좌대출이자율 0.046(2016.3.6.까지 발생분은 0.069). rate_mode='입력'일 때 사용")] = 0.046,
                        charged_rate: Annotated[float, Field(description="실제 받은 이자율(소수, 예: 0.0 = 무수익)")] = 0.0,
                        received_interest: Annotated[int | None, Field(description="실제 받은 이자 금액(원, ge=0). 주면 charged_rate 계산 대신 이 금액을 수령이자로 사용")] = None,
                        fiscal_start: Annotated[str | None, Field(description="사업연도 개시일(YYYY-MM-DD). 생략 시 year_end의 1년 전 다음 날")] = None,
                        deposits: Annotated[list[Deposit] | None, Field(description="동일인 가수금 [{date, amount(원, 입금 +, 반환 -), offset_blocked(상계 불가 여부), 이름?}]")] = None,
                        rate_mode: Annotated[Literal["입력", "가중평균", "당좌선택"], Field(description="이자율 계산 방식: '입력'(기본, market_rate 사용) | '가중평균'(borrowings로 가중평균차입이자율) | '당좌선택'(당좌대출이자율 4.6%, 2016.3.6.까지 발생분은 6.9%로 기간 안분, 이후 2개 사업연도 적용)")] = "입력",
                        borrowings: Annotated[list[Borrowing] | None, Field(description="차입금 [{borrowed_on, amount, rate, repaid_on?, related?, unclear_creditor?}] (rate_mode='가중평균'일 때)")] = None,
                        foreign_related: Annotated[bool, Field(description="대여 상대가 국외특수관계인(해외 자회사 등)인지 — True면 법인세법 제52조가 아니라 국제조세조정에 관한 법률 제7조 정상가격 조정으로 계산(3억·5% 기준 없이 정상이자와의 차액 전부 익금산입). 2020년까지 개시한 사업연도는 구 국조법 제4조·구 시행령 제6조제7항으로 계산")] = False,
                        recipient: Annotated[Literal["대표자", "임원", "직원", "주주", "법인", "개인사업자", "기타", "귀속 불분명"] | None,
                                             Field(description="국내 사외유출 귀속자. 임직원인 주주는 임원·직원 선택. 법인·개인사업자만 입력하면 다목의 소득 구성 요건을 충족한 것으로 처리. 요건을 따져 보려면 recipient_income을 함께 입력",
                                                   json_schema_extra={"x-opt-in": True})] = None,
                        recipient_income: Annotated[RecipientIncome | None, Field(
                            description="법인·개인사업자의 다목 단서 판정. kind로 귀속자를 지정하거나 recipient와 함께 사용. 소득 구성 여부가 미확인이면 경우별 처분을 표시",
                            json_schema_extra={"x-opt-in": True})] = None) -> dict:
        """Deemed interest on provisional payments to related parties and wrongful calculation check (가지급금 인정이자).
    언제: 특수관계인 가지급금의 적수로 인정이자와 부당행위계산 여부를 구할 때.
    입력: 동일인 가수금과 실제 수입이자를 구분한다. 국내 대여는 rate_mode='당좌선택'도 고를 수 있다. 국외특수관계인 대여(foreign_related=True)는 3억·5% 기준 없이 정상이자를 적용하고 '가중평균' 대신 '당좌선택' 또는 '입력'을 쓴다 — 2017.2.7. 전 대여는 '입력', 2020년까지 개시분은 구법 기준, 현행 당좌선택은 선순위 방법으로 산출할 수 없을 때만.
    선택 입력: 국내 사외유출은 recipient를 넣으면 익금산입액의 귀속자별 소득처분을 표시한다.
    Optional recipient classifies the domestic income adjustment as a dividend, bonus, other outflow or other income."""
        return _deemed_interest_impl(movements, year_end, market_rate, charged_rate, received_interest, fiscal_start, deposits, rate_mode, borrowings, foreign_related, recipient, recipient_income)
