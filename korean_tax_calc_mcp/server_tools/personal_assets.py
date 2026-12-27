"""자산 양도와 상속·증여, 연금계좌 인출 시 과세를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..engine import (
    calc_deadline as DL,
    calc_gold_gaps6 as GG,
    calc_inhgift as IG,
    tax_accrual as _ACC,
    verified2027 as _V27,
    inputs as _chk,
)
from ..engine.calc_business_recapture import business_recapture
from ..tools._common import CalendarDate, Won
from ..tools_income import (
    capital_gains_income_impl as _capital_gains_income_impl,
    gift_tax_impl as _gift_tax_impl,
)

from ._common import CALC, WON
from ._year_rules import YEAR_TO_2027, _dates_2027, _same_text_2027


def _자본이득_기간키_설명(계산: dict) -> dict:
    """양도소득 부표 'n년 이상 n+1년 미만' 칸에 들어가는 기간 키(_이상/_미만)의 설명."""
    d: dict = {}
    for k, v in 계산.items():
        if not isinstance(v, int):
            continue
        if k.endswith("_이상"):
            base = k[:-3]                      # "비과세_보유기간" / "비과세_거주기간" / "장기공제_거주기간"
            d[k] = f"{base} = 보유·거주기간을 연 단위로 내림한 값(양도소득과세표준 신고서 부표의 '{v}년 이상 {v+1}년 미만' 칸에 들어가는 연수)"
        elif k.endswith("_미만"):
            base = k[:-3]
            d[k] = f"{base} = 위 '_이상' 연수({계산.get(base+'_이상','?')})의 다음 해({v}년) — 부표 '{v-1}년 이상 {v}년 미만' 칸에 해당"
    return d


def _residence_note(start, end, periods, acquired, transferred, CG):
    """거주기간이 한 구간이고 전입일을 넣느냐로 만 년수가 갈리면 그 사실을 알리는 판단 한 줄."""
    if periods is not None:
        if len(periods) != 1:
            return None
        start, end = periods[0].get("from"), periods[0].get("to")
    if not start:
        return None
    a = date.fromisoformat(str(start))
    b = date.fromisoformat(str(end)) if end else transferred
    if periods is not None:
        a, b = max(a, date.fromisoformat(acquired)), min(b, transferred)
    return CG.first_day_note(a, b, "거주기간") if b > a else None


# 증여자 관계 평소 말 → 상증법 제53조 구분(처음 쓰는 사람 점검 2026-10-30). 장인·장모·시부모는 배우자의 직계존속이라 기타친족
_GIFT_RELATION_ALIAS = {
    **{k: "직계존속" for k in ("부모", "부모님", "아버지", "어머니", "아빠", "엄마", "부친", "모친", "조부모", "할아버지", "할머니", "외할아버지", "외할머니", "조부", "조모", "계부", "계모", "직계존속")},
    **{k: "직계비속" for k in ("자녀", "자식", "아들", "딸", "손자", "손녀", "손자녀", "증손", "증손자", "증손녀", "직계비속")},
    **{k: "배우자" for k in ("배우자", "남편", "아내", "처", "부인", "와이프")},
    **{k: "기타친족" for k in ("형제", "자매", "형제자매", "형", "누나", "오빠", "언니", "동생", "삼촌", "고모", "이모", "외삼촌", "큰아버지", "작은아버지", "조카",
                              "사위", "며느리", "장인", "장모", "장인어른", "장모님", "시부모", "시아버지", "시어머니", "친족", "기타친족", "사촌", "친척")},
    **{k: "기타" for k in ("기타", "타인", "남", "지인", "친구", "제3자", "법인")},
}
# 기타친족 평소 말 → (혈족|인척, 촌수) — 제53조제4호 범위 판정(2025.3.14. 이후 4촌 혈족·3촌 인척). '친족·친척·기타친족'은 촌수를 몰라 넣지 않음
_GIFT_KIN_DEGREE = {
    **{k: ("혈족", 2) for k in ("형제", "자매", "형제자매", "형", "누나", "오빠", "언니", "동생")},
    **{k: ("혈족", 3) for k in ("삼촌", "고모", "이모", "외삼촌", "큰아버지", "작은아버지", "조카")},
    "사촌": ("혈족", 4),
    **{k: ("인척", 1) for k in ("사위", "며느리", "장인", "장모", "장인어른", "장모님", "시부모", "시아버지", "시어머니")},
}


class BusinessRecapture(BaseModel):
    """가업상속공제 사후관리 추징. 공제액은 business_farm_deduction에 입력한다."""
    model_config = ConfigDict(extra="forbid")
    reason: Literal["자산 처분", "가업 미종사", "지분 감소", "고용 요건 위반"] = Field(description="법정 사유를 확인한 경우. 지분 감소는 물납 예외 제외, 고용은 해당 시행본의 인원·총급여 요건 미달을 확인(2023년 규정은 5년 평균이 모두 미달)")
    death_date: CalendarDate | None = Field(default=None, description="당초 상속세 입력에 상속개시일이 없으면 여기에 입력")
    justified: StrictBool = Field(description="시행령상 정당한 사유에 해당하는지")
    event_on: CalendarDate = Field(description="추징 사유 발생일")
    disposal_ratio: Annotated[float, Field(ge=0, le=1, strict=True)] | None = Field(default=None, description="자산 처분일 때 상속개시 당시 가액 기준 누적 처분비율. 이미 추징한 처분분도 포함한다(70%는 0.70).")
    prior_recaptured_ratio: Annotated[float, Field(ge=0, le=1, strict=True)] | None = Field(default=None, description="같은 자산 처분 사유로 앞서 상속세가 부과된 처분분의 합계 비율(45%는 0.45). 분모는 상속개시 당시 전체 가업용 자산가액. 최초 추징이면 생략한다.")
    prior_included_amount: Won | None = Field(default=None, description="종전 자산 처분 추징에서 과세가액에 실제 산입한 합계액(원). 종전 추징률이 달라질 수 있거나 건별 원 미만 절사로 합계가 달라지면 입력한다. 그 밖에는 공제액 × 종전 처분비율로 계산한다.")
    assessed_on: CalendarDate | None = Field(default=None, description="추징 상속세 부과일. 생략하면 부과일 이율과 이자상당액을 미정으로 표시")
    determined_tax: Won | None = Field(default=None, description="해당 사유로 결정된 추가 상속세액. 생략하면 추가 산출세액을 사용")
    employment_year_end: CalendarDate | None = Field(default=None, description="구법 고용 요건 위반 시 상속이 개시된 과세기간·사업연도 말일")
    longest_compliance_end: CalendarDate | None = Field(default=None, description="구법 제18조제6항제1호마목의 전체기간 고용 요건일 때 누적 기준을 충족한 최장기간의 말일(충족기간이 없으면 employment_year_end). 라목 연도별 위반이면 생략")
    confirmed_rules: Literal[2019, 2020, 2023] | None = Field(default=None, description="개정 경계에서 부칙을 확인해 선택한 시행본 연도. 2023은 제18조의2 체계")


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    def capital_gains_income(
            asset_type: Annotated[str, Field(description="양도자산 종류 — '토지'|'건물'(주택 아닌 건물)|'주택'(딸린 토지 포함)|'분양권'(주택 분양권). 그 밖의 자산은 지원하지 않음")],
            acquisition_date: Annotated[str, Field(description="취득일 YYYY-MM-DD(대금청산일, 등기접수일이 앞서면 그날)")],
            transfer_date: Annotated[str, Field(description="양도일 YYYY-MM-DD(대금청산일, 2017-01-01 ~ 2027-12-31)")],
            transfer_price: Annotated[int, Field(description="양도가액 — 양도 당시 실지거래가액(원). burdened_gift 입력 시 생략 가능(생략 시 0)", ge=0)] = 0,
            acquisition_price: Annotated[int, Field(description="취득가액 — 취득 당시 실지거래가액(원, 취득세·취득 중개수수료 등 포함, 재산세 제외, 환산취득가액 사용 시 0). burdened_gift 입력 시 생략 가능(생략 시 0)", ge=0)] = 0,
            acquisition_tax: Annotated[int, Field(description="취득세(원) — 문항 표의 '취득세'는 이 칸에 넣고, 취득가액 = acquisition_price + 취득세 + 취득 중개수수료로 도구가 합산함")] = 0,
            acquisition_brokerage: Annotated[int, Field(description="취득 시 중개수수료(원) — 문항 표의 '취득시 중개수수료'는 이 칸에 넣고, 취득가액 = acquisition_price + 취득세 + 취득 중개수수료로 도구가 합산함")] = 0,
            holding_tax_paid: Annotated[int, Field(description="보유 중 납부한 재산세·종합부동산세(원) — 필요경비에 넣지 않고 판단에서 필요경비가 아님을 명시함")] = 0,
            capital_expenditure: Annotated[int, Field(description="자본적지출액(원, 증명서류로 확인되는 것, 없으면 0)", ge=0)] = 0,
            transfer_expenses: Annotated[int, Field(description="양도비(원, 양도 시 중개수수료 등, 없으면 0)", ge=0)] = 0,
            registered: Annotated[bool, Field(description="등기 여부(False = 미등기양도자산: 비과세·장기보유특별공제·기본공제 배제)")] = True,
            non_business_land: Annotated[bool, Field(description="토지만: 비사업용 토지 여부(True면 세율 기본세율+10%p, 제104조제1항제8호). apply_basic_deduction=True일 때 산출세액에 반영")] = False,
            acquisition_standard_price: Annotated[int | None, Field(description="환산취득가액 계산용 취득 당시 기준시가(원). acquisition_price=0일 때 transfer_standard_price와 함께 입력")] = None,
            transfer_standard_price: Annotated[int | None, Field(description="환산취득가액 계산용 양도 당시 기준시가(원). acquisition_price=0일 때 acquisition_standard_price와 함께 입력")] = None,
            one_house: Annotated[bool | None, Field(description="주택만: 양도일 현재 1세대 1주택(일시적 2주택 등 1주택으로 보는 경우 포함) 여부")] = None,
            exempt_met: Annotated[bool | None, Field(description="one_house=True일 때: 1세대 1주택 비과세 요건(보유 2년 이상, 취득 당시 조정대상지역이면 거주 2년 이상) 충족 여부")] = None,
            residence_years: Annotated[int | None, Field(description="one_house=True일 때: 보유기간 중 거주기간(만 년수, 1년 미만 버림)", ge=0)] = None,
            residence_start: Annotated[str | None, Field(description="거주 시작일 YYYY-MM-DD — residence_end와 함께 입력하면 거주기간(만 년수)을 도구가 계산함. residence_years와 다르면 문제로 거부")] = None,
            residence_end: Annotated[str | None, Field(description="거주 종료일 YYYY-MM-DD — 생략 시 transfer_date를 사용")] = None,
            residence_periods: Annotated[list | None, Field(description="여러 번 나눠 거주했으면 [{from: 전입일, to: 전출일(생략 시 양도일)}] — 보유기간 안의 거주기간을 합쳐 만 년수를 계산. 조문 MCP one_house_exemption_guide에 넣은 값을 그대로. residence_start·residence_end와 함께 쓰지 않음")] = None,
            heavy_multi_home: Annotated[bool | None, Field(description="1주택이 아닌 주택의 중과 여부. false는 대상 아님, true면 houses_count·adjusted_area 필요")] = None,
            houses_count: Annotated[int | None, Field(description="양도일 현재 세대 주택 수. 입주권 및 2021.1.1. 이후 취득 분양권 포함. 지방 저가주택 등 영 제167조의3·제167조의10의 제외 주택은 빼고 입력", ge=1)] = None,
            adjusted_area: Annotated[bool | None, Field(description="one_house=False인 주택: 양도일 현재 조정대상지역 소재 여부. 2018~2020년 양도 분양권에도 필수")] = None,
            exclusion_reason: Annotated[str | None, Field(description="중과 배제 사유(사용자 주장, 요건 충족은 사용자 확인): '지방저가주택'|'장기임대주택'|'감면대상장기임대주택'|'장기사원용주택'|'조특법감면주택'|'문화재주택'|'상속주택'|'저당권실행취득주택'|'어린이집주택'|'취학근무요양'(2주택만)|'수도권밖주택'(2주택만)|'소송주택'(2주택만)|'기준시가1억이하'(2주택만)|'일반주택'|'조정지역공고전계약'|'1세대1주택특례주택'|'한시배제_경과'(2026.5.10.~11.9. 양도, 영 12호의2 나·다목)|'기타'(exclusion_basis 필수). 한시 배제(2019.12.17.~2020.6.30. 보유 10년 이상, 2022.5.10.~2026.5.9. 보유 2년 이상)는 도구가 날짜로 판정")] = None,
            exclusion_basis: Annotated[str | None, Field(description="exclusion_reason='기타'일 때 근거 조문·호와 요건 충족 사실")] = None,
            designated_area: Annotated[bool, Field(description="non_business_land=True인 토지: 지정지역(제104조의2제2항) 소재 여부. True면 2018.1.1. 이후 양도분 기본세율+20%p(제104조제4항제3호). apply_basic_deduction=True일 때 산출세액에 반영")] = False,
            apply_basic_deduction: Annotated[bool, Field(description="True면 양도소득 기본공제(연 250만원)와 과세표준까지 계산(같은 해 같은 그룹에서 이미 공제받았으면 False)")] = False,
            burdened_gift: Annotated[dict | None, Field(description="부담부증여 {증여가액, 채무액, 평가, 취득_기준시가?, 취득가액_실지?}. 평가='기준시가'는 취득_기준시가, '시가'는 취득가액_실지 필수. transfer_price·acquisition_price와 택일")] = None,
            presale_flat_rate_excluded: Annotated[bool, Field(description="2018~2020년 조정대상지역 분양권: 종전 제104조제1항제4호 단서에 따른 50% 제외 요건을 충족하면 True(법정 무주택세대 또는 해당 연도 공고 전 양도계약·계약금 수령 요건).")] = False) -> dict:
        """Real estate capital gains income amount: one-house exemption, long-term holding deduction (양도소득금액).
    언제: 토지·건물·주택·분양권의 양도소득금액과 장기보유특별공제를 양도일 기준으로 구할 때.
    입력: 양도일(2017~2027) 기준. 2027년 양도분은 2026.12.22. 공포 개정을 대조해 계산하되, 장기거주주택 기본공제(1세대 1주택·거주 10년 이상·30억원 이하)와 조정대상지역 다주택 중과 세율은 대통령령 공포 전이라 계산하지 않고 사유를 알린다. 1세대1주택은 비과세 요건·거주기간(영 제159조의4), 다주택은 주택 수·지역을 확인한다. 고가주택 기준은 2021.12.8. 전 9억원, 이후 12억원. 2026.5.10. 이후 중과 경과 배제는 근거가 필요하다. 분양권은 2018~2020년 또는 2021.6.1.~2027.12.31. 실지거래만 지원한다."""
        return _capital_gains_income_impl(asset_type, acquisition_date, transfer_date, transfer_price, acquisition_price, acquisition_tax, acquisition_brokerage, holding_tax_paid, capital_expenditure, transfer_expenses, registered, non_business_land, acquisition_standard_price, transfer_standard_price, one_house, exempt_met, residence_years, residence_start, residence_end, residence_periods, heavy_multi_home, houses_count, adjusted_area, exclusion_reason, exclusion_basis, designated_area, apply_basic_deduction, burdened_gift, presale_flat_rate_excluded)

    # ── 상속세 ──────────────────────────────────────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    def inheritance_tax(
        year: YEAR_TO_2027,
        estate_value: WON,
        deemed_estate: WON = 0,
        presumed_items: Annotated[list, Field(description="[{kind, window, amount, unexplained}]")] = None,
        nontaxable: WON = 0,
        excluded: WON = 0,
        public_charges: WON = 0,
        funeral_cost: WON = 0,
        enshrinement_cost: WON = 0,
        debts: WON = 0,
        prior_gifts_heirs: WON = 0,
        prior_gifts_others: WON = 0,
        prior_gift_deductions: WON = 0,
        bequest_to_non_heirs: WON = 0,
        renounced_to_next: WON = 0,
        spouse: Annotated[dict | None, Field(description="실제 상속받은 금액·법정상속분 등. {actual(실제 상속액), legal_share('3/5' 같은 분수 문자열 또는 0.6 같은 0 초과 1 이하 소수), prior_gift_tax_base(선택 — 가산한 증여재산 중 배우자가 사전증여받은 재산의 증여세 과세표준, 한도식에서 뺌)}")] = None,
        sole_spouse_heir: Annotated[bool, Field(description="배우자 단독상속")] = False,
        children: Annotated[int, Field(description="자녀 수")] = 0,
        minors: Annotated[list, Field(description="[미성년자별 19세까지 남은 연수]")] = None,
        seniors: Annotated[int, Field(description="65세 이상 인원")] = 0,
        disabled: Annotated[list, Field(description="[장애인별 기대여명 연수]")] = None,
        net_financial_assets: WON = 0,
        cohabiting_house: Annotated[dict | None, Field(description="{value, secured_debt?}")] = None,
        business_farm_deduction: WON = 0,
        appraisal_fee: WON = 0,
        share_appraisal_fee: WON = 0,
        share_appraisal_count: Annotated[int, Field(description="평가기관 수")] = 1,
        generation_skip_surcharge: WON = 0,
        gift_tax_credit: WON = 0,
        other_credits: WON = 0,
        filed: Annotated[bool, Field(description="법정신고기한 내 신고")] = True,
        late_filed_on: Annotated[str | None, Field(description="기한후신고일(YYYY-MM-DD, filed=false일 때만). 2020.1.1. 이후 기한후신고면 인적공제 합계와 일괄공제 5억원 중 큰 금액(법률 제16846호 부칙 제5조), 비우면 무신고로 보고 5억원")] = None,
        death_date: Annotated[str | None, Field(description="상속개시일(YYYY-MM-DD, 선택) — 넣으면 year와 맞는지 확인하고 납세의무 성립일과 신고기한(상속개시일이 속하는 달의 말일부터 6개월, 토·일·공휴일이면 다음 날)을 함께 냄")] = None,
        abroad: Annotated[bool, Field(description="피상속인이나 상속인이 외국에 주소 — 신고기한 9개월(death_date를 넣었을 때만 씀)")] = False,
        foreign_tax_imposed: Annotated[int, Field(ge=0, description="외국에 있는 상속재산에 외국 법령으로 부과된 상속세(원화) — 외국납부세액공제(상증법 제29조). 넣으면 foreign_tax_base 필수")] = 0,
        foreign_tax_base: Annotated[int | None, Field(ge=0, description="그 외국 법령에 따른 상속세 과세표준(원화) — 공제액 = 산출세액 × 이 값 ÷ 과세표준, 외국 부과세액까지(시행령 제21조제1항)")] = None,
        recapture: Annotated[BusinessRecapture | None, Field(description="가업상속공제 사후관리 추징. death_date와 실제 가업상속공제액을 함께 입력. 재차 자산 처분 시 prior_recaptured_ratio에 종전 추징 처분비율을 입력", json_schema_extra={"x-opt-in": True})] = None,
    ) -> dict:
        """Inheritance tax: taxable value, deductions, tax base, calculated tax and tax payable (상속세).
    언제: 거주자 피상속인의 상속공제와 납부할 상속세를 계산할 때.
    입력: 상속개시연도(2016~2027)를 넣는다 — 세율·공제는 상속개시일 현재 법령이 기준이라 상속개시일(death_date)을 함께 넣으면 연도와 맞는지 확인하고 성립일·신고기한을 낸다. 기한 내 신고는 filed=true, 기한후 신고는 false와 late_filed_on을 함께 넣는다. 2020.1.1. 이후 기한후신고 공제는 실제 신고일 기준이다.
    선택 입력: 가업상속공제 추징은 recapture에 발생 사유와 날짜를 넣는다. 재차 자산 처분이면 앞서 추징한 처분비율을 입력한다. 당초 상속세와 별도로 이번 과세가액 산입액·추가 산출세액·부과일 기준 이자를 표시한다.
    Optional recapture calculates family-business inheritance deduction recapture and interest at the assessment-date rate."""
        _dd = None
        if death_date is not None:
            _dd = _chk.to_date("death_date", death_date)
            _chk.need(_dd.year == year, f"death_date={death_date} — 상속개시일의 연도가 year={year}와 다름. year에는 상속개시일이 속하는 연도를 넣으세요")
        original_args: dict[str, Any] = dict(
            year=year, estate_value=estate_value, deemed_estate=deemed_estate,
            presumed_items=presumed_items, nontaxable=nontaxable, excluded=excluded,
            public_charges=public_charges, funeral_cost=funeral_cost, enshrinement_cost=enshrinement_cost,
            debts=debts, prior_gifts_heirs=prior_gifts_heirs, prior_gifts_others=prior_gifts_others,
            prior_gift_deductions=prior_gift_deductions, bequest_to_non_heirs=bequest_to_non_heirs,
            renounced_to_next=renounced_to_next, spouse=spouse, sole_spouse_heir=sole_spouse_heir,
            children=children, minors=minors, seniors=seniors, disabled=disabled,
            net_financial_assets=net_financial_assets, cohabiting_house=cohabiting_house,
            business_farm_deduction=business_farm_deduction, appraisal_fee=appraisal_fee,
            share_appraisal_fee=share_appraisal_fee, share_appraisal_count=share_appraisal_count,
            generation_skip_surcharge=generation_skip_surcharge, gift_tax_credit=gift_tax_credit,
            other_credits=other_credits, filed=filed, late_filed_on=late_filed_on,
            foreign_tax_imposed=foreign_tax_imposed, foreign_tax_base=foreign_tax_base,
        )
        if recapture is not None:
            _chk.need(_dd is None or recapture.death_date in (None, _dd), "두 death_date의 상속개시일이 다릅니다")
            _dd = _dd or recapture.death_date
            _chk.need(_dd is not None and _dd.year == year, "recapture에는 year와 일치하는 death_date(상속개시일)가 필요합니다")
        out = IG.inheritance_tax(**original_args)
        if _dd is not None and isinstance(out, dict) and "error" not in out:
            _m = 9 if abroad else 6
            _raw = DL.month_end_plus(_dd, _m)
            _due, _note, _outside = DL.due_with_notes(_raw, "신고기한")
            if death_date is not None:
                out["기준일"] = {"상속개시일": _dd.isoformat(), "납세의무 성립일": _ACC.accrual("상속세", _dd)["성립일"], "신고기한": _due.isoformat(),
                                "신고기한(이월 전)": _raw.isoformat(),
                                "근거": "국세기본법 제21조제2항제2호, 상속세 및 증여세법 제67조" + ("제4항" if abroad else "제1항") + (", 국세기본법 제5조제1항" if _note else "")}
                if _outside:
                    out["기준일"]["확인"] = _outside
            if recapture is not None:
                out["결과"]["가업상속 사후관리 추징"] = business_recapture(original_args, out, _dd, _due, recapture, _raw)
        return out

    # ── 증여세 ──────────────────────────────────────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    def gift_tax(
        gift_date: Annotated[str, Field(description="증여일(YYYY-MM-DD, 2016-01-01~2027-12-31)")],
        gift_value: WON,
        relation: Annotated[str, Field(description="수증자 기준 증여자와의 관계 — 배우자|직계존속|직계비속|기타친족|기타. 평소 말(부모·자녀·남편·형제·장인 등)도 됨")],
        recipient_minor: Annotated[bool, Field(description="수증자가 미성년자")] = False,
        prior_gifts_same_donor: WON = 0,
        nontaxable: WON = 0,
        excluded: WON = 0,
        assumed_debt: WON = 0,
        prior_deduction_used: Annotated[int, Field(ge=0, description="10년 안에 이번에 합산하지 않는 다른 증여자(예: 조부모) 증여에서 받은 증여재산공제(원). 합산하는 같은 증여자분은 prior_deduction_same_donor로")] = 0,
        marriage_birth: Annotated[bool, Field(description="혼인일 전후 2년·자녀 출생일부터 2년 내 직계존속 증여")] = False,
        marriage_birth_used: WON = 0,
        appraisal_fee: WON = 0,
        share_appraisal_fee: WON = 0,
        share_appraisal_count: Annotated[int, Field(description="평가기관 수")] = 1,
        generation_skip: Annotated[bool, Field(description="자녀 아닌 직계비속 수증")] = False,
        prior_gift_tax_paid: Annotated[int, Field(ge=0, description="합산한 같은 증여자 사전증여에 대해 납부했거나 납부할 증여세액(그때 증여세산출세액, 원) — 상증법 제58조 납부세액공제, 한도 계산")] = 0,
        other_credits: WON = 0,
        filed: Annotated[bool, Field(description="법정신고기한 내 신고")] = True,
        prior_deduction_same_donor: Annotated[int | None, Field(ge=0, description="합산하는 같은 증여자 사전증여(prior_gifts_same_donor)에서 받은 증여재산공제(원) — 합산 과세가액에서 공제를 다시 계산하므로 빼지 않음. 합산하지 않으면 사용분으로 뺌. 납부세액공제 한도의 가산분 과세표준 계산에 씀")] = None,
        prior_tax_base_same_donor: Annotated[int | None, Field(ge=0, description="가산한 사전증여의 과세표준(원, 상증법 제58조제2항) — 생략하면 prior_gifts_same_donor − prior_deduction_same_donor")] = None,
        kin_type: Annotated[Literal["혈족", "인척"] | None, Field(description="기타친족일 때 혈족 | 인척 — kin_degree와 함께. 형제·삼촌·조카·사촌·사위·며느리·장인·시부모 등 평소 말로 relation을 주면 자동")] = None,
        kin_degree: Annotated[int | None, Field(ge=1, description="기타친족 촌수 — 2025.3.14. 이후 증여는 4촌 이내 혈족·3촌 이내 인척, 그 전은 6촌 이내 혈족·4촌 이내 인척만 공제(법률 제20777호 부칙 제4조)")] = None,
        prior_gifts_before_2016: Annotated[int | None, Field(ge=0, description="prior_gifts_same_donor 가운데 2016.1.1. 전에 받은 증여재산가액(원) — 세대생략 40% 할증 때 상증령 부칙(2016.2.5.) 제9조 계산식, 2025년 증여까지")] = None,
        prior_surcharge_before_2016: Annotated[int, Field(ge=0, description="그 2016.1.1. 전 증여에 대해 종전에 납부한 할증과세액(원)")] = 0,
        foreign_tax_imposed: Annotated[int, Field(ge=0, description="외국에 있는 증여재산에 외국 법령으로 부과된 증여세(원화) — 외국납부세액공제(상증법 제59조). 넣으면 foreign_tax_base 필수")] = 0,
        foreign_tax_base: Annotated[int | None, Field(ge=0, description="그 외국 법령에 따른 증여세 과세표준(원화) — 공제액 = 산출세액 × 이 값 ÷ 과세표준, 외국 부과세액까지(시행령 제48조)")] = None,
    ) -> dict:
        """Gift tax: taxable value, gift deduction, tax base, calculated tax and tax payable (증여세).
    언제: 거주자 수증자의 증여재산공제·세대생략 할증과 납부할 증여세를 구할 때.
    입력: 증여일(2016~2027) 기준 10년 내 동일 증여자(직계존속의 배우자 포함)의 합산분과 다른 증여자의 기사용 공제를 구분한다. 친족 범위는 2025.3.14. 전후가 다르며 세대생략 할증 시 2016년 전 증여분을 나눈다. 제척기간 만료로 부과되지 않은 사전증여세는 공제액 0."""
        return _gift_tax_impl(gift_date, gift_value, relation, recipient_minor, prior_gifts_same_donor, nontaxable, excluded, assumed_debt, prior_deduction_used, marriage_birth, marriage_birth_used, appraisal_fee, share_appraisal_fee, share_appraisal_count, generation_skip, prior_gift_tax_paid, other_credits, filed, prior_deduction_same_donor, prior_tax_base_same_donor, kin_type, kin_degree, prior_gifts_before_2016, prior_surcharge_before_2016, foreign_tax_imposed, foreign_tax_base)

    # ── 연금계좌 인출(연금수령한도·인출순서) ─────────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("소득세법", "제20조의3·제64조의4"), _same_text_2027("소득세법 시행령", "제40조의2·제40조의3")])
    def pension_account_withdrawal(
        year: Annotated[int, Field(description="귀속연도(과세기간)")],
        birth_date: Annotated[str, Field(description="출생일(YYYY-MM-DD)")],
        join_date: Annotated[str, Field(description="연금계좌 가입일(YYYY-MM-DD)")],
        start_request_date: Annotated[str, Field(description="연금수령 개시 신청일(YYYY-MM-DD)")],
        balance_at_period_start: WON,
        withdrawal: WON,
        contributions_total: WON,
        contributions_not_deducted: WON,
        deferred_retirement_income: WON = 0,
        investment_income: WON = 0,
    ) -> dict:
        """Pension account withdrawal limit and withdrawal order (연금계좌 연금수령한도).
    연금계좌 연금수령한도·인출순서 계산(소득세법 시행령 제40조의2·제40조의3, 2024.1.1. 시행본).
    언제: 연금계좌에서 인출할 때 연금수령분(연금소득)과 연금외수령분(기타소득)을 구분한다.
    입력:
      year — 귀속연도(과세기간)
      birth_date — 출생일
      join_date — 연금계좌 가입일
      start_request_date — 연금수령 개시 신청일
      balance_at_period_start — 과세기간 개시일 현재 평가액(개시 신청 연도는 신청일 현재)
      withdrawal — 당해 인출액
      contributions_total — 납입액 합계
      contributions_not_deducted — 세액공제 받지 못한 납입액(과세제외금액)
      deferred_retirement_income — 이연퇴직소득(있으면 가입 5년 요건 생략)
      investment_income — 운용수익
    결과: 연금수령분·연금외수령분 각 {과세제외금액, 이연퇴직소득, 그밖}, 사적연금_총연금액(종합과세 대상 사적연금),
      이연퇴직_연금수령(연금소득·분리과세), 기타소득_연금외수령, 계산.연금수령연차·연금수령한도, 판단.
    주의: contributions_not_deducted > contributions_total, 음수, 날짜 형식 오류 → error."""
        _chk.supported_year("year", year)
        # 0.59.1: 개시 신청일이 인출 연도 뒤면 막는다 — 연금수령은 55세 이후 개시를 신청한 후 인출해야 하므로(영 제40조의2제3항제1호)
        # 그 해 인출은 모두 신청 전 인출. 출생·가입·신청일의 앞뒤는 엔진이 종전대로 본다.
        sd = _chk.to_date("start_request_date", start_request_date)
        _chk.need(sd.year <= year, f"start_request_date={start_request_date} — 개시 신청일이 인출 연도 year={year} 뒤라 그 해 인출은 모두 개시 신청 전 인출"
                                   "(연금수령은 개시를 신청한 후 인출해야 함, 소득세법 시행령 제40조의2제3항제1호). 그 해 말까지 신청했다면 실제 신청일을 넣으세요")
        return GG.pension_account_withdrawal(
            year=year, birth_date=birth_date, join_date=join_date,
            start_request_date=start_request_date, balance_at_period_start=balance_at_period_start,
            withdrawal=withdrawal, contributions_total=contributions_total,
            contributions_not_deducted=contributions_not_deducted,
            deferred_retirement_income=deferred_retirement_income,
            investment_income=investment_income,
        )

    # ── 상속·증여재산 평가 ────────────────────────────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027(["상속세 및 증여세법 제60조·제61조·제66조 — 2027.1.1. 시행본이 2026 시행본과 같음(제60조제1항제2호는 가상자산 약칭만 정리, 대조: 법률 제22150호 2026.12.22. 공포, 대조일 " + _V27.VERIFIED_ON_TEXT + "). 제60조제1항제1호 개정은 2028.1.1. 시행", _V27.no_pending("상속세 및 증여세법 시행령", "제49조·제50조·제63조")])
    def inheritance_gift_valuation(
        kind: Annotated[Literal["상속", "증여"], Field(description="'상속' 또는 '증여'")],
        valuation_date: Annotated[str, Field(description="상속개시일 또는 증여일(YYYY-MM-DD)")],
        supplementary_value: Annotated[int, Field(description="보충적 평가액(개별공시지가 등, 원)")],
        market_values: Annotated[list | None, Field(description="[{대상:'해당재산'|'유사재산', 종류:'매매'|'감정'|'수용'|'경매'|'공매', 가액, 날짜}]")] = None,
        secured_debt: Annotated[dict | list | None, Field(description="{채권최고액?, 채무액?, 임대보증금?} 또는 그 목록 — 저당권·근저당·전세권·임대보증금 등 담보. 여러 채권이면 목록(영 제63조제2항 합계)")] = None,
        lease: Annotated[dict | None, Field(description="임대 중인 재산: {연간임대료 | 월임대료, 임대보증금?} — 임대료 등 환산가액(연 임대료 ÷ 12% + 보증금)을 기준시가와 비교(법 제61조제5항), 임대보증금은 담보채권액에도 합산(영 제63조제1항제5호)")] = None,
    ) -> dict:
        """Inherited and gifted property valuation: market value, supplementary method, collateral rule (상속·증여재산 평가).
    상속·증여재산 평가: 시가 우선 → 보충적 평가(임대 재산은 임대료 등 환산가액과 큰 금액) → 담보권 특례(상증법 제60조·제61조제5항·제66조, 영 제49조·제50조제7항·제63조, 규칙 제15조의2).
    언제: 상속·증여재산의 시가를 구할 때. 해당재산 가액이 있으면 시가, 없으면 유사재산, 둘 다 없으면 보충적 평가액(법 제61조).
    입력:
      kind — '상속' 또는 '증여'
      valuation_date — 상속개시일·증여일
      supplementary_value — 보충적 평가액(개별공시지가·기준시가 등)
      market_values — [{대상, 종류, 가액, 날짜}] 선택
      secured_debt — {채권최고액?, 채무액?, 임대보증금?} 또는 목록 선택. 채권마다 min(채권최고액, 채무액), 여러 채권·임대보증금은 합계
      lease — {연간임대료 | 월임대료, 임대보증금?} 선택. 시가가 없으면 max(supplementary_value, 연 임대료 ÷ 12% + 임대보증금)
    지원하지 않음: 토지·건물 소유자가 다를 때의 환산가액 안분(영 제50조제8항 — 각자 몫을 계산해 넣음), 공동저당 안분(영 제63조제1항제2호).
    결과: 평가액, 계산.시가·적용·담보채권액(·임대료_환산가액·보충적_평가액·제61조_평가액), 판단.
    주의: 평가기간 밖 가액은 시가에서 제외(상속=전후 6개월, 증여=전 6개월~후 3개월)."""
        _chk.supported_year("valuation_date", valuation_date)
        return GG.inheritance_gift_valuation(
            kind=kind, valuation_date=valuation_date, supplementary_value=supplementary_value,
            market_values=market_values, secured_debt=secured_debt, lease=lease,
        )
