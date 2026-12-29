"""간이·일반 부가가치세 신고와 공통매입세액·공급가액 안분을 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import functools
from typing import Annotated, Any, Literal, cast

from pydantic import Field

from ..engine import errors
from ..engine import calc_vat as V, verified2027 as _V27
from ..engine.exact import exact as _exact, trunc_won as _trunc_won
from ..security import mask_secrets
from ..tools_vat import (
    bundled_supply_split_impl as _bundled_supply_split_impl,
    common_input_tax_impl as _common_input_tax_impl,
    input_tax_recalculation_impl as _input_tax_recalculation_impl,
    simplified_vat_return_impl as _simplified_vat_return_impl,
    vat_inventory_input_credit_impl as _vat_inventory_input_credit_impl,
    vat_return_general_impl as _vat_return_general_impl,
)

from ._common import CALC, WON, _neg_err, _ok, _range_err, _rows
from ._year_rules import YEAR_TO_2027, _dates_2027, _open_2027
from .vat_credits import _VAT_RETURN_2027


# ── 끝에서 끝까지: 간이과세자 부가가치세 확정신고 ──────────────────
# 어휘 항목 5개(간이과세자_납부세액·세금계산서등수취세액공제·신용카드매출전표등발급세액공제·
# 간이과세자_납부의무면제·간이과세자_세금계산서미수취가산세)는 Claude가 검증해 넣었음 — 수정 금지.
# 업종 목록은 vocab.rule("간이과세자_납부세액", year)["부가가치율"]에서 읽는다(코드 상수 금지).



try:
    from pydantic import MISSING
except ImportError:  # Pydantic 2.12~2.13
    from pydantic.experimental.missing_sentinel import MISSING


def _omit_missing_filing(fn):
    """MCP가 채운 생략 표시는 호출 기록에서도 생략해 JSON으로 다시 호출할 수 있게 한다."""
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        if kwargs.get("e_filing") is MISSING:
            del kwargs["e_filing"]
        return fn(*args, **kwargs)
    return wrapped


def _attach_vat_filing(result, filing):
    if filing is not None and "계산" in result:
        if filing["직접_전자신고"] is False:
            # 전자 공제가 없으면 기존 엔진은 이 항목을 생략한다.
            result["계산"].setdefault("전자신고세액공제", 0)
        result["전자신고_인계"] = {**filing, "공제액": result["계산"]["전자신고세액공제"]}
    return result


# ── 끝에서 끝까지: 겸영사업자 공통매입세액 안분·정산 + 공통사용재화 공급 ──
# 어휘 항목 4개(공통매입세액_안분·공통사용재화_공급·공통매입세액_재계산·토지건물_일괄공급_안분)는 Claude 검증본 — 수정 금지.
# 기준값·판단 규칙은 모두 vocab.rule/vocab.basis에서 읽는다(코드 상수 금지).


# ── 끝에서 끝까지: 토지·건물 일괄공급 안분 ──


def _bundled_supply_general(total_price, vat_included, appraisal, standard_value, book_value, other_assets, taxable_ratio, 시점_판단):
    """다른 자산이 있거나 건물 일부가 면세일 때의 안분(영 제64조①). 자산별 비율을 정확한 분수로 구하고, 끝수는 토지에서 맞춘다."""
    from fractions import Fraction as Fr
    if not isinstance(other_assets, list):
        return errors.input_error("other_assets는 목록 [{name, book_value?, standard_value?, appraisal?}]")
    자산 = [{"name": "건물", "감정": (appraisal or {}).get("building"), "기준": (standard_value or {}).get("building"), "장부": (book_value or {}).get("building")},
            {"name": "토지", "감정": (appraisal or {}).get("land"), "기준": (standard_value or {}).get("land"), "장부": (book_value or {}).get("land")}]
    for a in other_assets:
        모름 = set(a) - {"name", "book_value", "standard_value", "appraisal"} if isinstance(a, dict) else {"형식"}
        if 모름 or not a.get("name"):
            return errors.input_error(f"other_assets 항목은 name 필수, 허용 키 name·book_value·standard_value·appraisal (입력 {a})")
        자산.append({"name": a["name"], "감정": a.get("appraisal"), "기준": a.get("standard_value"), "장부": a.get("book_value")})

    def 비율(키, 대상):
        합 = sum(Fr(str(x[키])) for x in 대상)
        return {x["name"]: Fr(str(x[키])) / 합 for x in 대상}

    if all(a["감정"] for a in 자산):
        몫 = 비율("감정", 자산)
        호 = "제64조①1호" if all(a["기준"] for a in 자산) else "제64조①2호"
        기준_문구 = "모든 자산의 감정평가가액 비례"
    elif all(a["기준"] for a in 자산):
        몫 = 비율("기준", 자산)
        호, 기준_문구 = "제64조①1호", "모든 자산의 기준시가 비례"
    else:
        없음 = [a["name"] for a in 자산 if not a["장부"]]
        if 없음:
            return errors.input_error(f"감정가액·기준시가가 모든 자산에 있지 않아 장부가액이 필요함: {', '.join(없음)}")
        몫 = 비율("장부", 자산)
        있음 = [a for a in 자산 if a["기준"]]
        if 있음:
            합계_몫 = sum(몫[a["name"]] for a in 있음)
            for 이름, r in 비율("기준", 있음).items():
                몫[이름] = 합계_몫 * r
        호, 기준_문구 = "제64조①2호", "장부가액 비례 후 기준시가가 있는 자산은 합계액을 기준시가로 재안분"
        감정_없는_자산 = [a["name"] for a in 자산 if not a["감정"]]
        if len(감정_없는_자산) < len(자산):
            시점_판단 = list(시점_판단) + [{"항목": "감정가액 미사용", "결론": f"{', '.join(감정_없는_자산)}에 감정가액이 없어 일부 자산의 감정가액은 재안분에도 쓰지 않음 — 2차 안분은 기준시가", "근거": "부가가치세법 시행령 제64조①2호 단서"}]

    r = Fr(str(taxable_ratio))
    기타 = [a["name"] for a in 자산[2:]]
    과세_몫 = 몫["건물"] * r + sum(몫[n] for n in 기타)
    총공급 = Fr(total_price) / (1 + 과세_몫 / 10) if vat_included else Fr(total_price)
    건물_과세 = _trunc_won(총공급, 몫["건물"], r)
    건물_면세 = _trunc_won(총공급, 몫["건물"], 1 - _exact(r))
    기타_목록 = [{"name": n, "공급가액": int(총공급 * 몫[n])} for n in 기타]
    과세표준 = 건물_과세 + sum(x["공급가액"] for x in 기타_목록)
    부가세 = 과세표준 // 10
    토지 = total_price - 건물_면세 - 과세표준 - (부가세 if vat_included else 0)

    결과 = {"건물_공급가액": 건물_과세, "토지_가액": 토지, "부가가치세": 부가세, "과세표준_합계": 과세표준}
    if 기타_목록:
        결과["기타자산"] = 기타_목록
    if r < 1:
        결과["건물_면세분"] = 건물_면세
    return {"결과": 결과,
            "판단": list(시점_판단) + [
                {"항목": "안분 기준", "결론": 기준_문구, "근거": f"부가가치세법 시행령 {호}"},
                {"항목": "건물 공급가액(안분)", "결론": f"과세분 {건물_과세:,}원" + (f", 면세분 {건물_면세:,}원" if r < 1 else "") + f" (총 {total_price:,}원, 부가세 {'포함' if vat_included else '별도'})", "근거": "부가가치세법 시행령 제64조①"}],
            "산식": [f"자산별 비율: " + ", ".join(f"{n} {float(v):.4f}" for n, v in 몫.items()),
                     f"공급가액 합계 = {int(총공급):,}원" + (f" (총액 {total_price:,} ÷ (1 + 과세비율 {float(과세_몫):.4f} × 10%))" if vat_included else ""),
                     f"과세표준 = {과세표준:,}원, 부가가치세 = {부가세:,}원, 토지 가액 = {토지:,}원(끝수 조정)"],
            "근거": [["부가가치세법", "제29조", "⑨", "구분 불분명하거나 30% 이상 차이 → 안분"],
                     ["부가가치세법 시행령", "제64조", "①", "1호 기준시가 비례, 다만 감정평가가액이 있으면 그 가액 비례; 2호 기준시가 없는 자산이 있으면 감정가액 비례, 감정가액이 없으면 장부가액 비례 후 기준시가 재안분"]]}


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_omit_missing_filing
    @_guard
    @_open_2027(records=_VAT_RETURN_2027)
    def simplified_vat_return(year: YEAR_TO_2027,
                             business_type: Annotated[str, Field(description="업종 — 어휘 간이과세자_납부세액.적용[].판단.부가가치율 키(소매업·음식점업·제조업·숙박업·건설업·부동산임대업·그 밖의 서비스업 등)")],
                             prior_year_supplies: Annotated[int | None, Field(description="직전연도 공급대가 합계(원) — 세금계산서 미수취 가산세 판정에만 씀. 미수취 매입이 없으면 생략 가능")] = None,
                             bad_debt_confirmed: Annotated[int, Field(description="대손 확정액(기본 0, 납부세액에 영향 없음 — 판단에 명시)")] = 0,
                             prepaid_assessed: Annotated[int, Field(description="예정부과 고지세액")] = 0,
                             business_start: Annotated[str | None, Field(description="사업 개시일 YYYY-MM-DD — 해당 과세기간 신규 개시면 개시일~12.31 공급대가를 12개월 환산해 면제 판정(제69조제3항제1호)")] = None,
                             closed_on: Annotated[str | None, Field(description="휴업·폐업·유형전환일 YYYY-MM-DD — 1.1~그날 공급대가를 12개월 환산해 면제 판정(제69조제3항제2호)")] = None,
                             ledger: Annotated[dict, Field(description="원장형 입력 {공급: [{항목, 금액}], 매입: [{항목, 금액}]} — 금액은 공급대가(부가세 포함). 공급 항목이 없으면 error. 항목명은 어휘 간이과세자_원장항목의 키워드로 역할을 정함. year=2021이면 항목마다 기간('상반기'·'하반기') 또는 공급일(YYYY-MM-DD) 필요")] = cast(Any, ...),
                             entertainment_venue: Annotated[bool, Field(description="음식점업 중 개별소비세법상 과세유흥장소 여부 — 2021.6.30.까지 공급받은 면세농산물등의 의제매입세액 공제율(시행령 제113조제2항제1호)에만 씀")] = False,
                             business_type_before_202107: Annotated[str | None, Field(description="year=2021일 때만: 2021.6.30.까지 공급분에 쓰는 종전 표(5·10·20·30%)의 업종명 — business_type과 이름이 같으면 생략")] = None,
                             e_filing: Annotated[bool | None | MISSING, Field(description="납세자가 직접 전자 확정신고했으면 true, 아니면 false. 미확인은 null로 전달하며, 생략하면 기존처럼 전자신고 공제 없이 계산")] = MISSING,
                             filed_on: Annotated[str | None, Field(description="실제 신고일(YYYY-MM-DD), 생략 시 다음 해 1월 25일 기준")] = None,
                             e_invoice_count: Annotated[int, Field(ge=0, description="공제 요건을 충족한 전자세금계산서 발급 건수: 영수증 발급 대상 간이과세자 제외, 2023.7.1. 이후 공급분 중 2027.12.31.까지 발급·기한 내 전송하고 공제신고서 제출")] = 0,
                             e_invoice_credit_used: Annotated[int, Field(ge=0, description="해당 발급 연도에 이미 적용받은 전자세금계산서 발급세액공제액(원)")] = 0,
                             e_filing_source: Annotated[str | None, Field(description="직접 전자신고 여부의 출처 위치(접수증·신고자료 쪽 등). 출처만 주면 여부는 미확인")] = None) -> dict:
        """VAT simplified taxpayer final VAT return net tax payable (간이과세자 확정신고).
    언제: 간이과세자 확정신고의 차가감 납부세액을 매출·매입 원장에서 구할 때.
    입력: year(2016~2027), business_type, ledger, prior_year_supplies, bad_debt_confirmed, prepaid_assessed. 개업·휴폐업은 business_start·closed_on. 2021년 원장 각 행에 반기 또는 공급일을 적고 종전 업종은 business_type_before_202107, 과세유흥장소는 entertainment_venue에 넣는다. 전자 공제는 e_filing·e_filing_source·filed_on·e_invoice_count·e_invoice_credit_used로 구분한다."""
        return _simplified_vat_return_impl(year, business_type, prior_year_supplies, bad_debt_confirmed, prepaid_assessed, business_start, closed_on, ledger, entertainment_venue, business_type_before_202107, e_filing, filed_on, e_invoice_count, e_invoice_credit_used, e_filing_source)

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("부가가치세법", "제44조(재고매입세액)"), _V27.no_pending("부가가치세법 시행령", "제86조")])
    def vat_inventory_input_credit(
        switch_date: Annotated[str, Field(description="일반과세 전환일(YYYY-MM-DD, 2016~2027년)")],
        items: Annotated[list[dict], Field(description=(
            "전환일 현재 보유 자산 목록. 각 행: 항목(선택), 구분(재고품/건설중인자산/건물·구축물/기타감가상각자산), "
            "취득일, 취득방식(매입/자가건설제작, 기본 매입), 취득가액(부가세 포함 원) 또는 매입세액(공제대상 원), "
            "취득가액_확인·공제대상_매입·재전환_재고납부미적용(선택, 참/거짓), 경과과세기간수(선택)"
        ))],
        value_added_rate: Annotated[float | str | None, Field(description=(
            "2021-07-01 전 취득 자산이 있으면 필수. 종전 영 제86조제4항의 업종별 부가가치율(0.2 또는 '20%')"
        ))] = None,
        switch_reason: Annotated[str, Field(description="기준초과(7월 1일) 또는 간이포기(해당 월 1일)")] = "기준초과",
    ) -> dict:
        """VAT inventory input credit on switching to general taxation (간이과세 → 일반과세 재고매입세액).
    일반과세 전환일에 남은 상품·제품·재료, 건설 중인 자산, 감가상각자산의 공제액을 계산한다.
    언제: 과세유형 전환 직전 간이과세 확정신고에 별지 제18호서식을 첨부할 때 사용한다. 승인된 금액은 승인일이 속하는
    일반과세 신고의 vat_return_general.purchase_other_credit(그 밖의 공제매입세액)에 반영한다.
    입력: 전환일 switch_date, 자산 목록 items, 종전 부가가치율 value_added_rate, 전환 사유 switch_reason."""
        return _vat_inventory_input_credit_impl(switch_date, items, value_added_rate, switch_reason)

    # ── 일반과세자 부가가치세 신고서(별지 제21호서식) 집계 ──────────────────────────────────────────
    # 부품 도구(vat_input_tax_deduction·common_input_tax·vat_bad_debt_credit·vat_card_sales_credit·
    # invoice_penalty_bundle·late_payment_penalty)의 결과를 받아 별지 제21호서식 제1쪽 ① 신고내용 순서로 합산.
    # 새 세법 판단은 하지 않음 — 불공제·대손·안분·가산세는 부품 도구 판정 결과를 그대로 사용.


    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=_VAT_RETURN_2027)
    def vat_return_general(
        year: YEAR_TO_2027,
        period: Annotated[Literal["1", "2"], Field(description="과세기간('1'=제1기, '2'=제2기)")],
        kind: Annotated[Literal["확정", "예정"], Field(description="확정신고/예정신고")] = "확정",
        sales_invoice: Annotated[int, Field(description="세금계산서 발급분 공급가액(원) — 매출처별 세금계산서합계표 합계")] = 0,
        sales_buyer_invoice: Annotated[int, Field(description="매입자발행 세금계산서 매출 공급가액(원)")] = 0,
        sales_card_cash: Annotated[int, Field(description="신용카드·현금영수증 발행분 공급가액(원)")] = 0,
        sales_other: Annotated[int, Field(description="기타 정규영수증 외 매출분 공급가액(원)")] = 0,
        deemed_supply: Annotated[int, Field(description="간주공급 과세표준(원) — vat_deemed_supply_items 결과")] = 0,
        sales_zero_invoice: Annotated[int, Field(description="영세율 세금계산서 발급분 공급가액(원)")] = 0,
        sales_zero_other: Annotated[int, Field(description="영세율 기타 공급가액(원)")] = 0,
        prelim_omitted_sales: Annotated[int, Field(description="예정신고 누락분 과세 공급가액(원)")] = 0,
        bad_debt_credit: Annotated[int, Field(description="대손세액(원) — vat_bad_debt_credit 결과, 양수=공제·음수=회수분 가산")] = 0,
        purchase_invoice: Annotated[int, Field(description="세금계산서 수취분 일반매입 공급가액(원) — 불공제와 무관하게 전부(common_input_tax 포함)")] = 0,
        import_vat_deferred: Annotated[int, Field(description="수출기업 수입분 납부유예 세액(원)")] = 0,
        purchase_invoice_fixed: Annotated[int, Field(description="고정자산매입 공급가액(원)")] = 0,
        prelim_omitted_purchase: Annotated[int, Field(description="예정신고 누락 매입 공급가액(원)")] = 0,
        purchase_buyer_invoice: Annotated[int, Field(description="매입자발행 세금계산서 수취 공급가액(원)")] = 0,
        purchase_card_cash: Annotated[int, Field(description="신용카드·현금영수증 수취분 공급가액(원) — 그 밖의 공제매입세액 계산용")] = 0,
        purchase_deemed: Annotated[int, Field(description="의제매입세액(원) — vat_deemed_input_credit 결과")] = 0,
        purchase_other_credit: Annotated[int, Field(description="그 밖의 공제매입세액(원)")] = 0,
        recovered_input: Annotated[int, Field(description="변제대손세액(원)")] = 0,
        nondeductible: Annotated[int, Field(description="공제받지 못할 매입세액(원) — vat_input_tax_deduction 결과")] = 0,
        common_nondeductible: Annotated[int, Field(description="공통매입세액 면세사업분 불공제(원) — common_input_tax 결과")] = 0,
        other_credit: Annotated[int, Field(description="그 밖의 경감·공제세액(원)")] = 0,
        card_sales_credit: Annotated[int, Field(description="신용카드매출전표 등 발행공제 세액(원) — vat_card_sales_credit 결과")] = 0,
        small_biz_reduction: Annotated[int, Field(description="소규모 개인사업자 부가가치세 감면세액(원)")] = 0,
        prepaid_refund_pending: Annotated[int, Field(description="예정신고 미환급세액(원)")] = 0,
        prepaid_assessed: Annotated[int, Field(description="예정부과 고지세액(원)")] = 0,
        occasional_assessed: Annotated[int, Field(description="수시부과세액(원)")] = 0,
        prepaid_by_transferee: Annotated[int, Field(description="사업양수자가 대리납부한 세액(원)")] = 0,
        prepaid_buyer_special: Annotated[int, Field(description="매입자 납부특례에 따라 납부한 세액(원)")] = 0,
        prepaid_by_card_company: Annotated[int, Field(description="신용카드업자가 대리납부한 세액(원)")] = 0,
        penalties: Annotated[list, Field(description="가산세 목록 [{kind, amount, basis?}]. invoice_penalty_bundle·late_payment_penalty 결과")] = [],
        e_filing: Annotated[bool, Field(description="전자신고 여부 — True면 전자신고세액공제 적용")] = False,
        filed_on: Annotated[str | None, Field(description="신고일 YYYY-MM-DD. 생략 시 확정신고 기한(1기 YYYY-07-25, 2기 YYYY+1-01-25)")] = None,
        ledger: Annotated[dict | None, Field(description="원장형 입력 {공급:[{항목,금액}], 매입:[{항목,금액}], 세액:[{항목,금액}]}. 항목명은 어휘 원장 허용값(세금계산서 발급분·신용카드·현금영수증 발행분·간주공급·세금계산서 수취분 일반매입 등)")] = None,
    ) -> dict:
        """General taxpayer VAT return aggregation up to net payable or refundable tax (일반과세자 부가가치세 신고서).
    언제: 일반과세자 부가가치세 예정·확정신고에서 별지 제21호서식의 납부·환급세액을 집계할 때.
    입력: 2016~2027년 기별 매출·매입과 공제·가산세를 입력한다. ledger에 넣은 금액을 개별 칸에 중복 입력하지 않는다. 전자신고 공제는 실제 신고일 기준이며 예정신고는 0이다."""
        return _vat_return_general_impl(year, period, kind, sales_invoice, sales_buyer_invoice, sales_card_cash, sales_other, deemed_supply, sales_zero_invoice, sales_zero_other, prelim_omitted_sales, bad_debt_credit, purchase_invoice, import_vat_deferred, purchase_invoice_fixed, prelim_omitted_purchase, purchase_buyer_invoice, purchase_card_cash, purchase_deemed, purchase_other_credit, recovered_input, nondeductible, common_nondeductible, other_credit, card_sales_credit, small_biz_reduction, prepaid_refund_pending, prepaid_assessed, occasional_assessed, prepaid_by_transferee, prepaid_buyer_special, prepaid_by_card_company, penalties, e_filing, filed_on, ledger)

    # ── 외화 대가 부가가치세 과세표준 환산 (영 제59조·제95조제3항) ──

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("부가가치세법", "제29조제3항·제52조"), _V27.no_pending("부가가치세법 시행령", "제59조·제95조제3항")])
    def vat_foreign_currency_base(context: Annotated[str, Field(description="맥락: '공급'(부가가치세법 시행령 제59조, 기본) | '대리납부'(시행령 제95조제3항)")] = "공급",
                                  items: Annotated[list, Field(description="항목 목록. 각 항목: {이름?(선택), 외화금액(숫자, >0, 필수), 통화?(str, 기본 'USD'), 공급시기?(YYYY-MM-DD, 공급 맥락 필수), 공급시기_환율?(숫자, 미환가분 있으면 필수), 환가?([{환가일, 외화금액, 원화금액}] 선택), 지급일?(YYYY-MM-DD, 대리납부 필수), 지급방식?('원화매입'|'보유외화', 대리납부 필수), 지급일_환율?(숫자, 대리납부 필수)}]")] = []) -> dict:
        """VAT foreign currency tax base conversion at a user-given exchange rate (외화 과세표준 환산).
    외화 대가 부가가치세 과세표준 환산 — 외화 거래(수출대금·대리납부 외화 지출 등)의 원화 과세표준을 사용자가 준 환율로 계산한다(환율 조회 없음).
    언제: 외화로 공급대가를 받거나 외화를 지급하는 거래에서 원화 과세표준을 구할 때. 환율 조회는 하지 않고 사용자가 입력한다.
    입력:
      · context — '공급'(기본, 영 제59조: 공급시기 전 환가분은 환가액, 이후는 공급시기 환율) | '대리납부'(영 제95조제3항: 원화매입이면 지급일 매도율, 보유외화면 지급일 기준환율).
      · items — 항목 목록. 각 항목:
        - 공통: 이름?(선택), 외화금액(숫자, >0, 필수), 통화?(str, 기본 'USD').
        - 공급 맥락: 공급시기(YYYY-MM-DD, 필수), 공급시기_환율?(숫자 — 미환가분이 있으면 필수), 환가?([{환가일, 외화금액, 원화금액}] 선택).
        - 대리납부 맥락: 지급일(YYYY-MM-DD, 필수), 지급방식('원화매입'|'보유외화', 필수), 지급일_환율(숫자, 필수 — 원화매입이면 매도율, 보유외화면 기준환율).
    결과: 과세표준_합계·항목별[{이름, 통화, 외화금액, 환가분{외화,원화}, 미환가분{외화,환율,원화}, 과세표준, 적용}]·판단·근거.
    근거: 부가가치세법 제29조제3항, 시행령 제59조(공급) 또는 시행령 제95조제3항(대리납부)."""
        _e = _range_err(*[(f"items[{_i}].{_k}", _it.get(_k)) for _i, _it in enumerate(items or []) if isinstance(_it, dict) for _k in ("공급시기", "지급일") if isinstance(_it.get(_k), str) and len(cast(str, _it.get(_k))) == 10])
        if _e:
            return _e
        from ..engine.calc_vat import vat_foreign_currency_base as _fn
        if context not in ("공급", "대리납부"):
            return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"context='{context}'은(는) 지원하지 않음 — 허용값: '공급', '대리납부'"],
                    "허용값": {"공급": {}, "대리납부": {}}})
        if not items:
            return errors.input_error("items가 비어 있음")
        try:
            r = _fn(context, items)
        except ValueError as e:
            msg = mask_secrets(str(e))
            if "지급방식" in msg:
                return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [msg],
                        "허용값": {"원화매입": {}, "보유외화": {}}}, errors.exception_kind(e))
            return errors.error(f"입력 오류: {e}", kind=errors.exception_kind(e))
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 판단=r.get("판단", []))

    # ── 국외사업자 용역등 대리납부 (법 제52조) ──

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[_V27.same("부가가치세법", "제52조(대리납부)·제48조·제49조(신고·납부 기한)"),
                         _V27.no_pending("부가가치세법 시행령", "제95조")])
    def vat_reverse_charge(year: Annotated[int, Field(description="귀속연도(2016~2027)")],
                           items: Annotated[list, Field(description="항목 목록. 각 항목: {이름?(선택), 공급자('국내사업장_없음'|'국내사업장_있음_비귀속'|'국내사업장_있음_귀속', 필수), 대가(원, int≥0, 필수 — 외화는 vat_foreign_currency_base로 먼저 환산), 지급일(YYYY-MM-DD, 필수), 용도('면세'|'과세'|'불공제'|'공통'|'비사업', 필수)}, ...")],
                           taxable_supply: Annotated[int | None, Field(description="과세 공급가액(원) — 용도 '공통' 안분용, 대가 지급일이 속하는 과세기간")]=None,
                           exempt_supply: Annotated[int | None, Field(description="면세 공급가액(원) — 용도 '공통' 안분용, 대가 지급일이 속하는 과세기간")]=None) -> dict:
        """VAT reverse charge: payment by proxy for services from foreign suppliers (대리납부).
    국외사업자 용역등 대리납부(부가가치세법 제52조제1항·제2항, 시행령 제95조제1항·제2항).
    언제: 국내사업장이 없는 비거주자·외국법인(또는 국내사업장이 있어도 비귀속)으로부터 용역등을 공급받아 대리납부할 때.
    입력:
      · year — 귀속연도(2016~2027).
      · items — 항목 목록. 각 항목:
        - 이름?(선택), 공급자('국내사업장_없음'|'국내사업장_있음_비귀속'|'국내사업장_있음_귀속', 필수),
        - 대가(원, int≥0, 필수 — 외화는 vat_foreign_currency_base로 먼저 환산), 지급일(YYYY-MM-DD, 필수), 용도('면세'|'과세'|'불공제'|'공통'|'비사업', 필수).
      · taxable_supply·exempt_supply — 용도 '공통' 안분용 과세기간 공급가액(원, 선택 — 둘 다 필요).
    결과: 대리납부세액_합계·항목별[{이름, 대상(bool), 사유, 과세표준, 세액, 기한_법정, 기한_적용}]·판단·주의·근거.
    근거: 부가가치세법 제52조제1항·제2항, 시행령 제95조제1항·제2항. 전자적 용역(제53조의2 간편사업자등록)은 범위 밖."""
        _e = _range_err(("year", year), max_year=2027)
        if _e:
            return _e
        try:
            r = V.vat_reverse_charge(year, items, taxable_supply=taxable_supply, exempt_supply=exempt_supply)
        except ValueError as e:
            msg = mask_secrets(str(e))
            if "용도" in msg or "공급자" in msg:
                # 허용값 추출
                import re
                허용값 = re.search(r"허용값: (.+?)(?:$| —)", msg)
                if 허용값:
                    값목록 = [v.strip().strip("'") for v in 허용값.group(1).split(",")]
                    허용값_딕트: dict[str, dict] = {v: {} for v in 값목록}
                    return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": [msg], "허용값": 허용값_딕트}, errors.exception_kind(e))
            return errors.error(f"입력 오류: {e}", kind=errors.exception_kind(e))
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 주의=r.get("주의", []))

    # 본문·_settlement_row는 tools_vat.py
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[_V27.same("부가가치세법", "제29조제8항(공통사용재화 공급)·제39조·제40조(공통매입세액 안분)"),
                         _V27.no_pending("부가가치세법 시행령", "제63조·제81조·제82조·제83조"),
                         _V27.no_pending("부가가치세법 시행규칙", "제54조")])
    def common_input_tax(year: YEAR_TO_2027,                     period: Annotated[str, Field(description="과세기간('1기'|'2기')")],
                         filing: Annotated[str, Field(description="신고 구분('예정'|'확정')")],
                         supplies: Annotated[dict, Field(description="공급가액 {예정:{taxable,exempt}, 확정:{taxable,exempt}} — 부가세 제외 금액, 확정신고는 전체 비율 사용. 둘 다 null이면 error")],
                         new_business: Annotated[bool, Field(description="신규 사업 여부(기본 False)")] = False,
                         prior_nondeductible: Annotated[int | None, Field(description="예정신고 때 불공제한 공통매입세액. 없으면(null) 예정 기간 비율로 계산")] = None,
                         prior_period_supplies: Annotated[dict | None, Field(description="직전 과세기간 {taxable, exempt} — 공통사용재화 공급 과세표준용")] = None,
                         common_asset_sales: Annotated[list | None, Field(description="공통사용재화 공급 목록 [{sale_price(공급가액), input_tax(그 재화의 매입세액 — ledger에 넣지 말고 여기만 입력, 신규 사업 아니면 직전 과세기간 비율로 안분 공제), acquired_period?('YYYY-1'|'YYYY-2' — 그 재화를 공급받은 과세기간)}]")] = None,
                         ledger: Annotated[list, Field(description="원장형 입력 당기 매입 항목 [{항목, 매입세액 | 매입가액(×10%, 둘 중 하나), 사용처:'과세'|'면세'|'공통'|'실지귀속'|'불공제', 과세비율(0~1) | 횟수:{과세,면세} | 면적:{과세,면세} | 신축건물(bool, 기본 False) — 둘 중 하나: 매입세액 또는 매입가액. 공통+신축건물+면적 있으면 예정사용면적비율 우선 적용")] = cast(Any, ...),
                         prior_common_input_tax: Annotated[int | None, Field(description="ledger로 확정신고할 때 예정신고 기간의 공통매입세액")] = None,
                         settlements: Annotated[list | None, Field(description="영 제82조 정산(제81조제4항로 안분한 뒤 공급가액·사용면적이 확정된 과세기간, 확정신고만) [{항목?, 총공통매입세액, 면적:{과세,면세} | 공급가액:{과세,면세} | 면세비율(0~1), 기불공제 | 이미공제세액}]. 예: 신축 건물. 이 매입세액은 ledger에 다시 넣지 않음. 있으면 ledger는 빈 목록 가능")] = None) -> dict:
        """VAT common input tax settlement and allocation for mixed taxable and exempt business (공통매입세액 정산).
    겸영사업자 공통매입세액 안분·정산 + 공통사용재화 공급(부가법 제40조, 영 제81조~제83조·제63조, 규칙 제54조3항).
    언제: 과세·면세 겸영 사업자의 예정·확정신고에서 공통매입세액 공제액과 공통사용재화 공급 시 추가 매출세액을 계산한다.
    입력:
      · 공급가액(예정·확정별 과세·면세), 예정 불공제액, 직전 과세기간 공급가액, 공통사용재화 공급 목록.
      · 공통사용재화 공급 항목 acquired_period(선택): 그 재화를 공급받은 과세기간('YYYY-1'|'YYYY-2').
        - 이번 신고 과세기간과 다르면 그 재화의 매입세액은 이번에 공제하지 않음(0). 판단 "공급받은 과세기간에 이미 안분 — 이번 공제 없음(시행규칙 제54조3항)".
        - 같으면 직전 과세기간 비율로 안분 공제(지금처럼).
        - 없으면 지금처럼 하되 주의 "공급받은 과세기간과 공급한 과세기간이 같을 때만 안분 공제(규칙 제54조3항) — acquired_period로 확인".
      · 원장: ledger=[{항목, 매입세액 | 매입가액(→×10%, 둘 중 하나), 사용처:'과세'|'면세'|'공통'|'실지귀속'|'불공제',
        과세비율(0~1) | 횟수:{과세,면세} | 면적:{과세,면세}}].
        사용처별 처리는 어휘 공통매입세액_귀속.판단.사용처별에서 읽음.
        prior_common_input_tax: 확정신고에서 ledger 사용 시 예정신고 기간의 공통매입세액. 기존 prior_nondeductible는 그대로.
      · 정산: settlements=[{항목?, 총공통매입세액, 면적|공급가액|면세비율, 기불공제|이미공제세액}] — 제81조제4항로 안분한 매입세액을
        사용면적·공급가액이 확정된 과세기간 확정신고 때 정산(영 제82조, 별지 제22호 서식 (15)~(19)란).
        서식 칸 번호는 별지 제22호서식 앞면 기준이고 작성방법(뒷면) 원문은 확보하지 못함.
    결과: 판단·계산·결과(공제매입세액·추가_매출세액)·산식·근거. 계산의 실지귀속_공제는 기존 계산 키 유지.
      settlements가 있으면 결과.정산_가산또는공제((19) 합계, +면 납부세액 가산·공제매입세액 감소)와 서식_표."""
        _e = _neg_err(("prior_nondeductible", prior_nondeductible, "예정신고 때 불공제한 공통매입세액"),
                      ("prior_common_input_tax", prior_common_input_tax, "예정신고 기간의 공통매입세액"),
                      *[(f"supplies.{_s}.{_k}", ((supplies or {}).get(_s) or {}).get(_k), "공급가액") for _s in ("예정", "확정")
                        if isinstance(supplies, dict) and isinstance(supplies.get(_s), dict) for _k in ("taxable", "exempt")],
                      *[(f"settlements[{_i}].{_k}", _x.get(_k), "정산 대상 세액") for _i, _x in _rows(settlements)
                        for _k in ("총공통매입세액", "기불공제", "이미공제세액")])
        if _e:
            return _e
        return _common_input_tax_impl(year, period, filing, supplies, new_business, prior_nondeductible, prior_period_supplies, common_asset_sales, ledger, prior_common_input_tax, settlements)

    # ── 끝에서 끝까지: 감가상각자산 공통매입세액 재계산 ──


    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("부가가치세법", "제41조(공통매입세액 재계산)·제29조제9항"), _V27.no_pending("부가가치세법 시행령", "제83조·제64조")])
    def input_tax_recalculation(asset_type: Annotated[str, Field(description="자산 종류('건물·구축물'|'기타감가상각자산')")],
                                acquired: Annotated[dict, Field(description="{year, period} — 취득 과세기간")],
                                ratios: Annotated[list, Field(description="[{year, period, exempt_ratio}] — 취득 과세기간부터 당기까지 순서대로(마지막이 당기)")],
                                input_tax: Annotated[int | None, Field(description="해당 재화 매입세액 총액(원). bundle을 주면 생략")] = None,
                                bundle: Annotated[dict | None, Field(description="토지·건물 일괄공급 안분 입력(input_tax 대안) {total_price, vat_included, appraisal?, standard_value?, book_value?} — bundled_supply_split과 같은 규칙으로 건물 매입세액을 구함")] = None) -> dict:
        """VAT common input tax recalculation for depreciable assets (공통매입세액 재계산).
    감가상각자산 공통매입세액 재계산(부가법 제41조, 영 제83조).
    언제: 감가상각자산 매입 후 면세비율이 취득 과세기간 대비 5%p 이상 변동하면 확정신고 때 납부·환급세액을 재계산한다.
    입력:
      · 자산 종류 → asset_type, 취득 과세기간 {year, period} → acquired,
        과세기간별 면세비율 목록(취득~당기, 마지막이 당기) → ratios.
      · 기존: 해당 재화 매입세액 총액 → input_tax.
      · 일괄공급 안분 연결(신규 대안): bundle={total_price, vat_included, appraisal?:{building,land}, standard_value?:{building,land}, book_value?:{building,land}}.
        bundle이 주어지면 내부에서 bundled_supply_split과 같은 규칙으로 건물 공급가액을 안분해 부가가치세를 input_tax로 쓴다.
        input_tax와 bundle 둘 다 주면 error.
    결과: 이력(기간별 비율·기준비율·변동·재계산 여부·경과과세기간수·세액)·결과(당기_납부세액_가산·매입세액, 건물_매입세액은 건물·구축물일 때만 주는 옛 이름 — 매입세액을 쓸 것)·판단(안분 기준)·근거."""
        return _input_tax_recalculation_impl(asset_type, acquired, ratios, input_tax, bundle)

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("부가가치세법", "제29조제9항(토지·건물 일괄공급)"), _V27.no_pending("부가가치세법 시행령", "제64조")])
    def bundled_supply_split(total_price: WON,
                             vat_included: Annotated[bool, Field(description="부가세 포함 여부")],
                             appraisal: Annotated[dict | None, Field(description="{building, land} — 감정평가가액(선택)")] = None,
                             standard_value: Annotated[dict | None, Field(description="{building, land} — 기준시가(선택)")] = None,
                             book_value: Annotated[dict | None, Field(description="{building, land} — 장부가액(선택)")] = None,
                             other_assets: Annotated[list | None, Field(description="함께 공급하는 다른 과세 자산(기계장치 등) [{name, book_value?, standard_value?, appraisal?}]")] = None,
                             appraisal_date: Annotated[str | None, Field(description="감정평가일 YYYY-MM-DD — supply_date와 함께 주면 감정가액을 쓸 수 있는 기간인지 판정")] = None,
                             supply_date: Annotated[str | None, Field(description="공급시기 YYYY-MM-DD(중간지급조건부·장기할부는 최초 공급시기)")] = None,
                             building_taxable_ratio: Annotated[float, Field(description="건물 중 과세사업 비율(0~1, 기본 1). 부가가치세는 과세분에만 붙음")] = 1) -> dict:
        """VAT bundled supply allocation of land and building price (일괄공급 안분).
    토지·건물 일괄공급 안분(부가법 제29조제9항, 영 제64조제1항).
    언제: 토지와 건물(기계장치 등 다른 자산 포함)을 함께 공급하며 가액 구분이 불분명할 때 공급가액을 안분한다.
    안분 순서: 감정가액이 모든 자산에 있으면 감정가액 비례(공급시기가 속하는 과세기간의 직전 과세기간 개시일 ~ 공급시기 과세기간 종료일의 감정만) →
      모든 자산에 기준시가가 있으면 기준시가 비례(제1호) → 그 밖에는 장부가액 비례 후 기준시가가 있는 자산은 그 합계액을 기준시가로 재안분(제2호 단서).
    입력: 일괄 거래가액(원) → total_price, 부가세 포함 여부 → vat_included,
      감정평가가액 {building, land} → appraisal, 기준시가 {building, land} → standard_value,
      장부가액 {building, land} → book_value, 다른 자산 → other_assets,
      감정평가일·공급시기 → appraisal_date·supply_date, 건물 과세 비율 → building_taxable_ratio.
    결과: 판단·결과(건물_공급가액(과세분)·토지_가액·부가가치세, 해당 시 기타자산·과세표준_합계·건물_면세분)·산식·근거."""
        return _bundled_supply_split_impl(total_price, vat_included, appraisal, standard_value, book_value, other_assets, appraisal_date, supply_date, building_taxable_ratio)
