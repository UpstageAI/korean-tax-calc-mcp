"""소득세 산출세액과 소득 종류별 원천징수세액을 계산한다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from datetime import date
from typing import Annotated, cast

from pydantic import Field

from ..engine import errors
from ..engine import calc_income as I, verified2027 as _V27, inputs as _chk
from ..engine.income._data import income_value
from ..engine.rate_table import rate_rows
from ..engine.rounding import WITHHOLDING_ROUNDING_BASIS as _WH_ROUNDING_BASIS

from ._common import CALC, WON, _ok
from ._year_rules import _year_note, _year_or_today


def _withholding_tax_body(kind, amount, year, contract_over_3_years, paid_date, continuous_personal_service):
    _pd = _chk.to_date("paid_date", paid_date) if paid_date else None
    year, _yn = _year_or_today(year, "year", "지급연도", hint=_pd, hint_name="지급일")
    out = _withholding_tax_calc(kind, amount, year, contract_over_3_years, paid_date, continuous_personal_service)
    return _year_note(out, year, _yn)


def _withholding_tax_calc(kind, amount, year, contract_over_3_years, paid_date, continuous_personal_service):
    if paid_date:   # year는 지급연도 — 지급일과 다른 해면 같은 사실을 두 값으로 다르게 준 것(0.59.1)
        _pd = _chk.to_date("paid_date", paid_date)
        _chk.need(_pd.year == year, f"paid_date={paid_date} — 지급일의 연도가 지급연도 year={year}와 다름. year에는 지급일이 속하는 연도를 넣으세요")
    if kind.strip() == "외국인직업운동가" and contract_over_3_years and income_value("income_withholding.athlete_contract", year):
        # 소득세법 제129조①3호 단서: 2019~2024년 "계약기간이 3년 이하인 경우로 한정" → 3년 초과 계약은 사업소득 3%. 2025.1.1. 한정 삭제(법률 제20615호, 부칙 제13조).
        out = _ok({"원천징수세액": I.withholding_tax("사업", amount, year), "세율": I.withholding_rate("사업", year)}, "소득세법 제129조①3호 본문",
                  주의="지방소득세(소득세의 10%) 별도. 비거주자는 조세조약 제한세율 확인(korean-tax-mcp treaty_withholding_rates)")
        out["판단"] = [{"항목": "외국인 직업운동가", "결론": "계약기간 3년 초과 — 20% 특례 대상 아님(2019~2024년 지급분은 3년 이하 계약만), 사업소득 3%",
                       "근거": "소득세법 제129조①3호 단서(2024.12.31. 개정 전)"}]
        return _wh_small(out, "사업", year, paid_date, continuous_personal_service)
    kind = kind.strip()
    out = _ok({"원천징수세액": I.withholding_tax(kind, amount, year), "세율": I.withholding_rate(kind, year)}, "소득세법 제129조",
              주의="지방소득세(소득세의 10%) 별도. 비거주자는 조세조약 제한세율 확인(korean-tax-mcp treaty_withholding_rates)")
    if kind == "외국인직업운동가" and income_value("income_withholding.athlete_contract", year):
        out["판단"] = [{"항목": "외국인 직업운동가", "결론": "20%는 계약기간 3년 이하인 경우(2019~2024년 지급분). 3년 초과 계약이면 contract_over_3_years=True",
                       "근거": "소득세법 제129조①3호 단서(2024.12.31. 개정 전)"}]
    small_kind = I.WITHHOLDING_ALIASES.get(kind, kind)
    if "error" not in out:
        _wh_2027(out, kind, year)
    if kind in I.WITHHOLDING_BUSINESS_3PCT:
        small_kind = "사업"          # 제86조제1호 소액부징수는 사업소득으로 같이 본다
    return _wh_small(out, small_kind, year, paid_date, continuous_personal_service)


def _wh_2027(out: dict, kind: str, year: int) -> None:
    """2027.1.1. 이후 지급분 — 소득세법 제129조①3호 개정(법률 제22151호) 대조 기록을 결과에 붙인다."""
    three = I.WITHHOLDING_BUSINESS_3PCT
    if year < cast(int, I.WITHHOLDING_BUSINESS_2PCT_FROM):
        if kind in three:
            out.setdefault("판단", []).append({"항목": "사업소득 세율", "결론": f"{year}년 지급분 — 사업소득 3%(의료보건·보험모집·방문판매·음료배달 구분은 2027.1.1. 이후 지급분부터)",
                         "근거": "소득세법 제129조①3호(2026.12.22. 개정 전)"})
        return
    if kind == "사업":
        out["근거"] = "소득세법 제129조①3호 본문(법률 제22151호, 2026.12.22. 개정)"
        out.setdefault("판단", []).append({"항목": "사업소득 세율", "결론": "2027.1.1. 이후 지급분 — 2%. 대통령령으로 정하는 의료보건 용역(가목), 보험모집·방문판매(후원방문판매)·음료품 계약배달 실적 수당(나목)이면 3% — kind를 의료보건·보험모집·방문판매·음료배달로 넣어 다시 계산",
                     "근거": "소득세법 제129조①3호, 법률 제22151호 부칙 제16조(시행 이후 원천징수의무자가 소득을 지급하는 경우부터)"})
    elif kind in three:
        out["근거"] = "소득세법 " + three[kind] + "(법률 제22151호, 2026.12.22. 개정)"
        결론 = "2027.1.1. 이후 지급분 — 3%(사업소득 본문은 2%). 이 목·세목에 해당하는지는 판정하지 않음(입력한 구분 그대로)"
        if kind == "의료보건":
            결론 += ". 의료보건 용역의 범위는 대통령령으로 정함 — 대조일(2026-12-24) 현재 공포된 2027.1.1. 시행 소득세법 시행령에는 그 범위 규정이 없음(korean-tax-mcp law_article로 확인)"
        out.setdefault("판단", []).append({"항목": "사업소득 세율", "결론": 결론, "근거": "소득세법 " + three[kind] + ", 법률 제22151호 부칙 제16조"})
    out["대조"] = [("소득세법 제129조 — 2027.1.1. 시행본은 제1항제3호만 바뀌고 나머지 호와 제2항은 2026 시행본과 같음"
                   "(대조: 법률 제22151호 2026.12.22. 공포, 대조일 2026-12-24)"),
                  "소득세법 제86조(소액부징수) — 2027.1.1. 시행본이 2026 시행본과 같음(같은 대조)",
                  "대조일 뒤에 공포되는 개정(시행령 포함)은 반영 전 — korean-tax-mcp law_article(as_of=지급일)로 확인"]


_WH_이자류 = ("이자", "비영업대금", "온투업이자")   # 제127조①1호 이자소득 — 소액부징수 제외(2016~2027 같은 문언)
_WH_소액부징수_사업예외일 = rate_rows("income_withholding.small_business")[0].start          # 법률 제19933호 부칙: 제86조제1호 개정규정은 2024.7.1. 이후 지급하는 소득부터


def _wh_small(out: dict, kind: str, year: int, paid_date, cps: bool) -> dict:
    """소득세법 제86조제1호 소액부징수 — 원천징수세액 1천원 미만이면 징수하지 않음(이자소득·2024.7.1. 이후 지급 인적용역 사업소득 제외)."""
    if "error" in out:
        return out
    out.setdefault("끝수", "원천징수세액은 한 소득자·한 번 지급분을 납부하는 금액이라 10원 미만 버림 — " + _WH_ROUNDING_BASIS + ". 여러 건을 한꺼번에 지급하면 소득자별로 더한 뒤 버림")
    tax = out["결과"]["원천징수세액"]
    if not 0 < tax < 1_000:
        return out
    판단 = out.setdefault("판단", [])
    근거 = "소득세법 제86조제1호"
    if kind in _WH_이자류:
        판단.append({"항목": "소액부징수", "결론": f"원천징수세액 {tax:,}원 < 1천원이지만 이자소득은 소액부징수 제외 — 징수", "근거": 근거 + " 괄호(제127조①1호 이자소득 제외)"})
        return out
    if kind == "비실명":
        판단.append({"항목": "소액부징수", "결론": f"원천징수세액 {tax:,}원 < 1천원 — 비실명 이자면 징수(이자소득 제외), 비실명 배당이면 징수하지 않음. 소득 종류를 확인", "근거": 근거})
        return out
    if kind == "사업" and cps:
        if paid_date:
            try:
                d = date.fromisoformat(str(paid_date)[:10])
            except ValueError:
                return errors.input_error(f"paid_date={paid_date!r} — 지급일을 YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)")
            예외 = income_value("income_withholding.small_business", d)
        elif income_value("income_withholding.small_business_year", year) == "지급일 확인":
            판단.append({"항목": "소액부징수", "결론": f"원천징수세액 {tax:,}원 < 1천원 — 인적용역 계속·반복 공급 사업소득은 2024.7.1. 이후 지급분부터 징수(그 전은 부징수). paid_date를 넣어 다시 계산 — 지금 값은 징수로 둠",
                         "근거": 근거 + ", 시행령 제149조의3, 법률 제19933호 부칙"})
            return out
        else:
            예외 = income_value("income_withholding.small_business_year", year) == "적용"
        if 예외:
            판단.append({"항목": "소액부징수", "결론": f"원천징수세액 {tax:,}원 < 1천원이지만 부가법 제26조①15호 인적용역을 계속·반복 공급하고 받은 사업소득(2024.7.1. 이후 지급분)은 소액부징수 제외 — 징수",
                         "근거": 근거 + ", 시행령 제149조의3, 법률 제19933호 부칙"})
            return out
    out["결과"]["원천징수세액"] = 0
    판단.append({"항목": "소액부징수", "결론": f"원천징수세액 {tax:,}원 < 1천원 — 징수하지 않음(0원)"
                 + (" — 부가법 제26조①15호 인적용역 계속·반복 공급 대가로서 2024.7.1. 이후 지급분이면 징수(continuous_personal_service=true)" if kind == "사업" and not cps and income_value("income_withholding.small_business_year", year) else ""),
                 "근거": 근거})
    return out


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    def income_tax(base: Annotated[int, Field(description="종합소득 과세표준(원)")],
                   year: Annotated[int, Field(description="귀속연도(2016~2027)", ge=2016, le=2027)]) -> dict:
        """Individual global income tax calculated tax amount by tax year rate table (종합소득세).
    종합소득세 산출세액(귀속연도 세율표). 언제: 종합소득 과세표준이 정해지면 그에 대한 산출세액을 구한다(근로·사업·기타·이자·배당 등 종합과세 대상).
입력: 종합소득 과세표준(원) → base, 귀속연도(2016~2027) → year.
결과: 산출세액, 근거(소득세법 제55조). 2027 귀속은 세율표가 2026과 같음(대조 기록을 붙임). Comprehensive income tax on a tax base (year-specific rate table)."""
        if year == _V27.YEAR_2027_START.year:
            # 제55조제1항은 법률 제22151호(2026.12.22. 공포)가 바꾸지 않았다 — 2026 표로 계산하고 대조 기록을 붙인다
            out = _ok({"산출세액": I.income_tax(base, 2026)}, "소득세법 제55조")
            out["대조"] = [_V27.same("소득세법", "제55조제1항(기본세율)"), _V27.LIMIT]
            return out
        return _ok({"산출세액": I.income_tax(base, year)}, "소득세법 제55조")

    @mcp.tool(annotations=CALC)
    @_guard
    def withholding_tax(kind: Annotated[str, Field(description="소득 종류: 이자·배당·비영업대금·사업·기타·봉사료·일용·비실명·외국인직업운동가·온투업이자. 사업소득 가운데 의료보건·보험모집·방문판매·음료배달은 2027년 지급분부터 세율이 달라(3%) 따로 넣는다")],
                        amount: WON, year: Annotated[int | None, Field(description="지급연도(2016~2027). 생략하면 paid_date의 해, 그것도 없으면 오늘이 속하는 해로 보고 결과의 '적용 연도'·'주의'에 알림 — 지난 해나 다음 해 지급분은 꼭 넣는다(사업소득은 2027.1.1. 지급분부터 2%)")] = None,
                        contract_over_3_years: Annotated[bool, Field(description="외국인직업운동가의 프로스포츠구단 계약기간이 3년을 넘는지 — 2019~2024년 지급분은 3년 이하 계약만 20%, 넘으면 3%. 2025년부터는 계약기간과 무관하게 20%")] = False,
                        paid_date: Annotated[str | None, Field(description="지급일(YYYY-MM-DD, 선택) — 소액부징수(제86조) 사업소득 예외는 2024.7.1. 이후 지급분부터라 2024년 사업소득이면 필요")] = None,
                        continuous_personal_service: Annotated[bool, Field(description="사업소득이 「부가가치세법」 제26조제1항제15호 인적용역을 계속적·반복적으로 공급하고 받은 대가인지 — 2024.7.1. 이후 지급분은 1천원 미만이어도 징수(제86조제1호, 시행령 제149조의3). 기본 False")] = False) -> dict:
        """Domestic withholding tax amount on interest, dividends, business and other income (원천징수세액).
    국내 원천징수세액(소득세분). 언제: 이자·배당·사업·기타소득 등을 지급할 때 원천징수할 소득세액을 구한다.
입력: 소득 종류(이자·배당·비영업대금·사업·기타·봉사료·일용·비실명·외국인직업운동가·온투업이자, 2027년부터 의료보건·보험모집·방문판매·음료배달) → kind, 지급액(원) → amount, 지급연도(2016~2027) → year(생략하면 지급일의 해, 없으면 오늘이 속하는 해 — 결과 '적용 연도'에 표시), 외국인직업운동가 계약기간 3년 초과 여부 → contract_over_3_years, 지급일(선택) → paid_date, 부가가치세법 제26조제1항제15호 인적용역 계속·반복 공급 대가 여부 → continuous_personal_service.
소액부징수(제86조제1호): 원천징수세액 1천원 미만이면 징수하지 않음 — 이자소득은 제외(2016~2027 같음), 2024.7.1. 이후 지급하는 부가가치세법 제26조제1항제15호 인적용역 계속·반복 공급 사업소득도 제외(법률 제19933호 부칙).
연도: 비실명 38%(~2017)·40%(2018)·42%(2019~2022)·45%(2023~), 외국인직업운동가 3%(~2018)·20%(2019~2024는 계약기간 3년 이하만, 2025~ 제한 없음), 온투업이자 25%(~2019)·14%(2020~), 사업 3%(~2026)·2%(2027.1.1. 이후 지급분, 의료보건·보험모집·방문판매·음료배달은 3% — 법률 제22151호 부칙 제16조).
결과: 원천징수세액·적용 세율, 근거(소득세법 제129조). 지방소득세 10% 별도. 비거주자·외국법인은 nonresident_withholding 사용. 국내 withholding tax (소득세분) on interest, dividends, business income, etc."""
        out = _withholding_tax_body(kind, amount, year, contract_over_3_years, paid_date, continuous_personal_service)
        return out
