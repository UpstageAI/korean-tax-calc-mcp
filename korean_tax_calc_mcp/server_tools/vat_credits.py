"""부가가치세 공제·간이과세와 공급시기를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from ..engine import errors
from .. import vocab
from ..engine import calc_vat as V, verified2027 as _V27, inputs as _chk
from ..tools_vat import (
    vat_bad_debt_credit_impl as _vat_bad_debt_credit_impl,
    vat_deemed_input_credit_impl as _vat_deemed_input_credit_impl,
    vat_simplified_taxpayer_impl as _vat_simplified_taxpayer_impl,
    vat_supply_timing_impl as _vat_supply_timing_impl,
)

from ._common import CALC, WON, _ok
from ._year_rules import _open_2027, _year_note, _year_or_today


# ───────── 0.2 추가: 부가가치세 ─────────
def _normalize_usage(usage):
    """items.usage 허용 3形態 → {구분: 비율%} dict로 정규화.

    ① {'제조': 60, '재판매': 30}          → 그대로 반환
    ② [{'구분': '제조', '비율': 60}, ...] → dict로 변환
    ③ {'구분': '제조', '비율': 60}         → ②처럼 처리해 dict로 변환
    """
    if not usage:
        return {}
    if isinstance(usage, list):
        out = {}
        for row in usage:
            g = row.get("구분", "")
            b = row.get("비율", 0)
            out[g] = int(b)
        return out
    if isinstance(usage, dict):
        if "구분" in usage and "비율" in usage:
            return {usage["구분"]: int(usage["비율"])}
        return {k: int(v) for k, v in usage.items()}
    raise TypeError(f"usage 유형 불일치: {type(usage)}")


def _merge_items_with_same_identity(items):
    """같은 name이고 purchase_price·수입·관세·운임 값이 같은 여러 행을 한 품목으로 합쳐 usage를 더한다."""
    groups = {}
    for it in items:
        key = (
            it.get("name", ""),
            int(it.get("purchase_price", 0)),
            bool(it.get("imported", False)),
            int(it.get("customs_value", 0)),
            int(it.get("customs_duty", 0)),
            int(it.get("freight_included", 0)),
        )
        groups.setdefault(key, []).append(it)
    merged = []
    for key, rows in groups.items():
        name = key[0]
        base = rows[0]
        merged_usage = {}
        for r in rows:
            u = _normalize_usage(r.get("usage", {}))
            for g, b in u.items():
                merged_usage[g] = merged_usage.get(g, 0) + b
        merged.append({
            "name": name,
            "purchase_price": base.get("purchase_price", 0),
            "imported": base.get("imported", False),
            "customs_value": base.get("customs_value", 0),
            "customs_duty": base.get("customs_duty", 0),
            "freight_included": base.get("freight_included", 0),
            "taxable_goods": base.get("taxable_goods", False),
            "usage": merged_usage,
        })
    return merged


_USAGE_ERROR_FORMAT = (
    "items[].usage 형식 오류 — 허용 형태: "
    "{{'제조': 60, '재판매': 30, '재고': 10}} 또는 "
    "[{{'구분': '제조', '비율': 60}}, ...]. "
    "구분 허용값: 제조, 재판매, 재고, 종업원제공, 면세사업. "
    "비율 합 100."
)


def _simplified_annualize(supply, year, business_start=None, closed_on=None):
    """부가법 제69조③ — 신규 개시(개시일~12.31)·휴폐업·유형전환(1.1~해당일) 과세기간이면 공급대가를 12개월로 환산(1개월 미만 끝수 1개월, 원 미만 절사).
    반환 (면제 판정 공급대가, 환산 개월수 또는 None)."""
    from datetime import date as _d
    from ..engine.calc_deadline import add_months
    start = _d(year, 1, 1); end = _d(year, 12, 31)
    if business_start:
        bs = _d.fromisoformat(business_start)
        if bs.year == year:
            start = bs
    if closed_on:
        co = _d.fromisoformat(closed_on)
        if co.year == year and co >= start:
            end = co
    if start == _d(year, 1, 1) and end == _d(year, 12, 31):
        return supply, None
    # 초일 산입(start 포함) n개월 기간의 마지막 날 = add_months(start, n) 전날 → end를 덮는 가장 작은 n(끝수는 1개월)
    months = 1
    while add_months(start, months) <= end:
        months += 1
    return int(supply * 12 // months), months

_VAT_RETURN_2027 = [
    _V27.same("부가가치세법", "제30조·제36조·제37조·제38조·제39조·제45조·제48조·제49조·제60조·제61조·제63조·제65조·제66조·제67조·제68조의2·제69조"),
    "부가가치세법 제46조제1항제3호 — 신용카드매출전표 등 발행세액공제 1.3퍼센트·연 1천만원 기한이 2027.12.31.까지로 연장(법률 제22149호 2026.12.22. 공포, 대조일 " + _V27.VERIFIED_ON_TEXT + ")",
    _V27.no_pending("부가가치세법 시행령", "제89조·제109조·제111조·제114조"),
    "조세특례제한법 제104조의8제2항(전자신고 세액공제)·시행령 제104조의5 — 2027.1.1. 시행본이 2026 시행본과 같음(제104조의8제5항·제6항 전자송달 공제만 삭제, 법률 제22152호, 대조일 " + _V27.VERIFIED_ON_TEXT + ")",
    "신고서 서식(부가가치세법 시행규칙 별지 서식)은 대조일 현재 시행본 기준 — 2027년 서식 개정은 공포 뒤 확인",
]


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    def vat_deemed_input_credit(period: Annotated[str, Field(description="과세기간('YYYY-1' 또는 'YYYY-2')")],
                                industry: Annotated[Literal["음식점", "유흥", "제조", "제조_떡방앗간등", "기타"], Field(description="업종")],
                                purchase: Annotated[int, Field(description=(
                                    "과세사업용 면세농산물 등 매입가액(원). 그대로 판매한 분 제외, 기말 재고 포함. 수입분은 관세의 과세가격. 운임 포함액은 purchase_total·freight_included 사용. 품목을 합산해 1회 입력하며 items와 택일"
                                ))] = 0,
                                items: Annotated[list | None, Field(description=(
                                    "품목별 [{name, purchase_price, imported?, customs_value?, customs_duty?, freight_included?, taxable_goods?, usage}]. usage는 {제조:60, 재판매:30, 재고:10}, {구분, 비율} 또는 그 목록. 구분은 제조·재판매·재고·종업원제공·면세사업, 합계 100%. 같은 품목·가격·수입·관세·운임은 합산. purchase·purchase_total과 택일"
                                ))] = None,
                                base: Annotated[int, Field(description="해당 과세기간 과세표준(원). 없으면 taxable_supply 사용")] = 0,
                                individual: Annotated[bool, Field(description="개인사업자 여부")] = True, sme: Annotated[bool, Field(description="중소기업 여부(제조 법인)")] = True,
                                purchase_total: Annotated[int, Field(description="면세농산물 등 총 구입액( 운반비 포함 가능, 원)")] = 0,
                                freight_included: Annotated[int, Field(description="구입액에 포함된 채취 운반비(원) — 있으면 매입가액에서 제외")] = 0,
                                used_taxable: Annotated[int, Field(description="과세사업 사용·소비액(원)")] = 0,
                                used_exempt: Annotated[int, Field(description="면세사업 사용·판매액(원)")] = 0,
                                ending_inventory_common: Annotated[int, Field(description="실지귀속 불분명 기말재고(원)")] = 0,
                                taxable_supply: Annotated[int, Field(description="해당 기간 과세 공급가액(원)")] = 0,
                                exempt_supply: Annotated[int, Field(description="해당 기간 면세 공급가액(원)")] = 0,
                                filing: Annotated[Literal["확정", "예정"], Field(description=(
                                    "신고 구분(기본 '확정'). '예정'이면 공제 한도(과세표준 × 한도율)를 적용하지 않음 — "
                                    "한도는 확정신고 때 과세기간 전체로 정산(부가가치세법 시행령 제84조제2항)"))] = "확정") -> dict:
        """VAT deemed input tax credit on tax-exempt agricultural products purchased (의제매입세액공제).
    언제: 음식점·제조업 등의 면세농산물 매입에 대한 부가가치세 의제매입세액공제를 계산할 때.
    입력: 과세기간은 YYYY-1 또는 YYYY-2(2016~2027년 — 2027년은 법 제42조제1항 표·시행령 제84조제2항 대조 기록을 붙임). 운임 등 제외 금액과 과세·면세 사용분을 구분한다. 업종·사업자 구분과 과세기간에 따라 공제율·한도가 달라진다."""
        return _vat_deemed_input_credit_impl(period, industry, purchase, items, base, individual, sme, purchase_total, freight_included, used_taxable, used_exempt, ending_inventory_common, taxable_supply, exempt_supply, filing)

    @mcp.tool(annotations=CALC)
    @_guard
    def vat_common_input_allocation(common_tax: WON, total_supply: WON, exempt_supply: WON) -> dict:
        """VAT common input tax allocation between taxable and exempt business (공통매입세액 안분).
    겸영사업자 공통매입세액 안분(불공제분 계산). 언제: 과세·면세 사업을 겸영할 때 공통 매입세액 중 얼마가 불공제인지 계산한다.
입력: 공통매입세액(원) → common_tax, 총공급가액(원) → total_supply, 면세공급가액(원) → exempt_supply.
결과: 불공제 매입세액, 근거(부가가치세법 시행령 제81조). 면세비율 5% 미만·공통매입세액 5만 원 미만이면 전액 공제. 불공제 = 공통매입세액 × 면세공급가액 ÷ 총공급가액. 확정신고에서 예정신고분을 정산하거나 신축 건물 면적 안분이 있으면 common_input_tax를 쓴다. 겸영사업자 공통매입세액 안분(불공제분 계산)."""
        _chk.need(not total_supply or exempt_supply <= total_supply,
                  f"exempt_supply {exempt_supply:,}원이 total_supply {total_supply:,}원보다 큼 — 총공급가액은 과세+면세 공급가액 합계(부가령 제81조①)")
        return _ok(V.common_input_allocation(common_tax, total_supply, exempt_supply), "부가가치세법 시행령 제81조", 산식="불공제 = 공통매입세액 × 면세공급가액 ÷ 총공급가액")

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=_VAT_RETURN_2027)
    def vat_simplified_taxpayer(supply_incl_vat: Annotated[int, Field(description="공급대가(부가세 포함, 원)")] = 0,
                                value_added_rate: Annotated[float, Field(description="업종별 부가가치율(소수, 예: 0.15 = 15%, 0 초과 1 미만)")] = 0.15,
                                invoice_purchase_incl_vat: Annotated[int, Field(description="세금계산서 등 수취 매입 공급대가(원)")] = 0,
                                mileage_supply_incl_vat: Annotated[int, Field(description="자기적립마일리지 등 결제분 공급대가(원) — 과세표준에서 제외")] = 0,
                                card_cash_receipt_supply_incl_vat: Annotated[int, Field(description="신용카드매출전표·현금영수증 등 발급분 공급대가(원)")] = 0,
                                no_invoice_purchase_incl_vat: Annotated[int, Field(description="세금계산서 발급 의무자로부터 미수취한 매입 공급대가(원)")] = 0,
                                prior_year_supply_incl_vat: Annotated[int, Field(description="직전 연도 공급대가(원) — 납부의무 면제 판정 참조")] = 0,
                                prepaid_tax: Annotated[int, Field(description="예정부과 고지·예정신고 납부·수시부과세액(원) — 제67조2항에 따라 차가감 납부세액에서 공제, 음수면 환급세액")] = 0,
                                year: Annotated[int | None, Field(description="적용 연도 = 과세기간(2016~2027). 생략하면 폐업일(closed_on)의 해, 없으면 오늘이 속하는 해로 보고 결과의 '적용 연도'·'주의'에 알림")] = None,
                                business_start: Annotated[str | None, Field(description="사업 개시일(YYYY-MM-DD) — 제69조3항 12개월 환산 면제 판정에 사용")] = None,
                                closed_on: Annotated[str | None, Field(description="휴업·폐업·유형전환일(YYYY-MM-DD) — 제69조3항 12개월 환산 면제 판정에 사용")] = None,
                                industries: Annotated[list | None, Field(description="겸영 업종 목록 [{value_added_rate, supply_incl_vat}] — 제63조2항 후문, 공급대가·부가가치율 대신 업종별로 납부세액 계산")] = None,
                                food_lodging: Annotated[bool, Field(description="음식점업·숙박업 간이과세자 여부 — 2021.6.30.까지 공급분 카드 발행세액공제율 2.6%(그 밖 1.3%), 2021.7.1.부터는 구분 없이 1.3%")] = False,
                                invoice_purchase_before_202107: Annotated[int | None, Field(ge=0, description="year=2021일 때만: 세금계산서 등 수취 매입 공급대가 가운데 2021.6.30.까지 공급받은 금액(원) — 그 부분은 종전 산식(매입세액 × 부가가치율)")] = None,
                                card_cash_receipt_before_202107: Annotated[int | None, Field(ge=0, description="year=2021일 때만: 카드·현금영수증 발급분 공급대가 가운데 2021.6.30.까지 공급한 금액(원)")] = None,
                                no_invoice_purchase_before_202107: Annotated[int | None, Field(ge=0, description="year=2021일 때만: 세금계산서 미수취 매입 공급대가 가운데 2021.6.30.까지 공급받은 금액(원) — 그 부분은 가산세 없음")] = None,
                                e_filing: Annotated[bool, Field(description="납세자가 직접 전자 확정신고하면 True")] = False,
                                filed_on: Annotated[str | None, Field(description="실제 신고일(YYYY-MM-DD), 생략 시 다음 해 1월 25일 기준")] = None,
                                e_invoice_count: Annotated[int, Field(ge=0, description="공제 요건을 충족한 전자세금계산서 발급 건수: 영수증 발급 대상 간이과세자 제외, 2023.7.1. 이후 공급분 중 2027.12.31.까지 발급·기한 내 전송하고 공제신고서 제출")] = 0,
                                e_invoice_credit_used: Annotated[int, Field(ge=0, description="해당 발급 연도에 이미 적용받은 전자세금계산서 발급세액공제액(원)")] = 0) -> dict:
        """VAT simplified taxpayer VAT payable step by step, incl. exemption from payment (간이과세자 납부세액).
    언제: 간이과세자의 업종별 공급대가·부가가치율에서 납부세액과 납부의무 면제를 계산할 때.
    입력: 2016~2027년. 공급대가는 부가세 포함, 겸영은 industries와 공급대가 합계 중 하나만 넣는다. 2021년은 7.1. 전후 업종과 매입·카드 발급분을 나누고 개업·휴폐업일을 명시한다."""
        _co = None
        if year is None and closed_on:
            try:
                _co = date.fromisoformat(str(closed_on)[:10])
            except ValueError:
                _co = None
        year, _yn = _year_or_today(year, "year", "과세기간(연도)", hint=_co, hint_name="휴업·폐업·유형전환일")
        return _year_note(_vat_simplified_taxpayer_impl(supply_incl_vat, value_added_rate, invoice_purchase_incl_vat, mileage_supply_incl_vat, card_cash_receipt_supply_incl_vat, no_invoice_purchase_incl_vat, prior_year_supply_incl_vat, prepaid_tax, year, business_start, closed_on, industries, food_lodging, invoice_purchase_before_202107, card_cash_receipt_before_202107, no_invoice_purchase_before_202107, e_filing, filed_on, e_invoice_count, e_invoice_credit_used), year, _yn, "적용 연도(과세기간)")

    @mcp.tool(annotations=CALC)
    @_guard
    def vat_card_sales_credit(amount: Annotated[int, Field(description="신용카드·현금영수증 발급분 공급대가(원)")], supplied_on: Annotated[str, Field(description="공급일 YYYY-MM-DD")],
                              used_this_year: Annotated[int, Field(description="같은 해 이미 공제받은 금액(원)")] = 0,
                              individual: Annotated[bool, Field(description="개인사업자 여부(True면 공제 대상)")] = True,
                              prior_year_supply: Annotated[int | None, Field(description="직전 연도 공급가액 합계(원). 한도 초과 시 공제 제외")] = None,
                              simplified_food_lodging: Annotated[bool, Field(description="음식점업·숙박업을 하는 간이과세자 여부 — 2021.6.30.까지 공급분 2.6%, 2021.7.1.부터 1.3%")] = False,
                              simplified: Annotated[bool, Field(description="간이과세자 여부 — 연 한도 1,000만원 적용 시점이 다름(간이과세자는 2018년 과세기간 전체, 일반과세자는 2018년 제2기 확정분부터)")] = False) -> dict:
        """VAT credit card sales tax credit (1.3%, annual cap KRW 10M) for sole proprietors (신용카드매출전표 등 발행세액공제).
    신용카드매출전표 등 발행세액공제(공제율 1.3%, 연 한도 1,000만 원). 언제: 개인사업자가 신용카드·현금영수증 매출에 대해 발행세액공제를 얼마나 받는지 계산한다.
입력: 신용카드·현금영수증 발급분 공급대가(원) → amount, 공급일(YYYY-MM-DD, 세율·한도 연도표 기준) → supplied_on, 같은 해 이미 공제받은 금액(원) → used_this_year, 개인사업자 여부 → individual(기본 True), 직전 연도 공급가액 합계(원) → prior_year_supply(직전연도_공급가액_한도 초과 시 공제 0).
  음식점업·숙박업 간이과세자 여부 → simplified_food_lodging(2021.6.30.까지 공급분 2.6%), 간이과세자 여부 → simplified(2018년 한도 적용 시점).
결과: 공제액·공제율(법인·한도 초과 시 0, 판단 문구 포함), 근거(부가가치세법 제46조제1항). 신용카드매출전표 등 발행세액공제; 공제율 1.3%(간이 음식·숙박 2.6%는 2021.7.1. 전), 연 한도 500만 원(2017년까지) → 1,000만 원(2018년 제2기 확정부터, 간이과세자는 2018년 과세기간부터), 개인사업자만 해당·직전 연도 공급가액 한도 이하. 공급일 2016~2027만 지원(2027년 공급분: 1.3%·연 1,000만원 기한이 2027.12.31.까지로 연장 — 법률 제22149호)."""
        # 법인 또는 직전 연도 공급가액 한도 초과: 공제 0 (부가가치세법 제46조①)
        공급가액_한도 = vocab.rule("직전연도_공급가액_한도", int(supplied_on[:4]))["한도"]
        if not individual or (prior_year_supply is not None and prior_year_supply > 공급가액_한도):
            return _ok({"공제액": 0},
                       f"부가가치세법 제46조① — 개인사업자 아님 또는 직전 연도 공급가액 {공급가액_한도:,}원 초과로 발행세액공제 대상 아님")
        try:
            # 2027년 공급분: 제46조①3호의 1.3%·연 1천만원 기한이 2027.12.31.까지로 연장(법률 제22149호) — 이 도구만 2027을 받는다
            _chk.supported_year("supplied_on", supplied_on, 2027)
        except ValueError as e:
            return errors.input_error(str(e), kind=errors.exception_kind(e))
        if simplified_food_lodging:
            simplified = True
        _on = supplied_on
        if simplified and supplied_on[:4] == "2018":
            _on = "2018-12-31"       # 간이과세자는 과세기간이 1년 — 2018년분 전체가 2019.1. 신고분이라 한도 1,000만원(2018.12.31. 개정 부칙 제4조)
        if supplied_on[:4] == "2027":
            _on = "2026-12-31"       # 2027년 공급분은 2026년 공급분과 같은 율·한도(제46조①3호 기한 연장) — 부가가치세 연도표는 늘리지 않음
        공제액 = V.card_sales_credit(amount, _on, simplified_food_lodging=simplified_food_lodging, used_this_year=used_this_year)
        out = _ok({"공제액": 공제액, "공제율": 0.026 if (simplified_food_lodging and supplied_on < "2021-07-01") else 0.013}, "부가가치세법 제46조①")
        if simplified_food_lodging:
            out["판단"] = [{"항목": "공제율", "결론": ("음식점업·숙박업 간이과세자 2.6% — 2021.6.30.까지 공급분" if supplied_on < "2021-07-01"
                                                   else "1.3% — 2021.7.1. 이후 공급분은 음식점업·숙박업 간이과세자도 1.3%"),
                           "근거": "부가가치세법 제46조①(2020.12.22. 개정), 법률 제17653호 부칙 제8조"}]
        if supplied_on[:4] == "2027":
            out["대조"] = [
                "부가가치세법 제46조제1항제3호 — 2027.1.1. 시행본: 공제율 1.3%·연 한도 1천만원의 기한이 2026.12.31. → 2027.12.31.로 연장, 그 밖의 문언은 2026 시행본과 같음"
                f"(대조: {_V27.ACTS['부가가치세법']} 2026.12.22. 공포, 대조일 {_V27.VERIFIED_ON_TEXT})", _V27.LIMIT]
        return out

    @mcp.tool(annotations=CALC)
    @_guard
    def vat_bad_debt_credit(bad_debt_incl_vat: Annotated[int, Field(description="대손금액(부가세 포함, 원). 회수분이면 회수한 대손금액")],
                            supply_receivable: Annotated[bool, Field(description="재화·용역 공급 대가 채권 여부(True면 대손세액 공제 대상)")] = True,
                            recovered: Annotated[bool, Field(description="대손세액을 공제받은 대손금을 회수한 경우 True — 회수한 대손금액의 대손세액을 회수일이 속하는 과세기간 매출세액에 더함(부가가치세법 제45조제1항 단서)")] = False,
                            reason: Annotated[Literal["부도", "소멸시효", "파산", "강제집행", "회생인가", "사망·실종", "기타"] | None, Field(description="대손 사유 — '부도'|'소멸시효'|'파산'|'강제집행'|'회생인가'|'사망·실종'|'기타'(없으면 대손 사유·확정일을 확인하지 않음)")] = None,
                            reason_date: Annotated[str | None, Field(description="사유 발생일 YYYY-MM-DD — 부도는 부도발생일, 소멸시효는 시효 완성일, 그 밖에는 확정일")] = None,
                            receivable: Annotated[Literal["외상매출금", "어음", "수표", "미수금"], Field(description="채권 종류 — '외상매출금'(기본)|'어음'|'수표'|'미수금'")] = "외상매출금",
                            sme: Annotated[bool, Field(description="중소기업 여부(기본 False)")] = False,
                            mortgage: Annotated[bool, Field(description="채무자 재산에 저당권 설정 여부(기본 False)")] = False,
                            supply_date: Annotated[str | None, Field(description="공급일 YYYY-MM-DD — 있으면 부가령 제87조제2항 기간 요건 검사")] = None,
                            period: Annotated[str | None, Field(description="신고하려는 과세기간 'YYYY-1'|'YYYY-2'(확정신고)")] = None) -> dict:
        """VAT bad debt tax credit (10/110), recovery add-back and timing (대손세액공제).
    대손세액공제(대손금액 × 10/110)와 대손금 회수 시 가산, 대손 확정 시기 판정. 언제: 외상 매출이 대손되었을 때 부가가치세 대손세액공제를, 공제받은 대손금을 회수했을 때 매출세액 가산액을 계산한다.
입력: 대손금액(부가세 포함, 원) → bad_debt_incl_vat, 재화·용역 공급 대가 채권 여부 → supply_receivable(기본 True), 회수분 여부 → recovered(기본 False),
  대손 사유 → reason, 사유 발생일 → reason_date, 채권 종류 → receivable(기본 '외상매출금'), 중소기업 여부 → sme(기본 False),
  저당권 설정 여부 → mortgage(기본 False), 공급일 → supply_date, 신고 과세기간 → period.
결과: 대손세액, 대손확정일, 공제_과세기간, 공제가능, 구분, 회수, 근거. 대손 사유·확정일이 없으면 "대손 사유·확정일을 확인하지 않음" 문장 추가.
엑셀(export_workbook): 공제분은 별지 제19호서식(1) 2., 회수분은 신고서 (8) 대손세액 가감에 가산(공제분은 △). VAT bad debt credit."""
        return _vat_bad_debt_credit_impl(bad_debt_incl_vat, supply_receivable, recovered, reason, reason_date, receivable, sme, mortgage, supply_date, period)

    # ── 부가가치세 공급시기 판정(법 제15~17조, 영 제28~30조, 규칙 제17~20조) ─────────────
    @mcp.tool(annotations=CALC)
    @_guard
    def vat_supply_timing(
        transactions: Annotated[list, Field(description=(
            "거래 목록 [{이름?, 종류, 인도일?(재화 인도·이용가능일, 용역은 완료일), 대가?: [{약정일, 금액, 구분?('계약금'|'중도금'|'잔금')}], "
            "공급가액?(대가 목록이 없을 때), 선적일?(수출), 확정일?(조건부·기한부 판매, 위탁판매수출은 공급가액 확정일), 인도일?(외국인도수출·위탁가공무역·원료반출은 외국에서 인도되는 날), 국고_선금급?(bool), "
            "세금계산서?: [{발급일, 금액?, 수령일?(대가 받은 날), 청구지급시기_별도기재?(bool), 지급시기?(계약서상 지급일), 공급받는자_조기환급?(bool)}]}]. "
            "종류: 직매장반출(반출일)·사업상증여(증여일)·수출(직수출, 선적일)·중계무역·보세구역반출(선적일)·위탁판매수출(확정일)·외국인도수출·위탁가공무역·원료반출(인도일)·일반판매·할부·장기할부·중간지급조건부·완성도기준지급·계속적공급(전력 등)·조건부판매·수출, 용역·용역_장기할부·용역_중간지급조건부·용역_완성도기준지급·용역_계속적공급"))],
        business: Annotated[Literal["일반", "간이"], Field(description="사업자 구분 — '일반'(과세기간 1·2기, 예정신고기간 1.1~3.31·7.1~9.30) 또는 '간이'(과세기간 1년, 예정부과기간 1.1~6.30)")] = "일반",
        period: Annotated[str | None, Field(description="조회 기간(선택). 일반: 'YYYY-1기 예정'·'YYYY-1기 확정'(4.1~6.30)·'YYYY-2기'(과세기간 전체). 간이: 'YYYY' 또는 'YYYY 예정부과'")] = None,
        closed_on: Annotated[str | None, Field(description="폐업일(YYYY-MM-DD, 선택) — 폐업 전에 공급한 재화·용역의 공급시기가 폐업일 뒤에 오면 폐업일을 공급시기로 봄(시행령 제28조제9항·제29조제3항)")] = None,
    ) -> dict:
        """VAT time of supply by transaction and tax base per filing period (공급시기).
    부가가치세 공급시기 판정 — 거래별 공급시기·판정 사유와 예정신고기간·과세기간별 과세표준(공급가액) 합계.
    언제: 장기할부·중간지급조건부·완성도기준지급·계속적 공급·용역 완료·수출·세금계산서 선발급 거래가 어느 과세기간(예정/확정)에 들어가는지 정할 때. 공급 2016-01-01~2027-12-31 지원(2027년은 2026.12.22. 공포 개정 대조분).
    입력: 거래 목록(종류·인도일/완료일·대가 지급 약정·세금계산서 발급일과 대가 수령일) → transactions, 사업자 구분('일반'|'간이') → business, 조회 기간 → period(선택).
    판정: 장기할부 = 2회 이상 분할 + 인도(완료)일 다음 날부터 최종 지급기일까지 1년 이상(규칙 제17·19조) → 각 약정일.
      중간지급조건부 = 계약금 약정일 다음 날부터 인도(완료)일까지 6개월 이상 + 기간 안 계약금 외 분할(규칙 제18·20조) → 각 약정일, 인도(완료)일 이후 약정분은 인도(완료)일(영 제28조제3항·제29조제1항 단서).
      기간은 민법 제157조·제160조(초일 불산입, 해당일 전일 만료, 해당일 없으면 말일). 요건 미충족이면 인도(완료)일 일괄.
      선발급 특례(법 제17조) 공급분 연도별 — 2017까지 제1항은 '동시에' 발급, 제3항은 청구·지급시기 별도기재+30일 모두 / 2018 제3항 별도기재+(30일 또는 과세기간 내 지급 확인) /
      2019~2021 제3항 30일 약정 또는 과세기간 내 공급시기 도래+지급 확인 / 2022~ 지급 확인 요건 삭제(부칙 제6조). 장기할부·계속적 공급은 제4항(영 제30조) 발급일.
      세금계산서 짝짓기(발급일 순): 공급시기 당일 발급분, 수령일이 있으면 이미 지난 공급시기분(지연발급)을 먼저 채우고 공급시기는 그대로 — 남는 금액만 뒤 공급시기의 선발급 특례로 판정. 대가 한 부분은 세금계산서 한 번만 짝지음.
    국내 판매 목적 직매장반출(타사업장반출): 반출일, 반출가액(또는 취득가액과 가산액), 주사업장_총괄납부·사업자단위과세·세금계산서_발급및신고(선택 bool).
    국내 사업상증여: 증여일, 매입세액공제(bool), 시가 또는 감가상각(구분·취득가액·취득일), 취득구분(선택: 자기매입|사업양수|수출영세율).
      주된거래_대가포함 또는 시행령20조_제외(견본품 등)인 경우 true로 입력하면 합계에서 제외. 감가상각 간주시가는 일반과세 기준.
    미지원(입력 확인 필요): 상품권·가공·무인판매기·임치물·위탁판매·그 밖의 간주공급, 보세구역에서 국내로 공급해 재화의 수입이 되는 경우(영 제28조제7항 — 수입신고 수리일), 부동산 임대·선불 연회비(영 제29조제2항), 외국항행용역, 공급시기 후 발급 가산세. 폐업한 때의 과세기간·신고기한은 vat_period_due.
    결과: 기간별_과세표준·조회기간_과세표준, 거래별 공급시기·금액·신고기간·사유·근거, 판단(요건 경계 계산)."""
        return _vat_supply_timing_impl(transactions, business, period, closed_on)
