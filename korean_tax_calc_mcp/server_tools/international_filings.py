"""외국납부세액·해외 자회사와 국내외 지급·신고 의무를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Literal, cast

from pydantic import Field

from ..engine import errors
from ..engine import (
    calc_batch0300 as B,
    calc_cit as C,
    calc_cfc_followup as CFF,
    calc_foreign as F,
    verified2027 as _V27,
    inputs as _chk,
)
from ..engine import tp_era
from ..tools_cit import (
    cfc_deemed_dividend_impl as _cfc_deemed_dividend_impl,
    foreign_subsidiary_dividend_impl as _foreign_subsidiary_dividend_impl,
)

from ._common import CALC, WON, _adj, _ok
from ._year_rules import YEAR_TO_2027, _FOREIGN_SUB_DIVIDEND_2027, _dates_2027, _open_2027
from .transfer_pricing import _TP_DISP, _tp_disp


# ── 도구: 특정외국법인(CFC) 유보소득 배당간주액 (국조법 제27조~제31조, 영 제61조·제62조·제64조~제67조, 법 제55조) ──
# SPEC_cfc0310_1111. 근거: 국제조세조정에 관한 법률 제27조①②·제28조·제29조①②·제30조①②·제31조,
# 시행령 제61조·제62조·제64조①·제65조·제66조①·제67조①④, 법인세법 제55조.

_CFC_2027 = [
    "국제조세조정에 관한 법률 제27조제1항제1호 — 2026.12.22. 개정(법률 제22146호): 실제부담세액 기준이 '법인세법 제55조 최고세율의 70퍼센트 이하'에서 "
    "'실제발생소득의 100분의 15 미만'으로 바뀜. 부칙 제2조: 2027.1.1. 이후 과세표준 및 세액을 신고하는 경우부터(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
    "국제조세조정에 관한 법률 제27조제1항제2호·제2항, 제28조~제34조 — 2027.1.1. 시행본이 2026 시행본과 같음(대조: 법률 제22146호 2026.12.22. 공포, 대조일 " + _V27.VERIFIED_ON_TEXT + ")",
    _V27.no_pending("국제조세조정에 관한 법률 시행령", "제61조·제62조·제64조~제69조"),
]


def register(mcp, _guard):
    # ── 도구 1: 외국자회사 수입배당금 — 익금불산입 vs 외국납부세액공제 ──────────────────────
    # SPEC_foreign_sub_tools_1110 §1. 근거: 법인세법 제18조의4·제57조·시행령 제18조·제57조·제94조·제21조, 부칙 법률 19193호.


    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027(_FOREIGN_SUB_DIVIDEND_2027)
    def foreign_subsidiary_dividend(
        received_on: Annotated[str, Field(description="배당 받은 날(YYYY-MM-DD, 필수)")],
        ownership_ratio: Annotated[float, Field(description="내국법인의 외국자회사 지분율(소수, 0 초과 1 이하, 필수)")],
        held_months: Annotated[int, Field(description="배당기준일 현재 계속 보유 개월 수(int≥0, 필수)")],
        dividend: Annotated[int, Field(description="원천징수 전 배당 총액(원 int>0, 필수)")],
        foreign_withholding: Annotated[int, Field(description="외국 원천징수세액(원 int≥0, 기본 0)")] = 0,
        subsidiary_tax: Annotated[int | None, Field(description="자회사 법인세액(원, 선택)")] = None,
        subsidiary_income: Annotated[int | None, Field(description="자회사 소득금액(원, 선택)")] = None,
        hybrid: Annotated[bool, Field(description="혼성금융상품 해당 여부(기본 False)")] = False,
        cfc_low_tax: Annotated[bool, Field(description="특정외국법인 저세율(국조법 제27조, 실제부담세액 15% 이하) 여부(기본 False)")] = False,
        resource_development: Annotated[bool, Field(description="해외자원개발사업 법인 여부(기본 False)")] = False,
        cfc_no_retained_earnings: Annotated[bool, Field(description="cfc_low_tax인 특정외국법인이 각 사업연도 말 배당 가능한 유보소득이 없어 배당간주금액이 없는지(조세특례제한법 제23조의2제2항, 2026년 수령분만 의미, 기본 False)")] = False,
        borrowing_interest: Annotated[int | None, Field(description="그 사업연도에 지급한 차입금 이자(원, 선택 — 2026년 수령분 100% 특례의 차감 계산용, 조세특례제한법 제23조의2제3항)")] = None,
        subsidiary_book_value_daily_sum: Annotated[int | None, Field(description="외국자회사 주식 등 장부가액의 일별 잔액 합계액(원, borrowing_interest를 넣으면 필수, 시행령 제20조제2항 B)")] = None,
        total_assets_daily_sum: Annotated[int | None, Field(description="재무상태표상 자산총액의 일별 잔액 합계액(원, borrowing_interest를 넣으면 필수, 시행령 제20조제2항 C)")] = None,
        in_kind_restructuring: Annotated[bool, Field(description="2027.1.1. 이후 받는 분만: 법인세법 제18조의4제5항 세 요건을 모두 충족하면 true(100% 익금불산입) — 100% 외국자회사가 100% 외국손자회사 주식 전부를 현물배당, 두 회사가 같은 조세조약 상대국에서 배당기준일 현재 각각 5년 이상 계속 사업, 그 나라가 그 사업구조 변경에 법인세를 과세하지 않거나 이연")] = False,
    ) -> dict:
        """Foreign subsidiary dividends received: 95% participation exemption vs foreign tax credit (외국자회사 수입배당금).
    외국자회사 수입배당금: 익금불산입(법인세법 제18조의4, 2023.1.1. 시행, 지분 10%·해외자원개발 5% 이상 외국자회사 배당의 95% 익금불산입 — 2026.1.1.~2026.12.31. 수령분은 조세특례제한법 제23조의2로 100%) vs 외국납부세액공제(제57조) 판정·계산.
    언제: 외국자회사에서 배당을 받은 내국법인의 익금불산입 적용 여부와 익금불산입 금액·외국납부세액공제를 함께 구할 때.
    입력: 배당 받은 날 → received_on, 지분율 → ownership_ratio, 보유 개월 → held_months,
      배당 총액(원천징수 전) → dividend, 외국 원천징수세액 → foreign_withholding(선택, 기본 0),
      자회사 법인세액·소득금액 → subsidiary_tax·subsidiary_income(간접외국납부세액 계산용, 선택),
      혼성금융상품·특정외국법인 저세율·해외자원개발 여부 → hybrid·cfc_low_tax·resource_development,
      배당간주금액 없는 특정외국법인(2026 특례) → cfc_no_retained_earnings, 차입금 이자·외국자회사 주식 장부가액 일별 합계·자산총액 일별 합계 → borrowing_interest·subsidiary_book_value_daily_sum·total_assets_daily_sum(2026 특례 차감, 선택).
    결과: 제도(익금불산입/외국납부세액공제), 수입배당금액, 익금불산입액, 익금산입액, 직접·간접외국납부세액,
      공제대상 외국법인세액, Gross-up 익금산입, 외국세 손금불산입, 판단·근거·서식.
    지분율 요건은 배당 받은 날 기준(2023.1.1. 이후 10%, 그 전 25%; 해외자원개발 5%). 간접외국납부세액 = 자회사 법인세액 × 수입배당금액 ÷ (자회사 소득금액 − 법인세액), 원 미만 절사. 익금불산입 대상은 제57조제1~6항 적용 안 함(제57조제7항)."""
        return _foreign_subsidiary_dividend_impl(received_on, ownership_ratio, held_months, dividend, foreign_withholding, subsidiary_tax, subsidiary_income, hybrid, cfc_low_tax, resource_development, cfc_no_retained_earnings, borrowing_interest, subsidiary_book_value_daily_sum, total_assets_daily_sum, in_kind_restructuring)

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=["소득세법 시행규칙 별지 제21호서식 — 2027.1.1. 시행본의 서식 내용이 대조일 현재 서식(<개정 2026. 5. 22.>, 제1쪽 집계는 <개정 2026. 3. 20.> 서식과 같음)과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + "). 서식은 신고·제출일로 고르므로 그 뒤 개정 서식은 반영 전",
                         "소득세법 제129조제1항제3호 사업소득 원천징수세율 개정(2027.1.1. 이후 지급분 2%·일부 3%)은 세액 입력값에 반영해 넣음 — 이 도구는 세액을 계산하지 않음(withholding_tax로 계산)"])
    def withholding_return(
        year: Annotated[int, Field(description="귀속연도(2016~2027)")],
        month: Annotated[int, Field(description="귀속월(1~12)", ge=1, le=12)],
        lines: Annotated[list, Field(description="[{코드, 인원, 총지급액, 소득세, 농어촌특별세?, 가산세?, 비거주자?, 메모?}] — 코드: A01 간이세액·A02 중도퇴사·A03 일용근로·A04 연말정산 합계·A05 분납신청·A06 납부금액·A21·A22 퇴직·A25 사업 매월징수·A26 사업 연말정산·A41·A43·A44·A49·A59 인적용역·A42 기타 그 외·A48·A45·A46 연금·A50 이자·A60 배당·A71 금융투자소득(2022.3.18.~2024.12.31. 신고 서식만)·A69·A70·A80 법인원천·A90 수정신고. 신고일의 서식에 없는 칸은 받지 않음. 환급할 세액은 음수. 금액은 원")],
        paid_month: Annotated[int | None, Field(description="지급월(1~12) — 생략하면 귀속월과 같음", ge=1, le=12)] = None,
        prior_unrefunded: Annotated[int, Field(description="전월 미환급세액(원)", ge=0)] = 0,
        prior_refund_claimed: Annotated[int, Field(description="기환급 신청세액(원)", ge=0)] = 0,
        trust_refund: Annotated[int, Field(description="신탁재산(금융회사 등) 환급세액(원)", ge=0)] = 0,
        other_refund: Annotated[int, Field(description="그 밖의 환급세액(원)", ge=0)] = 0,
        refund_claim: Annotated[int, Field(description="환급신청액(원) — 차월이월 환급세액 이내", ge=0)] = 0,
        filed_on: Annotated[str | None, Field(description="신고·제출일(YYYY-MM-DD) — 서식을 고르는 기준. 2026-03-20 이후면 개정 서식(A27 사업소득 연말정산 분납신청·A28 납부금액 허용, 징수세액 가감계 A30 = A25 + A28), 그 전이면 그 신고일에 시행 중인 서식(2016.1.1. 신고분부터 — 2015.3.13.~2025.3.21. 개정 서식). 생략하면 2025년 귀속은 2025.3.21. 서식, 그 밖의 연도는 법정 신고기한(지급월의 다음 달 10일) 신고로 보고 서식을 고름")] = None,
    ) -> dict:
        """Monthly withholding tax status return aggregation by income code (원천징수이행상황신고서).
    원천징수이행상황신고서(소득세법 시행규칙 별지 제21호서식 제1쪽) 집계 — 소득 코드별 인원·총지급액·징수세액을 넣으면 가감계, 총합계, 조정환급, 납부세액을 서식 칸대로 계산. 언제: 한 달치 원천징수 내역을 이행상황신고서로 모으거나, 이미 낸 신고서가 지급 내역과 맞는지 대조할 때.
    입력: 귀속연도·귀속월 → year·month, 지급월 → paid_month, 코드별 줄 → lines, 전월 미환급세액 등 환급 조정 → prior_unrefunded·prior_refund_claimed·trust_refund·other_refund·refund_claim, 신고·제출일 → filed_on.
    서식 선택: 귀속연도가 아니라 신고·제출일 기준(각 개정령 부칙의 서식 적용례). 2016.1.1.~2026.3.19. 신고는 그날 시행 중인 서식의 칸(분납 A05·A06은 2016.2.25.부터, 종교인 A43·A44는 2018.1.1.부터, 가상자산 A49는 2021.3.16.부터, 금융투자소득 A71은 2022.3.18.~2024.12.31., 인적용역 A59는 2023.12.29.부터). 2026.3.20. 이후 신고는 <개정 2026. 3. 20.> 서식 — 사업소득 A27·A28 칸, 징수세액 가감계 A30 = A25 + A28. 2026.5.22. 개정은 제4쪽만이라 제1쪽 집계는 같음.
    계산: 근로·퇴직·사업·기타·연금소득은 가감계(A10·A20·A30·A40·A47) 기준. 환급할 세액은 총합계에 넣지 않고 일반환급으로 모아, 조정대상 환급세액을 납부할 세액에 코드 순서대로 충당한 뒤 남은 금액이 납부세액.
    세액 자체는 계산하지 않음 — 소득별 원천징수세액은 withholding_tax(거주자), nonresident_withholding(비거주자), wage_income_tax 등으로, 가산세는 withholding_late_payment_penalty로 구해 넣는다.
    비거주자 개인의 인적용역·임대·사용료소득은 사업소득 칸(A25)에, 외국법인분은 법인원천 칸(A80)에 합산(줄에 비거주자=true를 주면 안내).
    결과: 귀속·지급연월, 총지급액, 징수세액, 가산세, 당월조정환급세액, 납부세액, 차월이월 환급세액, 계산(코드별 행·환급세액 조정), 판단·근거·주의. export_workbook에 넣으면 '원천 별지21 이행상황신고서' 시트.
    범위 밖: 2016.1.1. 전 신고분, 부표, 반기별 납부, 수정신고서 표기, 지방소득세. 서식 엑셀 시트는 2025.3.21. 서식 신고분만 만듦."""
        from ..engine.calc_withholding_return import withholding_return as _wr
        return _wr(year, month, lines, paid_month, prior_unrefunded, prior_refund_claimed, trust_refund, other_refund, refund_claim, filed_on)

    # ── 도구 2: 해외 파견 인건비 청구 — 원가·정상가격·손금·비과세 ──────────────────────────
    # SPEC_foreign_sub_tools_1110 §2. 근거: 법인세법 제15조·제19조, 시행령 제106조제1항제1호 라목,
    # 국조법 제7조, 소득세법 제12조제3호거목·시행령 제16조제1항제1호.


    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        _V27.same("법인세법", "제15조·제19조"),
        "법인세법 시행령 제19조제3호·제106조제1항제1호 라목 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
        _V27.same("국제조세조정에 관한 법률", "제7조·제9조·제13조") + " — 같은 법 시행령 제22조~제25조도 같음(대통령령 제36128호)",
        "소득세법 제12조제3호 거목·제127조, 시행령 제16조제1항제1호(국외근로 비과세 월 100만원·500만원) — 2027.1.1. 시행본이 대조일 현재 시행본과 같음"
        "(법률 제22151호가 제12조에서 고친 것은 제2호 나목·제3호 머목·처목·제5호뿐, 대조일 " + _V27.VERIFIED_ON_TEXT + ")",
        _V27.LIMIT])
    def expat_cost_recharge(
        year: YEAR_TO_2027,
        items: Annotated[list, Field(description="[{이름?, 급여(연, 원≥0), 사회보험(회사부담, 원≥0 기본 0), 체재비(원≥0 기본 0), "
                                             "귀속:'본사'|'현지법인'|'공통'(필수), 공통비율(현지법인 몫, 0~1, 공통일 때 필수), "
                                             "마크업(소수 기본 0.05), 청구액(실제 청구, 원≥0 기본 0), "
                                             "국외근로_개월(0~12 기본 0), 국외근로_유형:'일반'|'건설·선박'(기본 '일반'), "
                                             "거주자(bool 기본 True), 완전자회사(bool, 100% 직접·간접 출자 현지법인 파견), "
                                             "현지법인_지급인건비(해외출자법인이 그 임직원에게 지급한 인건비, 원≥0), "
                                             "내국법인_지급인건비(원≥0, 기본 급여+사회보험+체재비), "
                                             "근로소득_원천징수(bool, 소득세법 제127조제1항 — 2024 사업연도부터 요건)} — "
                                             "마지막 네 개는 법인세법 시행령 제19조제3호 파견 인건비 손비 특례 판정용(선택)]")],
        sme_or_midsize: Annotated[bool | None, Field(description="중소기업·중견기업 여부(선택) — 2020~2023 사업연도의 시행령 제19조제3호 특례는 중소·중견만")] = None,
    ) -> dict:
        """Expatriate cost recharge to overseas subsidiary with markup, deductibility, exemption (해외 파견 인건비).
    해외 파견 인건비 청구액·손금·비과세 계산. 언제: 해외 현지법인에 파견한 직원의 인건비를 본사가 현지법인에 청구(정상가격 마크업 포함)할 때,
    청구액에 따른 본사 손금·손금불산입·정상가격 조정 익금산입과 근로자 국외근로 비과세(월 100만원, 건설·선박은 2023년까지 300만원·2024년부터 500만원)를 함께 구할 때.
    입력: year — 사업연도(2016~2027). items — 항목별 [이름, 급여, 사회보험, 체재비, 귀속(본사/현지법인/공통),
      공통비율(공통일 때), 마크업, 청구액, 국외근로_개월, 국외근로_유형, 거주자].
    결과: 합계·항목별(원가, 현지법인 귀속원가, 정상청구액, 청구액, 미청구, 본사 손금, 본사 손금불산입,
      소득처분, 정상가격 조정 익금산입, 근로자 비과세), 판단·근거."""
        r = C.expat_cost_recharge({"year": year, "items": items, "sme_or_midsize": sme_or_midsize})
        if "error" in r:
            return r
        세무조정, 주의 = [], list(r.get("주의") or [])
        for it in r["결과"].get("항목별") or []:
            if it.get("본사_손금불산입"):
                처분 = str(it.get("소득처분") or "")
                세무조정.append(_adj(f"{it.get('이름', '')} 인건비(현지법인 귀속분)", "손금불산입", it["본사_손금불산입"], 처분.split("(")[0].strip() or "기타소득",
                                   "법인세법 제19조, 시행령 제106조①1호 라목"))
            if it.get("정상가격_조정_익금산입"):
                세무조정.append(_adj(f"{it.get('이름', '')} 인건비 청구 정상가격 조정", "익금산입", it["정상가격_조정_익금산입"], _TP_DISP,
                                   ("국제조세조정에 관한 법률 제7조, " if tp_era.era(year) == tp_era.ERA_NEW else "구 국제조세조정에 관한 법률 제4조, ") + _tp_disp(year)[0]))
        if any(a["소득처분"] == _TP_DISP for a in 세무조정):
            주의.append(_tp_disp(year)[1])
        return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 세무조정=세무조정, **({"주의": 주의} if 주의 else {}))

    # ── 도구 3: 외감·외부세무조정·국제거래 자료 제출 의무 판정 ─────────────────────────────
    # SPEC_foreign_sub_tools_1110 §3. 근거: 외감법 제4조·시행령 제5조, 법인세법 제60조제9항·시행령 제97조의2,
    # 국조법 제16조·시행령 제34조·제36조, 제58조.


    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        _V27.no_pending("주식회사 등의 외부감사에 관한 법률", "제4조"),
        _V27.no_pending("주식회사 등의 외부감사에 관한 법률 시행령", "제5조"),
        _V27.same("법인세법", "제60조제9항"),
        "법인세법 시행령 제97조의2 — 2027.1.1. 기준으로 조회한 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
        _V27.same("국제조세조정에 관한 법률", "제16조·제58조제1항"),
        _V27.no_pending("국제조세조정에 관한 법률 시행령", "제34조·제36조")])
    def corporate_filing_obligations(
        year: YEAR_TO_2027,
        corp_type: Annotated[str, Field(description="법인 유형('주식회사'|'유한회사', 기본 '주식회사')")] = "주식회사",
        revenue: Annotated[int, Field(description="당기 수입금액(원)")] = 0,
        revenue_prev: Annotated[int, Field(description="직전 사업연도 수입금액(원) — 외부감사 매출액 기준, 외부세무조정 제1~3호 기준")] = 0,
        assets: Annotated[int, Field(description="직전 사업연도 말 자산총액(원) — 외부감사 판정 기준")] = 0,
        liabilities: Annotated[int, Field(description="직전 사업연도 말 부채총액(원) — 외부감사 판정 기준")] = 0,
        employees: Annotated[int, Field(description="직전 사업연도 말 종업원 수(명) — 외부감사 판정 기준")] = 0,
        members: Annotated[int | None, Field(description="유한회사 직전 사업연도 말 사원 수(명, 선택)")] = None,
        listed: Annotated[bool, Field(description="주권상장법인(또는 해당·다음 사업연도에 상장하려는 회사) 여부")] = False,
        established_on: Annotated[str | None, Field(description="설립일(YYYY-MM-DD, 선택)")] = None,
        foreign_subsidiary: Annotated[bool, Field(description="지분 10% 이상 외국자회사 보유 여부")] = False,
        foreign_branch: Annotated[bool, Field(description="국외사업장 보유 여부")] = False,
        tax_incentive: Annotated[bool, Field(description="조세특례제한법 특례 적용 여부")] = False,
        reserve_balance: Annotated[int, Field(description="준비금 잔액(원, 기본 0)")] = 0,
        assessed: Annotated[bool, Field(description="법인세 결정·경정 여부")] = False,
        merger_within_3y: Annotated[bool, Field(description="3년 내 합병·분할 여부")] = False,
        foreign_direct_investment: Annotated[bool, Field(description="해외직접투자 해당 여부")] = False,
        related_goods: Annotated[int, Field(description="국외특수관계인 재화 거래 합계(원, 기본 0)")] = 0,
        related_services: Annotated[int, Field(description="국외특수관계인 용역 거래 합계(원, 기본 0)")] = 0,
        related_intangibles: Annotated[int, Field(description="국외특수관계인 무형재산 거래 합계(원, 기본 0)")] = 0,
        party_max_goods: Annotated[int, Field(description="국외특수관계인별 재화 최대 거래(원, 기본 0)")] = 0,
        party_max_services: Annotated[int, Field(description="국외특수관계인별 용역 최대 거래(원, 기본 0)")] = 0,
        party_max_intangibles: Annotated[int, Field(description="국외특수관계인별 무형재산 최대 거래(원, 기본 0)")] = 0,
        fy_start: Annotated[str | None, Field(description="사업연도 개시일 YYYY-MM-DD(선택, 생략하면 year-01-01) — 외부감사 신기준(2019.11.1. 이후 시작 사업연도) 판정")] = None,
        fy_end: Annotated[str | None, Field(description="사업연도 종료일 YYYY-MM-DD(선택, 생략하면 year-12-31) — 국제거래명세서·해외현지법인 자료 제출기한 계산")] = None,
        third_party_goods: Annotated[int, Field(description="국외특수관계 없는 자와의 국제거래 중 재화거래 금액(원, 기본 0) — 정상가격 산출방법 신고서 면제 가목(전체 50억)에만 더함", ge=0)] = 0,
        third_party_services: Annotated[int, Field(description="국외특수관계 없는 자와의 국제거래 중 용역거래 금액(원, 기본 0) — 같은 가목(전체 10억)에만 더함", ge=0)] = 0,
        third_party_intangibles: Annotated[int, Field(description="국외특수관계 없는 자와의 국제거래 중 무형자산거래 금액(원, 기본 0) — 2023년 이후 개시 과세연도의 같은 가목(전체 10억)에만 더함", ge=0)] = 0,
    ) -> dict:
        """External audit and external tax adjustment obligations plus transfer pricing filing duties (외부감사·외부세무조정 의무).
    언제: 법인의 외부감사·외부세무조정·국제거래 및 해외투자 자료 제출 의무를 함께 확인할 때.
    입력: 2016~2027년 개시 사업연도. 외부감사 규모는 직전 연도 기준이며 2019.10.31. 전 개시분은 구 기준이다. 비역년은 개시·종료일을 넣고 국제거래는 2023년부터 무형자산을 별도 구분한다."""
        r = C.corporate_filing_obligations({
            "year": year, "corp_type": corp_type,
            "revenue": revenue, "revenue_prev": revenue_prev,
            "assets": assets, "liabilities": liabilities, "employees": employees,
            "members": members, "established_on": established_on, "listed": listed,
            "foreign_subsidiary": foreign_subsidiary, "foreign_branch": foreign_branch,
            "tax_incentive": tax_incentive, "reserve_balance": reserve_balance,
            "assessed": assessed, "merger_within_3y": merger_within_3y,
            "foreign_direct_investment": foreign_direct_investment,
            "related_goods": related_goods, "related_services": related_services,
            "related_intangibles": related_intangibles,
            "party_max_goods": party_max_goods, "party_max_services": party_max_services,
            "party_max_intangibles": party_max_intangibles,
            "fy_start": fy_start, "fy_end": fy_end,
            "third_party_goods": third_party_goods, "third_party_services": third_party_services,
            "third_party_intangibles": third_party_intangibles,
        })
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), **{k: r[k] for k in ("사업연도", "주의") if k in r})

    # ── 도구: 해외직접투자 외국환 신고·사후보고·청산 판정 ─────────────────────────────────────
    # SPEC_fx_reporting_1110. 근거: 외국환거래법 제18조, 시행령 제8조, 외국환거래규정 제9-5조·제9-6조·제9-9조, 국조법 제58조.

    @mcp.tool(annotations=CALC)
    @_guard
    def foreign_exchange_reporting(
        event: Annotated[str, Field(description="이벤트 종류: '신설출자'|'증액출자'|'지분양수'|'유보금증자'|'금전대여'|'임원파견'|'지점설치'|'지분매각'|'청산'|'내용변경'")],
        ownership_ratio_after: Annotated[float | None, Field(description="출자 후 소유 비율(소수, 선택)")] = None,
        loan_term_months: Annotated[int | None, Field(description="금전대여 기간(개월, 선택)")] = None,
        amount_usd: Annotated[float, Field(description="이번 건 금액(USD, ≥0)")] = 0,
        cumulative_usd: Annotated[float | None, Field(description="누적 투자금액 합계(USD, 선택, 기본 amount_usd)")] = None,
        main_bank_type: Annotated[str, Field(description="신고기관: '주채권은행'|'여신최다은행'|'지정은행'(기본 '지정은행')")] = "지정은행",
        financial_business: Annotated[bool, Field(description="금융·보험업 여부(기본 False)")] = False,
        event_date: Annotated[str, Field(description="이벤트 날짜(YYYY-MM-DD, 필수)")] = "",
        fiscal_year_end: Annotated[str | None, Field(description="사업연도 종료일(YYYY-MM-DD, 선택, 기본 event_date 연도 12-31)")] = None,
        counterparty_resident: Annotated[bool, Field(description="지분양수·지분매각 상대가 거주자 여부(기본 False)")] = False,
        paid_in: Annotated[bool, Field(description="납입·대여 실행 여부(기본 True)")] = True,
        recovered_usd: Annotated[float | None, Field(description="청산 시 회수액(USD, 선택)")] = None,
        largest_shareholder: Annotated[bool | None, Field(description="유보금증자에서 거주자가 그 외국법인의 최대주주인지 — 2019.5.2.까지는 최대주주가 아닌 경우만 사후보고")] = None,
    ) -> dict:
        """Overseas direct investment foreign exchange reporting, post-reporting and liquidation (해외직접투자 외국환 신고).
    언제: 해외직접투자 출자·대여·지분양수·매각·청산 등 사건별 외국환 신고와 사후보고 기한을 구할 때.
    입력: 사건일(2016~2027), 투자 후 지분율, 거래·누적 금액(미 달러)을 넣는다. 거래일에 따라 사전·사후 신고와 금액 기준이 달라진다."""
        # 허용값 검증 — 엔진의 목록을 그대로 씀(중복 정의 금지)
        if event not in F._EVENT_TYPES:
            return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"event='{event}' 은(는) 허용값이 아님"],
                    "허용값": {"event": sorted(F._EVENT_TYPES)}})
        
        r = F.foreign_exchange_reporting(
            event=event,
            ownership_ratio_after=ownership_ratio_after,
            loan_term_months=loan_term_months,
            amount_usd=amount_usd,
            cumulative_usd=cumulative_usd,
            main_bank_type=main_bank_type,
            financial_business=financial_business,
            event_date=event_date,
            fiscal_year_end=cast(str, fiscal_year_end),
            counterparty_resident=counterparty_resident,
            paid_in=paid_in,
            recovered_usd=recovered_usd,
            largest_shareholder=largest_shareholder,
        )
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 주의=r.get("주의", []))

    # ── 도구: 개인 외국납부세액공제 (소득세법 제57조, 영 제117조) ──────────────────────
    # SPEC_batch0300_1110. 근거: 소득세법 제57조(1항·2항), 시행령 제117조(1항·2항·7항).

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[_V27.same("소득세법", "제57조제1항·제2항(외국납부세액공제·10년 이월)"),
                         "소득세법 시행령 제117조 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")"])
    def individual_foreign_tax_credit(
        year: YEAR_TO_2027,
        calculated_tax: WON,
        total_income: WON,
        countries: Annotated[list, Field(description="[{country, foreign_income, foreign_tax, treaty_rate?, gross_amount?, russia_override?}] — "
                                                 "foreign_income: 국외원천소득(대응비용 차감 후, 원), foreign_tax: 외국소득세액(가산세 제외, 원), "
                                                 "treaty_rate: 조약 제한세율(선택, 소수), gross_amount: 조약 제한세율 적용 대상 총액(원, 선택), "
                                                 "russia_override: 러시아 조약 초과분 포함 여부(선택 bool — 2023.8.8. 이후 납부분만, 대통령령 제34265호 부칙 제9조), "
                                                 "tax_paid_on: 외국소득세 납부일 YYYY-MM-DD(russia_override일 때, 2022·2023년 귀속은 필수)")],
        income_kind: Annotated[str, Field(description="소득 종류: '종합'(기본) | '퇴직'")] = "종합",
        carryforward: Annotated[list | None, Field(description="[{country, year, amount}] 이월된 미공제 외국소득세액 — 종합소득만 지원")] = None,
    ) -> dict:
        """Individual foreign tax credit for residents under income tax (거주자 외국납부세액공제).
    거주자 외국납부세액공제(소득세법 제57조(1항·2항), 시행령 제117조(1항·2항·7항)).

    언제: 거주자가 국외원천소득에 대해 외국에 납부한 세액이 있을 때 종합소득 또는 퇴직소득
    산출세액에서 국가별 한도 이내로 공제하고, 한도 초과분은 이월 가능 여부와 이월기간을 계산한다.
    입력:
      year — 귀속연도(2016~2027).
      calculated_tax — 종합소득산출세액 또는 퇴직소득산출세액(원, A).
      total_income — 종합소득금액 또는 퇴직소득금액(원, C). 0이면 오류.
      countries — [{country, foreign_income, foreign_tax, treaty_rate?, gross_amount?, russia_override?}].
      income_kind — '종합'(기본) | '퇴직'.
      carryforward — [{country, year, amount}] (종합소득만, 이월된 미공제 외국소득세액). 이월공제기간은 2020년 과세기간까지 5년, 2021년부터 10년(2015년 이전 발생분은 2021년부터 기간 경과).
    결과: 외국납부세액공제액·공제한도_합계·이월액·이월기간경과분·국가별 내역·산식.
    주의: 외국납부세액공제신청서를 확정신고 때 제출(영 제117조(3항)), 국외원천소득은 대응비용을 뺀 금액(영 제117조(2항)).
    """
        r = B.individual_foreign_tax_credit(
            year=year, calculated_tax=calculated_tax, total_income=total_income,
            countries=countries, income_kind=income_kind, carryforward=carryforward,
        )
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 주의=r.get("주의", []), 판단=r.get("판단", []))

    # ── 도구: 해외금융계좌 신고의무·과태료 판정 (국조법 제53조·제54조·제90조) ──────────────
    # SPEC_batch0300_1110. 근거: 국조법 제53조①②·제54조·제90조①②, 영 제92조③·제93조①·제94조·제147조①②④.

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        _V27.same("국제조세조정에 관한 법률", "제52조~제54조·제90조"),
        _V27.no_pending("국제조세조정에 관한 법률 시행령", "제92조~제94조·제147조"),
        "국제조세조정에 관한 법률 제91조제4항(해외신탁명세 과태료) — 제90조(해외금융계좌 신고의무 불이행) 과태료 부과대상 금액에 포함된 해외신탁재산을 제외하고 한도를 10억원으로 개정"
        "(법률 제22146호, 부칙 제4조: 시행 전 위반행위는 종전 규정, 대조일 " + _V27.VERIFIED_ON_TEXT + ") — 이 도구가 계산하는 제90조 과태료 산식은 그대로"])
    def overseas_account_reporting(
        year: YEAR_TO_2027,
        month_end_totals_krw: Annotated[list | None, Field(description="1~12월 말일 합산 잔액(원) 목록, 길이 12 — 호출자가 영 제93조(1항) 방법으로 환산한 값")] = None,
        accounts: Annotated[list | None, Field(description="[{name, month_end_krw: 길이 12}] — 월별 합산(둘 다 주면 오류, 둘 다 없어도 오류)")] = None,
        holder: Annotated[Literal["거주자", "내국법인"], Field(description="'거주자'(기본) | '내국법인'")] = "거주자",
        foreigner_resident_years_in_korea_last10: Annotated[int | None, Field(description="외국인 거주자로서 최근 10년 중 국내 주소·거소 기간(년). 5 이하면 면제")] = None,
        overseas_korean_days_in_korea: Annotated[int | None, Field(description="재외국민의 국내 거소 일수 — 2019년 보유분부터 신고대상 연도 종료일 1년 전부터, 2018년까지는 2년 전부터의 합계. 2024년까지 183일 이하, 2025년부터 182일 이하면 면제")] = None,
        treaty_resident_of_other_country: Annotated[bool, Field(description="조세조약상 상대국 거주자면 면제")] = False,
        reported_amount_krw: Annotated[int, Field(description="기한 내 신고한 금액(과소신고 계산용, 기본 0 = 미신고)")] = 0,
        corrected_on: Annotated[str | None, Field(description="수정신고일(YYYY-MM-DD — 기한 후 감경표 적용)")] = None,
        unexplained_amount_krw: Annotated[int | None, Field(description="소명 불이행 과태료 계산용 금액(원, 선택)")] = None,
        assessed_on: Annotated[str | None, Field(description="과태료 부과일(YYYY-MM-DD, 선택). 생략하면 지금 부과하는 것으로 보아 2025.2.28. 개정 기준(10%, 10억원 한도, 소명 불이행 10%). 2025.2.28. 전이면 종전 누진표와 소명 불이행 20%, 2021.2.17. 전이면 구 시행령 제51조 누진표(20억원 한도 없음). 2016.1.1. 이후")] = None,
    ) -> dict:
        """Overseas financial account reporting duty and administrative fine (해외금융계좌 신고).
    해외금융계좌 신고의무·과태료 판정(국조법 제53조(1항·2항)·제54조·제90조(1항·2항), 시행령 제92조(3항)·제93조(1항)·제94조·제147조(1항·2항·4항)).

    언제: 거주자·내국법인이 보유한 해외금융계좌 매월 말일 잔액 합계가 기준금액(2018년 보유분부터 5억 원, 2017년까지 10억 원)을 초과하는지,
    신고의무 유무·기한, 미신고·과소신고 과태료, 수정신고 감경, 소명 불이행 과태료를 계산한다.
    입력:
      year — 신고대상 연도(2016~2027).
      month_end_totals_krw — 1~12월 말일 합산 잔액(원) 목록(길이 12). 또는 accounts.
      accounts — [{name, month_end_krw: 길이 12}] (둘 다 주면 오류, 둘 다 없어도 오류).
      holder — '거주자'(기본) | '내국법인'.
      foreigner_resident_years_in_korea_last10 — 외국인 거주자 최근 10년 국내 주소·거소 기간(년). 5 이하면 면제.
      overseas_korean_days_in_korea — 재외국민 국내 거소 일수. 2024년 보유분까지 183일 이하, 2025년부터 182일 이하면 면제(2018년까지는 2년 전부터의 일수).
      treaty_resident_of_other_country — 조세조약상 상대국 거주자면 면제.
      reported_amount_krw — 기한 내 신고한 금액(기본 0 = 미신고).
      corrected_on — 수정신고일(YYYY-MM-DD).
      unexplained_amount_krw — 소명 불이행 과태료 계산용 금액(원, 선택).
      assessed_on — 과태료 부과일(선택). 과태료 기준은 보유연도가 아니라 부과일로 갈린다: 2025.2.28. 이후 부과분은 10%·10억원 한도·소명 불이행 10%, 그 전은 누진표·소명 불이행 20%(2021.2.17. 전 부과분은 구 시행령 제51조 — 20억원 한도 없음).
    결과: 신고의무·최고잔액·최고잔액_월·신고기한·위반금액·과태료·과태료_범위·감경비율·감경후_과태료·소명불이행_과태료·면제사유.
    판단: 실질적 소유자 안내 — 명의와 무관하게 사실상 관리하는 자가 보유자(영 제94조(1항)),
    내국인이 의결권 100% 직·간접 보유한 외국법인 계좌는 비조약국이면 실질적 소유자(영 제94조(2항)),
    공동명의자는 각자 전체 잔액 보유로 봄(제53조(2항2호)).
    주의: 신고기한(다음 해 6.30.)이 토·일·공휴일·대체공휴일이면 그 다음 날로 미뤄 내고 이월 전 날짜도 함께 냄(국세기본법 제5조제1항), 기한 후 신고 감경은 영 제147조(4항2호) 표 확인.
    """
        # 그 해 계좌 잔액은 그 해가 끝난 뒤 다음 해 6월에 신고한다(법 제53조제1항) — 수정신고일·과태료 부과일이 신고대상 연도 안이면 서로 맞지 않는 입력(0.59.1)
        for _n, _v in (("corrected_on", corrected_on), ("assessed_on", assessed_on)):
            if _v:
                _chk.need(_chk.to_date(_n, _v).year > year,
                          f"{_n}={_v} — 신고대상 연도 year={year} 안의 날짜. 그 해 잔액은 다음 해 6월에 신고하므로 수정신고·과태료 부과는 {year + 1}년 이후 — 날짜나 year를 확인하세요")
        r = B.overseas_account_reporting(
            year=year, month_end_totals_krw=month_end_totals_krw, accounts=accounts,
            holder=holder, foreigner_resident_years_in_korea_last10=foreigner_resident_years_in_korea_last10,
            overseas_korean_days_in_korea=overseas_korean_days_in_korea,
            treaty_resident_of_other_country=treaty_resident_of_other_country,
            reported_amount_krw=reported_amount_krw, corrected_on=corrected_on,
            unexplained_amount_krw=unexplained_amount_krw,
            assessed_on=assessed_on,
        )
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 주의=r.get("주의", []))

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=_CFC_2027)
    def cfc_deemed_dividend(
        year: Annotated[int, Field(description="특정외국법인 사업연도 개시일이 속하는 연도(2016~2027)")],
        pretax_incomes: Annotated[list, Field(description="최근 3개 사업연도 이내 조정 후 세전이익(원) 목록, 길이 1~3 — 음수(결손)는 0으로 봄(영 제61조)")],
        taxes_paid: Annotated[list, Field(description="pretax_incomes와 같은 길이 실제 부담 세액(원, 0 이상; 거주지국 외 납부세액·이월결손금 공제 감소세액 포함 — 영 제62조)")],
        ownership_chains: Annotated[list, Field(description="내국인에서 특정외국법인까지 단계별 보유비율 목록의 목록 — 각 줄 곱의 합 = 보유비율(영 제67조), 합 1 초과면 오류")],
        ownership_with_related_ratio: Annotated[float | None, Field(description="10% 판정용 비율(특수관계인 직접 보유분 포함 — 법 제27조2호). 없으면 보유비율과 같음")] = None,
        related_party: Annotated[bool, Field(description="특수관계 요건(법 제27조2호), 기본 True")] = True,
        months: Annotated[int, Field(description="사업연도 개월 수(1~12), 기본 12")] = 12,
        fy_end: Annotated[str | None, Field(description="특정외국법인 사업연도 종료일(YYYY-MM-DD, 선택)")] = None,
        distributable: Annotated[dict | None, Field(description="dict: unappropriated_retained_earnings(처분 전 이익잉여금)·dividends·bonuses_and_outflows·mandatory_reserves·previously_taxed_undistributed·pre_cfc_earnings_undistributed·unrealized_stock_gains(각 원, 0 이상, 없으면 0)")] = None,
        fixed_facility_active_business: Annotated[bool, Field(description="고정 시설을 두고 스스로 관리·운영하며 그 나라에서 주로 사업(법 제28조2호), 기본 False")] = False,
        holding_company_exemption: Annotated[bool, Field(description="해외지주회사 요건(법 제28조3호) — 호출자 판정, 기본 False")] = False,
        listed_industry: Annotated[str | None, Field(description="허용 업종명 — 다음 중 하나를 글자 그대로(선택): 도매업 / 금융 및 보험업 / 부동산업 / 전문·과학·기술 서비스업 / 사업시설관리·사업지원·임대서비스업")] = None,
        listed_industry_share: Annotated[float | None, Field(description="그 업종 수입금액 비중(0~1, 선택)")] = None,
        listed_industry_related_share: Annotated[float | None, Field(description="그 업종 거래 중 특수관계자 비중(0~1, 선택)")] = None,
        same_country_unrelated_sales_share: Annotated[float | None, Field(description="도매업의 같은 국가등 비특수관계자 판매 비중(0~1, 선택 — 영 제65조)")] = None,
        passive_main_business: Annotated[bool, Field(description="주식·채권 보유, 지식재산 제공, 선박·항공기·장비 임대, 투자신탁·기금 투자가 총 수입금액 50% 초과(법 제29조2호, 영 제65조3호), 기본 False")] = False,
        passive_income: Annotated[int | None, Field(description="수동소득 합계(원, 선택)")] = None,
        passive_excluded_dividends: Annotated[int | None, Field(description="수동소득에서 빼는 배당금(영 제65조4호 단서, 선택)")] = None,
        total_revenue: Annotated[int | None, Field(description="총 수입금액(원, 선택)")] = None,
        current_year_income: Annotated[int | None, Field(description="해당 사업연도 실제발생소득(원, 선택) — 2021 사업연도까지 2억원 적용배제 판정용(없으면 pretax_incomes 첫 값). "
                                                                   "2022 사업연도부터는 영 제61조제1항 3년 연평균으로 판정해 쓰지 않음")] = None,
        filing_date: Annotated[str | None, Field(description="이 배당간주금액을 익금에 넣는 과세연도의 과세표준·세액 신고일(YYYY-MM-DD, 선택). 2027.1.1. 이후 신고분부터 저세율 기준이 "
                                                             "'실제발생소득의 15% 미만'(2026.12.22. 개정, 법률 제22146호 부칙 제2조) — 2025·2026 개시 사업연도분에서 두 기준의 판정이 갈리면 필요")] = None,
    ) -> dict:
        """CFC deemed dividend of retained earnings of low-tax foreign subsidiaries (특정외국법인 배당간주).
    언제: 저세율국 자회사·해외 지주회사의 유보소득 배당간주액을 구할 때.
    입력: year는 특정외국법인 사업연도 개시연도(2016~2027). 같은 기간의 조정 후 세전이익과 실제 부담세액을 짝지어 넣고, 특수관계인 포함 판정 지분과 배당 계산 지분을 구분한다.
    저세율 기준: 2022 개시 사업연도부터 법인세 최고세율의 70% 이하, 2027.1.1. 이후 신고분부터 실제발생소득의 15% 미만(신고일 → filing_date)."""
        return _cfc_deemed_dividend_impl(year, pretax_incomes, taxes_paid, ownership_chains, ownership_with_related_ratio, related_party, months, fy_end, distributable, fixed_facility_active_business, holding_company_exemption, listed_industry, listed_industry_share, listed_industry_related_share, same_country_unrelated_sales_share, passive_main_business, passive_income, passive_excluded_dividends, total_revenue, current_year_income, filing_date)

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        _V27.same("국제조세조정에 관한 법률", "제32조제1항·제33조"),
        _V27.no_pending("국제조세조정에 관한 법률 시행령", "제68조·제69조"),
        "법인세법 제18조의4 — 제3항·제4항은 같고 제5항(완전 외국자회사의 외국손자회사 주식 현물배당 100분의 100 익금불산입)이 신설됨"
        "(법률 제22148호 부칙 제4조: 2027.1.1. 이후 받는 수입배당금액부터, 대조일 " + _V27.VERIFIED_ON_TEXT + ") — 이 도구는 제5항을 판정하지 않음"])
    def cfc_actual_dividend(year: Annotated[int, Field(description="실제 배당을 받은 과세연도(2016~2027)")],
                            actual_dividend: Annotated[int, Field(description="특정외국법인(또는 중간외국법인)에서 실제로 받은 배당액(원, 손익 귀속시기 환율로 환산). 의제배당 포함", ge=0)],
                            ledger: Annotated[list[dict], Field(description="이미 익금에 넣은 배당간주금액 [{year: 익금 귀속 과세연도, amount: 배당간주금액, used: 이미 실제 배당으로 소진한 금액}] — cfc_deemed_dividend 결과의 배당간주금액·익금귀속_과세연도")],
                            intermediate: Annotated[dict | None, Field(description="중간외국법인을 거쳐 받은 배당이면 {cfc_to_intermediate: [{amount: 특정외국법인→중간외국법인 실제 배당액, ratio: 그 당시 내국인의 중간외국법인 보유비율}], prior_excluded: 과거 익금불산입액}")] = None,
                            entity: Annotated[Literal["법인", "개인"], Field(description="받는 내국인 — 법인(익금불산입) 또는 개인(배당소득 아님)")] = "법인",
                            cfc_name: Annotated[str | None, Field(description="특정외국법인 이름(세무조정 과목에 씀)")] = None) -> dict:
        """CFC actual dividend exclusion of previously taxed deemed dividend (특정외국법인 실제 배당).
    특정외국법인 실제 배당의 익금불산입 — 배당간주로 이미 과세된 유보소득을 나중에 실제로 배당받을 때, 그 금액을 익금(개인은 배당소득)에서 뺀다. 언제: 배당간주(cfc_deemed_dividend)로 익금산입한 뒤 그 특정외국법인에서 실제 배당을 받았을 때.
    입력: 받은 과세연도 → year, 실제 배당액 → actual_dividend, 배당간주 원장 → ledger, 중간외국법인 경유 → intermediate, 법인·개인 → entity, 법인 이름 → cfc_name.
    계산: 익금불산입 = min(실제 배당액, 배당간주금액 중 아직 소진하지 않은 금액) — 배당 가능한 유보소득이 발생한 순서대로 소진. 중간외국법인 경유면 한도 = Σ(특정외국법인→중간외국법인 실제 배당 × 당시 보유비율) − 과거 익금불산입액.
    결과: 익금불산입, 일반배당(나머지), 소진 내역, 원장 갱신(다음 호출의 ledger), 세무조정(익금불산입·△유보 — income_adjustment_total·export_workbook에 넣음), 판단·근거·주의.
    근거(받은 과세연도별): 2016~2019 구 국조법 제20조제1항(이월익금)·구 시행령 제36조의6, 2020 구 법 제19조의2제1항·구 시행령 제35조, 2021~ 법 제32조제1항·시행령 제68조. 2023년부터 법인세법 제18조의4제3항(95% 익금불산입 미적용) 안내."""
        r = CFF.actual_dividend(year, actual_dividend, ledger, intermediate, entity, cfc_name)
        if "error" in r:
            return r
        res = dict(r["결과"]); 세무조정 = [_adj(x["구분"], x["조정"], x["금액"], x["소득처분"], x["근거"]) for x in res.pop("세무조정")]
        return _ok(res, r["근거"], 세무조정=세무조정, 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        _V27.same("국제조세조정에 관한 법률", "제32조제2항"),
        "소득세법 제94조제1항제3호 — 각 목 외의 부분 후단 신설(자기주식등 취득으로 인한 양도는 의제배당으로 보지 않는 경우로 한정)과 가목2) 단서 문구 개정, 다목은 같음"
        "(법률 제22151호, 대조일 " + _V27.VERIFIED_ON_TEXT + ")",
        "법인세법 제16조제1항제1호의2 신설(자기주식등 취득 의제배당 — 법률 제22148호 부칙 제2조: 2027.1.1. 이후 취득분부터) — 이 도구는 양도로 보는 경우만 계산"])
    def cfc_share_disposal(year: Annotated[int, Field(description="특정외국법인 주식을 양도한 과세연도(2016~2027)")],
                           deemed_total: Annotated[int, Field(description="양도한 주식에 대한 배당간주금액 합계(원)", ge=0)],
                           actual_paid: Annotated[int, Field(description="그 양도한 주식에 대하여 실제로 배당한 금액(원)", ge=0)],
                           gain: Annotated[int, Field(description="해당 주식의 양도차익(원, 차손이면 음수)")],
                           entity: Annotated[Literal["법인", "개인"], Field(description="양도한 내국인 — 법인 또는 개인")] = "법인",
                           sold_ratio: Annotated[float | None, Field(description="deemed_total·actual_paid가 보유 주식 전체 기준일 때 양도한 비율(0~1) — 주면 그 비율로 나눔(이 도구의 가정)")] = None,
                           cfc_name: Annotated[str | None, Field(description="특정외국법인 이름(세무조정 과목에 씀)")] = None) -> dict:
        """CFC share disposal exclusion of undistributed deemed dividend (특정외국법인 주식 양도).
    특정외국법인 주식 양도 때 배당간주 미배당분의 익금불산입 — 배당간주로 과세됐지만 아직 실제로 배당받지 않은 금액을 양도차익 한도로 익금(개인은 양도소득)에서 뺀다. 언제: 배당간주로 익금산입한 특정외국법인의 주식을 팔 때.
    입력: 양도 과세연도 → year, 양도 주식분 배당간주금액 합계 → deemed_total, 그 주식의 실제 배당액 → actual_paid, 양도차익 → gain, 법인·개인 → entity, 일부 양도 비율 → sold_ratio.
    계산: (양도한 주식에 대한 배당간주금액 합계 − 그 주식에 실제로 배당한 금액), 0 이하는 0, 양도차익 한도.
    결과: 익금불산입(법인)·양도소득 제외(개인), 계산 전 금액, 양도차익 한도, 세무조정(익금불산입·△유보), 판단·근거·주의.
    근거(양도 과세연도별): 2016~2019 구 국조법 제20조제2항, 2020 구 법 제19조의2제2항, 2021~ 법 제32조제2항."""
        r = CFF.share_disposal(year, deemed_total, actual_paid, gain, entity, sold_ratio, cfc_name)
        if "error" in r:
            return r
        res = dict(r["결과"]); 세무조정 = [_adj(x["구분"], x["조정"], x["금액"], x["소득처분"], x["근거"]) for x in res.pop("세무조정")]
        return _ok(res, r["근거"], 세무조정=세무조정, 판단=r["판단"], 단계별_계산=r["단계별_계산"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        _V27.same("국제조세조정에 관한 법률", "제58조제1항·제91조제1항"),
        _V27.no_pending("국제조세조정에 관한 법률 시행령", "제98조"),
        _V27.no_pending("국제조세조정에 관한 법률 시행규칙", "별지 제47호·제48호서식"),
        "국제조세조정에 관한 법률 제91조제4항(해외신탁명세 과태료) — 한도 1억원 → 10억원, 제90조 과태료 부과대상 금액에 포함된 해외신탁재산 제외로 개정"
        "(법률 제22146호, 부칙 제4조: 시행 전 위반행위는 종전 규정, 대조일 " + _V27.VERIFIED_ON_TEXT + ") — 이 도구는 해외신탁명세·과태료를 계산하지 않음"])
    def overseas_subsidiary_statement(
        year: Annotated[int, Field(description="거주자 과세기간 또는 모법인 사업연도 개시연도(2016~2027). 2020년까지 개시분은 종전 제출기한이 2021.1.1. 전에 지났으면 구 법인세법 제121조의2·구 소득세법 제165조의2로 판정")],
        filer: Annotated[Literal["법인", "개인"], Field(description="제출인 — 법인(내국법인) 또는 개인(거주자). 손실거래명세서 금액 기준이 다름")] = "법인",
        fy_end: Annotated[str | None, Field(description="모법인 사업연도(거주자 과세기간) 종료일 YYYY-MM-DD — 없으면 year-12-31. 제출기한 계산용")] = None,
        subsidiary: Annotated[dict | None, Field(description="해외현지법인 기본사항(서식 문구용, 선택): name(영문 전체 이름)·country(거주지국)·industry(업종)·industry_code(기준경비율 코드)·investment_date(투자일 YYYY-MM-DD)·local_id(해외현지기업 고유번호)·tin(현지납세자번호)·address(소재지)·fiscal_year(현지법인 사업연도 표기)·fx_bs(재무상태표 적용환율 표기)·fx_pl(손익 적용환율 표기)·shares(주식 수)·dividend_income(배당금수입)·loan_interest(대부수입이자)")] = None,
        ownership_direct: Annotated[float, Field(description="해외현지법인 발행주식 총수(출자총액) 중 직접 소유 비율(0~1)")] = 0.0,
        ownership_indirect: Annotated[float, Field(description="간접 소유 비율(0~1, 호출자 계산)")] = 0.0,
        equity_investment: Annotated[int, Field(description="출자금액(증권투자, 원 — 투자 당시 매매기준율 환산)")] = 0,
        loan_investment: Annotated[int, Field(description="대여금(대부투자, 원)")] = 0,
        related_party: Annotated[bool, Field(description="해외현지법인과 국조법 제2조제1항제3호의 특수관계 여부")] = False,
        loss_single_year: Annotated[int | None, Field(description="법 제58조제1항제3호·제4호 거래의 손실거래금액 — 단일 사업연도(과세기간) 금액(원, 선택)")] = None,
        loss_cumulative_5y: Annotated[int | None, Field(description="최초 손실 발생 사업연도부터 5년이 되는 날이 속하는 사업연도까지 누적 손실금액(원, 선택)")] = None,
        financials: Annotated[dict | None, Field(description="재무상황표 금액 {코드: 원} — 별지 제48호서식 코드 번호 그대로(예: 01 자산총계, 14 부채총계, 21 자본금총계, 27 매출액, 30 매출원가, 56 매출총손익, 31 판관비, 57 영업손익, 38 영업외수익, 42 영업외비용, 58 법인세비용 차감전손익, 47 법인세비용, 48 당기순손익, 71~82 이익잉여금 처분, 83~93 결손금 처리). 손실은 음수")] = None,
        provisional: Annotated[bool, Field(description="가결산으로 작성하면 True(확정분이면 False)")] = False,
    ) -> dict:
        """Overseas subsidiary statement and financial status report filing duty (해외현지법인 명세서).
    언제: 법인·개인의 해외현지법인 명세서·재무상황표·손실거래명세서 제출 의무와 기한을 확인할 때.
    입력: 2016~2027년 사업연도와 실제 종료일, 투자비율·금액·손실을 넣는다. 2021년 전 개시분은 종전 제출기한이 2021.1.1. 전에 지났는지도 반영한다. 재무상황표는 서식 코드별 원 단위로 입력한다."""
        from ..engine import calc_overseas_sub as OS
        r = OS.statement(year, filer, fy_end, subsidiary, ownership_direct, ownership_indirect, equity_investment,
                         loan_investment, related_party, loss_single_year, loss_cumulative_5y, financials)
        if "error" in r:
            return r
        sub = subsidiary or {}
        _txt = (("현지법인명", "name"), ("거주지국", "country"), ("업종", "industry"), ("업종코드", "industry_code"),
                ("투자일", "investment_date"), ("고유번호", "local_id"), ("납세자번호", "tin"), ("소재지", "address"),
                ("현지사업연도", "fiscal_year"), ("환율_재무", "fx_bs"), ("환율_손익", "fx_pl"))
        입력 = [("사업연도", year), ("종전규정", 1 if r["종전"] else 0), ("개인", 1 if filer == "개인" else 0), ("재무상황표_서식판", r["서식판"]),
                ("가결산", 1 if provisional else 0), ("직접지분율", r["결과"]["직접지분율"]),
                ("간접지분율", r["결과"]["간접지분율"]), ("출자금액", int(equity_investment)), ("대여금", int(loan_investment))]
        입력 += [(n, str(sub[k])) for n, k in _txt if sub.get(k) not in (None, "")]
        입력 += [(n, sub[k]) for n, k in (("주식수", "shares"), ("배당금수입", "dividend_income"), ("대부수입이자", "loan_interest"))
                 if isinstance(sub.get(k), (int, float)) and not isinstance(sub.get(k), bool)]
        입력 += [(f"재무_{c}", r["fin"][c]) for c in OS.CODES if c in r["fin"]]
        return _ok(r["결과"], r["근거"], 판단=r["판단"], 주의=r["주의"],
                   계산식_입력=[{"이름": n, "값": v} for n, v in 입력])
