"""감가상각·퇴직급여 충당금과 감자 의제배당을 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from ..engine import errors
from ..engine import verified2027 as _V27
from ..tools_adjustments import (
    deemed_dividend_capital_reduction_impl as _deemed_dividend_capital_reduction_impl,
    depreciation_adjustment_impl as _depreciation_adjustment_impl,
)
from ..tools_cit import (
    retirement_allowance_adjustment_impl as _retirement_allowance_adjustment_impl,
)

from ._common import CALC, _neg_err, _ok
from ._year_rules import YEAR_TO_2027, _TREASURY_DIVIDEND_2027, _dates_2027, _open_2027


# ── 끝에서 끝까지: 퇴직급여충당금·확정급여형 퇴직연금충당금 세무조정 ──
# 어휘 항목: 퇴직급여충당금_한도(vocab.rule에서 총급여_비율·추계액_적립비율·처리·지급·퇴직연금_지급 읽음)
# facts_vocab.json 수정 금지 — 연도표 적립비율은 vocab.rule로 읽는다.


def _treasury_acquisition_error(acquired: date, on_market):
    if acquired < _V27.YEAR_2027_START:
        return errors.input_error(f"event='자기주식취득' — 자기주식 취득에 따른 의제배당은 2027.1.1. 이후 취득분부터(법률 제22148호 부칙 제2조). {acquired.isoformat()} 취득분은 종전 규정: "
                       "소각 목적이면 '주식소각'으로, 그 밖의 매매이면 주식 양도로 판단", kind=errors.OUT_OF_RANGE)
    if not isinstance(on_market, bool):
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["on_market 필요(true 또는 false) — 증권시장·다자간매매체결회사를 통한 취득은 의제배당으로 보지 않음(법인세법 제16조제1항제1호의2 단서, 소득세법 제17조제2항제1호의2가목)"],
                "필요 입력": ["on_market — true(증권시장·다자간매매체결회사) | false(장외에서 직접 취득)"]})
    return None


def _treasury_on_market_result(shareholder_type: str) -> dict:
    corp = shareholder_type == "법인"
    return _ok({"의제배당금액": 0},
               "법인세법 제16조제1항제1호의2 단서" if corp else "소득세법 제17조제2항제1호의2가목",
               판단=[{"항목": "의제배당", "결론": "증권시장 또는 다자간매매체결회사를 통한 자기주식 취득 — 배당으로 보지 않음. 주식 양도로 " + ("처분손익을 계산" if corp else "양도소득을 판단"),
                    "근거": "법인세법 제16조제1항제1호의2 단서" if corp else "소득세법 제17조제2항제1호의2가목"}],
               주의=["불특정 다수인 간의 거래로 볼 수 없어 대통령령으로 정하는 거래로 취득한 경우는 의제배당 — 그 범위를 정하는 시행령은 대조일(2026-12-24) 현재 공포 전"])


def _capital_reduction_필요입력(has_taxable_bonus: bool, short_term_event: bool, problems: list[str], event: str, has_missing_unit_cost: bool) -> list[str]:
    필요 = []
    if has_taxable_bonus:
        필요.append("par_value — 1주당 액면가액(무상주_과세가 있으면 필수)")
    if short_term_event:
        필요.append(f"{event}은(는) cancelled_shares(소멸 주식 수, 양수 정수) 필수")
    if has_missing_unit_cost or any("unit_cost" in p for p in problems):
        필요.append("acquisitions[].unit_cost — 1주당 취득가액(유상취득)")
    if not any("date" in p for p in problems):
        필요.append("date — YYYY-MM-DD")
    if not any("shares" in p for p in problems):
        필요.append("shares")
    if not 필요:
        필요.append("취득이력(date·shares·kind)·resolution_date·cancelled_shares·par_value 확인")
    return 필요


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027("제23조(감가상각비)", "제24조·제26조~제32조", "제12조~제15조·별표 2~6(내용연수·상각률)")
    def depreciation_adjustment(
        year: YEAR_TO_2027,
        method: Annotated[Literal["정액법", "정률법", "생산량비례법", "무신고"], Field(description="신고한 상각방법. 신고하지 않았으면 '무신고'(asset_class로 법정 방법 결정)")],
        acquisition_cost: Annotated[int, Field(description="기말 재무상태표상 취득가액(원, 자산으로 처리한 자본적 지출 포함)", ge=0)],
        booked_depreciation: Annotated[int, Field(description="당기 손익계산서 감가상각비(회사계상, 원)", ge=0)],
        useful_life: Annotated[int | None, Field(description="신고내용연수(무신고면 기준내용연수, 2~60년) — 시행규칙 별표4 상각률을 고름. 기타무형자산은 연 단위로 신고한 기업회계기준 내용연수(별표4 미적용)")] = None,
        rate: Annotated[float | None, Field(description="상각률을 직접 줄 때(소수, 예: 0.259). useful_life와 함께 주면 별표4와 같아야 함", gt=0, lt=1)] = None,
        asset_class: Annotated[Literal["건축물", "건축물외_유형자산", "무형자산", "기타무형자산", "광업권", "폐기물매립시설", "광업용_유형자산"] | None, Field(description="무신고 상각방법·정률법 허용 여부를 정하는 자산 구분. 기타무형자산은 2025.2.28. 포함 사업연도부터 신고 시 정액법·기업회계 내용연수, 무신고 시 5년 균등")] = None,
        accumulated_dep_begin: Annotated[int | None, Field(description="기초(전기말) 재무상태표상 감가상각누계액(원)", ge=0)] = None,
        accumulated_dep_end: Annotated[int | None, Field(description="기말 재무상태표상 감가상각누계액(원, 당기 감가상각비 포함)", ge=0)] = None,
        expensed_capex: Annotated[int, Field(description="당기 수선비 등 비용으로 처리한 자본적 지출(원)", ge=0)] = 0,
        repair_total: Annotated[int | None, Field(description="이 자산의 당기 수선비 지출 총액(원, 자본적+수익적). 생략하면 expensed_capex", ge=0)] = None,
        periodic_repair: Annotated[bool, Field(description="3년 미만 주기적 수선 지출 여부(영 제31조제3항제3호)")] = False,
        prior_book_value: Annotated[int | None, Field(description="직전 사업연도말 재무상태표상 장부가액(취득가액 − 감가상각누계액, 원) — 수선비 5% 기준용", ge=0)] = None,
        prior_deemed_capex: Annotated[int, Field(description="전기 이전 즉시상각의제액 누계(원) — 정액법 취득가액에 가산", ge=0)] = 0,
        prior_disallowed: Annotated[int, Field(description="전기말 상각부인누계액(유보 잔액, 원). 감가상각의제 △유보 잔액이면 음수")] = 0,
        in_service_date: Annotated[str | None, Field(description="사업연도 중 취득해 사업에 사용한 날(YYYY-MM-DD) — 월할 상각")] = None,
        fy_start: Annotated[str | None, Field(description="사업연도 개시일(YYYY-MM-DD), 생략하면 year-01-01")] = None,
        fy_end: Annotated[str | None, Field(description="사업연도 종료일(YYYY-MM-DD), 생략하면 year-12-31")] = None,
        tax_exempt: Annotated[bool, Field(description="당기 법인세를 면제·감면받았는지(영 제30조 감가상각의제)")] = False,
        observed_disallowed: Annotated[int | None, Field(ge=0, description="역산할 때만 입력: 관측한 당기 상각부인액(원). prior_book_value 필수. expensed_capex·repair_total은 생략")] = None,
        method_change: Annotated[dict | None, Field(description="상각방법 변경 {prior_method, approved?=true, reason?, is_change_year?=true, change_year_tax_base?, change_year_remaining_estimated?}. 변경연도 기준액에서 당기 즉시상각의제는 제외")] = None,
        useful_life_change: Annotated[dict | None, Field(description="내용연수 변경 {prior_useful_life, approved?=true, reason?(부식마모|가동률증가|신기술|가동률감소|KIFRS최초|기준내용연수변경), base_useful_life?, book_useful_life?, prior_change_fy_end?}")] = None,
        production_units: Annotated[dict | None, Field(description="생산량비례법에 필수 {current_output, total_estimated, prior_cumulative_output?=0, unit_basis?(광구|폐기물매립시설)}. 단위 통일")] = None,
        tax_action_date: Annotated[str | None, Field(description="광구에 영 제26조제2항제3호가목 적용 시 필수. 과세표준·세액 신고·결정·경정일(YYYY-MM-DD), 2026-02-27부터 개정 산식")] = None,
    ) -> dict:
        """Corporate tax depreciation adjustment: depreciation limit vs book depreciation per asset (감가상각 시부인).
    언제: 법인 자산별 감가상각 시부인·부인액 추인·의제상각을 계산하거나 수선비를 역산할 때.
    입력: 2016~2027년 12개월 사업연도 기준. 방법·내용연수 변경은 승인 여부와 변경 후 값을 입력한다. 기타무형자산은 2025.2.28.이 속하는 사업연도부터, 무신고 기중 취득 월할은 제외한다. 수선비 역산은 직전 장부가액이 필요하다."""
        return _depreciation_adjustment_impl(year, method, acquisition_cost, booked_depreciation, useful_life, rate, asset_class, accumulated_dep_begin, accumulated_dep_end, expensed_capex, repair_total, periodic_repair, prior_book_value, prior_deemed_capex, prior_disallowed, in_service_date, fy_start, fy_end, tax_exempt, observed_disallowed, method_change, useful_life_change, production_units, tax_action_date)

    # 본문은 tools_cit.py
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027("제33조(퇴직급여충당금)", "제44조의2·제60조", "제31조")
    def retirement_allowance_adjustment(
        year: YEAR_TO_2027,
        allowance: Annotated[dict, Field(description="장부상 퇴직급여충당금(원) {opening: 기초, closing: 기말, provision?: 당기 설정(손비 계상), paid_cash?: 회사가 직접 지급하고 충당금과 상계, paid_pension?: 퇴직연금운용자산에서 지급하고 충당금과 상계, other_increase?: 합병·사업양수 승계 등 설정 아닌 증가, dc_conversion?: 확정기여형 전환자의 설정 전 계상 충당금 {prior_estimate_total, prior_estimate_dc} 또는 {amount}, 선택 related_disallowed·paid} — 생략 키는 0, 기초+증가−감소=기말이어야 함")],
        prior_disallowed: Annotated[int, Field(description="기초 퇴직급여충당금 부인누계(유보 잔액, 원)", ge=0)],
        estimate: Annotated[dict | None, Field(description="기말 퇴직급여추계액(원) {lump_sum: 일시퇴직기준, actuarial?: 보험수리기준(영 제44조의2제4항제1호의2 금액)} — 설정액이나 퇴직연금이 있으면 필수")] = None,
        salary: Annotated[dict | None, Field(description="당기 총급여액(원) {total: 전체 임원·직원 총급여, dc_members?: 확정기여형 퇴직연금 설정자분, not_eligible?: 퇴직급여 지급대상 아닌 자(예: 규정상 1년 미만 근속자)분} — 당기 설정액이 있으면 필수")] = None,
        succeeded_disallowed: Annotated[int, Field(description="other_increase 중 합병 등으로 승계한 부인누계(유보, 원)", ge=0)] = 0,
        conversion_fund: Annotated[int, Field(description="국민연금 퇴직금전환금 기말잔액(원)", ge=0)] = 0,
        pension: Annotated[dict | None, Field(description="확정급여형 퇴직연금(원) {asset_closing: 퇴직연금운용자산 기말잔액, asset_opening?: 퇴직연금운용자산 기초잔액(있으면 운용자산기초·운용자산납입 도출에 사용), deposited?: 당기 납입액(있으면 운용자산납입에 사용, asset_opening과 함께 있으면 둘 다 사용), prior_deducted: 세무상 퇴직연금충당금 기초잔액(이미 손금산입한 부담금 누계, △유보), book_provision?: 결산에 계상한 퇴직연금충당금(신고조정이면 0), book_paid?: 당기 퇴직연금운용자산에서 지급하고 장부 퇴직연금충당금과 상계한 금액(퇴직급여충당금과 상계한 몫은 allowance.paid_pension), dc_transferred_allowance?: 확정기여형 전환자의 설정 전 기계상 퇴직급여충당금} — 없으면 퇴직연금 조정 생략")] = None,
    ) -> dict:
        """Retirement allowance reserve and defined benefit pension tax adjustment (퇴직급여충당금).
    언제: 법인의 퇴직급여충당금과 확정급여형 퇴직연금 부담금 손금산입 한도를 조정할 때.
    입력: 2016~2027년. 연금운용자산 지급분은 book_paid와 paid_pension으로 나눈다. 확정기여형 전환(시행규칙 제31조제2항)은 allowance.dc_conversion에 전환자·전체 추계액과 상계액을 넣는다."""
        _e = _neg_err(*[(f"pension.{_k}", pension.get(_k), "퇴직연금 금액") for _k in ("asset_closing", "asset_opening", "deposited", "prior_deducted",
                                                                                  "book_paid", "book_provision", "dc_transferred_allowance")]
                      if isinstance(pension, dict) else [])
        if _e:
            return _e
        return _retirement_allowance_adjustment_impl(year, allowance, prior_disallowed, estimate, salary, succeeded_disallowed, conversion_fund, pension)

    # ── 끝에서 끝까지: 의제배당 — 감자·주식소각·퇴사·탈퇴·해산
    # 어휘 항목: 의제배당_감자 (vocab.rule_on / vocab.basis 사용, facts_vocab.json 수정 금지)
    # 기준일: 결의·퇴사·탈퇴일(YYYY-MM-DD), 해산은 잔여재산가액 확정일


    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027(_TREASURY_DIVIDEND_2027)
    def deemed_dividend_capital_reduction(
        shareholder_type: Annotated[Literal["법인", "개인"], Field(description="주주 구분 — 법인세법 제16조·영 제14조(법인) / 소득세법 제17조·영 제27조(개인)")],
        event: Annotated[Literal["감자", "주식소각", "퇴사·탈퇴", "해산", "자기주식취득"], Field(description="사유 — 감자(유상감자)·주식소각은 일부 소멸 가능, 퇴사·탈퇴·해산은 보유 주식 전부 소멸. 자기주식취득 = 2027.1.1. 이후 발행법인이 자기주식을 사들여 주주가 대가를 받은 경우(on_market 필수)")],
        resolution_date: Annotated[str, Field(description="감자·소각 결의일(퇴사·탈퇴는 그 날, 해산은 잔여재산가액 확정일, 자기주식취득은 발행법인이 주식을 취득한 날 — 결의일이 아님), YYYY-MM-DD. 단기소각 2년 기간의 기준")],
        acquisitions: Annotated[list, Field(description="주식 취득·처분 이력 [{date:'YYYY-MM-DD', shares, kind:'유상취득'|'무상주_과세'|'무상주_비과세'|'처분', unit_cost?(유상취득 1주당 취득가액), source?(무상주_비과세 재원: 주식발행초과금·자본준비금·재평가적립금)}] — 무상주 date는 자본전입 결의일")],
        cash_received: Annotated[int, Field(description="받은 금전(원)", ge=0)],
        property_value: Annotated[int, Field(description="받은 금전 외 재산의 가액(원) — 취득 당시 시가(주식이면 영 제14조제1항·소득세법 시행령 제27조제1항 평가액). 없으면 0", ge=0)] = 0,
        cancelled_shares: Annotated[int | None, Field(description="소멸(소각·감자)된 주식 수. 퇴사·탈퇴·해산은 생략하면 보유 주식 전부", ge=1)] = None,
        par_value: Annotated[int | None, Field(description="1주당 액면가액(원) — 무상주_과세가 있으면 필수(취득가액 = 액면가액)", ge=1)] = None,
        on_market: Annotated[bool | None, Field(description="자기주식취득이면 필수 — 발행법인이 증권시장·다자간매매체결회사를 통해 취득했으면 true(의제배당 아님), 장외에서 주주에게 직접 샀으면 false")] = None,
    ) -> dict:
        """Deemed dividend on capital reduction, share cancellation, withdrawal or dissolution (의제배당).
    감자·주식소각·퇴사·탈퇴·해산 시 의제배당 = 받은 금전·재산가액 − 소멸 주식 취득가액. 언제: 유상감자·주식소각·퇴사·탈퇴·해산으로 주주가 대가를 받았을 때 의제배당을 계산한다. 무상주 과세 여부는 deemed_dividend_bonus_shares로 먼저 판단해 kind에 넣는다.
    입력:
      shareholder_type — '법인' | '개인'.
      event — '감자' | '주식소각' | '퇴사·탈퇴' | '해산' | '자기주식취득'(2027.1.1. 이후 취득분, 증권시장을 통한 취득인지 → on_market).
      resolution_date — 결의일 등(YYYY-MM-DD). 자기주식취득은 취득일(2027.1.1. 전후를 이날로 가름).
      acquisitions — [{date, shares, kind, unit_cost?, source?}]: 유상취득은 unit_cost, 무상주_과세는 액면가액, 무상주_비과세는 0. 처분은 보유 감소.
      cash_received — 받은 금전(원). property_value — 금전 외 재산 시가(원).
      cancelled_shares — 소멸 주식 수(퇴사·탈퇴·해산은 생략 시 전부).
      par_value — 1주당 액면가액(무상주_과세가 있으면 필수).
    결과: 의제배당금액, 단기소각주식수(결의일 전 2년 이내 비과세 무상주 — 먼저 소각, 취득가액 0; 개인은 주식발행초과금 전입분 제외), 평균단가(나머지 주식 총평균), 소멸주식 취득가액, 소각 후 1주당 장부가액, 산식, 근거.
      사실이 빠지거나 맞지 않으면 'error'와 '필요 입력'을 돌려주고 계산하지 않음."""
        return _deemed_dividend_capital_reduction_impl(shareholder_type, event, resolution_date, acquisitions, cash_received, property_value, cancelled_shares, par_value, on_market)
