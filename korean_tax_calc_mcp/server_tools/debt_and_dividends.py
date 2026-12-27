"""대손금·기업업무추진비 세무조정과 자본전입 의제배당을 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import math
from typing import Annotated, Any, Literal, cast

from pydantic import Field

from .. import kst, vocab
from ..engine import verified2027 as _V27
from ..tools_adjustments import (
    bad_debt_adjustment_impl as _bad_debt_adjustment_impl,
    deemed_dividend_bonus_shares_impl as _deemed_dividend_bonus_shares_impl,
    entertainment_adjustment_impl as _entertainment_adjustment_impl,
)

from ._common import CALC, WON
from ._year_rules import YEAR_TO_2027, _open_2027
from .corporate_limits import _FILING_DESC, _FY_END_DESC, _FY_START_DESC


def _build_tax_adjustment_result(settlements, result, calc_dict=None):
    """세무조정 출력 통일: 결과 첫 키에 세무조정·소득처분별_합계·손금불산입_합계 배치."""
    처분별 = {}
    for s in settlements:
        처분 = s["소득처분"]
        처분별[처분] = 처분별.get(처분, 0) + s["금액"]
    처분별 = {k: v for k, v in 처분별.items() if v != 0}
    손금불산입 = sum(v for k, v in 처분별.items() if k != "△유보")
    new_result = {"세무조정": settlements, "소득처분별_합계": 처분별, "손금불산입_합계": 손금불산입}
    new_result.update(result)
    return new_result


# ───────── 끝에서 끝까지 계산기 시범 3종 ─────────

def _loss_rate_floor(rate: float, digits: int = 3) -> float:
    """대손실적률 소수 자릿수 절사(넷째 자리 이하 버림). 분수로 절사 — 0.0003×10⁴ = 2.999…처럼 부동소수 곱이 한 단위 모자라는 오차 방지."""
    from ..engine.exact import exact
    return math.floor(exact(rate) * 10 ** digits) / 10 ** digits


_BD_EXCL_REASON = ("채무보증구상채권", "특수관계인업무무관가지급금")   # 법 제19조의2② 1호·2호
# 영 제19조의2⑥ 각 호 — 법 제19조의2②1호 괄호의 손금 인정 채무보증: (요지, 시행일, 적용 부칙). 시행일 None = 2016년 전부터
_BD_GUARANTEE = {
    1: ("「독점규제 및 공정거래에 관한 법률」 제24조(2021.12.30. 전 제10조의2①) 각 호의 채무보증", None, ""),
    2: ("영 제61조② 각 호의 금융회사 등이 행한 채무보증", None, ""),
    3: ("법률에 따라 신용보증사업을 영위하는 법인이 행한 채무보증", None, ""),
    4: ("「대ㆍ중소기업 상생협력 촉진에 관한 법률」에 따른 위탁기업이 수탁기업협의회 구성원인 수탁기업에 행한 채무보증", None, ""),
    5: ("건설업(2018.2.13.부터 전기 통신업 포함) 내국법인이 건설사업과 직접 관련하여 특수관계인 아닌 자(민간투자 사업시행자 등은 특수관계인 포함)에 행한 채무보증",
        "2017-02-03", "영 2017.2.3. 개정 부칙 제8조(시행 이후 대손금으로 손금에 산입하는 분부터)"),
    6: ("해외자원개발사업자가 해외자원개발사업과 직접 관련하여 해외에서 설립된 법인에 행한 채무보증",
        "2023-02-28", "영 2023.2.28. 개정 부칙 제5조(시행 이후 해당 채권을 회수할 수 없게 되는 경우, 시행 전 채무보증 포함)"),
    7: ("「해외건설 촉진법」에 따른 해외건설사업자가 해외자원개발을 위한 해외건설업과 직접 관련하여 해외에서 설립된 법인에 행한 채무보증",
        "2023-02-28", "영 2023.2.28. 개정 부칙 제5조(시행 이후 해당 채권을 회수할 수 없게 되는 경우, 시행 전 채무보증 포함)"),
    8: ("내국법인이 「국가자원안보 특별법」에 따른 핵심자원 및 그 소재ㆍ부품의 생산과 직접 관련하여 해외에서 설립된 법인에 행한 채무보증",
        "2026-02-27", "영 2026.2.27. 개정 부칙 제3조(시행 이후 해당 채권을 회수할 수 없게 되는 경우, 시행 전 채무보증 포함)"),
}
_BD_GUARANTEE_TEL = ("2018-02-13", "영 2018.2.13. 개정 부칙 제5조(시행 이후 대손금으로 손금에 산입하는 분부터)")   # 5호 전기 통신업
_BD_RECIPIENT = {"법인": "기타사외유출", "사업자": "기타사외유출", "임원": "상여", "직원": "상여", "주주": "배당", "기타": "기타소득"}   # 영 제106조①1호 가~라목

_BAD_DEBT_WRITEOFFS_DESC = (
    "대손금 [{kind, amount, arose_in(전기·당기), date?, account?, detail?, booked?, "
    "memo_excluded?, ...}]. kind는 소멸시효완성, 화해·확정판결(2019.2.12. 이후 확정분, 2019년은 date 필수), "
    "부도6개월(instrument=외상매출금·받을어음·미수금·기타, months_since_default, mortgage?), "
    "회수불능(파산·강제집행·형의집행·사업폐지·사망·실종), 회수기일2년경과(중소기업의 비특수관계인 외상매출금·미수금, "
    "months_since_due·related_party). 경과 개월은 사업연도 말 기준. booked는 상계·손비·전기부인. 전부 생략하면 "
    "offset을 순서대로 배분, 일부 생략은 손비. excluded_reason은 채무보증구상채권·특수관계인업무무관가지급금, recipient는 "
    "법인(기본)·사업자·임원·직원·주주·기타(국내소득 없는 외국법인 포함). lent_on이 2021.1.1. 이후면 related_at_lending, "
    "이전이면 related_at_event 적용(둘 다 기본 true). 보증 예외는 guarantee_item=1~8과 대손일 date(생략 시 연도 "
    "말), 5호는 guarantor_business=건설업(기본)·전기통신업. 5호 2017.2.3., 전기통신업 2018.2.13., 6·7호 "
    "2023.2.28., 8호 2026.2.27.부터"
)


# ───────── 끝에서 끝까지: 의제배당(잉여금 자본전입) ─────────
# 재원별 허용값·판단 규칙은 facts_vocab.json '의제배당_잉여금자본전입' 항목에서 함께 관리한다.
def _bonus_share_sources(year=None):
    """어휘 '의제배당_잉여금자본전입.판단.재원별'에서 (과세 제외 재원, 과세 대상 재원, Gross-up 비대상 과세 재원) — 코드 상수 없음 (Claude 10-13).
    year: 귀속연도(호출한 도구의 연도로 조회 — 2026-11-14부터. 없으면 오늘 연도, 모듈 로드 때 기본값용)"""
    by = vocab.rule("의제배당_잉여금자본전입", year or kst.today().year)["재원별"]
    non = tuple(k for k, v in by.items() if v == "의제배당 아님")
    tax = tuple(k for k, v in by.items() if "의제배당" in v and "Gross-up 대상" in v and "지분율" not in k)
    tax_gu_false = tuple(k for k, v in by.items() if v == "의제배당·Gross-up 비대상" and "지분율" not in k)
    return non, tax, tax_gu_false


_NON_TAXABLE_SOURCES, _TAXABLE_SOURCES, _TAXABLE_SOURCES_GU_FALSE = _bonus_share_sources()


def _corporate_basis(source, has_self_stock_shift):
    """법인세 납세 주주 대상 근거 조문(법인세법 제16조①2호·3호, 영 제14조①1호가목)."""
    if source in _TAXABLE_SOURCES_GU_FALSE:
        b = "법인세법 제16조①2호 나목" + ("·제16조①3호" if has_self_stock_shift else "")
    elif source in _TAXABLE_SOURCES:
        b = "법인세법 제16조①2호" + ("·제16조①3호" if has_self_stock_shift else "")
    elif source in _NON_TAXABLE_SOURCES:
        if has_self_stock_shift:
            b = "법인세법 제16조①3호, 영 제14조①1호가목"
        else:
            b = ("법인세법 제16조①2호 단서 나목(재평가적립금 — 의제배당 아님)" if source == "재평가적립금"
                 else "법인세법 제16조①2호 단서 가목, 영 제12조①(자본준비금 — 의제배당 아님)")
    else:
        b = ""
    return b


def _income_basis(source, shareholder_type, has_self_stock_shift):
    """소득세법 납세 주주 대상 근거 조문(소득세법 제17조②2호·5호)."""
    if shareholder_type != "개인":
        return _corporate_basis(source, has_self_stock_shift)
    if source in _TAXABLE_SOURCES_GU_FALSE:
        b = "소득세법 제17조②2호 나목·제56조" + ("·제17조②5호" if has_self_stock_shift else "")
    elif source in _TAXABLE_SOURCES:
        b = "소득세법 제17조②2호·제56조" + ("·제17조②5호" if has_self_stock_shift else "")
    elif source in _NON_TAXABLE_SOURCES:
        if has_self_stock_shift:
            b = "소득세법 제17조②5호"
        else:
            b = "소득세법 제17조②2호 단서(과세 제외 재원 — 의제배당 아님)"
    else:
        b = ""
    return b


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027("제19조의2(대손금)·제34조(대손충당금)", "제19조의2·제61조")
    def bad_debt_adjustment(year: YEAR_TO_2027, sme: Annotated[bool, Field(description="중소기업 여부")],
                            book: Annotated[dict, Field(description='장부상 대손충당금 {opening: 기초, offset: 당기상계, provision: 당기설정, closing: 기말, reversal?: 회사 환입액}(원)')],
                            receivables_prev_end_book: WON,
                            receivables_end_book: WON,
                            writeoffs: Annotated[list, Field(description=_BAD_DEBT_WRITEOFFS_DESC)],
                            prior_excess: Annotated[int, Field(description="전기 대손충당금 한도초과액(원)")] = 0,
                            loss_rate_digits: Annotated[int, Field(description="대손실적률 소수 자릿수(기본 3 — 넷째 자리 이하 절사)")] = 3,
                            excluded_receivables_prev_end_book: Annotated[int, Field(description="receivables_prev_end_book 중 법 제19조의2제2항 채권(채무보증 구상채권·특수관계인 업무무관 가지급금) 잔액(원) — 설정대상에서 뺌(법 제34조제2항)", ge=0)] = 0,
                            excluded_receivables_end_book: Annotated[int, Field(description="receivables_end_book 중 법 제19조의2제2항 채권 잔액(원) — 설정대상에서 뺌(법 제34조제2항), 서식 (20) 설정제외", ge=0)] = 0,
                            fy_start: Annotated[str | None, Field(description=_FY_START_DESC + " — 화해·확정판결 확정일이 이 사업연도 안인지 판정")] = None,
                            fy_end: Annotated[str | None, Field(description="사업연도 종료일 YYYY-MM-DD(선택, 생략하면 역년) — 화해·확정판결 확정일이 이 사업연도 안인지 판정")] = None) -> dict:
        """Corporate bad debt tax adjustment for bad debts and bad debt allowance (대손금 세무조정).
    언제: 법인세 신고에서 대손금 인정액과 대손충당금 한도초과액을 함께 조정할 때.
    입력: 2016~2027년 사업연도. 장부상 채권과 설정 제외 채권을 전기말·당기말로 구분하고, 대손 사유와 발생·확정 시점을 넣는다. 보증채무의 예외 요건은 확인한 값만 입력한다."""
        return _bad_debt_adjustment_impl(year, sme, book, receivables_prev_end_book, receivables_end_book, writeoffs, prior_excess, loss_rate_digits, excluded_receivables_prev_end_book, excluded_receivables_end_book, fy_start, fy_end)

    @mcp.tool(annotations=CALC)
    @_guard
    def entertainment_adjustment(year: YEAR_TO_2027, sme: Annotated[bool, Field(description="중소기업 여부")],
                                 months: Annotated[int, Field(description="사업연도 월수(1~12)")] = 12,
                                 include_vat: Annotated[bool, Field(description="현물 접대비 평가 시 부가가치세 포함 여부(기본 True — 사업상 증여는 매출세액 포함, 영 제42조제6항·법 제36조제1항제3호 준용)")] = True,
                                 ledger: Annotated[list, Field(description="원장형 입력 [{항목, 금액, 증빙:'없음'|'영수증 등'|'적격'(기본 '적격'), 성격?:'교제목적'|'직원단체_법인'|'직원단체_비법인'|'임직원부담'|'현물'|'경조금'|'문화'|'사적사용', 시가?, 장부가액?, 건당기준초과?}] — 성격별 포함·제외는 어휘 기업업무추진비_포함항목으로 판단. '사적사용'은 시부인 대상 제외, 직접 손금불산입(상여") ] = cast(Any, ...),
                                 revenue: Annotated[dict | None, Field(description="수입금액 원장형 입력 {매출액, 특수관계매출?(기본 0), 매출할인등:{일반?, 특수관계?}(기본 0)} — 기업회계기준 매출액 기준(영 제42조제1항). 없으면 수입금액 0")] = None,
                                 ledger_total: Annotated[int | None, Field(description="원장(계정) 합계(원) — 주면 ledger 금액 합계와 대조해 다르면 '확인 필요' 판단을 붙임(행을 옮기다 빠지거나 더하다 틀린 경우). ledger는 원장 행을 합치지 말고 한 줄씩 넣는다", ge=0)] = None,
                                 fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
                                 fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None,
                                 filing_date: Annotated[str | None, Field(description=_FILING_DESC)] = None) -> dict:
        """Entertainment expense tax adjustment for corporate tax, incl. pre-2024 years (기업업무추진비 세무조정).
    언제: 법인세 신고에서 접대비(2024년부터 기업업무추진비)의 증빙과 한도초과액을 원장별로 조정할 때.
    입력: year(2016~2027)·sme·months, ledger·revenue와 장부 합계 ledger_total, 부가세 포함 여부 include_vat. fy_start·fy_end와 filing_date는 부칙 적용 기준이다. 증빙은 지출일, 전통시장 등 추가한도는 실제 신고일과 해당 지출 사업연도로 구분한다. 2027 사업연도는 법인세법 제25조·조특법 제136조가 2026.12.22. 개정에서 그대로라 2026과 같은 한도로 계산하고 대조 기록을 붙인다."""
        return _entertainment_adjustment_impl(year, sme, months, include_vat, ledger, revenue, ledger_total, fy_start, fy_end, filing_date)

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        "법인세법 제16조제1항제2호(잉여금 자본전입)는 같고 제3호는 '자기주식 또는 자기출자지분'을 '자기주식등'으로 고친 문구 정리뿐(법률 제22148호, 대조일 " + _V27.VERIFIED_ON_TEXT + "). "
        "제1호 단서·제1호의2 신설(자기주식등 취득·소각 — 부칙 제2조: 2027.1.1. 이후 취득분부터)은 이 도구가 다루지 않는 유형",
        "소득세법 제17조제2항제2호는 같고 제5호는 문구 정리뿐(법률 제22151호, 대조일 " + _V27.VERIFIED_ON_TEXT + "). "
        "제17조제3항 배당가산율은 100분의 11로 개정 — 이 도구는 Gross-up 대상 여부만 알리고 가산액은 계산하지 않음(dividend_tax_credit)",
        "법인세법 시행령 제12조, 소득세법 시행령 제27조 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
        "법인세법 제17조제1항제7호 신설(자기주식등 처분이익 익금불산입 — 부칙 제3조: 2027.1.1. 이후 처분분부터)로 재원 '자기주식처분이익'의 2027년 자본전입은 계산하지 않음"])
    def deemed_dividend_bonus_shares(
        year: YEAR_TO_2027,
        source: Annotated[str, Field(description="재원 — 어휘 '의제배당_잉여금자본전입.판단.재원별' 키: 주식발행초과금·자본준비금·재평가적립금·자기주식처분이익·이익잉여금·재평가적립금_토지1%·상환주식_주식발행초과금·자기주식소각이익_2년내·자기주식소각이익")],
        capitalized_amount: WON,
        par_value: Annotated[int, Field(description="액면가(원/주), 신주 1주의 액면금액")],
        shareholders: Annotated[list, Field(description="[{name, shares, self_stock?:bool}] — 무상증자 직전 보유주식수, 발행법인 자기주식은 self_stock=true")],
        self_stock_allotment: Annotated[Literal["다른주주에게교부", "미교부"], Field(description="자기주식 몫의 무상주를 다른 주주에게 교부했는지")],
        shareholder_type: Annotated[Literal["법인", "개인"], Field(description="주주 구분 — 법인세법 제16조(법인) / 소득세법 제17조(개인) 근거 조문이 다름")],
        capitalized_on: Annotated[str | None, Field(description="자본전입일(YYYY-MM-DD, 선택). 재원이 상환주식_주식발행초과금이고 year가 2024이면 필수 — 2024.2.29. 이후 전입분부터 과세")] = None,
    ) -> dict:
        """Deemed dividend per shareholder on capitalization of reserves (bonus shares) (의제배당).
    잉여금을 자본에 전입(무상증자)할 때 주주별 의제배당 금액. 언제: 법인이 잉여금을 자본에 전입해 무상주를 발행할 때 주주별 의제배당을 계산한다.
입력:
  year — 사업연도(2016~2027). 2027년에 재원이 자기주식처분이익이면 계산하지 않음(아래).
  source — 재원(어휘 '의제배당_잉여금자본전입.판단.재원별' 키): 주식발행초과금·자본준비금·재평가적립금(과세 제외), 이익잉여금·자기주식처분이익·상환주식_주식발행초과금·자기주식소각이익_2년내(과세 대상), 재평가적립금_토지1%(과세 대상·Gross-up 비대상), 자기주식소각이익(과세 제외).
  capitalized_amount — 자본전입액(원).
  par_value — 액면가(원/주).
  shareholders — [{name, shares, self_stock?:bool}]: 무상증자 직전 보유주식수, 발행법인 자기주식은 self_stock=true.
  self_stock_allotment — '다른주주에게교부' | '미교부': 자기주식 몫 무상주를 다른 주주에게 교부했는지.
  shareholder_type — '법인' | '개인': 근거 조문(법인세법 제16조 / 소득세법 제17조)이 다름.
결과: 주주별 {배정주식수, 전입전지분율, 전입후지분율, 의제배당, 과세여부, 근거}, 전입후총주식수, 재원구분, 과세대상합계, 산식.
  재원 어휘에 없으면 'error' 반환(계산하지 않음).
  상환주식_주식발행초과금(이익잉여금으로 상환된 상환주식의 주식발행액면초과액)은 2024.2.29. 이후 자본에 전입하는 분부터 과세(법인세법 시행령 제12조제1항제5호, 2024.2.29. 부칙 제4조) — 그 전 전입분은 의제배당 아님.
  재평가적립금을 일부만 전입하면 1% 토지분은 전입액 × (1% 토지 재평가차액 ÷ 재평가차액 전체)로 나눠 넣을 것(법인세법 시행령 제12조제4항, 소득세법 시행령 제27조제5항).
  2027년 자기주식처분이익 전입: 2027.1.1. 이후 처분한 자기주식의 처분이익은 익금불산입(법인세법 제17조제1항제7호 신설)이라, 그 처분이익이 시행령 제12조제1항의
  '법 제17조제1항 각 호의 금액'(전입해도 의제배당 아님)에 드는지가 처분 시점과 시행령 개정에 달림 — 계산하지 않고 사유를 알림."""
        return _deemed_dividend_bonus_shares_impl(year, source, capitalized_amount, par_value, shareholders, self_stock_allotment, shareholder_type, capitalized_on)
