"""법인 재해손실·자산평가·압축기장과 간주임대료를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Literal, cast

from pydantic import Field

from ..engine import calc_cit as C, calc as K
from ..tools_cit import corporate_deemed_rent_income_impl as _corporate_deemed_rent_income_impl

from ._common import CALC, WON, _neg_err, _ok, _rows
from ._year_rules import YEAR_TO_2027, _open_2027
from .transfer_pricing import _TP_LIMIT_2027


# ── 0.2 추가: 도구 공백 5건 (SPEC_gold_gaps2) ──────────────────────

def _rate_norm(r):
    """비율 입력 정규화: 1 초과면 ÷100, 아니면 그대로. 0~1 소수 또는 '%' 표기(예 '5%') 둘 다 허용."""
    if r is None: return None
    if isinstance(r, str):
        r = r.strip()
        if r.endswith("%"):
            r = r[:-1]
        r = float(r)
    else:
        r = float(r)
    return r / 100 if r > 1 else r


_DEEMED_RENT_2027 = [
    "조세특례제한법 제138조 — 2026-12-26·2027-01-01·2027-12-31 기준 시행본의 본문이 모두 같음(2027.1.1. 시행 법률 제22152호 반영 — 그 부칙에 제138조 적용례·경과조치 없음, 조회일 2026-12-26)",
    "조세특례제한법 시행령 제132조 — 2026-12-26 기준(2026.12.3. 시행본)과 2027-01-01·2027-12-31 기준(2027.1.1. 시행본)의 본문이 같음(조회일 2026-12-26)",
    "조세특례제한법 시행규칙 제59조 — 세 기준일 모두 2026.9.18. 시행본(조회일 현재 2027년 시행으로 공포된 개정 없음, 조회일 2026-12-26)",
    "정기예금이자율은 연도표에 넣지 않았고 rate로 입력한 값만 씀 — 법인세법 시행규칙 제6조(조세특례제한법 시행규칙 제59조제4항)는 2027.1.1. 시행본에서도 "
    "연 1천분의 31로 2026 시행본과 같으나(조회일 2026-12-26), 이 이율은 시행규칙 개정으로 바뀌어 왔으므로(연도표 2016~2026: 1.2~3.5%, 2020·2021·2023·2024·2025년 개정 부칙은 그 해 1월 1일 이후 개시 사업연도부터 적용) 2027 사업연도에 적용되는 이율인지는 개정 규칙과 그 부칙 적용례로 확인"]


def register(mcp, _guard):
    # ── 법인 재해손실세액공제(법인세법 제58조, 시행령 제95조) ────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027("제58조(재해손실에 대한 세액공제)", "제95조")
    def disaster_loss_credit(
        year: YEAR_TO_2027,
        assets_before: Annotated[int, Field(description="재해 전 자산총액(토지 제외 사업용자산 + 변상책임 있는 타인 자산, 장부가액, 원) — assets 사용 시 생략")] = 0,
        assets_lost: Annotated[int, Field(description="상실 자산가액(토지 제외, 원) — assets 사용 시 생략")] = 0,
        current_tax: Annotated[int, Field(description="재해 발생 사업연도 법인세 산출세액(원, 공제·감면 전)")] = 0,
        other_credits: Annotated[int, Field(description="공제대상 법인세에서 차감할 다른 감면·공제세액(원, 기존 호환용 — credit_items와 함께 입력 불가)")] = 0,
        unpaid_prior_tax: Annotated[int, Field(description="재해일 현재 미납·미부과 법인세 본세(원) — 가산세는 넣지 말고 penalty_items로 따로(두 번 들어감)")] = 0,
        penalty: Annotated[int, Field(description="가산세(원, 기존 호환용 — penalty_items와 함께 입력 불가)")] = 0,
        assets: Annotated[list | None, Field(description=(
            "[{구분, 장부가액, 상실액}] — assets_before/assets_lost 대신 사용. "
            "구분: '사업용'(토지 제외)|'토지'|'타인소유_변상책임있음'|'타인소유_변상책임없음'. "
            "예: [{\"구분\":\"사업용\",\"장부가액\":500000000,\"상실액\":140000000}, {\"구분\":\"타인소유_변상책임있음\",\"장부가액\":100000000,\"상실액\":100000000}]"
        ))] = None,
        credit_items: Annotated[list | None, Field(description=(
            "[{종류, 금액}] — 항목형 공제 입력. 종류: '조세특례제한법'(current_tax에서 차감)|'법인세법'(공제대상 법인세에서 빼지 않음). "
            "예: [{\"종류\":\"조세특례제한법\",\"금액\":30000000}]"
        ))] = None,
        penalty_items: Annotated[list | None, Field(description=(
            "[{근거, 금액}] — 항목형 가산세 입력. 근거: '법인세법 제75조의3'|'국세기본법 제47조의2'|'국세기본법 제47조의3'|'국세기본법 제47조의4'|'국세기본법 제47조의5'|'기타'(가산세 대상 아님). "
            "예: [{\"근거\":\"국세기본법 제47조의5\",\"금액\":6000000}]"
        ))] = None,
    ) -> dict:
        """Corporate disaster loss tax credit for assets lost in a disaster (재해손실세액공제).
    법인 재해손실세액공제. 언제: 재해로 자산을 상실한 법인의 법인세 세액공제를 계산할 때.
    입력: 사업연도 → year, 자산(assets 또는 assets_before/assets_lost), 당기 법인세 → current_tax,
          공제대상 법인세에서 차감할 세액 → other_credits 또는 credit_items, 미납 법인세 → unpaid_prior_tax,
          가산세 → penalty 또는 penalty_items.
    결과: 자산상실비율·공제대상 법인세·재해손실세액공제·판정·자산계산과정(assets 사용 시)·판단(credit_items·penalty_items 사용 시)·근거.
    공제대상 법인세 = 미납 법인세 + max(당기 법인세 − 조세특례제한법 공제, 0) + 가산세(시행령 제95조제3항 대상).
    법인세법 공제(credit_items '법인세법')는 공제대상 법인세에서 빼지 않음. '기타' 가산세도 제외."""
        return K.disaster_loss_credit(year=year, assets_before=assets_before, assets_lost=assets_lost,
                                      current_tax=current_tax, other_credits=other_credits, unpaid_prior_tax=unpaid_prior_tax,
                                      penalty=penalty, assets=assets, credit_items=credit_items, penalty_items=penalty_items)

    # ── 일시상각충당금·압축기장충당금 ──────────────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027("제36조·제37조·제38조(국고보조금·공사부담금·보험차익)", "제64조·제65조·제66조·제98조제2항")
    def asset_grant_reserve(
        year: YEAR_TO_2027,
        kind: Annotated[Literal["국고보조금", "공사부담금", "보험차익"], Field(description="재원 구분")],
        received: Annotated[int, Field(description="수령액(금전·현물 가액)")],
        assets: Annotated[list, Field(description="[{asset, cost, used?(그 자산에 쓴 보조금·공사부담금·보험차익 금액, 원), depreciable, depreciation_this_year(그해 세무상 손금으로 인정되는 감가상각비 — 회사계상액이 상각범위액을 넘으면 상각범위액, depreciation_adjustment로 먼저 계산), disposed?, disposed_ratio?, book_provision?, book_reversal?}]")],
        lost_book_value: Annotated[int | None, Field(description="멸실·손괴 보험대상자산 장부가액")] = None,
        receipt_year: Annotated[bool, Field(description="수령·설정 연도")] = True,
        planned_use: WON = 0,
        expired_unused: WON = 0,
        claim_by_return: Annotated[bool, Field(description="신고조정 손금산입")] = True,
    ) -> dict:
        """Government subsidy and insurance gain: temporary depreciation reserve and compression reserve (일시상각충당금·압축기장충당금).
    국고보조금·공사부담금·보험차익 일시상각충당금·압축기장충당금 세무조정. 언제: 국고보조금·공사부담금·보험차익으로 사업용자산을 취득·개량한 법인의 손금산입·충당금 상계·처분 계산.
입력: 사업연도 → year, 재원 구분 → kind, 수령액 → received, 자산별 내역 → assets(취득·개량가액·사용액·상각·처분·충당금 등).
결과: 손금산입 한도·충당금 설정금액·상계액·처분 익금·사용계획·미사용·기말 잔액·소득금액 순영향·세무조정·근거. 일시상각충당금·압축기장충당금 계산."""
        _e = _neg_err(("received", received, "수령액"), ("lost_book_value", lost_book_value, "멸실·손괴 자산 장부가액"),
                      *[(f"assets[{_i}].{_k}", _x.get(_k), "자산 취득가액·사용액") for _i, _x in _rows(assets) for _k in ("cost", "used")])
        if _e:
            return _e
        return C.asset_grant_reserve(
            kind=kind, received=received, assets=assets,
            lost_book_value=cast(int, lost_book_value), receipt_year=receipt_year,
            planned_use=planned_use, expired_unused=expired_unused, claim_by_return=claim_by_return,
        )

    # ── 재고자산 평가 세무조정 ──────────────────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027("제42조(자산·부채의 평가)", "제73조·제74조")
    def inventory_valuation_adjustment(
        year: YEAR_TO_2027,
        items: Annotated[list, Field(description="재고자산 구분별 목록 (1개 이상). 각 항목: category, reported_method, used_method, book_value, valuations, change_report(선택), reported_lcm/used_lcm·name·prior_adjustment(선택)")],
        fy_start: Annotated[str | None, Field(description="사업연도 개시일(YYYY-MM-DD). 생략 시 year-01-01")] = None,
        fy_end: Annotated[str | None, Field(description="사업연도 종료일(YYYY-MM-DD). 생략 시 year-12-31")] = None,
        new_corp: Annotated[bool, Field(description="설립(수익사업 개시) 첫 사업연도 여부 — 최초 신고기한 적용")] = False,
    ) -> dict:
        """Corporate tax inventory valuation adjustment: tax valuation method and difference (재고자산 평가).
    재고자산 평가 세무조정(세법상 평가방법 결정·평가차 유보). 언제: 법인세 세무조정에서 재고자산 기말평가액과 장부가액 차이를 유보로 조정할 때.

입력:
  year — 사업연도 개시 연도(2016~2027)
  fy_start/fy_end — 사업연도 개시일·종료일(YYYY-MM-DD). 생략 시 year-01-01/year-12-31
  new_corp — 설립(수익사업 개시) 첫 사업연도인지 (최초 신고기한: 종료일 달 말일 + 3개월)
  items — [{category: '제품·상품'|'반제품·재공품'|'원재료'|'저장품'|'매매목적부동산',
            name?(표시용), reported_method: 원가법 6종|'무신고',
            reported_lcm?(저가법 신고 여부), used_method: 원가법 6종,
            used_lcm?(저가법 평가 여부), change_report?: {method, lcm?, filed_on: YYYY-MM-DD},
            book_value: int≥0, valuations: {개별법·선입선출법·...·시가: int≥0},
            prior_adjustment?: int(전기 유보 잔액)}]

결과: 세무조정사항 목록, 구분별 판정·세법 방법·평가액·조정액, 익금산입·손금산입 합계, 순조정액, 계산(기한 등), 근거.
근거: 법인세법 제42조제1항제2호·제2항, 시행령 제73조1호·제74조제1항~제6항."""
        from ..engine.calc_cit import inventory_valuation_adjustment as _calc
        r = _calc(year=year, items=items, fy_start=cast(str, fy_start), fy_end=cast(str, fy_end), new_corp=new_corp)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r.get("판단", []))

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=_DEEMED_RENT_2027, limit=_TP_LIMIT_2027)
    def corporate_deemed_rent_income(
        year: Annotated[int, Field(description="사업연도(개시일이 속하는 연도, 2016~2027) — 정기예금이자율은 그 해 1월 1일 이후 개시하는 사업연도분부터 바뀜(법인세법 시행규칙 제6조 — 2018·2019년은 그 해 3월 개정 규칙의 일반적 적용례 '그 해 1월 1일 이후 개시하는 사업연도분부터', 2020·2021·2023·2024·2025년은 개정 부칙의 경과조치. 2022년은 개정 없이 2021년 이율. 2016·2017년은 해 중간 개정이라 연말 시행본 이율로 계산하고 주의로 종전 이율을 알림). 2027은 정기예금이자율을 rate에 넣을 때만 계산(2027년 개시 사업연도에 적용될 이율 미확정)", ge=2016, le=2027)],
        rentals: Annotated[list, Field(description="[{구분:'주택'|'비주택', 보증금(원), 건설비(건물 취득·건설 누계, 원), 임대면적비율?(기본1=건물 전체, 소수), 일수?(기본 그 해 일수)}]")],
        financial_income: Annotated[int, Field(description="비주택 임대사업 금융수익 합계(수입이자·할인료·배당금 등, 원)", ge=0)] = 0,
        rate: Annotated[str | float | None, Field(description="정기예금이자율(소수 또는 '%' 표기 예 '5%', 1 초과면 ÷100, 생략 시 연도표)")]=None,
        debt_over_2x: Annotated[bool, Field(description="차입금적수 > 자기자본적수×2 여부(기본 True)")] = True,
        rental_main_business: Annotated[bool, Field(description="부동산임대업 주업 여부(기본 True)")] = True,
    ) -> dict:
        """Corporate deemed gross income from rental deposits in real estate leasing (임대보증금 간주익금).
    법인 임대보증금 간주익금(조특법 제138조, 조특령 제132조). 언제: 법인이 부동산임대업에서 임대보증금을 받을 때 그중 일부를 간주익금으로 익금산입할지 계산한다.
입력: 사업연도(2016~2027) → year, 임대물건 목록 [{구분, 보증금, 건설비, 임대면적비율, 일수}] → rentals, 비주택 금융수익 합계(원) → financial_income, 정기예금이자율(소수·% 모두 허용, 생략 시 연도표 — 2027은 적용될 이율이 확정되지 않아 직접 입력) → rate, 차입금 과다 여부 → debt_over_2x, 부동산임대 주업 여부 → rental_main_business.
결과: 간주익금·보증금적수·건설비상당액적수·제외_주택보증금·세무조정, 판단(건물별 결론), 근거(조세특례제한법 제138조제1항·제2항, 시행령 제132조)."""
        return _corporate_deemed_rent_income_impl(year, rentals, financial_income, rate, debt_over_2x, rental_main_business)
