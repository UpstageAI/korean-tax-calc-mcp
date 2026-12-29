"""법인지방소득세(각 사업연도 소득)와 사업장별 안분, 주민세 사업소분·종업원분.

근거: 지방세법 제103조의19~제103조의21·제103조의23, 제89조, 시행령 제88조(안분), 제80조~제84조의6(주민세), 제151조제1항제5호(지방교육세),
지방세기본법 제24조(기한의 특례). 세율은 사업연도 개시일로 고른다(부칙 제19230호 제14조, 제20630호 제4조, 제21308호 제11조).
요건 판단(사업장·종업원 범위, 납세의무자, 감면)은 하지 않는다 — 조문 MCP(korean-tax-mcp)에서 확인한 값을 받는다.
"""
from datetime import date
from fractions import Fraction
from typing import TYPE_CHECKING, Any, cast

from . import errors
from . import calc_deadline as DL
from .inputs import is_number, need
from .rate_table import rate_applies, rate_bounds, rate_rows, select_rate

_E = 100_000_000
# (적용 시작 — 사업연도 개시일, {일반: [(구간 상한, 만분율)], 성실신고 소규모법인: [...]}) — 지방세법 제103조의20제1항
_RATES = tuple(
    (row.start, {kind: tuple(map(tuple, bands)) for kind, bands in row.value.items()})
    for row in rate_rows("adj_local.corporate_income")
)
_FIRST, _LAST = rate_bounds("adj_local.corporate_income")
_VERIFIED_UNTIL = date(2026, 12, 31)       # 이 날까지 시행되는 조문과 대조함 — 그 뒤 시행되는 개정은 확인하지 않음
_NOTE_2027 = "지방세법 제81조·제84조의3·제84조의4·제103조의19·제103조의20·제103조의23은 2027.1.1. 이후 시행예정본까지 바뀌지 않음(2026.12.26. 조문 이력 대조) — 지방세법 시행령 제85조의2·제88조·제100조의11도 2026.12.26. 현재 시행예정 개정이 없음(조문 이력 대조). 2027년에 시행령 개정이 공포되면 그 적용례를 조문 MCP에서 확인"


def _year_later(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:                     # 2.29.
        return date(d.year + 1, 3, 1)


def _month_span(start: date, end: date) -> tuple[int, int]:
    """사업연도에 들어 있는 달 수 — (꽉 찬 달 수, 1개월 미만 끝수를 1개월로 올린 달 수).

    k번째 달이 끝난 다음 날은 늘 개시일에서 k개월 뒤의 같은 날로 잡는다(앞 달에서 이어 세지 않음). 그 달에 같은 날이 없으면(29·30·31일 개시) 그 달 말일까지가 한 달이므로 다음 달 1일.
    """
    nxt = end.toordinal() + 1
    n = 0
    while True:
        k = start.month - 1 + n + 1
        y, m = start.year + k // 12, k % 12 + 1
        try:
            step = date(y, m, start.day)
        except ValueError:
            step = date(y + m // 12, m % 12 + 1, 1)
        if step.toordinal() > nxt:
            break
        n += 1
        last = step
    done = start.toordinal() if n == 0 else last.toordinal()
    return n, n + (done < nxt)


def _won(x) -> int:
    return int(Fraction(x) // 10 * 10)        # 10원 미만 버림


def _progressive(base: Fraction, table) -> tuple[Fraction, list]:
    tax, lo, rows = Fraction(0), Fraction(0), []
    for hi, rate in table:
        top = base if hi is None else min(base, Fraction(hi))
        if top > lo:
            part = (top - lo) * rate / 10_000
            tax += part
            rows.append(f"{int(lo):,}원 초과 {'' if hi is None else f'{hi:,}원 이하 '}구간 {float(top - lo):,.0f} × {rate / 100:g}% = {float(part):,.0f}")
        if hi is None or base <= hi:
            break
        lo = Fraction(hi)
    return tax, rows


def _due(raw: date, 주의: list) -> dict:
    r = DL.roll(raw)
    out = {"기한": r["날짜"].isoformat(), "기한(이월 전)": raw.isoformat()}
    if r["날짜"] != raw:
        out["기한 이월"] = f"{DL.fmt(raw)}이 토·일·공휴일·대체공휴일·노동절이라 그 다음 날(지방세기본법 제24조제1항)"
    if r["표_밖_연도"]:
        주의.append(DL.outside_note(r["표_밖_연도"]))
    return out


def corporate_local_income_tax(tax_base: int, fiscal_start: date, fiscal_end: date, months: int | None = None, small_sincere: bool = False,
                               foreign_tax: int = 0, credits: int = 0, withheld: int = 0, sincere_filing: bool = False,
                               sites: list | None = None, occasional: int = 0, preliminary: int = 0, no_withheld_credit: bool = False) -> dict:
    need(type(tax_base) is int and tax_base >= 0, "tax_base(법인세 과세표준, 원)는 0 이상의 정수")
    need(fiscal_start <= fiscal_end, "fiscal_end(사업연도 종료일)가 fiscal_start보다 앞섬")
    rule = select_rate("adj_local.corporate_income", fiscal_start)
    errors.require_range(rule is not None, f"fiscal_start={fiscal_start.isoformat()} — {_FIRST.isoformat()}~{_LAST.isoformat()}에 개시한 사업연도만 지원(2023.1.1. 전 개시분은 종전 세율)")
    need(fiscal_end < _year_later(fiscal_start), "사업연도는 1년을 넘을 수 없음")
    _, 월수 = _month_span(fiscal_start, fiscal_end)       # 역에 따라 계산하되 1월 미만의 일수는 1월(시행령 제100조의11)
    need(months is None or (type(months) is int and months == 월수), f"months={months} — {fiscal_start.isoformat()}~{fiscal_end.isoformat()}은 {월수}개월인 사업연도"
         "(역에 따라 계산하되 1월 미만의 일수는 1월 — 지방세법 시행령 제100조의11). months를 빼면 사업연도 기간으로 계산")
    months = 월수
    need(all(type(v) is int and v >= 0 for v in (foreign_tax, credits, withheld, occasional, preliminary)), "foreign_tax·credits·withheld·occasional·preliminary는 0 이상의 정수(원)")
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert rule is not None  # 위 require_range에서 None이면 이미 예외
    start, table = rule.start, rule.value
    errors.require_range(not small_sincere or "소규모" in table, "small_sincere(법인세법 제60조의2제1항제1호 법인의 세율표)는 2025.1.1. 이후 개시하는 사업연도부터")
    판단: list[dict[str, Any]] = []
    주의: list[str] = []
    base = cast(Fraction, max(Fraction(tax_base - foreign_tax), 0))  # 음수면 int 0이 되나 Fraction처럼만 쓰임
    if foreign_tax:
        판단.append({"항목": "과세표준", "결론": f"법인세 과세표준 {tax_base:,} − 외국법인세액 {foreign_tax:,} = {int(base):,}"
                     + (f" (넘는 {foreign_tax - tax_base:,}원은 다음 사업연도 개시일부터 15년 안에 끝나는 사업연도로 이월해 차감)" if foreign_tax > tax_base else ""),
                     "근거": "지방세법 제103조의19제2항·제4항"})
    kind = "소규모" if small_sincere else "일반"
    if months < 12:                              # 제103조의21②: 과세표준 ÷ 월수 × 12에 세율을 적용한 세액 × 월수 ÷ 12
        t, rows = _progressive(base * 12 / months, table[kind])
        tax = t * months / 12
        판단.append({"항목": "1년 미만 사업연도", "결론": f"과세표준 ÷ {months} × 12 = {float(base * 12 / months):,.0f}에 세율을 적용한 세액 × {months} ÷ 12 — 월수는 역에 따라 계산하되 1월 미만의 일수는 1월", 
                     "근거": "지방세법 제103조의21제2항, 시행령 제100조의11"})
    else:
        tax, rows = _progressive(base, table[kind])
    산출 = _won(tax)
    특징 = 0 if no_withheld_credit else withheld
    납부 = max(산출 - credits - occasional - 특징 - preliminary, 0)
    if no_withheld_credit and withheld:
        판단.append({"항목": "특별징수세액", "결론": f"조세특례제한법 제104조의10제1항제1호의 과세표준 계산 특례를 적용받는다고 넣어 특별징수세액 {withheld:,}원을 공제하지 않음", "근거": "지방세법 제103조의23제3항 단서"})
    if credits + occasional + 특징 + preliminary > 산출:
        판단.append({"항목": "공제 초과", "결론": f"공제할 세액 합계 {credits + occasional + 특징 + preliminary:,}원이 산출세액 {산출:,}원보다 큼 — 납부할 세액은 0원으로 표시(넘는 금액의 환급·충당은 이 도구가 계산하지 않음)", "근거": "지방세법 제103조의23제3항"})
    판단.insert(0, {"항목": "세율표", "결론": f"{fiscal_start.isoformat()} 개시 사업연도 — {start.isoformat()} 이후 개시분 세율표({'법인세법 제60조의2제1항제1호 법인' if small_sincere else '내국법인'})",
                    "근거": rule.source})
    주의2: list[str] = []
    기한 = _due(DL.month_end_plus(fiscal_end, 5 if sincere_filing else 4), 주의2)
    기한["계산"] = f"사업연도 종료일이 속하는 달의 말일부터 {'5개월(성실신고확인서 제출)' if sincere_filing else '4개월'}"
    out = {"과세표준": int(base), "산출세액": 산출, "공제·감면세액": credits, "수시부과세액": occasional, "특별징수세액": 특징, "예정신고납부세액": preliminary, "납부할 세액": 납부, "신고·납부": 기한}
    if 납부 > 1_000_000:
        판단.append({"항목": "분할납부", "결론": "납부할 세액이 100만원을 넘음 — 일부를 납부기한이 지난 후 1개월(중소기업은 2개월) 안에 나눠 낼 수 있음", "근거": "지방세법 제103조의23제4항"})
    if sites:
        need(len(sites) >= 2, "sites(사업장 안분)는 둘 이상의 지방자치단체에 사업장이 있을 때 — 2곳 이상")
        for s in sites:
            need(isinstance(s, dict) and set(s) <= {"이름", "종업원수", "연면적"} and "이름" in s, "sites 원소는 {이름, 종업원수, 연면적}")
            need(isinstance(s.get("종업원수", 0), (int, float)) and s.get("종업원수", 0) >= 0 and isinstance(s.get("연면적", 0), (int, float)) and s.get("연면적", 0) >= 0, "종업원수·연면적은 0 이상의 수")
        E = sum(Fraction(str(s.get("종업원수", 0))) for s in sites)
        A = sum(Fraction(str(s.get("연면적", 0))) for s in sites)
        need(E > 0 and A > 0, "sites의 종업원수 합계와 연면적 합계는 0보다 커야 함")
        rows2 = []
        for s in sites:
            ratio = (Fraction(str(s.get("종업원수", 0))) / E + Fraction(str(s.get("연면적", 0))) / A) / 2
            rows2.append({"이름": s["이름"], "안분율": f"{float(ratio):.6%}", "산출세액": _won(tax * ratio)})
        out["사업장별 안분"] = rows2
        out["안분 합계와 산출세액의 차이(끝수)"] = 산출 - sum(r["산출세액"] for r in rows2)
        판단.append({"항목": "사업장 안분", "결론": "안분율 = (그 지방자치단체 안 종업원 수 ÷ 법인 총 종업원 수 + 그 지방자치단체 안 건축물 연면적 ÷ 법인 총 건축물 연면적) ÷ 2 — 사업연도 종료일 현재 기준. "
                     "산출세액을 안분해 각 사업장 소재지에 신고·납부(공제·감면·특별징수세액의 사업장별 귀속은 이 도구가 나누지 않음)", "근거": "지방세법 제89조제2항, 시행령 제88조제1항·제2항"})
        주의.append("같은 특별시·광역시 안의 둘 이상 구에 사업장이 있으면 그 특별시·광역시분을 본점 소재지 구청장에게 일괄 신고·납부(시행령 제88조제4항) — sites에는 그 구들을 한 곳으로 합쳐 넣을 것(구별로 넣으면 구마다 나뉘어 나옴). 종업원·건축물 범위와 세부 기준(시행규칙 별표 4)은 조문 MCP에서 확인")
    주의 = ["표준세율로 계산함 — 조례로 세율을 가감한 지방자치단체(지방세법 제103조의20제2항), 토지등 양도소득·미환류소득분(제103조의21제1항 괄호), 지방세특례제한법 감면은 반영하지 않음",
            "과세표준은 법인세 과세표준과 같은 금액(지방세법 제103조의19제1항) — 법인세 세액공제·감면은 법인지방소득세에 그대로 적용되지 않으므로 credits에는 지방세 법령상 공제·감면만 넣음",
            "내국법인의 각 사업연도 소득에 대한 법인지방소득세만 계산함 — 연결법인, 청산소득, 외국법인, 동업기업, 비영리내국법인의 예정신고 세액 계산(지방세법 제103조의32)은 이 도구가 다루지 않는 경우(낸 예정신고납부세액의 공제만 preliminary로 받음)",
            "외국법인세액: 손금에 산입한 외국법인세액의 가산(지방세법 제103조의19제2항 후단), 간접투자회사등이 납부한 외국법인세액 공제액의 차감(제3항 — 2026.1.1. 이후 과세표준을 신고하는 경우부터, 부칙 제21308호 제10조), "
            "지난 사업연도에서 이월된 금액의 차감(제4항·제5항)은 이 도구가 계산하지 않음 — 해당하면 조문 MCP에서 확인해 과세표준을 조정한 뒤 넣을 것"] + 주의 + 주의2
    if fiscal_end > _VERIFIED_UNTIL:
        주의.append(_NOTE_2027)
    return {"결과": out, "판단": 판단, "계산": rows, "주의": 주의,
            "근거": "지방세법 제103조의19·제103조의20·제103조의21·제103조의23, 제89조, 지방세법 시행령 제88조, 지방세기본법 제24조"}


def resident_tax_site(year: int, owner: str, area: float, capital: int | None = None, polluter: bool = False, big_city: bool = False) -> dict:
    """주민세 사업소분 — 기본세율 + 연면적분, 지방교육세(지방세법 제80조~제83조, 제151조제1항제5호)."""
    errors.require_year(type(year) is int and rate_applies("adj_local.resident_site", year), year, "year는 2021~2027(사업소분은 2021년부터)")
    need(owner in ("개인", "법인"), "owner는 개인 | 법인")
    need(is_number(area) and area >= 0, "area(사업소 연면적, ㎡)는 0 이상")
    need(owner == "개인" or capital is not None, "법인은 capital(자본금액 또는 출자금액, 원)이 필요 — 기본세율이 자본금 구간으로 정해짐(지방세법 제81조제1항제1호나목). 자본금·출자금이 없는 그 밖의 법인은 0")
    need(owner == "법인" or not capital, "capital은 owner='법인'일 때만")
    capital = capital or 0
    need(type(capital) is int and capital >= 0, "capital(자본금액 또는 출자금액, 원)은 0 이상의 정수")
    기본 = 50_000 if owner == "개인" or capital <= 30 * _E else (100_000 if capital <= 50 * _E else 200_000)
    단가 = 500 if polluter else 250
    면적분 = 0 if area <= 330 else _won(Fraction(str(area)) * 단가)
    교육 = _won(Fraction(기본) * (25 if big_city else 10) / 100)
    주의: list[str] = []
    기한 = _due(date(year, 8, 31), 주의)
    판단 = [{"항목": "기본세율", "결론": ("개인 사업소 5만원" if owner == "개인" else f"법인 — 자본금액·출자금액 {capital:,}원 → {기본:,}원(30억원 이하 5만원, 30억원 초과 50억원 이하 10만원, 50억원 초과 20만원, 그 밖의 법인 5만원)"),
             "근거": "지방세법 제81조제1항제1호"},
            {"항목": "연면적분", "결론": (f"사업소 연면적 {area:g}㎡가 330㎡ 이하 — 부과하지 않음" if area <= 330 else f"{area:g}㎡ × {단가}원{'(오염물질 배출 사업소)' if polluter else ''}"),
             "근거": "지방세법 제81조제1항제2호·제82조"},
            {"항목": "지방교육세", "결론": f"기본세율분 세액의 {'25%(인구 50만 이상 시)' if big_city else '10%'} — 연면적분에는 붙지 않음", "근거": "지방세법 제151조제1항제5호"}]
    주의 += ["표준세율로 계산함 — 조례로 가감한 세율(지방세법 제81조제2항)과 감면은 반영하지 않음",
             "납세의무자 해당 여부(개인은 대통령령으로 정하는 규모 이상의 사업소를 둔 사업주), 사업소 연면적에 넣는 건축물 범위, 인구 50만 이상 시의 읍·면지역(지방교육세 10%)은 조문 MCP(korean-tax-mcp)에서 확인"]
    if year > _VERIFIED_UNTIL.year:
        주의.append(_NOTE_2027)
    return {"결과": {"기본세율분": 기본, "연면적분": 면적분, "사업소분 합계": 기본 + 면적분, "지방교육세": 교육, "합계": 기본 + 면적분 + 교육,
                     "과세기준일(납세의무 성립일)": f"{year}-07-01", "신고·납부": {"납기": f"{year}-08-01~{year}-08-31", **기한}},
            "판단": 판단, "주의": 주의, "근거": "지방세법 제80조~제83조, 제151조제1항제5호, 지방세기본법 제24조·제34조제1항제6호가목"}


_EMP_FROM = tuple((row.start, row.value) for row in rate_rows("adj_local.payroll_exemption"))


def resident_tax_employee(pay_month: str, payroll: int, avg_monthly_payroll: int, deduction: int = 0, employees: int | None = None,
                          prior_avg_employees: float | None = None) -> dict:
    """주민세 종업원분 — 그 달 급여총액의 0.5%, 면세점, 신고기한(지방세법 제84조의2~제84조의6)."""
    need(isinstance(pay_month, str) and len(pay_month) == 7 and pay_month[4] == "-" and pay_month[:4].isdigit() and pay_month[5:].isdigit() and 1 <= int(pay_month[5:]) <= 12,
         "pay_month는 급여를 지급한 달 YYYY-MM")
    y, m = int(pay_month[:4]), int(pay_month[5:])
    exemption = select_rate("adj_local.payroll_exemption", date(y, m, 1))
    errors.require_range(exemption is not None, "pay_month는 2025-01~2027-12(그 전은 면세점 기준금액이 다름)")
    need(all(type(v) is int and v >= 0 for v in (payroll, avg_monthly_payroll, deduction)), "payroll·avg_monthly_payroll·deduction은 0 이상의 정수(원)")
    need(deduction <= payroll, "deduction(중소기업 고용지원 공제액)이 그 달 급여총액보다 큼")
    need(employees is None or (type(employees) is int and employees >= 1), "employees(해당 월의 종업원 수)는 1 이상의 정수")
    need(prior_avg_employees is None or (isinstance(prior_avg_employees, (int, float)) and not isinstance(prior_avg_employees, bool) and prior_avg_employees >= 0), "prior_avg_employees(직전 연도의 월평균 종업원 수)는 0 이상")
    need(prior_avg_employees is None or employees is not None, "prior_avg_employees를 넣으면 employees(해당 월의 종업원 수)도 필요")
    need(not (deduction and prior_avg_employees is not None), "deduction(직접 넣는 공제액)과 prior_avg_employees(공제액 계산)는 함께 쓸 수 없음")
    need(not deduction or employees is not None, "deduction을 넣으면 employees(해당 월의 종업원 수)도 필요 — 중소기업 고용지원 공제는 해당 월의 종업원 수가 50명을 초과하는 달만(지방세법 제84조의5제1항·제2항)")
    need(not deduction or cast(int, employees) <= 50 or Fraction(deduction) <= Fraction(payroll) * max(50, cast(int, employees) - 50) / cast(int, employees),   # deduction이 있으면 바로 위 need로 employees 보장
         "deduction이 제84조의5로 나올 수 있는 가장 큰 공제액(월 적용급여액 × 50명분과 늘어난 인원분 중 큰 쪽)보다 큼 — 월 적용급여액은 급여총액 ÷ 종업원 수(제84조의5제3항)")
    need(not deduction or cast(int, employees) > 50, f"employees={employees} — 해당 월의 종업원 수가 50명을 초과하지 않아 중소기업 고용지원 공제 대상이 아님(지방세법 제84조의5제1항·제2항)")
    공제 = Fraction(deduction)
    공제설명 = None
    if prior_avg_employees is not None:
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert employees is not None  # 위 need: prior_avg_employees가 있으면 employees도 필요
        if employees > 50:                        # 제84조의5①: 50명 초과인 달만, 직전 연도 월평균이 50명 이하면 50명으로 간주. ③: 월 적용급여액 = 급여총액 ÷ 종업원 수
            기준인원 = max(Fraction(str(prior_avg_employees)), Fraction(50))
            늘어난 = max(Fraction(employees) - 기준인원, Fraction(0))
            공제 = 늘어난 * payroll / employees
            공제설명 = (f"(신고한 달의 종업원 수 {employees} − 직전 연도 월평균 종업원 수 {float(기준인원):g}"
                    + ("(50명 이하라 50명으로 간주)" if Fraction(str(prior_avg_employees)) <= 50 else "") + f") × 월 적용급여액 {float(Fraction(payroll, employees)):,.0f}원(급여총액 ÷ 종업원 수) = {float(공제):,.0f}원")
        else:
            공제설명 = f"해당 월의 종업원 수 {employees}명이 50명을 초과하지 않아 공제 없음"
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert exemption is not None  # 위 require_range에서 None이면 이미 예외
    기준 = exemption.value * 50
    면세 = avg_monthly_payroll <= 기준
    세 = 0 if 면세 else _won((payroll - 공제) * 5 / 1000)
    주의: list[str] = []
    기한 = _due(date(y + (m == 12), m % 12 + 1, 10), 주의)
    판단 = [{"항목": "면세점", "결론": f"최근 1년간 급여총액의 월평균 {avg_monthly_payroll:,}원이 {기준:,}원(360만원 × 50) " + ("이하 — 종업원분을 부과하지 않음" if 면세 else "초과 — 과세"),
             "근거": "지방세법 제84조의4제1항, 시행령 제85조의2"}]
    if 공제설명:
        판단.append({"항목": "중소기업 고용지원", "결론": 공제설명 + " — 중소기업 해당 여부와 종업원 수 산정기준은 조문 MCP에서 확인", "근거": "지방세법 제84조의5제1항·제3항"})
    elif deduction:
        판단.append({"항목": "중소기업 고용지원", "결론": f"과세표준에서 {deduction:,}원 공제(넣은 값) — 제1항은 (신고한 달의 종업원 수 − 직전 연도 월평균 종업원 수) × 월 적용급여액, "
                     "제2항(사업소 신설 등)은 1년 동안 50명분의 월 적용급여액. prior_avg_employees를 넣으면 제1항 공제액을 계산", "근거": "지방세법 제84조의5"})
    if y > _VERIFIED_UNTIL.year:
        주의.append(_NOTE_2027)
    주의 += ["표준세율 0.5%로 계산함 — 조례로 가감한 세율(지방세법 제84조의3제2항)은 반영하지 않음",
             "휴업 등으로 직전 연도의 월평균 종업원 수를 산정할 수 없으면 사업을 재개한 뒤 종업원분을 처음 신고한 달의 종업원 수를 직전 연도 월평균으로 봄(지방세법 제84조의5제4항)",
             "급여총액에 넣는 급여·종업원 범위, 월평균금액 산정(최근 12개월 — 영업한 날이 15일 미만인 달은 급여총액과 개월 수에서 뺌, 시행령 제85조의2제1항), 중소기업 고용지원 공제 요건은 조문 MCP(korean-tax-mcp)에서 확인"]
    return {"결과": {"과세표준": payroll - int(공제), "중소기업 고용지원 공제액": int(공제), "세율": "0.5%", "종업원분": 세, "납세의무 성립": f"{pay_month} 급여를 지급하는 때", "신고·납부": 기한},
            "판단": 판단, "주의": 주의, "근거": "지방세법 제84조의2~제84조의6, 시행령 제85조의2, 지방세기본법 제24조·제34조제1항제6호나목"}
