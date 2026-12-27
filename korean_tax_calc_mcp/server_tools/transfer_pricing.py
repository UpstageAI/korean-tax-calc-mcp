"""정상가격·비교기업과 국제거래명세서를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import re
from typing import Annotated, Any, Literal, cast

from pydantic import Field

from ..engine import calc_tp as ALR, tp_era as TPE, calc_tp_screen as TPS, verified2027 as _V27

from ._common import CALC, CALC_OPEN, _adj, _ok
from ._year_rules import _open_2027


# 국제거래 정상가격 조정의 소득처분(0.41.0): 반환 여부 확인 전까지 임시유보(국조령 제24조①). 별지 제15호서식 작성방법의 처분 이름을 그대로 쓴다.
_TP_DISP = "임시유보"
_TP_DISP_BASIS = TPE.DISP[TPE.ERA_NEW]["근거"]
_TP_DISP_NOTE = TPE.DISP[TPE.ERA_NEW]["주의"]


def _tp_disp(year):
    """사업연도 개시연도 → (소득처분 근거, 주의). 2020년까지는 구 국조법 제9조·구 시행령 제15조~제16조(tp_era)."""
    d = TPE.disposition(year)
    return d["근거"], d["주의"]


# 2026-12-26에 조문마다 2026-12-26·2027-01-01·2027-12-31 기준으로 조회해 본문 글자를 비교한 기록
_TP_2027_ON = "2026-12-26 조회"
_TP_2027_SAME = "2026-12-26, 2027-01-01, 2027-12-31 기준 시행본의 본문이 모두 같음"
_TP_LAW_2027 = ("국제조세조정에 관한 법률 {} — " + _TP_2027_SAME +
                "(2027.1.1. 시행 법률 제22146호 반영 — 그 부칙의 적용례·경과조치는 제27조·제80조·제91조에만 있음, " + _TP_2027_ON + ")")
_TP_DECREE_2027 = ("국제조세조정에 관한 법률 시행령 {} — " + _TP_2027_SAME +
                   "(세 기준일 모두 2026.2.27. 시행본 — 조회일 현재 2027년 시행으로 공포된 개정 없음, " + _TP_2027_ON + ")")
_TP_RULE_2027 = ("국제조세조정에 관한 법률 시행규칙 제6조·제7조 — " + _TP_2027_SAME +
                 "(세 기준일 모두 2026.3.20. 시행본 — 조회일 현재 2027년 시행으로 공포된 개정 없음, " + _TP_2027_ON + ")")
_CIT52_2027 = ("법인세법 제52조, 법인세법 시행령 제88조 — " + _TP_2027_SAME + "(2027.1.1. 시행본 반영, " + _TP_2027_ON + ")")
_TP_LIMIT_2027 = ("조회일(2026-12-26) 뒤에 공포되는 개정(통상 2~3월의 시행령·시행규칙·고시 개정 포함)은 반영 전 — "
                  "korean-tax-mcp law_article(as_of=해당일)로 그날 시행본을 확인")
_TP_CIRCULAR_NOTE = "국세청 기본통칙(사분위 계산 방법)은 법령이 아니라 대조 대상이 아님"


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        _TP_LAW_2027.format("제6조·제7조·제8조·제13조"),
        _TP_DECREE_2027.format("제14조·제15조·제22조~제25조"),
        _TP_RULE_2027,
        _TP_CIRCULAR_NOTE], limit=_TP_LIMIT_2027)
    def arm_length_range(comparables: Annotated[list, Field(description="비교대상의 지표 값 — 숫자 목록 [0.021, 0.035, ...] 또는 [{이름, 값}]. 이익률은 소수(3.5% = 0.035). 둘 이상")],
                         tested_value: Annotated[float, Field(description="분석대상 당사자의 같은 지표 값(소수)")],
                         base_amount: Annotated[float | None, Field(description="지표의 분모 금액(원) — 매출액 대비 이익률이면 분석대상 당사자의 매출액, 원가 대비면 원가, 영업비용 대비면 영업비용. 주면 조정액 = 차이 × 이 금액", ge=0)] = None,
                         range_type: Annotated[Literal["사분위", "전체"], Field(description="정상가격 범위 — '사분위'(제1사분위~제3사분위, 기본) 또는 '전체'(최솟값~최댓값)")] = "사분위",
                         point: Annotated[Literal["중위값", "평균값", "직접입력"], Field(description="범위를 벗어났을 때 조정 기준점 — 중위값(기본)·평균값·직접입력(point_value)")] = "중위값",
                         point_value: Annotated[float | None, Field(description="point='직접입력'일 때 기준점 값(범위 안의 값)")] = None,
                         tested_is_resident: Annotated[bool | None, Field(description="소재지 자료 기준 분석대상 거주자 여부. 국내 법인은 true, 국외는 false. 조정 방향을 정하므로 필수")] = None,
                         higher_is_more_income: Annotated[bool, Field(description="지표가 높을수록 분석대상 당사자의 소득이 큰 지표인지(이익률은 True). 분석대상이 지급하는 가격·수수료율처럼 높을수록 소득이 줄면 False")] = True,
                         quartile_method: Annotated[Literal["nts", "nts_rule_8_15", "excel_inc", "inclusive", "exclusive", "us"], Field(description="nts(기본, nts_rule_8_15) 국세청 통칙 8-15…1, excel_inc(inclusive) 종전 기본 QUARTILE.INC, exclusive는 QUARTILE.EXC(셋 이상), us는 미국식 무보간")] = "nts",
                         year: Annotated[int | None, Field(description="사업연도 개시연도(2016~2027). 생략 시 현행, 2021년부터 시행령 제15조, 2020년까지 구 제6조제4·5항 적용")] = None) -> dict:
        """Transfer pricing arm's length range: interquartile range, median and adjustment amount (정상가격 범위).
    언제: 국외특수관계인 이전가격이 비교대상의 정상가격 범위 안인지 확인하고 조정액과 방향을 구할 때.
    입력: 비교대상 지표와 같은 단위의 분석대상 값, 분모 금액, 분석대상의 거주자 여부가 필요하다. 사분위 기본은 국세청 통칙. year는 개시연도(2016~2027, 2020년까지 구법)이며 생략하면 현행 조문이다."""
        r = ALR.arm_length_range(comparables, tested_value, base_amount, range_type, point, point_value, tested_is_resident, higher_is_more_income, quartile_method, year)
        if "error" in r:
            return r
        res: Any = r["결과"]
        주의 = list(r["주의"])
        if year is None:
            주의.insert(0, "year(사업연도 개시연도)를 넣지 않아 현행 조문(2021년 이후 개시 사업연도 — 국제조세조정에 관한 법률 시행령 제15조)으로 근거와 세무조정을 적음. "
                        "계산값은 같고, 2020년까지 개시한 사업연도면 year를 넣어야 구 시행령 제6조 근거로 나옴")
        세무조정 = []
        if res.get("조정_필요") and res.get("조정액") and res.get("거주자_소득") == "과소":
            _db, _dn = _tp_disp(year)
            세무조정.append(_adj("정상가격 조정(국외특수관계인 거래)", "익금산입", res["조정액"], _TP_DISP, cast(Any, TPE.RANGE)[TPE.era(year)]["법"] + ", " + _db))
            주의.append(_dn)
        elif res.get("조정_필요") and res.get("거주자_소득") == "과다":
            주의.append("거주자 소득이 정상가격보다 많은 경우(감액)는 세무조정 항목을 내지 않음 — 감액은 요건·절차(경정청구, 상호합의 등)를 따로 확인")
        return _ok(res, r["근거"], 계산=r["계산"], 사분위_민감도=r["사분위_민감도"], 판단=r["판단"], 비교대상_확인=r["비교대상_확인"], 세무조정=세무조정, 주의=주의)

    @mcp.tool(annotations=CALC)
    @_guard
    def tp_comparable_screen(tested_party: Annotated[dict, Field(description="분석대상 당사자 {name, is_resident(국내 법인 true / 국외특수관계인 false — 소재지 자료로 정함), function(제조|유통|서비스 — 후보와 기능 대분류를 맞춰 봄, 없으면 후보 전부 미확인), years: {연도: {revenue, cogs, opex, operating_profit, inventory, receivables, payables, total_assets}}}")],
                             analysis_years: Annotated[list[int], Field(description="비교대상 분석 연도 목록 [2022, 2023, 2024]")],
                             tested_year: Annotated[int, Field(description="검토 대상 사업연도(2016년부터 오늘이 속한 해까지 — 아직 오지 않은 해는 자료 없음으로 답함) — 2020년까지는 구 국조법령 조문 번호로 근거를 냄")],
                             file_path: Annotated[str | None, Field(description="데이터베이스에서 내보낸 후보 목록 CSV·XLSX 경로(회사×연도 한 행). 열: company_id, company_name, country, industry_code, year, currency, revenue, cogs, opex, operating_profit, total_assets, inventory, receivables, payables, rnd_expense, advertising_expense, related_party_revenue, related_party_purchase(특수관계자로부터의 매입 금액), related_party_other_income·related_party_other_expense(특수관계자와의 그 밖의 수익·비용 금액 — 외주비·지급수수료·로열티·경영지원비·임차료·이자 등), related_party_other(수익인지 비용인지 모르는 그 밖의 거래 금액) — 다섯을 더해 매출로 나눈 합산이 S9c(그 밖의 세 열이 모두 비면 '모름', 0이면 거래 없음), bvd_independence, max_shareholder_pct(백분율 0~100), owner_kind(최대주주가 법인|개인|자기주식|모름), owner_name, control_note(지배·계열 관계 서술), share_product·share_merchandise·share_service(매출 중 제품·상품·용역 비율 0~1) 또는 function_major(제조|유통|서비스|혼합), qualitative_review(앞 단계 정성 검토 권고: 포함|사람 확인|제외 후보)·review_questions, review_blockers(앞 단계 정성 검토가 남긴 막는 사유 목록 [{사유, 상태, 까닭, 받으면_풀리는_것}] — 조문 MCP tp_comparability_review의 '선별에 넘길 막는 사유' 그대로), review_marks(막지 않고 표시만 할 것 [{사유, 상태, 까닭, 받으면_풀리는_것}] — 조문 MCP의 '회사에 확인할 것'(공시로 확인하지 못한 거래단계) 그대로, 확인됨에 넣되 회사별 확인 질문지에 실림), related_zero_basis(특수관계 갈래를 0으로 본 까닭 {열 이름: 까닭} — 조문 MCP '선별에 넘길 특수관계 값'), data_gaps(공시에서 못 읽은 칸과 까닭 {열 이름: 까닭} — kr_comparable_candidates 후보_행에 들어 있음), relevant_segment_share(소수 0~1), special_flag, manual_decision, manual_reason")] = None,
                             rows: Annotated[list[dict] | None, Field(description="file_path 대신 행 목록(같은 열)")] = None,
                             column_map: Annotated[dict | None, Field(description="데이터베이스 열 이름 → 표준 열 이름, 예 {'Operating revenue (Turnover)': 'revenue'}")] = None,
                             pli: Annotated[Literal["OM", "ROA", "NCP", "BERRY"], Field(description="지표 — OM 매출액 대비 거래순이익(기본, 시행령 제8조제1항1호)·ROA 자산 대비(2호)·NCP 원가·영업비용 대비(3호)·BERRY 영업비용 대비 매출총이익(4호)")] = "OM",
                             averaging: Annotated[Literal["weighted", "simple"], Field(description="다년 평균 — weighted(Σ분자/Σ분모, 기본)·simple(연도별 지표의 산술평균)")] = "weighted",
                             tested_years: Annotated[list[int] | None, Field(description="분석대상 기간(생략하면 analysis_years와 같음) — 다르면 경고")] = None,
                             screens: Annotated[dict | None, Field(description="선정 기준. independence_pct(최대주주 %, 50 이하), independence_bvd_reject(등급 목록), industry_codes, size_min·size_max(평균 매출), loss_years·loss_action(review 또는 exclude), require_all_years, crisis_exception, rnd_max·adv_max·segment_min(소수), wc_band, related_total_max(특수관계 (수익+비용) 합산/매출 — 이 값 이상이면 탈락, 기본 0.25: 해외 통례(인도 판례의 특수관계 거래 필터 문턱 15% 또는 25%(비교대상 수에 따라) — 예: U.L. India v. Dy. CIT, ITAT 방갈로르, (2022) 96 ITR 191 수록, 판례 요약으로만 확인)이고 법령 기준 아님, null이면 끔, 0~2), related_max(특수관계 매출/매출)·related_purchase_max(특수관계 매입/매출원가) — 넣으면 이 값 이상 탈락(기본 끔 — 50% 이상은 실질 지배 신호로 표시만), practice_action(관행 기준에 걸리면 flag 확인 신호(기본)|exclude 탈락), special_flags(목록), outlier_k(IQR 배수, 표시), sample_min·spread_ratio(경고), op_tolerance(영업이익 대사 오차, 기본 0.005). 관행 기준은 지정한 값만 적용")] = None,
                             manual_decisions: Annotated[list[dict] | None, Field(description="사람의 판단 [{company_id, decision: accept|reject, reason(필수), evidence, reviewer}] — accept는 탈락을 되살리고 미확인을 확인됨으로 바꿈")] = None,
                             search_log: Annotated[dict | None, Field(description="데이터베이스 이름·추출일·검색 단계별 조건과 남은 수 — 보고서 부록에 그대로 실음")] = None,
                             quartile_method: Annotated[Literal["nts", "nts_rule_8_15", "excel_inc", "inclusive", "exclusive", "us"], Field(description="사분위 계산법(arm_length_range와 같음) — nts(기본, nts_rule_8_15도 같음, 국조법 기본통칙 8-15…1)·excel_inc(엑셀 QUARTILE.INC, 0.60.x까지 기본)·exclusive·us(26 CFR §1.482-1(e)(2)(iii)(C))")] = "nts",
                             wca: Annotated[dict | None, Field(description="운전자본 조정(단순형) {rate: 이자율 소수, rate_basis: 금리 근거(필수)} — 이자율은 사용자 입력(rate가 없으면 조정하지 않고 '이자율 입력 필요'). 결과에 회사별 조정 문서(이유·계산식·이자율과 출처·조정 전/후·조정 크기와 조정 전 대비 비율, OECD 3.54)를 싣고, 부호가 바뀐 회사는 사람 확인(3.51), 운전자본 자료 없는 회사는 빼지 않고 조정하지 않은 지표로 미확인. 조정 크기의 숫자 문턱은 두지 않음")] = None,
                             multi_year_reason: Annotated[dict | None, Field(description="다년도 자료 사유 {code: 1 경기 변동|2 사업전략|3 그 밖의 합리적 사유(시행규칙 제9조), text}")] = None,
                             op_source: Annotated[Literal["reported", "recalc"], Field(description="거래순이익 — reported(보고 영업이익, 기본)·recalc(매출−매출원가−판관비)")] = "reported",
                             fx: Annotated[dict | None, Field(description="통화별 환율 {'USD': 1, 'EUR': 1.08} — 통화가 섞였을 때 규모 기준용(size_min·size_max와 같은 통화로 환산, 기준 통화도 1로 넣음). 환율이 없는 통화의 회사는 규모 기준을 건너뜀")] = None,
                             sensitivity: Annotated[bool, Field(description="민감도 시나리오(독립성·손실기업·단년·운전자본·사분위 계산법·이상치) 계산")] = True,
                             internal_comparable: Annotated[dict | None, Field(description="내부 비교대상 확인 {checked: true|false, result: 확인한 내용} — 분석대상이 특수관계 없는 자와 한 같은 종류의 거래가 있는지(시행규칙 제7조제1항제4호)")] = None) -> dict:
        """Transfer pricing comparable company screening: rejection matrix, weighted average, sensitivity (비교대상 기업 선정).
    언제: 이전가격 거래순이익률방법의 비교기업 후보를 걸러 탈락 사유·사분위 범위를 구할 때.
    입력: 2016년부터 오늘이 속한 해까지의 사업연도. 후보는 file_path 또는 rows. 결과는 확인됨·미확인·제외 세 칸과 범위 두 줄(확인됨만·미확인 포함)이다. 앞 단계 판정이 갈린 회사는 판정 갈림 칸으로 따로 두고, 한 곳이 빠질 때 중위값이 얼마나 바뀌는지(표본_민감도)를 함께 낸다. 특수관계 수익·비용(매출·매입에 외주비·수수료·로열티 같은 용역 대가까지)을 더한 합산이 매출의 25% 이상이면 기본으로 빼고(해외 통례 — 법령 기준 아님, 되살릴 수 있음), 한쪽 50% 이상은 실질 지배 신호로 표시만 한다. 지분율과 관행 기준은 확인 신호다. 자료가 없어 못 한 검사는 미확인으로 두고 회사마다 물을 것을 낸다."""
        r = TPS.comparable_screen(rows=rows, file_path=file_path, column_map=column_map, tested_party=tested_party, analysis_years=analysis_years,
                                  tested_year=tested_year, pli=pli, averaging=averaging, tested_years=tested_years, screens=screens,
                                  manual_decisions=manual_decisions, search_log=search_log, quartile_method=quartile_method, wca=wca,
                                  multi_year_reason=multi_year_reason, op_source=op_source, fx=fx, sensitivity=sensitivity,
                                  internal_comparable=internal_comparable)
        if "error" in r:
            return r
        extra = {k: v for k, v in r.items() if k not in ("결과", "근거")}
        return _ok(r["결과"], r["근거"], **extra)

    @mcp.tool(annotations=CALC_OPEN, description="""Korean comparable company candidates from DART filings: financials, revenue mix and profile (국내 비교기업 후보·프로필).
언제: 국내 공시에서 이전가격 비교기업 후보와 기능·자산·위험 프로필을 찾을 때.
입력: 본인 발급 DART_API_KEY 필요. 12월 결산 기준 industry_codes·years, listed·revenue_min·revenue_max·limit으로 범위를 정한다. fs_pref는 재무제표 기준, unlisted_window·as_of는 비상장 감사보고서 접수 기준이다. build_index_only·max_calls로 탐색량을 정한다. tested_function(분석대상 기능)과 product_keywords(제품군 낱말)를 주면 그 기능의 분류에서만 찾고 고른 분류와 이유를 기능_기준_분류에 적는다. short_code_keywords는 short_code_subclass보다 우선한다. Solar 분류는 선택이며 사업 설명·매출 행을 전송한다(max_solar_calls).""")
    @_guard
    def kr_comparable_candidates(
            industry_codes: Annotated[list[str] | None, Field(description="KSIC 업종 코드 앞자리 목록(등록 코드 2~5자리). tested_function과 product_keywords를 주면 비워도 됨")] = None,
            years: Annotated[list[int] | None, Field(description="분석할 사업연도 목록(필수)")] = None,
            listed: Annotated[Literal["상장", "비상장", "둘 다"], Field(description="상장 구분 — 상장(코스피·코스닥·코넥스)|비상장(외부감사 대상)|둘 다")] = "둘 다",
            revenue_min: Annotated[int | None, Field(description="마지막 연도 매출 하한(원, 선택)", ge=0)] = None,
            revenue_max: Annotated[int | None, Field(description="마지막 연도 매출 상한(원, 선택)", ge=0)] = None,
            limit: Annotated[int, Field(description="후보 수(기본 30, 상한 100) — 닿으면 회사 고유번호 순으로 앞에서 끊고, 확인하지 않은 회사 수를 결과의 '잘림'과 주의에 적음(업종 전체가 아님)", ge=1, le=100)] = 30,
            fs_pref: Annotated[Literal["별도", "연결"], Field(description="재무제표 기준 — 별도(이전가격 기본)|연결. 없으면 다른 쪽으로 대체하고 fs_div에 표시")] = "별도",
            unlisted_window: Annotated[list[str] | None, Field(description="비상장 탐색 기간 [시작 YYYYMMDD, 끝 YYYYMMDD](기준일 생략 시 92일 이내, 기본은 마지막 연도 다음 해 3월 — 12월 결산 감사보고서가 몰리는 달)")] = None,
            max_calls: Annotated[int, Field(description="이번 실행 OpenDART 호출 상한(기본 300) — 닿으면 멈추고 다시 실행하면 캐시로 이어감", ge=1, le=5000)] = 300,
            build_index_only: Annotated[bool, Field(description="true면 재무는 부르지 않고 회사 색인(기업개황 → 업종코드·결산월·법인구분)만 쌓음 — 비상장 모집단이 클 때 먼저 며칠에 나눠 색인을 채우는 용도")] = False,
            short_code_keywords: Annotated[list[str] | None, Field(description="짧은 등록 업종 코드 후보의 사업 설명에서 찾을 품목 낱말. 하나도 없으면 제외. short_code_subclass보다 우선")] = None,
            short_code_subclass: Annotated[Literal["거름", "표시만", "끔"], Field(description="짧은 업종 코드 후보의 세분류 처리. 표시만·거름·끔 중 선택. 거름도 판정 불가 후보는 유지하며 제외 목록은 사람 확인")] = "표시만",
            max_solar_calls: Annotated[int, Field(description="캐시 외 매출·세분류 Solar 호출 합산 상한. 도달 후 매출은 규칙 분류, 세분류는 확인 필요. 재실행 시 캐시 사용", ge=0, le=500)] = 60,
            as_of: Annotated[str | None, Field(description="비상장 감사보고서 접수 기준일 YYYY-MM-DD(당일 포함). 지정하면 각 분석 연도의 다음 해를 조회하며, unlisted_window를 주면 그 기간을 사용합니다.")] = None,
            tested_function: Annotated[Literal["제조", "유통", "도매", "소매", "서비스", "판매", "용역"] | None, Field(description="분석대상의 기능. 주면 그 기능의 분류에서만 후보를 찾고, 기능이 다른 입력 코드는 빼고 이유를 결과의 기능_기준_분류에 적음(예: 판매 자회사인데 제조업 코드)")] = None,
            product_keywords: Annotated[list[str] | None, Field(description="분석대상 제품군 낱말(예: ['기계']). tested_function과 함께 주면 이름에 그 낱말이 든 같은 기능의 세세분류를 더함")] = None) -> dict:
        from ..engine.kr_comparables import candidates as KRC
        win = tuple(unlisted_window) if unlisted_window else None
        if win is not None and len(win) != 2:
            raise ValueError("unlisted_window는 [시작 YYYYMMDD, 끝 YYYYMMDD]")
        r = KRC.run(industry_codes=industry_codes, years=years, listed=listed, revenue_min=revenue_min, revenue_max=revenue_max,
                    limit=limit, fs_pref=fs_pref, unlisted_window=win, max_calls=max_calls, build_index_only=build_index_only,
                    short_code_keywords=short_code_keywords, short_code_subclass=short_code_subclass, max_solar_calls=max_solar_calls, as_of=as_of,
                    tested_function=tested_function, product_keywords=product_keywords)
        extra = {k: v for k, v in r.items() if k not in ("결과", "근거")}
        return _ok(r["결과"], r["근거"], **extra)

    @mcp.tool(annotations=CALC, description="""Korean Standard Industrial Classification (KSIC) code lookup by name or code (한국표준산업분류 코드 찾기).
한국표준산업분류(11차, 통계청 고시 제2024-203호) 코드 찾기 — 업종 이름으로 코드를, 코드로 이름·상위 단계·하위 세세분류를 찾고, 10차 코드는 11차로 연계한다.
언제: kr_comparable_candidates에 넣을 업종 코드를 정하기 전(기억으로 넣지 말고 여기서 확인 — 예: 화장품 도매는 46443, 46444는 비누·세정제 도매),
  후보의 등록 코드가 짧을 때(예: '204') 그 아래 세세분류가 무엇인지 볼 때, 옛 보고서의 10차 코드를 11차로 바꿀 때.
입력: query → 업종 이름 낱말(띄어쓰기로 여러 낱말, 모두 들어간 항목) 또는 코드(대분류 문자 A~U, 숫자 2~5자리), level → 이름 검색을 한 단계로 좁힘(선택).
결과: 이름 검색 → 맞는 항목(세세분류부터), 코드 → 이름·단계·상위·하위 세세분류(10차 코드면 11차 코드). OpenDART 기업개황 업종 코드는 11차.
근거·범위: 분류표·구·신 연계표는 고시 해설서 원문에서 뽑아 단계별 항목 수를 고시 표와 대조함. 어느 업종이 비교대상으로 적절한지는 판단하지 않음.""")
    @_guard
    def ksic_lookup(
            query: Annotated[str, Field(description="업종 이름 낱말(예 '화장품', '화장품 도매') 또는 코드(예 '2042', '46443', 'C')")],
            level: Annotated[Literal["대분류", "중분류", "소분류", "세분류", "세세분류"] | None, Field(description="이름 검색 단계 좁히기(선택)")] = None) -> dict:
        from ..engine.kr_comparables import ksic as KS
        q = str(query).strip()
        if not q:
            raise ValueError("query가 비었습니다 — 업종 이름 낱말이나 코드를 넣으세요")
        src = KS.source()
        basis = [f"{src['고시']} (시행 {src['시행일']}) — {src['문서']}", "구·신 연계표(10차 → 11차)"]
        if re.fullmatch(r"[A-Ua-u]|\d{2,5}", q):
            d = KS.describe(q.upper())
            if d is None:
                return _ok({"찾음": False, "안내": f"'{q}'는 11차·10차 분류에 없는 코드입니다 — 업종 이름으로 찾아 보세요"}, basis)
            if d["level"] != "10차 코드":
                d["하위_세세분류"] = KS.children(d["code"], leaf_only=True) if d["level"] != "세세분류" else []
            return _ok({"찾음": True, **d}, basis)
        hits = KS.search(q, level=level, limit=40)
        return _ok({"찾음": bool(hits), "항목": hits, "안내": "" if hits else "이름에 그 낱말이 들어간 항목이 없습니다 — 낱말을 줄이거나 바꿔 보세요"}, basis)

    @mcp.tool(annotations=CALC, description="""Korean comparable profile comparison against the tested party: functions, assets and risks item by item (국내 비교기업 프로필 비교).
언제: 국내 이전가격 비교기업 후보를 분석대상과 기능·자산·위험 지표로 대조해 검토할 후보를 추릴 때.
입력: tested에 분석대상 비율, candidates에 kr_comparable_candidates 결과를 넣는다. 관행 기준은 rules로 받은 값만 적용한다. 제외 후보는 사람이 근거를 확인한 뒤 확정한다.""")
    @_guard
    def kr_comparable_profile_compare(
            tested: Annotated[dict, Field(description="분석대상 프로필(비율) {main_category, main_share, inventory_basis(ratio|raw_material), inv_to_sales, raw_material_inv, ppe_ratio, rnd_ratio, advert_ratio, sga_ratio(선택, 판관비/매출), product_keywords(선택, 품목 키워드 목록), own_marketing·bears_inventory_risk(선택, 자체 마케팅·재고위험 부담 true|false — 사람 확인 목록에 기능 질문으로)}")],
            candidates: Annotated[dict | list, Field(description="kr_comparable_candidates 결과 그대로(결과.후보_프로필을 읽음) 또는 후보 프로필 목록")],
            rules: Annotated[dict | None, Field(description="관행 기준은 지정 시 적용. 비중 차이 mix_max_diff·ppe_abs_tol·rnd_abs_tol·advert_abs_tol·sga_abs_tol, 배수 coverage_min·coverage_max·ratio_low·ratio_high·advert_mult·sga_mult, 특수관계 비중 related_review(related_sales_review)·related_purchase_review, 손실 연수 loss_review_years·불명 개수 unknown_review_count·미확인 비중 mix_unverified_review. 법정 independence_legal_pct·control_dependence(실질 지배 신호 — 표시만)는 강화만 가능, related_total_max(특수관계 매출+매입 합산 ÷ 매출, 기본 0.25 — 해외 통례, null이면 끔)")] = None) -> dict:
        from ..engine.kr_comparables import profile_compare as _krc_compare
        r = _krc_compare(tested, candidates, rules)
        extra = {k: v for k, v in r.items() if k not in ("결과", "근거")}
        return _ok(r["결과"], r["근거"], **extra)

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        _V27.same("국제조세조정에 관한 법률", "제16조"),
        _V27.no_pending("국제조세조정에 관한 법률 시행령", "제36조"),
        _V27.no_pending("국제조세조정에 관한 법률 시행규칙", "제27조·별지 제16호서식(갑) 등"),
        "국제조세조정에 관한 법률 제87조제1항 — 과태료 대상인 거짓 제출에 '주요내용을 누락하거나 주요내용에 오류가 있는 경우로서 대통령령으로 정하는 경우'를 포함하도록 개정"
        "(법률 제22146호, 2027.1.1. 시행, 대조일 " + _V27.VERIFIED_ON_TEXT + "). 범위를 정하는 대통령령은 공포 전 — 이 도구는 과태료를 계산하지 않음"])
    def international_transaction_statement(
            year: Annotated[int, Field(description="사업연도 — 개시일이 속하는 해(2016~2027). 2020년까지는 제출기한 날 시행 중인 서식 판(구 시행규칙 별지 제8호서식(갑) 2016·2017·2018판, 2021.3.16. 전부개정 별지 제16호서식(갑))으로 국외특수관계인별 한 장씩 엑셀 틀을 만듦")],
            parties: Annotated[list[dict], Field(description="국외특수관계인별 거래 [{name(법인명·상호, 필수), country, local_id(현지기업 고유번호), tax_id(현지 납세자번호), fiscal_year(상대방 사업연도 문구), "
                                                             "industry_code(주업종코드), established(설립일 'YYYY-MM'), relationship('지배'|'피지배'|'자매'|'실질 지배'|'본점ㆍ지점' — 서식 작성방법 4), "
                                                             "sales: 매출거래, purchases: 매입거래, transfer_pricing: {transaction(대상 거래), method(정상가격 산출방법), reason(선택 이유)}, "
                                                             "representative·industry·address(정상가격 산출방법 신고서 칸, 선택)}]. sales·purchases = {inventory(재고자산), other_tangible(기타 유형자산), "
                                                             "royalty(무형자산 사용료), intangible_sale(무형자산 매매 등·원가분담), guarantee(지급보증 용역), other_services(기타 용역), tangible_rental(유형자산 사용료), "
                                                             "loans: [{amount(대여·차입 금액), days(해당 사업연도 중 기간 일수)}], interest(수입·지급 이자), virtual_assets(가상자산), other(그 밖의 거래)} — 원 단위")],
            fy_start: Annotated[str | None, Field(description="사업연도 개시일 YYYY-MM-DD(생략하면 year-01-01)")] = None,
            fy_end: Annotated[str | None, Field(description="사업연도 종료일 YYYY-MM-DD(생략하면 year-12-31) — 평균 대여금·차입금 분모 일수와 제출기한 계산")] = None,
            revenue: Annotated[int, Field(description="당기 매출액(원, 선택) — 국제거래정보통합보고서 대상 여부(통합·개별기업보고서 제출자의 국제거래명세서 제출 관계) 판정용", ge=0)] = 0,
            filer: Annotated[dict | None, Field(description="정상가격 산출방법 신고서 신고인 칸(선택) {representative(대표자), industry(업종), phone(전화번호), address(소재지)}")] = None,
            third_party: Annotated[dict | None, Field(description="국외특수관계 없는 자와의 국제거래 금액(선택, 원) {goods(재화거래), services(용역거래), intangibles(무형자산거래 — 2023년 이후 개시 과세연도만 씀)} — "
                                                                  "정상가격 산출방법 신고서 면제 가목(국제거래 전체 재화 50억·용역 10억·무형자산 10억)에만 더함. 생략하면 국외특수관계인 거래만으로 판정")] = None) -> dict:
        """Transfer pricing statement of international transactions with foreign related parties and filing duty (국제거래명세서).
    언제: 법인의 국외특수관계인 거래를 국제거래명세서와 부속 서식에 집계하고 제출 여부를 판정할 때.
    입력: 2016~2027년 개시 사업연도. 2023년부터 무형자산 거래를 구분한다. 상대방별 거래와 비특수관계인 거래(third_party)를 나눠 넣는다. 이전 서식 적용은 사업연도와 제출 시점 기준이다."""
        from ..engine import calc_intl_statement as ITS
        r = ITS.statement({"year": year, "parties": parties, "fy_start": fy_start, "fy_end": fy_end, "revenue": revenue, "filer": filer,
                           "third_party": third_party})
        if "error" in r:
            return r
        extra = {k: v for k, v in r.items() if k not in ("결과", "근거")}
        return _ok(r["결과"], r["근거"], **extra)
