"""근로소득과 일용근로자·외국인 근로자의 원천징수를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from ..engine import errors
from ..engine.income._data import income_value
from ..engine import calc_income as I, verified2027 as _V27
from ..engine.calc_local_income import daily_local_withholding
from ..engine.rounding import LOCAL_ROUNDING_BASIS
from ..tools_income import (
    earned_income_gross_pay_impl as _earned_income_gross_pay_impl,
    foreign_expert_income_reduction_impl as _foreign_expert_income_reduction_impl,
    foreign_worker_flat_tax_impl as _foreign_worker_flat_tax_impl,
)

from ._common import CALC, _ok
from ._year_rules import (
    YEAR_TO_2027,
    _open_2027,
    _rate_year,
    _wage_2027,
    _year_note,
    _year_or_today,
)


def _ymd(name: str, v: str | None) -> date | None:
    if v is None or str(v).strip() == "":
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise ValueError(f"{name}={v!r} — YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)")


_FW_LIMITS = [
    "특수관계기업 여부(시행령 제16조의2제2항)·외국인투자기업 예외(같은 조 제1항)·지역본부(같은 조 제3항) 해당 여부는 입력값을 그대로 씀 — 도구가 판정하지 않음",
    "사택 제공 이익 비과세 유지(제18조의2제3항 괄호, 시행령 제16조의2제5항 → 소득세법 시행령 제17조의4제1호)는 2024.1.1. 이후 지급분부터(법률 제19936호 부칙 제6조) — "
    "이 도구는 귀속연도 2024부터로 처리, 2023년 귀속분을 2024년에 지급한 경우는 지급일 기준으로 따로 확인",
    "원천징수(제18조의2제4항) 월 세액은 입력한 월 지급액(monthly_pay) × 세율 — 확인할 것: monthly_pay가 그 달 원천징수 대상 근로소득과 같은지(비과세 급여를 넣었는지 뺐는지)",
    "끝수: 세액은 원 단위까지 계산(원 미만 버림) — 납부할 때 10원 미만 끝수는 버림(국고금 관리법 제47조제1항)",
]
# 원문 대조로 닫은 것(법제처 시행본·부칙, 2026-11-15) — 결과의 '대조'로 내보낸다.
_FW_VERIFIED = [
    "2014.1.1. 전 근무 시작자의 2016 귀속: 법률 제12173호 부칙 제59조로 종전 제18조의2제2항(2013.10.31. 시행본 '국내에서 근무함으로써 2014년 12월 31일까지 받는 근로소득' — 5년 기간 문언 없음)을 적용하고, "
    "법률 제12853호 부칙 제8조는 본문 개정(기한 2016.12.31.)을 이들에게도 적용 — 5년을 세지 않음. 특수관계기업 근로는 부칙 제59조 단서로 개정규정 적용",
    "지방세특례제한법 제106조의2: 2014.3.24. 신설 뒤 개정 없음(2026.6.2. 시행본 조문 연혁 표시) — 2016~2026 같은 문언(제18조의2제2항 세율의 100분의 10, 개인지방소득세 세액공제·감면 규정은 적용 안 함)",
    "소득세법 시행령 제17조의4제1호(사택 제공 이익): 2024.11.12.·2025.11.28.·2026.10.1. 시행본 같은 문언(부처 이름만 바뀜)",
    "농어촌특별세: 제18조의2 과세특례는 비과세(농어촌특별세법 제4조제12호, 시행령 제4조제6항제1호 2016.12.1. 시행본·제7항제1호 2026.1.2. 시행본에 제18조·제18조의2 열거)",
]


_FE_LIMITS = [
    "외국인기술자 범위(시행령 제16조제1항 각 호 — 엔지니어링기술도입계약, 연구원 요건, 2025 시행본부터 우수 해외인재)와 소재·부품·장비 특화선도기업등 근무(같은 조 제2항)는 입력값을 그대로 씀",
    "시행령 제16조제1항제2호 연구원 요건 개정(대통령령 제31444호, 2021.2.17.)은 2021.2.17. 이후 최초로 국내에서 근로계약을 체결하는 경우부터, 그 전 계약자는 종전 규정(부칙 제3조·제17조). "
    "제3호 우수 해외인재(대통령령 제35347호, 2025.2.28.)는 2025.2.28. 이후 지급받는 근로소득부터(부칙 제8조) — 귀속연도가 아니라 근로계약 체결일·지급일로 가르므로 입력할 때 그 기준으로 대상 여부를 정해 넣음",
    "'N년이 되는 날'은 최초 근로일부터 기산(첫날 산입) — '최초로 근로를 제공한 날부터 기산하여 연속적으로 5년이 되는 날이 속하는 달까지'(서면인터넷방문상담2팀-39, 2005.1.5.; 국제세원관리담당관실-137, 2012.3.21.)",
    "2018년 최초 근로자의 2023년 이후 재감면(법률 제19199호 부칙 제9조 문언)과 소재·부품·장비 단서 대상자의 본문 10년 선택: 근거 없음 — 국세법령정보시스템 검색('외국인기술자 감면 5년이 되는 날이 속하는 달 기산'·"
    "'외국인기술자 소득세 감면 10년 2018년 최초 근로 부칙 제9조', 2026-11-15)에 해당 문서 없음, 서면질의 필요. 부칙 문언대로 계산한 결과와 다시 감면하지 않는 경우의 차이는 주의에 표시",
    "감면대상 근로소득금액은 근로소득금액을 총급여 비율로 나눔(소득세법 제59조의5 준용) — 다른 종합소득이 있으면 종합소득 산출세액 기준으로 다시 계산해야 함",
    "지방소득세: 지방세특례제한법 제106조 감면은 최초 근로 2018.12.31. 이전·2년만 규정(2014.12.31. 개정 뒤 그대로) — 이 도구는 개인지방소득세 감면을 계산하지 않고 감면 후 소득세의 10%를 참고로만 붙임",
    "끝수: 감면세액은 원 단위까지 계산(원 미만 버림) — 납부할 때 10원 미만 끝수는 버림(국고금 관리법 제47조제1항)",
]
_FE_VERIFIED = [
    "소득세법 제59조의5: 2013.1.1. 개정(2014.1.1. 조 이동) 뒤 개정 없음 — 2016~2026 같은 문언",
    "농어촌특별세: 제18조 감면은 비과세(농어촌특별세법 제4조제12호, 시행령 제4조제6항제1호 2016.12.1. 시행본·제7항제1호 2026.1.2. 시행본에 제18조 열거)",
    "최저한세: 조세특례제한법 제132조제2항은 사업소득에 대한 소득세만 대상(2016.10.4.·2026.9.18. 시행본) — 근로소득 감면인 제18조는 대상이 아님",
    "중복지원 배제: 조세특례제한법 제127조(2016.10.4.·2026.9.18. 시행본)에 제18조를 든 항 없음",
    "지방세특례제한법 제106조: 2014.12.31. 개정 뒤 개정 없음(2026.6.2. 시행본 조문 연혁 표시)",
]


def _daily_worker_table_year(year):
    # 2027 지급분: 제47조②·제59조③·제129조①4호가 2027.1.1. 시행본에서 그대로 — 2026 표로 계산(소득세 연도표는 늘리지 않음). 그 밖의 연도표 밖은 오류
    return _rate_year(year) if year == _V27.YEAR_2027_START.year else year


def _daily_worker_withholding_calc(daily_wage, year, work_date, work_days):
    national_tax = I.daily_worker_tax(daily_wage, _daily_worker_table_year(year), work_days)
    기준연도, 주의 = year, None
    if work_date:
        try:
            wd = date.fromisoformat(str(work_date)[:10])
        except ValueError:
            return errors.input_error(f"work_date={work_date!r} — 근로 제공일 YYYY-MM-DD")
        기준연도 = wd.year
        if wd.year != year:
            주의 = f"근로 제공일 {wd}(지급연도 {year}년과 다름) — 근로소득공제는 발생(근로 제공) 기준이라 {wd.year}년 규정 적용(법률 제16104호 부칙)"
    elif income_value("income_withholding.daily_work_date_note", year):
        주의 = "2018.12.31. 이전에 근로를 제공하고 2019년에 지급했다면 근로소득공제는 1일 10만원(2019.1.1. 이후 발생분부터 15만원) — work_date를 넣어 다시 계산"
    공제 = income_value("income.daily_deduction", 기준연도)   # 엔진 I.daily_worker_tax와 같은 연도표(제47조②)
    if 기준연도 != year:
        national_tax = I.daily_worker_tax(daily_wage, _daily_worker_table_year(기준연도), work_days)
    out = _ok({"원천징수세액": national_tax, "근로소득공제(1일)": 공제,
               **daily_local_withholding(national_tax, year, work_days)},
              "소득세법 제134조③·제129조①4호·제47조②·제86조, 지방세법 제103조의13제1항, " + LOCAL_ROUNDING_BASIS,
              요건확인=("세법 조문 MCP의 law_article에서 소득세법 시행령 제20조는 근로 제공일, "
                    "지방세법 제103조의13은 지급일을 as_of로 지정해 확인하세요. "
                    f"이 계산은 거주자 한 사람에게 {work_days}일분을 한 번 지급하는 경우입니다."),
              지방세_산식="소액부징수 반영 후 국세 원천징수세액 × 10%. 국세와 지방세의 납부 끝수는 각각 처리합니다.",
              산식=f"(일급 {daily_wage:,} − {공제 // 10_000}만원) × 6% × (1 − 55%)로 계산한 일별 세액 × {work_days}일. 지급분 합계가 1천원 미만이면 부징수 — 근로소득공제는 {기준연도}년 근로 제공분 기준")
    if 주의:
        out["주의"] = 주의
    return out


def register(mcp, _guard):
    # ───────── 0.2 추가: 근로·원천 ─────────
    @mcp.tool(annotations=CALC)
    @_guard
    def wage_income_tax(gross_pay: Annotated[int, Field(description="총급여(원, 비과세 제외) — 연봉에서 비과세 수당을 뺀 금액")],
                        year: YEAR_TO_2027,
                        tax_base: Annotated[int | None, Field(description="종합소득 과세표준(원). 모르면 생략 — 근로소득금액에서 본인 기본공제 150만 원만 뺀 값으로 계산하고 그 사실을 판단에 적음")] = None) -> dict:
        """Employee earned income tax: wage deduction, calculated tax and determined tax (근로소득세).
    근로소득공제·산출세액·근로소득세액공제·결정세액(참고). 언제: 근로소득만 있는 근로자의 연말정산에서, 또는 '연봉 얼마면 세금 얼마'를 어림할 때.
입력: 총급여(원, 비과세 제외) → gross_pay, 귀속연도(2016~2027) → year, 종합소득 과세표준(원, 모르면 생략) → tax_base.
2027 귀속은 근로소득공제·세율·근로소득세액공제·표준세액공제 조문이 2026.12.22. 개정(법률 제22151호)에서 그대로라 2026 표로 계산하고 대조 기록을 붙인다.
인적공제·신용카드 소득공제 등이 있으면 personal_deduction과 credit_card_deduction 등으로 계산해 근로소득금액에서 차감한 과세표준을 넣으세요.
결과: 근로소득공제·근로소득금액·과세표준·산출세액·근로소득세액공제·결정세액(참고: 표준세액공제 13만 원만 적용)·지방소득세, 근거(소득세법 제47조제1항·제55조·제59조·제59조의4제9항). Wage income: employment income deduction, computed tax and wage tax credit.
비거주자(소득세법 제1조의2)이면 nonresident_income_tax_return — 본인 외 인적공제·특별소득공제·특별세액공제(표준세액공제 포함)를 하지 않음(제122조제1항·제126조제5항)."""
        table_year = _rate_year(year)   # 2027 귀속: 제47조①·제55조①·제59조가 그대로 — 2026 표(세율표는 늘리지 않음)
        ded = I.earned_deduction(gross_pay, table_year)
        income_amt = max(0, gross_pay - ded)
        assumed = tax_base is None
        if assumed:
            tax_base = max(0, income_amt - 1_500_000)
        t = I.income_tax(tax_base, table_year)
        credit = I.earned_tax_credit(t, gross_pay, year=table_year)
        std = min(130_000, max(0, t - credit)) if assumed else 0
        decided = max(0, t - credit - std)
        판단 = [("과세표준을 주지 않아 근로소득금액 − 본인 기본공제 150만 원(소득세법 제50조①1호)으로 계산 — 부양가족·보험료·주택자금 등 다른 소득공제가 있으면 tax_base를 직접 주세요" if assumed
                 else "과세표준은 입력값 그대로"),
              ("결정세액(참고)은 특별소득공제·특별세액공제·월세액 세액공제를 신청하지 않은 근로자의 표준세액공제 13만 원(제59조의4⑨)만 뺀 값 — 자녀·연금계좌·의료비 등 세액공제가 있으면 그만큼 줄어듦" if assumed
               else "과세표준을 직접 준 경우 표준세액공제는 적용하지 않음(특별소득공제·특별세액공제를 신청했는지 알 수 없음) — 결정세액(참고)은 산출세액 − 근로소득세액공제이며 표준세액공제 13만 원(제59조의4⑨) 또는 특별·자녀·연금계좌 세액공제는 별도로 빼세요"),
              "지방소득세는 소득세 결정세액의 10%(지방세법 제103조의3)를 참고로 붙임"]
        return _ok({"근로소득공제": ded, "근로소득금액": income_amt, "과세표준": tax_base, "산출세액": t, "근로소득세액공제": credit,
                    "표준세액공제": std, "결정세액(참고)": decided, "지방소득세(참고)": decided // 10},
                   "소득세법 제47조①·제55조·제59조·제59조의4⑨", 판단=판단, 주의="그 밖의 소득공제·세액공제는 별도",
                   **({"대조": _wage_2027()} if year == _V27.YEAR_2027_START.year else {}))

    @mcp.tool(annotations=CALC)
    @_guard
    def foreign_worker_flat_tax(
        year: YEAR_TO_2027,
        first_work_date: Annotated[str, Field(description="국내에서 최초로 근로를 제공한 날(YYYY-MM-DD). 2014.1.1. 전이면 2023 귀속부터 기산일을 2014.1.1.(또는 reentry_date)로 바꿔 셈")],
        taxable_pay: Annotated[int, Field(description="총급여(원, 비과세 제외) — 누진세율 비교와 단일세율 과세대상에 모두 쓰임", ge=0)],
        nontaxable_pay: Annotated[int, Field(description="비과세 근로소득 합계(원) — 단일세율에서는 비과세를 적용하지 않으므로 과세대상에 더함(제18조의2제3항)", ge=0)] = 0,
        housing_benefit_nontaxable: Annotated[int, Field(description="nontaxable_pay 중 사택 제공 이익 비과세분(원, 소득세법 시행령 제17조의4제1호) — 2024 귀속부터 단일세율 과세대상에서 뺌", ge=0)] = 0,
        tax_base: Annotated[int | None, Field(description="누진세율 비교용 종합소득 과세표준(원). 모르면 생략 — wage_income_tax와 같이 근로소득금액 − 본인 기본공제 150만 원")] = None,
        other_credits: Annotated[int | None, Field(description="누진세율 비교용 근로소득세액공제 외 세액공제 합계(원). 생략하면 과세표준을 생략한 경우에만 표준세액공제 13만 원", ge=0)] = None,
        regional_hq: Annotated[bool, Field(description="외국인투자 촉진법 시행령에 따른 지역본부 근무(시행령 제16조의2제3항)이면 true — 최초 근로 시작 기한이 없음")] = False,
        related_party_employer: Annotated[bool, Field(description="근로를 제공하는 기업이 특수관계기업(시행령 제16조의2제2항: 친족관계·경영지배관계)이면 true")] = False,
        fie_excepted: Annotated[bool, Field(description="그 특수관계기업이 시행령 제16조의2제1항의 외국인투자기업(제121조의2 감면기업 등)이면 true — 제외 대상에서 빠짐")] = False,
        daily_worker: Annotated[bool, Field(description="일용근로자이면 true(적용 제외)")] = False,
        korean_national: Annotated[bool, Field(description="과세연도 종료일 현재 대한민국 국적이면 true(적용 제외)")] = False,
        reentry_date: Annotated[str | None, Field(description="2014.1.1. 전 근무 시작자가 출국 후 2014.1.1. 이후 재입국해 근로를 시작한 날(YYYY-MM-DD, 선택)")] = None,
        monthly_pay: Annotated[int | None, Field(description="원천징수 비교용 월 지급 근로소득(원, 선택)", ge=0)] = None,
    ) -> dict:
        """Foreign worker flat-rate income tax option vs progressive tax (외국인근로자 단일세율 과세특례).
    언제: 2016~2027년 외국인 근로자의 단일세율 선택과 일반 누진세액을 비교할 때(2027 귀속은 세율 21%, 최초 근로 시작 기한 2029.12.31.).
    입력: 국내 최초 근로일, 특수관계 여부와 과세·비과세 급여를 구분한다. 사택 제공이익은 2024년 이후 지급분의 비과세 여부를 따로 입력한다."""
        return _foreign_worker_flat_tax_impl(year, first_work_date, taxable_pay, nontaxable_pay, housing_benefit_nontaxable, tax_base, other_credits, regional_hq, related_party_employer, fie_excepted, daily_worker, korean_national, reentry_date, monthly_pay)

    @mcp.tool(annotations=CALC)
    @_guard
    def foreign_expert_income_reduction(
        year: YEAR_TO_2027,
        first_work_date: Annotated[str, Field(description="국내에서 최초로 근로를 제공한 날(YYYY-MM-DD, 2015-01-01 이후)")],
        gross_pay: Annotated[int, Field(description="해당 귀속연도 총급여(원, 비과세 제외)", ge=0)],
        category: Annotated[Literal["엔지니어링기술도입계약", "연구원", "우수해외인재"], Field(description="시행령 제16조제1항 해당 호: 엔지니어링기술도입계약(제1호), 연구원(제2호), 우수해외인재(제3호, 2025 시행본부터)")],
        category_requirements_met: Annotated[bool, Field(description="그 해 시행령 제16조제1항 해당 호의 요건(예: 연구원은 학위·경력·연구기관 근무)을 모두 갖추면 true")],
        sobujang: Annotated[bool, Field(description="소재·부품·장비 특화선도기업등 근무(시행령 제16조제2항)이고 최초 근로일이 2020.1.1.~2022.12.31.이면 true — 70%(3년)+50%(2년)")] = False,
        korean_national: Annotated[bool, Field(description="대한민국 국적이면 true(대상 아님)")] = False,
        related_party_employer: Annotated[bool, Field(description="연구원(제2호): 근로를 제공하는 기업과 친족관계·경영지배관계이면 true — 2021 귀속부터 대상 아님(제2호다목)")] = False,
        flat_rate_elected: Annotated[bool, Field(description="같은 해 단일세율 과세특례(제18조의2)를 신청했으면 true — 감면을 함께 받을 수 없음")] = False,
        computed_tax: Annotated[int | None, Field(description="종합소득 산출세액(원). 생략하면 wage_income_tax와 같은 엔진으로 계산", ge=0)] = None,
        tax_base: Annotated[int | None, Field(description="computed_tax를 생략할 때 쓸 과세표준(원, 선택)", ge=0)] = None,
        other_income_amount: Annotated[int, Field(description="근로소득금액 외 종합소득금액(원) — 감면 비율의 분모에 더함", ge=0)] = 0,
        eligible_wage_70: Annotated[int | None, Field(description="70% 감면 기간에 발생한 총급여(원, 선택). 생략하면 근무 달 수로 고르게 나눔", ge=0)] = None,
        eligible_wage_50: Annotated[int | None, Field(description="50% 감면 기간에 발생한 총급여(원, 선택). 생략하면 근무 달 수로 고르게 나눔", ge=0)] = None,
        other_credits: Annotated[int | None, Field(description="근로소득세액공제 외 세액공제 합계(원, 선택). 생략하면 과세표준·산출세액을 모두 생략한 경우에만 표준세액공제 13만 원", ge=0)] = None,
    ) -> dict:
        """Foreign engineer/researcher income tax reduction by first-work-start date (외국인기술자 소득세 감면).
    언제: 2016~2027년 외국인 기술자·연구원의 소득세 감면 기간·세액을 구하거나 단일세율과 비교할 때(최초 근로 시작 기한 2029.12.31.).
    입력: 최초 국내 근로일과 확인된 자격 요건을 넣는다. 소재·부품·장비 특례는 2020~2022년 최초 근로분이며, 감면율이 바뀌는 해에는 해당 급여를 나누어 입력한다."""
        return _foreign_expert_income_reduction_impl(year, first_work_date, gross_pay, category, category_requirements_met, sobujang, korean_national, related_party_employer, flat_rate_elected, computed_tax, tax_base, other_income_amount, eligible_wage_70, eligible_wage_50, other_credits)

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[_V27.same("소득세법", "제47조제2항·제59조제3항·제86조·제129조제1항제4호·제134조제3항"),
                         "지방세법 제103조의13제1항"" — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")"])
    def daily_worker_withholding(daily_wage: Annotated[int, Field(description="일급(원)")], year: Annotated[int | None, Field(description="지급연도(2016~2027). 생략하면 work_date의 해, 그것도 없으면 오늘이 속하는 해로 보고 결과의 '적용 연도'·'주의'에 알림")] = None,
                                 work_date: Annotated[str | None, Field(description="근로 제공일(YYYY-MM-DD, 선택) — 일용 근로소득공제(1일 10만→15만원)는 2019.1.1. 이후 발생(근로 제공) 소득분부터라 지급연도와 다르면 이 날짜로 정함")] = None,
                                 work_days: Annotated[int, Field(strict=True, gt=0, description="한 사람에게 동일한 일급·공제 기준으로 한 번에 지급하는 근로일수. 매일 지급하면 호출마다 1일")] = 1) -> dict:
        """Daily worker withholding tax on daily wages (6%, 55% credit) (일용근로자 원천징수).
    일용근로자 원천징수세액((일급 − 근로소득공제) × 6% × (1 − 55%), 1천 원 미만 소액부징수). 언제: 일용근로자에게 일급을 지급할 때 원천징수할 세액을 계산한다.
입력: 일급(원) → daily_wage, 지급연도(2016~2027) → year(생략하면 근로 제공일의 해, 없으면 오늘이 속하는 해 — 결과에 표시), 근로 제공일(선택) → work_date, 한 번에 지급하는 근로일수(기본 1일) → work_days. 모든 날의 일급과 공제 기준이 같을 때 사용한다.
연도: 일용 근로소득공제 1일 10만원(2018.12.31.까지 근로 제공분), 15만원(2019.1.1. 이후 발생 소득분 — 법률 제16104호 부칙 일반적 적용례). 근로 제공일 기준이라 2018.12.에 일하고 2019년에 받으면 10만원 — work_date로 구분.
결과: 지급분 원천징수세액, 개인지방소득세 특별징수세액과 10원 미만을 버린 지방세 납부액. 일급 20만원을 7일분 한 번에 지급하면 지방세 납부액은 940원, 하루씩 지급하면 매회 130원이다(2019년 이후 근로 제공분). Withholding on daily workers' wages."""
        _wd = None
        if work_date and year is None:
            try:
                _wd = date.fromisoformat(str(work_date)[:10])
            except ValueError:
                return errors.input_error(f"work_date={work_date!r} — 근로 제공일 YYYY-MM-DD")
        year, _yn = _year_or_today(year, "year", "지급연도", hint=_wd, hint_name="근로 제공일")
        return _year_note(_daily_worker_withholding_calc(daily_wage, year, work_date, work_days), year, _yn, "적용 연도(지급연도)")

    @mcp.tool(annotations=CALC)
    @_guard
    def deemed_bonus_resettlement(gross_pay: Annotated[int, Field(description="귀속연도 당초 총급여(원)")], tax_base: Annotated[int, Field(description="당초 과세표준(원)")],
                                  bonus: Annotated[int, Field(description="소득처분 상여(원)")], year: YEAR_TO_2027,
                                  other_credits: Annotated[int, Field(description="근로소득세액공제 외 세액공제 합계(원). 0(기본)이면 표준세액공제 13만 원(소득세법 제59조의4제9항)을 적용해 결정세액을 구하고, 0보다 크면 이 금액만 빼며 표준세액공제는 따로 더하지 않음(특별세액공제와 택일 — 표준세액공제 대상자는 13만 원을 포함해 넣음)")] = 0,
                                  prev_decided: Annotated[int | None, Field(description="당초 결정세액(원) = 산출세액 − 근로소득세액공제 − 표준세액공제(13만 원) − 그 밖의 세액공제, 즉 wage_income_tax의 결정세액(참고)와 같은 기준(표준세액공제 반영 후). 모르면 생략 — 같은 방식으로 재계산")] = None) -> dict:
        """Deemed bonus year-end resettlement: additional withholding after income disposition (소득처분 상여 재정산).
    소득처분 상여 연말정산 재정산(추가 원천징수세액). 언제: 법인세 소득금액 변동으로 상여 처분이 발생했을 때 해당 근로자의 연말정산을 재정산해 추가 원천징수세액을 구한다.
입력: 귀속연도 당초 총급여(원) → gross_pay, 당초 과세표준(원) → tax_base, 소득처분 상여(원) → bonus, 귀속연도(2016~2027, 2027은 2026과 같은 표로 계산하고 대조 기록을 붙임) → year, 근로소득세액공제 외 세액공제 합계(원) → other_credits, 당초 결정세액(원, 모르면 생략) → prev_decided.
결정세액 = 산출세액 − 근로소득세액공제 − 표준세액공제 13만 원(other_credits=0일 때, 제59조의4제9항·제137조제3항 — wage_income_tax 결정세액(참고)와 같은 기준) − other_credits. 당초·재정산 모두 같은 식.
결과: 재정산총급여·재정산과세표준·재정산결정세액·당초결정세액·추가 원천징수세액·표준세액공제, 근거(법인세법 제67조, 소득세법 시행령 제192조, 소득세법 제137조). Year-end resettlement after a deemed bonus (income disposition) is added to wages."""
        return _ok(I.deemed_bonus_resettlement(gross_pay, tax_base, bonus, other_credits, prev_decided, year=_rate_year(year)),
                   "법인세법 제67조, 소득세법 시행령 제192조, 소득세법 제137조",
                   주의="총급여 연동 소득·세액공제(신용카드 공제 등)는 수기 보정 필요",
                   **({"대조": _wage_2027(resettle=True)} if year == _V27.YEAR_2027_START.year else {}))

    # ───────── 근로소득 총급여(본문·헬퍼는 tools_income.py) ─────────
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[_V27.same("소득세법", "제20조·제47조(근로소득공제)·제12조제3호(머목 외)"),
                         "소득세법 제12조제3호머목 — 1) 출산 급여 기간에 출산 전 임신기간 추가, 2) 6세 이하 자녀에 위탁아동 포함(법률 제22151호 부칙 제2조제2항: 2027.1.1. 이후 지급받는 분부터). 임신기간 지급분은 facts.during_pregnancy=true(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
                         "소득세법 시행령 제11조·제12조·제17조·제17조의2~제17조의4·제38조·제49조"" — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")"])
    def earned_income_gross_pay(year: YEAR_TO_2027,
                                items: Annotated[list, Field(description="근로소득 항목 [{kind, amount, facts}] — kind: 급여·상여·잉여금처분상여·인정상여·식사대·자가운전보조금·출산·보육수당·직무발명보상금·연장근로수당·사택제공이익·주택자금대여이익·단체보험료·학자금·실비변상여비·사회보험료_본인부담분_회사대납·사회보험료_사용자부담분. facts는 종류별 사실관계 dict(빠지면 필요한 입력을 돌려줌)")]) -> dict:
        """Employment earned income total salary: taxable vs non-taxable pay items and wage deduction (근로소득 총급여액).
    근로소득 항목별 과세·비과세를 판정하고 귀속연도를 확인해 총급여액·근로소득공제·근로소득금액을 계산한다(소득세법 제20조·제12조3호·제47조, 시행령 제11조·제12조·제17조·제17조의2~4·제38조·제49조).
    언제: 연말정산·종합소득세 신고에서 급여·상여·수당·복리후생 급여 자료로 총급여액과 근로소득금액을 구할 때.
    입력: 귀속연도(2016~2027) → year, 항목 목록 [{kind, amount, facts}] → items.
      kind와 facts(필요한 사실):
        · 급여·상여 — 다른 해 근로분이면 service_year
        · 잉여금처분상여 — resolution_date(결의일 연도 귀속) / 인정상여 — service_year
        · 식사대 — months, meal_provided / 자가운전보조금 — months, vehicle(본인소유|본인명의임차|기타), business_use, actual_travel_reimbursed
        · 출산·보육수당 — purpose(보육: months, child_age(과세기간 개시일 현재 만 나이, 6세 이하) / 출산: 2024~ within_2y_of_birth·payment_count(사용자별 지급 차수)·related_party, 그 전 months. 2027~ 지급분은 출산 전 임신기간에 받았으면 during_pregnancy=true. 2024년 지급분은 2021.1.1. 이후 출생 자녀면 child_born_on(출생일)으로 2년 요건을 대신함. 2025~ 요건 미충족 출산 급여는 전액 과세).
          보육 한도: 2016~2023 월 10만원(출산 포함), 2024~2025 월 20만원(근로자 1인당), 2026~ 자녀 1명당 월 20만원 —
          2026~는 child_ages(자녀별 개시일 나이 목록) 또는 child_count, 또는 자녀별 항목으로 나누고 facts.child(자녀 이름)를 다르게
        · 직무발명보상금 — retired(퇴직 후면 기타소득), 2024~ related_party
        · 연장근로수당 — eligible_occupation, 해당 시 prior_year_gross(필수)·monthly_regular_wage(광산·일용은 mine_or_daily).
          monthly_regular_wage가 없으면 같은 호출 항목으로 영 제17조제1항 월정액급여를 산정(연간 합계 ÷ months, 기본 12) —
          지급 형태가 이름만으로 정해지지 않는 항목(직무발명보상금·학자금·출산 급여 등)은 facts.regular_monthly(매월 정기 지급 여부)
        · 사택제공이익 — position / 주택자금대여이익 — sme(2024~ related_party, 2024년은 2024.2.28.까지 발생분 accrued_before_20240229 — 비과세)
        · 지급일: 식사대(2023.1.1. 이후 받는 분)·출산·보육수당(2024.1.1.·2026.1.1. 이후 지급분)·연장근로수당(2026 과세기간 지급분)은 부칙이 지급분 기준 —
          귀속연도와 다른 해에 지급했으면 facts.paid_date(YYYY-MM-DD)로 항목을 나눠 넣으면 지급일 한도 적용(넣지 않으면 귀속연도 한도, 경계 연도엔 주의)
        · 학자금 — beneficiary(본인|가족), 본인이면 requirements_met / 실비변상여비 — actual_cost
        · 단체보험료(연 한도) / 사회보험료_본인부담분_회사대납(과세) / 사회보험료_사용자부담분 — insurance
    결과: 항목별(과세액·비과세액·근거·사유)·제외 항목(다른 해·다른 소득)·총급여액·비과세 합계·근로소득공제·근로소득금액."""
        return _earned_income_gross_pay_impl(year, items)
