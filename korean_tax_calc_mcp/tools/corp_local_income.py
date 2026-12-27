"""법인지방소득세(사업장 안분 포함)와 주민세 사업소분·종업원분의 MCP 입력."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from ..engine import errors
from ..engine import calc_corp_local_income as _c
from . import Tool
from ._common import CalendarDate, Won, _READ_ONLY


class Site(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(description="사업장이 있는 지방자치단체(시·군·구) 이름")]
    employees: Annotated[float, Field(ge=0, description="사업연도 종료일 현재 그 지방자치단체 안 사업장의 종업원 수")] = 0
    floor_area: Annotated[float, Field(ge=0, description="사업연도 종료일 현재 사업장으로 직접 쓰는 건축물 연면적(㎡)")] = 0


def corporate_local_income_tax(
    tax_base: Annotated[Won, Field(description="법인세 과세표준(원) — 법인세법 제13조에 따라 계산한 금액")],
    fiscal_start: Annotated[CalendarDate, Field(description="사업연도 개시일(YYYY-MM-DD) — 세율표를 고르는 기준. 2023-01-01~2027-12-31")],
    fiscal_end: Annotated[CalendarDate, Field(description="사업연도 종료일(YYYY-MM-DD) — 신고기한의 기준")],
    months: Annotated[StrictInt | None, Field(ge=1, le=12, description="사업연도 월수(선택) — 빼면 사업연도 기간으로 계산(역에 따라 계산, 1월 미만의 일수는 1월). 넣은 값이 기간과 다르면 오류")] = None,
    small_sincere: Annotated[StrictBool, Field(description="법인세법 제60조의2제1항제1호에 해당하는 내국법인(성실신고확인 대상 소규모 법인)의 세율표를 쓸지 — 요건은 조문 MCP에서 확인")] = False,
    foreign_tax: Annotated[Won, Field(description="법인세법 제57조 외국납부세액공제를 받는 해당 사업연도 외국법인세액(원) — 과세표준에서 차감. 이월분·손금산입분·간접투자회사등 공제액은 이 도구가 계산하지 않음")] = 0,
    credits: Annotated[Won, Field(description="지방세 법령에 따른 공제·감면세액(원)")] = 0,
    withheld: Annotated[Won, Field(description="특별징수된 법인지방소득세(원)")] = 0,
    sincere_filing: Annotated[StrictBool, Field(description="성실신고확인서를 제출하는지(신고기한 5개월)")] = False,
    sites: Annotated[list[Site] | None, Field(description="둘 이상의 지방자치단체에 사업장이 있으면 [{name, employees, floor_area}] — 안분율과 사업장별 세액. 같은 특별시·광역시 안의 구는 한 곳으로 합쳐 넣음")] = None,
    occasional: Annotated[Won, Field(description="해당 사업연도의 수시부과세액(원, 지방세법 제103조의26)")] = 0,
    preliminary: Annotated[Won, Field(description="해당 사업연도의 예정신고납부세액(원, 지방세법 제103조의32제5항)")] = 0,
    no_withheld_credit: Annotated[StrictBool, Field(description="조세특례제한법 제104조의10제1항제1호의 과세표준 계산 특례를 적용받아 특별징수세액을 공제하지 않는 경우인지 — 요건은 조문 MCP에서 확인")] = False,
) -> dict:
    """Korean corporate local income tax on a fiscal year's income, with apportionment among municipalities and the filing due date (법인지방소득세).
    언제: 법인세 과세표준이 정해진 뒤 법인지방소득세 산출세액, 여러 시·군·구 사업장별 안분, 신고·납부기한이 필요할 때.
    입력: 법인세 과세표준 → tax_base, 사업연도 → fiscal_start·fiscal_end, 사업장별 종업원 수·건축물 연면적 → sites([{name, employees, floor_area}]).
    결과: 과세표준, 산출세액(구간별 계산식), 납부할 세액, 사업장별 안분율·세액, 신고·납부기한(사업연도 종료월 말일부터 4개월, 휴일이면 다음 날), 분할납부.
    예: 2026.1.1. 개시, 과세표준 5억원 → 2억 × 1% + 3억 × 2% = 800만원. 2025.1.1. 개시분은 0.9%·1.9%로 750만원. 종업원 60:40·연면적 1000:3000 → 안분율 42.5%:57.5%.
    세율표는 사업연도 개시일로 고른다(2023·2025·2026년 개시분). 내국법인의 각 사업연도 소득만 — 연결·청산·외국법인·동업기업은 다루지 않는다. 조례 세율·토지등 양도소득·감면은 반영하지 않는다. 법인세는 corporate_tax, 가산세는 local_tax_penalty."""
    try:
        return _c.corporate_local_income_tax(tax_base, fiscal_start, fiscal_end, months, small_sincere, foreign_tax, credits, withheld, sincere_filing,
                                             [{"이름": s.name, "종업원수": s.employees, "연면적": s.floor_area} for s in sites] if sites else None, occasional, preliminary, no_withheld_credit)
    except ValueError as exc:
        return errors.error(str(exc), kind=errors.exception_kind(exc))


def resident_tax_business(
    kind: Annotated[Literal["사업소분", "종업원분"], Field(description="사업소분(매년 7.1. 기준, 8월 신고) 또는 종업원분(매월 급여총액, 다음 달 10일 신고)")],
    year: Annotated[StrictInt | None, Field(description="사업소분: 과세연도(2021~2027)")] = None,
    owner: Annotated[Literal["개인", "법인"] | None, Field(description="사업소분: 사업주 구분")] = None,
    area: Annotated[float | None, Field(ge=0, description="사업소분: 사업소 연면적(㎡)")] = None,
    capital: Annotated[Won | None, Field(description="사업소분(법인): 자본금액 또는 출자금액(원) — 법인은 꼭 넣음. 자본금·출자금이 없는 그 밖의 법인은 0")] = None,
    polluter: Annotated[StrictBool, Field(description="사업소분: 대통령령으로 정하는 오염물질 배출 사업소인지(㎡당 500원)")] = False,
    big_city: Annotated[StrictBool, Field(description="사업소분: 인구 50만 이상 시인지(지방교육세 25%)")] = False,
    pay_month: Annotated[str | None, Field(description="종업원분: 급여를 지급한 달 YYYY-MM(2025-01~2027-12)")] = None,
    payroll: Annotated[Won | None, Field(description="종업원분: 그 달 종업원 급여총액(원)")] = None,
    avg_monthly_payroll: Annotated[Won | None, Field(description="종업원분: 그 달을 포함한 최근 12개월 급여총액의 월평균(원) — 면세점 판정")] = None,
    deduction: Annotated[Won, Field(description="종업원분: 중소기업 고용지원 공제액을 직접 넣을 때(원, 지방세법 제84조의5제2항 등) — employees도 필요, prior_avg_employees와 함께 쓰지 않음")] = 0,
    employees: Annotated[StrictInt | None, Field(description="종업원분: 해당 월의 종업원 수(중소기업 고용지원 공제를 볼 때) — 50명을 초과하는 달만 공제")] = None,
    prior_avg_employees: Annotated[float | None, Field(description="종업원분: 직전 연도의 월평균 종업원 수 — 넣으면 제84조의5제1항 공제액을 계산(50명 이하면 50명으로 간주). 중소기업 여부는 조문 MCP에서 확인")] = None,
) -> dict:
    """Korean resident tax for businesses: the annual business-site levy and the monthly payroll levy (주민세 사업소분·종업원분).
    언제: 사업소를 둔 사업주가 매년 8월 내는 주민세 사업소분, 매월 급여에 대해 내는 종업원분의 세액과 기한이 필요할 때.
    입력: 사업소분 → kind='사업소분', year, owner, area, (법인) capital. 종업원분 → kind='종업원분', pay_month, payroll, avg_monthly_payroll.
    결과: 사업소분은 기본세율분·연면적분·지방교육세·합계와 납기(8.1.~8.31.). 종업원분은 면세점 판정, 세액(0.5%), 신고·납부기한(다음 달 10일, 휴일이면 다음 날).
    예: 법인 자본금 40억원, 1,000㎡ → 기본 10만원 + 1,000 × 250원 = 35만원, 지방교육세 1만원. 급여총액 3억원(월평균 2.5억원) → 150만원.
    표준세율만 계산한다. 납세의무자·급여·종업원 범위와 감면은 조문 MCP(korean-tax-mcp)에서 확인. 가산세는 local_tax_penalty."""
    try:
        if kind == "사업소분":
            if year is None or owner is None or area is None:
                return errors.error("사업소분은 year, owner, area가 필요")
            return _c.resident_tax_site(year, owner, area, capital, polluter, big_city)
        if pay_month is None or payroll is None or avg_monthly_payroll is None:
            return errors.error("종업원분은 pay_month, payroll, avg_monthly_payroll이 필요")
        return _c.resident_tax_employee(pay_month, payroll, avg_monthly_payroll, deduction, employees, prior_avg_employees)
    except ValueError as exc:
        return errors.error(str(exc), kind=errors.exception_kind(exc))


TOOLS = (
    Tool(
        fn=corporate_local_income_tax, group="local_tax",
        ko="법인지방소득세 — 사업연도 개시일별 세율표, 산출세액, 사업장(시·군·구)별 안분, 신고·납부기한",
        en="Corporate local income tax by fiscal-year rate table, apportionment among municipalities and due date",
        sample={"tax_base": 500_000_000, "fiscal_start": "2026-01-01", "fiscal_end": "2026-12-31"},
        options=_READ_ONLY,
    ),
    Tool(
        fn=resident_tax_business, group="local_tax",
        ko="주민세 사업소분(기본세율·연면적분·지방교육세)과 종업원분(면세점·0.5%), 신고·납부기한",
        en="Resident tax for businesses: annual site levy and monthly payroll levy with due dates",
        sample={"kind": "사업소분", "year": 2026, "owner": "법인", "area": 1000, "capital": 4_000_000_000},
        options=_READ_ONLY,
    ),
)
