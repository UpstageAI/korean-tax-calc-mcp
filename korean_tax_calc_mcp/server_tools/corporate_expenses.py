"""업무무관비용, 기부금, 준비금과 과소자본세제를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import re
from typing import Annotated, Literal, cast

from pydantic import BaseModel, Field

from ..engine import errors
from ..engine.rate_table import rate_applies
from ..audit.agents.related_intake import norm_name
from ..engine import calc_cit as C, calc_income as I, calc_nonprofit as NP, verified2027 as _V27
from ..engine.errors import NoYearTable as _NoYearTable
from ..tools_cit import (
    business_car_expense_impl as _business_car_expense_impl,
    donation_limit_impl as _donation_limit_impl,
    missing_receipt_disallowance_impl as _missing_receipt_disallowance_impl,
)

from ._common import CALC, WON, _adj, _ok
from ._year_rules import YEAR_TO_2027, _open_2027, _year_note, _year_or_today
from .corporate_limits import Loan, _FILING_DESC, _FY_END_DESC, _FY_START_DESC


class ReceiptItem(BaseModel):
    amount: int           # 1회 지출액(원)
    qualified: bool = False       # 적격증빙 여부
    congratulatory: bool = False  # 경조금 여부
    spent_on: str | None = None   # 지출일 YYYY-MM-DD(선택) — 기준금액을 지출일로 고름(영 31443 부칙§9: 2021.1.1. 이후 지출분)


class ThinCapLoan(BaseModel):
    model_config = {"extra": "forbid"}
    name: str | None = None              # 차입금 이름(결과 표시용)
    kind: str                            # 직접(제22조제2항제1호) | 특수관계인(제2호) | 보증(제3호) — 영문 direct·related·guarantee도 받음
    rate: float                          # 연 이자율(소수)
    jeoksu: int | None = None            # 차입금 적수(일별 잔액 합계, 원·일)
    average_balance: int | None = None   # 적수 ÷ 연중 일수(원)
    balance: int | None = None           # 잔액(원) — 사업연도 중 변동 없다고 보고 계산
    borrowed_on: str | None = None       # 차입일 YYYY-MM-DD — 같은 이자율 차입금의 순서(늦은 것부터)
    interest: int | None = None          # 그 차입금의 사업연도 지급이자(원, 선택 — 대조용)


def _thin_cap_recalc(amount, recipient_type, country, interest_treaty_rate, dividend_treaty_rate, 근거):
    """배당 처분액의 원천징수 재계산 — 개인은 소득세, 법인은 법인세 차액(0.59.0)."""
    interest_wh = I.nonresident_withholding("이자", amount, recipient_type, country, interest_treaty_rate)
    dividend_wh = I.nonresident_withholding("배당", amount, recipient_type, country, dividend_treaty_rate)
    diff_income = dividend_wh["원천징수세액"] - interest_wh["원천징수세액"]
    diff_local = dividend_wh["지방소득세"] - interest_wh["지방소득세"]
    return {
        "대상 금액(손금불산입 이자)": amount,
        "이자 기준 원천징수세액": interest_wh["원천징수세액"],
        "이자 기준 지방소득세": interest_wh["지방소득세"],
        "배당 기준 원천징수세액": dividend_wh["원천징수세액"],
        "배당 기준 지방소득세": dividend_wh["지방소득세"],
        ("법인세 차액" if recipient_type == "법인" else "소득세 차액"): diff_income,
        "지방소득세 차액": diff_local,
        "근거": 근거,
    }


def _thin_capitalization_calc(equity, borrowings, total_interest, ratio, year, recipient_residence_country,
                              interest_treaty_rate, dividend_treaty_rate, recipient_type, loans, days_in_year):
    법조, 영조 = C.thin_cap_basis(year)
    from ..engine.calc_income import _load_issues
    if loans:
        return _thin_cap_by_loans(equity, borrowings, total_interest, ratio, year, recipient_residence_country,
                                  interest_treaty_rate, dividend_treaty_rate, recipient_type, loans, days_in_year)
    if borrowings is None or total_interest is None:
        return errors.input_error("borrowings·total_interest가 필요 — 또는 loans(차입금별 목록)를 넣는다")
    base = C.thin_capitalization(equity, borrowings, total_interest, ratio, year)
    result = {"결과": base, "근거": f"국제조세조정에 관한 법률 {법조}, 시행령 {영조}"}

    # 쟁점 부착 (issues.json에서 읽음, 하드코딩 금지)
    result["쟁점"] = _load_issues().get("thin_capitalization", [])
    if recipient_residence_country:
        disallowed_interest = base["손금불산입 이자"]
        if disallowed_interest > 0:
            # 이자 기준 원천징수 (기존 이자소득 처분 가정) vs 배당 기준 원천징수 (국조법 제22조② 배당 처분)
            result["결과"]["원천징수 재계산"] = _thin_cap_recalc(
                disallowed_interest, recipient_type, recipient_residence_country, interest_treaty_rate, dividend_treaty_rate,
                f"국조법 {법조} {'②' if 법조 == '제22조' else '①'} 배당 처분 → 소득세법 제119조 2호 / 법인세법 제93조 2호 배당소득")
    return result


def _thin_cap_by_loans(equity, borrowings, total_interest, ratio, year, country, interest_treaty_rate,
                       dividend_treaty_rate, recipient_type, loans, days_in_year):
    """thin_capitalization의 loans 경로(0.59.0) — 이자율 순 배정, 직접·특수관계인·보증 처분 분리."""
    from ..engine.calc_income import _load_issues
    items = [(l if isinstance(l, ThinCapLoan) else ThinCapLoan.model_validate(l)).model_dump() for l in loans]
    r = C.thin_capitalization_loans(equity, items, ratio, year, days_in_year)
    if "error" in r:
        return r
    res, B, 주의 = r["결과"], r["근거표"], list(r["주의"])
    문제 = []
    if borrowings is not None and borrowings != round(res["총차입금(평균잔액)"]):
        문제.append(f"borrowings={borrowings:,} — loans 평균잔액 합계 {round(res['총차입금(평균잔액)']):,}와 다름. loans를 넣으면 borrowings는 생략한다")
    if total_interest is not None:
        ints = [i["interest"] for i in items]
        if any(v is None for v in ints):
            문제.append("total_interest를 넣었는데 interest가 없는 차입금이 있음 — loans를 넣으면 total_interest는 생략하거나 차입금마다 interest를 넣는다")
        elif sum(ints) != total_interest:
            문제.append(f"total_interest={total_interest:,} — loans의 interest 합계 {sum(ints):,}와 다름")
    if 문제:
        return errors.input_error(*문제)
    old = not rate_applies("cit.thin_cap_apportion", year)
    주의.insert(0, C.thin_cap_order_note(year))
    주의.append(("정상적인 차입 규모·조건임을 증명한 차입금의 이자는 이 규정을 적용하지 않음(" +
               ("구 국제조세조정에 관한 법률 제14조제3항" if old else "국제조세조정에 관한 법률 제22조제4항, 시행령 제51조") +
               ") — 이 도구는 증명 여부를 판단하지 않음" + ("" if old else ". 차입금 배수가 비교대상배수를 넘으면 그 배수를 기준배수로 보고 시행령 제48조를 준용(시행령 제51조제2항) — 그때는 ratio에 비교대상배수를 넣는다")))
    세무조정 = [a for a in (
        _adj("과소자본 지급이자(국외지배주주 차입분)", "손금불산입", res["배당 처분"], "배당", f"{B['법']}, {B['처분']}"),
        _adj("과소자본 지급이자(특수관계인·지급보증 차입분)", "손금불산입", res["기타사외유출 처분"], "기타사외유출", f"{B['법']}, {B['처분']}"),
    ) if a["금액"]]
    if country and res["배당 처분"] > 0:
        res["원천징수 재계산"] = _thin_cap_recalc(
            res["배당 처분"], recipient_type, country, interest_treaty_rate, dividend_treaty_rate,
            f"배당 처분액(국외지배주주 직접 차입분)만 — {B['처분']}. 이미 원천징수한 이자 세액과 상계({B['상계']}"
            + ("" if old else ", 납부·환급 신청은 시행령 제52조") + ") → "
            + ("법인세법 제93조제2호" if recipient_type == "법인" else "소득세법 제119조제2호") + " 배당소득")
        if res["기타사외유출 처분"]:
            주의.append("기타사외유출 처분분(특수관계인·지급보증 차입분)은 배당으로 보지 않아 원천징수 재계산에 넣지 않음")
    elif country and res["기타사외유출 처분"] and not res["배당 처분"]:
        주의.append("손금불산입액이 모두 기타사외유출 처분분(특수관계인·지급보증 차입분)이라 배당 원천징수 재계산 없음")
    return _ok(res, f"{B['법']}, {B['배정']}, {B['처분']}",
               계산=r["계산"], 세무조정=세무조정, 주의=주의, 쟁점=_thin_cap_issues_with_loans(_load_issues().get("thin_capitalization", [])))


def _thin_cap_issues_with_loans(issues: list) -> list:
    """loans로 차입금 종류(직접·특수관계인·보증)와 적수를 이미 받았으면 쟁점에서 그 부분('보증·간접차입 포함 여부', 차입금 적수)을 뺀다."""
    out = []
    for it in issues:
        it = dict(it)
        if it.get("조건") == "항상":
            it["쟁점"] = "출자금액 산정 시점(사업연도 종료일, 자본이 변동했으면 적수)이 결과를 바꿈 — 차입금 종류·적수는 loans 입력대로 계산"
            it["확인할 자료"] = ["사업연도 중 자본 변동(출자금액 적수)", "loans의 차입금별 적수·이자율이 차입 계약서·원장과 맞는지"]
        out.append(it)
    return out


def register(mcp, _guard):
    # ───────── 0.2 추가: 법인세 세무조정 ─────────
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027("제28조(지급이자의 손금불산입)", "제51조·제53조·제55조·제106조", "제28조·제44조",
                year_of=lambda a: int(str(a["fiscal_start"])[:4]) if a.get("fiscal_start") else a.get("year"))   # 엔진과 같이 개시일이 먼저
    def nonbusiness_interest_disallowance(loans: Annotated[list[Loan], Field(description="차입금별 [{interest: 지급이자(원), jeoksu?: 차입금 적수(원·일) | principal·days | rate, kind?: 일반|채권자불분명|비실명|건설자금|기업구매자금|금융회사제외차입금, withholding?: 원천징수세액}]")],
                                          nonbusiness_jeoksu: Annotated[int, Field(description="업무무관자산(영 제49조제1항) 적수 + 직접 계산한 가지급금 적수 합(원·일). advances로 가지급금을 넣으면 그 적수는 여기서 빼고 넣는다", ge=0)] = 0,
                                          advances: Annotated[list[dict] | None, Field(description="가지급금 등 [{대상: 대표이사|대표자|임원|직원|주주|특수관계법인|기타특수관계인|비특수관계인, 이름?(동일인 상계용), 사유: 업무무관대여|미지급소득세대납|국외투자법인비용대납|우리사주취득자금|퇴직금전환금|대표자상여소득세대납|급료가불|경조사비대여|학자금대여|주택자금대여|자산관리공사출자법인대여, 금액, 지급일, 회수일? | movements [{일자, 증감}], 총결정세액·미지급소득·종합소득금액?(미지급소득세대납), 월정급여?(급료가불), 해당법인주식?(우리사주), 중소기업·지배주주등?(주택자금)}]")] = None,
                                          deposits: Annotated[list[dict] | None, Field(description="가수금 [{이름|대상, 금액, 일자, 반환일? | movements [{일자, 증감}], 상계불가?(상환기간·이자율 약정으로 상계 불가)}]")] = None,
                                          year: Annotated[int | None, Field(description="사업연도(개시일이 속하는 연도, 2016~2027). advances·deposits를 넣으면 필요", ge=2016, le=2027)] = None,
                                          fiscal_start: Annotated[str | None, Field(description="사업연도 개시일(YYYY-MM-DD). 생략 시 year-01-01")] = None,
                                          fiscal_end: Annotated[str | None, Field(description="사업연도 종료일(YYYY-MM-DD). 생략 시 개시일 1년 뒤 전날")] = None,
                                          company: Annotated[str | None, Field(description="가지급금을 지급한 법인 이름(relations 안의 법인). advances[].상대방으로 특수관계인 판정할 때 필요")] = None,
                                          relations: Annotated[dict | None, Field(description="related_judge 형식의 관계 자료 {people, family, stakes, officers?, employees?, livelihood?, livelihood_shared?, influence?, group?, group_exempt?}")] = None) -> dict:
        """Non-deductible interest on non-business assets and related party loans (provisional payments) (업무무관 지급이자 손금불산입).
    언제: 법인의 업무무관자산·특수관계인 가지급금에 대한 지급이자 손금불산입 순위와 금액을 구할 때.
    입력: 2016~2026년 사업연도. 자산은 적수(원·일), 가지급금은 상대방과 기준일(기본 사업연도 말) 또는 확인한 대상을 넣는다. 생계 공유 사실이 불명확하면 보완한다. 중소기업 직원 주택자금 제외는 2020년 이후 개시분부터다."""
        loans = [l if isinstance(l, Loan) else Loan.model_validate(l) for l in loans]   # 파이썬에서 dict로 바로 불러도 같게
        simple = not (advances or deposits or year or fiscal_start or fiscal_end) and all(
            l.jeoksu is not None and l.kind is None and l.rate is None and l.principal is None and l.withholding is None for l in loans)
        if simple:
            r = C.nonbusiness_interest([(int(cast(int, l.interest)), int(cast(int, l.jeoksu))) for l in loans])(nonbusiness_jeoksu)
            return _ok(r, "법인세법 제28조①4호, 시행령 제53조", 산식="지급이자 × min(1, 업무무관 적수 ÷ 차입금 적수)")
        try:
            case = None
            if relations is not None:
                from ..audit.agents.related_intake import normalize, to_case
                rj = dict(relations)
                case = to_case(normalize(rj))
                case["group_exempt"] = {norm_name(k): v for k, v in (rj.get("group_exempt") or {}).items()}
            r, calc, 판단, pointer = C.nonbusiness_interest_judge([l.model_dump() for l in loans], advances, deposits,
                                                                nonbusiness_jeoksu, year, fiscal_start, fiscal_end,
                                                                company=norm_name(company) if company else None, relations=case)
        except _NoYearTable:
            raise                                   # 연도표 없음은 _guard가 {"error", "주의"}로(종전 Exception 기반 때와 같게)
        except (ValueError, KeyError, TypeError) as e:
            return errors.input_error(str(e), kind=errors.exception_kind(e))
        extra = {"계산": calc, "판단": 판단}
        if pointer:
            extra["인정이자_연결"] = pointer
        _fy = re.findall(r"\d{4}-\d{2}-\d{2}", str(calc.get("사업연도") or ""))
        _밖 = [f"{nm}[{i}].{k} {a[k][:10]}" for nm, rows in (("advances", advances), ("deposits", deposits)) for i, a in enumerate(rows or [])
              for k in ("지급일", "일자") if len(_fy) == 2 and isinstance(a, dict) and isinstance(a.get(k), str) and a[k][:10] > _fy[1]]
        if any((a or {}).get("대상") == "특수관계법인" and (a or {}).get("사유", "업무무관대여") in ("업무무관대여", "가지급금", "기타") for a in (advances or [])):
            extra["주의"] = [
                "특수관계법인 대여금이 '업무와 관련 없는' 것인지는 이 도구가 판정하지 않음 — 입력한 대로 업무무관 가지급금으로 계산. "
                "영업활동과 관련된 대여로 판단되면 그 대여금을 advances에서 빼고 다시 계산(지급이자 손금불산입액이 줄어듦). "
                "판단 근거는 조문 MCP(korean-tax-mcp) search_tax_rulings(query='해외현지법인 대여금 업무무관 가지급금')",
                "해외 자회사 대여금은 정상이자 조정(국제조세조정에 관한 법률, deemed_interest의 foreign_related)과 이 지급이자 손금불산입이 따로 적용될 수 있음(서면인터넷방문상담2팀-1931, 2007.10.25.) — 업무무관 가지급금에 해당할 때에 한함"]
        return _ok(r, "법인세법 제28조①·" + ("⑤" if (r and calc["사업연도"][:4] <= "2018") else "③") +
                   ", 시행령 제51조·제53조·제55조·제106조, 시행규칙 제28조·제44조" +
                   ("; 특수관계인: " + ", ".join(dict.fromkeys(x["특수관계_판정"]["근거"] for x in calc["가지급금"] if "특수관계_판정" in x))
                    if any("특수관계_판정" in x for x in calc["가지급금"]) else ""),
                   산식="순위(영 제55조) 채권자불분명 → 비실명 → 건설자금 → 지급이자 × min(업무무관 적수, 차입금 적수) ÷ 차입금 적수",
                   **(extra | ({"주의": extra.get("주의", []) + [f"{', '.join(_밖)} — 사업연도({_fy[0]}~{_fy[1]}) 뒤 날짜라 이 사업연도 적수는 0으로 계산함. "
                                                              "날짜나 year를 확인"]} if _밖 else {})))

    @mcp.tool(annotations=CALC)
    @_guard
    def business_car_expense(year: YEAR_TO_2027, upkeep: Annotated[int, Field(description="유지비(유류·보험·수선 등, 원)")],
                             depreciation: Annotated[int, Field(description="세법상 감가상각비(5년 정액, 원)")],
                             booked_depreciation: Annotated[int, Field(description="장부상 감가상각비(원)")],
                             log_kept: Annotated[bool, Field(description="운행기록부 작성 여부")],
                             business_ratio: Annotated[float | None, Field(description="운행기록상 업무사용비율(소수, 작성 시, 0~1)")] = None,
                             months: Annotated[int, Field(description="보유 월수(1~12)")] = 12,
                             rental_corp: Annotated[bool, Field(description="부동산임대업 주업 등 특정법인")] = False,
                             plate_ok: Annotated[bool, Field(description="법인업무용 자동차등록번호판 부착 여부(2024.1.1. 이후 취득·임차 차량 중 취득가액(임차는 기준가액) 8천만원 이상인 차량만 대상 — acquisition_cost를 주면 기준 미만 차량엔 적용하지 않음)")] = True,
                             acquisition_cost: Annotated[int | None, Field(description="차량 취득가액(원, 임차는 기준가액). 8천만원 미만이면 번호판 요건 대상이 아니므로 plate_ok=False여도 업무사용비율 그대로", ge=0)] = None,
                             fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
                             fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None,
                             share_from_2024: Annotated[float | None, Field(description="관련비용(유지비·감가상각비) 중 2024.1.1. 이후 지출분의 비율(0~1, 선택) — 사업연도가 2024.1.1.을 걸칠 때 번호판 요건 적용분. 없으면 사업연도 일수로 안분", ge=0, le=1)] = None,
                             registered_on: Annotated[str | None, Field(description="차량 등록일(임차는 임차 개시일) YYYY-MM-DD(선택) — 2024.1.1. 전 등록·임차 차량은 법인업무용 번호판 부착 대상이 아님(국토교통부 고시 제2023-954호 부칙 제2조)")] = None,
                             acquired_on: Annotated[str | None, Field(description="차량 취득일(임차는 임차 개시일) YYYY-MM-DD — 감가상각비 연 한도를 고르는 기준. 2027.1.1. 전 취득·임차 차량은 800만원, 그 뒤 차량은 vehicle_type에 따라 1,000만원·700만원(법률 제22148호 부칙 제7조). 2027 사업연도는 필수(부동산임대업 주업 등 법인은 400만원이라 없어도 됨)")] = None,
                             vehicle_type: Annotated[Literal["전기", "수소", "그밖"] | None, Field(description="차량 구분 — 2027.1.1. 이후 취득·임차 차량에 필수. 전기(환경친화적 자동차법 제2조제3호 전기자동차)·수소(같은 조 제6호 수소전기자동차)는 1,000만원, 그밖(하이브리드·내연기관 등)은 700만원")] = None) -> dict:
        """Business passenger car expenses disallowance: business-use ratio and annual depreciation cap (업무용승용차 관련비용).
    업무용승용차 관련비용 손금불산입(업무사용비율·사적사용·미작성 시 기준비율·감가상각 연 한도 — 2027.1.1. 전 취득·임차 차량 800만 원, 그 뒤 전기·수소차 1,000만 원·그 밖 700만 원). 언제: 임원·직원이 사용하는 승용차 관련비용을 어디까지 손금으로 인정할지 계산할 때.
입력: 사업연도(2016~2027, 개시일이 속하는 해) → year, 유지비(유류·보험·수선 등, 원) → upkeep, 세법상 감가상각비(5년 정액, 원) → depreciation, 장부상 감가상각비(원) → booked_depreciation, 운행기록부 작성 여부 → log_kept, 업무사용비율(소수, 작성 시) → business_ratio, 보유 월수(1~12) → months, 부동산임대업 주업 등 특정법인 여부 → rental_corp, 법인 전용번호판 부착 여부 → plate_ok,
  사업연도 개시일·종료일 → fy_start·fy_end, 2024.1.1. 이후 지출분 비율 → share_from_2024(선택).
기준일: 번호판 요건(영 제50조의2제4항 단서)은 2024.1.1. 이후 지출하는 관련비용부터(대통령령 제34266호 부칙 제7조). 사업연도가 2024.1.1.을 걸치면 그 뒤 지출분만 업무사용금액 0원 —
  share_from_2024가 없으면 사업연도 일수로 안분. 날짜가 없으면 사업연도 표(2024 개시부터)로 보고 2023 사업연도면 주의를 붙임.
  감가상각비 연 한도(제27조의2제3항): 2027.1.1. 전에 취득·임차한 차량은 800만원, 그 뒤 차량은 전기·수소차 1,000만원·그 밖 700만원(법률 제22148호 부칙 제7조) —
  취득·임차일 → acquired_on, 차량 구분 → vehicle_type. 2027 사업연도에 acquired_on이 없으면(임대법인 제외) 한도를 정할 수 없어 계산하지 않고 사유를 알림.
  이월된 감가상각비 한도초과액의 손금 추인과 처분손실(시행령 제50조의2제11항·제13항의 800만원)은 이 도구가 계산하지 않음.
결과: 업무사용비율·손금불산입·감가상각 한도 등, 근거(법인세법 제27조의2, 시행령 제50조의2)."""
        return _business_car_expense_impl(year, upkeep, depreciation, booked_depreciation, log_kept, business_ratio, months, rental_corp, plate_ok, acquisition_cost, fy_start, fy_end, share_from_2024, registered_on, acquired_on, vehicle_type)

    @mcp.tool(annotations=CALC)
    @_guard
    def donation_limit(year: YEAR_TO_2027, base_income: WON,
                       special: WON = 0, general: WON = 0,
                       carried_loss: WON = 0,
                       special_carry: WON = 0, general_carry: WON = 0,
                       sme: Annotated[bool, Field(description="중소기업 여부")] = True,
                       social_enterprise: Annotated[bool, Field(description="사회적기업 여부 — 일반한도율: 2019.1.1. 이후 신고분 20%(법률 제16008호 부칙 제4조제1항, 역년이면 2018 사업연도부터), 2026.1.1. 이후 개시 사업연도 30%, 그 전 10%")] = False,
                       fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
                       fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None,
                       filing_date: Annotated[str | None, Field(description=_FILING_DESC)] = None) -> dict:
        """Corporate donation limit (special 50%, general 10%), excess and carryforward (기부금 한도).
    기부금 손금산입 한도(특례기부금 50%, 일반기부금 10%)와 한도초과·이월. 언제: 기부금을 손금산입할 때 한도와 한도초과액을 구한다.
입력: 기준소득(과세표준 계산 전 소득금액, 원) → base_income, 특례기부금 지출액(원) → special, 일반기부금 지출액(원) → general, 결손금(원) → carried_loss, 특례 이월액(원) → special_carry, 일반 이월액(원) → general_carry, 중소기업 여부 → sme, 사회적기업 여부 → social_enterprise, 사업연도(2016~2027, 개시일이 속하는 해) → year,
  사업연도 개시일·종료일 → fy_start·fy_end, 신고일 → filing_date(선택).
기준일: 이월분 먼저 공제(제24조제6항)는 2020.1.1. 이후 과세표준 신고분(법률 제16833호 부칙 제4조), 사회적기업 20%는 2019.1.1. 이후 신고분(법률 제16008호 부칙 제4조제1항),
  30%는 2026.1.1. 이후 개시 사업연도 지출분(법률 제21217호 부칙 제3조), 결손금 차감 한도는 2021.1.1. 이후 개시 사업연도 지출분(법률 제17652호 부칙 제6조).
  신고일은 filing_date, 없으면 fy_end(없으면 역년 종료일)의 신고기한으로 봄. 날짜를 주지 않고 경계 연도면 주의를 붙임.
  2027 사업연도는 제24조의 한도 계산식이 2026.12.22. 개정(법률 제22148호)에서 그대로라 2026과 같은 식으로 계산하고 대조 기록을 붙인다(특례기부금 대상 병원에 국립소방병원 추가 — 부칙 제5조).
결과: 한도·한도초과·이월 손금산입, 근거(법인세법 제24조)."""
        return _donation_limit_impl(year, base_income, special, general, carried_loss, special_carry, general_carry, sme, social_enterprise, fy_start, fy_end, filing_date)

    # ── 비영리내국법인 고유목적사업준비금 손금산입 한도 (법 제29조) ──

    @mcp.tool(annotations=CALC)
    @_guard
    def nonprofit_reserve_limit(year: Annotated[int, Field(description="사업연도(2016 이상. 조세특례제한법 제74조 100% 특례는 2028년 이전 사업연도까지)")],
                                interest_income: Annotated[int, Field(description="이자소득 금액(비영업대금의 이익 제외, 원, ≥0)")] = 0,
                                dividend_income: Annotated[int, Field(description="배당소득 금액(상증세 과세가액 산입 주식 배당 제외, 원, ≥0)")] = 0,
                                welfare_loan_interest: Annotated[int, Field(description="특별법 비영리법인 복지사업 융자이자(원, ≥0, 기본 0)")] = 0,
                                other_income: Annotated[int, Field(description="그 밖의 수익사업 소득(원) — 결손이면 음수")]=0,
                                reserve_booked: Annotated[int, Field(description="계상액(원, ≥0)")] = 0,
                                entity: Annotated[str, Field(description="법인 종류: '일반'(기본, 50%) | '공익법인_장학'(80%) | '조특법74'(2028년까지 100%, 이후 50%) — 학교법인·사회복지법인·국립대병원·도서관·박물관 등")]="일반",
                                interest_separate_tax: Annotated[bool, Field(description="제62조 분리과세 선택으로 이자소득을 한도에서 제외 여부(기본 False)")] = False) -> dict:
        """Nonprofit corporation reserve for proper purpose business deduction limit (고유목적사업준비금).
    비영리내국법인 고유목적사업준비금 손금산입 한도(법인세법 제29조제1항·제5항제4호·제7항, 조세특례제한법 제74조제1항).
    언제: 비영리내국법인이 고유목적사업준비금을 손금에 계상할 때 손금산입 한도와 한도초과액을 구한다.
    입력:
      · year — 사업연도(2016 이상). 조세특례제한법 제74조 100% 특례는 2028년 이전 사업연도까지, 그 뒤는 50%로 계산하고 주의에 표시.
      · interest_income — 이자소득 금액(비영업대금의 이익 제외, 원, ≥0).
      · dividend_income — 배당소득 금액(상증세 과세가액 산입 주식 배당 제외, 원, ≥0).
      · welfare_loan_interest — 특별법 비영리법인 복지사업 융자이자(원, ≥0, 기본 0).
      · other_income — 그 밖의 수익사업 소득(원, 결손이면 음수).
      · reserve_booked — 계상액(원, ≥0, 필수).
      · entity — 법인 종류: '일반'(기본, 50%) | '공익법인_장학'(80%) | '조특법74'(2028년까지 100%, 이후 50%).
      · interest_separate_tax — 제62조 분리과세 선택으로 이자소득을 한도에서 제외 여부(기본 False).
    결과: 이자배당등_합계·기타수익사업_소득·적용률·기타분_한도·한도·계상액·손금산입액·한도초과액·판단·근거.
    근거: 법인세법 제29조제1항(+ 조특법74면 조세특례제한법 제74조)."""
        if entity not in ("일반", "공익법인_장학", "조특법74"):
            return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"entity='{entity}'은(는) 지원하지 않음 — 허용값: '일반', '공익법인_장학', '조특법74'"],
                    "허용값": {"일반": {}, "공익법인_장학": {}, "조특법74": {}}})
        try:
            r = NP.nonprofit_reserve_limit(year, interest_income, dividend_income, welfare_loan_interest,
                                            other_income, reserve_booked, entity, interest_separate_tax)
        except ValueError as e:
            return errors.error(f"입력 오류: {e}", kind=errors.exception_kind(e))
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), **({"주의": r.get("주의", [])} if r.get("주의") else {}))

    @mcp.tool(annotations=CALC)
    @_guard
    def bad_debt_allowance(receivables: WON, loss_rate: Annotated[float, Field(description="대손실적률(소수, 예: 0.02 = 2%)", ge=0, le=1)],
                           set_amount: WON, prior_disallowed: WON = 0) -> dict:
        """Bad debt allowance limit: receivables x max(1%, loss ratio) and excess (대손충당금 한도).
    대손충당금 한도(채권잔액 × max(1%, 대손실적률))와 한도초과. 언제: 매출채권 등에 대해 대손충당금을 설정할 때 손금산입 한도를 구한다.
입력: 채권잔액(원) → receivables, 대손실적률(소수, 예: 0.02 = 2%) → loss_rate, 설정할 대손충당금(원) → set_amount, 이전 disallowed(원) → prior_disallowed.
결과: 한도·한도초과, 근거(법인세법 제34조, 시행령 제61조제2항). Bad debt allowance limit."""
        return _ok(C.bad_debt_allowance(receivables, loss_rate, set_amount, prior_disallowed), "법인세법 제34조, 시행령 제61조②")

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[_V27.same("국제조세조정에 관한 법률", "제22조(출자금액 대비 과다차입금 지급이자의 손금불산입)"),
                         _V27.no_pending("국제조세조정에 관한 법률 시행령", "제46조~제50조"),
                         _V27.same("법인세법", "제98조제1항제1호·제2호(이자·배당 원천징수 세율)")])
    def thin_capitalization(equity: WON,
                            borrowings: Annotated[int | None, Field(description="국외지배주주등 차입금 합계(원). loans를 넣으면 생략(넣으면 loans 평균잔액 합계와 대조)", ge=0)] = None,
                            total_interest: Annotated[int | None, Field(description="그 차입금의 지급이자 총액(원). loans를 넣으면 생략(넣으면 loans의 interest 합계와 대조)", ge=0)] = None,
                            ratio: Annotated[float | int, Field(description="적용 배수(기본적으로 2, 금융업 등 업종 배수는 별도 확인)")] = 2,
                            year: Annotated[int | None, Field(description="사업연도(2016~2027). 생략하면 오늘이 속하는 해로 보고 결과의 '적용 연도'·'주의'에 알림 — 2020년까지는 근거 조문이 구 국조법 제14조", ge=2016, le=2027)] = None,
                            recipient_residence_country: Annotated[str | None, Field(description="수취인 거주지국(ISO 2자 코드 또는 국명). 지정 시 배당 처분에 따른 원천징수 재계산 제공")] = None,
                            interest_treaty_rate: Annotated[float | None, Field(description="이자 조세조약 제한세율(소수, 예: 0.12 = 12%). 생략 시 국내세율 적용")] = None,
                            dividend_treaty_rate: Annotated[float | None, Field(description="배당 조세조약 제한세율(소수, 예: 0.15 = 15%). 생략 시 국내세율 적용")] = None,
                            recipient_type: Annotated[Literal['개인', '법인'], Field(description="수취인 구분 — 개인(비거주자) / 법인(외국법인)")] = '개인',
                            loans: Annotated[list[ThinCapLoan] | None, Field(description="직접·특수관계인·보증별 차입 목록. 이자율은 연 소수, jeoksu(원·일)·average_balance·balance 중 하나. 동률이면 borrowed_on이 필요하고 interest는 대조용. 합계 입력과 택일")] = None,
                            days_in_year: Annotated[int | None, Field(description="연중 일수(선택, loans 계산용). 생략 시 역년 사업연도로 보고 365일(윤년 366일)", ge=1, le=366)] = None) -> dict:
        """Thin capitalization: non-deductible interest on excess debt from foreign controlling shareholders (과소자본).
    언제: 국외지배주주 차입금의 과소자본 손금불산입 이자와 소득처분을 계산할 때.
    입력: 사업연도(2016~2027) 중 자본이 바뀌면 출자금액은 적수의 일평균이다. 직접·보증 차입이 섞이거나 이자율이 다르면 합계 대신 loans에 차입별 이율·기간을 넣는다. 같은 이율·차입일의 적수 안분은 2021년부터다."""
        year, _yn = _year_or_today(year, "year", "사업연도")
        return _year_note(_thin_capitalization_calc(equity, borrowings, total_interest, ratio, year, recipient_residence_country,
                                                    interest_treaty_rate, dividend_treaty_rate, recipient_type, loans, days_in_year), year, _yn, "적용 연도(사업연도)")

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027("제25조제2항(적격증빙 없는 기업업무추진비)", "제41조제1항")
    def missing_receipt_disallowance(year: YEAR_TO_2027, items: Annotated[list[ReceiptItem], Field(description="[{amount: 1회 지출액(원), qualified: 적격증빙 여부, congratulatory: 경조금 여부, spent_on?: 지출일 YYYY-MM-DD}]")],
                                     fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
                                     fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None) -> dict:
        """Missing qualified receipts: non-deductible entertainment expenses without valid evidence (적격증빙 미수취).
    적격증빙 미수취 기업업무추진비 손금불산입(건당 3만 원(2020.12.31. 이전 지출분 1만 원), 경조금 20만 원 초과 + 적격증빙 없음). 언제: 접대비 등을 지출했는데 적격증빙을 받지 못한 건이 있으면 손금불산입액을 구한다.
입력: 사업연도(2016~2027, 개시일이 속하는 해) → year, 지출 건 목록 [{amount: 1회 지출액(원), qualified: 적격증빙 여부, congratulatory: 경조금 여부, spent_on?: 지출일}] → items, 사업연도 개시일·종료일 → fy_start·fy_end(선택).
기준일: 기준금액은 지출일로 고름(시행령 제41조제1항, 대통령령 제31443호 부칙 제9조·제19조 — 2021.1.1. 이후 지출분부터 3만 원). spent_on이 없으면 사업연도 표(개시연도)로 고르고,
  사업연도가 2021.1.1.을 걸치거나(fy_start·fy_end) 2020 사업연도인데 결론이 갈리는 금액이면 주의를 붙임.
결과: 손금불산입 합계액, 근거(법인세법 제25조제2항, 시행령 제41조제1항). 적격증빙 미수취 기업업무추진비 손금불산입."""
        return _missing_receipt_disallowance_impl(year, items, fy_start, fy_end)
