"""퇴직소득세와 임원 퇴직소득 한도를 계산한다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Literal

from pydantic import Field

from ..engine import verified2027 as _V27
from ..tools_income import (
    executive_retirement_limit_impl as _executive_retirement_limit_impl,
    retirement_income_tax_impl as _retirement_income_tax_impl,
)

from ._common import CALC, WON
from ._year_rules import _dates_2027, _same_text_2027, _year_note, _year_or_today


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    def retirement_income_tax(income: Annotated[int, Field(description="퇴직소득금액(퇴직급여, 비과세 제외, 원)")],
                              years_of_service: Annotated[int, Field(description="근속연수(1~60년)")],
                              retire_year: Annotated[int | None, Field(description="퇴직한 해(2016~2027). 2016~2019년 퇴직은 종전 규정 세액과 개정규정 세액을 퇴직연도별 비율로 더함(법률 제12852호 부칙 제25조). 근속연수공제표(2023 개정)·기본세율표가 이 해 기준. 생략하면 오늘이 속하는 해로 보고 결과의 '적용 연도'·'주의'에 알림 — 2022년 이전 퇴직은 근속연수공제표가 달라 꼭 넣는다", ge=2016, le=2027)] = None,
                              years_before_2013: Annotated[int, Field(description="2012.12.31. 이전 근속연수(년, 1년 미만은 1년으로 올림) — 2016~2019년 퇴직의 종전 규정 세액에서만 씀(법률 제11611호 부칙 제22조제2항). 2013.1.1. 이후 입사면 0", ge=0, le=60)] = 0) -> dict:
        """Retirement income tax on severance pay with service-year deduction (퇴직소득세).
    퇴직소득세(근속연수공제·환산급여 방식). 언제: 퇴직금(퇴직급여)을 지급할 때 퇴직소득세를 계산한다.
입력: 퇴직소득금액(퇴직급여, 비과세 제외, 원) → income, 근속연수(1~60년) → years_of_service, 퇴직한 해 → retire_year(생략하면 오늘이 속하는 해로 보고 결과에 표시), 2012.12.31. 이전 근속연수 → years_before_2013(2016~2019년 퇴직만).
계산: 2020~2027년 퇴직은 환산급여 방식(2027년 퇴직은 제22조·제48조·제55조가 그대로라 2026년 표로 계산하고 대조 기록을 붙임). 2016~2019년 퇴직은 종전 규정(40% 정률공제 + 근속연수공제, 5배 환산 — 2012.12.31. 이전 근속분은 연분연승) 세액과 개정규정 세액을 2016년 80:20, 2017년 60:40, 2018년 40:60, 2019년 20:80으로 더함(법률 제12852호 부칙 제25조).
연도: 근속연수공제는 2023.1.1. 이후 퇴직 개정표(100만·200만·250만·300만), 2022년까지는 구표(30만·50만·80만·120만). 기본세율은 퇴직한 해 표.
결과: 퇴직소득세(산출세액)와 계산 단계 — 근속연수공제·환산급여·환산급여공제·퇴직소득과세표준·환산산출세액, 산식, 근거(소득세법 제48조·제55조제2항). Retirement income tax (근속연수공제·환산급여 방식)."""
        retire_year, _yn = _year_or_today(retire_year, "retire_year", "퇴직한 해")
        return _year_note(_retirement_income_tax_impl(income, years_of_service, retire_year, years_before_2013), retire_year, _yn, "적용 연도(퇴직한 해)")

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("소득세법", "제20조제1항제4호·제22조·제48조·제55조"), _same_text_2027("소득세법 시행령", "제42조의2")])
    def executive_retirement_limit(
        retire_date: Annotated[str, Field(description="실제 퇴직일(2016~2026, YYYY-MM-DD)")],
        retirement_pay: Annotated[int, Field(description="과세대상 법인 퇴직급여·퇴직위로금 합계(비과세·공적연금 제외, 원)")],
        public_pension_lump_sum: WON = 0,
        nontaxable_retirement: WON = 0,
        hire_date: Annotated[str | None, Field(description="근속 기산일(YYYY-MM-DD). 생략 시 세 구간 근무월수를 입력")] = None,
        months_before_2012: Annotated[int | None, Field(description="2011년 말까지 근무월수(1개월 미만 올림)")] = None,
        months_2012_2019: Annotated[int | None, Field(description="2012년부터 2019년 말 또는 그 이전 퇴직일까지 근무월수(올림)")] = None,
        months_2020_on: Annotated[int | None, Field(description="2020년부터 퇴직일까지 근무월수(올림)")] = None,
        avg_pay_2019: Annotated[int | None, Field(description="2019년 말 또는 그 이전 퇴직일 소급 연평균환산 총급여(원)")] = None,
        pay_3y_to_2019: Annotated[int | None, Field(description="같은 소급 기간의 실제 총급여 합계(원)")] = None,
        avg_pay_final: Annotated[int | None, Field(description="2020년 이후 퇴직일 소급 연평균환산 총급여(원)")] = None,
        pay_3y_to_retire: Annotated[int | None, Field(description="같은 소급 기간의 실제 총급여 합계(원)")] = None,
        bylaw_amount_2011: Annotated[int | None, Field(description="2011년 말에 유효한 정관·위임 규정에 따른 퇴직 가정액(원)")] = None,
        method_2011: Annotated[Literal["최적", "안분", "규정"], Field(description="2011년 말 퇴직 가정액 선택 방식. 최적은 안분액과 규정액 중 큰 금액")] = "최적",
        include_tax: Annotated[bool, Field(description="최종 퇴직소득금액의 산출세액까지 계산할지 여부")] = False,
        service_years_for_tax: Annotated[int | None, Field(description="연계 퇴직소득세 근속연수(1~60년). 기본값은 전체 근무월수에서 올림")] = None,
    ) -> dict:
        """Executive retirement income limit and excess treated as wages (임원 퇴직소득 한도).
    임원 퇴직급여 중 퇴직소득으로 인정되는 금액과 근로소득으로 전환되는 초과액을 계산합니다.
    언제: 퇴직일 기준으로 종전 3배수 또는 2012~2019년 3배수와 2020년 이후 2배수를 적용할 때.
    입력: retire_date, retirement_pay, hire_date 또는 months_before_2012·months_2012_2019·months_2020_on.
    급여: avg_pay_2019 또는 pay_3y_to_2019, avg_pay_final 또는 pay_3y_to_retire. 소급 3년과 해당 기간 중 짧은 기간의 과세 총급여를 넣습니다.
    기타: public_pension_lump_sum은 과세대상 공적연금 일시금, nontaxable_retirement는 참고용 비과세 금액입니다.
    2011년 가정액: bylaw_amount_2011과 method_2011(최적·안분·규정)을 선택합니다. 최적은 두 방식 중 큰 금액을 적용합니다.
    결과: 한도·근로소득 전환액·최종 퇴직소득금액. include_tax=True이면 service_years_for_tax 기준 퇴직소득 산출세액도 계산합니다.
    """
        return _executive_retirement_limit_impl(retire_date, retirement_pay, public_pension_lump_sum, nontaxable_retirement, hire_date, months_before_2012, months_2012_2019, months_2020_on, avg_pay_2019, pay_3y_to_2019, avg_pay_final, pay_3y_to_retire, bylaw_amount_2011, method_2011, include_tax, service_years_for_tax)
