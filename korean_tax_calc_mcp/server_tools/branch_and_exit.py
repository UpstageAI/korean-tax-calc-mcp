"""외국법인 지점세와 국외전출세를 계산한다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Literal

from pydantic import Field

from ..engine import calc_branch_exit as BX

from ._common import CALC, _ok
from ._year_rules import YEAR_TO_2027, _open_2027


def register(mcp, _guard):
    # ── 외국법인 지점세·국외전출세(0.52 후보, 2026-11-14) ─────────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027("제96조(지점세)·제98조제1항제2호(100분의 20)", "제134조")
    def branch_profits_tax(
        year: YEAR_TO_2027,
        pe_income: Annotated[int, Field(description="국내사업장의 각 사업연도 소득금액(원). 결손이면 음수")],
        corporate_tax: Annotated[int, Field(description="법인세법 제95조에 따른 법인세(산출세액, 원)", ge=0)],
        treaty_allows_branch_tax: Annotated[bool, Field(description="거주지국과의 조세조약이 지점세(이윤 추가 과세)를 허용하면 true. 허용하지 않으면 지점세 없음")],
        credits_reductions: Annotated[int, Field(description="제96조제2항제1호가목 — 외국납부세액공제·재해손실세액공제와 다른 법률에 따른 감면세액·세액공제액(원)", ge=0)] = 0,
        penalties_additional: Annotated[int, Field(description="제96조제2항제1호나목 — 가산세와 법인세법·조세특례제한법에 따른 추가 납부세액(원)", ge=0)] = 0,
        local_income_tax: Annotated[int, Field(description="법인지방소득세(원)", ge=0)] = 0,
        thin_cap_disallowed: Annotated[int, Field(description="국제조세조정에 관한 법률(2020년까지 제14조, 2021년부터 제22조)에 따라 손금에 산입되지 않은 금액(원)", ge=0)] = 0,
        capital_begin: Annotated[int, Field(description="사업연도 개시일 현재 자본금상당액(원) — 재무상태표 자산 합계 − 부채(충당금 포함, 미지급법인세 제외)")] = 0,
        capital_end: Annotated[int, Field(description="사업연도 종료일 현재 자본금상당액(원)")] = 0,
        untaxed_retained_prior: Annotated[int, Field(description="직전 사업연도 종료일 현재 미과세누적유보소득(원, 음수 가능) — 시행령 제134조제3항")] = 0,
        treaty_branch_rate: Annotated[float | None, Field(description="조세조약에서 정한 지점세 세율(소수, 예 0.05). 생략하면 법인세법 제98조 인용 세율 100분의 20")] = None,
        residence_country_taxes_korean_branches: Annotated[bool, Field(description="거주지국이 그 나라에 있는 우리나라 법인의 국외사업장에 추가 과세하면 true(기본). false면 제96조제1항 단서로 지점세 없음")] = True,
        treaty_basis: Annotated[Literal["소득금액", "송금액"], Field(description="조약의 과세 기준 — 소득금액(기본) 또는 이윤 송금액")] = "소득금액",
        remitted_profit: Annotated[int | None, Field(description="송금액 기준일 때 각 사업연도에 실제로 송금된 이윤(원)")] = None,
        prior_year_taxable: Annotated[int | None, Field(description="송금액 기준일 때 직전 사업연도 과세대상소득금액(원)")] = None,
        pe_closed: Annotated[bool, Field(description="국내사업장을 가지지 않게 된 의제사업연도면 true — 종료일 자본금상당액을 0으로 봄")] = False,
    ) -> dict:
        """Branch profits tax on a foreign corporation's Korean permanent establishment (지점세, 법인세법 제96조).
    언제: 조약이 허용한 국내사업장에 대해 외국법인의 지점세를 계산할 때.
    입력: 2016~2027년 사업연도. 조약의 과세 기준(소득금액·송금액), 제한세율, 거주지국 상호과세 여부를 확인해 입력한다."""
        r = BX.branch_profits_tax(year, pe_income, corporate_tax, credits_reductions, penalties_additional, local_income_tax, thin_cap_disallowed,
                                     capital_begin, capital_end, untaxed_retained_prior, treaty_allows_branch_tax, treaty_branch_rate,
                                  residence_country_taxes_korean_branches, treaty_basis, remitted_profit, prior_year_taxable, pe_closed)
        return _ok(r.pop("결과"), r.pop("근거"), **r)

    @mcp.tool(annotations=CALC)
    @_guard
    def emigration_exit_tax(
        departure_date: Annotated[str, Field(description="출국일 YYYY-MM-DD(2018-01-01~2027-12-31). 2018년 전 출국은 과세 없음, 2027.1.1. 이후 출국분은 법률 제21221호 개정규정(국외주식등 포함)으로 계산")],
        residence_years_in_10: Annotated[float, Field(description="출국일 10년 전부터 출국일까지 국내에 주소·거소를 둔 기간 합계(년) — 5년 이상이어야 과세", ge=0, le=10)],
        major_shareholder: Annotated[bool, Field(description="출국일이 속하는 연도의 직전 연도 종료일 현재 대주주(소득세법 시행령 제167조의8제1항)이면 true")],
        holdings: Annotated[list, Field(description="출국 당시 소유한 주식등 [{name?, market_value(출국일 시가, 원), acquisition_cost(필요경비 제97조, 원), sme?(중소기업 주식등이면 true — 2019년 출국분·2027년 이후 국외주식등 세율 구분), foreign?(소득세법 제94조제1항제3호다목 국외주식등이면 true — 2027.1.1. 이후 출국분만 대상)}]")],
        holdings_reported: Annotated[bool, Field(description="출국일 전날까지 국내주식등 보유현황을 빠짐없이 신고했으면 true(기본)")] = True,
        unreported_face_value: Annotated[int, Field(description="보유현황 미신고·누락분의 액면금액 또는 출자가액(원) — 2019년 이후 출국분 100분의 2 가산", ge=0)] = 0,
        manager_reported: Annotated[bool, Field(description="납세관리인을 출국일 전날까지 신고했으면 true — 2019년 이후 출국분 신고기한 안내")] = False,
        foreign_worker_exempt: Annotated[bool, Field(description="2027.1.1. 이후 출국분: 국외주식등이 시행령 제178조의8제2항제2호·제3호(외국인근로자와 그 배우자·20세 이하 직계비속 소유분)에 해당하면 true — 국외주식등을 대상에서 뺌")] = False,
        refund_reason: Annotated[Literal["재입국", "증여", "상속"] | None, Field(description="대상 주식 전부의 사유. 양도 없이 재입국하여 거주자가 됨, 거주자에게 증여, 상속인이 상속받음")] = None,
        refund_event_date: Annotated[str | None, Field(description="재입국해 거주자가 된 날·증여일·상속일 YYYY-MM-DD. refund_reason과 함께 입력")] = None,
        deferred: Annotated[bool, Field(description="환급 사유 발생 때 아직 납부유예 중이면 true(취소액 계산)")] = False,
        refund_tax_amount: Annotated[int | None, Field(ge=0, description="가산액을 포함한 실제 납부액 또는 유예 중인 세액. 생략하면 입력 종목 전체에 대해 감면·공제 없이 전액 납부·유예한 것으로 계산")] = None,
    ) -> dict:
        """Departure tax (exit tax) on a Korean resident major shareholder's domestic shares (국외전출세, 소득세법 제118조의9~제118조의18).
국외전출세 — 출국일 시가로 양도한 것으로 보아 양도소득금액 − 연 250만원 = 과세표준, 세율은 출국일로 고른다.
언제: 대주주인 거주자가 해외로 이주하면서 보유한 국내주식에 내는 양도소득세와 신고기한·납부유예·실제 양도 후 공제를 확인할 때.
입력: departure_date(출국일), residence_years_in_10(10년 중 국내 주소·거소 기간), major_shareholder(직전 연도 말 대주주 여부),
  holdings(종목별 출국일 시가·필요경비·중소기업 여부·국외주식등 여부), holdings_reported·unreported_face_value(보유현황 미신고 가산), manager_reported(납세관리인 신고), foreign_worker_exempt(외국인근로자 국외주식등 제외).
결과: 납세의무 여부, 양도소득금액·과세표준·산출세액·미신고 가산, 세율 구간, 신고·납부기한, 조정공제·외국납부세액공제·비거주자 세액공제 안내, 납부유예 요건·이자상당액, 재전입 환급, 한계.
  세율: 2018년 출국분 20%, 2019년 이후 출국분 3억원 이하 20%·초과 25%(2019년 출국분 중소기업 주식등은 20%, 2018.12.31. 법률 제16104호 부칙 제1조 단서).
  2027.1.1. 이후 출국분(법률 제21221호 부칙 제8조): 국외주식등(양도가액 합계 5억원 초과분만 대상)은 중소기업 10%·그 밖 20%, 대주주 판정에서는 국외주식등을 뺀다.
  세율이 다른 주식등이 섞이면 양도차손은 양도소득금액 비율로 나눠 공제하고, 연 250만원 공제 순서에 따른 세액 범위를 함께 보여 준다.
  대주주 기준·출국일 시가는 입력값이다. 과세표준 1원 미만·세액 원 미만을 버리고, 납부할 때 10원 미만 끝수를 버린다(국고금 관리법 제47조)."""
        r = BX.emigration_exit_tax(departure_date, residence_years_in_10, major_shareholder, holdings, holdings_reported, unreported_face_value, manager_reported,
                                   foreign_worker_exempt, refund_reason, refund_event_date, deferred, refund_tax_amount)
        return _ok(r.pop("결과"), r.pop("근거"), **r)

    @mcp.tool(annotations=CALC)
    @_guard
    def emigration_exit_tax_after_sale(
        departure_date: Annotated[str, Field(description="출국일 YYYY-MM-DD(2018-01-01~2027-12-31). 2018년 출국분의 경정청구는 2019.1.1. 이후 실제 양도분부터")],
        residence_years_in_10: Annotated[float, Field(description="출국일 10년 전부터 출국일까지 국내에 주소·거소를 둔 기간 합계(년) — emigration_exit_tax와 같은 값", ge=0, le=10)],
        major_shareholder: Annotated[bool, Field(description="출국일이 속하는 연도의 직전 연도 종료일 현재 대주주이면 true — emigration_exit_tax와 같은 값")],
        holdings: Annotated[list, Field(description="emigration_exit_tax의 holdings에 실제 양도한 종목만 더 넣음: [{name?, market_value, acquisition_cost, sme?, foreign?, "
                                                    "sale_price?(출국 뒤 실제 양도가액, 원), sale_date?(실제 양도일 YYYY-MM-DD), foreign_tax?(그 양도로 외국에 낸 세액, 원), "
                                                    "nonresident_withholding?(그 양도가 비거주자 국내원천소득으로 원천징수된 세액, 원 — 넣으면 외국납부세액공제 대신)}]")],
        holdings_reported: Annotated[bool, Field(description="출국일 전날까지 보유현황을 빠짐없이 신고했으면 true(기본)")] = True,
        unreported_face_value: Annotated[int, Field(description="보유현황 미신고·누락분의 액면금액 또는 출자가액(원)", ge=0)] = 0,
        manager_reported: Annotated[bool, Field(description="납세관리인을 출국일 전날까지 신고했으면 true")] = False,
        foreign_worker_exempt: Annotated[bool, Field(description="2027.1.1. 이후 출국분 국외주식등이 외국인근로자 등 소유분이면 true")] = False,
        deferred: Annotated[bool, Field(description="출국 때 납부유예(제118조의16)를 받았으면 true — 실제 양도 때 납부기한·이자상당액을 계산. false면 이미 낸 세액의 경정청구 기한")] = False,
        deferral_applied_on: Annotated[str | None, Field(description="납부유예 신청일 YYYY-MM-DD(deferred=true일 때) — 이자율은 이날 현재 국세기본법 시행령 제43조의3제2항 이율")] = None,
        paid_on: Annotated[str | None, Field(description="유예세액을 낸 날 YYYY-MM-DD(deferred=true일 때)")] = None,
    ) -> dict:
        """Exit tax adjustments after the actual sale of shares (국외전출세 출국 뒤 실제 양도 — 조정공제·외국납부세액공제·비거주자 세액공제·납부유예 이자상당액).
    언제: 국외전출세를 낸(또는 납부유예한) 뒤 그 주식을 실제로 팔았을 때 돌려받거나 줄어드는 세액과 경정청구 기한, 유예세액의 이자상당액을 구할 때.
    입력: emigration_exit_tax와 같은 입력에 종목별 실제 양도가액·양도일·외국 납부세액(또는 비거주자 원천징수세액), 납부유예면 신청일·납부일.
    결과: 조정공제(제118조의12)·외국납부세액공제(제118조의13)·비거주자 세액공제(제118조의14)와 공제 뒤 세액. 조정공제 세율이 20%·25% 중 하나로 갈리지 않으면 두 결과. 요건 판정은 하지 않는다."""
        r = BX.emigration_exit_tax_after_sale(departure_date, residence_years_in_10, major_shareholder, holdings, holdings_reported, unreported_face_value,
                                              manager_reported, foreign_worker_exempt, deferred, deferral_applied_on, paid_on)
        return _ok(r.pop("결과"), r.pop("근거"), **r)
