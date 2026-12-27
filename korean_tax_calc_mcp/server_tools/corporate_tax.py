"""법인세 산출세액과 외국납부세액공제를 계산한다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from ..engine.rate_table import select_rate
from ..engine import calc_cit as C, verified2027 as _V27, inputs as _chk

from ._common import CALC, WON, _ok
from ._year_rules import YEAR_TO_2027, _cit_2027, _open_2027


class AccountingCorrection(BaseModel):
    overpaid_tax: Annotated[int, Field(ge=0, description="제58조의3 대상 과다납부세액 원금(원)")]
    available_tax: Annotated[list[WON], Field(min_length=1, description="경정 사업연도부터 연속된 공제 가능 법인세액(원). 선순위 공제·감면 적용 후 법인세액, 여력이 없으면 0")]
    prior_amended_tax: Annotated[int, Field(ge=0, description="같은 회계처리 관련 경정 사업연도 전 수정신고 납부세액 합계(원)")] = 0


_FTC_2027 = [
    _V27.same("법인세법", "제15조제2항(간접외국납부세액 익금산입)·제55조(세율)·제57조(외국납부세액공제 — 제1항 산식 표의 줄바꿈만 다름)"),
    "법인세법 제18조의4제5항 신설 — 완전자회사와 그 완전손자회사 간 사업구조 변경으로 손자회사 주식 전부를 현물배당받은 금액은 100분의 100 익금불산입"
    "(법률 제22148호, 부칙 제4조: 2027.1.1. 이후 외국자회사로부터 받는 수입배당금액부터). 요건은 판단하지 않음 — 해당하면 그 배당을 participation_exempt=true로 넣음"
    "(제57조제7항: 제18조의4 적용대상 수입배당금액은 외국납부세액공제 대상 아님)",
    "법인세법 시행령 제94조 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
]


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    def corporate_tax(base: Annotated[int | None, Field(ge=0, description="과세표준(원). 경정 공제만 계산하면 null")], year: YEAR_TO_2027,
                      months: Annotated[int, Field(description="사업연도 월수(1년 미만이면 1~11)")] = 12,
                      small_rental_corp: Annotated[bool, Field(description="법인세법 제60조의2제1항제1호 법인(부동산임대업이 주된 사업인 소규모 법인 등 성실신고확인대상)이면 true — 2025 사업연도부터 200억 이하 구간 세율이 19%(2026년 20%)")] = False,
                      accounting_correction: Annotated[AccountingCorrection | None, Field(description="사실과 다른 회계처리 경정 공제(선택): overpaid_tax, available_tax, prior_amended_tax(선택). year는 경정일이 속하는 사업연도")] = None) -> dict:
        """Corporate tax calculated tax amount (corporate income tax) from tax base and rate table, prorated for short years (법인세 산출세액).
    법인세 산출세액(사업연도 과세표준 × 세율표, 1년 미만 사업연도 월할 환산). 언제: 법인세 신고·세무조정에서 과세표준이 정해졌을 때 산출세액을 구한다.
입력: 과세표준(과세표준, 원) → base, 사업연도(2016~2027) → year, 월수(1~12) → months, 성실신고확인대상 소규모 법인(제60조의2제1항제1호) 여부 → small_rental_corp.
결과: 산출세액·과세표준·사업연도·월수와 근거(법인세법 제55조제1항·제2항). 세율표는 사업연도별(2016~2017, 2018~2022, 2023~2025, 2026~2027)로 다르고,
  2027 사업연도는 제55조가 2026.12.22. 개정(법률 제22148호)에서 바뀌지 않아 2026 세율표로 계산하고 대조 기록을 붙인다(경정 공제는 2026 경정 사업연도까지).
  소규모 법인 세율(제55조제1항제2호)은 2025.1.1. 이후 개시 사업연도부터 적용.
  사실과 다른 회계처리 경정 공제만 계산하려면 base=null, year=경정일이 속한 사업연도,
  accounting_correction={overpaid_tax, available_tax, prior_amended_tax?}를 입력한다. 법인세법 제58조의3 요건을 충족한 원금 한 건에 대해
  수정신고 우선공제와 연도별 공제액·이월잔액을 계산한다. 산출세액과 함께 보려면 base에 과세표준을 넣는다."""
        credit = None
        credit_basis = ""
        if accounting_correction is not None:
            correction = AccountingCorrection.model_validate(accounting_correction)
            credit = C.accounting_correction_credit(year, **correction.model_dump())
            credit_basis = f"법인세법 제58조의3①·②, 제59조①4호 ({year}년 경정 사업연도)"
        if base is None:
            if credit is None:
                raise ValueError("과세표준 또는 사실과 다른 회계처리 경정 공제 입력 필요")
            return _ok(credit, credit_basis)

        _chk.int_range("months", months, 1, 12, "사업연도 월수 ")
        extra = {}
        linked = select_rate("cit.linked_tax_year", year)
        table_year = linked.value if linked else year
        if linked:
            # 제55조·제60조의2는 2027.1.1. 시행본이 2026 시행본과 같다 — 2026 세율표로 계산(법인세 연도표 자체는 늘리지 않음)
            extra["대조"] = _cit_2027("제55조(세율)" + ("·제60조의2제1항제1호" if small_rental_corp else ""),
                                    "제97조의4(성실신고확인대상 소규모 법인)" if small_rental_corp else None)
        결과 = {"산출세액": C.corp_tax(base, table_year, months, small_rental=small_rental_corp), "과세표준": base, "사업연도": year, "월수": months}
        소규모세율 = "세율_소규모" in C.YEAR[table_year]
        citation = ("법인세법 제55조①2호(성실신고확인대상 소규모 법인 세율)·제55조②(1년 미만)·제60조의2①1호"
                    if small_rental_corp and 소규모세율 else "법인세법 제55조(세율)·제55조②(1년 미만)")
        if credit is not None:
            결과["사실과다른회계처리_경정공제"] = credit
            citation += f" / {credit_basis}"
        if not small_rental_corp:
            return _ok(결과, citation, **extra)
        결과["소규모법인_세율"] = 소규모세율
        주의 = (["법인세법 제55조①2호 세율(200억원 이하 19%, 2026년부터 20%) 적용 — 제60조의2①1호 요건(부동산임대업 주된 사업 등, 시행령 제97조의4②)은 호출자 판정"] if 소규모세율
                else ["성실신고확인대상 소규모 법인의 별도 세율(제55조①2호)은 2025.1.1. 이후 개시 사업연도부터 — 이 사업연도는 일반 세율로 계산"])
        return _ok(결과, citation, 주의=주의, **extra)

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=_FTC_2027)
    def foreign_tax_credit(
        year: YEAR_TO_2027,
        base: Annotated[int, Field(description="각 사업연도 소득에 대한 과세표준(원). Gross-up 반영 여부는 base_includes_grossup으로 지정", ge=0)],
        base_includes_grossup: Annotated[bool, Field(description="base에 간접외국납부세액 익금산입(Gross-up)이 이미 들어 있으면 true, 아니면 false(도구가 더함)")],
        method: Annotated[Literal["세액공제", "손금산입"], Field(description="외국납부세액 처리 방법. 손금산입은 2020 사업연도까지만(2021~ 삭제)")],
        countries: Annotated[list, Field(description="국가별 [{country, foreign_income, direct_tax, deemed_tax?, related_costs?, reduction_excluded?, subsidiaries?}] — "
                                                     "foreign_income: 국외원천소득(Gross-up 전, 수입배당금은 원천징수 전 금액 포함), direct_tax: 직접외국납부세액(자회사 배당 원천징수세 제외), "
                                                     "deemed_tax: 간주외국납부세액, related_costs: 국외원천소득대응비용, reduction_excluded: 감면·면제 대상 국외원천소득×감면비율, "
                                                     "subsidiaries: [{name, dividend, withholding_tax?, received_on, ownership, holding_months, resource_dev, sub_income, sub_tax, participation_exempt?}]")],
        months: Annotated[int, Field(description="사업연도 월수(1~12)", ge=1, le=12)] = 12,
    ) -> dict:
        """Corporate foreign tax credit: direct, deemed and indirect credit, per-country limit, carryforward (외국납부세액공제).
    법인세 외국납부세액공제(직접·간주·간접, 국가별 한도, 한도초과 이월). 언제: 국외원천소득에 외국 법인세를 낸 내국법인의 공제액·Gross-up·이월액을 구할 때.
입력:
  year — 사업연도(2016~2027). 이월기간·손금산입방법 허용 여부가 연도별.
  base — 과세표준(원). base_includes_grossup — base에 Gross-up 포함 여부.
  method — '세액공제'|'손금산입'(2020년까지).
  countries — 국가별 foreign_income(Gross-up 전 국외원천소득), direct_tax, deemed_tax, related_costs(대응비용), reduction_excluded,
    subsidiaries(외국자회사 배당: dividend 원천징수 전, withholding_tax, received_on, ownership 소수, holding_months 배당기준일 현재, resource_dev, sub_income·sub_tax 자회사 소득금액·법인세액, participation_exempt 2023~ 제18조의4 적용 여부).
  months — 사업연도 월수.
결과: 간접외국납부세액, Gross-up 익금산입액, 국가별 국외원천소득·공제한도·공제액·한도초과 이월액·이월배제액, 산출세액, 공제액 합계, 이월공제기간, 산식, 근거.
  지분율 요건은 배당 받은 날 기준(2022년까지 25%, 2023~ 10%, 해외자원 5%). 손자회사·이월액 공제·이월결손금 안분(영 §94제6항)은 반영 안 함 — 국외원천소득에 미리 반영."""
        r = C.foreign_tax_credit(year, base, base_includes_grossup, method, countries, months)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 연도별_근거=r.get("연도별_근거", {}))
