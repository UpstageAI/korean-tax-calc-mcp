"""중소기업 판정, 세액공제·감면과 최저한세를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated

from pydantic import Field

from ..engine import (
    calc_cit as C,
    calc_incentive as INC,
    calc_merger as MERGER,
    calc_multiyear as MY,
    verified2027 as _V27,
    inputs as _chk,
)
from ..engine.cit.rates import VERIFIED_2027_TABLE_YEAR
from ..tools_cit import minimum_tax_adjustment_impl as _minimum_tax_adjustment_impl

from ._common import CALC, WON, _ok
from ._year_rules import YEAR_TO_2027, _cit_2027, _dates_2027, _open_2027
from .corporate_limits import _FILING_DESC, _FY_END_DESC, _FY_START_DESC


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        "조세특례제한법 시행령 제2조(중소기업의 범위)·제6조제4항(소기업) — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
        "중소기업기본법 시행령 별표 1·별표 3(업종별 매출액 기준) — 2027.1.1. 기준으로 조회한 시행본이 대조일 현재 시행본(2026.1.2. 시행)과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")"])
    def sme_status(year: Annotated[int, Field(description="과세연도(2016~2027)")],
                   industry_code: Annotated[str, Field(description="주된 업종의 한국표준산업분류 기호 — 제조업은 중분류(C10~C34, 화장품·화학제품 C20), 도매 및 소매업 G, 정보통신업 J, 수도업 E36, 임대업 N76 등. 2016 과세연도는 제9차 분류 기호(수도사업 D, 임대업 L)")],
                   revenue: Annotated[int, Field(description="해당 과세연도 손익계산서 매출액(원)", ge=0)],
                   total_assets: Annotated[int, Field(description="과세연도 종료일 재무상태표 자산총액(원)", ge=0)],
                   domestic_affiliates: Annotated[list | None, Field(description="관계기업(국내기업만) [{revenue(원), ownership(소유비율 0.3~1)}] — 30% 이상 소유하면서 최다출자자인 지배·종속 관계")] = None,
                   in_disclosure_group: Annotated[bool, Field(description="공시대상기업집단 소속(계열 편입 통지 포함) 여부")] = False,
                   large_corp_owner: Annotated[bool, Field(description="자산총액 5천억원 이상 법인이 주식의 30% 이상을 소유한 최다출자자인지")] = False,
                   excluded_business: Annotated[bool, Field(description="부동산임대업 또는 소비성서비스업이 주된 사업인지(2017 과세연도는 소비성서비스업, 2016 과세연도는 시행령 제2조제1항에 열거된 업종이 아닌 사업)")] = False,
                   first_exceeded_year: Annotated[int | None, Field(description="규모 기준을 처음 넘은 과세연도(이전에 이미 넘었으면). 비우면 해당 과세연도")] = None,
                   founded_on: Annotated[str, Field(description="창업일 YYYY-MM-DD(선택) — 창업 후 2년 안에 기준을 넘으면 유예기간이 없음")] = "",
                   small_under_pre2016_rule: Annotated[bool, Field(description="2016.1.1. 전 기준(상시근로자 수)으로 소기업이던 기업이면 true — 2019 과세연도까지 소기업으로 봄(2016~2019 과세연도만)")] = False) -> dict:
        """SME status test: small and medium enterprise, small enterprise, grace period (중소기업 해당 여부).
    중소기업·소기업 해당 여부 — 업종별 매출 기준, 자산총액, 독립성, 유예기간으로 세법상 중소기업인지와 소기업·중기업 구분(조세특례제한법 시행령 제2조). 언제: 매출이 빠르게 커진 회사가 창업감면·특별세액감면·결손금 소급공제·최저한세 7% 같은 중소기업 규정을 그 해에도 적용받는지 볼 때.
    입력: 과세연도 → year, 업종 기호 → industry_code, 매출액 → revenue, 자산총액 → total_assets, 국내 관계기업 → domestic_affiliates, 독립성 → in_disclosure_group·large_corp_owner, 처음 넘은 해 → first_exceeded_year, 창업일 → founded_on.
    계산: 매출액(국내 관계기업 합산 — 50% 이상 소유는 전액, 미만은 소유비율만큼)이 업종별 기준(중소기업기본법 시행령 별표 1) 이내이고 자산총액 5천억원 미만이면 중소기업.
      기준을 넘으면 처음 넘은 과세연도와 그 다음 5개 과세연도(2023년까지 처음 넘었으면 3개)는 유예기간. 독립성을 잃거나 창업 후 2년 안에 넘으면 유예 없음.
      소기업은 매출액이 별표 3 기준 이내. 2025 과세연도부터 2025.9.1. 개정 기준(예: 화학제품 제조업·도소매 1,200억원, 소기업 120억원·60억원).
      2016 과세연도는 2015.6.30. 개정 별표(제9차 분류 기호)와 업종 열거 방식, 2017 과세연도부터 2017.10.17. 개정 별표. 2016.1.1. 전 기준 소기업은 2019 과세연도까지 소기업.
    결과: 중소기업(참·거짓), 구분(소기업·중기업·유예기간 중·중소기업 아님), 계산(기준 금액·합산 매출액·유예기간), 판단·근거·주의.
    범위 밖: 2015년 이전, 주된 업종 판정, 해외 자회사(합산 대상 아님), 손자기업 간접 지배, 상장법인 유예 7년, 합병에 따른 유예 배제, 1년 미만 과세연도 환산."""
        r = INC.sme_status(year, industry_code, revenue, total_assets, domestic_affiliates, in_disclosure_group, large_corp_owner, excluded_business, first_exceeded_year, founded_on, small_under_pre2016_rule)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    def reduction_income_segments(segments: Annotated[list, Field(description="사업별 [{name(사업 이름), eligible(세액감면 대상 사업이면 true), revenue(수입금액, 원), direct_expenses(그 사업에만 속하는 개별손금, 원), direct_income?(수입금액 외 개별익금, 원)}] — 2개 이상")],
                                  common_income: Annotated[int, Field(description="사업별로 나눌 수 없는 공통익금(원)", ge=0)] = 0,
                                  common_expenses: Annotated[int, Field(description="사업별로 나눌 수 없는 공통손금(원)", ge=0)] = 0,
                                  same_industry: Annotated[bool, Field(description="사업들의 업종이 한국표준산업분류 소분류로 같으면 true(공통손금을 수입금액으로 나눔). 다르면 false(개별손금으로 나눔)")] = False,
                                  deductions: Annotated[dict | None, Field(description="과세표준 계산에서 공제한 이월결손금·비과세소득·소득공제액 {eligible(감면 사업에서 발생, 원), other(그 밖의 사업에서 발생, 원), unclear(어느 사업인지 불분명, 원)}")] = None) -> dict:
        """Separate accounting of income eligible for tax reduction by business segment (구분경리).
    구분경리 감면 대상 소득 — 세액감면 대상 사업과 그 밖의 사업을 함께 하는 법인의 사업별 소득금액과 감면 대상 소득, 주된 사업(조세특례제한법 제143조, 법인세법 시행규칙 제75조·제76조). 언제: 온라인 직접 판매와 도매처럼 감면 대상 사업과 대상이 아닌 사업의 매출이 섞여 있어 감면세액 계산에 넣을 소득을 나눠야 할 때, 또는 매출 구성으로 주된 사업을 볼 때.
    입력: 사업별 수입금액·개별손금·감면 대상 여부 → segments, 공통익금 → common_income, 공통손금 → common_expenses, 업종이 같은지 → same_industry, 공제한 이월결손금 등 → deductions.
    계산: 공통익금은 수입금액에 비례해, 공통손금은 업종이 같으면 수입금액·다르면 개별손금에 비례해 나눔 → 사업별 소득금액.
      결손이 난 사업이 있으면 그 결손금 합계를 소득이 난 사업의 소득금액에 비례해 나눠 공제.
      공제한 이월결손금 등은 감면 사업 발생분 전액, 불분명한 금액은 소득금액 비례분을 감면 대상 소득에서 뺌. 과세표준을 넘으면 과세표준까지.
    결과: 감면 대상 소득, 과세표준, 감면 소득 비율, 각 사업연도 소득, 주된 사업(수입금액이 가장 큰 사업), 계산(사업별 표), 판단·근거·주의.
    범위 밖: 업종 분류 판정, 개별손금이 없을 때의 작업시간·사용면적 기준, 감면세액 계산(startup_tax_reduction·sme_special_tax_reduction에 결과를 넣음), 개인사업자."""
        r = INC.reduction_income_segments(segments, common_income, common_expenses, same_industry, deductions)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        _V27.same("농어촌특별세법", "제3조·제5조제1항제1호(세율 100분의 20)"),
        "농어촌특별세법 제4조 — 제4호(저축 감면 조문 목록, 이 도구는 계산하지 않음)와 제11호의2(조세특례제한법 제20조 삭제에 따라 목록에서 뺌)만 개정"
        "(법률 제22147호, 대조일 " + _V27.VERIFIED_ON_TEXT + "). 그 밖의 비과세 조문은 같음",
        "농어촌특별세법 시행령 제4조 — 2027.1.1. 기준으로 조회한 시행본이 대조일 현재 시행본(2026.1.2. 시행)과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + "). "
        "2026.12.22. 개정으로 새로 생긴 조세특례제한법 감면은 시행령 목록에 없어 과세(20%)로 계산 — 시행령 개정 뒤 확인"])
    def rural_special_tax(year: YEAR_TO_2027,
                          items: Annotated[list, Field(description="감면 항목 [{article(조세특례제한법 조문 — '제24조'·'제29조의8'·'제76조제1항'), amount(그 조문으로 그 과세연도에 실제 적용받은 세액공제·감면세액, 원), name?(항목 이름)}]")]) -> dict:
        """Special tax for rural development surtax on corporate and income tax reductions and credits (농어촌특별세).
    농어촌특별세 — 조세특례제한법에 따라 법인세·소득세를 감면받은 세액에 붙는 농어촌특별세와 조문별 비과세 여부(농어촌특별세법 제4조·제5조). 언제: 세액공제·세액감면을 받는 회사가 본세와 함께 낼 농어촌특별세를 구하거나, 창업감면과 투자·고용 세액공제 중 어느 쪽이 실제로 유리한지 비교할 때.
    입력: 과세연도 → year, 감면 조문과 감면세액 → items.
    계산: 비과세 조문이 아니면 감면세액 × 20%. 비과세는 그 과세연도 말 시행본의 농어촌특별세법 제4조와 시행령 제4조 목록, 개정 부칙의 적용례로 판정(2016~2026 연도별, 12월 결산·기한 내 신고 기준. 2027은 2026.12.24. 대조 시행본 기준).
      창업중소기업 감면(제6조)·중소기업 특별세액감면(제7조)·연구인력개발비 세액공제(제10조)는 비과세, 통합투자세액공제(제24조)·통합고용세액공제(제29조의8)는 과세.
    결과: 농어촌특별세 합계, 과세 대상·비과세 감면세액, 계산(항목별 과세 여부·세액·근거·확인할 것), 판단·근거·주의.
    범위 밖: 저축·이자·배당 감면(세율 10%), 소득공제·비과세의 감면세액 환산, 관세·취득세·등록면허세·지방세특례제한법 감면, 12월 결산이 아닌 과세연도·기한 후 신고의 적용례 판정."""
        r = INC.rural_special_tax(year, items)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        "조세특례제한법 제29조의8 — 제1항 대상이 중소기업·중견기업만으로 바뀌고(제1호다목·제3호나목 삭제) 계산식 A + B + C와 금액은 2025.12.23. 개정과 같음, 제5항 육아휴직 복귀 기한 2027.12.31."
        "(법률 제22152호 2026.12.22. 공포, 부칙 제11조, 대조일 " + _V27.VERIFIED_ON_TEXT + ")",
        "조세특례제한법 시행령 제26조의8(최소고용증가인원수 중견기업 5명, 상시근로자 수 계산) — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
        "2025 과세연도 증가분의 3차 공제·추가 납부는 종전 규정(법률 제21223호 부칙 제34조)"])
    def integrated_employment_credit(year: Annotated[int, Field(description="과세연도(2023~2027 — 2026·2027은 새 증가분을 개정 계산식으로, 앞 해 증가분의 2차·3차 공제와 추가 납부를 종전 규정으로)")],
                                     size: Annotated[str, Field(description="중소기업 | 중견기업 | 일반")],
                                     headcounts: Annotated[list, Field(description="과세연도별 상시근로자 수 [{year, total(전체), youth(청년등), youth_for_recapture?(추가 납부 계산용 — 최초 공제 과세연도의 청년을 계속 청년등으로 본 인원)}] — 해당 과세연도와 직전 과세연도는 반드시, 앞 해의 2차·3차 공제까지 보려면 2022년부터. 인원은 매월 말 인원 합 ÷ 개월 수")],
                                     outside_capital_area: Annotated[bool, Field(description="인원이 수도권 밖에서 늘었으면 true(중소기업만 금액이 달라짐)")] = False,
                                     converted: Annotated[int, Field(description="정규직으로 전환한 인원(중소·중견기업, 2023·2024 과세연도)", ge=0)] = 0,
                                     returned_from_leave: Annotated[int, Field(description="육아휴직에서 복귀한 인원(중소·중견기업, 2026.12.31.까지 복직)", ge=0)] = 0,
                                     credits_taken: Annotated[list | None, Field(description="추가 납부 한도용 — 실제로 공제받은 세액 [{first_year(최초 공제 과세연도), year(공제받은 과세연도), amount(원)}]. 비우면 산식 금액을 그대로 표시")] = None,
                                     carryforward_left: Annotated[list | None, Field(description="추가 납부 때 차감할 이월 공제액 [{first_year, amount(아직 공제받지 못하고 이월된 세액, 원)}]")] = None,
                                     prior_year_outside_capital_area: Annotated[bool | None, Field(description="2027 과세연도 중소기업: 2025 과세연도 대비 증가 인원(B 금액)이 수도권 밖에서 늘었으면 true — B 금액이 생기는데 비어 있으면 계산하지 않음")] = None,
                                     claimed_2026: Annotated[bool | None, Field(description="2027 과세연도, 중소·중견기업이 아닌 기업: 2026 과세연도를 최초 공제연도로 통합고용세액공제를 신청했으면 true(종전 규정 적용), 아니면 false(2027부터 대상 아님)")] = None) -> dict:
        """Integrated employment tax credit for headcount increase by tax year (통합고용세액공제).
    통합고용세액공제 — 상시근로자가 늘어난 기업의 과세연도별 세액공제 대상액(조세특례제한법 제29조의8). 언제: 직원 수가 늘어난 회사가 그 해와 뒤 1~2년에 걸쳐 공제받을 금액을 구하거나, 창업감면·투자 세액공제와 함께 적용했을 때의 세 부담을 비교할 때.
    입력: 과세연도 → year, 기업 규모 → size, 연도별 상시근로자 수 → headcounts, 수도권 밖 여부 → outside_capital_area, 정규직 전환·육아휴직 복귀 인원 → converted·returned_from_leave.
    계산: 직전보다 늘어난 인원(전체 증가 인원 한도) × 1인당 금액 — 청년등은 중소기업 수도권 1,450만원·수도권 밖 1,550만원, 중견 800만원, 그 밖 400만원. 청년등 외는 중소기업 850만원·950만원, 중견 450만원, 그 밖 0.
      최초 공제 과세연도와 그 뒤 1년(중소·중견기업 2년) 동안 같은 금액을 공제. 뒤 연도에 전체 인원이 최초 공제 과세연도보다 줄면 중단, 청년등만 줄면 청년등 외 금액으로 공제.
      인원이 준 해에는 이미 공제받은 세액의 추가 납부액을 시행령 산식으로 계산하고, 실제로 공제받은 세액을 한도로 함.
      정규직 전환·육아휴직 복귀는 1명당 1,300만원(중견 900만원), 상시근로자가 줄지 않은 해만.
    결과: 기본공제, 정규직 전환·육아휴직 복귀 공제, 공제 대상 세액, 추가 납부세액, 계산(최초 공제 과세연도별 증가 인원·차수·공제액·추가 납부), 판단·근거·주의.
    2026 과세연도: 2025 과세연도보다 늘어난 인원 × 금액(청년등 중소기업 700만원·수도권 밖 1,000만원, 중견 500만원, 그 밖 300만원. 청년등 외 중소기업 400만원·수도권 밖 700만원, 중견 300만원) — 2025.12.23. 개정 제29조의8제1항.
      중소기업이 아니면 최소고용증가인원수(중견 5명, 그 밖 10명)를 넘게 늘어야 하고 그 인원에 대한 금액을 뺌. 개정 계산식에는 추가 납부가 없음.
      2024·2025 과세연도 증가분의 2차·3차 공제와 추가 납부는 종전 규정으로 계산(법률 제21223호 부칙 제34조). 육아휴직 복귀 공제는 2026년에도 적용, 정규직 전환은 2024년 전환분까지.
    2027 과세연도: headcounts에 2024~2027 네 해가 모두 필요. 중소기업은 A(2026 과세연도 대비 증가 × 700만원·400만원, 수도권 밖 1,000만원·700만원) + B(해당·직전 과세연도 중 적은 인원 − 2025 과세연도 인원 × 1,600만원·900만원, 수도권 밖 1,900만원·1,200만원),
      B가 생기면 prior_year_outside_capital_area 필요. 중견기업은 B가 없을 때만 계산(직전 대비 금액 − 제3호 금액)하고, B가 생기면 단서·제3호의 적용 순서가 법문에 없어 계산하지 않음. 그 밖의 기업은 claimed_2026 필요.
      2025 과세연도 증가분의 3차 공제·추가 납부는 종전 규정으로 함께 계산. 육아휴직 복귀 공제는 2027.12.31.까지 복직분.
    범위 밖: 2022년 이전 증가분(고용증대 세액공제), 2028 과세연도 이후, 최저한세·이월(minimum_tax_adjustment), 농어촌특별세(rural_special_tax), 합병·분할 승계 인원 조정.
    한계: 2025 과세연도 인원을 세는 방법은 국세청 2026.3.25. 공지(첨부 파일은 받지 못함)와 조문 MCP employment_credit_requirements_guide로 확인 — 이 도구는 넣은 인원으로만 계산."""
        r = INC.integrated_employment_credit(year, size, headcounts, outside_capital_area, converted, returned_from_leave, credits_taken, carryforward_left,
                                             prior_year_outside_capital_area, claimed_2026)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"], **({"한계": r["한계"]} if r.get("한계") else {}))

    @mcp.tool(annotations=CALC)
    @_guard
    def employment_increase_credit(year: Annotated[int, Field(description="과세연도(2018~2026 — 새 증가분은 2024년까지, 2025·2026은 앞 해 분의 2차·3차 공제만)")],
                                   size: Annotated[str, Field(description="중소기업 | 중견기업 | 일반")],
                                   headcounts: Annotated[list, Field(description="과세연도별 상시근로자 수 [{year, total(전체), youth(청년등 — 15~29세 정규직 등), youth_for_recapture?(추가 납부 계산용)}] — 해당 과세연도와 직전 과세연도는 반드시, 앞 해 분의 2차·3차 공제까지 보려면 그 전 해도")],
                                   outside_capital_area: Annotated[bool, Field(description="인원이 수도권 밖에서 늘었으면 true")] = False,
                                   credits_taken: Annotated[list | None, Field(description="추가 납부 한도용 — 실제로 공제받은 세액 [{first_year, year, amount(원)}]")] = None,
                                   carryforward_left: Annotated[list | None, Field(description="추가 납부 때 차감할 이월 공제액 [{first_year, amount(원)}]")] = None,
                                   only_first_years: Annotated[list | None, Field(description="이 공제를 적용한 최초 공제 과세연도 목록(예: [2021, 2022] — 2023년부터는 통합고용세액공제를 고른 경우). 비우면 늘어난 해 전부")] = None,
                                   fy_start: Annotated[str | None, Field(description="과세연도 개시일 YYYY-MM-DD(선택) — year=2027일 때만 씀: 2026년에 개시해 2027년에 끝나는 과세연도인지, 2027.1.1. 이후 개시인지를 가름. 비우면 12월 결산으로 봄. 12월 결산이 아니면 year는 개시일이 속하는 연도(2027만 2026년 개시분도 받음)")] = None) -> dict:
        """Employment increase tax credit for 2018-2024 headcount growth and clawback (고용증대 세액공제).
    고용을 증대시킨 기업에 대한 세액공제 — 2018~2024년에 상시근로자가 늘어난 기업의 과세연도별 공제 대상 세액과 인원 감소 시 추가 납부액(조세특례제한법 제29조의7). 언제: 2022년까지 직원이 늘어난 회사가 그 해와 뒤 1~2년의 공제를 구하거나, 2023·2024년 증가분을 통합고용세액공제와 비교할 때.
    입력: 과세연도 → year, 기업 규모 → size, 연도별 상시근로자 수 → headcounts, 수도권 밖 여부 → outside_capital_area, 이 공제를 적용한 해 → only_first_years.
    계산: 늘어난 인원(전체 증가 인원 한도) × 1인당 금액 — 청년등은 중소기업 1,100만원(수도권 밖 1,200만원, 2021·2022년 수도권 밖 1,300만원), 중견 800만원, 그 밖 400만원. 청년등 외는 중소기업 700만원·770만원, 중견 450만원, 그 밖 0.
      최초 공제 과세연도와 그 뒤 1년(중소·중견기업 2년) 동안 공제. 전체 인원이 최초 공제 과세연도보다 줄면 중단, 청년등만 줄면 청년등 외 금액으로 공제. 준 해에는 추가 납부액 계산.
    결과: 공제 대상 세액, 추가 납부세액, 계산(최초 공제 과세연도별 증가 인원·차수·1인당 금액·공제액·추가 납부), 판단·근거·주의.
      2020년에 인원이 준 2018·2019년 최초 공제분은 사후관리 유예(제29조의7제5항~제7항): 2020년은 추가 납부 없음, 2021년에 회복하면 공제 재개, 2021·2022년에 줄면 추가 납부 — headcounts에 2018년부터 넣음.
    범위 밖: 2019.1.1. 전에 신고한 2018 과세연도분, 2020.1.1. 전에 신고한 감소 과세연도의 종전 사후관리 식, 2017년 이전 제도, 최저한세·이월(minimum_tax_adjustment), 통합고용세액공제(integrated_employment_credit)."""
        r = INC.employment_increase_credit(year, size, headcounts, outside_capital_area, credits_taken, carryforward_left, only_first_years, fy_start)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    def integrated_investment_credit(year: Annotated[int, Field(description="과세연도(2020~2026 — 2020은 2021.1.1. 이후 신고분, 법률 제17759호 부칙 제4조제1항). 2027은 투자지역별 비율의 권역 규정을 시행령 2027.1.1. 시행본에서 찾지 못해 까닭을 알리고 멈춤")],
                                     size: Annotated[str, Field(description="중소기업 | 중견기업 | 일반 | 졸업 뒤 3년(2025년부터 — 최초로 중소기업에 해당하지 않게 된 과세연도 개시일부터 3년 안에 끝나는 과세연도, graduated_year와 함께)")],
                                     investments: Annotated[list, Field(description="그 과세연도 투자금액 [{kind(일반 | 신성장 | 국가전략 | 반도체), amount(원)}] — 신성장·국가전략·반도체는 시설 인정을 받은 금액")],
                                     prior3_total: Annotated[int, Field(description="해당 과세연도 개시일부터 소급해 3년간 투자한 금액의 합계(원). 추가공제 계산용", ge=0)] = 0,
                                     history_months: Annotated[int | None, Field(description="투자금액이 처음 생긴 과세연도 개시일부터 해당 과세연도 개시일까지의 개월 수(36개월 미만일 때만)")] = None,
                                     months: Annotated[int, Field(description="해당 과세연도 개월 수", ge=1, le=12)] = 12,
                                     in_overconcentration_zone: Annotated[bool, Field(description="투자한 사업장이 수도권과밀억제권역 안이면 true(산업단지·공업지역은 false)")] = False,
                                     expansion: Annotated[bool, Field(description="증설투자면 true, 낡은 설비를 바꾸는 대체투자면 false")] = False,
                                     graduated_year: Annotated[int | None, Field(description="size='졸업 뒤 3년'일 때 최초로 중소기업에 해당하지 않게 된 과세연도 — 2025 이후여야 졸업 뒤 3년 율, 그 전이면 중견기업 율(법률 제20617호 부칙 제5조제2항)")] = None,
                                     graduate_status: Annotated[str | None, Field(description="size='졸업 뒤 3년'일 때 그 과세연도의 지위: 중견기업 | 일반 — 임시 투자 세액공제(제24조제1항제3호) 율을 정함. 비우면 본칙만 적용하고 두 경우 금액을 판단에 표시")] = None,
                                     fy_start: Annotated[str | None, Field(description="과세연도 개시일 YYYY-MM-DD(선택) — year=2027일 때만 씀: 2026년에 개시해 2027년에 끝나는 과세연도인지, 2027.1.1. 이후 개시인지를 가름. 비우면 12월 결산으로 봄. 12월 결산이 아니면 year는 개시일이 속하는 연도(2027만 2026년 개시분도 받음)")] = None) -> dict:
        """Integrated investment tax credit for business asset investment, basic and additional (통합투자세액공제).
    통합투자세액공제 — 사업용 자산 투자금액에 대한 기본공제와 추가공제(조세특례제한법 제24조). 언제: 기계장치 등 설비에 투자한 회사가 그 해 공제받을 금액을 구하거나, 창업감면·특별세액감면과 어느 쪽이 유리한지 비교할 때.
    입력: 과세연도 → year, 기업 규모 → size, 자산 구분별 투자금액 → investments, 직전 3년 투자 합계 → prior3_total, 수도권과밀억제권역·증설 여부 → in_overconcentration_zone·expansion.
    계산: 기본공제 = 투자금액 × 공제율(연도·규모·자산 구분별 — 중소기업 일반 자산은 본칙 10%, 2023~2025 임시 공제 12%). 추가공제 = 직전 3년 연평균 투자금액을 넘는 금액 × 3%(국가전략 4%, 임시·2025년부터 10%), 기본공제의 2배 한도.
      2024·2025 과세연도는 본칙과 임시 공제 중 큰 쪽, 2023 과세연도는 임시 공제. 수도권과밀억제권역 안 증설투자는 배제.
      2020 과세연도는 2021.1.1. 이후 신고분이라 2021 율표(국가전략 구분 없음) — 종전 투자세액공제와 하나만 선택(법률 제17759호 부칙 제4조제1항·제36조, 종전 공제는 계산 안 함).
      '졸업 뒤 3년' 율은 2025.1.1. 이후 개시 과세연도에 처음 졸업한 경우만(graduated_year, 법률 제20617호 부칙 제5조제2항) — 그 전 졸업이면 중견기업 율, 미입력이면 졸업 뒤 3년 율로 계산하고 판단에 표시.
      졸업 기업의 임시 공제(2025 과세연도)는 제3호에 중소·중견·그 밖 율만 있어 graduate_status(중견기업·일반)의 율로 본칙과 비교.
    결과: 기본공제, 추가공제, 공제 대상 세액, 적용(본칙·임시·배제), 계산(구분별 공제율·3년 연평균·초과 투자액·본칙과 임시 비교), 판단·근거·주의.
    범위 밖: 공제 대상 자산 판정, 종전 자산별 투자세액공제(2020 과세연도 선택분 포함), 다른 목적 전용 시 납부세액, 최저한세·이월(minimum_tax_adjustment), 농어촌특별세(rural_special_tax)."""
        r = INC.integrated_investment_credit(year, size, investments, prior3_total, history_months, months, in_overconcentration_zone, expansion, graduated_year, graduate_status, fy_start)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    def rnd_tax_credit(year: Annotated[int, Field(description="과세연도(2016~2026). 2027은 지역별 비율의 권역 규정을 시행령 2027.1.1. 시행본에서 찾지 못해 까닭을 알리고 멈춤", ge=2016)],
                       size: Annotated[str, Field(description="중소기업 | 졸업 뒤 3년(최초로 중소기업에 해당하지 않게 된 과세연도 개시일부터 3년 안에 끝나는 과세연도) | 졸업 뒤 4~5년 | 중견기업 | 일반")],
                       current: Annotated[int, Field(description="해당 과세연도에 발생한 일반연구·인력개발비(원)", ge=0)],
                       prior4: Annotated[list, Field(description="직전 4개 과세연도의 일반연구·인력개발비 [직전, 2년 전, 3년 전, 4년 전](원, 없던 해는 0)")],
                       revenue: Annotated[int | None, Field(description="해당 과세연도 수입금액(원) — 일반기업의 당기분 공제율 계산용", gt=0)] = None,
                       graduated_year: Annotated[int | None, Field(description="최초로 중소기업에 해당하지 않게 된 과세연도(졸업 뒤 구간, 2025 과세연도부터 필요)")] = None,
                       months: Annotated[int, Field(description="해당 과세연도 개월 수", ge=1, le=12)] = 12,
                       fy_start: Annotated[str | None, Field(description="과세연도 개시일 YYYY-MM-DD(선택) — year=2027일 때만 씀: 2026년에 개시해 2027년에 끝나는 과세연도인지, 2027.1.1. 이후 개시인지를 가름. 비우면 12월 결산으로 봄. 12월 결산이 아니면 year는 개시일이 속하는 연도(2027만 2026년 개시분도 받음)")] = None) -> dict:
        """R&D tax credit: research and human resources development tax credit, current vs incremental (연구·인력개발비 세액공제).
    연구·인력개발비 세액공제 — 일반연구·인력개발비의 당기분과 증가분을 계산해 큰 쪽을 고른 공제 대상 세액(조세특례제한법 제10조제1항제3호). 언제: 연구소·전담부서를 둔 회사가 그 해 연구개발비로 공제받을 세액을 구하거나, 창업감면과 함께 적용했을 때의 세 부담을 볼 때.
    입력: 과세연도 → year, 기업 규모 → size, 당기 발생액 → current, 직전 4개 과세연도 발생액 → prior4, 수입금액 → revenue, 졸업 연도 → graduated_year.
    계산: 당기분 = 발생액 × 공제율(중소기업 25%, 졸업 뒤 3년 15%·그 뒤 2년 10% — 2025년 이후 졸업은 20%·15%, 중견기업 8%, 일반기업은 수입금액 대비 비율의 절반·2% 한도).
      증가분 = 직전 과세연도를 넘는 금액 × 50%(중견 40%, 일반 25%). 소급 4년간 발생이 없거나 직전 발생액이 4년 연평균보다 적으면 당기분만.
    결과: 공제 대상 세액, 선택(당기분·증가분), 당기분, 증가분, 계산(공제율·4년 연평균·증가분 적용 가능 여부), 판단·근거·주의.
    범위 밖: 신성장·원천기술과 국가전략기술 연구개발비, 연구·인력개발비 해당 여부 판정, 합병·분할 승계분 조정, 최저한세·이월(minimum_tax_adjustment)."""
        r = INC.rnd_tax_credit(year, size, current, prior4, revenue, graduated_year, months, fy_start)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    def startup_tax_reduction(founded_on: Annotated[str, Field(description="창업일(법인 설립등기일) YYYY-MM-DD — 2016.1.1.~2026.12.31.(2027년 창업은 제6조 전부개정·권역 시행령 미공포로 계산하지 않음)")],
                              region: Annotated[str, Field(description="창업 지역: 수도권과밀억제권역 | 수도권(과밀억제권역도 인구감소지역도 아닌 수도권) | 수도권 인구감소지역 | 수도권 밖")],
                              year: Annotated[int, Field(description="과세연도(2016~2027 — 2027은 2026.12.31.까지 창업한 경우의 종전 규정)", ge=2016, le=2027)],
                              first_income_year: Annotated[int, Field(description="해당 사업에서 최초로 소득이 발생한 과세연도(벤처 확인으로 적용받으면 확인일 이후 최초 소득 과세연도)")],
                              tax: Annotated[int, Field(description="그 과세연도 법인세 산출세액(원)", ge=0)],
                              taxable_base: Annotated[int, Field(description="그 과세연도 과세표준(원)", gt=0)],
                              eligible_income: Annotated[int | None, Field(description="감면 대상 사업에서 발생한 소득(원). 비우면 과세표준 전부", ge=0)] = None,
                              youth: Annotated[bool, Field(description="청년창업중소기업 여부 — 대표자가 창업 당시 15~34세(2018.5.28. 이전 창업은 15~29세, 병역 기간 6년 한도 차감)이고 법인의 최대주주")] = False,
                              industry: Annotated[str, Field(description="업종: 제조업 | 위탁제조(제조업체에 맡겨 생산) | 통신판매업 | 그 밖의 대상 업종 | 도매업 | 소매업")] = "제조업",
                              oem: Annotated[dict | None, Field(description="위탁제조일 때 {domestic_maker(국내 제조업체 위탁), own_planning(직접 기획), own_name(자기 명의 제조), own_sale(인수해 자기 책임으로 직접 판매)} 각 true/false")] = None,
                              venture_confirmed_on: Annotated[str, Field(description="벤처기업 확인일 YYYY-MM-DD(창업 후 3년 안에 확인받은 경우)")] = "",
                              business_started_on: Annotated[str, Field(description="사업 개시일 YYYY-MM-DD(창업일과 다르면)")] = "") -> dict:
        """Start-up SME tax reduction: eligibility, reduction rate, period and amount (창업중소기업 세액감면).
    창업중소기업 세액감면 — 창업일·지역·청년 여부·업종으로 감면 대상인지와 감면율, 감면기간, 그 과세연도 감면세액(조세특례제한법 제6조). 언제: 창업한 지 몇 해 안 된 중소기업이 이익이 난 해에 법인세를 얼마나 감면받는지, 위탁생산·온라인 판매 회사가 대상인지 볼 때.
    입력: 창업일 → founded_on, 지역 → region, 과세연도 → year, 최초 소득 과세연도 → first_income_year, 산출세액 → tax, 과세표준 → taxable_base, 청년창업 → youth, 업종 → industry, 위탁제조 요건 → oem, 벤처 확인일 → venture_confirmed_on.
    계산: 감면세액 = 산출세액 × 감면 대상 소득 ÷ 과세표준 × 감면율. 감면기간은 최초 소득 과세연도(사업 개시 후 5년이 되는 해까지 소득이 없으면 그 해)부터 5개 과세연도.
      감면율은 창업일 기준 — 2016년 과밀억제권역 밖 50%, 2017.1.1.~2018.5.28. 청년 75%·50%, 2018.5.29.~2025년 청년 100%·50%와 과밀억제권역 밖 일반 50%, 2026년부터 100·75·50·25%.
      위탁제조는 국내 제조업체 위탁·직접 기획·자기 명의·자기 책임 직접 판매를 모두 갖추면 제조업(시행규칙 제4조의2, 2017.3.17. 전은 제2조제1항 — 2016년 창업 포함). 도매업·소매업은 대상 아님. 100%가 아니면 최저한세 적용.
    결과: 감면세액, 적용(제1항·제2항·대상 아님·감면기간 아님), 감면율, 감면 후 세액, 계산(감면기간·연차·감면 대상 세액·최저한세), 판단·근거·주의.
    범위 밖: 2018.1.1.~5.28. 창업의 신성장 서비스업 75% 특례, 수입금액이 작은 창업기업 감면(제6항), 고용 증가 추가 감면(제7항), 창업보육센터·에너지신기술기업, 1년 미만 과세연도, 개인사업자."""
        r = INC.startup_tax_reduction(founded_on, region, year, first_income_year, tax, taxable_base, eligible_income, youth, industry, oem, venture_confirmed_on, business_started_on)
        if "error" in r:
            return r
        if year >= _V27.YEAR_2027_START.year:
            return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"], 대조=list(INC._STARTUP_2027_NOTE))
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    def sme_special_tax_reduction(year: YEAR_TO_2027,
                                  size: Annotated[str, Field(description="소기업 | 중기업(중소기업 중 소기업이 아닌 기업) — 소기업은 매출액이 중소기업기본법 시행령 별표 3 기준 이내")],
                                  hq_in_capital_area: Annotated[bool, Field(description="본점(사업장)이 수도권에 있으면 true — 본점이 수도권이면 모든 사업장을 수도권으로 봄")],
                                  industry_group: Annotated[str, Field(description="도매업등(도매·소매·의료업) | 그 밖의 감면 업종(제조업 등). 조문 MCP sme_tax_incentives_guide의 업종 이름(제조업·위탁제조·통신판매업·도매업·소매업·그 밖의 대상 업종)도 받음")],
                                  tax: Annotated[int, Field(description="그 과세연도 법인세 산출세액(원)", ge=0)],
                                  taxable_base: Annotated[int, Field(description="그 과세연도 과세표준(원)", gt=0)],
                                  eligible_income: Annotated[int | None, Field(description="감면 업종 사업장에서 발생한 소득(원). 비우면 과세표준 전부", ge=0)] = None,
                                  employees_prev: Annotated[float | None, Field(description="직전 과세연도 상시근로자 수(한도 계산용)", ge=0)] = None,
                                  employees_now: Annotated[float | None, Field(description="해당 과세연도 상시근로자 수", ge=0)] = None) -> dict:
        """Special tax reduction for SMEs by size, region and industry (중소기업 특별세액감면).
    중소기업 특별세액감면 — 기업 규모·지역·업종별 감면율과 한도를 적용한 감면세액(조세특례제한법 제7조). 언제: 창업감면 대상이 아니거나 감면기간이 끝난 중소기업(도매·소매 포함)이 해마다 받을 수 있는 법인세 감면을 계산할 때.
    입력: 과세연도 → year, 소기업·중기업 → size, 본점 수도권 여부 → hq_in_capital_area, 업종 묶음 → industry_group, 산출세액 → tax, 과세표준 → taxable_base, 상시근로자 수 → employees_prev·employees_now.
    계산: 감면세액 = 산출세액 × 감면 대상 소득 ÷ 과세표준 × 감면율. 소기업 도매업등 10%, 소기업 그 밖 업종 수도권 20%·수도권 밖 30%, 중기업 수도권 밖 도매업등 5%·그 밖 15%, 중기업 수도권은 없음.
      2018년부터 한도 1억원(상시근로자가 줄면 1명당 500만원 차감). 최저한세(과세표준 × 7%) 적용.
    결과: 감면세액, 감면율, 감면 후 세액, 계산(감면 대상 세액·한도·최저한세), 판단·근거·주의.
      2027 과세연도(2027.1.1. 이후 개시)는 제7조 개정(법률 제22152호) 뒤에도 이 구분의 감면율·한도가 같아 같은 식으로 계산하고 대조 기록을 붙임.
    범위 밖: 소기업 매출액 기준 판정, 수도권 중기업 예외 업종, 성실사업자 110% 특례(2026까지), 전기·수소차 임대업, 알뜰주유소 특례, 중소기업 졸업 뒤 3년 감면(2027~), 개인사업자."""
        r = INC.sme_special_tax_reduction(year, size, hq_in_capital_area, industry_group, tax, taxable_base, eligible_income, employees_prev, employees_now)
        if "error" in r:
            return r
        out = _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])
        if "대조" in r:
            out["대조"] = r["대조"]
        return out

    @mcp.tool(annotations=CALC)
    @_guard
    def loss_carryback_refund(year: Annotated[int, Field(description="결손금이 발생한 사업연도(2017~2027)")],
                              loss: Annotated[int, Field(description="그 사업연도 결손금(원, 양수)", gt=0)],
                              prior_base: Annotated[int, Field(description="직전 사업연도 과세표준(원)", ge=0)],
                              prior_credits: Annotated[int, Field(description="직전 사업연도에 공제·감면받은 법인세액(원)", ge=0)] = 0,
                              carryback: Annotated[int | None, Field(description="소급공제 받으려는 결손금(원). 비우면 결손금과 직전 과세표준 중 작은 금액", gt=0)] = None) -> dict:
        """Net operating loss carryback refund of prior-year corporate tax for SMEs (결손금 소급공제).
    결손금 소급공제 환급 — 중소기업이 결손이 난 해에 직전 사업연도에 낸 법인세를 돌려받는 금액과 이월할 결손금(법인세법 제72조). 언제: 전년도에 법인세를 냈는데 올해 적자가 난 중소기업이 이월공제 대신 환급을 받을 수 있는지 볼 때.
    입력: 결손 사업연도 → year, 결손금 → loss, 직전 과세표준 → prior_base, 직전 공제·감면세액 → prior_credits, 소급공제 신청액 → carryback.
    계산: 환급세액 = 직전 산출세액 − (직전 과세표준 − 소급공제 결손금) × 직전 사업연도 세율. 한도 = 직전 산출세액 − 공제·감면세액(시행령 제110조제1항).
      한도에 걸리면 한도만큼 환급받는 가장 작은 소급공제액을 함께 표시(나머지는 이월하는 편이 유리).
    결과: 환급세액, 소급공제 결손금, 이월할 결손금, 계산(직전 산출세액·소급공제 후 세액·차액·한도), 판단·근거·주의.
      2027 결손 사업연도는 직전(2026) 사업연도 세율로 계산하고, 제72조·시행령 제110조가 그대로인 대조 기록을 붙인다.
    범위 밖: 2020·2021년 한시 특례(조세특례제한법 제8조의4), 1년 미만 사업연도, 개인사업자, 환급 후 경정에 따른 추징세액."""
        r = INC.loss_carryback_refund(year, loss, prior_base, prior_credits, carryback, year_max=2027)
        if "error" in r:
            return r
        out = _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])
        if year == _V27.YEAR_2027_START.year:
            out["대조"] = _cit_2027("제72조(결손금 소급공제)", "제110조")
        return out

    @mcp.tool(annotations=CALC)
    @_guard
    def qualified_merger_asset_adjustment(assets: Annotated[list[dict], Field(description="승계 자산 목록 [{자산: 이름, 세무상장부가액: 피합병법인의 세무상 장부가액(원), 시가: 합병등기일 시가(원), 계상액: 합병법인이 장부에 계상한 금액(원, 비우면 시가), 감가상각자산: true|false}]")]) -> dict:
        """Qualified merger: asset adjustment account entries per acquired asset at the merger date (적격합병 자산조정계정).
    적격합병 자산조정계정 세무조정 — 합병법인이 승계한 자산별로 자산조정계정(시가 − 피합병법인 세무상 장부가액)과 시가와 다르게 계상한 금액의 세무조정·소득처분(법인세법 제44조의3제1항, 시행령 제80조의4제1항). 언제: 적격합병으로 받은 자산을 시가(또는 다른 금액)로 계상했을 때 합병등기일이 속하는 사업연도의 세무조정을 정할 때.
    입력: 자산별 피합병법인 세무상 장부가액·시가·합병법인 계상액 → assets.
    계산: 자산조정계정 = 시가 − 세무상 장부가액(양수면 손금산입 △유보, 음수면 익금산입 유보). 계상액 − 시가는 시가와 다르게 계상한 부분으로 따로 조정(법 제42조제1항).
      조문의 '차액을 익금에 산입'하는 부분은 자산을 시가로 계상하면 장부에 이미 반영된 것으로 보아 익금산입 줄을 따로 내지 않는다.
    결과: 세무조정[{구분, 과목, 금액, 소득처분, 근거, 산식}], 손금산입·익금산입 합계, 계산(자산별 자산조정계정·후속처리), 판단·근거·주의.
    범위 밖: 적격 요건 판정, 합병매수차손익, 포합주식·합병대가·의제배당, 유보 승계, 이후 사업연도의 상계·추인과 사후관리."""
        r = MERGER.qualified_merger_asset_adjustment(assets)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("법인세법", "제16조제1항제4호·제19조·제40조"), "의제배당의 익금불산입(제18조의4)은 foreign_subsidiary_dividend로 따로 판정"])
    def foreign_subsidiary_liquidation(tax_basis: Annotated[int, Field(description="청산하는 자회사 주식의 세무상 취득가액(원) — 출자액에 손금불산입된 평가손실·지분법손실 등 유보를 반영한 금액", ge=0)],
                                       distribution: Annotated[int, Field(description="잔여재산 분배로 받은 금전과 그 밖의 재산의 가액(원, 없으면 0)", ge=0)],
                                       completed_on: Annotated[str, Field(description="청산이 끝나 잔여재산 분배가 완료된 날(배분 가능한 잔여재산이 없음이 확인된 날) YYYY-MM-DD. 비우면 손금 귀속을 정하지 않음")] = "",
                                       fy_end: Annotated[str, Field(description="내국법인의 사업연도 종료일 YYYY-MM-DD(12월 결산이 아니면)")] = "",
                                       book_value: Annotated[int | None, Field(description="회계 장부가액(원, 선택) — 세무상 취득가액과 다르면 유보 정리액을 함께 표시", ge=0)] = None) -> dict:
        """Foreign subsidiary liquidation gain or loss: deemed dividend or loss and timing (해외 자회사 청산).
    해외 자회사 청산 손익 — 잔여재산 분배액과 주식 취득가액을 비교해 의제배당 또는 청산손실, 손실의 손금 귀속 사업연도(법인세법 제16조제1항제4호). 언제: 해외현지법인을 청산하면서 투자주식에서 생기는 손익과 그 귀속 시기를 정할 때.
    입력: 세무상 취득가액 → tax_basis, 잔여재산 분배액 → distribution, 청산·분배 완료일 → completed_on, 사업연도 종료일 → fy_end, 회계 장부가액 → book_value.
    계산: 분배액이 취득가액을 넘으면 초과액은 의제배당. 못 미치면 차액은 청산손실 — 청산이 끝나 잔여재산 분배가 완료된 날이 속하는 사업연도의 손금(법인46012-442, 사전-2015-법령해석법인-0057, 사전-2021-법령해석법인-1372).
    결과: 구분(의제배당·청산손실·손익 없음), 의제배당, 청산손실, 손금 귀속(사업연도 종료일·기준일), 유보 정리, 판단·근거·주의.
    범위 밖: 자회사에 대한 대여금·미수금의 대손과 채권 포기(따로 판정), 의제배당의 익금불산입 요건(foreign_subsidiary_dividend), 외국환 청산보고(foreign_exchange_reporting)."""
        r = MY.foreign_subsidiary_liquidation(tax_basis, distribution, completed_on, fy_end, book_value)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        "조세특례제한법 제132조제1항 각 호 외의 부분(최저한세율: 중소기업 100분의 7, 졸업 뒤 8·9, 일반 10·12·17) — 2027.1.1. 시행본이 2026 시행본과 같음"
        "(대조: 법률 제22152호 2026.12.22. 공포, 대조일 " + _V27.VERIFIED_ON_TEXT + ")",
        "제132조제1항제2호~제4호의 최저한세 적용 대상 목록은 개정됨(제7조의3·제85조의8·제121조의34·제63조의2·제104조의24·제121조의36 추가, 제29조의2·제29조의3 제외 — "
        "법률 제22152호 부칙 제34조: 2027.1.1. 이후 개시하는 과세연도부터) — 이 도구는 세율만 곱하며, 감면별 배제 계산(minimum_tax_adjustment)은 2027년을 받지 않음"])
    def minimum_tax(base_before_incentives: WON, year: YEAR_TO_2027,
                    sme: Annotated[bool, Field(description="중소기업 여부")] = True,
                    grace_year: Annotated[int, Field(description="중소기업 졸업 후 경과 연차(0=해당 없음, 0~5)")] = 0) -> dict:
        """Minimum tax: tax base before reductions times minimum tax rate, incl. SME grace years (최저한세).
    최저한세(감면 전 과세표준 × 최저한세율). 언제: 세액감면·공제를 받은 뒤에도 납부해야 할 최저한세를 확인할 때(중소기업 졸업 유예 연차 포함).
입력: 감면 전 과세표준(원) → base_before_incentives, 사업연도(2016~2027) → year, 중소기업 여부 → sme, 졸업 후 경과 연차(0~5) → grace_year.
결과: 최저한세액, 근거(조세특례제한법 제132조제1항). Minimum corporate tax = base before incentives × minimum tax rate.
배제 순서·서식은 minimum_tax_adjustment."""
        _chk.int_range("grace_year", grace_year, 0, 5, "중소기업 졸업 후 경과 연차(0=해당 없음) ")
        # 2027: 세율이 그대로라 2026 표로 계산(법인세 연도표는 늘리지 않음)
        return _ok({"최저한세": C.min_tax(base_before_incentives, sme=sme, grace_year=grace_year, year=min(year, VERIFIED_2027_TABLE_YEAR))}, "조세특례제한법 제132조①")

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        "조세특례제한법 제132조제1항 각 호 외의 부분(최저한세율)·제144조 이월공제기간, 시행령 제126조, 법인세법 제55조 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(법률 제22152호·제22148호, 대조일 " + _V27.VERIFIED_ON_TEXT + ")",
        "제132조제1항제4호 개정(부칙 제34조①: 2027.1.1. 이후 개시 과세연도부터) 반영 — 제63조의2·제104조의24 감면(코드 109·11F·11H)은 100% 감면 과세연도가 아니면 최저한세 적용대상(full_exemption으로 구분). "
        "개정 서식(법인세법 시행규칙 별지 제4호·제8호서식)의 새 코드는 공포 전이라 종전 코드로 표시",
        "제132조제1항제2호에 제85조의8·제121조의34 추가 — 그 익금불산입액은 2027 개시분부터 114(최저한세 적용대상 익금불산입·손금산입)에 넣을 것. "
        "제3호에 추가된 제7조의3(게임콘텐츠 제작비용 세액공제), 제4호의 제121조의36 감면은 서식 코드가 공포 전이라 이 도구에 넣을 수 없음",
        "제132조제1항제3호에서 빠진 종전 제29조의2·제29조의3 세액공제(코드 14S·14X·18J)의 이월분은 2027 사업연도에 계산하지 않음(부칙 제34조②가 시행 전 개시 과세연도만 정함)"])
    def minimum_tax_adjustment(
        year: YEAR_TO_2027,
        sme: Annotated[bool, Field(description="중소기업 여부")] = True,
        grace_year: Annotated[int, Field(description="중소기업 졸업 후 경과 연차 0~5 (127). sme=True면 0이어야 함")] = 0,
        months: Annotated[int, Field(description="사업연도 월수 1~12")] = 12,
        *,
        net_income: Annotated[int, Field(description="101 결산서상 당기순이익(음수 가능)")],
        income_add: Annotated[int, Field(description="102 익금산입(≥0)")],
        income_deduct: Annotated[int, Field(description="103 손금산입(익금불산입 포함, ≥0)")],
        reserve: Annotated[int, Field(description="105 최저한세 적용대상 준비금(103에 포함된 금액)")] = 0,
        special_depreciation: Annotated[int, Field(description="106 특별상각 및 특례자산 감가상각비(103에 포함)")] = 0,
        donation_excess: Annotated[int, Field(description="108 기부금 한도초과액")] = 0,
        donation_carryover: Annotated[int, Field(description="109 기부금 한도초과 이월액 손금산입")] = 0,
        loss_carryforward: Annotated[int, Field(description="111 이월결손금")] = 0,
        nontaxable: Annotated[int, Field(description="112 비과세소득")] = 0,
        nontaxable_mt: Annotated[int, Field(description="113 그중 최저한세 적용대상")] = 0,
        exclusion_mt: Annotated[int, Field(description="114 최저한세 적용대상 익금불산입·손금산입(103에 포함)")] = 0,
        income_deduction: Annotated[int, Field(description="116 소득공제")] = 0,
        income_deduction_mt: Annotated[int, Field(description="117 그중 최저한세 적용대상")] = 0,
        reductions: Annotated[list, Field(description="세액감면 [{code, amount, full_exemption(2027년 코드 109·11F·11H만: 법인세 100% 감면 과세연도면 true)}]")] = None,
        credits: Annotated[list, Field(description="세액공제 [{code, current(당기발생, 기본 0), carryforward([{year, amount, period(종전 이월공제기간 5·7·10, 기본 5)}], 기본 [])}]")] = None,
        exclusion_order: Annotated[list, Field(description="신고 때 납세의무자가 고른 배제 순서(코드 또는 \"105\"·\"106\"·\"114\"·\"113\"·\"117\"). 빈 목록이면 시행령 제126조제5항 순서")] = None,
        fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
        fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None,
        filing_date: Annotated[str | None, Field(description=_FILING_DESC)] = None,
    ) -> dict:
        """Corporate minimum tax adjustment: credits and reductions excluded and carried forward (최저한세 조정).
    언제: 법인세 감면·공제 후 세액이 최저한세에 미달할 때 배제 순서와 이월액을 구한다.
    입력: 2016~2027년 사업연도(2027: 본사 지방이전·국내복귀 감면 코드 109·11F·11H는 full_exemption 필요, 종전 제29조의2·제29조의3 공제 코드는 계산하지 않음). 감면·공제별 코드와 발생연도를 구분한다. 10년 이월은 2021.1.1. 이후 신고분부터이며 이미 만료된 금액은 제외한다. 비역년·기한후 신고는 사업연도 개시일·종료일과 실제 신고일을 넣는다."""
        return _minimum_tax_adjustment_impl(year, sme, grace_year, months, net_income=net_income, income_add=income_add, income_deduct=income_deduct, reserve=reserve, special_depreciation=special_depreciation, donation_excess=donation_excess, donation_carryover=donation_carryover, loss_carryforward=loss_carryforward, nontaxable=nontaxable, nontaxable_mt=nontaxable_mt, exclusion_mt=exclusion_mt, income_deduction=income_deduction, income_deduction_mt=income_deduction_mt, reductions=reductions, credits=credits, exclusion_order=exclusion_order, fy_start=fy_start, fy_end=fy_end, filing_date=filing_date)
