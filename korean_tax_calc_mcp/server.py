"""korean-tax-calc-mcp — 한국어 세금 계산 MCP 서버(코드 계산, AI 없음).

세율·한도·가산세는 사업연도·과세기간·공급일 기준 연도표(2016~2026)로 계산하고, 표에 없는 연도는 추정하지 않고 멈춘다.
결과마다 근거 조문을 붙인다. 근거 원문은 korean-tax-mcp(law_article)로 확인한다.
"""
import asyncio
import calendar
import functools
import math
import os
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from importlib.metadata import PackageNotFoundError, version as _pkg_version

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from .tool_catalog import ToolCatalog, request_connection
from .engine import calc as K, calc_cit as C, calc_income as I, calc_vat as V, calc_capgains as CG
from .engine.calc_local_income import daily_local_withholding
from .engine.rounding import LOCAL_ROUNDING_BASIS
from .engine import calc_nonprofit as NP
from .engine import calc_merger as MERGER
from .engine import calc_excess_withdrawal as EXW
from .engine import calc_foreign as F
from .engine import calc_branch_exit as BX
from .engine import calc_provision as PV
from .engine import calc_tp as ALR
from .engine import tp_era as TPE
from .engine import calc_tp_screen as TPS
from .engine import calc_multiyear as MY
from .engine import calc_incentive as INC
from .engine.calc_cit import min_tax_adjust
from .engine import calc_inhgift as IG
from .engine import calc_gold_gaps6 as GG
from .engine import calc_tax_priority as TP
from .engine import calc_stock as ST
from .engine import calc_stock_price as SP
from .engine import calc_stock_val as SV
from .engine import calc_official_price as OP
from .engine import calc_building as BL
from .engine import calc_property_tax as PT
from .engine import calc_donation_ind as DI
from .engine import calc_deadline as DL
from .engine import calc_local_withholding_penalty as LWP
from .engine import calc_registration_license as RL
from .engine import calc_vehicle_acquisition as VA
from .engine import calc_vehicle_tax as VT
from .engine import calc_acquisition_house as AH
from .engine.exact import floor_won as _floor_won, trunc_won as _trunc_won, exact as _exact
from .engine import inputs as _chk
from .engine import calc_batch0300 as B
from .engine import calc_cfc as CF
from .engine import calc_cfc_followup as CFF
from .engine import calc_tax_crime_fine as TCF
from .engine import calc_nominee as NOM
from .engine.errors import NoYearTable as _NoYearTable
from . import vocab
from .tools import register_tools as _register_tools
from .tools.commercial_rental_income import (
    commercial_rental_income as _commercial_rental_income,
    input_error as _commercial_rental_input_error,
)
from .tools_income import earned_income_gross_pay_impl as _earned_income_gross_pay_impl
from .tools_vat import common_input_tax_impl as _common_input_tax_impl
from .tools_cit import retirement_allowance_adjustment_impl as _retirement_allowance_adjustment_impl
from .tools_export import export_workbook_impl as _export_workbook_impl, _이름_치환  # noqa: F401 — _이름_치환은 테스트 호환 재수출

# ── 세무조사 판정 도구 (audit 패키지) ──
from .audit.agents import related as _R
from .audit.agents.related_intake import norm_name
from .audit.agents.precheck import run as _precheck_run

AUDIT_INSTRUCTIONS = (
    "한국 세무조사 판정 도구. 특수관계인 판정은 반드시 기준일(사실관계 시점, YYYY-MM-DD)을 넣는다 — "
    "친족 범위(2023.3.1. 전 6촌·4촌, 이후 4촌·3촌)와 조문 위치가 시점마다 다르다. "
    "결과의 '근거'를 그대로 인용하고, 도구가 '확인 필요'라고 한 부분은 추측으로 채우지 않는다. "
    "PDF에서 표를 뽑는 도구만 Upstage(Document Parse + Solar Pro 4)로 전송하며, 나머지는 로컬 계산이다.")

AI_GENERATED = "이 결과의 표 추출·정리는 생성형 AI(Upstage Solar Pro 4)가 수행했습니다. 사람이 원본과 대조해 확인하세요."
AI_GENERATED_EN = "Table extraction and organization in this result was performed by generative AI (Upstage Solar Pro 4). Please verify against the original document."

def _upstage_key():
    import os
    return os.environ.get("UPSTAGE_API_KEY")

from .security import HTTP_MODE, mask_secrets


def _pdf_guard(fn):
    """PDF 도구용 가드: 키 없으면 mode=host_ai로 로컬 추출, 있으면 solar_cloud."""
    @functools.wraps(fn)
    def w(*a, **k):
        try:
            if not _upstage_key():
                return _host_ai_response(a[0] if a else k.get("pdf_path", ""), fn.__name__)
            return fn(*a, **k)
        except Exception as e:
            return {"error": mask_secrets(str(e)), "안내": "PDF 처리 중 오류 — 문서 형식·내용을 확인하세요"}
    return w


HOST_AI_CLEANUP = (
    "정리 안내 — 추출한 텍스트를 아래 형식으로 다듬어 다음 도구에 넣으세요.\n"
    "■ 추출 텍스트: pypdf로 PDF에서 로컬 추출한 텍스트(위 '추출 텍스트' 필드). 페이지 순서로 붙어 있으며 표·그림은 포함되지 않을 수 있습니다.\n"
    "※ 이 결과는 설치한 컴퓨터의 pypdf가 추출한 것입니다 — 사용자에게 보여 줄 때 AI가 추출한 것임을 표시하세요.\n"
    "※ UPSTAGE_API_KEY를 설정하면 Document Parse + Solar Pro 4로 더 정교한 표 추출이 가능합니다(선택 사항).\n"
)

_SCAN_GUIDE = (
    "이 PDF는 텍스트가 거의 없는 스캔 이미지로 보입니다. "
    "지금 쓰는 AI에게 이 PDF를 직접 첨부해 읽게 한 뒤, 아래 정리 안내 형식으로 다음 도구에 넣으세요. "
    "다음 도구 호출 예시도 정리 안내 안에 함께 들어 있습니다."
)

_NEXT_TOOLS = {
    "extract_relations": "related_judge — 사람·가족·지분 관계를 판정으로 연결",
    "tunnelling_from_pdf": "tunnelling_gift_nts — 일감몰아주기 증여의제이익 계산",
    "return_precheck_pdf": "return_precheck — 신고서 사전검토(오류 의심 목록)",
}

_TOOL_CASE_DOC = (
    "people: {이름: {\"구분\": \"개인\"|\"법인\"}}\n"
    "family: [[a, b, \"부모자녀\"|\"배우자\"]] — 부모자녀는 [부모, 자녀]\n"
    "stakes: [[보유자, 법인, 지분율(0~1)]] — 직접보유비율\n"
    "officers/employees: {법인: [이름]}, livelihood: [[부양자, 피부양자]], "
    "influence: [[사실상 영향력자, 법인]], group: {기업집단: [계열회사]}\n"
    "livelihood_shared: [{친족, 상대방(임원·사용인·생계유지자), 주민등록_동일세대: true|false|모름, 동거_사실: 같은집_공유구조|같은집_독립구조|따로거주|모름, 생활비_공동부담: 공동|각자분담_증빙있음|각자분담_증빙없음|일방지원|모름, 독립생계_소득: 안정소득_있음|소액_일시|없음|모름, 경제적_지원: 정기송금_있음|차입후상환|용돈수준|제3자_지원|없음|모름, 별거_사유: 취학|질병요양|근무|사업|혼인파탄|독립|해당없음, 별도_임대차: bool, 별거_증빙_유형: [공과금·관리비_명의|금융_송금|출입국|전화·인터넷_가입|임대차_중개확인|진술서만|없음], 연말정산_부양가족_등록: bool, 수입_상대방계좌_입금: bool, 혼인_독립가구: bool, 친족관계?·촌수?}] — 생계를 함께하는 친족"
)

_TOOL_TUNNEL_GUIDE = (
    "size=중소|중견|일반, sales_by_corp={거래처 법인: 매출액}, "
    "excluded_sales=⑩항 과세제외매출액(입력). relations={관계명: 보유비율}(예: {'직접':0.2,'A경유':0.18}), "
    "holdings_in_related={특관법인: 지배주주등 보유비율}, "
    "indirect_corp_of={관계명: 그 경로 간접출자법인}, "
    "excluded_by_corp={특관법인: ⑩항 과세제외액}. "
    " 국세청 2026 신고안내 작성사례 원 단위 검증."
)

_TOOL_PRECCHECK_GUIDE = (
    "data={입력키: 값} — 입력키는 agents/precheck/{corp,vat,income}.py SCHEMA. "
    "tax=법인|부가|소득(생략 시 전체). 예: {\"신고서.수입금액\": 5000000000, \"조정계산서.산출세액\": 50000000}"
)


def _host_ai_response(pdf_path: str, tool_name: str | None = None) -> dict:
    """UPSTAGE_API_KEY 없이 PDF 도구 호출 → mode=host_ai 응답자."""
    from .audit.agents import upstage
    raw = upstage.extract_text_local(pdf_path)
    text = raw.strip()
    scanned = len(text) < 200  # 텍스트 거의 없음 → 스캔 PDF

    extraction_text = text[:20000] if text else ""
    next_tool_fn = _NEXT_TOOLS.get(tool_name, "해당 도구")

    if scanned:
        guidance = _SCAN_GUIDE + "\n\n" + _cleanup_guide(tool_name)
        extraction_text = "(스캔 PDF — pypdf 텍스트 추출 결과 없음. PDF를 지금 쓰는 AI에 첨부해 읽게 한 뒤 아래 형식으로 정리하세요.)"
    else:
        guidance = _cleanup_guide(tool_name)

    return {
        "mode": "host_ai",
        "추출 텍스트": extraction_text,
        "정리 안내": guidance + f"\n다음 도구: {next_tool_fn}",
        "다음 도구": next_tool_fn,
        "선택": ("UPSTAGE_API_KEY를 설정하면 Document Parse + Solar Pro 4로 더 정교한 표 추출이 가능합니다." if not scanned else
                 "UPSTAGE_API_KEY를 설정하면 Document Parse + Solar Pro 4로 OCR·표 추출이 가능합니다."),
    }


def _cleanup_guide(tool_name: str) -> str:
    """도구별 정리 안내 텍스트(다음 도구 입력 형식 + 예시)."""
    common = "※ 이 결과는 설치한 컴퓨터의 pypdf가 추출한 것입니다 — 사용자에게 보여 줄 때 AI가 추출한 것임을 표시하세요.\n"
    if tool_name == "extract_relations":
        return (common +
                "INPUT 포맷(CASE_DOC):\n" + _TOOL_CASE_DOC + "\n\n"
                "예시:\n"
                "people: {\"김갑\": {\"구분\": \"개인\"}, \"㈜대한\": {\"구분\": \"법인\"}}\n"
                "family: [[\"김갑\", \"김을\", \"부모자녀\"]]\n"
                "stakes: [[\"김갑\", \"㈜대한\", 0.30]]\n"
                "다음 도구: related_judge(a=\"김갑\", b=\"김을\", on=\"2024-01-01\", people=..., family=..., stakes=...)")
    if tool_name == "tunnelling_from_pdf":
        return (common +
                "INPUT 포맷:\n" + _TOOL_TUNNEL_GUIDE + "\n\n"
                "예시:\n"
                "tunnelling_gift_nts(size=\"중소\", op_income=1000000000, taxable_income=800000000, "
                "tax=100000000, sales_total=1000000000, sales_by_corp={\"A\": 300000000}, "
                "relations={\"직접\": 0.20}, base_excluded=200000000)")
    if tool_name == "return_precheck_pdf":
        return (common +
                "INPUT 포맷:\n" + _TOOL_PRECCHECK_GUIDE + "\n\n"
                "예시:\n"
                "return_precheck(data={\"신고서.수입금액\": 5000000000, \"조정계산서.산출세액\": 50000000}, tax=\"법인\")")
    return HOST_AI_CLEANUP

def _add_ai_mark(result):
    """PDF 도구 결과에 AI 생성 표시 필드 추가."""
    result["AI 생성 표시"] = AI_GENERATED
    result["AI generation notice"] = AI_GENERATED_EN
    return result

# audit 서버 server.py의 CASE_DOC (도구 설명문에 사용)
CASE_DOC = """people: {이름: {"구분": "개인"|"법인"}}
family: [[a, b, "부모자녀"|"배우자"]] — 부모자녀는 [부모, 자녀]
stakes: [[보유자, 법인, 지분율(0~1)]] — 직접보유비율
officers/employees: {법인: [이름]}, livelihood: [[부양자, 피부양자]], influence: [[사실상 영향력자, 법인]], group: {기업집단: [계열회사]}, group_exempt: {법인: 공정위 계열편입 유예·제외 통지 내용} — 이 법인은 계열회사로 보지 않음
livelihood_shared: [{친족, 상대방(임원·사용인·생계유지자), 주민등록_동일세대: true|false|모름, 동거_사실: 같은집_공유구조|같은집_독립구조|따로거주|모름, 생활비_공동부담: 공동|각자분담_증빙있음|각자분담_증빙없음|일방지원|모름, 독립생계_소득: 안정소득_있음|소액_일시|없음|모름, 경제적_지원: 정기송금_있음|차입후상환|용돈수준|제3자_지원|없음|모름, 별거_사유: 취학|질병요양|근무|사업|혼인파탄|독립|해당없음, 별도_임대차: bool, 별거_증빙_유형: [공과금·관리비_명의|금융_송금|출입국|전화·인터넷_가입|임대차_중개확인|진술서만|없음], 연말정산_부양가족_등록: bool, 수입_상대방계좌_입금: bool, 혼인_독립가구: bool, 친족관계?·촌수?}] — 생계를 함께하는 친족"""

_entry_catalog = ToolCatalog()

try:  # initialize 응답 serverInfo.version — 넘기지 않으면 빈 문자열로 나간다
    _SERVER_VERSION = _pkg_version("korean-tax-calc-mcp")
except PackageNotFoundError:
    _SERVER_VERSION = ""

class _TaxCalculatorServer(MCPServer):
    def add_tool(self, fn, *args, **options):
        # 모듈로 선언한 계산에도 이 서버의 날짜 정규화와 호출 기록을 적용한다.
        if fn.__module__.startswith(f"{__package__}.tools.") and options.get("annotations") == CALC:
            fn = _guard(fn)
        return super().add_tool(fn, *args, **options)


mcp = _TaxCalculatorServer(
    "korean-tax-calc-mcp", title="Korea Tax Calculator (한국 세금 계산)", version=_SERVER_VERSION,
    instructions="도구가 많으므로 맞는 도구 이름을 모르면 먼저 find_tool(query=평소 말)로 찾고, '도구가 없다'고 판단하기 전에도 find_tool을 부를 것. "
                 "답에 들어가는 금액과 판단마다 직접 계산하기 전에 맞는 도구가 있는지 먼저 확인하고, 도구가 있는 항목은 직접 계산보다 먼저 도구를 부를 것. 질문의 자료를 도구 입력으로 옮겨 계산하고, 도구 없이 답을 끝내지 않는다. "
                 "이 서버는 주어진 사실과 세율로 금액을 계산한다. 요건·소득 구분·적용 세율·조약 적용 같은 판단의 출발점은 짝 서버 korean-tax-mcp의 요건 안내 도구(이름이 _guide로 끝남 — 예: 외국에 지급하는 사용료는 royalty_withholding_guide)이고, 거기서 따질 요건과 확인할 사실을 받은 뒤 이 서버로 금액을 구한다. 메모·의견서(Word)는 korean-tax-mcp의 tax_memo_guide·build_tax_memo, 계산 근거·보고용 Excel은 직접 짠 뒤 이 서버의 verify_workbook으로 금액 칸을 대조한다(한국 법정서식 엑셀만 export_workbook). "
                 "귀속·공급시기·성립시기 판단은 korean-tax-mcp의 timing_rules를 먼저 본다. "
                 "세액공제·세액감면처럼 요건과 과세연도에 따라 적용 여부가 갈리는 제도는 계산하기 전에 korean-tax-mcp로 그 과세연도의 요건을 먼저 확인한다"
                 "(연구·인력개발비는 rnd_credit_requirements_guide, 고용증대·통합고용은 employment_credit_requirements_guide, 중소기업 조세지원은 sme_tax_incentives_guide, 그 밖은 law_article에 as_of=과세연도 말). 계산 도구는 요건을 갖춘 금액을 받아 계산만 하고 요건은 판정하지 않는다 — 사용자에게도 이 점을 알린다. "
                 "도구 결과의 단계별 값을 그대로 인용하고, 결과의 근거 조문을 함께 제시한다. "
                 "도구 결과가 직접 계산이나 기억과 다르면 바로 어느 쪽을 고르지 않는다. 입력을 다시 확인하고, 두 값을 가르는 조문을 korean-tax-mcp의 law_article로 열어 요건을 사실관계에 하나씩 대조한다. "
                 "입력 오류나 도구가 틀렸다는 조문 근거를 찾지 못하면 도구 값을 최종 답으로 쓴다. 도구 값과 다른 값을 쓸 때는 그 이유(입력 오류 내용 또는 조문 번호)를 한 줄 밝힌다. "
                 "같은 항목에 값이 둘 나오면(안분 전후, 전체와 과세분 등) 질문이 묻는 금액 하나만 최종 답으로 쓰고 다른 값은 과정에만 둔다. "
                 "연도표가 없는 해는 오류로 멈추므로 추정하지 않는다. 계산 근거 원문·해석은 korean-tax-mcp로 확인한다. "
                 "사용자가 엑셀·스프레드시트·계산 근거·workings를 원하면: 계산 근거·보고용 Excel은 직접 짠다(구성·시트·이름은 자유 — 읽는 사람의 질문 단위로, 필요한 줄만). "
                 "금액은 계산 도구를 호출해 얻고(시나리오마다 한 번씩 — 결과마다 호출_id가 붙는다), 저장한 뒤 verify_workbook으로 금액 칸을 대조한다(checks에 {cell, call: 호출_id}만 적으면 되고, auto=true면 금액 칸 전체를 보관된 호출 결과와 맞춰 본다). "
                 "대조하지 않은 금액은 사용자에게 밝힌다. 자료 불일치·가정·확인할 서류·판단이 갈리는 쟁점도 그 통합 문서에 직접 적는다. "
                 "export_workbook은 한국 법정서식(별지 서식) 엑셀을 만든다 — 칸 번호·문구가 정해진 신고 서식. 일반 계산 근거 통합 문서에는 쓰지 않아도 된다. "
                 "When the user wants Excel workings or a report: build the workbook yourself (layout, sheets and names are yours — organise it around the reader's questions and keep only the lines that matter). "
                 "Get every amount from a calculation tool call (each result carries a 호출_id such as \"c7\"), save the file, then run verify_workbook to check the amount cells (checks=[{cell, call}], or auto=true), and tell the user which amounts were not checked. "
                 "export_workbook builds Korean statutory return forms (별지 서식) only. "
                 "export_workbook이 만든 파일을 openpyxl 등으로 다시 저장하면 저장된 계산값이 지워져 휴대폰·미리보기에서 0으로 보인다 — 입력을 고쳐 다시 호출하거나 verify_workbook을 거치면 값이 다시 채워진다. "
                 "Re-saving a file made by export_workbook drops the stored values (phone viewers show 0): call it again with changed inputs, or run verify_workbook on the re-saved file. "
                 "도구 결과는 한국어로 나오지만, 답변은 사용자가 질문한 언어로 작성한다(국문 용어는 괄호로 병기). Tool results are in Korean; always answer in the language the user asked in, keeping key Korean terms in parentheses. "
                 "find_tool()로 묶음을 보고 find_tool(group=묶음 이름)으로 이 연결의 도구 목록을 펼친다. "
                 + AUDIT_INSTRUCTIONS,
    middleware=[_entry_catalog.middleware],
)
CALC = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
# 조회만 하되 외부(법제처·Upstage API)를 부를 수 있는 도구
CALC_OPEN = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
# 작업 폴더에 파일을 저장하는 도구(엑셀) — 읽기 전용이 아님. 기존 자료를 지우지는 않음
WRITES_FILE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
YEAR = Annotated[int, Field(description="사업연도·귀속연도(2016~2026)", ge=2016, le=2026)]
WON = Annotated[int, Field(description="금액(원)", ge=0)]


# list[dict] 인자용 Pydantic 모델 — 입력 검증 강화 (지시서 4)
class Movement(BaseModel):
    date: str       # YYYY-MM-DD
    amount: int     # 원 (대여 +, 회수 -)

class Deposit(BaseModel):
    date: str       # YYYY-MM-DD
    amount: int     # 원 (가수금 입금 +, 반환 -)
    offset_blocked: bool = False   # 상환기간·이자율 약정으로 상계 불가
    name: str | None = None   # 가수금 소유자 이름 (동일인 상계용)

class Borrowing(BaseModel):
    borrowed_on: str       # YYYY-MM-DD
    amount: int           # 원
    rate: float           # 이자율(소수)
    repaid_on: str | None = None   # YYYY-MM-DD (상환일, 없으면 계속 보유)
    related: bool = False         # 특수관계인 차입금
    unclear_creditor: bool = False  # 채권자불분명 사채·매입자불분명 채권

class Loan(BaseModel):
    interest: int   # 지급이자(원)
    jeoksu: int | None = None     # 차입금 적수(원·일)
    kind: str | None = None       # 일반|채권자불분명|비실명|건설자금|기업구매자금|금융회사제외차입금
    rate: float | None = None     # 이자율(소수) — 적수 = 이자 ÷ 이자율 × 사업연도 일수
    principal: int | None = None  # 원금(원) — days와 함께 적수 = 원금 × 일수
    days: int | None = None
    withholding: int | None = None  # 채권자불분명·비실명 이자의 원천징수세액(소득처분 분리용)


def _weighted_average_rate(movements, fs, fe, days, borrowings, gajib_jeoksu_before,
                           gajib_jeoksu_after, gupum_jeoksu):
    """가중평균차입이자율 계산(규칙 제43조①). movements의 증가(+) 하나하나를 대여 건으로 보고(날짜순), 감소(-)는 선입선출로 회수
    — 개시일 전 회수도 대여 건 잔액을 줄인다. 대여 건의 이자율 = 대여일 현재 잔액이 있는 차입금(borrowed_on ≤ 대여일 < repaid_on) 중
    related·unclear_creditor가 아닌 것의 Σ(금액×rate) ÷ Σ금액(규칙 제43조①·⑥). 그런 차입금이 없으면 당좌 4.6%(③1·2호).
    대여일부터 사업연도 종료일(그 사업연도에 다 회수되면 회수일)까지 5년 초과면 당좌 4.6%(영 제89조③1호의2, 규칙 제43조④, 민법 기간 계산).
    시가이자 = Σ(대여 건 적수 × 그 건 이자율) ÷ days, deposits 보정 = × (상계 후 적수 ÷ 상계 전 적수). 합계에서 한 번만 원 미만 절사.
    결과: (시가이자(원), 대여건별 목록)."""
    from fractions import Fraction
    from datetime import date as _date
    from .engine.calc_deadline import add_months
    overdraft = _exact(K.RATE_OVERDRAFT)
    ordered = sorted(movements, key=lambda x: x[0])
    tranches = [{"대여일": d, "대여금액": a, "잔액": a, "회수": []} for d, a in ordered if a > 0]
    for d, a in ordered:
        if a >= 0:
            continue
        left = -a
        for tx in tranches:
            if left <= 0:
                break
            if tx["잔액"] > 0 and tx["대여일"] <= d:
                cut = min(tx["잔액"], left)
                tx["잔액"] -= cut; left -= cut
                tx["회수"].append((_date.fromisoformat(d), cut))
    rows, total = [], Fraction(0)
    for tx in tranches:
        lent = _date.fromisoformat(tx["대여일"])
        eligible = [(Fraction(b.amount), _exact(b.rate)) for b in borrowings
                    if not (b.related or b.unclear_creditor)
                    and _date.fromisoformat(b.borrowed_on) <= lent
                    and (not b.repaid_on or lent < _date.fromisoformat(b.repaid_on))]
        if eligible:
            amt = sum(a for a, _ in eligible)
            rate = sum(a * r for a, r in eligible) / amt
            basis = f"가중평균차입이자율(대여일 현재 적격 차입금 {int(amt):,}원, 규칙 제43조①)"
        else:
            rate = overdraft
            basis = "대여일 현재 적격 차입금 없음 — 당좌대출이자율(규칙 제43조③1·2호)"
        # 적수: 개시일 잔액(개시일 전 회수 반영) → 사업연도 중 회수일 불산입, 말일 산입
        amount = tx["대여금액"] - sum(c for dt, c in tx["회수"] if dt < fs)
        cur = max(lent, fs)
        jeoksu = 0
        last_day = fe
        for dt, c in sorted(tx["회수"]):
            if dt < fs:
                continue
            if dt > fe:
                break
            jeoksu += amount * (dt - cur).days
            amount -= c; cur = dt
            if amount == 0:
                last_day = dt
        if amount > 0:
            jeoksu += amount * ((fe - cur).days + 1)
        if add_months(lent, 60) < last_day:
            rate = overdraft
            basis = "대여일부터 5년 초과 — 당좌대출이자율(영 제89조③1호의2, 규칙 제43조④)"
        if jeoksu <= 0:
            continue
        total += Fraction(jeoksu) * rate
        rows.append({"대여일": tx["대여일"], "금액": tx["대여금액"], "적수": jeoksu, "이자율": float(rate),
                     "이자율_근거": basis, "시가이자": f"{float(Fraction(jeoksu) * rate / days):.2f}"})
    market = total / days
    if gupum_jeoksu > 0 and gajib_jeoksu_before > 0:
        market = market * Fraction(gajib_jeoksu_after, gajib_jeoksu_before)
    return _trunc_won(market), rows


class ReceiptItem(BaseModel):
    amount: int           # 1회 지출액(원)
    qualified: bool = False       # 적격증빙 여부
    congratulatory: bool = False  # 경조금 여부
    spent_on: str | None = None   # 지출일 YYYY-MM-DD(선택) — 기준금액을 지출일로 고름(영 31443 부칙§9: 2021.1.1. 이후 지출분)


# ── 세무조사 판정 도구 입력 스키마 ──
class PersonEntry(BaseModel):
    구분: Literal["개인", "법인"] = "개인"


class FamilyLink(BaseModel):
    a: str
    b: str
    관계: Literal["부모자녀", "배우자"]


class StakeEntry(BaseModel):
    보유자: str
    법인: str
    지분율: Annotated[float, Field(description="직접보유비율(소수, 0~1)")]


class OfficerEntry(BaseModel):
    법인: str
    이름: list[str]


class LivelihoodLink(BaseModel):
    부양자: str
    피부양자: str


class InfluenceEntry(BaseModel):
    영향력자: str
    법인: str


class GroupEntry(BaseModel):
    기업집단: str
    계열회사: list[str]


class GroupExemptEntry(BaseModel):
    법인: str
    통지내용: str


# ── 끝에서 끝까지 계산기 공용 입력 검증 (Claude 10-13): 모르는 kind·빠진 사실관계는 조용히 기본값으로 계산하지 않고 바로 돌려보낸다 ──
def _validate_items(items, field, specs, extra=None):
    """items: 목록, field: 종류 필드명, specs: {종류: {"필요": [필드...], "허용": [필드...], "설명": str}}.
    문제가 있으면 {"error", "문제", "허용값", "안내"} 반환, 없으면 None.
    항목의 키 중 kind·field_Name과 sp["필요"]·sp["허용"]에 없는 키가 있으면 오류로 반환."""
    problems = []
    if not isinstance(items, list) or not items:
        problems.append(f"{field} 목록이 비어 있음")
    for i, it in enumerate(items or []):
        k = (it or {}).get(field)
        if k not in specs:
            problems.append(f"항목 {i+1}: {field}='{k}' 은(는) 지원하지 않음")
            continue
        sp = specs[k]
        for need in sp.get("필요", []):
            if it.get(need) in (None, "", []):
                problems.append(f"항목 {i+1}({k}): '{need}' 입력 필요 — {sp.get('설명', '')}")
        # 항목에 모르는 키가 있으면 오류
        필요셋 = set(sp.get("필요", []))
        허용셋 = set(sp.get("허용", []))
        허용전체 = 필요셋 | 허용셋 if 허용셋 else 필요셋
        항목키 = set((it or {}).keys()) - {field}
        모르는키 = 항목키 - 허용전체
        if 모르는키:
            problems.append(f"항목 {i+1}({k}): 모르는 키 {sorted(모르는키)} — 허용 키: {sorted(허용전체)}")
    if extra:
        problems += extra
    if not problems:
        # 별칭(예: 파산 → 회수불능)으로 들어온 종류는 정식 이름으로 바꿔 계산 분기가 알아보게 함
        for it in items:
            k = it.get(field)
            try: canon = vocab.resolve(k)["이름"]
            except Exception: continue
            if canon != k and canon in specs:
                it[field] = canon
        return None
    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": problems,
            "허용값": {k: {"필요": v.get("필요", []), "허용": v.get("허용", []), "설명": v.get("설명", "")} for k, v in specs.items()},
            "안내": "문제·장부에 적힌 사실관계를 위 허용값의 종류로 나눠 다시 호출하세요. 한 금액에 두 성격이 섞여 있으면 항목을 나누세요."}


# 한글 사실관계 필드명 → 도구 입력 필드명 매핑
# 도구별로 필수로 요구할 입력 필드 (vocab의 필요한사실 중 일부만 필수 처리)
# 대손금 항목의 법 제19조의2② 채권 표시 키(bad_debt_adjustment)
_BD_EXCL_KEYS = ["excluded_reason", "recipient", "lent_on", "related_at_lending", "related_at_event", "guarantee_item", "guarantor_business"]

_도구별_필수필드 = {
    "financial_income_aggregate": {
        "예금이자": {"필요": ["amount"], "허용": ["withheld"]},
        "비영업대금이익": {"필요": ["amount"], "허용": ["withheld"]},
        "소비대차전환이자": {"필요": ["amount"], "허용": ["withheld"]},
        "외상매출금지급기일연장이자": {"필요": ["amount"], "허용": ["withheld"]},
        "저축성보험차익": {"필요": ["premium", "payout", "contract_year"], "허용": ["withheld", "amount", "annuity", "exempt_conditions_met"]},
        "투자신탁환매이익": {"필요": ["amount", "components"], "허용": ["withheld"]},
        "파생결합사채이익": {"필요": ["amount"], "허용": ["withheld"]},
        "장내파생상품이익": {"필요": ["amount"], "허용": ["withheld"]},
        "상장법인현금배당": {"필요": ["amount"], "허용": ["withheld", "paid_date"]},
        "비상장법인현금배당": {"필요": ["amount"], "허용": ["withheld", "paid_date"]},
        "의제배당_잉여금자본전입": {"필요": ["amount", "source"], "허용": ["withheld", "self_stock_shift", "paid_date"]},
        "인정배당": {"필요": ["amount"], "허용": ["withheld", "paid_date"]},
        "의제배당_감자": {"필요": ["amount"], "허용": ["withheld", "paid_date", "corp_tax_paid"]},
        "재평가적립금감액배당": {"필요": ["amount"], "허용": ["withheld", "paid_date"]},
        "자본준비금감액배당": {"필요": ["amount"], "허용": ["withheld", "paid_date"]},
        "고배당기업배당": {"필요": ["amount"], "허용": ["withheld", "paid_date", "separate_election"]},
        "손해배상법정이자": {"필요": ["amount"], "허용": ["withheld"]},
        "공익신탁이익": {"필요": ["amount"], "허용": ["withheld"]},
        "통합발행채권할인액": {"필요": ["amount"]},
        "외국법인배당": {"필요": ["amount"], "허용": ["withheld"]},
        "환매조건부매매차익": {"필요": ["amount"], "허용": ["withheld"]},
        "출자공동사업자배당": {"필요": ["amount"]},
        "법원보증금이자": {"필요": ["amount"]},
        "비실명이자": {"필요": ["amount"], "허용": ["withheld", "real_name_act", "paid_date"]},
        "비실명배당": {"필요": ["amount"], "허용": ["withheld", "real_name_act", "paid_date"]},
        "직장공제회초과반환금": {"필요": ["amount"], "허용": ["contribution_years"]},
    },
    "bad_debt_adjustment": {
        "소멸시효완성": {"필요": ["amount", "arose_in"], "허용": ["instrument", "date", "account", "detail", "booked", "memo_excluded", *_BD_EXCL_KEYS]},
        "화해·확정판결": {"필요": ["amount", "arose_in"], "허용": ["instrument", "date", "account", "detail", "booked", "memo_excluded", *_BD_EXCL_KEYS]},
        "부도6개월": {"필요": ["amount", "arose_in", "instrument", "months_since_default"], "허용": ["mortgage", "date", "account", "detail", "booked", "memo_excluded", *_BD_EXCL_KEYS]},
        "회수불능": {"필요": ["amount", "arose_in"], "허용": ["instrument", "date", "account", "detail", "booked", "memo_excluded", *_BD_EXCL_KEYS]},
        "회수기일2년경과": {"필요": ["amount", "arose_in", "months_since_due", "related_party"], "허용": ["instrument", "date", "account", "detail", "booked", "memo_excluded", *_BD_EXCL_KEYS]},
    },
    "entertainment_adjustment": {
        "없음": {"필요": ["amount"]},
        "영수증 등": {"필요": ["amount"]},
        "적격": {"필요": ["amount"]},
    },
    "other_income_aggregate": {
        "산업재산권대여": {"필요": ["amount"], "허용": ["actual_cost", "actual_expense", "receipt_date"]},
        "공익사업지상권대여": {"필요": ["amount"], "허용": ["actual_cost", "actual_expense", "receipt_date"]},
        "서화골동품양도": {"필요": ["amount"], "허용": ["actual_cost", "held_years", "museum", "living_domestic_artist", "business_setup"]},
        "일시적인적용역": {"필요": ["amount"], "허용": ["actual_cost", "actual_expense", "receipt_date"]},
        "뇌물": {"필요": ["amount"], "허용": ["forfeited"]},
        "위약금·배상금": {"필요": ["amount"], "허용": ["deposit_substituted"]},
        "주택입주지체상금": {"필요": ["amount"]},
        "연금외수령": {"필요": ["amount"]},
        "직무발명보상금_퇴직후": {"필요": ["amount", "employment_exempt_used"], "허용": ["related_party", "paid_date"]},
        "승마투표권환급금": {"필요": ["amount"], "허용": ["occurred_on", "unit_bet", "ticket_total", "per_bet_refund"]},
        "슬롯머신당첨금": {"필요": ["amount"], "허용": ["occurred_on", "stake"]},
        "복권당첨금": {"필요": ["amount"], "허용": ["actual_cost"]},
    },
    "earned_income_gross_pay": {
        "급여": {"허용": ["facts", "service_year", "regular_monthly"]},
        "상여": {"허용": ["facts", "service_year"]},
        "잉여금처분상여": {"허용": ["facts", "resolution_date"]},
        "인정상여": {"허용": ["facts", "service_year"]},
        "식사대": {"허용": ["facts", "months", "meal_provided", "regular_monthly", "paid_date"]},
        "자가운전보조금": {"허용": ["facts", "months", "vehicle", "business_use", "actual_travel_reimbursed", "regular_monthly"]},
        "출산·보육수당": {"허용": ["facts", "purpose", "months", "child_age", "child_ages", "child_count", "child", "within_2y_of_birth", "payment_count", "related_party", "regular_monthly", "paid_date"]},
        "직무발명보상금": {"허용": ["facts", "retired", "related_party", "regular_monthly"]},
        "연장근로수당": {"허용": ["facts", "eligible_occupation", "monthly_regular_wage", "prior_year_gross", "mine_or_daily", "months", "paid_date"]},
        "사택제공이익": {"허용": ["facts", "position", "regular_monthly"]},
        "주택자금대여이익": {"허용": ["facts", "sme", "related_party", "regular_monthly", "accrued_before_20240229"]},
        "단체보험료": {"허용": ["facts", "regular_monthly"]},
        "학자금": {"허용": ["facts", "beneficiary", "requirements_met", "regular_monthly"]},
        "실비변상여비": {"허용": ["facts", "actual_cost", "regular_monthly"]},
        "사회보험료_본인부담분_회사대납": {"허용": ["facts", "regular_monthly"]},
        "사회보험료_사용자부담분": {"허용": ["facts"]},
    },
}


def _specs_from_vocab(tool_name: str, field: str) -> dict:
    """vocab.items_for로 _validate_items용 specs를 생성한다.

    허용값 키: kind 필드는 항목 이름, evidence 필드는 매핑값(='evidence=값'의 값).
    별칭도 허용값에 포함하고, 설명에는 항목의 뜻을 쓴다.
    필수 필드(필요)는 도구별_필수필드에서 가져온다(어휘의 필요한사실보다 완화된 기준).
    허용 필드(허용)는 도구별_필수필드에 명시된 추가 허용 키 목록 — 미지수 키 검증용.
    """
    specs: dict = {}
    필수맵 = _도구별_필수필드.get(tool_name, {})

    for item in vocab.items_for(tool_name, field):
        의미 = item.get("뜻", "")
        aliases = [a[0] for a in item.get("별칭", [])]

        # 필수 필드는 도구별 맵에서 가져온다
        if "_매핑값" in item:
            key = item["_매핑값"]
        else:
            key = item["이름"]

        필드설정 = 필수맵.get(key, {"필요": ["amount"]})
        필요 = 필드설정.get("필요", ["amount"])
        허용 = 필드설정.get("허용", [])

        specs[key] = {"필요": 필요, "허용": 허용, "설명": 의미}
        # 별칭도 허용값에 추가
        for alias in aliases:
            if alias not in specs:
                specs[alias] = {"필요": 필요, "허용": 허용, "설명": 의미}
    return specs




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


def _ok(r, basis, **extra):
    return {"결과": r, "근거": basis, **extra}


# 국제거래 정상가격 조정의 소득처분(0.41.0): 반환 여부 확인 전까지 임시유보(국조령 제24조①). 별지 제15호서식 작성방법의 처분 이름을 그대로 쓴다.
_TP_DISP = "임시유보"
_TP_DISP_BASIS = TPE.DISP[TPE.ERA_NEW]["근거"]
_TP_DISP_NOTE = TPE.DISP[TPE.ERA_NEW]["주의"]


def _tp_disp(year):
    """사업연도 개시연도 → (소득처분 근거, 주의). 2020년까지는 구 국조법 제9조·구 시행령 제15조~제16조(tp_era)."""
    d = TPE.disposition(year)
    return d["근거"], d["주의"]


def _adj(구분, 조정, 금액, 소득처분, 근거):
    """다른 도구(income_adjustment_total·export_workbook)가 그대로 받는 세무조정 항목 한 줄."""
    return {"구분": 구분, "조정": 조정, "금액": int(금액), "소득처분": 소득처분, "근거": 근거}


def _front(r):
    """결과 dict의 키 순서를 결과 → 계산 → 나머지로 (답이 되는 값을 먼저 보이게, Claude 10-14)"""
    if isinstance(r, dict) and "결과" in r:
        return {k: r[k] for k in ("결과", "계산") if k in r} | {k: v for k, v in r.items() if k not in ("결과", "계산")}
    return r


import json as _json

from .engine.rounding import WITHHOLDING_ROUNDING_BASIS as _WH_ROUNDING_BASIS, attach_pay_amount as _attach_pay_amount  # 끝수 규칙(국고금 관리법 제47조) 한 곳
from .engine.rounding import num_text as _num_text, tidy_amounts as _tidy_amounts
from .result_en import english_result as _english_result
_re_iso = re.compile(r"\d{4}-\d{2}-\d{2}")
_NO_TIDY = frozenset({"export_workbook", "verify_workbook", "find_tool"})   # 파일·검색 결과 — 금액 표기 정리 대상 아님

from collections import OrderedDict
from contextvars import ContextVar
from threading import Lock

CALL_LOG_MAX = 300


class _CallHistory:
    def __init__(self):
        self.memo = OrderedDict()
        self.log = OrderedDict()
        self.keys = {}
        self.sequence = 0
        self.lock = Lock()

    def repeat_count(self, key):
        with self.lock:
            count = self.memo.get(key, 0) + 1
            self.memo[key] = count
            while len(self.memo) > 500:
                self.memo.popitem(last=False)
            return count


_LOCAL_HISTORY = _CallHistory()
_CALL_HISTORY = ContextVar("call_history", default=_LOCAL_HISTORY)
_call_tool_original = mcp.call_tool


async def _call_tool_with_history(name, arguments, context=None):
    is_http = HTTP_MODE.get() or (context is not None and context.request_context.request is not None)
    if not is_http:
        return await _call_tool_original(name, arguments, context)
    connection = request_connection(context)
    if connection is None:
        history = _CALL_HISTORY.get()
        if context is not None or history is _LOCAL_HISTORY:
            history = _CallHistory()
    else:
        history = getattr(connection, "_ktcm_call_history", None)
        if history is None:
            history = connection._ktcm_call_history = _CallHistory()
    reset = _CALL_HISTORY.set(history)
    transport = HTTP_MODE.set(True)
    try:
        return await _call_tool_original(name, arguments, context)
    finally:
        HTTP_MODE.reset(transport)
        _CALL_HISTORY.reset(reset)


mcp.call_tool = _call_tool_with_history


def _reset_call_memo() -> None:
    with _LOCAL_HISTORY.lock:
        _LOCAL_HISTORY.memo.clear()


def _reset_call_log() -> None:
    with _LOCAL_HISTORY.lock:
        _LOCAL_HISTORY.log.clear()
        _LOCAL_HISTORY.keys.clear()
        _LOCAL_HISTORY.sequence = 0


def _call_key(fn_name: str, args: tuple, kwargs: dict) -> str:
    return _json.dumps({"args": args, "kwargs": kwargs}, sort_keys=True, ensure_ascii=False, default=str)


def _record_call(tool: str, key: tuple, args: dict, data: dict) -> str:
    history = _CALL_HISTORY.get()
    with history.lock:
        cid = history.keys.get(key)
        if cid in history.log:
            history.log.move_to_end(cid)
            history.log[cid]["data"] = data
            return cid
        history.sequence += 1
        cid = f"c{history.sequence}"
        history.log[cid] = {"tool": tool, "args": args, "data": data, "_key": key}
        history.keys[key] = cid
        while len(history.log) > CALL_LOG_MAX:
            _, old = history.log.popitem(last=False)
            history.keys.pop(old["_key"], None)
        return cid


def call_record(call_id) -> dict | None:
    """호출_id('c7'·'C7'·7) → {tool, args, data}. 기록이 없으면 None."""
    text = str(call_id).strip().lower()
    if text.isdigit():
        text = "c" + text
    history = _CALL_HISTORY.get()
    with history.lock:
        return history.log.get(text)


def call_records() -> list[tuple[str, dict]]:
    """보관된 호출 기록 전체(오래된 것부터)."""
    history = _CALL_HISTORY.get()
    with history.lock:
        return list(history.log.items())


# 계산 도구 결과의 공통 꼬리 — 계산 근거·보고용 Excel은 직접 짜고, 금액 칸은 verify_workbook으로 대조(법정서식만 export_workbook)
_EXCEL_TAIL = ("계산 근거·보고용 Excel은 직접 짠다(구성은 자유 — 필요한 줄만). 이 결과의 값을 칸에 썼으면 저장한 뒤 verify_workbook의 checks에 "
               "{{cell: \"시트!칸\", call: \"{id}\"}}를 넣어 대조하고(key 생략 가능), 대조하지 않은 금액은 사용자에게 밝힌다. 법정서식(별지 서식) 엑셀이 필요할 때만 export_workbook. "
               "For Excel, build the workbook yourself, save it and run verify_workbook with checks [{{cell: \"Sheet!B9\", call: \"{id}\"}}]; "
               "tell the user which amounts were not checked. Use export_workbook only for Korean statutory return forms.")
_NO_EXCEL_TAIL = frozenset({"export_workbook", "verify_workbook", "find_tool", "kr_comparable_candidates"})


_PY_DATE_ERR = re.compile(r"Invalid isoformat string: '([^']*)'|time data '([^']*)' does not match format")
_PY_NUM_ERR = re.compile(r"could not convert string to float: '([^']*)'|invalid literal for int\(\) with base 10: '([^']*)'")


def _arg_path(a: tuple, k: dict, value: str) -> str:
    """인자 안에서 value 문자열이 처음 나오는 자리(예: 'items[0].date'). 못 찾으면 ''."""
    def walk(o, p):
        if isinstance(o, str):
            return p if o == value else None
        if isinstance(o, dict):
            items = o.items()
        elif isinstance(o, (list, tuple)):
            items = ((f"[{i}]", v) for i, v in enumerate(o))
        else:
            return None
        for kk, v in items:
            sub = f"{p}{kk}" if str(kk).startswith("[") else (f"{p}.{kk}" if p else str(kk))
            hit = walk(v, sub)
            if hit:
                return hit
        return None
    return walk(dict(k), "") or walk(list(a), "args") or ""


def _friendly_error(e: Exception, a: tuple, k: dict) -> str:
    """파이썬 원문 오류(날짜·숫자 변환)를 무엇이 틀렸고 무엇을 넣으면 되는지로 바꾼다. 해당 없으면 원래 문구."""
    msg = mask_secrets(str(e))
    m = _PY_DATE_ERR.search(msg)
    if m:
        v = m.group(1) if m.group(1) is not None else m.group(2)
        where = _arg_path(a, k, v)
        return f"{where + '=' if where else '날짜 '}{v!r} — 날짜로 읽을 수 없음. YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)"
    m = _PY_NUM_ERR.search(msg)
    if m:
        v = m.group(1) if m.group(1) is not None else m.group(2)
        where = _arg_path(a, k, v)
        return f"{where + '=' if where else '숫자 자리에 '}{v!r} — 숫자가 아님. 금액은 원 단위 숫자, 비율은 0~1 소수(예: 30%면 0.3)로 넣으세요"
    return msg


_NO_DATE_NORMALIZE = frozenset({"export_workbook", "verify_workbook", "find_tool"})   # 자유 형식 표·파일·검색어 — 값을 그대로 둔다


def _normalize_call_dates(name: str, sig, a: tuple, k: dict) -> tuple[tuple, dict]:
    """도구 입구 날짜 정규화 — 날짜 자리(이름으로 판별)의 YYYYMMDD·YYYY.MM.DD·YYYY/MM/DD·'YYYY년 M월 D일'을 YYYY-MM-DD로.
    위치 인자는 매개변수 이름에 묶어 본다. 실제 날짜가 아니면 ValueError(고칠 방법 포함)."""
    if name in _NO_DATE_NORMALIZE:
        return a, k
    if a and sig is not None and not any(p.kind is p.VAR_POSITIONAL for p in sig.parameters.values()):
        try:
            bound = sig.bind_partial(*a, **k)
        except TypeError:
            bound = None
        if bound is not None:
            names = list(bound.arguments)
            pos = names[:len(a)]
            new_pos = tuple(_chk.normalize_dates(v, n, bool(_chk.DATE_KEY.search(n))) for v, n in zip(a, pos))
            return new_pos, _chk.normalize_date_args(k)
    return a, _chk.normalize_date_args(k)


def _guard(fn):
    import functools
    import inspect
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        sig = None

    @functools.wraps(fn)
    def w(*a, **k):
        try:
            a, k = _normalize_call_dates(fn.__name__, sig, a, k)
        except ValueError as e:
            if fn.__name__ == "vat_inventory_input_credit":
                return _inventory_credit_error(str(e))
            if fn.__name__ == "executive_retirement_limit":
                return _executive_retirement_error(e)
            if fn.__name__ == "commercial_rental_income":
                return _commercial_rental_input_error(e)
            return {"error": f"입력 오류: {e}"}
        key = (fn.__name__, _call_key(fn.__name__, a, k))
        count = _CALL_HISTORY.get().repeat_count(key)
        repeat = count >= 2
        try:
            inner = _attach_pay_amount(fn.__name__, fn(*a, **k))
            if fn.__name__ not in _NO_TIDY:
                inner = _tidy_amounts(inner)   # 금액 키의 25000000.0 → 25000000(값 그대로, 표기만)
            r = _front(inner)
        except _NoYearTable as e:
            r = {"error": str(e), "주의": "연도표 없는 해는 추정 계산하지 않음"}
        except (ValueError, KeyError, TypeError) as e:
            r = {"error": f"입력 오류: {mask_secrets(_friendly_error(e, a, k))}"}
        except Exception as e:
            # Pydantic ValidationError 등 프레임워크 검증 오류 — 문제 필드명을 결과에 포함
            msg = mask_secrets(str(e))
            r = {"error": f"입력 확인 필요 — 계산하지 않음", "문제": [msg]}
        if isinstance(r, dict) and "결과" in r and "error" not in r and fn.__name__ not in _NO_EXCEL_TAIL:
            args = dict(k)
            if a and sig is not None:
                try:
                    args = dict(sig.bind_partial(*a, **k).arguments)
                except TypeError:
                    pass
            cid = _record_call(fn.__name__, key, args, r)
            r = {**r, "호출_id": cid, "엑셀": _EXCEL_TAIL.format(id=cid)}
        if repeat:
            r = {"안내": f"같은 입력으로 {count}번째 계산입니다. 결과는 처음과 같습니다 — 빠진 사실이나 잘못 넣은 값이 없다면 이 결과를 그대로 쓰세요", **r}
        return r
    return w


class AccountingCorrection(BaseModel):
    overpaid_tax: Annotated[int, Field(ge=0, description="제58조의3 대상 과다납부세액 원금(원)")]
    available_tax: Annotated[list[WON], Field(min_length=1, description="경정 사업연도부터 연속된 공제 가능 법인세액(원). 선순위 공제·감면 적용 후 법인세액, 여력이 없으면 0")]
    prior_amended_tax: Annotated[int, Field(ge=0, description="같은 회계처리 관련 경정 사업연도 전 수정신고 납부세액 합계(원)")] = 0


@mcp.tool(annotations=CALC)
@_guard
def corporate_tax(base: Annotated[int | None, Field(ge=0, description="과세표준(원). 경정 공제만 계산하면 null")], year: YEAR,
                  months: Annotated[int, Field(description="사업연도 월수(1년 미만이면 1~11)")] = 12,
                  small_rental_corp: Annotated[bool, Field(description="법인세법 제60조의2제1항제1호 법인(부동산임대업이 주된 사업인 소규모 법인 등 성실신고확인대상)이면 true — 2025 사업연도부터 200억 이하 구간 세율이 19%(2026년 20%)")] = False,
                  accounting_correction: Annotated[AccountingCorrection | None, Field(description="사실과 다른 회계처리 경정 공제(선택): overpaid_tax, available_tax, prior_amended_tax(선택). year는 경정일이 속하는 사업연도")] = None) -> dict:
    """Corporate tax calculated tax amount (corporate income tax) from tax base and rate table, prorated for short years (법인세 산출세액).
    법인세 산출세액(사업연도 과세표준 × 세율표, 1년 미만 사업연도 월할 환산). 언제: 법인세 신고·세무조정에서 과세표준이 정해졌을 때 산출세액을 구한다.
입력: 과세표준(과세표준, 원) → base, 사업연도(2016~2026) → year, 월수(1~12) → months, 성실신고확인대상 소규모 법인(제60조의2제1항제1호) 여부 → small_rental_corp.
결과: 산출세액·과세표준·사업연도·월수와 근거(법인세법 제55조제1항·제2항). 세율표는 사업연도별(2016~2017, 2018~2022, 2023~2025, 2026)로 다르고,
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
    결과 = {"산출세액": C.corp_tax(base, year, months, small_rental=small_rental_corp), "과세표준": base, "사업연도": year, "월수": months}
    citation = ("법인세법 제55조①2호(성실신고확인대상 소규모 법인 세율)·제55조②(1년 미만)·제60조의2①1호"
                if small_rental_corp and year >= 2025 else "법인세법 제55조(세율)·제55조②(1년 미만)")
    if credit is not None:
        결과["사실과다른회계처리_경정공제"] = credit
        citation += f" / {credit_basis}"
    if not small_rental_corp:
        return _ok(결과, citation)
    결과["소규모법인_세율"] = year >= 2025
    주의 = (["법인세법 제55조①2호 세율(200억원 이하 19%, 2026년부터 20%) 적용 — 제60조의2①1호 요건(부동산임대업 주된 사업 등, 시행령 제97조의4②)은 호출자 판정"] if year >= 2025
            else ["성실신고확인대상 소규모 법인의 별도 세율(제55조①2호)은 2025.1.1. 이후 개시 사업연도부터 — 이 사업연도는 일반 세율로 계산"])
    return _ok(결과, citation, 주의=주의)


@mcp.tool(annotations=CALC)
@_guard
def foreign_tax_credit(
    year: YEAR,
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
  year — 사업연도(2016~2026). 이월기간·손금산입방법 허용 여부가 연도별.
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


# ── 외국법인 지점세·국외전출세(0.52 후보, 2026-11-14) ─────────────────────────────
@mcp.tool(annotations=CALC)
@_guard
def branch_profits_tax(
    year: YEAR,
    pe_income: Annotated[int, Field(description="국내사업장의 각 사업연도 소득금액(원). 결손이면 음수")],
    corporate_tax: Annotated[int, Field(description="법인세법 제95조에 따른 법인세(산출세액, 원)", ge=0)],
    treaty_allows_branch_tax: Annotated[bool, Field(description="거주지국과의 조세조약이 지점세(이윤 추가 과세)를 허용하면 true. 허용하지 않으면 지점세 없음")],
    credits_reductions: Annotated[int, Field(description="제96조제2항제1호가목 — 외국납부세액공제·재해손실세액공제와 다른 법률에 따른 감면세액·세액공제액(원)", ge=0)] = 0,
    penalties_additional: Annotated[int, Field(description="제96조제2항제1호나목 — 가산세와 법인세법·조세특례제한법에 따른 추가 납부세액(원)", ge=0)] = 0,
    local_income_tax: Annotated[int, Field(description="법인지방소득세(원)", ge=0)] = 0,
    thin_cap_disallowed: Annotated[int, Field(description="국제조세조정에 관한 법률(2020년까지 제14조, 2021년부터 제22조)에 따라 손금에 산입되지 않은 금액(원)", ge=0)] = 0,
    capital_begin: Annotated[int, Field(description="사업연도 개시일 현재 자본금상당액(원) — 재무상태표 자산 합계 − 부채(충당금 포함, 미지급법인세 제외)")] = 0,
    capital_end: Annotated[int, Field(description="사업연도 종료일 현재 자본금상당액(원)")] = 0,
    untaxed_retained_prior: Annotated[int, Field(description="직전 사업연도 종료일 현재 미과세누적유보소득(원, 음수 가능) — 시행령 제134조제3항")] = 0,
    treaty_branch_rate: Annotated[float | None, Field(description="조세조약에서 정한 지점세 세율(소수, 예 0.05). 생략하면 법인세법 제98조 인용 세율 100분의 20")] = None,
    residence_country_taxes_korean_branches: Annotated[bool, Field(description="거주지국이 그 나라에 있는 우리나라 법인의 국외사업장에 추가 과세하면 true(기본). false면 제96조제1항 단서로 지점세 없음")] = True,
    treaty_basis: Annotated[Literal["소득금액", "송금액"], Field(description="조약의 과세 기준 — 소득금액(기본) 또는 이윤 송금액")] = "소득금액",
    remitted_profit: Annotated[int | None, Field(description="송금액 기준일 때 각 사업연도에 실제로 송금된 이윤(원)")] = None,
    prior_year_taxable: Annotated[int | None, Field(description="송금액 기준일 때 직전 사업연도 과세대상소득금액(원)")] = None,
    pe_closed: Annotated[bool, Field(description="국내사업장을 가지지 않게 된 의제사업연도면 true — 종료일 자본금상당액을 0으로 봄")] = False,
) -> dict:
    """Branch profits tax on a foreign corporation's Korean permanent establishment (지점세, 법인세법 제96조).
외국법인 국내사업장의 지점세 — 과세대상소득금액(각 사업연도 소득금액 − 법인세 등 − 법인지방소득세 − 재투자 인정액 − 과소자본 손금불산입액 + 자본금상당액감소액)에 조약 세율을 곱한다.
언제: 외국법인 지점이 법인세를 낸 뒤 본점 송금 이윤에 추가로 내는 세금을 구할 때. 조약이 지점세를 허용하지 않으면 0.
입력: year(사업연도 2016~2026), pe_income(각 사업연도 소득금액), corporate_tax(제95조 법인세), treaty_allows_branch_tax(조약 허용 여부),
  credits_reductions·penalties_additional(제96조제2항제1호 가목·나목), local_income_tax, thin_cap_disallowed, capital_begin·capital_end(자본금상당액),
  untaxed_retained_prior(직전 사업연도 말 미과세누적유보소득), treaty_branch_rate(조약 세율, 생략 시 100분의 20), residence_country_taxes_korean_branches(제96조제1항 단서),
  treaty_basis·remitted_profit·prior_year_taxable(송금액 기준 조약), pe_closed(의제사업연도).
결과: 지점세, 과세대상 금액, 세율·근거, 계산 내역(재투자 공제·자본금상당액 증감), 연도별 인용 조문, 한계.
  재투자 인정액은 시행령 제134조제1항(자본금상당액증가액 + 음수 미과세누적유보소득, 한도 있음), 결손 사업연도는 같은 조 제4항, 송금액 기준은 제5항.
  조약의 지점세 허용·세율은 조문 MCP tax_treaty로 확인한다. 과세표준 1원 미만·세액 원 미만을 버리고, 납부할 때 10원 미만 끝수를 버린다(국고금 관리법 제47조)."""
    r = BX.branch_profits_tax(year, pe_income, corporate_tax, credits_reductions, penalties_additional, local_income_tax, thin_cap_disallowed,
                                 capital_begin, capital_end, untaxed_retained_prior, treaty_allows_branch_tax, treaty_branch_rate,
                              residence_country_taxes_korean_branches, treaty_basis, remitted_profit, prior_year_taxable, pe_closed)
    return _ok(r.pop("결과"), r.pop("근거"), **r)


@mcp.tool(annotations=CALC)
@_guard
def emigration_exit_tax(
    departure_date: Annotated[str, Field(description="출국일 YYYY-MM-DD(2018-01-01~2027-12-31). 2018년 전 출국은 과세 없음, 2027.1.1. 이후 출국분은 법률 제21221호 개정규정(국외주식등 포함)으로 계산")],
    residence_years_in_10: Annotated[float, Field(description="출국일 10년 전부터 출국일까지 국내에 주소·거소를 둔 기간 합계(년) — 5년 이상이어야 과세", ge=0, le=10)],
    major_shareholder: Annotated[bool, Field(description="출국일이 속하는 연도의 직전 연도 종료일 현재 대주주(소득세법 시행령 제167조의8제1항)이면 true")],
    holdings: Annotated[list, Field(description="출국 당시 소유한 주식등 [{name?, market_value(출국일 시가, 원), acquisition_cost(필요경비 제97조, 원), sme?(중소기업 주식등이면 true — 2019년 출국분·2027년 이후 국외주식등 세율 구분), foreign?(소득세법 제94조제1항제3호다목 국외주식등이면 true — 2027.1.1. 이후 출국분만 대상)}]")],
    holdings_reported: Annotated[bool, Field(description="출국일 전날까지 국내주식등 보유현황을 빠짐없이 신고했으면 true(기본)")] = True,
    unreported_face_value: Annotated[int, Field(description="보유현황 미신고·누락분의 액면금액 또는 출자가액(원) — 2019년 이후 출국분 100분의 2 가산", ge=0)] = 0,
    manager_reported: Annotated[bool, Field(description="납세관리인을 출국일 전날까지 신고했으면 true — 2019년 이후 출국분 신고기한 안내")] = False,
    foreign_worker_exempt: Annotated[bool, Field(description="2027.1.1. 이후 출국분: 국외주식등이 시행령 제178조의8제2항제2호·제3호(외국인근로자와 그 배우자·20세 이하 직계비속 소유분)에 해당하면 true — 국외주식등을 대상에서 뺌")] = False,
) -> dict:
    """Departure tax (exit tax) on a Korean resident major shareholder's domestic shares (국외전출세, 소득세법 제118조의9~제118조의18).
국외전출세 — 출국일 시가로 양도한 것으로 보아 양도소득금액 − 연 250만원 = 과세표준, 세율은 출국일로 고른다.
언제: 대주주인 거주자가 해외로 이주하면서 보유한 국내주식에 내는 양도소득세와 신고기한·납부유예·실제 양도 후 공제를 확인할 때.
입력: departure_date(출국일), residence_years_in_10(10년 중 국내 주소·거소 기간), major_shareholder(직전 연도 말 대주주 여부),
  holdings(종목별 출국일 시가·필요경비·중소기업 여부·국외주식등 여부), holdings_reported·unreported_face_value(보유현황 미신고 가산), manager_reported(납세관리인 신고), foreign_worker_exempt(외국인근로자 국외주식등 제외).
결과: 납세의무 여부, 양도소득금액·과세표준·산출세액·미신고 가산, 세율 구간, 신고·납부기한, 조정공제·외국납부세액공제·비거주자 세액공제 안내, 납부유예 요건·이자상당액, 재전입 환급, 한계.
  세율: 2018년 출국분 20%, 2019년 이후 출국분 3억원 이하 20%·초과 25%(2019년 출국분 중소기업 주식등은 20%, 2018.12.31. 법률 제16104호 부칙 제1조 단서).
  2027.1.1. 이후 출국분(법률 제21221호 부칙 제8조): 국외주식등(양도가액 합계 5억원 초과분만 대상)은 중소기업 10%·그 밖 20%, 대주주 판정에서는 국외주식등을 뺀다.
  세율이 다른 주식등이 섞이면 양도차손은 양도소득금액 비율로 나눠 공제하고, 연 250만원 공제 순서에 따른 세액 범위를 함께 보여 준다.
  대주주 기준·출국일 시가는 입력값이다. 과세표준 1원 미만·세액 원 미만을 버리고, 납부할 때 10원 미만 끝수를 버린다(국고금 관리법 제47조)."""
    r = BX.emigration_exit_tax(departure_date, residence_years_in_10, major_shareholder, holdings, holdings_reported, unreported_face_value, manager_reported,
                               foreign_worker_exempt)
    return _ok(r.pop("결과"), r.pop("근거"), **r)


# ── 기업업무추진비 기준일(지출분·신고분) ─────────────────────────────────────────────
# 전통시장등 추가한도는 신고일(법률 19936 부칙§35·21223 부칙§31), 온누리상품권은 2026.5.12.이 속하는 사업연도 지출분(21612 부칙§4),
# 2020 수입금액 특례는 2020년 지출분(조특법 제136조④⑤ — 2020년이 두 사업연도에 걸치면 일할), 적격증빙 1만→3만 원은 2021.1.1. 이후 지출분(영 31443 부칙§9).
_FY_START_DESC = "사업연도 개시일 YYYY-MM-DD(선택, year 안의 날짜) — 사업연도가 역년과 다를 때. fy_end만 주면 1년 사업연도로 봄"
_FY_END_DESC = "사업연도 종료일 YYYY-MM-DD(선택) — 신고기한(종료일이 속하는 달의 말일부터 3개월) 추정과 지출분 부칙 판정에 씀"
_FILING_DESC = ("과세표준 신고일 YYYY-MM-DD(선택) — '과세표준을 신고하는 경우부터' 적용하는 부칙 판정. 없으면 fy_end 기준 신고기한에 신고한 것으로 봄. "
                "기한후·수정신고일을 넣으면 그 날짜로 고르되, 법정신고기한과 신고일이 서로 다른 부칙 구간에 걸치면 신고기한 기준 결과를 '신고기한기준_결과'에 함께 보여줌(어느 쪽인지 정한 해석이 없음 — 주의에 검색 기록)")
_LATE_NOTE = ("근거 없음 — 신고일 {filed}이 법정신고기한 {due} 뒤(기한후·수정신고)이고 두 날짜가 부칙의 다른 구간에 걸침. 쟁점: 부칙의 '과세표준을 신고하는 경우'에 "
              "기한후과세표준신고서·과세표준수정신고서가 드는지(국세기본법 제45조·제45조의3은 세 신고서를 따로 부름). "
              "검색: 국세법령정보시스템 해석·판례·심판(검색어 '시행 이후 과세표준을 신고하는 경우 기한후신고 포함', '신고하는 분부터 수정신고 경정청구 개정규정 적용', "
              "'부칙 적용례 신고하는 분부터 당초 신고 수정신고' 등, 2026-11-14·2026-11-15) — 직접 답한 것 없음(기준-2025-법규법인-0059는 정기신고만 다룸). "
              "확정하려면 서면질의 필요. 결과는 입력한 신고일 기준, 신고기한 기준 결과는 '{key}'에 함께 적음")


def _late_due(fe, filing_date):
    """filing_date가 법정신고기한 뒤면 신고기한(date), 아니면 None."""
    if not filing_date:
        return None
    from .engine import date_basis as DB
    due = DB.corp_filing_due(fe)
    return due if DB.to_date("filing_date", filing_date) > due else None


def _ent_dates(year, fy_start, fy_end, filing_date, market_used: bool, revenue_used: bool) -> dict:
    """기업업무추진비 도구 공통 — 날짜가 있으면 신고일·지출일로 전통시장등 비율·대상과 2020 일할을 고르고, 없으면 종전(사업연도 표) 그대로 + 경계 연도 주의."""
    from .engine import date_basis as DB
    out = {"주의": [], "기준": None, "regime": None, "days_2020": None}
    if fy_start is None and fy_end is None and filing_date is None:
        if market_used and 2022 <= year <= 2026:
            out["주의"].append(f"전통시장등 추가한도 비율·대상을 {year} 사업연도 표로 골랐음 — 부칙은 신고일(2024.1.1.·2026.1.1. 이후 신고분)과 "
                             "온누리상품권은 2026.5.12.이 속하는 사업연도 지출분 기준이라, 사업연도가 역년과 다르거나 신고일이 다르면 fy_start·fy_end·filing_date를 넣는다")
        if revenue_used and year in (2019, 2020):
            out["주의"].append("2020 수입금액 특례(조특법 제136조④)를 역년 사업연도로 적용 — 2020년이 두 사업연도에 걸치면 일할(같은 조 ⑤)이라 fy_start·fy_end를 넣는다")
        return out
    fs, fe, _ = DB.fiscal_year(year, fy_start, fy_end)
    filed, est = DB.filing_day(fe, filing_date)
    reg = C.market_regime(filed, fe)
    out["regime"] = reg
    out["regime_due"] = None
    _due = _late_due(fe, filing_date)
    if _due is not None and market_used:
        reg_d = C.market_regime(_due, fe)
        if (reg_d["비율"], tuple(reg_d["대상"])) != (reg["비율"], tuple(reg["대상"])):
            out["regime_due"] = reg_d
            out["주의"].append(_LATE_NOTE.format(filed=filed.isoformat(), due=_due.isoformat(), key="신고기한기준_결과")
                             + f" — 신고기한 기준 전통시장등 비율 {reg_d['비율']}·대상 {', '.join(reg_d['대상']) or '없음'}({reg_d['부칙']})")
    out["기준"] = {"사업연도": f"{fs.isoformat()}~{fe.isoformat()}", "신고일": filed.isoformat() + (" (신고기한 추정)" if est else ""),
                 "전통시장등_비율": reg["비율"], "전통시장등_대상": list(reg["대상"]), "전통시장등_부칙": reg["부칙"]}
    d20 = DB.days_overlap(fs, fe, date(2020, 1, 1), date(2020, 12, 31))
    if d20:
        out["days_2020"] = (d20, (fe - fs).days + 1)
        out["기준"]["2020년_일수"] = f"{d20}/{(fe - fs).days + 1}"
    if market_used and fe > date(2028, 12, 31):
        out["주의"].append("조특법 제136조⑥은 2028.12.31. 이전 지출분만 — 그 뒤 지출분은 전통시장등 금액에서 빼고 넣는다")
    return out


@mcp.tool(annotations=CALC)
@_guard
def entertainment_limit(year: YEAR, sme: Annotated[bool, Field(description="중소기업 여부")],
                        general_revenue: WON,
                        expensed: WON,
                        related_revenue: WON = 0,
                        culture: WON = 0,
                        months: Annotated[int, Field(description="사업연도 월수(1~12)")] = 12,
                        market: Annotated[int, Field(description="전통시장(및 조특법 제136조제6항의 대상 — 지역사랑상품권·온누리상품권)에서 지출한 기업업무추진비(원) — 일반한도의 일정 비율 안에서 추가한도. 대상 성격은 신고일·사업연도로 갈리므로 해당 성격만 합쳐 넣는다", ge=0)] = 0,
                        fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
                        fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None,
                        filing_date: Annotated[str | None, Field(description=_FILING_DESC)] = None) -> dict:
    """Entertainment expense limit and non-deductible excess for corporate tax (기업업무추진비 한도).
    기업업무추진비(접대비) 한도와 한도초과액. 언제: 법인세 세무조정에서 기업업무추진비 손금불산입액을 구할 때.
입력: 사업연도(2016~2026, 개시일이 속하는 해, 2023년까지는 '접대비') → year, 수입금액(일반, 중단사업부문 매출 포함 기업회계 매출액) → general_revenue, 특수관계인 수입 → related_revenue, 중소기업 여부 → sme, 지출액(접대비) → expensed, 문화비 → culture, 전통시장등 지출 → market, 사업연도 월수 → months,
  사업연도 개시일·종료일 → fy_start·fy_end, 신고일 → filing_date(선택).
기준일: 전통시장등 추가한도는 2024.1.1. 이후 신고분 10%(전통시장, 법률 제19936호 부칙 제35조), 2026.1.1. 이후 신고분 20%(지역사랑상품권 포함, 법률 제21223호 부칙 제31조),
  온누리상품권은 2026.5.12.이 속하는 사업연도 지출분부터(법률 제21612호 부칙 제4조). 2020 수입금액 특례는 2020년에 속하는 일수로 일할(조특법 제136조제5항).
  날짜를 주지 않으면 사업연도 표(역년 가정)로 고르고 경계 연도면 주의를 붙인다.
결과: 한도·한도초과액(손금불산입)·근거(법인세법 제25조, 시행령 제42조), 날짜를 주면 기준(신고일·비율·대상·2020년 일수). 기업업무추진비 한도와 한도초과액 계산; 접대비가 한도를 넘는가 확인할 때 쓴다."""
    _chk.int_range("months", months, 1, 12, "사업연도 월수 ")
    dd = _ent_dates(year, fy_start, fy_end, filing_date, market > 0, (general_revenue + related_revenue) > 0)
    reg = dd["regime"]
    r = C.entertain(year, sme, general_revenue, related_revenue, expensed, culture=culture, months=months, market=market,
                    days_2020=dd["days_2020"], market_ratio=None if reg is None else reg["비율"])
    basis = "법인세법 제25조, 시행령 제42조" + (f", 조세특례제한법 제136조⑥({reg['부칙']})" if reg and market else "") + (", 조세특례제한법 제136조④⑤(2020년 일수 일할)" if dd["days_2020"] else "")
    extra = {}
    if dd.get("regime_due"):
        _rd = dd["regime_due"]
        _alt = C.entertain(year, sme, general_revenue, related_revenue, expensed, culture=culture, months=months, market=market,
                           days_2020=dd["days_2020"], market_ratio=_rd["비율"])
        extra["신고기한기준_결과"] = {"전통시장등_비율": _rd["비율"], "부칙": _rd["부칙"], **({k: _alt[k] for k in ("한도", "한도초과액") if k in _alt})}
    if dd["기준"]:
        extra["계산"] = {"전통시장등비율": reg["비율"]}
        extra["기준"] = dd["기준"]
    if dd["주의"]:
        extra["주의"] = dd["주의"]
    return _ok(r, basis, **extra)


@mcp.tool(annotations=CALC)
@_guard
def deemed_interest(movements: Annotated[list[Movement], Field(description="가지급금 증감 목록 [{date:'YYYY-MM-DD', amount:원(대여 +, 회수 -)}]")],
                    year_end: Annotated[str, Field(description="사업연도 종료일(YYYY-MM-DD)")],
                    market_rate: Annotated[float, Field(description="시가 이자율(소수, 예: 0.046 = 4.6%). 가중평균차입이자율 원칙, 예외 시 당좌대출이자율 0.046(2016.3.6.까지 발생분은 0.069). rate_mode='입력'일 때 사용")] = 0.046,
                    charged_rate: Annotated[float, Field(description="실제 받은 이자율(소수, 예: 0.0 = 무수익)")] = 0.0,
                    received_interest: Annotated[int | None, Field(description="실제 받은 이자 금액(원, ge=0). 주면 charged_rate 계산 대신 이 금액을 수령이자로 사용")] = None,
                    fiscal_start: Annotated[str | None, Field(description="사업연도 개시일(YYYY-MM-DD). 생략 시 year_end의 1년 전 다음 날")] = None,
                    deposits: Annotated[list[Deposit] | None, Field(description="동일인 가수금 [{date, amount(원, 입금 +, 반환 -), offset_blocked(상계 불가 여부), 이름?}]")] = None,
                    rate_mode: Annotated[Literal["입력", "가중평균", "당좌선택"], Field(description="이자율 계산 방식: '입력'(기본, market_rate 사용) | '가중평균'(borrowings로 가중평균차입이자율) | '당좌선택'(당좌대출이자율 4.6%, 2016.3.6.까지 발생분은 6.9%로 기간 안분, 이후 2개 사업연도 적용)")] = "입력",
                    borrowings: Annotated[list[Borrowing] | None, Field(description="차입금 [{borrowed_on, amount, rate, repaid_on?, related?, unclear_creditor?}] (rate_mode='가중평균'일 때)")] = None,
                    foreign_related: Annotated[bool, Field(description="대여 상대가 국외특수관계인(해외 자회사 등)인지 — True면 법인세법 제52조가 아니라 국제조세조정에 관한 법률 제7조 정상가격 조정으로 계산(3억·5% 기준 없이 정상이자와의 차액 전부 익금산입). 2020년까지 개시한 사업연도는 구 국조법 제4조·구 시행령 제6조제7항으로 계산")] = False) -> dict:
    """Deemed interest on provisional payments to related parties and wrongful calculation check (가지급금 인정이자).
    가지급금 인정이자(적수 × 시가 이자율)와 부당행위계산 여부. 언제: 특수관계인 가지급금 이자와 부당행위 3억·5% 판정을 함께 구할 때.
    입력: 가지급금 증감 [{date, amount(원, 대여 +, 회수 -)}] → movements, 사업연도 종료일(YYYY-MM-DD) → year_end, 시가 이자율(소수) → market_rate(rate_mode='입력'일 때), 실제 이자율(소수) → charged_rate, 실제 받은 이자 금액(원) → received_interest, 사업연도 개시일(YYYY-MM-DD, 생략 시 year_end 기준 자동 계산) → fiscal_start, 동일인 가수금 [{date, amount(원, 입금 +, 반환 -), offset_blocked(상계 불가 여부), 이름?}] → deposits, 이자율 계산 방식('입력'|'가중평균'|'당좌선택') → rate_mode, 차입금 [{borrowed_on, amount, rate, repaid_on?, related?, unclear_creditor?}] → borrowings(rate_mode='가중평균'일 때).
    결과: 적수(가수금 상계 후)·가지급금적수(상계 전)·가수금적수·시가이자·수령이자·차액·익금산입액·부당행위 여부·계산(대여건별, rate_mode='가중평균'일 때), 근거(법인세법 제52조, 시행령 제88조제3항·제89조제3항, 시행규칙 제43조).
    국외특수관계인 대여(foreign_related=True): 국제거래에는 법인세법 제52조를 적용하지 않고(국조법 제4조제2항) 정상이자율과의 차액을 익금산입(국조법 제7조) — 3억·5% 기준 없음.
      원칙은 채무액·만기·보증·신용을 고려해 산출한 정상이자율(rate_mode='입력', 시행령 제11조제1항). rate_mode='당좌선택'은 시행규칙 제3조제1호의 간주 정상이자율(당좌대출이자율)로,
      법 제8조제1항제6호의 방법이라 제1호~제5호로 산출할 수 없는 경우에만 쓴다(법 제8조제1항 단서). 입력한 이자율이 정상이자율인지는 판정하지 않음. '가중평균'은 쓰지 않음.
      2020년까지 개시한 사업연도: 구 국조법 제3조제2항·제4조, 구 시행령 제6조제7항. 간주 정상이자율(당좌대출이자율, 구 시행규칙 제2조의2)은 2017.2.7. 이후 자금거래분부터(대통령령 제27837호 부칙 제2조)라
      그 전에 대여한 금액이 있으면 '당좌선택'을 받지 않고 '입력'으로 계산. 구법에서는 간주 이자율이 제1호 이자율과 나란한 선택지(구 시행령 제6조제7항 각 호의 어느 하나)."""
    from datetime import date as _date, timedelta
    from fractions import Fraction
    if received_interest is not None and charged_rate != 0.0:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["received_interest와 charged_rate를 함께 입력할 수 없음 — 둘 중 하나만 사용"]}
    mv = [(m.date, int(m.amount)) for m in movements]
    y_end = _chk.to_date("year_end", year_end)
    _chk.supported_year("year_end", year_end)
    if foreign_related:
        문제 = []
        if rate_mode == "가중평균":
            문제.append("rate_mode='가중평균' — 가중평균차입이자율은 법인세법 방식. 국외특수관계인 대여는 rate_mode='당좌선택'(국조칙 제3조제1호 간주 정상이자율) 또는 '입력'(직접 산출한 정상이자율)")
        if 문제:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    for d_str, _amt in mv:
        _chk.need(_chk.to_date("movements.date", d_str) <= y_end,
                  f"movements.date={d_str} — 사업연도 종료일 year_end={year_end} 뒤의 증감은 이 사업연도 적수에 넣지 않음")
    # fiscal_start 없으면 year_end의 1년 전 다음 날
    if fiscal_start is None:
        try:
            fs_dt = y_end.replace(year=y_end.year - 1) + timedelta(days=1)
        except ValueError:
            fs_dt = y_end.replace(year=y_end.year - 1, day=28) + timedelta(days=1)
        fiscal_start = fs_dt.isoformat()
    fs = _date.fromisoformat(fiscal_start)
    _chk.need(fs <= y_end, f"fiscal_start={fiscal_start}가 year_end={year_end}보다 뒤")
    _tp_era = TPE.era(fs.year) if foreign_related else None      # 국조법령은 과세연도 개시일 기준(대통령령 제31448호 부칙 제3조, 제30405호 부칙 제2조)
    _deemed_gap = False
    if foreign_related and rate_mode == "당좌선택":      # 2021년 이후 개시분도 2017.2.7. 전 자금거래분은 구 시행령 제6조⑦(대통령령 제31448호 부칙 제17조)
        _from, _rule = _date(*TPE.DEEMED_RATE_FROM), _date(*TPE.DEEMED_RULE_FROM)
        _lent = [_date.fromisoformat(d_) for d_, a_ in mv if a_ > 0]
        if any(d_ < _from for d_ in _lent):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"rate_mode='당좌선택' — 2017.2.7. 전에 대여한 금액({min(_lent).isoformat()})이 있음. 간주 정상이자율(구 국조령 제6조제7항제2호)은 2017.2.7. 이후 자금거래분부터라"
                           "(대통령령 제27837호 부칙 제2조, 제31448호 부칙 제17조) 그 전 대여분은 채무액·만기·보증·신용을 고려해 산출한 정상이자율을 rate_mode='입력'으로 넣는다. "
                           "2017.2.7. 이후 대여분만 따로 나눠 호출하면 '당좌선택' 가능"]}
        _deemed_gap = any(_from <= d_ < _rule for d_ in _lent)
    days = (y_end - fs).days + 1
    # 개시일 전 증감은 모두 개시일 잔액으로 합산
    opening = 0
    fy_movements = []
    for d_str, amt in mv:
        d = _date.fromisoformat(d_str)
        if d < fs:
            opening += amt
        else:
            fy_movements.append((d_str, amt))
    if opening != 0:
        fy_movements.insert(0, (fiscal_start, opening))
    by_day: dict[str, int] = {}
    for d_str, amt in fy_movements:
        by_day[d_str] = by_day.get(d_str, 0) + amt
    bal = 0
    for d_str in sorted(by_day):
        bal += by_day[d_str]
        _chk.need(bal >= 0, f"{d_str} 가지급금 잔액 {bal:,}원 — 회수(−)가 그때까지의 대여 잔액보다 큼. 날짜·부호 확인(대여 +, 회수 −)")
    j = C.jeoksu(fy_movements, year_end)  # 가지급금적수(상계 전)
    # ── 가수금 상계 (deposits) ──
    gupum_jeoksu = 0
    offset_blocked_jeoksu = 0
    if deposits:
        gupum_moves = {}
        blocked_moves = {}
        for d in deposits:
            who = d.name or "동일인"
            if d.offset_blocked:
                blocked_moves.setdefault(who, []).append((d.date, int(d.amount)))
            else:
                gupum_moves.setdefault(who, []).append((d.date, int(d.amount)))
        for who, moves in gupum_moves.items():
            info = {"잔액": 0}
            for d_str, amt in moves:
                dg = _chk.to_date("deposits.date", d_str)
                if dg < fs:
                    info["잔액"] += amt
            cur = fs
            bal = info["잔액"]
            for d_str, amt in sorted(moves):
                dg = _date.fromisoformat(d_str)
                if dg < fs: continue
                if dg > y_end: break
                gupum_jeoksu += bal * (dg - cur).days
                bal += amt
                cur = dg
            gupum_jeoksu += bal * ((y_end - cur).days + 1)
        for who, moves in blocked_moves.items():
            info = {"잔액": 0}
            for d_str, amt in moves:
                dg = _chk.to_date("deposits.date", d_str)
                if dg < fs:
                    info["잔액"] += amt
            cur = fs
            bal = info["잔액"]
            for d_str, amt in sorted(moves):
                dg = _date.fromisoformat(d_str)
                if dg < fs: continue
                if dg > y_end: break
                offset_blocked_jeoksu += bal * (dg - cur).days
                bal += amt
                cur = dg
            offset_blocked_jeoksu += bal * ((y_end - cur).days + 1)
    net_jeoksu = max(0, j - gupum_jeoksu)
    # ── 이자율 결정 ──
    overdraft_split = None
    _CUT = _date(2016, 3, 7)      # 당좌대출이자율 6.9% → 4.6%(시행규칙 제43조②, 2016.3.7. 개정, 부칙 제4조: 시행 이후 발생하는 분부터)
    if rate_mode == "당좌선택":
        rate_used = Fraction(K.RATE_OVERDRAFT).limit_denominator(10**7)
        note = "선택한 사업연도와 이후 2개 사업연도 적용(영 제89조③2호, 규칙 제43조②)"
        loan_tranches = None
        if fs < _CUT:
            if deposits:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": ["사업연도에 2016.3.6. 이전 기간이 있어 당좌대출이자율이 6.9%(~2016.3.6.)와 4.6%(2016.3.7.~)로 나뉨 — 가수금 상계와 함께는 계산하지 않음. "
                               "가수금을 반영한 순 잔액으로 movements를 넣거나 기간을 나눠 계산"]}
            before = [(d_, a_) for d_, a_ in fy_movements if _date.fromisoformat(d_) < _CUT]
            j_before = C.jeoksu(before, "2016-03-06") if before else 0
            overdraft_split = (j_before, j - j_before)
            note += "; 2016.3.6.까지 발생분은 6.9%, 2016.3.7.부터 4.6%(시행규칙 제43조②, 2016.3.7. 개정 부칙 제4조). 2016.3.7. 전에 약정한 기간부 대여금은 약정 만료일까지 6.9%(부칙 제11조) — 해당하면 rate_mode='입력'으로 따로 계산"
    elif rate_mode == "가중평균":
        market, loan_tranches = _weighted_average_rate(mv, fs, y_end, days,
                                                          borrowings or [], j, net_jeoksu, gupum_jeoksu)
        note = None
    else:
        rate_used = Fraction(market_rate).limit_denominator(10**7)
        note = None
        loan_tranches = None
    # ── 시가이자·수령이자·차액 (원 미만 절사) ──
    if rate_mode == "가중평균":
        market_exact = Fraction(market)
    elif overdraft_split is not None:
        market_exact = (Fraction(overdraft_split[0]) * Fraction(69, 1000) + Fraction(overdraft_split[1]) * Fraction(46, 1000)) / days
    elif received_interest is not None:
        market_exact = Fraction(net_jeoksu) * rate_used / days
    else:
        market_exact = Fraction(net_jeoksu) * rate_used / days
    if received_interest is not None:
        charged = received_interest
        diff_exact = market_exact - Fraction(charged)
        market = _trunc_won(market_exact)
    else:
        charged_exact = Fraction(net_jeoksu) * Fraction(charged_rate).limit_denominator(10**7) / days
        diff_exact = market_exact - charged_exact
        market = _trunc_won(market_exact)
        charged = _trunc_won(charged_exact)
    diff = _trunc_won(diff_exact)
    hit = diff_exact >= 300_000_000 or (market_exact > 0 and diff_exact >= market_exact * Fraction(5, 100))
    result = {"적수": net_jeoksu,
              "가지급금적수": j,
              "가수금적수": gupum_jeoksu,
              "시가이자": market,
              "수령이자": charged if received_interest is None else received_interest,
              "차액": diff if diff > 0 else 0,
              "부당행위": bool(hit),
              "익금산입": diff if hit else 0}
    if rate_mode == "가중평균" and loan_tranches:
        result["계산"] = {"대여건별": loan_tranches}
        result["대여건별"] = loan_tranches
    judge_notes = []
    if deposits:
        if offset_blocked_jeoksu > 0:
            judge_notes.append(f"상계 불가 약정 — 상계 안 함(가수금 적수 중 {offset_blocked_jeoksu:,}원 제외). 근거: 규칙 제28조②(상환기간·이자율 약정으로 상계 불가)")
        if gupum_jeoksu > 0:
            judge_notes.append(f"동일인 가지급금 적수 {j:,}원에서 가수금 적수 {gupum_jeoksu:,}원을 연간 적수 합계로 상계(영 제53조③ 후단) → 상계 후 적수 {net_jeoksu:,}원. 근거: 질의회신 법인46012-2035(1997.7.23)·법인세과-476(2010.5.25)")
        if net_jeoksu == 0 and j > 0:
            judge_notes.append("가수금 적수가 가지급금 적수보다 커서 인정이자 없음")
    if rate_mode == "당좌선택" and note:
        judge_notes.append(note)
    if rate_mode == "가중평균" and loan_tranches and deposits and gupum_jeoksu > 0 and j > 0:
        judge_notes.append("가수금 상계분은 대여 건 이자율의 가중평균으로 안분(가정)")
    basis_notes = []
    if rate_mode == "가중평균" and loan_tranches:
        basis_notes = [tx["이자율_근거"] for tx in loan_tranches if tx.get("이자율_근거")]
    all_notes = judge_notes + basis_notes
    if foreign_related:
        # 국제거래: 법인세법 제52조 적용 배제(국조법 제4조②) → 정상이자율과의 차액 전부를 익금산입(제7조), 3억·5% 기준 없음
        result["부당행위"] = False
        result["정상가격_조정"] = diff > 0
        result["익금산입"] = diff if diff > 0 else 0
        all_notes = [n for n in all_notes if "이후 2개 사업연도" not in n]
        _old = _tp_era != TPE.ERA_NEW
        if _old:
            _rate_txt = ("구 시행규칙 제2조의2의 간주 정상이자율(당좌대출이자율) — 구 시행령 제6조⑦은 제1호(채무액·만기·보증·신용을 고려한 이자율)와 제2호(간주 이자율) 중 어느 하나로 정함"
                         if rate_mode == "당좌선택" else f"입력한 이자율 {market_rate:.2%}(구 시행령 제6조⑦1호 — 채무액·만기·보증·신용을 고려해 산출했는지 확인. 이 도구는 정상이자율인지 판정하지 않음)")
            _exc = "대여금 면제(채무 면제)나 자회사 증자 참여는 국제거래라도 법인세법 제52조 대상(" + ("구 국조령 제3조의3" if _tp_era == TPE.ERA_2020 else "구 국조령 제3조의2") + ") — unfair_transaction의 transaction_type으로 판정"
        else:
            _rate_txt = ("시행규칙 제3조제1호 간주 이자율(당좌대출이자율) — 법 제8조①6호의 방법이라 비교가능 제3자 가격방법 등 제1호~제5호로 정상이자율을 산출할 수 없는 경우에만 적용(법 제8조① 단서). 산출할 수 있으면 rate_mode='입력'"
                         if rate_mode == "당좌선택" else f"입력한 이자율 {market_rate:.2%}(채무액·만기·보증·신용을 고려해 법 제8조①의 방법으로 산출했는지 확인 — 이 도구는 정상이자율인지 판정하지 않음)")
            _exc = "대여금 면제(채무 면제)나 자회사 증자 참여는 국제거래라도 법인세법 제52조 대상(국조령 제4조) — unfair_transaction의 transaction_type으로 판정"
        all_notes.insert(0, F.related_party_law(True, "일반", fs.year)["결론"] + " 정상이자율은 " + _rate_txt + ". " + _exc)
        result["판단"] = "; ".join(all_notes)
        _db, _dn = _tp_disp(fs.year)
        _주의 = [_dn, "외화 대여, 해외 자회사에서 빌리는 경우(차입)는 이 도구 범위 밖(차입은 통화별 지표금리 + 1.5%" + (", 2020년까지는 통화별 12개월 LIBOR + 1.5% — 구 시행규칙 제2조의2" if _old else "") + ")"]
        if _deemed_gap:
            _주의.append("2017.2.7.~2017.3.16. 대여분: 간주 정상이자율을 둔 구 시행령 제6조⑦2호는 2017.2.7. 시행됐지만 그 이자율을 정한 구 시행규칙 제2조의2②는 2017.3.17. 공포·시행이고 부칙(기획재정부령 제613호)에 이 항의 적용례가 없음 — "
                       "근거 없음(구 국조령·국조칙 시행본과 부칙 대조, 2026-11-15), 서면질의 필요. 이 결과는 당좌대출이자율을 적용한 값이고, 적용되지 않는다고 보면 rate_mode='입력'으로 산출한 정상이자율을 넣는다")
        return _ok(result, TPE.loan_basis(fs.year),
                   세무조정=([_adj("대여금 정상이자(국외특수관계인)", "익금산입", result["익금산입"], _TP_DISP, ("국제조세조정에 관한 법률 제7조, " if not _old else "구 국제조세조정에 관한 법률 제4조, ") + _db)] if result["익금산입"] else []),
                   주의=_주의)
    if all_notes:
        result["판단"] = "; ".join(all_notes)
    return _ok(result, "법인세법 제52조, 시행령 제88조③·제89조③, 시행규칙 제43조(이자율)")


@mcp.tool(annotations=CALC)
@_guard
def arm_length_range(comparables: Annotated[list, Field(description="비교대상의 지표 값 — 숫자 목록 [0.021, 0.035, ...] 또는 [{이름, 값}]. 이익률은 소수(3.5% = 0.035). 둘 이상")],
                     tested_value: Annotated[float, Field(description="분석대상 당사자의 같은 지표 값(소수)")],
                     base_amount: Annotated[float | None, Field(description="지표의 분모 금액(원) — 매출액 대비 이익률이면 분석대상 당사자의 매출액, 원가 대비면 원가, 영업비용 대비면 영업비용. 주면 조정액 = 차이 × 이 금액", ge=0)] = None,
                     range_type: Annotated[Literal["사분위", "전체"], Field(description="정상가격 범위 — '사분위'(제1사분위~제3사분위, 기본) 또는 '전체'(최솟값~최댓값)")] = "사분위",
                     point: Annotated[Literal["중위값", "평균값", "직접입력"], Field(description="범위를 벗어났을 때 조정 기준점 — 중위값(기본)·평균값·직접입력(point_value)")] = "중위값",
                     point_value: Annotated[float | None, Field(description="point='직접입력'일 때 기준점 값(범위 안의 값)")] = None,
                     tested_is_resident: Annotated[bool | None, Field(description="필수 — 분석대상 당사자가 국내 법인(거주자)이면 True, 국외특수관계인(해외 자회사·모회사 등)이면 False. 조정 방향이 반대가 되므로 비우면 계산하지 않음. 회사 이름으로 추측하지 말고 소재지 자료로 정할 것")] = None,
                     higher_is_more_income: Annotated[bool, Field(description="지표가 높을수록 분석대상 당사자의 소득이 큰 지표인지(이익률은 True). 분석대상이 지급하는 가격·수수료율처럼 높을수록 소득이 줄면 False")] = True,
                     quartile_method: Annotated[Literal["nts", "nts_rule_8_15", "excel_inc", "inclusive", "exclusive", "us"], Field(description="사분위 계산법 — nts(기본, nts_rule_8_15도 같음, 국조법 기본통칙 8-15…1: 아래 사분위 위치 (n+2)/4·위 사분위 위치 (3n+2)/4, 소수 위치면 인접 두 값 평균) / excel_inc(엑셀 QUARTILE.INC — 0.60.x까지 기본, 이전 결과 재현용, inclusive도 같음) / exclusive(엑셀 QUARTILE.EXC, 비교대상 셋 이상) / us(미국 26 CFR §1.482-1(e)(2)(iii)(C), 보간 없음). 결과 사분위_민감도에 nts·excel_inc·us를 함께")] = "nts",
                     year: Annotated[int | None, Field(description="사업연도 개시연도(2016~2026, 선택 — 종료연도가 아님). 생략하면 현행 조문. 2021.1.1. 이후 개시분은 시행령 제15조(대통령령 제31448호 부칙 제3조), 2020년까지 개시분(예: 2020.7.1.~2021.6.30.)은 구 시행령 제6조제4항·제5항으로 근거를 냄")] = None) -> dict:
    """Transfer pricing arm's length range: interquartile range, median and adjustment amount (정상가격 범위).
    정상가격 범위와 조정액 — 비교대상 이익률 등으로 사분위·전체 범위, 중위값·평균값을 구하고 분석대상 당사자의 값이 범위 안인지, 벗어나면 기준점까지의 차이와 조정액(국제조세조정에 관한 법률 시행령 제15조제5항·제6항). 언제: 국외특수관계인 거래의 이익률이 정상가격 범위 안인지 확인하고 범위를 벗어난 경우 조정액을 구할 때.
    입력: 비교대상 값 → comparables, 분석대상 값 → tested_value, 지표 분모 금액 → base_amount, 범위 종류 → range_type, 기준점 → point·point_value, 분석대상이 거주자인지 → tested_is_resident, 지표 방향 → higher_is_more_income, 사분위 계산법 → quartile_method, 사업연도 → year.
    계산: 범위 안이면 조정 없음. 벗어나면 기준점(중위값·평균값·직접입력)과의 차이 × base_amount = 조정액(원 미만 절사). 분석대상이 거주자가 아니면 방향을 뒤집어 거주자 소득이 과소인지 과다인지 표시하고, '방향'에 한 문장으로 적음. tested_is_resident를 비우면 계산하지 않고 되물음.
    결과: 비교대상 수·최솟값·제1사분위·중위값·제3사분위·최댓값·평균값, 범위, 사분위_방식(방식·n·근거), 사분위_민감도(통칙·엑셀 INC·미국식), 범위 안 여부, 조정 필요 여부, 기준점, 차이, 거주자 소득(과소·과다), 방향, 조정액, 판단·근거·주의.
    결과의 '비교대상_확인'은 비교가능 거래의 뜻(시행령 제14조제1항제1호), 분석요소(시행규칙 제6조제1항), 내부 비교가능 거래를 먼저 볼 것(시행규칙 제7조제1항제4호), 이익률 자료만으로는 타당성을 확인할 수 없다는 점을 알려 줌.
    2016~2020년 개시 사업연도는 구 시행령 제6조제4항·제5항, 구 법 제4조(2020년 개시분부터 제4조의2)와 구 법 제9조·구 시행령 제15조의 임시유보로 근거를 냄.
    범위 밖: 비교대상이 적절한지(비교가능성·차이 조정·손실 기업 처리)는 판단하지 않음. 사분위 계산법은 기본이 국세청 기본통칙 8-15…1(결과 사분위_방식에 방식·n·근거, 다른 두 방식은 사분위_민감도), 기준점 선택은 국조법령이 특정하지 않음(조문에는 없고, 2022.3.18. 시행규칙부터 거래가격 조정신고서 작성방법이 정상사분위범위 기재를 전제 — OECD 이전가격지침 3.57의 통계적 도구) — 선택 이유는 보고서에 밝혀야 함. 데이터베이스 후보 목록을 거르는 일은 tp_comparable_screen."""
    r = ALR.arm_length_range(comparables, tested_value, base_amount, range_type, point, point_value, tested_is_resident, higher_is_more_income, quartile_method, year)
    if "error" in r:
        return r
    res, 주의 = r["결과"], list(r["주의"])
    세무조정 = []
    if res.get("조정_필요") and res.get("조정액") and res.get("거주자_소득") == "과소":
        _db, _dn = _tp_disp(year)
        세무조정.append(_adj("정상가격 조정(국외특수관계인 거래)", "익금산입", res["조정액"], _TP_DISP, TPE.RANGE[TPE.era(year)]["법"] + ", " + _db))
        주의.append(_dn)
    elif res.get("조정_필요") and res.get("거주자_소득") == "과다":
        주의.append("거주자 소득이 정상가격보다 많은 경우(감액)는 세무조정 항목을 내지 않음 — 감액은 요건·절차(경정청구, 상호합의 등)를 따로 확인")
    return _ok(res, r["근거"], 계산=r["계산"], 사분위_민감도=r["사분위_민감도"], 판단=r["판단"], 비교대상_확인=r["비교대상_확인"], 세무조정=세무조정, 주의=주의)


@mcp.tool(annotations=CALC)
@_guard
def tp_comparable_screen(tested_party: Annotated[dict, Field(description="분석대상 당사자 {name, is_resident(국내 법인 true / 국외특수관계인 false — 소재지 자료로 정함), years: {연도: {revenue, cogs, opex, operating_profit, inventory, receivables, payables, total_assets}}}")],
                         analysis_years: Annotated[list[int], Field(description="비교대상 분석 연도 목록 [2022, 2023, 2024]")],
                         tested_year: Annotated[int, Field(description="검토 대상 사업연도(2016~2026) — 2020년까지는 구 국조법령 조문 번호로 근거를 냄")],
                         file_path: Annotated[str | None, Field(description="데이터베이스에서 내보낸 후보 목록 CSV·XLSX 경로(회사×연도 한 행). 열: company_id, company_name, country, industry_code, year, currency, revenue, cogs, opex, operating_profit, total_assets, inventory, receivables, payables, rnd_expense, advertising_expense, related_party_revenue, related_party_purchase(특수관계자로부터의 매입 금액 — S9b에서 매출원가로 나눔), bvd_independence, max_shareholder_pct, control_note(지배·계열 관계 서술 — 지분율·독립성 지표가 없는 후보를 검토 필요로 표시), relevant_segment_share, special_flag, manual_decision, manual_reason")] = None,
                         rows: Annotated[list[dict] | None, Field(description="file_path 대신 행 목록(같은 열)")] = None,
                         column_map: Annotated[dict | None, Field(description="데이터베이스 열 이름 → 표준 열 이름, 예 {'Operating revenue (Turnover)': 'revenue'}")] = None,
                         pli: Annotated[Literal["OM", "ROA", "NCP", "BERRY"], Field(description="지표 — OM 매출액 대비 거래순이익(기본, 시행령 제8조제1항1호)·ROA 자산 대비(2호)·NCP 원가·영업비용 대비(3호)·BERRY 영업비용 대비 매출총이익(4호)")] = "OM",
                         averaging: Annotated[Literal["weighted", "simple"], Field(description="다년 평균 — weighted(Σ분자/Σ분모, 기본)·simple(연도별 지표의 산술평균)")] = "weighted",
                         tested_years: Annotated[list[int] | None, Field(description="분석대상 기간(생략하면 analysis_years와 같음) — 다르면 경고")] = None,
                         screens: Annotated[dict | None, Field(description="선정 기준값(조문 MCP transfer_pricing_guide의 값을 그대로, 없는 키는 그 기준 끔 — 이 도구에 관행 기본값 없음): independence_pct(최대주주 % 상한, 50 이하), independence_bvd_reject(독립성 등급 목록), industry_codes, size_min·size_max(평균 매출), loss_years(손실 연도 수)·loss_action(review 사람 확인 기본 / exclude 탈락), require_all_years(기본 false), crisis_exception(시행령 제15조제7항), rnd_max·adv_max(소수), wc_band, related_max·related_purchase_max(특수관계 매출/매출·매입/매출원가 상한, 소수 — 준 경우에만 탈락, 기본 없음. 법령·판례상 숫자 기준이 없어 조문 MCP는 0.30.0부터 넘기지 않음), segment_min(소수), special_flags(목록), outlier_k(IQR 배수, 표시만), sample_min·spread_ratio(표본·편차 경고), op_tolerance(영업이익 대사 허용 오차, 기본 0.005). screens가 없으면 법정 기준(최대주주 50% 이상 탈락, 비교대상 둘 이상)만 적용하고 결과 '안내'에 표시")] = None,
                         manual_decisions: Annotated[list[dict] | None, Field(description="사람의 판단 [{company_id, decision: accept|reject, reason(필수), evidence, reviewer}] — accept는 관행 기준 탈락을 뒤집을 수 있고 법정 50%는 못 뒤집음")] = None,
                         search_log: Annotated[dict | None, Field(description="데이터베이스 이름·추출일·검색 단계별 조건과 남은 수 — 보고서 부록에 그대로 실음")] = None,
                         quartile_method: Annotated[Literal["nts", "nts_rule_8_15", "excel_inc", "inclusive", "exclusive", "us"], Field(description="사분위 계산법(arm_length_range와 같음) — nts(기본, nts_rule_8_15도 같음, 국조법 기본통칙 8-15…1)·excel_inc(엑셀 QUARTILE.INC, 0.60.x까지 기본)·exclusive·us(26 CFR §1.482-1(e)(2)(iii)(C))")] = "nts",
                         wca: Annotated[dict | None, Field(description="운전자본 조정(단순형) {rate: 이자율 소수, rate_basis: 금리 근거(필수)}")] = None,
                         multi_year_reason: Annotated[dict | None, Field(description="다년도 자료 사유 {code: 1 경기 변동|2 사업전략|3 그 밖의 합리적 사유(시행규칙 제9조), text}")] = None,
                         op_source: Annotated[Literal["reported", "recalc"], Field(description="거래순이익 — reported(보고 영업이익, 기본)·recalc(매출−매출원가−판관비)")] = "reported",
                         fx: Annotated[dict | None, Field(description="통화별 환율 {'USD': 1, 'EUR': 1.08} — 통화가 섞였을 때 규모 기준용(size_min·size_max와 같은 통화로 환산, 기준 통화도 1로 넣음). 환율이 없는 통화의 회사는 규모 기준을 건너뜀")] = None,
                         sensitivity: Annotated[bool, Field(description="민감도 시나리오(독립성·손실기업·단년·운전자본·사분위 계산법·이상치) 계산")] = True) -> dict:
    """Transfer pricing comparable company screening: rejection matrix, weighted average, sensitivity (비교대상 기업 선정).
    비교대상 기업 선정(스크리닝) — 유료 데이터베이스에서 내보낸 후보 목록에 선정 기준을 적용해 회사별 탈락 사유표, 최종 비교대상, 다년 가중평균 지표, 사분위 범위, 기준을 바꿨을 때의 민감도를 냄. 언제: 이전가격 거래순이익률방법에서 비교대상을 거르고 탐색 과정·탈락 사유를 개별기업보고서(Ⅱ-11·12·13·15)에 남길 때.
    입력: 후보 목록 → file_path 또는 rows, 분석대상 → tested_party, 분석 연도 → analysis_years, 사업연도 → tested_year, 기준 → screens, 사람 판단 → manual_decisions(사유 필수), 검색 기록 → search_log.
    기준: S1a 독립성 법정 하한(최대주주 50% 이상, 끌 수 없음) / S1b 독립성(관행 — screens로 줄 때) / S2 자료 충분성 / S3 업종 코드 / S4 규모 / S5 지속 손실(screens.loss_years를 줄 때 — 기본은 사람 확인, 탈락은 loss_action=exclude, 경제위기 예외 시행령 제15조제7항) / S6 연구개발 / S7 광고 / S8 운전자본(표시) / S9 특수관계 매출 / S9b 특수관계 매입(÷ 매출원가 — 둘 다 상한을 준 경우에만 탈락, 비중은 탈락_매트릭스·최종_비교대상에 늘 숫자로) / S10 부문 / S11 특수 상황 / S12 사람 판단 / S13 이상치(표시만). S1a·둘 이상만 법정, 나머지는 screens로 받은 값만 적용([관행] 표시).
    결과: 결과(후보·최종 수, 주_결과(단년이 기본 — 다년은 multi_year_reason이 있을 때, 서식 Ⅱ-11), 단년_범위, 다년 범위(계산법·n·조정점 중위값), 사분위_민감도(INC·국세청 통칙·미국식), 연도별_범위(연도마다 자료 있는 비교대상으로), 사람_확인(지속 손실 등), 운전자본 조정(wca, 선택)을 켜면 조정_전_범위도, 분석대상 값, 범위 안 여부), 탈락_매트릭스(모든 회사×모든 기준), 최종_비교대상(연도별 재무·지표), 민감도, arm_length_range_입력(그대로 넘기면 같은 사분위), 보고서_부록, 경고, 판단·근거·주의.
    범위 밖: 데이터베이스 검색 자체, 회사별 기능·거래단계 비교, 비교대상이 적절하다는 결론. 최종 비교대상이 둘 미만이면 범위를 내지 않음(시행령 제15조제5항)."""
    r = TPS.comparable_screen(rows=rows, file_path=file_path, column_map=column_map, tested_party=tested_party, analysis_years=analysis_years,
                              tested_year=tested_year, pli=pli, averaging=averaging, tested_years=tested_years, screens=screens,
                              manual_decisions=manual_decisions, search_log=search_log, quartile_method=quartile_method, wca=wca,
                              multi_year_reason=multi_year_reason, op_source=op_source, fx=fx, sensitivity=sensitivity)
    if "error" in r:
        return r
    extra = {k: v for k, v in r.items() if k not in ("결과", "근거")}
    return _ok(r["결과"], r["근거"], **extra)


@mcp.tool(annotations=CALC_OPEN, description="""Korean comparable company candidates from DART filings: financials, revenue mix and profile (국내 비교기업 후보·프로필).
국내 비교기업 후보 만들기 — 금융감독원 전자공시(OpenDART)에서 업종 코드(KSIC 앞자리)로 상장·비상장 외감법인 후보를 모아 연도별 재무(매출·매출원가·판관비·영업이익·자산총계·재고·매출채권·매입채무)와
후보 프로필(매출 구성 6갈래·재고/매출·원재료 재고·유형/무형자산 비중·연구개발·광고·매출채권·운전자본·특수관계 매출·최대주주 지분)을 근거(접수번호·계정)와 함께 낸다.
언제: 이전가격 거래순이익률방법의 비교대상 후보를 국내 공시로 직접 찾고, 후보마다 기능·자산·위험 숫자를 붙여 분석대상과 비교하려 할 때.
입력: 업종 코드 앞자리 → industry_codes, 분석 연도 → years, 상장 구분 → listed, 매출 범위(마지막 연도, 원) → revenue_min·revenue_max, 후보 수 → limit(상한 100),
  재무제표 기준 → fs_pref(별도 우선), 비상장 탐색 기간 → unlisted_window, 비상장 감사보고서 접수 기준일 → as_of(그날 포함), 이번 실행 호출 상한 → max_calls, 색인만 쌓기 → build_index_only,
  짧은 업종 코드 후보 가르기 → short_code_subclass(기본 '표시만': 등록 코드가 입력보다 짧은 후보에 분류표의 형제 항목 중 어디에 드는지 판정만 붙이고 후보는 그대로 | '거름': 다른 세분류는 뺌 | '끔'),
  낱말로 거르기 → short_code_keywords(주면 세분류 판정 대신 사업 설명 낱말로만 거름, 예 ['화장품']).
결과: 후보_행(tp_comparable_screen 입력 열 그대로 + 접수번호·연결/별도·바꾼 칸), 후보_프로필(값마다 상태: 확보 / 불명-없음(계정 없음 → 0) / 불명-못찾음),
  매출_분류_방법(원문 매출유형·Solar·규칙 — 규칙이면 정확도_낮음), 업종_짧은코드_포함(등록 코드가 입력보다 짧아 들어온 회사 — 판정·판정_세분류·근거_문장), 업종_짧은코드_다른세분류(주된 사업이 입력 밖 세분류로 판정된 회사 — 기본은 후보에 그대로 두고 표시만, '거름'이면 후보에서 뺌),
  업종_짧은코드_확인필요(가르지 못해 빼지 않고 남긴 회사와 사유), 호출 수, 멈춤 사유와 남은_회사_수(같은 입력으로 다시 부르면 이어서 계속),
  AI 생성 표시(Solar가 낸 매출 행 분류·세분류 판정이 있을 때 — 맨 위와 그 항목(mix_coverage 근거·짧은 코드 후보)에 붙음).
처리: 재무는 상장 = 단일회사 재무 API(별도 우선, 없으면 연결), 비상장 = 감사보고서 원문 표(그 해 보고서, 없으면 다음 해 보고서의 전기 열). 매출 구성 금액은 원문 표 숫자만 쓰고,
  원문 매출유형 칸(제품·상품·용역)이 있으면 그것을 먼저 쓰고, 없으면 Solar(UPSTAGE_API_KEY 있을 때, 행 이름 + 사업보고서 '사업의 개요' 최대 4,000자) 또는 이름 규칙으로 재화·용역·SW·플랫폼·기타까지만 나누고,
  재화의 제품/상품 배분은 원문 매출원가(상품:제품, 없으면 재고 구성) 비율로 함 — 회계 신호가 없거나 분류와 회계가 엇갈리면 불명(사람 확인). 매출 구성 합계가 매출의 80~120%일 때만 비중을 확보로 둠.
짧은 코드 세분류: 등록 코드 아래 한국표준산업분류 항목(입력과 같은 자릿수)을 선택지로, 이미 뽑은 사업 설명(앞 1,500자)과 매출 행 이름·비중만 Solar에 보내 주된 사업의 항목 하나와 근거 인용을 받음(UPSTAGE_API_KEY 필요, temperature 0·캐시).
  인용이 보낸 글에 글자 그대로 없으면 판정을 버리고 '확인 필요'. 키 없음·설명 없음·모델이 못 가름도 '확인 필요'로 남김. 판정은 참고용 — 업종에 따라 정확도가 크게 달라(공정 단계로 나뉘거나 '기타' 항목이 큰 분류는 자주 틀림) 기본은 후보를 빼지 않음.
키: 환경변수 DART_API_KEY(본인 발급, 무료 — opendart.fss.or.kr, 약관상 본인만 사용). 없으면 이 도구만 꺼지고 발급 안내를 돌려줌.
안전: 순차 호출·0.35초 간격·하루 상한(KR_COMPARABLES_DAILY_CAP, 기본 2,000)·실행 상한(max_calls, Solar는 max_solar_calls)·한도 초과(020)·연속 오류 시 멈춤, 결과·오류에 키를 남기지 않음,
  캐시(KR_COMPARABLES_CACHE_DIR, 기본 ~/.cache/korean-tax-calc-mcp/opendart)로 같은 요청은 다시 부르지 않음 — 처음 실행은 회사 수만큼 호출이 들고, 상한에 닿으면 다시 실행해 이어감.
색인: 기업개황(업종코드·결산월·법인구분)을 캐시 폴더의 회사 색인 파일에 쌓고, 다음 실행부터는 색인으로 업종을 먼저 걸러 업종이 맞는 회사만 재무를 부름. 비상장 모집단은 기간을 나눠 공시 목록의 모든 쪽을 받음. 결과의 색인(모집단_색인 n/N)이 완료가 아니면 같은 입력으로 다시 부르면 이어감.
한계(범위 밖): 비교대상이 적절한지 판단(프로필 비교·사람 검토 몫), 비상장 최대주주 지분(API 없음 → 불명), 12월 결산 외 회사·영업부문별 재무, 비상장 탐색은 기간 안 감사보고서를 낸 회사만.""")
@_guard
def kr_comparable_candidates(
        industry_codes: Annotated[list[str], Field(description="업종 코드 앞자리 목록(KSIC, 예 ['4651', '4652']) — 공시 회사의 등록 코드가 2~5자리로 섞여 있어 앞자리로 맞춤")],
        years: Annotated[list[int], Field(description="분석 연도 목록(사업연도, 예 [2022, 2023, 2024])")],
        listed: Annotated[Literal["상장", "비상장", "둘 다"], Field(description="상장 구분 — 상장(코스피·코스닥·코넥스)|비상장(외부감사 대상)|둘 다")] = "둘 다",
        revenue_min: Annotated[int | None, Field(description="마지막 연도 매출 하한(원, 선택)", ge=0)] = None,
        revenue_max: Annotated[int | None, Field(description="마지막 연도 매출 상한(원, 선택)", ge=0)] = None,
        limit: Annotated[int, Field(description="후보 수(기본 30, 상한 100) — 닿으면 회사 고유번호 순으로 앞에서 끊고, 확인하지 않은 회사 수를 결과의 '잘림'과 주의에 적음(업종 전체가 아님)", ge=1, le=100)] = 30,
        fs_pref: Annotated[Literal["별도", "연결"], Field(description="재무제표 기준 — 별도(이전가격 기본)|연결. 없으면 다른 쪽으로 대체하고 fs_div에 표시")] = "별도",
        unlisted_window: Annotated[list[str] | None, Field(description="비상장 탐색 기간 [시작 YYYYMMDD, 끝 YYYYMMDD](기준일 생략 시 92일 이내, 기본은 마지막 연도 다음 해 3월 — 12월 결산 감사보고서가 몰리는 달)")] = None,
        max_calls: Annotated[int, Field(description="이번 실행 OpenDART 호출 상한(기본 300) — 닿으면 멈추고 다시 실행하면 캐시로 이어감", ge=1, le=5000)] = 300,
        build_index_only: Annotated[bool, Field(description="true면 재무는 부르지 않고 회사 색인(기업개황 → 업종코드·결산월·법인구분)만 쌓음 — 비상장 모집단이 클 때 먼저 며칠에 나눠 색인을 채우는 용도")] = False,
        short_code_keywords: Annotated[list[str] | None, Field(description="등록 업종 코드가 입력보다 짧은 후보(예: 입력 '2042'에 등록 '204')만 거르는 품목 낱말(예 ['화장품']) — 사업 설명에 하나도 없으면 후보에서 빼고 업종_짧은코드_설명불일치에 적음. 주면 세분류 판정(short_code_subclass)은 하지 않음")] = None,
        short_code_subclass: Annotated[Literal["거름", "표시만", "끔"], Field(description="등록 업종 코드가 입력보다 짧은 후보를 한국표준산업분류의 형제 항목으로 가르기 — 표시만(기본: 후보는 그대로 두고 판정·판정_세분류·근거_문장만 붙임)|거름(주된 사업이 입력 밖 세분류면 후보에서 빼고 업종_짧은코드_다른세분류에 적음 — 정확도가 업종마다 달라 목록을 사람이 확인)|끔(가르지 않음). 가르지 못한 후보는 어느 쪽이든 빼지 않음. short_code_keywords를 주면 적용 안 함")] = "표시만",
        max_solar_calls: Annotated[int, Field(description="이번 실행 Solar 호출 상한(기본 60, 매출 분류와 세분류 판정이 함께 씀, 캐시에서 읽는 것은 세지 않음) — 닿으면 멈추지 않고 그 뒤 후보의 매출 분류는 규칙으로만, 세분류 판정은 '확인 필요'로 남김. 다시 실행하면 캐시로 이어감", ge=0, le=500)] = 60,
        as_of: Annotated[str | None, Field(description="비상장 감사보고서 접수 기준일 YYYY-MM-DD(당일 포함). 지정하면 각 분석 연도의 다음 해를 조회하며, unlisted_window를 주면 그 기간을 사용합니다.")] = None) -> dict:
    from .engine.kr_comparables import candidates as KRC
    win = tuple(unlisted_window) if unlisted_window else None
    if win is not None and len(win) != 2:
        raise ValueError("unlisted_window는 [시작 YYYYMMDD, 끝 YYYYMMDD]")
    r = KRC.run(industry_codes=industry_codes, years=years, listed=listed, revenue_min=revenue_min, revenue_max=revenue_max,
                limit=limit, fs_pref=fs_pref, unlisted_window=win, max_calls=max_calls, build_index_only=build_index_only,
                short_code_keywords=short_code_keywords, short_code_subclass=short_code_subclass, max_solar_calls=max_solar_calls, as_of=as_of)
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
    from .engine.kr_comparables import ksic as KS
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
국내 비교기업 프로필 비교 — 분석대상 당사자의 숫자 프로필(매출 구성·재고·유형자산·연구개발·광고)과 후보 프로필을 항목별로 나란히 놓고 가까움/다름/불명을 판정해
포함 후보·사람 확인·제외 후보로 나누고, 사람 확인 목록(사유·근거 접수번호·매출 행)과 tp_comparable_screen의 manual_decisions 초안을 낸다.
언제: kr_comparable_candidates로 만든 국내 후보를 분석대상과 기능·자산·위험 면에서 비교해 거르기 전에, 숫자로 갈리는 후보와 사람이 볼 후보를 나눌 때.
입력: 분석대상 프로필(비율) → tested {main_category: product|merchandise|service|sw_license|platform_fee|other, main_share, inventory_basis: ratio|raw_material,
  inv_to_sales, raw_material_inv, ppe_ratio, rnd_ratio, advert_ratio}, 후보 → candidates(kr_comparable_candidates 결과 그대로 또는 후보_프로필 목록), 기준 바꾸기 → rules(일부 키만).
기준값: 이 도구에는 관행 기준값이 없음 — rules로 받은 값만 씀(값·출처는 조문 MCP transfer_pricing_guide '비교대상 선정 기준'에서 받아 그대로 넣음). rules가 없으면 법정 기준만:
  최대주주 50% 이상 → 제외 후보(I1, 국조법 시행령 제2조제2항 준용), 특수관계 매출 또는 매입 50% 이상 → 사람 확인(C2, 실질 지배 거래 의존), 결과 첫 줄 '안내'에 "관행 기준 미적용". 숫자(비중 차이·배수·차이)는 늘 냄.
rules 키(단위, 없으면 그 기준 끔): mix_max_diff(비중 차이, 소수 예 0.2), coverage_min·coverage_max(커버리지 배, 예 0.8·1.2), ratio_low·ratio_high(재고/매출·유형자산/자산·연구개발/매출 배수, 예 0.5·2),
  ppe_abs_tol·rnd_abs_tol(비율 차이, 예 0.05·0.01), advert_mult·sga_mult(배수 x → 1/x~x, 예 3·2), advert_abs_tol·sga_abs_tol(비율 차이, 예 0.03·0.05), related_review(특수관계 매출·매입 비중 사용자 검토선 — 기본값 없음, 법령·판례상 숫자 기준 없음), related_purchase_review(특수관계 매입 비중을 따로 줄 때 — 안 주면 매입에도 related_review), 법정 control_dependence(특수관계 매출·매입 의존 50% 이상 → [C2] 사람 확인, 항상 적용). 특수관계 매출·매입 비중은 비교표 '특수관계_거래_비중'에 늘 숫자로,
  loss_review_years(분석 연도 중 손실 연도 수, 예 2), unknown_review_count(불명 항목 수, 예 3), mix_unverified_review(분류로 정한 매출 행 비중, 예 0.1). 예는 형식 예시일 뿐 기준이 아님.
종합(준 기준만): 제외 후보 = M1 매출 구성 다름·K3 재고·유형자산 둘 다 다름·K4 원재료 재고 유무까지 다름·I1 /
  사람 확인 = M0 매출 구성 불명·K1·K2·K5 하나만 다름·A1 광고판촉·A2 판관비율(분석대상 sga_ratio를 줄 때)·P1 품목 키워드(product_keywords) 겹침 없음·I2 특수관계 매출·매입·C2·I3 비상장 최대주주·지배기업 지분 50% 이상(지분만으로 제외 안 함)·L2 지속 손실·R1 매출 행 분류·U1 불명 다수 / 나머지 → 포함 후보.
  표시만 = C1 실질 지배 신호 문장(임원 겸직·지배기업·유의적 영향력·자금 대여·보증·기업집단·사용료 — 참고), W3 연구개발, L1 손실 연도.
  I2·I3·C1·C2는 법정 특수관계 판정이 아님 — 판단은 조문 MCP. 결과(후보별 숫자·차이·근거 문장·접수번호)를 그대로 조문 MCP 판단 도구에 넘김.
결과: 비교표(사유 코드·표시), 종합 수, 사람_확인_목록(근거·품목 대조 원문·실질 지배 근거 문장), manual_decisions_초안(제외 후보의 reject 초안 — 사람이 사유 확인 후 reviewer를 채워 확정), 포함_후보_id, 사용_기준(값마다 법정·법정 준용·관행·우리 규칙 구분, 입력 여부).
범위 밖: 거래 단계·시장·계약 조건처럼 숫자로 안 잡히는 비교가능성, 비교대상이 적절하다는 결론. 대분류 꼬리표는 설명용.""")
@_guard
def kr_comparable_profile_compare(
        tested: Annotated[dict, Field(description="분석대상 프로필(비율) {main_category, main_share, inventory_basis(ratio|raw_material), inv_to_sales, raw_material_inv, ppe_ratio, rnd_ratio, advert_ratio, sga_ratio(선택, 판관비/매출), product_keywords(선택, 품목 키워드 목록), own_marketing·bears_inventory_risk(선택, 자체 마케팅·재고위험 부담 true|false — 사람 확인 목록에 기능 질문으로)}")],
        candidates: Annotated[dict | list, Field(description="kr_comparable_candidates 결과 그대로(결과.후보_프로필을 읽음) 또는 후보 프로필 목록")],
        rules: Annotated[dict | None, Field(description="판정 기준값(조문 MCP transfer_pricing_guide의 값을 그대로): mix_max_diff·coverage_min·coverage_max·ratio_low·ratio_high·ppe_abs_tol·rnd_abs_tol·advert_mult·advert_abs_tol·sga_mult·sga_abs_tol·related_review(예전 이름 related_sales_review)·related_purchase_review·loss_review_years·unknown_review_count·mix_unverified_review, 법정 independence_legal_pct·control_dependence(더 엄격하게만) — 단위는 도구 설명. 없으면 법정 기준만")] = None) -> dict:
    from .engine.kr_comparables import profile_compare as _krc_compare
    r = _krc_compare(tested, candidates, rules)
    extra = {k: v for k, v in r.items() if k not in ("결과", "근거")}
    return _ok(r["결과"], r["근거"], **extra)


@mcp.tool(annotations=CALC)
@_guard
def international_transaction_statement(
        year: Annotated[int, Field(description="사업연도 — 개시일이 속하는 해(2016~2026). 2020년까지는 제출기한 날 시행 중인 서식 판(구 시행규칙 별지 제8호서식(갑) 2016·2017·2018판, 2021.3.16. 전부개정 별지 제16호서식(갑))으로 국외특수관계인별 한 장씩 엑셀 틀을 만듦")],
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
    국제거래명세서 칸 집계와 제출 의무 — 국외특수관계인별 거래를 국조칙 별지 제16호서식(갑) 칸 번호대로 모아 매출·매입 계, 대여금·차입금 적수(금액×일수 합계), 평균 대여금·차입금(적수 ÷ 사업연도 일수)을 내고,
    국제거래명세서·요약손익계산서·정상가격 산출방법 신고서 제출 의무(국조법 제16조제2항, 시행령 제36조 — corporate_filing_obligations와 같은 연도표)와 제출기한, 함께 낼 서식(별지 제16호서식(을)·제17호·제18호·제19호·제20호)을 판정.
    언제: 국외특수관계인(해외 자회사·모회사 등)과 거래가 있는 법인이 국제거래명세서를 작성하거나 제출 대상인지, 어떤 서식을 함께 내야 하는지 확인할 때.
    엑셀: export_workbook(layout='forms')에 넣으면 별지 제16호서식(갑)과 정상가격 산출방법 신고서(별지 제20호) 시트를 채움. 2016~2020 사업연도는 그 해 서식 판 — 구 별지 제8호서식(갑)(2016·2017·2018판)·별지 제16호서식(갑) 2021판을
      국외특수관계인별 한 장씩(5명까지), 정상가격 산출방법 신고서는 구 별지 제1호의3서식(2015·2020판)·별지 제20호서식 2021판. 그 해 서식에 없는 칸에 금액이 있거나 2022.3.18. 이후에 내는 분이면 구 서식 시트 대신 목록에 사유.
    입력: 사업연도 → year(·fy_start·fy_end), 국외특수관계인별 매출·매입 거래 → parties[].sales·purchases(재화는 inventory·other_tangible, 무형자산은 royalty·intangible_sale, 용역은 guarantee·other_services·tangible_rental, 금전대차는 loans 건별 금액·일수와 interest, 가상자산·기타는 virtual_assets·other), 정상가격 산출방법 → parties[].transfer_pricing, 매출액 → revenue, 국외특수관계 없는 자와의 국제거래 금액 → third_party(선택).
    계산(서식 작성방법 5·9·10): 매출 계 = 재고자산~가상자산 외 칸 합계(대여금 적수 칸 제외, 평균 대여금·수입이자 포함), 매입 계도 같은 방식. 적수 = 합계(금액 × 일수) — 서식 예시 100원×60일 + 200원×180일 = 42,000원.
      평균 = 적수 ÷ 사업연도 일수(365·366), 원 미만 절사 — 서식 예시 42,000 ÷ 365 = 115원.
    판정: 2023.1.1. 이후 개시 사업연도는 재화 5억·용역 1억·무형자산 1억 모두 이하면 국제거래명세서 면제, 2022년까지는 국외특수관계인과 거래가 있으면 제출. 기한은 사업연도 종료일이 속하는 달의 말일부터 6개월(2020 사업연도분부터).
      면제 금액은 매출·매입 합계로 재화(재고자산·기타 유형자산), 용역(지급보증·기타 용역·유형자산 사용료), 무형자산(사용료·매매 등)만 셈.
      정상가격 산출방법 신고서 면제 가목(국제거래 전체 재화 50억·용역 10억, 2023년부터 무형자산 10억)에는 third_party 금액을 더함(사전-2022-법규국조-0527) — 넣지 않으면 국외특수관계인 거래만으로 판정.
    결과: 매출·매입 계·적수·평균·이자 합계, 거래 유형별 합계와 국외특수관계인별 최대, 서식별 제출 여부·제출기한, 함께_낼_서식, 계산(국외특수관계인별 칸 값), 서식_표·계산식_입력(엑셀 서식 틀용), 판단·근거·주의·한계.
    범위 밖: 정상가격 자체의 산출(arm_length_range·tp_comparable_screen), 주식 등 취득·양도와 가상자산 거래 명세(서식 제2쪽), 지급보증 정상가격(별지 제16호서식(을) 칸 계산)."""
    from .engine import calc_intl_statement as ITS
    r = ITS.statement({"year": year, "parties": parties, "fy_start": fy_start, "fy_end": fy_end, "revenue": revenue, "filer": filer,
                       "third_party": third_party})
    if "error" in r:
        return r
    extra = {k: v for k, v in r.items() if k not in ("결과", "근거")}
    return _ok(r["결과"], r["근거"], **extra)


@mcp.tool(annotations=CALC)
@_guard
def provision_reserve_ledger(grants: Annotated[list, Field(description="연도별 적립액 [{year(2016~2026), amount(원)}] — 포인트는 그해 고객에게 적립해 준 금액(액면), 판매보증은 그해 판매분에서 생길 보증 대상 금액. 가장 이른 적립 연도부터 넣는다")],
                             valid_years: Annotated[int, Field(description="유효기간(년) — 적립한 해 뒤 몇 년까지 쓸 수 있는지. 2면 적립한 해와 그 뒤 2개 연도까지 사용, 2년 되는 해 말에 미사용분 소멸", ge=0, le=10)],
                             usage_pattern: Annotated[list, Field(description="경과연수별 실제 사용률 목록(적립한 해부터) — 예: [0.3, 0.4, 0.1]이면 적립한 해 30%, 1년 뒤 40%, 2년 뒤 10% 사용, 나머지 20%는 소멸. 합계 1 이하, 길이는 valid_years+1 이하")],
                             expected_usage_rate: Annotated[float | None, Field(description="회계가 충당부채를 설정할 때 본 사용률(0~1). 생략하면 실제 사용률 합계와 같다고 봄(환입 없음). 1.0이면 적립액 전부를 설정했다가 소멸 때 환입", ge=0, le=1)] = None,
                             cost_ratio: Annotated[float, Field(description="적립액 1원을 쓸 때 회사가 부담하는 금액의 비율(0 초과 1 이하, 기본 1.0) — 원가 기준으로 설정하면 원가율", gt=0, le=1)] = 1.0,
                             kind: Annotated[Literal["포인트", "판매보증", "기타"], Field(description="충당부채 종류(안내 문구용)")] = "포인트",
                             year: Annotated[int | None, Field(description="세무조정 항목을 낼 사업연도(선택) — 주면 그 해의 설정·사용·환입을 세무조정 항목으로 돌려줌(income_adjustment_total에 그대로 넣을 수 있음). 합계는 여러 해 누계라 한 해 신고에는 이 값을 씀")] = None) -> dict:
    """Provision tax adjustment ledger for points, mileage and warranty provisions over multiple years (충당부채 세무조정).
    충당부채(포인트·마일리지, 판매보증) 세무조정 다기간 추적 — 연도별 적립, 사용, 유효기간 소멸에 따른 손금불산입·손금산입·유보 잔액(법인세법 제40조). 언제: 포인트·마일리지나 판매보증 충당부채를 여러 사업연도에 걸쳐 설정·사용·환입할 때 연도별 세무조정과 유보 잔액을 구할 때.
    입력: 연도별 적립액 → grants, 유효기간(년) → valid_years, 경과연수별 실제 사용률 → usage_pattern, 회계 설정 사용률 → expected_usage_rate, 부담률 → cost_ratio, 종류 → kind.
    계산(적립 연도별 묶음): 적립한 해에 충당부채 = 적립액 × 설정 사용률 × 부담률 → 손금불산입(유보). 실제 사용한 해에 충당부채와 상계한 금액 → 손금산입(△유보).
      설정 잔액을 넘는 사용분은 그해 비용(세무조정 없음). 적립 후 유효기간이 되는 해 말에 남은 충당부채를 환입 → 익금불산입(△유보), 미사용 적립액은 소멸.
    근거: 손금으로 인정하는 충당금은 법에 따로 정한 것뿐(제33조~제35조)이고 그 밖의 충당부채는 손금이 확정된 사업연도에 손금(제40조제1항). 2016~2026 같음.
    결과: 유보 기말 잔액·합계, 계산(연도별 적립액·설정·사용·환입·소멸·유보 기말·세무조정 순액), 판단·근거·해석·주의. 2027년 이후에 생길 사용·환입·소멸은 예정으로 따로 표시.
    범위 밖: 매출을 이연수익(계약부채)으로 잡는 방식(K-IFRS 제1115호 고객충성제도)의 세무조정, 회사 장부의 실제 전입·환입액과의 대사."""
    r = PV.provision_reserve_ledger(grants, valid_years, usage_pattern, expected_usage_rate, cost_ratio, kind)
    if "error" in r:
        return r
    extra = {}
    if year is not None:
        row = next((x for x in r["계산"]["연도별"] if x.get("year") == year), None)
        if row is None:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"year={year} — 계산한 연도({r['계산']['연도별'][0]['year']}~{r['계산']['연도별'][-1]['year']}) 밖"]}
        이름 = {"포인트": "포인트 충당부채", "판매보증": "판매보증 충당부채"}.get(kind, "충당부채")
        근거 = "법인세법 제40조①"
        extra["세무조정"] = [a for a in (
            _adj(f"{이름} 설정", "손금불산입", row["충당부채_설정_손금불산입"], "유보", 근거),
            _adj(f"{이름} 사용", "손금산입", row["사용_손금산입"], "△유보", 근거),
            _adj(f"{이름} 환입", "익금불산입", row["환입_익금불산입"], "△유보", 근거)) if a["금액"]]
        extra["세무조정_사업연도"] = year
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 해석=r["해석"], **extra, 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def unfair_transaction(market_price: Annotated[float, Field(description="시가(단가, 원)")], actual_price: Annotated[float, Field(description="실제 거래 단가(원)")],
                       quantity: Annotated[int, Field(description="수량")],
                       wholly_owned_capital_increase: Annotated[bool, Field(description="100% 자회사 액면 증자 단독 인수 — True이면 차액이 있어도 부당행위계산=False로 계산. 해당 여부의 판단 근거는 조문 MCP(korean-tax-mcp) search_tax_rulings(query='100% 단독 출자 유상증자 신주 인수 부당행위계산')")] = False,
                       foreign_related: Annotated[bool, Field(description="거래 상대가 국외특수관계인(해외 자회사·해외 모회사 등)인지 — True면 국제거래라 법인세법 제52조 대신 국조법 정상가격 조정(3억·5% 기준 없음). transaction_type이 예외 유형이면 법인세법 제52조")] = False,
                       transaction_type: Annotated[Literal["일반", "무상이전·채무면제", "무수익자산", "출연금대납", "자본거래"], Field(description="거래 유형(foreign_related=True일 때만 의미) — '일반'(재화·용역·임대차·금전대차 등) 외 네 가지는 국제거래라도 법인세법 제52조를 적용하는 예외(국조령 제4조): 자산 무상 이전·채무 면제 / 수익 없는 자산 매입·현물출자·비용 부담 / 출연금 대신 부담 / 자본거래(증자·감자·합병 등)")] = "일반",
                       year: Annotated[int | None, Field(description="거래가 속한 사업연도(2016~2026, 선택) — 국조법 조문 번호 표기용(2020년까지 구법 제3조·제4조). 생략하면 현행 조문")] = None) -> dict:
    """Wrongful calculation test for related party transactions vs market price (KRW 300M or 5%) (부당행위계산).
    부당행위계산 기준(시가와 실제 거래가 차이 3억 원 이상 또는 5% 이상). 언제: 특수관계인과의 거래 가격이 시가와 크게 차이 나 부당행위계산 부인 대상인지 확인할 때.
입력: 시가(단가, 원) → market_price, 실제 거래 단가(원) → actual_price, 수량 → quantity, 100% 자회사 액면 증자 단독 인수 여부 → wholly_owned_capital_increase(기본 False).
결과: 시가총액·차액·차액비율·부당행위계산 여부, 근거(법인세법 제52조, 시행령 제88조제3항). 부당행위계산 기준(시가와 실제 거래가 차액이 3억 원 이상 또는 5% 이상이면 부인 대상).
wholly_owned_capital_increase=True(시가가 액면 미만인 법인의 신주를 100% 단독 출자 법인이 전부 인수)면 차액이 있어도 부당행위계산=False로 계산 — 판단 근거는 조문 MCP(korean-tax-mcp) search_tax_rulings(query='100% 단독 출자 유상증자 신주 인수 부당행위계산').
국외특수관계인 거래(foreign_related=True): 국제거래에는 법인세법 제52조를 적용하지 않음(국조법 제4조제2항) → 결과의 적용_규정이 '국조법 정상가격 조정', 부당행위계산은 False, 차액 전부가 조정대상_차액(3억·5% 기준 없음). 입력한 시가를 정상가격으로 본 차액이며 정상가격 산출 자체는 하지 않음.
  예외 — transaction_type이 무상이전·채무면제, 무수익자산, 출연금대납, 자본거래면 국제거래라도 법인세법 제52조(국조령 제4조)로 종전처럼 판정."""
    _e = _range_err(("year", year))
    if _e: return _e
    _e = _neg_err(("market_price", market_price, "시가(단가)"), ("actual_price", actual_price, "실제 거래 단가"), ("quantity", quantity, "수량"))
    if _e:
        return _e
    law = F.related_party_law(foreign_related, transaction_type, year)
    gap = abs(market_price - actual_price) * quantity; base = market_price * quantity
    if law["적용"] == "국조법":
        판단 = [law["결론"],
               "차액은 입력한 시가를 정상가격으로 본 금액 — 이 도구는 입력한 시가가 정상가격인지 판정하지 않음. 정상가격은 국조법 " + ("제5조" if (year is not None and year <= 2020) else "제8조") + "의 산출방법(비교가능 제3자 가격·재판매가격·원가가산·거래순이익률·이익분할, 그 밖의 방법은 앞의 방법으로 산출할 수 없을 때만)으로 따로 산출",
               "익금산입액이 국외특수관계인에게서 반환된 것으로 확인되지 않으면 배당으로 처분하거나 출자로 조정(국조법 제13조①)" if not (year is not None and year <= 2020) else "익금산입액 미반환분의 처분은 당시 국조법 소득처분 규정 확인",
               "국조법의 특수관계(지분 50% 이상 소유·공통 지배 등)는 법인세법의 특수관계와 범위가 다름 — 국외특수관계인 해당 여부는 호출자 판정"]
        if law.get("주의"): 판단.append(law["주의"])
        return _ok({"시가총액": int(base), "차액": int(gap), "차액비율": round(gap / base, 4) if base else None,
                    "부당행위계산": False, "적용_규정": "국조법 정상가격 조정", "정상가격_조정_대상": gap > 0, "조정대상_차액": int(gap)},
                   law["근거"], 판단=판단)
    extra = {"판단": [law["결론"]] + ([law["주의"]] if law.get("주의") else [])} if foreign_related else {}
    basis = law["근거"] + ", 시행령 제88조③" if foreign_related else "법인세법 제52조, 시행령 제88조③"
    규정 = {"적용_규정": "법인세법 제52조"} if foreign_related else {}
    if wholly_owned_capital_increase and gap > 0:          # 100% 단독 인수 액면 증자 — 시가 0이든 액면 미만이든 부당행위 아님
        return _ok({"시가총액": int(base), "차액": int(gap), "차액비율": None,
                    "부당행위계산": False, **규정}, basis,
                   판단=extra.get("판단", []) + ["100% 자회사 액면 증자 단독 인수(wholly_owned_capital_increase=True) — 부당행위계산=False로 계산. 판단 근거는 조문 MCP(korean-tax-mcp) search_tax_rulings(query='100% 단독 출자 유상증자 신주 인수 부당행위계산')"])
    return _ok({"시가총액": int(base), "차액": int(gap), "차액비율": round(gap / base, 4) if base else None,
                "부당행위계산": bool(gap >= 300_000_000 or (base and gap >= base * 0.05)), **규정}, basis, **extra)


@mcp.tool(annotations=CALC)
@_guard
def loss_carryforward_limit(year: YEAR, sme: Annotated[bool, Field(description="중소기업 등 여부(시행령 제10조제1항 각 호 법인 — 회생계획 이행 등 — 도 True)")]) -> dict:
    """Net operating loss carryforward deduction limit rate by business year (이월결손금 공제 한도).
    이월결손금 공제 한도율(사업연도 개시일 기준). 언제: 이월결손금이 있을 때 해당 사업연도에 얼마까지 공제되는지 한도율을 확인한다.
입력: 사업연도(2016~2026) → year, 중소기업 등 여부 → sme.
결과: 한도율(소수)과 근거(법인세법 제13조제1항 단서). 시행령 제10조제1항 각 호 법인(회생계획·경영정상화계획 이행 등)은 sme=True로 넣으면 100% —
  같은 항 제7호(조세특례제한법 제74조에 따라 고유목적사업준비금을 손금산입할 수 있는 비영리내국법인)는 2024.1.1. 이후 개시 사업연도의 신고분부터(대통령령 제34266호 부칙 제2조). Limit on using loss carryforwards in a year; returns the deduction limit ratio by fiscal year start."""
    extra = {}
    if not sme and year >= 2024:
        extra["주의"] = ["시행령 제10조제1항 각 호 법인(제7호: 조세특례제한법 제74조제1항(제4호~제6호 제외)·제4항 고유목적사업준비금 손금산입 비영리내국법인 — 2024.1.1. 이후 개시 사업연도부터, "
                       "대통령령 제34266호 부칙 제2조)이면 한도 100% — sme=True로 다시 계산"]
    elif not sme:
        extra["주의"] = ["시행령 제10조제1항 각 호 법인(회생계획·경영정상화계획 이행 등)이면 한도 100% — sme=True로 다시 계산. 제7호(고유목적사업준비금 비영리법인)는 2024.1.1. 이후 개시 사업연도부터라 이 사업연도엔 해당 없음"]
    return _ok({"한도율": C.loss_limit_ratio(year, sme)}, "법인세법 제13조① 단서", **extra)


@mcp.tool(annotations=CALC)
@_guard
def loss_carryforward_ledger(years: Annotated[list, Field(description="사업연도별 각 사업연도 소득 [{year(2016~2026), income(원, 결손이면 음수), sme?(그 해만 다르면)}] — 연도 오름차순, 빠진 해 없이")],
                             sme: Annotated[bool, Field(description="중소기업 등(공제 한도 100%) 여부 — 회생계획 이행 법인 등 시행령 제10조제1항의 법인도 True. 연도별로 다르면 years의 sme로 지정")] = True,
                             opening_losses: Annotated[list | None, Field(description="첫 사업연도 전에 생겨 아직 공제하지 못한 결손금 [{year(발생연도, 2009 이후), amount(원)}]")] = None) -> dict:
    """Net operating loss carryforward ledger: yearly deduction, balance and expiry (이월결손금).
    이월결손금 다기간 추적 — 여러 사업연도의 소득·결손을 넣으면 발생 연도별 결손금 잔액, 연도별 공제액·과세표준, 공제기간이 지나 소멸하는 금액(법인세법 제13조제1항, 시행령 제10조제2항). 언제: 적자와 흑자가 섞인 여러 사업연도에 걸쳐 이월결손금을 어느 해에 얼마 공제하고 얼마가 남는지 볼 때.
    입력: 사업연도별 소득 → years, 중소기업 등 여부 → sme, 기초 결손금 → opening_losses.
    계산: 먼저 발생한 사업연도의 결손금부터 공제(시행령 제10조제2항). 공제 한도 = 각 사업연도 소득 × 한도율(중소기업 등 100%, 그 외 2017년까지 80%·2018년 70%·2019~2022년 60%·2023년부터 80%).
      공제기간: 2019년까지 발생한 결손금은 10년, 2020년부터 발생한 결손금은 15년 안에 개시한 사업연도까지(법률 제17652호 부칙 제4조·제15조).
    결과: 공제액 합계·과세표준 합계·소멸 합계·기말 결손금 잔액, 계산(연도별 한도율·공제한도·발생 연도별 공제·과세표준·결손금 잔액·소멸), 판단·근거·주의.
    범위 밖: 채무면제이익 충당, 결손금 소급공제, 합병·분할 승계 결손금, 1년 미만 사업연도, 2008년 이전 발생 결손금."""
    r = MY.loss_carryforward_ledger(years, sme, opening_losses)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def tax_adjustment_schedule(years: Annotated[list, Field(description="사업연도별 [{year(2016~2026), book_income(결산서상 당기순손익, 원 — 손실이면 음수), adjustments: [{name, amount(원), kind('익금산입'|'손금불산입'|'손금산입'|'익금불산입'), disposition}], sme?}] — 연도 오름차순, 빠진 해 없이. disposition: 익금산입·손금불산입은 유보|상여|배당|기타소득|기타사외유출|기타와, 국외특수관계인 거래의 정상가격 조정에 쓰는 임시유보(반환 여부 확인 전 — 기본)|출자의 증가|이전소득 배당(2021 사업연도부터). 손금산입·익금불산입은 유보(△유보)|기타. 같은 유보 항목은 같은 name으로")],
                            sme: Annotated[bool, Field(description="중소기업 등(이월결손금 공제 한도 100%) 여부. 연도별로 다르면 years의 sme")] = True,
                            opening_reserves: Annotated[list | None, Field(description="첫 사업연도 기초 유보 잔액 [{name, amount(원, △유보 잔액이면 음수)}]")] = None,
                            opening_losses: Annotated[list | None, Field(description="첫 사업연도 전에 생긴 미공제 결손금 [{year(2009 이후), amount(원)}]")] = None) -> dict:
    """Multi-year tax adjustment schedule: taxable income, tax base, calculated tax and yubo balances (연도별 세무조정).
    연도별 세무조정 묶음 — 여러 사업연도의 결산서상 순손익과 세무조정을 넣으면 각 사업연도 소득, 이월결손금 공제, 과세표준, 산출세액, 항목별 유보 잔액을 해마다 이어서 계산(법인세법 제14조·제13조·제55조·제67조). 언제: 여러 해에 걸친 세무조정(인정이자, 충당부채, 이전가격 조정, 한도초과 등)을 한 표로 모아 연도별 세액과 유보·결손금 잔액을 볼 때.
    입력: 사업연도별 순손익과 조정 → years, 중소기업 등 여부 → sme, 기초 유보 → opening_reserves, 기초 결손금 → opening_losses.
    계산: 각 사업연도 소득 = 결산서상 당기순손익 + 익금산입·손금불산입 − 손금산입·익금불산입. 유보로 처분한 조정은 항목별 잔액(기초·증가·감소·기말)으로 다음 해에 넘김.
      출자의 증가로 조정한 금액은 유보·사외유출과 따로 항목별 당기·누계로 보여 줌(국제조세조정에 관한 법률 제13조, 시행령 제23조).
      결손이 난 해의 결손금은 먼저 발생한 것부터 뒤 사업연도 소득에서 공제(loss_carryforward_ledger와 같은 규칙) → 과세표준 × 그 해 세율 = 산출세액.
    결과: 합계(각 사업연도 소득·과세표준·산출세액·기말 유보·기말 결손금 잔액), 계산(연도별 순손익·가산·차감·각 사업연도 소득·소득처분 사외유출 합계·유보 표·이월결손금 공제·과세표준·산출세액), 판단·근거·서식·주의.
    범위 밖: 각 조정 금액이 맞는지(각 계산 도구로 구해 넣음), 세액공제·감면·최저한세, 다른 조정 뒤 소득으로 다시 계산하는 한도(기부금 등), 1년 미만 사업연도."""
    r = MY.tax_adjustment_schedule(years, sme, opening_reserves, opening_losses)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 서식=r["서식"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def sme_status(year: Annotated[int, Field(description="과세연도(2016~2026)")],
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
def rural_special_tax(year: YEAR,
                      items: Annotated[list, Field(description="감면 항목 [{article(조세특례제한법 조문 — '제24조'·'제29조의8'·'제76조제1항'), amount(그 조문으로 그 과세연도에 실제 적용받은 세액공제·감면세액, 원), name?(항목 이름)}]")]) -> dict:
    """Special tax for rural development surtax on corporate and income tax reductions and credits (농어촌특별세).
    농어촌특별세 — 조세특례제한법에 따라 법인세·소득세를 감면받은 세액에 붙는 농어촌특별세와 조문별 비과세 여부(농어촌특별세법 제4조·제5조). 언제: 세액공제·세액감면을 받는 회사가 본세와 함께 낼 농어촌특별세를 구하거나, 창업감면과 투자·고용 세액공제 중 어느 쪽이 실제로 유리한지 비교할 때.
    입력: 과세연도 → year, 감면 조문과 감면세액 → items.
    계산: 비과세 조문이 아니면 감면세액 × 20%. 비과세는 그 과세연도 말 시행본의 농어촌특별세법 제4조와 시행령 제4조 목록, 개정 부칙의 적용례로 판정(2016~2026 연도별, 12월 결산·기한 내 신고 기준).
      창업중소기업 감면(제6조)·중소기업 특별세액감면(제7조)·연구인력개발비 세액공제(제10조)는 비과세, 통합투자세액공제(제24조)·통합고용세액공제(제29조의8)는 과세.
    결과: 농어촌특별세 합계, 과세 대상·비과세 감면세액, 계산(항목별 과세 여부·세액·근거·확인할 것), 판단·근거·주의.
    범위 밖: 저축·이자·배당 감면(세율 10%), 소득공제·비과세의 감면세액 환산, 관세·취득세·등록면허세·지방세특례제한법 감면, 12월 결산이 아닌 과세연도·기한 후 신고의 적용례 판정."""
    r = INC.rural_special_tax(year, items)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def integrated_employment_credit(year: Annotated[int, Field(description="과세연도(2023~2026 — 2026은 새 증가분을 개정 계산식으로, 2024·2025 증가분의 2차·3차 공제와 추가 납부를 종전 규정으로)")],
                                 size: Annotated[str, Field(description="중소기업 | 중견기업 | 일반")],
                                 headcounts: Annotated[list, Field(description="과세연도별 상시근로자 수 [{year, total(전체), youth(청년등), youth_for_recapture?(추가 납부 계산용 — 최초 공제 과세연도의 청년을 계속 청년등으로 본 인원)}] — 해당 과세연도와 직전 과세연도는 반드시, 앞 해의 2차·3차 공제까지 보려면 2022년부터. 인원은 매월 말 인원 합 ÷ 개월 수")],
                                 outside_capital_area: Annotated[bool, Field(description="인원이 수도권 밖에서 늘었으면 true(중소기업만 금액이 달라짐)")] = False,
                                 converted: Annotated[int, Field(description="정규직으로 전환한 인원(중소·중견기업, 2023·2024 과세연도)", ge=0)] = 0,
                                 returned_from_leave: Annotated[int, Field(description="육아휴직에서 복귀한 인원(중소·중견기업, 2026.12.31.까지 복직)", ge=0)] = 0,
                                 credits_taken: Annotated[list | None, Field(description="추가 납부 한도용 — 실제로 공제받은 세액 [{first_year(최초 공제 과세연도), year(공제받은 과세연도), amount(원)}]. 비우면 산식 금액을 그대로 표시")] = None,
                                 carryforward_left: Annotated[list | None, Field(description="추가 납부 때 차감할 이월 공제액 [{first_year, amount(아직 공제받지 못하고 이월된 세액, 원)}]")] = None) -> dict:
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
    범위 밖: 2022년 이전 증가분(고용증대 세액공제), 2027 과세연도 이후, 최저한세·이월(minimum_tax_adjustment), 농어촌특별세(rural_special_tax), 합병·분할 승계 인원 조정.
    한계: 2025 과세연도 인원을 세는 방법은 국세청 2026.3.25. 공지(첨부 파일은 받지 못함)와 조문 MCP employment_credit_requirements_guide로 확인 — 이 도구는 넣은 인원으로만 계산."""
    r = INC.integrated_employment_credit(year, size, headcounts, outside_capital_area, converted, returned_from_leave, credits_taken, carryforward_left)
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
                               only_first_years: Annotated[list | None, Field(description="이 공제를 적용한 최초 공제 과세연도 목록(예: [2021, 2022] — 2023년부터는 통합고용세액공제를 고른 경우). 비우면 늘어난 해 전부")] = None) -> dict:
    """Employment increase tax credit for 2018-2024 headcount growth and clawback (고용증대 세액공제).
    고용을 증대시킨 기업에 대한 세액공제 — 2018~2024년에 상시근로자가 늘어난 기업의 과세연도별 공제 대상 세액과 인원 감소 시 추가 납부액(조세특례제한법 제29조의7). 언제: 2022년까지 직원이 늘어난 회사가 그 해와 뒤 1~2년의 공제를 구하거나, 2023·2024년 증가분을 통합고용세액공제와 비교할 때.
    입력: 과세연도 → year, 기업 규모 → size, 연도별 상시근로자 수 → headcounts, 수도권 밖 여부 → outside_capital_area, 이 공제를 적용한 해 → only_first_years.
    계산: 늘어난 인원(전체 증가 인원 한도) × 1인당 금액 — 청년등은 중소기업 1,100만원(수도권 밖 1,200만원, 2021·2022년 수도권 밖 1,300만원), 중견 800만원, 그 밖 400만원. 청년등 외는 중소기업 700만원·770만원, 중견 450만원, 그 밖 0.
      최초 공제 과세연도와 그 뒤 1년(중소·중견기업 2년) 동안 공제. 전체 인원이 최초 공제 과세연도보다 줄면 중단, 청년등만 줄면 청년등 외 금액으로 공제. 준 해에는 추가 납부액 계산.
    결과: 공제 대상 세액, 추가 납부세액, 계산(최초 공제 과세연도별 증가 인원·차수·1인당 금액·공제액·추가 납부), 판단·근거·주의.
      2020년에 인원이 준 2018·2019년 최초 공제분은 사후관리 유예(제29조의7제5항~제7항): 2020년은 추가 납부 없음, 2021년에 회복하면 공제 재개, 2021·2022년에 줄면 추가 납부 — headcounts에 2018년부터 넣음.
    범위 밖: 2019.1.1. 전에 신고한 2018 과세연도분, 2020.1.1. 전에 신고한 감소 과세연도의 종전 사후관리 식, 2017년 이전 제도, 최저한세·이월(minimum_tax_adjustment), 통합고용세액공제(integrated_employment_credit)."""
    r = INC.employment_increase_credit(year, size, headcounts, outside_capital_area, credits_taken, carryforward_left, only_first_years)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def integrated_investment_credit(year: Annotated[int, Field(description="과세연도(2020~2026 — 2020은 2021.1.1. 이후 신고분, 법률 제17759호 부칙 제4조제1항)")],
                                 size: Annotated[str, Field(description="중소기업 | 중견기업 | 일반 | 졸업 뒤 3년(2025년부터 — 최초로 중소기업에 해당하지 않게 된 과세연도 개시일부터 3년 안에 끝나는 과세연도, graduated_year와 함께)")],
                                 investments: Annotated[list, Field(description="그 과세연도 투자금액 [{kind(일반 | 신성장 | 국가전략 | 반도체), amount(원)}] — 신성장·국가전략·반도체는 시설 인정을 받은 금액")],
                                 prior3_total: Annotated[int, Field(description="해당 과세연도 개시일부터 소급해 3년간 투자한 금액의 합계(원). 추가공제 계산용", ge=0)] = 0,
                                 history_months: Annotated[int | None, Field(description="투자금액이 처음 생긴 과세연도 개시일부터 해당 과세연도 개시일까지의 개월 수(36개월 미만일 때만)")] = None,
                                 months: Annotated[int, Field(description="해당 과세연도 개월 수", ge=1, le=12)] = 12,
                                 in_overconcentration_zone: Annotated[bool, Field(description="투자한 사업장이 수도권과밀억제권역 안이면 true(산업단지·공업지역은 false)")] = False,
                                 expansion: Annotated[bool, Field(description="증설투자면 true, 낡은 설비를 바꾸는 대체투자면 false")] = False,
                                 graduated_year: Annotated[int | None, Field(description="size='졸업 뒤 3년'일 때 최초로 중소기업에 해당하지 않게 된 과세연도 — 2025 이후여야 졸업 뒤 3년 율, 그 전이면 중견기업 율(법률 제20617호 부칙 제5조제2항)")] = None,
                                 graduate_status: Annotated[str | None, Field(description="size='졸업 뒤 3년'일 때 그 과세연도의 지위: 중견기업 | 일반 — 임시 투자 세액공제(제24조제1항제3호) 율을 정함. 비우면 본칙만 적용하고 두 경우 금액을 판단에 표시")] = None) -> dict:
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
    r = INC.integrated_investment_credit(year, size, investments, prior3_total, history_months, months, in_overconcentration_zone, expansion, graduated_year, graduate_status)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def rnd_tax_credit(year: YEAR,
                   size: Annotated[str, Field(description="중소기업 | 졸업 뒤 3년(최초로 중소기업에 해당하지 않게 된 과세연도 개시일부터 3년 안에 끝나는 과세연도) | 졸업 뒤 4~5년 | 중견기업 | 일반")],
                   current: Annotated[int, Field(description="해당 과세연도에 발생한 일반연구·인력개발비(원)", ge=0)],
                   prior4: Annotated[list, Field(description="직전 4개 과세연도의 일반연구·인력개발비 [직전, 2년 전, 3년 전, 4년 전](원, 없던 해는 0)")],
                   revenue: Annotated[int | None, Field(description="해당 과세연도 수입금액(원) — 일반기업의 당기분 공제율 계산용", gt=0)] = None,
                   graduated_year: Annotated[int | None, Field(description="최초로 중소기업에 해당하지 않게 된 과세연도(졸업 뒤 구간, 2025 과세연도부터 필요)")] = None,
                   months: Annotated[int, Field(description="해당 과세연도 개월 수", ge=1, le=12)] = 12) -> dict:
    """R&D tax credit: research and human resources development tax credit, current vs incremental (연구·인력개발비 세액공제).
    연구·인력개발비 세액공제 — 일반연구·인력개발비의 당기분과 증가분을 계산해 큰 쪽을 고른 공제 대상 세액(조세특례제한법 제10조제1항제3호). 언제: 연구소·전담부서를 둔 회사가 그 해 연구개발비로 공제받을 세액을 구하거나, 창업감면과 함께 적용했을 때의 세 부담을 볼 때.
    입력: 과세연도 → year, 기업 규모 → size, 당기 발생액 → current, 직전 4개 과세연도 발생액 → prior4, 수입금액 → revenue, 졸업 연도 → graduated_year.
    계산: 당기분 = 발생액 × 공제율(중소기업 25%, 졸업 뒤 3년 15%·그 뒤 2년 10% — 2025년 이후 졸업은 20%·15%, 중견기업 8%, 일반기업은 수입금액 대비 비율의 절반·2% 한도).
      증가분 = 직전 과세연도를 넘는 금액 × 50%(중견 40%, 일반 25%). 소급 4년간 발생이 없거나 직전 발생액이 4년 연평균보다 적으면 당기분만.
    결과: 공제 대상 세액, 선택(당기분·증가분), 당기분, 증가분, 계산(공제율·4년 연평균·증가분 적용 가능 여부), 판단·근거·주의.
    범위 밖: 신성장·원천기술과 국가전략기술 연구개발비, 연구·인력개발비 해당 여부 판정, 합병·분할 승계분 조정, 최저한세·이월(minimum_tax_adjustment)."""
    r = INC.rnd_tax_credit(year, size, current, prior4, revenue, graduated_year, months)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def startup_tax_reduction(founded_on: Annotated[str, Field(description="창업일(법인 설립등기일) YYYY-MM-DD — 2016.1.1.~2026.12.31.")],
                          region: Annotated[str, Field(description="창업 지역: 수도권과밀억제권역 | 수도권(과밀억제권역도 인구감소지역도 아닌 수도권) | 수도권 인구감소지역 | 수도권 밖")],
                          year: YEAR,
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
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def sme_special_tax_reduction(year: YEAR,
                              size: Annotated[str, Field(description="소기업 | 중기업(중소기업 중 소기업이 아닌 기업) — 소기업은 매출액이 중소기업기본법 시행령 별표 3 기준 이내")],
                              hq_in_capital_area: Annotated[bool, Field(description="본점(사업장)이 수도권에 있으면 true — 본점이 수도권이면 모든 사업장을 수도권으로 봄")],
                              industry_group: Annotated[str, Field(description="도매업등(도매·소매·의료업) | 그 밖의 감면 업종(제조업 등)")],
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
    범위 밖: 소기업 매출액 기준 판정, 수도권 중기업 예외 업종 10%, 성실사업자 110% 특례, 전기·수소차 임대업, 알뜰주유소 특례, 개인사업자."""
    r = INC.sme_special_tax_reduction(year, size, hq_in_capital_area, industry_group, tax, taxable_base, eligible_income, employees_prev, employees_now)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def loss_carryback_refund(year: Annotated[int, Field(description="결손금이 발생한 사업연도(2017~2026)")],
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
    범위 밖: 2020·2021년 한시 특례(조세특례제한법 제8조의4), 1년 미만 사업연도, 개인사업자, 환급 후 경정에 따른 추징세액."""
    r = INC.loss_carryback_refund(year, loss, prior_base, prior_credits, carryback)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])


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
def minimum_tax(base_before_incentives: WON, year: YEAR,
                sme: Annotated[bool, Field(description="중소기업 여부")] = True,
                grace_year: Annotated[int, Field(description="중소기업 졸업 후 경과 연차(0=해당 없음, 0~5)")] = 0) -> dict:
    """Minimum tax: tax base before reductions times minimum tax rate, incl. SME grace years (최저한세).
    최저한세(감면 전 과세표준 × 최저한세율). 언제: 세액감면·공제를 받은 뒤에도 납부해야 할 최저한세를 확인할 때(중소기업 졸업 유예 연차 포함).
입력: 감면 전 과세표준(원) → base_before_incentives, 사업연도(2016~2026) → year, 중소기업 여부 → sme, 졸업 후 경과 연차(0~5) → grace_year.
결과: 최저한세액, 근거(조세특례제한법 제132조제1항). Minimum corporate tax = base before incentives × minimum tax rate.
배제 순서·서식은 minimum_tax_adjustment."""
    _chk.int_range("grace_year", grace_year, 0, 5, "중소기업 졸업 후 경과 연차(0=해당 없음) ")
    return _ok({"최저한세": C.min_tax(base_before_incentives, sme=sme, grace_year=grace_year, year=year)}, "조세특례제한법 제132조①")


@mcp.tool(annotations=CALC)
@_guard
def minimum_tax_adjustment(
    year: YEAR,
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
    reductions: Annotated[list, Field(description="세액감면 [{code, amount}]")] = None,
    credits: Annotated[list, Field(description="세액공제 [{code, current(당기발생, 기본 0), carryforward([{year, amount, period(종전 이월공제기간 5·7·10, 기본 5)}], 기본 [])}]")] = None,
    exclusion_order: Annotated[list, Field(description="신고 때 납세의무자가 고른 배제 순서(코드 또는 \"105\"·\"106\"·\"114\"·\"113\"·\"117\"). 빈 목록이면 시행령 제126조제5항 순서")] = None,
    fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
    fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None,
    filing_date: Annotated[str | None, Field(description=_FILING_DESC)] = None,
) -> dict:
    """Corporate minimum tax adjustment: credits and reductions excluded and carried forward (최저한세 조정).
    법인세 최저한세 조정(조세특례제한법 제132조제1항, 시행령 제126조제5항, 미공제 이월 제144조). 언제: 세액감면·공제 후 세액이 최저한세 미달일 때 배제 내역을 구한다.
입력:
  year — 사업연도(2016~2026, 필수).
  sme — 중소기업 여부(기본 True).
  grace_year — 중소기업 졸업 후 경과 연차 0~5(127). sme=True면 0이어야 함(기본 0).
  months — 사업연도 월수 1~12(기본 12).
  net_income — 101 결산서상 당기순이익(음수 가능, 필수).
  income_add — 102 익금산입(≥0, 필수).
  income_deduct — 103 손금산입(익금불산입 포함, ≥0, 필수).
  reserve — 105 최저한세 적용대상 준비금(103에 포함된 금액, 기본 0).
  special_depreciation — 106 특별상각 및 특례자산 감가상각비(103에 포함, 기본 0).
  donation_excess — 108 기부금 한도초과액(기본 0).
  donation_carryover — 109 기부금 한도초과 이월액 손금산입(기본 0).
  loss_carryforward — 111 이월결손금(기본 0).
  nontaxable — 112 비과세소득(기본 0).
  nontaxable_mt — 113 그중 최저한세 적용대상(기본 0).
  exclusion_mt — 114 최저한세 적용대상 익금불산입·손금불산입(103에 포함, 기본 0).
  income_deduction — 116 소득공제(기본 0).
  income_deduction_mt — 117 그중 최저한세 적용대상(기본 0).
  reductions — 세액감면 [{code, amount}] 목록(기본 []).
  credits — 세액공제 [{code, current(당기발생, 기본 0), carryforward([{year, amount, period?}], 기본 [])}] 목록(기본 []).
    이월공제기간(제144조제1항): 2019 사업연도까지는 발생 다음 사업연도부터 5년(창업 중소기업 제5조 7년·제10조 10년, 제10조제1항제1호 10년 — carryforward의 period에 5·7·10), 2020 사업연도부터 10년.
    다만 종전 기간이 2021.1.1. 전에 지난 세액(12월 결산 5년 기준 2014 사업연도 이전 발생분)은 10년으로 늘어나지 않음(법률 제17759호 부칙 제35조·제51조, 서면-2022-법인-1779). 기간이 지난 이월분은 입력 오류로 거절.
    10년 기간은 2021.1.1. 이후 과세표준을 신고하는 경우부터(부칙 제35조) — fy_start·fy_end·filing_date를 주면 신고일(없으면 신고기한)로, 없으면 사업연도 2020부터로 봄.
  exclusion_order — 신고 때 납세의무자가 고른 배제 순서(코드 또는 "105"·"106"·"114"·"113"·"117"). 빈 목록이면 시행령 제126조제5항 순서(기본 []).
결과: 별지 제4호서식 감면후·최저한세·조정감·조정후 란과 별지 제8호서식(갑) 공제감면세액, 배제_내역·이월_미공제·최저한세_적용제외·별지8 등.
  감면전_산출세액 — 감면 등을 모두 배제했을 때의 산출세액. 이 값이 최저한세보다 적으면(예: 2023~2025 사업연도 일반법인 2억원 이하 9% < 최저한세율 10%) 판단 "최저한세가 산출세액보다 큼" — 납부할 세액은 그 산출세액.
  배제 순서 근거: exclusion_order가 있으면 납세의무자 선택 순서, 없으면 시행령 제126조제5항(경정 때 순서 — 신고 때는 납세의무자가 고를 수 있음).
  소득 항목(105·106·114·113·117) 배제 시 세무조정: 손금불산입(유보)·익금산입 등.
근거: 조세특례제한법 제132조제1항·제144조, 시행령 제126조제5항, 법인세법 시행규칙 별지 제4호·제8호서식(갑).
  최저한세 적용제외 공제 가운데 조세특례제한법 제144조제1항에 적힌 공제(연구·인력개발비 16A·10D·16B, 10A·10B·10C)는 차감세액에서 적용제외 감면을 뺀 금액까지만 공제하고 넘는 금액은 이월_미공제로 돌려줌(이월분 먼저, 먼저 발생한 것부터).
한계: 선박표준이익(119), 외국납부세액공제·재해손실세액공제·동업기업 배분액의 한도와 이월, 적용제외 감면이 차감세액을 넘는 경우, 기부금 한도 재계산, 공제감면세액계산서(부표)·추가납부세액(을)은 다루지 않음."""
    reductions = reductions or []
    credits = credits or []
    exclusion_order = exclusion_order or []
    carry10, 기준, 주의_기준, carry10_due = None, None, [], None
    if fy_start is not None or fy_end is not None or filing_date is not None:
        from .engine import date_basis as DB
        _fs, _fe, _ = DB.fiscal_year(year, fy_start, fy_end)
        _filed, _est = DB.filing_day(_fe, filing_date)
        carry10 = _filed >= date(2021, 1, 1)          # 조특법 법률 제17759호 부칙 제35조: 2021.1.1. 이후 신고분부터 10년
        _due = _late_due(_fe, filing_date)
        carry10_due = None if _due is None or (_due >= date(2021, 1, 1)) == carry10 else (_due >= date(2021, 1, 1))
        기준 = {"사업연도": f"{_fs.isoformat()}~{_fe.isoformat()}", "신고일": _filed.isoformat() + (" (신고기한 추정)" if _est else ""),
               "이월공제기간_10년": carry10}
    elif year in (2019, 2020) and any((c or {}).get("carryforward") for c in credits if isinstance(c, dict)):
        주의_기준.append("미공제 세액 이월공제기간 10년은 2021.1.1. 이후 신고분부터(법률 제17759호 부칙 제35조) — 역년 사업연도로 보고 2020 사업연도부터 적용했음. "
                     "사업연도가 역년과 다르면 fy_start·fy_end 또는 filing_date를 넣는다")
    r = min_tax_adjust(
        year=year, sme=sme, grace_year=grace_year, months=months,
        net_income=net_income, income_add=income_add, income_deduct=income_deduct,
        reserve=reserve, special_depreciation=special_depreciation,
        donation_excess=donation_excess, donation_carryover=donation_carryover,
        loss_carryforward=loss_carryforward, nontaxable=nontaxable, nontaxable_mt=nontaxable_mt,
        exclusion_mt=exclusion_mt, income_deduction=income_deduction, income_deduction_mt=income_deduction_mt,
        reductions=reductions, credits=credits, exclusion_order=exclusion_order, carry10=carry10,
    )
    if "error" in r:
        return r
    calc_inputs = [
        {"이름": "당기순이익", "값": net_income, "설명": "101 결산서상 당기순이익"},
        {"이름": "익금산입", "값": income_add, "설명": "102 익금산입"},
        {"이름": "손금산입", "값": income_deduct, "설명": "103 손금산입(익금불산입 포함)"},
        {"이름": "준비금", "값": reserve, "설명": "105 최저한세 적용대상 준비금"},
        {"이름": "특별상각", "값": special_depreciation, "설명": "106 특별상각 및 특례자산 감가상각비"},
        {"이름": "기부금한도초과", "값": donation_excess, "설명": "108 기부금 한도초과액"},
        {"이름": "기부금이월손금산입", "값": donation_carryover, "설명": "109 기부금 한도초과 이월액 손금산입"},
        {"이름": "이월결손금", "값": loss_carryforward, "설명": "111 이월결손금"},
        {"이름": "비과세소득", "값": nontaxable, "설명": "112 비과세소득"},
        {"이름": "최저한세대상_비과세", "값": nontaxable_mt, "설명": "113 그중 최저한세 적용대상"},
        {"이름": "최저한세대상_익금불산입손금산입", "값": exclusion_mt, "설명": "114 최저한세 적용대상 익금불산입·손금산입"},
        {"이름": "소득공제", "값": income_deduction, "설명": "116 소득공제"},
        {"이름": "최저한세대상_소득공제", "값": income_deduction_mt, "설명": "117 그중 최저한세 적용대상"},
        {"이름": "유예연차", "값": grace_year, "설명": "127 중소기업 유예기간 종료 후 연차"},
    ]
    산식 = ""
    if r["최저한세_미달"]:
        산식 = f"감면후세액 {r['감면후세액']:,}원 < 최저한세 {r['최저한세']:,}원 → 미달 {r['최저한세'] - r['감면후세액']:,}원, 조정 후 차감세액 {r['차감세액']:,}원"
    else:
        산식 = f"감면후세액 {r['감면후세액']:,}원 ≥ 최저한세 {r['최저한세']:,}원 → 최저한세 적용 없음"
    판단목록 = []
    if r["최저한세_미달"]:
        판단목록.append({"항목": "최저한세",
                          "결론": f"미달 {r['최저한세'] - r['감면후세액']:,}원",
                          "근거": "조세특례제한법 제132조①"})
    else:
        판단목록.append({"항목": "최저한세",
                          "결론": "미달 없음",
                          "근거": "조세특례제한법 제132조①"})
    감면전_산출세액 = r.get("감면전_산출세액", 0)
    if 감면전_산출세액 < r["최저한세"]:
        r1 = C.YEAR[year]["세율"][0][1]
        m1 = C.YEAR[year]["최저한세"]["일반"][0][1]
        if not sme and grace_year == 0 and r1 < m1:
            이유 = (f" {year} 사업연도 법인세율(과세표준 2억원 이하 {r1:.0%})이 "
                    f"최저한세율(100억원 이하 {m1:.0%})보다 낮기 때문"
                    f"(2023~2025 사업연도 개시분 9%, 2022 이전·2026 이후 10%).")
        else:
            이유 = " 최저한세율이 해당 과세표준 구간의 법인세율보다 높기 때문."
        판단목록.append({"항목": "최저한세가 산출세액보다 큼",
                          "결론": (f"감면 전 과세표준 {r['과세표준']['최저한세']:,}원의 산출세액 {감면전_산출세액:,}원이 "
                                   f"최저한세 {r['최저한세']:,}원보다 적음 — 감면 등을 모두 배제해도 최저한세에 못 미치며, "
                                   f"조세특례제한법 제132조①은 미달 부분만큼 감면 등을 배제하는 규정이므로 납부할 세액은 "
                                   f"감면 등을 모두 배제한 산출세액 {감면전_산출세액:,}원."
                                   f"{이유}"),
                          "근거": ("법인세법 제55조①(2022.12.31. 법률 제19193호 개정, 2023.1.1.~2025.12.31. 개시 사업연도 2억원 이하 9%; "
                                   "2025.12.23. 개정, 2026.1.1. 이후 개시 사업연도 10%), 조세특례제한법 제132조①")})
    if r["배제_내역"] or exclusion_order:
        if exclusion_order:
            판단목록.append({"항목": "배제 순서",
                              "결론": "납세의무자 선택 순서",
                              "근거": "시행령 제126조제5항(경정 때 순서) — 신고 때는 납세의무자 선택"})
        else:
            판단목록.append({"항목": "배제 순서",
                              "결론": "법정 순서(손금산입·익금불산입 → 세액공제 → 감면 → 소득공제·비과세)",
                              "근거": "시행령 제126조제5항"})
    if r["조정"] and any(v for k, v in r["조정감"].items() if k in ("준비금", "특별상각", "익금불산입손금산입", "비과세", "소득공제")):
        for bn in r["배제_내역"]:
            if bn["코드"] in ("105", "106", "114", "113", "117"):
                판단목록.append({"항목": "세무조정",
                                  "결론": f"{bn['코드']} {bn['구분']} {bn['배제액']:,}원 {bn['처리']}",
                                  "근거": "조세특례제한법 제132조①2호"})
    if r["조정"] and any(v for k, v in r["조정감"].items() if k == "세액공제"):
        총이월 = sum(x["금액"] for x in r["이월_미공제"])
        _new10 = (year >= 2020) if carry10 is None else carry10
        if 총이월 > 0:
            판단목록.append({"항목": "이월공제",
                              "결론": (f"{총이월:,}원 다음 사업연도부터 10년 이월" if _new10 else
                                       f"{총이월:,}원 다음 사업연도부터 이월 — 당시 규정 5년(창업 중소기업 제5조 7년·제10조 10년). "
                                       "2015 사업연도 이후 발생분은 2020.12.29. 개정으로 10년(2021.1.1. 전에 종전 기간이 지난 세액은 제외)"),
                              "근거": "조세특례제한법 제144조①" + ("" if _new10 else "(2020.12.29. 개정 전), 법률 제17759호 부칙 제35조·제51조, 서면-2022-법인-1779")})
    if r["최저한세_적용제외"]["감면세액"] + r["최저한세_적용제외"]["세액공제"] > r["차감세액"]:
        판단목록.append({"항목": "적용제외 공제감면",
                          "결론": "산출세액을 넘음 — 법인세법 제59조 순서·이월공제 확인 필요",
                          "근거": "법인세법 제59조"})
    extra = {k: v for k, v in (("기준", 기준), ("주의", 주의_기준)) if v}
    if 기준 is not None and carry10_due is not None:
        _alt = min_tax_adjust(
            year=year, sme=sme, grace_year=grace_year, months=months,
            net_income=net_income, income_add=income_add, income_deduct=income_deduct,
            reserve=reserve, special_depreciation=special_depreciation,
            donation_excess=donation_excess, donation_carryover=donation_carryover,
            loss_carryforward=loss_carryforward, nontaxable=nontaxable, nontaxable_mt=nontaxable_mt,
            exclusion_mt=exclusion_mt, income_deduction=income_deduction, income_deduction_mt=income_deduction_mt,
            reductions=reductions, credits=credits, exclusion_order=exclusion_order, carry10=carry10_due)
        extra.setdefault("주의", []).append(_LATE_NOTE.format(filed=_filed.isoformat(), due=_due.isoformat(), key="신고기한기준_결과")
                                          + f" — 이월공제기간 10년: 신고일 기준 {carry10}, 신고기한 기준 {carry10_due}(법률 제17759호 부칙 제35조)")
        extra["신고기한기준_결과"] = {"이월공제기간_10년": carry10_due,
                                    **({k: _alt[k] for k in ("최저한세", "감면후세액", "차감세액", "최저한세_미달") if k in _alt} if "error" not in _alt else {"error": _alt["error"]})}
    return _ok(r, "조세특례제한법 제132조①·제144조, 시행령 제126조⑤, 법인세법 시행규칙 별지 제4호·제8호서식(갑)",
               계산={"산식": 산식}, 판단=판단목록, 계산식_입력=calc_inputs, **extra)


@mcp.tool(annotations=CALC)
@_guard
def underreporting_penalty(additional_tax: WON, fraud: Annotated[bool, Field(description="부정행위로 인한 과소신고 여부")] = False,
                           reduction: Annotated[Literal["수정신고", "예정신고_확정수정"] | None, Field(description="수정신고 감면 종류 — '수정신고'|'예정신고_확정수정'(없으면 감면 없음)")] = None,
                           due: Annotated[str | None, Field(description="법정신고기한 YYYY-MM-DD")] = None,
                           amended_on: Annotated[str | None, Field(description="수정신고일 YYYY-MM-DD")] = None,
                           foreknown: Annotated[bool, Field(description="경정할 것을 미리 알았는지 여부(기본 False)")] = False,
                           prior_amended_on: Annotated[str | None, Field(description="같은 세목·과세기간을 전에 수정신고(또는 기한 후 신고)한 날 YYYY-MM-DD — 이번이 다시 하는 수정신고일 때. 2020.1.1. 전이면 이번 감면도 종전 비율(법률 제16841호 부칙 제22조 후단)")] = None) -> dict:
    """Underreporting penalty tax (10% general, 40% fraud) with amended return reduction (과소신고가산세).
    과소신고가산세(일반 과소신고 10%, 부정행위 40%)와 국세기본법 제48조제2항 수정신고 감면. 언제: 신고한 세액보다 실제 세액이 더 클 때 가산세 금액을 구하고, 수정신고를 했으면 감면을 적용한다.
입력: 과소신고한 세액(원) → additional_tax, 부정행위 여부 → fraud(기본 False), 감면 종류 → reduction, 법정신고기한 → due, 수정신고일 → amended_on, 미리 알았는지 → foreknown(기본 False), 전에 한 수정신고일 → prior_amended_on.
감면율: 수정신고일이 2020.1.1. 이후면 90·75·50·30·20·10%(1개월·3개월·6개월·1년·1년 6개월·2년 이내), 그 전이면 50·20·10%(6개월·1년·2년 이내).
  2020.1.1. 전에 수정신고한 분을 2020.1.1. 이후 다시 수정신고하면 종전 비율(법률 제16841호 부칙 제22조 후단) — prior_amended_on.
결과: 가산세·감면전_가산세·감면율·감면액, 근거(국세기본법 제47조의3, 감면은 제48조제2항). Under-reporting penalty with amended-return reduction under Article 48(2)."""
    감면전 = K.penalty_underreport(additional_tax, fraud)
    가산세 = 감면전
    감면율 = 0.0
    감면액 = 0

    if reduction and not (due and amended_on):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["reduction을 주면 due(법정신고기한)와 amended_on(수정신고일)이 둘 다 필요"]}
    종전_재수정 = False
    if prior_amended_on:
        from datetime import date as _date
        try:
            _pa = _date.fromisoformat(prior_amended_on)
            _am = _date.fromisoformat(amended_on) if amended_on else None
        except ValueError as e:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
        if not reduction or _am is None:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["prior_amended_on은 수정신고 감면(reduction·due·amended_on)과 함께"]}
        if _pa >= _am:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"prior_amended_on={prior_amended_on} — 이번 수정신고일 amended_on={amended_on}보다 앞이어야 함"]}
        종전_재수정 = _pa < _date(2020, 1, 1) <= _am
    # 감면 적용
    if reduction and due and amended_on:
        from datetime import date
        from .engine.calc_deadline import add_months

        due_d = date.fromisoformat(due)
        amended_d = date.fromisoformat(amended_on)

        # foreknown=True면 감면 없음
        if not foreknown:
            # 수정신고일 기준: 2020-01-01 이후(2019.12.31 개정 부칙)
            if amended_d >= date(2020, 1, 1) and not 종전_재수정:
                if amended_d <= add_months(due_d, 1):
                    감면율 = 0.9
                elif amended_d <= add_months(due_d, 3):
                    감면율 = 0.75
                elif amended_d <= add_months(due_d, 6):
                    감면율 = 0.5
                elif amended_d <= add_months(due_d, 12):
                    감면율 = 0.3
                elif amended_d <= add_months(due_d, 18):
                    감면율 = 0.2
                elif amended_d <= add_months(due_d, 24):
                    감면율 = 0.1
                else:
                    감면율 = 0.0
            else:
                # 수정신고일 2019-12-31 이전, 또는 2020 전 수정신고분의 재수정신고(법률 제16841호 부칙 제22조 후단)
                if amended_d <= add_months(due_d, 6):
                    감면율 = 0.5
                elif amended_d <= add_months(due_d, 12):
                    감면율 = 0.2
                elif amended_d <= add_months(due_d, 24):
                    감면율 = 0.1
                else:
                    감면율 = 0.0

            # 예정신고_확정수정(제48조②3호다목): 위 1호 비율과 50% 중 큰 값
            if reduction == "예정신고_확정수정":
                감면율 = max(감면율, 0.5)

        # 감면액 = floor(감면전 가산세 × 감면율)
        감면액 = 감면전 * round(감면율 * 100) // 100
        가산세 = 감면전 - 감면액

    근거 = ["국세기본법 제47조의3"]
    if reduction and due and amended_on:
        근거.append("국세기본법 제48조②")
        if foreknown:
            근거.append("— foreknown=True로 감면 제외")
        elif 종전_재수정:
            근거.append("법률 제16841호 부칙 제22조 후단(2020.1.1. 전 수정신고분을 그 뒤 다시 수정신고 — 종전 감면율)")

    결과 = {"가산세": 가산세, "세율": 0.4 if fraud else 0.1}
    if reduction and due and amended_on:
        결과["감면전_가산세"] = 감면전
        결과["감면율"] = 감면율
        결과["감면액"] = 감면액

    out = _ok(결과, ", ".join(근거))
    if 종전_재수정 and not foreknown:
        out["판단"] = [{"항목": "감면율", "결론": f"{prior_amended_on}(2020.1.1. 전)에 수정신고한 분을 {amended_on}에 다시 수정신고 — 종전 제48조제2항제1호 비율(6개월 50%·1년 20%·2년 10%)",
                       "근거": "법률 제16841호 부칙 제22조 후단, 구 국세기본법 제48조제2항제1호"}]
    return out


@mcp.tool(annotations=CALC)
@_guard
def late_payment_penalty(unpaid_tax: WON, due: Annotated[str, Field(description="법정납부기한(YYYY-MM-DD)")],
                         until: Annotated[str, Field(description="납부일·고지일(YYYY-MM-DD)")],
                         notice: Annotated[bool | None, Field(description="until이 납부고지일이면 true, 고지 전 자진납부일이면 false. 2020.1.1. 이후 성립분은 고지일을 일수에서 뺌")] = None,
                         accrued_on: Annotated[str | None, Field(description="납세의무 성립일(YYYY-MM-DD, 선택 — 소득세·법인세·부가가치세는 과세기간 끝나는 날). 2020.1.1. 전이면 종전 규정(고지일까지 포함). 생략하면 due가 2020.1.1. 전인지로 봄")] = None) -> dict:
    """Late payment penalty tax: unpaid tax x days x daily rate, split at rate changes (납부지연가산세).
    납부지연가산세(미납 세액 × 일수 × 이율, 이율 변경일 기준 기간 안분). 언제: 세금을 법정납부기한보다 늦게 납부했을 때 일수분 가산세를 계산한다.
입력: 미납 세액(원) → unpaid_tax, 법정납부기한(YYYY-MM-DD) → due, 납부일·고지일(YYYY-MM-DD) → until, 납부고지 여부 → notice, 납세의무 성립일 → accrued_on.
일수(납세의무 성립일 기준): 2020.1.1. 전 성립분은 납부일·납세고지일까지(구 제47조의4제1항제1호, 법률 제16097호 부칙 제11조).
  2020.1.1. 이후 성립분은 납부일까지, 납부고지가 있으면 납세고지일부터 고지서 납부기한까지 빼므로 고지일 전날까지(notice=true).
  until이 2026.7.1. 이후면 납부고지일(고지 전 납부는 납부일)의 전날까지(법률 제21212호).
결과: 가산세 총액·일수, 판단(일수 끝점과 근거), 근거(국세기본법 제47조의4, 시행령 제27조의4). 법정납부기한 2016.1.1. 이후만 지원. 납부고지서에 따른 납부기한 뒤의 가산세(3%·일수분·월 이율)는 계산하지 않음.
until이 due와 같은 날이면 가산세 0, due가 토·일·공휴일이면 주의(기한 연장은 자동 반영 안 함). Late payment penalty with daily rate split at rate-change dates."""
    try:
        _d0 = _chk.to_date("due", due)
        _d1 = _chk.to_date("until", until)
        _da = _chk.to_date("accrued_on", accrued_on) if accrued_on else None
    except ValueError as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
    if _d0 < date(2016, 1, 1):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"due={due} — 2016.1.1. 이후 법정납부기한만 지원(그 전 이율·규정은 대조하지 않음)"]}
    if _da is not None and _da > _d0:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"accrued_on={accrued_on} — 납세의무 성립일이 법정납부기한 due={due}보다 뒤일 수 없음"]}
    pre2020 = (_da < date(2020, 1, 1)) if _da is not None else _d0 < date(2020, 1, 1)
    성립일_추정 = _da is None and date(2020, 1, 1) <= _d0 < date(2021, 1, 1)
    out = _ok(C.late_payment_penalty(unpaid_tax, due, until, notice=bool(notice), pre2020=pre2020), "국세기본법 제47조의4, 시행령 제27조의4")
    주의목록 = []
    if pre2020:
        판단 = {"항목": "일수", "결론": "2020.1.1. 전 성립분 — 법정납부기한 다음 날부터 " + ("납세고지일" if notice else "납부일(납세고지일)") + "까지(끝날 포함)",
              "근거": "구 국세기본법 제47조의4제1항제1호(법률 제16097호 개정 전), 같은 법률 부칙 제11조"}
        if notice:
            주의목록.append("2020.1.1. 전 성립분의 납세고지 후 체납은 구 국세징수법 가산금(3%)·중가산금 대상 — 이 도구는 계산하지 않음")
        if _d1 >= date(2026, 7, 1):
            _alt = C.late_payment_penalty(unpaid_tax, due, until, notice=bool(notice), pre2020=False)
            out["결과"]["달리_볼_때"] = {"가정": "법률 제21212호 개정규정(납부고지일 또는 납부일의 전날까지)을 적용", "일수": _alt["일수"], "가산세": _alt["가산세"]}
            주의목록.append("2020.1.1. 전 성립분을 2026.7.1. 이후 납부·고지한 경우 — 법률 제16097호 부칙 제11조(종전 규정)로 끝날을 포함해 계산. "
                        "법률 제21212호 부칙(제1조~제4조)은 2026.6.30. 이전에 지정납부기한이 지난 경우만 종전 규정으로 두고 2020.1.1. 전 성립분은 따로 정하지 않음 — "
                        "근거 없음(국세법령정보시스템 검색 '납부지연가산세 2020년 1월 1일 전 납세의무 성립 종전 규정 납부일' 2026-11-15, 해당 문서 없음), 서면질의 필요. "
                        f"개정규정으로 보면 {_alt['일수']}일·{_alt['가산세']:,}원(결과의 '달리_볼_때')")
    elif _d1 >= date(2026, 7, 1):
        판단 = {"항목": "일수", "결론": "법정납부기한 다음 날부터 납부고지일(고지 전 납부는 납부일)의 전날까지 — 2026.7.1. 시행 개정", "근거": "국세기본법 제47조의4①1호(법률 제21212호)"}
    elif notice:
        판단 = {"항목": "일수", "결론": "2020.1.1. 이후 성립분 — 법정납부기한 다음 날부터 납세고지일 전날까지(납세고지일부터 고지서 납부기한까지 제외)",
              "근거": "국세기본법 제47조의4제1항제1호(법률 제16097호, 2020.1.1. 시행)"}
    else:
        판단 = {"항목": "일수", "결론": "2020.1.1. 이후 성립분 — 법정납부기한 다음 날부터 납부일까지"
                                    + ("" if notice is False else "(notice 미입력 — 자진납부로 봄. until이 납부고지일이면 notice=true: 납세고지일부터 고지서 납부기한까지를 빼므로 고지일이 빠져 하루 적어짐)"),
              "근거": "국세기본법 제47조의4제1항제1호(법률 제16097호, 2020.1.1. 시행)"}
    out["판단"] = [판단]
    if 성립일_추정 and (notice or _d1 >= date(2026, 7, 1)):
        주의목록.append("법정납부기한이 2020년이라 2020.1.1. 이후 성립분으로 보고 계산 — 2019년에 성립한 세금(예: 2019 과세기간 소득세·법인세)이면 accrued_on에 성립일을 넣는다(종전 규정은 끝날 포함)")
    주의 = _due_holiday_note(due)
    if 주의:
        주의목록.insert(0, 주의)
    if 주의목록:
        out["주의"] = 주의목록 if len(주의목록) > 1 else 주의목록[0]
    return out


def _due_holiday_note(due: str) -> str | None:
    """법정납부기한이 토·일·공휴일이면 주의 문장(국세기본법 제5조① 기한 특례) — 날짜를 옮기지 않고 알리기만 한다."""
    try:
        d = date.fromisoformat(due)
    except ValueError:
        return None
    why = DL.nonbusiness(d)
    if not why:
        return None
    return (f"납부기한 {due}은(는) {why} — 납부기한이 토요일·공휴일이면 다음 날로 연장(국세기본법 제5조①). "
            "계산은 입력한 due 그대로이니, 연장된 기한으로 보려면 due를 그 다음 영업일로 넣으세요")


@mcp.tool(annotations=CALC)
@_guard
def withholding_late_payment_penalty(unpaid_tax: WON,
                                     due: Annotated[str, Field(description="법정납부기한(YYYY-MM-DD) — 원천징수세액은 보통 징수일이 속하는 달의 다음 달 10일(반기 납부 승인이면 반기 마지막 달의 다음 달 10일)")],
                                     until: Annotated[str, Field(description="고지 전 자진납부면 납부일, 납부고지가 있었으면 납부고지일(YYYY-MM-DD, 이때 notice_due·paid_on도). 날짜는 그대로 넣는다 — 2026.7.1. 이후 '전날까지' 세는 것은 도구가 처리(하루를 미리 빼지 않음)")],
                                     notice_due: Annotated[str, Field(description="지정납부기한 = 납부고지서에 따른 납부기한(YYYY-MM-DD) — 납부고지가 있었을 때만")] = "",
                                     paid_on: Annotated[str, Field(description="납부고지 후 실제 납부일(YYYY-MM-DD) — notice_due와 함께")] = "",
                                     dunning_fee: Annotated[int, Field(ge=0, description="독촉에 드는 비용(원, 제47조의5제1항제4호·영 제27조의4제3항 등기우편 요금) — 개정 규정의 고지 후분에만")] = 0,
                                     notice_amount: Annotated[int | None, Field(ge=0, description="납부고지서별·세목별 세액(원, 제5항 소액 기준: 2021.12.31.까지의 날 100만원, 2022.1.1.부터의 날 150만원 — 법률 제18586호 부칙 제7조) — 생략하면 미납세액 + 고지 전 가산세")] = None,
                                     accrued_on: Annotated[str | None, Field(description="납세의무 성립일 = 소득을 지급한 날(YYYY-MM-DD, 선택). 2020.1.1. 전이면 종전 규정(3% + 고지일까지 일수분, 10% 한도). 생략하면 법정납부기한이 2020.1.10. 이전인 경우 2019년 성립분으로 봄")] = None,
                                     tax: Annotated[Literal["national", "local"], Field(description="세목 — 'national'(기본, 원천징수한 소득세·법인세: 국세기본법 제47조의5) 또는 'local'(함께 특별징수한 지방소득세: 지방세기본법 제56조). 'local'이면 unpaid_tax에 미납 지방소득세액을 넣고, accrued_on(원천징수한 날)은 2024.1.1. 전후 규정을 가름")] = "national") -> dict:
    """Withholding tax late payment penalty tax: 3% plus daily portion, 50% cap (원천징수 납부지연가산세).
    원천징수 등 납부지연가산세(국세기본법 제47조의5제1항) — 미납세액 3% + 일수분(고지 전 10% 한도) + 납부고지 후분, 전체 50% 한도. 언제: 원천징수의무자(납세조합·부가가치세 대리납부자 포함)가 원천징수세액을 법정납부기한까지 내지 않았거나 적게 냈을 때.
입력: 미납·과소납부 세액(원) → unpaid_tax, 법정납부기한(YYYY-MM-DD) → due, 고지 전 납부일 또는 납부고지일(YYYY-MM-DD) → until,
  납부고지가 있었으면 지정납부기한(납부고지서에 따른 납부기한) → notice_due, 실제 납부일 → paid_on, 독촉비용(원) → dunning_fee, 납부고지서별·세목별 세액(원, 생략 가능) → notice_amount, 세목(국세 national·지방소득세 특별징수분 local) → tax.
계산: 1호 미납세액 × 3% + 2호 미납세액 × 일수 × 1일 이율(시행령 제27조의4: 1만분의 3 → 2019.2.12.부터 10만분의 25 → 2022.2.15.부터 10만분의 22, 기간 안분), 1호 + 2호(고지 전)는 미납세액의 10% 한도.
  2호 일수: until이 2026.7.1. 이후면 개정(법률 제21212호) — 법정납부기한 다음 날부터 납부고지일(고지 전 납부면 납부일)의 전날까지. 그 전이면 종전 — 납부일까지, 고지가 있으면 '납부고지일부터 납부고지서에 따른 납부기한까지' 제외라 고지일 전날까지.
  고지 후(지정납부기한 다음 날부터 납부일): 지정납부기한이 2026.6.30. 이전에 지났으면 종전 규정(법률 제21212호 부칙 제4조) — 2호 일수분(납부일까지, 제4항 5년 한도),
  아니면 개정 3호 — 미납세액 × 지정납부기한 다음 날부터 납부일 전날까지 경과 개월 수(제4항 5년 = 60개월 한도) × 월 1만분의 67(영 제27조의4제2항) + 4호 독촉비용.
  제5항: 납부고지서별·세목별 세액 150만원 미만이면 고지 후분(개정 3호·4호, 종전 지정납부기한 후 2호 일수분) 없음. 전체는 미납세액의 50% 한도.
  연도: 2020.1.1. 전 납세의무 성립분(지급일 기준, 법률 제16841호 부칙 제21조)은 종전 규정 — 3% + 납부기한 다음 날부터 자진납부일 또는 납세고지일까지 일수분, 10% 한도. 고지 후분은 구 국세징수법 가산금 대상이라 계산하지 않음.
  제5항 소액 기준: 2021.12.31.까지의 날은 100만원 미만, 2022.1.1.부터의 날은 150만원 미만 — 지정납부기한이 2021년 이전이고 고지세액이 100만원 이상 150만원 미만이면 2021.12.31.까지의 날만 고지 후분을 계산(법률 제18586호 부칙 제7조).
  일반 납부지연가산세(제47조의4, 3% 없음·한도 없음)는 late_payment_penalty.
지방소득세 특별징수분(tax='local', 지방세기본법 제56조 — 국세 가산세의 10%로 어림하지 않고 따로 계산): 미납 지방소득세 × 3% + 일수분(법정납부기한 다음 날부터 자진납부일 또는 납세고지일까지, 끝날 포함), 합계 10% 한도.
  1일 이율(지방세기본법 시행령 제34조): 1만분의 3 → 2019.1.1.부터 10만분의 25(그 전에 납부기한이 지난 분은 종전 이율 — 대통령령 제29436호 부칙 제2조) → 2022.6.7.부터 10만분의 22(기간 안분 — 대통령령 제32665호 부칙 제2조). 국세와 바뀐 날·경과조치가 다르다.
  2024.1.1. 이후 원천징수분(법률 제17768호 부칙 제6조)은 납세고지서에 따른 납부기한 뒤 2호의2(세액 × 1만분의 66, 그 납부기한이 2025.1.1. 이후) + 3호(1개월이 지날 때마다 월 1만분의 66, 60개월 한도, 납세고지서별·세목별 45만원 미만 제외)를 더하고 전체 50% 한도.
  그 전 원천징수분의 고지 후분은 지방세징수법 가산금·중가산금이라 계산하지 않음. dunning_fee는 쓰지 않음. 결과에 기간별 이율·끝수 근거(지방세기본법 제59조)를 적는다.
지원 안 함: 제3항 적용 제외(주한미군·국가·지방자치단체 등) 판단, 고지 후 일부 납부(분할 납부) — 미납세액 전부를 paid_on에 낸 것으로 계산.
until이 due와 같은 날(기한 당일 납부)이면 가산세 0. due가 토·일·공휴일이면 주의(국세기본법 제5조제1항 기한 연장은 자동 반영 안 함 — 다음 영업일을 due로).
결과: 가산세·3%분·일수분·10% 한도·일수·고지후분(종전 일수분 또는 개정 3호)·경과 개월·독촉비용·50% 한도·적용 규정, 근거(국세기본법 제47조의5, 시행령 제27조의4, 법률 제21212호 부칙). Withholding late-payment penalty (3% + daily, 10% cap before notice; after notice daily (old) or monthly 0.67% (from 2026-07-01); 50% overall cap). Set tax='local' for the local income tax collected together with the withholding (Framework Act on Local Taxes Art. 56)."""
    if tax == "local":
        return _local_withholding_penalty(unpaid_tax, due, until, notice_due, paid_on, dunning_fee, notice_amount, accrued_on)
    if tax != "national":
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"tax={tax!r} — 'national'(국세) 또는 'local'(지방소득세 특별징수분)만"]}
    try:
        d0, d1 = _chk.to_date("due", due), _chk.to_date("until", until)
        nd = _chk.to_date("notice_due", notice_due) if notice_due else None
        pd = _chk.to_date("paid_on", paid_on) if paid_on else None
    except ValueError as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
    문제 = []
    if d1 < d0:
        문제.append(f"until={until} — 법정납부기한 due={due}보다 앞 날짜(기한 안 납부면 가산세 없음 — 기한 당일 납부는 until=due로 넣으면 가산세 0)")
    if d0 < date(2016, 1, 1):
        문제.append(f"due={due} — 2016.1.1. 이후 법정납부기한만 지원")
    pre2020 = d0 <= date(2020, 1, 10)
    성립일_추정 = accrued_on is None and pre2020 and d0 > date(2019, 12, 31)
    if accrued_on is not None:
        try:
            ad = _chk.to_date("accrued_on", accrued_on)
            pre2020 = ad < date(2020, 1, 1)
            if ad > d0:
                문제.append(f"accrued_on={accrued_on} — 납세의무 성립일(지급일)이 법정납부기한 due={due}보다 뒤일 수 없음")
        except ValueError as e:
            문제.append(str(e))
    if (nd is None) != (pd is None):
        문제.append("notice_due(지정납부기한)와 paid_on(고지 후 납부일)은 함께 — 고지 없이 납부했으면 둘 다 비우고 until=납부일")
    if nd is not None and nd < d1:
        문제.append(f"notice_due={notice_due} — 납부고지일 until={until}보다 앞일 수 없음")
    if nd is not None and pd is not None and pd < d1:
        문제.append(f"paid_on={paid_on} — 납부고지일 until={until}보다 앞(고지 전 납부면 until=납부일, notice_due·paid_on 비움)")
    if dunning_fee and not (nd is not None and pd is not None and pd > nd and nd >= date(2026, 7, 1)):
        문제.append("dunning_fee — 독촉비용(제47조의5①4호)은 개정 규정(지정납부기한이 2026.7.1. 이후)의 지정납부기한 후 납부분에만")
    if notice_amount is not None and nd is None:
        문제.append("notice_amount — 납부고지가 있을 때만(notice_due와 함께)")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    주의 = _due_holiday_note(due)
    if d1 == d0 and nd is None:
        # 법정납부기한 당일 납부 — 미납이 아니므로 1호 3%·2호 일수분 모두 없음
        결과 = {"가산세": 0, "3%분": 0, "일수분": 0, "한도_10%": _floor_won(unpaid_tax, 0.10), "한도_적용": False, "일수": 0,
              "고지후분": 0, "고지후_일수": 0, "경과_개월": 0, "독촉비용": 0, "한도_50%": _floor_won(unpaid_tax, 0.50), "50%한도_적용": False,
              "적용_규정": {"고지 전": "해당 없음(기한 안 납부)", "고지 후": None}}
        out = _ok(결과, "국세기본법 제47조의5① — 법정납부기한까지 납부하면 가산세 없음", 산식="기한 당일 납부 — 가산세 0")
        out["판단"] = [{"항목": "납부일", "결론": f"납부일 {until} = 법정납부기한 {due} — 미납·과소납부 아님, 가산세 0", "근거": "국세기본법 제47조의5①"}]
        if 주의:
            out["주의"] = 주의
        return out
    r = I.withholding_late_penalty_full(unpaid_tax, d0, d1, nd, pd, dunning_fee, notice_amount, pre2020=pre2020)
    if pre2020:
        결과 = {k: r[k] for k in ("가산세", "3%분", "일수분", "한도_10%", "한도_적용", "일수", "고지후분", "고지후_일수", "경과_개월", "독촉비용", "한도_50%", "50%한도_적용")}
        결과["적용_규정"] = {"고지 전": r["고지전_규정"], "고지 후": r["고지후_규정"]}
        out = _ok(결과, "구 국세기본법 제47조의5①(2019.12.31. 개정 전: 3% + 일수분, 10% 한도), 시행령 제27조의4, 법률 제16841호 부칙 제21조(시행 전 납세의무 성립분은 종전 규정)",
                  산식=f"min({unpaid_tax:,} × 3% + {unpaid_tax:,} × {r['일수']}일 × 1일 이율, {unpaid_tax:,} × 10%)")
        out["판단"] = [{"항목": "적용 규정", "결론": "2020.1.1. 전 납세의무 성립분 — 종전 규정: 3% + 납부기한 다음 날부터 "
                       + ("납세고지일" if nd else "자진납부일") + f"까지 {r['일수']}일분, 합계 10% 한도. 50% 한도·고지 후 일수분 없음",
                       "근거": "구 국세기본법 제47조의5①, 법률 제16841호 부칙 제21조"}]
        주의목록 = [주의] if 주의 else []
        if nd is not None:
            주의목록.append("납세고지 후 체납분은 구 국세징수법의 가산금(체납 국세의 3%)·중가산금 대상 — 이 도구는 계산하지 않음")
        if 성립일_추정:
            주의목록.append("법정납부기한이 2020.1.10. 이전이라 2019년 지급분(성립분)으로 보고 종전 규정 적용 — 2020년 지급분이면 accrued_on에 지급일을 넣는다")
        if 주의목록:
            out["주의"] = 주의목록 if len(주의목록) > 1 else 주의목록[0]
        return out
    근거 = ["국세기본법 제47조의5①(1호 3% + 2호 일수분, 1호·2호 10% 한도, 전체 50% 한도), 시행령 제27조의4"]
    판단 = []
    if r["고지전_규정"] == "개정":
        판단.append({"항목": "고지 전 일수", "결론": f"{r['일수']}일 — 법정납부기한 다음 날부터 {'납부고지일' if nd else '납부일'}의 전날까지",
                   "근거": "국세기본법 제47조의5①2호(법률 제21212호, 2026.7.1. 시행)"})
    else:
        판단.append({"항목": "고지 전 일수", "결론": f"{r['일수']}일 — " + ("법정납부기한 다음 날부터 납부고지일 전날까지(납부고지일부터 납부고지서에 따른 납부기한까지 제외)" if nd else "법정납부기한 다음 날부터 납부일까지"),
                   "근거": "국세기본법 제47조의5①2호(2026.7.1. 개정 전)"})
    if r["고지후_규정"] == "종전":
        근거.append("법률 제21212호 부칙 제4조(2026.6.30. 이전 지정납부기한 경과분 종전 규정)" if pd >= date(2026, 7, 1) else "국세기본법 제47조의5①2호·④·⑤(2026.7.1. 개정 전)")
        판단.append({"항목": "고지 후", "결론": (f"{r['소액기준'] // 10_000}만원 미만 — 고지 후 일수분 없음" if r["150만원미만_제외"] else
                                             f"종전 2호 일수분 {r['고지후분']:,}원 — 지정납부기한 다음 날부터 납부일까지 {r['고지후_일수']}일(5년 한도)"),
                   "근거": "국세기본법 제47조의5①2호·④·⑤(종전)" + (", 법률 제21212호 부칙 제4조" if pd >= date(2026, 7, 1) else "")})
        if r.get("소액기준_분할"):
            근거.append("법률 제18586호 부칙 제7조(시행 전 100만원 이상 150만원 미만 체납분의 미납기간 성립 가산세는 종전)")
            판단.append({"항목": "제5항 소액 기준 경과조치", "결론": f"납부고지서별·세목별 세액 {r['납부고지서_세액']:,}원(100만원 이상 150만원 미만) — "
                         "가산세는 1일마다 성립하므로 2021.12.31.까지의 날은 종전 100만원 기준으로 부과, 2022.1.1.부터의 날은 150만원 미만이라 없음",
                         "근거": "법률 제18586호 부칙 제7조, 국세기본법 제21조제2항제11호나목·제47조의5제5항"})
    elif r["고지후_규정"] == "개정":
        근거.append("국세기본법 제47조의5①3호·4호·④·⑤(법률 제21212호, 2026.7.1. 시행), 시행령 제27조의4②③")
        판단.append({"항목": "고지 후", "결론": ("150만원 미만 — 3호·4호 적용 안 함" if r["150만원미만_제외"] else
                                             f"3호 {r['고지후분']:,}원 — 경과 {r['경과_개월']}개월 × 월 1만분의 67" + (f", 4호 독촉비용 {r['독촉비용']:,}원" if r["독촉비용"] else "")),
                   "근거": "국세기본법 제47조의5①3호·4호·⑤(법률 제21212호), 시행령 제27조의4②③"})
    if r["150만원미만_제외"]:
        판단.append({"항목": "⑤ 소액 체납", "결론": f"납부고지서별·세목별 세액 {r['납부고지서_세액']:,}원 < {r['소액기준'] // 10_000}만원" + ("" if notice_amount is not None else "(미납세액 + 고지 전 가산세로 봄 — 다르면 notice_amount)"),
                   "근거": "국세기본법 제47조의5⑤"})
    if r["고지후_규정"] == "개정" or r["고지전_규정"] == "개정":
        근거.append("법률 제21212호 부칙 제1조 단서·제4조")
    산식 = f"min({unpaid_tax:,} × 3% + {unpaid_tax:,} × {r['일수']}일 × 1일 이율, {unpaid_tax:,} × 10%)"
    if r["고지후_규정"] == "종전" and not r["150만원미만_제외"]:
        산식 += f" + {unpaid_tax:,} × {r['고지후_일수']}일 × 1일 이율"
    elif r["고지후_규정"] == "개정" and not r["150만원미만_제외"]:
        산식 += f" + {unpaid_tax:,} × {r['경과_개월']}개월 × 0.67%" + (f" + 독촉비용 {r['독촉비용']:,}" if r["독촉비용"] else "")
    if nd:
        산식 = f"min({산식}, {unpaid_tax:,} × 50%)"
    결과 = {k: r[k] for k in ("가산세", "3%분", "일수분", "한도_10%", "한도_적용", "일수", "고지후분", "고지후_일수", "경과_개월", "독촉비용", "한도_50%", "50%한도_적용")}
    결과["적용_규정"] = {"고지 전": r["고지전_규정"], "고지 후": r["고지후_규정"]}
    out = _ok(결과, ", ".join(근거), 산식=산식)
    out["판단"] = 판단
    if nd == date(2026, 6, 30) and pd is not None and pd > nd:
        경계 = ("지정납부기한이 2026.6.30.인 경우 — 법률 제21212호 부칙 제4조 '2026년 6월 30일 이전에 지정납부기한이 경과한 경우'로 보아 종전 규정(일수분)으로 계산. "
              "기한 당일이 지나는 때를 2026.7.1.로 보아 개정규정(경과 개월 수 × 이자율·독촉비용)을 적용하는지는 근거 없음"
              "(국세법령정보시스템 검색 2026-11-15, 해당 문서 없음), 서면질의 필요 — 개정규정 쪽 금액은 notice_due를 2026-07-01로 넣어 비교")
        주의 = [주의, 경계] if 주의 else 경계
    if 주의:
        out["주의"] = 주의
    return out

def _local_withholding_penalty(unpaid_tax, due, until, notice_due, paid_on, dunning_fee, notice_amount, accrued_on):
    """withholding_late_payment_penalty(tax='local') — 지방소득세 특별징수 납부지연가산세(지방세기본법 제56조). 원문·해석 기준은 engine.calc_local_withholding_penalty."""
    try:
        d0, d1 = _chk.to_date("due", due), _chk.to_date("until", until)
        nd = _chk.to_date("notice_due", notice_due) if notice_due else None
        pd = _chk.to_date("paid_on", paid_on) if paid_on else None
    except ValueError as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
    문제 = []
    if d1 < d0:
        문제.append(f"until={until} — 법정납부기한 due={due}보다 앞 날짜(기한 안 납부면 가산세 없음 — 기한 당일 납부는 until=due로 넣으면 가산세 0)")
    if d0 < date(2016, 1, 1):
        문제.append(f"due={due} — 2016.1.1. 이후 법정납부기한만 지원(그 전 시행본은 확인하지 못함 — 계산하지 않음)")
    pre2024 = d0 <= date(2024, 1, 10)
    성립일_추정 = accrued_on is None and date(2023, 12, 31) < d0 <= date(2024, 1, 10)
    if accrued_on is not None:
        try:
            ad = _chk.to_date("accrued_on", accrued_on)
            pre2024 = ad < LWP.NEW_LAW_DATE
            if ad > d0:
                문제.append(f"accrued_on={accrued_on} — 납세의무 성립일(원천징수한 날)이 법정납부기한 due={due}보다 뒤일 수 없음")
        except ValueError as e:
            문제.append(str(e))
    if (nd is None) != (pd is None):
        문제.append("notice_due(납세고지서에 따른 납부기한)와 paid_on(고지 후 납부일)은 함께 — 고지 없이 납부했으면 둘 다 비우고 until=납부일")
    if nd is not None and nd < d1:
        문제.append(f"notice_due={notice_due} — 납세고지일 until={until}보다 앞일 수 없음")
    if nd is not None and pd is not None and pd < d1:
        문제.append(f"paid_on={paid_on} — 납세고지일 until={until}보다 앞(고지 전 납부면 until=납부일, notice_due·paid_on 비움)")
    if dunning_fee:
        문제.append("dunning_fee — 독촉비용은 국세(국세기본법 제47조의5제1항제4호)에만 있음. tax='local'에서는 비움")
    if notice_amount is not None and nd is None:
        문제.append("notice_amount — 납세고지가 있을 때만(notice_due와 함께)")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    세목 = "지방소득세 특별징수분"
    한계 = ["특별징수의무·납부기한(지방세법 제103조의13·제103조의29)과 가산세를 부과하지 않는 경우(제103조의14 단서·제103조의29제4항 단서: 국가·지방자치단체 등, 제103조의13제3항 과부족 가감분), "
          "감면(지방세기본법 제57조)은 korean-tax-mcp law_article로 확인 — 이 도구는 주어진 세액·날짜로 금액만 계산",
          "미납세액 전부를 한 번에 낸 것으로 계산(분할 납부 미지원). 법정납부기한 2016.1.1. 전은 시행본을 확인하지 못해 계산하지 않음"]
    주의 = []
    why = DL.nonbusiness(d0)
    if why:
        주의.append(f"납부기한 {due}은(는) {why} — 납부기한이 토요일·일요일·공휴일이면 그 다음 날이 기한(지방세기본법 제24조제1항). "
                  "계산은 입력한 due 그대로이니, 연장된 기한으로 보려면 due를 그 다음 영업일로 넣으세요")
    if d1 == d0 and nd is None:
        결과 = {"세목": 세목, "가산세": 0, "3%분": 0, "일수분": 0, "한도_10%": _floor_won(unpaid_tax, 0.10), "한도_적용": False, "일수": 0,
              "고지후분": 0, "고지후_일수": 0, "경과_개월": 0, "독촉비용": 0, "한도_50%": None if pre2024 else _floor_won(unpaid_tax, 0.50), "50%한도_적용": False,
              "적용_규정": {"고지 전": "해당 없음(기한 안 납부)", "고지 후": None}, "2호의2분": 0, "3호분": 0, "기간별_이율": [], "끝수": LWP.ROUNDING}
        out = _ok(결과, "지방세기본법 제56조 — 법정납부기한까지 납부하면 가산세 없음", 산식="기한 당일 납부 — 가산세 0")
        out["판단"] = [{"항목": "납부일", "결론": f"납부일 {until} = 법정납부기한 {due} — 미납·과소납부 아님, 가산세 0", "근거": "지방세기본법 제56조"}]
        out["한계"] = 한계
        if 주의:
            out["주의"] = 주의 if len(주의) > 1 else 주의[0]
        return out
    r = LWP.local_withholding_penalty(unpaid_tax, d0, d1, nd, pd, notice_amount, pre2024=pre2024)
    기간 = [{"기간": f"{s['시작']}~{s['끝']}", "일수": s["일수"], "이율": s["이율_표기"], "근거": s["근거"]} for s in r["기간별_이율"]]
    일수식 = " + ".join(f"{unpaid_tax:,} × {s['일수']}일 × {s['이율_표기'][3:]}" for s in r["기간별_이율"]) or "0"
    산식 = f"min({unpaid_tax:,} × 3% + {일수식}, {unpaid_tax:,} × 10%)"
    성립 = ("accrued_on " + accrued_on) if accrued_on is not None else f"법정납부기한 {due} 기준으로 봄"
    판단 = []
    if pre2024:
        근거 = ["지방세기본법 제56조(2023.12.31.까지 시행본 — 특별징수납부 등 불성실가산세: 3% + 일수분, 10% 한도. 2017.3.27.까지 제53조의5)",
              "법률 제17768호 부칙 제1조제5호·제6조(2024.1.1. 전 납세의무 성립분은 종전 규정)"]
        판단.append({"항목": "적용 규정", "결론": f"2024.1.1. 전 원천징수분({성립}) — 종전 규정: 3% + 납부기한 다음 날부터 "
                   + ("납세고지일(2017.3.28.~2023 시행본 문언은 부과결정일)" if nd else "자진납부일") + f"까지 {r['일수']}일분, 합계 10% 한도. 50% 한도·2호의2·3호 없음",
                   "근거": "지방세기본법 제56조(종전), 법률 제17768호 부칙 제6조, 제34조제2항제1호(특별징수하는 지방소득세는 원천징수하는 때 성립)"})
        if nd is not None:
            주의.append("납세고지 후 체납분은 지방세징수법의 가산금(체납 지방세의 3%, 제30조)·중가산금(월 1만분의 75, 제31조) 대상 — 이 도구는 계산하지 않음")
    else:
        근거 = ["지방세기본법 제56조제1항(1호 3% + 2호 일수분, 1호·2호 10% 한도, 전체 50% 한도 — 법률 제17768호, 2024.1.1. 시행)"]
        판단.append({"항목": "적용 규정", "결론": f"2024.1.1. 이후 원천징수분({성립}) — 2호 일수 {r['일수']}일: 법정납부기한 다음 날부터 "
                   + ("납세고지일" if nd else "자진납부일") + "까지",
                   "근거": "지방세기본법 제56조제1항제1호·제2호, 법률 제17768호 부칙 제6조, 제34조제2항제1호"})
        if r["고지후_규정"]:
            근거.append("지방세기본법 제56조제1항제2호의2(법률 제20629호, 2025.1.1. 시행)·제3호·제2항, 시행령 제34조제2항(월 1만분의 66)")
            if r["2호의2_적용"]:
                판단.append({"항목": "2호의2", "결론": f"{r['2호의2분']:,}원 — 납세고지서에 따른 납부기한까지 내지 않은 세액 × 1만분의 66",
                           "근거": "지방세기본법 제56조제1항제2호의2, 법률 제20629호 부칙 제3조"})
                산식 += f" + {unpaid_tax:,} × 0.66%"
            else:
                _alt = _floor_won(unpaid_tax, 0.0066)
                판단.append({"항목": "2호의2", "결론": "적용 안 함 — 납세고지서에 따른 납부기한이 2025.1.1. 전(2호의2는 2025.1.1. 시행)",
                           "근거": "법률 제20629호 부칙 제1조·제3조, 지방세기본법 제34조제1항제12호라목(2호의2분은 그 납부기한이 경과하는 때 성립)"})
                주의.append("2호의2(세액 × 1만분의 66)는 '2025.1.1. 이후 특별징수 납부지연가산세를 부과하는 경우부터'(법률 제20629호 부칙 제3조) — 납세고지서에 따른 납부기한이 "
                          f"2025.1.1. 전이라 넣지 않았음. 2025.1.1. 이후 부과로 보아 넣는다면 {_alt:,}원이 더해짐(50% 한도 안에서). 해석례는 확인하지 못함 — 관할 지방자치단체에 확인")
            if r["소액_제외"]:
                판단.append({"항목": "3호", "결론": f"적용 안 함 — 납세고지서별·세목별 세액 {r['납세고지서_세액']:,}원 < 45만원" + ("" if notice_amount is not None else "(미납세액 + 고지 전 가산세로 봄 — 다르면 notice_amount)"),
                           "근거": "지방세기본법 제56조제2항"})
            else:
                판단.append({"항목": "3호", "결론": f"{r['3호분']:,}원 — 납세고지서에 따른 납부기한이 지난 날부터 경과 {r['경과_개월']}개월 × 월 1만분의 66(1개월 미만은 없음, 60개월 한도)",
                           "근거": "지방세기본법 제56조제1항제3호, 시행령 제34조제2항"})
                산식 += f" + {unpaid_tax:,} × {r['경과_개월']}개월 × 0.66%"
        if nd:
            산식 = f"min({산식}, {unpaid_tax:,} × 50%)"
    if any("부칙 제2조" in s["근거"] for s in r["기간별_이율"]):
        근거.append("지방세기본법 시행령 제34조, " + "·".join(b for b, k in (("대통령령 제29436호 부칙 제2조", "제29436호 부칙"), ("대통령령 제32665호 부칙 제2조", "제32665호 부칙"))
                                               if any(k in s["근거"] for s in r["기간별_이율"])))
    else:
        근거.append("지방세기본법 시행령 제34조(1일 이율)")
    근거.append("지방세법 제103조의14·제103조의29제4항(특별징수 의무불이행 가산세는 지방세기본법 제56조에 따라 산출 — 비거주자·외국법인분은 제103조의18제2항·제103조의52제2항으로 준용)")
    if d0 == date(2018, 12, 31):
        주의.append("법정납부기한이 2018.12.31. — 가산세 부과 사유가 2019.1.1.(대통령령 제29436호 시행일)에 발생한 것으로 보아 10만분의 25로 계산. "
                  "시행 전 사유 발생으로 보면 종전 1만분의 3(부칙 제2조) — 해석례는 확인하지 못함")
    if 성립일_추정:
        주의.append("법정납부기한이 2024.1.10. 이전이라 2023년 원천징수분으로 보고 종전 규정 적용 — 2024년에 원천징수한 분이면 accrued_on에 원천징수한 날을 넣는다")
    결과 = {"세목": 세목, "가산세": r["가산세"], "3%분": r["3%분"], "일수분": r["일수분"], "한도_10%": r["한도_10%"], "한도_적용": r["한도_적용"], "일수": r["일수"],
          "고지후분": r["고지후분"], "고지후_일수": 0, "경과_개월": r["경과_개월"], "독촉비용": 0, "한도_50%": r["한도_50%"], "50%한도_적용": r["50%한도_적용"],
          "적용_규정": {"고지 전": "종전(2023년 이전 원천징수분)" if pre2024 else "개정(2024.1.1. 이후 원천징수분)", "고지 후": r["고지후_규정"]},
          "2호의2분": r["2호의2분"], "3호분": r["3호분"], "기간별_이율": 기간, "끝수": LWP.ROUNDING}
    out = _ok(결과, ", ".join(근거), 산식=산식)
    out["판단"] = 판단
    out["한계"] = 한계
    if 주의:
        out["주의"] = 주의 if len(주의) > 1 else 주의[0]
    return out


def _range_err(*pairs):
    """(이름, 값) 쌍마다 연도(int) 또는 날짜(YYYY-MM-DD)가 2016~2026 안인지 — 벗어나면 오류 dict, 모두 안이면 None. 값이 비면 건너뜀."""
    문제 = []
    for name, value in pairs:
        if value in (None, ""):
            continue
        try:
            _chk.supported_year(name, value)
        except ValueError as e:
            문제.append(str(e))
    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제} if 문제 else None


@mcp.tool(annotations=CALC)
@_guard
def invoice_penalty(supply_amount: WON, kind: Annotated[Literal["가공", "지연발급", "미발급", "미발급_종이", "지연전송", "미전송", "지연수취",
                                                               "매출처별합계표_미제출", "매출처별합계표_예정분확정제출", "신용카드매입공제"],
                                                       Field(description="가산세 유형 — 가공=실물 없는 발급·수취")],
                    supplied_on: Annotated[str, Field(description="공급일 YYYY-MM-DD — 세율 기준일(가공은 실제 공급이 없으므로 세금계산서등을 발급·수취한 날을 넣거나 issued_on 사용)")] = "",
                    e_invoice_transmitted: Annotated[bool | None, Field(description="전자세금계산서 발급명세 전송 여부 — True면 전송함, False면 미전송, None이면 미확인")] = None,
                    issued_on: Annotated[str, Field(description="가공 세금계산서등을 발급하거나 발급받은 날 YYYY-MM-DD — kind='가공'의 세율 기준일(2017.12.31. 이전 2%, 2018.1.1. 이후 3%, 2026.1.1. 이후 4%). 없으면 supplied_on, 둘 다 없으면 계산하지 않음")] = "") -> dict:
    """VAT tax invoice penalty tax for fictitious, missing or late invoices and e-invoice transmission (세금계산서 가산세).
    세금계산서 가산세(가공 2%·3%·4%는 발급·수취일 기준, 미발급 2%, 지연발급 1% 등은 공급일 기준 세율)와 합계표 가산세·전자세금계산서 전송 면제. 언제: 세금계산서 발급·수취 의무를 위반했을 때 가산세 금액을 구한다.
입력: 공급가액(원) → supply_amount, 가산세 유형 → kind, 공급일(YYYY-MM-DD, 세율 기준) → supplied_on, 가공 세금계산서등 발급·수취일 → issued_on(kind='가공'은 issued_on 또는 supplied_on 필수), 전자세금계산서 전송 여부 → e_invoice_transmitted.
결과: 가산세·적용 세율, 근거(부가가치세법 제60조제2항·제5항·제6항·제7항, 가공은 제60조제3항제1호·제2호와 법률 제21218호 부칙 제3조 — 2026.1.1. 전 발급·수취분은 종전 3%). 매출처별합계표 미제출·예정분확정제출은 e_invoice_transmitted로 면제 여부 확인.
  True → 가산세 0(제54조제2항), None → 주의 메시지, False → 기존 금액."""
    _e = _range_err(("supplied_on", supplied_on), ("issued_on", issued_on))
    if _e:
        return _e
    if kind == "가공":
        발급일 = issued_on or supplied_on
        if not 발급일:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["kind='가공' — 세율이 세금계산서등 발급·수취일로 갈림(2017.12.31. 이전 2%, 2018.1.1. 이후 3%, 2026.1.1. 이후 4% — 부가가치세법 제60조제3항제1호·제2호, "
                            "법률 제15223호 부칙 제6조·제21218호 부칙 제3조). issued_on(발급·수취일 YYYY-MM-DD)을 넣는다"]}
        return _ok({"가산세": K.penalty_fake_invoice(supply_amount, 발급일), "세율": K.fake_invoice_rate(발급일), "기준일": 발급일},
                   "부가가치세법 제60조③1호·2호" + (", 법률 제21218호 부칙 제3조(2026.1.1. 전 발급·수취분은 종전 3%)" if 발급일 < "2026-01-01" else ""))

    # 매출처별합계표 관련 종류 + 전자세금계산서 전송 확인
    if kind in ("매출처별합계표_미제출", "매출처별합계표_예정분확정제출"):
        if e_invoice_transmitted is True:
            return _ok({"가산세": 0, "세율": 0.0}, "부가가치세법 제54조② — 전자세금계산서 발급명세를 기한 내 전송하면 합계표 제출 의무 없음")
        elif e_invoice_transmitted is None:
            # 기존 금액 계산 + 주의 메시지
            penalty = V.invoice_penalties(supply_amount, kind, supplied_on or None)
            rate = V.invoice_penalty_rate(kind, supplied_on or None)
            result = _ok({"가산세": penalty, "세율": rate}, "부가가치세법 제60조②⑤⑥⑦")
            result["주의"] = "전자세금계산서를 발급하고 과세기간(예정은 예정신고기간) 끝 다음 달 11일까지 전송했으면 합계표 제출 의무가 없어 가산세 0(부가가치세법 제54조②) — e_invoice_transmitted로 확인"
            return result

    result = _ok({"가산세": V.invoice_penalties(supply_amount, kind, supplied_on or None), "세율": V.invoice_penalty_rate(kind, supplied_on or None)}, "부가가치세법 제60조②⑤⑥⑦")

    # 중복 배제 주의: 매출처별합계표_*·지연전송·미전송은 같은 공급가액에 지연발급·미발급이 있으면 적용 안 함
    if kind in ("매출처별합계표_미제출", "매출처별합계표_예정분확정제출", "지연전송", "미전송"):
        result["주의"] = "같은 공급가액에 지연발급·미발급이 있으면 이 가산세(매출처별합계표·전송)는 적용 안 함(부가가치세법 제60조② 후문·⑨) — 여러 건은 invoice_penalty_bundle"

    return result


# ── 세금계산서 가산세 묶음 계산 (중복 배제) ──
# 중복 배제 규칙 (부가법 제60조② 후문·⑨):
# - 같은 deal에서 지연발급(②1)·미발급·미발급_종이(②2)가 있으면 그 deal의 지연전송·미전송(②3·4)은 0
# - 같은 deal에서 미발급·미발급_종이(②2)·가공(③)이 있으면 그 deal의 매출처별합계표_*(⑥)·지연수취·신용카드매입공제(⑦·⑤)는 0
#   단 ⑤(신용카드매입공제)는 ⑨에 없으므로 그대로
# - 같은 deal에서 지연발급(②1)·지연전송·미전송(②3·4)이 있으면 그 deal의 매출처별합계표_*(⑥)는 0(⑨2호)


def _neg_err(*items) -> dict | None:
    """음수가 법적으로 의미 없는 금액·수량 입력 검사. items=(이름, 값, 뜻) — 음수면 고칠 방법을 말하는 오류(결손금·환급·차감처럼
    음수가 맞는 입력은 여기에 넣지 않는다). 숫자가 아닌 값은 건드리지 않는다(각 도구의 기존 검증 몫)."""
    bad = [f"{n}={v:,} — {what}은(는) 음수일 수 없음. 0 이상으로 넣으세요"
           for n, v, what in items if isinstance(v, (int, float)) and not isinstance(v, bool) and v < 0]
    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": bad} if bad else None


def _rows(lst):
    """[(i, dict)] — 목록 인자에서 dict 항목만."""
    return [(i, x) for i, x in enumerate(lst or []) if isinstance(x, dict)]


def _nonneg_int(v) -> bool:
    """정수로 읽히는 0 이상의 값인지(문자열 숫자 포함, bool 제외)."""
    if isinstance(v, bool):
        return False
    try:
        return int(v) >= 0
    except (TypeError, ValueError):
        return False


@mcp.tool(annotations=CALC)
@_guard
def invoice_penalty_bundle(items: Annotated[list, Field(description="[{deal(거래 이름), kind(invoice_penalty의 kind와 같은 값), supply_amount, supplied_on?, issued_on?(가공 세금계산서등 발급·수취일 — kind='가공'은 issued_on 또는 supplied_on 필수)}] — 같은 거래(deal) 안에서 중복 배제 적용")]) -> dict:
    """VAT tax invoice penalty tax bundle with overlap exclusion for one supply (세금계산서 가산세).
    세금계산서 가산세 묶음 계산(부가가치세법 제60조2항 후문·9항 중복 배제 적용). 언제: 하나의 거래(공급건)에 여러 가산세 사유가 함께 있을 때 중복을 배제하고 합계를 구한다.
입력: items=[{deal(거래 이름), kind(invoice_penalty의 kind와 같은 값), supply_amount(공급가액, 원), supplied_on?(공급일 YYYY-MM-DD, 선택), issued_on?(가공 세금계산서등 발급·수취일)}].
  kind='가공'은 세율이 발급·수취일로 갈려(2%·3%·4%, 법률 제21218호 부칙 제3조) issued_on 또는 supplied_on이 없으면 계산하지 않음.
  kind: 지연발급·미발급·미발급_종이·지연전송·미전송·지연수취·매출처별합계표_미제출·매출처별합계표_예정분확정제출·신용카드매입공제·가공.
  같은 deal 안에서:
    · 지연발급(제60조2항1호)·미발급·미발급_종이(2호)가 있으면 그 deal의 지연전송·미전송(3·4호)은 0
    · 미발급·미발급_종이(2호)·가공(3호)이 있으면 그 deal의 매출처별합계표_*(6호)·지연수취·신용카드매입공제(7·5호)는 0 (단 5호 신용카드매입공제는 9항에 없으므로 그대로)
    · 지연발급(1호)·지연전송·미전송(3·4호)이 있으면 그 deal의 매출처별합계표_*(6호)는 0(9항2호)
결과: 가산세_합계, 계산.항목별: [{deal, kind, 가산세, 배제사유?}], 근거(부가가치세법 제60조2항 후문·9항)."""
    _e = _range_err(*[(f"items[{_i}].{_k}", (_it or {}).get(_k)) for _i, _it in enumerate(items or []) if isinstance(_it, dict)
                      for _k in ("supplied_on", "issued_on")])
    if _e:
        return _e
    _no_date = [f"items[{_i}] kind='가공' — 세율이 세금계산서등 발급·수취일로 갈림(2017.12.31. 이전 2%, 2018.1.1. 이후 3%, 2026.1.1. 이후 4%). issued_on(발급·수취일)을 넣는다"
                for _i, _it in enumerate(items or []) if isinstance(_it, dict) and _it.get("kind") == "가공"
                and not (_it.get("issued_on") or _it.get("supplied_on"))]
    if _no_date:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": _no_date}
    # 공급가액은 음수일 수 없음(단건 invoice_penalty의 supply_amount도 0 이상) — 음수 항목이 다른 거래 가산세를 깎지 않게 막는다
    _neg = [f"items[{_i}].supply_amount={_it.get('supply_amount')!r} — 공급가액은 음수일 수 없음. 0원 이상의 정수(원)로 넣으세요"
            for _i, _it in enumerate(items or []) if isinstance(_it, dict) and not _nonneg_int(_it.get("supply_amount", 0))]
    if _neg:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": _neg}
    from .engine.calc_vat import invoice_penalties

    # 종류별 분류 (중복 배제용)
    # key kind가 deal에 있으면 value kind들을 0으로 만듦 (제60조2항 후문·9항)
    kind_배제대상_매핑 = {
        "지연발급": ["지연전송", "미전송", "매출처별합계표_미제출", "매출처별합계표_예정분확정제출"],  # 1호 → 3·4호, 9항2호 → 6호
        "미발급": ["지연전송", "미전송", "매출처별합계표_미제출", "매출처별합계표_예정분확정제출", "지연수취"],  # 2호 → 3·4호, 9항3호 → 6·7호 (5호 제외)
        "미발급_종이": ["지연전송", "미전송", "매출처별합계표_미제출", "매출처별합계표_예정분확정제출", "지연수취"],  # 2호 → 3·4호, 9항3호 → 6·7호 (5호 제외)
        "가공": ["매출처별합계표_미제출", "매출처별합계표_예정분확정제출", "지연수취"],  # 3호 → 9항3호 → 6·7호 (5호 제외)
        "지연전송": ["매출처별합계표_미제출", "매출처별합계표_예정분확정제출"],  # 3호 → 9항2호 → 6호
        "미전송": ["매출처별합계표_미제출", "매출처별합계표_예정분확정제출"],  # 4호 → 9항2호 → 6호
    }

    # deal별로 묶어서 계산
    deal_items: dict[str, list] = {}
    for it in items:
        deal = it.get("deal", "")
        if deal not in deal_items:
            deal_items[deal] = []
        deal_items[deal].append(it)

    결과_항목별 = []
    total_penalty = 0

    for deal, deal_list in deal_items.items():
        # deal 안에서 각 kind가 있는지 확인
        kinds_in_deal = {it.get("kind") for it in deal_list}

        for it in deal_list:
            kind = it.get("kind")
            supply_amount = int(it.get("supply_amount", 0))
            supplied_on = it.get("supplied_on")

            # 중복 배제 체크: 이 kind를 배제하는 원인 종류가 deal에 있는지 확인
            배제사유 = None
            for 원인_종류, 배제대상_종류들 in kind_배제대상_매핑.items():
                if 원인_종류 in kinds_in_deal and kind in 배제대상_종류들:
                    if kind == "신용카드매입공제":
                        # ⑤ 신용카드매입공제는 ⑨에 없으므로 배제하지 않음
                        continue
                    배제사유 = f"같은 공급가액에 {원인_종류}가 있어 제60조② 후문·⑨에 따라 배제"
                    break

            if kind not in _BUNDLE_KINDS:
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"kind '{kind}' — 허용값: {', '.join(sorted(_BUNDLE_KINDS))}"]}
            if 배제사유:
                penalty = 0
            elif kind == "가공":
                penalty = K.penalty_fake_invoice(supply_amount, it.get("issued_on") or supplied_on)
            else:
                penalty = invoice_penalties(supply_amount, kind, supplied_on)

            결과_항목별.append({
                "deal": deal,
                "kind": kind,
                "supply_amount": supply_amount,
                "가산세": penalty,
            })
            if 배제사유:
                결과_항목별[-1]["배제사유"] = 배제사유
            total_penalty += penalty

    return _ok({"가산세_합계": total_penalty},
               "부가가치세법 제60조② 후문·⑨",
               계산={"항목별": 결과_항목별},
               산식="같은 거래(deal) 안 중복 가산세 배제 후 합계")


_BUNDLE_KINDS = {"가공", "지연발급", "미발급", "미발급_종이", "지연전송", "미전송", "지연수취",
                 "매출처별합계표_미제출", "매출처별합계표_예정분확정제출", "신용카드매입공제"}


@mcp.tool(annotations=CALC)
@_guard
def assessment_limitation(due_date: Annotated[str, Field(description="법정신고기한(YYYY-MM-DD, 부과할 수 있는 날 = 그 다음 날). 원천징수의무자에게 부과하는 원천징수분은 법정납부기한. 토·일·공휴일이면 국세기본법 제5조제1항으로 다음 날로 미뤄 계산")],
                          case: Annotated[Literal["일반", "무신고", "부정행위"], Field(description="일반(과소신고 등) / 무신고 / 부정행위로 포탈·환급")] = "일반",
                          offshore: Annotated[bool, Field(description="역외거래(국제거래 또는 국외 자산·용역 관련 거래) 여부")] = False,
                          inheritance_gift: Annotated[bool, Field(description="상속세·증여세 여부")] = False,
                          withholding: Annotated[bool, Field(description="원천징수의무자(또는 납세조합)에게 부과하는 원천징수세액이면 True — 기산일이 법정납부기한 다음 날(국세기본법 시행령 제12조의3제2항제1호)")] = False,
                          accrued_on: Annotated[str | None, Field(description="납세의무 성립일(YYYY-MM-DD, 선택) — 역외거래 7년·10년은 2019.1.1. 이후 성립분부터. 법정신고기한이 2019년이고 offshore면 필요(예: 2018년 귀속 소득세는 성립일 2018-12-31)")] = None) -> dict:
    """Statute of limitations: national tax assessment limitation period and expiry date (부과제척기간).
    국세 부과제척기간과 만료일(2020년 이후 부과분 기준 현행 조문). 언제: 어느 과세기간의 세금이든 부과·제척기간이 언제까지인지 역산한다.
입력: 법정신고기한(원천징수분은 법정납부기한, YYYY-MM-DD) → due_date, 부과 성격(일반·무신고·부정행위) → case, 역외거래 여부 → offshore, 상속세·증여세 여부 → inheritance_gift, 원천징수분 → withholding.
기한 특례: 법정신고기한(납부기한)이 토·일·공휴일·대체공휴일·근로자의 날이면 다음 날이 기한(국세기본법 제5조제1항)이라 그다음 날부터 기산하고, 만료일이 토요일·공휴일이면 다음 날 만료(국세기본법 제4조·민법 제161조, 기본통칙 4-0…2). 공휴일표 2016~2027.
결과: 제척기간(년)·법정신고기한(적용)(원천징수분은 법정납부기한(적용))·기산일·만료일(이월 전 역법상 만료일 함께), 근거(국세기본법 제26조의2제1항·제2항·제4항, 시행령 제12조의3, 기한이 미뤄졌으면 제5조제1항, 만료일이 미뤄졌으면 제4조). 일반 5년(역외 7년), 무신고 7년(역외 10년), 부정행위 10년(역외 15년), 상속·증여 10년(부정 등 15년). 역외 7년·10년은 2019.1.1. 이후 납세의무 성립분부터이고 그 전 성립분은 5년·7년(역외 부정행위 15년은 법률 제12848호 부칙 제4조로 2015.1.1. 이후 부과할 수 있는 날이 개시하는 분부터 — 이 도구 범위인 법정신고기한 2016.1.1. 이후분은 모두 15년). 법정신고기한 2016.1.1. 이후만 지원.
경정청구가 있으면 제척기간이 지나도 청구일부터 2개월 안에 경정할 수 있음(제26조의2제6항제3호) — 경정청구 기한은 refund_claim_deadline."""
    try:
        d = _chk.to_date("due_date", due_date)
        acc = _chk.to_date("accrued_on", accrued_on) if accrued_on else None
    except ValueError as e:
        return {"error": f"입력 오류: {e}"}
    if d < date(2016, 1, 1):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"due_date={due_date} — 법정신고기한 2016.1.1. 이후만 지원(그 전 제척기간 조문은 대조하지 않음)"]}
    # 역외거래 가산(일반 7년·무신고 10년)은 2019.1.1. 이후 납세의무 성립분부터(법률 제16097호 부칙 제10조). 그 전 성립분은 일반 5년·무신고 7년,
    # 부정행위는 종전에도 국제거래 15년.
    역외_종전 = False
    if offshore and not inheritance_gift and case != "부정행위":
        if acc is not None:
            역외_종전 = acc < date(2019, 1, 1)
        elif d < date(2019, 1, 1):
            역외_종전 = True
        elif d < date(2020, 1, 1):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["역외거래 7년·10년은 2019.1.1. 이후 납세의무 성립분부터 — 법정신고기한이 2019년이면 성립일에 따라 갈리므로 accrued_on(납세의무 성립일)이 필요"],
                    "허용값": {"accrued_on": "YYYY-MM-DD (예: 2018년 귀속 소득세·12월 결산 법인세 2018-12-31, 2018년 2기 부가가치세 2018-12-31)"}}
    if inheritance_gift: n = 10 if case == "일반" else 15
    else: n = {"일반": (5, 7), "무신고": (7, 10), "부정행위": (10, 15)}[case][1 if (offshore and not 역외_종전) else 0]
    due = DL.roll(d)                                 # 국세기본법 제5조제1항 — 신고·납부 기한
    da = due["날짜"]
    raw_end = DL.add_months(da, 12 * n)              # 기산일(da 다음 날)부터 n년 → 역법상 말일 = da의 n년 뒤 같은 날
    end = DL.roll(raw_end, labor_day=False)          # 민법 제161조(국세기본법 제4조) — 토요일·공휴일이면 다음 날 만료
    기산일 = ("법정납부기한 다음 날(원천징수분, 국세기본법 시행령 제12조의3②1호)" if withholding
             else "법정신고기한 다음 날(국세기본법 시행령 제12조의3①1호)")
    기한명 = "법정납부기한" if withholding else "법정신고기한"   # 원천징수분은 법정납부기한(시행령 제12조의3②1호)
    결과 = {"제척기간(년)": n, f"{기한명}(적용)": DL.fmt(da), "기산일": f"{기산일} — {DL.fmt(da + timedelta(days=1))}",
            "만료일": end["날짜"].isoformat(), "만료일(역법)": DL.fmt(raw_end)}
    판단 = []
    if due["건너뜀"]:
        판단.append({"항목": 기한명, "결론": f"{DL.fmt(d)}은 " + ", ".join(x["사유"] for x in due["건너뜀"]) +
                    f" — 기한은 {DL.fmt(da)}", "근거": "국세기본법 제5조제1항"})
    if end["건너뜀"]:
        판단.append({"항목": "만료일", "결론": f"역법상 만료일 {DL.fmt(raw_end)}이 " + ", ".join(x["사유"] for x in end["건너뜀"]) +
                    f" — {DL.fmt(end['날짜'])} 만료", "근거": "국세기본법 제4조(민법 제161조), 기본통칙 4-0…2"})
    주의 = ["2019.12.31. 개정 전 기간·특례(이월결손금 공제 시 ③, 상증세 안 날부터 1년 ⑤)는 별도 확인 — 원문은 korean-tax-mcp law_article",
          "쟁송·경정청구 특례(제26조의2제6항): 불복 결정·판결 확정일부터 1년(제1호·제5호), 상호합의 종료일부터 1년(제2호), "
          "경정청구(제45조의2제1항·제2항·제5항·제6항)가 있으면 경정청구일부터 2개월(제3호) — 제척기간이 지나도 그 기간 안에는 경정 가능. "
          "경정청구 기한은 refund_claim_deadline"]
    outside = sorted(set(due["표_밖_연도"] + end["표_밖_연도"]))
    if outside:
        주의.append(DL.outside_note(outside))
    if 역외_종전:
        판단.append({"항목": "역외거래", "결론": f"2019.1.1. 전 납세의무 성립분 — 역외거래 가산(7년·10년) 없이 {n}년", "근거": "국세기본법 제26조의2(2018.12.31. 개정 전), 법률 제16097호 부칙 제10조"})
    # 근거: 제척기간 조문 + 기산일(시행령 제12조의3) + 실제로 적용한 기한 특례(제5조①)·만료일 이월(제4조)만
    근거 = "국세기본법 제26조의2" + ("④" if inheritance_gift else ("②" if case != "일반" else "①"))
    if due["건너뜀"]:
        근거 += ", 제5조제1항"
    if end["건너뜀"]:
        근거 += ", 제4조(민법 제161조)"
    근거 += ", 시행령 제12조의3" + ("②1호" if withholding else "①1호")
    out = _ok(결과, 근거, 주의=주의)
    if 판단:
        out["판단"] = 판단
    return out




def _claim_due(tax, due_date, year, fiscal_year_end, period, tax_base_date, sincere_filing, abroad):
    """경정청구 기산 기준이 되는 법정신고기한(기한 특례 적용 전)과 근거·설명."""
    if due_date:
        return _chk.to_date("due_date", due_date), "입력한 법정신고기한(due_date)", "입력값"
    if not tax:
        raise ValueError("due_date(법정신고기한) 또는 tax(세목)와 그 기간(year·fiscal_year_end·period·tax_base_date)이 필요")
    if tax == "법인세":
        if fiscal_year_end:
            fe = _chk.to_date("fiscal_year_end", fiscal_year_end)
        elif year:
            fe = date(year, 12, 31)
        else:
            raise ValueError("법인세는 fiscal_year_end(사업연도 종료일) 또는 year(12월 결산 사업연도)가 필요")
        m = 4 if sincere_filing else 3
        return (DL.month_end_plus(fe, m), f"사업연도 종료일 {fe.isoformat()}이 속하는 달의 말일부터 {m}개월"
                + (" (성실신고확인서 제출)" if sincere_filing else ""), "법인세법 제60조제1항")
    if tax == "소득세":
        if not year:
            raise ValueError("소득세는 year(귀속연도)가 필요")
        if sincere_filing:
            return date(year + 1, 6, 30), f"{year}년 귀속 — 다음 연도 6월 30일(성실신고확인대상사업자)", "소득세법 제70조의2제2항"
        return date(year + 1, 5, 31), f"{year}년 귀속 — 다음 연도 5월 31일(종합소득·양도소득 확정신고)", "소득세법 제70조제1항·제110조제1항"
    if tax == "부가가치세":
        mt = re.fullmatch(r"\s*(\d{4})\s*-\s*([12])\s*", period or "")
        if not mt:
            raise ValueError(f"period={period!r} — 부가가치세는 과세기간 'YYYY-1' 또는 'YYYY-2'가 필요")
        y, h = int(mt[1]), int(mt[2])
        due = date(y, 7, 25) if h == 1 else date(y + 1, 1, 25)
        return due, f"{y}년 제{h}기 — 과세기간이 끝난 후 25일(확정신고)", "부가가치세법 제49조제1항"
    if tax in ("상속세", "증여세"):
        if not tax_base_date:
            raise ValueError(f"{tax}는 tax_base_date({'상속개시일' if tax == '상속세' else '증여받은 날'})가 필요")
        b = _chk.to_date("tax_base_date", tax_base_date)
        if tax == "상속세":
            m = 9 if abroad else 6
            return (DL.month_end_plus(b, m), f"상속개시일 {b.isoformat()}이 속하는 달의 말일부터 {m}개월" + (" (외국 주소)" if abroad else ""),
                    "상속세 및 증여세법 제67조" + ("제4항" if abroad else "제1항"))
        return DL.month_end_plus(b, 3), f"증여받은 날 {b.isoformat()}이 속하는 달의 말일부터 3개월", "상속세 및 증여세법 제68조제1항"
    if tax == "원천징수":
        if not year:
            raise ValueError("원천징수는 due_date(연말정산세액·원천징수세액의 납부기한) 또는 year(연말정산 귀속연도)가 필요")
        return (date(year + 1, 3, 10), f"{year}년 귀속 연말정산 — 2월분 급여 지급 다음 달 10일(반기납부 등은 due_date로)",
                "국세기본법 제45조의2제5항(납부기한 기준), 소득세법 제128조제1항·제137조")
    if tax == "종합부동산세":
        if not year:
            raise ValueError("종합부동산세는 year(과세기준일이 속한 연도)가 필요")
        return date(year, 12, 15), f"{year}년 — 납부기간 12월 1일~12월 15일", "국세기본법 제45조의2제6항(납부기한 기준), 종합부동산세법 제16조"
    raise ValueError(f"tax={tax!r} — 지원하지 않는 세목")


class NationalTaxRefundPayment(BaseModel):
    paid_on: Annotated[str, Field(description="납부일 YYYY-MM-DD. 중간예납·원천징수분은 해당 세목의 법정신고기한 만료일")]
    amount: Annotated[int, Field(gt=0, strict=True, description="납부액(원)")]


@mcp.tool(annotations=CALC)
@_guard
def national_tax_refund_interest(
    refund_amount: Annotated[int, Field(gt=0, strict=True, description="가산금을 제외한 국세환급금(원)")],
    payments: Annotated[list[NationalTaxRefundPayment], Field(min_length=1, description="같은 국세의 납부 내역. 일시납은 한 건, 분할납부는 각 건을 입력")],
    end_date: Annotated[str, Field(description="충당일 또는 지급결정일 YYYY-MM-DD. 국세기본법 제51조제8항에 따른 충당은 지급결정일")],
) -> dict:
    """National tax refund interest by effective rate period (국세환급가산금).
    언제: 착오·이중납부 및 납부 후 경정·취소로 발생한 환급에 기본이율을 적용할 때.
    입력: 환급 원금은 refund_amount, 납부일·납부액 목록은 payments, 충당일 또는 지급결정일은 end_date.
    마지막 납부부터 환급 원금을 배정하고, 각 납부일 다음 날부터 종료일까지 이율 구간별로 계산한다.
    이율표 범위는 2023-03-20~2026-12-31이다. 시행령 제43조의3제2항 단서의 가중이율,
    제1항제2호~제4호의 별도 기산일, 국세기본법 제52조제3항의 가산 제외 판정은 이 도구의 적용 범위 밖이다.
    """
    from .engine import calc_refund_interest

    result = calc_refund_interest.national_tax_refund_interest(
        refund_amount,
        [(_chk.to_date("paid_on", payment.paid_on), payment.amount) for payment in payments],
        _chk.to_date("end_date", end_date),
    )
    return _ok(result, " / ".join(calc_refund_interest.BASIS))


@mcp.tool(annotations=CALC)
@_guard
def refund_claim_deadline(kind: Annotated[Literal["통상", "후발적", "증액경정"],
                                          Field(description="통상 = 법정신고기한이 지난 후 5년(제45조의2제1항 본문) / 후발적 = 사유가 발생한 것을 안 날부터 3개월(제2항) / "
                                                            "증액경정 = 결정·경정으로 증가된 세액, 처분이 있음을 안 날(통지를 받은 날)부터 3개월(2024년까지 안 날은 90일, 제1항 단서)")] = "통상",
                          tax: Annotated[Literal["", "법인세", "소득세", "부가가치세", "상속세", "증여세", "원천징수", "종합부동산세"], Field(description="세목 — 법정신고기한을 직접 주지 않을 때 기간으로 계산(법인세·소득세·부가가치세·상속세·증여세·원천징수·종합부동산세)")] = "",
                          due_date: Annotated[str, Field(description="법정신고기한(YYYY-MM-DD, 법령상 날짜 — 토·일·공휴일이면 도구가 다음 날로 미룸). 원천징수는 납부기한, 종합부동산세는 납부기한. 주면 tax·year 등보다 우선")] = "",
                          year: Annotated[int | None, Field(description="법인세: 12월 결산 사업연도 / 소득세: 귀속연도 / 원천징수: 연말정산 귀속연도 / 종합부동산세: 과세연도", ge=2010, le=2030)] = None,
                          fiscal_year_end: Annotated[str, Field(description="법인세 사업연도 종료일(YYYY-MM-DD) — 12월 결산이 아니면")] = "",
                          period: Annotated[str, Field(description="부가가치세 과세기간 'YYYY-1' 또는 'YYYY-2'(확정신고 기준)")] = "",
                          tax_base_date: Annotated[str, Field(description="상속세: 상속개시일 / 증여세: 증여받은 날(YYYY-MM-DD)")] = "",
                          event_date: Annotated[str, Field(description="후발적: 사유가 발생한 것을 안 날(판결 확정을 안 날 등) / 증액경정: 처분이 있음을 안 날(통지를 받은 날). YYYY-MM-DD")] = "",
                          sincere_filing: Annotated[bool, Field(description="성실신고확인서 제출(법인세 4개월, 소득세 6월 30일)")] = False,
                          abroad: Annotated[bool, Field(description="상속세: 피상속인이나 상속인이 외국에 주소(신고기한 9개월)")] = False) -> dict:
    """Refund claim deadline: request for rectification, 5-year and 3-month subsequent claims (경정청구).
    경정청구 기한(국세기본법 제45조의2) — 통상 5년·후발적 3개월·증액경정분 3개월, 기한 특례(제5조제1항) 반영. 언제: '경정청구 언제까지 할 수 있나', 경정청구기간 계산, 후발적 경정청구 기한.
입력: 청구 종류 → kind, 법정신고기한 → due_date(또는 세목 → tax와 기간 → year·fiscal_year_end·period·tax_base_date), 사유를 안 날·통지받은 날 → event_date, 성실신고확인 → sincere_filing, 상속 외국 주소 → abroad.
계산: 법정신고기한이 토·일·공휴일·대체공휴일·근로자의 날(노동절)이면 다음 날이 기한(제5조제1항) → 그 기한이 지난 후 5년(민법 제157조·제159조·제160조, 국세기본법 제4조: 기한의 5년 뒤 같은 날, 없으면 그 달 말일) → 그 날이 다시 토·일·공휴일이면 다음 날.
  후발적은 안 날의 3개월 뒤 같은 날(제2항, 통상 기간과 별개), 증액경정은 통지받은 날의 3개월 뒤 같은 날(법정신고기한 후 5년 한도). 2024.12.31. 개정(2025.1.1. 시행) 전 증액경정분은 90일 — 시행 당시 3개월이 지나지 않았으면 3개월(부칙 제6조제1항).
공휴일표: 2016~2027(법정공휴일·대체공휴일·선거일·임시공휴일, data/kr_holidays.json). 표 밖의 해는 토·일·고정 공휴일만 보고 결과에 '확인하지 못함'으로 표시.
결과: 경정청구_기한·요일, 법정신고기한(법령상·적용·건너뛴 날), 기간_말일, 판정·근거. 원천징수(제45조의2제5항)는 납부기한, 종합부동산세(제6항)는 납부기한 기준.
지원하지 않음: 2016년 전 사유·통지, 종전 3년 청구기간이 2015.1.1. 전에 끝난 분(법정신고기한이 대체로 2011년 이전 — 부칙 제7조제2항에 따라 종전 규정, 입력 오류로 돌려줌), 후발적 2개월 경과조치. 사유가 후발적 사유(제2항 각 호, 시행령 제25조의2)에 해당하는지는 판단하지 않음."""
    try:
        ev = _chk.to_date("event_date", event_date) if event_date else None
        if kind in ("후발적", "증액경정") and ev is None:
            raise ValueError(f"kind={kind!r}는 event_date(" + ("사유가 발생한 것을 안 날" if kind == "후발적" else "처분 통지를 받은 날") + ")가 필요")
        if ev is not None and ev < date(2016, 1, 1):
            raise ValueError(f"event_date={event_date} — 2016년 전 사유·통지는 지원하지 않음(2015.12.15. 개정 부칙 경과조치 확인)")
        have_due = bool(due_date or tax)
        if kind in ("통상", "증액경정") and not have_due:
            raise ValueError("due_date(법정신고기한) 또는 tax(세목)와 그 기간이 필요 — 증액경정분도 법정신고기한 후 5년 한도를 봐야 함")
        due_raw = basis_due = how_due = None
        if have_due:
            due_raw, how_due, basis_due = _claim_due(tax, due_date, year, fiscal_year_end, period, tax_base_date, sincere_filing, abroad)
            # 2014.12.23. 개정(3년 → 5년, 2015.1.1. 시행) 부칙 제7조제2항: 시행 전에 종전 3년 청구기간이 지난 분은 종전 규정
            if kind in ("통상", "증액경정"):
                _old_end = DL.roll(DL.add_months(DL.roll(due_raw)["날짜"], 36))["날짜"]
                if _old_end < date(2015, 1, 1):
                    raise ValueError(f"법정신고기한 {due_raw.isoformat()} — 종전 규정(법정신고기한이 지난 후 3년)의 청구기간이 {_old_end.isoformat()}에 끝나 "
                                     "2015.1.1. 시행 5년 규정을 적용하지 않음(국세기본법 부칙 법률 제12848호 제7조제2항). 이 도구는 5년 규정 적용분만 계산")
    except ValueError as e:
        return {"error": f"입력 오류: {e}"}

    근거 = ["국세기본법 제45조의2" + {"통상": "제1항 본문", "후발적": "제2항", "증액경정": "제1항 단서"}[kind], "제5조제1항(기한의 특례)", "제4조(기간 계산 — 민법 제157조·제159조·제160조)"]
    산식, 판단, outside = [], [], []
    결과: dict = {"청구_종류": kind}
    ordinary = None
    if due_raw is not None:
        due = DL.roll(due_raw)
        outside += due["표_밖_연도"]
        da = due["날짜"]
        결과["법정신고기한"] = {"법령상": DL.fmt(due_raw), "적용": DL.fmt(da), "건너뛴 날": due["건너뜀"], "계산": how_due, "근거": basis_due}
        five_raw = DL.add_months(da, 60)
        five = DL.roll(five_raw)
        outside += five["표_밖_연도"]
        ordinary = {"말일": five_raw, "기한": five}
        산식.append(f"법정신고기한 {DL.fmt(due_raw)}" + (f" → 기한 특례 {DL.fmt(da)}" if due["건너뜀"] else "") + f" ({how_due}, {basis_due})")
        if due["건너뜀"]:
            판단.append({"항목": "법정신고기한", "결론": f"{DL.fmt(due_raw)}은 " + ", ".join(x["사유"] for x in due["건너뜀"]) + f" — 기한은 {DL.fmt(da)}",
                       "근거": "국세기본법 제5조제1항"})

    if kind == "통상":
        end_raw, end = ordinary["말일"], ordinary["기한"]
        산식.append(f"법정신고기한 {DL.fmt(da)}이 지난 후 5년 → {DL.fmt(end_raw)}" + (f" → 기한 특례 {DL.fmt(end['날짜'])}" if end["건너뜀"] else ""))
        결과["적용_기간"] = "5년"
        판정 = f"법정신고기한({DL.fmt(da)})이 지난 후 5년 — {DL.fmt(end['날짜'])}까지"
    elif kind == "후발적":
        end_raw = DL.add_months(ev, 3)
        end = DL.roll(end_raw)
        산식.append(f"사유가 발생한 것을 안 날 {DL.fmt(ev)}부터 3개월 → {DL.fmt(end_raw)}" + (f" → 기한 특례 {DL.fmt(end['날짜'])}" if end["건너뜀"] else ""))
        결과["적용_기간"] = "3개월"
        판정 = f"안 날({DL.fmt(ev)})부터 3개월 — {DL.fmt(end['날짜'])}까지(통상 5년 기간과 별개)"
        if ordinary:
            결과["통상_경정청구_기한"] = ordinary["기한"]["날짜"].isoformat()
            판단.append({"항목": "통상 경정청구", "결론": f"제1항 사유(신고한 세액이 과다 등)라면 통상 기한 {DL.fmt(ordinary['기한']['날짜'])}까지도 청구 가능 — 둘 중 늦은 날까지",
                       "근거": "국세기본법 제45조의2제1항·제2항"})
        판단.append({"항목": "후발적 사유", "결론": "판결 등으로 다른 것으로 확정, 귀속 변경 결정, 상호합의, 연동 세목·과세기간 증액, 시행령 제25조의2 사유 — 해당 여부는 사실관계로 판단(도구는 기한만 계산)",
                   "근거": "국세기본법 제45조의2제2항 각 호, 시행령 제25조의2"})
    else:  # 증액경정
        new_rule = DL.add_months(ev, 3) >= date(2025, 1, 1)
        if new_rule:
            end_raw = DL.add_months(ev, 3)
            결과["적용_기간"] = "3개월"
            산식.append(f"처분 통지를 받은 날 {DL.fmt(ev)}부터 3개월 → {DL.fmt(end_raw)}")
            if ev < date(2025, 1, 1):
                근거.append("법률 제20611호 부칙 제6조제1항")
                판단.append({"항목": "개정 적용", "결론": "2025.1.1. 시행 당시 안 날부터 3개월이 지나지 않아 개정 규정(3개월) 적용",
                           "근거": "국세기본법 부칙(법률 제20611호, 2024.12.31.) 제6조제1항"})
        else:
            end_raw = ev + timedelta(days=90)
            결과["적용_기간"] = "90일"
            산식.append(f"처분 통지를 받은 날 {DL.fmt(ev)}부터 90일 → {DL.fmt(end_raw)} (2024.12.31. 개정 전)")
            근거.append("제45조의2제1항 단서(2024.12.31. 개정 전 90일)")
        end = DL.roll(end_raw)
        cap = ordinary["기한"]
        capped = cap["날짜"] < end["날짜"]
        if end["건너뜀"]:
            산식.append(f"기한 특례 → {DL.fmt(end['날짜'])}")
        if capped:
            산식.append(f"법정신고기한이 지난 후 5년 한도 {DL.fmt(cap['날짜'])} → 그날까지")
            end = cap
            end_raw = ordinary["말일"]
        판정 = (f"증가된 세액분 — 통지받은 날({DL.fmt(ev)})부터 {결과['적용_기간']}" + (", 법정신고기한 후 5년 한도" if capped else "") +
              f" — {DL.fmt(end['날짜'])}까지")
        판단.append({"항목": "대상", "결론": "결정·경정으로 증가된 과세표준·세액분만 — 당초 신고분은 통상 5년", "근거": "국세기본법 제45조의2제1항"})
    outside += end["표_밖_연도"]
    if end["건너뜀"]:
        판단.append({"항목": "기간 말일", "결론": f"{DL.fmt(end_raw)}은 " + ", ".join(x["사유"] for x in end["건너뜀"]) + f" — 기한은 {DL.fmt(end['날짜'])}",
                   "근거": "국세기본법 제5조제1항"})
    결과.update({"경정청구_기한": end["날짜"].isoformat(), "요일": "월화수목금토일"[end["날짜"].weekday()],
               "기간_말일": DL.fmt(end_raw), "건너뛴 날": end["건너뜀"], "판정": 판정})
    주의 = ["경정청구가 있으면 과세관청은 부과제척기간이 지나도 경정청구일부터 2개월 안에 경정할 수 있음(국세기본법 제26조의2제6항제3호) — 제척기간은 assessment_limitation",
          "기한 특례는 국세정보통신망 장애(제5조제3항)·천재지변 기한 연장(제6조)을 반영하지 않음"]
    outside = sorted(set(outside))
    if outside:
        주의.insert(0, DL.outside_note(outside))
    out = _ok(결과, ", ".join(근거), 산식=산식, 주의=주의)
    out["판단"] = 판단
    return out


@mcp.tool(annotations=CALC)
@_guard
def income_tax(base: Annotated[int, Field(description="종합소득 과세표준(원)")], year: YEAR) -> dict:
    """Individual global income tax calculated tax amount by tax year rate table (종합소득세).
    종합소득세 산출세액(귀속연도 세율표). 언제: 종합소득 과세표준이 정해지면 그에 대한 산출세액을 구한다(근로·사업·기타·이자·배당 등 종합과세 대상).
입력: 종합소득 과세표준(원) → base, 귀속연도(2016~2026) → year.
결과: 산출세액, 근거(소득세법 제55조). Comprehensive income tax on a tax base (year-specific rate table)."""
    return _ok({"산출세액": I.income_tax(base, year)}, "소득세법 제55조")


@mcp.tool(annotations=CALC)
@_guard
def withholding_tax(kind: Annotated[str, Field(description="소득 종류: 이자·배당·비영업대금·사업·기타·봉사료·일용·비실명·외국인직업운동가·온투업이자")],
                    amount: WON, year: Annotated[int, Field(description="지급연도(2016~2026)")] = 2025,
                    contract_over_3_years: Annotated[bool, Field(description="외국인직업운동가의 프로스포츠구단 계약기간이 3년을 넘는지 — 2019~2024년 지급분은 3년 이하 계약만 20%, 넘으면 3%. 2025년부터는 계약기간과 무관하게 20%")] = False,
                    paid_date: Annotated[str | None, Field(description="지급일(YYYY-MM-DD, 선택) — 소액부징수(제86조) 사업소득 예외는 2024.7.1. 이후 지급분부터라 2024년 사업소득이면 필요")] = None,
                    continuous_personal_service: Annotated[bool, Field(description="사업소득이 「부가가치세법」 제26조제1항제15호 인적용역을 계속적·반복적으로 공급하고 받은 대가인지 — 2024.7.1. 이후 지급분은 1천원 미만이어도 징수(제86조제1호, 시행령 제149조의3). 기본 False")] = False) -> dict:
    """Domestic withholding tax amount on interest, dividends, business and other income (원천징수세액).
    국내 원천징수세액(소득세분). 언제: 이자·배당·사업·기타소득 등을 지급할 때 원천징수할 소득세액을 구한다.
입력: 소득 종류(이자·배당·비영업대금·사업·기타·봉사료·일용·비실명·외국인직업운동가·온투업이자) → kind, 지급액(원) → amount, 지급연도(2016~2026) → year, 외국인직업운동가 계약기간 3년 초과 여부 → contract_over_3_years, 지급일(선택) → paid_date, 부가가치세법 제26조제1항제15호 인적용역 계속·반복 공급 대가 여부 → continuous_personal_service.
소액부징수(제86조제1호): 원천징수세액 1천원 미만이면 징수하지 않음 — 이자소득은 제외(2016~2026 같음), 2024.7.1. 이후 지급하는 부가가치세법 제26조제1항제15호 인적용역 계속·반복 공급 사업소득도 제외(법률 제19933호 부칙).
연도: 비실명 38%(~2017)·40%(2018)·42%(2019~2022)·45%(2023~), 외국인직업운동가 3%(~2018)·20%(2019~2024는 계약기간 3년 이하만, 2025~ 제한 없음), 온투업이자 25%(~2019)·14%(2020~).
결과: 원천징수세액·적용 세율, 근거(소득세법 제129조). 지방소득세 10% 별도. 비거주자·외국법인은 nonresident_withholding 사용. 국내 withholding tax (소득세분) on interest, dividends, business income, etc."""
    if paid_date:   # year는 지급연도 — 지급일과 다른 해면 같은 사실을 두 값으로 다르게 준 것(0.59.1)
        _pd = _chk.to_date("paid_date", paid_date)
        _chk.need(_pd.year == year, f"paid_date={paid_date} — 지급일의 연도가 지급연도 year={year}와 다름. year에는 지급일이 속하는 연도를 넣으세요")
    if kind.strip() == "외국인직업운동가" and contract_over_3_years and 2019 <= year <= 2024:
        # 소득세법 제129조①3호 단서: 2019~2024년 "계약기간이 3년 이하인 경우로 한정" → 3년 초과 계약은 사업소득 3%. 2025.1.1. 한정 삭제(법률 제20615호, 부칙 제13조).
        out = _ok({"원천징수세액": I.withholding_tax("사업", amount, year), "세율": I.withholding_rate("사업", year)}, "소득세법 제129조①3호 본문",
                  주의="지방소득세(소득세의 10%) 별도. 비거주자는 조세조약 제한세율 확인(korean-tax-mcp treaty_withholding_rates)")
        out["판단"] = [{"항목": "외국인 직업운동가", "결론": "계약기간 3년 초과 — 20% 특례 대상 아님(2019~2024년 지급분은 3년 이하 계약만), 사업소득 3%",
                       "근거": "소득세법 제129조①3호 단서(2024.12.31. 개정 전)"}]
        return _wh_small(out, "사업", year, paid_date, continuous_personal_service)
    out = _ok({"원천징수세액": I.withholding_tax(kind, amount, year), "세율": I.withholding_rate(kind, year)}, "소득세법 제129조",
              주의="지방소득세(소득세의 10%) 별도. 비거주자는 조세조약 제한세율 확인(korean-tax-mcp treaty_withholding_rates)")
    if kind.strip() == "외국인직업운동가" and 2019 <= year <= 2024:
        out["판단"] = [{"항목": "외국인 직업운동가", "결론": "20%는 계약기간 3년 이하인 경우(2019~2024년 지급분). 3년 초과 계약이면 contract_over_3_years=True",
                       "근거": "소득세법 제129조①3호 단서(2024.12.31. 개정 전)"}]
    return _wh_small(out, I.WITHHOLDING_ALIASES.get(kind.strip(), kind.strip()), year, paid_date, continuous_personal_service)


_WH_이자류 = ("이자", "비영업대금", "온투업이자")   # 제127조①1호 이자소득 — 소액부징수 제외(2016~2026 같은 문언)
_WH_소액부징수_사업예외일 = date(2024, 7, 1)          # 법률 제19933호 부칙: 제86조제1호 개정규정은 2024.7.1. 이후 지급하는 소득부터


def _wh_small(out: dict, kind: str, year: int, paid_date, cps: bool) -> dict:
    """소득세법 제86조제1호 소액부징수 — 원천징수세액 1천원 미만이면 징수하지 않음(이자소득·2024.7.1. 이후 지급 인적용역 사업소득 제외)."""
    if "error" in out:
        return out
    out.setdefault("끝수", "원천징수세액은 한 소득자·한 번 지급분을 납부하는 금액이라 10원 미만 버림 — " + _WH_ROUNDING_BASIS + ". 여러 건을 한꺼번에 지급하면 소득자별로 더한 뒤 버림")
    tax = out["결과"]["원천징수세액"]
    if not 0 < tax < 1_000:
        return out
    판단 = out.setdefault("판단", [])
    근거 = "소득세법 제86조제1호"
    if kind in _WH_이자류:
        판단.append({"항목": "소액부징수", "결론": f"원천징수세액 {tax:,}원 < 1천원이지만 이자소득은 소액부징수 제외 — 징수", "근거": 근거 + " 괄호(제127조①1호 이자소득 제외)"})
        return out
    if kind == "비실명":
        판단.append({"항목": "소액부징수", "결론": f"원천징수세액 {tax:,}원 < 1천원 — 비실명 이자면 징수(이자소득 제외), 비실명 배당이면 징수하지 않음. 소득 종류를 확인", "근거": 근거})
        return out
    if kind == "사업" and cps:
        if paid_date:
            try:
                d = date.fromisoformat(str(paid_date)[:10])
            except ValueError:
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"paid_date={paid_date!r} — 지급일을 YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)"]}
            예외 = d >= _WH_소액부징수_사업예외일
        elif year == _WH_소액부징수_사업예외일.year:
            판단.append({"항목": "소액부징수", "결론": f"원천징수세액 {tax:,}원 < 1천원 — 인적용역 계속·반복 공급 사업소득은 2024.7.1. 이후 지급분부터 징수(그 전은 부징수). paid_date를 넣어 다시 계산 — 지금 값은 징수로 둠",
                         "근거": 근거 + ", 시행령 제149조의3, 법률 제19933호 부칙"})
            return out
        else:
            예외 = year > _WH_소액부징수_사업예외일.year
        if 예외:
            판단.append({"항목": "소액부징수", "결론": f"원천징수세액 {tax:,}원 < 1천원이지만 부가법 제26조①15호 인적용역을 계속·반복 공급하고 받은 사업소득(2024.7.1. 이후 지급분)은 소액부징수 제외 — 징수",
                         "근거": 근거 + ", 시행령 제149조의3, 법률 제19933호 부칙"})
            return out
    out["결과"]["원천징수세액"] = 0
    판단.append({"항목": "소액부징수", "결론": f"원천징수세액 {tax:,}원 < 1천원 — 징수하지 않음(0원)"
                 + (" — 부가법 제26조①15호 인적용역 계속·반복 공급 대가로서 2024.7.1. 이후 지급분이면 징수(continuous_personal_service=true)" if kind == "사업" and not cps and year >= 2024 else ""),
                 "근거": 근거})
    return out


@mcp.tool(annotations=CALC)
@_guard
def nonresident_withholding(income_kind: Annotated[Literal["이자", "배당", "사용료", "인적용역", "기타"],
                                                   Field(description="소득 종류(비거주자·외국법인 국내원천) — 이자·배당·사용료·인적용역·기타")],
                            amount: WON,
                            recipient_type: Annotated[Literal["개인", "법인"], Field(description="수취인 구분 — 개인(비거주자) / 법인(외국법인)")],
                            residence_country: Annotated[str, Field(description="거주지국(ISO 2자 코드 또는 국명)")],
                            treaty_rate: Annotated[float | None, Field(description="조세조약 제한세율(소수, 예: 0.15 = 15%) — korean-tax-mcp treaty_withholding_rates로 확인한 값. 생략 시 국내세율로 계산하고 쟁점에 제한세율 확인 안내")] = None,
                            bond_interest: Annotated[bool, Field(description="채권 이자 여부 — 이자 소득에서만 의미, 특례 적용 필요 시 별도 확인")] = False,
                            related_party: Annotated[bool, Field(description="수취인이 국외지배주주일 가능성 — 이자 소득에서 과소자본 쟁점 표시 시 사용")] = False,
                            treaty_includes_local_tax: Annotated[bool | None, Field(description="조세조약의 대상조세 조문에 한국 지방소득세(주민세)가 포함되는지(조문 번호는 조약마다 다름 — 한미 조약은 제1조). 생략 시 내장 표(일본·중국·독일·영국·프랑스·싱가포르·네덜란드·캐나다·호주·베트남 포함, 미국 미포함), 표에 없으면 미포함으로 계산하고 확인 표시")] = None,
                            service_location: Annotated[Literal["국내", "국외"] | None, Field(description="인적용역 제공 장소 — 인적용역 소득에서만 의미, '국내'면 20%, '국외'면 국내원천소득 아님(0%), None이면 현행(20%+쟁점)")] = None,
                            year: Annotated[int | None, Field(description="지급 연도(2016~2026) — 세율은 같고 근거 조문의 호만 달라짐: 2018년까지 이자·배당·사용료·기타는 제1항제3호, 인적용역은 제2호. 생략하면 현행 호")] = None,
                            net_of_tax: Annotated[bool, Field(description="순액(세금부담) 약정 — true면 amount를 '국내 세법에 의한 제세를 공제한 금액'으로 약정한 순액으로 보고 과세표준 = 약정액 ÷ (1 − 원천징수세율)로 역산(법인세법 기본통칙 98-0…2)")] = False,
                            payer_bears_local_tax: Annotated[bool, Field(description="순액 약정에서 지급자가 지방소득세까지 부담 — true면 세율에 지방소득세분(국세분의 10%)을 더해 역산(유추 — 국이22601-403 요지에서 추론). true면 net_of_tax도 true로 봄")] = False,
                            treaty_covered_taxes_article: Annotated[str | None, Field(description="근거 문구에 쓸 조약 대상조세 조문 번호(예: '제2조') — 조문 MCP tax_treaty로 확인한 값. 생략하면 확인된 나라(미국 제1조)만 번호를 쓰고 그 밖은 번호 없이 표기")] = None) -> dict:
    """Nonresident withholding tax on Korean-source income of nonresidents and foreign corporations, with net-of-tax gross-up; amounts only, so check characterization and treaty eligibility first with korean-tax-mcp royalty_withholding_guide, treaty_withholding_rates and tax_treaty (비거주자 원천징수).
    비거주자·외국법인 국내원천소득 원천징수(소득세법 제156조 / 법인세법 제98조). 요건·소득구분·조약 적용 판단은 korean-tax-mcp royalty_withholding_guide(사용료)·treaty_withholding_rates·tax_treaty로 먼저 확인 — 이 도구는 주어진 세율·사실로 금액만 계산. 언제: 비거주자·외국법인에 이자·배당·사용료·인적용역·기타 소득을 지급할 때 원천징수세액을 구할 때, 세금 공제 후 금액을 지급하는 순액 약정의 과세표준을 역산할 때.
입력: 소득 종류(이자·배당·사용료·인적용역·기타) → income_kind, 지급액(원) → amount, 수취인 구분(개인/법인) → recipient_type, 거주지국(ISO 2자 또는 국명) → residence_country, 조세조약 제한세율(소수) → treaty_rate, 채권 이자 여부 → bond_interest, 국외지배주주 가능성 → related_party, 조약 대상조세의 지방소득세 포함 여부 → treaty_includes_local_tax, 인적용역 제공 장소 → service_location, 지급 연도 → year, 순액 약정 여부 → net_of_tax, 지방소득세까지 지급자 부담 → payer_bears_local_tax, 조약 대상조세 조문 번호 → treaty_covered_taxes_article.
순액 약정: net_of_tax=true면 과세표준 = 약정 순액 ÷ (1 − 원천징수세율)(법인세법 기본통칙 98-0…2). 예: 순액 1억 원·15% → 과세표준 117,647,058원. payer_bears_local_tax=true면 세율에 지방소득세분을 더함(15% → 16.5%, 과세표준 119,760,479원 — 유추). 과세표준은 원 미만 버림, 세액은 마지막에만 절사.
쟁점: 첫 줄은 조문 MCP 안내, 이어서 금액을 바꾸는 사실을 한 줄씩(사용료: 국내 미등록 특허, 소득 구분·세율, 조약 적용 절차, 납부·신고 기한, 정상가격, 다른 세목, 순액 약정). treaty_rate가 없으면 국내세율로 계산하고 제한세율 상한은 korean-tax-mcp treaty_withholding_rates로 확인하라고 안내.
연도: 국내세율(20%, 채권이자 14%)은 2016~2026 같음. 근거 호는 2018.12.31. 개정(2019.1.1. 시행)으로 바뀜 — 2018년까지 제1항제3호(이자·배당·사용료·기타)·제2호(인적용역), 2019년부터 제1호·제2호·제6호·제4호·제8호.
결과: 원천징수세액·지방소득세·적용 세율·국내세율, 근거(개인 소득세법 제156조 / 법인 법인세법 제98조). 적용세율 = min(국내세율, 조약 제한세율), 지방소득세는 원천징수세액의 10% 별도.
  수취인_송금액 = 수취인 부담이면 지급액 − 합계, 순액 약정이면 약정 순액(지방소득세를 수취인이 부담하면 약정 순액 − 지방소득세). 순액 약정에서 과세표준 − 합계는 끝수(과세표준 원 미만·세액 10원 미만 버림) 때문에 약정 순액과 몇 원 다름 — 그 차이는 끝수_차이·끝수_설명에 따로 내며, 송금액으로 쓰는 값은 수취인_송금액.
  인적용역 service_location='국외' → 국내원천소득 아님(소득세법 제119조6호·법인세법 제93조6호), 적용세율 0.
  인적용역 service_location='국내' → 현행 20%. None이면 현행(20%+쟁점 표시).
  service_location은 인적용역 소득에서만 의미, 그 외 소득에는 무시. Non-resident/foreign corporation withholding tax on Korean-source income."""
    _e = _range_err(("year", year))
    if _e: return _e
    if treaty_rate is not None and not (0 <= treaty_rate <= 1):
        hint = f" — {_num_text(treaty_rate, 6)}%라면 {_num_text(treaty_rate / 100, 6)}" if 1 < treaty_rate <= 100 else ""
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"treaty_rate={_num_text(treaty_rate, 6)} — 조세조약 제한세율은 0~1 소수로 넣으세요(예: 15%면 0.15){hint}. "
                         "퍼센트 숫자를 소수로 바꾸거나 국내세율로 대신 계산하지 않음"]}
    r = I.nonresident_withholding(income_kind, amount, recipient_type, residence_country, treaty_rate, bond_interest, related_party,
                                  treaty_includes_local_tax, service_location, year, net_of_tax, payer_bears_local_tax,
                                  treaty_covered_taxes_article)
    top = ("쟁점", "판단", "한계")      # 결과 밖 최상위로 내보내는 키
    extra = {k: r[k] for k in top[1:] if r.get(k)}
    return _ok({k: v for k, v in r.items() if k not in top}, r["근거"], 쟁점=r["쟁점"], **extra)


@mcp.tool(annotations=CALC)
@_guard
def nonresident_capital_gains_withholding(
        seller_type: Annotated[Literal["개인", "법인"], Field(description="양도자 — 개인(비거주자) / 법인(외국법인)")],
        asset_kind: Annotated[Literal["부동산등", "주식", "기타유가증권"], Field(description="양도 자산 — 부동산등(국내 토지·건물·부동산 권리·비상장 부동산주식등: 소득세법 제119조제9호·법인세법 제93조제7호), 주식(상장 부동산주식등 포함: 제119조제11호·제93조제9호), 기타유가증권(채권 등)")],
        year: Annotated[int, Field(description="지급 연도(2016~2026) — 2018년까지는 원천징수 근거가 제1항제4호·제5호, 2019년부터 제5호·제7호", ge=2016, le=2026)],
        gross_price: Annotated[int, Field(ge=0, description="지급금액(양도가액, 원)")],
        acquisition_cost: Annotated[int | None, Field(ge=0, description="확인되는 취득가액(원) — 확인되면 지급금액 10%와 양도차익 20% 중 적은 금액. 확인되지 않으면 비움")] = None,
        transfer_expenses: Annotated[int, Field(ge=0, description="확인되는 양도비용(원) — acquisition_cost와 함께")] = 0,
        normal_price: Annotated[int | None, Field(ge=0, description="국내사업장 없는 양도자의 특수관계인 간 저가 유가증권 거래일 때 정상가격(원) — 지급금액 대신 씀(소득세법 제126조제6항·법인세법 제92조제2항제2호)")] = None,
        payer_is_individual: Annotated[bool, Field(description="부동산등 양수자(지급자)가 개인(거주자·비거주자)이면 true — 원천징수의무 없음")] = False,
        attributable_to_pe: Annotated[bool, Field(description="양도소득이 양도자의 국내사업장에 실질적으로 관련·귀속되면 true — 원천징수 대상 아님")] = False,
        has_domestic_pe: Annotated[bool, Field(description="양도자에게 국내사업장이 있음 — 외국법인 상장주식 25% 미만 제외 판단과 정상가격 요건에 씀")] = False,
        listed_via_exchange: Annotated[bool, Field(description="상장주식을 증권시장을 통해 양도(자본시장법 제78조 중개 포함)")] = False,
        max_ownership_ratio: Annotated[float | None, Field(ge=0, le=1, description="양도자와 특수관계인이 양도일이 속하는 연도와 직전 5년 중 소유한 최대 지분율(소수, 0.25 = 25%) — 계속 25% 미만이면 국내원천소득 아님")] = None,
        treaty_exempt: Annotated[bool, Field(description="조세조약상 양도소득 비과세·면제를 받고 비과세·면제신청서를 낸 경우 true(입력값 — 조약 요건은 조문 MCP tax_treaty·treaty_withholding_rates로 확인)")] = False,
        residence_country: Annotated[str | None, Field(description="거주지국(ISO 2자 코드 또는 국명) — treaty_exempt와 함께 기록용")] = None) -> dict:
    """Nonresident/foreign corporation capital gains withholding on Korean real estate and securities (비거주자·외국법인 양도소득 원천징수).
비거주자·외국법인이 국내 부동산등·주식·기타 유가증권을 양도하고 대가를 받을 때 지급자가 원천징수할 소득세·법인세와 지방소득세(10%).
언제: 비거주자·외국법인에게 국내 부동산·주식 양도대금을 지급하면서 원천징수세액을 구할 때, 상장주식 25% 미만·조약 면제·개인 지급자 같은 제외 사유를 함께 볼 때.
입력: 양도자 구분 → seller_type, 자산 구분 → asset_kind, 지급 연도 → year, 지급금액 → gross_price, 확인된 취득가액·양도비용 → acquisition_cost·transfer_expenses, 정상가격 → normal_price, 지급자가 개인 → payer_is_individual, 국내사업장 귀속 → attributable_to_pe, 국내사업장 유무 → has_domestic_pe, 증권시장 양도·최대 지분율 → listed_via_exchange·max_ownership_ratio, 조약 면제 → treaty_exempt·residence_country.
산식: 원천징수세액 = 지급금액 × 10%, 취득가액·양도비용이 확인되면 min(지급금액 × 10%, 양도차익 × 20%) — 소득세법 제156조제1항제5호(부동산등)·제7호(유가증권), 법인세법 제98조제1항제5호·제7호(2018년까지 각 제4호·제5호). 2016~2026 세율 같음.
제외: 국내사업장 귀속소득, 부동산등을 개인이 지급(제156조제1항·제98조제1항 괄호), 증권시장 상장주식 양도로 양도자+특수관계인 지분이 계속 25% 미만(소득세법 시행령 제179조제11항제1호 단서 — 외국법인은 국내사업장이 없을 때만, 법인세법 시행령 제132조제8항제2호 단서), 조약 면제(소득세법 제156조의2·법인세법 제98조의4 신청서 제출 전제).
결과: 원천징수세액·지방소득세·합계·적용 산식, 계산(지급금액 10%·양도차익 20%), 판단, 신고안내(개인 부동산등은 제121조제2항 분류과세로 별도 신고 필요 여부 확인, 외국법인 부동산등은 법인세법 제97조제1항 신고), 근거, 한계. 원 미만은 최종 세액만 버림."""
    from .engine import calc_nonresident_transfer as NRT
    r = NRT.capital_gains_withholding(seller_type, asset_kind, year, gross_price, acquisition_cost, transfer_expenses, normal_price,
                                      payer_is_individual, attributable_to_pe, has_domestic_pe, listed_via_exchange, max_ownership_ratio,
                                      treaty_exempt, residence_country)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 신고안내=r["신고안내"], 한계=r["한계"])


@mcp.tool(annotations=CALC)
@_guard
def nonresident_inheritance_gift(
        kind: Annotated[Literal["상속", "증여"], Field(description="상속(비거주자 피상속인) / 증여(비거주자 수증자)")],
        event_date: Annotated[str, Field(description="상속개시일 또는 증여일(YYYY-MM-DD, 2016~2026)")],
        value: Annotated[int, Field(ge=0, description="상속: 국내에 있는 상속재산가액(원) / 증여: 과세대상 증여재산가액(원, 2017년부터 국내 재산만)")],
        deemed_estate: Annotated[int, Field(ge=0, description="상속: 국내 간주상속재산(원)")] = 0,
        nontaxable: WON = 0,
        excluded: WON = 0,
        public_charges: Annotated[int, Field(ge=0, description="상속: 해당 상속재산에 관한 공과금(원, 상증법 제14조제2항제1호)")] = 0,
        debts: Annotated[int, Field(ge=0, description="상속: 해당 상속재산을 목적으로 하는 유치권·질권·전세권·임차권·양도담보권·저당권 등으로 담보된 채무와 국내사업장 장부로 확인되는 사업상 공과금·채무(원, 제14조제2항제2호·제3호)")] = 0,
        prior_gifts_heirs: Annotated[int, Field(ge=0, description="상속: 10년 내 상속인에게 증여한 국내 재산(원, 제13조제2항)")] = 0,
        prior_gifts_others: Annotated[int, Field(ge=0, description="상속: 5년 내 상속인 아닌 자에게 증여한 국내 재산(원)")] = 0,
        prior_gift_deductions: WON = 0,
        bequest_to_non_heirs: WON = 0,
        renounced_to_next: WON = 0,
        foreign_address: Annotated[bool, Field(description="상속: 피상속인이나 상속인이 외국에 주소를 둠 → 신고기한 9개월(제67조제4항), false면 6개월")] = True,
        relation: Annotated[Literal["배우자", "직계존속", "직계비속", "기타친족", "기타"], Field(description="증여: 수증자 기준 증여자 관계(비거주자는 증여재산공제가 없어 기록·할증 판단용)")] = "기타",
        recipient_minor: Annotated[bool, Field(description="증여: 수증자가 미성년자(세대생략 40% 판단)")] = False,
        prior_gifts_same_donor: Annotated[int, Field(ge=0, description="증여: 10년 내 같은 증여자 증여재산(합산, 원)")] = 0,
        assumed_debt: Annotated[int, Field(ge=0, description="증여: 부담부증여 인수채무(원)")] = 0,
        generation_skip: Annotated[bool, Field(description="증여: 자녀 아닌 직계비속 수증(세대생략 할증)")] = False,
        generation_skip_surcharge: Annotated[int, Field(ge=0, description="상속: 세대생략 할증세액(원, 입력값)")] = 0,
        prior_gift_tax_paid: Annotated[int, Field(ge=0, description="증여: 합산한 사전증여의 증여세 산출세액(원, 제58조) / 상속: 증여세액공제(원)")] = 0,
        prior_tax_base_same_donor: Annotated[int | None, Field(ge=0, description="증여: 가산한 사전증여의 과세표준(원)")] = None,
        appraisal_fee: WON = 0,
        other_credits: WON = 0,
        filed: Annotated[bool, Field(description="법정신고기한 안 신고(신고세액공제)")] = True) -> dict:
    """Nonresident inheritance and gift tax (비거주자 상속세·증여세).
비거주자 피상속인의 상속세(국내 재산만 과세, 기초공제 2억원만)와 비거주자 수증자의 증여세(증여재산공제 없음, 증여자 연대납부)를 계산하고 신고기한을 구한다.
언제: 피상속인이 비거주자인 상속, 수증자가 비거주자인 증여의 세액과 신고기한(상속 9개월·증여 3개월)을 구할 때. 거주자는 inheritance_tax·gift_tax.
입력: 상속·증여 구분 → kind, 상속개시일·증여일 → event_date, 국내 상속재산·증여재산가액 → value, 상속은 공과금·담보채무 → public_charges·debts, 국내 사전증여 → prior_gifts_heirs·prior_gifts_others, 외국 주소 → foreign_address, 증여는 관계 → relation, 합산 사전증여 → prior_gifts_same_donor, 인수채무 → assumed_debt, 세대생략 → generation_skip, 기납부 증여세 → prior_gift_tax_paid.
상속(비거주자 피상속인): 과세대상은 국내에 있는 모든 상속재산(상증법 제3조제2호), 사전증여는 국내 재산만 가산(제13조제2항), 차감은 해당 재산 공과금·담보채무·국내사업장 장부 채무만이고 장례비용 없음(제14조제2항), 공제는 기초공제 2억원(제18조)만 — 배우자·그 밖의 인적·일괄·금융재산·재해손실·동거주택·가업·영농상속공제는 '거주자의 사망' 요건(제18조의2·제18조의3·제19조~제23조의2, 2022년까지 제18조제2항). 신고기한은 상속개시일이 속하는 달의 말일부터 6개월, 피상속인이나 상속인이 외국에 주소를 두면 9개월(제67조제1항·제4항).
증여(비거주자 수증자): 과세대상은 국내에 있는 모든 증여재산(제4조의2제1항제2호, 2016년 증여는 거주자로부터 받은 국외 예금·적금 등도 포함), 증여재산공제·혼인출산공제 없음(제53조·제53조의2 '거주자가'), 증여자 연대납부(제4조의2제6항제3호, 2018년까지 제5항제3호), 신고기한 증여일이 속하는 달의 말일부터 3개월(제68조).
결과: 과세가액·공제·과세표준·산출세액·신고세액공제·납부할세액·신고기한, 판단(비거주자 제한·연대납부·과세대상), 근거, 한계."""
    from .engine import calc_nonresident_transfer as NRT
    _e = _range_err(("event_date", event_date))
    if _e: return _e
    if kind == "상속":
        증여전용 = [n for n, v in (("relation", relation != "기타"), ("recipient_minor", recipient_minor), ("prior_gifts_same_donor", prior_gifts_same_donor),
                                  ("assumed_debt", assumed_debt), ("generation_skip", generation_skip), ("prior_tax_base_same_donor", prior_tax_base_same_donor is not None)) if v]
        if 증여전용:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"상속에서 쓰지 않는 증여 입력: {', '.join(증여전용)}"]}
        return NRT.inheritance_gift("상속", event_date, value, deemed_estate=deemed_estate, nontaxable=nontaxable, excluded=excluded,
                                    public_charges=public_charges, debts=debts, prior_gifts_heirs=prior_gifts_heirs, prior_gifts_others=prior_gifts_others,
                                    prior_gift_deductions=prior_gift_deductions, bequest_to_non_heirs=bequest_to_non_heirs, renounced_to_next=renounced_to_next,
                                    appraisal_fee=appraisal_fee, generation_skip_surcharge=generation_skip_surcharge, gift_tax_credit=prior_gift_tax_paid,
                                    other_credits=other_credits, filed=filed, foreign_address=foreign_address)
    상속전용 = [n for n, v in (("deemed_estate", deemed_estate), ("public_charges", public_charges), ("debts", debts), ("prior_gifts_heirs", prior_gifts_heirs),
                              ("prior_gifts_others", prior_gifts_others), ("prior_gift_deductions", prior_gift_deductions), ("bequest_to_non_heirs", bequest_to_non_heirs),
                              ("renounced_to_next", renounced_to_next), ("generation_skip_surcharge", generation_skip_surcharge), ("foreign_address", not foreign_address)) if v]
    if 상속전용:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"증여에서 쓰지 않는 상속 입력: {', '.join(상속전용)}"]}
    return NRT.inheritance_gift("증여", event_date, value, relation=relation, recipient_minor=recipient_minor, prior_gifts_same_donor=prior_gifts_same_donor,
                                nontaxable=nontaxable, excluded=excluded, assumed_debt=assumed_debt, appraisal_fee=appraisal_fee, generation_skip=generation_skip,
                                prior_gift_tax_paid=prior_gift_tax_paid, prior_tax_base_same_donor=prior_tax_base_same_donor, other_credits=other_credits,
                                filed=filed, prior_deduction_same_donor=0 if prior_gifts_same_donor else None)


@mcp.tool(annotations=CALC)
@_guard
def retirement_income_tax(income: Annotated[int, Field(description="퇴직소득금액(퇴직급여, 비과세 제외, 원)")],
                          years_of_service: Annotated[int, Field(description="근속연수(1~60년)")],
                          retire_year: Annotated[int, Field(description="퇴직한 해(2016~2026). 2016~2019년 퇴직은 종전 규정 세액과 개정규정 세액을 퇴직연도별 비율로 더함(법률 제12852호 부칙 제25조). 근속연수공제표(2023 개정)·기본세율표가 이 해 기준", ge=2016, le=2026)] = 2025,
                          years_before_2013: Annotated[int, Field(description="2012.12.31. 이전 근속연수(년, 1년 미만은 1년으로 올림) — 2016~2019년 퇴직의 종전 규정 세액에서만 씀(법률 제11611호 부칙 제22조제2항). 2013.1.1. 이후 입사면 0", ge=0, le=60)] = 0) -> dict:
    """Retirement income tax on severance pay with service-year deduction (퇴직소득세).
    퇴직소득세(근속연수공제·환산급여 방식). 언제: 퇴직금(퇴직급여)을 지급할 때 퇴직소득세를 계산한다.
입력: 퇴직소득금액(퇴직급여, 비과세 제외, 원) → income, 근속연수(1~60년) → years_of_service, 퇴직한 해 → retire_year(기본 2025), 2012.12.31. 이전 근속연수 → years_before_2013(2016~2019년 퇴직만).
계산: 2020~2026년 퇴직은 환산급여 방식. 2016~2019년 퇴직은 종전 규정(40% 정률공제 + 근속연수공제, 5배 환산 — 2012.12.31. 이전 근속분은 연분연승) 세액과 개정규정 세액을 2016년 80:20, 2017년 60:40, 2018년 40:60, 2019년 20:80으로 더함(법률 제12852호 부칙 제25조).
연도: 근속연수공제는 2023.1.1. 이후 퇴직 개정표(100만·200만·250만·300만), 2022년까지는 구표(30만·50만·80만·120만). 기본세율은 퇴직한 해 표.
결과: 퇴직소득세(산출세액)와 계산 단계 — 근속연수공제·환산급여·환산급여공제·퇴직소득과세표준·환산산출세액, 산식, 근거(소득세법 제48조·제55조제2항). Retirement income tax (근속연수공제·환산급여 방식)."""
    _chk.int_range("years_of_service", years_of_service, 1, 60, "근속연수(1년 미만의 기간은 1년으로 보아 올려 넣음, 소득세법 제48조① 괄호) ")
    if income < 0:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"income={income:,} — 퇴직소득금액은 음수가 될 수 없음(비과세를 뺀 퇴직급여 합계, 0원 이상). 퇴직급여가 없으면 0을 넣으세요"]}
    if years_before_2013 > years_of_service:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"years_before_2013={years_before_2013} — 근속연수 {years_of_service}년 이내"]}
    if retire_year < 2020:
        tr = I.retirement_tax_transition(income, years_of_service, retire_year, years_before_2013)
        new, old, share = tr["개정규정"], tr["종전규정"], tr["개정규정_비율"]
        p_new, p_old = int(share * 100), 100 - int(share * 100)
        n, n_pre, n_post = years_of_service, years_before_2013, years_of_service - years_before_2013
        산식 = [
            f"[종전 규정] 퇴직소득공제 = 정률공제 {old['정률공제']:,}(퇴직소득금액의 40%) + 근속연수공제 {old['근속연수공제']:,} (2015.7.1. 시행본 제48조①②)",
            f"[종전 규정] 과세표준 = {income:,} − {old['정률공제'] + old['근속연수공제']:,} = {old['과세표준']:,}원, 연평균과세표준 = ÷ {n} = {old['연평균과세표준']:,}원",
            f"[종전 규정] 2012.12.31. 이전분({n_pre}년) = 연평균과세표준 × 기본세율({retire_year}년 표) × {n_pre} = {old['산출세액_2012이전분']:,}원 (법률 제11611호 부칙 제22조②)",
            f"[종전 규정] 2013.1.1. 이후분({n_post}년) = (연평균과세표준 × 5) × 기본세율 ÷ 5 × {n_post} = {old['산출세액_2013이후분']:,}원 (2015.7.1. 시행본 제55조②)",
            f"[종전 규정] 산출세액 = {old['산출세액']:,}원",
            f"[개정규정] 근속연수공제 {new['근속연수공제']:,} → 환산급여 {new['환산급여']:,} − 환산급여공제 {new['환산급여공제']:,} = 과세표준 {new['과세표준']:,} → 산출세액 {new['산출세액']:,}원 (제48조①·제55조②)",
            f"퇴직소득 산출세액 = 종전 {old['산출세액']:,} × {p_old}% + 개정 {new['산출세액']:,} × {p_new}% = {tr['산출세액']:,}원 ({retire_year}년 퇴직, 법률 제12852호 부칙 제25조)",
        ]
        주의 = ["세액은 원 미만을 한 번만 버림(종전·개정 세액을 분수로 계산해 비율을 곱한 뒤) — 서식 칸마다 원 미만을 버리면 1~2원 차이가 날 수 있음"]
        if not years_before_2013:
            주의.append("2012.12.31. 이전에 입사했으면 years_before_2013(그날까지의 근속연수)을 넣어야 함 — 그 부분은 5배 환산 없이 계산(법률 제11611호 부칙 제22조제2항)")
        return _ok({"퇴직소득세": tr["산출세액"], "종전규정_산출세액": old["산출세액"], "개정규정_산출세액": new["산출세액"],
                    "종전규정_비율": f"{p_old}%", "개정규정_비율": f"{p_new}%", "종전규정": old,
                    "개정규정": {"근속연수공제": new["근속연수공제"], "환산급여": new["환산급여"], "환산급여공제": new["환산급여공제"],
                              "퇴직소득과세표준": new["과세표준"], "환산산출세액": new["환산산출세액"]}},
                   "소득세법 제48조·제55조②, 법률 제12852호(2014.12.23.) 부칙 제25조, 법률 제11611호(2013.1.1.) 부칙 제22조제2항, 시행규칙 별지 제24호서식(2) <개정 2016.3.16.> 작성방법",
                   산식=산식, 주의=주의)
    st = I.retirement_tax_steps(income, years_of_service, retire_year)
    n = years_of_service
    산식 = [
        f"근속연수공제 = {st['근속연수공제']:,}원 (근속연수 {n}년, 퇴직소득금액 한도 — 소득세법 제48조①1호)",
        f"환산급여 = (퇴직소득금액 {income:,} − 근속연수공제 {st['근속연수공제']:,}) ÷ {n} × 12 = {st['환산급여']:,}원 (제48조①2호)",
        f"환산급여공제 = {st['환산급여공제']:,}원 (제48조①2호 구간표)",
        f"퇴직소득과세표준 = 환산급여 {st['환산급여']:,} − 환산급여공제 {st['환산급여공제']:,} = {st['과세표준']:,}원",
        f"환산산출세액 = 과세표준 {st['과세표준']:,}원 × 기본세율({retire_year}년 표, 제55조①) = {st['환산산출세액']:,}원",
        f"퇴직소득 산출세액 = 환산산출세액 {st['환산산출세액']:,} ÷ 12 × {n} = {st['산출세액']:,}원 (제55조②)",
    ]
    return _ok({"퇴직소득세": st["산출세액"],
                "근속연수공제": st["근속연수공제"],
                "환산급여": st["환산급여"],
                "환산급여공제": st["환산급여공제"],
                "퇴직소득과세표준": st["과세표준"],
                "환산산출세액": st["환산산출세액"]},
               "소득세법 제48조·제55조②" + (" (2022년 이전 퇴직 — 근속연수공제 구표)" if retire_year <= 2022 else ""),
               산식=산식)


def _executive_retirement_error(problem):
    return {
        "error": "입력 확인 필요 — 계산하지 않음",
        "문제": [str(problem)],
        "필요 입력": [
            "retire_date와 retirement_pay",
            "hire_date 또는 months_before_2012·months_2012_2019·months_2020_on",
            "근무 구간별 avg_pay_2019 또는 pay_3y_to_2019, avg_pay_final 또는 pay_3y_to_retire",
            "method_2011이 규정이면 bylaw_amount_2011",
        ],
    }


@mcp.tool(annotations=CALC)
@_guard
def executive_retirement_limit(
    retire_date: Annotated[str, Field(description="실제 퇴직일(2016~2026, YYYY-MM-DD)")],
    retirement_pay: Annotated[int, Field(description="과세대상 법인 퇴직급여·퇴직위로금 합계(비과세·공적연금 제외, 원)")],
    public_pension_lump_sum: WON = 0,
    nontaxable_retirement: WON = 0,
    hire_date: Annotated[str | None, Field(description="근속 기산일(YYYY-MM-DD). 생략 시 세 구간 근무월수를 입력")] = None,
    months_before_2012: Annotated[int | None, Field(description="2011년 말까지 근무월수(1개월 미만 올림)")] = None,
    months_2012_2019: Annotated[int | None, Field(description="2012년부터 2019년 말 또는 그 이전 퇴직일까지 근무월수(올림)")] = None,
    months_2020_on: Annotated[int | None, Field(description="2020년부터 퇴직일까지 근무월수(올림)")] = None,
    avg_pay_2019: Annotated[int | None, Field(description="2019년 말 또는 그 이전 퇴직일 소급 연평균환산 총급여(원)")] = None,
    pay_3y_to_2019: Annotated[int | None, Field(description="같은 소급 기간의 실제 총급여 합계(원)")] = None,
    avg_pay_final: Annotated[int | None, Field(description="2020년 이후 퇴직일 소급 연평균환산 총급여(원)")] = None,
    pay_3y_to_retire: Annotated[int | None, Field(description="같은 소급 기간의 실제 총급여 합계(원)")] = None,
    bylaw_amount_2011: Annotated[int | None, Field(description="2011년 말에 유효한 정관·위임 규정에 따른 퇴직 가정액(원)")] = None,
    method_2011: Annotated[Literal["최적", "안분", "규정"], Field(description="2011년 말 퇴직 가정액 선택 방식. 최적은 안분액과 규정액 중 큰 금액")] = "최적",
    include_tax: Annotated[bool, Field(description="최종 퇴직소득금액의 산출세액까지 계산할지 여부")] = False,
    service_years_for_tax: Annotated[int | None, Field(description="연계 퇴직소득세 근속연수(1~60년). 기본값은 전체 근무월수에서 올림")] = None,
) -> dict:
    """Executive retirement income limit and excess treated as wages (임원 퇴직소득 한도).
    임원 퇴직급여 중 퇴직소득으로 인정되는 금액과 근로소득으로 전환되는 초과액을 계산합니다.
    언제: 퇴직일 기준으로 종전 3배수 또는 2012~2019년 3배수와 2020년 이후 2배수를 적용할 때.
    입력: retire_date, retirement_pay, hire_date 또는 months_before_2012·months_2012_2019·months_2020_on.
    급여: avg_pay_2019 또는 pay_3y_to_2019, avg_pay_final 또는 pay_3y_to_retire. 소급 3년과 해당 기간 중 짧은 기간의 과세 총급여를 넣습니다.
    기타: public_pension_lump_sum은 과세대상 공적연금 일시금, nontaxable_retirement는 참고용 비과세 금액입니다.
    2011년 가정액: bylaw_amount_2011과 method_2011(최적·안분·규정)을 선택합니다. 최적은 두 방식 중 큰 금액을 적용합니다.
    결과: 한도·근로소득 전환액·최종 퇴직소득금액. include_tax=True이면 service_years_for_tax 기준 퇴직소득 산출세액도 계산합니다.
    """
    neg = _neg_err(
        ("retirement_pay", retirement_pay, "과세대상 법인 퇴직급여"),
        ("public_pension_lump_sum", public_pension_lump_sum, "공적연금 일시금"),
        ("nontaxable_retirement", nontaxable_retirement, "비과세 퇴직소득"),
        ("avg_pay_2019", avg_pay_2019, "연평균환산급여"),
        ("pay_3y_to_2019", pay_3y_to_2019, "소급 총급여"),
        ("avg_pay_final", avg_pay_final, "연평균환산급여"),
        ("pay_3y_to_retire", pay_3y_to_retire, "소급 총급여"),
        ("bylaw_amount_2011", bylaw_amount_2011, "정관·위임 규정에 따른 퇴직 가정액"),
    )
    if neg:
        return {**_executive_retirement_error(neg["문제"][0]), **neg}
    try:
        detail = I.exec_retirement_limit_detail(
            retire_date, retirement_pay, public_pension_lump_sum=public_pension_lump_sum,
            nontaxable_retirement=nontaxable_retirement, hire_date=hire_date,
            months_before_2012=months_before_2012, months_2012_2019=months_2012_2019,
            months_2020_on=months_2020_on, avg_pay_2019=avg_pay_2019,
            pay_3y_to_2019=pay_3y_to_2019, avg_pay_final=avg_pay_final,
            pay_3y_to_retire=pay_3y_to_retire, bylaw_amount_2011=bylaw_amount_2011,
            method_2011=method_2011, include_tax=include_tax, service_years_for_tax=service_years_for_tax,
        )
    except ValueError as exc:
        return _executive_retirement_error(exc)
    basis = "소득세법 제20조제1항제4호·제22조제3항·제4항, 시행령 제42조의2제5항·제6항, 법률 제16834호 부칙 제3조·제14조"
    if retire_date[:4] >= "2020":
        basis += ", 시행령 제42조의2제7항"
    return _ok(
        detail.pop("결과"), basis,
        **detail,
        한계=[
            "시행령 제42조의2제5항의 임원인 단일 법인 근속을 전제로 합니다. 중간정산·합병·복수 법인 근속·비임원 전환 기간은 별도 검토가 필요합니다.",
            "법인세법 시행령 제44조제4항의 임원 퇴직급여 손금한도는 별도로 검토하세요.",
            "근로소득 전환분을 당해 연도 총급여에 합산해 wage_income_tax 등으로 근로소득세를 계산할 수 있습니다.",
        ],
    )


@mcp.tool(annotations=CALC)
@_guard
def vat_deemed_rent(deposit: WON, days: Annotated[int, Field(description="과세기간 중 임대 일수(1~184)")],
                    period: Annotated[str, Field(description="과세기간('YYYY-1' 또는 'YYYY-2', 정기예금이자율 연도표 기준)")],
                    rate: Annotated[float | None, Field(description="적용 이자율(소수, 예 0.015 = 1.5%). 생략 시 연도표")]=None) -> dict:
    """VAT deemed rent on lease deposits (deposit x interest rate x days) (간주임대료).
    간주임대료(보증금 × 정기예금이자율 × 일수/연일수, 윤년이면 연수 366). 언제: 상가·오피스텔 등 임대 보증금을 받을 때 부가가치세 간주임대료를 계산한다.
입력: 보증금(원) → deposit, 과세기간 중 임대 일수(1~184) → days, 과세기간('YYYY-1' 또는 'YYYY-2') → period, 적용 이자율(소수, 생략 시 연도표) → rate.
결과: 간주임대료·적용_이자율, 근거(부가가치세법 시행령 제65조). VAT deemed rent on lease deposits."""
    if period:
        y, h = V._period(period)
        if len(str(period).strip()) < 10:   # 'YYYY-1'·'YYYY-2'면 그 과세기간 일수까지(제1기 181·182일, 제2기 184일)
            _chk.int_range("days", days, 1, (date(y, 7, 1) - date(y, 1, 1)).days if h == 1 else 184, f"{y}년 제{h}기 임대 일수 ")
    _chk.int_range("days", days, 1, 184, "과세기간 중 임대 일수 ")
    결과 = V.deemed_rent(deposit, days, period=period, rate=rate)
    적용이자율 = rate if rate is not None else V.DEEMED_RENT_RATE.get(V._period(period)[0], 0.031) if period else 0.031
    return _ok({"간주임대료": 결과, "적용_이자율": 적용이자율}, "부가가치세법 시행령 제65조")


@mcp.tool(annotations=CALC)
@_guard
def vat_housing_land_rent_split(
    period: Annotated[str, Field(description="공급분 과세기간(YYYY-1·YYYY-2) 또는 그 기간의 공급일(YYYY-MM-DD)")],
    housing_area: Annotated[float, Field(description="상시주거용 주택 연면적(㎡, 지하층·지상층 주차용·주민공동시설 제외)")],
    footprint_area: Annotated[float, Field(description="전체 건물 정착면적(㎡)")],
    total_land_area: Annotated[float, Field(description="전체 임대 토지 면적(㎡)")],
    land_value: Annotated[int, Field(description="토지 안분 가액(원, 신고기간 종료일 현재 기준시가)")],
    building_value: Annotated[int, Field(description="건물 안분 가액(원, 신고기간 종료일 현재 기준시가)")],
    days: Annotated[int, Field(description="신고기간 중 임대 일수(1~184일, 해당 과세기간 일수 이내)")],
    urban_area: Annotated[bool, Field(description="도시지역이면 true(5배), 도시지역 밖이면 false(10배)")] = True,
    commercial_area: Annotated[float, Field(description="함께 설치된 과세 사업용 건물 면적(㎡)")] = 0.0,
    housing_footprint_area: Annotated[float | None, Field(description="주택 정착면적(㎡). 겸용주택 구분 과세 시 생략하면 연면적 비율로 안분")] = None,
    value_basis: Annotated[Literal["감정평가가액", "기준시가", "장부가액", "취득가액"], Field(description="입력한 가액의 기준명")] = "기준시가",
    mode: Annotated[Literal["일괄임대", "분리임대"], Field(description="임대료·보증금이 통합 약정인지 계약별 별도 약정인지")] = "일괄임대",
    rent: Annotated[int, Field(description="일괄임대의 해당 신고기간 임대료 합계(부가세 제외 원)")] = 0,
    deposit: Annotated[int, Field(description="일괄임대 보증금(원)")] = 0,
    housing_rent: Annotated[int, Field(description="분리임대의 주택 임대료(부가세 제외 원)")] = 0,
    housing_deposit: Annotated[int, Field(description="분리임대의 주택 보증금(원)")] = 0,
    commercial_rent: Annotated[int, Field(description="분리임대의 상가 임대료(부가세 제외 원)")] = 0,
    commercial_deposit: Annotated[int, Field(description="분리임대의 상가 보증금(원)")] = 0,
    commercial_direct_fee: Annotated[int, Field(description="상가 전용 청소비·관리비 등 전액 과세 요금(부가세 제외 원)")] = 0,
    rate: Annotated[float | str | None, Field(description="정기예금이자율(예: 0.015). 생략 시 연도표")] = None,
) -> dict:
    """VAT apportionment for residential and commercial rent and lease deposits (주택 부수토지 임대료 안분).
    언제: 주택 부수토지가 면세 면적을 넘거나 주택과 상가가 섞인 겸용주택의 임대료·보증금을 과세와 면세로 안분할 때 사용한다.
    입력: 과세기간 또는 공급일, 건물·토지 면적, 안분 가액, 기간 임대 일수, 약정별 임대료·보증금.
    결과: 과세표준, 건물·토지별 과세공급가액, 상가 계약 전액과세 공급가액, 면세공급가액, 부가가치세.
    범위: 2016~2026년 상시주거용 주택, 일정 면적·보증금. 토지임대부 분양주택 특례는 별도 검토.
    """
    negative = _neg_err(*(
        (name, value, "임대 금액") for name, value in (
            ("rent", rent), ("deposit", deposit), ("housing_rent", housing_rent),
            ("housing_deposit", housing_deposit), ("commercial_rent", commercial_rent),
            ("commercial_deposit", commercial_deposit), ("commercial_direct_fee", commercial_direct_fee),
        )
    ))
    if negative:
        return {**negative, "필요 입력": [problem.split("=", 1)[0] for problem in negative["문제"]]}
    result = V.housing_land_rent_split(
        period=period, housing_area=housing_area, footprint_area=footprint_area, total_land_area=total_land_area,
        land_value=land_value, building_value=building_value, days=days, urban_area=urban_area,
        commercial_area=commercial_area, housing_footprint_area=housing_footprint_area, value_basis=value_basis,
        mode=mode, rent=rent, deposit=deposit, housing_rent=housing_rent, housing_deposit=housing_deposit,
        commercial_rent=commercial_rent, commercial_deposit=commercial_deposit,
        commercial_direct_fee=commercial_direct_fee, rate=rate,
    )
    if "error" in result:
        return result
    return _ok(result["결과"], result["근거"], 계산=result["계산"], 판단=result["판단"],
               산식=result["산식"], 주의=result["주의"], 한계=result["한계"])


@mcp.tool(annotations=CALC)
@_guard
def vat_input_tax_deduction(period: Annotated[str, Field(description="과세기간('YYYY-1' 또는 'YYYY-2')")],
                            filing: Annotated[Literal["예정", "확정"], Field(description="예정신고 또는 확정신고")],
                            items: Annotated[list, Field(description="[{항목, 증빙, 공급가액?|공급대가?, 성격, 공급자?, 공급시기?, 발급일?, 실제공급가액?}]")]) -> dict:
    """VAT input tax deduction: deductible vs non-deductible items (매입세액 공제).
    매입세액 공제 판정(부가가치세법 제38조·제39조·제46조, 시행령 제75조). 언제: 부가가치세 신고에서 매입세액 중 공제·불공제 금액을 항목별로 판정할 때.
    입력: period=과세기간('YYYY-1'|'YYYY-2'), filing='예정'|'확정', items=[{항목, 증빙, 공급가액?|공급대가?, 성격, 공급자?, 공급시기?, 발급일?, 실제공급가액?}].
      증빙: '세금계산서'|'신용카드'|'현금영수증'|'영수증'.
      성격: '일반'|'접대'|'비영업용승용차'|'토지관련'|'면세사업'|'사업무관'.
      공급자: '일반과세자'(기본)|'간이과세자_세금계산서'|'간이과세자_영수증'.
      공급가액·공급대가 중 하나 이상 필요. 공급가액만 있으면 ×10%, 공급대가만 있으면 ×10/110.
      실제공급가액이 있으면 필요적 기재사항 착오로 실제분 공제(영 제75조2호).
    결과: {결과: {공제매입세액, 불공제매입세액}, 계산: {항목별: [{항목, 세액, 공제세액, 불공제사유?}], 판단: [{항목, 결론, 근거}]}}.
    판단 순서: (1)성격별 불공제(접대·비영업용승용차·토지관련·면세사업·사업무관) → (2)증빙 '영수증' → (3)신용카드·현금영수증 + 간이과세자_영수증 → (4)세금계산서 발급시기(지연수취 가산세) → (5)실제공급가액(착오 기재).
    확정신고기한 뒤 발급분(영 제75조7호)은 공급시기별로 다름 — 2019.2.11.까지 공급분은 불공제(7호 없음), 2019.2.12.~2022.2.14. 공급분은 6개월 이내, 2022.2.15. 이후 공급분은 1년 이내 발급분만 공제로 세되 수정신고·경정청구 또는 결정·경정이 있는 경우에 한한다는 주의를 붙인다.
    간이과세자가 발급한 신용카드매출전표·현금영수증(공급자 '간이과세자_세금계산서')은 2021.7.1. 이후 공급분부터 공제, 2021.6.30.까지 공급분은 불공제(공급시기가 없으면 과세기간으로 판단: 2021년 제1기까지 불공제)."""
    r = V.vat_input_tax_deduction(period, filing, items)
    if "error" in r:
        return r
    calc = r.pop("계산", None)
    판단 = r.pop("판단", None)
    주의 = r.pop("주의", None)
    if calc and "판단" in calc:
        calc = {k: v for k, v in calc.items() if k != "판단"}
    return _ok(r, "부가가치세법 제38조·제39조·제46조, 시행령 제75조", 계산=calc, 판단=판단, **({"주의": 주의} if 주의 else {}))


@mcp.tool(annotations=CALC)
@_guard
def vat_tax_base_adjustments(period: Annotated[str, Field(description="과세기간('YYYY-1' 또는 'YYYY-2', 2016-1~2026-2)")],
                             sales: Annotated[int, Field(description="조정 전 매출 공급가액 합계(원, 부가세 제외) — 마일리지등으로 결제받은 거래는 빼고 mileage_sales에 따로 넣는다", ge=0)] = 0,
                             adjustments: Annotated[list | None, Field(description="조정 항목 [{종류, 금액(원, 공급가액 기준), 이름?, 발생일?(YYYY-MM-DD)}] — 종류: 매출에누리·환입·도달전파손·매출할인·연체이자·보조금(공급가액에 포함하지 않음) / 판매장려금·대손금(과세표준에서 공제하지 않음). 환입은 발생일(환입된 날)이 과세기간 밖이면 차감하지 않음")] = None,
                             mileage_sales: Annotated[list | None, Field(description="마일리지·포인트 등으로 대금 일부를 결제받은 거래 [{이름?, 공급일(YYYY-MM-DD), 현금등(마일리지등 외 결제액), 자기적립마일리지(자기가 적립해 준 마일리지등 결제액), 그외마일리지(제휴사 등 다른 사업자가 적립한 마일리지등 결제액), 보전금액(그외마일리지 결제분에 대해 제3자에게서 보전받는 금액), 시가?, 자기생산취득재화?(bool), 특수관계_저가보전?(bool)}]")] = None,
                             vat_included: Annotated[bool, Field(description="mileage_sales의 금액이 부가세 포함 결제액인지(소비자 판매면 True → ×100/110). sales·adjustments에는 적용하지 않음")] = False) -> dict:
    """VAT tax base adjustments for returns, discounts, rebates, bad debts and points (부가가치세 과세표준 조정).
    과세표준 조정 — 반품(환입)·에누리·할인·장려금·대손금, 마일리지·포인트 결제 거래의 공급가액(부가가치세법 제29조, 시행령 제61조·제70조). 언제: 반품·할인·장려금·포인트 결제가 있는 과세기간의 부가가치세 과세표준을 구할 때.
    입력: 과세기간 → period, 조정 전 매출 공급가액 → sales, 조정 항목 → adjustments, 마일리지등 결제 거래 → mileage_sales, 부가세 포함 여부 → vat_included.
    계산: 과세표준 = sales − 공급가액에 포함하지 않는 금액 + 마일리지등 결제 거래의 공급가액.
      공급가액에 포함하지 않음(제29조제5항): 매출에누리, 환입, 도달 전 파손·훼손·멸실, 약정기일 전 수령 할인, 연체이자, 공급과 직접 관련 없는 보조금.
      과세표준에서 공제하지 않음(제29조제6항): 판매장려금, 대손금.
      마일리지등 결제(시행령 제61조 9호·10호, 2017.4.1. 이후 공급분): 공급가액 = 마일리지등 외 결제액 + 자기적립 외 마일리지등 결제분에 대해 제3자에게서 보전받는 금액. 자기적립마일리지등 결제분은 포함하지 않음.
        자기적립 외 마일리지등 결제분을 보전받지 않고 자기생산·취득재화를 공급했거나(자기생산취득재화=True) 특수관계인에게서 부당하게 낮게 보전받으면(특수관계_저가보전=True) 시가가 공급가액(시가 입력 필요).
    연도: 제29조제5항·제6항은 2016~2026 같음. 마일리지등 규정은 2017.4.1. 공급분부터(대통령령 제27838호 부칙 제1조·제2조). 2017.3.31.까지 공급분은 적립 마일리지 결제액을 에누리액으로 본 대법원 2015두58959 전원합의체·2019두58766 기준 금액과 구 시행령 제61조제4항 문언(마일리지 상당액 포함) 기준 금액을 함께 돌려줌.
    결과: 과세표준·조정 전 매출·차감 합계·마일리지등 거래 공급가액·매출세액, 계산(항목별), 판단·근거."""
    r = V.vat_tax_base_adjustments(period, sales, adjustments, mileage_sales, vat_included)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def vat_deemed_supply_items(period: Annotated[str, Field(description="과세기간('YYYY-1' 또는 'YYYY-2')")],
                            items: Annotated[list, Field(description="[{항목, 거래, 매입세액공제(bool), 금액?|시가?|감가상각?, 사용인_구분?('경조사'|'설날·추석'|'창립기념일·생일'), 인원?, 1인당_연간금액?, 견본_광고선전물?, 취득구분?('자기매입'|'사업양수'|'수출영세율'), 반출?('국내'|'국외')}]")]) -> dict:
    """VAT deemed supply and sales tax base by item (간주공급).
    간주공급·판매 과세표준 판정(부가가치세법 제10조, 시행령 제19조의2·제20조·제66조). 언제: 재화의 판매·간주공급에 대한 부가가치세 과세표준을 항목별로 판정할 때.
    입력: period=과세기간('YYYY-1'|'YYYY-2'), items=[{항목, 거래, 매입세액공제(bool), 금액?|시가?|감가상각?, 사용인_구분?, 인원?, 1인당_연간금액?, 견본_광고선전물?, 취득구분?, 반출?}].
      거래: '판매'|'면세전용'|'비영업용승용차전용'|'타사업장반출'|'개인적공급'|'사업상증여'|'폐업시잔존'.
      감가상각: {구분:'건물'|'구축물'|'기타', 취득가액, 취득일, 공급일} → 간주시가 = 취득가액 × (1 − 체감률 × 경과과세기간수), 체감률 건물·구축물 5%·기타 25%.
      취득구분(선택): '자기매입'(기본) | '사업양수'(사업양도로 취득, 양도자가 매입세액 공제받은 재화 — 제10조1항2호) | '수출영세율'(영세율 적용받은 재화 — 제10조1항3호).
        '사업양수'·'수출영세율'이면 매입세액공제가 False여도 간주공급 대상(시가·감가상각 간주시가 그대로). 양수 재화의 경과 과세기간은 사업을 양도한 자가 당초 취득한 날부터 셈 — 감가상각.취득일에 양도자의 당초 취득일을 입력(부가46015-1921, 1999.7.3.).
      개인적공급: 시가(감가상각 간주시가) 전액 과세. 사용인에게 준 경조사·설날·추석·창립기념일·생일 등 재화만(영 제19조의2 3호) 목별로 사용인 1명당 연간 10만원 한도,
        초과액만 과세 — 사용인_구분('경조사'|'설날·추석'|'창립기념일·생일', '명절'·'생일' 등도 됨), 인원(선물 받은 사용인 수, 시가는 그 합계), 1인당_연간금액(이 선물을 포함한 그 목의 1인당 연간 누계,
        앞서 준 같은 목 선물 포함)을 넣는다. 목: 2024년 제2기부터 가 경조사·나 설날·추석·다 창립기념일·생일 등, 2020년 제2기~2024년 제1기는 설날·추석·창립기념일·생일이 한 목. 2020년 제1기 이전은 미지원.
      사업상증여: 견본_광고선전물이 True면 0(법 제10조제5항 단서). 반출='국외'이면 해외 무상 반출로 수출 영세율(법 제21조제2항제1호), 해당 항목 과세표준은 영세율_과세표준으로 가고 과세표준(10%)에서는 제외.
    결과: {결과: {과세표준, 영세율_과세표준}, 계산: {항목별: [{항목, 거래, 과세표준, 제외사유?, 영세율?}], 판단: [{항목, 결론, 근거}]}}.
    규칙: '판매'·'타사업장반출'은 금액 그대로 과세(매입세액 공제 여부와 무관). 나머지 간주공급은 매입세액 공제 여부가 False면 0(자기매입만, 사업양수·수출영세율은 제외), True면 시가(또는 감가상각 간주시가) 과세."""
    r = V.vat_deemed_supply_items(period, items)
    if "error" in r:
        return r
    calc = r.pop("계산", None)
    판단 = r.pop("판단", None)
    if calc and "판단" in calc:
        calc = {k: v for k, v in calc.items() if k != "판단"}
    return _ok(r, "부가가치세법 제10조, 시행령 제19조의2·제20조·제66조", 계산=calc, 판단=판단)


# ───────── 0.2 추가: 법인세 세무조정 ─────────
@mcp.tool(annotations=CALC)
@_guard
def nonbusiness_interest_disallowance(loans: Annotated[list[Loan], Field(description="차입금별 [{interest: 지급이자(원), jeoksu?: 차입금 적수(원·일) | principal·days | rate, kind?: 일반|채권자불분명|비실명|건설자금|기업구매자금|금융회사제외차입금, withholding?: 원천징수세액}]")],
                                      nonbusiness_jeoksu: Annotated[int, Field(description="업무무관자산(영 제49조제1항) 적수 + 직접 계산한 가지급금 적수 합(원·일). advances로 가지급금을 넣으면 그 적수는 여기서 빼고 넣는다", ge=0)] = 0,
                                      advances: Annotated[list[dict] | None, Field(description="가지급금 등 [{대상: 대표이사|대표자|임원|직원|주주|특수관계법인|기타특수관계인|비특수관계인, 이름?(동일인 상계용), 사유: 업무무관대여|미지급소득세대납|국외투자법인비용대납|우리사주취득자금|퇴직금전환금|대표자상여소득세대납|급료가불|경조사비대여|학자금대여|주택자금대여|자산관리공사출자법인대여, 금액, 지급일, 회수일? | movements [{일자, 증감}], 총결정세액·미지급소득·종합소득금액?(미지급소득세대납), 월정급여?(급료가불), 해당법인주식?(우리사주), 중소기업·지배주주등?(주택자금)}]")] = None,
                                      deposits: Annotated[list[dict] | None, Field(description="가수금 [{이름|대상, 금액, 일자, 반환일? | movements [{일자, 증감}], 상계불가?(상환기간·이자율 약정으로 상계 불가)}]")] = None,
                                      year: Annotated[int | None, Field(description="사업연도(개시일이 속하는 연도, 2016~2026). advances·deposits를 넣으면 필요", ge=2016, le=2026)] = None,
                                      fiscal_start: Annotated[str | None, Field(description="사업연도 개시일(YYYY-MM-DD). 생략 시 year-01-01")] = None,
                                      fiscal_end: Annotated[str | None, Field(description="사업연도 종료일(YYYY-MM-DD). 생략 시 개시일 1년 뒤 전날")] = None,
                                      company: Annotated[str | None, Field(description="가지급금을 지급한 법인 이름(relations 안의 법인). advances[].상대방으로 특수관계인 판정할 때 필요")] = None,
                                      relations: Annotated[dict | None, Field(description='특수관계 판정 자료 — related_judge와 같은 형식 {people, family, stakes, officers?, employees?, livelihood?, livelihood_shared?, influence?, group?, group_exempt?}. 예: {"people": {"㈜가람": {"구분": "법인"}, "김대표": {"구분": "개인"}}, "family": [], "stakes": [["김대표", "㈜가람", 0.6]], "officers": {"㈜가람": ["김대표"]}}')] = None) -> dict:
    """Non-deductible interest on non-business assets and related party loans (provisional payments) (업무무관 지급이자 손금불산입).
    업무무관자산·가지급금 관련 지급이자 손금불산입 — 가지급금 제외 판정·적수·가수금 상계·지급이자 손금불산입 순위까지. 언제: 업무무관자산이나 특수관계인 가지급금이 있을 때 지급이자 중 얼마를 손금불산입하는지, 어떤 대여금이 가지급금에서 빠지는지(시행규칙 제44조 각 호) 판정한다.
입력: 차입금별 [{interest, jeoksu | principal·days | rate, kind?, withholding?}] → loans, 업무무관자산 적수(원·일) → nonbusiness_jeoksu, 가지급금 [{대상 | 상대방, 사유, 금액, 지급일, 회수일? | movements, 기준일?, 관련 정보}] → advances, 법인 이름 → company, 관계 자료(related_judge 형식) → relations, 가수금 [{이름, 금액, 일자, 반환일?, 상계불가?}] → deposits, 사업연도(2016~2026) → year, 개시일·종료일 → fiscal_start·fiscal_end.
판정: (0)특수관계인 — 가지급금에 상대방을 주면 company↔상대방을 법인세법 특수관계인(법 제2조12호, 영 제2조제8항 — 2019.2.12. 전 영 제87조제1항, 2019.2.12.~2023.12.31. 영 제2조제5항) 각 호로 판정해(기준일: 기준일 또는 사업연도 종료일) 대상을 정한다 — 해당 없으면 비특수관계인, 법인이면 특수관계법인, 개인이면 officers·employees·stakes로 임원·직원·주주, 그 밖은 기타특수관계인. 임원·직원의 배우자 등이 지분 없이 상대방이면 relations.livelihood_shared의 생계 사실관계로 제8항제3호(생계를 함께하는 친족)를 판정 — 사실이 모자라 입력 확인 필요가 나오면 비특수관계인으로 넘기지 않고 확인할 항목·필요 자료를 돌려준다. 대상도 주면 대조만 하고 특수관계 여부(또는 규칙 제44조 6·7·7의2호에서 직원 여부)가 다르면 입력 확인 필요. (1)차입금 구분 — 채권자불분명(영 제51조제1항)·비실명(영 제51조제2항)·건설자금(영 제52조)은 영 제55조 순위로 먼저 손금불산입하고, 기업구매자금대출·금융회사 등 제외 차입금(영 제53조제4항)과 함께 업무무관 산식의 지급이자·차입금에서 뺀다. (2)가지급금 — 비특수관계인 대여는 제외, 규칙 제44조 각 호(미지급소득 소득세 대납은 총결정세액×미지급소득÷종합소득금액 한도, 직원 급료 가불은 월정급여 범위, 우리사주는 해당 회사 주식만, 중소기업 직원 주택자금 7의2호는 2020.1.1. 이후 개시 사업연도부터) 제외. (3)적수 — 대여일 산입·회수일 불산입·말일 산입, 동일인 가수금 적수 상계(영 제53조제3항, 약정으로 상계 불가면 안 함 — 규칙 제28조제2항). (4)업무무관 = 지급이자 × min(자산 적수, 차입금 적수) ÷ 차입금 적수(원 미만 절사).
결과: 순위별 손금불산입·소득처분(채권자불분명·비실명 대표자 상여·원천세 기타사외유출, 건설자금 유보, 업무무관 기타사외유출), 가지급금별 제외 판단, 동일인별 적수, 인정이자는 deemed_interest로 이어 계산할 movements 안내. 지원 2016~2026 사업연도.
지원 안 함: 일반차입금 건설자금이자 자본화 선택(법 제28조제2항), 업무무관자산 취득가액·적수 산정(영 제49조, 직접 적수 입력), 상대방 없이 대상만 준 가지급금의 특수관계 여부(입력 그대로 씀), 비소액주주등의 직원과 생계를 함께하는 친족(영 제2조제8항제3호가목 중 주주의 직원)·대표이사 구분(officers에 대표 표시 없음 — 임원으로 봄), 금융회사 주된 수익사업 판단 — 해당하면 입력 확인 필요 또는 직접 적수 입력. 근거(법인세법 제28조, 시행령 제51조~제53조·제55조·제106조, 시행규칙 제28조·제44조)."""
    loans = [l if isinstance(l, Loan) else Loan.model_validate(l) for l in loans]   # 파이썬에서 dict로 바로 불러도 같게
    simple = not (advances or deposits or year or fiscal_start or fiscal_end) and all(
        l.jeoksu is not None and l.kind is None and l.rate is None and l.principal is None and l.withholding is None for l in loans)
    if simple:
        r = C.nonbusiness_interest([(int(l.interest), int(l.jeoksu)) for l in loans])(nonbusiness_jeoksu)
        return _ok(r, "법인세법 제28조①4호, 시행령 제53조", 산식="지급이자 × min(1, 업무무관 적수 ÷ 차입금 적수)")
    try:
        case = None
        if relations is not None:
            from .audit.agents.related_intake import normalize, to_case
            rj = dict(relations)
            case = to_case(normalize(rj))
            case["group_exempt"] = {norm_name(k): v for k, v in (rj.get("group_exempt") or {}).items()}
        r, calc, 판단, pointer = C.nonbusiness_interest_judge([l.model_dump() for l in loans], advances, deposits,
                                                            nonbusiness_jeoksu, year, fiscal_start, fiscal_end,
                                                            company=norm_name(company) if company else None, relations=case)
    except _NoYearTable:
        raise                                   # 연도표 없음은 _guard가 {"error", "주의"}로(종전 Exception 기반 때와 같게)
    except (ValueError, KeyError, TypeError) as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
    extra = {"계산": calc, "판단": 판단}
    if pointer:
        extra["인정이자_연결"] = pointer
    _fy = re.findall(r"\d{4}-\d{2}-\d{2}", str(calc.get("사업연도") or ""))
    _밖 = [f"{nm}[{i}].{k} {a[k][:10]}" for nm, rows in (("advances", advances), ("deposits", deposits)) for i, a in enumerate(rows or [])
          for k in ("지급일", "일자") if len(_fy) == 2 and isinstance(a, dict) and isinstance(a.get(k), str) and a[k][:10] > _fy[1]]
    if any((a or {}).get("대상") == "특수관계법인" and (a or {}).get("사유", "업무무관대여") in ("업무무관대여", "가지급금", "기타") for a in (advances or [])):
        extra["주의"] = [
            "특수관계법인 대여금이 '업무와 관련 없는' 것인지는 이 도구가 판정하지 않음 — 입력한 대로 업무무관 가지급금으로 계산. "
            "영업활동과 관련된 대여로 판단되면 그 대여금을 advances에서 빼고 다시 계산(지급이자 손금불산입액이 줄어듦). "
            "판단 근거는 조문 MCP(korean-tax-mcp) search_tax_rulings(query='해외현지법인 대여금 업무무관 가지급금')",
            "해외 자회사 대여금은 정상이자 조정(국제조세조정에 관한 법률, deemed_interest의 foreign_related)과 이 지급이자 손금불산입이 따로 적용될 수 있음(서면인터넷방문상담2팀-1931, 2007.10.25.) — 업무무관 가지급금에 해당할 때에 한함"]
    return _ok(r, "법인세법 제28조①·" + ("⑤" if (r and calc["사업연도"][:4] <= "2018") else "③") +
               ", 시행령 제51조·제53조·제55조·제106조, 시행규칙 제28조·제44조" +
               ("; 특수관계인: " + ", ".join(dict.fromkeys(x["특수관계_판정"]["근거"] for x in calc["가지급금"] if "특수관계_판정" in x))
                if any("특수관계_판정" in x for x in calc["가지급금"]) else ""),
               산식="순위(영 제55조) 채권자불분명 → 비실명 → 건설자금 → 지급이자 × min(업무무관 적수, 차입금 적수) ÷ 차입금 적수",
               **(extra | ({"주의": extra.get("주의", []) + [f"{', '.join(_밖)} — 사업연도({_fy[0]}~{_fy[1]}) 뒤 날짜라 이 사업연도 적수는 0으로 계산함. "
                                                          "날짜나 year를 확인"]} if _밖 else {})))


@mcp.tool(annotations=CALC)
@_guard
def business_car_expense(year: YEAR, upkeep: Annotated[int, Field(description="유지비(유류·보험·수선 등, 원)")],
                         depreciation: Annotated[int, Field(description="세법상 감가상각비(5년 정액, 원)")],
                         booked_depreciation: Annotated[int, Field(description="장부상 감가상각비(원)")],
                         log_kept: Annotated[bool, Field(description="운행기록부 작성 여부")],
                         business_ratio: Annotated[float | None, Field(description="운행기록상 업무사용비율(소수, 작성 시, 0~1)")] = None,
                         months: Annotated[int, Field(description="보유 월수(1~12)")] = 12,
                         rental_corp: Annotated[bool, Field(description="부동산임대업 주업 등 특정법인")] = False,
                         plate_ok: Annotated[bool, Field(description="법인업무용 자동차등록번호판 부착 여부(2024.1.1. 이후 취득·임차 차량 중 취득가액(임차는 기준가액) 8천만원 이상인 차량만 대상 — acquisition_cost를 주면 기준 미만 차량엔 적용하지 않음)")] = True,
                         acquisition_cost: Annotated[int | None, Field(description="차량 취득가액(원, 임차는 기준가액). 8천만원 미만이면 번호판 요건 대상이 아니므로 plate_ok=False여도 업무사용비율 그대로", ge=0)] = None,
                         fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
                         fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None,
                         share_from_2024: Annotated[float | None, Field(description="관련비용(유지비·감가상각비) 중 2024.1.1. 이후 지출분의 비율(0~1, 선택) — 사업연도가 2024.1.1.을 걸칠 때 번호판 요건 적용분. 없으면 사업연도 일수로 안분", ge=0, le=1)] = None,
                         registered_on: Annotated[str | None, Field(description="차량 등록일(임차는 임차 개시일) YYYY-MM-DD(선택) — 2024.1.1. 전 등록·임차 차량은 법인업무용 번호판 부착 대상이 아님(국토교통부 고시 제2023-954호 부칙 제2조)")] = None) -> dict:
    """Business passenger car expenses disallowance: business-use ratio, KRW 8M depreciation cap (업무용승용차 관련비용).
    업무용승용차 관련비용 손금불산입(업무사용비율·사적사용·미작성 시 기준비율·감가상각 연 800만 원 한도). 언제: 임원·직원이 사용하는 승용차 관련비용을 어디까지 손금으로 인정할지 계산할 때.
입력: 사업연도(2016~2026, 개시일이 속하는 해) → year, 유지비(유류·보험·수선 등, 원) → upkeep, 세법상 감가상각비(5년 정액, 원) → depreciation, 장부상 감가상각비(원) → booked_depreciation, 운행기록부 작성 여부 → log_kept, 업무사용비율(소수, 작성 시) → business_ratio, 보유 월수(1~12) → months, 부동산임대업 주업 등 특정법인 여부 → rental_corp, 법인 전용번호판 부착 여부 → plate_ok,
  사업연도 개시일·종료일 → fy_start·fy_end, 2024.1.1. 이후 지출분 비율 → share_from_2024(선택).
기준일: 번호판 요건(영 제50조의2제4항 단서)은 2024.1.1. 이후 지출하는 관련비용부터(대통령령 제34266호 부칙 제7조). 사업연도가 2024.1.1.을 걸치면 그 뒤 지출분만 업무사용금액 0원 —
  share_from_2024가 없으면 사업연도 일수로 안분. 날짜가 없으면 사업연도 표(2024 개시부터)로 보고 2023 사업연도면 주의를 붙임.
결과: 업무사용비율·손금불산입·감가상각 한도 등, 근거(법인세법 제27조의2, 시행령 제50조의2)."""
    _e = _neg_err(("upkeep", upkeep, "유지비"), ("depreciation", depreciation, "세법상 감가상각비"), ("booked_depreciation", booked_depreciation, "장부상 감가상각비"))
    if _e:
        return _e
    if log_kept and business_ratio is None:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["log_kept=True(운행기록부 작성)면 business_ratio(운행기록상 업무사용비율, 소수 0~1) 필요 — 운행기록부를 쓰지 않았으면 log_kept=False"]}
    plate_applies = (acquisition_cost is None) or (acquisition_cost >= 80_000_000)
    주의, 기준 = [], None
    등록_전차량 = False
    if registered_on is not None:
        try:
            reg = date.fromisoformat(registered_on)
        except ValueError:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"registered_on='{registered_on}' — YYYY-MM-DD 형식"]}
        if reg < date(2024, 1, 1) and plate_applies:
            plate_applies, 등록_전차량 = False, True
    elif not plate_ok and plate_applies:
        주의.append("번호판 부착 대상은 2024.1.1. 이후 등록하거나 임차한 차량(국토교통부 고시 제2023-954호 부칙 제2조) — "
                  "그 전 차량이면 registered_on을 넣어 다시 계산(그 차량은 미부착이어도 업무사용비율 그대로)")
    if not plate_ok and plate_applies and (fy_start is not None or fy_end is not None):
        from .engine import date_basis as DB
        fs, fe, _ = DB.fiscal_year(year, fy_start, fy_end)
        if fe < date(2024, 1, 1):
            share = 0.0
        elif fs >= date(2024, 1, 1):
            share = 1.0
        else:
            share = share_from_2024 if share_from_2024 is not None else DB.days_overlap(fs, fe, date(2024, 1, 1), fe) / ((fe - fs).days + 1)
        기준 = {"사업연도": f"{fs.isoformat()}~{fe.isoformat()}", "번호판요건_적용분": round(share, 6),
               "안분": "share_from_2024 입력" if share_from_2024 is not None and 0 < share < 1 else ("사업연도 일수" if 0 < share < 1 else "전부" if share == 1 else "없음(2024.1.1. 전 지출)")}
        base = C.business_car(year, upkeep, depreciation, booked_depreciation, log_kept, business_ratio, months, rental_corp, True)
        eff = base["업무사용비율"] * (1 - share)    # 2024.1.1. 이후 지출분은 업무사용금액 0원(영 제50조의2④ 단서), 그 전 지출분은 종전 비율
        r = C.business_car(year, upkeep, depreciation, booked_depreciation, True, eff, months, rental_corp, True)
        r["번호판 요건"] = (f"2024.1.1. 이후 지출분 비율 {share:.4f} — 그 부분 업무사용금액 0원, 나머지는 업무사용비율 {base['업무사용비율']:.4f} 그대로(대통령령 제34266호 부칙 제7조)"
                         if 0 < share < 1 else ("사업연도 전체가 2024.1.1. 이후 지출 — 업무사용금액 0원" if share == 1 else "2024.1.1. 전 지출분만 — 번호판 요건 적용 안 함"))
        return _ok(r, "법인세법 제27조의2, 시행령 제50조의2④ 단서, 대통령령 제34266호 부칙 제7조", 산식="업무사용비율 = 종전 비율 × (1 − 2024.1.1. 이후 지출분 비율), 감가상각 업무사용분 연 800만원 한도", 기준=기준)
    if not plate_ok and plate_applies and year == 2023:
        주의.append("번호판 요건은 2024.1.1. 이후 지출분부터(대통령령 제34266호 부칙 제7조) — 2023 개시 사업연도를 역년으로 보고 적용하지 않았음. 사업연도가 2024년까지 걸치면 fy_start·fy_end를 넣는다")
    r = C.business_car(year, upkeep, depreciation, booked_depreciation, log_kept, business_ratio, months, rental_corp, plate_ok or not plate_applies)
    if not plate_ok and 등록_전차량:
        r["번호판 요건"] = (f"등록·임차일 {registered_on} — 2024.1.1. 전 차량이라 법인업무용 번호판 부착 대상 아님(국토교통부 고시 제2023-954호 부칙 제2조: "
                         "시행일 이후 등록·대여 자동차부터 적용, 그 전 차량은 교체할 수 있음) — 미부착이어도 업무사용비율 그대로 적용. "
                         "고시 부칙을 세법 요건(영 제50조의2④ 단서)에 그대로 잇는 것은 해석이므로 세무 대리인 확인 권장")
    elif not plate_ok and not plate_applies:
        r["번호판 요건"] = (f"취득가액 {acquisition_cost:,}원 < 80,000,000원 → 법인업무용 번호판 부착 대상 아님 — 미부착이어도 업무사용비율 그대로 적용. "
                         "8천만원 기준은 국토교통부 운영 기준(2023.11.2. 고시 개정 행정예고 보도자료 '차량가액 8천만원 이상', 2024.4. 참고자료 '임차기간 합산 1년 이상'): "
                         "법인세법 시행규칙 제27조의2②가 넘기는 「자동차 등록번호판 등의 기준에 관한 고시」 본문에는 금액이 없음")
    elif not plate_ok and acquisition_cost is None:
        r["번호판 요건"] = "취득가액을 주지 않아 번호판 요건 대상으로 보고 업무사용금액 0원 적용 — 8천만원 미만 차량이면 acquisition_cost를 넣어 다시 계산"
    return _ok(r, "법인세법 제27조의2, 시행령 제50조의2", 산식="미작성 시 업무사용비율 = min(1, 기준금액 ÷ 총비용), 감가상각 업무사용분 연 800만원 한도", **({"주의": 주의} if 주의 else {}))


@mcp.tool(annotations=CALC)
@_guard
def donation_limit(year: YEAR, base_income: WON,
                   special: WON = 0, general: WON = 0,
                   carried_loss: WON = 0,
                   special_carry: WON = 0, general_carry: WON = 0,
                   sme: Annotated[bool, Field(description="중소기업 여부")] = True,
                   social_enterprise: Annotated[bool, Field(description="사회적기업 여부 — 일반한도율: 2019.1.1. 이후 신고분 20%(법률 제16008호 부칙 제4조제1항, 역년이면 2018 사업연도부터), 2026.1.1. 이후 개시 사업연도 30%, 그 전 10%")] = False,
                   fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
                   fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None,
                   filing_date: Annotated[str | None, Field(description=_FILING_DESC)] = None) -> dict:
    """Corporate donation limit (special 50%, general 10%), excess and carryforward (기부금 한도).
    기부금 손금산입 한도(특례기부금 50%, 일반기부금 10%)와 한도초과·이월. 언제: 기부금을 손금산입할 때 한도와 한도초과액을 구한다.
입력: 기준소득(과세표준 계산 전 소득금액, 원) → base_income, 특례기부금 지출액(원) → special, 일반기부금 지출액(원) → general, 결손금(원) → carried_loss, 특례 이월액(원) → special_carry, 일반 이월액(원) → general_carry, 중소기업 여부 → sme, 사회적기업 여부 → social_enterprise, 사업연도(2016~2026, 개시일이 속하는 해) → year,
  사업연도 개시일·종료일 → fy_start·fy_end, 신고일 → filing_date(선택).
기준일: 이월분 먼저 공제(제24조제6항)는 2020.1.1. 이후 과세표준 신고분(법률 제16833호 부칙 제4조), 사회적기업 20%는 2019.1.1. 이후 신고분(법률 제16008호 부칙 제4조제1항),
  30%는 2026.1.1. 이후 개시 사업연도 지출분(법률 제21217호 부칙 제3조), 결손금 차감 한도는 2021.1.1. 이후 개시 사업연도 지출분(법률 제17652호 부칙 제6조).
  신고일은 filing_date, 없으면 fy_end(없으면 역년 종료일)의 신고기한으로 봄. 날짜를 주지 않고 경계 연도면 주의를 붙임.
결과: 한도·한도초과·이월 손금산입, 근거(법인세법 제24조)."""
    from .engine import date_basis as DB
    over = {}
    주의, 기준 = [], None
    if fy_start is not None or fy_end is not None or filing_date is not None:
        fs, fe, _ = DB.fiscal_year(year, fy_start, fy_end)
        filed, est = DB.filing_day(fe, filing_date)
        over["carry_first"] = filed >= date(2020, 1, 1)                         # 법률 16833 부칙§4
        if year <= 2025:                                                          # 30%는 개시 사업연도(21217 부칙§3) — 연도표 그대로
            over["social_ratio"] = C.YEAR[2018]["기부금_사회적기업_비율"] if filed >= date(2019, 1, 1) else 0   # 법률 16008 부칙§4①, 0 = 종전 10%
        기준 = {"사업연도": f"{fs.isoformat()}~{fe.isoformat()}", "신고일": filed.isoformat() + (" (신고기한 추정)" if est else ""),
               "이월분_먼저": over["carry_first"]}
        if "social_ratio" in over and social_enterprise:
            기준["사회적기업_비율"] = over["social_ratio"] or None
        _due = _late_due(fe, filing_date)
        if _due is not None:
            over_d = dict(over, carry_first=_due >= date(2020, 1, 1))
            if "social_ratio" in over:
                over_d["social_ratio"] = C.YEAR[2018]["기부금_사회적기업_비율"] if _due >= date(2019, 1, 1) else 0
            _matters = (over_d["carry_first"] != over["carry_first"] and (special_carry or general_carry)) or \
                       (social_enterprise and over_d.get("social_ratio") != over.get("social_ratio"))
            if _matters:
                _alt = C.donation(base_income, carried_loss, special, general, special_carry, general_carry, sme, social_enterprise, year=year, **over_d)
                주의.append(_LATE_NOTE.format(filed=filed.isoformat(), due=_due.isoformat(), key="신고기한기준_결과")
                          + " (법률 제16833호 부칙 제4조·제16008호 부칙 제4조제1항)")
                over["_alt"] = {"이월분_먼저": over_d["carry_first"], **({"사회적기업_비율": over_d.get("social_ratio") or None} if social_enterprise else {}), "결과": _alt}
    else:
        if year in (2018, 2019) and (special_carry or general_carry):
            주의.append("이월분 먼저 공제는 2020.1.1. 이후 신고분부터(법률 제16833호 부칙 제4조) — 역년 사업연도로 보고 판정. 사업연도가 역년과 다르면 fy_start·fy_end 또는 filing_date를 넣는다")
        if year in (2017, 2018) and social_enterprise:
            주의.append("사회적기업 20%는 2019.1.1. 이후 신고분부터(법률 제16008호 부칙 제4조①) — 역년 사업연도로 보고 판정. 사업연도가 역년과 다르면 fy_start·fy_end 또는 filing_date를 넣는다")
    _alt_d = over.pop("_alt", None)
    r = C.donation(base_income, carried_loss, special, general, special_carry, general_carry, sme, social_enterprise, year=year, **over)
    extra = {k: v for k, v in (("기준", 기준), ("주의", 주의)) if v}
    if _alt_d:
        extra["신고기한기준_결과"] = _alt_d
    return _ok(r, "법인세법 제24조" + (", 법률 제16833호 부칙 제4조·제16008호 부칙 제4조(신고일 기준)" if 기준 else ""),
               산식="특례 = (기준소득 − 결손금) × 50%, 일반 = (기준소득 − 결손금 − 특례 손금산입) × 10%(사회적기업: 2019.1.1. 이후 신고분 20%, 2026 개시 사업연도부터 30%)", **extra)


# ── 비영리내국법인 고유목적사업준비금 손금산입 한도 (법 제29조) ──

@mcp.tool(annotations=CALC)
@_guard
def nonprofit_reserve_limit(year: Annotated[int, Field(description="사업연도(2016 이상. 조세특례제한법 제74조 100% 특례는 2028년 이전 사업연도까지)")],
                            interest_income: Annotated[int, Field(description="이자소득 금액(비영업대금의 이익 제외, 원, ≥0)")] = 0,
                            dividend_income: Annotated[int, Field(description="배당소득 금액(상증세 과세가액 산입 주식 배당 제외, 원, ≥0)")] = 0,
                            welfare_loan_interest: Annotated[int, Field(description="특별법 비영리법인 복지사업 융자이자(원, ≥0, 기본 0)")] = 0,
                            other_income: Annotated[int, Field(description="그 밖의 수익사업 소득(원) — 결손이면 음수")]=0,
                            reserve_booked: Annotated[int, Field(description="계상액(원, ≥0)")] = 0,
                            entity: Annotated[str, Field(description="법인 종류: '일반'(기본, 50%) | '공익법인_장학'(80%) | '조특법74'(2028년까지 100%, 이후 50%) — 학교법인·사회복지법인·국립대병원·도서관·박물관 등")]="일반",
                            interest_separate_tax: Annotated[bool, Field(description="제62조 분리과세 선택으로 이자소득을 한도에서 제외 여부(기본 False)")] = False) -> dict:
    """Nonprofit corporation reserve for proper purpose business deduction limit (고유목적사업준비금).
    비영리내국법인 고유목적사업준비금 손금산입 한도(법인세법 제29조제1항·제5항제4호·제7항, 조세특례제한법 제74조제1항).
    언제: 비영리내국법인이 고유목적사업준비금을 손금에 계상할 때 손금산입 한도와 한도초과액을 구한다.
    입력:
      · year — 사업연도(2016 이상). 조세특례제한법 제74조 100% 특례는 2028년 이전 사업연도까지, 그 뒤는 50%로 계산하고 주의에 표시.
      · interest_income — 이자소득 금액(비영업대금의 이익 제외, 원, ≥0).
      · dividend_income — 배당소득 금액(상증세 과세가액 산입 주식 배당 제외, 원, ≥0).
      · welfare_loan_interest — 특별법 비영리법인 복지사업 융자이자(원, ≥0, 기본 0).
      · other_income — 그 밖의 수익사업 소득(원, 결손이면 음수).
      · reserve_booked — 계상액(원, ≥0, 필수).
      · entity — 법인 종류: '일반'(기본, 50%) | '공익법인_장학'(80%) | '조특법74'(2028년까지 100%, 이후 50%).
      · interest_separate_tax — 제62조 분리과세 선택으로 이자소득을 한도에서 제외 여부(기본 False).
    결과: 이자배당등_합계·기타수익사업_소득·적용률·기타분_한도·한도·계상액·손금산입액·한도초과액·판단·근거.
    근거: 법인세법 제29조제1항(+ 조특법74면 조세특례제한법 제74조)."""
    if entity not in ("일반", "공익법인_장학", "조특법74"):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"entity='{entity}'은(는) 지원하지 않음 — 허용값: '일반', '공익법인_장학', '조특법74'"],
                "허용값": {"일반": {}, "공익법인_장학": {}, "조특법74": {}}}
    try:
        r = NP.nonprofit_reserve_limit(year, interest_income, dividend_income, welfare_loan_interest,
                                        other_income, reserve_booked, entity, interest_separate_tax)
    except ValueError as e:
        return {"error": f"입력 오류: {e}"}
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), **({"주의": r.get("주의", [])} if r.get("주의") else {}))


@mcp.tool(annotations=CALC)
@_guard
def bad_debt_allowance(receivables: WON, loss_rate: Annotated[float, Field(description="대손실적률(소수, 예: 0.02 = 2%)", ge=0, le=1)],
                       set_amount: WON, prior_disallowed: WON = 0) -> dict:
    """Bad debt allowance limit: receivables x max(1%, loss ratio) and excess (대손충당금 한도).
    대손충당금 한도(채권잔액 × max(1%, 대손실적률))와 한도초과. 언제: 매출채권 등에 대해 대손충당금을 설정할 때 손금산입 한도를 구한다.
입력: 채권잔액(원) → receivables, 대손실적률(소수, 예: 0.02 = 2%) → loss_rate, 설정할 대손충당금(원) → set_amount, 이전 disallowed(원) → prior_disallowed.
결과: 한도·한도초과, 근거(법인세법 제34조, 시행령 제61조제2항). Bad debt allowance limit."""
    return _ok(C.bad_debt_allowance(receivables, loss_rate, set_amount, prior_disallowed), "법인세법 제34조, 시행령 제61조②")


class ThinCapLoan(BaseModel):
    model_config = {"extra": "forbid"}
    name: str | None = None              # 차입금 이름(결과 표시용)
    kind: str                            # 직접(제22조제2항제1호) | 특수관계인(제2호) | 보증(제3호) — 영문 direct·related·guarantee도 받음
    rate: float                          # 연 이자율(소수)
    jeoksu: int | None = None            # 차입금 적수(일별 잔액 합계, 원·일)
    average_balance: int | None = None   # 적수 ÷ 연중 일수(원)
    balance: int | None = None           # 잔액(원) — 사업연도 중 변동 없다고 보고 계산
    borrowed_on: str | None = None       # 차입일 YYYY-MM-DD — 같은 이자율 차입금의 순서(늦은 것부터)
    interest: int | None = None          # 그 차입금의 사업연도 지급이자(원, 선택 — 대조용)


def _thin_cap_recalc(amount, recipient_type, country, interest_treaty_rate, dividend_treaty_rate, 근거):
    """배당 처분액의 원천징수 재계산 — 개인은 소득세, 법인은 법인세 차액(0.59.0)."""
    interest_wh = I.nonresident_withholding("이자", amount, recipient_type, country, interest_treaty_rate)
    dividend_wh = I.nonresident_withholding("배당", amount, recipient_type, country, dividend_treaty_rate)
    diff_income = dividend_wh["원천징수세액"] - interest_wh["원천징수세액"]
    diff_local = dividend_wh["지방소득세"] - interest_wh["지방소득세"]
    return {
        "대상 금액(손금불산입 이자)": amount,
        "이자 기준 원천징수세액": interest_wh["원천징수세액"],
        "이자 기준 지방소득세": interest_wh["지방소득세"],
        "배당 기준 원천징수세액": dividend_wh["원천징수세액"],
        "배당 기준 지방소득세": dividend_wh["지방소득세"],
        ("법인세 차액" if recipient_type == "법인" else "소득세 차액"): diff_income,
        "지방소득세 차액": diff_local,
        "근거": 근거,
    }


@mcp.tool(annotations=CALC)
@_guard
def thin_capitalization(equity: WON,
                        borrowings: Annotated[int | None, Field(description="국외지배주주등 차입금 합계(원). loans를 넣으면 생략(넣으면 loans 평균잔액 합계와 대조)", ge=0)] = None,
                        total_interest: Annotated[int | None, Field(description="그 차입금의 지급이자 총액(원). loans를 넣으면 생략(넣으면 loans의 interest 합계와 대조)", ge=0)] = None,
                        ratio: Annotated[float | int, Field(description="적용 배수(기본적으로 2, 금융업 등 업종 배수는 별도 확인)")] = 2,
                        year: YEAR = 2026,
                        recipient_residence_country: Annotated[str | None, Field(description="수취인 거주지국(ISO 2자 코드 또는 국명). 지정 시 배당 처분에 따른 원천징수 재계산 제공")] = None,
                        interest_treaty_rate: Annotated[float | None, Field(description="이자 조세조약 제한세율(소수, 예: 0.12 = 12%). 생략 시 국내세율 적용")] = None,
                        dividend_treaty_rate: Annotated[float | None, Field(description="배당 조세조약 제한세율(소수, 예: 0.15 = 15%). 생략 시 국내세율 적용")] = None,
                        recipient_type: Annotated[Literal['개인', '법인'], Field(description="수취인 구분 — 개인(비거주자) / 법인(외국법인)")] = '개인',
                        loans: Annotated[list[ThinCapLoan] | None, Field(description="차입금별 목록(선택) [{name?, kind: '직접'(국외지배주주 차입)|'특수관계인'(국외지배주주의 특수관계인 차입)|'보증'(국외지배주주 지급보증 제3자 차입), rate: 연 이자율(소수), jeoksu(차입금 적수, 원·일) | average_balance(적수 ÷ 연중 일수) | balance(잔액 — 변동 없다고 보고 계산) 중 하나, borrowed_on?: 차입일 YYYY-MM-DD(같은 이자율이면 필수), interest?: 지급이자(대조용)}]. 넣으면 이자율 높은 차입금부터 초과분에 배정하고 직접분 배당·나머지 기타사외유출로 나눔")] = None,
                        days_in_year: Annotated[int | None, Field(description="연중 일수(선택, loans 계산용). 생략 시 역년 사업연도로 보고 365일(윤년 366일)", ge=1, le=366)] = None) -> dict:
    """Thin capitalization: non-deductible interest on excess debt from foreign controlling shareholders (과소자본).
    과소자본 손금불산입(국제조세조정에 관한 법률 제22조, 2020 사업연도까지 제14조). 언제: 국외지배주주로부터 차입한 금액이 출자금액의 기준 배수(기본 2배, 금융업 6배)를 초과할 때 초과분 지급이자를 손금불산입한다. 직접 차입·지급보증 차입이 섞여 있거나 이자율이 다른 차입금이 여럿이면 loans로 차입금별로 넣는다.
입력: 국외지배주주 출자금액(원) → equity, 차입금액(원) → borrowings, 지급이자 총액(원) → total_interest, 적용 배수(기본 2) → ratio, 사업연도(2016~2026) → year, 수취인 거주지국 → recipient_residence_country, 이자 조세조약 제한세율(소수) → interest_treaty_rate, 배당 조세조약 제한세율(소수) → dividend_treaty_rate, 수취인 구분(개인/법인) → recipient_type, 차입금별 목록 → loans(이때 borrowings·total_interest 생략), 연중 일수 → days_in_year.
출자금액(equity): 사업연도 종료일 현재 max(자산 − 부채(충당금 포함, 미지급 법인세 제외), 납입자본금) × 국외지배주주 납입자본금비율(시행령 제47조, 2020년까지 구 시행령 제25조제3항). 사업연도 중 자본이 변동했으면 나누어 계산한 적수 ÷ 연중 일수를 넣는다.
loans 없이: 손금불산입 이자 = 지급이자 × 초과차입금 ÷ 총차입금(평균 이자율), 처분은 전부 배당으로 봄(종전 계산).
loans로: 초과차입금적수 = 차입금 적수 합계 − 출자금액 적수 × 배수를 이자율 높은 차입금부터(같은 이자율이면 차입일이 늦은 것부터, 2021년부터는 이자율·차입일이 모두 같으면 적수 비율 안분) 채우고 차입금별 손금불산입 이자 = 배정 적수 × 이자율 ÷ 연중 일수(시행령 제48조, 시행규칙 별지 제24호서식(갑); 2020년까지 구 시행령 제25조제1항). 처분은 직접 차입분 배당, 특수관계인·지급보증 차입분 기타사외유출(시행령 제49조, 2020년까지 구 시행령 제25조제6항). 세무조정 항목을 함께 돌려줌(income_adjustment_total에 그대로).
결과: 초과차입금·손금불산입 이자·처분(배당/기타사외유출), loans를 넣으면 차입금별 배정·배당/기타사외유출 처분액·세무조정, recipient_residence_country 지정 시 배당 처분액의 원천징수 재계산(수취인 법인이면 '법인세 차액', 개인이면 '소득세 차액'), 근거(그해 조문 — 2021년부터 국제조세조정에 관한 법률 제22조·시행령 제46조~제50조, 2020년까지 전부개정 전 제14조·시행령 제24조~제26조). 다루지 않음: 소득 대비 과다이자(제24조) 금액, 정상 차입조건 증명(제22조제4항)에 따른 제외. Thin capitalization disallowance."""
    법조, 영조 = C.thin_cap_basis(year)
    from .engine.calc_income import _load_issues
    if loans:
        return _thin_cap_by_loans(equity, borrowings, total_interest, ratio, year, recipient_residence_country,
                                  interest_treaty_rate, dividend_treaty_rate, recipient_type, loans, days_in_year)
    if borrowings is None or total_interest is None:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["borrowings·total_interest가 필요 — 또는 loans(차입금별 목록)를 넣는다"]}
    base = C.thin_capitalization(equity, borrowings, total_interest, ratio, year)
    result = {"결과": base, "근거": f"국제조세조정에 관한 법률 {법조}, 시행령 {영조}"}

    # 쟁점 부착 (issues.json에서 읽음, 하드코딩 금지)
    result["쟁점"] = _load_issues().get("thin_capitalization", [])
    if recipient_residence_country:
        disallowed_interest = base["손금불산입 이자"]
        if disallowed_interest > 0:
            # 이자 기준 원천징수 (기존 이자소득 처분 가정) vs 배당 기준 원천징수 (국조법 제22조② 배당 처분)
            result["결과"]["원천징수 재계산"] = _thin_cap_recalc(
                disallowed_interest, recipient_type, recipient_residence_country, interest_treaty_rate, dividend_treaty_rate,
                f"국조법 {법조} {'②' if 법조 == '제22조' else '①'} 배당 처분 → 소득세법 제119조 2호 / 법인세법 제93조 2호 배당소득")
    return result


def _thin_cap_by_loans(equity, borrowings, total_interest, ratio, year, country, interest_treaty_rate,
                       dividend_treaty_rate, recipient_type, loans, days_in_year):
    """thin_capitalization의 loans 경로(0.59.0) — 이자율 순 배정, 직접·특수관계인·보증 처분 분리."""
    from .engine.calc_income import _load_issues
    items = [(l if isinstance(l, ThinCapLoan) else ThinCapLoan.model_validate(l)).model_dump() for l in loans]
    r = C.thin_capitalization_loans(equity, items, ratio, year, days_in_year)
    if "error" in r:
        return r
    res, B, 주의 = r["결과"], r["근거표"], list(r["주의"])
    문제 = []
    if borrowings is not None and borrowings != round(res["총차입금(평균잔액)"]):
        문제.append(f"borrowings={borrowings:,} — loans 평균잔액 합계 {round(res['총차입금(평균잔액)']):,}와 다름. loans를 넣으면 borrowings는 생략한다")
    if total_interest is not None:
        ints = [i["interest"] for i in items]
        if any(v is None for v in ints):
            문제.append("total_interest를 넣었는데 interest가 없는 차입금이 있음 — loans를 넣으면 total_interest는 생략하거나 차입금마다 interest를 넣는다")
        elif sum(ints) != total_interest:
            문제.append(f"total_interest={total_interest:,} — loans의 interest 합계 {sum(ints):,}와 다름")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    old = year <= 2020
    주의.insert(0, C.thin_cap_order_note(year))
    주의.append(("정상적인 차입 규모·조건임을 증명한 차입금의 이자는 이 규정을 적용하지 않음(" +
               ("구 국제조세조정에 관한 법률 제14조제3항" if old else "국제조세조정에 관한 법률 제22조제4항, 시행령 제51조") +
               ") — 이 도구는 증명 여부를 판단하지 않음" + ("" if old else ". 차입금 배수가 비교대상배수를 넘으면 그 배수를 기준배수로 보고 시행령 제48조를 준용(시행령 제51조제2항) — 그때는 ratio에 비교대상배수를 넣는다")))
    세무조정 = [a for a in (
        _adj("과소자본 지급이자(국외지배주주 차입분)", "손금불산입", res["배당 처분"], "배당", f"{B['법']}, {B['처분']}"),
        _adj("과소자본 지급이자(특수관계인·지급보증 차입분)", "손금불산입", res["기타사외유출 처분"], "기타사외유출", f"{B['법']}, {B['처분']}"),
    ) if a["금액"]]
    if country and res["배당 처분"] > 0:
        res["원천징수 재계산"] = _thin_cap_recalc(
            res["배당 처분"], recipient_type, country, interest_treaty_rate, dividend_treaty_rate,
            f"배당 처분액(국외지배주주 직접 차입분)만 — {B['처분']}. 이미 원천징수한 이자 세액과 상계({B['상계']}"
            + ("" if old else ", 납부·환급 신청은 시행령 제52조") + ") → "
            + ("법인세법 제93조제2호" if recipient_type == "법인" else "소득세법 제119조제2호") + " 배당소득")
        if res["기타사외유출 처분"]:
            주의.append("기타사외유출 처분분(특수관계인·지급보증 차입분)은 배당으로 보지 않아 원천징수 재계산에 넣지 않음")
    elif country and res["기타사외유출 처분"] and not res["배당 처분"]:
        주의.append("손금불산입액이 모두 기타사외유출 처분분(특수관계인·지급보증 차입분)이라 배당 원천징수 재계산 없음")
    return _ok(res, f"{B['법']}, {B['배정']}, {B['처분']}",
               계산=r["계산"], 세무조정=세무조정, 주의=주의, 쟁점=_thin_cap_issues_with_loans(_load_issues().get("thin_capitalization", [])))


def _thin_cap_issues_with_loans(issues: list) -> list:
    """loans로 차입금 종류(직접·특수관계인·보증)와 적수를 이미 받았으면 쟁점에서 그 부분('보증·간접차입 포함 여부', 차입금 적수)을 뺀다."""
    out = []
    for it in issues:
        it = dict(it)
        if it.get("조건") == "항상":
            it["쟁점"] = "출자금액 산정 시점(사업연도 종료일, 자본이 변동했으면 적수)이 결과를 바꿈 — 차입금 종류·적수는 loans 입력대로 계산"
            it["확인할 자료"] = ["사업연도 중 자본 변동(출자금액 적수)", "loans의 차입금별 적수·이자율이 차입 계약서·원장과 맞는지"]
        out.append(it)
    return out


@mcp.tool(annotations=CALC)
@_guard
def missing_receipt_disallowance(year: YEAR, items: Annotated[list[ReceiptItem], Field(description="[{amount: 1회 지출액(원), qualified: 적격증빙 여부, congratulatory: 경조금 여부, spent_on?: 지출일 YYYY-MM-DD}]")],
                                 fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
                                 fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None) -> dict:
    """Missing qualified receipts: non-deductible entertainment expenses without valid evidence (적격증빙 미수취).
    적격증빙 미수취 기업업무추진비 손금불산입(건당 3만 원(2020.12.31. 이전 지출분 1만 원), 경조금 20만 원 초과 + 적격증빙 없음). 언제: 접대비 등을 지출했는데 적격증빙을 받지 못한 건이 있으면 손금불산입액을 구한다.
입력: 사업연도(2016~2026, 개시일이 속하는 해) → year, 지출 건 목록 [{amount: 1회 지출액(원), qualified: 적격증빙 여부, congratulatory: 경조금 여부, spent_on?: 지출일}] → items, 사업연도 개시일·종료일 → fy_start·fy_end(선택).
기준일: 기준금액은 지출일로 고름(시행령 제41조제1항, 대통령령 제31443호 부칙 제9조·제19조 — 2021.1.1. 이후 지출분부터 3만 원). spent_on이 없으면 사업연도 표(개시연도)로 고르고,
  사업연도가 2021.1.1.을 걸치거나(fy_start·fy_end) 2020 사업연도인데 결론이 갈리는 금액이면 주의를 붙임.
결과: 손금불산입 합계액, 근거(법인세법 제25조제2항, 시행령 제41조제1항). 적격증빙 미수취 기업업무추진비 손금불산입."""
    from .engine import date_basis as DB
    span = (year == 2020)
    if fy_start is not None or fy_end is not None:
        fs, fe, _ = DB.fiscal_year(year, fy_start, fy_end)
        span = DB.spans(fs, fe, date(2021, 1, 1))
    lo = vocab.rule_on("기업업무추진비_적격증빙미수취", 20201231)["기준"]
    hi = vocab.rule_on("기업업무추진비_적격증빙미수취", 20210101)["기준"]
    yr = vocab.rule("기업업무추진비_적격증빙미수취", year)["기준"]
    total, 미정, 밖 = 0, [], []
    _fs, _fe, _ = DB.fiscal_year(year, fy_start, fy_end)
    for n, i in enumerate(items):
        if i.spent_on:
            d = _chk.to_date(f"items[{n}].spent_on", i.spent_on)
            _chk.supported_year(f"items[{n}].spent_on", i.spent_on)     # 기준금액 표(2016~2026) 밖 지출일은 계산하지 않음(0.59.1)
            if not (_fs <= d <= _fe):
                밖.append(f"items[{n}].spent_on {d.isoformat()}")
            std = vocab.rule_on("기업업무추진비_적격증빙미수취", DB.ymd(d))["기준"]
        else:
            std = yr
            if span and not i.congratulatory and not i.qualified and lo["일반"] < int(i.amount) <= hi["일반"]:
                미정.append(n)
        base = std["경조금"] if i.congratulatory else std["일반"]
        if not i.qualified and int(i.amount) > base:
            total += int(i.amount)
    extra = {}
    if 미정:
        extra["주의"] = [f"items {미정} — 기준금액이 2021.1.1. 이후 지출분부터 {lo['일반']:,}원 → {hi['일반']:,}원(대통령령 제31443호 부칙 제9조)이라 지출일에 따라 결론이 갈림. "
                       f"사업연도 표({year})로 판정했음 — spent_on(지출일)을 넣는다"]
    if 밖:
        extra.setdefault("주의", []).append(f"{', '.join(밖)} — 지출일이 사업연도({_fs.isoformat()}~{_fe.isoformat()}) 밖. 기준금액은 지출일로 골라 계산했음 — "
                                            "그 사업연도의 기업업무추진비가 맞는지, 지출일을 잘못 넣지 않았는지 확인")
    return _ok({"손금불산입": total}, "법인세법 제25조②, 시행령 제41조①" + (", 대통령령 제31443호 부칙 제9조(지출일 기준)" if any(i.spent_on for i in items) else ""), **extra)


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


@mcp.tool(annotations=CALC)
@_guard
def vat_deemed_input_credit(period: Annotated[str, Field(description="과세기간('YYYY-1' 또는 'YYYY-2')")],
                            industry: Annotated[Literal["음식점", "유흥", "제조", "제조_떡방앗간등", "기타"], Field(description="업종")],
                            purchase: Annotated[int, Field(description=(
                                "공제대상 매입가액(원) = 과세사업에 사용했거나 사용할 면세농산물 등의 매입가액. "
                                "다른 사업자에게 그대로 판매한 분은 제외, 기말 재고분은 포함. "
                                "수입분은 관세의 과세가격 + 운반비 포함 구입액이면 purchase_total·freight_included 사용. "
                                "품목별로 따로 부르지 말고 합산해서 1회 호출. "
                                "used_taxable·used_exempt·ending_inventory_common이 모두 0이면 purchase(또는 purchase_total−freight_included)가 공제대상 매입가액이 됨. "
                                "items와 purchase/purchase_total을 동시에 주면 문제로 거부됨"
                            ))] = 0,
                            items: Annotated[list | None, Field(description=(
                                "품목별 면세농산물 등 목록. 각 항목: {name, purchase_price, imported?, customs_value?, customs_duty?, freight_included?, taxable_goods?, usage: {구분: 비율%}}. "
                                "usage 허용 형태 3가지 — (1) {'제조': 60, '재판매': 30, '재고': 10} (2) [{'구분': '제조', '비율': 60}, {'구분': '재판매', '비율': 30}] (3) {'구분': '제조', '비율': 60}(단일). 전부 {'제조': 60, ...} 형태로 자동 정규화됨. "
                                "usage 구분 허용값: 제조, 재판매, 재고, 종업원제공, 면세사업. 같은 name이고 purchase_price·수입·관세·운임이 같으면 여러 행을 한 품목으로 합쳐 usage를 더함. 비율 합이 100이 아니면 문제로 거부. "
                                "문항에 품목별 표가 있으면 items에 그대로 넣고(수입품은 관세의 과세가격·관세, 운임 포함액, 사용 비율), 합산·제외는 도구가 함. "
                                "items와 purchase/purchase_total을 동시에 주면 문제로 거부"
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
    의제매입세액공제(면세농산물 등 매입가액 × 공제율, 연장·운반비율 제외·공통분 안분). 언제: 음식점·제조업 등에서 면세농산물 등을 매입할 때 의제매입세액공제를 계산한다.
입력: 과세기간('YYYY-1' 또는 'YYYY-2') → period, 업종 → industry, 면세농산물 등 매입가액(원) → purchase, 해당 과세기간 과세표준(원) → base, 개인사업자 여부 → individual, 중소기업 여부(제조 법인) → sme, 면세농산물 등 총 구입액(원) → purchase_total, 구입액에 포함된 운반비(원) → freight_included, 과세사업 사용·소비액(원) → used_taxable, 면세사업 사용·판매액(원) → used_exempt, 실지귀속 불분명 기말재고(원) → ending_inventory_common, 해당 기간 과세 공급가액(원) → taxable_supply, 해당 기간 면세 공급가액(원) → exempt_supply.
결과: 공제대상 매입가액·의제매입세액·공제율·한도율·한도액(과세표준 × 한도율, 한도 없으면 null)·한도 적용 매입가액·과세비율·단계별 계산(입력한 단계만), 근거(부가가치세법 제42조, 시행령 제81조·제84조 — 공제율은 2017년까지 시행령 제84조제1항 표, 2018년부터 법 제42조제1항 표, 한도는 시행령 제84조제2항)."""
    from .engine.calc_vat import deemed_input, deemed_input_rate, deemed_input_limit_ratio

    _e = _neg_err(("purchase", purchase, "공제대상 매입가액"), ("base", base, "과세표준"), ("purchase_total", purchase_total, "면세농산물 등 총 구입액"),
                  ("freight_included", freight_included, "운반비"), ("used_taxable", used_taxable, "과세사업 사용액"), ("used_exempt", used_exempt, "면세사업 사용액"),
                  ("ending_inventory_common", ending_inventory_common, "기말재고"), ("taxable_supply", taxable_supply, "과세 공급가액"),
                  ("exempt_supply", exempt_supply, "면세 공급가액"),
                  *[(f"items[{_i}].{_k}", _x.get(_k), "매입가액·관세 과세가격·관세") for _i, _x in _rows(items)
                    for _k in ("purchase_price", "customs_value", "customs_duty")])
    if _e:
        return _e
    # items와 purchase/purchase_total 동시 입력 거부
    if items is not None and (purchase > 0 or purchase_total > 0):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["items와 purchase/purchase_total을 동시에 입력할 수 없음 — 둘 중 하나만 사용"]}

    # items 기반 계산
    품목별_결과 = None
    if items is not None:
        try:
            items = _merge_items_with_same_identity(items)
            품목별_결과 = []
            총_공제대상 = 0
            for item in items:
                name = item.get("name", "")
                purchase_price = int(item.get("purchase_price", 0))
                imported = bool(item.get("imported", False))
                customs_value = int(item.get("customs_value", 0))
                customs_duty = int(item.get("customs_duty", 0))
                freight_included = int(item.get("freight_included", 0))
                taxable_goods = bool(item.get("taxable_goods", False))
                usage = _normalize_usage(item.get("usage", {}))

                # usage 비율 합 검증
                usage_sum = sum(usage.values()) if usage else 0
                if usage_sum != 100:
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"품목 '{name}'의 usage 비율 합이 {usage_sum}%로 100이 아님"]}

                # 기준 매입가액 계산
                if imported:
                    기준매입가액 = customs_value  # 관세의 과세가격 (관세 미포함)
                else:
                    기준매입가액 = max(0, purchase_price - freight_included)

                # taxable_goods (세금계산서 수취 과세 물품)면 공제대상 0
                if taxable_goods:
                    공제대상 = 0
                    판단_문구 = "과세 물품은 의제매입세액 대상 아님"
                else:
                    # usage별 포함/제외 판정
                    포함_usage = {"제조", "재고"}
                    제외_usage = {"재판매", "종업원제공", "면세사업"}
                    공제대상 = 0
                    판단_부분 = []
                    for 구분, 비율 in usage.items():
                        비율_int = int(비율)
                        if 구분 in 포함_usage:
                            공제대상 += int(기준매입가액 * 비율_int / 100)
                            판단_부분.append(f"{구분} {비율_int}% 포함")
                        elif 구분 in 제외_usage:
                            판단_부분.append(f"{구분} {비율_int}% 제외")
                        else:
                            return {"error": "입력 확인 필요 — 계산하지 않음",
                                    "문제": [f"품목 '{name}'의 usage 구분 '{구분}'은(는) 허용되지 않음 — 허용: 제조, 재판매, 재고, 종업원제공, 면세사업"]}
                    판단_문구 = ", ".join(판단_부분) if 판단_부분 else ""

                품목별_결과.append({
                    "name": name,
                    "기준매입가액": 기준매입가액,
                    "공제대상": 공제대상,
                    "판단": 판단_문구,
                })
                총_공제대상 += 공제대상
            eligible_purchase = 총_공제대상
        except Exception as e:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [_USAGE_ERROR_FORMAT]}
    else:
        품목별_결과 = None

    # base가 없으면 taxable_supply를 base로 사용 (명세서 검산 예시 호환)
    effective_base = base if base > 0 else taxable_supply

    # 운반비 제외 비율: purchase_total > 0이면 항상 계산 (freight_included 기본 0)
    if purchase_total > 0:
        freight_ratio = freight_included / purchase_total if purchase_total > 0 else 0
        non_freight_factor = 1 - freight_ratio
        # 운반비 제외 = 금액 × (총구입액 − 운반비) ÷ 총구입액 — 분수로 계산 후 원 미만 버림(0.94 같은 부동소수 곱의 1원 절사 오차 방지)
        used_taxable_adj = _floor_won(used_taxable, purchase_total - freight_included, div=purchase_total)
        used_exempt_adj = _floor_won(used_exempt, purchase_total - freight_included, div=purchase_total)
        inventory_adj = _floor_won(ending_inventory_common, purchase_total - freight_included, div=purchase_total)
    else:
        used_taxable_adj = used_taxable
        used_exempt_adj = used_exempt
        inventory_adj = ending_inventory_common

    # 과세 공급가액 비율 계산
    if taxable_supply > 0 and exempt_supply > 0:
        taxable_ratio = taxable_supply / (taxable_supply + exempt_supply)
    else:
        taxable_ratio = 1.0  # 과세만 있는 경우

    # items가 제공되면 items 기반 계산 결과 사용, 아니면 기존 로직
    if items is None:
        # 공제대상 매입가액 = 과세 사용분 + 공통 재고 × 과세 공급가액 비율
        eligible_purchase = used_taxable_adj + (_floor_won(inventory_adj, taxable_supply, div=taxable_supply + exempt_supply)
                                                if taxable_supply > 0 and exempt_supply > 0 else inventory_adj)

        # 사용처 구분이 모두 0이면 purchase 또는 purchase_total − freight_included
        if used_taxable == 0 and used_exempt == 0 and ending_inventory_common == 0:
            if purchase > 0:
                eligible_purchase = purchase
            else:
                eligible_purchase = max(0, purchase_total - freight_included)

        # used_taxable이 매입가액 초과 시 오류
        매입가액 = purchase if purchase > 0 else max(0, purchase_total - freight_included)
        if used_taxable > 매입가액 and 매입가액 > 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"used_taxable({used_taxable:,}원) > 매입가액({매입가액:,}원) — used_taxable이 매입가액보다 클 수 없음"]}

    # 기존 방식(purchase, base 사용)의 공제율·한도율
    num, den = deemed_input_rate(industry, period, individual, effective_base, sme)
    # effective_base가 0이면 한도 계산 생략 (한도 무한대)
    if filing == "예정":
        limit_ratio = float("inf")  # 예정신고는 한도 없이 공제, 확정신고 때 과세기간 전체로 정산
    elif effective_base > 0:
        limit_ratio = deemed_input_limit_ratio(period, individual, industry == "음식점", effective_base)
    else:
        limit_ratio = None  # 한도 없음

    # 의제매입세액 계산
    deemed_tax = deemed_input(
        eligible_purchase if eligible_purchase > 0 else purchase,
        effective_base,
        rate_num=num, rate_den=den, limit_ratio=limit_ratio,
        period=period, industry=industry, individual=individual, sme=sme
    )
    if filing == "예정":
        limit_ratio = None  # 출력용 — JSON에 Infinity를 내보내지 않음

    # 운반비율 적용 결과
    freight_exclusion = {
        "총_구입액": purchase_total,
        "운반비": freight_included,
        "운반비_비율": freight_ratio if purchase_total > 0 else 0,
        "운반비_제외_계수": non_freight_factor if purchase_total > 0 else 1,
        "과세_사용분_조정": used_taxable_adj,
        "면세_사용분_조정": used_exempt_adj,
        "공통_재고_조정": inventory_adj,
    } if purchase_total > 0 else {}

    # 과세 공급가액 비율
    allocation = {
        "과세_공급가액": taxable_supply,
        "면세_공급가액": exempt_supply,
        "과세_공급가액_비율": taxable_ratio,
    } if taxable_supply > 0 else {}

    # 한도액 = 과세표준 × 한도율(원 미만 버림), 한도 적용 매입가액 = min(공제대상 매입가액, 한도액)
    한도액 = _floor_won(effective_base, limit_ratio) if limit_ratio is not None else None
    매입가액_적용 = eligible_purchase if eligible_purchase > 0 else purchase
    한도적용_매입 = min(매입가액_적용, 한도액) if 한도액 is not None else 매입가액_적용

    # 단계별 계산: 입력한 단계만(간단 입력이면 운반비·안분 단계는 빼고, 쓰지 않은 0·비율 1.0을 보이지 않음)
    steps = []
    if purchase_total > 0:
        steps.extend([
            {"항목": "총 구입액(운반비 포함)", "금액": purchase_total, "근거": "부가가치세법 제42조"},
            {"항목": "채취 운반비", "금액": freight_included, "근거": "부가가치세법 제42조"},
            {"항목": "운반비 제외 비율", "비율": freight_ratio, "근거": "부가가치세법 제42조"},
            {"항목": "운송비 제외 계수 (1 − 운반비 비율)", "비율": non_freight_factor, "근거": "부가가치세법 제42조"},
        ])
        if used_taxable or used_exempt or ending_inventory_common:
            steps.extend([
                {"항목": "과세 사용·소비액(운반비 제외)", "금액": used_taxable_adj, "근거": "부가가치세법 제42조"},
                {"항목": "면세 사용·판매액(운반비 제외)", "금액": used_exempt_adj, "근거": "부가가치세법 제42조"},
                {"항목": "공통 기말재고(실지귀속 불분명, 운반비 제외)", "금액": inventory_adj, "근거": "부가가치세법 제42조"},
            ])
    if taxable_supply > 0 and exempt_supply > 0:
        steps.extend([
            {"항목": "과세 공급가액", "금액": taxable_supply, "근거": "부가가치세법 시행령 제81조"},
            {"항목": "면세 공급가액", "금액": exempt_supply, "근거": "부가가치세법 시행령 제81조"},
            {"항목": "과세 공급가액 비율", "비율": taxable_ratio, "근거": "부가가치세법 시행령 제81조"},
        ])
    if items is not None:
        매입_항목 = "공제대상 매입가액 = 품목별 공제대상 합계(제조·재고 사용분)"
    elif used_taxable or used_exempt or ending_inventory_common:
        매입_항목 = "공제대상 매입가액 = 과세 사용분 + 공통 재고 × 과세비율"
    elif purchase_total > 0:
        매입_항목 = "공제대상 매입가액 = 총 구입액 − 운반비"
    else:
        매입_항목 = "공제대상 매입가액(입력)"
    # 근거 위치: 공제율은 2017년 과세기간까지 시행령 제84조① 표, 2018년부터 법 제42조① 표(2017.12.19. 개정). 한도는 시행령 제84조②(전 기간)
    _old_law = int(period[:4]) <= 2017
    _b_rate = "부가가치세법 시행령 제84조① 표(2017.12.19. 법 개정 전)" if _old_law else "부가가치세법 제42조① 표"
    _b_limit = "부가가치세법 시행령 제84조②" if _old_law else "부가가치세법 제42조① 괄호, 시행령 제84조②"
    _b_all = ("부가가치세법 제42조, 시행령 제81조·제84조(공제율 제84조① 표·한도 제84조②)" if _old_law
              else "부가가치세법 제42조(공제율 ① 표), 시행령 제81조·제84조(한도 제84조②)")
    steps.append({"항목": 매입_항목, "금액": 매입가액_적용, "근거": "부가가치세법 제42조, 시행령 제84조, 제81조"})
    if 한도액 is not None:
        steps.extend([
            {"항목": "과세표준", "금액": effective_base, "근거": _b_limit},
            {"항목": f"한도율 ({limit_ratio})", "비율": limit_ratio, "근거": _b_limit},
            {"항목": "한도액 = 과세표준 × 한도율", "금액": 한도액, "근거": _b_limit},
            {"항목": "한도 적용 매입가액 = min(공제대상 매입가액, 한도액)", "금액": 한도적용_매입, "근거": _b_limit},
        ])
    else:
        steps.append({"항목": "한도 — " + ("예정신고라 한도 없이 공제(확정신고 때 과세기간 전체로 정산)" if filing == "예정"
                                          else "과세표준 없음(base·taxable_supply 0)이라 한도 미적용"),
                      "근거": _b_limit})
    steps.extend([
        {"항목": f"공제율 ({num}/{den})", "비율": f"{num}/{den}", "근거": _b_rate},
        {"항목": "의제매입세액 = 한도 적용 매입가액 × 공제율", "금액": deemed_tax, "근거": _b_rate},
    ])

    result = {
        "공제대상_매입가액": eligible_purchase,
        "의제매입세액": deemed_tax,
        "공제율_분자": num,
        "공제율_분모": den,
        "한도율": limit_ratio,
        "한도액": 한도액,
        "한도_적용_매입가액": 한도적용_매입,
        "과세_공급가액_비율": taxable_ratio,
        "운반비율_적용": freight_exclusion,
        "안분_정보": allocation,
        "단계별_계산": steps,
    }
    if 품목별_결과 is not None:
        return _ok(result, _b_all,
                   계산={"품목별": 품목별_결과},
                   산식="공제대상 매입 = 과세 사용분 + 공통 재고 × 과세비율(운반비 제외 후), 의제매입세액 = min(공제대상 매입, 과세표준 × 한도율) × 공제율")
    return _ok(result, _b_all,
               산식="공제대상 매입 = 과세 사용분 + 공통 재고 × 과세비율(운반비 제외 후), 의제매입세액 = min(공제대상 매입, 과세표준 × 한도율) × 공제율")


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



def _simplified_annualize(supply, year, business_start=None, closed_on=None):
    """부가법 제69조③ — 신규 개시(개시일~12.31)·휴폐업·유형전환(1.1~해당일) 과세기간이면 공급대가를 12개월로 환산(1개월 미만 끝수 1개월, 원 미만 절사).
    반환 (면제 판정 공급대가, 환산 개월수 또는 None)."""
    from datetime import date as _d
    from .engine.calc_deadline import add_months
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

@mcp.tool(annotations=CALC)
@_guard
def vat_simplified_taxpayer(supply_incl_vat: Annotated[int, Field(description="공급대가(부가세 포함, 원)")] = 0,
                            value_added_rate: Annotated[float, Field(description="업종별 부가가치율(소수, 예: 0.15 = 15%, 0 초과 1 미만)")] = 0.15,
                            invoice_purchase_incl_vat: Annotated[int, Field(description="세금계산서 등 수취 매입 공급대가(원)")] = 0,
                            mileage_supply_incl_vat: Annotated[int, Field(description="자기적립마일리지 등 결제분 공급대가(원) — 과세표준에서 제외")] = 0,
                            card_cash_receipt_supply_incl_vat: Annotated[int, Field(description="신용카드매출전표·현금영수증 등 발급분 공급대가(원)")] = 0,
                            no_invoice_purchase_incl_vat: Annotated[int, Field(description="세금계산서 발급 의무자로부터 미수취한 매입 공급대가(원)")] = 0,
                            prior_year_supply_incl_vat: Annotated[int, Field(description="직전 연도 공급대가(원) — 납부의무 면제 판정 참조")] = 0,
                            prepaid_tax: Annotated[int, Field(description="예정부과 고지·예정신고 납부·수시부과세액(원) — 제67조2항에 따라 차가감 납부세액에서 공제, 음수면 환급세액")] = 0,
                            year: Annotated[int, Field(description="적용 연도(2016~2026)")] = 2026,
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
    간이과세자 납부세액 전 과정(과세표준·납부세액·매입공제·카드 발행세액공제·가산세·납부의무 면제 판정·차가감 납부세액). 언제: 간이과세자 부가가치세 신고 시 납부세액을 단계별로 계산한다.
입력: 공급대가(부가세 포함, 원) → supply_incl_vat, 업종별 부가가치율(소수, 예: 0.15 = 15%) → value_added_rate, 세금계산서 등 수취 매입 공급대가(원) → invoice_purchase_incl_vat, 자기적립마일리지 등 결제분 공급대가(원) → mileage_supply_incl_vat, 신용카드매출전표·현금영수증 등 발급분 공급대가(원) → card_cash_receipt_supply_incl_vat, 세금계산서 미수취 매입 공급대가(원) → no_invoice_purchase_incl_vat, 직전 연도 공급대가(원) → prior_year_supply_incl_vat, 예정부과 고지·수시부과세액(원) → prepaid_tax, 적용 연도(2016~2026) → year.
  business_start(사업 개시일, YYYY-MM-DD, 선택): 제69조3항 — 해당 과세기간 중 개업했으면 개시일~12.31 공급대가를 12개월로 환산해 면제 판정.
  closed_on(휴업·폐업·유형전환일, YYYY-MM-DD, 선택): 제69조3항 — 해당 과세기간 중 휴업·폐업·유형전환이 있으면 1.1~closed_on 공급대가를 12개월로 환산해 면제 판정.
  industries(겸영 업종 목록, 선택): [{value_added_rate, supply_incl_vat}] — 제63조2항 후문, 공급대가·부가가치율 대신 업종별 납부세액 = Σ(공급대가 × 부가가치율 × 10%). supply_incl_vat와 industries를 같이 주면 error.
  연도(2020.12.22. 개정, 2021.7.1. 시행 — 부칙 제8조·제10조·제12조): 2021.6.30.까지 공급받은 매입분 공제는 매입세액(공급대가 × 10/110) × 부가가치율, 2021.7.1.부터 공급대가 × 0.5%.
    세금계산서 미수취 가산세 0.5%는 2021.7.1. 이후 공급받은 분만. 카드 발행세액공제는 2021.6.30.까지 음식점업·숙박업 2.6%(food_lodging), 그 밖 1.3%. 연 한도 2017년까지 500만원, 2018년부터 1,000만원.
    year=2021은 상·하반기가 섞이므로 매입·카드·미수취 금액이 있으면 2021.6.30.까지분을 *_before_202107에 넣어야 한다. 업종별 부가가치율도 2021.7.1.에 바뀌었으므로 2021년은 industries로 상·하반기를 나눠 넣는다.
전자 공제: 직접 전자 확정신고 → e_filing, 실제 신고일 → filed_on, 공제 요건을 충족한 발급 건수 → e_invoice_count, 같은 해 기공제액 → e_invoice_credit_used.
결과: 과세표준·납부세액·매입공제·카드공제·가산세·공제합계·예정부과세액 공제·차가감 납부세액(음수면 환급세액)·환급세액·납부의무 면제 여부·면제_판정_공급대가·환산_개월수·단계별 계산, 근거(부가가치세법 제46조·제63조·제68조의2·제69조)."""
    _e = _neg_err(("supply_incl_vat", supply_incl_vat, "공급대가"), ("invoice_purchase_incl_vat", invoice_purchase_incl_vat, "세금계산서 등 수취 매입 공급대가"),
                  ("mileage_supply_incl_vat", mileage_supply_incl_vat, "마일리지 결제분 공급대가"),
                  ("card_cash_receipt_supply_incl_vat", card_cash_receipt_supply_incl_vat, "카드·현금영수증 발급분 공급대가"),
                  ("no_invoice_purchase_incl_vat", no_invoice_purchase_incl_vat, "세금계산서 미수취 매입 공급대가"),
                  ("prior_year_supply_incl_vat", prior_year_supply_incl_vat, "직전 연도 공급대가"),
                  *[(f"industries[{_i}].supply_incl_vat", _x.get("supply_incl_vat"), "업종별 공급대가") for _i, _x in _rows(industries)])
    if _e:
        return _e
    from .engine.calc_vat import (
        SIMPLIFIED_E_FILING_BASIS, SIMPLIFIED_E_INVOICE_BASIS,
        simplified_electronic_credits, simplified_exempt_threshold,
    )

    # ── 2021.7.1. 전후 구분(법률 제17653호 부칙 제8조·제10조·제12조: 2021.7.1. 전에 공급하거나 공급받은 분은 종전 규정) ──
    try:
        _chk.supported_year("year", year)
    except ValueError as _e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(_e)]}
    _splits = {"invoice_purchase": (invoice_purchase_incl_vat, invoice_purchase_before_202107),
               "card_cash_receipt": (card_cash_receipt_supply_incl_vat, card_cash_receipt_before_202107),
               "no_invoice_purchase": (no_invoice_purchase_incl_vat, no_invoice_purchase_before_202107)}
    _문제 = []
    _before = {}
    for _k, (_tot, _b) in _splits.items():
        if year <= 2020:
            _before[_k] = _tot
            if _b is not None:
                _문제.append(f"{_k}_before_202107는 year=2021일 때만 사용 — {year}년은 전부 2021.6.30. 이전 규정으로 계산")
        elif year == 2021:
            if _tot and _b is None:
                _문제.append(f"year=2021 — {_k} 금액 {_tot:,}원 가운데 2021.6.30.까지분을 {_k}_before_202107에 넣어야 함"
                            "(2021.7.1. 전후 산식이 다름: 법률 제17653호 부칙 제8조·제10조·제12조)")
            elif _b is not None and _b > _tot:
                _문제.append(f"{_k}_before_202107={_b:,}원이 전체 {_tot:,}원보다 큼")
            _before[_k] = _b or 0
        else:
            _before[_k] = 0
            if _b is not None:
                _문제.append(f"{_k}_before_202107는 year=2021일 때만 사용 — {year}년은 전부 2021.7.1. 이후 규정으로 계산")
    if industries is not None and _before["invoice_purchase"]:
        _문제.append("겸영(industries)이면서 2021.6.30. 이전 매입분이 있음 — 종전 매입 공제는 업종별 부가가치율을 곱하므로 업종을 나눠 각각 계산")
    if _문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": _문제}

    # 입력 검증: supply_incl_vat와 industries 동시 제공 시 error
    if industries is not None and supply_incl_vat != 0:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["supply_incl_vat와 industries를 같이 입력할 수 없음 — 둘 중 하나만 사용"]}

    # industries 제공 시: 공급대가 합계, 업종별 납부세액 계산(제63조2항 후문)
    if industries is not None:
        total_supply = 0
        tax_due = 0
        for ind in industries:
            ind_supply = int(ind.get("supply_incl_vat", 0))
            ind_var = float(ind.get("value_added_rate", 0.15))
            total_supply += ind_supply
            tax_due += _floor_won(ind_supply, ind_var, 0.1)
        tax_base = total_supply - mileage_supply_incl_vat
        supply_incl_vat = total_supply  # 면제 판정 등에 사용
    else:
        # 과세표준 = 공급대가 − 마일리지
        tax_base = supply_incl_vat - mileage_supply_incl_vat
        # 납부세액 = 과세표준 × 부가가치율 × 10%
        tax_due = _floor_won(tax_base, value_added_rate, 0.1)

    # 매입세금계산서 등 공제: 2021.6.30.까지 공급받은 분 = 매입세액(공급대가 × 10/110) × 부가가치율(구 제63조③), 이후 = 공급대가 × 0.5%
    _inv_old = _before["invoice_purchase"]
    input_credit_old = _floor_won(_floor_won(_inv_old, 10, div=110), value_added_rate) if _inv_old else 0
    input_credit = input_credit_old + _floor_won(invoice_purchase_incl_vat - _inv_old, 0.005)

    # 신용카드매출전표등 발행세액공제(제46조①): 2021.6.30.까지 공급분은 음식점업·숙박업 간이과세자 2.6%, 그 밖 1.3% / 이후 1.3%.
    # 연 한도 500만원(2017 과세기간까지) → 1,000만원(2018.12.31. 개정 부칙 제4조: 시행 이후 신고분 → 간이과세자는 2018 과세기간부터)
    _card_old = _before["card_cash_receipt"]
    _card_rate_old = 0.026 if food_lodging else 0.013
    _card_cap = 5_000_000 if year <= 2017 else 10_000_000
    card_credit = min(_floor_won(_card_old, _card_rate_old) + _floor_won(card_cash_receipt_supply_incl_vat - _card_old, 0.013), _card_cap)

    # 세금계산서 미수취 가산세(제68조의2②, 0.5%): 2021.7.1. 이후 공급받은 분만(부칙 제12조)
    no_invoice_penalty = _floor_won(no_invoice_purchase_incl_vat - _before["no_invoice_purchase"], 0.005)

    # 공제 합계 (납부세액 한도)
    total_credits = min(input_credit + card_credit, tax_due)

    # 가산세 합계
    total_penalties = no_invoice_penalty

    # ── 납부의무 면제 판정 (제69조) ──
    exempt_threshold = simplified_exempt_threshold(year)

    # 제69조3항: 사업 개시일·휴업·폐업·유형전환일이 있으면 12개월 환산
    면제_판정_공급대가, 환산_개월수 = _simplified_annualize(supply_incl_vat, year, business_start, closed_on)

    exempt = 면제_판정_공급대가 < exempt_threshold

    electronic = e_filing or e_invoice_count
    if electronic:
        filing_credit, invoice_credit = simplified_electronic_credits(
            year, 0 if exempt else max(0, tax_due - total_credits),
            e_filing, filed_on, e_invoice_count, e_invoice_credit_used,
        )
        total_credits += filing_credit + invoice_credit

    # 차가감 납부세액 = 납부세액 − 공제 합계 + 가산세 (공제는 납부세액 한도, 음수이면 0)
    # 제69조①: 납부의무 면제면 차가감_납부세액 0 (납부세액은 계산된 값 유지, 판단에만 0 기재)
    if exempt:
        # 제69조①: 면제되는 것은 제63조② 납부세액뿐 — 가산세(제68조의2 등)는 남고, 제60조①(미등록)만 적용 안 함(제69조②)
        net_before_prepaid = total_penalties
        tax_due_display = tax_due  # 계산된 납부세액은 유지
    else:
        net_before_prepaid = max(0, tax_due - total_credits) + total_penalties
        tax_due_display = tax_due

    # 제67조②: 예정부과(제66조①본문)·예정신고 납부(제66조⑤)·수시부과(제68조②) 세액은 확정신고 때 공제하고 납부
    # 공제 뒤 음수면 환급세액(면제 사업자의 자진 납부분 환급은 제69조④)
    prepaid_tax = int(prepaid_tax or 0)
    net_tax = net_before_prepaid - prepaid_tax
    refund = max(0, -net_tax)

    # 판단 문구
    exempt_reason = "납부의무 면제 — 납부세액 0, 가산세는 남음(제69조①②, 재고납부세액은 별도)" if exempt else None
    if exempt and prepaid_tax > 0:
        exempt_reason += f"; 자진 납부한 예정부과세액 {prepaid_tax:,}원은 환급(제69조④)" + (f" — 남은 가산세 {total_penalties:,}원 충당 뒤 {refund:,}원" if total_penalties else "")

    steps = [
        {"항목": "공급대가(부가세 포함)", "금액": supply_incl_vat, "근거": "부가법 제63조"},
        {"항목": "자기적립마일리지 등 차감", "금액": mileage_supply_incl_vat, "근거": "부가가치세법 제63조"},
        {"항목": "과세표준(공급대가 − 마일리지)", "금액": tax_base, "근거": "부가법 제63조"},
        {"항목": f"납부세액(과세표준 × 부가가치율 {value_added_rate} × 10%)", "금액": tax_due_display, "근거": "부가가치세법 제63조"},
        {"항목": ("매입세금계산서 등 공제(수취 매입 × 0.5%)" if not _inv_old else
                 f"매입세금계산서 등 공제(2021.6.30.까지 {_inv_old:,}원 × 10/110 × 부가가치율 {value_added_rate} = {input_credit_old:,}원"
                 + (f" + 이후 {invoice_purchase_incl_vat - _inv_old:,}원 × 0.5%)" if invoice_purchase_incl_vat > _inv_old else ")")),
         "금액": input_credit, "근거": "부가가치세법 제63조" + ("(2020.12.22. 개정 전 제3항), 법률 제17653호 부칙 제10조" if _inv_old else "")},
        {"항목": (f"신용카드매출전표등 발행세액공제({'2021.6.30.까지 ' + format(_card_rate_old * 100, '.1f') + '%' + (', 이후 1.3%' if card_cash_receipt_supply_incl_vat > _card_old else '') if _card_old else '1.3%'}, "
                 f"한도 {_card_cap // 10_000:,}만원)"), "금액": card_credit, "근거": "부가가치세법 제46조"},
        *([
            {"항목": "전자신고세액공제", "금액": filing_credit, "근거": SIMPLIFIED_E_FILING_BASIS},
            {"항목": "전자세금계산서발급세액공제", "금액": invoice_credit, "근거": SIMPLIFIED_E_INVOICE_BASIS},
        ] if electronic else []),
        {"항목": "공제 합계(납부세액 한도)", "금액": total_credits, "근거": "부가가치세법 제63조"},
        {"항목": "세금계산서 미수취 가산세(0.5%" + (", 2021.7.1. 이후 공급받은 분만)" if year <= 2021 else ")"), "금액": no_invoice_penalty,
         "근거": "부가가치세법 제68조의2" + ("(2021.7.1. 시행, 법률 제17653호 부칙 제12조)" if year <= 2021 else "")},
        {"항목": "가산세 합계", "금액": total_penalties, "근거": "부가가치세법 제68조의2"},
        {"항목": "납부세액 − 공제 + 가산세(음수 0)", "금액": net_before_prepaid, "근거": "부가가치세법 제63조"},
        {"항목": "예정부과·예정신고·수시부과 세액 공제", "금액": prepaid_tax, "근거": "부가가치세법 제67조2항"},
        {"항목": "차가감 납부세액(음수면 환급세액)", "금액": net_tax, "근거": "부가가치세법 제67조2항"},
    ]

    if business_start is not None or closed_on is not None:
        steps.append({"항목": f"면제 판정용 환산 공급대가(12개월 환산, {환산_개월수}개월)", "금액": 면제_판정_공급대가, "근거": "부가가치세법 제69조3항"})
        if exempt:
            steps.append({"항목": f"납부의무 면제 여부(환산 공급대가 {면제_판정_공급대가:,}원, 기준 {exempt_threshold:,}원 미만)", "금액": "면제", "근거": "부가가치세법 제69조3항"})
        else:
            steps.append({"항목": f"납부의무 면제 여부(환산 공급대가 {면제_판정_공급대가:,}원, 기준 {exempt_threshold:,}원 미만)", "금액": "해당없음", "근거": "부가가치세법 제69조3항"})
    else:
        steps.append({"항목": f"납부의무 면제 여부(해당 과세기간 공급대가 {supply_incl_vat:,}원, 기준 {exempt_threshold:,}원 미만)", "금액": "면제" if exempt else "해당없음", "근거": "부가가치세법 제69조"})

    result = {
        "과세표준": tax_base,
        "납부세액": tax_due_display,
        "매입세금계산서등_공제": input_credit,
        "카드발행세액공제": card_credit,
        "가산세": total_penalties,
        **({"전자신고세액공제": filing_credit, "전자세금계산서발급세액공제": invoice_credit} if electronic else {}),
        "공제_합계": total_credits,
        "예정부과세액_공제": prepaid_tax,
        "차가감_납부세액": net_tax,
        "환급세액": refund,
        "납부의무_면제": exempt,
        "직전_연도_공급대가": prior_year_supply_incl_vat,
        "면제_기준": exempt_threshold,
        "면제_판정_공급대가": 면제_판정_공급대가,
        "환산_개월수": 환산_개월수,
        "단계별_계산": steps,
    }
    if exempt_reason:
        result["판단"] = exempt_reason
    if year <= 2021:
        result["주의"] = ("2021.6.30.까지 공급분은 종전 규정 — 업종별 부가가치율도 2021.7.1.에 바뀌었으므로(5~30% → 15~40%) 그 과세기간의 율을 넣어야 함. "
                        "종전 규정의 의제매입세액공제(음식점업 등)는 이 도구가 계산하지 않음")
    return _ok(result, "부가가치세법 제46조·제63조·제67조·제68조의2·제69조" + (", 법률 제17653호 부칙 제8조·제10조·제12조" if year <= 2021 else ""),
               산식="과세표준 = 공급대가 − 마일리지, 납부세액 = 과세표준 × 부가가치율 × 10%, 차가감 = max(0, 납부세액 − min(매입공제+카드공제" +
               ("+전자신고공제+전자세금계산서발급공제" if electronic else "") +
               ", 납부세액)) + 가산세 − 예정부과·수시부과세액(음수면 환급)" +
               (" (면제 — 납부세액 0)" if exempt else ""))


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
결과: 공제액·공제율(법인·한도 초과 시 0, 판단 문구 포함), 근거(부가가치세법 제46조제1항). 신용카드매출전표 등 발행세액공제; 공제율 1.3%(간이 음식·숙박 2.6%는 2021.7.1. 전), 연 한도 500만 원(2017년까지) → 1,000만 원(2018년 제2기 확정부터, 간이과세자는 2018년 과세기간부터), 개인사업자만 해당·직전 연도 공급가액 한도 이하. 공급일 2016~2026만 지원."""
    # 법인 또는 직전 연도 공급가액 한도 초과: 공제 0 (부가가치세법 제46조①)
    공급가액_한도 = vocab.rule("직전연도_공급가액_한도", int(supplied_on[:4]))["한도"]
    if not individual or (prior_year_supply is not None and prior_year_supply > 공급가액_한도):
        return _ok({"공제액": 0},
                   f"부가가치세법 제46조① — 개인사업자 아님 또는 직전 연도 공급가액 {공급가액_한도:,}원 초과로 발행세액공제 대상 아님")
    try:
        _chk.supported_year("supplied_on", supplied_on)
    except ValueError as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
    if simplified_food_lodging:
        simplified = True
    _on = supplied_on
    if simplified and supplied_on[:4] == "2018":
        _on = "2018-12-31"       # 간이과세자는 과세기간이 1년 — 2018년분 전체가 2019.1. 신고분이라 한도 1,000만원(2018.12.31. 개정 부칙 제4조)
    공제액 = V.card_sales_credit(amount, _on, simplified_food_lodging=simplified_food_lodging, used_this_year=used_this_year)
    out = _ok({"공제액": 공제액, "공제율": 0.026 if (simplified_food_lodging and supplied_on < "2021-07-01") else 0.013}, "부가가치세법 제46조①")
    if simplified_food_lodging:
        out["판단"] = [{"항목": "공제율", "결론": ("음식점업·숙박업 간이과세자 2.6% — 2021.6.30.까지 공급분" if supplied_on < "2021-07-01"
                                               else "1.3% — 2021.7.1. 이후 공급분은 음식점업·숙박업 간이과세자도 1.3%"),
                       "근거": "부가가치세법 제46조①(2020.12.22. 개정), 법률 제17653호 부칙 제8조"}]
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
    _e = _neg_err(("bad_debt_incl_vat", bad_debt_incl_vat, "대손금액(회수분이면 회수한 대손금액 — 회수는 recovered=True로 표시)"))
    if _e:
        return _e
    if not supply_receivable:
        return _ok({"대손세액": 0, "구분": "대상 아님", "회수": bool(recovered), "공급_대가_채권_여부": False},
                   "부가가치세법 제45조① — 재화·용역의 공급 대가가 아닌 채권은 대손세액공제 대상 아님")
    if recovered:
        세액 = V.bad_debt_vat(bad_debt_incl_vat)
        return _ok({"대손세액": 세액, "구분": "회수 — 매출세액에 가산", "회수": True, "매출세액_가산": 세액, "공급_대가_채권_여부": True},
                   "부가가치세법 제45조① 단서(회수한 대손금액에 관련된 대손세액은 회수한 날이 속하는 과세기간 매출세액에 더함)")

    # 대손 사유·확정일 확인
    if reason is None or reason_date is None:
        return _ok({"대손세액": V.bad_debt_vat(bad_debt_incl_vat), "구분": "공제 — 매출세액에서 뺌", "회수": False, "공급_대가_채권_여부": True,
                    "대손확정일": None, "공제_과세기간": None, "공제가능": None},
                   "부가가치세법 제45조① — 대손 사유·확정일을 확인하지 않음 — reason·reason_date를 주면 공제 과세기간을 판정")

    from datetime import date, timedelta
    from .engine.calc_deadline import add_months

    # 범위 밖·서로 맞지 않는 날짜(0.59.1): 신고 과세기간은 지원 범위(2016년) 이후 — 2026년 사유가 2027년에 확정되면 2027년 과세기간도 맞으므로 뒤쪽은 막지 않음.
    # 공급일은 대손 사유 발생일보다 앞(공급 전에는 그 공급대가 채권이 없음)
    if period is not None:
        _m = re.fullmatch(r"(\d{4})-([12])", str(period))
        _chk.need(_m is not None, f"period={period!r} — 과세기간은 'YYYY-1'(1기) 또는 'YYYY-2'(2기)로 넣으세요(예: 2025-2)")
        _chk.need(int(_m.group(1)) >= _chk.YEAR_MIN, f"period={period} — {_chk.YEAR_MIN}년 이후 과세기간만 지원(그 전 과세기간은 계산하지 않음)")
    _chk.to_date("reason_date", reason_date)
    if supply_date:
        _chk.need(_chk.to_date("supply_date", supply_date) <= _chk.to_date("reason_date", reason_date),
                  f"supply_date={supply_date} — 공급일이 대손 사유 발생일 reason_date={reason_date}보다 뒤. 공급 전에는 그 공급대가 채권이 없어 대손 사유가 생길 수 없음 — 날짜를 확인하세요")

    # 대손확정일 계산
    if reason == "부도":
        부도발생일 = date.fromisoformat(reason_date)
        대손확정일 = add_months(부도발생일, 6) + timedelta(days=1)  # 6개월 이상 지난 다음 날(법인령 제19조의2①9호)
    else:
        대손확정일 = date.fromisoformat(reason_date)

    # 공제_과세기간 = 대손확정일이 속하는 과세기간
    d = 대손확정일
    if d.month <= 6:
        공제_과세기간 = f"{d.year}-1"
    else:
        공제_과세기간 = f"{d.year}-2"

    # 부도 사유 제한 검사
    if reason == "부도":
        if mortgage:
            # mortgage=True면 부도 사유 불가
            return _ok({"대손세액": 0, "구분": "공제 불가 — 대상 아님", "회수": False, "공급_대가_채권_여부": True,
                        "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": False,
                        "사유": "저당권 설정(mortgage=True) — 부도 사유 불가"},
                       "부가가치세법 제45조① — 채무자 재산에 저당권이 설정된 경우 부도 사유로 대손세액 공제 불가")
        if receivable in ("외상매출금", "미수금") and not sme:
            # 외상매출금·미수금은 sme=True일 때만 부도 사유 인정
            return _ok({"대손세액": 0, "구분": "공제 불가 — 대상 아님", "회수": False, "공급_대가_채권_여부": True,
                        "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": False,
                        "사유": "외상매출금·미수금은 중소기업(sme=True)일 때만 부도 사유 인정 — sme=False"},
                       "부가가치세법 제45조① — 외상매출금·미수금은 중소기업일 때만 부도 사유로 대손세액 공제 가능")

    # supply_date가 있으면 부가령 제87조② 기간 요건 검사
    공제가능 = True
    if supply_date:
        eligibility = V.bad_debt_eligible(supply_date, 공제_과세기간)
        if not eligibility["공제가능"]:
            공제가능 = False

    # period를 줬고 공제_과세기간과 다르면 대손세액 0 (단, period < 공제_과세기간이면 공제가능은 True 유지)
    대손세액 = 0
    사유 = None
    if 공제가능:
        if period is not None and period != 공제_과세기간:
            if period < 공제_과세기간:
                사유 = f"아직 대손 확정 전 — {공제_과세기간} 확정신고에서 공제"
            else:
                사유 = f"대손 확정 과세기간은 {공제_과세기간} — 그 기간 확정신고에서 공제했어야 함(경정청구 검토)"
                공제가능 = False
        else:
            대손세액 = V.bad_debt_vat(bad_debt_incl_vat)

    if not 공제가능:
        msg = "부가가치세법 제45조① — "
        if 사유:
            msg += 사유
        elif supply_date:
            msg += f"공급일부터 {eligibility['기간(년)']}년 경과 과세기간 안에 대손 확정되어야 함(부가령 제87조②)"
        else:
            msg += "공제 요건 미충족"
        return _ok({"대손세액": 0, "구분": "공제 불가 — 대상 아님", "회수": False, "공급_대가_채권_여부": True,
                    "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": False,
                    "사유": 사유} if 사유 else
                   {"대손세액": 0, "구분": "공제 불가 — 대상 아님", "회수": False, "공급_대가_채권_여부": True,
                    "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": False},
                   msg)

    # period 불일치로 대손세액 0이지만 공제가능은 True인 경우
    if 사유:
        return _ok({"대손세액": 0, "구분": "공제 대기 — 대손 확정 전", "회수": False, "공급_대가_채권_여부": True,
                    "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": True,
                    "사유": 사유},
                   "부가가치세법 제45조① — " + 사유)

    return _ok({"대손세액": 대손세액, "구분": "공제 — 매출세액에서 뺌", "회수": False, "공급_대가_채권_여부": True,
                "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": True},
               "부가가치세법 제45조①")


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
) -> dict:
    """VAT time of supply by transaction and tax base per filing period (공급시기).
    부가가치세 공급시기 판정 — 거래별 공급시기·판정 사유와 예정신고기간·과세기간별 과세표준(공급가액) 합계.
    언제: 장기할부·중간지급조건부·완성도기준지급·계속적 공급·용역 완료·수출·세금계산서 선발급 거래가 어느 과세기간(예정/확정)에 들어가는지 정할 때. 공급 2016-01-01~2026-12-31 지원.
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
    미지원(입력 확인 필요): 상품권·가공·무인판매기·보세구역·위탁판매·그 밖의 간주공급, 선적일 외 수출(중계무역·외국인도 등), 부동산 임대·선불 연회비(영 제29조제2항), 외국항행용역, 폐업일 의제, 공급시기 후 발급 가산세.
    결과: 기간별_과세표준·조회기간_과세표준, 거래별 공급시기·금액·신고기간·사유·근거, 판단(요건 경계 계산)."""
    from .engine import calc_vat_timing as VT
    try:
        r, rows, 판단 = VT.judge(transactions, business, period)
    except VT.InputError as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
    # ── 계산식 단계: 거래별·공급시기별 금액(공급시기 판정 결과)을 입력으로, 기간별 합계는 그 행들의 합 ──
    계산식_입력: list[dict] = []
    기간행: dict[str, list[str]] = {}
    조회행: list[str] = []
    q = VT.parse_query(period, business.startswith("간이"))
    for n, row in enumerate(rows, 1):
        for m, it in enumerate(row["공급시기별"], 1):
            nm = f"거래{n}_공급{m}"
            계산식_입력.append({"이름": nm, "값": it["금액"],
                             "설명": f"{row['거래']} — 공급시기 {it['공급시기']} · {it['신고기간']} ({it['사유']}; {it['근거']})"})
            기간행.setdefault(it["신고기간"], []).append(nm)
            if q and q[0] <= date.fromisoformat(it["공급시기"]) <= q[1]:
                조회행.append(nm)
    계산식 = []
    기간이름: list[str] = []
    for k, (기간, 이름들) in enumerate(sorted(기간행.items()), 1):
        nm = "과세표준_" + re.sub(r"_+", "_", re.sub(r"[^가-힣A-Za-z0-9]", "_", 기간.split("(")[0])).strip("_")
        if nm in 기간이름:
            nm = f"{nm}_{k}"
        기간이름.append(nm)
        계산식.append({"이름": nm, "식": "+".join(이름들), "값": r["기간별_과세표준"][기간],
                     "설명": f"{기간} 과세표준(공급가액) 합계 — 이 기간에 공급시기가 든 거래 행의 합"})
    if 계산식:
        계산식.append({"이름": "거래_합계", "식": "+".join(기간이름), "값": r["거래_합계"], "설명": "모든 기간 합계"})
    if q:
        if 조회행:
            계산식.append({"이름": "조회기간_과세표준", "식": "+".join(조회행), "값": r["조회기간_과세표준"], "설명": f"조회기간 {r['조회기간']} 귀속 합계"})
        else:
            계산식_입력.append({"이름": "조회기간_과세표준", "값": 0, "설명": f"조회기간 {r['조회기간']} 귀속 공급 없음"})
    basis = "부가가치세법 제15조·제16조·제17조, 시행령 제28조·제29조·제30조, 시행규칙 제17조~제20조, 제5조①·제48조①·제66조①"
    if any(str(tx.get("종류", "")).replace(" ", "") in VT.DEEMED_KINDS for tx in transactions):
        basis += " / 간주공급: 부가가치세법 제10조③·⑤·제29조③4·5호, 시행령 제20조·제28조④·제60조①·제66조"
    return _ok(r, basis,
               거래별=rows, 판단=판단, 계산식_입력=계산식_입력, 계산식=계산식)


# ───────── 0.2 추가: 근로·원천 ─────────
@mcp.tool(annotations=CALC)
@_guard
def wage_income_tax(gross_pay: Annotated[int, Field(description="총급여(원, 비과세 제외) — 연봉에서 비과세 수당을 뺀 금액")],
                    year: YEAR,
                    tax_base: Annotated[int | None, Field(description="종합소득 과세표준(원). 모르면 생략 — 근로소득금액에서 본인 기본공제 150만 원만 뺀 값으로 계산하고 그 사실을 판단에 적음")] = None) -> dict:
    """Employee earned income tax: wage deduction, calculated tax and determined tax (근로소득세).
    근로소득공제·산출세액·근로소득세액공제·결정세액(참고). 언제: 근로소득만 있는 근로자의 연말정산에서, 또는 '연봉 얼마면 세금 얼마'를 어림할 때.
입력: 총급여(원, 비과세 제외) → gross_pay, 귀속연도(2016~2026) → year, 종합소득 과세표준(원, 모르면 생략) → tax_base.
인적공제·신용카드 소득공제 등이 있으면 personal_deduction과 credit_card_deduction 등으로 계산해 근로소득금액에서 차감한 과세표준을 넣으세요.
결과: 근로소득공제·근로소득금액·과세표준·산출세액·근로소득세액공제·결정세액(참고: 표준세액공제 13만 원만 적용)·지방소득세, 근거(소득세법 제47조제1항·제55조·제59조·제59조의4제9항). Wage income: employment income deduction, computed tax and wage tax credit."""
    ded = I.earned_deduction(gross_pay, year)
    income_amt = max(0, gross_pay - ded)
    assumed = tax_base is None
    if assumed:
        tax_base = max(0, income_amt - 1_500_000)
    t = I.income_tax(tax_base, year)
    credit = I.earned_tax_credit(t, gross_pay, year=year)
    std = min(130_000, max(0, t - credit)) if assumed else 0
    decided = max(0, t - credit - std)
    판단 = [("과세표준을 주지 않아 근로소득금액 − 본인 기본공제 150만 원(소득세법 제50조①1호)으로 계산 — 부양가족·보험료·주택자금 등 다른 소득공제가 있으면 tax_base를 직접 주세요" if assumed
             else "과세표준은 입력값 그대로"),
          ("결정세액(참고)은 특별소득공제·특별세액공제·월세액 세액공제를 신청하지 않은 근로자의 표준세액공제 13만 원(제59조의4⑨)만 뺀 값 — 자녀·연금계좌·의료비 등 세액공제가 있으면 그만큼 줄어듦" if assumed
           else "과세표준을 직접 준 경우 표준세액공제는 적용하지 않음(특별소득공제·특별세액공제를 신청했는지 알 수 없음) — 결정세액(참고)은 산출세액 − 근로소득세액공제이며 표준세액공제 13만 원(제59조의4⑨) 또는 특별·자녀·연금계좌 세액공제는 별도로 빼세요"),
          "지방소득세는 소득세 결정세액의 10%(지방세법 제103조의3)를 참고로 붙임"]
    return _ok({"근로소득공제": ded, "근로소득금액": income_amt, "과세표준": tax_base, "산출세액": t, "근로소득세액공제": credit,
                "표준세액공제": std, "결정세액(참고)": decided, "지방소득세(참고)": decided // 10},
               "소득세법 제47조①·제55조·제59조·제59조의4⑨", 판단=판단, 주의="그 밖의 소득공제·세액공제는 별도")


def _ymd(name: str, v: str | None) -> date | None:
    if v is None or str(v).strip() == "":
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise ValueError(f"{name}={v!r} — YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)")


_FW_LIMITS = [
    "특수관계기업 여부(시행령 제16조의2제2항)·외국인투자기업 예외(같은 조 제1항)·지역본부(같은 조 제3항) 해당 여부는 입력값을 그대로 씀 — 도구가 판정하지 않음",
    "사택 제공 이익 비과세 유지(제18조의2제3항 괄호, 시행령 제16조의2제5항 → 소득세법 시행령 제17조의4제1호)는 2024.1.1. 이후 지급분부터(법률 제19936호 부칙 제6조) — "
    "이 도구는 귀속연도 2024부터로 처리, 2023년 귀속분을 2024년에 지급한 경우는 지급일 기준으로 따로 확인",
    "원천징수(제18조의2제4항) 월 세액은 입력한 월 지급액(monthly_pay) × 세율 — 확인할 것: monthly_pay가 그 달 원천징수 대상 근로소득과 같은지(비과세 급여를 넣었는지 뺐는지)",
    "끝수: 세액은 원 단위까지 계산(원 미만 버림) — 납부할 때 10원 미만 끝수는 버림(국고금 관리법 제47조제1항)",
]
# 원문 대조로 닫은 것(법제처 시행본·부칙, 2026-11-15) — 결과의 '대조'로 내보낸다.
_FW_VERIFIED = [
    "2014.1.1. 전 근무 시작자의 2016 귀속: 법률 제12173호 부칙 제59조로 종전 제18조의2제2항(2013.10.31. 시행본 '국내에서 근무함으로써 2014년 12월 31일까지 받는 근로소득' — 5년 기간 문언 없음)을 적용하고, "
    "법률 제12853호 부칙 제8조는 본문 개정(기한 2016.12.31.)을 이들에게도 적용 — 5년을 세지 않음. 특수관계기업 근로는 부칙 제59조 단서로 개정규정 적용",
    "지방세특례제한법 제106조의2: 2014.3.24. 신설 뒤 개정 없음(2026.6.2. 시행본 조문 연혁 표시) — 2016~2026 같은 문언(제18조의2제2항 세율의 100분의 10, 개인지방소득세 세액공제·감면 규정은 적용 안 함)",
    "소득세법 시행령 제17조의4제1호(사택 제공 이익): 2024.11.12.·2025.11.28.·2026.10.1. 시행본 같은 문언(부처 이름만 바뀜)",
    "농어촌특별세: 제18조의2 과세특례는 비과세(농어촌특별세법 제4조제12호, 시행령 제4조제6항제1호 2016.12.1. 시행본·제7항제1호 2026.1.2. 시행본에 제18조·제18조의2 열거)",
]


@mcp.tool(annotations=CALC)
@_guard
def foreign_worker_flat_tax(
    year: YEAR,
    first_work_date: Annotated[str, Field(description="국내에서 최초로 근로를 제공한 날(YYYY-MM-DD). 2014.1.1. 전이면 2023 귀속부터 기산일을 2014.1.1.(또는 reentry_date)로 바꿔 셈")],
    taxable_pay: Annotated[int, Field(description="총급여(원, 비과세 제외) — 누진세율 비교와 단일세율 과세대상에 모두 쓰임", ge=0)],
    nontaxable_pay: Annotated[int, Field(description="비과세 근로소득 합계(원) — 단일세율에서는 비과세를 적용하지 않으므로 과세대상에 더함(제18조의2제3항)", ge=0)] = 0,
    housing_benefit_nontaxable: Annotated[int, Field(description="nontaxable_pay 중 사택 제공 이익 비과세분(원, 소득세법 시행령 제17조의4제1호) — 2024 귀속부터 단일세율 과세대상에서 뺌", ge=0)] = 0,
    tax_base: Annotated[int | None, Field(description="누진세율 비교용 종합소득 과세표준(원). 모르면 생략 — wage_income_tax와 같이 근로소득금액 − 본인 기본공제 150만 원")] = None,
    other_credits: Annotated[int | None, Field(description="누진세율 비교용 근로소득세액공제 외 세액공제 합계(원). 생략하면 과세표준을 생략한 경우에만 표준세액공제 13만 원", ge=0)] = None,
    regional_hq: Annotated[bool, Field(description="외국인투자 촉진법 시행령에 따른 지역본부 근무(시행령 제16조의2제3항)이면 true — 최초 근로 시작 기한이 없음")] = False,
    related_party_employer: Annotated[bool, Field(description="근로를 제공하는 기업이 특수관계기업(시행령 제16조의2제2항: 친족관계·경영지배관계)이면 true")] = False,
    fie_excepted: Annotated[bool, Field(description="그 특수관계기업이 시행령 제16조의2제1항의 외국인투자기업(제121조의2 감면기업 등)이면 true — 제외 대상에서 빠짐")] = False,
    daily_worker: Annotated[bool, Field(description="일용근로자이면 true(적용 제외)")] = False,
    korean_national: Annotated[bool, Field(description="과세연도 종료일 현재 대한민국 국적이면 true(적용 제외)")] = False,
    reentry_date: Annotated[str | None, Field(description="2014.1.1. 전 근무 시작자가 출국 후 2014.1.1. 이후 재입국해 근로를 시작한 날(YYYY-MM-DD, 선택)")] = None,
    monthly_pay: Annotated[int | None, Field(description="원천징수 비교용 월 지급 근로소득(원, 선택)", ge=0)] = None,
) -> dict:
    """Foreign worker flat-rate income tax option vs progressive tax (외국인근로자 단일세율 과세특례).
외국인 임원·사용인의 근로소득을 단일세율(2016 귀속 17%, 2017 귀속부터 19%)로 과세하는 경우와 일반 누진세율(근로소득공제·세액공제 적용)로 과세하는 경우를 같은 귀속연도로 계산해 어느 쪽이 적은지 보여 준다(조세특례제한법 제18조의2).
언제: 외국인 근로자의 연말정산이나 종합소득 신고에서 단일세율 특례를 신청할지 정할 때, 또는 원천징수를 단일세율로 할지 정할 때.
입력: 귀속연도(2016~2026) → year, 국내 최초 근로일 → first_work_date, 총급여(비과세 제외) → taxable_pay, 비과세 근로소득 → nontaxable_pay, 그중 사택 제공 이익 → housing_benefit_nontaxable, 누진세율 비교용 과세표준·세액공제(선택) → tax_base·other_credits, 지역본부·특수관계기업·외국인투자기업 예외·일용·국적 → regional_hq·related_party_employer·fie_excepted·daily_worker·korean_national, 재입국일(선택) → reentry_date, 월 지급액(선택) → monthly_pay.
규칙(연말 시행본 문언과 부칙): 단일세율은 비과세·공제·감면·세액공제를 모두 적용하지 않고 종합소득과세표준에 합산하지 않음(제18조의2제3항) — 비과세 급여도 과세대상에 들어감, 2024.1.1. 이후 지급분부터 사택 제공 이익 비과세는 유지(법률 제19936호 부칙 제6조).
  적용기간: 최초 근로일부터 5년 이내에 끝나는 과세기간(2022 귀속까지), 20년(2023 귀속부터, 법률 제19199호 부칙 제10조로 시행 당시 20년이 지나지 않은 사람에게도 적용).
  최초 근로 시작 기한: 2017~2018 시행본 2018.12.31., 2019~2021 2021.12.31., 2022~2023 2023.12.31., 2024~2026 2026.12.31.(지역본부는 기한 없음). 2016 시행본은 2016년 과세기간까지만.
  2014.1.1. 전 근무 시작자: 2018.12.31.까지만 19%(법률 제14390호 부칙 제10조제1항), 2023 귀속부터는 기산일 2014.1.1.(기획재정부 소득세제과-135).
  특수관계기업에 근로를 제공하면 제외(외국인투자기업 예외). 단일세율을 고르면 외국인기술자 감면(제18조) 등 감면을 함께 받을 수 없음(같은 조 제3항).
결과: 적용 가능 여부와 사유, 단일세율(과세대상·소득세·지방소득세), 누진세율(wage_income_tax와 같은 계산), 차이와 더 적은 쪽, 월 원천징수 비교, 근거·한계."""
    D = _ymd("first_work_date", first_work_date)
    if D is None:
        raise ValueError("first_work_date 필요")
    R = _ymd("reentry_date", reentry_date)
    from .engine import calc_foreign_worker as FW
    el = FW.flat_eligibility(year, D, regional_hq=regional_hq, related_party_employer=related_party_employer,
                             fie_excepted=fie_excepted, daily_worker=daily_worker, korean_national=korean_national, reentry_date=R)
    flat = FW.flat_tax(year, taxable_pay, nontaxable_pay, housing_benefit_nontaxable)
    prog = FW.progressive_tax(year, taxable_pay, tax_base, other_credits)
    결과 = {"단일세율_적용가능": el["가능"], "적용불가_사유": el["사유"], "기산일": el["기산일"], "적용_마지막_귀속연도": el["마지막연도"],
          "단일세율": flat, "누진세율": prog}
    if el["가능"]:
        diff = prog["합계"] - flat["합계"]
        결과["차이(누진−단일, 지방소득세 포함)"] = diff
        결과["더_적은_쪽"] = "단일세율" if diff > 0 else ("누진세율" if diff < 0 else "같음")
    else:
        결과["더_적은_쪽"] = "누진세율(단일세율 적용 불가)"
    if monthly_pay is not None:
        결과["월_원천징수_단일세율"] = monthly_pay * flat["세율"] // 100
    근거 = el["근거"] + ["조세특례제한법 제18조의2제3항(비과세·공제·감면·세액공제 배제, 종합소득과세표준 불합산)",
                        "조세특례제한법 제18조의2제4항(매월분 원천징수 단일세율)·시행령 제16조의2제4항~제7항(신청·포기)",
                        "지방세특례제한법 제106조의2(개인지방소득세 세율 = 제18조의2제2항 세율의 100분의 10, 지방세 감면·세액공제 배제)",
                        "누진세율: 소득세법 제47조①·제55조·제59조·제59조의4⑨(wage_income_tax와 같은 엔진), 지방소득세 결정세액의 10%"]
    if flat["사택이익제외액"]:
        근거.append("조세특례제한법 제18조의2제3항 괄호·시행령 제16조의2제5항·소득세법 시행령 제17조의4제1호, 법률 제19936호 부칙 제6조")
    주의 = el["주의"] + ["외국인기술자 감면(제18조) 대상이면 누진세율 쪽에 그 감면을 반영해 foreign_expert_income_reduction으로 따로 비교"]
    if prog["과세표준추정"]:
        주의.append("누진세율 과세표준은 본인 기본공제만 뺀 추정 — 부양가족 등 공제가 있으면 tax_base를 주세요")
    # 한계 중 입력과 관련 없는 줄은 뺀다 — 사택 줄은 사택 제공 이익을 넣었을 때만, 월 원천징수 줄은 monthly_pay를 넣었을 때만
    한계 = [x for x in _FW_LIMITS
            if not ((x.startswith("사택") and not housing_benefit_nontaxable) or (x.startswith("원천징수(") and monthly_pay is None))]
    return _ok(결과, " · ".join(근거), 주의=주의, 한계=한계, 대조=_FW_VERIFIED, 시행본=el["시행본"])


_FE_LIMITS = [
    "외국인기술자 범위(시행령 제16조제1항 각 호 — 엔지니어링기술도입계약, 연구원 요건, 2025 시행본부터 우수 해외인재)와 소재·부품·장비 특화선도기업등 근무(같은 조 제2항)는 입력값을 그대로 씀",
    "시행령 제16조제1항제2호 연구원 요건 개정(대통령령 제31444호, 2021.2.17.)은 2021.2.17. 이후 최초로 국내에서 근로계약을 체결하는 경우부터, 그 전 계약자는 종전 규정(부칙 제3조·제17조). "
    "제3호 우수 해외인재(대통령령 제35347호, 2025.2.28.)는 2025.2.28. 이후 지급받는 근로소득부터(부칙 제8조) — 귀속연도가 아니라 근로계약 체결일·지급일로 가르므로 입력할 때 그 기준으로 대상 여부를 정해 넣음",
    "'N년이 되는 날'은 최초 근로일부터 기산(첫날 산입) — '최초로 근로를 제공한 날부터 기산하여 연속적으로 5년이 되는 날이 속하는 달까지'(서면인터넷방문상담2팀-39, 2005.1.5.; 국제세원관리담당관실-137, 2012.3.21.)",
    "2018년 최초 근로자의 2023년 이후 재감면(법률 제19199호 부칙 제9조 문언)과 소재·부품·장비 단서 대상자의 본문 10년 선택: 근거 없음 — 국세법령정보시스템 검색('외국인기술자 감면 5년이 되는 날이 속하는 달 기산'·"
    "'외국인기술자 소득세 감면 10년 2018년 최초 근로 부칙 제9조', 2026-11-15)에 해당 문서 없음, 서면질의 필요. 부칙 문언대로 계산한 결과와 다시 감면하지 않는 경우의 차이는 주의에 표시",
    "감면대상 근로소득금액은 근로소득금액을 총급여 비율로 나눔(소득세법 제59조의5 준용) — 다른 종합소득이 있으면 종합소득 산출세액 기준으로 다시 계산해야 함",
    "지방소득세: 지방세특례제한법 제106조 감면은 최초 근로 2018.12.31. 이전·2년만 규정(2014.12.31. 개정 뒤 그대로) — 이 도구는 개인지방소득세 감면을 계산하지 않고 감면 후 소득세의 10%를 참고로만 붙임",
    "끝수: 감면세액은 원 단위까지 계산(원 미만 버림) — 납부할 때 10원 미만 끝수는 버림(국고금 관리법 제47조제1항)",
]
_FE_VERIFIED = [
    "소득세법 제59조의5: 2013.1.1. 개정(2014.1.1. 조 이동) 뒤 개정 없음 — 2016~2026 같은 문언",
    "농어촌특별세: 제18조 감면은 비과세(농어촌특별세법 제4조제12호, 시행령 제4조제6항제1호 2016.12.1. 시행본·제7항제1호 2026.1.2. 시행본에 제18조 열거)",
    "최저한세: 조세특례제한법 제132조제2항은 사업소득에 대한 소득세만 대상(2016.10.4.·2026.9.18. 시행본) — 근로소득 감면인 제18조는 대상이 아님",
    "중복지원 배제: 조세특례제한법 제127조(2016.10.4.·2026.9.18. 시행본)에 제18조를 든 항 없음",
    "지방세특례제한법 제106조: 2014.12.31. 개정 뒤 개정 없음(2026.6.2. 시행본 조문 연혁 표시)",
]


@mcp.tool(annotations=CALC)
@_guard
def foreign_expert_income_reduction(
    year: YEAR,
    first_work_date: Annotated[str, Field(description="국내에서 최초로 근로를 제공한 날(YYYY-MM-DD, 2015-01-01 이후)")],
    gross_pay: Annotated[int, Field(description="해당 귀속연도 총급여(원, 비과세 제외)", ge=0)],
    category: Annotated[Literal["엔지니어링기술도입계약", "연구원", "우수해외인재"], Field(description="시행령 제16조제1항 해당 호: 엔지니어링기술도입계약(제1호), 연구원(제2호), 우수해외인재(제3호, 2025 시행본부터)")],
    category_requirements_met: Annotated[bool, Field(description="그 해 시행령 제16조제1항 해당 호의 요건(예: 연구원은 학위·경력·연구기관 근무)을 모두 갖추면 true")],
    sobujang: Annotated[bool, Field(description="소재·부품·장비 특화선도기업등 근무(시행령 제16조제2항)이고 최초 근로일이 2020.1.1.~2022.12.31.이면 true — 70%(3년)+50%(2년)")] = False,
    korean_national: Annotated[bool, Field(description="대한민국 국적이면 true(대상 아님)")] = False,
    related_party_employer: Annotated[bool, Field(description="연구원(제2호): 근로를 제공하는 기업과 친족관계·경영지배관계이면 true — 2021 귀속부터 대상 아님(제2호다목)")] = False,
    flat_rate_elected: Annotated[bool, Field(description="같은 해 단일세율 과세특례(제18조의2)를 신청했으면 true — 감면을 함께 받을 수 없음")] = False,
    computed_tax: Annotated[int | None, Field(description="종합소득 산출세액(원). 생략하면 wage_income_tax와 같은 엔진으로 계산", ge=0)] = None,
    tax_base: Annotated[int | None, Field(description="computed_tax를 생략할 때 쓸 과세표준(원, 선택)", ge=0)] = None,
    other_income_amount: Annotated[int, Field(description="근로소득금액 외 종합소득금액(원) — 감면 비율의 분모에 더함", ge=0)] = 0,
    eligible_wage_70: Annotated[int | None, Field(description="70% 감면 기간에 발생한 총급여(원, 선택). 생략하면 근무 달 수로 고르게 나눔", ge=0)] = None,
    eligible_wage_50: Annotated[int | None, Field(description="50% 감면 기간에 발생한 총급여(원, 선택). 생략하면 근무 달 수로 고르게 나눔", ge=0)] = None,
    other_credits: Annotated[int | None, Field(description="근로소득세액공제 외 세액공제 합계(원, 선택). 생략하면 과세표준·산출세액을 모두 생략한 경우에만 표준세액공제 13만 원", ge=0)] = None,
) -> dict:
    """Foreign engineer/researcher income tax reduction by first-work-start date (외국인기술자 소득세 감면).
외국인기술자가 국내에서 받는 근로소득에 대해 최초 근로일부터 정해진 기간 동안 소득세를 50%(소재·부품·장비 단서는 3년 70% 뒤 2년 50%) 감면하는 금액을 귀속연도별로 계산한다(조세특례제한법 제18조).
언제: 외국인 기술자·연구원의 연말정산이나 종합소득 신고에서 감면 기간과 감면세액을 정할 때, 단일세율 특례와 어느 쪽이 나은지 비교할 때.
입력: 귀속연도(2016~2026) → year, 국내 최초 근로일 → first_work_date, 총급여(비과세 제외) → gross_pay, 시행령 제16조제1항 해당 호와 요건 충족 → category·category_requirements_met, 소재·부품·장비 → sobujang, 국적·특수관계·단일세율 신청 → korean_national·related_party_employer·flat_rate_elected, 산출세액(선택) → computed_tax 또는 과세표준 → tax_base, 다른 종합소득금액 → other_income_amount, 감면율별 총급여(선택) → eligible_wage_70·eligible_wage_50, 그 밖의 세액공제 → other_credits.
규칙(연말 시행본 문언과 부칙): 최초 근로일 2018.12.31. 이전 — 2년이 되는 날이 속하는 달까지 50%(법률 제16009호 부칙 제40조), 2019.1.1. 이후 — 5년(부칙 제7조), 2023 귀속부터 10년(법률 제19199호, 부칙 제9조: 시행 당시 5년이 지나지 않은 사람에게도 적용).
  최초 근로 기한: 2018.12.31.(2016~2018 시행본), 2021.12.31.(2019~2021), 2023.12.31.(2022~2023), 2026.12.31.(2024~2026). 소재·부품·장비 단서는 최초 근로일 2020.1.1.~2022.12.31.(법률 제16835호 부칙 제11조).
  감면세액 = 산출세액 × 감면대상 근로소득금액 / 종합소득금액 × 감면율(소득세법 제59조의5 준용). 근로소득세액공제는 감면 비율만큼 줄임. 단일세율(제18조의2)을 고르면 감면을 적용하지 않음(같은 조 제3항).
  원천징수: 2016~2019 시행본은 징수할 소득세의 50%, 2020 시행본부터는 징수할 소득세에서 감면세액을 뺀 금액(제18조제3항).
결과: 감면 구간(시작·끝 달·율), 그해 감면율별 달 수와 총급여, 산출세액·감면세액·근로소득세액공제·결정세액, 근거·한계."""
    D = _ymd("first_work_date", first_work_date)
    if D is None:
        raise ValueError("first_work_date 필요")
    if D > date(year, 12, 31):
        raise ValueError(f"first_work_date {D} — 귀속연도 {year}년보다 뒤")
    from .engine import calc_foreign_worker as FW
    사유 = []
    if korean_national:
        사유.append("대한민국 국적자는 외국인기술자 아님(시행령 제16조제1항)")
    if not category_requirements_met:
        사유.append(f"시행령 제16조제1항 {category} 요건 미충족(입력)")
    if category == "우수해외인재" and year < 2025:
        사유.append("우수 해외인재(시행령 제16조제1항제3호)는 2025 시행본부터 — 그 전 귀속연도에는 없음")
    if category == "연구원" and related_party_employer and year >= 2021:
        사유.append("연구원은 근로를 제공하는 기업과 친족관계·경영지배관계가 아니어야 함(시행령 제16조제1항제2호다목, 2021.2.17. 개정)")
    if flat_rate_elected:
        사유.append("단일세율 과세특례(제18조의2)를 적용하면 감면 규정을 적용하지 않음(제18조의2제3항)")
    win = FW.expert_windows(D, sobujang)
    mon = FW.expert_months(year, win["구간"], D)
    def ym(i):
        return f"{i // 12}-{i % 12 + 1:02d}"
    구간 = [{"시작": ym(a), "끝": ym(b), "감면율": r, "근거": g} for a, b, r, g in win["구간"]]
    worked = mon["근무달수"]
    if eligible_wage_70 is None and eligible_wage_50 is None:
        w70 = gross_pay * mon["70%달수"] // worked if worked else 0
        w50 = gross_pay * mon["50%달수"] // worked if worked else 0
        배분 = f"총급여를 그해 근무 {worked}개월에 고르게 나눔(70% {mon['70%달수']}개월, 50% {mon['50%달수']}개월) — 실제 월별 급여가 다르면 eligible_wage_70·eligible_wage_50을 주세요"
    else:
        w70, w50 = eligible_wage_70 or 0, eligible_wage_50 or 0
        배분 = "감면율별 총급여는 입력값"
    if 사유:
        w70 = w50 = 0
    prog = FW.progressive_tax(year, gross_pay, tax_base, None)
    t = computed_tax if computed_tax is not None else prog["산출세액"]
    red = FW.expert_reduction(year, gross_pay, w70, w50, t, other_income_amount)
    reduce_amt = min(red["감면세액"], t)
    credit = I.earned_tax_credit(t, gross_pay, reduced_tax=reduce_amt, year=year)
    assumed = computed_tax is None and tax_base is None
    if other_credits is None:
        others = min(130_000, max(0, t - reduce_amt - credit)) if assumed else 0
    else:
        others = min(other_credits, max(0, t - reduce_amt - credit))
    decided = max(0, t - reduce_amt - credit - others)
    결과 = {"감면_적용가능": not 사유, "적용불가_사유": 사유, "감면구간": 구간, "그해_달수": mon,
          "감면대상_총급여_70%": w70, "감면대상_총급여_50%": w50,
          "산출세액": t, "근로소득금액": red["근로소득금액"], "종합소득금액": red["종합소득금액"], "감면세액": reduce_amt,
          "근로소득세액공제(감면 반영)": credit, "그밖의세액공제": others, "결정세액": decided,
          "지방소득세(참고: 결정세액의 10%)": decided // 10}
    근거 = ["조세특례제한법 제18조제1항(연말 시행본 문언)", "조세특례제한법 시행령 제16조(외국인기술자 범위·감면신청)"] + win["근거"] + [
        "소득세법 제59조의5②·①(감면세액 = 산출세액 × 감면대상 소득금액 / 종합소득금액)", "소득세법 제59조(근로소득세액공제, 감면 비율만큼 축소)",
        "조세특례제한법 제18조제3항(원천징수: 2016~2019 시행본 50%, 2020 시행본부터 감면세액 제외)", "조세특례제한법 제18조의2제3항(단일세율과 함께 적용 불가)"]
    주의 = win["주의"] + [배분, "단일세율과 비교하려면 foreign_worker_flat_tax로 같은 해를 계산해 결정세액을 견줌"]
    if assumed:
        주의.append("산출세액은 본인 기본공제만 뺀 과세표준으로 추정 — 실제 과세표준이나 산출세액을 주세요")
    return _ok(결과, " · ".join(근거), 주의=주의, 한계=_FE_LIMITS, 대조=_FE_VERIFIED)


@mcp.tool(annotations=CALC)
@_guard
def daily_worker_withholding(daily_wage: Annotated[int, Field(description="일급(원)")], year: Annotated[int, Field(description="지급연도(2016~2026)")] = 2025,
                             work_date: Annotated[str | None, Field(description="근로 제공일(YYYY-MM-DD, 선택) — 일용 근로소득공제(1일 10만→15만원)는 2019.1.1. 이후 발생(근로 제공) 소득분부터라 지급연도와 다르면 이 날짜로 정함")] = None,
                             work_days: Annotated[int, Field(strict=True, gt=0, description="한 사람에게 동일한 일급·공제 기준으로 한 번에 지급하는 근로일수. 매일 지급하면 호출마다 1일")] = 1) -> dict:
    """Daily worker withholding tax on daily wages (6%, 55% credit) (일용근로자 원천징수).
    일용근로자 원천징수세액((일급 − 근로소득공제) × 6% × (1 − 55%), 1천 원 미만 소액부징수). 언제: 일용근로자에게 일급을 지급할 때 원천징수할 세액을 계산한다.
입력: 일급(원) → daily_wage, 지급연도(2016~2026) → year, 근로 제공일(선택) → work_date, 한 번에 지급하는 근로일수(기본 1일) → work_days. 모든 날의 일급과 공제 기준이 같을 때 사용한다.
연도: 일용 근로소득공제 1일 10만원(2018.12.31.까지 근로 제공분), 15만원(2019.1.1. 이후 발생 소득분 — 법률 제16104호 부칙 일반적 적용례). 근로 제공일 기준이라 2018.12.에 일하고 2019년에 받으면 10만원 — work_date로 구분.
결과: 지급분 원천징수세액, 개인지방소득세 특별징수세액과 10원 미만을 버린 지방세 납부액. 일급 20만원을 7일분 한 번에 지급하면 지방세 납부액은 940원, 하루씩 지급하면 매회 130원이다(2019년 이후 근로 제공분). Withholding on daily workers' wages."""
    national_tax = I.daily_worker_tax(daily_wage, year, work_days)   # 지급연도 범위 확인(연도표 밖이면 오류)
    기준연도, 주의 = year, None
    if work_date:
        try:
            wd = date.fromisoformat(str(work_date)[:10])
        except ValueError:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"work_date={work_date!r} — 근로 제공일 YYYY-MM-DD"]}
        기준연도 = wd.year
        if wd.year != year:
            주의 = f"근로 제공일 {wd}(지급연도 {year}년과 다름) — 근로소득공제는 발생(근로 제공) 기준이라 {wd.year}년 규정 적용(법률 제16104호 부칙)"
    elif year == 2019:
        주의 = "2018.12.31. 이전에 근로를 제공하고 2019년에 지급했다면 근로소득공제는 1일 10만원(2019.1.1. 이후 발생분부터 15만원) — work_date를 넣어 다시 계산"
    공제 = 100_000 if 기준연도 <= 2018 else 150_000   # 엔진 I.daily_worker_tax와 같은 연도표(제47조②)
    if 기준연도 != year:
        national_tax = I.daily_worker_tax(daily_wage, 기준연도, work_days)
    out = _ok({"원천징수세액": national_tax, "근로소득공제(1일)": 공제,
               **daily_local_withholding(national_tax, year, work_days)},
              "소득세법 제134조③·제129조①4호·제47조②·제86조, 지방세법 제103조의13제1항, " + LOCAL_ROUNDING_BASIS,
              요건확인=("세법 조문 MCP의 law_article에서 소득세법 시행령 제20조는 근로 제공일, "
                    "지방세법 제103조의13은 지급일을 as_of로 지정해 확인하세요. "
                    f"이 계산은 거주자 한 사람에게 {work_days}일분을 한 번 지급하는 경우입니다."),
              지방세_산식="소액부징수 반영 후 국세 원천징수세액 × 10%. 국세와 지방세의 납부 끝수는 각각 처리합니다.",
              산식=f"(일급 {daily_wage:,} − {공제 // 10_000}만원) × 6% × (1 − 55%)로 계산한 일별 세액 × {work_days}일. 지급분 합계가 1천원 미만이면 부징수 — 근로소득공제는 {기준연도}년 근로 제공분 기준")
    if 주의:
        out["주의"] = 주의
    return out


@mcp.tool(annotations=CALC)
@_guard
def deemed_bonus_resettlement(gross_pay: Annotated[int, Field(description="귀속연도 당초 총급여(원)")], tax_base: Annotated[int, Field(description="당초 과세표준(원)")],
                              bonus: Annotated[int, Field(description="소득처분 상여(원)")], year: YEAR,
                              other_credits: Annotated[int, Field(description="근로소득세액공제 외 세액공제 합계(원). 0(기본)이면 표준세액공제 13만 원(소득세법 제59조의4제9항)을 적용해 결정세액을 구하고, 0보다 크면 이 금액만 빼며 표준세액공제는 따로 더하지 않음(특별세액공제와 택일 — 표준세액공제 대상자는 13만 원을 포함해 넣음)")] = 0,
                              prev_decided: Annotated[int | None, Field(description="당초 결정세액(원) = 산출세액 − 근로소득세액공제 − 표준세액공제(13만 원) − 그 밖의 세액공제, 즉 wage_income_tax의 결정세액(참고)와 같은 기준(표준세액공제 반영 후). 모르면 생략 — 같은 방식으로 재계산")] = None) -> dict:
    """Deemed bonus year-end resettlement: additional withholding after income disposition (소득처분 상여 재정산).
    소득처분 상여 연말정산 재정산(추가 원천징수세액). 언제: 법인세 소득금액 변동으로 상여 처분이 발생했을 때 해당 근로자의 연말정산을 재정산해 추가 원천징수세액을 구한다.
입력: 귀속연도 당초 총급여(원) → gross_pay, 당초 과세표준(원) → tax_base, 소득처분 상여(원) → bonus, 귀속연도(2016~2026) → year, 근로소득세액공제 외 세액공제 합계(원) → other_credits, 당초 결정세액(원, 모르면 생략) → prev_decided.
결정세액 = 산출세액 − 근로소득세액공제 − 표준세액공제 13만 원(other_credits=0일 때, 제59조의4제9항·제137조제3항 — wage_income_tax 결정세액(참고)와 같은 기준) − other_credits. 당초·재정산 모두 같은 식.
결과: 재정산총급여·재정산과세표준·재정산결정세액·당초결정세액·추가 원천징수세액·표준세액공제, 근거(법인세법 제67조, 소득세법 시행령 제192조, 소득세법 제137조). Year-end resettlement after a deemed bonus (income disposition) is added to wages."""
    return _ok(I.deemed_bonus_resettlement(gross_pay, tax_base, bonus, other_credits, prev_decided, year=year),
               "법인세법 제67조, 소득세법 시행령 제192조, 소득세법 제137조",
               주의="총급여 연동 소득·세액공제(신용카드 공제 등)는 수기 보정 필요")


# ───────── 근로소득 총급여(본문·헬퍼는 tools_income.py) ─────────
@mcp.tool(annotations=CALC)
@_guard
def earned_income_gross_pay(year: YEAR,
                            items: Annotated[list, Field(description="근로소득 항목 [{kind, amount, facts}] — kind: 급여·상여·잉여금처분상여·인정상여·식사대·자가운전보조금·출산·보육수당·직무발명보상금·연장근로수당·사택제공이익·주택자금대여이익·단체보험료·학자금·실비변상여비·사회보험료_본인부담분_회사대납·사회보험료_사용자부담분. facts는 종류별 사실관계 dict(빠지면 필요한 입력을 돌려줌)")]) -> dict:
    """Employment earned income total salary: taxable vs non-taxable pay items and wage deduction (근로소득 총급여액).
    근로소득 항목별 과세·비과세를 판정하고 귀속연도를 확인해 총급여액·근로소득공제·근로소득금액을 계산한다(소득세법 제20조·제12조3호·제47조, 시행령 제11조·제12조·제17조·제17조의2~4·제38조·제49조).
    언제: 연말정산·종합소득세 신고에서 급여·상여·수당·복리후생 급여 자료로 총급여액과 근로소득금액을 구할 때.
    입력: 귀속연도(2016~2026) → year, 항목 목록 [{kind, amount, facts}] → items.
      kind와 facts(필요한 사실):
        · 급여·상여 — 다른 해 근로분이면 service_year
        · 잉여금처분상여 — resolution_date(결의일 연도 귀속) / 인정상여 — service_year
        · 식사대 — months, meal_provided / 자가운전보조금 — months, vehicle(본인소유|본인명의임차|기타), business_use, actual_travel_reimbursed
        · 출산·보육수당 — purpose(보육: months, child_age(과세기간 개시일 현재 만 나이, 6세 이하) / 출산: 2024~ within_2y_of_birth·payment_count(사용자별 지급 차수)·related_party, 그 전 months. 2024년 지급분은 2021.1.1. 이후 출생 자녀면 child_born_on(출생일)으로 2년 요건을 대신함. 2025~ 요건 미충족 출산 급여는 전액 과세).
          보육 한도: 2016~2023 월 10만원(출산 포함), 2024~2025 월 20만원(근로자 1인당), 2026~ 자녀 1명당 월 20만원 —
          2026~는 child_ages(자녀별 개시일 나이 목록) 또는 child_count, 또는 자녀별 항목으로 나누고 facts.child(자녀 이름)를 다르게
        · 직무발명보상금 — retired(퇴직 후면 기타소득), 2024~ related_party
        · 연장근로수당 — eligible_occupation, 해당 시 prior_year_gross(필수)·monthly_regular_wage(광산·일용은 mine_or_daily).
          monthly_regular_wage가 없으면 같은 호출 항목으로 영 제17조제1항 월정액급여를 산정(연간 합계 ÷ months, 기본 12) —
          지급 형태가 이름만으로 정해지지 않는 항목(직무발명보상금·학자금·출산 급여 등)은 facts.regular_monthly(매월 정기 지급 여부)
        · 사택제공이익 — position / 주택자금대여이익 — sme(2024~ related_party, 2024년은 2024.2.28.까지 발생분 accrued_before_20240229 — 비과세)
        · 지급일: 식사대(2023.1.1. 이후 받는 분)·출산·보육수당(2024.1.1.·2026.1.1. 이후 지급분)·연장근로수당(2026 과세기간 지급분)은 부칙이 지급분 기준 —
          귀속연도와 다른 해에 지급했으면 facts.paid_date(YYYY-MM-DD)로 항목을 나눠 넣으면 지급일 한도 적용(넣지 않으면 귀속연도 한도, 경계 연도엔 주의)
        · 학자금 — beneficiary(본인|가족), 본인이면 requirements_met / 실비변상여비 — actual_cost
        · 단체보험료(연 한도) / 사회보험료_본인부담분_회사대납(과세) / 사회보험료_사용자부담분 — insurance
    결과: 항목별(과세액·비과세액·근거·사유)·제외 항목(다른 해·다른 소득)·총급여액·비과세 합계·근로소득공제·근로소득금액."""
    return _earned_income_gross_pay_impl(year, items)


# ───────── 세무조사 판정 도구 10개 ─────────
@mcp.tool(annotations=CALC_OPEN, description="""Related party test between two persons under national tax, corporate tax and gift tax acts (특수관계 판정).
두 당사자의 특수관계 여부·호수를 국세기본법·법인세법·상증법 기준으로 판정한다. 언제: 세무조사·증여의제 검토에서 두 사람·법인 간 특수관계와 적용 호수를 확인할 때.
입력: 당사자 a(이름) → a, 당사자 b(이름) → b, 사실관계 시점(YYYY-MM-DD, 필수) → on, people={이름: {구분: "개인"|"법인"}} → people, family=[[a, b, "부모자녀"|"배우자"]] → family, stakes=[[보유자, 법인, 지분율(0~1)]] → stakes, officers={법인: [이름]} → officers, employees={법인: [이름]} → employees, livelihood=[[부양자, 피부양자]] → livelihood, 생계를 함께하는 친족 사실관계 [{친족, 상대방, 주민등록_동일세대, 동거_사실, 생활비_공동부담, 독립생계_소득, 경제적_지원, 별거_사유, 별도_임대차, 별거_증빙_유형, 연말정산_부양가족_등록, 수입_상대방계좌_입금, 혼인_독립가구}] → livelihood_shared, influence=[[사실상 영향력자, 법인]] → influence, group={기업집단: [계열회사]} → group, group_exempt={법인: 공정위 통지 내용} → group_exempt, 법령 인용 포함 여부 → with_citation.
생계를 함께하는 친족(국기령 제1조의2제2항제3호, 법인령 제2조제8항제3호 — 2019.2.12.~2023.12.31. 제2조제5항제3호, 그 전 제87조제1항제3호): 전제는 상대방이 다른 당사자 본인의 임원·사용인(같은 법인 동료는 아님) 또는 생계유지자, 친족이 기준일 친족 범위(2023.3.1.부터 4촌 혈족·3촌 인척) 안. 1차 기준은 동거 불요·생활비 공동 부담: 생활비 공동부담, 무소득+정기송금, 수입이 상대방 계좌로 입금이면 생계 공동 / 안정 소득+따로 거주 또는 별도 세대+생활비 각자+지원 없음, 제3자 지원(금융자료), 혼인 독립 가구+주소 다름(소득 없으면 제외)이면 생계 별도 / 주민등록 동일세대는 객관 자료(진술서만은 안 됨)로 반증해야 하고, 동일세대+소득만·동거만·부양가족 공제 이력이면 생계 공동 추정(인정되는 증빙 안내) / 그 밖은 입력 확인 필요(확인할 항목·필요 자료). 상증법에는 이 항목 없음.
결과: 특수관계 여부·적용 호수와 근거 조문(기준일 시행 법령 위치), 근거, 생계를_함께하는_친족(결론·사유·결정·해석 번호). 특수관계 조문의 기준일 위치·원문만 필요하면 조문 MCP(korean-tax-mcp) find_article(keyword='특수관계인의 범위', law_name=시행령, as_of=기준일)·law_article(as_of). 두 당사자의 특수관계 여부와 적용 호수를 국세기본법·법인세법·상증법 기준으로 판정한다(두 사람·법인 간 특수관계와 적용 호수 확인).""")
@_guard
def related_judge(a: Annotated[str, Field(description='당사자 a(이름)')], b: Annotated[str, Field(description='당사자 b(이름)')],
                  on: Annotated[str, Field(description='사실관계 시점 YYYY-MM-DD(필수, 친족 범위·조문 위치가 시점마다 다름)')],
                  people: Annotated[dict, Field(description='사람·법인 목록 {이름: {"구분": "개인"|"법인"}. 예: {"김갑": {"구분": "개인"}, "㈜대한": {"구분": "법인"}}')],
                  family: Annotated[list, Field(description='친족 관계 목록 [[a, b, "부모자녀"|"배우자"]]. 예: [["김갑", "김을", "부모자녀"]] — 부모자녀는 [부모, 자녀] 순서')],
                  stakes: Annotated[list, Field(description='직접보유비율 목록 [[보유자, 법인, 지분율(0~1)]]. 예: [["김갑", "㈜대한", 0.30]]')],
                  officers: Annotated[dict | None, Field(description='임원 목록 {법인: [이름]}. 예: {"㈜대한": ["김갑"]}')] = None,
                  employees: Annotated[dict | None, Field(description='직원 목록 {법인: [이름]}. 예: {"㈜대한": ["김을"]}')] = None,
                  livelihood: Annotated[list | None, Field(description='부양 관계 [[부양자, 피부양자]]. 예: [["김갑", "김이쁜"]]')] = None,
                  livelihood_shared: Annotated[list | None, Field(description='생계를 함께하는 친족 사실관계 [{친족, 상대방(임원·사용인·생계유지자), 주민등록_동일세대: true|false|모름, 동거_사실: 같은집_공유구조|같은집_독립구조|따로거주|모름, 생활비_공동부담: 공동|각자분담_증빙있음|각자분담_증빙없음|일방지원|모름, 독립생계_소득: 안정소득_있음|소액_일시|없음|모름, 경제적_지원: 정기송금_있음|차입후상환|용돈수준|제3자_지원|없음|모름, 별거_사유: 취학|질병요양|근무|사업|혼인파탄|독립|해당없음, 별도_임대차: bool, 별거_증빙_유형: [공과금·관리비_명의|금융_송금|출입국|전화·인터넷_가입|임대차_중개확인|진술서만|없음], 연말정산_부양가족_등록: bool, 수입_상대방계좌_입금: bool, 혼인_독립가구: bool, 친족관계?: 배우자|혈족|인척, 촌수?}]. 예: [{"친족": "이배우", "상대방": "김대표", "생활비_공동부담": "공동"}]')] = None,
                  influence: Annotated[list | None, Field(description='사실상 영향력 [[사실상 영향력자, 법인]]. 예: [["김갑", "㈜대한"]]')] = None,
                  group: Annotated[dict | None, Field(description='기업집단 {기업집단: [계열회사]}. 예: {"XX그룹": ["㈜대한", "㈜민국"]}')] = None,
                  group_exempt: Annotated[dict | None, Field(description='공정위 계열편입 유예·제외 통지 {법인: 통지 내용}. 예: {"㈜대한": "유예 통지"}')] = None,
                  with_citation: Annotated[bool, Field(description='법령 인용 포함 여부(기본 True)')] = True) -> dict:
    from .audit.agents.related_intake import normalize, to_case
    _chk.supported_year("on", on)   # 2016~2026 밖 기준일은 판정하지 않음(그 전 시행령의 친족 범위·호 구조를 대조하지 않음)
    try:
        case = to_case(normalize({"people": people, "family": family, "stakes": stakes, "officers": officers, "employees": employees,
                                  "livelihood": livelihood, "livelihood_shared": livelihood_shared, "influence": influence, "group": group}))
        case["group_exempt"] = {norm_name(k): v for k, v in (group_exempt or {}).items()}
        a, b = norm_name(a), norm_name(b)
        return _R.judge_all_at(case, a, b, on) if with_citation else _R.judge_all(case, a, b, on)
    except ValueError as e:
        return {"error": "입력 확인 필요 — 판정하지 않음", "문제": [str(e)]}


@mcp.tool(annotations=CALC, description="""Kinship degree check between two individuals and family scope for tax purposes (친족관계).
두 개인의 친족관계(혈족·인척 촌수, 배우자)와 기준일 친족 범위 해당 여부. 언제: 두 사람이 친족인지, 국세기본법·상증법상 친족 범위에 들어가는지 확인할 때.
입력: 당사자 a(이름) → a, 당사자 b(이름) → b, 기준일(YYYY-MM-DD) → on, family=[[a, b, "부모자녀"|"배우자"]] → family(related_judge와 동일 형식).
결과: 관계(촌수·배우자)·기준일·친족 범위·국기법 친족 여부·상증법 친족(사돈 포함) 여부. 두 개인의 친족관계(혈족·인척 촌수, 배우자)와 기준일 친족 범위 해당 여부를 확인한다.""")
@_guard
def kinship_check(a: Annotated[str, Field(description='당사자 a(이름)')], b: Annotated[str, Field(description='당사자 b(이름)')],
                  on: Annotated[str, Field(description='기준일 YYYY-MM-DD')],
                  family: Annotated[list, Field(description='친족 관계 목록 [[a, b, "부모자녀"|"배우자"]]. 예: [["김갑", "김을", "부모자녀"]] — related_judge와 동일 형식')]) -> dict:
    fam = [tuple(x) for x in family]
    blood, inlaw = _R.kin_limits(on)
    k = _R.kinship(fam, a, b)
    return {"관계": k, "기준일": on, "범위": f"혈족 {blood}촌·인척 {inlaw}촌·배우자",
            "국기법_친족": _R.is_kin(fam, a, b, "국기", on), "상증법_친족(사돈 포함)": _R.is_kin(fam, a, b, "상증", on)}


@mcp.tool(annotations=CALC, description="""Direct and indirect ownership ratio of a holder in a corporation, incl. circular holdings (간접 보유비율).
보유자→법인 직접·간접 보유비율(경로별 곱 합산, 순환출자 반영). 언제: 일감몰아주기·지배주주 판정에서 특정인이 법인에 얼마나 간접 보유하는지 계산할 때.
입력: 보유자(이름) → holder, 대상 법인(이름) → target, stakes=[[보유자, 법인, 지분율(0~1)]] → stakes(직접보유비율, related_judge와 동일).
결과: 직접비율·경로별 비율·합계·순환출자 여부, 근거(상증법 시행령 제34조의3제2항 — 2020.2.10.까지는 제34조의2제2항). 보유자→법인 직접·간접 보유비율을 계산한다(간접은 단계별 직접보유비율의 곱, 경로별 합산, 순환출자는 단계별 모두 반영).""")
@_guard
def ownership_ratio(holder: Annotated[str, Field(description='보유자(이름)')], target: Annotated[str, Field(description='대상 법인(이름)')],
                    stakes: Annotated[list, Field(description='직접보유비율 목록 [[보유자, 법인, 지분율(0~1)]]. 예: [["김갑", "㈜대한", 0.30]]')]) -> dict:
    st = _R.stake_rows(stakes)
    ps = _R.paths(st, holder, target)
    return {"직접": _R.direct(st, holder, target), "경로": [{"경로": " → ".join(p), "비율": r} for p, r in ps],
            "합계": sum(r for _, r in ps), "순환출자": _R.has_cycle(st)}


@mcp.tool(annotations=CALC, description="""Controlling shareholder test for beneficiary corporation in intra-group transfer gift tax (지배주주 판정).
수혜법인의 지배주주 판정(상증법 시행령 제34조의3제1항). 언제: 일감몰아주기 증여의제이익 계산에서 수혜법인의 지배주주가 누구인지 판정할 때.
입력: 수혜법인(이름) → corp, people={이름: {구분: "개인"|"법인"}} → people, family=[[a, b, "부모자녀"|"배우자"]] → family, stakes=[[보유자, 법인, 지분율(0~1)]] → stakes(related_judge와 동일 형식).
기준일: 수혜법인 사업연도 종료일 → on. 최대주주등을 묶는 친족 범위가 2023.2.28.까지 6촌 혈족·4촌 인척, 2023.3.1.부터 4촌 혈족·3촌 인척(국세기본법 시행령 제1조의2제1항).
결과: 지배주주(이름)·판정 이유·친족 범위. 수혜법인의 지배주주를 판정한다(중견기업 중 직접보유 최고자 / 법인이면 직접+간접 최고 개인).""")
@_guard
def dominant_shareholder(corp: Annotated[str, Field(description='수혜법인(이름)')],
                         people: Annotated[dict, Field(description='사람·법인 목록 {이름: {"구분": "개인"|"법인"}}. 예: {"김갑": {"구분": "개인"}}')],
                         family: Annotated[list, Field(description='친족 관계 [[a, b, "부모자녀"|"배우자"]]. 예: [["김갑", "김을", "부모자녀"]]')],
                         stakes: Annotated[list, Field(description='직접보유비율 [[보유자, 법인, 지분율(0~1)]]. 예: [["김갑", "㈜대한", 0.30]]')],
                         on: Annotated[str | None, Field(description="판정 기준일 = 수혜법인 사업연도 종료일(YYYY-MM-DD). 친족 범위가 2023.2.28.까지 6촌 혈족·4촌 인척, 2023.3.1.부터 4촌·3촌. 생략하면 현행 범위")] = None) -> dict:
    if on is not None:
        try:
            on = _chk.to_date("on", on).isoformat()
        except ValueError as ex:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(ex)]}
    who, why = _R.dominant_shareholder(people, [tuple(x) for x in family], _R.stake_rows(stakes), corp, on or "2099-12-31")
    out = {"지배주주": who, "판정": why}
    if on:
        blood, inlaw = _R.kin_limits(on)
        out["친족 범위"] = f"{blood}촌 이내 혈족·{inlaw}촌 이내 인척(기준일 {on}, 국세기본법 시행령 제1조의2① — 2023.3.1. 시행 개정 전후)"
    else:
        out["주의"] = "on 생략 — 현행 친족 범위(4촌 혈족·3촌 인척)로 판정. 2023.2.28. 이전 종료 사업연도는 on을 넣어야 함(당시 6촌·4촌)"
    return out


def _tunnel_fy(fiscal_year_end, fiscal_year_start):
    """일감몰아주기 사업연도 인자 검증 → (on, fiscal_start, 주의 목록, 오류 dict|None)."""
    if fiscal_year_end is None:
        return "2099-12-31", None, ["fiscal_year_end 생략 — 2018.1.1. 이후 종료 사업연도 규정(중소 50%·10%, 중견 40%·10%의 각 1/2, 일반 5% 초과 × 보유비율)과 "
                                    "현행 친족 범위(4촌 혈족·3촌 인척)로 계산. 2017.12.31. 이전 종료분·2023.2.28. 이전 종료분은 사업연도 종료일을 넣어야 함"], None
    try:
        e = _chk.to_date("fiscal_year_end", fiscal_year_end)
        st = _chk.to_date("fiscal_year_start", fiscal_year_start) if fiscal_year_start else None
    except ValueError as ex:
        return None, None, [], {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(ex)]}
    if not (date(2016, 1, 1) <= e <= date(2026, 12, 31)):
        return None, None, [], {"error": "입력 확인 필요 — 계산하지 않음",
                                "문제": [f"fiscal_year_end={fiscal_year_end} — 2016.1.1.~2026.12.31. 종료 사업연도만 지원(그 밖은 시행본을 대조하지 않음)"]}
    if st is not None and st > e:
        return None, None, [], {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"fiscal_year_start={fiscal_year_start}가 fiscal_year_end={fiscal_year_end}보다 뒤"]}
    return e.isoformat(), (st.isoformat() if st else None), [], None


def _tunnel_sales_err(sales_total, sales_by_corp, excluded) -> dict | None:
    """매출액은 음수일 수 없고, 특수관계법인 매출 합계는 총 매출액을 넘을 수 없음(특수관계법인거래비율 = 특관매출 ÷ 총매출, 법 제45조의3①1호가목)."""
    sbc = sales_by_corp if isinstance(sales_by_corp, dict) else {}
    e = _neg_err(("sales_total", sales_total, "총 매출액"), (excluded[0], excluded[1], "과세제외매출액"),
                 *[(f"sales_by_corp[{k!r}]", v, "특수관계법인 매출액") for k, v in sbc.items()])
    if e:
        return e
    tot = sum(v for v in sbc.values() if isinstance(v, (int, float)) and not isinstance(v, bool))
    if isinstance(sales_total, (int, float)) and tot > sales_total:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"sales_by_corp 합계 {tot:,.0f}원이 sales_total {sales_total:,.0f}원보다 큼 — 특수관계법인 매출은 총 매출액의 일부입니다. 두 금액을 확인하세요"]}
    return None


def _tunnel_dividends(dividends) -> dict:
    """dividends={관계명: [배당소득(원), 분모]} 검증 — 숫자 하나만 넣으면('직접': 5) 파이썬 원문 오류 대신 고칠 방법을 말한다."""
    out = {}
    for k, v in (dividends or {}).items():
        ok = isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)
        if not ok:
            raise ValueError(f"dividends[{k!r}]={v!r} — [배당소득(원), 분모] 두 숫자로 넣으세요(예: {{\"직접\": [10000000, 300000000]}}). "
                             "분모는 시행령 제34조의3제15항 산식(배당가능이익 × 보유비율 등)")
        out[k] = tuple(v)
    return out


def _tunnel_basis(on):
    """일감몰아주기 근거 조문 — 시행령 조 번호가 2020.2.11. 개정으로 제34조의2 → 제34조의3."""
    if on < "2018-01-01":
        return "상속세 및 증여세법 제45조의3①(2017.12.19. 개정 전 계산식, 법률 제15224호 부칙 제10조), 시행령 제34조의2⑤·⑦(당시)"
    return "상속세 및 증여세법 제45조의3①, 시행령 " + ("제34조의2" if on < "2020-02-11" else "제34조의3")



@mcp.tool(annotations=CALC, description="""Gift tax: deemed gift profit from intra-group business transfer, simplified formula (일감몰아주기 증여의제이익).
일감몰아주기 증여의제이익(상증법 제45조의3, 제10항 과세제외매출액 직접 입력, 제14항·제15항 미반영). 언제: 일감몰아주기 검토에서 증여의제이익을 간단히 계산할 때(국세청 신고안내 전체 산식은 tunnelling_gift_nts 사용).
입력: 수혜자(이름) → beneficiary, 기업 규모(중소|중견|일반) → size, 총 매출액 → sales_total, sales_by_corp={거래처 법인: 매출액} → sales_by_corp, 세후영업이익 → after_tax_op_profit, people={이름: {구분: "개인"|"법인"}} → people, family=[[a, b, "부모자녀"|"배우자"]] → family, stakes=[[보유자, 법인, 지분율(0~1)]] → stakes, 제10항·제14항 과세제외매출액 → excluded_sales.
사업연도: 수혜법인 사업연도 종료일 → fiscal_year_end(개시일 → fiscal_year_start). 2017.12.31. 이전 종료분은 종전 계산식(일반: 정상거래비율의 1/2인 15% 초과 거래비율 × 3% 초과 보유비율, 중소·중견: 정상거래비율 초과 × 10% 초과), 중견 정상거래비율은 2017년 개시 사업연도부터 40%(그 전 50%). 2018.1.1. 이후 종료분은 현행식. 친족 범위는 2023.2.28.까지 6촌 혈족·4촌 인척. 2016~2026 종료 사업연도만 지원.
결과: 증여의제이익, 근거(상증법 제45조의3, 시행령 제34조의3 — 2020.2.10.까지는 제34조의2). 일감몰아주기 증여의제이익(상증법 제45조의3).""")
@_guard
def tunnelling_gift(beneficiary: Annotated[str, Field(description='수혜자(이름)')],
                    size: Annotated[str, Field(description="기업 규모('중소'|'중견'|'일반')")],
                    sales_total: Annotated[float, Field(description="총 매출액(원)")],
                    sales_by_corp: Annotated[dict, Field(description='거래처 법인별 매출액 {법인: 매출액(원)}. 예: {"A": 300000000}')],
                    after_tax_op_profit: Annotated[float, Field(description="세후영업이익(원)")],
                    people: Annotated[dict, Field(description='사람·법인 목록 {이름: {"구분": "개인"|"법인"}}')],
                    family: Annotated[list, Field(description='친족 관계 [[a, b, "부모자녀"|"배우자"]]')],
                    stakes: Annotated[list, Field(description='직접보유비율 [[보유자, 법인, 지분율(0~1)]]')],
                    excluded_sales: Annotated[float, Field(description="제10항·제14항 과세제외매출액(원)")] = 0,
                    fiscal_year_end: Annotated[str | None, Field(description="수혜법인 사업연도 종료일(YYYY-MM-DD, 증여시기). 비율·계산식이 사업연도마다 다름 — 2017.12.31. 이전 종료분은 종전 계산식. 생략하면 2018.1.1. 이후 종료 사업연도 규정으로 계산하고 주의에 표시")] = None,
                    fiscal_year_start: Annotated[str | None, Field(description="사업연도 개시일(YYYY-MM-DD, 선택). 중견기업 정상거래비율 40%는 2017년 개시 사업연도부터 — 생략하면 종료일 1년 전 다음 날")] = None) -> dict:
    on, fs, notes, err = _tunnel_fy(fiscal_year_end, fiscal_year_start)
    if err:
        return err
    _e = _tunnel_sales_err(sales_total, sales_by_corp, ("excluded_sales", excluded_sales))
    if _e:
        return _e
    r = _R.tunnelling(people, [tuple(x) for x in family], _R.stake_rows(stakes), beneficiary,
                      sales_total, sales_by_corp, after_tax_op_profit, size, excluded_sales, on=on, fiscal_start=fs)
    r["근거"] = _tunnel_basis(on)
    if fiscal_year_end:
        r["사업연도_종료일"] = on
    if notes:
        r["주의"] = notes
    return r


@mcp.tool(annotations=CALC, description="""Gift tax: deemed gift profit from intra-group business transfer, NTS 2026 filing guide formula (일감몰아주기 증여의제이익).
일감몰아주기 증여의제이익 — 국세청 2026 신고안내 산식(세후영업이익 제12항, 출자관계별 추가 과세제외 제14항제1호·제3호, 한계보유 제13항, 배당공제 제15항). 언제: 국세청 신고안내 공식에 따라 일감몰아주기 증여의제이익을 정확히 계산할 때.
입력: 기업 규모(중소|중견|일반) → size, 수혜법인(이름, 고정) → '수혜법인', 세후영업이익 제12항(원) → op_income, 과세표준(원) → taxable_income, 법인세 산출세액(원) → tax, 총 매출액(원) → sales_total, sales_by_corp={거래처 법인: 매출액(원)} → sales_by_corp, relations={관계명: 보유비율(소수)}(예: {'직접':0.2,'A경유':0.18}) → relations, 기본 과세제외매출액(제10항, 원) → base_excluded, holdings_in_related={특관법인: 지배주주등 보유비율(소수)} → holdings_in_related, indirect_corp_of={관계명: 그 경로 간접출자법인} → indirect_corp_of, excluded_by_corp={특관법인: 제10항 과세제외액(원)} → excluded_by_corp, dividends={관계명: [배당소득(원), 분모]}(제15항) → dividends, 토지등 양도소득 법인세(차감, 원) → land_tax, 공제·감면세액(차감, 원) → credits, 미환류소득 법인세(원, tax에 포함이 맞음) → unreturned_tax.
사업연도: 수혜법인 사업연도 종료일 → fiscal_year_end(개시일 → fiscal_year_start). 2017.12.31. 이전 종료분은 종전 비율·계산식(일반 15% 초과 × 3% 초과, 중소·중견 정상거래비율 초과 × 10% 초과, 중견 정상거래비율 2016년 개시분까지 50%), 2018.1.1. 이후 종료분은 현행식. 제12항·제14항·제15항 산식은 2026 신고안내 기준 그대로라 과거 사업연도는 당시 서식과 대조 필요. 2016~2026 종료 사업연도만 지원.
결과: 증여의제이익·단계별 계산·적용 비율, 근거(상증법 제45조의3, 시행령 제34조의3 — 2020.2.10.까지는 제34조의2, 국세청 2026 신고안내). 일감몰아주기 증여의제이익 — 국세청 2026 신고안내 산식.""")
@_guard
def tunnelling_gift_nts(size: Annotated[str, Field(description="기업 규모('중소'|'중견'|'일반')")],
                        op_income: Annotated[float, Field(description="세후영업이익 제12항(원)")],
                        taxable_income: Annotated[float, Field(description="과세표준(원)")],
                        tax: Annotated[float, Field(description="법인세법 제55조 산출세액(원)")],
                        sales_total: Annotated[float, Field(description="총 매출액(원)")],
                        sales_by_corp: Annotated[dict, Field(description='거래처 법인별 매출액 {법인: 매출액(원)}. 예: {"A": 300000000}')],
                        relations: Annotated[dict, Field(description="관계명별 보유비율(소수). 예: {'직접': 0.2, 'A경유': 0.18}")],
                        base_excluded: Annotated[float, Field(description="기본 제10항 과세제외매출액(원)")] = 0,
                        holdings_in_related: Annotated[dict | None, Field(description='특관법인별 지배주주등 보유비율(소수). 예: {"A": 0.3}')] = None,
                        indirect_corp_of: Annotated[dict | None, Field(description='관계명별 간접출자법인. 예: {"A경유": "B법인"}')] = None,
                        excluded_by_corp: Annotated[dict | None, Field(description='특관법인별 제10항 과세제외액(원). 예: {"A": 10000000}')] = None,
                        dividends: Annotated[dict | None, Field(description='관계명별 [배당소득(원), 분모]. 예: {"직접": [10000000, 300000000]}')] = None,
                        land_tax: Annotated[float, Field(description="토지등 양도소득 법인세(차감, 원)")] = 0,
                        credits: Annotated[float, Field(description="공제·감면세액(차감, 원)")] = 0,
                        unreturned_tax: Annotated[float, Field(description="미환류소득 법인세(원, tax에 포함이 맞음)")] = 0,
                        fiscal_year_end: Annotated[str | None, Field(description="수혜법인 사업연도 종료일(YYYY-MM-DD, 증여시기). 비율·계산식이 사업연도마다 다름 — 2017.12.31. 이전 종료분은 종전 계산식. 생략하면 2018.1.1. 이후 종료 사업연도 규정으로 계산하고 주의에 표시")] = None,
                        fiscal_year_start: Annotated[str | None, Field(description="사업연도 개시일(YYYY-MM-DD, 선택). 중견기업 정상거래비율 40%는 2017년 개시 사업연도부터 — 생략하면 종료일 1년 전 다음 날")] = None) -> dict:
    on, fs, notes, err = _tunnel_fy(fiscal_year_end, fiscal_year_start)
    if err:
        return err
    _e = _tunnel_sales_err(sales_total, sales_by_corp, ("base_excluded", base_excluded))
    if _e:
        return _e
    r = _R.tunnelling_nts("수혜법인", size, op_income, taxable_income, tax, sales_total, sales_by_corp, relations,
                          base_excluded=base_excluded, holdings_in_related=holdings_in_related, indirect_corp_of=indirect_corp_of,
                          dividends=_tunnel_dividends(dividends),
                          excluded_by_corp=excluded_by_corp,
                          land_tax=land_tax, credits=credits, unreturned_tax=unreturned_tax, on=on, fiscal_start=fs)
    r["근거"] = _tunnel_basis(on)
    if fiscal_year_end:
        r["사업연도_종료일"] = on
    if notes:
        r["주의"] = notes
    return r


@mcp.tool(annotations=CALC_OPEN, description="""Relationship table extraction from shareholder, family and officer PDF documents (관계표 추출).
주주명부·가족관계·임원명단 PDF에서 관계표(people/family/stakes/officers)를 추출한다. 언제: 세무조사·의료법인 친족확인 등에서 PDF 문서에 있는 관계표를 도구 입력으로 정리할 때.
입력: PDF 파일 경로 → pdf_path.
결과: people·family·stakes·officers 추출 결과(초안) + AI 생성 표시(필요 시). related_judge에 넣기 전에 사람이 확인한다. UPSTAGE_API_KEY 없이도 pypdf 로컬 추출 후 정리 가능(기본), 키 설정 시 Document Parse + Solar Pro 4로 더 정교한 표 추출. 주주명부·가족관계·임원명단 PDF에서 관계표를 뽑는다.""")
@_pdf_guard
def extract_relations(pdf_path: Annotated[str, Field(description="PDF 파일 경로")]) -> dict:
    from .audit.agents import related_intake
    return _add_ai_mark(related_intake.from_pdf(pdf_path))


@mcp.tool(annotations=CALC_OPEN, description="""Gift tax intra-group business transfer PDF review: extract tables and compute deemed gift (일감몰아주기 PDF 검토).
일감몰아주기 검토 자료 PDF → 표 추출 → 코드가 지배주주·출자관계·증여의제이익 계산. 언제: PDF로 된 일감몰아주기 검토 자료에서 관계표를 추출해 tunnelling_gift_nts 입력으로 정리할 때.
입력: PDF 파일 경로 → pdf_path.
결과: 지배주주·출자관계·증여의제이익 계산 결과(초안) + AI 생성 표시(필요 시). 자료의 사업연도를 읽어 그 사업연도 규정으로 계산(2017.12.31. 이전 종료분은 종전 계산식), 못 읽으면 2018.1.1. 이후 규정으로 계산하고 '확인 필요'에 표시. UPSTAGE_API_KEY 없이도 pypdf 로컬 추출 후 정리 가능(기본), 키 설정 시 Document Parse + Solar Pro 4로 더 정교한 표 추출. 결과는 사람 확인. 일감몰아주기 검토 자료 PDF에서 표를 뽑는다.""")
@_pdf_guard
def tunnelling_from_pdf(pdf_path: Annotated[str, Field(description="PDF 파일 경로")]) -> dict:
    from .audit.agents import tunnel_intake
    return _add_ai_mark(tunnel_intake.from_pdf(pdf_path))


@mcp.tool(annotations=CALC, description="""Tax return precheck: list of suspected errors before a tax audit (신고서 사전검토).
신고서 사전검토(조사 착수 전 오류 의심 목록). 언제: 세무조사 착수 전에 신고서 값으로 오류 의심 항목을 미리 점검할 때. 입력: data={입력키: 값}, tax=법인|부가|소득(생략 시 전체) — 입력키는 precheck_schema로 먼저 확인.
연도: 소득은 "귀속연도"(2016~2026), 부가는 "신고.과세기간"('YYYY-1'|'YYYY-2', 2016-1~2026-2)을 넣어야 그 연도 시행 규정(세율·공제·비과세 한도·감면 요건·공제율·이자율)으로 판정 — 없거나 범위 밖이면 연도에 따라 달라지는 규칙은 자료 부족.
결과: 오류 의심·이상 없음·자료 부족·사실 확인 필요.""")
@_guard
def return_precheck(data: Annotated[dict, Field(description='신고서 입력키·값 사전(dictionary). 입력키는 precheck_schema로 확인')], tax: Annotated[str | None, Field(description="세목('법인'|'부가'|'소득'), 생략 시 전체")] = None) -> dict:
    return _precheck_run(data, tax)


@mcp.tool(annotations=CALC, description="""Tax return precheck input schema: keys, units and required fields (사전검토 입력스키마).
신고서 사전검토 입력스키마. 언제: return_precheck·영어로 된 신고서 PDF 도구 입력 전에 어떤 키를 넣어야 하는지 확인할 때. 입력: tax=법인|부가|소득. 결과: 각 입력키의 의미·단위·필수 여부를 목록으로 반환한다.""")
@_guard
def precheck_schema(tax: Annotated[Literal["법인", "부가", "소득"], Field(description="사전검토 세목('법인'|'부가'|'소득')")] ) -> dict:
    from .audit.agents.precheck import REGISTRY
    from .audit.agents.precheck import corp as _c, vat as _v, income as _i

    schema_map = {"법인": _c.SCHEMA, "부가": _v.SCHEMA, "소득": _i.SCHEMA}
    schema = schema_map[tax]

    # 해당 세목 규칙의 needs에 등장하는 키 → '요건별 필수'로 표시
    needed = set()
    prefix = {"법인": "법인", "부가": "부가", "소득": "소득"}[tax]
    for r in REGISTRY:
        if not r.세목.startswith(prefix): continue   # 소득 규칙의 세목 이름은 '소득·원천'
        for k in r.needs:
            needed.add(k)

    rows = []
    for k, desc in schema.items():
        unit = _infer_unit(desc)
        required = "요건별 필수" if k in needed else "선택"
        rows.append({"키": k, "의미": desc, "단위": unit, "필수": required})
    return {"세목": tax, "입력스키마": rows, "총_입력키": len(rows)}


def _infer_unit(desc: str) -> str:
    """SCHEMA 설명에서 단서를 읽어 단위를 추론한다."""
    if "bool" in desc or "여부" in desc: return "bool"
    if "YYYY-MM-DD" in desc or "제출일" in desc or "개시일" in desc or "종료일" in desc or "일" in desc: return "YYYY-MM-DD/string"
    if "리스트" in desc or "[" in desc: return "list[dict]/list"
    if "원" in desc: return "원 (int)"
    if "소수" in desc or "비율" in desc: return "소수 (float)"
    if "string" in desc or "구분" in desc or "코드" in desc: return "문자열"
    if "명" in desc or "수" in desc: return "int (명/수)"
    return "문맥 참조"


@mcp.tool(annotations=CALC_OPEN, description="""Corporate tax return PDF precheck: extract forms and list suspected errors (법인세 신고서 PDF 사전검토).
법인세 신고서 PDF(별지 1·3·50호) → 표 추출 → 사전검토(오류 의심 목록). 언제: 법인세 신고서 PDF에서 값을 추출해 return_precheck 입력으로 정리할 때.
입력: PDF 파일 경로 → pdf_path.
결과: 오류 의심·이상 없음·자료 부족·사실 확인 필요 목록 + 서식 간 대사·세액 체인 재계산 + AI 생성 표시(필요 시). UPSTAGE_API_KEY 없이도 pypdf 로컬 추출 후 return_precheck 입력으로 정리 가능(기본), 키 설정 시 Document Parse + Solar Pro 4로 더 정교한 표 추출. 법인세 신고서 PDF에서 표를 추출해 사전검토한다.""")
@_pdf_guard
def return_precheck_pdf(pdf_path: Annotated[str, Field(description="PDF 파일 경로")]) -> dict:
    from .audit.agents import return_intake
    return _add_ai_mark(return_intake.precheck_pdf(pdf_path))


# ───────── 끝에서 끝까지 계산기 시범 3종 ─────────

def _loss_rate_floor(rate: float, digits: int = 3) -> float:
    """대손실적률 소수 자릿수 절사(넷째 자리 이하 버림). 분수로 절사 — 0.0003×10⁴ = 2.999…처럼 부동소수 곱이 한 단위 모자라는 오차 방지."""
    from .engine.exact import exact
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
    "대손금 목록 [{kind, amount, arose_in:'전기'|'당기'(대손 사유가 생긴 사업연도), instrument?:'외상매출금'|'받을어음'|'미수금'|'기타', "
    "months_since_default?(부도6개월: 부도발생일부터 사업연도 종료일까지 개월), mortgage?, "
    "date?(화해·확정판결: 재판상 화해 등이 확정된 날 YYYY-MM-DD — 영 제19조의2제1항제10호는 2019.2.12. 이후 확정분부터라 2019 사업연도는 필수, 2018 개시 사업연도도 확정일이 2019.2.12. 이후면 10호 적용), "
    "months_since_due?(회수기일2년경과: 회수기일부터 사업연도 종료일까지 개월), related_party?(회수기일2년경과: 특수관계인 거래분이면 true), "
    "date?, account?, detail?, booked?:'상계'|'손비'|'전기부인', memo_excluded?:bool}]. "
    "kind 허용값: 소멸시효완성(영 제19조의2제1항제1호~제4호, 신고조정) · 화해·확정판결(제1항제10호) · 부도6개월(제1항제9호, instrument·months_since_default 필수) · "
    "회수불능(제1항제8호, 별칭 파산·강제집행·형의집행·사업폐지·사망·실종 — 입력한 이름 그대로 표시) · "
    "회수기일2년경과(제1항제9호의2, 중소기업의 외상매출금·미수금, 특수관계인 거래분 제외, months_since_due·related_party 필수). "
    "booked: '상계'(대손충당금과 상계)·'손비'(당기 비용)·'전기부인'(전기 이전에 장부에서 대손 처리했으나 세무상 부인되어 유보로 남은 채권, 당기 장부 처리 없음 → "
    "당기에 요건을 갖추면 손금산입·△유보, 세법상 전기말 채권에 더함). booked를 모두 생략하면 장부 상계액(offset)을 순서대로 나눠 붙이고, "
    "일부만 생략하면 생략한 항목은 손비로 봄. "
    "법 제19조의2제2항 채권이면 excluded_reason:'채무보증구상채권'(제2항제1호)|'특수관계인업무무관가지급금'(제2항제2호, 법 제28조제1항제4호나목) → "
    "대손금·대손충당금 설정대상에서 빼고 손금불산입. 소득처분은 대손사유가 확정됐으면 채무자(귀속자) recipient:'법인'|'사업자'|'임원'|'직원'|'주주'|'기타'에 따라 "
    "기타사외유출·상여·배당·기타소득(영 제106조제1항제1호 — 국내 소득이 되지 않는 외국법인은 '기타', 생략하면 '법인'으로 봄), 대손 요건 전이면 유보. "
    "가지급금은 lent_on(대여일 YYYY-MM-DD)·related_at_lending(대여 당시 특수관계, 기본 true)·related_at_event(대손사유 발생 당시 특수관계, 기본 true): "
    "2021.1.1. 이후 대여분은 대여시점 기준(제2항제2호 후단, 법률 제17652호 부칙 제5조), 그 전 대여분은 대손사유 발생 당시 기준(대법원 2012두6247). "
    "채무보증 구상채권이 영 제19조의2제6항 각 호의 채무보증이면 guarantee_item: 1~8(호 번호 — 1 공정거래법 제24조, 2 금융회사 등, 3 신용보증사업 법인, 4 상생협력법 수탁기업, "
    "5 건설업·전기 통신업 건설사업(guarantor_business:'건설업'|'전기통신업', 생략하면 건설업), 6 해외자원개발, 7 해외건설, 8 핵심자원) → 대손일(date, 생략하면 사업연도 말) 현재 "
    "그 호가 시행 중이면 제외하지 않고 일반 대손 요건으로 판단(5호 2017.2.3.·전기 통신업 2018.2.13., 6·7호 2023.2.28., 8호 2026.2.27. 시행). "
    "booked:'전기부인'인 법 제19조의2제2항 채권은 당기에 대손사유가 확정되면 유보 정리 — 손금산입(△유보) + 같은 금액 손금불산입(귀속자 처분)")


@mcp.tool(annotations=CALC)
@_guard
def bad_debt_adjustment(year: YEAR, sme: Annotated[bool, Field(description="중소기업 여부")],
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
    대손금·대손충당금 세무조정(법인세법 제19조의2·제34조, 시행령 제19조의2·제61조).
    언제: 법인세 세무조정에서 대손금 인정 여부와 대손충당금 한도·한도초과를 함께 계산할 때.
    입력: 사업연도(2016~2026) → year, 중소기업 여부 → sme, 전기 대손충당금 한도초과액(원) → prior_excess,
    장부상 대손충당금 {opening, offset, provision, closing, reversal?}(원) → book,
    장부상 설정대상 채권 전기말·당기말(원) → receivables_prev_end_book·receivables_end_book,
    대손금 목록 [{kind, amount, arose_in, instrument?, months_since_default?, mortgage?, months_since_due?, related_party?, date?, account?, detail?, booked?, memo_excluded?,
      excluded_reason?, recipient?, lent_on?, related_at_lending?, related_at_event?}] → writeoffs,
      kind: 소멸시효완성·화해·확정판결·부도6개월·회수불능(파산·강제집행·형의집행·사업폐지·사망·실종)·회수기일2년경과,
      booked: '상계'|'손비'|'전기부인'(전기 장부 대손·세무 부인 유보 채권 — 당기 요건 충족 시 손금산입 △유보),
      excluded_reason: '채무보증구상채권'|'특수관계인업무무관가지급금'(법 제19조의2제2항) — 대손금·설정대상 채권에서 빼고 손금불산입, 소득처분은 recipient(귀속자, 영 제106조제1항제1호),
      guarantee_item: 1~8(영 제19조의2제6항 호 — 손금 인정 채무보증이면 구상채권을 제외하지 않음, 호별 시행일 대조)·guarantor_business('건설업'|'전기통신업', 5호),
      booked='전기부인' + excluded_reason: 당기 대손사유 확정 시 전기 유보 정리(손금산입 △유보 + 손금불산입 귀속자 처분),
    대손실적률 소수 자릿수(기본 3) → loss_rate_digits, 사업연도 개시일·종료일 → fy_start·fy_end(선택, 역년이 아닐 때),
    장부 채권 중 법 제19조의2제2항 채권 잔액(전기말·당기말, 원) → excluded_receivables_prev_end_book·excluded_receivables_end_book.
    결과: 판단(항목별·근거)·계산(세법상 당기 대손금·전기말·당기말 채권·실적률)·결과(한도·한도초과)·세무조정({구분, 조정, 금액, 소득처분})·서식_표·계산식_입력.
    지원 안 함: 영 제19조의2제6항 각 호의 사실 요건(업종·직접 관련성·특수관계 등) 판단 — guarantee_item 입력을 그대로 믿음. 대손금·대손충당금 세무조정."""

    원래_종류 = [(w or {}).get("kind") if isinstance(w, dict) else None for w in (writeoffs or [])]   # 별칭(파산 등)을 표시용으로 보관
    화해_주의: list[str] = []
    from .engine import date_basis as _DB
    _bd_fs, _bd_fe0, _bd_fy_given = _DB.fiscal_year(year, fy_start, fy_end)
    _bd_fy = (_bd_fs, _bd_fe0)
    _extra = []
    for i, w in enumerate(writeoffs or []):
        # 0.59.1: 대손 사유일(date)이 사업연도 뒤면 그 사업연도의 대손이 아닐 수 있음 — 계산은 하되 알림
        if isinstance(w, dict) and isinstance(w.get("date"), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", w["date"][:10]) and w["date"][:10] > _bd_fe0.isoformat():
            화해_주의.append(f"항목 {i+1}: date {w['date'][:10]}이 사업연도({_bd_fs.isoformat()}~{_bd_fe0.isoformat()}) 뒤 — 입력대로 이 사업연도에 넣어 계산했음. "
                          "이 사업연도의 대손인지, 날짜·year를 잘못 넣지 않았는지 확인")
        if isinstance(w, dict) and isinstance(w.get("amount"), (int, float)) and w["amount"] < 0:
            _extra.append(f"항목 {i+1}: amount {w['amount']:,}원 — 음수는 받지 않음(대손금은 0 이상)")
        if isinstance(w, dict) and w.get("booked") not in (None, "상계", "손비", "전기부인"):
            _extra.append(f"항목 {i+1}: booked='{w.get('booked')}' — '상계'|'손비'|'전기부인' 중 하나")
        if isinstance(w, dict) and w.get("arose_in") not in (None, "전기", "당기"):
            _extra.append(f"항목 {i+1}: arose_in='{w.get('arose_in')}' — '전기'|'당기' 중 하나")
        if isinstance(w, dict) and w.get("excluded_reason") not in (None, *_BD_EXCL_REASON):
            _extra.append(f"항목 {i+1}: excluded_reason='{w.get('excluded_reason')}' — {'|'.join(_BD_EXCL_REASON)} 중 하나(법 제19조의2②)")
        if isinstance(w, dict) and w.get("recipient") not in (None, *_BD_RECIPIENT):
            _extra.append(f"항목 {i+1}: recipient='{w.get('recipient')}' — {'|'.join(_BD_RECIPIENT)} 중 하나(영 제106조①1호 귀속자)")
        if isinstance(w, dict) and w.get("lent_on") is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(w["lent_on"])):
            _extra.append(f"항목 {i+1}: lent_on='{w.get('lent_on')}' — 대여일 YYYY-MM-DD")
        if isinstance(w, dict) and w.get("guarantee_item") is not None:
            gi = w.get("guarantee_item")
            if isinstance(gi, bool) or not isinstance(gi, int) or gi not in _BD_GUARANTEE:
                _extra.append(f"항목 {i+1}: guarantee_item={gi!r} — 영 제19조의2⑥ 호 번호 1~8")
            if w.get("excluded_reason") != "채무보증구상채권":
                _extra.append(f"항목 {i+1}: guarantee_item은 excluded_reason='채무보증구상채권'(법 제19조의2②1호)과 함께")
        if isinstance(w, dict) and w.get("guarantor_business") is not None and \
                (w.get("guarantor_business") not in ("건설업", "전기통신업") or w.get("guarantee_item") != 5):
            _extra.append(f"항목 {i+1}: guarantor_business='{w.get('guarantor_business')}' — guarantee_item=5(영 제19조의2⑥5호)일 때 '건설업'|'전기통신업'")
        if isinstance(w, dict) and w.get("excluded_reason") == "특수관계인업무무관가지급금" and w.get("lent_on") is None \
                and w.get("related_at_lending", True) != w.get("related_at_event", True):
            _extra.append(f"항목 {i+1}: 대여 당시와 대손사유 발생 당시 특수관계가 다르면 lent_on(대여일) 필요 — 2021.1.1. 이후 대여분은 대여시점, 그 전은 대손사유 발생 당시 기준")
    for nm, v, bk in (("excluded_receivables_prev_end_book", excluded_receivables_prev_end_book, receivables_prev_end_book),
                      ("excluded_receivables_end_book", excluded_receivables_end_book, receivables_end_book)):
        if v > bk:
            _extra.append(f"{nm} {v:,}원 > 장부 채권 {bk:,}원 — 장부 설정대상 채권 중 법 제19조의2② 채권 잔액만")
    _v = _validate_items(writeoffs, "kind", _specs_from_vocab("bad_debt_adjustment", "kind"), extra=_extra)
    if _v: return _v

    # ── 항목별 대손금 인정 판단(한 번만 판단하고 판단표·서식 행이 같은 값을 씀) ──
    judgments = []
    tax_bad_debt_recognized = 0   # 세법상 당기 대손금(인정분)
    prior_year_reduced = 0        # 전기 사유(신고조정 대손)인데 당기 장부 처리 → 세법상 전기말 채권에서 뺌
    prior_yubo_added = 0          # 전기부인 채권(전기말 유보) → 세법상 전기말 채권에 더함
    end_yubo_added = 0            # 당기말에도 남는 부인 채권(당기 부인 + 전기부인 중 미인정분)
    memo_total = 0                # 당기 장부 처리분 비망가액 합계(손금불산입·유보)
    settlements_denied = []       # 당기 손금불산입(유보) — 부인 대손 금액
    settlements_prior = []        # 전기 사유분 손금불산입(유보)
    settlements_revived = []      # 전기부인 채권 당기 손금산입(△유보)
    settlements_excluded = []     # 법 제19조의2② 채권 대손 손금불산입(귀속자 처분 또는 유보)
    per_item = []

    def _memo_split(amount, memo_excluded):
        return (amount, 0) if memo_excluded else (max(0, amount - 1000), min(amount, 1000))

    for idx, w in enumerate(writeoffs):
        kind = w["kind"]; amount = int(w["amount"]); arose_in = w["arose_in"]
        표시 = 원래_종류[idx] or kind
        instrument = w.get("instrument"); months = w.get("months_since_default"); mortgage = w.get("mortgage", False)
        booked = w.get("booked")
        memo_excluded = w.get("memo_excluded", False)
        recognized, memo, 결론, 근거, 이유, 구분 = 0, 0, "", "", "", ""

        if kind == "화해·확정판결":
            # 영 제19조의2①10호(재판상 화해 등으로 회수불능 확정)는 2019.2.12. 신설 — 그날 이후 확정되는 분부터(대통령령 제29529호 부칙 제7조). 2013.2.15.~2019.2.11.은 10호 삭제 상태.
            확정일 = w.get("date")           # 화해·확정판결 항목의 date = 재판상 화해 등이 확정된 날
            if 확정일 is None and year == 2019:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": ["화해·확정판결 대손(영 제19조의2①10호)은 2019.2.12. 이후 확정분부터 — 2019 사업연도는 writeoffs 항목에 date(확정일 YYYY-MM-DD) 필요"]}
            # 대통령령 제29529호 부칙 제7조는 '확정되는 분'(확정일) 기준 — 사업연도 개시일과 관계없음. 2018 개시 사업연도도 그 사업연도 안에서 2019.2.12. 이후 확정되면 10호.
            #   사업연도는 fy_start·fy_end(없으면 역년). 확정일이 사업연도 밖이면 이 사업연도의 10호 대손이 아님(종전처럼 시행 전으로 처리하고 주의).
            _bd_fe = _bd_fy[1]
            if 확정일 is not None:
                _d = _chk.to_date("writeoffs.date", 확정일)
                if _d > _bd_fe and _d >= date(2019, 2, 12) and year <= 2018:
                    화해_주의.append(f"화해·확정판결 확정일 {확정일}이 사업연도({_bd_fy[0].isoformat()}~{_bd_fe.isoformat()}) 뒤 — 이 사업연도 10호 대손으로 보지 않았음. "
                                  "사업연도가 역년과 다르면 fy_start·fy_end를 넣는다(대통령령 제29529호 부칙 제7조: 2019.2.12. 이후 확정되는 분부터)")
                    시행전 = True
                else:
                    시행전 = 확정일 < "2019-02-12"
            else:
                if year == 2018 and not _bd_fy_given:
                    화해_주의.append("화해·확정판결 대손 — 확정일(date)이 없어 2018 개시 사업연도를 10호 시행(2019.2.12.) 전으로 봤음. 사업연도가 2019년까지 걸쳐 "
                                  "2019.2.12. 이후 확정됐으면 fy_start·fy_end와 date를 넣는다(대통령령 제29529호 부칙 제7조: 확정되는 분부터)")
                elif year == 2018 and _bd_fy[1] >= date(2019, 2, 12):
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"화해·확정판결 대손 — 사업연도 {_bd_fy[0].isoformat()}~{_bd_fy[1].isoformat()}가 10호 시행일(2019.2.12.)을 걸침. writeoffs 항목에 date(확정일) 필요"]}
                시행전 = year <= 2018
            if 시행전:
                결론, 근거 = "손금불산입(유보) — 10호 시행 전", "법인세법 시행령 제19조의2①10호(2019.2.12. 신설), 대통령령 제29529호 부칙 제7조"
                이유 = ("재판상 화해 등으로 회수불능이 확정된 채권을 대손으로 보는 10호는 2019.2.12. 이후 확정분부터 — "
                      "그 전 확정분은 다른 호(소멸시효 완성, 강제집행·파산 등 회수불능) 요건을 갖춘 때 손금")
                구분 = "10호 시행 전"
            else:
                # ③1호 열거 밖 → 결산조정: 손비로 계상한 사업연도 손금
                recognized = amount
                결론, 근거 = "인정(대손금, 결산조정)", "법인세법 시행령 제19조의2①10호·③2호"
                이유 = "확정판결과 같은 효력으로 회수불능 확정 — 손비로 계상한 사업연도에 손금"
        elif kind == "소멸시효완성" and arose_in == "전기":
            # 신고조정 대손(③1호): 시효가 완성된 사업연도의 손금 — 당기 손금이 아님
            if booked == "전기부인":
                결론 = "당기 조정 없음 — 전기 사업연도 손금(경정청구 대상)"
                이유 = "전기에 시효가 완성되어 전기 손금이었어야 함 — 전기 부인(유보)분은 전기 사업연도 경정청구로 바로잡고 당기에는 조정하지 않음"
            else:
                prior_year_reduced += amount
                결론 = "손금불산입(유보) — 전기 사업연도 손금(경정청구 대상)"
                이유 = "전기에 시효가 완성되어 전기 손금 귀속분 — 당기 장부 대손은 손금불산입(유보)하고 전기 사업연도는 경정청구, 세법상 전기말 채권에서 뺌"
                구분 = "전기 사유분"
            근거 = "법인세법 제19조의2①·시행령 제19조의2①1호~4호·③1호(소멸시효완성 신고조정 대손)"
        elif kind == "소멸시효완성":
            recognized = amount
            결론, 근거 = "인정(대손금, 신고조정)", "법인세법 제19조의2·시행령 제19조의2①1호~4호·③1호"
            이유 = "시효가 완성된 사업연도 손금 — 당기 대손금 인정"
        elif kind == "회수불능":
            recognized = amount
            결론, 근거 = "인정(대손금, 결산조정)", "법인세법 시행령 제19조의2①8호·③2호"
            이유 = "채무자 파산·강제집행·형의 집행·사업폐지·사망·실종 등으로 회수할 수 없는 채권 — 손비로 계상한 사업연도에 손금"
        elif kind == "회수기일2년경과":
            due = w.get("months_since_due"); rp = bool(w.get("related_party", False))
            근거 = "법인세법 시행령 제19조의2①9의2호·③2호"
            사유 = []
            if year < 2020: 사유.append("9의2호는 2020.1.1. 이후 개시 사업연도분부터(영 2020.2.11. 개정 부칙 제2조)")
            if not sme: 사유.append("중소기업 아님")
            if instrument not in (None, "외상매출금", "미수금"): 사유.append(f"채권 종류 '{instrument}' — 외상매출금·미수금만")
            if rp: 사유.append("특수관계인과의 거래로 발생한 외상매출금등(9의2호 단서)")
            if due is None or int(due) < 24: 사유.append(f"회수기일부터 {due}개월 — 2년(24개월) 미경과")
            if 사유:
                결론 = "부인(손금불산입·유보) — 9의2호 요건 미충족"
                이유 = " · ".join(사유)
                구분 = "부인 대손(회수기일 2년 미경과 등)"
            else:
                recognized = amount
                결론 = "인정(대손금, 결산조정)"
                이유 = f"중소기업 외상매출금등, 회수기일부터 {int(due)}개월 경과, 특수관계인 거래 아님 — 손비로 계상한 사업연도에 손금(비망가액 없음)"
        elif kind == "부도6개월":
            근거 = "법인세법 시행령 제19조의2①9호·②·③2호"
            if months is not None and int(months) < 6:
                결론, 이유, 구분 = "부인(손금불산입·유보) — 6개월 미경과", "부도발생일부터 6개월 이상 지나야 대손금 — 요건 미충족", "부인 대손(6개월 미경과)"
            elif mortgage:
                결론, 이유, 구분 = "불인정(저당권으로 인한 부인, 손금불산입·유보)", "채무자 재산에 저당권 설정 — 9호 단서로 제외", "부인 대손(저당권)"
            elif instrument == "받을어음" or sme:
                recognized, memo = _memo_split(amount, memo_excluded)
                대상 = "받을어음" if instrument == "받을어음" else f"{instrument or '기타'}(중소기업)"
                결론 = f"인정(대손금, 비망 1,000원 공제 → {recognized:,}원)" if not memo_excluded else f"인정(대손금, 비망가액 제외 전액 시인 → {recognized:,}원)"
                이유 = f"{대상} 부도6개월분 인정" + (", 비망 1,000원 공제(영 제19조의2② 후단)" if not memo_excluded else ", 비망가액 제외")
            else:
                결론, 이유 = "부인(손금불산입·유보)", f"중소기업 아닌 법인의 {instrument or '기타'} — 9호는 어음·수표와 중소기업 외상매출금만"
                구분 = f"부인 대손({instrument or '기타'})"
        else:   # _validate_items가 걸러서 오지 않음
            결론, 근거, 이유 = "검토 필요", "종류 미정", f"kind={kind} — 세무 판단 기준 확인 필요"

        excl = w.get("excluded_reason")
        guar_note = ""
        if excl == "채무보증구상채권" and w.get("guarantee_item") is not None:
            gi = w["guarantee_item"]; 요지, 시행, 부칙 = _BD_GUARANTEE[gi]
            업종 = w.get("guarantor_business") or "건설업"
            if gi == 5 and 업종 == "전기통신업":
                시행, 부칙 = _BD_GUARANTEE_TEL
            기준일 = w.get("date") or f"{year}-12-31"
            보증인 = f", 보증인 {업종}" if gi == 5 else ""
            if 시행 is None or 기준일 >= 시행:
                excl = None
                근거 += f", 법인세법 제19조의2②1호 괄호·시행령 제19조의2⑥{gi}호" + (f"·{부칙}" if 부칙 else "")
                이유 += (f" — 영 제19조의2⑥{gi}호 채무보증({요지}{보증인})으로 생긴 구상채권: "
                        "법 제19조의2②1호 괄호로 손금불산입 대상에서 빠짐 → 일반 대손 요건으로 판단")
            else:
                guar_note = f" — 영 제19조의2⑥{gi}호({요지}{보증인})는 {시행} 시행({부칙}), 대손일 {기준일}에는 적용 안 됨"
        if excl == "특수관계인업무무관가지급금":
            lent = w.get("lent_on")
            if lent and lent >= "2021-01-01":
                특수관계 = bool(w.get("related_at_lending", True))
                시점 = f"2021.1.1. 이후 대여분({lent}) — 특수관계는 대여시점 기준(법 제19조의2②2호 후단, 법률 제17652호 부칙 제5조)"
            else:
                특수관계 = bool(w.get("related_at_event", True))
                시점 = ((f"2020.12.31. 이전 대여분({lent})" if lent else "대여일 미입력") +
                        " — 특수관계는 대손사유 발생 당시 기준(대법원 2012두6247; 대여시점 기준인 ②2호 후단은 2021.1.1. 이후 대여분부터, 법률 제17652호 부칙 제5조)")
            if not 특수관계:
                이유 += f" — 특수관계 없음: 법 제19조의2②2호 적용 안 함, 일반 대손 요건으로 판단({시점})"
                excl = None
        if excl:
            조문 = "1호" if excl == "채무보증구상채권" else "2호"
            이름 = "채무보증 구상채권" if excl == "채무보증구상채권" else "특수관계인 업무무관 가지급금"
            사유확정 = (recognized + memo) > 0 or kind == "소멸시효완성"
            귀속 = w.get("recipient") or "법인"
            처분 = _BD_RECIPIENT[귀속] if 사유확정 else "유보"
            근거 = f"법인세법 제19조의2②{조문}·제34조②" + (", 시행령 제106조①1호" if 사유확정 else "")
            항목 = f"{표시} {amount:,}원({이름})"
            이유 = (시점 if excl == "특수관계인업무무관가지급금" else "채무보증(영 제19조의2⑥ 각 호 제외)으로 생긴 구상채권") + guar_note
            if booked == "전기부인" and 사유확정 and not (kind == "소멸시효완성" and arose_in == "전기"):
                결론 = f"전기 유보 정리 — 손금산입(△유보) {amount:,}원 + 손금불산입({처분}) {amount:,}원"
                이유 += (" — 전기에 대손 요건 전이라 유보로 남은 법 제19조의2② 채권이 당기에 대손사유 확정: 유보를 손금산입(△유보)으로 정리하고 "
                        f"같은 금액은 대손금 손금불산입, 채무자({귀속}{'' if w.get('recipient') else ' — recipient 생략, 법인으로 봄'})에게 귀속 → {처분}(영 제106조①1호). "
                        "대손금·대손충당금 설정대상 채권에는 넣지 않음(법 제34조②)")
                settlements_excluded.append({"구분": f"전기 유보 정리(법 제19조의2②{조문} {이름})", "조정": "손금산입", "금액": amount, "소득처분": "△유보"})
                settlements_excluded.append({"구분": f"대손금 손금불산입(법 제19조의2②{조문} {이름})", "조정": "손금불산입", "금액": amount, "소득처분": 처분})
            elif booked == "전기부인" and kind == "소멸시효완성" and arose_in == "전기":
                결론 = "당기 조정 없음 — 전기에 소멸시효 완성(그 사업연도에 유보 정리·귀속자 처분, 경정청구 대상)"
                이유 += " — 대손사유가 전기에 확정되어 당기 조정 대상 아님, 대손충당금 설정대상 채권에도 넣지 않음(법 제34조②)"
            elif booked == "전기부인":
                결론 = "당기 조정 없음 — 대손사유 확정 전(전기 유보 유지)"
                이유 += " — 대손금으로 손금산입하지 않으므로 △유보하지 않음, 대손충당금 설정대상 채권에도 넣지 않음(법 제34조②)"
            else:
                결론 = f"불인정(손금불산입·{처분}) — 법 제19조의2②{조문}"
                이유 += (" — 대손금 손금불산입, 대손충당금 설정대상 채권에서 제외(법 제34조②). "
                        + (f"대손사유가 확정되어 채무자({귀속}{'' if w.get('recipient') else ' — recipient 생략, 법인으로 봄'})에게 귀속 → {처분}(영 제106조①1호)"
                           if 사유확정 else "대손 요건 전이라 채권이 남음 → 유보"))
                settlements_excluded.append({"구분": f"대손금 손금불산입(법 제19조의2②{조문} {이름})", "조정": "손금불산입", "금액": amount, "소득처분": 처분})
            judgments.append({"항목": 항목, "결론": 결론, "금액": amount, "근거": 근거, "이유": 이유})
            per_item.append({"recognized": 0, "memo": 0, "excluded": True})
            continue

        denied = 0 if (kind == "소멸시효완성" and arose_in == "전기") else amount - recognized - memo
        항목 = f"{표시} {amount:,}원" + (f"({arose_in} 사유)" if kind == "소멸시효완성" else "")
        if booked == "전기부인":
            # 전기 장부 대손·세무 부인(유보) 채권: 장부에는 이미 없으므로 세법상 전기말 채권에 더하고,
            # 당기 인정분은 손금산입(△유보), 미인정분(비망가액 포함)은 유보로 남아 당기말 채권에 더함
            항목 += "(전기 장부 대손·부인 유보)"
            if not (kind == "소멸시효완성" and arose_in == "전기"):
                prior_yubo_added += amount
                end_yubo_added += amount - recognized
                if recognized:
                    tax_bad_debt_recognized += recognized
                    settlements_revived.append({"구분": f"전기 부인 대손금 손금산입({표시})", "조정": "손금산입", "금액": recognized, "소득처분": "△유보"})
                    결론 = f"{결론} → 손금산입(△유보) {recognized:,}원"
                    이유 += " — 전기 부인(유보)된 채권이 당기에 대손 요건을 갖춤: 당기 손금산입(△유보)"
                else:
                    결론 = f"{결론} → 당기 조정 없음(전기 유보 유지)"
        else:
            tax_bad_debt_recognized += recognized
            memo_total += memo
            end_yubo_added += denied + memo
            if 구분 == "전기 사유분":
                settlements_prior.append({"구분": "전기 사유분", "조정": "손금불산입", "금액": amount, "소득처분": "유보"})
            elif denied:
                settlements_denied.append(denied)
        judgments.append({"항목": 항목, "결론": 결론, "금액": recognized if recognized else amount, "근거": 근거, "이유": 이유})
        per_item.append({"recognized": recognized, "memo": memo})

    # 법 제19조의2② 채권 잔액은 설정대상에서 뺌(법 제34조②)
    tax_receivables_prev = max(0, receivables_prev_end_book - excluded_receivables_prev_end_book - prior_year_reduced) + prior_yubo_added
    # 세법상 전기말 채권 판단(전기 사유 대손이 장부 전기말을 넘으면 0원)
    if prior_year_reduced > receivables_prev_end_book:
        judgments.append({"항목": "세법상 전기말 채권", "결론": f"전기 사유 대손 {prior_year_reduced:,}원 > 장부 전기말 채권 {receivables_prev_end_book:,}원 — 0원으로 봄",
                          "금액": tax_receivables_prev, "근거": "법인세법 시행령 제61조③",
                          "이유": "전기 사유분은 장부 전기말 채권에 들어 있어야 함 — receivables_prev_end_book 입력 확인"})
    # 세법상 당기말 채권 = 장부 당기말 − 설정제외 + 부인 채권(비망가액·전기부인 미인정분 포함)
    reservation_total = memo_total
    tax_receivables_end = receivables_end_book - excluded_receivables_end_book + end_yubo_added

    # 대손실적률 = 세법상 당기 대손금 ÷ 세법상 전기말 채권 (절사)
    if tax_receivables_prev > 0:
        loss_rate = _loss_rate_floor(tax_bad_debt_recognized / tax_receivables_prev, loss_rate_digits)
    else:
        loss_rate = 0.0

    # 한도 = 세법상 당기말 채권 × max(1%, 실적률), 한도초과 = 장부 기말잔액 − 한도
    limit = _floor_won(tax_receivables_end, max(0.01, loss_rate))
    book_closing = int(book["closing"])
    over = max(0, book_closing - limit)

    # 세무조정 조립 — {구분, 조정, 금액, 소득처분}
    settlements = []
    denied_total = sum(settlements_denied)
    if denied_total > 0:
        settlements.append({"구분": "부인 대손", "조정": "손금불산입", "금액": denied_total, "소득처분": "유보"})
    settlements.extend(settlements_excluded)
    settlements.extend(settlements_prior)
    if over > 0:
        settlements.append({"구분": "한도초과", "조정": "손금불산입", "금액": over, "소득처분": "유보"})
    if prior_excess > 0:
        settlements.append({"구분": "전기 한도초과", "조정": "손금산입", "금액": prior_excess, "소득처분": "△유보"})
    if memo_total > 0:
        settlements.append({"구분": "대손금 부인(비망가액)", "조정": "손금불산입", "금액": memo_total, "소득처분": "유보"})
    settlements.extend(settlements_revived)

    company_reversal = int(book.get("reversal", 0))
    book_opening = int(book["opening"])
    book_offset = int(book["offset"])
    book_provision = int(book["provision"])
    # 과소환입·과다환입 = 장부기초 − 기중환입(0) − 전기 한도초과 − ㉗계 − (장부 기말 − 당기 설정) − 회사 환입
    under_over_reversal = book_opening - 0 - prior_excess - book_offset - (book_closing - book_provision) - company_reversal

    result = {
        "한도": limit,
        "한도초과": over,
        "전기한도초과_손금산입": prior_excess,
        "세법상_당기_대손금_인정합계": tax_bad_debt_recognized,
        "비망가액_합계": reservation_total,
        "과소환입_과다환입": under_over_reversal,
    }
    calc_dict = {
        "세법상 당기 대손금": tax_bad_debt_recognized,
        "세법상 전기말 채권": tax_receivables_prev,
        "세법상 당기말 채권": tax_receivables_end,
        "대손실적률": loss_rate,
        "한도": limit,
        "한도초과": over,
        "비망가액 합계": reservation_total,
        "장부 당기말": book_closing,
    }
    if prior_yubo_added:
        calc_dict["전기부인 유보 채권(전기말 가산)"] = prior_yubo_added
    if excluded_receivables_prev_end_book or excluded_receivables_end_book:
        calc_dict["설정제외 채권(법 제34조②) 전기말"] = excluded_receivables_prev_end_book
        calc_dict["설정제외 채권(법 제34조②) 당기말"] = excluded_receivables_end_book

    # ── 서식_표: 34_대손금 — 당기 장부에서 처리한 대손금만(전기부인 채권은 당기 장부 처리가 없어 행 없음) ──
    rows_34 = []
    offset_remaining = book_offset
    auto_offset = all(w.get("booked") is None for w in writeoffs)   # 모두 생략했을 때만 장부 상계액을 순서대로 나눠 붙임
    for idx, w in enumerate(writeoffs):
        booked = w.get("booked")
        if booked == "전기부인":
            continue
        amount = int(w["amount"]); arose_in = w["arose_in"]
        recognized, memo = per_item[idx]["recognized"], per_item[idx]["memo"]
        if booked == "상계":
            상계분 = amount
        elif booked == "손비" or not auto_offset:
            상계분 = 0
        else:
            상계분 = min(offset_remaining, amount)
        offset_remaining = max(0, offset_remaining - 상계분)
        손비분 = amount - 상계분
        상계_시인 = min(상계분, recognized)
        상계_부인 = 상계분 - 상계_시인
        손비_시인 = recognized - 상계_시인
        손비_부인 = 손비분 - 손비_시인
        if per_item[idx].get("excluded"):
            비고 = "법 제19조의2②"
        elif memo > 0:
            비고 = "1천원 비망"
        elif recognized < amount:
            비고 = "전기 사유분" if arose_in == "전기" else "대손 요건 미충족"
        else:
            비고 = ""
        rows_34.append({
            "일자": w.get("date", "") or "",
            "계정과목": w.get("account", "") or "",
            "채권명세": w.get("detail", "") or "",
            "사유": 원래_종류[idx] or w["kind"],
            "금액": amount,
            "상계_시인": 상계_시인,
            "상계_부인": 상계_부인,
            "손비_시인": 손비_시인,
            "손비_부인": 손비_부인,
            "비고": 비고,
        })

    생략 = [f"{원래_종류[i] or w['kind']} {int(w['amount']):,}원" for i, w in enumerate(writeoffs) if w.get("booked") is None]
    if 생략 and not auto_offset:
        judgments.append({"항목": "booked 생략 항목", "결론": f"{', '.join(생략)} — 당기 손비로 봄", "금액": 0,
                          "근거": "법인세법 시행규칙 별지 제34호서식 2. 대손금조정",
                          "이유": "다른 항목에 booked를 지정해 생략한 항목에는 장부 상계액을 나눠 붙이지 않음 — 전기에 장부에서 대손 처리하고 세무상 부인(유보)된 채권이면 booked='전기부인'"})

    # 상계 합계 ≠ book_offset 이면 판단에 '상계' 문구 추가
    actual_offset_sum = sum(r["상계_시인"] + r["상계_부인"] for r in rows_34)
    if actual_offset_sum != book_offset:
        차이 = book_offset - actual_offset_sum
        judgments.append({"항목": "대손충당금 상계 합계",
                          "결론": f"상계 합계 {actual_offset_sum:,}원 ≠ 장부 상계(offset) {book_offset:,}원" + (f" — 장부 상계 중 {차이:,}원은 어느 대손금에도 연결되지 않음" if 차이 > 0 else ""),
                          "금액": actual_offset_sum - book_offset,
                          "근거": "법인세법 시행규칙 별지 제34호서식 2. 대손금조정",
                          "이유": f"서식 2.표의 대손충당금상계액(㉗) 합계 {actual_offset_sum:,}원이 장부상 충당금 상계(offset) {book_offset:,}원과 다름 — 빠진 대손금이 있거나 booked('상계'|'손비'|'전기부인') 지정을 확인하세요"})

    # 34_채권잔액 행
    rows_채권 = [{
        "계정과목": "설정대상 채권",
        "장부가액": receivables_end_book,
        "부인누계": end_yubo_added,
        "설정제외": excluded_receivables_end_book,
    }]
    서식_표 = {"34_대손금": rows_34, "34_채권잔액": rows_채권}

    계산식_입력 = [
        {"이름": "장부기초", "값": book_opening, "설명": "장부상 대손충당금 기초잔액(원)"},
        {"이름": "당기설정", "값": book_provision, "설명": "당기 대손충당금 설정액(원)"},
        {"이름": "장부기말", "값": book_closing, "설명": "장부상 대손충당금기말잔액(원)"},
        {"이름": "전기한도초과", "값": prior_excess, "설명": f"전기 대손충당금 한도초과액(원) — {'0원' if prior_excess == 0 else f'{prior_excess:,}원'}"},
        {"이름": "회사환입", "값": company_reversal, "설명": "회사 환입액(원) — 장부상 기중 충당금 환입액(book.reversal), 기본 0원"},
    ]

    unified = _build_tax_adjustment_result(settlements, result, calc_dict)
    return _ok(unified, "법인세법 제19조의2·제34조, 시행령 제19조의2·제61조",
               세무조정=settlements, 판단=judgments, 계산=calc_dict,
               산식="세법상 당기 대손금 = 인정 대손금 합계(전기부인 채권의 당기 인정분 포함), 세법상 전기말 채권 = 장부 전기말 − 전기 사유 신고조정 대손(0 미만은 0) + 전기부인 유보 채권, 세법상 당기말 채권 = 장부 당기말 + 부인 채권 + 비망가액 + 전기부인 채권 중 미인정분, 실적률 = 당기 대손금 ÷ 전기말 채권(절사), 한도 = 당기말 채권 × max(1%, 실적률), 한도초과 = 장부 기말잔액 − 한도",
               서식_표=서식_표, 계산식_입력=계산식_입력,
               키_설명={"과소환입_과다환입": "별지 제34호서식 ⑮ 과소환입·과다환입(△) = ⑬환입할 금액(장부상 충당금 기초잔액 − 기중 환입 − 충당금 부인 누계액 − 당기 대손금 상계액 − 당기 설정 충당금 보충액) − ⑭회사 환입액. 양수는 과소환입(익금산입), 음수(△)는 과다환입(익금불산입) 뜻. 전기 한도초과 손금산입과 같은 금액이면 따로 조정하지 않음."},
               **({"주의": list(dict.fromkeys(화해_주의))} if 화해_주의 else {}))


@mcp.tool(annotations=CALC)
@_guard
def entertainment_adjustment(year: YEAR, sme: Annotated[bool, Field(description="중소기업 여부")],
                             months: Annotated[int, Field(description="사업연도 월수(1~12)")] = 12,
                             include_vat: Annotated[bool, Field(description="현물 접대비 평가 시 부가가치세 포함 여부(기본 True — 사업상 증여는 매출세액 포함, 영 제42조제6항·법 제36조제1항제3호 준용)")] = True,
                             ledger: Annotated[list, Field(description="원장형 입력 [{항목, 금액, 증빙:'없음'|'영수증 등'|'적격'(기본 '적격'), 성격?:'교제목적'|'직원단체_법인'|'직원단체_비법인'|'임직원부담'|'현물'|'경조금'|'문화'|'사적사용', 시가?, 장부가액?, 건당기준초과?}] — 성격별 포함·제외는 어휘 기업업무추진비_포함항목으로 판단. '사적사용'은 시부인 대상 제외, 직접 손금불산입(상여") ] = ...,
                             revenue: Annotated[dict | None, Field(description="수입금액 원장형 입력 {매출액, 특수관계매출?(기본 0), 매출할인등:{일반?, 특수관계?}(기본 0)} — 기업회계기준 매출액 기준(영 제42조제1항). 없으면 수입금액 0")] = None,
                             ledger_total: Annotated[int | None, Field(description="원장(계정) 합계(원) — 주면 ledger 금액 합계와 대조해 다르면 '확인 필요' 판단을 붙임(행을 옮기다 빠지거나 더하다 틀린 경우). ledger는 원장 행을 합치지 말고 한 줄씩 넣는다", ge=0)] = None,
                             fy_start: Annotated[str | None, Field(description=_FY_START_DESC)] = None,
                             fy_end: Annotated[str | None, Field(description=_FY_END_DESC)] = None,
                             filing_date: Annotated[str | None, Field(description=_FILING_DESC)] = None) -> dict:
    """Entertainment expense tax adjustment for corporate tax, incl. pre-2024 years (기업업무추진비 세무조정).
    기업업무추진비 세무조정 — 2023년 이전 사업연도의 "접대비"와 같은 항목(2024.1.1. 명칭 변경, 법률 19193). 접대비 문제·장부도 이 도구로 계산한다(법인세법 제25조, 시행령 제40조·제41조·제42조).
    언제: 법인세 신고에서 기업업무추진비 손금불산입을 항목별로 계산할 때.
    입력:
      · 사업연도(2016~2026) → year, 중소기업 여부 → sme, 사업연도 월수(1~12, 기본 12) → months, 현물 평가 시 부가가치세 포함 여부(기본 True) → include_vat.
      · 사업연도 개시일·종료일 → fy_start·fy_end, 과세표준 신고일 → filing_date(선택 — 사업연도가 역년과 다르거나 신고일 기준 부칙을 정확히 고를 때).
      · 원장: ledger=[{항목, 금액, 증빙:'없음'|'영수증 등'|'적격'(기본 '적격'), 성격?:'교제목적'|'직원단체_법인'|'직원단체_비법인'|'임직원부담'|'현물'|'경조금'|'문화', 시가?, 장부가액?, 건당기준초과?:(기본 true), 지출일?:YYYY-MM-DD}],
        지출일을 주면 적격증빙 기준금액(영 제41조제1항)을 그날로 고름(2021.1.1. 이후 지출분부터 상향, 대통령령 제31443호 부칙 제9조).
        revenue={매출액, 특수관계매출?(기본 0), 매출할인등:{일반?, 특수관계?}(기본 0)}.
      증빙 허용값(어휘 기반):
        · 없음 — 지출 증빙이 전혀 없는 건(손금불산입·상여, 귀속 대표자)
        · 영수증 등 — 영수증 등은 있으나 적격증명서류가 아닌 건(건당 기준 초과 시 손금불산입·기타사외유출)
        · 적격 — 적격증명서류(세금계산서·계산서·신용카드·현금영수증) 수취 건(한도 시부인 대상)
      성격 판단(어휘 기업업무추진비_포함항목.판단.성격별):
        · 없음·교제목적 → 포함(법 제25조제1항) / 직원단체_법인 → 포함(영 제40조제2항) / 직원단체_비법인 → 제외(복리후생비)
        · 임직원부담 → 제외(영 제40조제1항) / 현물 → 포함(max(시가, 장부가액) + 부가세, include_vat 기본 True, 영 제42조제6항·법 제36조제1항제3호) / 경조금·문화·전통시장 → 기존과 동일
        · 사적사용 → 시부인 대상 제외, 직접 손금불산입(상여, 법인세법 제19조제2항·시행령 제40조제1항)
        · 전통시장 → 포함(「전통시장 및 상점가 육성을 위한 특별법」상 전통시장에서 쓴 적격 기업업무추진비, 조특법 제136조제6항, 전통시장등 추가한도 대상)
        · 지역사랑상품권 → 포함(지역사랑상품권으로 지급한 적격 기업업무추진비, 조특법 제136조제6항, 2026.1.1. 이후 신고분부터 전통시장등 추가한도 대상 — 법률 제21223호 부칙 제31조). 현금으로 구입한 상품권이고 판매대행점 증명자료(영수증·입금확인증)가 있으면 증빙='영수증 등'과 현금구입증명=true(조특령 제130조제7항, 2026.2.27. 신설)
        · 온누리상품권 → 포함(온누리상품권으로 지급한 적격 기업업무추진비, 조특법 제136조제6항, 2026.5.12.이 속하는 사업연도 지출분부터 전통시장등 추가한도 대상 — 법률 제21612호 부칙 제4조)
      기준일: 전통시장등 비율은 신고일로 고름 — 2024.1.1. 이후 신고분 10%(전통시장), 2026.1.1. 이후 신고분 20%(+지역사랑상품권). 날짜를 주지 않으면 사업연도 표(역년 가정)로 고르고
        경계 연도면 주의를 붙임. 2020 수입금액 특례는 2020년이 두 사업연도에 걸치면 일할(조특법 제136조제5항).
      · 원장 합계: ledger_total(원장·계정 합계)을 주면 ledger 금액 합계와 대조. ledger는 원장 행을 직접 더해 한 줄로 합치지 말고 행마다 넣는다.
    결과: 판단(항목별·근거)·결과(한도·한도초과)·세무조정(구분·금액·소득처분)·소득처분별_합계·손금불산입_합계·계산(원장 합계 대조 포함). 기업업무추진비 세액공제."""

    _용어 = C.ent_term(year)   # 2024.1.1. 이후 개시 사업연도부터 '기업업무추진비'(법률 제19193호), 그 전은 '접대비'

    # ── 빈 원장 거부 ──
    if not ledger:
        return {"error": "입력 확인 필요 — 원장 항목이 없음",
                "허용값": {"증빙": _specs_from_vocab("entertainment_adjustment", "evidence")}}

    # ── 수입금액 원장형 입력(revenue) ──
    if revenue is not None:
        매출액 = int(revenue.get("매출액", 0))
        특수관계매출 = int(revenue.get("특수관계매출", 0))
        매출할인등 = revenue.get("매출할인등", {}) or {}
        할인_일반 = int(매출할인등.get("일반", 0))
        할인_특수관계 = int(매출할인등.get("특수관계", 0))
        revenue_related_calc = 특수관계매출 - 할인_특수관계
        revenue_general_calc = 매출액 - 특수관계매출 - 할인_일반
        if revenue_related_calc < 0 or revenue_general_calc < 0:
            return {"error": "입력 확인 필요 — 수입금액이 음수: 매출액·특수관계매출·매출할인등 확인"}
        revenue_general = revenue_general_calc
        revenue_related = revenue_related_calc
    else:
        revenue_general = 0
        revenue_related = 0

    # ── 증빙 허용값 검증(어휘 기반) ──
    증빙_허용값 = _specs_from_vocab("entertainment_adjustment", "evidence")

    # ── 기준일(신고일·지출일) ──
    _시장성격 = ("전통시장", "지역사랑상품권", "온누리상품권")
    _시장지출 = any(isinstance(it, dict) and it.get("성격") in _시장성격 and int(it.get("금액", 0) or 0) > 0 for it in ledger)
    dd = _ent_dates(year, fy_start, fy_end, filing_date, _시장지출, (revenue_general + revenue_related) > 0)
    주의 = list(dd["주의"])
    _상품권_현금증명_합 = 0
    for _it in ledger:      # 항목 이름에 상품권·전통시장이 있는데 성격이 비어 있으면 추가한도에서 빠진다 — 되풀이된 입력 실수(2026-11-26)
        if not isinstance(_it, dict) or _it.get("성격") in _시장성격:
            continue
        _이름 = str(_it.get("항목") or "")
        _hit = next((k for k in ("지역사랑상품권", "온누리상품권", "온누리", "전통시장") if k in _이름), None)
        if _hit:
            _성 = "온누리상품권" if _hit == "온누리" else _hit
            주의.append(f"'{_이름}': 항목 이름에 '{_hit}'이 있는데 성격이 '{_성}'이 아님 — 전통시장등 추가한도(조특법 제136조⑥)에서 빠졌음. 해당하면 성격='{_성}'으로 넣는다"
                      + ("(현금으로 구입한 지역사랑상품권이고 판매대행점 증명자료가 있으면 증빙='영수증 등'과 현금구입증명=true, 조특령 제130조⑦)" if _성 == "지역사랑상품권" else ""))
    if dd["regime"] is not None:
        시장비율, 시장대상, 시장부칙 = dd["regime"]["비율"], tuple(dd["regime"]["대상"]), dd["regime"]["부칙"]
    elif 2023 <= year <= 2028:      # 날짜가 없으면 종전대로 사업연도 표(역년 가정)
        시장비율 = C.YEAR[year].get("전통시장등_비율", 0)
        시장대상 = _시장성격[:1] if year in (2023, 2024) else (_시장성격[:2] if year == 2025 else _시장성격)
        시장부칙 = "법률 19936 부칙§35" if year in (2023, 2024) else ("법률 21223 부칙§31" if year == 2025 else "법률 21612 부칙§4")
    else:
        시장비율, 시장대상, 시장부칙 = 0, (), "법률 19936 부칙§35"
    시장적용 = 시장비율 > 0
    _fs_fe = None
    if fy_start is not None or fy_end is not None:
        from .engine import date_basis as _DB
        _fs, _fe, _ = _DB.fiscal_year(year, fy_start, fy_end)
        _fs_fe = (_fs, _fe)
    _증빙경계_미정 = []

    # ── 원장형 입력 처리 ──
    포함항목_규칙 = vocab.rule("기업업무추진비_포함항목", year)
    성격별_판단 = 포함항목_규칙.get("성격별", {})

    judgments = []
    items_for_limit = []
    items_for_limit_names = []
    no_receipt_total = 0
    no_qual_total = 0
    private_use_total = 0
    settlements = []

    for item in ledger:
        항목명 = item.get("항목", "")
        금액 = int(item.get("금액", 0))
        증빙 = item.get("증빙", "적격")
        성격 = item.get("성격", None)
        시가 = item.get("시가", None)
        장부가액 = item.get("장부가액", None)
        건당기준초과 = item.get("건당기준초과", True)

        # 증빙 허용값 밖이면 계산 거부(0.8.x의 '검토 필요' 대신 통일)
        if 증빙 not in 증빙_허용값:
            return {"error": "입력 확인 필요 — 증빙 허용값 아님",
                    "허용값": {"증빙": 증빙_허용값},
                    "문제": [f"증빙='{증빙}' 은(는) {list(증빙_허용값)} 중 하나여야 함"]}

        _현물_판단_이유 = None
        if 성격 == "현물":
            if 시가 is not None and 장부가액 is not None:
                평가액 = max(int(시가), int(장부가액))
            elif 시가 is not None:
                평가액 = int(시가)
            elif 장부가액 is not None:
                평가액 = int(장부가액)
            elif 금액:
                평가액 = int(금액); 시가 = 금액   # 시가·장부가액이 없으면 입력 금액을 평가액으로(영 제42조⑥ — 시가·장부가액 중 큰 금액을 알면 따로 입력)
            else:
                return {"error": "입력 확인 필요 — 현물 항목인데 금액·시가·장부가액 중 하나 필요"}
            if include_vat:
                금액 = int(평가액 * 11 // 10)
                if 시가 is not None and 장부가액 is not None:
                    _현물_판단_이유 = f"현물 max(시가 {int(시가):,}, 장부가액 {int(장부가액):,}) + 부가세 {int(평가액 * 11 // 10 - 평가액):,} = {금액:,}원 (영 제42조⑥·법 제36조①3호)"
                elif 시가 is not None:
                    _현물_판단_이유 = f"현물 시가 {int(시가):,} + 부가세 {int(평가액 * 11 // 10 - 평가액):,} = {금액:,}원 (영 제42조⑥·법 제36조①3호)"
                else:
                    _현물_판단_이유 = f"현물 장부가액 {int(장부가액):,} + 부가세 {int(평가액 * 11 // 10 - 평가액):,} = {금액:,}원 (영 제42조⑥·법 제36조①3호)"
            else:
                금액 = 평가액
                if 시가 is not None and 장부가액 is not None:
                    _현물_판단_이유 = f"현물 max(시가 {int(시가):,}, 장부가액 {int(장부가액):,}) = {금액:,}원 (영 제42조⑥·법 제36조①3호)"
                elif 시가 is not None:
                    _현물_판단_이유 = f"현물 시가 {int(시가):,} = {금액:,}원 (영 제42조⑥·법 제36조①3호)"
                else:
                    _현물_판단_이유 = f"현물 장부가액 {int(장부가액):,} = {금액:,}원 (영 제42조⑥·법 제36조①3호)"
            if int(item.get("금액", 0)) > 0 and int(item.get("금액", 0)) != 금액:
                _현물_판단_이유 += f" — 계상액 {int(item.get('금액', 0)):,}원 → {금액:,}원으로 평가"

        if 성격 is None:
            결론 = "포함"
            근거 = "법인세법 제25조①"
            이유 = "명목 불문, 기업업무추진비 포함"
        elif 성격 in 성격별_판단:
            성급_판단 = 성격별_판단[성격]
            결론 = 성급_판단.get("결론", "포함")
            근거 = 성급_판단.get("근거", "")
            이유 = 성급_판단.get("이유", "")
        else:
            결론 = "포함"
            근거 = "법인세법 제25조①"
            이유 = f"성격 '{성격}' — 기본 포함"

        if 결론 == "제외":
            judgments.append({"항목": 항목명, "성격": 성격, "결론": f"제외·근거: {근거}", "금액": 0, "근거": 근거, "이유": 이유})
            continue

        if 성격 == "사적사용":
            judgments.append({"항목": 항목명, "성격": "사적사용", "결론": "제외·손금불산입(상여)", "금액": 금액, "근거": "법인세법 제19조②·시행령 제40조①", "이유": "업무와 관련 없는 개인 용도 지출 — 시부인 대상 제외, 직접 손금불산입(상여)"})
            settlements.append({"구분": "사적사용 손금불산입", "조정": "손금불산입", "금액": 금액, "소득처분": "상여"})
            private_use_total += 금액
            continue

        if 증빙 == "없음":
            no_receipt_total += 금액
            judgments.append({"항목": 항목명, "성격": 성격, "결론": "손금불산입·상여(대표자)", "금액": 금액, "근거": f"법인세법 제25조②(증빙서류 없는 {_용어} 손금불산입), 시행령 제106조①1호 단서", "이유": ("증빙서류 없음 — 전액 손금불산입, 귀속 불분명으로 대표자 상여 처분" + (f" — {_현물_판단_이유}" if _현물_판단_이유 else ""))})
        elif 증빙 == "영수증 등" and 성격 == "지역사랑상품권" and item.get("현금구입증명") and year >= 2026:
            # 조특령 제130조⑦(2026.2.27. 신설): 판매대행점이 발행한 현금 구입 증명자료 → 조특법 제136조⑥1호 단서의 추가한도 대상
            items_for_limit.append(금액)
            items_for_limit_names.append(항목명)
            _상품권_현금증명_합 += 금액
            judgments.append({"항목": 항목명, "성격": 성격, "결론": "시부인 대상(지역사랑상품권 — 현금 구입 증명자료)", "금액": 금액,
                              "근거": "조세특례제한법 제136조⑥1호 단서·시행령 제130조⑦",
                              "이유": "지역사랑상품권을 현금으로 구입했다는 증명자료(판매대행점 발행 영수증·입금확인증 등) → 한도 계산 대상·전통시장등 추가한도 대상"})
            주의.append(f"'{항목명}': 지역사랑상품권 현금 구입 증명자료를 조특령 제130조⑦(2026.2.27. 신설)에 따라 한도 계산 대상과 전통시장등 추가한도에 넣었음. "
                      "법인세법 제25조②·시행령 제41조②의 적격증빙 예외에는 지역사랑상품권이 따로 적혀 있지 않으므로, 건당 3만원 초과분의 적격증빙 판단과 신설 규정의 적용 시기(부칙)는 조문으로 확인한다")
        elif 증빙 == "영수증 등":
            _지출일 = item.get("지출일")
            if _지출일:
                _기준 = vocab.rule_on("기업업무추진비_적격증빙미수취", int(_chk.to_date("ledger.지출일", _지출일).strftime("%Y%m%d"))).get("기준", {})
            else:
                _기준 = vocab.rule("기업업무추진비_적격증빙미수취", year).get("기준", {})
            기준_일반 = _기준["일반"]
            기준_경조금 = _기준["경조금"]
            limit_amount = 기준_경조금 if 성격 == "경조금" else 기준_일반
            if not _지출일 and 성격 != "경조금" and 건당기준초과:
                _span = (_fs_fe[0] < date(2021, 1, 1) <= _fs_fe[1]) if _fs_fe else (year == 2020)
                _lo = vocab.rule_on("기업업무추진비_적격증빙미수취", 20201231).get("기준", {}).get("일반")
                _hi = vocab.rule_on("기업업무추진비_적격증빙미수취", 20210101).get("기준", {}).get("일반")
                if _span and _lo < 금액 <= _hi:
                    _증빙경계_미정.append(항목명)
            if 건당기준초과 and 금액 > limit_amount:
                no_qual_total += 금액
                judgments.append({"항목": 항목명, "성격": 성격, "결론": "적격증명서류 미수취 → 손금불산입·기타사외유출", "금액": 금액, "근거": "법인세법 제25조②·시행령 제41조①(적격증빙 미수취)", "이유": (f"{성격 or '일반'} {limit_amount:,}원 초과, 적격증명서류 미수취 → 기타사외유출" + (f" — {_현물_판단_이유}" if _현물_판단_이유 else ""))})
            else:
                items_for_limit.append(금액)
                items_for_limit_names.append(항목명)
                judgments.append({"항목": 항목명, "성격": 성격, "결론": "인정", "금액": 금액, "근거": "법인세법 제25조②", "이유": (f"{성격 or '일반'} {limit_amount:,}원 이하 → 적격증빙 요구 해당 없음" + (f" — {_현물_판단_이유}" if _현물_판단_이유 else ""))})
        elif 증빙 == "적격":
            items_for_limit.append(금액)
            items_for_limit_names.append(항목명)
            if 성격 == "문화":
                judgments.append({"항목": 항목명, "성격": 성격, "결론": f"시부인 대상(문화{_용어})", "금액": 금액, "근거": f"법인세법 제25조④(문화{_용어})", "이유": (f"적격증빙·문화비 지출 → 한도 계산 시 문화{_용어} 포함" + (f" — {_현물_판단_이유}" if _현물_판단_이유 else ""))})
            elif 성격 == "경조금":
                judgments.append({"항목": 항목명, "성격": 성격, "결론": "시부인 대상(경조금)", "금액": 금액, "근거": "법인세법 제25조①", "이유": ("적격증빙·경조금 지출 → 한도 계산 대상" + (f" — {_현물_판단_이유}" if _현물_판단_이유 else ""))})
            elif 성격 == "전통시장":
                judgments.append({"항목": 항목명, "성격": 성격, "결론": "시부인 대상(전통시장 기업업무추진비)", "금액": 금액, "근거": "조세특례제한법 제136조⑥", "이유": ("적격증빙·전통시장 지출 → 한도 계산 시 전통시장 추가한도 대상" + (f" — {_현물_판단_이유}" if _현물_판단_이유 else ""))})
            else:
                judgments.append({"항목": 항목명, "성격": 성격, "결론": 결론, "금액": 금액, "근거": 근거, "이유": ("적격증명서류 수취 → 한도 계산 대상" + (f" — {_현물_판단_이유}" if _현물_판단_이유 else ""))})

    si_bu_shin = sum(items_for_limit)
    culture_total = sum(int(item.get("금액", 0)) for item in ledger if item.get("성격") == "문화" and item.get("증빙", "적격") == "적격")
    if _증빙경계_미정:
        주의.append(f"적격증빙 기준금액이 2021.1.1. 이후 지출분부터 바뀌어(영 제41조①, 대통령령 제31443호 부칙 제9조) 지출일에 따라 결론이 갈리는 항목: {', '.join(map(str, _증빙경계_미정))} — "
                  "사업연도 개시연도 표로 판정했음. 원장 항목에 지출일을 넣는다")
    전통시장_총액 = sum(int(item.get("금액", 0)) for item in ledger if item.get("성격") == "전통시장" and item.get("증빙", "적격") == "적격")
    지역사랑상품권_총액 = sum(int(item.get("금액", 0)) for item in ledger if item.get("성격") == "지역사랑상품권" and item.get("증빙", "적격") == "적격") + _상품권_현금증명_합
    온누리상품권_총액 = sum(int(item.get("금액", 0)) for item in ledger if item.get("성격") == "온누리상품권" and item.get("증빙", "적격") == "적격")
    기본한도_중소 = vocab.rule("기업업무추진비_적격수취", year).get("기본한도", {}).get("중소", 36000000)
    기본한도_일반 = vocab.rule("기업업무추진비_적격수취", year).get("기본한도", {}).get("일반", 12000000)

    # ── 전통시장등 추가한도 대상 성격 합계 — 위 기준일 판정(시장대상)대로 ──
    # 날짜가 없으면 사업연도 표: 2023·2024 전통시장, 2025 +지역사랑상품권, 2026~2028 +온누리상품권
    # 날짜가 있으면 신고일(19936 부칙§35·21223 부칙§31)과 2026.5.12.이 속하는 사업연도(21612 부칙§4)로
    _성격별합 = {"전통시장": 전통시장_총액, "지역사랑상품권": 지역사랑상품권_총액, "온누리상품권": 온누리상품권_총액}
    전통시장등_총액 = sum(_성격별합[k] for k in 시장대상)
    _대상밖 = [k for k in _시장성격 if k not in 시장대상 and _성격별합[k] > 0]

    # ── 한도 계산 (계산식 단계보다 먼저 실행하여 ent 결과를 계산식 값으로 사용) ──
    ent = C.entertain(year, sme, revenue_general, revenue_related, si_bu_shin, culture=culture_total,
                      market=전통시장등_총액, months=months, days_2020=dd["days_2020"], market_ratio=시장비율)
    if dd["days_2020"] and dd["days_2020"][0] < dd["days_2020"][1]:
        주의.append(f"수입금액 한도는 2020년 일수 {dd['days_2020'][0]}/{dd['days_2020'][1]}로 조특법 제136조④ 특례율과 법 제25조④ 율을 일할한 값 — 계산식(엑셀)의 수입금액 구간 식은 사업연도 표 하나로 적혀 결과값과 다를 수 있음")
    limit = ent["한도"]
    over_limit = ent["한도초과(기타사외유출)"]

    # ── 계산식 단계 (SPEC_export_workbook_c) ──────────────────────────────
    ent_일반한도 = ent["일반한도"]
    ent_문화한도 = ent["문화한도"]
    ent_한도 = ent["한도"]
    ent_한도초과 = ent["한도초과(기타사외유출)"]

    # 수입금액 구간 tiers (식 안의 숫자로 표현) — 연도표 원문 전부(3구간) 사용
    tiers = C.YEAR[year]["접대비_수입"]
    t1_cap, t1_r = tiers[0]
    t2_cap, t2_r = tiers[1]
    t3_cap, t3_r = tiers[2]  # math.inf 가능 (식에서는 그대로 숫자 처리)

    # 일반수입금액 티어 값: t1_r × min(일반, t1) + t2_r × max(0, min(일반, t2) − t1) + t3_r × max(0, 일반 − t2)
    수입금액일반한도 = int(t1_r * min(revenue_general, t1_cap) +
                             t2_r * max(0, min(revenue_general, t2_cap) - t1_cap) +
                             t3_r * max(0, revenue_general - t2_cap))
    # 특수관계 포함 합계 티어 값
    수입금액합계한도 = int(t1_r * min(revenue_general + revenue_related, t1_cap) +
                              t2_r * max(0, min(revenue_general + revenue_related, t2_cap) - t1_cap) +
                              t3_r * max(0, revenue_general + revenue_related - t2_cap))

    계산식_입력: list[dict] = [
        {"이름": "중소기업여부", "값": True if sme else False, "설명": "중소기업 여부 (한도 기준 차등)"},
        {"이름": "기본한도_중소", "값": 기본한도_중소, "설명": "중소기업 기본한도(원) — 법인세법 제25조①, 시행령 제42조"},
        {"이름": "기본한도_일반", "값": 기본한도_일반, "설명": "일반기업 기본한도(원) — 법인세법 제25조①, 시행령 제42조"},
        {"이름": "월수", "값": months, "설명": "사업연도 월수"},
        {"이름": "문화금액", "값": culture_total, "설명": f"문화{_용어} 지출 합계(적격증빙·문화 성격)"},
        {"이름": "일반수입금액", "값": revenue_general, "설명": "일반 수입금액 (매출액 − 특수관계매출 − 매출할인등)"},
        {"이름": "특수관계수입금액", "값": revenue_related, "설명": "특수관계 수입금액 (특수관계매출 − 매출할인등)"},
        {"이름": "수입구간1_한도", "값": t1_cap, "설명": f"수입금액 구간1 한도(원) — {t1_cap:,}원 이하"},
        {"이름": "수입구간1_비율", "값": t1_r, "설명": f"수입금액 구간1 비율 — {t1_cap:,}원 이하"},
        {"이름": "수입구간2_한도", "값": t2_cap, "설명": f"수입금액 구간2 한도(원) — {t2_cap:,}원 이하"},
        {"이름": "수입구간2_비율", "값": t2_r, "설명": f"수입금액 구간2 비율 — {t2_cap:,}원 이하"},
        # 구간3 한도는 상한이 없어(무한대) JSON·엑셀 입력으로 넘기지 않음 — 식은 구간2 한도 초과분만 씀
        *([{"이름": "수입구간3_한도", "값": t3_cap, "설명": f"수입금액 구간3 한도(원) — {t2_cap:,}원 초과"}] if math.isfinite(t3_cap) else []),
        {"이름": "수입구간3_비율", "값": t3_r, "설명": f"수입금액 구간3 비율 — {t2_cap:,}원 초과" + ("" if math.isfinite(t3_cap) else "(상한 없음)")},
    ]
    for idx, item in enumerate(items_for_limit, 1):
        설명 = f"기업업무추진비 시부인 대상 항목 {idx} (적격증빙)"
        # 원장 항목 원래 이름과 판단 요지 포함
        항목명 = items_for_limit_names[idx - 1] if idx - 1 < len(items_for_limit_names) else ""
        if 항목명:
            설명 = f"{항목명} — " + 설명
        계산식_입력.append({"이름": f"항목{idx}", "값": item,
                             "설명": 설명})

    # 시부인대상 식: 항목1+항목2+... (항목 수만큼 동적 생성)
    항목식parts = [f"항목{i}" for i in range(1, len(items_for_limit) + 1)]
    시부인대상식 = "+".join(항목식parts) if 항목식parts else "0"

    # 전통시장등 추가한도 입력·단계 (연도별 대상 성격에 따라)
    # 2023·2024: 전통시장만, 비율 10% (법률 19936 부칙§35)
    # 2025: 전통시장+지역사랑상품권, 비율 20% (법률 21223 부칙§31)
    # 2026~2028: 전통시장+지역사랑+온누리, 비율 20% (법률 21612 부칙§4)
    # 지출이 0이어도 비율·금액을 넘긴다 — 서식 엑셀에서 지출액을 나중에 넣어도 한도 수식이 살아 있게
    if 시장적용:
        비율 = 시장비율
        계산식_입력.append({"이름": "전통시장등비율", "값": 비율,
                             "설명": f"전통시장등 추가한도 비율 — 조특법 제136조⑥, {시장부칙}"})
        계산식_입력.append({"이름": "전통시장등금액", "값": 전통시장등_총액,
                             "설명": f"전통시장등(적격 기업업무추진비 중 해당 연도 대상 성격) 지출 합계 — 조특법 제136조⑥"})

    실제기본한도 = 기본한도_중소 if sme else 기본한도_일반
    계산식: list[dict] = [
        {"이름": "기본한도", "식": "IF(중소기업여부,기본한도_중소,기본한도_일반)*월수/12",
         "값": int(실제기본한도 * months / 12),
         "설명": "IF(중소기업여부, 중소, 일반) 기본한도 × 월수/12"},
        {"이름": "수입금액일반한도", "식": f"수입구간1_비율*MIN(일반수입금액,수입구간1_한도)+수입구간2_비율*MAX(0,MIN(일반수입금액,수입구간2_한도)-수입구간1_한도)+수입구간3_비율*MAX(0,일반수입금액-수입구간2_한도)",
         "값": 수입금액일반한도, "설명": "일반 수입금액 구간별 비율 적용액 (3구간)"},
        {"이름": "수입금액합계한도", "식": f"수입구간1_비율*MIN(일반수입금액+특수관계수입금액,수입구간1_한도)+수입구간2_비율*MAX(0,MIN(일반수입금액+특수관계수입금액,수입구간2_한도)-수입구간1_한도)+수입구간3_비율*MAX(0,일반수입금액+특수관계수입금액-수입구간2_한도)",
         "값": 수입금액합계한도, "설명": "일반+특수관계 수입금액 구간별 비율 적용액 (3구간)"},
        {"이름": "수입금액한도", "식": "수입금액일반한도+(수입금액합계한도-수입금액일반한도)*0.1",
         "값": int(ent_일반한도 - 실제기본한도 * months / 12), "설명": "일반 한도 + (특수관계 − 일반) × 10% (영 제42조①)"},
        {"이름": "문화한도", "식": "MIN(문화금액,(기본한도+수입금액한도)*0.2)",
         "값": ent_문화한도, "설명": f"문화{_용어} min(문화비, (기본한도+수입금액한도) × 20%) — 조특법 제136조③"},
    ]
    if 시장적용 and 전통시장등_총액 > 0:
        비율 = 시장비율
        계산식.append({"이름": "전통시장한도", "식": f"MIN(전통시장등금액,(기본한도+수입금액한도)*{비율})",
                        "값": ent["전통시장한도"],
                        "설명": f"전통시장등 추가한도 min(전통시장등금액, (기본한도+수입금액한도) × {비율}) — 조특법 제136조⑥"})
    한도_식 = "기본한도+수입금액한도+문화한도" + ("+전통시장한도" if 시장적용 and 전통시장등_총액 > 0 else "")
    한도_설명 = "기본한도 + 수입금액한도 + 문화한도" + (" + 전통시장한도" if 시장적용 and 전통시장등_총액 > 0 else "")
    계산식.extend([
        {"이름": "한도", "식": 한도_식,
         "값": ent_한도, "설명": 한도_설명},
        {"이름": "시부인대상", "식": 시부인대상식,
         "값": si_bu_shin, "설명": "적격증빙 기업업무추진비 합계 (시부인 대상)"},
        {"이름": "한도초과", "식": "MAX(0,시부인대상-한도)",
         "값": ent_한도초과, "설명": "한도초과액 (시부인대상 − 한도, 0 미만 절사) — 기타사외유출"},
    ])

    # ── 세무조정 조립 ──
    # 루프의 settlements(사적사용 등)는 이미 collect 돼 있음 — 덮어쓰지 않고 추가만 한다.
    if no_receipt_total > 0:
        settlements.append({"구분": "증빙 없음", "조정": "손금불산입", "금액": no_receipt_total, "소득처분": "상여", "귀속": "대표자"})
    if no_qual_total > 0:
        settlements.append({"구분": "적격증빙 미수취", "조정": "손금불산입", "금액": no_qual_total, "소득처분": "기타사외유출"})
    if over_limit > 0:
        settlements.append({"구분": "한도초과", "조정": "손금불산입", "금액": over_limit, "소득처분": "기타사외유출"})

    # 전통시장등 추가한도 판단 (연도별)
    if 시장적용 and 전통시장등_총액 > 0:
        비율 = 시장비율
        대상설명 = "+".join(시장대상)
        부칙근거 = 시장부칙
        if year == 2025 and dd["regime"] is None:
            judgments.append({"항목": "전통시장등 비율(2025 사업연도)", "성격": "전통시장", "결론": "20% 적용 — 2025.12.31 시행 조문 본문은 100분의 10이지만, 2025.12.23 개정 법률 제21223호 부칙 제31조로 2026.1.1 이후 신고분부터 20%. 개정 전 기준(10%)이 필요하면 따로 계산",
                              "금액": 0, "근거": "조세특례제한법 제136조⑥, 법률 제21223호 부칙 제31조", "이유": "본문 시행본과 부칙 적용 시점이 달라 결과가 다르게 보일 수 있음"})
        judgments.append({"항목": "전통시장등 추가한도", "성격": "전통시장", "결론": f"{대상설명} 지출 {전통시장등_총액:,}원 → 추가한도 min({전통시장등_총액:,}, (기본한도+수입금액한도) {ent['일반한도']:,} × {비율}) = {ent['전통시장한도']:,}원 (조특법 제136조⑥, {부칙근거})",
                          "금액": 전통시장등_총액, "근거": "조세특례제한법 제136조⑥",
                          "이유": f"전통시장등 추가한도 대상 성격 합계 {전통시장등_총액:,}원 — (기본한도+수입금액한도) × {비율}과 지출액 중 작은 금액이 추가한도"})
    elif 시장적용:
        judgments.append({"항목": "전통시장등 추가한도", "성격": "전통시장", "결론": f"{year} 사업연도는 추가한도 적용 기간이나 전통시장등({'·'.join(시장대상)}) 지출이 없어 0원", "금액": 0,
                          "근거": "조세특례제한법 제136조⑥", "이유": "추가한도 대상 성격(" + "·".join(시장대상) + ") 지출 0"})
    else:
        judgments.append({"항목": "전통시장 추가한도", "성격": "전통시장", "결론": "전통시장 추가한도는 2024.1.1 이후 신고분부터 — 일반 한도로 처리", "금액": 0,
                          "근거": "조세특례제한법 제136조⑥",
                          "이유": "전통시장등 추가한도는 2024.1.1 이후 과세표준 신고분부터 적용(법률 제19936호 부칙 제35조) — 그 전 신고분 또는 2029 이후는 일반 기업업무추진비로 시부인"})
    if _대상밖:
        judgments.append({"항목": "전통시장등 추가한도 대상 밖", "성격": "·".join(_대상밖), "결론": f"{'·'.join(_대상밖)} 지출은 이 사업연도 추가한도 대상이 아님 — 일반 기업업무추진비로 시부인",
                          "금액": sum(_성격별합[k] for k in _대상밖), "근거": "조세특례제한법 제136조⑥, 법률 제21223호 부칙 제31조(지역사랑상품권: 2026.1.1. 이후 신고분)·제21612호 부칙 제4조(온누리상품권: 2026.5.12.이 속하는 사업연도 지출분)",
                          "이유": "대상 성격은 신고일·사업연도로 갈림" + ("" if dd["regime"] is not None else " — 사업연도 표(역년 가정)로 판정, 비역년이면 fy_start·fy_end·filing_date")})

    result = {"한도": limit, "한도초과": over_limit, "직부인_대표자상여": no_receipt_total + private_use_total, "직부인_기타사외유출": no_qual_total, "시부인_대상": si_bu_shin}
    # 지출이 0이어도 그 해 비율을 넘긴다 — 서식 엑셀에서 지출액을 나중에 넣어도 한도 수식이 살아 있게
    전통시장등비율 = 시장비율
    calc_dict = {"기본한도": ent["기본한도"], "수입금액한도": ent["수입금액한도"], "일반한도": ent["일반한도"],
               "문화한도": ent["문화한도"], "전통시장한도": ent["전통시장한도"],
               "시부인 대상": si_bu_shin, "직부인(증빙없음·심사비)": no_receipt_total + no_qual_total,
               "전통시장_지출": (전통시장_총액 if "전통시장" in 시장대상 else 0),
               "지역사랑상품권_지출": (지역사랑상품권_총액 if "지역사랑상품권" in 시장대상 else 0),
               "온누리상품권_지출": (온누리상품권_총액 if "온누리상품권" in 시장대상 else 0),
               "전통시장등비율": 전통시장등비율}
    근거_목록 = vocab.basis("기업업무추진비_적격수취", year)
    근거_문자열 = ", ".join(f"{조문[0]} {조문[1]} {조문[2]} {조문[3]}" if 조문[3] else f"{조문[0]} {조문[1]} {조문[2]}" for 조문 in 근거_목록)
    unified = _build_tax_adjustment_result(settlements, result, calc_dict)
    if ledger_total is not None:
        넘긴합계 = sum(int(it.get("금액", 0) or 0) for it in ledger if isinstance(it, dict))
        차이 = int(ledger_total) - 넘긴합계
        calc_dict["원장합계"] = int(ledger_total)
        calc_dict["원장합계_대조"] = "일치" if 차이 == 0 else "확인 필요"
        if 차이:
            judgments.append({"항목": "원장 합계 대조", "성격": "", "결론": f"확인 필요 — 원장 합계 {int(ledger_total):,}원 ≠ ledger 합계 {넘긴합계:,}원(차이 {차이:,}원)",
                              "금액": 차이, "근거": "", "이유": "원장 행을 옮기다 빠졌거나 직접 더하다 틀렸을 수 있음 — 원장 행을 한 줄씩 다시 넣어 확인"})
    extra = {}
    if dd["기준"]:
        extra["기준"] = dd["기준"]
    if 주의:
        extra["주의"] = 주의
    return _ok(unified, 근거_문자열, 세무조정=settlements, 판단=judgments, 계산=calc_dict,
               산식=f"기본한도 = 중소 {기본한도_중소:,}원·일반 {기본한도_일반:,}원 × 월수/12, 수입금액 한도 = 수입금액 구간별 비율을 적용한 금액(+ 특수관계 10%), 문화한도 = min(문화비, 일반한도 × 20%), 전통시장등한도 = min(전통시장등 지출, (기본한도+수입금액한도) × {시장비율}) [신고일 기준 대상·비율], 한도 = 기본 + 수입금액 + 문화 + 전통시장등, 한도초과 = 시부인 대상 − 한도",
               계산식_입력=계산식_입력, 계산식=계산식, **extra,
               **({"신고기한기준_결과": {"전통시장등_비율": dd["regime_due"]["비율"], "전통시장등_대상": list(dd["regime_due"]["대상"]), "부칙": dd["regime_due"]["부칙"],
                                         "안내": "신고기한 기준 금액은 filing_date를 비우고 다시 호출하면 나옴"}} if dd.get("regime_due") else {}))


# ───────── 끝에서 끝까지: 의제배당(잉여금 자본전입) ─────────
# 재원별 허용값·판단 규칙은 facts_vocab.json '의제배당_잉여금자본전입' 항목에서 함께 관리한다.
def _bonus_share_sources(year=None):
    """어휘 '의제배당_잉여금자본전입.판단.재원별'에서 (과세 제외 재원, 과세 대상 재원, Gross-up 비대상 과세 재원) — 코드 상수 없음 (Claude 10-13).
    year: 귀속연도(호출한 도구의 연도로 조회 — 2026-11-14부터. 없으면 오늘 연도, 모듈 로드 때 기본값용)"""
    by = vocab.rule("의제배당_잉여금자본전입", year or date.today().year)["재원별"]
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


@mcp.tool(annotations=CALC)
@_guard
def deemed_dividend_bonus_shares(
    year: YEAR,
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
  year — 사업연도(2016~2026).
  source — 재원(어휘 '의제배당_잉여금자본전입.판단.재원별' 키): 주식발행초과금·자본준비금·재평가적립금(과세 제외), 이익잉여금·자기주식처분이익·상환주식_주식발행초과금·자기주식소각이익_2년내(과세 대상), 재평가적립금_토지1%(과세 대상·Gross-up 비대상), 자기주식소각이익(과세 제외).
  capitalized_amount — 자본전입액(원).
  par_value — 액면가(원/주).
  shareholders — [{name, shares, self_stock?:bool}]: 무상증자 직전 보유주식수, 발행법인 자기주식은 self_stock=true.
  self_stock_allotment — '다른주주에게교부' | '미교부': 자기주식 몫 무상주를 다른 주주에게 교부했는지.
  shareholder_type — '법인' | '개인': 근거 조문(법인세법 제16조 / 소득세법 제17조)이 다름.
결과: 주주별 {배정주식수, 전입전지분율, 전입후지분율, 의제배당, 과세여부, 근거}, 전입후총주식수, 재원구분, 과세대상합계, 산식.
  재원 어휘에 없으면 'error' 반환(계산하지 않음).
  상환주식_주식발행초과금(이익잉여금으로 상환된 상환주식의 주식발행액면초과액)은 2024.2.29. 이후 자본에 전입하는 분부터 과세(법인세법 시행령 제12조제1항제5호, 2024.2.29. 부칙 제4조) — 그 전 전입분은 의제배당 아님.
  재평가적립금을 일부만 전입하면 1% 토지분은 전입액 × (1% 토지 재평가차액 ÷ 재평가차액 전체)로 나눠 넣을 것(법인세법 시행령 제12조제4항, 소득세법 시행령 제27조제5항)."""
    _e = _neg_err(("par_value", par_value, "1주당 액면가"),
                  *[(f"shareholders[{_i}].shares", _x.get("shares"), "보유 주식 수") for _i, _x in _rows(shareholders)])
    if _e:
        return _e
    source = source.strip()
    if source not in _NON_TAXABLE_SOURCES and source not in _TAXABLE_SOURCES and source not in _TAXABLE_SOURCES_GU_FALSE:
        return {"error": f"지원하지 않는 재원 '{source}' — facts_vocab.json '의제배당_잉여금자본전입.판단.재원별' 허용값 확인 필요",
                "허용값": {"과세 제외(의제배당 아님, 단 자기주식 미배정 시 지분율 상승분은 과세)": list(_NON_TAXABLE_SOURCES),
                           "과세 대상·Gross-up 대상": list(_TAXABLE_SOURCES),
                           "과세 대상·Gross-up 비대상": list(_TAXABLE_SOURCES_GU_FALSE)}}

    from fractions import Fraction

    _chk.need(par_value > 0, f"par_value={par_value} — 신주 1주의 액면금액(원)은 1 이상")
    taxable_source = source in _TAXABLE_SOURCES or source in _TAXABLE_SOURCES_GU_FALSE
    전입시기_주의 = None
    if source == "상환주식_주식발행초과금":
        # 법인세법 시행령 제12조①5호(2024.2.29. 신설), 부칙 제4조: 시행 이후 자본에 전입하는 경우부터 (Claude 11-11, 연도 점검)
        if capitalized_on is not None:
            try:
                과세시기 = date.fromisoformat(capitalized_on) >= date(2024, 2, 29)
            except ValueError:
                return {"error": f"capitalized_on='{capitalized_on}' — YYYY-MM-DD 형식", "허용값": {"capitalized_on": "YYYY-MM-DD"}}
        elif year == 2024:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["상환주식_주식발행초과금은 2024.2.29. 이후 전입분부터 과세 — year=2024이면 capitalized_on(자본전입일)이 필요"],
                    "허용값": {"capitalized_on": "YYYY-MM-DD"}}
        else:
            과세시기 = year >= 2025
        if not 과세시기:
            taxable_source = False
            전입시기_주의 = "상환주식 주식발행초과금의 자본전입은 2024.2.29. 이후 전입분부터 의제배당(법인세법 시행령 제12조①5호, 2024.2.29. 부칙 제4조) — 이 전입은 그 전이라 의제배당 아님"
    total_pre = sum(int(h["shares"]) for h in shareholders)
    n_new = int(capitalized_amount / par_value)  # 신주 총수

    # 자기주식·배정 (Claude 10-13 재작성 — CodeSolar 지적: 미교부 시 자기주식 배정 0, 교부 시 단주 누락)
    self_idx = {i for i, h in enumerate(shareholders) if h.get("self_stock")}
    self_stock_shares = sum(int(shareholders[i]["shares"]) for i in self_idx)
    others = [i for i in range(len(shareholders)) if i not in self_idx]
    other_total = sum(int(shareholders[i]["shares"]) for i in others)

    def _largest_remainder(pool, idxs, denom):
        """idxs 주주에게 pool 주를 보유주식 비례로 정수 배정(큰 나머지 순, 합계 = pool)."""
        exact = {i: Fraction(int(shareholders[i]["shares"]) * pool, denom) for i in idxs}
        base = {i: int(exact[i]) for i in idxs}
        left = pool - sum(base.values())
        for i in sorted(idxs, key=lambda i: (-(exact[i] - base[i]), shareholders[i]["name"]))[:left]:
            base[i] += 1
        return base

    if self_stock_shares > 0 and self_stock_allotment == "미교부":
        # 자기주식 몫은 발행하지 않음: 다른 주주는 전체 주식 기준 비례분만 (합계 = 신주 − 자기주식 몫)
        allot = _largest_remainder(n_new - (self_stock_shares * n_new) // total_pre, others, other_total) if others else {}
    elif self_stock_shares > 0:
        # 자기주식 몫까지 다른 주주에게 교부: 신주 전부를 다른 주주끼리 보유 비례로
        allot = _largest_remainder(n_new, others, other_total) if others else {}
    else:
        allot = _largest_remainder(n_new, list(range(len(shareholders))), total_pre)
    for i in self_idx:
        allot[i] = 0
    n_issued_to_others = sum(allot.values())
    total_post = total_pre + n_issued_to_others
    allotments = [{"index": i, "name": h["name"], "shares": int(h["shares"]), "proportion": int(h["shares"]) / total_pre,
                   "BaseAllot": allot.get(i, 0), "self_stock": i in self_idx} for i, h in enumerate(shareholders)]

    # 전입 전·후 지분율 및 의제배당 계산
    result_list = []
    taxable_total = 0
    for a in allotments:
        name = a["name"]
        allot = a["BaseAllot"]
        prop_pre = a["proportion"]
        prop_post = (a["shares"] + allot) / total_post if total_post > 0 else 0

        deemed_div = 0
        taxable = False
        if taxable_source:
            deemed_div = allot * par_value  # 받은 주식 수 × 액면가
            taxable = True
        else:
            # 과세 제외 재원 + 자기주식 존재 + 다른주주에게교부/미교부 →
            # 다른 주주의 지분율 상승분에 대해 의제배당 과세 (법인세법 제16조①3호 / 소득세법 제17조②5호)
            if self_stock_shares > 0 and not a["self_stock"]:
                # share_val = (전입후지분율 − 전입전지분율) × total_post × par_value
                #           = [(shares+allot)/total_post − shares/total_pre] × total_post × par_value
                #           = par_value × [(shares+allot)×total_pre − shares×total_post] ÷ total_pre  (정수 계산)
                shift_num = (a["shares"] + allot) * total_pre - a["shares"] * total_post
                share_val = (par_value * shift_num) // total_pre
                if share_val > 0:
                    deemed_div += share_val
                    taxable = True

        taxable_total += deemed_div

        basis = _income_basis("주식발행초과금" if 전입시기_주의 else source, shareholder_type, taxable)
        if shareholder_type == "개인" and source in _TAXABLE_SOURCES_GU_FALSE:
            basis = basis + " — Gross-up 비대상(소득세법 제17조③)"
        result_list.append({
            "name": name,
            "의제배당": deemed_div,                # 답은 이 값. 지분율은 참고(지분율 차이로 다시 계산하지 않도록)
            "배정주식수": allot,
            "전입전지분율": round(prop_pre * 100, 4),
            "전입후지분율": round(prop_post * 100, 4),
            "과세여부": "과세" if taxable else "의제배당 아님",
            "근거": basis,
        })

    # 산식 문자열
    if taxable_source:
        calc_formula = (f"신주 총수 = 자본전입액 ÷ 액면가 = {capitalized_amount:,} ÷ {par_value} = {n_new:,}주; "
                        f"각 주주 배정 = 신주 총수 × 지분율(자기주식 포함 총 {total_pre:,}주 기준); "
                        f"자기주식 몫 {'발행 후 다른 주주에게 교부' if self_stock_allotment == '다른주주에게교부' else '미발행'}; "
                        f"의제배당 = 배정주식수 × 액면가 (재원 {source} = 과세 대상, 법인세법 제16조①2호 / 소득세법 제17조②2호)")
    else:
        if self_stock_shares > 0:
            calc_formula = (f"신주 총수 = {capitalized_amount:,} ÷ {par_value} = {n_new:,}주; "
                            f"자기주식 {self_stock_shares:,}주 {'미발행(미교부)' if self_stock_allotment == '미교부' else '발행 후 다른 주주에게 교부(다른주주에게교부)'}; "
                            f"발행 총수 = {n_issued_to_others:,}주; "
                            f"전입 후 총 주식수(자기주식 {'제외' if self_stock_allotment == '미교부' else '포함'}) = {total_post:,}주; "
                            f"각 주주 의제배당 = (전입 후 지분율 − 전입 전 지분율) × 전입 후 총 주식수{('(자기주식 제외)' if self_stock_allotment == '미교부' else '')} × 액면가 "
                            f"(법인세법 제16조①3호 / 소득세법 제17조②5호, 영 제14조①1호가목 — 액면가액)")
        else:
            if source in ("합병차익", "분할차익"):
                calc_formula = (f"신주 총수 = {capitalized_amount:,} ÷ {par_value} = {n_new:,}주; "
                                f"재원 {source} = 과세 제외(자본준비금과 같은 과세 제외 재원) → 의제배당 없음; "
                                f"자기주식 없음 → 지분율 상승분 없음 → 전원 의제배당 0; "
                                f"※ 합병·분할차익의 과세 부분은 별도 확인(상법·합병 세법에 따라 과세 여부가 달라질 수 있음)")
            elif source in ("주식의포괄적교환차익", "주식의포괄적이전차익"):
                calc_formula = (f"신주 총수 = {capitalized_amount:,} ÷ {par_value} = {n_new:,}주; "
                                f"재원 {source} = 과세 제외(자본준비금과 같은 과세 제외 재원) → 의제배당 없음; "
                                f"자기주식 없음 → 지분율 상승분 없음 → 전원 의제배당 0")
            else:
                calc_formula = (f"신주 총수 = {capitalized_amount:,} ÷ {par_value} = {n_new:,}주; "
                                f"재원 {source} = 과세 제외(주식발행초과금·자본준비금·재평가적립금) → 의제배당 없음; "
                                f"자기주식 없음 → 지분율 상승분 없음 → 전원 의제배당 0")

    result = {
        "주주별_의제배당": {r["name"]: r["의제배당"] for r in result_list},   # 요약: 이 숫자가 각 주주의 의제배당(원). 두 사례 비교는 이 값끼리 뺄 것
        "주주별": result_list,
        "전입후총주식수": total_post,
        "재원구분": "과세 대상" if taxable_source else "과세 제외",
        "과세대상합계": taxable_total,
        "산식": calc_formula,
    }
    if 전입시기_주의:
        return _ok(result, _income_basis("주식발행초과금", shareholder_type, False), 주의=[전입시기_주의])
    return _ok(result, _income_basis(source, shareholder_type, taxable_source))


def _직장공제회_원천(amt: int, 납입연수, year: int) -> str:
    """직장공제회 초과반환금 원천징수 설명 — 기본세율 연분연승(소득세법 제129조①1호다목, 제63조①).
    납입연수가 없으면 금액을 내지 않고 계산 방법만 적는다."""
    방법 = "분리과세(제14조③3호), 원천징수는 기본세율(제129조①1호다목) 연분연승(제63조①): (초과반환금 − 40% − 납입연수공제) ÷ 납입연수 × 기본세율 × 납입연수"
    if 납입연수 is None:
        return 방법 + " — 납입연수(contribution_years) 입력 시 세액 계산, 금융소득 합계·합산액 모두 제외"
    if isinstance(납입연수, bool) or not isinstance(납입연수, (int, float)) or 납입연수 < 0 or (납입연수 >= 1 and 납입연수 != int(납입연수)):
        return 방법 + f" — contribution_years={납입연수!r}: 납입연수는 정수 연수로 입력(1년 미만은 1년), 세액 미계산, 금융소득 합계·합산액 모두 제외"
    n = max(1, int(납입연수))   # 1년 미만은 1년(제63조①)
    if n <= 5:
        연수공제 = 300_000 * n
    elif n <= 10:
        연수공제 = 1_500_000 + 500_000 * (n - 5)
    elif n <= 20:
        연수공제 = 4_000_000 + 800_000 * (n - 10)
    else:
        연수공제 = 12_000_000 + 1_200_000 * (n - 20)
    과표 = max(0, amt - _floor_won(amt, 0.4) - 연수공제)
    연평균 = 과표 // n
    세액 = I.income_tax(연평균, year) * n
    return (방법 + f" — 납입연수 {n}년: ({amt:,} − {_floor_won(amt, 0.4):,} − {연수공제:,}) ÷ {n} = {연평균:,}원,"
            f" 기본세율 세액 {I.income_tax(연평균, year):,}원 × {n} = 산출세액 {세액:,}원, 금융소득 합계·합산액 모두 제외")


# 조세특례제한법 제104조의27제2항 특례배당소득 세율표(법률 제21223호 신설, 2026.9.18. 시행본 MST 284389 원문 대조 2026-11-14)
_HIGH_DIV_BRACKETS = ((20_000_000, 0, 0.14, 0), (300_000_000, 2_800_000, 0.20, 20_000_000),
                      (5_000_000_000, 58_800_000, 0.25, 300_000_000), (None, 1_233_800_000, 0.30, 5_000_000_000))


def _high_dividend_tax(x: int) -> int:
    for upper, base, r, over in _HIGH_DIV_BRACKETS:
        if upper is None or x <= upper:
            return base + _trunc_won(x - over, r)


def _high_dividend_formula(x: int) -> str:
    for upper, base, r, over in _HIGH_DIV_BRACKETS:
        if upper is None or x <= upper:
            return (f"{x:,} × {r:.0%}" if not base else f"{base:,} + ({x:,} − {over:,}) × {r:.0%}") + f" = {_high_dividend_tax(x):,}원"


@mcp.tool(annotations=CALC)
@_guard
def financial_income_aggregate(year: YEAR,
                               items: Annotated[list, Field(description="금융소득 항목 [{kind, amount, withheld?, ...}]. "
                                   "kind: 예금이자·비영업대금이익·소비대차전환이자·외상매출금지급기일연장이자·저축성보험차익·투자신탁환매이익·파생결합사채이익·장내파생상품이익·"
                                   "상장법인현금배당·비상장법인현금배당·의제배당_잉여금자본전입·인정배당·의제배당_감자·재평가적립금감액배당·자본준비금감액배당·고배당기업배당·출자공동사업자배당·외국법인배당·환매조건부매매차익·법원보증금이자·비실명이자·비실명배당·직장공제회초과반환금·통합발행채권할인액·손해배상법정이자·공익신탁이익. "
                                   "비실명이자·비실명배당: 실지명의 미확인 소득(제129조제2항제2호, 분리과세·합계 제외), real_name_act=true면 금융실명법 제5조 세율. "
                                   "withheld=false: 국내에서 원천징수되지 않은 이자·배당(개인 간 대여 이자, 국외 배당)은 2천만원 이하여도 종합과세(제14조제3항제6호), 기본 true. "
                                   "의제배당_잉여금자본전입은 source 필수 — 이익잉여금·자기주식처분이익·상환주식_주식발행초과금·자기주식소각이익_2년내(과세) / 주식발행초과금·자본준비금·재평가적립금·합병차익·분할차익·주식의포괄적교환차익·주식의포괄적이전차익·자기주식소각이익(과세 제외) / 재평가적립금_토지1%. "
                                   "투자신탁환매이익은 components 필수 — [{asset, gain}] 목록, asset이 '상장주식'인 손익만 빼고 나머지(채권·비상장주식·배당·이자 등 아무 이름)는 합산, 손실은 음수. "
                                   "예: {kind:'투자신탁환매이익', amount:18000000, components:[{asset:'상장주식', gain:3000000}, {asset:'배당', gain:15000000}]}. "
                                   "직장공제회초과반환금은 contribution_years(납입연수)를 주면 연분연승 세액까지. "
                                   "paid_date(YYYY-MM-DD, 선택): 배당 가산율·Gross-up 제외(2025.1.1. 이후 취득·지급분)·비실명 세율을 지급일로 정함 — 없으면 귀속연도 안 지급으로 봄")]) -> dict:
    """Financial income global taxation: interest and dividend aggregation and gross-up (금융소득 종합과세).
    종합소득 합산 금융소득(이자·배당)과 Gross-up 계산(소득세법 제14·16·17·56조).
    언제: 종합소득세 신고에서 금융소득 종합과세 대상 여부와 배당가산(Gross-up)액을 계산할 때.
    입력: 귀속연도(2016~2026) → year, 금융소득 항목 목록 [{kind, amount, ...}] → items.
      kind 허용값(어휘 기반, 별칭 포함):
        · 예금이자 / 비영업대금이익 / 소비대차전환이자(거래 대금이 소비대차로 바뀐 뒤의 이자)
        · 외상매출금지급기일연장이자 — 지급기일 연장 대가(사업소득)
        · 저축성보험차익 — 만기·해지 보험금 − 납입보험료
        · 투자신탁환매이익 / 파생결합사채이익 / 장내파생상품이익(양도소득)
        · 상장법인현금배당·비상장법인현금배당·인정배당 — Gross-up 대상(paid_date로 지급일 가산율)
        · 의제배당_잉여금자본전입 — 무상주(재원 source)
        · 의제배당_감자 — 감자 의제배당(2025.1.1. 이후 취득분 중 법인세 미과세는 corp_tax_paid=false → Gross-up 제외)
        · 재평가적립금감액배당·자본준비금감액배당 — 제17조제3항제6호·제7호(2025.1.1. 이후 지급분 Gross-up 제외, paid_date)
        · 고배당기업배당 — 조특법 제104조의27(2026.1.1. 이후 받는 배당, 법률 제21223호 부칙 제23조): separate_election=true면 특례배당소득을 종합과세표준·Gross-up에서 빼고 분리 산출세액(2천만 이하 14%, 3억 이하 280만+20%, 50억 이하 5,880만+25%, 초과 123,380만+30%), false면 일반 상장배당. 2천만원 기준금액 판정 포함 여부는 근거 없음(해석례 없음)이라 두 경우를 함께 보여줌
        · 출자공동사업자배당 — 무조건 종합과세, 2천만원 판정 제외, 원천 25%
        · 외국법인배당·환매조건부매매차익 — 조건부 종합과세
        · 법원보증금이자·비실명이자·비실명배당(paid_date로 지급일 세율)·직장공제회초과반환금 — 분리과세, 합계 제외
        · 손해배상법정이자(기타소득)·공익신탁이익(비과세)·통합발행채권할인액 — 합계 제외
    결과: 판단(항목별 이자/배당/제외·Gross-up 대상 여부)·결과(이자소득금액·배당소득금액·합산액)·계산(중간값). 금융소득 종합과세·배당가산."""

    # 어휘의 항목 이름과 다른 흔한 표기를 정식 이름으로 해결(예: 장내파생상품→장내파생상품이익)
    _kind_별칭 = {"장내파생상품": "장내파생상품이익",
                 # 평소 말(처음 쓰는 사람 점검 2026-10-30): 내국법인 현금배당은 상장·비상장 계산이 같아 상장으로 둠, 이자는 예금이자로
                 "배당": "상장법인현금배당", "배당금": "상장법인현금배당", "현금배당": "상장법인현금배당", "배당소득": "상장법인현금배당", "주식배당금": "상장법인현금배당",
                 "이자": "예금이자", "이자소득": "예금이자", "은행이자": "예금이자", "적금이자": "예금이자", "예금 이자": "예금이자"}
    _해석 = []
    for it in items:
        k = it.get("kind", "")
        if k in _kind_별칭:
            it["kind"] = _kind_별칭[k]
            _해석.append(f"kind '{k}' → '{it['kind']}'" + ("(내국법인 현금배당은 상장·비상장 계산이 같음)" if it["kind"] == "상장법인현금배당" else ""))

    _extra = [f"항목 {i+1}(저축성보험차익): 계약 {year - int(it.get('contract_year'))}년 유지 — 비과세 요건(시행령 제25조: 납입 한도·월적립식 등) 충족 여부를 'exempt_conditions_met'(true/false)로 입력 필요"
              for i, it in enumerate(items or []) if isinstance(it, dict) and it.get("kind") == "저축성보험차익" and it.get("contract_year")
              and year - int(it.get("contract_year")) >= 10 and it.get("exempt_conditions_met") is None]
    _excl = tuple(k for k, v in vocab.rule("의제배당_잉여금자본전입", year)["재원별"].items() if v == "의제배당 아님")
    _extra += [f"항목 {i+1}(의제배당_잉여금자본전입, {it.get('source')}): 과세 제외 재원이라 무상주 자체는 의제배당이 아니지만, 법인이 자기주식을 보유해 다른 주주의 지분율이 오른 부분은 의제배당(소득세법 제17조②5호, Gross-up 비대상) — 그 금액을 'self_stock_shift'로 입력 필요(없으면 0)"
               for i, it in enumerate(items or []) if isinstance(it, dict) and it.get("kind") == "의제배당_잉여금자본전입"
               and it.get("source") in _excl and it.get("self_stock_shift") is None]   # 과세 제외 재원이면 자기주식 미배정 상승분이 빠지지 않도록
    _v = _validate_items(items, "kind", _specs_from_vocab("financial_income_aggregate", "kind"), extra=_extra)
    if _v: return _v

    # Gross-up 가산율은 어휘에서 가져온다(연도별)
    배당_규칙 = vocab.rule("상장법인현금배당", year)
    rate = 배당_규칙.get("Gross-up가산율", 0.1)
    # 가산율은 지급일 기준(소득세법 제17조③: 법률 제19933호 부칙 제14조 — 2024.1.1. 이후 지급분 10%, 법률 제21221호 부칙 — 2027.1.1. 이후 지급분 11%).
    # 항목에 paid_date가 있으면 그 날짜로, 없으면 귀속연도 안에 지급한 것으로 보고 연도 가산율(어휘)을 쓴다.
    def _gu_rate_on(paid):
        if not paid:
            return rate, None
        d = date.fromisoformat(str(paid))
        return vocab.rule_on("상장법인현금배당", int(d.strftime("%Y%m%d"))).get("Gross-up가산율", rate), d
    gu_by_rate: dict[float, int] = {}
    cur_rate = rate
    cur_pd = None
    지급일_주의: list[str] = []
    판단, inc, div_n, div_g, exc = [], 0, 0, 0, 0
    항목별: list[dict] = []  # 계산.항목별용: [{항목, 금액, 구분}]

    특례배당 = 0        # 조특법 제104조의27 특례배당소득(합산배제 신청분) — 종합소득과세표준 밖, 분리 산출세액
    미원천 = 0          # 국내에서 원천징수되지 않은 이자·배당 — 2천만원 이하여도 종합과세(제14조③6호)
    미원천_이자 = 0
    cur_withheld = True

    def add(항목, 구분, 금액, 근거, 이유, gu=None):
        nonlocal inc, div_n, div_g, exc, 미원천, 미원천_이자, cur_rate
        if 구분 == "배당" and gu and cur_pd is not None and cur_pd.year != year and cur_rate != rate:
            지급일_주의.append(f"{항목} {금액:,}원: 귀속연도 {year}년이지만 지급일 {cur_pd} — 가산율 {cur_rate:.0%}(지급일 기준, 소득세법 제17조③ 개정 부칙)")
        if 구분 in ("이자", "배당") and not cur_withheld and 항목 != "출자공동사업자배당":
            미원천 += 금액
            if 구분 == "이자":
                미원천_이자 += 금액
            이유 = 이유 + " / 원천징수되지 않음 — 2천만원 이하여도 종합과세(소득세법 제14조③6호)"
        if 구분 == "이자": inc += 금액
        elif 구분 == "배당" and gu:
            div_g += 금액
            gu_by_rate[cur_rate] = gu_by_rate.get(cur_rate, 0) + 금액
        elif 구분 == "배당": div_n += 금액
        else: exc += 금액
        결론 = {"이자": "이자소득", "배당": "배당소득(Gross-up 대상)" if gu else "배당소득(Gross-up 비대상)"}.get(구분, "금융소득 제외")
        판단.append({"항목": 항목, "결론": 결론, "금액": 금액, "근거": 근거, "이유": 이유})
        # 계산.항목별용 세부 구분 결정
        if 구분 == "이자":
            세부구분 = "이자"
        elif 구분 == "배당":
            if 항목 == "출자공동사업자배당":
                세부구분 = "출자공동"
            elif gu:
                세부구분 = "GU대상"
            else:
                세부구분 = "GU비대상"
        else:
            세부구분 = "제외"
        항목별.append({"항목": 항목, "금액": 금액, "구분": 세부구분})

    for it in items:
        k, amt = it.get("kind", ""), int(it.get("amount", 0))
        cur_withheld = it.get("withheld", True) is not False
        try:
            cur_rate, _pd = _gu_rate_on(it.get("paid_date"))
        except ValueError:
            raise ValueError(f"paid_date={it.get('paid_date')!r} — 지급일을 YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-04-30)")
        cur_pd = _pd
        _규칙_지급일 = (lambda n: vocab.rule_on(n, int(_pd.strftime("%Y%m%d")))) if _pd else (lambda n: vocab.rule(n, year))
        if k == "예금이자":
            add(k, "이자", amt, "소득세법 제16조①1호", "국내 예금 이자")
        elif k in ("비영업대금이익", "소비대차전환이자"):
            add(k, "이자", amt, "소득세법 제16조①11호, 시행령 제26조③", "금전 대여 이익 — 외상매출금이 소비대차로 전환된 이자 포함")
        elif k == "외상매출금지급기일연장이자":
            add(k, "제외", amt, "소득세법 시행령 제26조③", "물품 대금 지급기일 연장 이자는 사업소득(금융소득 아님)")
        elif k == "장내파생상품이익":
            add(k, "제외", amt, "소득세법 제94조①5호", "파생상품 거래 이익은 양도소득")
        elif k == "저축성보험차익":
            gain = int(it.get("payout", amt)) - int(it.get("premium", 0))
            held = year - int(it.get("contract_year", year))
            if held >= 10 and it.get("exempt_conditions_met") is True:
                add(k, "제외", max(gain, 0), "소득세법 제16조①9호, 시행령 제25조①", f"계약 {held}년 유지 + 비과세 요건(납입 한도 등) 충족 — 비과세")
            elif it.get("annuity"):
                add(k, "제외", max(gain, 0), "소득세법 제16조①9호, 시행령 제25조", "비과세 요건 연금형 — 과세 제외(요건 충족 전제)")
            else:
                add(k, "이자", max(gain, 0), "소득세법 제16조①9호, 시행령 제25조", f"만기보험금 − 납입보험료 = {gain:,}원(10년 미만 등 비과세 요건 미충족)")
        elif k == "투자신탁환매이익":
            comps = it.get("components") or []
            if comps and not (isinstance(comps, list) and all(isinstance(c, dict) for c in comps)):   # dict 형태 components는 크래시 대신 형식 안내
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"항목({k}): 'components'는 [{{'asset': '상장주식'|'채권'|'비상장주식'|…, 'gain': 원(손실은 음수)}}] 목록이어야 함 — 집합투자기구 이익 중 상장주식 양도차익은 제외(소득세법 시행령 제26조의2④)"],
                        "예시": {"kind": "투자신탁환매이익", "amount": 12000000, "components": [{"asset": "상장주식", "gain": 10000000}, {"asset": "채권", "gain": -3000000}, {"asset": "비상장주식", "gain": 5000000}]}}
            net = sum(int(c.get("gain", 0)) for c in comps if c.get("asset") != "상장주식") if comps else amt
            add(k, "배당", max(net, 0), "소득세법 제17조①5호, 시행령 제26조의2", "상장주식 양도·평가 손익 제외, 나머지 손익 통산", gu=False)
        elif k == "파생결합사채이익":
            add(k, "배당", amt, "소득세법 제17조①5호의2", "파생결합사채 이익 — 배당소득, Gross-up 비대상", gu=False)
        elif k in ("상장법인현금배당", "비상장법인현금배당"):
            add(k, "배당", amt, "소득세법 제17조①1호, 제56조", "내국법인 이익배당 — 법인세 과세 재원, Gross-up 대상", gu=True)
        elif k == "인정배당":
            add(k, "배당", amt, "소득세법 제17조①4호, 제56조", "법인세법상 배당 소득처분 — Gross-up 대상", gu=True)
        elif k in ("의제배당_감자", "재평가적립금감액배당", "자본준비금감액배당"):
            # 제17조③1호·6호·7호(2024.12.31. 신설) — 법률 제20615호 부칙: 2025.1.1. 이후 자본의 감소 또는 재평가적립금·자본준비금의 감액으로
            # 취득하거나 지급받는 소득분부터 Gross-up 제외. paid_date = 취득·지급일(없으면 귀속연도 안에 취득·지급한 것으로 봄)
            _r = _규칙_지급일(k)
            _기준 = f"취득·지급일 {_pd}" if _pd else f"{year}년 귀속(취득·지급일 미입력)"
            if k == "의제배당_감자":
                if _r.get("Gross-up_제외_법인세미과세"):
                    if it.get("corp_tax_paid") is None:
                        return {"error": "입력 확인 필요 — 계산하지 않음",
                                "문제": [f"의제배당_감자 {amt:,}원({_기준}): 2025.1.1. 이후 자본의 감소로 취득한 의제배당은 법인의 소득에 법인세가 과세되지 않은 배당이면 Gross-up 제외(소득세법 제17조③1호) — corp_tax_paid(감자 재원에 법인세가 과세됐는지 true/false) 입력 필요"]}
                    if it["corp_tax_paid"] is False:
                        add(k, "배당", amt, "소득세법 제17조②1호, 제17조③1호(법률 제20615호 부칙)", f"자본 감소 의제배당 중 법인세가 과세되지 않은 배당 — Gross-up 제외({_기준}, 2025.1.1. 이후분)", gu=False)
                    else:
                        add(k, "배당", amt, "소득세법 제17조②1호, 제56조", f"자본 감소 의제배당 — 법인세 과세 재원이라 Gross-up 대상({_기준})", gu=True)
                else:
                    add(k, "배당", amt, "소득세법 제17조②1호, 제56조", f"자본 감소 의제배당 — Gross-up 대상({_기준}: 2024.12.31. 이전분은 제17조③에 제외 사유 없음)", gu=True)
            else:
                _호 = "6호" if k == "재평가적립금감액배당" else "7호"
                _뜻 = "자산재평가법 제28조② 위반 재평가적립금 감액 배당" if _호 == "6호" else "법인세법 제18조8호나목·다목 자본준비금 감액 배당"
                if _r.get("Gross-up") is False:
                    add(k, "배당", amt, f"소득세법 제17조①1호, 제17조③{_호}(법률 제20615호 부칙)", f"{_뜻} — Gross-up 제외({_기준}, 2025.1.1. 이후분)", gu=False)
                else:
                    add(k, "배당", amt, "소득세법 제17조①1호, 제56조", f"{_뜻} — {_기준}: 2024.12.31. 이전분은 제17조③에 제외 사유가 없어 Gross-up 대상으로 계산(당시 과세·가산 여부는 해석 확인)", gu=True)
            if not _pd and year == 2024:
                지급일_주의.append(f"{k} {amt:,}원: 2025.1.1. 이후 취득·지급분부터 Gross-up 제외(법률 제20615호 부칙) — 2024년 귀속이지만 2025년에 취득·지급했다면 paid_date를 넣어 다시 계산")
        elif k == "고배당기업배당":
            _r = _규칙_지급일(k)
            if _r.get("특례대상") and it.get("separate_election") is False:
                add(k, "배당", amt, "소득세법 제17조①1호, 제56조", "고배당기업 배당이지만 분리과세 특례를 신청하지 않음 — 일반 상장법인 배당으로 계산(Gross-up 대상)", gu=True)
                지급일_주의.append(f"{k} {amt:,}원: 조세특례제한법 제104조의27 특례 미신청으로 보고 일반 배당으로 계산 — 신청하면 separate_election=true로 분리 산출세액 계산")
            elif _r.get("특례대상") and it.get("separate_election") is True:
                # 조특법 제104조의27①: 특례배당소득은 종합소득과세표준에 합산하지 않음, ②: 따로 세율표로 산출세액, ③: 합산배제 신청.
                # 특례배당소득 = 금전으로 받은 금액(조특령 제104조의24①) — amount에 금전 배당액을 넣는 것으로 봄.
                특례배당 += amt
                _기준 = f"지급일 {_pd}" if _pd else f"{year}년 귀속(지급일 미입력 — 귀속연도 안에 받은 것으로 봄)"
                판단.append({"항목": k, "결론": "특례배당소득 — 종합소득과세표준·Gross-up·배당세액공제에서 제외, 분리 산출세액", "금액": amt,
                           "근거": "조세특례제한법 제104조의27제1항·제2항·제3항, 법률 제21223호 부칙 제23조",
                           "이유": f"2026.1.1. 이후 받은 고배당기업 배당({_기준})을 합산배제 신청"})
                항목별.append({"항목": k, "금액": amt, "구분": "특례분리"})
                if _pd and _pd >= date(2029, 1, 1):
                    지급일_주의.append(f"{k} {amt:,}원: 특례는 '2028년 12월 31일이 속하는 사업연도까지 발생하는 배당소득'(제104조의27제1항) — 지급일 {_pd}이면 발생 사업연도를 확인")
            else:
                if _r.get("특례대상"):
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"고배당기업배당 {amt:,}원({'지급일 ' + str(_pd) if _pd else str(year) + '년 귀속'}): 조세특례제한법 제104조의27제3항 합산배제 신청 여부 — separate_election(true/false) 입력 필요"],
                            "안내": "신청했으면 separate_election=true(분리 산출세액 14·20·25·30%), 신청하지 않았으면 false(일반 상장법인 배당, Gross-up 대상)."}
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"고배당기업배당 {amt:,}원({'지급일 ' + str(_pd) if _pd else str(year) + '년 귀속'}): {_r.get('미지원', '조세특례제한법 제104조의27 특례 미지원')}"],
                        "안내": "2025.12.31.까지 받은 배당에는 제104조의27(2025.12.23. 신설, 법률 제21223호 부칙 제23조: 2026.1.1. 이후 받는 배당부터) 특례가 없음 — 상장법인현금배당으로 입력."}
        elif k == "의제배당_잉여금자본전입":
            src, shift = it.get("source", ""), int(it.get("self_stock_shift", 0))
            _non, _tax, _gu_false = _bonus_share_sources(year)
            if src in _non:
                add(f"{k}({src})", "제외", amt - shift, "소득세법 제17조②2호 단서, 시행령 제27조④", "과세되지 않는 자본잉여금 전입 — 의제배당 아님")
                if shift:
                    add(f"{k}({src}) 자기주식 미배정 지분율 상승분", "배당", shift, "소득세법 제17조②5호", "자기주식 몫 미배정으로 다른 주주 지분 증가 — 의제배당, Gross-up 비대상", gu=False)
            elif src in _gu_false and src != "재평가적립금_토지1%":
                add(f"{k}({src})", "배당", amt - shift, "소득세법 제17조②2호, 제17조③", f"{src} 자본전입 — 의제배당, Gross-up 제외(제17조③)", gu=False)
                if shift:
                    add(f"{k}({src}) 자기주식 미배정 지분율 상승분", "배당", shift, "소득세법 제17조②5호", "자기주식 몫 미배정으로 다른 주주 지분 증가 — 의제배당, Gross-up 비대상", gu=False)
            elif src == "재평가적립금_토지1%":
                add(f"{k}({src})", "배당", amt - shift, "소득세법 제17조②2호 나목, 제56조", "토지 재평가차액(재평가세 1%) 자본전입 — 의제배당, Gross-up 제외(소득세법 제17조③)", gu=False)
                if shift:
                    add(f"{k}({src}) 자기주식 미배정 지분율 상승분", "배당", shift, "소득세법 제17조②5호", "자기주식 몫 미배정으로 다른 주주 지분 증가 — 의제배당, Gross-up 비대상", gu=False)
            else:
                add(f"{k}({src})", "배당", amt - shift, "소득세법 제17조②2호, 제56조", f"{src} 자본전입 — 의제배당, 법인세 과세 재원이라 Gross-up 대상", gu=True)
                if shift:
                    add(f"{k}({src}) 자기주식 미배정 지분율 상승분", "배당", shift, "소득세법 제17조②5호", "자기주식 몫 미배정으로 다른 주주 지분 증가 — 의제배당, Gross-up 비대상", gu=False)
        elif k == "출자공동사업자배당":
            wr = vocab.rule("출자공동사업자배당", year)
            wr_rate = wr.get("원천징수세율", 0.25)
            add(k, "배당", amt, "소득세법 제17조①8호, 제14조③6호 괄호, 제129조①2호가목", f"무조건 종합과세 — 2천만원 이하라도 합산액에 포함, 원천징수 {wr_rate * 100:.0f}%(제129조①2호가목), Gross-up 비대상", gu=False)
        elif k == "외국법인배당":
            add(k, "배당", amt, "소득세법 제17조①6호, 제14조③6호", "외국법인 배당 — 조건부 종합과세, Gross-up 비대상(법인세 과세 재원 아님)")
        elif k == "환매조건부매매차익":
            add(k, "이자", amt, "소득세법 제16조①8호", "환매조건부매매(RP) 차익 — 이자소득, 조건부 종합과세")
        elif k == "법원보증금이자":
            원천율 = vocab.rule("법원보증금이자", year).get("원천징수세율", 0.14)
            원천징수세액 = _trunc_won(amt, 원천율)
            add(k, "제외", amt, "소득세법 제129조②1호, 제14조③3호", f"민사집행법상 법원 보증금·경락대금 이자 — 원천징수 {원천율 * 100:.0f}%(제129조②1호) {원천징수세액:,}원으로 분리과세, 금융소득 합계·합산액 모두 제외")
        elif k in ("비실명이자", "비실명배당"):
            # 원천징수세율은 지급분 기준(법률 제15225호·제16104호 적용례, 제19196호 경과조치 '시행 전에 지급한 … 실지명의가 확인되지 아니한 소득' 종전) — paid_date 있으면 그 날짜
            _규칙 = _규칙_지급일(k)
            if not _pd and year in (2017, 2018, 2022):
                지급일_주의.append(f"{k}: 원천징수세율이 {year + 1}.1.1. 이후 지급분부터 바뀜 — {year}년 귀속이지만 {year + 1}년에 지급했다면 paid_date를 넣어 다시 계산")
            _실명법 = bool(it.get("real_name_act"))
            원천율 = _규칙.get("원천징수세율_금융실명법", 0.9) if _실명법 else _규칙.get("원천징수세율", 0.45)
            원천징수세액 = amt * round(원천율 * 100) // 100
            add(k, "제외", amt, "소득세법 제129조②2호, 제14조③3호",
                f"실지명의가 확인되지 않는 {'이자' if k == '비실명이자' else '배당'}소득 — 원천징수 {원천율 * 100:.0f}%(제129조②2호"
                + (" 단서·금융실명법 제5조" if _실명법 else "") + f") {원천징수세액:,}원으로 분리과세, 금융소득 합계·합산액 모두 제외")
        elif k == "직장공제회초과반환금":
            add(k, "제외", amt, "소득세법 제16조①10호, 제14조③3호, 제129조①1호다목, 제63조①", _직장공제회_원천(amt, it.get("contribution_years"), year))
        elif k == "손해배상법정이자":
            add(k, "제외", amt, "소득세법 제21조①10호, 제16조", "이자소득 아님 — 기타소득(소득세법 제21조①10호)")
        elif k == "공익신탁이익":
            add(k, "제외", amt, "소득세법 제12조1호", "비과세 — 공익신탁의 이익(소득세법 제12조1호)")
        elif k == "통합발행채권할인액":
            add(k, "제외", amt, "소득세법 시행령 제22조의2②, 제16조①1호·2호", "공개시장 통합발행 채권의 매각가액−액면가액 차액 — 이자·할인액에 포함되지 않음, 금융소득 합계 제외")
        else:
            판단.append({"항목": k, "결론": "확인 필요", "금액": amt, "근거": "", "이유": "지원하지 않는 항목 — 직접 판단 필요"})

    # 출자공동사업자배당은 2천만원 판정 합계에서 제외하되 합산액에는 항상 포함
    partner_div = next((h["금액"] for h in 판단 if h["항목"] == "출자공동사업자배당"), 0)
    cond_total = inc + div_n + div_g - partner_div   # 출자공동사업자배당 제외한 조건부 합계
    threshold = 20_000_000
    if cond_total <= threshold:
        gu_base = 0
        grossup = 0
        합산 = partner_div + 미원천
        분리과세 = True
    else:
        filled = min(threshold, inc + (div_n - partner_div))   # 이자 → 비대상 배당(비출자공동) 순으로 2천만 원 채움
        gu_base = div_g - max(0, threshold - filled)
        gu_base = max(0, min(div_g, gu_base))
        if len(gu_by_rate) <= 1:
            rate = next(iter(gu_by_rate), rate)
            grossup = _trunc_won(gu_base, rate)
        else:   # 지급일에 따라 가산율이 섞이면 Gross-up 기준액을 대상 배당 금액 비율로 나눠 각각 적용(어느 배당이 2천만원 초과분인지 법령에 순서 규정 없음)
            grossup = sum(_trunc_won(gu_base * amt_r / div_g, r) for r, amt_r in sorted(gu_by_rate.items()))
            지급일_주의.append("지급일에 따라 가산율이 다른 Gross-up 대상 배당이 섞임 — 기준액을 금액 비율로 나눠 " + ", ".join(f"{r:.0%} {a:,}원" for r, a in sorted(gu_by_rate.items())) + "에 각각 적용(초과분 귀속 순서는 법령에 없음)")
        합산 = cond_total + grossup + partner_div
        분리과세 = False
    # ── 조특법 제104조의27 특례배당소득 분리 산출세액(제2항 세율표) ──────────────
    특례_결과 = {}
    if 특례배당:
        특례세액 = _high_dividend_tax(특례배당)
        # 기준금액(2천만원) 판정에 특례배당소득을 넣는지: 소득세법 제14조제3항제6호는 "제3호부터 제5호까지의 규정 외의" 이자·배당의 합계로
        # 판정하고 제5호는 "「조세특례제한법」에 따라 분리과세되는 소득". 제104조의27제1항은 "종합소득과세표준에 합산하지 아니한다"고만 해
        # 제5호에 드는지 문언으로 정해지지 않음(소득세법 시행령 제116조의2제2호의 제104조의27 언급은 2015.2.3. 개정 문언). 기본 결과는 넣지 않은 것,
        # 넣는 경우를 함께 보여준다(근거 없음 — 국세법령정보시스템 검색 2026-11-15, 서면질의 필요).
        _alt_total = cond_total + 특례배당
        if _alt_total <= threshold:
            _alt = {"분리과세": True, "Gross-up": 0, "합산액": partner_div + 미원천}
        else:
            _filled = min(threshold, inc + (div_n - partner_div) + 특례배당)   # 영 제116조의2: 이자 → 비대상 배당 → 제104조의27 배당 → Gross-up 대상
            _gb = max(0, min(div_g, div_g - max(0, threshold - _filled)))
            _gu = _trunc_won(_gb, rate) if len(gu_by_rate) <= 1 else sum(_trunc_won(_gb * a / div_g, r) for r, a in sorted(gu_by_rate.items()))
            _alt = {"분리과세": False, "Gross-up": _gu, "합산액": cond_total + _gu + partner_div}
        특례_결과 = {"특례배당소득": 특례배당, "특례배당_산출세액": 특례세액}
        판단.append({"항목": "특례배당소득 산출세액", "결론": f"{특례배당:,}원 → {특례세액:,}원(지방소득세 별도)", "금액": 특례세액,
                   "근거": "조세특례제한법 제104조의27제2항", "이유": _high_dividend_formula(특례배당)})
        지급일_주의.append("특례배당소득 산출세액은 종합소득 산출세액과 따로 — 종합소득 결정세액에 더해 납부. 고배당기업 요건(제104조의27제1항 각 호)·합산배제 신청(조특령 제104조의24)은 충족한 것으로 보고 계산")
        if _alt["합산액"] != 합산 or _alt["분리과세"] != (cond_total <= threshold):
            지급일_주의.append(f"근거 없음 — 특례배당소득을 금융소득 종합과세 기준금액(2천만원) 판정에 넣는지 원문으로 정해지지 않음(소득세법 제14조제3항제5호·제6호, 조특법 제104조의27제1항. "
                           f"국세법령정보시스템 검색 '고배당기업 배당소득 분리과세 금융소득 종합과세 기준금액 2천만원'·'조세특례제한법 제104조의27 종합과세기준금액' 2026-11-15 — 2026년 시행 규정을 다룬 문서 없음), 서면질의 필요. "
                           f"이 결과는 넣지 않은 경우. 넣으면(영 제116조의2 순서: 이자 → 비대상 배당 → 특례배당 → Gross-up 대상) "
                           f"{'분리과세' if _alt['분리과세'] else '종합과세'}, 합산액 {_alt['합산액']:,}원, Gross-up {_alt['Gross-up']:,}원")
            특례_결과["기준금액_포함시"] = _alt
        else:
            지급일_주의.append("근거 없음 — 특례배당소득을 기준금액(2천만원) 판정에 넣는지 원문으로 정해지지 않음(소득세법 제14조제3항제5호·제6호, 국세법령정보시스템 검색 2026-11-15 해당 문서 없음), 서면질의 필요. 이 입력에서는 넣든 빼든 합산액·Gross-up이 같음")

    # ── 계산식 단계 (SPEC_export_workbook_f) ──────────────────────────────
    결과_배당소득금액 = (div_n + div_g + grossup) if not 분리과세 else partner_div + (미원천 - 미원천_이자)
    결과_합산액 = 합산
    결과_Grossup = grossup

    계산식_입력 = [
        {"이름": "종합과세기준금액", "값": 20000000, "설명": "금융소득 종합과세 기준액 = 2,000만 원 (소득세법 제14조③6호)"},
        {"이름": "가산율", "값": rate, "설명": f"Gross-up 가산율 = {rate} (지급일 기준 — paid_date가 없으면 {year}년 안 지급으로 봄, 소득세법 제17조③ 개정 부칙)"},
        {"이름": "이자소득금액", "값": inc, "설명": f"이자소득 총수입금액(2천만원 판정용) = {inc:,}원"
         + (" — 분리과세면 결과의 이자소득금액에는 합산하지 않음" if 분리과세 and inc else "")},
        {"이름": "배당비대상소득", "값": div_n, "설명": f"배당소득 중 Gross-up 비대상 = {div_n:,}원" + (f" ({', '.join(dict.fromkeys(h['항목'] for h in 항목별 if h['구분'] in ('GU비대상', '출자공동')))})" if div_n else "")},
        {"이름": "배당대상소득", "값": div_g, "설명": f"배당소득 중 Gross-up 대상 = {div_g:,}원 (상장법인·비상장법인 배당, 의제배당 등)"},
        {"이름": "출자공동사업자배당", "값": partner_div, "설명": f"출자공동사업자배당(always 합산 포함, 2천만원 판정 제외) = {partner_div:,}원"},
        {"이름": "제외합계", "값": exc, "설명": f"분리과세·제외 금융소득 합계 = {exc:,}원"
         + (f" ({', '.join(dict.fromkeys(h['항목'] for h in 항목별 if h['구분'] == '제외'))})" if exc else "")},
    ]

    # 판정합계 = 이자 + 배당비대상 + 배당대상 − 출자공동사업자배당 (출자공동사업자배당은 2천만원 판정에서 제외)
    판정합계_식 = f"이자소득금액+배당비대상소득+배당대상소득-출자공동사업자배당"
    # Gross-up 기준액: 2천만원을 이자→배당비대상(출자공동 제외)→배당대상 순으로 채운 뒤 남은 배당대상 × 가산율
    grossup_기준액_식 = f"MAX(0,MIN(배당대상소득,배당대상소득-MAX(0,종합과세기준금액-MIN(종합과세기준금액,이자소득금액+배당비대상소득-출자공동사업자배당))))"
    grossup_식 = f"ROUNDDOWN({grossup_기준액_식}*가산율,0)"
    # 배당소득금액: 판정합계(이자+배당비대상+배당대상−출자공동) > 기준금액이면 종합과세
    #   → 배당비대상+배당대상+grossup, 아니면 분리과세 → max(0, 출자공동사업자배당)
    배당소득금액_식 = f"IF({판정합계_식}>종합과세기준금액,배당비대상소득+배당대상소득+{grossup_식},MAX(0,출자공동사업자배당))"
    # 합산액: 판정합계 > 기준금액이면 판정합계+grossup+출자공동사업자배당, 아니면 MAX(0, 출자공동사업자배당)
    합산액_식 = f"IF({판정합계_식}>종합과세기준금액,{판정합계_식}+{grossup_식}+출자공동사업자배당,MAX(0,출자공동사업자배당))"

    if 분리과세:
        # 분리과세면 판정합계는 합산하지 않는다 — 설명 산식도 실제로 더한 값만(예전: '3,000,000 + 0 + 0 = 0원')
        _분리_머리 = f"분리과세 — 판정합계 {cond_total:,}원 ≤ 기준 {threshold:,}원이라 이자·배당은 원천징수로 끝나고 합산하지 않음."
        _미원천_배당 = 미원천 - 미원천_이자
        배당소득금액_설명 = (f"{_분리_머리} 배당소득금액 = 출자공동사업자배당 {partner_div:,}"
                       + (f" + 원천징수되지 않은 배당 {_미원천_배당:,}" if _미원천_배당 else "") + f" = {결과_배당소득금액:,}원")
        합산액_설명 = (f"{_분리_머리} 합산액 = 출자공동사업자배당 {partner_div:,}"
                    + (f" + 원천징수되지 않은 금융소득 {미원천:,}" if 미원천 else "") + f" = {결과_합산액:,}원")
    else:
        배당소득금액_설명 = f"배당비대상 + 배당대상 + Gross-up = {div_n:,} + {div_g:,} + {grossup:,} = {결과_배당소득금액:,}원"
        합산액_설명 = f"판정합계 + Gross-up + 출자공동사업자배당 = {cond_total:,} + {grossup:,} + {partner_div:,} = {결과_합산액:,}원"
    판단.append({"항목": "종합과세 판정",
               "결론": (f"분리과세 — 판정합계 {cond_total:,}원 ≤ {threshold:,}원, 합산액 {결과_합산액:,}원" if 분리과세
                      else f"종합과세 — 판정합계 {cond_total:,}원 > {threshold:,}원, 합산액 {결과_합산액:,}원(Gross-up {grossup:,}원 포함)"),
               "금액": 결과_합산액, "근거": "소득세법 제14조③6호"})

    계산식 = [
        {"이름": "배당소득금액",
         "식": 배당소득금액_식,
         "값": 결과_배당소득금액,
         "설명": 배당소득금액_설명},
        {"이름": "합산액",
         "식": 합산액_식,
         "값": 결과_합산액,
         "설명": 합산액_설명},
        {"이름": "GrossUp",
         "식": grossup_식,
         "값": 결과_Grossup,
         "설명": f"Gross-up = MAX(0, MIN(배당대상소득, 배당대상소득 − MAX(0, 종합과세기준금액 − MIN(종합과세기준금액, 이자소득금액 + 배당비대상소득 − 출자공동사업자배당)))) × 가산율 = {grossup:,}원"},
    ]

    return _ok({"이자소득금액": inc if not 분리과세 else 미원천_이자,
                "배당소득금액": (div_n + div_g + grossup) if not 분리과세 else partner_div + (미원천 - 미원천_이자),
                "합산액": 합산, "분리과세": 분리과세, "Gross-up": grossup, **특례_결과},
               "소득세법 제14조·제16조·제17조·제56조" + (", 조세특례제한법 제104조의27" if 특례배당 else ""),
               계산={"이자": inc, "배당(Gross-up 비대상)": div_n, "배당(Gross-up 대상)": div_g,
                     "금융소득 합계(조건부)": cond_total, "출자공동사업자배당(always 포함)": partner_div,
                     "원천징수되지 않은 금융소득(2천만원 이하여도 종합과세)": 미원천,
                     "제외 합계": exc, "Gross-up 기준액": gu_base, "가산율": rate,
                     "가산율별 Gross-up 대상": {f"{r:.0%}": a for r, a in sorted(gu_by_rate.items())},
                     "항목별": 항목별},
               판단=판단,
               산식="판정합계(이자+배당비대상+배당대상−출자공동사업자배당) ≤ 2천만 원이면 분리과세(배당소득금액=출자공동사업자배당, 합산액=출자공동사업자배당). 초과 시 이자 → 배당비대상(출자공동 제외) → 배당대상 순으로 2천만 원을 채우고, 2천만 원을 넘는 배당대상 × 가산율 = Gross-up. 출자공동사업자배당은 항상 합산액에 포함되고 2천만원 판정 합계에서는 제외.",
               계산식_입력=계산식_입력,
               계산식=계산식, **({"입력 해석": _해석} if _해석 else {}),
               **({"주의": 지급일_주의} if 지급일_주의 else {}),
               **({"가산율_안내": "Gross-up 가산율은 지급일 기준(2023.12.31.까지 지급 11%, 2024.1.1.~2026.12.31. 지급 10%, 2027.1.1. 이후 지급 11%) — "
                   "귀속연도와 다른 해에 지급받은 배당(예: 잉여금처분결의는 12월, 지급은 다음 해 1월)은 항목에 paid_date를 넣으면 그 날짜로 계산"}
                  if (year in (2023, 2026) and div_g and not 지급일_주의) else {}))


# ── 배당세액공제(소득세법 제56조)와 비교과세(제62조) ─────────────────────────────
# 연도표(조문·부칙 대조, Claude 10-28):
#   · 제56조①④(배당세액공제 = Gross-up 금액, 대상은 2천만원 초과 배당), 제15조2호 후단(공제 후 세액이
#     제62조2호 금액보다 작아지지 않게 — 곧 공제 한도 = 산출세액 − 제62조2호 금액): 2016~2026 문언 같음.
#   · Gross-up 가산율: 지급일 기준 11%(2023.12.31.까지 지급)·10%(2024.1.1.~2026.12.31. 지급)·11%(2027.1.1.~) — Gross-up 금액은 financial_income_aggregate가 항목별 paid_date로 계산한 값을 쓴다.
#   · 제62조2호 가목 단서(원천징수되지 않은 이자소득등의 세율):
#       2016 — "제127조에 따라 원천징수되지 아니하는 소득에 대해서는 제129조제1항제1호라목의 세율"(14%) 하나.
#       2017~ — 2)·3)으로 나뉨: 원천징수되지 않은 비영업대금의 이익(제16조①11호)은 제129조①1호나목(25%),
#               그 밖은 라목(14%). 법률 제14389호(2016.12.20) 부칙 제1조(2017.1.1. 시행)·
#               제2조①("이 법 시행 이후 발생하는 소득분부터 적용") → 2017 귀속부터.
#   · 비영업대금 중 온라인투자연계금융업자 경유 이자 14%: 엔진 I.withholding_rate("온투업이자", year) 연도표를 그대로 쓴다.
#   · 2016~2018 제62조1호 나목 단서·2호 가목 1)(조세특례제한법 제104조의27 배당)은 2018.12.31. 삭제 — 지원하지 않음.
_DTC_비영업대금 = ("비영업대금이익", "소비대차전환이자")   # 제16조①11호 (소비대차전환이자도 같은 호, 시행령 제26조③)


@mcp.tool(annotations=CALC)
@_guard
def dividend_tax_credit(year: YEAR,
                        items: Annotated[list | None, Field(description="금융소득 항목 — financial_income_aggregate의 items와 같은 형식 [{kind, amount, withheld?, ...}]. 비영업대금이익·소비대차전환이자는 온라인투자연계금융업자 경유면 p2p=true. items를 주면 아래 숫자 입력(grossup·financial_14·financial_25·partner_dividend)은 비움")] = None,
                        other_base: Annotated[int | None, Field(description="이자소득등(금융소득, Gross-up 포함)을 뺀 나머지 종합소득 과세표준(원) — 출자공동사업자배당은 여기에 포함. taxable_base와 둘 중 하나만", ge=0)] = None,
                        taxable_base: Annotated[int | None, Field(description="종합소득 과세표준 전체(원, 금융소득·Gross-up 포함). other_base 대신 줄 때만", ge=0)] = None,
                        grossup: Annotated[int | None, Field(description="숫자 입력: Gross-up 금액(원, financial_income_aggregate 결과 'Gross-up')", ge=0)] = None,
                        financial_14: Annotated[int | None, Field(description="숫자 입력: 종합과세되는 이자소득등 중 14% 적용분(원, Gross-up 제외, 출자공동사업자배당 제외)", ge=0)] = None,
                        financial_25: Annotated[int | None, Field(description="숫자 입력: 종합과세되는 이자소득등 중 25% 적용분(원, 비영업대금의 이익)", ge=0)] = None,
                        partner_dividend: Annotated[int | None, Field(description="숫자 입력: 출자공동사업자 배당소득금액(원, other_base 안에 들어 있는 금액)", ge=0)] = None) -> dict:
    """Dividend tax credit and comparative tax under financial income global taxation (배당세액공제).
    배당세액공제와 금융소득 종합과세 비교산출세액(소득세법 제56조·제62조·제15조2호).
언제: 금융소득이 2천만원을 넘어 종합과세될 때 일반산출세액(제62조1호)·비교산출세액(제62조2호)·종합소득 산출세액·배당세액공제액(Gross-up과 한도 중 적은 금액)을 구할 때.
입력: 귀속연도(2016~2026) → year, 금융소득 항목(financial_income_aggregate 형식) → items 또는 그 결과 숫자(grossup, financial_14, financial_25, partner_dividend), 금융소득을 뺀 종합소득 과세표준 → other_base(또는 과세표준 전체 → taxable_base).
결과: 일반산출세액(1호: (이자소득등 − 2천만 + 다른 과세표준) × 기본세율 + 2천만 × 14%), 비교산출세액(2호: 이자소득등(Gross-up 제외) × 원천징수세율 + 다른 과세표준 × 기본세율, 출자공동사업자배당 비교세액 포함), 종합소득 산출세액(큰 금액), 배당세액공제 한도(산출세액 − 비교산출세액), 배당세액공제액 = min(Gross-up, 한도), 공제 후 세액.
연도: 2016~2026. Gross-up 가산율은 지급일 기준 — 2023.12.31.까지 지급 11%, 2024.1.1.~2026.12.31. 지급 10%(법률 제19933호 부칙), 2027.1.1. 이후 지급 11%. 항목에 paid_date를 주면 그 날짜로, 없으면 귀속연도 안 지급으로 봄. 원천징수되지 않은 비영업대금 이익은 2016년 14%, 2017년부터 25%(제62조2호 가목, 법률 제14389호 부칙 제2조제1항).
지원하지 않음(입력 확인 필요로 멈춤): 종합소득공제가 금융소득 외 소득보다 커서 다른 과세표준이 음수(또는 출자공동사업자배당보다 작음)인 경우, 조세특례제한법 제104조의27 배당(2016~2018 옛 특례). 2026.1.1. 이후 고배당기업 배당 특례(separate_election=true)는 종합과세에서 빠지고 그 분리 산출세액은 financial_income_aggregate 결과 '특례배당_산출세액'으로 따로 — 이 도구 산출세액에는 넣지 않음, 외국납부세액공제 등 다른 세액공제·감면(제15조2호 — 이 도구 결과 뒤에 적용), 비거주자."""
    M = 20_000_000
    숫자입력 = {"grossup": grossup, "financial_14": financial_14, "financial_25": financial_25, "partner_dividend": partner_dividend}
    문제 = []
    if items is not None and any(v is not None for v in 숫자입력.values()):
        문제.append("items와 숫자 입력(grossup·financial_14·financial_25·partner_dividend)을 함께 줌 — 한쪽만")
    if items is None and all(v is None for v in 숫자입력.values()):
        문제.append("금융소득 입력 없음 — items 또는 grossup·financial_14·financial_25·partner_dividend 필요")
    if (other_base is None) == (taxable_base is None):
        문제.append("other_base(금융소득 뺀 과세표준)와 taxable_base(과세표준 전체) 중 하나만 입력")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제,
                "예시": {"year": 2024, "items": [{"kind": "예금이자", "amount": 10_000_000}, {"kind": "상장법인현금배당", "amount": 40_000_000}], "other_base": 50_000_000}}

    rate_14 = I.withholding_rate("이자", year)          # 제129조①1호라목·2호나목
    rate_25 = I.withholding_rate("비영업대금", year)     # 제129조①1호나목
    판단 = []
    if items is not None:
        import copy
        its = copy.deepcopy(items)
        p2p_flags = []
        for i, it in enumerate(its):
            if not isinstance(it, dict):
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"항목 {i+1}: {{kind, amount, ...}} 형식이어야 함"]}
            p = it.pop("p2p", None)
            if p is not None and it.get("kind") not in _DTC_비영업대금:
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"항목 {i+1}({it.get('kind')}): p2p는 비영업대금이익·소비대차전환이자에만"]}
            p2p_flags.append(bool(p))
        agg = financial_income_aggregate.__wrapped__(year, copy.deepcopy(its))
        if "error" in agg:
            return agg
        종합과세 = not agg["결과"]["분리과세"]
        gu = agg["결과"]["Gross-up"]
        partner = agg["계산"]["출자공동사업자배당(always 포함)"]
        f14 = f25 = 0
        for i, it in enumerate(its):
            k = it.get("kind")
            if k == "출자공동사업자배당":
                continue
            withheld = it.get("withheld", True) is not False
            if not 종합과세 and withheld:
                continue          # 2천만원 이하 분리과세 — 원천징수된 것은 과세표준에 없음
            one = financial_income_aggregate.__wrapped__(year, [copy.deepcopy(it)])["계산"]
            amt = one["이자"] + one["배당(Gross-up 비대상)"] + one["배당(Gross-up 대상)"]
            if not amt:
                continue
            if k in _DTC_비영업대금:
                if p2p_flags[i]:
                    r, why = I.withholding_rate("온투업이자", year), "온라인투자연계금융업자 경유 이자 — 제129조①1호나목 단서"
                elif not withheld and year <= 2016:
                    r, why = rate_14, "원천징수되지 않은 소득 — 2016년 제62조2호 가목 단서: 제129조①1호라목 14%"
                else:
                    r, why = rate_25, "비영업대금의 이익 — 제129조①1호나목" + (" (원천징수되지 않음: 제62조2호 가목 2), 2017년부터)" if not withheld else "")
            else:
                r, why = rate_14, "제129조①1호라목·2호나목" + (" (원천징수되지 않음: 제62조2호 가목 단서)" if not withheld else "")
            if r == rate_25:
                f25 += amt
            else:
                f14 += amt
            판단.append({"항목": k, "금액": amt, "세율": r, "이유": why})
        F = agg["결과"]["이자소득금액"] + agg["결과"]["배당소득금액"] - partner   # 과세표준에 들어간 이자소득등(Gross-up 포함)
        출처 = "items → financial_income_aggregate"
        가산율별 = agg["계산"].get("가산율별 Gross-up 대상") or {}
    else:
        gu, f14, f25, partner = grossup or 0, financial_14 or 0, financial_25 or 0, partner_dividend or 0
        종합과세 = f14 + f25 > M
        if gu and not 종합과세:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"이자소득등(Gross-up 제외) {f14 + f25:,}원이 2천만원 이하인데 Gross-up {gu:,}원 — Gross-up은 2천만원 초과 배당에만 생김(제56조④, 제17조③)"]}
        F = f14 + f25 + gu
        출처 = "숫자 입력"
        가산율별 = {}

    if other_base is None:
        other_base = taxable_base - F
        if other_base < 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"과세표준 {taxable_base:,}원 < 이자소득등(Gross-up 포함) {F:,}원 — 종합소득공제가 금융소득 외 소득보다 큰 경우는 지원하지 않음(다른 과세표준을 음수로 둘지 판단 필요)"]}
    if partner > other_base:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"출자공동사업자배당 {partner:,}원이 다른 과세표준 {other_base:,}원보다 큼 — 종합소득공제를 어디서 뺐는지 판단이 필요해 지원하지 않음(제62조2호 나목 단서)"]}

    # 제62조2호: 가목(이자소득등 × 원천징수세율) + 나목(다른 종합소득 산출세액, 출자공동사업자배당 비교세액 하한)
    가목 = _trunc_won(f14, rate_14) + _trunc_won(f25, rate_25)
    나목_본문 = I.income_tax(other_base, year)
    나목_비교 = _trunc_won(partner, rate_14) + I.income_tax(other_base - partner, year) if partner else 0   # 제129조①1호라목 14%
    나목 = max(나목_본문, 나목_비교)
    비교산출 = 가목 + 나목
    if 종합과세:
        # 제62조1호: (이자소득등 − 2천만 + 다른 종합소득) × 기본세율 + 2천만 × 14%
        일반산출 = I.income_tax(F - M + other_base, year) + int(M * rate_14)
        산출 = max(일반산출, 비교산출)
        방식 = "1호(종합과세)" if 일반산출 >= 비교산출 else "2호(비교과세)"
    else:
        일반산출 = None
        산출 = 비교산출
        방식 = "2호(2천만원 이하 — 제62조 본문 후단)"
    한도 = max(0, 산출 - 비교산출)
    공제 = min(gu, 한도)
    # 표시용 가산율: items면 실제 적용된 가산율(지급일별), 숫자 입력이면 귀속연도 값(지급일이 다르면 다를 수 있음)
    rate_gu = (", ".join(f"{r} — 대상 {a:,}원" for r, a in 가산율별.items()) if 가산율별
               else f"{vocab.rule('상장법인현금배당', year).get('Gross-up가산율', 0.1):.0%}(귀속연도 기준 — 지급일이 다른 해면 다를 수 있음)")

    # ── 계산식 단계 (SPEC_export_workbook_c 틀) — 기본세율은 그 연도 구간표 전부를 식에 ──
    계산식_입력 = [
        {"이름": "이자소득등_14", "값": f14, "설명": f"종합과세 이자소득등 중 원천징수세율 {rate_14:.0%} 적용분(Gross-up·출자공동사업자배당 제외) — {출처}"},
        {"이름": "이자소득등_25", "값": f25, "설명": f"비영업대금의 이익 {rate_25:.0%} 적용분(제129조①1호나목)"},
        {"이름": "GrossUp", "값": gu, "설명": "Gross-up 금액(제17조③ 단서, financial_income_aggregate 판정)"},
        {"이름": "출자공동사업자배당", "값": partner, "설명": "출자공동사업자 배당소득금액 — 다른 과세표준 안에 포함(제62조2호 나목 단서)"},
        {"이름": "원천징수세율_14", "값": rate_14, "설명": "제129조①1호라목·2호나목"},
        {"이름": "원천징수세율_25", "값": rate_25, "설명": "제129조①1호나목"},
        {"이름": "종합과세기준금액", "값": M, "설명": "이자소득등 2천만원(제14조③6호, 제62조)"},
    ]
    계산식 = []
    if F == f14 + f25 + gu:
        계산식.append({"이름": "이자소득등", "식": "이자소득등_14+이자소득등_25+GrossUp", "값": F,
                     "설명": "과세표준에 들어간 이자소득등(Gross-up 포함, 출자공동사업자배당 제외)"})
    else:
        계산식_입력.append({"이름": "이자소득등", "값": F, "설명": "과세표준에 들어간 이자소득등(Gross-up 포함) — financial_income_aggregate 판정 결과"})
    if taxable_base is not None:
        계산식_입력.append({"이름": "과세표준전체", "값": taxable_base, "설명": "종합소득 과세표준 전체(금융소득·Gross-up 포함)"})
        계산식.append({"이름": "다른과세표준", "식": "과세표준전체-이자소득등", "값": other_base, "설명": "금융소득을 뺀 다른 종합소득 과세표준"})
    else:
        계산식_입력.append({"이름": "다른과세표준", "값": other_base, "설명": "금융소득을 뺀 다른 종합소득 과세표준(입력)"})
    if 종합과세:
        계산식 += [
            {"이름": "일반_과세표준", "식": "이자소득등-종합과세기준금액+다른과세표준", "값": F - M + other_base,
             "설명": "제62조1호: 이자소득등 − 2천만원 + 다른 과세표준"},
            {"이름": "일반_기본세율세액", "식": I.income_tax_expr("일반_과세표준", year), "값": I.income_tax(F - M + other_base, year),
             "설명": f"기본세율(제55조①, {year} 귀속 구간표)"},
            {"이름": "일반산출세액", "식": "일반_기본세율세액+ROUNDDOWN(종합과세기준금액*원천징수세율_14,0)", "값": 일반산출,
             "설명": "제62조1호: 기본세율 세액 + 2천만원 × 14%"},
        ]
    계산식 += [
        {"이름": "비교_가목", "식": "ROUNDDOWN(이자소득등_14*원천징수세율_14,0)+ROUNDDOWN(이자소득등_25*원천징수세율_25,0)", "값": 가목,
         "설명": "제62조2호 가목: 이자소득등(Gross-up 제외) × 원천징수세율"},
        {"이름": "비교_나목_본문", "식": I.income_tax_expr("다른과세표준", year), "값": 나목_본문,
         "설명": "제62조2호 나목: 다른 과세표준 × 기본세율"},
    ]
    if partner:
        계산식 += [
            {"이름": "다른과세표준_출자공동제외", "식": "다른과세표준-출자공동사업자배당", "값": other_base - partner, "설명": "다른 과세표준 − 출자공동사업자배당"},
            {"이름": "출자공동_기본세율세액", "식": I.income_tax_expr("다른과세표준_출자공동제외", year),
             "값": I.income_tax(other_base - partner, year), "설명": "기본세율(제55조①)"},
            {"이름": "비교_나목_출자공동", "식": "ROUNDDOWN(출자공동사업자배당*원천징수세율_14,0)+출자공동_기본세율세액", "값": 나목_비교,
             "설명": "제62조2호 나목 단서: 출자공동사업자배당 × 14% + 나머지 × 기본세율"},
            {"이름": "비교_나목", "식": "MAX(비교_나목_본문,비교_나목_출자공동)", "값": 나목, "설명": "제62조2호 나목(큰 금액)"},
        ]
    else:
        계산식.append({"이름": "비교_나목", "식": "비교_나목_본문", "값": 나목, "설명": "출자공동사업자배당 없음 — 본문 그대로"})
    계산식 += [
        {"이름": "비교산출세액", "식": "비교_가목+비교_나목", "값": 비교산출, "설명": "제62조2호"},
        {"이름": "종합소득산출세액", "식": "MAX(일반산출세액,비교산출세액)" if 종합과세 else "비교산출세액", "값": 산출,
         "설명": "제62조 각 호 중 큰 금액" if 종합과세 else "이자소득등 2천만원 이하 — 비교산출세액(제62조 본문 후단)"},
        {"이름": "배당세액공제한도", "식": "MAX(0,종합소득산출세액-비교산출세액)", "값": 한도, "설명": "제56조④·제15조2호: 산출세액 − 비교산출세액"},
        {"이름": "배당세액공제액", "식": "MIN(GrossUp,배당세액공제한도)", "값": 공제, "설명": "제56조①: Gross-up과 한도 중 적은 금액"},
        {"이름": "공제후세액", "식": "종합소득산출세액-배당세액공제액", "값": 산출 - 공제, "설명": "산출세액 − 배당세액공제"},
    ]
    return _ok({"일반산출세액": 일반산출, "비교산출세액": 비교산출, "종합소득산출세액": 산출, "적용": 방식,
                "Gross-up": gu, "배당세액공제한도": 한도, "배당세액공제액": 공제, "공제후세액": 산출 - 공제},
               "소득세법 제56조①④·제62조·제15조2호, 시행령 제116조의2",
               계산={"입력": 출처, "종합과세": 종합과세, "이자소득등(Gross-up 포함)": F, "다른 종합소득 과세표준": other_base,
                     "종합소득 과세표준": F + other_base, "Gross-up 가산율": rate_gu,
                     "2호가목_14%대상": f14, "2호가목_25%대상": f25, "2호가목": 가목,
                     "2호나목_본문": 나목_본문, "2호나목_출자공동비교세액": 나목_비교, "2호나목": 나목,
                     "출자공동사업자배당": partner},
               판단=판단, 계산식_입력=계산식_입력, 계산식=계산식,
               산식="일반산출세액 = 기본세율(이자소득등 − 2천만 + 다른 과세표준) + 2천만 × 14%(제62조1호). "
                    "비교산출세액 = 이자소득등(Gross-up 제외) × 원천징수세율 + MAX(기본세율(다른 과세표준), 출자공동배당 × 14% + 기본세율(다른 과세표준 − 출자공동배당))(제62조2호). "
                    "산출세액 = MAX(일반, 비교)(2천만원 이하면 비교). 배당세액공제 = MIN(Gross-up, 산출세액 − 비교산출세액)(제56조, 제15조2호 후단).",
               주의="외국납부세액공제 등 다른 세액공제·감면은 공제후세액에서 이어서 적용(제15조2호). 2025.1.1. 이후 Gross-up 제외 사유(감자·재평가적립금·자본준비금 감액 배당)는 items의 kind(의제배당_감자·재평가적립금감액배당·자본준비금감액배당)와 paid_date로 판정.")


def _기타소득_분리_원천징수(소득: int, rule: dict) -> tuple:
    """복권·승마투표권·슬롯머신 등(제14조③8호라목·마목) 원천징수세액: 소득금액 3억원 이하 20%, 초과분 30%(제129조①6호가목·라목)."""
    기준 = rule.get("고율기준금액")
    세율 = rule.get("원천징수세율", 0.2)
    if 기준 is not None and 소득 > 기준:
        고율 = rule.get("고율세율", 0.3)
        return int(기준 * 세율 + (소득 - 기준) * 고율), f"{기준:,} × {세율 * 100:.0f}% + 초과분 {소득 - 기준:,} × {고율 * 100:.0f}%"
    return int(소득 * 세율), f"{소득:,} × {세율 * 100:.0f}%"


@mcp.tool(annotations=CALC)
@_guard
def other_income_aggregate(year: YEAR,
                           items: Annotated[list, Field(description="기타소득 항목 [{kind, amount, ...}] — kind: 산업재산권대여·공익사업지상권대여·서화골동품양도·일시적인적용역·뇌물·위약금·배상금·주택입주지체상금·연금외수령·직무발명보상금_퇴직후·승마투표권환급금·슬롯머신당첨금")]) -> dict:
    """Resident other income: taxable classification, necessary expenses, withholding and aggregation (기타소득).
    거주자의 기타소득 항목을 원래 사실관계로 받아 (1) 항목별 과세 구분(종합/분리/비과세/제외) (2) 비과세·필요경비 (3) 소득금액·원천징수세액 (4) 종합소득 합산액과 기납부세액까지 계산한다(소득세법 제21조·제12조·제14조제3항·제37조·제84조·제127조·제129조, 시행령 제18조제2항·제21조·제87조).
    언제: 종합소득세 신고에서 기타소득의 과세 구분·필요경비·원천징수세액·종합소득 합산액을 계산할 때.
    입력: 귀속연도(2016~2026) → year, 기타소득 항목 목록 [{kind, amount, ...}] → items.
      kind 허용값(어휘 기반, 별칭 포함):
        · 산업재산권대여 — 광업권·어업권·산업재산권·산업정보 등을 양도·대여하고 받는 금품
        · 공익사업지상권대여 — 공익사업 관련 지역권·지상권 설정·대여 대가(필요경비율은 산업재산권대여와 같음, 공익사업과 무관한 지상권 대여는 사업소득)
        · 서화골동품양도 — 개당·점당 6천만원 이상 서화·골동품 양도(필요경비: 2020 과세기간부터 1억 이하 90%·초과분 80%, 2019년까지 80%, held_years≥10이면 90% — 2020.2.11. 개정 부칙 제36조, business_setup=true(2021~ 사업장 갖춤)면 사업소득이라 제외, museum=true 박물관·미술관 양도 비과세, living_domestic_artist=true 생존 국내 작가 작품 과세 제외, 무조건 분리과세 20%)
        · 일시적인적용역 — 고용관계 없이 일시적으로 제공한 강연·방송 해설·자문 등 인적용역의 대가
          (산업재산권대여·공익사업지상권대여·일시적인적용역 필요경비율: ~2017 80%, 2018은 receipt_date(받은 날) 필수 — 2018.3.31.까지 80%·2018.4.1.부터 70%, 2019~ 60%, 시행령 제87조)
        · 뇌물 — 뇌물로 받은 금품(몰수·추징 확정액은 forfeited로 입력, 기본 0)
        · 위약금·배상금 — 계약의 위약·해약으로 받는 위약금·배상금(계약금 대체분은 deposit_substituted로 입력, 기본 0, 주택입주 지체상금 제외. 계약금 대체분은 원천징수되지 않아 2019년 이전에는 선택적 분리과세 대상 아님 — 제14조제3항제8호가목 2020.1.1. 개정)
        · 주택입주지체상금 — 주택 입주 지연으로 받는 지체상금
        · 연금외수령 — 연금계좌의 세액공제분·운용수익을 연금 외의 방식으로 수령한 금액(무조건 분리과세)
        · 직무발명보상금_퇴직후 — 퇴직 후 사용자등으로부터 받는 직무발명보상금(제21조제1항제22호의2, 같은 해 재직 중 받은 비과세액은 employment_exempt_used로 필수 입력, 비과세 연 한도 2017~2018 300만·2019~2023 500만·2024~ 700만(시행령 제18조제2항), 2024.1.1. 이후 지급분은 사용자등과 특수관계면 related_party=true — 비과세 없음(제12조5호라목 단서), paid_date(지급일) 선택, 2016은 22호의2가 없어 계산하지 않음, 선택적 분리과세는 2020~)
        · 배임수재 — 배임수재로 받은 금품(무조건 종합과세, 원천징수 제외, 소득세법 제21조제1항제24호)
        · 알선수재 — 알선수재로 받은 금품(무조건 종합과세, 원천징수 제외, 소득세법 제21조제1항제24호)
        · 복권당첨금 — 복권 당첨금(제21조제1항제2호, 제14조제3항제8호라목 무조건 분리과세, 필요경비는 actual_cost(구입비)만, 원천징수 20%·소득금액 3억원 초과분 30%(제129조제1항제6호가목). 과세최저한: year≥2023은 당첨금(분할 지급이면 합계) 건별 200만원 이하(제84조2호), 그 전은 소득금액 건별 5만원 이하)
        · 승마투표권환급금 — 승마·경륜·경정·소싸움·체육진흥투표권 환급금(제21조제1항제4호, 제14조제3항제8호마목 무조건 분리과세, 원천징수 20%·소득금액 3억원 초과분 30%). unit_bet=적중된 투표권의 단위투표금액(필요경비, 제37조제1항제1호, 기본 0), per_bet_refund=적중한 개별투표당 환급금(기본 amount), ticket_total=건별 권면 표시 금액 합계. 과세최저한(제84조1호): ticket_total≤10만원이고 (개별투표당 환급금≤10만원 또는 (≤unit_bet×100이면서 ≤200만원)) — 가·나목에 해당하면 ticket_total 필수
        · 슬롯머신당첨금 — 슬롯머신·투전기 등 당첨금품(제21조제1항제14호, 제14조제3항제8호마목 무조건 분리과세, 원천징수 20%·소득금액 3억원 초과분 30%). stake=당첨 당시 투입한 금액(필요경비, 제37조제1항제2호, 기본 0). 당첨금 건별 200만원 이하 과세최저한(제84조2호)
    결과: 판단(항목별 과세 구분·근거)·결과(종합소득 합산액·기납부세액·분리과세·비과세·선택적 분리과세 가능)·계산(항목별 소득금액·원천징수세액)."""

    _v = _validate_items(items, "kind", _specs_from_vocab("other_income_aggregate", "kind"))
    if _v: return _v

    종합소득_합산_기타소득금액 = 0
    기납부_원천징수세액 = 0
    분리과세_기타소득금액 = 0
    분리과세_원천징수세액 = 0
    비과세_합계 = 0
    항목별 = []
    산식_목록 = []
    근거_목록 = []
    뇌물_여부 = False
    # 제14조③8호가목 열거에서 빠져 선택적 분리과세를 못 하는 종합과세분(2019년 이전: 22호의2·계약금 대체 위약금)
    선택불가_소득 = 0
    선택불가_설명 = []
    기타_주의: list[str] = []

    # 금액 칸에 bool이 오면 오류 (True가 1원으로 계산되던 문제 방지)
    _금액필드 = ["amount", "deposit_substituted", "forfeited", "actual_cost", "actual_expense",
               "unit_bet", "ticket_total", "per_bet_refund", "stake", "employment_exempt_used"]
    for it in items:
        for f in _금액필드:
            v = it.get(f)
            if isinstance(v, bool):
                return {"error": f"입력 확인 필요 — 계산하지 않음",
                        "문제": [f"항목 '{it.get('kind', '')}': {f}에 bool이 입력됨 — 숫자여야 함"]}

    for it in items:
        k = it.get("kind", "")
        amount = int(it.get("amount", 0))
        rule = vocab.rule(k, year)
        basis = vocab.basis(k, year)

        if k in ("뇌물", "배임수재", "알선수재"):
            forfeited = int(it.get("forfeited", 0)) if k == "뇌물" else 0
            if k == "뇌물" and forfeited > amount:
                return {"error": f"뇌물 몰수·추징 확정액 {forfeited:,}원이 받은 금액 {amount:,}원을 초과 — 입력 확인 필요"}
            소득 = amount - forfeited
            원천징수세액 = 0
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": 0,
                           "소득금액": 소득, "과세구분": "종합", "원천징수세액": 원천징수세액, "근거": basis})
            종합소득_합산_기타소득금액 += 소득
            if k == "뇌물":
                산식_목록.append(f"{k}: {amount:,}원 − 몰수·추징 {forfeited:,}원 = 소득 {소득:,}원 (제127조①6호다목 원천징수 제외)")
            else:
                산식_목록.append(f"{k}: {amount:,}원 = 소득 {소득:,}원 (제127조①6호다목 원천징수 제외, 무조건 종합과세)")
            근거_목록.extend(basis)

        elif k == "위약금·배상금":
            deposit_substituted = int(it.get("deposit_substituted", 0))
            if deposit_substituted > amount:
                return {"error": f"계약금 대체 위약금 {deposit_substituted:,}원이 위약금 총액 {amount:,}원을 초과 — 입력 확인 필요"}
            소득 = amount
            원천징수세액 = int((amount - deposit_substituted) * rule["원천징수세율"])
            # 과세최저한(소득세법 제84조3호): 건별 기타소득금액이 5만원 이하이면 과세하지 않음
            과세최저한 = rule.get("과세최저한", 50000)
            if 소득 <= 과세최저한:
                소득 = 0
                원천징수세액 = 0
                과세구분표시 = "과세최저한"
            else:
                과세구분표시 = "종합"
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": 0,
                           "소득금액": 소득, "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            종합소득_합산_기타소득금액 += 소득
            기납부_원천징수세액 += 원천징수세액
            if year < 2020 and 소득 > 0 and deposit_substituted > 0:
                # 2019 시행본까지 제14조③8호가목은 "제127조에 따라 원천징수된 소득"만 — 계약금 대체분(제127조①6호나목 원천징수 제외)은 빠짐
                선택불가_소득 += min(deposit_substituted, 소득)
                선택불가_설명.append(f"계약금 대체 위약금 {min(deposit_substituted, 소득):,}원(원천징수되지 않은 소득, 2020.1.1. 개정 전 제14조③8호가목)")
            산식_목록.append(f"{k}: 총액 {amount:,}원(계약금 대체 {deposit_substituted:,}원 포함), 원천징수 ({amount:,} − {deposit_substituted:,}) × 20% = {원천징수세액:,}원")
            근거_목록.extend(basis)

        elif k == "연금외수령":
            소득 = amount
            원천징수세액 = _trunc_won(amount, rule["원천징수세율"])
            분리과세_기타소득금액 += 소득
            분리과세_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": 0,
                           "소득금액": 소득, "과세구분": "분리과세", "원천징수세액": 원천징수세액, "근거": basis})
            산식_목록.append(f"{k}: {amount:,}원 × 15% = {원천징수세액:,}원 (제14조③8호나목 무조건 분리과세, 종합소득 합산액·기납부세액에서 제외)")
            근거_목록.extend(basis)

        elif k == "직무발명보상금_퇴직후":
            if rule.get("미지원"):
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"직무발명보상금_퇴직후({year}년): {rule['미지원']} — 이 종류로 계산하지 않음"]}
            employment_exempt_used = int(it["employment_exempt_used"])
            비과세한도 = rule["비과세한도"]
            비과세 = max(0, min(amount, 비과세한도 - employment_exempt_used))
            # 제12조5호라목 단서(2023.12.31. 개정): 사용자등과 특수관계에 있는 자가 받는 보상금은 비과세 제외 —
            # 법률 제19933호 부칙 제2조②: 2024.1.1. 이후 소득을 지급받는 경우부터(지급일 기준, paid_date 없으면 귀속연도 = 지급연도로 봄)
            _특수제외 = rule.get("특수관계자비과세제외", False)
            if it.get("paid_date"):
                try:
                    _pdd = date.fromisoformat(str(it["paid_date"])[:10])
                except ValueError:
                    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"{k}: paid_date={it['paid_date']!r} — 지급일 YYYY-MM-DD"]}
                _특수제외 = vocab.rule_on(k, int(_pdd.strftime("%Y%m%d"))).get("특수관계자비과세제외", False)
                if _pdd.year != year:
                    기타_주의.append(f"{k}: 지급일 {_pdd}이 귀속연도 {year}년과 다름 — 기타소득 수입시기는 지급받은 날(시행령 제50조①)이라 귀속연도를 다시 확인")
            if _특수제외 and it.get("related_party") is True:
                비과세 = 0
                기타_주의.append(f"{k} {amount:,}원: 지급한 사용자등과 특수관계자 — 비과세 없이 전액 과세(소득세법 제12조5호라목 단서, 2024.1.1. 이후 지급분)")
            elif _특수제외 and it.get("related_party") is None and 비과세 > 0:
                기타_주의.append(f"{k}: 2024.1.1. 이후 지급분은 사용자등과 특수관계(시행령 제18조제3항)이면 비과세 없음 — "
                              "related_party를 넣지 않아 특수관계 아님으로 보고 계산(특수관계자면 related_party=true)")
            소득 = amount - 비과세
            원천징수세율 = rule.get("원천징수세율", 0.2)
            원천징수세액 = _trunc_won(소득, 원천징수세율) if 소득 > 0 else 0
            비과세소득 = 비과세
            비과세_합계 += 비과세
            if year < 2020 and 소득 > 0:
                선택불가_소득 += 소득
                선택불가_설명.append(f"직무발명보상금_퇴직후 {소득:,}원(제21조①22호의2는 2020.1.1. 개정 전 제14조③8호가목 열거에 없음)")
            종합소득_합산_기타소득금액 += 소득
            기납부_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 비과세, "필요경비": 0,
                           "소득금액": 소득, "과세구분": "종합", "원천징수세액": 원천징수세액, "근거": basis})
            산식_목록.append(f"{k}: {amount:,}원 − 비과세 {비과세:,}원(한도 {비과세한도:,}원 − 재직 중 비과세 사용 {employment_exempt_used:,}원) = 소득 {소득:,}원, 원천징수 {소득:,} × {원천징수세율 * 100:.0f}% = {원천징수세액:,}원")
            근거_목록.extend(basis)

        elif k == "복권당첨금":
            actual_cost = int(it.get("actual_cost", 0))
            if actual_cost > amount:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"복권당첨금: 구입비 {actual_cost:,}원이 당첨금 {amount:,}원을 초과"]}
            소득 = amount - actual_cost
            필요경비 = actual_cost
            과세최저한 = rule.get("과세최저한", 50000)
            # 제84조: 2023.1.1. 이후 지급분은 당첨금(분할 지급이면 합계) 건별 200만원 이하(2호), 그 전은 기타소득금액 건별 5만원 이하(3호)
            당첨금기준 = rule.get("과세최저한기준") == "당첨금"
            if (amount if 당첨금기준 else 소득) <= 과세최저한:
                최저한설명 = (f"당첨금 {amount:,}원 ≤ {과세최저한:,}원(제84조2호, 2023.1.1. 이후 지급분)" if 당첨금기준
                          else f"소득금액 {소득:,}원 ≤ {과세최저한:,}원(제84조3호)")
                소득, 원천징수세액, 과세구분표시 = 0, 0, "과세최저한"
            else:
                원천징수세액, 세율설명 = _기타소득_분리_원천징수(소득, rule)
                과세구분표시 = "분리과세"
            분리과세_기타소득금액 += 소득
            분리과세_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": 필요경비,
                           "소득금액": 소득, "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            if 과세구분표시 == "과세최저한":
                산식_목록.append(f"{k}: {amount:,}원 − 구입비 {actual_cost:,}원 → {최저한설명} 과세최저한으로 과세 제외, 원천징수 0")
            else:
                산식_목록.append(f"{k}: {amount:,}원 − 구입비 {actual_cost:,}원 = 소득금액 {소득:,}원, 원천징수 {세율설명} = {원천징수세액:,}원 (제14조③8호라목 무조건 분리과세, 제129조①6호)")
            근거_목록.extend(basis)

        elif k == "승마투표권환급금":
            unit_bet = int(it.get("unit_bet", 0))
            # 적중한 개별투표당 환급금(기본: 이 항목의 환급금), 건별 권면 표시 금액 합계(제84조1호)
            개별환급금 = int(it.get("per_bet_refund", amount))
            if unit_bet > amount or 개별환급금 > amount:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"승마투표권환급금: 단위투표금액 {unit_bet:,}원·개별투표당 환급금 {개별환급금:,}원은 환급금 {amount:,}원을 넘을 수 없음"]}
            소득 = amount - unit_bet
            # 2016.6.30.까지 원인 발생분(법률 제13558호 부칙): 제84조1호 = 권면 합계 10만원 이하이고 단위투표금액당 환급금이 단위투표금액의 100배 이하
            종전84 = False
            if year == 2016:
                if not it.get("occurred_on"):
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": ["승마투표권환급금: 2016년은 과세최저한(제84조1호)이 2016.7.1.에 바뀜 — occurred_on(환급금 지급 원인 발생일 YYYY-MM-DD) 필요"]}
                종전84 = str(it["occurred_on"]) < "2016-07-01"
            # 제84조1호 가·나목: 권면 합계 요건을 빼고 먼저 본다
            if 종전84:
                가목 = False
                나목 = unit_bet > 0 and 개별환급금 <= unit_bet * 100
            else:
                가목 = 개별환급금 <= 100000
                나목 = unit_bet > 0 and 개별환급금 <= unit_bet * 100 and 개별환급금 <= 2000000
            과세최저한_조건 = False
            if 가목 or 나목:
                if it.get("ticket_total") in (None, ""):
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"승마투표권환급금 {amount:,}원: 과세최저한(소득세법 제84조1호)은 건별 권면 표시 금액 합계가 10만원 이하여야 함 — ticket_total(권면 금액 합계) 입력 필요"]}
                ticket_total = int(it["ticket_total"])
                과세최저한_조건 = ticket_total <= 100000
            if 과세최저한_조건:
                소득, 원천징수세액, 과세구분표시 = 0, 0, "과세최저한"
            else:
                원천징수세액, 세율설명 = _기타소득_분리_원천징수(소득, rule)
                과세구분표시 = "분리과세"
            분리과세_기타소득금액 += 소득
            분리과세_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": unit_bet,
                           "소득금액": 소득, "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            if 과세최저한_조건:
                사유 = ("단위투표금액의 100배 이하(2016.6.30.까지 발생분)" if 종전84 else
                      "개별투표당 환급금 10만원 이하(가목)" if 가목 else "단위투표금액의 100배 이하이면서 200만원 이하(나목)")
                산식_목록.append(f"{k}: 권면 합계 {ticket_total:,}원 ≤ 100,000원이고 {사유} → 과세최저한(소득세법 제84조1호)으로 과세 제외, 원천징수 0")
            else:
                산식_목록.append(f"{k}: 환급금 {amount:,}원 − 단위투표금액 {unit_bet:,}원 = 소득금액 {소득:,}원, 원천징수 {세율설명} = {원천징수세액:,}원 (소득세법 제21조①4호·제37조①1호, 제14조③8호마목 무조건 분리과세)")
            근거_목록.extend(basis)

        elif k == "슬롯머신당첨금":
            stake = int(it.get("stake", 0))
            if stake > amount:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"슬롯머신당첨금: 투입금액 {stake:,}원이 당첨금 {amount:,}원을 초과"]}
            # 제84조2호: 2016.6.30.까지 발생분 건별 500만원 미만, 2016.7.1.부터 건별 200만원 이하(법률 제13558호 부칙)
            종전84 = False
            if year == 2016:
                if not it.get("occurred_on"):
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": ["슬롯머신당첨금: 2016년은 과세최저한(제84조2호)이 2016.7.1.에 바뀜(500만원 미만 → 200만원 이하) — occurred_on(당첨일 YYYY-MM-DD) 필요"]}
                종전84 = str(it["occurred_on"]) < "2016-07-01"
            과세최저한 = 5000000 if 종전84 else 2000000
            if (amount < 과세최저한) if 종전84 else (amount <= 과세최저한):
                소득, 원천징수세액, 과세구분표시 = 0, 0, "과세최저한"
            else:
                소득 = amount - stake      # 제37조①2호: 당첨 당시 슬롯머신등에 투입한 금액이 필요경비
                원천징수세액, 세율설명 = _기타소득_분리_원천징수(소득, rule)
                과세구분표시 = "분리과세"
            분리과세_기타소득금액 += 소득
            분리과세_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": stake,
                           "소득금액": 소득, "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            if 과세구분표시 == "과세최저한":
                산식_목록.append(f"{k}: 당첨금 {amount:,}원 " + ("< 5,000,000원(2016.6.30.까지 발생분)" if 종전84 else "≤ 2,000,000원") + " → 과세최저한(소득세법 제84조2호)으로 과세 제외, 원천징수 0")
            else:
                산식_목록.append(f"{k}: 당첨금 {amount:,}원 − 투입금액 {stake:,}원 = 소득금액 {소득:,}원, 원천징수 {세율설명} = {원천징수세액:,}원 (소득세법 제21조①14호·제37조①2호, 제14조③8호마목 무조건 분리과세)")
            근거_목록.extend(basis)

        elif k == "서화골동품양도":
            held = int(it.get("held_years", 0) or 0)
            actual = int(it.get("actual_cost", 0) or 0)
            # 2020.2.11. 개정 시행령 부칙 제36조: 시행일이 속하는 과세기간 전 발생분만 종전 규정 → 2020 과세기간 전체가 구간제
            구간제 = year >= 2020
            if it.get("business_setup") and year >= 2021:
                과세구분표시, 소득, 원천징수세액, 필요경비, 비과세 = "제외", 0, 0, 0, 0
                산식_목록.append(f"{k}: 사업장을 갖추는 등 사업 형태 거래 → 기타소득이 아니라 사업소득(소득세법 제21조②, 2021.1.1. 이후)")
            elif it.get("museum"):
                과세구분표시, 소득, 원천징수세액, 필요경비, 비과세 = "비과세", 0, 0, 0, amount
                산식_목록.append(f"{k}: 박물관·미술관 양도 {amount:,}원 → 비과세(소득세법 제12조5호)")
            elif it.get("living_domestic_artist") or amount < rule.get("과세기준가액", 60000000):
                과세구분표시, 소득, 원천징수세액, 필요경비, 비과세 = "제외", 0, 0, 0, 0
                사유 = "양도일 현재 생존한 국내 원작자 작품" if it.get("living_domestic_artist") else "개당·점당 6천만원 미만"
                산식_목록.append(f"{k}: {amount:,}원 — {사유} → 과세 대상 아님(소득세법 시행령 제41조⑭)")
            else:
                if 구간제:   # 2020 과세기간부터: 1억 이하 90%, 초과분 80%(보유 10년 이상 90%)
                    율경비 = _floor_won(amount, 0.9) if (held >= 10 or amount <= 100000000) else 90_000_000 + _floor_won(amount - 100000000, 0.8)
                    율설명 = '보유 10년 이상 90%' if held >= 10 else ('1억 이하 90%' if amount <= 100000000 else '1억까지 90%·초과분 80%')
                else:        # 2019 과세기간까지: 받은 금액의 80%(보유 10년 이상 90%)
                    율경비 = _trunc_won(amount, 0.9 if held >= 10 else 0.8)
                    율설명 = '2019년까지 — ' + ('보유 10년 이상 90%' if held >= 10 else '80%')
                필요경비 = max(율경비, actual)
                소득 = amount - 필요경비
                원천징수세액 = _trunc_won(소득, rule.get("원천징수세율", 0.2))
                과세구분표시, 비과세 = "분리과세", 0
                분리과세_기타소득금액 += 소득
                분리과세_원천징수세액 += 원천징수세액
                산식_목록.append(f"{k}: {amount:,}원 − 필요경비 max(율 {율경비:,}, 실제 {actual:,}) = 소득금액 {소득:,}원"
                                 f"({율설명}), 원천징수 20% = {원천징수세액:,}원 (무조건 분리과세, 시행령 제87조2호)")
            비과세_합계 += 비과세
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 비과세, "필요경비": 필요경비,
                           "소득금액": 소득, "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            근거_목록.extend(basis)

        elif k in ("산업재산권대여", "공익사업지상권대여", "일시적인적용역", "주택입주지체상금"):
            수입일 = str(it.get("receipt_date") or "")
            if 수입일:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", 수입일) or int(수입일[:4]) != year:
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"{k}: receipt_date '{수입일}'는 {year}년 안의 YYYY-MM-DD여야 함"]}
                rule = vocab.rule_on(k, int(수입일.replace("-", "")))
                basis = vocab.basis_on(k, int(수입일.replace("-", "")))
            elif "필요경비율" not in rule:
                # 시행령 제87조: 2018.3.31.까지 발생분 1호나목 100분의 80, 2018.4.1.부터 1호의2 100분의 70(2018.2.13. 개정)
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"{k}({year}년): 필요경비율이 해당 연도 중에 바뀜(2018.3.31.까지 발생분 80%, 2018.4.1.부터 70% — 소득세법 시행령 제87조1호나목·1호의2) — receipt_date(YYYY-MM-DD, 받은 날) 입력 필요"]}
            필요경비율 = rule.get("필요경비율", 0)
            actual_expense = int(it.get("actual_cost", it.get("actual_expense", 0)))
            과세대상금액 = amount
            필요경비 = min(과세대상금액, max(과세대상금액 * 필요경비율, actual_expense))
            소득 = amount - 필요경비
            원천징수세율 = rule.get("원천징수세율", 0.2)
            원천징수세액 = _trunc_won(소득, 원천징수세율) if 소득 > 0 else 0
            # 과세최저한(소득세법 제84조3호): 건별 기타소득금액이 5만원 이하이면 과세하지 않음
            과세최저한 = rule.get("과세최저한", 50000)
            if 소득 <= 과세최저한:
                소득 = 0
                원천징수세액 = 0
                과세구분표시 = "과세최저한"
            else:
                과세구분표시 = "종합"
            종합소득_합산_기타소득금액 += 소득
            기납부_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": int(필요경비),
                           "소득금액": int(소득), "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            if rule.get("주의"): 산식_목록.append(f"{k} 주의: {rule['주의']}")
            if 수입일 and year == 2018:
                산식_목록.append(f"{k}: 받은 날 {수입일} → 2018.3.31.까지 발생분 80%, 2018.4.1.부터 70%(시행령 제87조1호나목·1호의2) 중 {필요경비율 * 100:.0f}% 적용")
            if 소득 == 0:
                산식_목록.append(f"{k}: {amount:,}원 − 필요경비 {int(필요경비):,}원 = 소득금액 {int(amount - 필요경비):,}원 → 건별 5만원 이하 과세최저한(제84조3호)으로 과세 제외, 원천징수 0")
            else:
                산식_목록.append(f"{k}: {amount:,}원 × 필요경비율 {필요경비율 * 100:.0f}% = {int(amount * 필요경비율):,}원, 실제경비 {actual_expense:,}원 → 필요경비 max({int(amount * 필요경비율):,}, {actual_expense:,}) = {int(필요경비):,}원, 소득 {int(소득):,}원, 원천징수 {int(소득):,} × {원천징수세율 * 100:.0f}% = {원천징수세액:,}원")
            근거_목록.extend(basis)

    # 선택적 분리과세 판정(제14조③8호가목): 열거된 호의 원천징수된 기타소득금액 합계가 300만원 이하
    # 뇌물·배임수재·알선수재(23·24호)는 열거 밖. 2019년 이전은 22호의2와 원천징수되지 않은 계약금 대체 위약금도 열거 밖(2019.12.31. 개정, 2020.1.1. 시행)
    _뇌물등_소득 = sum(h["소득금액"] for h in 항목별 if h["kind"] in ("뇌물", "배임수재", "알선수재"))
    _종합대상_소득 = sum(h["소득금액"] for h in 항목별 if h["과세구분"] == "종합" and h["kind"] not in ("뇌물", "배임수재", "알선수재")) - 선택불가_소득

    선택적_분리과세_가능 = _종합대상_소득 > 0 and _종합대상_소득 <= 3_000_000
    선택적_분리과세_적용시_종합합산_기타소득금액 = (_뇌물등_소득 + 선택불가_소득) if 선택적_분리과세_가능 else 종합소득_합산_기타소득금액
    if 선택불가_설명:
        산식_목록.append("선택적 분리과세 대상 아님(반드시 종합과세): " + ", ".join(선택불가_설명))

    return _ok({
        "종합소득_합산_기타소득금액": int(종합소득_합산_기타소득금액),
        "기납부_원천징수세액": int(기납부_원천징수세액),
        "분리과세_기타소득금액": int(분리과세_기타소득금액),
        "분리과세_원천징수세액": int(분리과세_원천징수세액),
        "비과세_합계": int(비과세_합계),
        "선택적_분리과세_가능": 선택적_분리과세_가능,
        "선택적_분리과세_적용시_종합합산_기타소득금액": int(선택적_분리과세_적용시_종합합산_기타소득금액),
    }, 근거_목록, 항목별=항목별, 산식=산식_목록, **({"주의": 기타_주의} if 기타_주의 else {}))


# ── 종교인소득(기타소득 제21조①26호) ──────────────────
# 2018.1.1. 시행 — 부칙 <제13558호,2015.12.15> 제1조 단서: "제12조, 제14조, 제21조, 제73조, 제80조, 제145조의3,
# 제155조의6, 제164조 및 제170조의 개정규정은 2018년 1월 1일부터 시행한다." → 2016·2017 과세기간은 과세 전.
# 연도표: (부터, 까지, 값, 근거). 까지=None이면 2026까지.
_종교인_식사대_월한도 = [
    (2018, 2022, 100_000, "시행령 제19조②2호 월 10만원 이하 식사대"),
    # 부칙 <대통령령 제33267호,2023.2.28> 제2조: 이 영 시행일이 속하는 과세기간에 발생하는 소득부터 적용
    (2023, None, 200_000, "시행령 제19조②2호 월 20만원 이하 식사대(개정 2023.2.28, 부칙 제2조 — 2023 과세기간 발생분부터)"),
]
_종교인_보육_월한도 = [
    (2018, 2023, 100_000, False, "소득세법 제12조5호아목4) 출산·6세 이하 자녀 보육 월 10만원 이내"),
    # 부칙 <제19933호,2023.12.31> 제1조 2024.1.1. 시행, 제2조③ 시행 전 지급분은 종전 한도
    (2024, 2025, 200_000, False, "소득세법 제12조5호아목4) 월 20만원 이내(개정 2023.12.31, 2024.1.1. 이후 지급분 — 부칙 제2조③)"),
    # 부칙 <제21221호,2025.12.23> 제1조 2026.1.1. 시행, 제3조 시행 이후 지급받는 소득분부터
    (2026, None, 200_000, True, "소득세법 제12조5호아목4) 해당 자녀 1명당 월 20만원 이내(개정 2025.12.23, 부칙 제3조 — 2026.1.1. 이후 지급분)"),
]
_종교인_자가운전_임차포함 = [
    (2018, 2024, False, "시행령 제19조③2호 본인 소유 차량 — 월 20만원 이내"),
    # 부칙 <대통령령 제35349호,2025.2.28> 제4조: 이 영 시행일이 속하는 과세기간에 지급받는 소득분부터 적용
    (2025, None, True, "시행령 제19조③2호 소유하거나 본인 명의로 임차한 차량 — 월 20만원 이내(개정 2025.2.28, 부칙 제4조 — 2025 과세기간 지급분부터)"),
]
# 시행령 제87조3호 표(2018~2026 같은 표 — 기준일별 law_article로 대조): (구간 상한, 기본액, 초과분 비율, 구간 하한)
_종교인_필요경비표 = [(20_000_000, 0, 0.8, 0), (40_000_000, 16_000_000, 0.5, 20_000_000),
                     (60_000_000, 26_000_000, 0.3, 40_000_000), (None, 32_000_000, 0.2, 60_000_000)]


def _연도값(표, year):
    for row in 표:
        if row[0] <= year and (row[1] is None or year <= row[1]):
            return row[2:]
    raise C.NoYearTable(f"{year}년 종교인소득 연도표 없음")


def _종교인_필요경비_표(받은금액: int) -> tuple[int, str]:
    for 상한, 기본, 율, 하한 in _종교인_필요경비표:
        if 상한 is None or 받은금액 <= 상한:
            금액 = int(기본 + (받은금액 - 하한) * 율)
            if 기본 == 0:
                return 금액, f"{받은금액:,} × {율 * 100:.0f}% = {금액:,}"
            return 금액, f"{기본:,} + ({받은금액:,} − {하한:,}) × {율 * 100:.0f}% = {금액:,}"
    raise ValueError("필요경비 표 구간 없음")


@mcp.tool(annotations=CALC)
@_guard
def religious_income(year: YEAR,
                     amount: Annotated[int, Field(strict=True, description="해당 과세기간에 종교단체로부터 받은 금액 총액(원, 아래 비과세 지급액 포함)", ge=0)],
                     scholarship: Annotated[int, Field(strict=True, description="학자금(원) — 종교 활동 관련 교육·훈련을 위한 학교·평생교육시설 입학금·수업료 등(시행령 제19조제1항), 전액 비과세", ge=0)] = 0,
                     meals_in_kind: Annotated[int, Field(strict=True, description="종교단체가 현물로 제공한 식사·음식물(원), 전액 비과세(시행령 제19조제2항제1호)", ge=0)] = 0,
                     meal_allowance: Annotated[int, Field(strict=True, description="식사대(원)", ge=0)] = 0,
                     meal_months: Annotated[int | None, Field(description="식사대를 받은 개월 수(1~12)", ge=1, le=12)] = None,
                     meal_provided: Annotated[bool | None, Field(description="식사(현물)를 제공받았는지 — true면 식사대는 과세(시행령 제19조제2항제2호)")] = None,
                     vehicle_allowance: Annotated[int, Field(strict=True, description="자가운전보조금(원) — 실제 여비 대신 종교단체 지급기준에 따라 받은 금액", ge=0)] = 0,
                     vehicle_months: Annotated[int | None, Field(description="자가운전보조금을 받은 개월 수(1~12)", ge=1, le=12)] = None,
                     vehicle: Annotated[Literal["본인소유", "본인명의임차", "기타"] | None, Field(description="차량: 본인소유|본인명의임차(2025~ 비과세)|기타")] = None,
                     expense_reimbursement: Annotated[int, Field(strict=True, description="일직·숙직료, 실비 정도의 여비, 재해로 받은 지급액(원), 전액 비과세(시행령 제19조제3항제1호·제2호·제4호)", ge=0)] = 0,
                     religious_activity_fund: Annotated[int, Field(strict=True, description="종교활동비(원) — 규약·의결기구 결정 지급기준에 따라 종교 활동에 쓰도록 받은 금액·물품, 전액 비과세(시행령 제19조제3항제3호·제12조18호)", ge=0)] = 0,
                     childcare_allowance: Annotated[int, Field(strict=True, description="출산·보육 관련 지급액(원, 본인·배우자 출산 또는 6세 이하 자녀 보육)", ge=0)] = 0,
                     childcare_months: Annotated[int | None, Field(description="출산·보육 지급액을 받은 개월 수(1~12)", ge=1, le=12)] = None,
                     childcare_children: Annotated[int | None, Field(description="출산 자녀 또는 과세기간 개시일 기준 6세 이하 자녀 수(0이면 전액 과세)", ge=0)] = None,
                     housing_benefit: Annotated[int, Field(strict=True, description="사택 제공 이익(원, 시행규칙 사택 요건 충족분), 전액 비과세", ge=0)] = 0,
                     actual_expense: Annotated[int, Field(strict=True, description="실제 소요된 필요경비(원) — 표 금액보다 크면 이 금액(시행령 제87조3호 단서)", ge=0)] = 0,
                     withheld: Annotated[bool | None, Field(description="종교단체가 원천징수(간이세액표·연말정산)를 했는지 — 선택적 분리과세·신고의무 판단용, 모르면 생략")] = None,
                     route: Annotated[Literal["기타소득", "근로소득"], Field(description="기타소득(기본) | 근로소득(근로소득으로 원천징수·신고를 선택한 경우 — 이 도구는 계산하지 않고 안내)")] = "기타소득") -> dict:
    """Religious worker income as other income: exemptions, expenses, withholding (종교인소득).
    종교인소득(소득세법 제21조제1항제26호, 2018.1.1. 시행) 기타소득 계산 — 비과세(제12조5호아목) → 필요경비 표(시행령 제87조3호) → 기타소득금액 → 선택적 분리과세 가능 여부·원천징수·신고 안내.
    언제: 목사·신부·승려 등 종교관련종사자가 종교단체로부터 받은 사례비 등의 종교인소득금액을 기타소득으로 계산할 때(2018~2026 귀속).
    입력: 귀속연도(2018~2026, 2016·2017은 과세 전이라 오류) → year, 받은 금액 총액 → amount,
      비과세 항목 → scholarship(학자금)·meals_in_kind(현물 식사)·meal_allowance+meal_months+meal_provided(식사대 월 10만원, 2023~ 20만원)·
      vehicle_allowance+vehicle_months+vehicle(자가운전보조금 월 20만원, 본인명의임차는 2025~)·expense_reimbursement(일직·숙직료·실비 여비·재해 지급액)·
      religious_activity_fund(종교활동비)·childcare_allowance+childcare_months+childcare_children(출산·보육 월 10만원, 2024~ 20만원, 2026~ 자녀 1명당 20만원)·housing_benefit(사택),
      실제 필요경비 → actual_expense, 원천징수 여부 → withheld, 계산 경로 → route(기타소득|근로소득).
    결과: 비과세 항목별·과세대상 받은 금액·필요경비(표 금액 vs 실제)·기타소득금액·선택적 분리과세 가능 여부(제14조제3항제8호가목 — 26호 열거, 300만원 이하·원천징수된 소득)·원천징수·신고 안내·근거·연도표.
    지원하지 않음: 근로소득 선택 경로 계산(earned_income_gross_pay + wage_income_tax로 계산), 간이세액표 월별 원천징수세액·연말정산 세액, 비과세 요건(학자금 대상 학교, 사택 요건) 자체의 판정, 퇴직소득 해당 여부(시행령 제42조의2제4항제4호), 다른 기타소득과의 300만원 합산 판정."""
    # 금액 칸은 strict int — bool(True=1원)·문자열은 검증 단계에서 거부
    문제: list[str] = []
    if year < 2018:
        문제.append(f"{year}년은 종교인소득 과세 전 — 소득세법 제21조①26호는 2018.1.1. 시행(부칙 <제13558호,2015.12.15> 제1조 단서)")
    근로_안내 = ("종교인소득을 근로소득으로 원천징수하거나 확정신고하면 근로소득으로 본다(소득세법 제21조"
               + ("③" if year <= 2020 else "④") + " — 2018~2020 ③, 2021~ ④). 그 경우 비과세는 제12조3호(근로소득 비과세)로 보고 "
               "earned_income_gross_pay(총급여) → wage_income_tax(근로소득공제·산출세액)로 계산한다.")
    if route == "근로소득":
        문제.append("route='근로소득' — 이 도구는 기타소득 경로만 계산. " + 근로_안내)
    if meal_allowance > 0 and (meal_months is None or meal_provided is None):
        문제.append("식사대가 있으면 meal_months(개월 수)와 meal_provided(현물 식사 제공 여부)가 필요")
    if vehicle_allowance > 0 and (vehicle_months is None or vehicle is None):
        문제.append("자가운전보조금이 있으면 vehicle_months(개월 수)와 vehicle(본인소유|본인명의임차|기타)이 필요")
    if childcare_allowance > 0 and (childcare_months is None or childcare_children is None):
        문제.append("출산·보육 지급액이 있으면 childcare_months(개월 수)와 childcare_children(출산 자녀 또는 개시일 기준 6세 이하 자녀 수)이 필요")
    비과세_입력합 = (scholarship + meals_in_kind + meal_allowance + vehicle_allowance + expense_reimbursement
                + religious_activity_fund + childcare_allowance + housing_benefit)
    if not 문제 and 비과세_입력합 > amount:
        문제.append(f"비과세 항목 입력 합계 {비과세_입력합:,}원이 받은 금액 총액 {amount:,}원보다 큼 — amount는 비과세 지급액을 포함한 총액")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}

    식사월한도, 식사근거 = _연도값(_종교인_식사대_월한도, year)
    보육월한도, 보육자녀별, 보육근거 = _연도값(_종교인_보육_월한도, year)
    임차포함, 차량근거 = _연도값(_종교인_자가운전_임차포함, year)

    비과세: list[dict] = []
    산식: list[str] = []

    def _add(항목, 받은, 비과세액, 근거, 사유=""):
        if 받은 > 0:
            비과세.append({"항목": 항목, "받은금액": 받은, "비과세": 비과세액, "과세": 받은 - 비과세액, "근거": 근거, **({"사유": 사유} if 사유 else {})})

    _add("학자금", scholarship, scholarship, "소득세법 제12조5호아목1), 시행령 제19조①")
    _add("현물 식사", meals_in_kind, meals_in_kind, "소득세법 제12조5호아목2), 시행령 제19조②1호")
    if meal_allowance:
        if meal_provided:
            _add("식사대", meal_allowance, 0, 식사근거, "현물 식사를 제공받아 식사대는 과세(시행령 제19조②2호)")
        else:
            nt = min(meal_allowance, 식사월한도 * meal_months)
            _add("식사대", meal_allowance, nt, 식사근거, f"min({meal_allowance:,}, 월 {식사월한도:,} × {meal_months}개월)")
    if vehicle_allowance:
        if vehicle == "본인소유" or (vehicle == "본인명의임차" and 임차포함):
            nt = min(vehicle_allowance, 200_000 * vehicle_months)
            _add("자가운전보조금", vehicle_allowance, nt, 차량근거, f"min({vehicle_allowance:,}, 월 200,000 × {vehicle_months}개월)")
        else:
            사유 = ("본인 명의 임차 차량은 2025 과세기간부터 비과세(시행령 제19조③2호 개정 2025.2.28, 부칙 제4조) — 전액 과세"
                  if vehicle == "본인명의임차" else "본인 소유(2025~ 본인 명의 임차 포함) 차량이 아님 — 전액 과세")
            _add("자가운전보조금", vehicle_allowance, 0, 차량근거, 사유)
    _add("일직·숙직료·실비 여비·재해 지급액", expense_reimbursement, expense_reimbursement, "소득세법 제12조5호아목3), 시행령 제19조③1·2·4호")
    _add("종교활동비", religious_activity_fund, religious_activity_fund, "소득세법 제12조5호아목3), 시행령 제19조③3호·제12조18호")
    if childcare_allowance:
        if childcare_children == 0:
            _add("출산·보육", childcare_allowance, 0, 보육근거, "출산 자녀·개시일 기준 6세 이하 자녀 없음 — 전액 과세")
        else:
            배수 = childcare_children if 보육자녀별 else 1
            nt = min(childcare_allowance, 보육월한도 * 배수 * childcare_months)
            사유 = (f"min({childcare_allowance:,}, 월 {보육월한도:,} × 자녀 {배수}명 × {childcare_months}개월)" if 보육자녀별
                  else f"min({childcare_allowance:,}, 월 {보육월한도:,} × {childcare_months}개월) — {year}년은 자녀 수와 관계없이 1인당 월 한도")
            _add("출산·보육", childcare_allowance, nt, 보육근거, 사유)
    _add("사택 제공 이익", housing_benefit, housing_benefit, "소득세법 제12조5호아목5)")

    비과세_합계 = sum(b["비과세"] for b in 비과세)
    과세대상 = amount - 비과세_합계
    표금액, 표산식 = _종교인_필요경비_표(과세대상)
    필요경비 = max(표금액, actual_expense)
    소득금액 = 과세대상 - 필요경비 if 과세대상 > 필요경비 else 0
    산식.append(f"과세대상 받은 금액 = {amount:,} − 비과세 {비과세_합계:,} = {과세대상:,}원")
    산식.append(f"필요경비 표(시행령 제87조3호): {표산식}원")
    산식.append(f"필요경비 = max(표 {표금액:,}, 실제 {actual_expense:,}) = {필요경비:,}원")
    산식.append(f"기타소득금액 = {과세대상:,} − {필요경비:,} = {소득금액:,}원")

    # ── 계산식 단계 — 비과세 한도 판정(현물 식사 제공·차량 요건·자녀 수)은 판단 결과(월 한도·배수)를 입력으로 ──
    계산식_입력 = [{"이름": "받은금액총액", "값": amount, "설명": "종교단체로부터 받은 금액 총액(비과세 지급액 포함)"}]
    비과세식: list[str] = []
    for 이름, 값, 설명 in (("학자금", scholarship, "시행령 제19조① — 전액 비과세"),
                         ("현물식사", meals_in_kind, "시행령 제19조②1호 — 전액 비과세"),
                         ("실비변상", expense_reimbursement, "일직·숙직료·실비 여비·재해 지급액, 시행령 제19조③1·2·4호 — 전액 비과세"),
                         ("종교활동비", religious_activity_fund, "시행령 제19조③3호 — 전액 비과세"),
                         ("사택제공이익", housing_benefit, "제12조5호아목5) — 전액 비과세")):
        if 값:
            계산식_입력.append({"이름": 이름, "값": 값, "설명": 설명}); 비과세식.append(이름)
    계산식 = []

    def _한도식(이름, 받은, 월한도, 월수, 설명, 배수=None):
        계산식_입력.append({"이름": 이름, "값": 받은, "설명": "받은 금액"})
        계산식_입력.append({"이름": f"{이름}_월한도", "값": 월한도, "설명": 설명})
        계산식_입력.append({"이름": f"{이름}_개월수", "값": 월수, "설명": "받은 개월 수"})
        식 = f"MIN({이름},{이름}_월한도*{이름}_개월수" + (f"*{이름}_자녀수)" if 배수 is not None else ")")
        if 배수 is not None:
            계산식_입력.append({"이름": f"{이름}_자녀수", "값": 배수, "설명": "자녀 1명당 한도면 자녀 수, 아니면 1(자녀 없으면 0)"})
        nt = next(b["비과세"] for b in 비과세 if b["항목"] == {"식사대": "식사대", "자가운전보조금": "자가운전보조금", "출산보육": "출산·보육"}[이름])
        계산식.append({"이름": f"{이름}_비과세", "식": 식, "값": nt, "설명": f"MIN(받은 금액, 월 한도 × 개월 수) — {설명}"})
        비과세식.append(f"{이름}_비과세")

    if meal_allowance:
        _한도식("식사대", meal_allowance, 0 if meal_provided else 식사월한도, meal_months,
               "현물 식사를 제공받아 식사대 과세 — 한도 0(시행령 제19조②2호)" if meal_provided else 식사근거)
    if vehicle_allowance:
        ok = vehicle == "본인소유" or (vehicle == "본인명의임차" and 임차포함)
        _한도식("자가운전보조금", vehicle_allowance, 200_000 if ok else 0, vehicle_months,
               차량근거 if ok else f"차량 요건 미충족({vehicle}) — 한도 0, 전액 과세")
    if childcare_allowance:
        배수 = 0 if childcare_children == 0 else (childcare_children if 보육자녀별 else 1)
        _한도식("출산보육", childcare_allowance, 보육월한도, childcare_months, 보육근거, 배수=배수)
    if not 비과세식:
        계산식_입력.append({"이름": "비과세없음", "값": 0, "설명": "비과세 지급액 없음"}); 비과세식.append("비과세없음")
    계산식_입력.append({"이름": "실제필요경비", "값": actual_expense, "설명": "실제 소요된 필요경비(시행령 제87조3호 단서)"})
    계산식 += [
        {"이름": "비과세_합계", "식": "+".join(비과세식), "값": 비과세_합계, "설명": "제12조5호아목·시행령 제19조"},
        {"이름": "과세대상_받은금액", "식": "받은금액총액-비과세_합계", "값": 과세대상, "설명": "받은 금액 − 비과세"},
        {"이름": "필요경비_표금액",
         "식": "ROUNDDOWN(IF(과세대상_받은금액<=20000000,과세대상_받은금액*0.8,IF(과세대상_받은금액<=40000000,16000000+(과세대상_받은금액-20000000)*0.5,"
               "IF(과세대상_받은금액<=60000000,26000000+(과세대상_받은금액-40000000)*0.3,32000000+(과세대상_받은금액-60000000)*0.2))),0)",
         "값": 표금액, "설명": "시행령 제87조3호 표(2천만 이하 80%, 4천만 이하 1,600만+50%, 6천만 이하 2,600만+30%, 초과 3,200만+20%)"},
        {"이름": "필요경비", "식": "MAX(필요경비_표금액,실제필요경비)", "값": 필요경비, "설명": "표 금액과 실제 필요경비 중 큰 금액"},
        {"이름": "기타소득금액", "식": "MAX(과세대상_받은금액-필요경비,0)", "값": 소득금액, "설명": "과세대상 받은 금액 − 필요경비"},
    ]

    if 소득금액 == 0:
        선택 = False; 선택판단 = "기타소득금액 0 — 분리과세 판단 불필요"
    elif 소득금액 > 3_000_000:
        선택 = False; 선택판단 = f"기타소득금액 {소득금액:,}원 > 300만원 — 종합과세(제14조③8호가목)"
    elif withheld is False:
        선택 = False; 선택판단 = "원천징수되지 않은 종교인소득 — 선택적 분리과세 대상 아님, 종합소득 확정신고 필요(제14조③8호가목·제155조의6 후단)"
    elif withheld is None:
        선택 = None; 선택판단 = "기타소득금액 300만원 이하 — 원천징수됐다면 선택적 분리과세 가능(withheld로 확정). 다른 기타소득이 있으면 합계로 판단"
    else:
        선택 = True; 선택판단 = "기타소득금액 300만원 이하·원천징수된 소득 — 종합과세와 분리과세(원천징수로 종결) 중 선택 가능. 다른 기타소득이 있으면 합계로 판단"

    return _ok({
        "비과세_합계": 비과세_합계,
        "과세대상_받은금액": 과세대상,
        "필요경비_표금액": 표금액,
        "필요경비": 필요경비,
        "기타소득금액": 소득금액,
        "선택적_분리과세_가능": 선택,
    }, ["소득세법 제21조①26호(종교인소득)", "소득세법 제12조5호아목·시행령 제19조(비과세)",
        "소득세법 제37조②2호·시행령 제87조3호(필요경비)", "소득세법 제14조③8호가목(26호 열거 — 300만원 이하 선택적 분리과세)",
        "부칙 <제13558호,2015.12.15> 제1조(2018.1.1. 시행)"],
        비과세=비과세, 산식=산식, 계산식_입력=계산식_입력, 계산식=계산식,
        판단={"과세구분": "기타소득(종합과세, 조건부 선택적 분리과세)", "선택적_분리과세": 선택판단,
              "근로소득_선택": 근로_안내},
        원천징수_신고={
            "원천징수": "종교단체는 매월 종교인소득 간이세액표(시행령 제202조④·별표 3의4)로 원천징수하고, 다음 연도 2월분 지급 시(또는 소속관계 종료 시) 연말정산한다(소득세법 제145조의3, 시행령 제202조의4).",
            "원천징수_예외": "종교단체는 원천징수를 하지 않을 수 있고, 그 경우 받은 사람이 종합소득 확정신고를 해야 한다(소득세법 제155조의6).",
            "확정신고_예외": "원천징수(연말정산)된 종교인소득만 있으면 확정신고를 하지 않을 수 있다(소득세법 제73조①4호의2).",
            "이 도구": "간이세액표 월 세액·연말정산 세액은 계산하지 않음 — 종합소득 합산은 income_tax에 기타소득금액을 더해 계산",
        },
        연도표={"식사대_월한도": 식사월한도, "출산·보육_월한도": 보육월한도, "출산·보육_자녀1명당": 보육자녀별,
               "자가운전보조금_본인명의임차_포함": 임차포함, "근거": [식사근거, 보육근거, 차량근거,
               "시행령 제87조3호 필요경비 표 2018~2026 동일(2천만 이하 80%, 4천만 이하 1,600만+50%, 6천만 이하 2,600만+30%, 초과 3,200만+20%)"]})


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


@mcp.tool(annotations=CALC)
@_omit_missing_filing
@_guard
def simplified_vat_return(year: YEAR,
                         business_type: Annotated[str, Field(description="업종 — 어휘 간이과세자_납부세액.적용[].판단.부가가치율 키(소매업·음식점업·제조업·숙박업·건설업·부동산임대업·그 밖의 서비스업 등)")],
                         prior_year_supplies: Annotated[int | None, Field(description="직전연도 공급대가 합계(원) — 세금계산서 미수취 가산세 판정에만 씀. 미수취 매입이 없으면 생략 가능")] = None,
                         bad_debt_confirmed: Annotated[int, Field(description="대손 확정액(기본 0, 납부세액에 영향 없음 — 판단에 명시)")] = 0,
                         prepaid_assessed: Annotated[int, Field(description="예정부과 고지세액")] = 0,
                         business_start: Annotated[str | None, Field(description="사업 개시일 YYYY-MM-DD — 해당 과세기간 신규 개시면 개시일~12.31 공급대가를 12개월 환산해 면제 판정(제69조제3항제1호)")] = None,
                         closed_on: Annotated[str | None, Field(description="휴업·폐업·유형전환일 YYYY-MM-DD — 1.1~그날 공급대가를 12개월 환산해 면제 판정(제69조제3항제2호)")] = None,
                         ledger: Annotated[dict, Field(description="원장형 입력 {공급: [{항목, 금액}], 매입: [{항목, 금액}]} — 금액은 공급대가(부가세 포함). 공급 항목이 없으면 error. 항목명은 어휘 간이과세자_원장항목의 키워드로 역할을 정함. year=2021이면 항목마다 기간('상반기'·'하반기') 또는 공급일(YYYY-MM-DD) 필요")] = ...,
                         entertainment_venue: Annotated[bool, Field(description="음식점업 중 개별소비세법상 과세유흥장소 여부 — 2021.6.30.까지 공급받은 면세농산물등의 의제매입세액 공제율(시행령 제113조제2항제1호)에만 씀")] = False,
                         business_type_before_202107: Annotated[str | None, Field(description="year=2021일 때만: 2021.6.30.까지 공급분에 쓰는 종전 표(5·10·20·30%)의 업종명 — business_type과 이름이 같으면 생략")] = None,
                         e_filing: Annotated[bool | None | MISSING, Field(description="납세자가 직접 전자 확정신고했으면 true, 아니면 false. 미확인은 null로 전달하며, 생략하면 기존처럼 전자신고 공제 없이 계산")] = MISSING,
                         filed_on: Annotated[str | None, Field(description="실제 신고일(YYYY-MM-DD), 생략 시 다음 해 1월 25일 기준")] = None,
                         e_invoice_count: Annotated[int, Field(ge=0, description="공제 요건을 충족한 전자세금계산서 발급 건수: 영수증 발급 대상 간이과세자 제외, 2023.7.1. 이후 공급분 중 2027.12.31.까지 발급·기한 내 전송하고 공제신고서 제출")] = 0,
                         e_invoice_credit_used: Annotated[int, Field(ge=0, description="해당 발급 연도에 이미 적용받은 전자세금계산서 발급세액공제액(원)")] = 0,
                         e_filing_source: Annotated[str | None, Field(description="직접 전자신고 여부의 출처 위치(접수증·신고자료 쪽 등). 출처만 주면 여부는 미확인")] = None) -> dict:
    """VAT simplified taxpayer final VAT return net tax payable (간이과세자 확정신고).
    간이과세자 부가가치세 확정신고 차가감납부세액 계산(부가가치세법 제63조·제68조의2·제69조·제46조).
    언제: 간이과세자의 과세기간(1.1~12.31) 부가가치세 확정신고 시 차가감납부세액을 원래 사실관계에서 계산한다.
    입력:
      · 과세연도(2016~2026) → year, 업종(부가가치세법 시행령 제111조제2항 표의 업종 — 소매업·음식점업·제조업·숙박업·건설업·운수 및 창고업·정보통신업·
        금융 및 보험 관련 서비스업·전문·과학 및 기술서비스업·부동산임대업·그 밖의 서비스업 등, 띄어쓰기·'및' 표기 차이는 같은 업종으로 봄) → business_type.
      · 원장: ledger={공급:[{항목, 금액}], 매입:[{항목, 금액}]}.
        항목명 → 역할 매핑은 어휘 간이과세자_원장항목.판단.공급/매입에서 읽음(항목명에 키워드가 포함되면 해당 역할).
        공급 금액 전부 합(total), 공제 대상 합(카드발급), 마일리지 합(자기마일리지)으로 변환.
        매입도 같은 식으로 변환.
      대손 확정액(기본 0) → bad_debt_confirmed, 직전연도 합계 → prior_year_supplies,
      예정부과 고지세액 → prepaid_assessed,
      사업 개시일 → business_start, 휴업·폐업·유형전환일 → closed_on(있으면 그 기간 공급대가를 12개월로 환산해 면제 판정, 제69조제3항).
      · 2016~2020 과세기간과 2021 과세기간 상반기(2021.6.30.까지 공급하거나 공급받은 분)는 종전 산식: 업종별 부가가치율 5·10·20·30%(전기·가스·증기 및 수도 사업,
        소매업·재생용 재료수집 및 판매업·음식점업, 제조업·농업·임업 및 어업·숙박업·운수 및 통신업, 건설업·부동산임대업·그 밖의 서비스업), 매입세액 × 부가가치율 공제,
        음식점업·제조업의 면세농산물등 의제매입세액 공제(과세유흥장소면 entertainment_venue=true), 카드 발행세액공제 음식점업·숙박업 2.6%.
        year=2021은 ledger 항목마다 기간('상반기'·'하반기') 또는 공급일을 넣고, 종전 표의 업종명이 다르면 business_type_before_202107에 넣는다(법률 제17653호 부칙 제8조·제10조~제13조).
    전자 공제: 직접 전자 확정신고 → e_filing, 실제 신고일 → filed_on, 공제 요건을 충족한 발급 건수 → e_invoice_count, 같은 해 기공제액 → e_invoice_credit_used.
    e_filing을 명시하면 전자신고_인계에 조건값·출처(e_filing_source)·법적 근거·공제액을 담는다. null이면 접수증 확인 질문을 반환하고 세액 확정을 보류한다.
    결과: 판단(항목·결론·근거)·계산(과세표준·부가가치율·납부세액·공제·가산세)·결과(납부의무면제·예정부과세액_공제·차가감납부세액(음수면 환급세액, 제67조제2항)·환급세액)·산식·근거."""

    from .engine.calc_vat import (
        SIMPLIFIED_E_FILING_BASIS, SIMPLIFIED_E_INVOICE_BASIS, default_filed_on, simplified_electronic_credits,
    )

    filing = None
    if e_filing is MISSING and e_filing_source is None:
        e_filing = False
    else:
        if e_filing is MISSING:  # 출처만으로는 신고 방식을 알 수 없다.
            e_filing = None
        filing = {
            "직접_전자신고": e_filing, "출처": e_filing_source, "근거": SIMPLIFIED_E_FILING_BASIS,
            "과세연도": year, "공제_기준일": filed_on or default_filed_on(year, "2"), "단위": "원",
        }
        if e_filing is None:
            return {
                "전자신고_인계": {**filing, "공제액": None},
                "다음_행동": {"담당": "세무 담당자", "질문": "신고 접수증에서 납세자가 직접 전자 확정신고한 사실이 확인됩니까?"},
                "안내": "신고 방식을 확인한 뒤 e_filing에 true 또는 false를 넣어 다시 계산하세요.",
            }

    # ── 빈 원장 거부 ──
    if not ledger.get("공급"):
        return {"error": "입력 확인 필요 — 원장 항목이 없음",
                "허용값": {"공급": {"필수": "공급 항목 목록 [{항목, 금액}]"},
                           "매입": {"선택": "매입 항목 목록 [{항목, 금액}]"}}}

    # 2016~2020 과세기간·2021 과세기간(상반기 종전 + 하반기 개정, 법률 제17653호 부칙 제8조·제10조~제13조)은 종전 산식 모듈에서 계산
    if year < 2022:
        from .engine.calc_vat_simplified_old import simplified_return_old
        result = simplified_return_old(year, business_type, ledger, bad_debt_confirmed=bad_debt_confirmed, prior_year_supplies=prior_year_supplies,
                                       prepaid_assessed=prepaid_assessed, business_start=business_start, closed_on=closed_on,
                                       entertainment_venue=entertainment_venue, business_type_before_202107=business_type_before_202107,
                                       annualize=_simplified_annualize, e_filing=e_filing, filed_on=filed_on,
                                       e_invoice_count=e_invoice_count, e_invoice_credit_used=e_invoice_credit_used)
        return _attach_vat_filing(result, filing)
    if entertainment_venue or business_type_before_202107:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["entertainment_venue·business_type_before_202107은 2021.6.30.까지 공급분(year 2016~2021)에만 씀"]}

    # ── 원장형 입력 처리 ──
    원장항목_규칙 = vocab.rule("간이과세자_원장항목", year)
    공급_역할목록 = 원장항목_규칙.get("공급", {})
    매입_역할목록 = 원장항목_규칙.get("매입", {})

    총공급대가 = 0
    카드발급 = 0
    자기마일리지 = 0
    세금계산서수취 = 0
    계산서수취 = 0
    미수취매입 = 0
    면세농산물 = 0
    문제_항목 = []

    for 공급항목 in ledger.get("공급", []):
        항목명 = 공급항목.get("항목", "")
        금액 = int(공급항목.get("금액", 0))
        총공급대가 += 금액
        역할_찾음 = False
        for 역할명, 역할정보 in 공급_역할목록.items():
            for kw in 역할정보.get("키워드", []):
                if kw in 항목명:
                    if 역할명 == "발급세액공제대상":
                        카드발급 += 금액
                    elif 역할명 == "과세표준제외":
                        자기마일리지 += 금액
                    역할_찾음 = True
                    break
            if 역할_찾음:
                break
        if not 역할_찾음:
            문제_항목.append(항목명)

    for 매입항목 in ledger.get("매입", []):
        항목명 = 매입항목.get("항목", "")
        금액 = int(매입항목.get("금액", 0))
        역할_찾음 = False
        for 역할명, 역할정보 in 매입_역할목록.items():
            for kw in 역할정보.get("키워드", []):
                if kw in 항목명:
                    if 역할명 == "세금계산서등수취":
                        세금계산서수취 += 금액
                    elif 역할명 == "세금계산서미수취":
                        미수취매입 += 금액
                    elif 역할명 == "계산서수취":
                        계산서수취 += 금액
                    elif 역할명 == "면세농산물":
                        면세농산물 += 금액
                    역할_찾음 = True
                    break
            if 역할_찾음:
                break
        if not 역할_찾음:
            문제_항목.append(항목명)

    if 문제_항목:
        허용값 = {역할명: {"키워드": 역할정보.get("키워드", [])} for 역할명, 역할정보 in {**공급_역할목록, **매입_역할목록}.items()}
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"어휘에 없는 항목명: {', '.join(문제_항목)}"], "허용값": 허용값}

    # 업종 유효성 검사 — vocab.rule에서 연도별로 부가가치율 표 읽기
    vat_rule = vocab.rule("간이과세자_납부세액", year)
    부가가치율표 = vat_rule["부가가치율"]
    if not 부가가치율표:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"year={year}의 부가가치율 표를 vocab에서 읽을 수 없음"],
                "허용값": {}, "안내": "연도표 없는 해는 추정하지 않음"}
    if business_type not in 부가가치율표:
        # 법령 표(영 제111조②) 표기 — 띄어쓰기·'및'·가운뎃점·'관련' 차이는 같은 업종으로, 흔한 줄임말은 어휘 업종_별칭으로
        def _업종키(t):
            return re.sub(r"[\s·ㆍ・,]|및|관련", "", str(t))
        찾은 = vat_rule.get("업종_별칭", {}).get(_업종키(business_type)) or next(
            (k for k in 부가가치율표 if _업종키(k) == _업종키(business_type)), None)
        if 찾은 in 부가가치율표:
            business_type = 찾은
    if business_type not in 부가가치율표:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"business_type='{business_type}' 은(는) 지원하지 않음"],
                "허용값": {k: {"설명": f"부가가치율 {v}"} for k, v in 부가가치율표.items()},
                "안내": "허용 업종 목록에서 선택하세요."}
    대손확정 = int(bad_debt_confirmed)
    if prior_year_supplies is None:
        if 미수취매입 > 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"세금계산서 미수취 매입 {미수취매입:,}원이 있어 가산세 판정에 prior_year_supplies(직전연도 공급대가)가 필요"]}
        prior_year_supplies = 0   # 미수취 매입이 없으면 가산세 0이라 값과 무관
    직전연도 = int(prior_year_supplies)
    예정고지 = int(prepaid_assessed)

    부가가치율 = 부가가치율표[business_type]

    # 1. 과세표준 = total − self_mileage (영 제61조②9호)
    과세표준 = 총공급대가 - 자기마일리지

    # 2. 납부세액 = 과세표준 × 부가가치율 × 10% (제63조②). 원 미만 절사
    납부세액 = _floor_won(과세표준, 부가가치율, 0.1)

    # 3. 납부의무 면제: 과세표준(공급대가 합계) < 기준(그해) → 모두 0 (제69조①)
    면제기준_rule = vocab.rule("간이과세자_납부의무면제", year)
    면제기준 = 면제기준_rule["기준"]
    # 기본 판단 기준과 적용 기간 기준 중 연도별로 vocab.basis에서 정함 — rule이 이미 적용 블록 기준으로 덮어쓴 값을 반환
    면제판정_공급대가, 환산_개월수 = _simplified_annualize(총공급대가, year, business_start, closed_on)
    납부의무면제 = 면제판정_공급대가 < 면제기준

    # 공제·가산에 필요한 규칙(면제 여부와 무관하게 연도별로 vocab에서 읽기)
    세금계산서수취공제_rule = vocab.rule("세금계산서등수취세액공제", year)
    세금계산서수취공제율 = 세금계산서수취공제_rule["공제율"]
    카드공제_rule = vocab.rule("신용카드매출전표등발급세액공제", year)
    카드공제율 = 카드공제_rule["공제율"]
    카드공제한도 = 카드공제_rule["한도"]
    미수취_rule = vocab.rule("간이과세자_세금계산서미수취가산세", year)
    미수취가산세율 = 미수취_rule["가산세율"]
    영수증발급기준 = 미수취_rule["영수증발급기준"]

    if 납부의무면제:
        납부세액 = 0
        세금계산서수취공제 = 0
        카드발급공제 = 0
        공제합계 = 0
        공제후세액 = 0
    else:
        # 4. 세금계산서등수취세액공제 = tax_invoice_received × 0.5% (제63조③1호)
        세금계산서수취공제 = _trunc_won(세금계산서수취, 세금계산서수취공제율)

        # 5. 신용카드매출전표등발급세액공제 = min(card × 공제율, 한도) (제46조①3호)
        카드발급공제 = _trunc_won(min(_exact(카드발급) * _exact(카드공제율), 카드공제한도))

        # 6. 공제 합계가 납부세액을 넘으면 넘는 부분은 없음 (제63조⑥)
        공제합계 = min(세금계산서수취공제 + 카드발급공제, 납부세액)
        공제후세액 = max(0, 납부세액 - 공제합계)

    electronic = e_filing or e_invoice_count
    if electronic:
        전자신고공제, 전자발급공제 = simplified_electronic_credits(
            year, 공제후세액, e_filing, filed_on, e_invoice_count, e_invoice_credit_used,
        )
        공제합계 += 전자신고공제 + 전자발급공제
        공제후세액 -= 전자신고공제 + 전자발급공제

    # 7. 세금계산서미수취가산세 = no_tax_invoice_from_issuer × 0.5% — 납부의무 면제와 무관하게 적용
    #   (제69조①은 제63조② 납부의무만 면제, 제69조②는 제60조① 미등록 가산세만 배제. CodeSolar 지적 후 Claude 확인 10-13)
    #   다만 prior_year_supplies < 영수증발급기준(4,800만)이면 0 (제68조의2②1호, 제36조①2호가목)
    if 직전연도 < 영수증발급기준:
        미수취가산세 = 0
    else:
        미수취가산세 = _trunc_won(미수취매입, 미수취가산세율)

    # 8. 의제매입세액공제 0 (2021-07-01부터 적용 없음), 대손세액공제 적용 없음 — 판단에 명시
    의제매입세액공제 = 0

    # 9. 차가감납부세액 = 공제후세액 + 가산세 − 예정부과·예정신고 납부·수시부과 세액(제67조②) — 음수면 환급세액.
    #   면제(제69조①)면 납부세액은 0이나 가산세는 남고, 자진 납부한 예정부과세액은 가산세 충당 뒤 환급(제69조④). vat_simplified_taxpayer와 같은 산식(0.25.5).
    차가감납부세액 = 공제후세액 + 미수취가산세 - 예정고지
    환급세액 = max(0, -차가감납부세액)

    # 판단 목록
    판단 = [
        {"항목": "과세표준", "결론": f"{과세표준:,}원 (공급대가 합계 {총공급대가:,}원 − 자기적립마일리지 {자기마일리지:,}원)",
         "근거": "부가가치세법 제63조①·⑤, 시행령 제61조②9호"},
        {"항목": "부가가치율", "결론": f"{부가가치율*100:.0f}% ({business_type})",
         "근거": vocab.basis("간이과세자_납부세액", year)},
        {"항목": "납부세액", "결론": f"{납부세액:,}원 (과세표준 × 부가가치율 × 10%)",
         "근거": "부가가치세법 제63조②"},
        {"항목": "세금계산서등수취세액공제", "결론": f"{세금계산서수취공제:,}원 (수취 공급대가 {세금계산서수취:,}원 × {세금계산서수취공제율*100:.1f}%)",
         "근거": "부가가치세법 제63조③1호"},
        {"항목": "신용카드매출전표등발급세액공제", "결론": f"{카드발급공제:,}원 (발급분 {카드발급:,}원 × {카드공제율*100:.1f}%, 한도 {카드공제한도:,}원)",
         "근거": "부가가치세법 제46조①3호"},
        {"항목": "의제매입세액공제", "결론": "0원 (2021-07-01부터 간이과세자 적용 없음, 제65조 삭제)",
         "근거": "부가가치세법 제65조 삭제(2021.2.17. 개정)"},
        {"항목": "대손세액공제", "결론": "적용 없음 (제45조 대손세액공제는 일반과세자 납부세액 공제, 간이과세자 미적용)",
         "근거": "부가가치세법 제45조① — 간이과세자 납부세액 계산 범위 밖"},
        *([
            {"항목": "전자신고세액공제", "결론": f"{전자신고공제:,}원", "근거": SIMPLIFIED_E_FILING_BASIS},
            {"항목": "전자세금계산서발급세액공제", "결론": f"{전자발급공제:,}원", "근거": SIMPLIFIED_E_INVOICE_BASIS},
        ] if electronic else []),
        {"항목": "공제합계", "결론": f"{공제합계:,}원 (납부세액 {납부세액:,}원 한도)",
         "근거": "부가가치세법 제63조⑥"},
        {"항목": "공제후세액", "결론": f"{공제후세액:,}원",
         "근거": "부가가치세법 제63조⑥"},
        {"항목": "세금계산서미수취가산세", "결론": (
            f"{미수취가산세:,}원 (미수취 매입 {미수취매입:,}원 × {미수취가산세율*100:.1f}%)" if 미수취가산세 > 0 else
            (f"0원 (직전연도 공급대가 {직전연도:,}원 < 영수증발급기준 {영수증발급기준:,}원 → 영수증 발급 기간)" if 직전연도 < 영수증발급기준 else
             f"0원 (직전연도 공급대가 {직전연도:,}원 ≥ {영수증발급기준:,}원 — 세금계산서 발급 대상 간이과세자, 미수취 매입 {미수취매입:,}원)"),
            ),
         "근거": "부가가치세법 제68조의2②1호, 제36조①2호가목"},
        {"항목": "차가감납부세액", "결론": f"{차가감납부세액:,}원 (공제후세액 {공제후세액:,}원 + 가산세 {미수취가산세:,}원 − 예정부과세액 공제 {예정고지:,}원)"
                                    + (f" → 환급세액 {환급세액:,}원" if 환급세액 else ""),
         "근거": "부가가치세법 제63조⑥, 제67조②(예정부과·예정신고 납부·수시부과 세액 공제)"},
    ]
    if 납부의무면제 and 예정고지 > 0:
        판단.append({"항목": "면제 사업자 예정부과세액 환급", "결론": f"자진 납부한 예정부과세액 {예정고지:,}원은 환급(제69조④)"
                     + (f" — 남은 가산세 {미수취가산세:,}원 충당 뒤 {환급세액:,}원" if 미수취가산세 else ""),
                     "근거": "부가가치세법 제69조④"})
    if 대손확정 > 0:
        판단.append({"항목": "대손 확정액", "결론": f"{대손확정:,}원 — 간이과세자 납부세액에 영향 없음(제45조 일반과세자 대상)",
                     "근거": "부가가치세법 제45조① — 간이과세자 과세표준·납부세액 계산 범위 밖"})

    산식 = [
        f"과세표준 = total − self_mileage = {총공급대가:,} − {자기마일리지:,} = {과세표준:,}원 (영 제61조②9호)",
        f"납부세액 = 과세표준 × 부가가치율 × 10% = {과세표준:,} × {부가가치율} × 0.1 = {납부세액:,}원 (제63조②)",
        f"세금계산서등수취세액공제 = tax_invoice_received × 0.5% = {세금계산서수취:,} × 0.005 = {세금계산서수취공제:,}원 (제63조③1호)",
        f"신용카드매출전표등발급세액공제 = min(card × {카드공제율}, {카드공제한도:,}) = min({카드발급:,} × {카드공제율}, {카드공제한도:,}) = {카드발급공제:,}원 (제46조①3호)",
        (f"공제합계 = min({세금계산서수취공제:,} + {카드발급공제:,} + 전자신고 {전자신고공제:,} + 전자발급 {전자발급공제:,}, {납부세액:,}) = {공제합계:,}원"
         if electronic else
         f"공제합계 = min(매입공제 + 카드공제, 납부세액) = min({세금계산서수취공제:,} + {카드발급공제:,}, {납부세액:,}) = {공제합계:,}원 (제63조⑥)"),
        f"공제후세액 = max(0, 납부세액 − 공제합계) = max(0, {납부세액:,} − {공제합계:,}) = {공제후세액:,}원",
        f"세금계산서미수취가산세 = {('0원 (영수증 발급 기간)' if 직전연도 < 영수증발급기준 else '0원 (미수취 매입 없음)') if 미수취가산세 == 0 else f'no_tax_invoice × 0.5% = {미수취매입:,} × 0.005 = {미수취가산세:,}원 (제68조의2②1호)'}",
        f"차가감납부세액 = 공제후세액 + 가산세 − 예정부과세액 공제 = {공제후세액:,} + {미수취가산세:,} − {예정고지:,} = {차가감납부세액:,}원 (제67조②, 음수면 환급세액 {환급세액:,}원)",
    ]

    result = {
        "판단": 판단,
        "계산": {
            "과세표준": 과세표준,
            "부가가치율": 부가가치율,
            "납부세액": 납부세액,
            "세금계산서등수취세액공제": 세금계산서수취공제,
            "신용카드매출전표등발급세액공제": 카드발급공제,
            "의제매입세액공제": 의제매입세액공제,
            **({"전자신고세액공제": 전자신고공제, "전자세금계산서발급세액공제": 전자발급공제} if electronic else {}),
            "공제합계": 공제합계,
            "공제후세액": 공제후세액,
            "세금계산서미수취가산세": 미수취가산세,
        },
        "결과": {
            "납부의무면제": 납부의무면제,
            "예정부과세액_공제": 예정고지,
            "차가감납부세액": 차가감납부세액,
            "환급세액": 환급세액,
            **({"면제판정_공급대가": 면제판정_공급대가, "환산_개월수": 환산_개월수} if 환산_개월수 else {}),
        },
        "산식": 산식,
        "근거": vocab.basis("간이과세자_납부세액", year) + vocab.basis("세금계산서등수취세액공제", year) +
                vocab.basis("신용카드매출전표등발급세액공제", year) + vocab.basis("간이과세자_납부의무면제", year) +
                vocab.basis("간이과세자_세금계산서미수취가산세", year),
    }
    return _attach_vat_filing(result, filing)


def _inventory_credit_error(problem: str) -> dict:
    field = re.split(r"[= ]", problem, maxsplit=1)[0]
    return {"error": "입력 확인 필요 — 계산하지 않음",
            "문제": [mask_secrets(problem)], "필요 입력": [field]}


@mcp.tool(annotations=CALC)
@_guard
def vat_inventory_input_credit(
    switch_date: Annotated[str, Field(description="일반과세 전환일(YYYY-MM-DD, 2016~2026년)")],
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
    from .engine.calc_vat import inventory_input_credit

    negative = _neg_err(*(
        (f"items[{index}].{field}", row.get(field), field)
        for index, row in _rows(items) for field in ("취득가액", "매입세액", "경과과세기간수")
    )) if isinstance(items, list) else None
    if negative:
        return _inventory_credit_error(negative["문제"][0])
    try:
        result = inventory_input_credit(switch_date, items, value_added_rate, switch_reason)
    except ValueError as exc:
        return _inventory_credit_error(str(exc))

    rows = result["계산"]["자산별"]
    return _ok(
        result["결과"],
        "부가가치세법 제5조·제44조·제62조·제67조·제70조, 시행령 제66조·제86조, "
        "대통령령 제31445호 부칙 제1조·제15조, 시행규칙 제59조(별지 제18호서식)",
        계산=result["계산"],
        판단=[
            {"항목": row["항목"], "결론": row["제외사유"] or "재고매입세액 산정 대상"}
            for row in rows
        ],
        산식=result["산식"],
        주의=[
            "전환 직전 간이과세 확정신고에 별지 제18호서식을 첨부하세요. 승인된 금액을 "
            "승인일이 속하는 vat_return_general의 purchase_other_credit에 반영하세요.",
            "자산별 계산 결과의 원 미만을 버린 뒤 합산합니다.",
        ],
        한계=[
            "종전 업종별 부가가치율은 감가상각자산의 취득일 또는 그 밖의 자산의 전환 직전일이 "
            "속한 과세기간 기준입니다. 단일 입력값이므로 적용률이 다른 자산은 나누어 계산하세요.",
            "경과 과세기간은 취득부터 전환 직전까지 간이과세가 이어졌다고 보고 계산합니다. "
            "실제 과세기간 수가 다르면 감가상각자산별 경과과세기간수를 입력하세요.",
            "취득일은 공제계수의 적용 기준인 공급받은 날로 입력하세요. "
            "건설·제작 매입이 개정 경계를 걸치면 공급분별 적용 규정과 경과 과세기간을 확인하세요.",
        ],
    )


# ── 일반과세자 부가가치세 신고서(별지 제21호서식) 집계 ──────────────────────────────────────────
# 부품 도구(vat_input_tax_deduction·common_input_tax·vat_bad_debt_credit·vat_card_sales_credit·
# invoice_penalty_bundle·late_payment_penalty)의 결과를 받아 별지 제21호서식 제1쪽 ① 신고내용 순서로 합산.
# 새 세법 판단은 하지 않음 — 불공제·대손·안분·가산세는 부품 도구 판정 결과를 그대로 사용.


@mcp.tool(annotations=CALC)
@_guard
def vat_return_general(
    year: YEAR,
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
    일반과세자 부가가치세 신고서(별지 제21호서식) 집계 — 부품 도구 결과를 받아 (30) 차감ㆍ가감 납부(환급)세액까지 합산. 새 세법 판단은 하지 않음.
    언제: 부가가치세 확정·예정신고 시 부품 도구(vat_input_tax_deduction·common_input_tax·vat_bad_debt_credit·vat_card_sales_credit·invoice_penalty_bundle·late_payment_penalty)의 계산 결과를 받아 별지 제21호서식 제1쪽 신고내용 순서로 합산해 (30) 차감ㆍ가감하여 납부할 세액(환급액)을 낸다.
    입력:
      · 매출: sales_invoice(세금계산서 발급분), sales_buyer_invoice(매입자발행 세금계산서), sales_card_cash(신용카드ㆍ현금영수증 발행분), sales_other(기타 매출)·deemed_supply(간주공급, vat_deemed_supply_items 결과), sales_zero_invoice·sales_zero_other(영세율), prelim_omitted_sales(예정신고 누락 매출).
      · 매입: purchase_invoice(세금계산서 수취분 일반매입, common_input_tax 포함 전부), import_vat_deferred(수출기업 수입분 납부유예), purchase_invoice_fixed(고정자산매입), prelim_omitted_purchase(예정신고 누락 매입), purchase_buyer_invoice(매입자발행 세금계산서 수취), purchase_card_cash(신용카드ㆍ현금영수증 수취분, 그 밖의 공제매입세액 계산용), purchase_deemed(의제매입세액, vat_deemed_input_credit 결과), purchase_other_credit(그 밖의 공제매입세액), recovered_input(변제대손세액).
      · 공제받지 못할 매입세액: nondeductible(vat_input_tax_deduction 결과), common_nondeductible(common_input_tax 결과).
      · 경감·공제: other_credit(그 밖의 경감·공제세액), card_sales_credit(vat_card_sales_credit 결과), e_filing(전자신고 여부)·filed_on(신고일, 생략하면 확정신고 기한) → 전자신고세액공제는 조세특례제한법 시행령 제104조의5 제3항·제4항 연도표로 계산(예정신고 0).
      · 그 밖: small_biz_reduction(소규모 감면), prepaid_refund_pending(예정신고 미환급세액), prepaid_assessed(예정부과 고지세액), occasional_assessed(수시부과세액), prepaid_by_transferee·prepaid_buyer_special·prepaid_by_card_company(대리납부 등 기납부세액), penalties(가산세 목록 — invoice_penalty_bundle·late_payment_penalty 결과).
      · ledger(선택): 원장형 입력. 공급·매입·세액 항목명은 어휘 원장 허용값(공급: 세금계산서 발급분·매입자발행 세금계산서·신용카드·현금영수증 발행분·기타 매출·간주공급·영세율 세금계산서 발급분·영세율 기타·예정신고 누락 매출; 매입: 세금계산서 수취분 일반매입·고정자산·예정신고 누락 매입·매입자발행 세금계산서 수취·신용카드·현금영수증 수취분; 세액: 의제매입세액·그 밖의 공제매입세액·변제대손세액·공제받지 못할 매입세액·공통매입세액 면세사업분·대손세액·수입분 납부유예). ledger를 주면서 같은 항목의 scalar 입력을 0이 아닌 값으로 주면 error.
    서식 엑셀: export_workbook에 이 call을 넣으면 '부가 별지21 신고서' 시트(제1쪽 신고내용 (1)~(30), 금액 칸은 입력 이름, 세액·합계는 수식, 도구 값 대조)가 나옴 — 2016~2024년 과세기간과 2025년 제1기 예정신고는 그 해 신고서 판(칸 번호 (26)·(27)까지)의 '부가 별지21 신고서 YYYY판' 시트로 나옴.
    결과: {결과: {과세표준·영세율_과세표준·매출세액·대손세액_가감·매출세액_합계·매입세액·공제받지못할_매입세액·매입세액_차감계·납부환급세액·경감공제세액·소규모감면세액·예정신고미환급세액·예정고지세액·수시부과세액·기납부세액_기타·가산세액계·차가감_납부세액·납부세액·환급세액}, 서식: {(1)~(30) 서식 원문 칸 이름}, 단계별_계산, 근거, 주의?, 원장대조?}."""
    from .engine.calc_vat import vat_return_general as _eng, validate_ledger_entries, e_filing_credit_amount, default_filed_on  # 엔진이 ledger를 집계하므로 서버는 검사만

    # ledger 검사(먼저) + scalar 중복 검사
    if ledger is not None:
        집계, ve = validate_ledger_entries(ledger)
        if ve:
            return ve
        # ledger를 주면 원장 항목에 대응하는 scalar 입력은 전부 0이어야 함(명세 1-3) — 엔진이 원장 집계값으로 덮어쓰므로 무시되는 입력을 막는다
        scalar_inputs = {
            "sales_invoice": sales_invoice, "sales_buyer_invoice": sales_buyer_invoice,
            "sales_card_cash": sales_card_cash, "sales_other": sales_other,
            "deemed_supply": deemed_supply, "sales_zero_invoice": sales_zero_invoice,
            "sales_zero_other": sales_zero_other, "prelim_omitted_sales": prelim_omitted_sales,
            "purchase_invoice": purchase_invoice, "purchase_invoice_fixed": purchase_invoice_fixed,
            "prelim_omitted_purchase": prelim_omitted_purchase, "purchase_buyer_invoice": purchase_buyer_invoice,
            "purchase_card_cash": purchase_card_cash, "purchase_deemed": purchase_deemed,
            "purchase_other_credit": purchase_other_credit, "recovered_input": recovered_input,
            "nondeductible": nondeductible, "common_nondeductible": common_nondeductible,
            "bad_debt_credit": bad_debt_credit, "import_vat_deferred": import_vat_deferred,
        }
        dup_keys = [k for k, v in scalar_inputs.items() if int(v or 0) != 0]
        if dup_keys:
            raise ValueError(f"ledger와 scalar 입력이 중복됨: {', '.join(dup_keys)} — 하나로 통일해 입력")

    # 0.59.1: 신고일이 그 과세기간(예정은 예정신고기간)이 시작하기 전이면 서식 신고가 있을 수 없음 — 막는다.
    #   과세기간이 끝나기 전 날짜는 폐업(과세기간이 폐업일에 끝남 — 법 제49조제1항 괄호)이면 있을 수 있어 계산하고 주의만 붙인다.
    _신고일_주의 = None
    if filed_on:
        _fd = _chk.to_date("filed_on", filed_on)
        _ps = date(year, 1 if str(period) == "1" else 7, 1)
        _pe = date(year, *{("1", "예정"): (3, 31), ("1", "확정"): (6, 30), ("2", "예정"): (9, 30), ("2", "확정"): (12, 31)}[(str(period), kind)])
        _chk.need(_fd >= _ps, f"filed_on={filed_on} — 신고일이 {year}년 제{period}기({_ps.isoformat()}~) 시작 전. 그 과세기간의 신고일을 넣으세요")
        if _fd <= _pe:
            _신고일_주의 = (f"filed_on={filed_on} — 신고 대상 기간({_ps.isoformat()}~{_pe.isoformat()})이 끝나기 전 날짜. 폐업이 아니면 기간이 끝난 뒤 25일 안에 신고"
                         f"(부가가치세법 제48조제1항·제49조제1항) — 날짜를 확인")
    # e_filing_credit 계산
    if e_filing:
        _filed_on = filed_on if filed_on else default_filed_on(year, period)
        efc = e_filing_credit_amount(_filed_on, kind)
    else:
        efc = 0

    r = _eng({
        "year": year, "period": period, "kind": kind,
        "sales_invoice": sales_invoice, "sales_buyer_invoice": sales_buyer_invoice,
        "sales_card_cash": sales_card_cash, "sales_other": sales_other,
        "deemed_supply": deemed_supply, "sales_zero_invoice": sales_zero_invoice,
        "sales_zero_other": sales_zero_other, "prelim_omitted_sales": prelim_omitted_sales,
        "bad_debt_credit": bad_debt_credit, "purchase_invoice": purchase_invoice,
        "import_vat_deferred": import_vat_deferred, "purchase_invoice_fixed": purchase_invoice_fixed,
        "prelim_omitted_purchase": prelim_omitted_purchase, "purchase_buyer_invoice": purchase_buyer_invoice,
        "purchase_card_cash": purchase_card_cash, "purchase_deemed": purchase_deemed,
        "purchase_other_credit": purchase_other_credit, "recovered_input": recovered_input,
        "nondeductible": nondeductible, "common_nondeductible": common_nondeductible,
        "other_credit": other_credit, "card_sales_credit": card_sales_credit,
        "small_biz_reduction": small_biz_reduction, "prepaid_refund_pending": prepaid_refund_pending,
        "prepaid_assessed": prepaid_assessed, "occasional_assessed": occasional_assessed,
        "prepaid_by_transferee": prepaid_by_transferee, "prepaid_buyer_special": prepaid_buyer_special,
        "prepaid_by_card_company": prepaid_by_card_company, "penalties": penalties,
        "e_filing_credit": efc, "ledger": ledger,
    })
    # 0.43.0: 별지 제21호서식 본표 틀이 금액 칸을 '입력·가정'의 이름으로 잇도록 서식 칸 값을 입력 이름으로도 돌려준다
    f = r.get("서식") if isinstance(r, dict) else None
    if isinstance(f, dict):
        g = lambda k, sub=None: (f.get(k) or {}).get(sub, 0) if sub else f.get(k, 0)
        names = [("과세_세금계산서_발급분", g("(1) 세금계산서 발급분", "금액"), "(1) 금액"), ("과세_매입자발행_세금계산서", g("(2) 매입자발행 세금계산서", "금액"), "(2) 금액"),
                 ("과세_신용카드_현금영수증", g("(3) 신용카드ㆍ현금영수증 발행분", "금액"), "(3) 금액"), ("과세_기타", g("(4) 기타(정규영수증 외 매출분)", "금액"), "(4) 금액 — 간주공급 포함"),
                 ("영세율_세금계산서_발급분", g("(5) 영세율 세금계산서 발급분", "금액"), "(5) 금액"), ("영세율_기타", g("(6) 영세율 기타", "금액"), "(6) 금액"),
                 ("예정신고_누락분_매출", g("(7) 예정신고 누락분", "금액"), "(7) 금액"), ("대손세액_가감", g("(8) 대손세액 가감"), "(8) 세액 — 공제는 음수"),
                 ("일반매입", g("(10) 일반매입", "금액"), "(10) 금액"), ("일반매입_세액", g("(10) 일반매입", "세액"), "(10) 세액"),
                 ("수입분_납부유예", g("(11) 수출기업 수입분 납부유예"), "(11) 세액"),
                 ("고정자산매입", g("(12) 고정자산매입", "금액"), "(12) 금액"), ("고정자산매입_세액", g("(12) 고정자산매입", "세액"), "(12) 세액"),
                 ("예정신고_누락분_매입", g("(13) 예정신고 누락분", "금액"), "(13) 금액"), ("예정신고_누락분_매입_세액", g("(13) 예정신고 누락분", "세액"), "(13) 세액"),
                 ("매입자발행_세금계산서_매입", g("(14) 매입자발행 세금계산서", "금액"), "(14) 금액"), ("매입자발행_세금계산서_매입_세액", g("(14) 매입자발행 세금계산서", "세액"), "(14) 세액"),
                 ("그밖의_공제매입세액", g("(15) 그 밖의 공제매입세액"), "(15) 세액"), ("공제받지못할_매입세액", g("(17) 공제받지 못할 매입세액"), "(17) 세액"),
                 ("그밖의_경감공제세액", g("(19) 그 밖의 경감ㆍ공제세액"), "(19)"), ("신용카드매출전표등_발행공제", g("(20) 신용카드매출전표등 발행공제 등"), "(20)"),
                 ("소규모_감면세액", g("(22) 소규모 개인사업자 부가가치세 감면세액"), "(22)"), ("예정신고_미환급세액", g("(23) 예정신고 미환급세액"), "(23)"),
                 ("예정고지세액", g("(24) 예정고지세액"), "(24)"), ("수시부과세액", g("(25) 수시부과세액"), "(25)"),
                 ("사업양수자_대리납부세액", g("(26) 사업양수자가 대리납부한 세액"), "(26)"), ("매입자납부특례_납부세액", g("(27) 매입자 납부특례에 따라 납부한 세액"), "(27)"),
                 ("신용카드업자_대리납부세액", g("(28) 신용카드업자가 대리납부한 세액"), "(28)"), ("가산세액_계", g("(29) 가산세액 계"), "(29)")]
        r["계산식_입력"] = [{"이름": n, "값": int(v or 0), "설명": f"별지 제21호서식 {d}"} for n, v, d in names]
        r["계산식_입력"].append({"이름": "과세연도", "값": int(year), "설명": "과세기간이 속하는 연도"})
        # 2025년 과세기간의 서식 판: (1)~(30) 칸 서식은 <개정 2025. 7. 4.>(기획재정부령 제1136호, 부칙 '공포한 날부터 시행' — 서식 적용례 없음)부터라
        # 그 전에 신고하는 제1기 예정신고(기한 4.25.)는 <개정 2025. 3. 21.> 서식((1)~(27))
        r["계산식_입력"].append({"이름": "예정신고_1기", "값": int(period == "1" and kind == "예정"), "설명": "제1기 예정신고이면 1 — 2025년 과세기간의 서식 판 선택에 씀"})
    if _신고일_주의 and isinstance(r, dict) and "error" not in r:
        r["주의"] = (r["주의"] if isinstance(r.get("주의"), list) else ([r["주의"]] if r.get("주의") else [])) + [_신고일_주의]
    return r


# ── 외화 대가 부가가치세 과세표준 환산 (영 제59조·제95조제3항) ──

@mcp.tool(annotations=CALC)
@_guard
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
    _e = _range_err(*[(f"items[{_i}].{_k}", _it.get(_k)) for _i, _it in enumerate(items or []) if isinstance(_it, dict) for _k in ("공급시기", "지급일") if isinstance(_it.get(_k), str) and len(_it.get(_k)) == 10])
    if _e:
        return _e
    from .engine.calc_vat import vat_foreign_currency_base as _fn
    if context not in ("공급", "대리납부"):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"context='{context}'은(는) 지원하지 않음 — 허용값: '공급', '대리납부'"],
                "허용값": {"공급": {}, "대리납부": {}}}
    if not items:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["items가 비어 있음"]}
    try:
        r = _fn(context, items)
    except ValueError as e:
        msg = mask_secrets(str(e))
        if "지급방식" in msg:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [msg],
                    "허용값": {"원화매입": {}, "보유외화": {}}}
        return {"error": f"입력 오류: {e}"}
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 판단=r.get("판단", []))


# ── 국외사업자 용역등 대리납부 (법 제52조) ──

@mcp.tool(annotations=CALC)
@_guard
def vat_reverse_charge(year: Annotated[int, Field(description="귀속연도(2016~2026)")],
                       items: Annotated[list, Field(description="항목 목록. 각 항목: {이름?(선택), 공급자('국내사업장_없음'|'국내사업장_있음_비귀속'|'국내사업장_있음_귀속', 필수), 대가(원, int≥0, 필수 — 외화는 vat_foreign_currency_base로 먼저 환산), 지급일(YYYY-MM-DD, 필수), 용도('면세'|'과세'|'불공제'|'공통'|'비사업', 필수)}, ...")],
                       taxable_supply: Annotated[int | None, Field(description="과세 공급가액(원) — 용도 '공통' 안분용, 대가 지급일이 속하는 과세기간")]=None,
                       exempt_supply: Annotated[int | None, Field(description="면세 공급가액(원) — 용도 '공통' 안분용, 대가 지급일이 속하는 과세기간")]=None) -> dict:
    """VAT reverse charge: payment by proxy for services from foreign suppliers (대리납부).
    국외사업자 용역등 대리납부(부가가치세법 제52조제1항·제2항, 시행령 제95조제1항·제2항).
    언제: 국내사업장이 없는 비거주자·외국법인(또는 국내사업장이 있어도 비귀속)으로부터 용역등을 공급받아 대리납부할 때.
    입력:
      · year — 귀속연도(2016~2026).
      · items — 항목 목록. 각 항목:
        - 이름?(선택), 공급자('국내사업장_없음'|'국내사업장_있음_비귀속'|'국내사업장_있음_귀속', 필수),
        - 대가(원, int≥0, 필수 — 외화는 vat_foreign_currency_base로 먼저 환산), 지급일(YYYY-MM-DD, 필수), 용도('면세'|'과세'|'불공제'|'공통'|'비사업', 필수).
      · taxable_supply·exempt_supply — 용도 '공통' 안분용 과세기간 공급가액(원, 선택 — 둘 다 필요).
    결과: 대리납부세액_합계·항목별[{이름, 대상(bool), 사유, 과세표준, 세액, 기한_법정, 기한_적용}]·판단·주의·근거.
    근거: 부가가치세법 제52조제1항·제2항, 시행령 제95조제1항·제2항. 전자적 용역(제53조의2 간편사업자등록)은 범위 밖."""
    _e = _range_err(("year", year))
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
                허용값_딕트 = {v: {} for v in 값목록}
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [msg], "허용값": 허용값_딕트}
        return {"error": f"입력 오류: {e}"}
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 주의=r.get("주의", []))


# ── 끝에서 끝까지: 겸영사업자 공통매입세액 안분·정산 + 공통사용재화 공급 ──
# 어휘 항목 4개(공통매입세액_안분·공통사용재화_공급·공통매입세액_재계산·토지건물_일괄공급_안분)는 Claude 검증본 — 수정 금지.
# 기준값·판단 규칙은 모두 vocab.rule/vocab.basis에서 읽는다(코드 상수 금지).



# 본문·_settlement_row는 tools_vat.py
@mcp.tool(annotations=CALC)
@_guard
def common_input_tax(year: YEAR,                     period: Annotated[str, Field(description="과세기간('1기'|'2기')")],
                     filing: Annotated[str, Field(description="신고 구분('예정'|'확정')")],
                     supplies: Annotated[dict, Field(description="공급가액 {예정:{taxable,exempt}, 확정:{taxable,exempt}} — 부가세 제외 금액, 확정신고는 전체 비율 사용. 둘 다 null이면 error")],
                     new_business: Annotated[bool, Field(description="신규 사업 여부(기본 False)")] = False,
                     prior_nondeductible: Annotated[int | None, Field(description="예정신고 때 불공제한 공통매입세액. 없으면(null) 예정 기간 비율로 계산")] = None,
                     prior_period_supplies: Annotated[dict | None, Field(description="직전 과세기간 {taxable, exempt} — 공통사용재화 공급 과세표준용")] = None,
                     common_asset_sales: Annotated[list | None, Field(description="공통사용재화 공급 목록 [{sale_price(공급가액), input_tax(그 재화의 매입세액 — ledger에 넣지 말고 여기만 입력, 신규 사업 아니면 직전 과세기간 비율로 안분 공제), acquired_period?('YYYY-1'|'YYYY-2' — 그 재화를 공급받은 과세기간)}]")] = None,
                     ledger: Annotated[list, Field(description="원장형 입력 당기 매입 항목 [{항목, 매입세액 | 매입가액(×10%, 둘 중 하나), 사용처:'과세'|'면세'|'공통'|'실지귀속'|'불공제', 과세비율(0~1) | 횟수:{과세,면세} | 면적:{과세,면세} | 신축건물(bool, 기본 False) — 둘 중 하나: 매입세액 또는 매입가액. 공통+신축건물+면적 있으면 예정사용면적비율 우선 적용")] = ...,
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
    _e = _neg_err(("input_tax", input_tax, "매입세액 총액"))
    if _e:
        return _e
    _e = _range_err(("acquired.year", (acquired or {}).get("year") if isinstance(acquired, dict) else None), *[(f"ratios[{_i}].year", _r.get("year")) for _i, _r in enumerate(ratios or []) if isinstance(_r, dict)])
    if _e:
        return _e

    # ── 입력 충돌 검사 ──
    if input_tax is not None and bundle is not None:
        return {"error": "입력 확인 필요 — input_tax와 bundle을 함께 입력할 수 없음. 한 가지 방식으로 입력하세요"}
    if input_tax is None and bundle is None:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["해당 재화 매입세액 input_tax(원) 또는 토지·건물 일괄공급 안분 입력 bundle 중 하나가 필요"]}

    # ── bundle 처리 ──
    if bundle is not None:
        total_price = int(bundle.get("total_price", 0))
        vat_included = bool(bundle.get("vat_included", False))
        appraisal = bundle.get("appraisal", None)
        standard_value = bundle.get("standard_value", None)
        book_value = bundle.get("book_value", None)

        안분_규칙 = vocab.rule("토지건물_일괄공급_안분", 2026)
        판단_목록 = []

        if appraisal and appraisal.get("building") and appraisal.get("land"):
            기준_건물 = float(appraisal["building"])
            기준_토지 = float(appraisal["land"])
            판단_목록.append({"항목": "안분 기준", "결론": f"감정평가가액(건물 {기준_건물:,.0f}원, 토지 {기준_토지:,.0f}원) — 우선순위 1순위", "근거": "부가가치세법 시행령 제64조①1호"})
        elif standard_value and standard_value.get("building") and standard_value.get("land"):
            기준_건물 = float(standard_value["building"])
            기준_토지 = float(standard_value["land"])
            판단_목록.append({"항목": "안분 기준", "결론": f"기준시가(건물 {기준_건물:,.0f}원, 토지 {기준_토지:,.0f}원) — 우선순위 2순위", "근거": "부가가치세법 시행령 제64조①1호"})
        elif book_value and book_value.get("building") and book_value.get("land"):
            기준_건물 = float(book_value["building"])
            기준_토지 = float(book_value["land"])
            판단_목록.append({"항목": "안분 기준", "결론": f"장부가액(건물 {기준_건물:,.0f}원, 토지 {기준_토지:,.0f}원) — 우선순위 3순위", "근거": "부가가치세법 시행령 제64조①2호"})
        else:
            return {"error": "안분 기준 없음 — bundle에 appraisal·standard_value·book_value 중 하나 필요"}

        기준_총계 = 기준_건물 + 기준_토지
        건물비율 = 기준_건물 / 기준_총계

        if vat_included:
            L_B비 = 기준_토지 / 기준_건물
            건물_공급가액 = int(total_price / (1 + L_B비 + 0.1))
            부가가치세 = _floor_won(건물_공급가액, 0.1)
        else:
            건물_공급가액 = _trunc_won(total_price, 건물비율)
            부가가치세 = _floor_won(건물_공급가액, 0.1)

        input_tax = 부가가치세
        판단 = 판단_목록
    else:
        판단 = []

    recal_year = int(acquired["year"])
    재계산_규칙 = vocab.rule("공통매입세액_재계산", recal_year)

    변동기준 = 재계산_규칙["변동기준"]
    체감률표 = 재계산_규칙["체감률"]
    if asset_type not in 체감률표:
        return {"error": f"지원하지 않는 자산 종류 '{asset_type}'", "허용값": list(체감률표)}
    체감률 = 체감률표[asset_type]

    if asset_type not in ("건물·구축물", "기타감가상각자산"):
        return {"error": f"asset_type='{asset_type}' 은(는) 지원하지 않음 — '건물·구축물' 또는 '기타감가상각자산'"}

    acq_year = int(acquired["year"])
    acq_period = acquired["period"]

    def _half(p):
        """과세기간 표기 1·'1'·'1기'·'제1기' → 1, 2기 → 2 (그 밖은 입력 오류)."""
        t = str(p).strip().removeprefix("제").removesuffix("기")
        _chk.need(t in ("1", "2"), f"period={p!r} — 과세기간은 1·2(또는 '1기'·'2기')")
        return int(t)

    def _period_key(y, p):
        # 경과된 과세기간 수는 과세기간(반기) 단위(영 제83조② 후단 → 제66조② 후단), 취득일은 그 과세기간 개시일로 봄(영 제83조⑤)
        return int(y) * 2 + (_half(p) - 1)

    acq_pk = _period_key(acq_year, acq_period)

    # 기준비율 = 취득 과세기간 비율
    기준비율 = None
    for r in ratios:
        if _period_key(r["year"], r["period"]) == acq_pk:
            기준비율 = float(r["exempt_ratio"])
            break
    if 기준비율 is None:
        return {"error": f"취득 과세기간({acq_year}-{acq_period}) 비율이 ratios에 없음"}

    이력 = []
    당기_세액 = 0

    for i, r in enumerate(ratios):
        y = int(r["year"])
        p = r["period"]
        비율 = float(r["exempt_ratio"])
        pk = _period_key(y, p)

        변동 = round(비율 - 기준비율, 10)  # 부동소수 오차 제거

        # 경과과세기간수: 취득 기간은 0, 그다음부터 1씩 증가
        경과과세기간수 = pk - acq_pk
        if 경과과세기간수 < 0:
            경과과세기간수 = 0

        재계산 = abs(변동) >= 변동기준
        현재기준비율 = 기준비율  # 이 시점의 기준비율 (재계산 전)

        if 재계산:
            경감 = max(0.0, 1.0 - 체감률 * 경과과세기간수)
            if 경감 <= 0:
                세액 = 0
            else:
                세액 = _trunc_won(input_tax, 경감, 변동)
            기준비율 = 비율  # 새 기준비율로 갱신
        else:
            세액 = 0

        이력.append({
            "year": y,
            "period": p,
            "비율": 비율,
            "기준비율": 현재기준비율,
            "변동": 변동,
            "재계산": 재계산,
            "경과과세기간수": 경과과세기간수,
            "세액": 세액,
        })
        당기_세액 = 세액

    결과 = {"당기_납부세액_가산": 당기_세액, "매입세액": input_tax}
    if asset_type == "건물·구축물":
        결과["건물_매입세액"] = input_tax   # 옛 이름(호환용, 폐지 예정) — 건물·구축물일 때만
    return {
        "이력": 이력,
        "결과": 결과,
        "판단": 판단,
        "근거": vocab.basis("공통매입세액_재계산", recal_year),
    }


# ── 끝에서 끝까지: 토지·건물 일괄공급 안분 ──


def _bundled_supply_general(total_price, vat_included, appraisal, standard_value, book_value, other_assets, taxable_ratio, 시점_판단):
    """다른 자산이 있거나 건물 일부가 면세일 때의 안분(영 제64조①). 자산별 비율을 정확한 분수로 구하고, 끝수는 토지에서 맞춘다."""
    from fractions import Fraction as Fr
    if not isinstance(other_assets, list):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["other_assets는 목록 [{name, book_value?, standard_value?, appraisal?}]"]}
    자산 = [{"name": "건물", "감정": (appraisal or {}).get("building"), "기준": (standard_value or {}).get("building"), "장부": (book_value or {}).get("building")},
            {"name": "토지", "감정": (appraisal or {}).get("land"), "기준": (standard_value or {}).get("land"), "장부": (book_value or {}).get("land")}]
    for a in other_assets:
        모름 = set(a) - {"name", "book_value", "standard_value", "appraisal"} if isinstance(a, dict) else {"형식"}
        if 모름 or not a.get("name"):
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"other_assets 항목은 name 필수, 허용 키 name·book_value·standard_value·appraisal (입력 {a})"]}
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
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"감정가액·기준시가가 모든 자산에 있지 않아 장부가액이 필요함: {', '.join(없음)}"]}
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


@mcp.tool(annotations=CALC)
@_guard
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
    _e = _neg_err(*[(f"{_n}.{_k}", _v.get(_k), "감정가액·기준시가·장부가액") for _n, _v in (("appraisal", appraisal), ("standard_value", standard_value), ("book_value", book_value))
                    if isinstance(_v, dict) for _k in ("building", "land")],
                  *[(f"other_assets[{_i}].{_k}", _x.get(_k), "다른 자산의 가액") for _i, _x in _rows(other_assets) for _k in ("book_value", "standard_value", "appraisal")])
    if _e:
        return _e
    _e = _range_err(("supply_date", supply_date))
    if _e:
        return _e

    if not 0 <= building_taxable_ratio <= 1:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"building_taxable_ratio는 0~1 (입력 {building_taxable_ratio})"]}
    시점_판단 = []
    if appraisal:
        if appraisal_date and supply_date:
            공급일, 감정일 = date.fromisoformat(supply_date), date.fromisoformat(appraisal_date)
            전기_개시 = date(공급일.year - 1, 7, 1) if 공급일.month <= 6 else date(공급일.year, 1, 1)
            당기_종료 = date(공급일.year, 6, 30) if 공급일.month <= 6 else date(공급일.year, 12, 31)
            if not 전기_개시 <= 감정일 <= 당기_종료:
                appraisal = None
                시점_판단.append({"항목": "감정가액 시점", "결론": f"감정평가일 {appraisal_date}는 {전기_개시.isoformat()}~{당기_종료.isoformat()} 밖이라 감정가액을 쓰지 않음",
                                  "근거": "부가가치세법 시행령 제64조①1호"})
        else:
            시점_판단.append({"항목": "감정가액 시점", "결론": "감정평가일을 확인하지 않고 감정가액을 사용함 — appraisal_date·supply_date를 주면 쓸 수 있는 기간인지 판정(직전 과세기간 개시일~공급시기 과세기간 종료일)",
                              "근거": "부가가치세법 시행령 제64조①1호"})
    # 범위: 제29조⑨1호(구분 불분명)를 전제로 안분 — 2호(실지 구분가액이 안분액과 100분의 30 이상 차이)는 판정하지 않음.
    #   2호는 2022.1.1. 이후 공급분부터(법률 제18577호 부칙 제7조: 시행 전 공급분은 종전) — 그 전 공급분은 2호 사유가 없음.
    _범위 = ("실지거래가액 중 토지·건물 가액 구분이 불분명한 경우(부가가치세법 제29조⑨1호)로 보고 안분 — 실지 구분가액이 안분액과 100분의 30 이상 차이 나는 경우(같은 항 2호)는 판정하지 않음"
            + ("(2호는 2022.1.1. 이후 공급분부터 — 이 공급은 2호 사유 없음, 법률 제18577호 부칙 제7조)" if supply_date and supply_date < "2022-01-01"
               else "(2호는 2022.1.1. 이후 공급분부터, 법률 제18577호 부칙 제7조)"))
    if other_assets or building_taxable_ratio != 1:
        _r = _bundled_supply_general(total_price, vat_included, appraisal, standard_value, book_value, other_assets or [], building_taxable_ratio, 시점_판단)
        if isinstance(_r, dict) and "결과" in _r:
            _r["범위"] = _범위
        return _r

    안분_규칙 = vocab.rule("토지건물_일괄공급_안분", 2026)  # 적용 블록 없음 → 기본 판단 반환

    우선순위 = 안분_규칙["우선순위"]

    판단_목록 = list(시점_판단)
    산식_목록 = []

    # 기준 선택: 우선순위 따라
    기준_건물 = 0
    기준_토지 = 0
    기준_명칭 = ""

    if appraisal and appraisal.get("building") and appraisal.get("land"):
        기준_건물 = float(appraisal["building"])
        기준_토지 = float(appraisal["land"])
        기준_명칭 = "감정평가가액"
        판단_목록.append({"항목": "안분 기준", "결론": f"감정평가가액(건물 {기준_건물:,.0f}원, 토지 {기준_토지:,.0f}원) — 우선순위 1순위",
                          "근거": "부가가치세법 시행령 제64조①1호"})
        산식_목록.append(f"안분 기준: 감정평가가액 (건물 {기준_건물:,.0f}원, 토지 {기준_토지:,.0f}원) — 영 제64조①1호")
    elif standard_value and standard_value.get("building") and standard_value.get("land"):
        기준_건물 = float(standard_value["building"])
        기준_토지 = float(standard_value["land"])
        기준_명칭 = "기준시가"
        판단_목록.append({"항목": "안분 기준", "결론": f"기준시가(건물 {기준_건물:,.0f}원, 토지 {기준_토지:,.0f}원) — 우선순위 2순위",
                          "근거": "부가가치세법 시행령 제64조①1호"})
        산식_목록.append(f"안분 기준: 기준시가 (건물 {기준_건물:,.0f}원, 토지 {기준_토지:,.0f}원) — 영 제64조①1호")
    elif book_value and book_value.get("building") and book_value.get("land"):
        기준_건물 = float(book_value["building"])
        기준_토지 = float(book_value["land"])
        기준_명칭 = "장부가액"
        판단_목록.append({"항목": "안분 기준", "결론": f"장부가액(건물 {기준_건물:,.0f}원, 토지 {기준_토지:,.0f}원) — 우선순위 3순위",
                          "근거": "부가가치세법 시행령 제64조①2호"})
        산식_목록.append(f"안분 기준: 장부가액 (건물 {기준_건물:,.0f}원, 토지 {기준_토지:,.0f}원) — 영 제64조①2호")
    else:
        return {"error": "안분 기준 없음 — 감정평가가액·기준시가·장부가액 중 하나를 입력하세요"}

    기준_총계 = 기준_건물 + 기준_토지
    건물비율 = 기준_건물 / 기준_총계

    if vat_included:
        # B + L + 0.1B = total, B:L = 기준 비율
        # B = total ÷ (1 + L/B비 + 0.1)
        L_B비 = 기준_토지 / 기준_건물
        B = int(total_price / (1 + L_B비 + 0.1))
        부가가치세 = _floor_won(B, 0.1)
        토지_가액 = total_price - B - 부가가치세
        판단_목록.append({"항목": "건물 공급가액(안분)", "결론": f"{B:,}원 (부가세 포함 총 {total_price:,}원, 건물·토지 비율 {건물비율:.4f}, 부가세 별도)",
                          "근거": "부가가치세법 시행령 제64조①"})
        산식_목록.append(f"부가세 포함: B + L + 0.1B = {total_price:,}, B:L = {기준_건물:,.0f}:{기준_토지:,.0f}")
        산식_목록.append(f"B = {total_price:,} ÷ (1 + {L_B비:.4f} + 0.1) = {B:,}원")
    else:
        B = _trunc_won(total_price, 건물비율)
        부가가치세 = _floor_won(B, 0.1)
        토지_가액 = total_price - B
        판단_목록.append({"항목": "건물 공급가액(안분)", "결론": f"{B:,}원 (총 {total_price:,}원 × 건물비율 {건물비율:.4f})",
                          "근거": "부가가치세법 시행령 제64조①"})
        산식_목록.append(f"부가세 별도: B = {total_price:,} × {건물비율:.4f} = {B:,}원")

    산식_목록.append(f"부가가치세 = {B:,} × 10% = {부가가치세:,}원")
    산식_목록.append(f"토지 가액 = {total_price:,} − {B:,} − {부가가치세:,} = {토지_가액:,}원" if vat_included else
                     f"토지 가액 = {total_price:,} − {B:,} = {토지_가액:,}원")

    # ── 계산식 단계 (SPEC_export_workbook_f · h) ─────────────────────────
    # 기준총계·건물비율·토지건물비율은 입력이 아니라 단계에서 계산한다.
    토지건물비율 = 기준_토지 / 기준_건물 if 기준_건물 > 0 else 0

    계산식_입력 = [
        {"이름": "총거래가액", "값": total_price, "설명": f"일괄 거래가액 = {total_price:,}원"},
        {"이름": "부가세포함여부", "값": vat_included, "설명": f"부가세 포함 여부 = {vat_included}"},
        {"이름": "기준건물", "값": int(기준_건물), "설명": f"건물 기준가액({기준_명칭}) = {기준_건물:,.0f}원"},
        {"이름": "기준토지", "값": int(기준_토지), "설명": f"토지 기준가액({기준_명칭}) = {기준_토지:,.0f}원"},
    ]

    계산식 = [
        {
            "이름": "기준총계",
            "식": "기준건물 + 기준토지",
            "값": int(기준_총계),
            "설명": f"기준가액 합계 = 기준건물 + 기준토지 = {기준_건물:,.0f} + {기준_토지:,.0f} = {기준_총계:,.0f}원",
        },
        {
            "이름": "건물비율",
            "식": "기준건물 / 기준총계",
            "값": 건물비율,
            "설명": f"건물비율 = 기준건물 / 기준총계 = {기준_건물:,.0f} / {기준_총계:,.0f} = {건물비율:.4f}",
        },
        {
            "이름": "건물_공급가액",
            "식": f"IF(부가세포함여부,ROUNDDOWN(총거래가액*기준건물/(기준건물*1.1+기준토지),0),ROUNDDOWN(총거래가액*건물비율,0))",
            "값": B,
            "설명": f"부가세 포함: B = 총거래가액 × 기준건물 / (기준건물×1.1 + 기준토지) = {B:,}원, 부가세 별도: B = 총거래가액 × 건물비율 = {B:,}원 (영 제64조①)",
        },
        {
            "이름": "부가가치세",
            "식": "ROUNDDOWN(건물_공급가액*0.1,0)",
            "값": 부가가치세,
            "설명": f"부가가치세 = 건물_공급가액 × 10% = {B:,} × 0.1 = {부가가치세:,}원",
        },
        {
            "이름": "토지_가액",
            "식": "IF(부가세포함여부,총거래가액-건물_공급가액-부가가치세,총거래가액-건물_공급가액)",
            "값": 토지_가액,
            "설명": f"토지 가액 = 총거래가액 − 건물_공급가액{' − 부가가치세' if vat_included else ''} = {토지_가액:,}원",
        },
    ]

    return {
        "판단": 판단_목록,
        "결과": {
            "건물_공급가액": B,
            "토지_가액": 토지_가액,
            "부가가치세": 부가가치세,
        },
        "산식": 산식_목록,
        "근거": vocab.basis("토지건물_일괄공급_안분", 2026),
        "계산식_입력": 계산식_입력,
        "계산식": 계산식,
        "범위": _범위,
    }


@mcp.tool(annotations=CALC)
@_guard
def depreciation_adjustment(
    year: YEAR,
    method: Annotated[Literal["정액법", "정률법", "생산량비례법", "무신고"], Field(description="신고한 상각방법. 신고하지 않았으면 '무신고'(asset_class로 법정 방법 결정)")],
    acquisition_cost: Annotated[int, Field(description="기말 재무상태표상 취득가액(원, 자산으로 처리한 자본적 지출 포함)", ge=0)],
    booked_depreciation: Annotated[int, Field(description="당기 손익계산서 감가상각비(회사계상, 원)", ge=0)],
    useful_life: Annotated[int | None, Field(description="신고내용연수(무신고면 기준내용연수, 2~60년) — 시행규칙 별표4 상각률을 고름. 기타무형자산은 연 단위로 신고한 기업회계기준 내용연수(별표4 미적용)")] = None,
    rate: Annotated[float | None, Field(description="상각률을 직접 줄 때(소수, 예: 0.259). useful_life와 함께 주면 별표4와 같아야 함", gt=0, lt=1)] = None,
    asset_class: Annotated[Literal["건축물", "건축물외_유형자산", "무형자산", "기타무형자산", "광업권", "폐기물매립시설", "광업용_유형자산"] | None, Field(description="자산 구분 — 무신고 법정 방법(영 제26조제4항)과 정률법 허용 여부 판단. '기타무형자산'은 영 제24조제1항제2호차목(그 밖에 가목~자목과 유사한 무형자산, 2025.2.28.이 속하는 사업연도부터): method='정액법'+useful_life면 신고 내용연수 경과월수 비례(영 제26조제1항제9호), '무신고'면 5년 균등(제26조제4항제6호)")] = None,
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
    법인세 감가상각 시부인 — 개별 자산별 상각범위액과 회사계상액 비교(법인세법 제23조, 시행령 제26조·제28조·제30조·제31조·제32조).
언제: 감가상각비 세무조정(상각부인액·시인부족액·전기 부인액 추인·감면법인 의제상각)과 세무상 미상각잔액을 구할 때.
입력:
  year — 사업연도(2016~2026), method — 정액법|정률법|생산량비례법|무신고(asset_class 필요).
  useful_life 또는 rate — 내용연수(별표4 상각률) 또는 상각률. 생산량비례법은 asset_class(광업권·폐기물매립시설·광업용_유형자산)와 production_units를 입력.
  acquisition_cost·booked_depreciation — 기말 취득가액·당기 감가상각비.
  accumulated_dep_begin 또는 accumulated_dep_end — 기초 또는 기말 감가상각누계액.
  expensed_capex·repair_total·periodic_repair·prior_book_value — 비용 처리한 자본적 지출과 즉시상각의제 예외 판단(600만원·2019년까지 300만원 미만, 직전 장부가액 5% 미만, 3년 미만 주기 수선).
  prior_deemed_capex — 전기 이전 즉시상각의제 누계(정액법).
  prior_disallowed — 전기말 상각부인누계액(△유보면 음수).
  in_service_date — 기중 취득·사용개시일(월할, 1개월 미만은 1개월).
  fy_start·fy_end — 사업연도(12개월만 지원).
  tax_exempt — 법인세 면제·감면 여부.
  method_change·useful_life_change — 변경 전 방법·연수와 승인 여부. method·useful_life에는 변경 후 값 입력.
  tax_action_date — 광구의 영 제26조제2항제3호가목 적용일(신고·결정·경정일).
  observed_disallowed — 수선비 역산. 한 자산의 당기 수선비 전액을 손비로 계상하고 예외 적용 전 자본적 성격인 경우,
    순방향 시부인과 일치하는 수선비의 원 단위 범위를 반환한다. prior_book_value 필수, expensed_capex·repair_total 생략.
    유일한 금액 또는 가능한 범위(주기적 수선으로 상한이 없으면 가능_최대=null)를 반환하며, 일치하는 금액이 없으면 해 없음을 표시한다.
기타 무형자산(영 제24조제1항제2호차목, 대통령령 제35350호 부칙 제6조: 2025.2.28.이 속하는 사업연도에 감가상각하는 경우부터): asset_class='기타무형자산'.
  신고(method='정액법', useful_life=기업회계기준 내용연수 n년) → 취득가액 × 경과월수 ÷ (n×12). 무신고 → 취득가액 ÷ 5(5년 균등).
  그 전 사업연도, 무신고분의 사업연도 중 사용개시(월할 방법 미확정)는 범위 밖으로 돌려줌.
결과: 세무조정(상각부인액 유보, 추인·감가상각의제 △유보)·상각범위액·회사계상액·기말 상각부인누계액·세무상 미상각잔액·판단·근거. 사실이 빠지거나 맞지 않으면 error와 필요 입력을 돌려주고 계산하지 않음."""
    if observed_disallowed is not None:
        if (
            method == "생산량비례법"
            or (method == "무신고" and asset_class in C._PRODUCTION_METHODS)
            or any(value is not None for value in (
                method_change, useful_life_change, production_units, tax_action_date,
            ))
        ):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["상각방법·내용연수 변경 및 생산량비례법 입력은 정방향 시부인에서 지원합니다"],
                    "필요 입력": ["observed_disallowed 생략"]}
        if prior_book_value is None or expensed_capex != 0 or repair_total is not None:
            raise ValueError("수선비 역산에는 prior_book_value 필요, expensed_capex·repair_total 생략")
        if asset_class in ("무형자산", "기타무형자산", "광업권"):
            raise ValueError("수선비 역산은 유형자산 지원")
        if in_service_date and not (fy_start or f"{year}-01-01") <= in_service_date <= (fy_end or f"{year}-12-31"):
            raise ValueError("사용 개시일은 해당 사업연도 중 날짜")
        return C.reverse_deemed_repair(
            year, method, acquisition_cost, booked_depreciation, observed_disallowed,
            prior_book_value, periodic_repair, useful_life=useful_life, rate=rate,
            asset_class=asset_class, accumulated_dep_begin=accumulated_dep_begin,
            accumulated_dep_end=accumulated_dep_end, prior_deemed_capex=prior_deemed_capex,
            prior_disallowed=prior_disallowed, in_service_date=in_service_date, fy_start=fy_start,
            fy_end=fy_end, tax_exempt=tax_exempt,
        )
    r = C.depreciation_adjustment(year, method, acquisition_cost, booked_depreciation,
                                   useful_life, rate, asset_class,
                                   accumulated_dep_begin, accumulated_dep_end,
                                   expensed_capex, repair_total, periodic_repair,
                                   prior_book_value, prior_deemed_capex, prior_disallowed,
                                   in_service_date, fy_start, fy_end, tax_exempt,
                                   method_change, useful_life_change, production_units, tax_action_date)
    if "error" in r:
        return r
    # r = {"결과": {...}, "계산": {...}, "판단": [...], "산식": [...]}
    result_data = r.pop("결과")
    calc_data = r.pop("계산")
    판단_data = r.pop("판단")
    산식_data = r.pop("산식")

    # ── 계산식 단계 (SPEC_export_workbook_f · h) ──────────────────────────
    # 회사계상액은 입력이 아니라 단계에서 계산(장부상각비 + 즉시상각의제).
    # 월수12 → 연간월수로 이름 변경.
    methodName = calc_data["상각방법"]
    상각률 = calc_data["상각률"]
    사용월수 = calc_data["사용월수"]
    세무상취득가액 = calc_data["세무상 취득가액"]
    기초미상각잔액 = calc_data["기초 미상각잔액(즉시상각의제 포함)"]
    회사계상액 = result_data["회사계상액"]
    기초감가상각누계액 = calc_data["기초 감가상각누계액"]
    즉시상각의제 = calc_data["즉시상각의제액"]
    is_정액법 = (methodName == "정액법")
    생산량내역 = calc_data["생산량비례_내역"]
    연수변경 = calc_data["내용연수_변경"]
    적용연수 = 연수변경["변경전"] if 연수변경 and not 연수변경["승인"] else useful_life
    if 생산량내역:
        상각률_설명 = "당기 생산량 ÷ 기준예정량"
        사용월수_설명 = "생산량비례법은 월할 미적용"
    else:
        상각률_설명 = f"적용 상각률 ({상각률})"
        if 적용연수 is not None:
            상각률_설명 += f" — 적용 내용연수 {적용연수}년"
        사용월수_설명 = f"월할 상각 월수 ({사용월수}개월) — 사업연도 12개월"

    계산식_입력 = [
        {"이름": "정액법여부", "값": is_정액법, "설명": "실제 적용한 상각방법이 정액법이면 TRUE"},
        {"이름": "취득가액", "값": acquisition_cost, "설명": "기말 재무상태표상 취득가액(원, 자본적 지출 포함)"},
        {"이름": "상각률", "값": 상각률, "설명": 상각률_설명},
        {"이름": "사용월수", "값": 사용월수, "설명": 사용월수_설명},
        {"이름": "연간월수", "값": 12, "설명": "연간 월수(기준)"},
        {"이름": "기초감가상각누계", "값": 기초감가상각누계액, "설명": f"기초 감가상각누계액 = {기초감가상각누계액:,}원"},
        {"이름": "전기부인누계", "값": prior_disallowed, "설명": f"전기말 상각부인누계액(유보 잔액) = {prior_disallowed:,}원"},
        {"이름": "즉시상각의제", "값": 즉시상각의제, "설명": f"당기 즉시상각의제액 = {즉시상각의제:,}원"},
        {"이름": "전기즉시상각의제누계", "값": prior_deemed_capex, "설명": f"전기 이전 즉시상각의제 누계 = {prior_deemed_capex:,}원"},
        {"이름": "장부상각비", "값": booked_depreciation, "설명": f"당기 손익계산서 감가상각비(회사계상, 장부상각비) = {booked_depreciation:,}원"},
    ]

    계산식 = [
        {"이름": "정액법_취득가액",
         "식": "취득가액 + 전기즉시상각의제누계 + 즉시상각의제",
         "값": 세무상취득가액,
         "설명": f"정액법용 세무상 취득가액 = 취득가액 + 전기즉시상각의제누계 + 당기즉시상각의제 = {세무상취득가액:,}원"},
        {"이름": "정률법_기초미상각잔액",
         "식": "취득가액 - 기초감가상각누계 + 전기부인누계 + 즉시상각의제",
         "값": 기초미상각잔액,
         "설명": f"정률법용 기초 미상각잔액 = 취득가액 − 기초감가상각누계 + 전기부인누계 + 당기즉시상각의제 = {기초미상각잔액:,}원"},
        {"이름": "상각범위액",
         "식": f"IF(정액법여부,ROUNDDOWN(정액법_취득가액*상각률*사용월수/연간월수,0),ROUNDDOWN(정률법_기초미상각잔액*상각률*사용월수/연간월수,0))",
         "값": result_data["상각범위액"],
         "설명": f"정액법: 정액법_취득가액 × 상각률 × 사용월수/연간월수, 정률 법: 정률법_기초미상각잔액 × 상각률 × 사용월수/연간월수 (법인세법 시행령 제26조⑥⑦)"},
        {"이름": "회사계상액",
         "식": "장부상각비 + 즉시상각의제",
         "값": 회사계상액,
         "설명": f"회사계상 감가상각비 = 장부상각비 + 당기즉시상각의제 = {booked_depreciation:,} + {즉시상각의제:,} = {회사계상액:,}원"},
        {"이름": "상각부인액",
         "식": "MAX(회사계상액-상각범위액,0)",
         "값": result_data["상각부인액"],
         "설명": "MAX(회사계상액 − 상각범위액, 0) — 손금산입 부인액 (유보)"},
        {"이름": "시인부족액",
         "식": "MAX(상각범위액-회사계상액,0)",
         "값": result_data["시인부족액"],
         "설명": "MAX(상각범위액 − 회사계상액, 0) — 시인부족액"},
        {"이름": "전기부인액_추인",
         "식": "MIN(시인부족액,MAX(전기부인누계,0))",
         "값": result_data["전기부인액_추인"],
         "설명": "시인부족액과 양수인 전기부인누계 중 작은 금액을 추인 (△유보, 영 제32조①)"},
    ]

    범위단계 = 계산식[2]
    미상각_수식 = "정률법_기초미상각잔액"
    상한_수식 = f"MAX({미상각_수식}-비망가액,0)"
    방법변경 = calc_data["상각방법_변경"]
    정액상한 = calc_data["정액법_상각종료_상한적용"]
    if 생산량내역 or 정액상한 or methodName == "정률법":
        계산식_입력.append({"이름": "비망가액", "값": calc_data["비망가액"], "설명": "영 제26조⑦ 상각종료 비망가액"})
    기준액_수식 = {
        "취득가액": "정액법_취득가액",
        "기초미상각": 미상각_수식,
        "변경연도": "변경연도_기준액 + 즉시상각의제",
    }
    if (생산량내역 or 방법변경 or {}).get("기준금액_구분") == "변경연도":
        계산식_입력.append({"이름": "변경연도_기준액", "값": method_change["change_year_tax_base"],
                         "설명": "변경 시점 기준액(당기 즉시상각의제 제외)"})
    if 생산량내역:
        for 이름 in ("당기생산량", "총예정량", "변경전_누적생산량"):
            계산식_입력.append({"이름": 이름, "값": 생산량내역[이름], "설명": 이름})
        구분 = 생산량내역["기준금액_구분"]
        분모_수식 = "총예정량"
        if 구분 == "기초미상각":
            분모_수식 = "총예정량 - 변경전_누적생산량"
        elif 구분 == "변경연도":
            분모_수식 = "변경시점_잔존예정량"
            계산식_입력.append({"이름": 분모_수식, "값": method_change["change_year_remaining_estimated"],
                             "설명": "변경 시점의 잔존예정량"})
        계산식[2:2] = [
            {"이름": "생산량비례_기준액", "식": 기준액_수식[구분], "값": 생산량내역["기준금액"], "설명": "생산량비례법 기준금액"},
            {"이름": "기준예정량", "식": 분모_수식, "값": 생산량내역["분모_기준예정량"], "설명": "생산량비례법 산식의 분모"},
        ]
        범위단계.update(식=f"ROUNDDOWN(MIN(MAX(0,생산량비례_기준액*당기생산량/기준예정량),{상한_수식}),0)",
                    설명=생산량내역["적용조문"])
    elif 정액상한:
        구분 = 방법변경["기준금액_구분"] if 방법변경 else "취득가액"
        계산식.insert(2, {"이름": "정액법_적용기준액", "식": 기준액_수식[구분],
                         "값": calc_data["정액법_적용기준액"], "설명": "정액법 적용 기준액"})
        범위단계.update(식=f"ROUNDDOWN(MIN(MAX(0,정액법_적용기준액*상각률*사용월수/연간월수),{상한_수식}),0)",
                    설명="정액법 상각범위액에 비망가액 상한 적용(영 제26조⑦)")
    elif methodName == "정률법":
        계산식_입력.append({"이름": "정률법_잔존가액", "값": calc_data["정률법_잔존가액"],
                         "설명": "영 제26조⑥ 가산 판정용 취득가액의 5%"})
        기본액 = f"MAX(0,{미상각_수식}*상각률*사용월수/연간월수)"
        가산액 = f"IF({미상각_수식}-{기본액}<=정률법_잔존가액,정률법_잔존가액,0)"
        범위단계.update(식=f"ROUNDDOWN(MIN({기본액}+{가산액},{상한_수식}),0)",
                    설명="정률법 기본액에 잔존가액 가산 조건과 비망가액 상한 적용(영 제26조⑥·⑦)")
    elif asset_class == "기타무형자산":
        적용연수 = 5 if method == "무신고" else 적용연수
        계산식_입력.append({"이름": "적용내용연수", "값": 적용연수, "설명": "기타 무형자산 적용 내용연수"})
        범위단계.update(식=f"ROUNDDOWN(MIN(정액법_취득가액*사용월수/(연간월수*적용내용연수),MAX({미상각_수식},0)),0)",
                    설명="기타 무형자산의 경과월수 비례액과 기초 미상각잔액 중 작은 금액")

    근거 = "법인세법 제23조, 시행령 제26조·제28조·제30조·제31조·제32조, 시행규칙 별표 4"
    if method_change is not None:
        근거 += ", 법인세법 시행령 제27조"
    if useful_life_change is not None:
        근거 += ", 법인세법 시행령 제29조"
    return _ok(result_data, 근거, 계산=calc_data, 판단=판단_data, 산식=산식_data,
               계산식_입력=계산식_입력, 계산식=계산식)


# ── 끝에서 끝까지: 퇴직급여충당금·확정급여형 퇴직연금충당금 세무조정 ──
# 어휘 항목: 퇴직급여충당금_한도(vocab.rule에서 총급여_비율·추계액_적립비율·처리·지급·퇴직연금_지급 읽음)
# facts_vocab.json 수정 금지 — 연도표 적립비율은 vocab.rule로 읽는다.


# 본문은 tools_cit.py
@mcp.tool(annotations=CALC)
@_guard
def retirement_allowance_adjustment(
    year: YEAR,
    allowance: Annotated[dict, Field(description="장부상 퇴직급여충당금(원) {opening: 기초, closing: 기말, provision?: 당기 설정(손비 계상), paid_cash?: 회사가 직접 지급하고 충당금과 상계, paid_pension?: 퇴직연금운용자산에서 지급하고 충당금과 상계, other_increase?: 합병·사업양수 승계 등 설정 아닌 증가, dc_conversion?: 확정기여형 전환자의 설정 전 계상 충당금 {prior_estimate_total, prior_estimate_dc} 또는 {amount}, 선택 related_disallowed·paid} — 생략 키는 0, 기초+증가−감소=기말이어야 함")],
    prior_disallowed: Annotated[int, Field(description="기초 퇴직급여충당금 부인누계(유보 잔액, 원)", ge=0)],
    estimate: Annotated[dict | None, Field(description="기말 퇴직급여추계액(원) {lump_sum: 일시퇴직기준, actuarial?: 보험수리기준(영 제44조의2제4항제1호의2 금액)} — 설정액이나 퇴직연금이 있으면 필수")] = None,
    salary: Annotated[dict | None, Field(description="당기 총급여액(원) {total: 전체 임원·직원 총급여, dc_members?: 확정기여형 퇴직연금 설정자분, not_eligible?: 퇴직급여 지급대상 아닌 자(예: 규정상 1년 미만 근속자)분} — 당기 설정액이 있으면 필수")] = None,
    succeeded_disallowed: Annotated[int, Field(description="other_increase 중 합병 등으로 승계한 부인누계(유보, 원)", ge=0)] = 0,
    conversion_fund: Annotated[int, Field(description="국민연금 퇴직금전환금 기말잔액(원)", ge=0)] = 0,
    pension: Annotated[dict | None, Field(description="확정급여형 퇴직연금(원) {asset_closing: 퇴직연금운용자산 기말잔액, asset_opening?: 퇴직연금운용자산 기초잔액(있으면 운용자산기초·운용자산납입 도출에 사용), deposited?: 당기 납입액(있으면 운용자산납입에 사용, asset_opening과 함께 있으면 둘 다 사용), prior_deducted: 세무상 퇴직연금충당금 기초잔액(이미 손금산입한 부담금 누계, △유보), book_provision?: 결산에 계상한 퇴직연금충당금(신고조정이면 0), book_paid?: 당기 퇴직연금운용자산에서 지급하고 장부 퇴직연금충당금과 상계한 금액(퇴직급여충당금과 상계한 몫은 allowance.paid_pension), dc_transferred_allowance?: 확정기여형 전환자의 설정 전 기계상 퇴직급여충당금} — 없으면 퇴직연금 조정 생략")] = None,
) -> dict:
    """Retirement allowance reserve and defined benefit pension tax adjustment (퇴직급여충당금).
    퇴직급여충당금·확정급여형 퇴직연금충당금 세무조정(법인세법 제33조, 시행령 제44조의2·제60조, 시행규칙 제24조).
    언제: 법인세 세무조정에서 퇴직급여충당금 한도초과, 퇴직금 지급 시 상계·부인액 추인, 퇴직연금 부담금 손금산입 한도를 함께 계산할 때.
    입력:
      year — 사업연도(2016~2026), 추계액 적립비율은 연도표(2016년 이후 0%).
      allowance — 장부상 퇴직급여충당금 {opening, closing, provision?, paid_cash?, paid_pension?, other_increase?}.
      prior_disallowed — 기초 부인누계(유보). succeeded_disallowed — 합병 등으로 승계한 부인누계.
      estimate — 기말 추계액 {lump_sum, actuarial?}, 큰 금액을 씀.
      salary — 총급여 {total, dc_members?, not_eligible?}: 확정기여형 설정자·지급대상 아닌 자 제외.
      conversion_fund — 퇴직금전환금 기말잔액.
      pension — 확정급여형 {asset_closing, asset_opening?(운용자산 기초잔액, 있으면 운용자산기초·운용자산납입 도출), deposited?(당기 납입액, 있으면 운용자산납입에 사용), prior_deducted, book_provision?, book_paid?(운용자산 지급 중 장부 퇴직연금충당금 상계분), dc_transferred_allowance?}.
      운용자산에서 퇴직금을 지급한 해에는 장부 퇴직연금충당금 상계분(book_paid)과 퇴직급여충당금 상계분(paid_pension)을 나눠 넣어야 세무상 연금충당금 잔액이 맞는다.
    결과: 세무조정(구분·조정 손금불산입/손금산입·금액·소득처분 유보/△유보), 소득금액_순영향, 계산(세무상 잔액·한도). 입력이 모자라거나 장부 증감이 맞지 않으면 error.
    확정기여형 전환: 설정 전 계상 퇴직급여충당금(시행규칙 제31조제2항)은 allowance.dc_conversion={prior_estimate_total: 직전 사업연도말 재직자 전원 추계액, prior_estimate_dc: 그중 해당 사업연도 확정기여형 설정자 추계액}으로 계산하거나 {amount}로 직접 입력(확정급여형 퇴직연금이 없어도 됨), related_disallowed(그 몫과 관련된 부인액)는 기초 부인누계에서 제외(별지 제32호서식 작성방법 2·3).
    설정 전 근무기간분 부담금으로 지출해 충당금과 상계한 금액은 dc_conversion.paid(paid_cash에 포함)로 넣으면 설정 전 충당금에서 먼저 지출한 것으로 봄(법인세과-1032, 2009.9.21.). 한계: 그 몫과 관련된 부인액의 추인 시기는 계산하지 않음."""
    _e = _neg_err(*[(f"pension.{_k}", pension.get(_k), "퇴직연금 금액") for _k in ("asset_closing", "asset_opening", "deposited", "prior_deducted",
                                                                              "book_paid", "book_provision", "dc_transferred_allowance")]
                  if isinstance(pension, dict) else [])
    if _e:
        return _e
    return _retirement_allowance_adjustment_impl(year, allowance, prior_disallowed, estimate, salary, succeeded_disallowed, conversion_fund, pension)


def main():
    import argparse
    p = argparse.ArgumentParser(prog="korean-tax-calc-mcp", description="한국 세금 계산 MCP 서버")
    p.add_argument("--http", action="store_true"); p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8001)))
    p.add_argument("--tool-profile", choices=("default", "full"),
                   help="시작할 때 표시할 도구 목록 (default: 검색·묶음 안내, full: 전체)")
    a = p.parse_args()
    try:
        _entry_catalog.initial = _entry_catalog.startup_selection(a.tool_profile, os.environ)
    except ValueError as e:
        p.error(str(e))
    if a.http:
        import uvicorn
        from .security import http_app
        try:
            app = http_app(mcp, a.host)
        except ValueError as e:
            p.error(str(e))
        uvicorn.run(app, host=a.host, port=a.port)
    else:
        mcp.run("stdio")


# ── 끝에서 끝까지: 의제배당 — 감자·주식소각·퇴사·탈퇴·해산
# 어휘 항목: 의제배당_감자 (vocab.rule_on / vocab.basis 사용, facts_vocab.json 수정 금지)
# 기준일: 결의·퇴사·탈퇴일(YYYY-MM-DD), 해산은 잔여재산가액 확정일


@mcp.tool(annotations=CALC)
@_guard
def deemed_dividend_capital_reduction(
    shareholder_type: Annotated[Literal["법인", "개인"], Field(description="주주 구분 — 법인세법 제16조·영 제14조(법인) / 소득세법 제17조·영 제27조(개인)")],
    event: Annotated[Literal["감자", "주식소각", "퇴사·탈퇴", "해산"], Field(description="사유 — 감자(유상감자)·주식소각은 일부 소멸 가능, 퇴사·탈퇴·해산은 보유 주식 전부 소멸")],
    resolution_date: Annotated[str, Field(description="감자·소각 결의일(퇴사·탈퇴는 그 날, 해산은 잔여재산가액 확정일), YYYY-MM-DD. 단기소각 2년 기간의 기준")],
    acquisitions: Annotated[list, Field(description="주식 취득·처분 이력 [{date:'YYYY-MM-DD', shares, kind:'유상취득'|'무상주_과세'|'무상주_비과세'|'처분', unit_cost?(유상취득 1주당 취득가액), source?(무상주_비과세 재원: 주식발행초과금·자본준비금·재평가적립금)}] — 무상주 date는 자본전입 결의일")],
    cash_received: Annotated[int, Field(description="받은 금전(원)", ge=0)],
    property_value: Annotated[int, Field(description="받은 금전 외 재산의 가액(원) — 취득 당시 시가(주식이면 영 제14조제1항·소득세법 시행령 제27조제1항 평가액). 없으면 0", ge=0)] = 0,
    cancelled_shares: Annotated[int | None, Field(description="소멸(소각·감자)된 주식 수. 퇴사·탈퇴·해산은 생략하면 보유 주식 전부", ge=1)] = None,
    par_value: Annotated[int | None, Field(description="1주당 액면가액(원) — 무상주_과세가 있으면 필수(취득가액 = 액면가액)", ge=1)] = None,
) -> dict:
    """Deemed dividend on capital reduction, share cancellation, withdrawal or dissolution (의제배당).
    감자·주식소각·퇴사·탈퇴·해산 시 의제배당 = 받은 금전·재산가액 − 소멸 주식 취득가액. 언제: 유상감자·주식소각·퇴사·탈퇴·해산으로 주주가 대가를 받았을 때 의제배당을 계산한다. 무상주 과세 여부는 deemed_dividend_bonus_shares로 먼저 판단해 kind에 넣는다.
    입력:
      shareholder_type — '법인' | '개인'.
      event — '감자' | '주식소각' | '퇴사·탈퇴' | '해산'.
      resolution_date — 결의일 등(YYYY-MM-DD).
      acquisitions — [{date, shares, kind, unit_cost?, source?}]: 유상취득은 unit_cost, 무상주_과세는 액면가액, 무상주_비과세는 0. 처분은 보유 감소.
      cash_received — 받은 금전(원). property_value — 금전 외 재산 시가(원).
      cancelled_shares — 소멸 주식 수(퇴사·탈퇴·해산은 생략 시 전부).
      par_value — 1주당 액면가액(무상주_과세가 있으면 필수).
    결과: 의제배당금액, 단기소각주식수(결의일 전 2년 이내 비과세 무상주 — 먼저 소각, 취득가액 0; 개인은 주식발행초과금 전입분 제외), 평균단가(나머지 주식 총평균), 소멸주식 취득가액, 소각 후 1주당 장부가액, 산식, 근거.
      사실이 빠지거나 맞지 않으면 'error'와 '필요 입력'을 돌려주고 계산하지 않음."""
    _e = _range_err(("resolution_date", resolution_date if isinstance(resolution_date, str) and len(resolution_date) == 10 else None))
    if _e:
        return _e
    # ── dates ──
    try:
        res_dt = date.fromisoformat(resolution_date)
    except (ValueError, TypeError):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"resolution_date='{resolution_date}' YYYY-MM-DD 형식 아님"],
                "필요 입력": ["resolution_date (YYYY-MM-DD)"]}

    res_yyyymmdd = res_dt.year * 10000 + res_dt.month * 100 + res_dt.day
    year = res_dt.year

    # ── vocab 규칙 ──
    rule = vocab.rule_on("의제배당_감자", res_yyyymmdd)
    basis_list = vocab.basis("의제배당_감자", year)

    단기소각_기간_년 = rule.get("단기소각_기간_년", 2)
    단기소각_적용사유 = rule.get("단기소각_적용사유", [])
    취득구분 = rule.get("취득구분", {})
    단기소각_재원 = rule.get("단기소각_재원", {})
    사유별근거 = rule.get("사유별_근거", {})
    취득가액근거 = rule.get("취득가액_근거", {})

    # ── event·shareholder_type 검증 ──
    if event not in 사유별근거:
        허용 = list(사유별근거.keys())
        return {"error": f"지원하지 않는 사유 '{event}' — 계산 안 함",
                "허용값": {"event": 허용}}
    if shareholder_type not in ("법인", "개인"):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"shareholder_type='{shareholder_type}' 은(는) 지원하지 않음"],
                "허용값": {"shareholder_type": ["법인", "개인"]}}

    # ── acquisitions 검증 ──
    problems: list[str] = []
    for i, a in enumerate(acquisitions or []):
        if not isinstance(a, dict):
            problems.append(f"항목 {i+1}: {{키: 값}} 꼴의 객체로 넣으세요")
            continue
        d = str(a.get("date", ""))
        if len(d) != 10:
            problems.append(f"항목 {i+1}({a.get('kind','-')}): date='{d}' — YYYY-MM-DD 필요")
            continue
        try:
            adt = date.fromisoformat(d)
        except (ValueError, TypeError):
            problems.append(f"항목 {i+1}({a.get('kind','-')}): date='{d}' 파싱 오류")
            continue
        k = a.get("kind", "")
        if k not in ("유상취득", "무상주_과세", "무상주_비과세", "처분"):
            problems.append(f"항목 {i+1}: kind='{k}' 지원하지 않음")
        elif k in ("무상주_과세", "무상주_비과세") and d > resolution_date:
            problems.append(f"항목 {i+1}({k}): 결의일({resolution_date}) 이후 취득")
        s = a.get("shares")
        if not isinstance(s, int) or s <= 0:
            problems.append(f"항목 {i+1}({k}): shares 양수 정수 필요 (현재 {s!r})")
        if k == "유상취득" and (a.get("unit_cost") is None or not isinstance(a.get("unit_cost"), int) or a["unit_cost"] <= 0):
            problems.append(f"항목 {i+1}(유상취득): unit_cost(1주당 취득가액, 양수 정수) 필요")

    # ── par_value 검증 ──
    has_taxable_bonus = any((a.get("kind") == "무상주_과세") for a in (acquisitions or []))
    if has_taxable_bonus and (par_value is None or not isinstance(par_value, int) or par_value <= 0):
        problems.append("무상주_과세가 있는데 par_value(액면가, 양수 정수) 필요")

    # ── cancelled_shares 검증 ──
    short_term_event = event in 단기소각_적용사유
    if short_term_event and (cancelled_shares is None or not isinstance(cancelled_shares, int) or cancelled_shares <= 0):
        problems.append(f"{event}은(는) cancelled_shares(소멸 주식 수, 양수 정수) 필수")

    has_missing_unit_cost = any(a.get("kind") == "유상취득" and a.get("unit_cost") is None for a in (acquisitions or []))

    if problems:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": problems,
                "필요 입력": _capital_reduction_필요입력(has_taxable_bonus, short_term_event, problems, event, has_missing_unit_cost),
                "허용값": {"kind": {"유상취득": "주식 유상 매입", "무상주_과세": "과세 무상주(액면가)", "무상주_비과세": "비과세 무상주(취득가액 0)", "처분": "보유 주식 처분"},
                           "단기소각_재원": {"주식발행초과금": "주식발행초과금 전입", "자본준비금": "자본준비금 전입", "재평가적립금": "재평가적립금 전입"}}}

    # ── cutoff 계산 + short_term_event 판정 ──
    cutoff = date(res_dt.year - 단기소각_기간_년, res_dt.month, res_dt.day)
    try:
        cutoff = date(res_dt.year - 단기소각_기간_년, res_dt.month, res_dt.day)
    except ValueError:
        cutoff = date(res_dt.year - 단기소각_기간_년, 12, 31)
    short_term_event = event in 단기소각_적용사유

    # ── 날짜순 정렬 후 fra 구축 + 기타 주식 집계 + 처분 처리 ──
    # (1) 단기소각 대상 비과세 무상주 프로필 추출 (단기소각 이벤트인 경우만)
    단기소각_대상_프로필 = []  # (date, shares, source)
    if short_term_event:
        for a in sorted(acquisitions, key=lambda a: a["date"]):
            if a.get("kind") != "무상주_비과세":
                continue
            adt = date.fromisoformat(a["date"])
            if adt >= cutoff and adt <= res_dt:
                src = a.get("source", "")
                if shareholder_type == "개인" and src == "주식발행초과금":
                    continue  # 개인: 주식발행초과금 전입분 제외
                # 개인: 단기소각기간 내 비과세 무상주는 재원(source) 필수 — 재원 따라 단기소각 포함/제외 결정
                if shareholder_type == "개인" and not src:
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"항목 ({a['date']}, 무상주_비과세): 개인 주주의 단기소각기간 내 비과세 무상주는 source(재원) 필요"],
                            "필요 입력": ["acquisitions[i].source — 무상주 재원(주식발행초과금·자본준비금·재평가적립금)"],
                            "허용값": {"kind": {"유상취득": "주식 유상 매입", "무상주_과세": "과세 무상주(액면가)", "무상주_비과세": "비과세 무상주(취득가액 0)", "처분": "보유 주식 처분"},
                                       "단기소각_재원": {"주식발행초과금": "주식발행초과금 전입", "자본준비금": "자본준비금 전입", "재평가적립금": "재평가적립금 전입"}}}
                단기소각_대상_프로필.append((a["date"], int(a["shares"]), src))

    # (2) 처분 목록 (단기소각 기간 중 여부 표시)
    처분_목록 = []
    for a in sorted(acquisitions, key=lambda a: a["date"]):
        if a.get("kind") != "처분":
            continue
        adt = date.fromisoformat(a["date"])
        is_within = short_term_event and adt >= cutoff and adt <= res_dt
        처분_목록.append((a["date"], int(a["shares"]), is_within))

    # (3) fra 구축 + 기타 주식 집계 + 처분 비례 감소 처리
    acqs = sorted(acquisitions, key=lambda a: a["date"])
    held = 0
    fra = []
    기타_총취득원가 = 0  # 유상취득 + 무상주_과세 + 비과세(단기 대상 제외)
    기타_총주식수 = 0
    # 단기소각 대상 프로필의 현재 주식 수 (처분 시 감소)
    단기_프로필_상태 = {dp[0]: {"shares": dp[1], "source": dp[2]} for dp in 단기소각_대상_프로필}

    for a in acqs:
        k = a.get("kind", "")
        s = int(a["shares"])
        if k == "유상취득":
            uc = int(a["unit_cost"])
            held += s
            기타_총취득원가 += s * uc
            기타_총주식수 += s
            fra.append({"date": a["date"], "kind": k, "shares": s, "unit_cost": uc,
                        "source": None, "held_after": held})
        elif k == "무상주_과세":
            held += s
            기타_총취득원가 += s * par_value
            기타_총주식수 += s
            fra.append({"date": a["date"], "kind": k, "shares": s, "unit_cost": par_value,
                        "source": None, "held_after": held})
        elif k == "무상주_비과세":
            src = a.get("source", "")
            held += s
            is_short = (a["date"], src) in {(dp[0], dp[2]) for dp in 단기소각_대상_프로필}
            if not is_short:
                기타_총주식수 += s
                # 취득가액 0이므로 기타_총취득원가 += 0 (변화 없음)
            fra.append({"date": a["date"], "kind": k, "shares": s, "unit_cost": 0,
                        "source": src, "held_after": held, "_short_eligible": is_short})
        elif k == "처분":
            adt = date.fromisoformat(a["date"])
            held -= s
            is_within = short_term_event and adt >= cutoff and adt <= res_dt
            dispose_ratio = 0.0
            if is_within:
                # 단기소각 기간 중 처분 → 비례 처분 (영 제14조③ 후단 / 소득세법 시행령 제27조③ 후단)
                prev_held = held + s
                if prev_held > 0:
                    dispose_ratio = s / prev_held
                    # 단기소각 대상 주식 수 비례 감소
                    총_단기 = sum(dp["shares"] for dp in 단기_프로필_상태.values())
                    if 총_단기 > 0:
                        감소_총량 = _trunc_won(총_단기, dispose_ratio)  # 정수 내림
                        # 각 항목에 비례 배분 (나머지는 주식 수가 큰 항목에 할당)
                        배분 = []
                        for dp_key, dp_val in 단기_프로필_상태.items():
                            if dp_val["shares"] > 0:
                                몫 = _trunc_won(dp_val["shares"], dispose_ratio)
                                배분.append((dp_key, 몫))
                        남은_감소 = 감소_총량 - sum(b[1] for b in 배분)
                        if 남은_감소 > 0:
                            배분.sort(key=lambda x: 단기_프로필_상태[x[0]]["shares"], reverse=True)
                            for i in range(min(남은_감소, len(배분))):
                                배분[i] = (배분[i][0], 배분[i][1] + 1)
                        for dp_key, 감소 in 배분:
                            단기_프로필_상태[dp_key]["shares"] = max(0, 단기_프로필_상태[dp_key]["shares"] - 감소)
                    # 기타 주식 총취득원가·총주식수 비례 감소
                    기타_총취득원가 = _trunc_won(기타_총취득원가, 1 - _exact(dispose_ratio))
                    기타_총주식수 = _trunc_won(기타_총주식수, 1 - _exact(dispose_ratio))
            fra.append({"date": a["date"], "kind": k, "shares": s, "unit_cost": None,
                        "source": None, "held_after": held, "_dispose_ratio": dispose_ratio,
                        "_is_within_period": is_within})

    if held < 0:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"취득이력상 보유 주식 음수({held}) — 처분의 합계 > 취득 합계"],
                "필요 입력": ["취득·처분 이력 합계 확인"]}

    # 처분 후 단기소각 대상 프로필 재구성
    단기소각_대상_프로필 = [(dp_key, dp_val["shares"], dp_val["source"]) for dp_key, dp_val in 단기_프로필_상태.items() if dp_val["shares"] > 0]
    단기소각_대상_주식수 = sum(dp[1] for dp in 단기소각_대상_프로필)

    # ── 소멸 주식 수 결정 ──
    if event in ("퇴사·탈퇴", "해산"):
        cs = held if cancelled_shares is None else int(cancelled_shares)
    else:
        cs = int(cancelled_shares)

    if cs > held:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"cancelled_shares({cs}) > 결의일 보유 주식({held})"],
                "필요 입력": [f"cancelled_shares ≤ 결의일 보유 주식({held})"]}

    if cs == 0:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["소멸 주식 수 0 — 계산할 대상 없음"],
                "필요 입력": ["cancelled_shares ≥ 1"]}

    # ── 소멸 주식 배분: 단기소각 먼저, 나머지를 일반소각 ──
    D = min(단기소각_대상_주식수, cs)
    G = cs - D

    # ── 평균단가 계산 (총평균법) ──
    # 수정 1: 단기소각 대상 비과세 주식은 총평균 계산에서 제외
    #   평균단가 = (단기소각 제외 기타 주식 총취득원가) ÷ (기타 주식 수)
    총취득원가 = 기타_총취득원가
    총주식수 = 기타_총주식수
    평균단가 = (총취득원가 // 총주식수) if 총주식수 > 0 else 0

    # ── 소멸주식 취득가액 ──
    # 수정 2: 해산·퇴사·탈퇴는 단기소각 특례 없음 → 평균 없이 전체 취득가액
    if event in ("퇴사·탈퇴", "해산"):
        소멸주식_취득가액 = 기타_총취득원가  # 처분 비례 반영 후 기타 총취득원가
    else:
        일반취득가액 = G * 평균단가
        소멸주식_취득가액 = D * 0 + 일반취득가액

    # ── 의제배당 ──
    받은대가 = cash_received + property_value
    의제배당 = max(0, 받은대가 - 소멸주식_취득가액)

    # ── 소각 후 잔여 보유주식 + 장부가액 ──
    소각후_보유주식수 = held - cs
    소각전_장부가액 = 기타_총취득원가  # 처분 비례 반영 후
    소각후_장부가액 = 소각전_장부가액 - 소멸주식_취득가액
    소각후_1주당_장부가액 = (소각후_장부가액 // 소각후_보유주식수) if 소각후_보유주식수 > 0 else 0.0

    # ── 근거 조성 ──
    # 개인 주주는 단기소각(D) 유무와 무관하게 소득세법 시행령 제27조(취득가액 계산 근거)를 항상 포함
    # 법인 주주는 D>0일 때만 법인세법 시행령 제14조(취득가액 근거) 포함 (기존 동작 유지)
    근거_기본 = 사유별근거.get(event, {}).get(shareholder_type, "")
    if shareholder_type == "개인":
        근거_전체 = 근거_기본 + f" {취득가액근거.get('개인', '')}"
    elif D > 0:
        근거_전체 = 근거_기본 + f" {취득가액근거.get('법인', '')}"
    else:
        근거_전체 = 근거_기본

    # 비고/주의 — 최상위 키로 반환 (받은대가 ≤ 소멸주식 취득가액이면 "의제배당 없음"이 첫 원소)
    주의: list[str] = []
    if event in ("감자", "주식소각") and 단기소각_재원.get(shareholder_type, {}).get("재평가적립금") == "확인 필요":
        주의.append(f"개인 주주의 재평가적립금 재원 비과세 무상주는 단기소각 해당 여부를 별도 확인 필요")
    if G > 0 and 평균단가 == 0:
        주의.append("평균단가 0 — 소멸주식 취득가액 0, 의제배당 = 받은 대가 전액")
    if property_value > 0:
        주의.append(f"받은 재산가액 {property_value:,}원 포함 — 주식이면 결의일 시가(영 제14조①·소득세법 시행령 제27조①) 기준")
    if 받은대가 <= 소멸주식_취득가액 and 의제배당 == 0:
        주의.insert(0, f"의제배당 없음 — 받은 대가 {받은대가:,}원이 소멸주식 취득가액 {소멸주식_취득가액:,}원 이하(손실은 의제배당 아님, 주식 처분손실로 별도 처리)")

    # ── 취득이력 상세 (소각분 기록) ──
    취득이력: list[dict] = []
    rem_D = D
    rem_G = G
    단기소각_대상_날짜소스_현재 = {(dp[0], dp[2]) for dp in 단기소각_대상_프로필}

    for fa in fra:
        k = fa["kind"]
        s = fa["shares"]
        date_str = fa["date"]
        source = fa.get("source", "") or ""
        is_short_eligible = (k == "무상주_비과세" and (date_str, source) in 단기소각_대상_날짜소스_현재)
        is_disposal = (k == "처분")

        if is_short_eligible and not is_disposal:
            short_take = min(s, rem_D)
            gen_take = 0
            if short_take < s:
                gen_take = min(s - short_take, rem_G)
            short_take = min(short_take, rem_D)
            gen_take = min(gen_take, rem_G)
            rem_D -= short_take
            rem_G -= gen_take
            short_reduction = short_take
            gen_reduction = gen_take
            value_reduction = gen_take * 평균단가
            short_flag = True
        elif is_disposal:
            short_reduction = 0
            gen_reduction = 0
            value_reduction = 0
            short_flag = False
        else:
            gen_take = min(s, rem_G)
            gen_reduction = gen_take
            value_reduction = gen_take * 평균단가
            rem_G -= gen_take
            short_reduction = 0
            short_flag = False

        취득이력.append({
            "일자": date_str,
            "구분": k,
            "주식수": s,
            "취득가액": (fa["unit_cost"] * s) if fa["unit_cost"] else 0,
            "단기소각": short_flag,
            "재원": source if k == "무상주_비과세" else "",
            "단기소각_감소": short_reduction,
            "일반_감소": gen_reduction,
            "취득가액_감소": value_reduction,
        })

    # 산식 문자열
    산식_parts = [
        f"의제배당 = 받은 금전 {cash_received:,}원 + 재산가액 {property_value:,}원 − 소멸주식 취득가액 {소멸주식_취득가액:,}원",
        f"받은 대가 합계 = {받은대가:,}원",
        f"소멸주식수 = 단기소각 {D}주 + 일반소각 {G}주 = {cs}주",
    ]
    if D > 0:
        산식_parts.append(f"단기소각 {D}주(결의일 전 {단기소각_기간_년}년 이내 비과세 무상주, 먼저 소각, 취득가액 0)")
    if G > 0:
        산식_parts.append(f"일반소각 {G}주 × 평균단가 {평균단가:,}원 = 취득가액 {일반취득가액 if event not in ('퇴사·탈퇴', '해산') else 소멸주식_취득가액:,}원")
        산식_parts.append(f"평균단가 = 총취득원가 {총취득원가:,}원 ÷ 총주식수 {총주식수}주 = {평균단가:,}원 (총평균법: 유상취득 + 무상주_과세 액면가 + 무상주_비과세 0, 단기소각 대상 제외)")
    산식_parts.append(f"소멸주식 취득가액 = {소멸주식_취득가액:,}원")
    산식_parts.append(f"의제배당 = {받은대가:,} − {소멸주식_취득가액:,} = {의제배당:,}원 (음수면 0)")
    산식_parts.append(f"소각후 보유주식수 = 결의일 보유 {held}주 − 소멸 {cs}주 = {소각후_보유주식수}주")
    산식_parts.append(f"소각후 1주당 장부가액 = (총취득원가 {총취득원가:,} − 소멸 취득가액 {소멸주식_취득가액:,}) ÷ {소각후_보유주식수}주 = {소각후_1주당_장부가액:,}원" if 소각후_보유주식수 > 0 else "소각후 1주당 장부가액 = 0 (보유 주식 없음)")

    return _ok({
        "의제배당금액": 의제배당,
        "받은대가": 받은대가,
        "소멸주식_취득가액": 소멸주식_취득가액,
        "소멸주식수": cs,
        "단기소각주식수": D,
        "단기소각_보유주식수": 단기소각_대상_주식수,
        "일반소각주식수": G,
        "평균단가": float(평균단가),
        "결의일_보유주식수": held,
        "소각후_보유주식수": 소각후_보유주식수,
        "소각후_1주당_장부가액": float(소각후_1주당_장부가액),
        "주주구분": shareholder_type,
        "사유": event,
        "근거": 근거_전체,
        "산식": "\n".join(산식_parts),
        "취득이력": 취득이력,
    }, 근거_전체, 주의=주의)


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


def _자본이득_기간키_설명(계산: dict) -> dict:
    """양도소득 부표 'n년 이상 n+1년 미만' 칸에 들어가는 기간 키(_이상/_미만)의 설명."""
    d: dict = {}
    for k, v in 계산.items():
        if not isinstance(v, int):
            continue
        if k.endswith("_이상"):
            base = k[:-4]                      # "비과세_보유기간" / "비과세_거주기간" / "장기공제_거주기간"
            d[k] = f"{base} = 보유·거주기간을 연 단위로 내림한 값(양도소득과세표준 신고서 부표의 '{v}년 이상 {v+1}년 미만' 칸에 들어가는 연수)"
        elif k.endswith("_미만"):
            base = k[:-4]
            d[k] = f"{base} = 위 '_이상' 연수({계산.get(base+'_이상','?')})의 다음 해({v}년) — 부표 '{v-1}년 이상 {v}년 미만' 칸에 해당"
    return d


@mcp.tool(annotations=CALC)
@_guard
def capital_gains_income(
        asset_type: Annotated[str, Field(description="양도자산 종류 — '토지'|'건물'(주택 아닌 건물)|'주택'(딸린 토지 포함)|'분양권'(주택 분양권). 그 밖의 자산은 지원하지 않음")],
        acquisition_date: Annotated[str, Field(description="취득일 YYYY-MM-DD(대금청산일, 등기접수일이 앞서면 그날)")],
        transfer_date: Annotated[str, Field(description="양도일 YYYY-MM-DD(대금청산일, 2017-01-01 ~ 2026-12-31)")],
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
        heavy_multi_home: Annotated[bool | None, Field(description="one_house=False인 주택: 다주택 중과(제104조제7항) 대상 여부(이전 입력). False=중과 대상 아님. True만으로는 계산하지 않음 — houses_count·adjusted_area로 입력")] = None,
        houses_count: Annotated[int | None, Field(description="one_house=False인 주택: 양도일 현재 1세대 주택 수(조합원입주권·분양권 포함, 분양권은 2021.1.1. 이후 취득분부터). 영 제167조의3제1항·제167조의10제1항 각 호 외의 부분 괄호(지방 기준시가 3억원 이하 주택 등)로 주택 수에서 빼는 주택은 사용자가 판단해 뺀 수. 2=1세대 2주택(제104조제7항제1호·제2호), 3 이상=3주택 이상(3호·4호)", ge=1)] = None,
        adjusted_area: Annotated[bool | None, Field(description="one_house=False인 주택: 양도일 현재 조정대상지역 소재 여부. 2018~2020년 양도 분양권에도 필수")] = None,
        exclusion_reason: Annotated[str | None, Field(description="중과 배제 사유(사용자 주장, 요건 충족은 사용자 확인): '지방저가주택'|'장기임대주택'|'감면대상장기임대주택'|'장기사원용주택'|'조특법감면주택'|'문화재주택'|'상속주택'|'저당권실행취득주택'|'어린이집주택'|'취학근무요양'(2주택만)|'수도권밖주택'(2주택만)|'소송주택'(2주택만)|'기준시가1억이하'(2주택만)|'일반주택'|'조정지역공고전계약'|'1세대1주택특례주택'|'한시배제_경과'(2026.5.10.~11.9. 양도, 영 12호의2 나·다목)|'기타'(exclusion_basis 필수). 한시 배제(2019.12.17.~2020.6.30. 보유 10년 이상, 2022.5.10.~2026.5.9. 보유 2년 이상)는 도구가 날짜로 판정")] = None,
        exclusion_basis: Annotated[str | None, Field(description="exclusion_reason='기타'일 때 근거 조문·호와 요건 충족 사실")] = None,
        designated_area: Annotated[bool, Field(description="non_business_land=True인 토지: 지정지역(제104조의2제2항) 소재 여부. True면 2018.1.1. 이후 양도분 기본세율+20%p(제104조제4항제3호). apply_basic_deduction=True일 때 산출세액에 반영")] = False,
        apply_basic_deduction: Annotated[bool, Field(description="True면 양도소득 기본공제(연 250만원)와 과세표준까지 계산(같은 해 같은 그룹에서 이미 공제받았으면 False)")] = False,
        burdened_gift: Annotated[dict | None, Field(description="부담부증여(소득세법 시행령 제159조) — {증여가액, 채무액, 평가:'시가'|'기준시가', 취득_기준시가?(평가='기준시가'면 필수), 취득가액_실지?(평가='시가'면 필수)}. 증여가액·채무액으로 양도가액과 취득가액을 자동 계산. transfer_price나 acquisition_price와 함께 입력 불가")] = None,
        presale_flat_rate_excluded: Annotated[bool, Field(description="2018~2020년 조정대상지역 분양권: 종전 제104조제1항제4호 단서에 따른 50% 제외 요건을 충족하면 True(법정 무주택세대 또는 해당 연도 공고 전 양도계약·계약금 수령 요건).")] = False) -> dict:
    """Real estate capital gains income amount: one-house exemption, long-term holding deduction (양도소득금액).
    토지·건물·주택·분양권의 양도차익 → 1세대1주택 비과세·고가주택 안분 → 장기보유특별공제(표1·표2) → 양도소득금액(소득세법 제89조·제92조·제95조·제97조·제103조, 시행령 제154조·제156조·제159조의4(2021.2.17. 전 제159조의3)·제160조·제176조의2·제163조).
    언제: 부동산 양도소득금액·장기보유특별공제를 양도일 기준 공제율·고가주택 기준(2021.12.8. 전 9억원, 이후 12억원)으로 계산할 때.
    입력:
      자산 종류 → asset_type, 취득일·양도일 → acquisition_date·transfer_date,
      양도가액·취득가액(실지거래가액) → transfer_price·acquisition_price,
      자본적지출·양도비 → capital_expenditure·transfer_expenses, 등기 여부 → registered,
      (환산취득가액) acquisition_price=0이고 취득·양도 당시 기준시가 둘 다 있으면 환산취득가액 자동 계산(소득세법 시행령 제176조의2제2항제2호, 제163조제6항).
      (부담부증여) burdened_gift={증여가액, 채무액, 평가:'시가'|'기준시가', 취득_기준시가?, 취득가액_실지?} — 비율=채무액÷증여가액, 양도가액=증여가액×비율(=채무액), 취득가액: 평가='기준시가'면 취득_기준시가×비율+개산공제(토지·건물 3%, 미등기 0.3%), '시가'면 취득가액_실지×비율. transfer_price·acquisition_price와 함께 입력 불가.
      (주택) 1세대1주택 여부 → one_house, 비과세 요건 충족 → exempt_met, 거주기간(년) → residence_years,
      (주택, 1주택 아님) 다주택 중과(제104조제7항) → houses_count(1세대 주택 수)·adjusted_area(양도일 현재 조정대상지역)·exclusion_reason(배제 사유, 선택). 중과 대상 아님이 확실하면 heavy_multi_home=False.
        중과: 2018.4.1.~2021.5.31. 양도 2주택 +10%p·3주택 이상 +20%p, 2021.6.1.~ +20%p·+30%p, 장기보유특별공제 배제(제95조제2항), 단기 보유는 제104조제1항제2호·제3호 세액과 비교해 큰 세액.
        한시 배제: 2019.12.17.~2020.6.30. 보유 10년 이상(영 12호), 2022.5.10.~2026.5.9. 보유 2년 이상(영 12호의2) — 날짜로 도구가 판정. 2026.5.10. 이후 나·다목 경과 요건은 exclusion_reason='한시배제_경과'(사용자 주장).
      기본공제·과세표준·산출세액까지 → apply_basic_deduction(True면 제104조 세율로 산출세액·지방소득세도 계산: 보유 1년 미만·2년 미만 단기세율, 미등기 70%, 비사업용 토지 → non_business_land, 지정지역 비사업용 토지 → designated_area).
      (주택 분양권) 실지거래가액 기준, 장기보유특별공제 제외. 2018~2020년 양도는 adjusted_area와 presale_flat_rate_excluded로 종전 50% 특례를 적용하고, 2021.6.1. 이후에는 보유 1년 미만 70%, 1년 이상 60%.
      지원하지 않음(error): 분양권 지원 기간(2018~2020년, 2021.6.1.~2026.12.31.) 밖의 양도, 분양권 환산취득가액·부담부증여, 조합원입주권·주식, 2018.4.1. 전 양도 지정지역 3주택 이상 가산(제104조제4항제1호·제2호), 주택 수 계산(사용자 판단), 비과세 보유기간 예외, 주거용 전환, 고가주택 일부 양도.
      토지는 one_house=False, exempt_met=False 입력해도 오류 아님(주택 요건 무관).
    결과: 판단(비과세·고가주택·적용 표, 환산취득가액 사용 시 필요경비 선택 근거)·결과(양도차익·과세대상 양도차익·보유·거주기간·공제율·장기보유특별공제액·양도소득금액, 선택 시 기본공제·과세표준·산출세액·지방소득세·적용 세율)·산식·근거."""
    양도일_dt = date.fromisoformat(transfer_date)
    양도일_int = 양도일_dt.year * 10_000 + 양도일_dt.month * 100 + 양도일_dt.day

    def _vocab_on(name: str, yyyymmdd: int) -> dict:
        return vocab.rule_on(name, yyyymmdd)

    if asset_type == "분양권" and (
        burdened_gift is not None or acquisition_standard_price is not None or transfer_standard_price is not None
    ):
        return {"error": "지원 안 함 — 분양권은 실지거래가액 입력만 지원"}

    # 부담부증여 처리 (소득세법 시행령 제159조) — 환산취득가액 처리보다 먼저 실행하여
    # acquisition_price가 0인 상태에서의 환산취득가액 오류 체크를 우회
    if burdened_gift is not None:
        if transfer_price > 0 or acquisition_price > 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["burdened_gift와 transfer_price·acquisition_price를 함께 입력할 수 없음 — 둘 중 하나만 사용"]}
        증여가액 = int(burdened_gift["증여가액"])
        채무액 = int(burdened_gift["채무액"])
        평가 = burdened_gift["평가"]
        비율 = 채무액 / 증여가액
        양도_가액 = _trunc_won(증여가액, 비율)  # = 채무액
        if 평가 == "기준시가":
            취득_기준시가 = int(burdened_gift["취득_기준시가"])
            취득_기준시가_비율 = _trunc_won(취득_기준시가, 비율)
            필요경비개산공제 = _trunc_won(취득_기준시가_비율, 0.003 if not registered else 0.03)  # 토지·건물 3%, 미등기 0.3% (영 제159조①·제163조⑥)
            취득_가액 = 취득_기준시가_비율 + 필요경비개산공제
            부담부판단 = (f"비율 = 채무액 {채무액:,}원 ÷ 증여가액 {증여가액:,}원 = {비율:.4f}; "
                          f"양도가액 = 증여가액 {증여가액:,}원 × 비율 = {양도_가액:,}원(= 채무액); "
                          f"취득가액 = 취득기준시가 {취득_기준시가:,}원 × 비율 = {취득_기준시가_비율:,}원 + 개산공제 {필요경비개산공제:,}원(취득기준시가×비율 × {'0.3%' if not registered else '3%'}) = {취득_가액:,}원 (영 제159조①·제163조⑥)")
        elif 평가 == "시가":
            취득_실지 = int(burdened_gift["취득가액_실지"])
            취득_가액 = _trunc_won(취득_실지, 비율)
            부담부판단 = (f"비율 = 채무액 {채무액:,}원 ÷ 증여가액 {증여가액:,}원 = {비율:.4f}; "
                          f"양도가액 = 증여가액 {증여가액:,}원 × 비율 = {양도_가액:,}원(= 채무액); "
                          f"취득가액 = 실지취득가액 {취득_실지:,}원 × 비율 = {취득_가액:,}원 (영 제159조①)")
        else:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"burdened_gift 평가='{평가}' 은(는) '시가'|'기준시가' 중 하나여야 함"]}
        # burden_gift 계산값을 이후 calc_cg 호출에 사용
        _bp = 양도_가액
        _ba = 취득_가액
        _bt = 0
        _bb = 0
        _bce = 0
        _be = 0
        _burdensome = True
    else:
        _bp = transfer_price
        _ba = acquisition_price
        _bt = acquisition_tax
        _bb = acquisition_brokerage
        _bce = capital_expenditure
        _be = transfer_expenses
        _burdensome = False

    # 환산취득가액 처리 (acquisition_price=0, 기준시가 둘 다 있으면 환산)
    사용환산취득가액 = False
    개산공제 = 0  # 실지거래가액 경로에서도 calc_cg에 전달하기 위한 기본값
    if not _burdensome and _ba == 0:
        if acquisition_standard_price is not None and transfer_standard_price is not None:
            사용환산취득가액 = True
            환산취득가액 = int(_bp * acquisition_standard_price / transfer_standard_price)  # 원 미만 버림 (시행령 제176조의2②2호)
            개산공제 = _trunc_won(acquisition_standard_price, 0.003 if not registered else 0.03)   # 미등기 0.3%, 등기 3% (시행령 제163조⑥)
            필요경비_환산 = 환산취득가액 + 개산공제
            실제필요경비 = _bce + _be
            if 필요경비_환산 >= 실제필요경비:
                최종취득가격 = 0  # 환산취득가액 사용
                최종필요경비 = 필요경비_환산
                취사용근거 = f"환산취득가액 {환산취득가액:,}원 + 개산공제 {개산공제:,}원 = {필요경비_환산:,}원 (환산취득가액+개산공제가 실제 필요경비 {실제필요경비:,}원 이상 → 제97조②2호 단서로 환산 side 사용)"
            else:
                최종취득가격 = 0
                최종필요경비 = 실제필요경비
                취사용근거 = f"환산취득가액 {환산취득가액:,}원 + 개산공제 {개산공제:,}원 = {필요경비_환산:,}원 < 실제 필요경비(자본적지출 {_bce:,} + 양도비 {_be:,} = {실제필요경비:,}원) → 제97조②2호 단서로 실제 필요경비 사용"
        else:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"acquisition_price=0: 환산취득가액 계산 필요 — acquisition_standard_price와 transfer_standard_price 둘 다 입력 필요 (소득세법 시행령 제176조의2②2호)"]}

    # 토지·건물에 one_house/exempt_met=False는 무시 (주택 요건 무관)
    is_주택 = asset_type == "주택"
    if not is_주택 and one_house is False:
        one_house = None
    if not is_주택 and exempt_met is False:
        exempt_met = None

    # residence_start/end로 residence_years 계산 (residence_years가 이미 있으면 검증만)
    if residence_start is not None:
        start_dt = date.fromisoformat(residence_start)
        end_dt = date.fromisoformat(residence_end) if residence_end else 양도일_dt
        calc_residence_years = CG.full_years(start_dt, end_dt)
        if residence_years is not None and residence_years != calc_residence_years:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"residence_years({residence_years})와 residence_start/end로 계산한 거주기간({calc_residence_years}년)이 다름"]}
        effective_residence_years = calc_residence_years
    else:
        effective_residence_years = residence_years

    if _burdensome:
        r = CG.calc_cg({
            "asset_type": asset_type,
            "acquisition_date": acquisition_date,
            "transfer_date": transfer_date,
            "transfer_price": _bp,
            "acquisition_price": _ba,
            "acquisition_tax": _bt,
            "acquisition_brokerage": _bb,
            "holding_tax_paid": holding_tax_paid,
            "capital_expenditure": _bce,
            "transfer_expenses": _be,
            "registered": registered,
            "one_house": one_house,
            "exempt_met": exempt_met,
            "residence_years": effective_residence_years,
            "heavy_multi_home": heavy_multi_home,
            "houses_count": houses_count, "adjusted_area": adjusted_area,
            "exclusion_reason": exclusion_reason, "exclusion_basis": exclusion_basis,
            "apply_basic_deduction": apply_basic_deduction,
            "presale_flat_rate_excluded": presale_flat_rate_excluded,
            "환산취득가액_사용": False,
            "개산공제": 0,
        }, _vocab_on)
    else:
        r = CG.calc_cg({
            "asset_type": asset_type,
            "acquisition_date": acquisition_date,
            "transfer_date": transfer_date,
            "transfer_price": _bp,
            "acquisition_price": _ba if _ba != 0 else 환산취득가액,
            "acquisition_tax": _bt,
            "acquisition_brokerage": _bb,
            "holding_tax_paid": holding_tax_paid,
            "capital_expenditure": _bce if _ba != 0 else 0,
            "transfer_expenses": _be if _ba != 0 else 0,
            "registered": registered,
            "one_house": one_house,
            "exempt_met": exempt_met,
            "residence_years": effective_residence_years,
            "heavy_multi_home": heavy_multi_home,
            "houses_count": houses_count, "adjusted_area": adjusted_area,
            "exclusion_reason": exclusion_reason, "exclusion_basis": exclusion_basis,
            "apply_basic_deduction": apply_basic_deduction,
            "presale_flat_rate_excluded": presale_flat_rate_excluded,
            "환산취득가액_사용": 사용환산취득가액,
            "개산공제": 개산공제,
        }, _vocab_on)

    if "error" in r:
        return r

    # 부담부증여 판단 추가
    if burdened_gift is not None:
        r["판단"] = r.get("판단", []) + [{"항목": "부담부증여(양도가액·취득가액)", "결론": 부담부판단, "근거": "소득세법 시행령 제159조"}]

    # 환산취득가액 사용 시 필요경비 재계산 및 결과 덮어쓰기
    if 사용환산취득가액:
        필요경비_환산 = 환산취득가액 + 개산공제
        실제필요경비 = capital_expenditure + transfer_expenses
        if 필요경비_환산 >= 실제필요경비:
            최종필요경비 = 필요경비_환산
            최종사용 = "환산취득가액 + 개산공제"
        else:
            최종필요경비 = 실제필요경비
            최종사용 = "실제 필요경비(자본적지출 + 양도비)"
        새양도차익 = max(transfer_price - 최종필요경비, 0)
        # 덮어쓰기 전 원본 값 저장 (고가주택 안분비율 계산용)
        old_양도차익 = r["결과"]["양도차익"]
        old_과세대상 = r["결과"].get("과세대상_양도차익", old_양도차익)
        안분비율 = old_과세대상 / old_양도차익 if old_양도차익 > 0 else 1.0
        r["결과"]["양도차익"] = 새양도차익
        공제율 = r["결과"].get("공제율", 0)
        새장기공제 = _trunc_won(새양도차익, round(공제율, 6), 안분비율)
        r["결과"]["장기보유특별공제액"] = 새장기공제
        r["결과"]["과세대상_양도차익"] = _trunc_won(새양도차익, 안분비율)
        r["결과"]["양도소득금액"] = max(r["결과"]["과세대상_양도차익"] - 새장기공제, 0)
        r["판단"] = r.get("판단", []) + [{"항목": "필요경비(환산취득가액)", "결론": f"필요경비 {최종필요경비:,}원 = {최종사용} (소득세법 제97조②2호 단서)", "근거": "소득세법 제97조②2호 단서, 시행령 제176조의2②2호·제163조⑥"}]
        if acquisition_tax > 0 or acquisition_brokerage > 0:
            r["판단"] = r.get("판단", []) + [{"항목": "취득가액 구성(환산취득가액)", "결론": "환산취득가액 사용 시 취득세·중개수수료는 합산하지 않음(개산공제로 대체, 소득세법 시행령 제163조)", "근거": "소득세법 시행령 제163조"}]
        r["산식"] = r.get("산식", []) + [f"환산취득가액 {환산취득가액:,}원(취득당시 기준시가 {acquisition_standard_price:,}원 ÷ 양도당시 기준시가 {transfer_standard_price:,}원 × 양도가액 {transfer_price:,}원, 원 미만 버림) + 개산공제 {개산공제:,}원(취득기준시가 × {'0.3%' if not registered else '3%'}) = {필요경비_환산:,}원"]

    # vocab 근거 추가 (양도일 기준 적용 블록 근거 — vocab.rule_on으로 날짜 단위 조회)
    장기보유_적용근거 = vocab.rule_on("양도소득_장기보유특별공제", 양도일_int)
    고가주택_적용근거 = vocab.rule_on("1세대1주택_고가주택", 양도일_int)
    기본공제_적용근거 = vocab.rule_on("양도소득_기본공제", 양도일_int)

    def _근거문자열(rule_dict):
        items = rule_dict.get("근거", [])
        return ", ".join(str(x) for x in items) if items else ""

    def _근거_추가(law, art, cl, gist, extra):
        """근거 목록에 한 줄 더한다. 같은 조·항이 이미 있으면 새 줄을 만들지 않고(연도 근거가 있으면 요지에 덧붙임),
        연도 근거가 비어 있으면 요지 끝에 '— '를 남기지 않는다."""
        lst = r.setdefault("근거", [])
        for b in lst:
            if list(b[:3]) == [law, art, cl]:
                if extra and extra not in str(b[3]):
                    b[3] = f"{b[3]} — {extra}"
                return
        lst.append([law, art, cl, f"{gist} — {extra}" if extra else gist])

    _근거_추가("소득세법", "제95조", "②", "장기보유특별공제 표1·표2", _근거문자열(장기보유_적용근거))
    if "고가주택 안분" in str(r.get("판단", [])):
        _근거_추가("소득세법", "제89조", "①", "1세대 1주택 비과세·고가주택", _근거문자열(고가주택_적용근거))
        r["판단"] = r.get("판단", []) + [{
            "항목": "고가주택 양도차익",
            "결론": f"이 주택의 양도차익은 과세대상 양도차익 {r['결과']['과세대상_양도차익']:,}원(안분 전 전체 양도차익 {r['결과']['양도차익']:,}원)",
            "근거": "소득세법 제95조③, 시행령 제160조①1호",
        }]
    if r["결과"].get("양도소득_기본공제", 0) > 0:
        _근거_추가("소득세법", "제103조", "①", "양도소득 기본공제 연 250만원", _근거문자열(기본공제_적용근거))

    # 토지는 주택 요건 무관 안내 (one_house=False, exempt_met=False가 무시된 경우)
    if not is_주택 and asset_type != "분양권":
        r["판단"] = r.get("판단", []) + [{"항목": "자산 종류", "결론": "토지는 주택 요건(1세대1주택·비과세 요건)과 무관", "근거": "소득세법 제89조①·제95조"}]

    if apply_basic_deduction:
        # 환산취득가액 경로는 양도소득금액을 덮어쓰므로 과세표준도 다시 맞춘다
        r["결과"]["양도소득_과세표준"] = max(0, r["결과"]["양도소득금액"] - r["결과"].get("양도소득_기본공제", 0))
        _중과 = r["결과"].get("다주택_중과") or {}
        세 = CG.capital_gains_tax_amount(r["결과"]["양도소득_과세표준"], asset_type, acquisition_date, transfer_date,
                                      registered, non_business_land, I.income_tax, designated_area=designated_area,
                                      heavy_surcharge=_중과["가산세율"] if _중과.get("적용") else 0.0,
                                      heavy_label=_중과.get("구분"), adjusted_area=adjusted_area,
                                      presale_flat_rate_excluded=presale_flat_rate_excluded)
        if "error" in 세:
            return 세
        식입력, 식단계 = 세.pop("_계산식")
        # 과세표준 입력 대신 양도소득금액 − 기본공제 단계로(제92조②)
        식입력 = [{"이름": "양도소득금액", "값": r["결과"]["양도소득금액"],
                  "설명": "양도차익 − 장기보유특별공제(비과세·고가주택 안분·환산취득가액 판단 반영 결과)"},
                 {"이름": "양도소득_기본공제", "값": r["결과"].get("양도소득_기본공제", 0), "설명": "연 250만원(제103조①, 미등기 제외)"}]
        식단계 = [{"이름": "과세표준", "식": "MAX(0,양도소득금액-양도소득_기본공제)", "값": r["결과"]["양도소득_과세표준"],
                  "설명": "양도소득 과세표준(제92조②)"}] + 식단계
        r["결과"]["산출세액"] = 세["산출세액"]
        r["결과"]["지방소득세"] = 세["지방소득세"]
        r["결과"]["적용_세율"] = 세["적용_세율"]
        서식_세율 = 세["_서식"]
        후보문 = ", ".join("{} {:,}".format(c["세율"], c["세액"]) for c in 세["세율_후보"])
        결론문 = "{} → 산출세액 {:,}원, 지방소득세 {:,}원".format(세["적용_세율"], 세["산출세액"], 세["지방소득세"])
        if len(세["세율_후보"]) > 1:
            결론문 += " (후보: " + 후보문 + ")"
        r["판단"] = r.get("판단", []) + [{"항목": "양도소득 세율", "결론": 결론문, "근거": 세["근거"]}]
        for 주의문 in 세.get("주의", []):
            r["판단"].append({"항목": "지정지역 비사업용 토지", "결론": 주의문, "근거": "소득세법 제104조④3호"})
        r["근거"] = r["근거"] + [["소득세법", "제104조", "⑦" if "⑦" in 세["근거"] else ("④" if "④" in 세["근거"] else "①"), 세["적용_세율"]]]
    elif non_business_land or designated_area:
        r["판단"] = r.get("판단", []) + [{"항목": "양도소득 세율", "결론": "non_business_land·designated_area는 apply_basic_deduction=True일 때 산출세액에 반영", "근거": "소득세법 제104조①8호·④3호"}]

    # ── 서식(별지 제84호 부표1·신고서) 칸 값: 계산·계산식_입력(결과 키는 그대로) ──
    if 사용환산취득가액:
        if 환산취득가액 + 개산공제 >= capital_expenditure + transfer_expenses:
            서식_취득가액, 서식_기타필요경비, 취득가액_종류 = 환산취득가액, 개산공제, "환산취득가액"
        else:
            서식_취득가액, 서식_기타필요경비 = 0, capital_expenditure + transfer_expenses
            취득가액_종류 = "환산취득가액(자본적지출액+양도비 선택, 제97조②2호 단서)"
        서식_양도가액 = transfer_price
    else:
        서식_양도가액 = _bp
        서식_취득가액 = _ba + _bt + _bb
        서식_기타필요경비 = _bce + _be
        취득가액_종류 = "부담부증여 안분" if _burdensome else "실지거래가액"
    결 = r["결과"]
    _고가판단 = next((j for j in r.get("판단", []) if j.get("항목") == "고가주택 안분"), None)
    고가주택_기준 = int(vocab.rule_on("1세대1주택_고가주택", 양도일_int).get("기준금액", 900_000_000)) if _고가판단 else 0
    _중과적용 = bool((결.get("다주택_중과") or {}).get("적용"))
    _표 = 결.get("장기보유특별공제_적용표")
    장기_코드 = "01" if _표 == "표2" else ("02" if _표 == "표1" else ("" if 결.get("비과세") else "03"))
    if asset_type == "토지":
        자산_코드 = "1"
    elif asset_type == "주택":
        자산_코드 = "2" if _고가판단 else "3"
    elif asset_type == "분양권":
        자산_코드 = "25"
    else:
        자산_코드 = "4"
    계산: dict[str, Any] = {
        "양도가액": 서식_양도가액, "취득가액": 서식_취득가액, "기타필요경비": 서식_기타필요경비,
        "취득가액_종류": 취득가액_종류, "고가주택_기준": 고가주택_기준,
        "비과세_양도차익": 결["양도차익"] - 결["과세대상_양도차익"],
        "자산종류_코드": 자산_코드, "장기보유특별공제_코드": 장기_코드,
        "양도일": transfer_date.replace("-", "."), "취득일": acquisition_date.replace("-", "."),
        "귀속연도": 양도일_dt.year,
    }
    if is_주택 and one_house:
        보유 = 결["보유기간_년"]
        계산["비과세_보유기간_이상"], 계산["비과세_보유기간_미만"] = 보유, 보유 + 1
        if 결.get("거주기간_년") is not None:
            계산["비과세_거주기간_이상"], 계산["비과세_거주기간_미만"] = 결["거주기간_년"], 결["거주기간_년"] + 1
    if _표 == "표2" and 결.get("거주기간_년") is not None:
        계산["장기공제_거주기간_이상"], 계산["장기공제_거주기간_미만"] = 결["거주기간_년"], 결["거주기간_년"] + 1
    if _중과적용:
        계산["장기보유특별공제_배제"] = "다주택 중과(제104조⑦) — 제95조② 괄호로 배제"
    계산식_입력 = [
        {"이름": "양도가액", "값": 서식_양도가액, "설명": "⑪ 양도가액(실지거래가액)"},
        {"이름": "취득가액", "값": 서식_취득가액, "설명": f"⑫ 취득가액({취득가액_종류})"},
        {"이름": "기타필요경비", "값": 서식_기타필요경비, "설명": "⑭ 기타 필요경비(자본적지출액+양도비, 환산취득가액이면 개산공제)"},
        {"이름": "비과세_전액", "값": bool(결.get("비과세")), "설명": "1세대 1주택 비과세(양도가액이 고가주택 기준 이하)"},
        {"이름": "고가주택_기준", "값": 고가주택_기준, "설명": "고가주택 기준금액(고가주택 안분 아니면 0, 시행령 제160조①)"},
        {"이름": "공제율", "값": 결["공제율"], "설명": "장기보유특별공제율(표1·표2, 배제면 0)"},
    ]
    if apply_basic_deduction:
        계산["세율구분_코드"] = 서식_세율["세율구분_코드"]
        계산["세율"], 계산["누진공제"], 계산["가산세율"] = 서식_세율["세율"], 서식_세율["누진공제"], 서식_세율["가산세율"]
        계산식_입력 += [
            {"이름": "기본공제", "값": 결["양도소득_기본공제"], "설명": "⑦ 양도소득기본공제(미등기 0)"},
            {"이름": "세율", "값": 서식_세율["세율"], "설명": "적용 세율(기본세율이면 제55조① 구간 세율)"},
            {"이름": "누진공제", "값": 서식_세율["누진공제"], "설명": "제55조① 기본세율 누진공제액(단일세율이면 0)"},
            {"이름": "가산세율", "값": 서식_세율["가산세율"], "설명": "기본세율에 더하는 세율(비사업용 토지·다주택 중과, 없으면 0)"},
        ]

    if apply_basic_deduction:
        # 서식 칸 입력 + 세액 계산식 단계(엑셀 살아 있는 수식) — 같은 이름은 앞의 것을 쓴다
        _이름 = {x["이름"] for x in 계산식_입력}
        계산식_입력 += [x for x in 식입력 if x["이름"] not in _이름]
        return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 산식=r.get("산식", []), 계산=계산, 계산식_입력=계산식_입력, 계산식=식단계,
                   키_설명=_자본이득_기간키_설명(계산))
    return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 산식=r.get("산식", []), 계산=계산, 계산식_입력=계산식_입력,
               키_설명=_자본이득_기간키_설명(계산))



# ── 상속세 ──────────────────────────────────────────────────────────
@mcp.tool(annotations=CALC)
@_guard
def inheritance_tax(
    year: YEAR,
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
) -> dict:
    """Inheritance tax: taxable value, deductions, tax base, calculated tax and tax payable (상속세).
    거주자 피상속인 상속세 과세가액·상속공제·과세표준·산출세액·납부할세액. 언제: 상속세 신고·계산 시.
입력: 본래 상속재산가액 → estate_value, 상속개시연도 → year, 간주상속재산 → deemed_estate, 추정상속재산 목록 → presumed_items,
비과세·불산입·공과금·장례비용·봉안비용·채무·사전증여·특별공제 등.
spouse.legal_share는 '3/5' 같은 분수 문자열 또는 0.6 같은 0 초과 1 이하 소수.
신고: 법정신고기한 안 신고 → filed=true(신고세액공제). 기한 뒤 신고 → filed=false, late_filed_on=기한후신고일 — 2020.1.1. 이후 기한후신고면 인적공제 합계와 일괄공제 5억원 중 큰 금액(제21조제1항, 법률 제16846호 부칙 제5조 — 상속개시일이 아니라 신고일 기준), 신고세액공제 없음. 무신고(late_filed_on 비움)면 일괄공제 5억원.
결과: 과세가액·상속공제합계·과세표준·산출세액·신고세액공제·납부할세액, 공제 내역, 근거. 상속세 과세가액·공제·세액 계산."""
    return IG.inheritance_tax(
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
    )


# ── 증여세 ──────────────────────────────────────────────────────────
@mcp.tool(annotations=CALC)
@_guard
def gift_tax(
    gift_date: Annotated[str, Field(description="증여일(YYYY-MM-DD, 2016-01-01~2026-12-31)")],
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
) -> dict:
    """Gift tax: taxable value, gift deduction, tax base, calculated tax and tax payable (증여세).
    거주자 수증자 증여세 과세가액·증여재산공제·과세표준·산출세액·납부할세액. 언제: 증여세 신고·계산 시.
입력: 증여일 → gift_date, 증여재산가액 → gift_value, 증여자 관계 → relation, 10년 내 동일 증여자 증여(합산, 직계존속은 그 배우자 포함) → prior_gifts_same_donor,
부담부증여 인수채무 → assumed_debt, 혼인·출산 공제 → marriage_birth, 합산분 기납부 증여세(그때 산출세액) → prior_gift_tax_paid, 합산분 과세표준 → prior_tax_base_same_donor.
사전 공제 입력(상증법 제47조제2항·제53조) — 같은 증여자 사전증여를 합산하면 증여재산공제는 합산 과세가액에서 한도까지 한 번 다시 계산한다:
  합산하는 같은 증여자분에서 받은 공제 → prior_deduction_same_donor(빼지 않음), 합산하지 않는 다른 증여자(같은 공제 구분, 예: 조부모)분에서 받은 공제 → prior_deduction_used(한도에서 뺌).
  합산하면서 prior_deduction_used만 주면 어느 쪽인지 몰라 '입력 확인 필요'. 나눠 준 증여가 한 번에 준 같은 합계보다 산출세액이 커지지 않는다.
납부세액공제(제58조): 합산한 사전증여에 대해 낸 증여세(prior_gift_tax_paid)를 공제하되, 한도(제2항) = 산출세액(제56조) × 가산한 증여재산의 과세표준
  ÷ 합친 금액의 과세표준. 가산분 과세표준은 prior_tax_base_same_donor, 생략하면 prior_gifts_same_donor − prior_deduction_same_donor. 합산할 사전증여 없이 넣으면 '입력 확인 필요'.
  제1항 단서(가산분 증여세가 부과제척기간 만료로 부과되지 않은 경우 공제 없음)는 판단하지 않음 — 그때는 prior_gift_tax_paid=0.
기타친족(제53조제4호): 2025.3.14. 이후 증여는 4촌 이내 혈족·3촌 이내 인척, 그 전 증여는 6촌 이내 혈족·4촌 이내 인척(법률 제20777호 부칙 제4조). 범위 밖이면 공제 0 — kin_type·kin_degree, 평소 말 관계는 촌수 자동.
세대생략 할증(제57조): 미성년자가 20억원 초과로 40%일 때 합산한 사전증여 중 2016.1.1. 전 증여분 → prior_gifts_before_2016·prior_surcharge_before_2016(상증령 부칙 제9조: 그 재산분은 산출세액 × 비율 × 30% − 종전 납부 할증세액).
결과: 과세가액·증여재산공제·과세표준·산출세액·할증세액·기납부세액공제(한도 적용 후)·신고세액공제·납부할세액, 계산의 납부세액공제_한도, 근거."""
    rel_in = relation
    relation = _GIFT_RELATION_ALIAS.get(relation.replace(" ", ""), relation)
    if relation not in ("배우자", "직계존속", "직계비속", "기타친족", "기타"):
        try:
            _new_kin = date.fromisoformat(gift_date) >= date(2025, 3, 14)
        except (TypeError, ValueError):
            _new_kin = None
        _kin = {True: "4촌 이내 혈족·3촌 이내 인척(2025.3.14. 이후 증여 — 법률 제20777호)",
                False: "6촌 이내 혈족·4촌 이내 인척(2025.3.14. 전 증여 — 법률 제20777호 부칙 제4조로 종전)",
                None: "2025.3.14. 이후 증여는 4촌 이내 혈족·3촌 이내 인척, 그 전 증여는 6촌 이내 혈족·4촌 이내 인척"}[_new_kin]
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"relation='{rel_in}'은(는) 알 수 없는 관계"],
                "허용값": {"배우자": "남편·아내", "직계존속": "부모·조부모(계부모 포함)", "직계비속": "자녀·손자녀", "기타친족": f"{_kin} — 형제자매·삼촌·조카·사촌·장인장모·시부모·사위·며느리 등", "기타": "친족 아닌 사람"},
                "근거": "상속세 및 증여세법 제53조"}
    촌수_자동 = None
    if relation == "기타친족" and kin_type is None and kin_degree is None:
        촌수_자동 = _GIFT_KIN_DEGREE.get(rel_in.replace(" ", ""))
        if 촌수_자동:
            kin_type, kin_degree = 촌수_자동
    r = IG.gift_tax(
        gift_date=gift_date, gift_value=gift_value, relation=relation,
        recipient_minor=recipient_minor, prior_gifts_same_donor=prior_gifts_same_donor,
        nontaxable=nontaxable, excluded=excluded, assumed_debt=assumed_debt,
        prior_deduction_used=prior_deduction_used, marriage_birth=marriage_birth,
        marriage_birth_used=marriage_birth_used, appraisal_fee=appraisal_fee,
        share_appraisal_fee=share_appraisal_fee, share_appraisal_count=share_appraisal_count,
        generation_skip=generation_skip, prior_gift_tax_paid=prior_gift_tax_paid,
        other_credits=other_credits, filed=filed, prior_deduction_same_donor=prior_deduction_same_donor,
        prior_tax_base_same_donor=prior_tax_base_same_donor, kin_type=kin_type, kin_degree=kin_degree,
        prior_gifts_before_2016=prior_gifts_before_2016, prior_surcharge_before_2016=prior_surcharge_before_2016,
    )
    if isinstance(r, dict) and relation != rel_in:
        r["입력 해석"] = f"relation '{rel_in}' → '{relation}'(상증법 제53조 증여재산공제 구분)" + (f", {촌수_자동[0]} {촌수_자동[1]}촌" if 촌수_자동 else "")
    return r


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


# ── 연금계좌 인출(연금수령한도·인출순서) ─────────────────────────────
@mcp.tool(annotations=CALC)
@_guard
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


# ── 수입배당금 익금불산입 ──────────────────────────────────────────
@mcp.tool(annotations=CALC)
@_guard
def dividend_received_deduction(
    year: YEAR,
    investees: Annotated[list, Field(description="[{name, listed?, ratio|shares|lots, dividend, book_value_jeoksu?, exclusion?}]")],
    interest_paid: WON = 0,
    interest_excluded: WON = 0,
    total_assets_jeoksu: Annotated[int, Field(description="자산총계 적수(원·일)")] = 0,
    fy_start: Annotated[str | None, Field(description="사업연도 개시일")] = None,
    fy_end: Annotated[str | None, Field(description="사업연도 종료일")] = None,
    company_type: Annotated[Literal["일반", "지주회사"], Field(description="피지배기업 구분")] = "일반",
    holding_legacy_election: Annotated[bool, Field(description="지주회사가 종전 제18조의3 비율 선택")] = False,
) -> dict:
    """Dividends received exclusion from gross income for domestic corporations (수입배당금 익금불산입).
    내국법인 수입배당금액 익금불산입(피출자법인별 익금불산입률·지급이자 차감·세무조정). 언제: 법인세 세무조정에서 수입배당금 익금을 부인할 때.
입력: 사업연도 → year, 피출자법인 목록 → investees, 지급이자 → interest_paid, 차감 이자 → interest_excluded, 자산총액 적수 → total_assets_jeoksu.
결과: 익금불산입액의 피출자법인별 내역·세무조정·근거. 수입배당금 익금불산입 계산."""
    r = C.dividend_received_deduction(
        year=year, investees=investees, interest_paid=interest_paid,
        interest_excluded=interest_excluded, total_assets_jeoksu=total_assets_jeoksu,
        fy_start=fy_start, fy_end=fy_end, company_type=company_type,
        holding_legacy_election=holding_legacy_election,
    )
    if "error" in r:
        return r
    result_data = r.pop("결과")
    calc_data = r.pop("계산")
    판단_data = r.pop("판단")
    근거_data = r.pop("근거")

    # ── 계산식 단계 (SPEC_export_workbook_f) ──────────────────────────────
    A = calc_data["차입금이자"]  # max(0, interest_paid - interest_excluded)
    total_assets = calc_data["자산총액_적수"]  # total_assets_jeoksu if A > 0 else None

    # 원본 입력값(지급이자, 제외이자)을 계산식_입력에 추가 → 차입금이자는 단계로 계산
    계산식_입력 = [
        {"이름": "지급이자", "값": interest_paid, "설명": f"지급이자(원금 상환액 포함) = {interest_paid:,}원"},
        {"이름": "제외이자", "값": interest_excluded, "설명": f"차감 제외 이자 = {interest_excluded:,}원 (법 제18조의2①2호)"},
        {"이름": "자산총액적수", "값": total_assets if total_assets else 0, "설명": f"자산총계 적수(원·일) = {total_assets:,}" if total_assets else "자산총계 적수 없음 (차입금이자 0)"},
    ]

    # 입력 investees에서 book_value_jeoksu 등 추가 정보 추출 (결과에는 없는 값)
    inv_input_map = {inv.get("name"): inv for inv in investees}

    계산식 = []
    # 차입금이자 단계 (A > 0이든 0이든 같은 식)
    계산식.append({
        "이름": "차입금이자",
        "식": "MAX(0,지급이자-제외이자)",
        "값": A,
        "설명": f"차감 대상 지급이자 = MAX(0, 지급이자 − 제외이자) = MAX(0, {interest_paid:,} − {interest_excluded:,}) = {A:,}원 (법 제18조의2①2호)",
    })
    대상액_합 = 0
    차감액_합 = 0

    for idx, inv_result in enumerate(result_data.get("피출자법인별", []), 1):
        name = inv_result.get("이름", f"피출자법인{idx}")
        대상액 = inv_result.get("익금불산입_대상액", 0)
        차감액 = inv_result.get("차감액", 0)
        대상배당금 = inv_result.get("대상_배당금", 0)
        익금불산입률 = inv_result.get("익금불산입률", 0)
        수입배당금액 = inv_result.get("수입배당금액", 0)
        제외배당금 = inv_result.get("제외_배당금", 0)

        # 입력에서 book_value_jeoksu 가져오기
        inv_input = inv_input_map.get(name, {})
        장부가액적수 = inv_input.get("book_value_jeoksu", 0)

        대상액_합 += 대상액
        차감액_합 += 차감액

        계산식_입력.extend([
            {"이름": f"수입배당금액{idx}", "값": 수입배당금액, "설명": f"{name} 수입배당금액 = {수입배당금액:,}원"},
            {"이름": f"제외배당금{idx}", "값": 제외배당금, "설명": f"{name} 3개월 이내 취득 주식 배당 제외분 = {제외배당금:,}원 (법 제18조의2②)" if 제외배당금 else f"{name} 3개월 이내 취득분 없음"},
            {"이름": f"익금불산입률{idx}", "값": 익금불산입률, "설명": f"{name} 적용 익금불산입률 = {익금불산입률} (출자비율·상장 여부·연도 기준, 법 제18조의2①)"},
            {"이름": f"장부가액적수{idx}", "값": 장부가액적수, "설명": f"{name} 익금불산입 대상 주식 장부가액 적수 = {장부가액적수:,}원·일 (법 제18조의2①2호·영 제17조의2③)"},
        ])

        # 대상배당금{idx}는 단계 (값이 0이어도 같은 식)
        계산식.append({
            "이름": f"대상배당금{idx}",
            "식": f"수입배당금액{idx}-제외배당금{idx}",
            "값": 대상배당금,
            "설명": f"{name} 익금불산입 대상 배당 = 수입배당금액 − 제외배당금 = {수입배당금액:,} − {제외배당금:,} = {대상배당금:,}원",
        })
        계산식.append({
            "이름": f"대상액{idx}",
            "식": f"ROUNDDOWN(대상배당금{idx}*익금불산입률{idx},0)",
            "값": 대상액,
            "설명": f"{name} 대상액 = 대상배당금 × 익금불산입률 = {대상배당금:,} × {익금불산입률} = {대상액:,}원",
        })
        # 차감액{idx}: 차입금이자 0이어도 같은 식 (MAX(1, 자산총액적수)로 0 나누기 방지)
        계산식.append({
            "이름": f"차감액{idx}",
            "식": f"ROUNDDOWN(차입금이자*장부가액적수{idx}*익금불산입률{idx}/MAX(1,자산총액적수),0)",
            "값": 차감액,
            "설명": f"{name} 차감액 = ROUNDDOWN(차입금이자 × 장부가액적수 × 익금불산입률 ÷ MAX(1, 자산총액적수), 0) = {A:,} × {장부가액적수:,} × {익금불산입률} ÷ {max(1, total_assets) if total_assets else 1:,} = {차감액:,}원",
        })

    # 익금불산입액 식 구성
    n = len(result_data.get('피출자법인별', []))
    if n > 1:
        대상액_parts = "+".join([f"대상액{i}" for i in range(1, n + 1)])
        차감액_parts = "+".join([f"차감액{i}" for i in range(1, n + 1)])
        익금불산입액_식 = f"MAX(0,{대상액_parts}-({차감액_parts}))"
    else:
        익금불산입액_식 = "MAX(0,대상액1-차감액1)"

    계산식.append({
        "이름": "익금불산입액",
        "식": 익금불산입액_식,
        "값": result_data["익금불산입액"],
        "설명": f"익금불산입액 = max(0, Σ대상액 − Σ차감액) = max(0, {대상액_합:,} − {차감액_합:,}) = {result_data['익금불산입액']:,}원 (법 제18조의2①)",
    })

    return {"결과": result_data, "계산": calc_data, "판단": 판단_data,
            "근거": 근거_data,
            "계산식_입력": 계산식_입력, "계산식": 계산식}


# ── 특별세액공제 ────────────────────────────────────────────────────
@mcp.tool(annotations=CALC)
@_guard
def special_tax_credit(
    year: YEAR,
    earner_type: Annotated[Literal["근로", "일용근로", "근로소득없음"], Field(description="근로소득 종류")],
    total_salary: Annotated[int, Field(description="총급여액(원). 문항에 총급여액이 없으면 0이 아니라 생략 — 0이면 의료비 문턱(total_salary×문턱비율)이 0이 되어 모든 의료비가 특정지출로 분류됨")],
    persons: Annotated[list, Field(description=(
        "[{name, relation, age, disabled?, income_ok?, severe_illness?, age_at_year_start?, birth_date?, school_grade?}] — "
        "name: 사람 표시 이름(문자열, 중복 불가). "
        "relation: 공제대상자와의 관계. 허용값: 본인·배우자·직계비속·입양자·형제자매·직계존속·위탁아동·수급자. "
        "문항 표현 그대로 '자녀'·'아들'·'딸'은 '직계비속', '부모'·'모친'·'부친'은 '직계존속'으로 적을 것. "
        "age: 과세기간 종료일(12/31) 현재 만 나이(정수). disabled: 장애인 여부(bool). "
        "age_at_year_start: 과세기간 개시일(1/1) 현재 만 나이 — 의료비 6세 이하 특정지출(2024~)에서 age=7이면 필요, "
        "birth_date(YYYY-MM-DD)로 대신 가능. school_grade: 초등학교 학년(예체능학원_초등저학년에서 age 9 이상일 때 필요). "
        "income_ok: 연 소득금액 100만원 이하(근로소득만 있으면 총급여 500만원 이하)면 true — 문항의 '소득 없음'은 true로 입력. "
        "severe_illness: 중증질환자·희귀난치성질환자·결핵환자 여부(bool) — 2018년부터 의료비 특정지출, 2016~2017은 일반(700만원 한도). "
        "예시: [{'name':'본인','relation':'본인','age':50,'income_ok':true}, {'name':'딸','relation':'직계비속','age':16,'income_ok':true}]"
    ))],
    expenses: Annotated[list, Field(description=(
        "[{kind, amount, person, reimbursed?}] — person은 persons의 name. "
        "1명당 연 한도는 같은 person의 지출을 합산해 적용: 안경 50만원, 교복 50만원, 체험학습 30만원(2017~), "
        "취학전·초중고 300만원(교복·체험학습 포함), 대학 900만원. 같은 사람의 지출은 같은 name으로 넣을 것. "
        "kind 예체능학원_초등저학년(2026~, 제59조의4제3항제1호마목): 종료일 현재 9세 미만 또는 2학년 이하 초등학생의 "
        "예능학원·체육시설 월 단위·주 1회 이상 교습과정 수강료, 300만원 한도에 합산"))],
    wage_computed_tax: Annotated[int | None, Field(description="근로소득 종합소득산출세액")] = None,
    monthly_rent_credit: WON = 0,
    donation_credit: WON = 0,
    special_income_deduction: WON = 0,
) -> dict:
    """Special tax credit for insurance, medical and education expenses vs standard tax credit (특별세액공제).
    근로소득자 특별세액공제(보험료·의료비·교육비)와 표준세액공제 비교. 언제: 연말정산·종합소득세 신고에서 특별세액공제와 표준세액공제 중 선택할 때.
입력: 귀속연도 → year, 근로소득 종류('근로'|'일용근로'|'근로소득없음' — 계산은 '근로'만, 나머지는 특별세액공제 대상 아님으로 입력 확인 필요) → earner_type, 총급여액 → total_salary, 공제대상자 → persons, 지출 목록 → expenses, 근로소득 산출세액 → wage_computed_tax(선택), 월세액 세액공제액(원, 세액공제 한도·합계에 포함) → monthly_rent_credit, 기부금 세액공제액(원, 항목별 합계에 포함) → donation_credit, 특별소득공제 합계(원, 0이 아니면 표준세액공제 선택 불가) → special_income_deduction.
결과: 보험료·의료비·교육비 공제액·특별세액공제 합계·표준세액공제 선택·적용 공제·근거. 특별세액공제 vs 표준세액공제 비교.
연도별: 의료비 특정(2호) 중증질환자 등 2018~, 과세기간 개시일 현재 6세 이하 2024~, 미숙아·선천성이상아 20% 2022~. 교육비 체험학습 2017~, 대입전형료 2023~."""
    return I.special_tax_credit(
        year=year, earner_type=earner_type, total_salary=total_salary,
        persons=persons, expenses=expenses, wage_computed_tax=wage_computed_tax,
        monthly_rent_credit=monthly_rent_credit, donation_credit=donation_credit,
        special_income_deduction=special_income_deduction,
    )


@mcp.tool(annotations=CALC)
@_guard
def credit_card_deduction(
    year: Annotated[YEAR, Field(strict=True)],
    gross_pay: Annotated[int, Field(ge=0, strict=True, description="해당 귀속연도 총급여액(원, 비과세 제외)")],
    items: Annotated[list[dict] | None, Field(description=(
        "항목별 원장. summary와 택일. 각 항목의 필수 키는 금액(원)과 수단(신용카드·직불카드·현금영수증·선불카드). "
        "선택 키는 사용자(본인·배우자·직계존속·직계비속·형제자매·기타), 사용자_소득초과(bool), 타인_기본공제(bool), "
        "구분(일반·전통시장·대중교통·도서공연·박물관미술관·신문·영화관·체육시설), 사용월(1~12), 설명, "
        "항목성격(일반·병원비·취학전학원·교복·중고차·신차·국외사용·세금공과금·보험료·학교교육비·상품권·리스·"
        "금융수수료·월세세액공제·기부금세액공제·면세점·사업비용·체육강습입회비). "
        "사용월 필수: 2020년 적격 지출 전부, 2022년 대중교통, 2023년 전통시장. 총급여 7천만원 이하이면 "
        "2018년 도서공연, 2019년 박물관미술관, 2023년 적격 문화 항목(영화관 포함), 2025년 체육시설도 필수."
    ))] = None,
    summary: Annotated[dict | None, Field(description=(
        "적격 사용액(원) 집계. items와 택일. 기본 키는 신용카드·직불현금·전통시장·대중교통·문화체육"
        "(2018년부터 총급여 7천만원 이하). 기간 키 금액은 기본 키에서 빼고 입력. "
        "2020년 기본 키는 1~2월과 8~12월, 기간 키는 신용카드_3월·신용카드_4_7월·직불현금_3월·직불현금_4_7월·"
        "문화체육_3월·문화체육_4_7월·전통시장_3_7월·대중교통_3_7월. "
        "2022년 대중교통은 상반기, 대중교통_하반기는 하반기. 2023년 전통시장·문화체육은 1~3월, "
        "전통시장_4_12월·문화체육_4_12월은 4~12월 적격분."
    ))] = None,
    prior_year_total: Annotated[Annotated[int, Field(ge=0, strict=True)] | None, Field(
        description="직전연도 적격 사용액 합계(원). 2021·2022·2024년 증가분 공제용. 생략하면 이 증가분은 계산하지 않음"
    )] = None,
    prior_year_market: Annotated[Annotated[int, Field(ge=0, strict=True)] | None, Field(
        description="2021년 전통시장사용분(원). 2022년 전통시장 증가분 공제용. 생략하면 이 증가분은 계산하지 않음"
    )] = None,
    eligible_children: Annotated[int, Field(ge=0, strict=True, description="2026년 자녀등 기본한도 가산 요건을 충족하는 인원")] = 0,
) -> dict:
    """Credit card deduction for employee income: credit/debit cards and cash receipts (신용카드 등 사용금액 소득공제).
    연말정산 신용카드 등 사용금액 소득공제. 언제: 근로자의 신용카드·체크카드·현금영수증 사용액으로 소득공제를 계산할 때.
    입력: 귀속연도(2016~2026), 총급여, 원장 또는 집계와 해당 연도의 소비증가분·자녀등 한도 자료.
    결과: 소득공제액, 최저사용금액, 구분별 사용액·산출공제액과 제외 항목.
    """
    negative = _neg_err(
        ("gross_pay", gross_pay, "총급여"), ("eligible_children", eligible_children, "자녀등 수"),
        ("prior_year_total", prior_year_total, "직전연도 사용액"),
        ("prior_year_market", prior_year_market, "직전연도 전통시장 사용액"),
    )
    if negative:
        return {**negative, "필요 입력": ["해당 금액 또는 수량을 0 이상의 정수로 입력하세요"]}
    calculated = I.credit_card_deduction(
        year, gross_pay, items, summary, prior_year_total, prior_year_market, eligible_children,
    )
    if "error" in calculated:
        return calculated
    result = calculated.pop("결과")
    return _ok(result, "조세특례제한법 제126조의2, 시행령 제121조의2", **calculated)


# ── 종합소득 인적공제(소득세법 제50조·제51조·제53조) ─────────────────────────────
@mcp.tool(annotations=CALC)
@_guard
def personal_deduction(
    year: YEAR,
    taxpayer: Annotated[dict, Field(description=(
        "{sex, birth_year, has_spouse, comprehensive_income, disabled?, household_head?} — "
        "sex: '남'|'여'. birth_year: 출생연도(정수). has_spouse: 배우자 유무(bool). "
        "comprehensive_income: 종합소득금액(원, 기본공제 한도 판단용). "
        "disabled: 장애인 여부(bool, 기본 무시). household_head: 세대주 여부(bool, 부녀자 공제 판단용)."
    ))],
    persons: Annotated[list, Field(description=(
        "[{name, relation, birth_year, income_items?, income?, wage_only_gross?, disabled?, cohabiting?}] — "
        "name: 사람 표시 이름(문자열, 중복 불가). "
        "relation: 공제대상자와의 관계. 허용값: 배우자·직계존속·직계비속·입양자·형제자매·수급자·위탁아동. "
        "문항 표현 그대로 '아들'·'딸'·'자녀'는 '직계비속', '부친'·'모친'·'부모'는 '직계존속'으로 적을 것. "
        "birth_year: 출생연도(정수, 나이 계산용). "
        "income_items: [{kind, amount}] — 부양가족 소득 종류·금액 목록. kind 허용값: 근로_총급여·사업소득금액·이자·배당·공적연금·사적연금·기타소득금액·양도소득금액·퇴직소득금액·전통주_제조소득_농어촌·비과세·공적연금_과세제외. "
        "income_items를 쓰면 income·wage_only_gross는 함께 입력할 수 없음. "
        "disabled: 장애인 여부(bool). cohabiting: 동거 여부(bool, 기본 True, 형제자매·수급자는 동거 필요). "
        "소득 없음 → income_items: []. 근로소득만 있음 → income_items: [{\"kind\": \"근로_총급여\", \"amount\": 총급여}]. "
        "예시: [{\"name\":\"부친\",\"relation\":\"직계존속\",\"birth_year\":1938,\"income_items\":[{\"kind\":\"공적연금_과세제외\",\"amount\":30000000}]}]"
    ))],
) -> dict:
    """Personal deduction for global income tax: basic and additional (인적공제).
    종합소득 인적공제(기본공제·추가공제). 언제: 종합소득세 신고에서 기본공제·추가공제 금액을 구할 때.
    입력: 귀속연도 → year, 납세자 정보 → taxpayer, 부양가족 목록 → persons.
    결과: 기본공제·추가공제·인적공제·사람별 내역·근거. 기본공제 1인당 150만원, 추가공제(경로우대 100만·장애인 200만·부녀자 50만·한부모 100만)."""
    r = I.personal_deduction(year=year, taxpayer=taxpayer, persons=persons)
    if "error" in r:
        return r
    return _ok(r["결과"], "소득세법 제50조·제51조·제53조", 사람별=r["결과"]["사람별"])


# ── 자녀세액공제(소득세법 제59조의2) ────────────────────────────────────────
class ChildEntry(BaseModel):
    model_config = {"extra": "forbid"}
    name: str | None = None
    relation: str = "자녀"
    age: int | None = None
    birth_date: str | None = None
    birth_year: int | None = None
    basic_deduction: bool
    born_or_adopted_this_year: bool = False
    order: int | str | None = None
    school_enrolled: bool | None = None


@mcp.tool(annotations=CALC)
@_guard
def child_tax_credit(
    year: YEAR,
    children: Annotated[list[ChildEntry], Field(description=(
        "[{name?, relation?, age?|birth_date?|birth_year?, basic_deduction, born_or_adopted_this_year?, order?, school_enrolled?}] — "
        "relation: 자녀(기본, 입양자·위탁아동 포함)·손자녀. age: 과세기간 종료일 현재 만 나이(= 귀속연도 − 출생연도), "
        "birth_date(YYYY-MM-DD)·birth_year로 대신 입력 가능. basic_deduction: 이 납세자의 기본공제대상자인지(필수). "
        "born_or_adopted_this_year: 해당 과세기간에 출생·입양 신고(기본 false). order: 출산·입양 자녀의 순서 1·2·3(셋째 이상) 또는 '첫째'·'둘째'·'셋째' "
        "(2017 귀속부터 출산·입양 자녀에 필수). school_enrolled: 2019 귀속 6세 자녀의 취학 여부(그때만 필수). "
        "예: [{\"age\":10,\"basic_deduction\":true},{\"age\":0,\"basic_deduction\":true,\"born_or_adopted_this_year\":true,\"order\":2}]"
    ))],
    settlement_date: Annotated[str | None, Field(description=(
        "신고·결정·연말정산일(YYYY-MM-DD). 2023년 이전 귀속분에 손자녀가 있을 때만 필요 — "
        "손자녀 포함은 2024.1.1 이후 신고·결정·연말정산분부터(2023.12.31 개정 부칙 제3조제1항)"))] = None,
) -> dict:
    """Child tax credit by tax year, incl. birth and adoption credit (자녀세액공제).
    자녀세액공제(소득세법 제59조의2) 귀속연도별 계산 — 기본공제대상 자녀 수별 금액·6세 이하 추가공제·출산·입양 공제. Child tax credit by tax year (2016~2026).
    언제: 종합소득세 신고·연말정산에서 자녀세액공제 금액을 구할 때(자녀 수·나이·출산·입양·손자녀).
    입력: 귀속연도(2016~2026) → year, 자녀 목록 → children(나이·기본공제대상 여부·출산·입양·순서), 손자녀가 있는 2023년 이전 귀속분만 신고·연말정산일 → settlement_date.
    결과: 자녀세액공제 합계와 제1항 인원별 금액·제2항 6세 이하 추가(2016~2017)·제3항 출산·입양, 자녀별 판단·산식·근거(개정 부칙 포함).
    연도별: 제1항 2016~2023 15만·30만·초과 1명당 30만 / 2024 15만·35만·30만 / 2025~ 25만·55만·40만. 연령 2019 7세 이상(7세 미만 취학아동 포함)·2020 7세·2023 8세·2026 9세(2017년생은 13세, 2026.4.21 부칙). 손자녀 2024~(2023 귀속은 2024 이후 연말정산·신고분). 제2항 6세 이하 추가 2016~2017만. 제3항 2016 1명당 30만, 2017~ 첫째 30만·둘째 50만·셋째 이상 70만.
    지원 안 함: 2016 전·2027 이후 귀속, 산출세액 초과분 처리(제61조)·다른 공제와 적용순서, 2022년 이전 귀속 손자녀를 2024년 이후 신고·결정하는 경우(입력 확인 필요로 멈춤). 아동수당 수급 여부는 조문 요건이 아니어서 묻지 않는다."""
    return I.child_tax_credit(year=year, children=[c.model_dump(exclude_none=True) for c in children],
                              settlement_date=settlement_date)


@mcp.tool(annotations=CALC)
@_guard
def rent_tax_credit(
    year: Annotated[int, Field(description="귀속연도(2024~2026)", ge=2024, le=2026)],
    gross_pay: Annotated[int, Field(description="근로소득 총급여액(비과세 제외, 원)", ge=0)],
    comprehensive_income: Annotated[int, Field(description="종합소득과세표준에 합산하는 종합소득금액(원)")],
    annual_rent: Annotated[int, Field(description="해당 귀속연도에 지급한 월세 중 주소 등 임대차 요건을 충족한 금액(원, 한도 적용 전). 연도에 걸친 계약은 계약상 월세 총액 ÷ 계약일수 × 해당 과세기간 임차일수로 안분", ge=0)],
    homeless_household: Annotated[bool, Field(description="과세기간 종료일에 시행령 제95조제1항의 세대 전체가 무주택이면 true")],
    eligible_claimant: Annotated[bool, Field(description="세대주, 세대주가 법 제95조의2제1항에서 열거한 공제를 받지 않은 세대원, 요건을 충족한 외국인 또는 제2항 별거 배우자로 신청할 수 있으면 true. 외국인은 시행령 제95조제4항 확인")],
    eligible_dwelling_type: Annotated[bool, Field(description="주택, 주거용 오피스텔 또는 고시원업 시설이면 true")],
    exclusive_area: Annotated[Decimal, Field(description="주거전용면적(㎡, 다가구는 가구당)", gt=0)],
    standard_value: Annotated[int, Field(description="주택 기준시가(원). 면적 요건을 별도로 충족하고 기준시가를 모르면 0", ge=0)],
    address_matches: Annotated[bool, Field(description="임대차계약증서와 주민등록표 등본의 주소가 일치하면 true. 외국인은 조문상 국내 체류지 또는 국내거소 적용")],
    eligible_contract_holder: Annotated[bool, Field(description="거주자 또는 소득세법 제50조제1항제2호·제3호의 해당 기본공제대상자가 계약했으면 true")],
    attached_land_within_limit: Annotated[bool, Field(description="부수토지가 없거나 시행령 제95조제2항제2호의 배율 이내이면 true(도시지역 5배, 그 외 10배)")],
    rural_area_exception: Annotated[bool, Field(description="수도권 밖의 비도시 읍·면 지역이면 true(국민주택규모 100㎡, 그 외 85㎡)")] = False,
    dependent_children: Annotated[int, Field(description="소득세법상 기본공제대상 자녀(입양자·위탁아동 포함)와 손자녀 수. 2026년 지급분은 3명 이상이면 100㎡ 기준 적용", ge=0)] = 0,
    head_claimed_rent: Annotated[int | None, Field(description="2026년 제2항으로 추가 공제를 신청하는 배우자만, 세대주가 공제받은 월세의 한도 적용 전 금액(원)을 입력. 세대주 공제액 자체가 아님", gt=0)] = None,
    spouse_conditions_met: Annotated[bool, Field(description="제2항 추가 공제 신청 시 세대주와 주소지가 다른 시·군·자치구이고, 배우자와 같은 주소인 양쪽 직계존비속(그 배우자 포함)과 형제자매가 연말 무주택이면 true")] = False,
) -> dict:
    """Employee monthly rent tax credit by tax year (근로자 월세액 세액공제).
    언제: 2024~2026년 귀속 연말정산·종합소득세 신고에서 월세액 세액공제 요건과 금액을 확인할 때.
    입력: 총급여·종합소득금액, 귀속연도의 요건을 충족한 월세 합계, 연말 세대 무주택 여부, 신청인과 주택·계약 요건.
    규칙: 연간 월세액 1,000만 원 한도에 15% 또는 17% 적용. 2026년 이후 지급분의 별거 배우자 추가 공제는 세대주 월세와 한도를 공유.
    결과: 적용 요건과 미충족 사유, 공제대상 월세액, 적용 공제율, 세액공제 계산액, 산식과 근거 조문.
    산출세액과 다른 공제를 반영한 결정세액이나 환급액은 별도 정산 대상이다.
    """
    from .engine import calc_rent_credit

    return calc_rent_credit.rent_tax_credit(
        year=year, gross_pay=gross_pay, comprehensive_income=comprehensive_income,
        annual_rent=annual_rent, homeless_household=homeless_household,
        eligible_claimant=eligible_claimant, eligible_dwelling_type=eligible_dwelling_type,
        exclusive_area=exclusive_area, standard_value=standard_value, address_matches=address_matches,
        eligible_contract_holder=eligible_contract_holder, attached_land_within_limit=attached_land_within_limit,
        rural_area_exception=rural_area_exception, dependent_children=dependent_children,
        head_claimed_rent=head_claimed_rent, spouse_conditions_met=spouse_conditions_met,
    )


# ── 연금소득금액(소득세법 제20조의3·제14조③9호·제47조의2·제64조의4·제40조) ────────
@mcp.tool(annotations=CALC)
@_guard
def pension_income(
    year: YEAR,
    public_pension: Annotated[int, Field(description="공적연금 과세분(2002년 이후 기여분 기준 금액, 원). public_pension_detail 사용 시 0이어야 함")] = 0,
    private_pension: Annotated[int, Field(description="연금계좌 연금수령분 중 퇴직소득 재원·의료목적 인출 외(원)")] = 0,
    retirement_source_pension: Annotated[int, Field(description="퇴직소득 재원 연금수령액(원, 항상 분리과세)")] = 0,
    medical_withdrawal: Annotated[int, Field(description="의료목적·부득이한 사유 인출액(원, 항상 분리과세)")] = 0,
    private_choice: Annotated[Literal["분리", "종합"], Field(description="사적연금 처리 선택(기본 '분리')")] = "분리",
    public_pension_detail: Annotated[dict | None, Field(description=(
        "{수령액, 환산소득_2002이후, 환산소득_전체, 과세제외기여금?} — "
        "공적연금 과세분 = max(0, int(수령액 × 환산소득_2002이후 ÷ 환산소득_전체) − 과세제외기여금) (소득세법 시행령 제40조제1항, 국민연금 기준). "
        "과세제외기여금: 연금보험료 소득공제를 받지 않은 기여분(소득세법 시행령 제40조 과세제외기여금), 기본 0. "
        "예: {\"수령액\":45000000, \"환산소득_2002이후\":380000000, \"환산소득_전체\":480000000, \"과세제외기여금\":5625000}"
    ))] = None,
) -> dict:
    """Pension income amount and global vs separate taxation (연금소득금액).
    연금소득금액 계산. 언제: 연금소득의 종합과세·분리과세 구분과 연금소득금액을 구할 때.
    입력: 귀속연도 → year, 공적연금 과세분 → public_pension, 사적연금 → private_pension,
          퇴직소득 재원 연금 → retirement_source_pension, 의료목적 인출 → medical_withdrawal,
          사적연금 선택 → private_choice, 공적연금 상세 → public_pension_detail(수령액·환산소득·과세제외기여금).
    결과: 총연금액·분리과세연금소득·연금소득공제·연금소득금액·안내·근거. 공적연금 과세분은 public_pension_detail로 계산하거나 직접 입력."""
    return I.pension_income(year=year, public_pension=public_pension, private_pension=private_pension,
                            retirement_source_pension=retirement_source_pension, medical_withdrawal=medical_withdrawal,
                            private_choice=private_choice, public_pension_detail=public_pension_detail)


@mcp.tool(annotations=CALC)
@_guard
def capital_gains_tax(base: Annotated[int, Field(description="양도소득 과세표준(원)", ge=0)],
                      asset_type: Annotated[Literal["토지", "건물", "주택", "분양권"], Field(description="양도자산 종류")],
                      acquisition_date: Annotated[str, Field(description="취득일 YYYY-MM-DD(세율 보유기간 계산용)")],
                      transfer_date: Annotated[str, Field(description="양도일 YYYY-MM-DD(2016-01-01 ~ 2026-12-31)")],
                      registered: Annotated[bool, Field(description="등기 여부(False = 미등기 70%)")] = True,
                      non_business_land: Annotated[bool, Field(description="토지만: 비사업용 토지(기본세율+10%p)")] = False,
                      designated_area: Annotated[bool, Field(description="비사업용 토지가 지정지역(제104조의2제2항)에 있으면 True — 2018.1.1. 이후 양도분 기본세율+20%p(제104조제4항제3호)")] = False,
                      heavy_multi_home: Annotated[bool | None, Field(description="주택만: 조정대상지역 다주택 중과(제104조제7항) 대상 여부(이전 입력). True만 주면 2018.4.1. 전 양도·한시 배제(2022.5.10.~2026.5.9. 양도·보유 2년 이상)만 계산하고, 중과 기간은 houses_count·adjusted_area를 요구")] = None,
                      houses_count: Annotated[int | None, Field(description="주택만: 양도일 현재 1세대 주택 수(조합원입주권·분양권 포함, 분양권은 2021.1.1. 이후 취득분부터). 영 제167조의3제1항·제167조의10제1항 괄호로 주택 수에서 빼는 주택은 사용자가 판단해 뺀 수", ge=1)] = None,
                      adjusted_area: Annotated[bool | None, Field(description="양도일 현재 조정대상지역 소재 여부(주택, 2018~2020년 양도 분양권)")] = None,
                      exclusion_reason: Annotated[str | None, Field(description="중과 배제 사유(사용자 주장) — capital_gains_income의 exclusion_reason과 같은 값. 한시 배제는 도구가 날짜로 판정")] = None,
                      exclusion_basis: Annotated[str | None, Field(description="exclusion_reason='기타'일 때 근거 조문·호와 요건 충족 사실")] = None,
                      presale_flat_rate_excluded: Annotated[bool, Field(description="2018~2020년 조정대상지역 분양권: 종전 제104조제1항제4호 단서의 50% 제외 요건 충족 여부")] = False) -> dict:
    """Capital gains tax and local income tax from capital gains tax base (양도소득세).
    양도소득 과세표준 → 산출세액·지방소득세(소득세법 제104조제1항·제4항·제7항). 언제: 양도소득 과세표준이 이미 주어졌거나 따로 계산했을 때 세율을 적용한다(가액부터 계산하면 capital_gains_income에 apply_basic_deduction=True).
    입력: 과세표준 → base, 자산 종류 → asset_type, 취득일·양도일 → acquisition_date·transfer_date, 등기 → registered, 비사업용 토지 → non_business_land, 지정지역 → designated_area, 다주택 중과(주택) → houses_count·adjusted_area·exclusion_reason(선택).
    세율: 2년 이상 기본세율(제55조) / 1년 이상 2년 미만 40%(주택 60%, 2021.6.1. 전 양도 주택은 기본세율) / 1년 미만 50%(주택 70%, 2021.6.1. 전 40%) / 미등기 70% / 비사업용 토지 기본세율+10%p(지정지역 2018~ +20%p) — 둘 이상이면 큰 세액.
    다주택 중과(제104조제7항, 조정대상지역): 2018.4.1.~2021.5.31. 양도 2주택 +10%p·3주택 이상 +20%p, 2021.6.1.~ +20%p·+30%p, 단기 보유는 제104조제1항제2호·제3호 세액과 비교해 큰 세액. 한시 배제(영 제167조의3제1항·제167조의10제1항 12호 2019.12.17.~2020.6.30. 보유 10년 이상, 12호의2 2022.5.10.~2026.5.9. 보유 2년 이상)는 날짜로 판정, 그 밖의 배제 사유와 2026.5.10. 이후 나·다목 경과 요건은 사용자 주장(exclusion_reason).
    주택 분양권: 2018~2020년 조정대상지역 50%(법정 예외 제외), 2021.6.1. 이후 1년 미만 70%·1년 이상 60%.
    지원하지 않음: 2018.4.1. 전 양도 지정지역 3주택 이상 가산(제104조제4항제1호·제2호), 주택 수 계산(사용자 판단), 분양권 지원 기간(2018~2020년, 2021.6.1.~2026.12.31.) 밖의 양도, 조합원입주권·주식.
    결과: 산출세액·지방소득세(10%)·적용 세율·세율 후보·근거."""
    if asset_type != "분양권" and not (2016 <= int(transfer_date[:4]) <= 2026):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"transfer_date={transfer_date} — 2016~2026 양도분만 지원"]}
    판단: list[dict] = []
    중과사실 = houses_count is not None or exclusion_reason is not None or (adjusted_area is not None and asset_type != "분양권")
    중과 = None
    if heavy_multi_home or 중과사실:
        if asset_type != "주택":
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"heavy_multi_home·houses_count·adjusted_area·exclusion_reason은 주택에만 입력(asset_type={asset_type})"],
                    "필요 입력": {"heavy_multi_home": "false 또는 비워 둠(주택이 아닌 자산)"}}
        if heavy_multi_home and not 중과사실 and designated_area and date.fromisoformat(transfer_date) < date(2018, 4, 1):
            return {"error": "지원하지 않음 — 지정지역 다주택 가산(제104조④1호·2호, 2018.4.1. 전 양도)",
                    "문제": ["heavy_multi_home=True·designated_area=True, 2018.4.1. 전 양도: 지정지역 1세대 3주택 이상 등 +10%p(제104조④1호·2호) — 지원하지 않음"],
                    "지원하지 않음": "지정지역 다주택 가산(제104조④1호·2호)"}
        중과 = CG.다주택_중과_판정(acquisition_date, transfer_date, houses_count=houses_count, adjusted_area=adjusted_area,
                            exclusion_reason=exclusion_reason, exclusion_basis=exclusion_basis,
                            heavy_multi_home=heavy_multi_home, flag_only_ok=True)
        if "error" in 중과:
            return 중과
        판단.extend(중과["판단"])
    적용 = bool(중과 and 중과["적용"])
    r = CG.capital_gains_tax_amount(base, asset_type, acquisition_date, transfer_date, registered, non_business_land,
                                    I.income_tax, designated_area=designated_area,
                                    heavy_surcharge=중과["가산세율"] if 적용 else 0.0, heavy_label=중과["구분"] if 적용 else None,
                                    adjusted_area=adjusted_area, presale_flat_rate_excluded=presale_flat_rate_excluded)
    if "error" in r:
        return r
    근거 = r.pop("근거")
    서식 = r.pop("_서식")
    계산 = {"세율구분_코드": 서식["세율구분_코드"], "세율": 서식["세율"], "누진공제": 서식["누진공제"], "가산세율": 서식["가산세율"],
            "귀속연도": int(transfer_date[:4])}
    계산식_입력 = [
        {"이름": "과세표준", "값": base, "설명": "양도소득 과세표준(입력)"},
        {"이름": "세율", "값": 서식["세율"], "설명": "적용 세율(기본세율이면 제55조① 구간 세율)"},
        {"이름": "누진공제", "값": 서식["누진공제"], "설명": "제55조① 기본세율 누진공제액(단일세율이면 0)"},
        {"이름": "가산세율", "값": 서식["가산세율"], "설명": "기본세율에 더하는 세율(비사업용 토지·다주택 중과, 없으면 0)"},
    ]
    식입력, 식단계 = r.pop("_계산식")
    _이름 = {x["이름"] for x in 계산식_입력}
    계산식_입력 += [x for x in 식입력 if x["이름"] not in _이름]
    if 적용:
        근거 = f"{근거}; {중과['근거']}"
        r["다주택_중과"] = {"적용": True, "가산세율": 중과["가산세율"], "구분": 중과["구분"]}
    elif 중과 is not None and 중과["사실입력"]:
        r["다주택_중과"] = {"적용": False, "가산세율": 0.0, "구분": 중과["구분"]}
    for 주의문 in r.pop("주의", []):
        판단.append({"항목": "지정지역 비사업용 토지", "결론": 주의문, "근거": "소득세법 제104조④3호"})
    if 판단:
        return _ok(r, 근거, 판단=판단, 계산=계산, 계산식_입력=계산식_입력, 계산식=식단계)
    return _ok(r, 근거, 계산=계산, 계산식_입력=계산식_입력, 계산식=식단계)


# ── 주택 임대 보증금 간주임대료(소득세법 제25조①, 시행령 제53조) ─────────────────
def _소형주택_제외기준(year: int) -> tuple[int, int] | None:
    """주택 수에서 빼는 소형주택 기준(면적㎡, 기준시가) — 제25조① 단서 괄호, 연도별."""
    if year <= 2016:
        return (85, 300_000_000)
    if year <= 2018:
        return (60, 300_000_000)
    if year <= 2026:
        return (40, 200_000_000)
    return None


commercial_rental_income = _guard(_commercial_rental_income)
주택간주임대료_이자율 = I.INCOME_DEEMED_RENT_RATE


def _주택간주임대료_계산식(rows: list, days: int, rate: float, 금융: int, estimated: bool,
                         적수합: int, 전: int, 산입액: int, 사유: str) -> tuple[list, list]:
    """간주임대료 계산식_입력·계산식 — 3억 차감은 적수가 큰 주택부터 차례로 MIN(보증금, 남은 공제)로(행 순서가 그 판단)."""
    입력 = [{"이름": "공제기준_3억", "값": 300_000_000, "설명": f"보증금 합계에서 빼는 3억원(제25조①, 시행령 제53조③) — 과세 판정: {사유}"}]
    단계 = []
    차감들, 적수들 = [], []
    for k, row in enumerate(rows, 1):
        입력.append({"이름": f"보증금{k}", "값": row["보증금"], "설명": f"{row['주택']} 보증금(적수 큰 순서 {k}번째)"})
        입력.append({"이름": f"일수{k}", "값": row["일수"], "설명": f"{row['주택']} 보증금 받은 일수"})
    for k, row in enumerate(rows, 1):
        남은 = "공제기준_3억" + "".join(f"-차감{j}" for j in range(1, k))
        단계.append({"이름": f"차감{k}", "식": f"MIN(보증금{k},MAX({남은},0))", "값": row["3억_차감"],
                   "설명": f"{row['주택']} — 3억 중 남은 공제액을 적수 큰 주택부터 차감"})
        단계.append({"이름": f"적수{k}", "식": f"(보증금{k}-차감{k})*일수{k}", "값": row["적수"], "설명": f"{row['주택']} (보증금 − 차감) × 일수"})
        차감들.append(f"차감{k}"); 적수들.append(f"적수{k}")
    입력 += [{"이름": "연일수", "값": days, "설명": "그 해 일수(윤년 366)"},
             {"이름": "정기예금이자율", "값": rate, "설명": "시행규칙 제23조 정기예금이자율"},
             {"이름": "금융수익", "값": 금융, "설명": "추계 — 빼지 않음(시행령 제53조④)" if estimated else "임대사업 금융수익(시행령 제53조③1호)"}]
    단계 += [{"이름": "적수_합계", "식": "+".join(적수들) or "0*연일수", "값": 적수합, "설명": "주택별 적수 합계"},
             {"이름": "금융수익_차감_전", "식": "ROUNDDOWN(적수_합계*0.6/연일수*정기예금이자율,0)", "값": 전, "설명": "적수 × 60% ÷ 연일수 × 정기예금이자율"},
             {"이름": "간주임대료", "식": "MAX(0,금융수익_차감_전-금융수익)", "값": 산입액, "설명": "금융수익 차감, 0 미만이면 0 — 총수입금액 산입액"}]
    return 입력, 단계


def _주택간주임대료(year: int, houses: list, financial_income: int = 0, estimated: bool = False,
                   rate: float | None = None) -> dict:
    """housing_deemed_rent_income 본체 — housing_rental_income도 같은 계산을 쓴다."""
    if not houses or not all(isinstance(h, dict) for h in houses):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["houses는 [{기준시가, 면적, 보증금, 일수?}] 목록"]}
    days_in_year = 366 if calendar.isleap(year) else 365
    r = rate if rate is not None else 주택간주임대료_이자율.get(year)
    if r is None:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"{year}년 정기예금이자율 연도표 없음 — rate 입력"]}
    소형 = _소형주택_제외기준(year)
    판단, 대상 = [], []
    for i, h in enumerate(houses):
        nm = h.get("이름") or f"주택{i + 1}"
        price, area, dep = int(h.get("기준시가", 0)), float(h.get("면적", 0) or 0), int(h.get("보증금", 0) or 0)
        days = int(h.get("일수", days_in_year) or days_in_year)
        if 소형 and area and area <= 소형[0] and price <= 소형[1]:
            판단.append({"항목": nm, "결론": f"소형주택 — 주택 수·보증금 합계에서 제외({소형[0]}㎡ 이하·기준시가 {소형[1]:,}원 이하)",
                       "근거": "소득세법 제25조① 단서 괄호"})
            continue
        대상.append({"이름": nm, "기준시가": price, "보증금": dep, "일수": days})
    주택수 = len(대상)
    보증금합계 = sum(h["보증금"] for h in 대상)
    과세, 사유 = False, ""
    if 주택수 >= 3 and 보증금합계 > 300_000_000:
        과세, 사유 = True, f"{주택수}주택, 보증금 합계 {보증금합계:,}원 > 3억 (제25조①1호)"
    elif year >= 2026:
        고가 = [h for h in 대상 if h["기준시가"] > 1_200_000_000]
        고가보증금 = sum(h["보증금"] for h in 고가)
        if len(고가) >= 2 and 고가보증금 > 1_200_000_000:
            과세, 사유 = True, f"기준시가 12억 초과 {len(고가)}주택, 보증금 합계 {고가보증금:,}원 > 12억 (제25조①2호, 시행령 제53조①, 2026 과세기간부터)"
            대상 = 고가
    if not 과세:
        why = f"주택 수 {주택수}(소형 제외), 보증금 합계 {보증금합계:,}원 — 3주택 이상·3억 초과" + (" 또는 기준시가 12억 초과 2주택·12억 초과" if year >= 2026 else "") + " 요건 미충족"
        return _ok({"과세": False, "총수입금액_산입액": 0, "주택_수": 주택수}, "소득세법 제25조①",
                   판단=판단 + [{"항목": "간주임대료 과세 여부", "결론": why, "근거": "소득세법 제25조①"}])
    남은공제 = 300_000_000
    적수합 = 0
    계산 = []
    for h in sorted(대상, key=lambda x: -x["보증금"] * x["일수"]):
        차감 = min(h["보증금"], 남은공제)
        남은공제 -= 차감
        적수 = (h["보증금"] - 차감) * h["일수"]
        적수합 += 적수
        계산.append({"주택": h["이름"], "보증금": h["보증금"], "3억_차감": 차감, "일수": h["일수"], "적수": 적수})
    전 = _floor_won(적수합, 0.6, r, div=days_in_year)
    금융 = 0 if estimated else financial_income
    산입액 = max(0, 전 - 금융)
    판단.append({"항목": "간주임대료 과세 여부", "결론": "과세 — " + 사유, "근거": "소득세법 제25조①"})
    판단.append({"항목": "금융수익 차감", "결론": "추계 — 빼지 않음(시행령 제53조④)" if estimated else f"{금융:,}원 차감(시행령 제53조③1호)",
               "근거": "소득세법 시행령 제53조③④"})
    계산식_입력, 계산식 = _주택간주임대료_계산식(계산, days_in_year, r, 금융, estimated, 적수합, 전, 산입액, 사유)
    return _ok({"과세": True, "총수입금액_산입액": 산입액, "주택_수": len(대상), "정기예금이자율": r},
               "소득세법 제25조①, 시행령 제53조③1호·④1호",
               계산={"주택별": 계산, "적수_합계": 적수합, "금융수익_차감_전": 전, "연_일수": days_in_year},
               판단=판단, 계산식_입력=계산식_입력, 계산식=계산식,
               산식=f"(보증금 − 3억, 적수 큰 주택부터)의 적수 {적수합:,} × 60% ÷ {days_in_year} × {r} = {전:,}원 − 금융수익 {금융:,}원 = {산입액:,}원")


@mcp.tool(annotations=CALC)
@_guard
def excess_withdrawal_interest(borrowings: Annotated[list[dict], Field(description="차입금 목록 [{차입금?: 이름, 이자율: 연 %(차입금이 둘 이상이면 필수), 지급이자: 원, 적수: 차입금 적수(원·일), 채권자불분명_이자?: 그중 채권자불분명 차입금 이자(원), 건설자금_이자?: 그중 건설자금 이자(원), 제외_적수?: 앞 순서로 부인된 이자의 차입금 적수(원·일, 비우면 이자 비율로 계산)}]")],
                               excess_jeoksu: Annotated[int | None, Field(description="초과인출금 적수(원·일)를 직접 계산했으면 넣는다. months와 둘 중 하나", ge=0)] = None,
                               months: Annotated[list[dict] | None, Field(description="기간별 잔액 [{기간?: 이름, 자산: 사업용 자산 합계(원), 부채: 부채 합계(원), 충당금준비금?: 부채에 포함된 필요경비 산입 충당금·준비금(원), 일수: 그 잔액이 유지된 일수}] — 초과인출금이 있는 달만 넣어도 된다")] = None) -> dict:
    """Sole proprietor: non-deductible interest on liabilities exceeding business assets (초과인출금 지급이자 필요경비불산입).
    초과인출금 지급이자 필요경비불산입 — 개인사업자의 부채 합계가 사업용 자산 합계를 넘는 금액(초과인출금)에 상당하는 지급이자를, 이자율이 높은 차입금부터 채워 계산한다(소득세법 제33조제1항제5호, 시행령 제61조제1항제2호·제78조의2, 시행규칙 제27조). 언제: 개인사업자 장부에서 부채가 사업용 자산보다 많은 기간이 있을 때, 지급이자 중 필요경비에 넣지 못하는 금액을 정할 때. 이자율이 다른 차입금이 섞여 있거나 채권자불분명 차입금 이자가 함께 있으면 손으로 계산하지 말고 이 도구를 쓴다.
    입력: 차입금별 이자율·지급이자·차입금 적수 → borrowings, 초과인출금 적수 → excess_jeoksu 또는 기간별 자산·부채·충당금·일수 → months.
    계산: 초과인출금 = 부채(필요경비에 산입한 충당금·준비금 제외) − 사업용 자산. 채권자불분명·건설자금 이자와 그 차입금 적수를 먼저 뺀다(시행령 제78조의2제1항). 초과인출금 적수(차입금 적수 한도, 시행규칙 제27조제2항)를 높은 이자율 차입금 적수부터 채우고(시행령 제78조의2제2항), 차입금별로 지급이자 × 배분된 적수 ÷ 차입금 적수를 더한다. 원 미만은 합계에서 한 번 절사.
    결과: 필요경비불산입액, 계산(초과인출금 적수, 이자율별 배분·금액, 기간별 초과인출금), 판단·근거·주의·산식. 2016~2026 과세기간 산식 같음.
    범위 밖: 사업용 자산·부채 해당 여부, 채권자불분명·건설자금 해당 여부(입력 그대로 씀), 업무무관 지급이자(시행령 제78조제3호), 공동사업 출자를 위한 차입금 이자, 법인(nonbusiness_interest_disallowance)."""
    r = EXW.excess_withdrawal_interest(borrowings, excess_jeoksu, months)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"], 산식=r["산식"])



@mcp.tool(annotations=CALC)
@_guard
def housing_deemed_rent_income(
    year: YEAR,
    houses: Annotated[list, Field(description=(
        "소유 주택 전부 [{이름?, 기준시가(원), 면적?(㎡, 주거 전용 — 소형주택 판정용, 모르면 생략하면 소형 아님으로 봄), 보증금(원, 임대 안 하면 0), 일수?(보증금 받은 일수, 기본 그 해 일수)}] — "
        "임대하지 않는 주택도 주택 수 판정에 넣는다(부부 합산 등 주택 수 계산은 시행령 제8조의2 — 합산한 목록을 넣을 것)"))],
    financial_income: Annotated[int, Field(description="임대사업 부분에서 생긴 수입이자·할인료·배당금(장부로 보증금 운용이 확인되는 것, 원). 추계면 무시", ge=0)] = 0,
    estimated: Annotated[bool, Field(description="추계신고·결정이면 True — 금융수익을 빼지 않음(시행령 제53조제4항)")] = False,
    rate: Annotated[float | None, Field(description="정기예금이자율(소수). 생략 시 연도표(소득세법 시행규칙 제23조제1항 2016~2026 시행본 — 개정된 해의 귀속분 전체에 적용)")] = None,
) -> dict:
    """Housing deemed rent on lease deposits as individual business income (주택 간주임대료).
    주택 임대 보증금 간주임대료 — 개인 사업소득 총수입금액 산입액(소득세법 제25조제1항, 시행령 제53조제3항·제4항).
    언제: 개인이 주택을 전세·보증금으로 임대할 때 종합소득세(사업소득) 간주임대료를 계산한다. 부가가치세 간주임대료는 vat_deemed_rent, 법인은 corporate_deemed_rent_income.
    입력: 귀속연도 → year, 소유 주택 전부(기준시가·면적·보증금·일수) → houses, 임대 금융수익 → financial_income, 추계 여부 → estimated, 정기예금이자율 → rate(생략 시 연도표).
    판정(연도별): 3주택 이상 + 보증금 합계 3억 초과(전 기간) / 2026~: 2주택(기준시가 12억 이하 주택은 주택 수 제외) + 보증금 합계 12억 초과.
      소형주택(면적·기준시가 기준 이하)은 주택 수에서 뺀다 — 2016 85㎡·3억, 2017~2018 60㎡·3억, 2019~2026 40㎡·2억.
    산식: (보증금 − 3억, 적수가 큰 주택부터 차감)의 적수 × 60% × 1/365(윤년 366) × 정기예금이자율 − 금융수익(추계면 빼지 않음). 0보다 작으면 0.
    결과: 과세 여부·주택 수(제외 사유)·총수입금액 산입액·주택별 적수·근거."""
    return _주택간주임대료(year, houses, financial_income, estimated, rate)


# ── 개인 주택임대소득: 1주택 비과세·소액 비과세(~2018)·분리과세 선택(2019~) ─────────────
# 연도표 — 근거 조문과 부칙(적용 시점):
#  · 1주택 비과세 고가주택 기준(제12조2호나목 괄호): 기준시가 9억 초과 제외 → 12억 초과 제외.
#    2022.12.31. 개정(법률 제19196호, 2023.1.1. 시행) 부칙 제11조 "이 법 시행 전에 발생한 주택임대소득의 비과세기준에 관하여는
#    제12조제2호나목의 개정규정에도 불구하고 종전의 규정에 따른다" → 2022 귀속까지 9억, 2023 귀속부터 12억.
#    판정 시점: 과세기간 종료일 또는 양도일(시행령 제8조의2⑤).
#  · 총수입금액 2천만원 이하 비과세(제12조2호나목 후단): 2014.12.23. 개정 때 "2016년 12월 31일 이전에 끝나는 과세기간까지",
#    2016.12.20. 개정으로 "2018년 12월 31일 이전에 끝나는 과세기간까지" → 2014~2018 귀속 비과세(이 도구는 2016~2018).
#  · 분리과세 선택(제14조③7호, 제64조의2): 법률 제12852호(2014.12.23.) 부칙 제1조 단서·제4조 "2019년 1월 1일 이후 발생하는
#    소득분부터 적용"(2016.12.20. 개정) → 2019 귀속부터. 세율 14%, 필요경비율 50%(등록임대 60%), 다른 종합소득금액 2천만원
#    이하면 200만원(등록임대 400만원) 추가 차감 — 2019~2026 시행본 같은 문구.
#  · 등록임대주택 범위(시행령 제122조의2①): 2019 시행본은 공공지원·장기일반·단기 모두. 2020.10.7. 개정으로 아파트 매입
#    장기일반·단기는 2020.7.10. 이전 등록 신청분만, 2020.7.11. 이후 단기→장기 변경 신고분 제외(같은 조②).
#    대통령령 제31083호(2020.10.7.) 부칙: 제1조 "공포한 날부터 시행", 제2조~제5조는 양도소득세 규정만 — 제122조의2에 관한 적용례·경과조치 없음
#    (2020.10.7. 시행본 부칙 전문 대조, 2026-11-15). 소득세 납세의무는 과세기간이 끝나는 때 성립(국세기본법 제21조제2항제1호)하므로
#    2020 귀속(2020.12.31. 현재 시행본)부터 개정 문언을 적용한다. 개정 문언 자체가 2020.7.10. 이전 신청분을 등록임대주택으로 남겨 둔다.
#  · 의무임대기간(제64조의2③2호): 4년 → 10년(2020.12.29. 개정) — 부칙 제13조② "2020년 8월 18일 이후 등록을 신청하는
#    민간임대주택부터 적용", 제36조 그 전 신청분은 종전(4년). ③ 단서(자동말소 등 추징 제외)는 부칙 제13조① 2020.8.18. 이후 말소분.
_주택임대_고가기준 = {**{y: 900_000_000 for y in range(2016, 2023)}, **{y: 1_200_000_000 for y in range(2023, 2027)}}


def _등록임대_판정(year: int, h: dict, nm: str) -> tuple[bool | None, str]:
    """등록임대주택(시행령 제122조의2①②) 해당 여부. (None, 사유)면 입력 확인 필요."""
    유형 = h.get("임대유형")
    if 유형 not in ("공공지원", "장기일반", "단기"):
        return None, f"{nm}: 등록임대=True면 임대유형(공공지원|장기일반|단기) 입력"
    신청일 = h.get("등록신청일")
    변경일 = h.get("단기에서_변경신고일")
    if 신청일 and _chk.to_date(f"{nm}.등록신청일", 신청일) > date(year, 12, 31):   # 0.59.1: 그 해 뒤에 등록 신청한 주택은 그 해 등록임대주택이 아님
        return None, f"{nm}: 등록신청일 {신청일}이 과세연도 {year}년 뒤 — 그 해에는 등록하지 않은 주택. 등록임대=false로 넣거나 날짜를 확인"
    if year == 2019:
        return True, f"{유형}민간임대주택 — 2019 시행본은 공공지원·장기일반·단기 모두 등록임대주택(시행령 제122조의2①1호)"
    제한대상 = 유형 == "단기" or (유형 == "장기일반" and h.get("아파트"))
    if 제한대상 and not 신청일:
        return None, f"{nm}: {'단기' if 유형 == '단기' else '아파트 장기일반(매입)'} 임대 — 등록신청일(YYYY-MM-DD) 입력(2020.7.10. 이전 신청분만 등록임대주택)"
    늦은신청 = bool(제한대상 and date.fromisoformat(신청일) > date(2020, 7, 10))
    늦은변경 = bool(변경일 and date.fromisoformat(변경일) >= date(2020, 7, 11))
    꼬리 = (" 2020 귀속: 대통령령 제31083호 부칙에 이 조 적용례·경과조치가 없어 과세기간 종료일(2020.12.31.) 시행본 적용"
            if year == 2020 else "")
    if 늦은신청:
        return False, f"{유형} 등록 신청 {신청일} — 2020.7.10. 이전 신청분만 등록임대주택(시행령 제122조의2①1호 나·다목)" + 꼬리
    if 늦은변경:
        return False, f"단기→장기 변경 신고 {변경일} — 2020.7.11. 이후 변경 신고분은 등록임대주택 제외(시행령 제122조의2②)" + 꼬리
    return True, f"{유형}민간임대주택 — 등록임대주택(시행령 제122조의2①1호)"


@mcp.tool(annotations=CALC)
@_guard
def housing_rental_income(
    year: YEAR,
    houses: Annotated[list, Field(description=(
        "본인과 배우자가 소유한 주택 전부(주택 수는 부부 합산, 시행령 제8조의2제3항제4호) — "
        "[{이름?, 소유자?('본인'|'배우자', 기본 본인), 소재?('국내'|'국외', 기본 국내), 기준시가(원, 국내 주택), 면적?(㎡, 주거 전용 — 보증금 있으면 필요), "
        "월세?(그 해 본인 귀속 월세·사용료 합계, 원), 보증금?(원), 일수?(보증금 받은 일수), "
        "등록임대?(bool), 임대유형?('공공지원'|'장기일반'|'단기'), 아파트?(bool), 등록신청일?(YYYY-MM-DD), 등록_월수?(그 해 등록임대로 임대한 월수 1~12, 기본 12), "
        "단기에서_변경신고일?(YYYY-MM-DD), 공동소유?(bool), 주택수_산입?(공동소유일 때 본인 주택 수에 넣는지 bool), 겸용?(bool)}]"))],
    other_income_amount: Annotated[int | None, Field(description="분리과세 주택임대소득을 뺀 그 해 종합소득금액(원) — 2019~ 분리과세 추가 차감(200만·400만) 요건 판정용", ge=0)] = None,
    other_taxable_base: Annotated[int | None, Field(description="종합과세 비교용: 주택임대소득을 뺀 종합소득 과세표준(원)", ge=0)] = None,
    comprehensive_rental_income: Annotated[int | None, Field(description="종합과세 비교용: 종합과세할 때의 주택임대 사업소득금액(장부 또는 추계, 원)", ge=0)] = None,
    financial_income: Annotated[int, Field(description="간주임대료에서 뺄 임대사업 금융수익(원, 시행령 제53조제3항)", ge=0)] = 0,
    estimated: Annotated[bool, Field(description="추계신고·결정이면 True — 간주임대료에서 금융수익을 빼지 않음")] = False,
    rate: Annotated[float | None, Field(description="간주임대료 정기예금이자율(소수). 생략 시 연도표")] = None,
) -> dict:
    """Individual housing rental income taxation: exemption and separate taxation (주택임대소득).
    개인 주택임대소득 과세 판정 — 1주택 비과세, 총수입금액 2천만원 이하 비과세(~2018)·분리과세 선택(2019~), 분리과세 세액과 종합과세 참고값(소득세법 제12조2호나목, 제14조제3항제7호, 제64조의2).
    언제: 개인이 주택을 월세·전세로 임대할 때 과세 여부와 분리과세(14%) 세액을 구하고, 분리과세와 종합과세 중 무엇을 고를지 비교한다. 간주임대료만 필요하면 housing_deemed_rent_income.
    입력: 귀속연도 → year(2016~2026), 부부 합산 소유 주택 전부(월세·보증금·기준시가·등록임대 여부) → houses, 다른 종합소득금액 → other_income_amount(2019~ 분리과세 계산 시 필요),
          종합과세 비교용 다른 과세표준 → other_taxable_base, 종합과세 시 주택임대 소득금액 → comprehensive_rental_income, 간주임대료 금융수익·추계·이자율 → financial_income·estimated·rate.
    판정(연도별): 주택 수 1개(부부 합산·국외 포함)이고 국내·기준시가 기준 이하면 전액 비과세 — 기준 2016~2022 9억, 2023~ 12억(2022.12.31. 개정 부칙 제11조).
      총수입금액(월세 + 간주임대료, 시행령 제8조의2제6항) 2천만원 이하: 2016~2018 비과세 / 2019~ 분리과세 선택 가능. 초과면 종합과세.
    분리과세 산식: (총수입금액 − 필요경비 50%, 등록임대 60% − 다른 종합소득금액 2천만원 이하면 200만원, 등록임대 400만원 — 섞이면 수입금액 비율 안분) × 14%.
      등록임대: 2019 공공지원·장기일반·단기 / 2020~ 아파트 매입 장기일반·단기는 2020.7.10. 이전 등록 신청분만(대통령령 제31083호, 2020.10.7. 시행). 의무임대기간 4년, 2020.8.18. 이후 등록 신청분 10년.
    지원하지 않음(입력 확인 필요로 멈춤): 겸용주택 주택 부분 판정(제8조의2제4항), 공동소유 주택의 주택 수 판정(제8조의2제3항제2호 — 주택수_산입을 직접 입력하면 계산),
      국외주택 보증금 간주임대료, 조특법 제96조 소형주택 임대 감면, 2016 전·2027 이후 연도.
    결과: 과세 여부·구분(비과세|분리과세 선택 가능|종합과세)·주택 수·총수입금액(월세·간주임대료)·분리과세 세액·종합과세 참고 세액·의무임대기간·근거."""
    if not houses or not all(isinstance(h, dict) for h in houses):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["houses는 [{기준시가, 월세?, 보증금?, ...}] 목록"]}
    문제: list[str] = []
    판단: list[dict] = []
    정리 = []
    for i, h in enumerate(houses):
        nm = h.get("이름") or f"주택{i + 1}"
        소유자 = h.get("소유자", "본인")
        소재 = h.get("소재", "국내")
        if 소유자 not in ("본인", "배우자"):
            문제.append(f"{nm}: 소유자는 '본인' 또는 '배우자'")
        if 소재 not in ("국내", "국외"):
            문제.append(f"{nm}: 소재는 '국내' 또는 '국외'")
        if h.get("겸용"):
            문제.append(f"{nm}: 겸용주택 — 주택 부분 판정(시행령 제8조의2④: 주택 면적 > 사업용 면적이면 전부 주택)을 지원하지 않음. "
                      "판정한 주택 부분만 넣고 겸용=False로 다시 호출")
        if h.get("공동소유") and h.get("주택수_산입") is False and int(h.get("보증금", 0) or 0):
            문제.append(f"{nm}: 주택 수에 넣지 않는 공동소유 주택의 보증금 간주임대료는 지원하지 않음")
        if h.get("공동소유") and not isinstance(h.get("주택수_산입"), bool):
            문제.append(f"{nm}: 공동소유 주택 — 주택 수 판정(시행령 제8조의2③2호: 최대 지분자, 2020~ 수입 600만원 이상·고가주택 30% 초과 지분자 등)을 "
                      "지원하지 않음. 본인 주택 수에 넣는지 주택수_산입(true/false)과 본인 귀속 월세를 넣을 것")
        보증금 = int(h.get("보증금", 0) or 0)
        if 소재 == "국외" and 보증금 and 소유자 == "본인":
            문제.append(f"{nm}: 국외주택 보증금 간주임대료는 지원하지 않음")
        if 소재 == "국내" and h.get("기준시가") is None:
            문제.append(f"{nm}: 국내 주택은 기준시가(원) 입력 — 1주택 비과세 고가주택·소형주택 판정에 필요")
        if 소재 == "국내" and 보증금 and 소유자 == "본인" and not h.get("면적"):
            문제.append(f"{nm}: 보증금이 있으면 면적(㎡) 입력 — 간주임대료 소형주택 제외 판정(제25조①)에 필요")
        월수 = int(h.get("등록_월수", 12) or 12)
        if not (1 <= 월수 <= 12):
            문제.append(f"{nm}: 등록_월수는 1~12")
        정리.append({"이름": nm, "소유자": 소유자, "소재": 소재, "기준시가": int(h.get("기준시가", 0) or 0),
                   "면적": float(h.get("면적", 0) or 0), "월세": int(h.get("월세", 0) or 0), "보증금": 보증금,
                   "일수": h.get("일수"), "산입": (h.get("주택수_산입") if h.get("공동소유") else True),
                   "등록임대": bool(h.get("등록임대")), "등록_월수": 월수, "원본": h})
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    본인 = [h for h in 정리 if h["소유자"] == "본인"]
    if not 본인:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["본인 소유 주택이 없음 — 소유자='본인'인 임대 주택을 넣을 것"]}

    # 1) 주택 수(부부 합산, 국외 포함 — 제12조2호나목·시행령 제8조의2③; 소형주택 제외는 간주임대료에만)
    산입주택 = [h for h in 정리 if h["산입"]]
    주택수 = len(산입주택)
    고가기준 = _주택임대_고가기준[year]
    판단.append({"항목": "주택 수", "결론": f"{주택수}채(본인·배우자 합산, 국외주택 포함" +
                (", 공동소유 중 주택수_산입=False 제외" if len(산입주택) < len(정리) else "") + ")",
                "근거": "소득세법 제12조2호나목, 시행령 제8조의2③"})
    if 주택수 == 1 and 산입주택[0]["소유자"] == "본인":
        h = 산입주택[0]
        if h["소재"] == "국내" and h["기준시가"] <= 고가기준:
            판단.append({"항목": "1주택 비과세", "결론": f"1주택·국내·기준시가 {h['기준시가']:,}원 ≤ {고가기준:,}원 — 주택임대소득 전액 비과세",
                         "근거": "소득세법 제12조2호나목, 시행령 제8조의2⑤" + (" (2022.12.31. 개정 부칙 제11조: 2023 귀속부터 12억)" if year >= 2023 else "")})
            return _ok({"과세": False, "구분": "비과세(1주택)", "주택_수": 1, "총수입금액": 0, "비과세_수입금액": h["월세"]},
                       "소득세법 제12조2호나목", 판단=판단)
        사유 = "국외주택" if h["소재"] == "국외" else f"기준시가 {h['기준시가']:,}원 > {고가기준:,}원(고가주택)"
        판단.append({"항목": "1주택 비과세", "결론": f"1주택이지만 {사유} — 비과세 제외", "근거": "소득세법 제12조2호나목 괄호"})

    # 2) 총수입금액 = 월세 + 간주임대료(배우자 주택은 주택 수에만 — 보증금 0으로 넘김)
    간주입력 = [{"이름": h["이름"], "기준시가": h["기준시가"], "면적": h["면적"],
                "보증금": h["보증금"] if (h["소유자"] == "본인" and h["소재"] == "국내") else 0,
                **({"일수": int(h["일수"])} if h["일수"] else {})} for h in 산입주택]
    간주 = _주택간주임대료(year, 간주입력, financial_income, estimated, rate)
    if "error" in 간주:
        return 간주
    간주액 = 간주["결과"]["총수입금액_산입액"]
    간주별: dict[str, int] = {}
    if 간주액:
        적수합 = 간주["계산"]["적수_합계"]
        for row in 간주["계산"]["주택별"]:
            간주별[row["주택"]] = int(간주액 * row["적수"] / 적수합) if 적수합 else 0
        # 원 단위 절사 차이는 적수가 가장 큰 주택에 붙인다
        if 간주별:
            k = max(간주별, key=lambda n: next(r["적수"] for r in 간주["계산"]["주택별"] if r["주택"] == n))
            간주별[k] += 간주액 - sum(간주별.values())
    판단 += [{**d, "항목": "간주임대료 — " + d["항목"]} for d in 간주.get("판단", [])]
    주택별 = []
    for h in 본인:
        수입 = h["월세"] + 간주별.get(h["이름"], 0)
        주택별.append({"주택": h["이름"], "월세": h["월세"], "간주임대료": 간주별.get(h["이름"], 0), "수입금액": 수입, "_h": h})
    월세합 = sum(r["월세"] for r in 주택별)
    총수입 = 월세합 + 간주액
    결과: dict[str, Any] = {"주택_수": 주택수, "총수입금액": 총수입, "월세_합계": 월세합, "간주임대료": 간주액}
    계산 = {"주택별": [{k: v for k, v in r.items() if k != "_h"} for r in 주택별]}

    # ── 계산식 단계: 월세(주택별) + 간주임대료(적수 단계) → 총수입금액 → (분리과세) ──
    식입력: list[dict] = []
    식단계: list[dict] = []
    월세이름 = {}
    for k, r in enumerate(주택별, 1):
        식입력.append({"이름": f"월세{k}", "값": r["월세"], "설명": f"{r['주택']} 그 해 본인 귀속 월세·사용료"})
        월세이름[r["주택"]] = f"월세{k}"
    식단계.append({"이름": "월세_합계", "식": "+".join(월세이름.values()), "값": 월세합, "설명": "주택별 월세 합계"})
    if 간주.get("계산식"):
        식입력 += 간주["계산식_입력"]
        식단계 += 간주["계산식"]
    else:
        식입력.append({"이름": "간주임대료", "값": 간주액, "설명": "간주임대료 과세 요건 미충족(제25조①) — 0"})
    식단계.append({"이름": "총수입금액", "식": "월세_합계+간주임대료", "값": 총수입, "설명": "월세 + 간주임대료(시행령 제8조의2⑥)"})

    def 종합참고식() -> None:
        if "종합과세_주택임대분_세액_참고" not in 결과:
            return
        식입력.extend([{"이름": "다른과세표준", "값": other_taxable_base, "설명": "주택임대소득을 뺀 종합소득 과세표준(입력)"},
                     {"이름": "종합_주택임대소득금액", "값": comprehensive_rental_income, "설명": "종합과세 때 주택임대 사업소득금액(입력)"}])
        식단계.extend([
            {"이름": "종합_합산과세표준", "식": "다른과세표준+종합_주택임대소득금액", "값": other_taxable_base + comprehensive_rental_income, "설명": "합산 과세표준"},
            {"이름": "종합_합산세액", "식": I.income_tax_expr("종합_합산과세표준", year),
             "값": I.income_tax(other_taxable_base + comprehensive_rental_income, year), "설명": "기본세율(제55조①)"},
            {"이름": "종합_기존세액", "식": I.income_tax_expr("다른과세표준", year), "값": I.income_tax(other_taxable_base, year), "설명": "기본세율(제55조①)"},
            {"이름": "종합과세_주택임대분_세액_참고", "식": "종합_합산세액-종합_기존세액", "값": 결과["종합과세_주택임대분_세액_참고"],
             "설명": "종합과세 증가 세액(참고 — 소득공제·세액공제 차이 제외)"}])

    def 종합참고(결과: dict) -> None:
        if other_taxable_base is not None and comprehensive_rental_income is not None:
            종합 = I.income_tax(other_taxable_base + comprehensive_rental_income, year) - I.income_tax(other_taxable_base, year)
            결과["종합과세_주택임대분_세액_참고"] = 종합
            계산["종합과세_참고"] = (f"기본세율(과세표준 {other_taxable_base:,} + 주택임대 소득금액 {comprehensive_rental_income:,}) − "
                                 f"기본세율({other_taxable_base:,}) = {종합:,}원 — 소득공제·세액공제 차이는 반영하지 않은 참고값")

    # 3) 2천만원 기준 판정
    if 총수입 > 20_000_000:
        판단.append({"항목": "과세 방법", "결론": f"총수입금액 {총수입:,}원 > 2천만원 — 종합과세", "근거": "소득세법 제12조2호나목·제14조③7호"})
        결과.update({"과세": True, "구분": "종합과세"})
        종합참고(결과)
        종합참고식()
        return _ok(결과, "소득세법 제12조2호나목, 제14조③7호, 제25조①", 계산=계산, 판단=판단, 계산식_입력=식입력, 계산식=식단계)
    if year <= 2018:
        판단.append({"항목": "소액 비과세", "결론": f"총수입금액 {총수입:,}원 ≤ 2천만원 — 2018 귀속까지 비과세",
                     "근거": "소득세법 제12조2호나목 후단(2016.12.20. 개정: 2018.12.31. 이전에 끝나는 과세기간까지), 시행령 제8조의2⑥"})
        결과.update({"과세": False, "구분": "비과세(총수입금액 2천만원 이하)", "비과세_수입금액": 총수입})
        return _ok(결과, "소득세법 제12조2호나목", 계산=계산, 판단=판단, 계산식_입력=식입력, 계산식=식단계)

    # 4) 2019~ 분리과세 선택 가능(제14조③7호, 제64조의2; 법률 제12852호 부칙 제4조: 2019.1.1. 이후 발생 소득분부터)
    if other_income_amount is None:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"총수입금액 {총수입:,}원 ≤ 2천만원 — 분리과세 세액 계산에 other_income_amount(분리과세 주택임대소득을 뺀 종합소득금액) 필요"],
                "필요 입력": {"other_income_amount": "원"}}
    등록수입 = 0
    의무 = []
    for r in 주택별:
        h = r["_h"]
        if not h["등록임대"]:
            continue
        ok, why = _등록임대_판정(year, h["원본"], h["이름"])
        if ok is None:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [why]}
        판단.append({"항목": f"등록임대 — {h['이름']}", "결론": why + ("" if ok else " → 필요경비율 50%"),
                     "근거": "소득세법 시행령 제122조의2①②"})
        if not ok:
            continue
        r["등록기간_수입금액"] = r["수입금액"] * h["등록_월수"] // 12
        등록수입 += r["등록기간_수입금액"]
        신청일 = h["원본"].get("등록신청일")
        if 신청일:
            기간 = 10 if date.fromisoformat(신청일) >= date(2020, 8, 18) else 4
            의무.append({"주택": h["이름"], "등록신청일": 신청일, "의무임대기간_년": 기간})
        else:
            의무.append({"주택": h["이름"], "등록신청일": None, "의무임대기간_년": "2020.8.18. 전 신청 4년 / 이후 신청 10년 — 등록신청일 입력 시 확정"})
    일반수입 = 총수입 - 등록수입
    경비 = _floor_won(등록수입, 0.6) + _floor_won(일반수입, 0.5)
    공제 = 0
    if other_income_amount <= 20_000_000 and 총수입:
        공제 = int(4_000_000 * 등록수입 / 총수입) + int(2_000_000 * 일반수입 / 총수입)
    소득금액 = max(0, 총수입 - 경비 - 공제)
    세액 = _floor_won(소득금액, 0.14)
    등록이름 = []
    for k, r in enumerate(주택별, 1):
        if "등록기간_수입금액" not in r:
            continue
        식입력 += [{"이름": f"간주배분{k}", "값": 간주별.get(r["주택"], 0),
                   "설명": f"{r['주택']} 간주임대료 배분액(적수 비율 안분, 원 미만 끝수는 적수 큰 주택)"},
                  {"이름": f"등록월수{k}", "값": r["_h"]["등록_월수"], "설명": f"{r['주택']} 그 해 등록임대로 임대한 월수"}]
        식단계.append({"이름": f"등록수입{k}", "식": f"ROUNDDOWN((월세{k}+간주배분{k})*등록월수{k}/12,0)", "값": r["등록기간_수입금액"],
                     "설명": f"{r['주택']} 등록임대 기간 수입금액(시행령 제122조의2 안분)"})
        등록이름.append(f"등록수입{k}")
    if not 등록이름:
        식입력.append({"이름": "등록임대없음", "값": 0, "설명": "등록임대주택(시행령 제122조의2①) 수입금액 없음"})
        등록이름.append("등록임대없음")
    식입력.append({"이름": "다른종합소득금액", "값": other_income_amount, "설명": "분리과세 주택임대소득을 뺀 종합소득금액(제64조의2② 추가 차감 요건)"})
    식단계 += [
        {"이름": "등록임대_수입금액", "식": "+".join(등록이름), "값": 등록수입, "설명": "등록임대주택 수입금액"},
        {"이름": "일반_수입금액", "식": "총수입금액-등록임대_수입금액", "값": 일반수입, "설명": "그 밖의 주택 수입금액"},
        {"이름": "필요경비", "식": "ROUNDDOWN(등록임대_수입금액*0.6,0)+ROUNDDOWN(일반_수입금액*0.5,0)", "값": 경비,
         "설명": "필요경비율 등록임대 60%·그 밖 50%(제64조의2②)"},
        {"이름": "추가차감", "식": "IF(다른종합소득금액<=20000000,ROUNDDOWN(4000000*등록임대_수입금액/MAX(총수입금액,1),0)"
                              "+ROUNDDOWN(2000000*일반_수입금액/MAX(총수입금액,1),0),0)", "값": 공제,
         "설명": "다른 종합소득금액 2천만원 이하면 400만(등록)·200만(일반)을 수입금액 비율로 안분"},
        {"이름": "분리과세_사업소득금액", "식": "MAX(0,총수입금액-필요경비-추가차감)", "값": 소득금액, "설명": "총수입금액 − 필요경비 − 추가 차감"},
        {"이름": "분리과세_세액", "식": "ROUNDDOWN(분리과세_사업소득금액*0.14,0)", "값": 세액, "설명": "14%(제64조의2①)"},
        {"이름": "분리과세_지방소득세", "식": "ROUNDDOWN(분리과세_세액/10,0)", "값": 세액 // 10, "설명": "소득세의 10%"},
    ]
    판단.append({"항목": "과세 방법", "결론": f"총수입금액 {총수입:,}원 ≤ 2천만원 — 분리과세(14%)와 종합과세 중 선택",
                 "근거": "소득세법 제14조③7호, 제64조의2①, 법률 제12852호 부칙 제4조(2019.1.1. 이후 발생 소득분부터)"})
    판단.append({"항목": "추가 차감", "결론": (f"다른 종합소득금액 {other_income_amount:,}원 ≤ 2천만원 — {공제:,}원 차감(등록·일반 수입금액 비율 안분)"
                                          if other_income_amount <= 20_000_000 else f"다른 종합소득금액 {other_income_amount:,}원 > 2천만원 — 추가 차감 없음"),
                 "근거": "소득세법 제64조의2②, 시행령 제122조의2(등록임대주택과 그 밖의 주택 수입금액 안분 계산식)"})
    if 의무:
        판단.append({"항목": "의무임대기간", "결론": "등록임대 60%·400만원을 적용받으면 의무임대기간(2020.8.18. 이후 등록 신청분 10년, 그 전 4년) 안에 임대하지 않을 때 차액 추징",
                     "근거": "소득세법 제64조의2③2호, 법률 제17757호 부칙 제13조②·제36조"})
    결과.update({"과세": True, "구분": "분리과세 선택 가능", "분리과세_사업소득금액": 소득금액, "분리과세_세액": 세액,
               "분리과세_지방소득세": 세액 // 10, "등록임대_수입금액": 등록수입})
    if 의무:
        결과["의무임대기간"] = 의무
    계산["주택별"] = [{k: v for k, v in r.items() if k != "_h"} for r in 주택별]
    계산["분리과세"] = (f"총수입금액 {총수입:,} − 필요경비(등록 {등록수입:,} × 60% + 일반 {일반수입:,} × 50% = {경비:,}) − 추가 차감 {공제:,} "
                     f"= {소득금액:,}원 × 14% = {세액:,}원")
    종합참고(결과)
    if "종합과세_주택임대분_세액_참고" in 결과:
        종합 = 결과["종합과세_주택임대분_세액_참고"]
        판단.append({"항목": "분리과세 vs 종합과세(참고)", "결론": f"분리과세 {세액:,}원 vs 종합과세 증가분 {종합:,}원 — " +
                     ("분리과세가 적음" if 세액 < 종합 else "종합과세가 적음" if 종합 < 세액 else "같음") + " (공제·감면 차이 제외)",
                     "근거": "소득세법 제64조의2①"})
    종합참고식()
    return _ok(결과, "소득세법 제14조③7호, 제64조의2①②, 시행령 제122조의2", 계산=계산, 판단=판단,
               산식=계산["분리과세"], 계산식_입력=식입력, 계산식=식단계)


# ── 결손금·이월결손금 공제(소득세법 제45조) ──────────────────────────────────────
@mcp.tool(annotations=CALC)
@_guard
def income_loss_offset(
    year: YEAR,
    incomes: Annotated[dict, Field(description=(
        "{부동산임대, 주거용임대, 근로, 연금, 기타, 이자, 배당} — 각 소득금액(원), 음수=결손금. "
        "부동산임대 = 주거용 건물 임대업을 뺀 부동산임대업(결손금은 부동산임대 소득에서만 공제, 제45조제2항). "
        "주거용임대 = 주거용 건물 임대업(결손금도 다른 종합소득에서 공제, 제45조제2항 단서) — 임대 결손금은 주거용분을 꼭 나눠 넣는다. "
        "사업소득은 business로 입력(사업소득은 incomes['사업']으로 넣지 않음)."
    ))],
    carryforwards: Annotated[list | None, Field(description=(
        "[{year, kind, amount}] — 이월결손금 목록. kind: '사업'|'부동산임대'. "
        "예: [{\"year\":2022, \"kind\":\"사업\", \"amount\":10000000}]"
    ))] = None,
    estimated: Annotated[bool, Field(description="추계 과세 여부(True면 그 연도에는 이월결손금을 공제하지 않고 소멸 없이 다음 연도로 넘김, 제45조제4항)")] = False,
    financial_flat_rate: Annotated[int, Field(description="이자·배당 중 원천징수세율 적용분 합계(원, 이자에서 먼저 차감)")] = 0,
    business: Annotated[dict | None, Field(description=(
        "{book_income, adjustments} — 사업소득 계산용. book_income: 장부상 사업 손익(원, 손실은 음수). "
        "adjustments: [{kind, amount}]. kind: 사업주_본인_급여·가사관련경비·기타_가산·기타_차감. "
        "예: {\"book_income\":-90000000, \"adjustments\":[{\"kind\":\"사업주_본인_급여\",\"amount\":30000000}]}"
    ))] = None,
    history: Annotated[list | None, Field(description=(
        "[{year, incomes, business?, financial_flat_rate?, estimated?}] — 대상 연도보다 앞선 연도들. "
        "year 오름차순으로 계산 후 이월결손금을 다음 연도로 넘김. "
        "history와 carryforwards 중 하나만 사용. "
        "예: [{\"year\":2022, \"incomes\":{\"근로\":15000000}, \"business\":{\"book_income\":-30000000, \"adjustments\":[]}}]"
    ))] = None,
) -> dict:
    """Global income after loss offset and loss carryforward deduction (결손금 공제).
    결손금·이월결손금 공제 후 종합소득금액. 언제: 사업소득 결손금이나 이월결손금을 다른 종합소득에서 공제할 때.
    입력: 귀속연도 → year, 소득 목록 → incomes(사업소득 제외), 이월결손금 → carryforwards(선택),
          추계 여부 → estimated, 금융소득 분리과세분 → financial_flat_rate, 사업소득 상세 → business(선택),
          이전 연도 이력 → history(선택, carryforwards와 상호 배제).
    결과: 공제 후 소득금액·종합소득금액·이월결손금(다음 연도)·공제 내역·소멸·이력_계산·근거."""
    # 결손금은 사업소득(부동산임대 포함)에서만 생김(소득세법 제45조제1항) — 근로·연금·기타·이자·배당 소득금액은 음수가 될 수 없음
    _src = [("", incomes)] + [(f"history[{_i}].", _h.get("incomes")) for _i, _h in _rows(history)]
    _e = _neg_err(("financial_flat_rate", financial_flat_rate, "원천징수세율 적용 이자·배당 합계"),
                  *[(f"{_p}incomes.{_k}", (_inc or {}).get(_k), f"{_k}소득금액(결손금은 사업소득에서만 생김, 소득세법 제45조제1항)")
                    for _p, _inc in _src if isinstance(_inc, dict) for _k in ("근로", "연금", "기타", "이자", "배당")])
    if _e:
        return _e
    return K.income_loss_offset(year=year, incomes=incomes, carryforwards=carryforwards,
                                estimated=estimated, financial_flat_rate=financial_flat_rate,
                                business=business, history=history)


# ── 법인 재해손실세액공제(법인세법 제58조, 시행령 제95조) ────────────────────────
@mcp.tool(annotations=CALC)
@_guard
def disaster_loss_credit(
    year: YEAR,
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
def asset_grant_reserve(
    year: YEAR,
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
        lost_book_value=lost_book_value, receipt_year=receipt_year,
        planned_use=planned_use, expired_unused=expired_unused, claim_by_return=claim_by_return,
    )

# ── 재고자산 평가 세무조정 ──────────────────────────────────────
@mcp.tool(annotations=CALC)
@_guard
def inventory_valuation_adjustment(
    year: YEAR,
    items: Annotated[list, Field(description="재고자산 구분별 목록 (1개 이상). 각 항목: category, reported_method, used_method, book_value, valuations, change_report(선택), reported_lcm/used_lcm·name·prior_adjustment(선택)")],
    fy_start: Annotated[str | None, Field(description="사업연도 개시일(YYYY-MM-DD). 생략 시 year-01-01")] = None,
    fy_end: Annotated[str | None, Field(description="사업연도 종료일(YYYY-MM-DD). 생략 시 year-12-31")] = None,
    new_corp: Annotated[bool, Field(description="설립(수익사업 개시) 첫 사업연도 여부 — 최초 신고기한 적용")] = False,
) -> dict:
    """Corporate tax inventory valuation adjustment: tax valuation method and difference (재고자산 평가).
    재고자산 평가 세무조정(세법상 평가방법 결정·평가차 유보). 언제: 법인세 세무조정에서 재고자산 기말평가액과 장부가액 차이를 유보로 조정할 때.

입력:
  year — 사업연도 개시 연도(2016~2026)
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
    from .engine.calc_cit import inventory_valuation_adjustment as _calc
    r = _calc(year=year, items=items, fy_start=fy_start, fy_end=fy_end, new_corp=new_corp)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r.get("판단", []))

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


@mcp.tool(annotations=CALC)
@_guard
def corporate_deemed_rent_income(
    year: YEAR,
    rentals: Annotated[list, Field(description="[{구분:'주택'|'비주택', 보증금(원), 건설비(건물 취득·건설 누계, 원), 임대면적비율?(기본1=건물 전체, 소수), 일수?(기본 그 해 일수)}]")],
    financial_income: Annotated[int, Field(description="비주택 임대사업 금융수익 합계(수입이자·할인료·배당금 등, 원)", ge=0)] = 0,
    rate: Annotated[str | float | None, Field(description="정기예금이자율(소수 또는 '%' 표기 예 '5%', 1 초과면 ÷100, 생략 시 연도표)")]=None,
    debt_over_2x: Annotated[bool, Field(description="차입금적수 > 자기자본적수×2 여부(기본 True)")] = True,
    rental_main_business: Annotated[bool, Field(description="부동산임대업 주업 여부(기본 True)")] = True,
) -> dict:
    """Corporate deemed gross income from rental deposits in real estate leasing (임대보증금 간주익금).
    법인 임대보증금 간주익금(조특법 제138조, 조특령 제132조). 언제: 법인이 부동산임대업에서 임대보증금을 받을 때 그중 일부를 간주익금으로 익금산입할지 계산한다.
입력: 사업연도(2016~2026) → year, 임대물건 목록 [{구분, 보증금, 건설비, 임대면적비율, 일수}] → rentals, 비주택 금융수익 합계(원) → financial_income, 정기예금이자율(소수·% 모두 허용, 생략 시 연도표) → rate, 차입금 과다 여부 → debt_over_2x, 부동산임대 주업 여부 → rental_main_business.
결과: 간주익금·보증금적수·건설비상당액적수·제외_주택보증금·세무조정, 판단(건물별 결론), 근거(조세특례제한법 제138조제1항·제2항, 시행령 제132조)."""
    import calendar as _cal
    rate = _rate_norm(rate)
    if rate is None:
        rate = V.DEEMED_RENT_RATE.get(year)
        if rate is None:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"{year}년 정기예금이자율 연도표 없음"]}
    year_days = 366 if _cal.isleap(year) else 365

    if not debt_over_2x or not rental_main_business:
        return _ok({"간주익금": 0, "세무조정": []},
                   "조세특례제한법 제138조①",
                   계산={"보증금적수": 0, "건설비상당액적수": 0, "제외_주택보증금": 0},
                   판단=[{"항목": "적용요건", "결론": "적용 대상 아님 — 차입금 과다·부동산임대 주업 법인만 (조특법 제138조①)", "근거": "조특법 제138조①"}],
                   산식=f"적용요건 미충족(부채과다={debt_over_2x}, 주업={rental_main_business}) → 간주익금 0")

    보증금적수 = 0
    건설비상당액적수 = 0
    제외_주택보증금 = 0
    판단 = []

    for r in rentals:
        구분 = r.get("구분", "")
        보증금 = int(r.get("보증금", 0) or 0)
        건설비 = int(r.get("건설비", 0) or 0)
        _임대면적비율_raw = r.get("임대면적비율")
        if _임대면적비율_raw is None:
            임대면적비율 = 1
        else:
            임대면적비율 = _rate_norm(_임대면적비율_raw)
        일수 = int(r.get("일수", 0) or year_days)
        if 구분 == "주택":
            제외_주택보증금 += 보증금
            판단.append({"항목": f"{구분} 보증금 {보증금:,}원",
                         "결론": "제외 — 주택(부수토지 포함) 임대보증금은 간주익금 대상 아님 (조특법 제138조① 괄호)",
                         "근거": "조특법 제138조①"})
        elif 구분 == "비주택":
            보증금적수 += 보증금 * 일수
            건설비상당액적수 += 건설비 * 임대면적비율 * 일수
            판단.append({"항목": f"{구분} 보증금 {보증금:,}원 · 건설비 {건설비:,}원 · 비율 {임대면적비율} · 일수 {일수}",
                         "결론": f"적용 — 보증금적수 {보증금*일수:,}원, 건설비상당액적수 {건설비*임대면적비율*일수:,}원",
                         "근거": "조특법 제138조①, 조특령 제132조"})
        else:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"rentals: 구분='{구분}'은(는) 허용값 아님 — '주택'|'비주택'"]}

    net_jeoksu = max(0, 보증금적수 - 건설비상당액적수)
    간주익금 = _trunc_won(max(0, _exact(net_jeoksu) / year_days * _exact(rate) - financial_income))
    세무조정 = []
    if 간주익금 > 0:
        세무조정.append({"구분": "임대보증금 간주익금", "조정": "익금산입", "금액": 간주익금, "소득처분": "기타사외유출"})

    return _ok({"간주익금": 간주익금, "세무조정": 세무조정},
               "조세특례제한법 제138조①②, 시행령 제132조",
               계산={"보증금적수": 보증금적수, "건설비상당액적수": 건설비상당액적수, "제외_주택보증금": 제외_주택보증금},
               판단=판단,
               산식=f"max(0, ({보증금적수:,} − {건설비상당액적수:,}) ÷ {year_days} × {rate} − {financial_income:,}) = {간주익금:,}원")


@mcp.tool(annotations=CALC)
@_guard
def estimated_business_income(
    year: YEAR,
    industry_group: Annotated[Literal["가", "나", "다"], Field(description="업종군: '가'=농업·도소매·부동산매매 등, '나'=제조·숙박음식·건설 등, '다'=부동산임대·서비스 등")],
    prior_year_revenue: Annotated[int, Field(description="직전연도 수입금액(원)", ge=0)],
    revenues: Annotated[list, Field(description="[{구분:'매출'|'보조금'|'유형자산처분'|'기타', 금액(원)}]")],
    expenses: Annotated[list, Field(description="[{구분:'매입'|'임차료'|'인건비'|'기타'|'자산취득', 금액(원)}] — 증빙 입증 지출")],
    base_rate: Annotated[str | float, Field(description="기준경비율(소수 또는 '%' 표기 예 '20%')")],
    simple_rate: Annotated[str | float, Field(description="단순경비율(소수 또는 '%' 표기 예 '60%')")],
    new_business: Annotated[bool, Field(description="신규 사업 여부(기본 False)")] = False,
    multiplier: Annotated[str | float | None, Field(description="배율(예 2.8 또는 '280%'). 생략 시 과세기간 기준 — 2019 과세기간까지 간편 2.6·복식 3.2, 2020 과세기간부터 간편 2.8·복식 3.4(규칙 제781호 부칙 제9조)")] = None,
    personal_service: Annotated[bool, Field(description="수리 및 기타 개인서비스업 중 「부가가치세법 시행령」 제42조제1호 인적용역인지(다군에서만) — 2023 과세기간부터 단순경비율 직전 수입 기준이 3,600만원(영 제143조제4항제2호나목, 부칙 제7조제1항). 기본 False")] = False,
) -> dict:
    """Estimated business income for businesses without adequate books (추계 사업소득금액).
    추계 사업소득금액(소득령 제143조, 제208조제5항). 언제: 장부가 없거나 불충분한 사업자의 사업소득금액을 추계로 계산할 때.
입력: 귀속연도(2016~2026) → year, 업종군(가·나·다) → industry_group, 직전연도 수입금액(원) → prior_year_revenue, 수입금액 목록 [{구분, 금액}] → revenues, 증빙 입증 지출 목록 [{구분, 금액}] → expenses, 기준경비율 → base_rate, 단순경비율 → simple_rate, 신규 사업 여부 → new_business, 배율(소수·% 허용, 생략 시 귀속연도 기본) → multiplier.
연도: 단순경비율 대상의 '해당 과세기간 수입금액' 요건은 2019년 귀속부터(영 제143조제4항, 2018.2.13. 개정), 2018년까지는 신규사업자에만 적용.
복식부기의무자의 사업용 유형자산 처분액 수입금액 산입은 2018년 귀속부터(법 제19조제1항제20호, 2017.12.19. 신설).
배율(규칙 제67조): 2019 과세기간까지 간편 2.6·복식 3.2, 2020 과세기간부터 간편 2.8·복식 3.4 — 기획재정부령 제781호(2020.3.13.) 부칙 제9조: 시행일이 속하는 과세기간 전 발생 소득분은 종전 배율(결정·경정 시점과 무관).
수리 및 기타 개인서비스업 중 부가령 제42조제1호 인적용역(personal_service=true, 다군)은 2023 과세기간부터 단순경비율 직전 수입 기준 3,600만원(영 2023.2.28. 개정 부칙 제7조제1항: 시행일이 속하는 과세기간 발생 소득부터) — 간편장부·당해 수입 기준은 다군 그대로.
결과: 사업소득금액·계산(수입금액·장부구분·적용방법·주요경비·기준경비율_소득·한도), 판단(수입금액 구성·제외·적용방법 사유·주요경비 제외), 근거(소득세법 시행령 제143조·제208조제5항)."""
    base_rate = _rate_norm(base_rate)
    simple_rate = _rate_norm(simple_rate)
    if isinstance(multiplier, str) and multiplier.strip().endswith("%"):
        multiplier = float(multiplier.strip()[:-1]) / 100
    elif multiplier is not None:
        multiplier = float(multiplier)

    # revenues·expenses 구분 검증
    _rev_kinds = {"매출", "보조금", "유형자산처분", "기타"}
    _exp_kinds = {"매입", "임차료", "인건비", "기타", "자산취득"}
    for i, r in enumerate(revenues or []):
        if r.get("구분") not in _rev_kinds:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"revenues 항목 {i+1}: 구분='{r.get('구분')}' 허용값 아님 — {sorted(_rev_kinds)}"]}
    for i, e in enumerate(expenses or []):
        if e.get("구분") not in _exp_kinds:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"expenses 항목 {i+1}: 구분='{e.get('구분')}' 허용값 아님 — {sorted(_exp_kinds)}"]}

    # 기준금액표
    기준표 = {"가": {"간편장부": 300_000_000, "단순경비율": 60_000_000},
              "나": {"간편장부": 150_000_000, "단순경비율": 36_000_000},
              "다": {"간편장부": 75_000_000,  "단순경비율": 24_000_000}}
    if industry_group not in 기준표:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"industry_group='{industry_group}'은(는) 허용값 아님 — '가'|'나'|'다'"]}
    기준 = 기준표[industry_group]
    if personal_service and industry_group != "다":
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"personal_service=true는 다군(수리 및 기타 개인서비스업 중 부가령 제42조제1호 인적용역)에서만 — industry_group='{industry_group}'"]}
    # 영 제143조④2호(2023.2.28. 개정, 부칙 제7조① 2023 과세기간 발생 소득부터): 수리 및 기타 개인서비스업 중 인적용역은 나목(3,600만원)
    인적용역_나목 = personal_service and year >= 2023
    단순기준 = 기준표["나"]["단순경비율"] if 인적용역_나목 else 기준["단순경비율"]

    # 장부구분
    if new_business:
        장부구분 = "간편장부대상자"
    elif prior_year_revenue < 기준["간편장부"]:
        장부구분 = "간편장부대상자"
    else:
        장부구분 = "복식부기의무자"

    # 배율(소득세법 시행규칙 제67조): 2019 과세기간까지 3.2(간편 2.6), 2020 과세기간부터 3.4(간편 2.8).
    # 기획재정부령 제781호(2020.3.13.) 부칙 제2조(시행일이 속하는 과세기간 발생 소득분부터)·제9조(그 전 과세기간 발생 소득분은 종전 규정).
    배율_근거 = "소득세법 시행규칙 제67조(입력값)"
    if multiplier is None:
        if year <= 2019:
            multiplier = 2.6 if 장부구분 == "간편장부대상자" else 3.2
            배율_근거 = "소득세법 시행규칙 제67조(2020.3.13. 개정 전 — 규칙 제781호 부칙 제9조, 2019 과세기간까지)"
        else:
            multiplier = 2.8 if 장부구분 == "간편장부대상자" else 3.4
            배율_근거 = "소득세법 시행규칙 제67조(2020.3.13. 개정 후 — 규칙 제781호 부칙 제2조, 2020 과세기간부터)"

    # 수입금액
    매출 = sum(int(r.get("금액", 0) or 0) for r in revenues if r.get("구분") == "매출")
    보조금 = sum(int(r.get("금액", 0) or 0) for r in revenues if r.get("구분") == "보조금")
    기타 = sum(int(r.get("금액", 0) or 0) for r in revenues if r.get("구분") == "기타")
    유형자산처분 = sum(int(r.get("금액", 0) or 0) for r in revenues if r.get("구분") == "유형자산처분")

    수입금액 = 매출 + 보조금 + 기타
    수입금액_판단 = []
    if 장부구분 == "복식부기의무자" and year >= 2018:
        수입금액 += 유형자산처분
        수입금액_판단.append(f"복식부기의무자 — 유형자산처분 {유형자산처분:,}원 포함(법 제19조①20호)")
    elif 장부구분 == "복식부기의무자":
        수입금액_판단.append(f"{year}년 귀속 — 유형자산처분 {유형자산처분:,}원 제외(법 제19조①20호는 2018년 귀속부터)")
    else:
        수입금액_판단.append(f"간편장부대상자 — 유형자산처분 {유형자산처분:,}원 제외(법 제19조①20호는 복식부기의무자만)")

    # 적용방법(영 제143조④). 2019년 귀속부터: (신규 또는 직전 수입 기준 미달) 그리고 해당 과세기간 수입 < 제208조⑤2호 금액.
    # 2018년 귀속까지: 신규사업자만 해당 과세기간 수입 요건, 계속사업자는 직전 수입 기준만.
    직전_미달 = prior_year_revenue < 단순기준
    당해_미달 = 수입금액 < 기준["간편장부"]
    if year >= 2019:
        단순대상 = (new_business or 직전_미달) and 당해_미달
    else:
        단순대상 = (new_business and 당해_미달) or (not new_business and 직전_미달)
    적용방법 = "단순경비율" if 단순대상 else "기준경비율"

    판단 = []
    판단.append({"항목": "직전연도 수입금액", "결론": f"{prior_year_revenue:,}원 — {'단순경비율 기준 미만' if (new_business or prior_year_revenue < 단순기준) else '단순경비율 기준 이상'} (기준 {단순기준:,}원"
                 + (", 수리 및 기타 개인서비스업 중 인적용역 — 2023 과세기간부터 나목" if 인적용역_나목 else
                    ", 인적용역은 2022 과세기간까지 다목(2023 과세기간부터 나목 3,600만원)" if personal_service else "") + ")",
                 "근거": "소득령 제143조④" + ("2호나목(2023.2.28. 개정, 부칙 제7조①)" if 인적용역_나목 else "")})
    if (industry_group == "다" and not personal_service and year >= 2023 and not new_business
            and 기준["단순경비율"] <= prior_year_revenue < 기준표["나"]["단순경비율"]):
        판단.append({"항목": "확인", "결론": f"수리 및 기타 개인서비스업 중 부가령 제42조제1호 인적용역이면 2023 과세기간부터 단순경비율 직전 수입 기준 {기준표['나']['단순경비율']:,}원 — personal_service=true로 다시 계산",
                     "근거": "소득령 제143조④2호나목·다목(2023.2.28. 개정)"})
    if year >= 2020 and not new_business:
        판단.append({"항목": "직전연도 수입금액(장부 구분)", "결론": "간편장부대상자 판정의 직전 과세기간 수입금액에서 사업용 유형자산 양도 수입(법 제19조①20호)은 뺀 금액으로 입력",
                     "근거": "소득령 제208조⑤2호(2020.2.11. 개정, 시행일이 속하는 과세기간 소득분부터)"})
    판단.append({"항목": "당해 수입금액", "결론": f"{수입금액:,}원 — {'간편장부 기준 미만' if 수입금액 < 기준['간편장부'] else '간편장부 기준 이상'} (기준 {기준['간편장부']:,}원)"
                 + ("" if (year >= 2019 or new_business) else " — 2018년 귀속까지 계속사업자는 이 요건 없음"),
                 "근거": "소득령 제143조④" + (" (2018.2.13. 개정, 2019년 귀속부터)" if year >= 2019 else " (2018.2.13. 개정 전)")})
    판단.append({"항목": "적용방법", "결론": 적용방법, "근거": "소득령 제143조③④"})

    if 적용방법 == "단순경비율":
        사업소득금액 = _trunc_won(수입금액, 1 - _exact(simple_rate))
        return _ok({"사업소득금액": 사업소득금액},
                   "소득세법 시행령 제143조③",
                   계산={"수입금액": 수입금액, "장부구분": 장부구분, "적용방법": 적용방법, "주요경비": 0,
                         "기준경비율_소득": 0, "한도": None},
                   판단=판단 + [{"항목": "단순경비율 소득", "결론": f"{수입금액:,} × (1 − {simple_rate}) = {사업소득금액:,}원",
                                  "근거": "소득령 제143조③"}])

    # 기준경비율
    매입 = sum(int(r.get("금액", 0) or 0) for r in expenses if r.get("구분") == "매입")
    임차료 = sum(int(r.get("금액", 0) or 0) for r in expenses if r.get("구분") == "임차료")
    인건비 = sum(int(r.get("금액", 0) or 0) for r in expenses if r.get("구분") == "인건비")
    주요경비 = 매입 + 임차료 + 인건비

    주요경비_판단 = []
    기타_지출 = sum(int(r.get("금액", 0) or 0) for r in expenses if r.get("구분") == "기타")
    자산취득_지출 = sum(int(r.get("금액", 0) or 0) for r in expenses if r.get("구분") == "자산취득")
    if 기타_지출 > 0:
        주요경비_판단.append(f"기타 지출 {기타_지출:,}원 — 주요경비에서 제외")
    if 자산취득_지출 > 0:
        주요경비_판단.append(f"자산취득 지출 {자산취득_지출:,}원 — 주요경비에서 제외")

    적용기준경비율 = base_rate / 2 if 장부구분 == "복식부기의무자" else base_rate
    기준경비율_소득 = 수입금액 - 주요경비 - 수입금액 * 적용기준경비율
    기준경비율_소득 = max(0, int(round(기준경비율_소득, 6)))
    단순경비율_소득 = _trunc_won(수입금액, 1 - _exact(simple_rate))
    한도 = _trunc_won(단순경비율_소득, multiplier)
    사업소득금액 = min(기준경비율_소득, 한도)

    판단.append({"항목": "주요경비", "결론": f"매입 {매입:,} + 임차료 {임차료:,} + 인건비 {인건비:,} = {주요경비:,}원 (기타·자산취득 제외)",
                 "근거": "소득령 제143조③"})
    if 주요경비_판단:
        for j in 주요경비_판단:
            판단.append({"항목": "주요경비 제외", "결론": j, "근거": "소득령 제143조③"})
    판단.append({"항목": "기준경비율 소득", "결론": f"{수입금액:,} − {주요경비:,} − {수입금액:,}×{적용기준경비율} = {기준경비율_소득:,}원",
                 "근거": "소득령 제143조③"})
    판단.append({"항목": "단순경비율 소득 × 배율", "결론": f"{단순경비율_소득:,} × {multiplier} = {한도:,}원 (한도)",
                 "근거": f"소득령 제143조③ 단서, {배율_근거}"})
    판단.append({"항목": "사업소득금액", "결론": f"min({기준경비율_소득:,}, {한도:,}) = {사업소득금액:,}원",
                 "근거": "소득령 제143조③"})

    return _ok({"사업소득금액": 사업소득금액},
               "소득세법 시행령 제143조③④, 제208조⑤",
               계산={"수입금액": 수입금액, "장부구분": 장부구분, "적용방법": 적용방법, "주요경비": 주요경비,
                     "기준경비율_소득": 기준경비율_소득, "한도": 한도},
               판단=판단,
               산식=f"수입금액 {수입금액:,} − 주요경비 {주요경비:,} − {수입금액:,}×{적용기준경비율}={기준경비율_소득:,}, 단순경비율 소득×{multiplier}={한도:,} → min = {사업소득금액:,}원")


@mcp.tool(annotations=CALC)
@_guard
def vat_exempt_use_deemed_supply(
    use_date: Annotated[str, Field(description="면세사업에 쓰기 시작한 날(YYYY-MM-DD)")],
    mode: Annotated[Literal["전부", "일부"], Field(description="전용 범위: '전부'=전액 면세전용, '일부'=과세·면세 공통 사용")],
    assets: Annotated[list, Field(description="[{구분:'건물'|'구축물'|'기타'|'토지'|'비상각', 취득일(YYYY-MM-DD), 취득가액(원), 매입세액공제?(기본True, bool), 시가?(비상각시 필수, 원), 취득구분?('자기매입'|'사업양수'|'수출영세율')}]")],
    supplies: Annotated[dict | None, Field(description="일부일 때 필수: {taxable: 과세 공급가액(원), exempt: 면세 공급가액(원)}")]=None,
) -> dict:
    """VAT deemed supply on conversion to exempt use: tax base (면세전용 간주공급).
    면세전용 간주공급 과세표준(부가법 제10조제1항, 부가령 제66조). 언제: 과세사업에 쓰던 재화를 면세사업에 전용할 때 간주공급 과세표준을 계산한다.
입력: 전용일(YYYY-MM-DD) → use_date, 전용 범위(전부/일부) → mode, 자산 목록 [{구분, 취득일, 취득가액, 매입세액공제, 시가, 취득구분}] → assets, 일부일 때 공급가액 {taxable, exempt} → supplies.
  취득구분(선택): '자기매입'(기본) | '사업양수'(사업양도로 취득, 양도자가 매입세액 공제받은 재화 — 제10조1항2호) | '수출영세율'(영세율 적용받은 재화 — 제10조1항3호).
    '사업양수'·'수출영세율'이면 매입세액공제가 False여도 간주공급 대상(시가·감가상각 간주시가 그대로). 사업양수 재화의 취득일에는 사업을 양도한 자가 당초 취득한 날을 입력(부가46015-1921, 1999.7.3.).
결과: 과세표준·계산(자산별 경과과세기간수·간주시가·제외사유, 면세비율)·판단, 근거(부가가치세법 제10조제1항, 시행령 제66조)."""
    _chk.supported_year("use_date", use_date)
    if mode == "일부" and (supplies is None or not isinstance(supplies, dict) or "taxable" not in supplies or "exempt" not in supplies):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["일부 전용 시 supplies={taxable, exempt} 필요"]}

    판단 = []
    자산별 = []
    간주시가_합 = 0

    for a in assets:
        구분 = a.get("구분", "")
        취득일 = str(a.get("취득일", ""))
        취득가액 = int(a.get("취득가액", 0) or 0)
        매입세액공제 = bool(a.get("매입세액공제", True))
        시가 = a.get("시가")
        취득구분 = a.get("취득구분", "자기매입")  # 기본: 자기매입
        if 취득구분 not in ("자기매입", "사업양수", "수출영세율"):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"취득구분 '{취득구분}' — 허용값: 자기매입, 사업양수, 수출영세율"]}

        if 구분 not in ("건물", "구축물", "기타", "토지", "비상각"):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"assets: 구분='{구분}'은(는) 허용값 아님 — '건물'|'구축물'|'기타'|'토지'|'비상각'"]}

        # 아직 취득하지 않은 재화는 면세사업에 쓸 수 없음 — 구분과 무관하게 서로 맞지 않는 입력(0.59.1, 상각 자산은 종전에도 아래 경과 계산에서 막음)
        if _re_iso.fullmatch(취득일[:10]) and 취득일[:10] > str(use_date)[:10]:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"자산 '{구분}': 취득일 {취득일}이 전용일 use_date={use_date}보다 뒤 — 취득 전에 면세사업에 쓸 수 없음. 날짜를 확인하세요"]}

        # 토지 제외
        if 구분 == "토지":
            자산별.append({"구분": 구분, "제외사유": "토지 — 면세 재화(부가법 제10조① 괄호)",
                           "근거": "부가법 제10조①"})
            판단.append({"항목": f"{구분} {취득일} 취득가액 {취득가액:,}원", "결론": "제외 — 토지(면세 재화)",
                         "근거": "부가법 제10조①"})
            continue

        # 매입세액공제 받지 않은 자산 제외 (자기매입만 해당, 사업양수·수출영세율은 제외)
        if not 매입세액공제 and 취득구분 == "자기매입":
            자산별.append({"구분": 구분, "제외사유": "매입세액공제 받지 않은 자산(부가법 제10조① 괄호)",
                           "근거": "부가법 제10조①"})
            판단.append({"항목": f"{구분} {취득일} 취득가액 {취득가액:,}원", "결론": "제외 — 매입세액공제 미수령 자산",
                         "근거": "부가법 제10조①"})
            continue

        # 취득구분에 따른 근거 표시
        if 취득구분 == "사업양수":
            판단.append({"항목": f"{구분} {취득일} 취득가액 {취득가액:,}원", "결론": "사업양수 재화 — 양도자가 매입세액 공제받은 재화(제10조①2호). 경과 과세기간은 사업을 양도한 자가 당초 취득한 날부터 셈 — 취득일에 양도자의 당초 취득일을 입력(부가46015-1921, 1999.7.3.)",
                         "근거": "부가가치세법 제10조①2호"})
        elif 취득구분 == "수출영세율":
            판단.append({"항목": f"{구분} {취득일} 취득가액 {취득가액:,}원", "결론": "수출영세율 재화 — 영세율 적용받은 재화(제10조①3호)",
                         "근거": "부가가치세법 제10조①3호"})

        # 비상각 재화
        if 구분 == "비상각":
            if 시가 is None:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"assets: 비상각 자산은 시가 필수"]}
            간주시가 = int(시가)
            자산별.append({"구분": 구분, "경과과세기간수": 0, "간주시가": 간주시가})
            간주시가_합 += 간주시가
            판단.append({"항목": f"{구분} {취득일} 취득가액 {취득가액:,}원, 시가 {간주시가:,}원",
                         "결론": f"비상각 재화 — 시가 {간주시가:,}원 적용",
                         "근거": "부가령 제66조①"})
            continue

        # 감가상각자산
        체감률 = 0.05 if 구분 in ("건물", "구축물") else 0.25
        경과 = V.elapsed_periods(취득일, use_date)
        if 경과 < 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"자산 '{구분}': 전용일이 취득일보다 앞섬"]}
        간주시가 = _trunc_won(max(0, _exact(취득가액) * (1 - _exact(체감률) * 경과)))
        자산별.append({"구분": 구분, "경과과세기간수": 경과, "간주시가": 간주시가})
        간주시가_합 += 간주시가
        판단.append({"항목": f"{구분} {취득일} 취득, 취득가액 {취득가액:,}원",
                     "결론": f"경과과세기간수 {경과}기, 간주시가 {취득가액:,}×(1−{체감률}×{경과})={간주시가:,}원",
                     "근거": "부가령 제66조①"})

    if mode == "전부":
        과세표준 = 간주시가_합
        면세비율 = None
    else:
        taxable = int(supplies.get("taxable", 0) or 0)
        exempt = int(supplies.get("exempt", 0) or 0)
        total = taxable + exempt
        면세비율 = exempt / total if total > 0 else 0
        if 면세비율 < 0.05:
            과세표준 = 0
            판단.append({"항목": "면세비율", "결론": f"{면세비율*100:.1f}% < 5% → 과세표준 0 (부가령 제66조③ 단서)",
                         "근거": "부가령 제66조③"})
        else:
            과세표준 = _trunc_won(간주시가_합, 면세비율)
            판단.append({"항목": "면세비율", "결론": f"면세 공급가액 {exempt:,} / 총 {total:,} = {면세비율*100:.1f}% ≥ 5%",
                         "근거": "부가령 제66조③"})

    계산 = {"자산별": 자산별}
    if mode == "일부":
        계산["면세비율"] = 면세비율

    return _ok({"과세표준": 과세표준},
               "부가가치세법 제10조①, 시행령 제66조",
               계산=계산,
               판단=판단,
               산식=("전부: 간주시가 합 = " + f"{간주시가_합:,}원" if mode == "전부" else
                     f"간주시가 합 {간주시가_합:,} × 면세비율 {면세비율*100:.1f}% = {과세표준:,}원"))


@mcp.tool(annotations=CALC)
@_guard
def liquidation_income(
    assets_realized: Annotated[int | list, Field(description="환가 총액(원) 또는 [{항목, 금액(원)}]")],
    liabilities_paid: WON,
    capital: WON,
    surplus: WON,
    yubo: Annotated[int, Field(description="세무상 유보 잔액(원, △유보는 음수)", ge=None)] = 0,
    carryforward_loss: Annotated[int, Field(description="세무상 이월결손금 잔액(원)", ge=0)] = 0,
    capitalized_surplus_2y: Annotated[int, Field(description="해산등기일 전 2년 이내 자본금에 전입한 잉여금(원)", ge=0)] = 0,
    refund_tax: Annotated[int, Field(description="해산등기일 현재 환급될 법인세(원)", ge=0)] = 0,
) -> dict:
    """Corporate liquidation income on dissolution (청산소득금액).
    청산소득금액(법인세법 제79조). 언제: 법인이 해산·청산할 때 청산소득금액을 계산한다.
입력: 환가 총액(원) 또는 [{항목, 금액}] → assets_realized, 부채 상환액(원) → liabilities_paid, 자본금(원) → capital, 자본잉여금+이익잉여금(원) → surplus, 세무상 유보 잔액(원, △유보는 음수) → yubo, 이월결손금 잔액(원) → carryforward_loss, 2년 이내 자본전입 잉여금(원) → capitalized_surplus_2y, 환급 법인세(원) → refund_tax.
결과: 청산소득금액·계산(잔여재산가액·자기자본총액·결손금_상계·자본금·잉여금)·판단, 근거(법인세법 제79조)."""
    _e = _neg_err(*([("assets_realized", assets_realized, "환가 총액")] if not isinstance(assets_realized, list) else
                    [(f"assets_realized[{_i}].금액", _x.get("금액"), "자산 환가액") for _i, _x in _rows(assets_realized)]))
    if _e:
        return _e
    # 환가 총액
    if isinstance(assets_realized, list):
        환가총액 = sum(int(a.get("금액", 0) or 0) for a in assets_realized)
    else:
        환가총액 = int(assets_realized) if assets_realized else 0

    잔여재산가액 = 환가총액 - liabilities_paid

    # 2년 이내 자본전입 잉여금 조정: 전입하지 않은 것으로 봄
    자본금 = capital - int(capitalized_surplus_2y)
    잉여금 = int(surplus) + int(yubo) + int(capitalized_surplus_2y)

    판단 = []
    if int(capitalized_surplus_2y) > 0:
        판단.append({"항목": "2년 이내 자본전입 잉여금", "결론": f"{int(capitalized_surplus_2y):,}원 — 전입하지 않은 것으로 봄: 자본금 {capital:,}→{자본금:,}원, 잉여금 +{int(capitalized_surplus_2y):,}원 (법 제79조⑤)",
                     "근거": "법인세법 제79조⑤"})

    # 이월결손금 상계
    상계액 = min(int(carryforward_loss), 잉여금)
    잉여금_after = 잉여금 - 상계액
    if 상계액 > 0:
        판단.append({"항목": "이월결손금 상계", "결론": f"min({int(carryforward_loss):,}원, 잉여금 {잉여금:,}원) = {상계액:,}원 상계, 잔여 잉여금 {잉여금_after:,}원 (법 제79조④)",
                     "근거": "법인세법 제79조④"})
    elif int(carryforward_loss) > 잉여금:
        판단.append({"항목": "이월결손금", "결론": f"이월결손금 {int(carryforward_loss):,}원 > 잉여금 {잉여금:,}원 → 초과분 없는 것으로 봄 (법 제79조④)",
                     "근거": "법인세법 제79조④"})

    자기자본총액 = 자본금 + 잉여금_after + int(refund_tax)
    청산소득금액 = 잔여재산가액 - 자기자본총액

    if 청산소득금액 <= 0:
        판단.append({"항목": "청산소득금액", "결론": "청산소득 없음", "근거": "법인세법 제79조"})

    return _ok({"청산소득금액": int(청산소득금액)},
               "법인세법 제79조",
               계산={"잔여재산가액": 잔여재산가액, "자기자본총액": 자기자본총액,
                     "결손금_상계": 상계액, "자본금": 자본금, "잉여금": 잉여금_after},
               판단=판단,
               산식=f"잔여재산가액 {잔여재산가액:,} − 자기자본총액 {자기자본총액:,} = {청산소득금액:,}원")


_소득처분_허용 = ("유보", "△유보", "상여", "배당", "기타소득", "기타사외유출", "기타", "임시유보", "출자의 증가", "이전소득 배당")
# 국조령 제22조~제25조에 따른 처분(별지 제15호서식 작성방법 3.) — 임시유보·이전소득 배당은 익금산입에만, 출자의 증가는 익금·손금 모두
_소득처분_가산만 = ("임시유보", "이전소득 배당")
_소득처분_별칭 = {"출자의증가": "출자의 증가", "출자 증가": "출자의 증가", "이전소득배당": "이전소득 배당", "대표자상여": "상여", "인정상여": "상여", "사내유보": "유보", "-유보": "△유보", "(-)유보": "△유보", "유보(-)": "△유보", "(△)유보": "△유보"}
_조정_방향 = {"익금산입": "가산", "손금불산입": "가산", "손금산입": "차감", "익금불산입": "차감"}
# 흔히 쓰는 다른 이름·다른 세무조정 도구가 내는 구분 → 사전 종류
_세무조정_종류_별칭 = {
    "법인세": "법인세비용", "법인세등": "법인세비용", "국세환급가산금": "환급금이자", "지방세환급가산금": "환급금이자",
    "자기주식처분이익": "자기주식처분이익(자본잉여금)", "미수이자": "미수이자(원천징수대상)", "재산세": "사업용 재산세",
    "접대비 한도초과": "기업업무추진비 한도초과", "벌금": "벌금·과태료·가산세", "과태료": "벌금·과태료·가산세", "가산세": "벌금·과태료·가산세",
    "기업업무추진비 한도초과액": "기업업무추진비 한도초과", "접대비 한도초과액": "기업업무추진비 한도초과",
    "상각부인액": "감가상각비 한도초과", "감가상각비 상각부인액": "감가상각비 한도초과", "감가상각비 한도초과액": "감가상각비 한도초과",
    "부인 대손": "대손금 부인", "대손금 부인(비망가액)": "대손금 부인", "대손충당금 한도초과액": "대손충당금 한도초과",
    "퇴직급여충당금 한도초과액": "퇴직급여충당금 한도초과", "퇴직연금충당금 한도초과액": "퇴직연금충당금 한도초과",
    "Gross-up": "간접외국납부세액 익금산입(Gross-up)", "간접외국납부세액": "간접외국납부세액 익금산입(Gross-up)",
    "간주익금": "임대보증금 간주익금", "임대보증금 등 간주익금": "임대보증금 간주익금",
    "인정이자": "가지급금 인정이자", "가지급금인정이자": "가지급금 인정이자", "기부금 한도초과액": "기부금 한도초과",
}


def _조정_근거(it: dict, 항목명: str, kd: dict | None, 조정_입력) -> str:
    """세무조정 항목의 근거: 항목에 준 '근거'(앞 도구 결과의 근거) → 사전 종류의 근거 → 항목 이름으로 정한 조문 → 근거 미지정 안내."""
    g = it.get("근거")
    if isinstance(g, str) and g.strip():
        return g.strip()
    if kd is not None and kd.get("근거"):
        return kd["근거"]
    by_name = vocab.income_adjustment_basis_by_name(str(항목명))
    if by_name:
        return f"{by_name}(항목 이름 기준)"
    if kd is not None:
        return "근거 미지정 — 항목에 '근거'(앞 도구 결과의 근거 조문)를 주면 그대로 표시"
    return "입력 조정 기준" if 조정_입력 else "입력 방향 기준"


@mcp.tool(annotations=CALC)
@_guard
def income_adjustment_total(
    net_income: Annotated[int, Field(description="당기순이익(원, 당기순손실이면 음수)")],
    items: Annotated[list, Field(description="[{항목(이름), 종류, 금액(원, 0 이상), 조정?('익금산입'|'손금불산입'|'손금산입'|'익금불산입'), 방향?('가산'|'차감'|'없음'), 소득처분?('유보'|'△유보'|'상여'|'배당'|'기타소득'|'기타사외유출'|'기타'|'임시유보'|'출자의 증가'|'이전소득 배당')}] — "
                                                 "종류: 법인세비용·법인지방소득세·벌금·과태료·가산세·환급금이자·자기주식처분이익(자본잉여금)·미수이자(원천징수대상)·비지정기부금·기업업무추진비 한도초과·감가상각비 한도초과·업무무관 지급이자·수입배당금 익금불산입·이월결손금 보전 자산수증이익·사업용 재산세·기부금 한도초과·"
                                                 "대손금 부인·대손충당금 한도초과·퇴직급여충당금 한도초과·퇴직연금충당금 한도초과·간접외국납부세액 익금산입(Gross-up)·임대보증금 간주익금·가지급금 인정이자(소득처분 필수)·"
                                                 "기업업무추진비 적격증빙 미수취·채권자불분명 사채이자(소득처분 필수)·업무무관자산 비용·미지급기부금·한도초과(소득처분 필수) "
                                                 "(별칭: 법인세·국세환급가산금·재산세·기업업무추진비 한도초과액·상각부인액·인정이자·간주익금·Gross-up 등). "
                                                 "다른 세무조정 도구의 세무조정 항목 {구분, 조정, 금액, 소득처분}을 그대로 넣어도 됨. 사전에 없으면 조정 또는 방향을 주면 됨. "
                                                 "근거?: 그 항목의 근거 조문(앞 도구 결과의 근거) — 주면 판단 근거에 그대로, 없으면 종류·항목 이름으로 정함")],
    donation_excess: Annotated[int, Field(description="기부금 한도초과액(원), 차가감 이후 가산", ge=0)] = 0,
    donation_carryover_deduction: Annotated[int, Field(description="기부금 한도초과 이월액 손금산입(원)", ge=0)] = 0,
) -> dict:
    """Corporate adjusted taxable income from net income plus and minus tax adjustments (차가감소득금액).
    차가감소득금액 집계(법인세 과세표준 및 세액조정계산서). 언제: 당기순이익에서 세법상 익금산입·손금산입을 가감해 차가감소득금액과 각 사업연도소득금액을 구할 때.
입력: 당기순이익(원, 손실은 음수) → net_income, 조정 항목 목록 [{항목, 종류, 금액, 조정, 방향, 소득처분}] → items(다른 세무조정 도구의 세무조정 항목을 그대로 넣어도 됨), 기부금 한도초과액(원) → donation_excess, 기부금 한도초과 이월액 손금산입(원) → donation_carryover_deduction.
결과: 차가감소득금액·각사업연도소득금액·익금산입_손금불산입·손금산입_익금불산입·세무조정({구분, 조정(익금산입·손금불산입·손금산입·익금불산입), 금액, 소득처분}), 판단, 근거(법인세법 제18·19·21·23·24·25·28조 등). 소득처분은 유보·△유보·상여·배당·기타소득·기타사외유출·기타와, 국외특수관계인 거래의 정상가격 조정에 쓰는 임시유보·출자의 증가·이전소득 배당(국제조세조정에 관한 법률 시행령 제22조~제25조)만 받음."""
    kinds = vocab.INCOME_ADJUSTMENT_KINDS
    문제, _모름, 정리 = [], [], []
    for i, it in enumerate(items or []):
        if not isinstance(it, dict):
            문제.append(f"항목 {i+1}: {{항목, 종류, 금액, …}} 형태여야 함"); continue
        항목명 = it.get("항목") or it.get("구분") or it.get("과목") or ""
        종류 = it.get("종류") or it.get("구분") or it.get("과목") or ""
        종류 = _세무조정_종류_별칭.get(종류, 종류)
        라벨 = f"항목 {i+1}('{항목명}')"
        금액_입력 = it.get("금액", 0)
        if not isinstance(금액_입력, (int, float)) or isinstance(금액_입력, bool):
            문제.append(f"{라벨}: 금액 {금액_입력!r} — 원 단위 숫자여야 함"); continue
        if 금액_입력 < 0:
            문제.append(f"{라벨}: 금액 {int(금액_입력):,}원 — 음수는 받지 않음. 반대 방향이면 조정('손금산입' 등)이나 방향('차감')을 바꿔 양수로 넣으세요"); continue
        조정_입력, 방향_입력 = it.get("조정"), it.get("방향")
        if 조정_입력 is not None and 조정_입력 not in _조정_방향:
            문제.append(f"{라벨}: 조정 '{조정_입력}' — '익금산입'|'손금불산입'|'손금산입'|'익금불산입' 중 하나"); continue
        if 방향_입력 is not None and 방향_입력 not in ("가산", "차감", "없음"):
            문제.append(f"{라벨}: 방향 '{방향_입력}' 허용값 아님 — '가산'|'차감'|'없음'"); continue
        if 조정_입력 and 방향_입력 and _조정_방향[조정_입력] != 방향_입력:
            문제.append(f"{라벨}: 조정 '{조정_입력}'({_조정_방향[조정_입력]})과 방향 '{방향_입력}'이 서로 다름"); continue
        소득처분_입력 = it.get("소득처분")
        if 소득처분_입력 is not None:
            소득처분_입력 = _소득처분_별칭.get(str(소득처분_입력).strip(), str(소득처분_입력).strip())
            if 소득처분_입력 not in _소득처분_허용 and not (방향_입력 == "없음" and 소득처분_입력 in ("—", "-", "")):
                문제.append(f"{라벨}: 소득처분 '{it.get('소득처분')}' — {'·'.join(_소득처분_허용)} 중 하나(귀속자는 항목 이름에)"); continue
        kd = kinds.get(종류)
        if kd is None and 조정_입력 is None and 방향_입력 is None:
            _모름.append(f"'{항목명}'(종류 '{종류}')"); continue
        if kd is not None and kd["방향"] == "차가감 이후":
            정리.append({"항목": 항목명, "종류": 종류, "금액": int(금액_입력), "기부금": True, "근거": _조정_근거(it, 항목명, kd, 조정_입력)}); continue
        if 조정_입력:
            방향, 조정 = _조정_방향[조정_입력], 조정_입력
        elif 방향_입력:
            방향 = 방향_입력
            if kd is not None and kd["방향"] == 방향:
                조정 = kd["조정"]
            elif 방향 == "가산":
                조정 = "익금산입" if ("익금" in 종류 + 항목명 and "불산입" not in 종류 + 항목명) else "손금불산입"
            elif 방향 == "차감":
                조정 = "익금불산입" if "익금불산입" in 종류 + 항목명 else "손금산입"
            else:
                조정 = None
        else:
            방향, 조정 = kd["방향"], kd["조정"]
        if 소득처분_입력 is not None:
            소득처분 = 소득처분_입력
        elif kd is not None and kd["방향"] == 방향 and kd["소득처분"] is not None:
            소득처분 = kd["소득처분"]
        elif kd is not None and kd["소득처분"] is None:
            문제.append(f"{라벨}: 종류 '{종류}'는 귀속자에 따라 소득처분이 달라 소득처분 입력 필요 — {'·'.join(_소득처분_허용)}"); continue
        else:
            소득처분 = {"가산": "기타사외유출", "차감": "기타"}.get(방향, "—")
        if 방향 == "차감" and 소득처분 in _소득처분_가산만:
            문제.append(f"{라벨}: 소득처분 '{소득처분}'은 익금산입·손금불산입에만 씀(국조령 제22조~제25조) — 손금산입·익금불산입은 유보·기타·출자의 증가"); continue
        추정 = kd is None and 조정_입력 is None and 방향 != "없음"
        정리.append({"항목": 항목명, "종류": 종류, "금액": int(금액_입력), "방향": 방향, "조정": 조정, "소득처분": 소득처분,
                   "근거": _조정_근거(it, 항목명, kd, 조정_입력), "추정": 추정})
    if _모름:
        문제.insert(0, f"사전에 없는 종류 {len(_모름)}건: {', '.join(_모름)} — 종류를 아래 중에서 고르거나 조정('익금산입'|'손금불산입'|'손금산입'|'익금불산입') 또는 방향('가산'|'차감'|'없음')을 주세요")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제, "허용 종류": list(kinds), "허용 소득처분": list(_소득처분_허용)}

    익금산입 = 0
    손금산입 = 0
    세무조정 = []
    판단 = []
    donation_excess = int(donation_excess) + sum(x["금액"] for x in 정리 if x.get("기부금"))

    for x in 정리:
        항목명, 종류, 금액 = x["항목"], x["종류"], x["금액"]
        if x.get("기부금"):
            판단.append({"항목": 항목명, "결론": f"차가감소득금액 이후 가산 — 금액 {금액:,}원 (법 제24조)", "근거": x["근거"]})
            continue
        if x["방향"] == "없음":
            판단.append({"항목": 항목명, "결론": f"조정 없음 — {금액:,}원 (손금 인정, 세무조정 대상 아님)", "근거": x["근거"]})
            continue
        조정, 소득처분 = x["조정"], x["소득처분"]
        if x["방향"] == "가산":
            익금산입 += 금액
        else:
            손금산입 += 금액
        세무조정.append({"구분": 항목명, "조정": 조정, "금액": 금액, "소득처분": 소득처분, "조정구분": 조정, "종류": 종류})
        판단.append({"항목": 항목명, "결론": f"{조정}({x['방향']}) {'+' if x['방향'] == '가산' else '−'}{금액:,}원, 소득처분 {소득처분}"
                                         + (" — 조정 이름은 방향으로 추정, 정확한 이름은 '조정'으로 지정" if x["추정"] else ""),
                     "근거": x["근거"]})

    차가감소득금액 = net_income + 익금산입 - 손금산입
    각사업연도소득금액 = 차가감소득금액 + int(donation_excess) - int(donation_carryover_deduction)

    if int(donation_excess) > 0:
        세무조정.append({"구분": "기부금 한도초과", "조정": "손금불산입", "금액": int(donation_excess), "소득처분": "기타사외유출"})
        판단.append({"항목": "기부금 한도초과", "결론": f"차가감 이후 가산 +{int(donation_excess):,}원 (법 제24조)",
                     "근거": "법 제24조"})

    # ── 계산식 단계 (SPEC_export_workbook_c) ──────────────────────────────
    계산식_입력: list[dict] = [
        {"이름": "당기순이익", "값": net_income, "설명": "당기순이익(세무조정 전, 손실은 음수)"},
    ]
    if int(donation_excess) > 0:
        계산식_입력.append({"이름": "기부금한도초과", "값": int(donation_excess),
                             "설명": "기부금 한도초과액 (법 제24조)"})
    if int(donation_carryover_deduction) > 0:
        계산식_입력.append({"이름": "기부금이월공제", "값": int(donation_carryover_deduction),
                             "설명": "기부금 한도초과 이월액 손금산입"})

    # 항목은 가산(익금산입·손금불산입)·차감(손금산입·익금불산입)으로 나누어 번호 부여
    calc_items_add = [x for x in 정리 if not x.get("기부금") and x["방향"] == "가산" and x["금액"]]
    calc_items_sub = [x for x in 정리 if not x.get("기부금") and x["방향"] == "차감" and x["금액"]]
    for idx, item in enumerate(calc_items_add, 1):
        계산식_입력.append({"이름": f"항목{idx}", "값": item["금액"],
                             "설명": f"{item['항목']} — {item['종류']} ({item['조정']})"})
    가산_start = len(calc_items_add)
    for idx, item in enumerate(calc_items_sub, 1):
        계산식_입력.append({"이름": f"항목{가산_start + idx}", "값": item["금액"],
                             "설명": f"{item['항목']} — {item['종류']} ({item['조정']})"})

    add_refs = "+".join(f"항목{i}" for i in range(1, len(calc_items_add) + 1)) or "0"
    sub_refs = "+".join(f"항목{i}" for i in range(가산_start + 1, 가산_start + len(calc_items_sub) + 1)) or "0"

    각사_식 = "차가감소득금액"
    if int(donation_excess) > 0:
        각사_식 += "+기부금한도초과"
    if int(donation_carryover_deduction) > 0:
        각사_식 += "-기부금이월공제"

    계산식: list[dict] = [
        {"이름": "익금산입_손금불산입", "식": add_refs,
         "값": 익금산입, "설명": "익금산입·손금불산입 항목 합계"},
        {"이름": "손금산입_익금불산입", "식": sub_refs,
         "값": 손금산입, "설명": "손금산입·익금불산입 항목 합계"},
        {"이름": "차가감소득금액", "식": "당기순이익+익금산입_손금불산입-손금산입_익금불산입",
         "값": 차가감소득금액, "설명": "당기순이익 + 익금산입·손금불산입 − 손금산입·익금불산입"},
        {"이름": "각사업연도소득금액", "식": 각사_식,
         "값": 각사업연도소득금액, "설명": "차가감소득금액 + 기부금한도초과 − 이월공제"},
    ]

    return _ok({"차가감소득금액": 차가감소득금액, "각사업연도소득금액": 각사업연도소득금액,
                "익금산입_손금불산입": 익금산입, "손금산입_익금불산입": 손금산입,
                "세무조정": 세무조정},
               "법인세법 제18·19·21·23·24·25·28조 등",
               판단=판단,
               산식=f"당기순이익 {net_income:,} + 익금산입·손금불산입 {익금산입:,} − 손금산입·익금불산입 {손금산입:,} = 차가감 {차가감소득금액:,}원, + 기부금한도초과 {donation_excess:,} − 이월공제 {donation_carryover_deduction:,} = 각사업연도 {각사업연도소득금액:,}원",
               계산식_입력=계산식_입력, 계산식=계산식)

# ── 모든 도구 공통 — 정의되지 않은 최상위 인자 거부 ─────────────
# MCP SDK의 arg_model은 기본적으로 extra='ignore'라 모르는 키가 조용히 버려짐.
# 각 도구의 arg_model을 extra='forbid'로 재창출해 밸리데이션 단계에서 거부한다.
# (Tool.run은 validate_arguments → arg_model.model_validate → model_dump_one_level 순으로 args를 처리)
from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase
from pydantic import ConfigDict, Field, create_model

for _tool_name, _tool in list(mcp._tool_manager._tools.items()):
    _meta = _tool.fn_metadata
    _old_model = _meta.arg_model
    if _old_model is None:
        continue
    _new_fields = {}
    for _fname, _f in _old_model.model_fields.items():
        # FieldInfo를 그대로 재사용 — ge/le 등 유효성 제약 보존(필수 필드도 마찬가지)
        _new_fields[_fname] = (_f.annotation, _f)
    _new_model = create_model(
        f"{_old_model.__name__}_NoExtra",
        __base__=ArgModelBase,
        __config__=ConfigDict(extra='forbid'),
        **_new_fields,
    )
    _meta.arg_model = _new_model

# ── export_workbook: 계산 근거 엑셀 내보내기(본문은 tools_export.py) ────────────────
@mcp.tool(annotations=WRITES_FILE)
@_guard
def export_workbook(
    title: Annotated[str, Field(description="문서 제목 — 파일명 기본값")],
    calls: Annotated[list | str, Field(description="[{label, tool, args}] 1~30개 — JSON 문자열로 줘도 됨")],
    output_dir: Annotated[str, Field(description="내보낼 폴더 경로(기본: 현재 작업 폴더)")] = ".",
    filename: Annotated[str | None, Field(description="파일명 기본값(제목), 확장자 .xlsx 자동)")] = None,
    layout: Annotated[Literal["forms", "steps"], Field(description="'forms'(법정서식 틀 + 계산·입력가정·판단근거, 기본) 또는 'steps'(요약 + 계산 N)")] = "forms",
    company: Annotated[str, Field(description="법인명 또는 상호·성명(개인 세목) — 서식 머리에 표시, 기본 빈 문자열")] = "",
    period: Annotated[str, Field(description="사업연도 표기(예 '2025.01.01 ~ 2025.12.31', 기본 빈 문자열)")] = "",
    biz_no: Annotated[str, Field(description="사업자등록번호(서식 머리에 표시, 기본 빈 문자열)")] = "",
    review_notes: Annotated[list | str | None, Field(description="검토·확인 필요 사항 [{항목, 내용}] 또는 문장 목록(선택) — 자료 불일치, 가정, 확인할 서류, 판단이 갈리는 쟁점을 적으면 맨 앞 '요약' 시트에 실림. lang='en'이면 영문으로 적는다")] = None,
    lang: Annotated[Literal["ko", "en"], Field(description="표기 언어 — 'ko'(기본, 기존과 같음) 또는 'en'(English labels with the Korean original in parentheses and the statutory basis as English citations, for foreign readers)")] = "ko",
    scenarios: Annotated[list | str | None, Field(description="시나리오 시트(선택) — [{sheet, title, subtitle, heading, columns: [{call, heading}], notes: {줄 이름: 메모}, summary_note}]. columns의 call(label 또는 1부터 세는 순번)을 열로 나란히 놓고 오른쪽에 '근거 · 메모' 열을 둔다. 한 블록의 call은 같은 도구, sheet 이름이 같은 블록은 한 시트에 차례로. 주면 맨 앞에 요약(Summary)·입력·출처(Inputs) 시트가 함께 생김")] = None,
    sources: Annotated[list | str | None, Field(description="입력값 출처(선택) — [{call, arg, source, assumption, from_call, from_row, less}]. arg는 그 call의 입력 이름(예: amount), source는 문서명·조문, assumption=true면 가정으로 노랑 표시. 입력이 다른 call의 결과에서 온 값이면 from_call(그 call)·from_row(결과 줄 이름, 예: 원천징수세액)·less(차감할 금액, 선택)를 적어 수식으로 잇는다(값이 맞을 때만). '입력·출처(Inputs)' 시트의 출처 열에 실림")] = None,
    issues: Annotated[list | str | None, Field(description="쟁점 목록(선택) — [{no, issue, finding, risk, action}](국문 키 번호·쟁점·발견·위험도·조치도 됨). 적은 글을 그대로 '쟁점 목록(Issues Log)' 시트에 표로 싣는다 — 도구는 쟁점을 판단하지 않음")] = None,
    detail: Annotated[Literal["compact", "forms", "full"] | None, Field(description="뒤에 붙는 시트(선택, scenarios·sources·issues를 줄 때만 적용) — 'compact'(기본): 앞 시트 + '계산 상세(Calc detail)' 한 장, 'forms': compact + 신고 서식 시트, 'full': 서식·call별 '계산 N'·입력·가정·판단·근거 전부")] = None,
    labels: Annotated[dict | str | None, Field(description="라벨 치환 표(선택) — {시트에 찍힌 원래 키·라벨: 표시할 글}(JSON 문자열도 됨). 예: {\"약정_순액\": \"Agreed net amount\"}. lang='en'이면 '표시할 글 (원래 국문)'으로, 'ko'이면 표시할 글로 찍는다. 결과의 번역_없음에 나온 라벨에 영문을 붙일 때 쓴다 — 저장된 파일을 열어 고치지 않는다")] = None,
    extra_sheets: Annotated[list | str | None, Field(description="자유 형식 시트(선택) — 계산 도구 결과가 아닌 표(자체 재검산·추정·세금 밖 계산)를 그대로 시트로 붙인다: [{sheet, title, note, headers: [머리글…], rows: [[칸…]…], total, formats, source}]. 칸은 숫자·글·날짜(YYYY-MM-DD)·'='로 시작하는 수식·{from_call, from_row}(계산 도구 결과 링크). 틀은 고정 — 머리 행 4행, 첫 행 5행, 첫 열 A — 이라 수식은 같은 시트의 표 안 칸만 A1 꼴로 가리킨다(예: 둘째 행 셋째 열 = C6. 사칙·비교와 SUM·SUMIF·ROUND·ROUNDDOWN·ROUNDUP·IF·MIN·MAX·DATEDIF 같은 기본 함수 — 다른 시트·이름 참조나 계산되지 않는 수식은 입력 오류). total(합계 행)·formats(amount·number·percent·date·text·source)·source(표 아래 출처)는 선택. 시트 머리와 요약 범례에 '계산 도구의 검증을 거치지 않음'이 찍힌다")] = None,
    actions: Annotated[list | str | None, Field(description="조치·기한 목록(선택) — [{action, due, owner, basis}](국문 키 조치·기한·담당·근거도 됨). 적은 글을 그대로 요약(Summary) 시트의 '조치·기한' 표에 싣는다 — 도구는 조치나 기한을 만들지 않음")] = None,
    key_figures: Annotated[list | str | None, Field(description="요약(Summary) 시트 핵심 숫자 표의 줄(선택) — [{label, call, row, highlight, note}] 또는 [{label, sheet, cell, highlight, note}]. call(label 또는 순번)·row(결과 줄 이름, 예: 합계)는 계산 도구 결과, sheet·cell은 extra_sheets의 칸(예: B12). highlight=true면 굵게 + 노랑. 안 주면 시나리오 블록마다 권고 열(columns의 recommended=true, 없으면 첫 열)의 결과 줄을 한 줄씩 올린다")] = None,
) -> dict:
    """Builds Korean statutory return forms (법정서식 · 별지 서식) as an Excel (.xlsx) file — the filing forms with fixed box numbers and wording, amounts as live formulas — saved in output_dir with its absolute path in result '파일'. Not needed for a general workings workbook: build that yourself and run verify_workbook on the saved file.
    한국 법정서식(별지 서식) 엑셀을 만든다 — 칸 번호·문구가 정해진 신고 서식. 일반 계산 근거 통합 문서에는 쓰지 않아도 된다(계산 근거·보고용 Excel은 직접 짜고, 저장한 뒤 verify_workbook으로 금액 칸을 대조). 계산 도구 호출을 calls로 넘기면 서식 틀 시트(금액 칸은 수식)와 계산·입력·판단 근거 시트가 든 .xlsx를 output_dir에 저장하고 절대경로(결과.파일)를 돌려준다.
언제: 법인세·소득세·부가가치세·원천징수·상속세 및 증여세 신고 서식(별지 서식) 틀에 계산 결과를 채운 엑셀이 필요할 때, 세무조정 결과를 서식 칸 번호로 검토할 때. 계산 근거·보고용 통합 문서는 직접 짠 뒤 verify_workbook.
입력:
  title — 문서 제목(파일명 기본값). calls — [{label, tool, args}] 목록(1~30개). tool 이름이 없거나 'export_workbook'이면 오류(재귀 금지).
  output_dir — 저장할 폴더(기본: '.'). 없으면 오류. filename — 파일명(기본: title, .xlsx 자동). '/ \\ : * ? " < > |'는 '_'로 대체.
  layout — 'forms'(기본: 서식 틀 시트 + 계산 N + 입력·가정 + 판단·근거) 또는 'steps'(요약 + 계산 N + 입력·가정 + 판단·근거).
  company·period·biz_no — 서식 머리에 적는 법인명(상호·성명)·사업연도 표기·사업자등록번호(기본 '').
  review_notes — 검토·확인 필요 사항 [{항목, 내용}](선택). 맨 앞 '요약' 시트에 실림.
  lang — 'ko'(기본) 또는 'en'(English view for foreign readers): 시트 이름·요약 시트 라벨·표 머리글·결과 키를 'English (국문)'으로(예: 'Tax base (과세표준)'), 근거 조문은 영문 인용으로 적는다.
    번역표는 docs/glossary_ko_en.md이고 없는 국문 라벨은 그대로 두어 결과.번역_없음에 모은다(번역을 지어내지 않음 — 영문을 붙이려면 labels에 넣어 다시 호출). 법정서식 틀 시트는 한국어 신고 서식 그대로이고
    요약 시트에 시트마다 한 줄 영문 안내가 붙는다. 도구가 돌려준 문장은 번역하지 않는다. With lang='en', write review_notes and other texts you pass in English.
  '요약' 시트(layout='forms'): 세액 요약(소득금액 집계·산출세액 call이 있을 때), 세무조정 항목별 근거와 계산 시트, call별 주요 값, 검토·확인 필요 사항.
  시트 규칙: '계산 N'은 N번째 call(오류 call 포함, call마다 한 장). 같은 도구를 여러 번 부르면 신고서 한 부에 한 장인
    서식(별지3·15·34, 부가 별지19 등)은 마지막 call이 본 시트, 앞선 call은 '<시트> (호출 N)' 시트. 자산·거래·소득자마다 한 장인
    서식(별지20·별지84·증여 별지10·원천 별지23 등)은 첫 call이 본 시트, 다음 call은 '<시트> (2)'·'(3)'. 여러 call을 한 장의 행·합계로
    모으는 줄(부가 신고서 (4) 간주공급·(8) 대손세액 가감·(29) 가산세액, 별지25 부동산임대)은 한 장. 서식 칸은 그 값을 만든 call에서 채운다.
  선택: 표준 틀의 계산 근거가 필요할 때 — scenarios(call을 열로 나란히 놓는 시나리오 시트)·sources(입력 출처, from_call·from_row·less로 호출 사이 부족분·차액을 수식으로 연결)·issues(쟁점 목록)·
    actions(조치·기한)·key_figures(요약 시트 핵심 숫자)·extra_sheets(도구 계산이 아닌 표 — 틀 고정: 4행 머리글, 5행부터, 첫 열 A, 수식은 같은 시트의 표 안 칸만, '계산 도구의 검증을 거치지 않음' 표시)·
    labels({원래 키·라벨: 표시할 글})·detail(뒤 시트 — compact 기본: '계산 상세' 한 장 / forms: + 신고 서식 / full: 전부). 하나라도 주면 맨 앞에 요약·입력·출처·시나리오 시트가 생기고(다 없으면 기존 출력 그대로),
    꼴은 각 입력의 설명에 있다. 맞지 않는 입력은 오류나 warnings로 알려 준다. 이런 통합 문서는 직접 짜는 쪽이 기본이다 — 읽는 사람에게 필요한 줄만 고를 수 있다.

결과:
  결과.파일 — 저장한 .xlsx 파일의 절대경로(output_dir 안, 같은 이름이 있으면 ' (2)'를 붙임). 수식 칸에 계산 값도 함께 저장해 휴대폰·미리보기에서도 값이 보임(Excel은 열 때 수식으로 다시 계산).
    Re-saving the file with openpyxl or similar drops those stored values — 파일을 다시 저장하면 그 값이 지워지므로 고칠 것은 입력으로 넘겨 다시 호출하거나 verify_workbook으로 값을 다시 채운다(결과.파일_안내).
  결과.시트 — 시트 이름 목록. 결과.call_수 — calls 길이. 결과.오류_call — 오류 발생한 call의 label 목록. 계산 값을 쓰지 못한 칸이 있으면 warnings.
  선택 입력을 줬을 때만: 결과.통합_시트·결과.detail·결과.시트_안내(뒤 시트 구성)·결과.서식_안내(compact에서 서식이 있을 때 — 이 두 안내는 시트에 찍지 않고 결과로만),
    결과.자유_시트·결과.자유_시트_안내(extra_sheets), 결과.labels_적용(labels).
  lang='en'일 때만: 결과.lang, 결과.번역_라벨_수, 결과.번역_없음(국문 그대로 찍힌 라벨·근거 구절·법령명), 결과.번역_없음_안내.
  lang='en'이면 결과 JSON의 키도 영어 — result.file·result.sheets·result.call_count·result.failed_calls·result.untranslated·result.file_note, basis(위 결과.* 이름과 같은 뜻).
  근거 — '계산 도구 결과 정리(세무 자문 아님)'."""
    out = _export_workbook_impl(title, calls, output_dir, filename, layout, company, period, biz_no, review_notes, lang,
                                scenarios, sources, issues, detail, labels, extra_sheets, actions, key_figures)
    return _english_result(out) if lang == "en" else out     # 0.59.1: lang='en'이면 결과 키·고정 문구도 영어


# ── verify_workbook: 직접 만든 통합 문서의 금액 칸을 계산 도구 결과와 대조(본문은 workbook_verify.py) ────────
@mcp.tool(annotations=WRITES_FILE)
@_guard
def verify_workbook(
    path: Annotated[str, Field(description="대조할 통합 문서(.xlsx)의 절대 경로 — 원본은 고치지 않음")],
    checks: Annotated[list | str | None, Field(description="대조 목록 [{cell, call, key, tolerance, label}] 0~200개(JSON 문자열도 됨). cell은 \"시트!칸\"(예: \"Q3!B9\", \"'Tax calc'!C12\") 또는 정의된 이름. call은 그 금액을 낸 계산 도구 결과의 호출_id(예: \"c7\") — 호출_id 대신 tool·args(계산 도구 이름과 입력)를 적어도 됨. key는 결과에서 대조할 키(예: 원천징수세액, 점 경로 역산.과세표준) — 생략하면 그 결과의 숫자 값 가운데 칸 값과 같은 키를 찾음. call·tool을 다 빼고 칸만 적으면 보관된 모든 호출 결과에서 같은 값을 찾음(자동). tolerance는 허용 차이(원, 기본 0), label은 표에 적을 항목 이름(없으면 칸 왼쪽 글)")] = None,
    annotate: Annotated[bool, Field(description="true(기본)면 대조 결과 시트('검산', lang='en'이면 'Tool check') 한 장을 붙인 사본을 저장. false면 대조 결과만 돌려줌")] = True,
    output_dir: Annotated[str | None, Field(description="사본을 저장할 폴더(기본: path와 같은 폴더)")] = None,
    filename: Annotated[str | None, Field(description="사본 파일명(기본: 원본 이름 + '_verified', 확장자 .xlsx 자동). 같은 이름이 있으면 ' (2)'를 붙임")] = None,
    lang: Annotated[Literal["ko", "en"], Field(description="대조 결과 시트의 표기 언어 — 'ko'(기본) 또는 'en'. 'en'이면 결과 키는 용어집으로 'Tax base (과세표준)', 근거 조문은 영문 인용('Corporate Tax Act (법인세법) Art. 98(1)6')으로 적고, 용어집에 없는 키·구절은 국문 그대로 두고 결과.번역_없음에 올림")] = "ko",
    labels: Annotated[dict | str | None, Field(description="대조 결과 시트의 결과 키·근거 구절 표기를 바꾸는 표 {원래 키 또는 근거 구절: 표시할 글}(JSON 문자열도 됨). lang='en'에서 결과.번역_없음에 나온 것을 영문으로 넣어 다시 호출. 도구는 글을 지어내지 않고 표에 있는 글만 씀")] = None,
    auto: Annotated[bool, Field(description="true면 통합 문서의 금액 칸 전체(checks에 적은 칸 제외)를 보관된 계산 도구 호출 결과의 값과 맞춰 봄 — 값이 같은 칸을 '자동(값 일치)'으로 따로 표시하고 셈(같은 숫자가 우연히 일치할 수 있음). checks 없이 auto만 줘도 됨. 기본 false")] = False,
) -> dict:
    """After saving an Excel workbook (.xlsx file or spreadsheet — workings or a report) you built yourself, call this tool (직접 만든 엑셀 검산): it checks the amount cells against calculation tool results and adds one check sheet named 'Tool check'. Point each cell at a call by the call id that every calculation result carries, 호출_id (checks=[{cell, call}]) — no need to repeat tool and args — or pass auto=true to match every amount cell against the calls made so far.
    직접 만든 Excel을 저장한 뒤 이 도구를 부른다 — 금액 칸을 계산 도구 결과와 대조해 검산 시트 한 장을 붙인다. 계산 도구 결과마다 붙는 호출_id를 checks의 call에 적으면 되고(tool·args를 다시 적지 않음), 일치·불일치(두 값과 차이)와 '대조 안 한 금액'(어떤 대조에도 걸리지 않고 대조된 칸과 수식으로 이어지지도 않는 금액 칸)을 돌려준다. 원인을 판단하지 않는다.
언제: 계산 근거·보고용 통합 문서를 직접 만들어 저장한 뒤 반드시, export_workbook이 만든 파일을 다른 프로그램으로 다시 저장해 계산값이 지워졌을 때, 받은 엑셀의 세액이 계산 도구 결과와 맞는지 볼 때.
입력:
  path — 통합 문서(.xlsx) 절대 경로. 원본은 고치지 않는다.
  checks — [{cell, call, key, tolerance, label}]. 금액 칸마다 하나씩 — 시나리오마다 그 시나리오를 계산한 호출의 호출_id로.
    예(지어낸 값): {cell: "배당!C9", call: "c7"} — c7 결과의 숫자 값 가운데 칸 값과 같은 키를 찾아 대조(같은 값의 키가 여럿이면 모두 적고, 없으면 불일치로 가장 가까운 키와 차이).
    {cell: "배당!C9", call: "c7", key: "원천징수세액"} — 키를 정해 대조. 호출_id 기록이 없으면(서버를 다시 시작함, 오래된 호출) 그 줄만 '도구 호출 기록 없음 — tool+args로 다시'.
    {cell: "배당!C9", tool: "nonresident_withholding", args: {…}, key: "원천징수세액"} — 호출_id 없이: 도구를 지금 호출해 대조(같은 tool + args는 한 번만 계산).
    {cell: "배당!C9"} — 칸만: 보관된 모든 호출 결과에서 같은 값을 찾음(자동). 값이 같은 호출이 여럿이면 후보로 나열.
  auto — true면 금액 칸 전체(값 1,000 이상, 날짜·비율·다른 칸을 그대로 가리키는 링크 제외)를 보관된 호출 결과와 맞춰 본다. 자동으로 맞춘 줄은 방식이 '자동(값 일치)'이고
    요약의 자동_일치로 따로 센다 — 같은 숫자가 우연히 일치할 수 있으므로 중요한 칸은 call로 명시한다. 입력을 그대로 되돌려준 값은 자동 대조에서 뺀다.
  annotate — true(기본): 사본에 '검산'(Tool check) 시트 한 장 — 한 줄 요약, 대조 표(칸·항목·통합 문서 값·도구 값·판정·근거 번호, 차이 열은 불일치가 있을 때만), 근거(번호마다 한 번),
    대조 안 한 금액(시트마다 한 줄과 대표 칸 — 전체 목록은 결과.대조_안_한_금액), 부가 점검(문제가 있을 때만). 원래 시트는 그대로이고 사본의 모든 수식 칸에 값을 채운다 — 휴대폰·미리보기에서도 보인다.
  output_dir·filename — 사본 위치(기본: 원본 폴더, '<원본 이름>_verified.xlsx'). lang — 'ko'(기본)·'en'(결과 키는 용어집으로 'Tax base (과세표준)', 근거는 영문 인용. 용어집에 없는 것은 국문 그대로).
  labels — {원래 키 또는 근거 구절: 표시할 글}. 결과.번역_없음에 나온 것을 영문으로 넣어 다시 호출하면 그 글로 적는다.
결과:
  결과.요약 — {대조, 일치, 불일치, 읽지_못함, 도구_오류, 자동_일치, 자동_불일치, 대조_안_한_금액}. 대조~도구_오류는 명시 대조(call·tool을 적은 줄), 자동_*은 값으로 찾은 줄.
  결과.대조 — 전체 대조 줄 [{칸, 항목, 방식('명시'·'자동(값 일치)'), 도구, 호출, 키, 통합_문서_값, 도구_값, 차이, 판정, 근거, 후보}]. 결과.불일치 — 그 가운데 불일치 줄.
  결과.대조_안_한_금액 — [{시트, 칸, 항목, 값}]: 계산 도구 대조를 거치지 않은 금액(사용자에게 밝힐 것). 결과.대조_안_한_금액_시트별 — {시트: 칸 수}. 대조를 거친 것으로 보는 칸은 일치한 칸,
    그 칸의 수식이 가리키는 칸, 입력 숫자, 그런 칸들의 링크·합·차. 그 밖의 수식 칸 가운데 값이 1,000 이상인 칸(날짜·비율 서식 제외)이 여기에 온다.
  결과.부가_점검 — 저장된 값이 없는 수식 칸 수, 저장된 값과 다시 계산한 값이 다른 칸, 원 미만 소수가 남은 금액 칸, 오류 칸, 수식 열에 직접 적은 숫자, 값을 계산하지 못한 수식 칸.
  결과.사본 — 대조 결과 시트를 붙인 사본의 절대경로(annotate=true). 결과.다음 — 다음에 할 일 한 줄. 한계 — 금액 판정 기준, 수식 모양으로 정하는 범위, 호출_id 보관 범위, 자동 대조의 우연 일치.
  lang='en'일 때만(사본을 만들었을 때): 결과.lang, 결과.번역_없음, 결과.번역_없음_안내. labels를 줬을 때: 결과.labels_적용, 시트에 없는 키는 warnings.
  lang='en'이면 결과 JSON의 키도 영어 — result.summary{checked, matched, mismatched, unreadable, tool_errors, auto_matched, auto_mismatched, unchecked_amounts}·result.checks[{cell, item, method, tool, call, key, workbook_value, tool_value, difference, verdict, basis}]·result.mismatches·result.unchecked_amounts·result.copy·result.next_step, basis·limits.
  근거 — '통합 문서의 칸 값과 계산 도구 결과 대조(세무 자문 아님)'."""
    from .workbook_verify import verify_workbook_impl
    out = verify_workbook_impl(path, checks, annotate, output_dir, filename, lang, labels, auto, log=(call_record, call_records))
    return _english_result(out) if lang == "en" else out     # 0.59.1: lang='en'이면 결과 키·고정 문구도 영어


# ── 국세 우선권에 따른 매각대금 배분(국세기본법 제35조·제36조) ──────────────────────
@mcp.tool(annotations=CALC)
@_guard
def tax_priority_distribution(
    sale_amount: Annotated[int, Field(description="매각대금(원) — 경매 매각대금 또는 공매 매각금액", ge=0)],
    sale_date: Annotated[str, Field(description="매각결정일·매각허가결정일 YYYY-MM-DD(2016-01-01~2026-12-31) — 2023.4.1.·2024.1.1. 개정 적용을 이 날짜로 판정")],
    claims: Annotated[list, Field(description=(
        "배분 받을 채권 목록. 각 항목 {종류, 금액, 이름?, ...}. 종류: 소액임차보증금(최우선변제 일정액) | 최우선임금채권(최종 3개월 임금·재해보상금·최종 3년 퇴직금) | "
        "당해세(세목=상속세·증여세·종합부동산세, 그 재산에 부과된 국세) | 국세 | 지방세(당해세=True면 세목=재산세·자동차세·지역자원시설세·지방교육세) | "
        "저당권 | 근저당권 | 전세권 | 질권 | 가등기담보 | 확정일자임차보증금 | 일반임금채권 | 일반채권. "
        "조세: 법정기일 YYYY-MM-DD(또는 확정방식=신고|고지|원천징수|인지세|제2차납세의무|양도담보|압류후확정 + 기준일), 압류일?(압류한 조세). "
        "담보: 설정일(확정일자 임차인은 대항요건·확정일자를 모두 갖춘 날), 순위?(같은 날 설정 시 접수 순서), 양도전_설정?(True=현 소유자 취득 전 설정, 제1항제3호의2). "
        "일반채권: 가압류일?. 금액은 배분 요구액(원)."))],
    execution_cost: Annotated[int, Field(description="집행비용(원) — 강제집행·경매·공매 절차 비용(국세기본법 제35조제1항제2호)", ge=0)] = 0,
    property_type: Annotated[Literal["주택", "상가건물", "기타"], Field(description="매각 재산 종류 — 소액임차 2분의 1 한도·주택 임차인 당해세 특례(제35조제7항) 판정용")] = "기타",
    prior_owner: Annotated[dict | None, Field(description=(
        "양도전_설정 담보가 있고 2023.4.1. 이후 매각일 때만: 직전 보유자 체납 정보 {체납: [{금액, 법정기일}], 보유전_전세권등: true 또는 false, 최초설정일?} "
        "또는 계산된 한도 {한도: 원}(시행령 제18조제3항)"))] = None) -> dict:
    """Priority of national taxes in auction proceeds distribution vs secured and wage claims (국세 우선권).
    국세 우선권에 따른 매각대금 배분 순서·금액(경매·공매, 국세기본법 제35조·제36조). 언제: 체납자 재산이 경매·공매로 매각될 때 집행비용 → 최우선변제 → 당해세 → 법정기일과 담보 설정일 비교 → 임금 → 그 밖의 조세 → 일반채권 순으로 누가 얼마를 받는지 계산할 때.
    입력: 매각대금 → sale_amount, 매각(허가)결정일 → sale_date, 채권 목록 → claims, 집행비용 → execution_cost, 재산 종류 → property_type, 직전 보유자 체납(양도된 재산) → prior_owner.
    지원 연도: 2016.1.1.~2026.12.31. 매각결정분. 2023.4.1. 이후 매각결정분은 제1항제3호의2(양도 전 설정 담보 > 현 소유자 국세, 직전 보유자 체납액 한도 안 국세는 우선)·제3항 후단(3호의2 재산은 종부세만 당해세 우선)·제7항(주택 임차인 당해세 순위 대신 변제), 2024.1.1. 이후는 한도 안 국세를 법정기일이 설정일보다 빠른 것으로 한정. 지방세 당해세·법정기일 비교(지방세기본법 제71조), 국세·지방세 상호간 압류선착(제36조·지방세기본법 제73조, 압류 없으면 동순위 안분).
    지원하지 않음(입력 확인 필요로 반환): 가압류채권과 후순위 담보권 안분·흡수배당, 담보권 사이 순환관계, 공과금, 납세담보(제37조), 3호·3호의2 담보 혼재·3호의2 담보 둘 이상, 일반임금채권과 전세권·확정일자 임차권의 순위, 제35조제7항 대상 임차인 둘 이상. 소액임차 일정액·최우선임금 범위는 계산된 금액을 넣는다(2분의 1 한도만 적용).
    결과: 채권별 배분액·미배분액·단계별 근거, 배분 순서, 잔여(소유자 몫), 판단(적용한 개정·특례), 적용표."""
    try:
        return TP.distribute(sale_amount, execution_cost, sale_date, property_type, claims, prior_owner)
    except TP.입력확인 as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": e.문제, **e.extra}


# ── 도구 찾기 ──────────────────────────────────────────────────────────────
# 도구가 많아 목록만 보고는 맞는 도구를 놓치기 쉽다(10/28 점검: 있는 도구를 "없다"고 판단한 사례 3건).
# 사용자가 쓰는 말 → 도구. 별칭은 설명문에 없는 일상 표현·옛 용어·실무 용어를 잇는다.

# ── 주식등 양도소득: 대주주 판정·세율 (소득세법 제94조①3호·제104조①11호·12호, 시행령 제157조·제167조의8) ─────────
@mcp.tool(annotations=CALC)
@_guard
def stock_major_shareholder(transfer_date: Annotated[str, Field(description="양도일 YYYY-MM-DD(2016-01-01 ~ 2026-12-31) — 요건은 양도일 구간별로 다름")],
                            market: Annotated[str, Field(description="시장 — 코스피|코스닥|코넥스|비상장|K-OTC. 평소 말(유가증권·KOSDAQ·장외 등)도 됨")],
                            own_ratio: Annotated[float | None, Field(description="직전 사업연도 종료일 현재 본인 지분율 — 0~1 비율(0.015) 또는 %(1.5). 모르면 own_mcap만", ge=0)] = None,
                            own_mcap: Annotated[int | None, Field(description="직전 사업연도 종료일 현재 본인 보유 주식 시가총액(원) — 상장은 그날 최종시세가액 × 주식 수, 비상장은 상증법 평가액", ge=0)] = None,
                            related_ratio: Annotated[float | None, Field(description="특수관계인(기타주주) 지분율 합계 — 본인 제외. 구간에 따라 합산 여부·범위가 다르므로 아는 대로 넣으면 도구가 판단", ge=0)] = None,
                            related_mcap: Annotated[int | None, Field(description="특수관계인 보유 시가총액 합계(원), 본인 제외", ge=0)] = None,
                            is_max_group: Annotated[bool | None, Field(description="주주 1인과 특수관계인의 지분 합계가 그 법인 주주 중 최대인지(최대주주군). 2023.1.1.~ 양도분은 이것이 True일 때만 합산. 모르면 비움")] = None,
                            venture: Annotated[bool, Field(description="비상장·K-OTC만: 벤처기업 주식이면 True(시가총액 기준 40억)")] = False,
                            is_corporation: Annotated[bool, Field(description="주주가 법인이면 True(2025.2.28.~ 대주주 판정 대상 아님)")] = False,
                            post_acquisition_ratio: Annotated[float | None, Field(description="직전 사업연도 종료일 뒤 양도일 전에 주식을 더 취득했으면 취득 후 지분율(0~1 또는 %) — 지분율 기준에 이르면 취득일 이후 대주주(영 제157조제9항, 시가총액 기준은 적용 안 됨)", ge=0)] = None,
                            total_shares: Annotated[int | None, Field(description="주주 명부로 계산할 때: 직전 사업연도 종료일 현재 해당 법인 주식등 합계(보통주·우선주·자기주식 포함, 신주인수권증권·출자지분 포함). 이걸 주면 own_ratio 대신 명부에서 지분율을 계산", ge=1)] = None,
                            own_shares: Annotated[int | None, Field(description="명부: 본인 보유 주식 수(직전 사업연도 종료일 현재)", ge=0)] = None,
                            holders: Annotated[list | None, Field(description="명부: 다른 주주 [{이름, 관계, 주식수}] — 관계는 평소 말(배우자·아들·형·사촌·처남·장인·사위 …, '혈족 4촌'·'인척 3촌', 경영지배 관계 법인은 '경영지배'). 합산 여부·범위는 양도일 구간·최대주주군 여부로 도구가 판단해 주주별로 보여줌")] = None,
                            price: Annotated[float | None, Field(description="명부: 1주당 가액(원) — 상장은 직전 사업연도 종료일 최종시세가액, 비상장은 소득세법 시행령 제165조제4항 기준시가(stock_basis_income_tax). 없으면 시가총액 기준은 판정하지 않음", ge=0)] = None,
                            lent_shares: Annotated[int, Field(description="명부: 본인이 대여 중인 주식 수(반환받는 조건) — 대여자 소유로 봄(영 제157조제7항)", ge=0)] = 0,
                            pef_shares: Annotated[int, Field(description="명부: 사모집합투자기구를 통해 보유한 주식 중 본인 투자비율로 안분한 주식 수(영 제157조제8항)", ge=0)] = 0) -> dict:
    """Major shareholder test for stock capital gains tax by holding ratio and market value (대주주 판정).
    주식 양도소득세 대주주 판정 — 양도일·시장·직전 사업연도 종료일 현재 지분율·시가총액으로 대주주 여부(소득세법 시행령 제157조·제167조의8, 2016~2026 구간별 기준: 코스피 1%/25억→15억→10억→50억 등)와 특수관계인 합산 방식을 판정한다. 주주 명부(total_shares·own_shares·holders·price)를 주면 지분율·시가총액과 주주별 합산 여부("처남은 2023년부터 인척 2촌이라 최대주주군일 때만 합산" 등)까지 도구가 계산한다.
    언제: "나 대주주야?", 주식 양도세 세율·과세 여부를 정하기 전에. 결과의 판정(대주주/아님/확인 필요)을 stock_capital_gains_tax의 major_shareholder에 넣는다.
    입력: 양도일 → transfer_date, 시장 → market, 본인 지분율·시가총액 → own_ratio·own_mcap, 특수관계인 합계 → related_ratio·related_mcap, 최대주주군 여부 → is_max_group, 벤처 → venture.
    결과: 판정·이유·적용 기준(지분율·시가총액)·합산 방식, 판단(기준일·시가 산정·확인 필요), 근거(시행령 조항·개정령·시행일). 시가총액은 사용자가 계산해 넣는다(도구가 시세를 조회하지 않음)."""
    return ST.major_shareholder(transfer_date, market, own_ratio=own_ratio, own_mcap=own_mcap, related_ratio=related_ratio, related_mcap=related_mcap,
                                is_max_group=is_max_group, venture=venture, is_corporation=is_corporation, post_acquisition_ratio=post_acquisition_ratio,
                                total_shares=total_shares, own_shares=own_shares, holders=holders, price=price, lent_shares=lent_shares, pef_shares=pef_shares)


@mcp.tool(annotations=CALC)
@_guard
def stock_capital_gains_tax(transfer_date: Annotated[str, Field(description="양도일 YYYY-MM-DD(2016-01-01 ~ 2026-12-31)")],
                            market: Annotated[str, Field(description="시장 — 코스피|코스닥|코넥스|비상장|K-OTC|국외. 평소 말도 됨")],
                            major_shareholder: Annotated[bool | None, Field(description="대주주 여부(stock_major_shareholder 판정값). 국외주식은 불필요")] = None,
                            sme: Annotated[bool | None, Field(description="발행법인이 중소기업인지(중소기업기본법 제2조, 판정 기준일은 결과 판단에 표시)")] = None,
                            mid_sized: Annotated[bool, Field(description="K-OTC만: 중견기업이면 True(소액주주 과세 제외 판정용)")] = False,
                            otc_trade: Annotated[bool, Field(description="상장주식을 증권시장 밖(장외)에서 양도했으면 True — 대주주가 아니어도 과세")] = False,
                            transfer_price: Annotated[int | None, Field(description="양도가액(원)", ge=0)] = None,
                            acquisition_price: Annotated[int | None, Field(description="취득가액(원, 취득 수수료 포함)", ge=0)] = None,
                            expenses: Annotated[int, Field(description="양도 시 필요경비(증권거래세·수수료 등, 원)", ge=0)] = 0,
                            gain: Annotated[int | None, Field(description="양도차익(원)을 이미 알면 가액 대신 이것만")] = None,
                            acquisition_date: Annotated[str, Field(description="취득일 YYYY-MM-DD — 대주주이고 중소기업이 아니면 필요(1년 미만 보유 30%)")] = "",
                            prior_basic_deduction: Annotated[int, Field(description="같은 해 주식등 양도에서 이미 쓴 기본공제(원, 연 250만원 한도)", ge=0)] = 0) -> dict:
    """Stock capital gains tax on shares: taxability, basic deduction, rates (주식 양도소득세).
    주식등 양도소득세 — 과세 대상 여부(상장주식은 대주주 양도·장외 양도만, K-OTC 중소·중견 소액주주 제외), 양도차익 → 기본공제(연 250만원) → 과세표준 → 세율(대주주 20%·3억 초과 25%, 1년 미만 비중소 30%, 소액주주 중소 10%·그 밖 20%, 국외 10%/20%; 연도별) → 산출세액·지방소득세·예정신고기한(반기 말일+2개월).
    언제: 주식을 팔았을 때 세금이 얼마인지, 과세 대상인지 물을 때. 대주주 여부는 먼저 stock_major_shareholder로 판정한다.
    입력: 양도일 → transfer_date, 시장 → market, 대주주 → major_shareholder, 중소기업 → sme, 양도가액·취득가액·필요경비 → transfer_price·acquisition_price·expenses(또는 gain), 취득일 → acquisition_date.
    지원하지 않음: 2019 이전 국외주식(제118조의2), 파생상품, 상장주식 장내 소액주주(과세 대상 아님으로 답함), 양도차손 통산 계산.
    결과: 과세대상·양도차익·기본공제·과세표준·적용세율·산출세액·지방소득세·예정신고기한, 세율 후보(경합 시 큰 세액), 판단, 근거."""
    return ST.stock_gains_tax(transfer_date, market, major_shareholder=major_shareholder, sme=sme, mid_sized=mid_sized, otc_trade=otc_trade,
                              transfer_price=transfer_price, acquisition_price=acquisition_price, expenses=expenses, gain=gain,
                              acquisition_date=acquisition_date, prior_basic_deduction=prior_basic_deduction)



@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True))
@_guard
def stock_price_lookup(ticker: Annotated[str, Field(description="6자리 종목코드(예: 005930). 종목명은 받지 않음")],
                       day: Annotated[str, Field(description="기준일 YYYY-MM-DD — close면 그날(휴장이면 직전 거래일) 종가, avg_2m이면 평가기준일")],
                       mode: Annotated[Literal["close", "avg_2m"], Field(description="close: 최종시세가액(양도세 대주주 시가총액용, 직전 사업연도 종료일) / avg_2m: 평가기준일 전후 각 2개월 종가 평균(상속·증여 시가)")] = "close") -> dict:
    """Listed stock price lookup from KRX for year-end value or gift tax valuation (상장주식 시세).
    상장주식 시세 조회 — KRX 정보데이터시스템(pykrx)에서 종가를 가져와 (1) 직전 사업연도 종료일 최종시세가액(소득세법 시행령 제157조제4항제1호, 휴장이면 직전거래일) 또는 (2) 상속·증여 평가 시가(평가기준일 전후 2개월 종가 평균, 상증법 제63조제1항제1호가목)를 돌려준다.
    언제: 대주주 판정(stock_major_shareholder의 price·own_mcap)이나 상속·증여 주식 평가에 넣을 가액이 필요할 때.
    입력: 종목코드 → ticker, 기준일 → day, 용도 → mode(close|avg_2m).
    주의: 이 도구만 외부(KRX)로 조회하며 보내는 정보는 종목코드·날짜뿐. pykrx가 없으면 설치 안내를 돌려줌(pip install 'korean-tax-calc-mcp[stock]'). pykrx의 'KRX 로그인 실패' 경고는 종가 조회와 무관(로그인 불필요). 비상장주식은 상증법 보충적 평가 도구로.
    결과: 종가 또는 2개월 평균·거래일수·기간, 판단(직전거래일 사용 여부·기간 조정 확인 필요), 근거."""
    return SP.stock_price(ticker, day, mode=mode)



@mcp.tool(annotations=CALC)
@_guard
def unlisted_stock_valuation(valuation_date: Annotated[str, Field(description="평가기준일(상속개시일·증여일) YYYY-MM-DD, 2016~2026")],
                             shares: Annotated[int, Field(description="평가기준일 현재 발행주식총수", ge=1)],
                             incomes: Annotated[list | None, Field(description="최근 3개 사업연도 [{사업연도, 순손익액 | 각사업연도소득 + 가산:{…} + 차감:{…} | calls:[{tool, args}](세무조정 계산기 호출을 주면 서버가 실행해 각사업연도소득·가산·차감을 채움), 주식수?}] — 1년 전부터. 순손익액을 바로 알면 숫자만, 세무조정계산서에서 뽑으면 각사업연도소득과 가감 항목으로(영 제56조제4항, 도구가 산출 과정을 보여줌). 사업 개시 3년 미만이면 생략 가능")] = None,
                             net_asset: Annotated[int | dict | None, Field(description="평가기준일 현재 순자산가액(원), 또는 재무상태표 항목형 {자산_장부가액, 자산_평가차액?(상증법 평가액−장부가액), 부채_장부가액, 자산_가산:{지급받을 권리…}, 자산_차감:{선급비용, 영업권…}, 부채_가산:{미지급 법인세, 확정 배당, 퇴직급여추계액…}, 부채_차감:{충당금, 준비금…}} — 영 제55조·규칙 제17조의2 가감을 도구가 적용하고 산출 과정을 보여줌")] = None,
                             equity: Annotated[int | None, Field(description="영업권 계산용 평가기준일 자기자본(원). goodwill을 직접 주면 불필요")] = None,
                             goodwill: Annotated[int | None, Field(description="영업권 평가액(원)을 이미 알면 직접")] = None,
                             real_estate_ratio: Annotated[float | None, Field(description="자산총액 중 부동산·부동산권리 비율(0~1) — 0.5 이상이면 2:3 가중, 0.8 이상이면 순자산가치만(2018.2.13.~)")] = None,
                             stock_asset_ratio: Annotated[float | None, Field(description="자산총액 중 주식등 비율(0~1) — 0.8 이상이면 순자산가치만(2017.2.7.~)")] = None,
                             business_start: Annotated[str, Field(description="사업개시일 YYYY-MM-DD(개시 후 3년 미만 판정용)")] = "",
                             status: Annotated[str, Field(description="청산|휴폐업|존속3년(정관 존속기한 3년 이내) 해당 시")] = "",
                             is_max_shareholder: Annotated[bool, Field(description="평가 대상 주식이 최대주주등 보유분이면 True(할증)")] = False,
                             ratio_over_50: Annotated[bool | None, Field(description="2019.12.31.까지: 최대주주등 지분이 50% 초과면 True(30%), 아니면 False(20%)")] = None,
                             sme: Annotated[bool | None, Field(description="중소기업 여부(할증 제외 판정) — 최대주주면 필수")] = None,
                             mid_sized: Annotated[bool, Field(description="중견기업(직전 3개 사업연도 매출액 평균 5천억 미만)이면 True — 2023.1.1.~ 할증 제외")] = False,
                             premium_exclusion: Annotated[str | None, Field(description="할증 제외 사유가 있으면 적음(3년 연속 결손·전부 매각·사업개시 3년 내 영업이익 0 이하·청산 확정·명의신탁 등, 영 제53조제8항)")] = None,
                             capital_changes: Annotated[list | None, Field(description="평가기준일 전 3년 내 유상증자·감자 [{일자, 구분:'증자'|'감자', 주식수, 1주당금액}] — 각 연도 순손익액 가산·차감(영 제56조제5항)과 환산주식수(규칙 제17조의3제5항)를 도구가 계산")] = None,
                             estimated_profit: Annotated[dict | None, Field(description="추정이익으로 평가하려면 {1주당추정이익평균(둘 이상 평가기관 산출 평균), 사유(자산수증이익|합병|분할|업종 변경|휴업|처분손익|매출 3년 미만|고시), 신고기한, 신고일, 산정기준일, 평가서작성일} — 영 제56조제2항 요건 4개를 판정해 충족 시 3년 가중평균 대신 적용")] = None,
                             assets: Annotated[list | None, Field(description="자산별 평가로 평가차액을 만들려면 [{종류(토지|건물|주택|상장주식|비상장주식|예금|채권|매출채권|기타), 명칭?, 장부가액, 시가?|기준시가?|평가액?, 하한 예외?}] — 평가액>시가>기준시가>장부가액 순으로 고르고, 장부가액보다 낮으면 장부가액(영 제55조제1항), 합계를 자산_평가차액에 더함")] = None,
                             kind: Annotated[Literal["상속", "증여"], Field(description="상속·증여 구분(추정이익 요건 4호 연도 판정용)")] = "증여") -> dict:
    """Unlisted stock valuation for inheritance and gift tax: net income and net asset value (비상장주식 평가).
    비상장주식 상속·증여 평가(상증법 보충적 평가) — 순손익가치(3년 가중평균 3:2:1 ÷ 10%)와 순자산가치((순자산+영업권) ÷ 주식수)를 3:2(부동산 과다 2:3)로 가중평균, 하한 순자산가치×80%(2017.4~2018.3 70%), 순자산가치만 평가하는 사유(청산·개시 3년 미만·휴폐업·부동산 80%·주식 80%·존속 3년, 구간별), 최대주주 할증(2019까지 20/30%·중소 0, 2020~ 20%·중소 제외, 2023~ 중견 제외)까지 2016~2026 구간별로 계산한다.
    언제: 비상장주식을 상속·증여받았을 때 1주당 평가액, 또는 비상장법인 지분의 상증법 가액이 필요할 때. 양도세 대주주 시가총액·기준시가는 산식이 달라 stock_basis_income_tax를 쓴다.
    입력: 평가기준일 → valuation_date, 발행주식총수 → shares, 3년 순손익 → incomes, 순자산가액 → net_asset, 부동산 비율 → real_estate_ratio, 최대주주·중소기업 → is_max_shareholder·sme.
    재무제표 입력: incomes에 각사업연도소득+가산·차감 항목, net_asset에 자산·부채 장부가액+평가차액+가감 항목을 주면 순손익액·순자산가액을 도구가 만들고 줄별 근거를 보여준다.
    세무조정 연결: incomes 항목에 calls=[{tool, args}]를 주면 서버가 세무조정 계산기(income_adjustment_total·corporate_tax·entertainment_adjustment·donation_limit·dividend_received_deduction·business_car_expense·nonbusiness_interest_disallowance·depreciation_adjustment)를 실행해 각사업연도소득·가산·차감에 자동으로 넣는다(영 제56조제4항 항목만).
    증감자(capital_changes)·추정이익(estimated_profit, 요건 판정)·자산별 평가(assets: 시가→기준시가→장부가액 선택, 장부가액 하한)까지 받는다.
    지원하지 않음: 평가심의위원회, 자산별 시가의 평가기간(상속 전후 6개월·증여 전 6개월~후 3개월) 판정(사용자가 기간 안 가액만 넣음), 국외 비상장.
    결과: 1주당 평가액(할증 후·전), 순손익가치·순자산가치·가중평균(1주당 값은 원 단위 — 원 미만 반올림, 값이 없으면 키 생략), 평가방법, 할증률, 판단(사유·하한·확인 필요), 근거."""
    _chk.supported_year("valuation_date", valuation_date)
    연결 = []
    if incomes:
        new_items = []
        for it in incomes:
            if isinstance(it, dict) and it.get("calls"):
                it2, lines, probs = _link_income_calls(it)
                if probs:
                    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": probs}
                연결.append({"사업연도": it2.get("사업연도") or it2.get("year"), "연결": lines}); it = it2
            new_items.append(it)
        incomes = new_items
    out = SV.unlisted_valuation(valuation_date, shares, incomes=incomes, net_asset=net_asset, equity=equity, goodwill=goodwill, real_estate_ratio=real_estate_ratio,
                                 stock_asset_ratio=stock_asset_ratio, business_start=business_start, status=status, is_max_shareholder=is_max_shareholder,
                                 ratio_over_50=ratio_over_50, sme=sme, mid_sized=mid_sized, premium_exclusion=premium_exclusion,
                                 capital_changes=capital_changes, estimated_profit=estimated_profit, assets=assets, kind=kind)
    if 연결 and isinstance(out, dict) and "계산" in out:
        out["계산"]["세무조정 연결"] = 연결
    return out


@mcp.tool(annotations=CALC)
@_guard
def stock_basis_income_tax(transfer_date: Annotated[str, Field(description="양도일(또는 대주주 판정 시 양도일) YYYY-MM-DD")],
                           shares: Annotated[int, Field(description="직전 사업연도 종료일 현재 발행주식총수", ge=1)],
                           prior_year_income: Annotated[int | None, Field(description="양도일이 속하는 사업연도의 직전 사업연도 순손익액(원)")] = None,
                           book_net_asset: Annotated[int | None, Field(description="직전 사업연도 종료일 현재 장부가액 순자산(원, 토지는 기준시가로 바꿔 계산한 값)")] = None,
                           real_estate_ratio: Annotated[float | None, Field(description="자산총액 중 부동산 비율(0~1), 0.5 이상이면 2:3")] = None,
                           stock_asset_ratio: Annotated[float | None, Field(description="자산총액 중 주식등 비율(0~1) — 2023.2.28.~ 0.8 이상이면 순자산가치만")] = None,
                           business_start: Annotated[str, Field(description="사업개시일 YYYY-MM-DD(개시 후 1년 미만이면 순자산가치만)")] = "",
                           status: Annotated[str, Field(description="청산|휴폐업|존속3년(2023.2.28. 이후 양도분)|3년연속결손(2023.2.27.까지 양도분, 구 시행령 제165조제4항제3호다목) 해당 시")] = "") -> dict:
    """Unlisted stock standard market price per share for capital gains tax (비상장주식 기준시가).
    비상장주식 소득세법 기준시가(영 제165조제4항) — 양도세 기준시가와 대주주 시가총액 판정(영 제157조제4항제2호)에 쓰는 1주당 가액. 상속·증여 평가와 달리 직전 사업연도 순손익만(÷10%), 순자산은 장부가액, 할증 없음, 하한 순자산가치×80%(2018.4.1.~).
    언제: 비상장주식 양도세에서 기준시가가 필요하거나, stock_major_shareholder의 price(1주당 가액)에 넣을 값이 필요할 때.
    입력: 양도일 → transfer_date, 발행주식총수 → shares, 직전 사업연도 순손익액 → prior_year_income, 장부 순자산 → book_net_asset.
    결과: 1주당 기준시가, 순손익가치·순자산가치, 평가방법, 판단(할증 없음·이자율 확인 필요), 근거."""
    _chk.supported_year("transfer_date", transfer_date)
    return SV.income_tax_unlisted_basis(transfer_date, shares, prior_year_income=prior_year_income, book_net_asset=book_net_asset, real_estate_ratio=real_estate_ratio,
                                        business_start=business_start, status=status, stock_asset_ratio=stock_asset_ratio)



@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True))
@_guard
def official_property_price(address: Annotated[str, Field(description="지번 주소 또는 도로명 주소(예: '서울특별시 강남구 역삼동 737', '서울 강남구 테헤란로 7길 22'). pnu를 알면 생략")] = "",
                            pnu: Annotated[str, Field(description="필지번호 19자리(법정동코드 10 + 산 여부 1 + 본번 4 + 부번 4)를 알면 직접")] = "",
                            kind: Annotated[str, Field(description="토지|아파트(공동주택)|단독주택 — 평소 말(땅·대지·연립·다세대·다가구)도 됨")] = "토지",
                            year: Annotated[int | None, Field(description="공시 기준연도(1월 1일 기준). 비우면 조회되는 최신 연도. 평가기준일이 그 해 공시 전이면 전년도를 넣음", ge=1990, le=2030)] = None,
                            area_m2: Annotated[float | None, Field(description="토지만: 면적(㎡) — 주면 공시지가 × 면적 총액을 계산", ge=0)] = None,
                            dong: Annotated[str, Field(description="아파트만: 동(예: '101')")] = "",
                            ho: Annotated[str, Field(description="아파트만: 호(예: '1203')")] = "") -> dict:
    """Real estate officially announced price lookup: land, apartment and house prices (공시가격).
    부동산 공시가격 조회 — 주소(또는 PNU)로 개별공시지가(토지, 원/㎡)·공동주택가격(아파트, 세대별)·개별주택가격(단독)을 국토교통부 국가공간정보(브이월드)에서 가져온다. 상속·증여 보충적 평가(상증법 제61조제1항)와 양도세 기준시가(소득세법 제99조제1항제1호)에 쓰는 값.
    언제: 비상장주식 평가(unlisted_stock_valuation의 assets 기준시가), 상속·증여재산 평가(inheritance_gift_valuation의 supplementary_value), 양도세 기준시가가 필요할 때. 시가(매매·감정 사례)가 있으면 시가가 우선(법 제60조) — 이 도구는 공시가격만.
    입력: 주소 → address(또는 pnu), 종류 → kind, 기준연도 → year, 토지 면적 → area_m2, 아파트 동·호 → dong·ho.
    주의: 이 도구는 외부(브이월드)로 주소·PNU·연도를 보냄. 인증키 VWORLD_KEY가 필요(vworld.kr 오픈API 인증키, 국가중점API 포함) — 없으면 안내와 직접 입력 대안을 돌려줌.
    결과: 기준연도·공시가격(토지는 ㎡당과 총액), 연도별 목록, 판단(필지 확인·평가 사용법·기준일), 근거."""
    return OP.official_price(address=address, pnu=pnu, kind=kind, year=year, area_m2=area_m2, dong=dong, ho=ho)



@mcp.tool(annotations=CALC)
@_guard
def residential_property_tax(
    year: Annotated[int, Field(description="재산세 과세연도(6월 1일 기준, 지원 2021~2029년)")],
    official_price: Annotated[int, Field(description="해당 주택 전체 공시가격(원), official_property_price로 조회 가능", gt=0)],
    one_household_one_home: Annotated[bool, Field(description="과세기준일 현재 시행령 제110조의2에 따른 1세대 1주택 여부(9억원 초과도 포함)")],
    taxed_before_2024: Annotated[bool, Field(description="이 주택에 2024년 1월 1일 전에 주택 재산세가 과세된 적이 있는지")],
    prior_official_price: Annotated[int | None, Field(description="직전 연도 공시가격(원). 직전 연도 공시가격이 없는 주택은 null", gt=0)],
    urban_area: Annotated[bool, Field(description="조례상 재산세 도시지역분 적용 대상이면 true(표준 0.14%)")] = False,
    prior_tax_equivalent: Annotated[int | None, Field(description="세부담상한에 쓸 직전 연도 본세 상당액(원, 시행령 제118조)", ge=0)] = None,
    prior_urban_tax_equivalent: Annotated[int | None, Field(description="세부담상한에 쓸 직전 연도 도시지역분 상당액(원, 시행령 제118조)", ge=0)] = None,
    july_lump_sum: Annotated[bool, Field(description="조례에 따라 20만원 이하 재산세를 7월에 한꺼번에 부과하면 true")] = False,
) -> dict:
    """Residential property tax for one ordinary home (주택 재산세).
    언제: 공시가격으로 주택 재산세 본세, 도시지역분과 지방교육세를 계산할 때.
    입력: year, official_price, one_household_one_home, taxed_before_2024, prior_official_price.
    2021~2023년에는 과세표준상한이 없습니다. 본세 확정에는 prior_tax_equivalent가 필요하며
    도시지역분도 계산하면 prior_urban_tax_equivalent를 함께 입력합니다. 2024년부터는 경과조치 대상에 이 입력을 사용합니다.
    결과: 공정시장가액비율, 과세표준상한, 특례세율, 종전 세부담상한, 연간 세액과 7·9월 안분·분할납부, 근거 조문.
    2027~2029년은 법령 확인 기준일까지 공포된 규정 기준입니다."""
    return PT.residential_property_tax(
        year, official_price, one_household_one_home, taxed_before_2024, prior_official_price,
        urban_area=urban_area, prior_tax_equivalent=prior_tax_equivalent,
        prior_urban_tax_equivalent=prior_urban_tax_equivalent, july_lump_sum=july_lump_sum,
    )


@mcp.tool(annotations=CALC)
@_guard
def building_standard_price(year: Annotated[int, Field(description="적용연도(양도·상속·증여일이 속한 해, 2007~2026). 새 고시 전이면 직전 연도", ge=2007, le=2026)],
                            area_m2: Annotated[float, Field(description="평가대상 건물 연면적(㎡, 집합건물은 전용+공용)", gt=0)],
                            structure: Annotated[str, Field(description="구조 — 철근콘크리트·철골·경량철골·연와(벽돌)·블록·목조·조립식패널·컨테이너 등 평소 말(건축물대장 표기)")],
                            use: Annotated[str, Field(description="용도 — 사무실·근린생활시설(상가)·공장·창고·병원·호텔·학원 등 평소 말(건축물대장 주용도). 주택·아파트·오피스텔은 이 고시 대상 아님(공시가격·고시가격)")],
                            land_price_per_m2: Annotated[float | None, Field(description="부속토지 ㎡당 개별공시지가(원) — official_property_price(토지)로 조회", ge=0)] = None,
                            built_year: Annotated[int | None, Field(description="신축연도(사용승인일 기준; 가사용·사실상 사용이 앞서면 그 해; 증축은 증축연도)", ge=1900, le=2026)] = None,
                            purpose: Annotated[Literal["양도세", "상증세"], Field(description="양도세 기준시가(조정률 미적용) / 상증세 보충적 평가(개별건물 특성 조정률 적용)")] = "양도세",
                            floors: Annotated[int | None, Field(description="상증세만: 최고층수(지하·옥탑 제외) — 규모 조정률", ge=1)] = None,
                            total_area_m2: Annotated[float | None, Field(description="상증세만: 건물 전체 연면적(㎡) — 규모 조정률(비우면 area_m2)", gt=0)] = None,
                            roof: Annotated[str, Field(description="상증세만, 구조지수 100 미만 건물: 지붕재료(슬래브·기와|패널·유리·슬레이트|함석·천막·초가)")] = "",
                            floor_use: Annotated[str, Field(description="상증세만: 평가 부분이 상가 1층·2층·지하1층·지하2층·부속주차장·기계실·옥탑이면 적음")] = "",
                            safety_grade: Annotated[str, Field(description="상증세만: 안전진단 등급 B|C|D|E(납세자 입증)")] = "",
                            remodel_count: Annotated[int, Field(description="상증세만: 일부개축 횟수(개축 부분만 해당)", ge=0)] = 0) -> dict:
    """Building standard market price by NTS formula for capital gains and gift tax (건물 기준시가).
    건물 기준시가 — 국세청 「건물 기준시가 계산방법 고시」 산식(신축가격기준액 × 구조지수 × 용도지수 × 위치지수 × 경과연수별 잔가율 × (상증세만) 개별건물 특성 조정률, ㎡당 1,000원 미만 버림 × 면적). 양도세 기준시가(소득세법 제99조제1항제1호나목)와 상속·증여 보충적 평가(상증법 제61조제1항제2호)에 쓴다.
    언제: 일반 건물(상가·사무실·공장·창고 등)의 기준시가가 필요할 때 — 비상장주식 평가(unlisted_stock_valuation의 assets 기준시가), 상속·증여 신고, 양도세 환산취득가액. 주택·아파트는 공시가격(official_property_price), 오피스텔·일괄고시 상업용은 국세청 고시가격을 쓴다.
    입력: 적용연도 → year, 면적 → area_m2, 구조·용도 → structure·use, 부속토지 공시지가 → land_price_per_m2, 신축연도 → built_year, 상증세면 purpose='상증세'와 층수·연면적·지붕·층별·안전등급.
    지수표는 적용연도별 고시 원문(2017~2023·2025·2026). 2016·2024년은 국세청 해설서 지수표(법제처에 조문 없음). 2007~2015년은 그 해 신축가격기준액에 2016년 지수표를 적용한 근사(결과에 표시).
    결과: 기준시가·㎡당 금액·지수·잔가율·조정률, 판단(산식·시가 우선·국세청 감정평가 가능성·범위), 근거."""
    return BL.building_standard_price(year, area_m2, structure, use, land_price_per_m2, built_year, purpose=purpose, floors=floors, total_area_m2=total_area_m2,
                                      roof=roof, floor_use=floor_use, safety_grade=safety_grade, remodel_count=remodel_count)



@mcp.tool(annotations=CALC)
@_guard
def registration_license_tax(
    registration_type: Annotated[str, Field(description="등기 종류. 지원 입력은 도구 설명 참조")],
    as_of: Annotated[str, Field(description="등기일 YYYY-MM-DD. 2027년은 부동산 저당권·근저당권·전세권 설정, 가등기, 과세 대상 말소만 지원")],
    tax_base: Annotated[int | None, Field(description="건당 과세표준(원). 채권금액, 전세금, 부동산 가액, 납입 자본금 또는 증자액", ge=0)] = None,
    count: Annotated[int, Field(description="같은 종류와 과세표준을 가진 독립 과세 건수. 동일 채권의 공동담보 저당권은 제25조제1항제17호에 따라 한 건", ge=1)] = 1,
    metro_area: Annotated[bool | None, Field(description="법인 등기 소재지가 법령상 대도시인지 확인한 값")] = None,
    exempt_industry: Annotated[bool | None, Field(description="지방세법 시행령 제44조의 중과 제외 업종 여부를 확인한 값")] = None,
    within_metro_five_years: Annotated[bool | None, Field(description="설립·휴면법인 인수·대도시 전입 후 5년 이내 증자 여부를 확인한 값")] = None,
    taxable_ownership: Annotated[bool | None, Field(description="소유권 등기가 지방세법 제23조제1호의 등록면허세 과세대상인지 확인한 값")] = None,
    housing_acquisition_rate_bps: Annotated[int | None, Field(description="유상 이전 시 제11조제1항제8호에 따른 확인된 주택 취득세율(1%는 100). 해당 없으면 0", ge=0, le=300)] = None,
) -> dict:
    """Registration license tax and local education tax for real estate and corporations (등록면허세 등록분·지방교육세).
    언제: 근저당권 설정·말소, 부동산 등기, 법인 설립·증자의 건당 표준세액과 합계를 구할 때.
    입력: registration_type은 소유권 보존, 소유권 이전(유상), 소유권 이전(무상), 소유권 이전(상속),
    저당권 설정, 근저당권 설정, 전세권 설정, 가등기, 말소, 단순 변경, 권리금액 변경,
    법인 설립, 법인 증자, 비영리법인 설립, 비영리법인 출자·재산 증가, 자산재평가적립금 증자, 면허분, 주민세.
    말소·단순 변경은 부동산 등기이며, 권리금액 변경은 과세 구분 판정이 필요하다.
    as_of는 등기일, tax_base는 건당 과세표준, count는 독립 과세 건수다. 근저당권은 등록되는 채권최고액을 입력한다.
    법인 등기의 법정 요건은 metro_area, exempt_industry, within_metro_five_years에, 소유권 등기 요건은
    taxable_ownership과 housing_acquisition_rate_bps에 확인된 값을 넣는다.
    결과: 세목별 원 단위 세액 합계, 최저세액 적용 여부, 중과 배수와 근거 조문. 미확정 요건은 판정 필요.
    표준세율 기준이며 별도 감면·시행령 제45조 특례·사후 추징·조례 가감 및 납부 단계 끝수는 적용 범위 밖이다."""
    return RL.calculate(
        registration_type, as_of, tax_base, count, metro_area, exempt_industry,
        within_metro_five_years, taxable_ownership, housing_acquisition_rate_bps,
    )


@mcp.tool(annotations=CALC)
@_guard
def vehicle_acquisition_tax(
        acquired_on: Annotated[str, Field(description="법정 취득일(YYYY-MM-DD, 2026년 지원). 지방세법 시행령 제20조 기준")],
        cause: Annotated[str, Field(description="취득 원인. 표준 계산 지원 값은 '매매'")],
        vehicle_type: Annotated[str, Field(description="자동차관리법에 따라 등록하는 차량의 종류. '승용', '경형 승용', '기타 자동차', '경형 기타 자동차'. 기타 자동차에서 이륜·건설기계는 제외")],
        use: Annotated[str, Field(description="지방세법 시행령 제23조에 따라 확인한 '비영업용' 또는 '영업용'. 영업용은 운수사업 면허·등록을 받아 일반 수요에 제공하는 용도")],
        acquisition_price: Annotated[int | None, Field(description="신고할 사실상취득가격(원). 취득 전 직접비용과 해당 간접비용을 포함하고 부가가치세 등 제외 비용은 뺀 금액", ge=0, strict=True)] = None,
        standard_value: Annotated[int | None, Field(description="취득 당시 해당 차량의 시가표준액(원)", ge=0, strict=True)] = None,
        price_basis: Annotated[str | None, Field(description="사실상취득가격 확인 근거. 예를 들어 매매계약서 및 취득비용 명세")] = None,
        standard_value_basis: Annotated[str | None, Field(description="시가표준액의 확인 근거. 예를 들어 관할 지자체의 해당 연도 차량 시가표준액 조회")] = None,
        price_reported: Annotated[bool | None, Field(description="신고할 사실상취득가격을 주면 생략 가능. 신고 또는 신고가액 표시가 실제로 없으면 false")] = None,
        standard_case: Annotated[bool | None, Field(description="국내 일반 매매이고 연부, 취득가격 특례, 특수관계 거래, 임시운행허가, 시설대여·명의 특례, 비과세·감면(별도 입력한 다자녀 감면 제외), 중과 또는 조례 가감이 없음을 확인하면 true. 해당하면 false")] = None,
        confirmed_family_relief: Annotated[Literal["2자녀", "3자녀 이상", "미확인"] | None, Field(description="조문 MCP에서 지방세특례제한법 제22조의2제1항·제2항의 적용을 확인한 구분. 감면 미신청은 생략")] = None,
        relief_vehicle_class: Annotated[Literal["그 밖의 승용", "7~10인승 승용", "15인승 이하 승합", "1톤 이하 화물"] | None, Field(description="감면 신청 시 확인한 법정 차종. 그 밖의 승용은 7~10인승 외 승용차")] = None,
) -> dict:
    """Vehicle acquisition tax for a standard sale (2026년 차량·자동차 취득세).
    언제: 자동차 매매로 취득할 때 사실상취득가격과 시가표준액을 비교해 과세표준과 표준세율을 적용한다.
    입력: 취득일, 취득 원인, 차종, 용도, 신고가액·시가표준액과 확인 근거, 일반 매매 요건 확인.
    결과: 채택한 가액과 근거, 취득세, 지방교육세·농어촌특별세 적용 여부, 끝수 처리 후 납부 합계, 적용 시행구간.
    일반 매매 요건과 시가표준액을 확인하고, 신고가액이 있으면 그 금액과 근거도 입력한다. 다자녀 감면은 조문 MCP에서 요건과 차종을 확인한 뒤 입력하면 감면 전후 세액을 비교한다."""
    return VA.calculate(
        _chk.to_date("acquired_on", acquired_on), cause, vehicle_type, use, acquisition_price,
        standard_value, price_basis, standard_value_basis, price_reported, standard_case,
        confirmed_family_relief, relief_vehicle_class,
    )


@mcp.tool(annotations=CALC)
@_guard
def vehicle_ownership_tax(
        year: Annotated[int, Field(description="과세연도(2026·2027년 지원, 연납은 2026년)")],
        displacement_cc: Annotated[int | None, Field(description="배기량(cc). 전기 승용차는 생략 또는 0", ge=0)] = None,
        electric: Annotated[bool, Field(description="전기 승용차 여부")] = False,
        age_start_on: Annotated[str | None, Field(description="자동차관리법 시행령 제3조에 따른 차령기산일(YYYY-MM-DD). 배기량 기준 차량에 필수")] = None,
        prepay_month: Annotated[Literal[1, 3, 6, 9] | None, Field(description="연납 신고납부월(1·3·6·9월). 생략하면 공제 전 세액 계산")] = None,
) -> dict:
    """Annual vehicle ownership tax for non-commercial passenger cars (비영업용 승용 자동차세).
    언제: 배기량 기준 차량 또는 전기 승용차의 자동차세, 지방교육세, 연납 공제액을 계산할 때.
    입력: 과세연도 → year, 배기량 → displacement_cc, 차령기산일 → age_start_on, 전기차 → electric, 연납월 → prepay_month.
    결과: 기분별 경감률·세액, 지방교육세와 공제 전후 연간 합계, 계산식, 근거 조문.
    연중 계속 소유 기준이며 신규·이전·말소 일할 부과·환급은 적용 범위 밖이다."""
    age_start = _chk.to_date("age_start_on", age_start_on) if age_start_on is not None else None
    return VT.vehicle_tax(year, electric, displacement_cc, age_start, prepay_month)


# ── 세무조정 계산기 결과 → 비상장주식 평가 순손익액 입력 연결(영 제56조④) ────────────────────────
_VAL_LINK = {   # 도구 → [(구분, 항목, 결과 키 또는 키 목록)]; 구분 '각사업연도소득'은 기준값
    "income_adjustment_total": [("각사업연도소득", "", "각사업연도소득금액")],
    "corporate_tax": [("차감", "법인세", "산출세액")],
    "entertainment_adjustment": [("차감", "접대비 한도초과", "손금불산입_합계")],
    "donation_limit": [("차감", "기부금 한도초과", "한도초과(기타사외유출)"), ("가산", "기부금이월", "이월분 손금산입")],
    "dividend_received_deduction": [("가산", "수입배당금", "익금불산입액")],
    "business_car_expense": [("차감", "업무용승용차 한도초과", ["유지비 손금불산입(상여)", "감가상각 사적사용 손금불산입(상여)", "감가상각 한도초과(유보)"]), ("가산", "27조의2 손금산입", "감가상각 미계상 손금산입(유보)")],
    "nonbusiness_interest_disallowance": [("차감", "지급이자 손금불산입", "손금불산입(기타사외유출)")],
    "depreciation_adjustment": [("차감", "감가상각 시인부족", "전기부인액_추인")],
}


def _link_income_calls(item: dict) -> tuple[dict, list[dict], list[str]]:
    """incomes 항목의 calls=[{tool, args}]를 서버가 실행해 각사업연도소득·가산·차감에 넣는다. (항목, 연결 줄, 문제)"""
    import json as _json
    it = dict(item); 가산 = dict(it.get("가산") or {}); 차감 = dict(it.get("차감") or {}); lines = []; problems = []
    for call in it.get("calls") or []:
        tool = call.get("tool", ""); args = call.get("args", {})
        if isinstance(args, str):
            try: args = _json.loads(args)
            except Exception: problems.append(f"{tool}: args가 JSON이 아님"); continue
        if tool not in _VAL_LINK:
            problems.append(f"{tool}: 순손익액 연결 미지원 도구 — 결과 숫자를 가산·차감에 직접 넣으세요(연결 지원: {', '.join(_VAL_LINK)})"); continue
        try:
            r = asyncio.run(mcp.call_tool(tool, args)); data = _json.loads(r.content[0].text if hasattr(r, "content") else r[0][0].text)
        except Exception as e:
            problems.append(f"{tool}: 호출 오류 {e}"); continue
        if "error" in data:
            problems.append(f"{tool}: {data['error']} {('— ' + ' / '.join(data.get('문제', []))) if data.get('문제') else ''}"); continue
        res = data.get("결과", {})
        for 구분, 항목, keys in _VAL_LINK[tool]:
            ks = keys if isinstance(keys, list) else [keys]
            vals = [res.get(k) for k in ks if isinstance(res.get(k), (int, float))]
            if not vals:
                problems.append(f"{tool}: 결과에 {ks} 없음"); continue
            amt = float(sum(vals))
            if 구분 == "각사업연도소득":
                it["각사업연도소득"] = amt; lines.append({"도구": tool, "구분": "각사업연도소득", "금액": amt, "근거": "법인세법 제14조"})
            elif 구분 == "가산":
                가산[항목] = 가산.get(항목, 0) + amt; lines.append({"도구": tool, "구분": "+ " + 항목, "금액": amt, "근거": "영 제56조④1호"})
            else:
                차감[항목] = 차감.get(항목, 0) + amt; lines.append({"도구": tool, "구분": "− " + 항목, "금액": amt, "근거": "영 제56조④2호"})
    if it.get("각사업연도소득") is None and it.get("순손익액") is None and it.get("calls"):
        problems.append("각사업연도소득이 없음 — income_adjustment_total call을 넣거나 각사업연도소득을 직접 주세요")
    it["가산"] = 가산; it["차감"] = 차감; it.pop("calls", None)
    return it, lines, problems


@mcp.tool(annotations=CALC)
@_guard
def individual_donation_expense(year: YEAR,
                                base_income: Annotated[int, Field(description="기준소득금액 — 기부금을 필요경비에 산입하기 전의 해당 과세기간 사업소득금액(원). 이자·배당 등 다른 종합소득은 넣지 않음", ge=0)],
                                carried_loss: Annotated[int, Field(description="소득세법 제45조 이월결손금(원)", ge=0)] = 0,
                                political: Annotated[int, Field(description="정치자금 기부금 총액(원) — 10만원까지 세액공제, 초과분 필요경비", ge=0)] = 0,
                                hometown: Annotated[int, Field(description="고향사랑 기부금 총액(원) — 10만원까지 세액공제, 초과분 필요경비", ge=0)] = 0,
                                special: Annotated[int, Field(description="특례기부금 금전 지출(원): 국가·지자체, 국방헌금, 이재민 구호금품, 사립학교·병원 시설비·교육비·장학금·연구비 등(법인세법 제24조제2항제1호)", ge=0)] = 0,
                                general: Annotated[int, Field(description="일반기부금 금전 지출(원, 종교단체 제외): 사회복지법인·의료법인·공익법인 고유목적사업비 등", ge=0)] = 0,
                                religious: Annotated[int, Field(description="종교단체 일반기부금(원)", ge=0)] = 0,
                                carried_special: Annotated[int, Field(description="이월된 특례기부금 한도초과액(원, 10년)", ge=0)] = 0,
                                carried_general: Annotated[int, Field(description="이월된 일반기부금 한도초과액(원, 10년)", ge=0)] = 0,
                                volunteer: Annotated[dict | None, Field(description="특별재난지역 자원봉사용역 {hours: 본인 봉사시간, fuel: 부수 유류비, transport_fuel: 그중 이동용 유류비(제외), materials: 재료비, served_on: 제공일 YYYY-MM-DD(2024년은 필수 — 2.28.까지 1일 5만원, 2.29.부터 8만원)} — 특례기부금")] = None,
                                in_kind: Annotated[list | None, Field(description="현물 기부 [{kind: 특례|일반|종교, book: 장부가액, market: 시가}] — 시가(시가가 장부가액보다 낮으면 장부가액)로 평가")] = None) -> dict:
    """Donation necessary expenses for sole proprietors: limit, credit and carryforward (개인사업자 기부금 필요경비).
    개인사업자 기부금 필요경비 산입 한도(소득세법 제34조). 언제: 사업소득자의 종합소득세 신고에서 정치자금·고향사랑·특례·일반(종교) 기부금을 어디까지 필요경비로 넣고, 얼마가 세액공제·이월로 넘어가는지 계산할 때.
    순서(시행령 제81조제4항): 정치자금·고향사랑 10만원 초과분(이월결손금 뺀 소득금액 한도) → 특례(기준소득−이월결손금) → 일반(종교 있으면 10% + min(20%, 종교 외), 없으면 30%). 이월분은 같은 구분에서 먼저 산입(제79조제4항).
    현물은 시가(시가<장부가액이면 장부가액)(제81조제3항), 자원봉사용역은 봉사일수(8시간 단위 올림)×8만원(2024.2.28.까지 제공분은 5만원) + 부수 유류비(이동분 제외)·재료비(제81조제5항).
    연도: 고향사랑 기부금은 2023년 귀속분부터(그 전 연도에 넣으면 거절). 일반기부금 이월은 2017년 귀속분까지 결과 문구에 5년→10년 전환(2019.1.1. 이후 신고분부터)을 표시.
    입력: 기준소득금액 → base_income(이자·배당 제외), 이월결손금 → carried_loss, 기부금 → political·hometown·special·general·religious, 이월 → carried_*, 자원봉사 → volunteer, 현물 → in_kind.
    결과: 필요경비 산입 합계·구분별 산입·한도초과 이월·기부금 산입 후 사업소득금액·정치·고향 세액공제 대상(10만원 이하), 판단, 근거. 세액공제(제59조의4) 금액 자체는 계산하지 않음 — 종합소득 기준은 별도."""
    return DI.individual_donation(year, base_income, carried_loss, political, hometown, special, general, religious, carried_special, carried_general, volunteer, in_kind)


# ── 도구 1: 외국자회사 수입배당금 — 익금불산입 vs 외국납부세액공제 ──────────────────────
# SPEC_foreign_sub_tools_1110 §1. 근거: 법인세법 제18조의4·제57조·시행령 제18조·제57조·제94조·제21조, 부칙 법률 19193호.


@mcp.tool(annotations=CALC)
@_guard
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
    try:
        _chk.supported_year("received_on", received_on)
    except ValueError as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
    r = C.foreign_subsidiary_dividend({
        "received_on": received_on,
        "ownership_ratio": ownership_ratio,
        "held_months": held_months,
        "dividend": dividend,
        "foreign_withholding": foreign_withholding,
        "subsidiary_tax": subsidiary_tax,
        "subsidiary_income": subsidiary_income,
        "hybrid": hybrid,
        "cfc_low_tax": cfc_low_tax,
        "resource_development": resource_development,
        "cfc_no_retained_earnings": cfc_no_retained_earnings,
        "borrowing_interest": borrowing_interest,
        "subsidiary_book_value_daily_sum": subsidiary_book_value_daily_sum,
        "total_assets_daily_sum": total_assets_daily_sum,
    })
    if "error" in r:
        return r
    res = r["결과"]
    세무조정 = [a for a in (
        _adj("외국자회사 수입배당금", "익금불산입", res.get("익금불산입액") or 0, "기타",
             "조세특례제한법 제23조의2·법인세법 제18조의4①" if "제23조의2" in r["근거"] else "법인세법 제18조의4①"),
        _adj("외국자회사 배당 관련 외국법인세액", "손금불산입", res.get("외국세_손금불산입") or 0, "기타사외유출", "법인세법 제21조1호"),
        _adj("간접외국납부세액 익금산입(Gross-up)", "익금산입", res.get("Gross_up_익금산입") or 0, "기타사외유출", "법인세법 제15조②2호·제57조④")) if a["금액"]]
    return _ok(res, r["근거"], 판단=r.get("판단", []), 세무조정=세무조정, 서식=r.get("서식", ""),
               주의=["세무조정의 외국법인세액 손금불산입은 그 세액을 결산에서 비용으로 계상한 경우의 조정 — 비용으로 계상하지 않았으면 넣지 않음"] + list(r.get("주의") or []))


@mcp.tool(annotations=CALC)
@_guard
def withholding_return(
    year: Annotated[int, Field(description="귀속연도(2016~2026)")],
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
    from .engine.calc_withholding_return import withholding_return as _wr
    return _wr(year, month, lines, paid_month, prior_unrefunded, prior_refund_claimed, trust_refund, other_refund, refund_claim, filed_on)


# ── 도구 2: 해외 파견 인건비 청구 — 원가·정상가격·손금·비과세 ──────────────────────────
# SPEC_foreign_sub_tools_1110 §2. 근거: 법인세법 제15조·제19조, 시행령 제106조제1항제1호 라목,
# 국조법 제7조, 소득세법 제12조제3호거목·시행령 제16조제1항제1호.


@mcp.tool(annotations=CALC)
@_guard
def expat_cost_recharge(
    year: YEAR,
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
    입력: year — 사업연도(2016~2026). items — 항목별 [이름, 급여, 사회보험, 체재비, 귀속(본사/현지법인/공통),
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
                               ("국제조세조정에 관한 법률 제7조, " if year >= 2021 else "구 국제조세조정에 관한 법률 제4조, ") + _tp_disp(year)[0]))
    if any(a["소득처분"] == _TP_DISP for a in 세무조정):
        주의.append(_tp_disp(year)[1])
    return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 세무조정=세무조정, **({"주의": 주의} if 주의 else {}))


# ── 도구 3: 외감·외부세무조정·국제거래 자료 제출 의무 판정 ─────────────────────────────
# SPEC_foreign_sub_tools_1110 §3. 근거: 외감법 제4조·시행령 제5조, 법인세법 제60조제9항·시행령 제97조의2,
# 국조법 제16조·시행령 제34조·제36조, 제58조.


@mcp.tool(annotations=CALC)
@_guard
def corporate_filing_obligations(
    year: YEAR,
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
    외부감사(외감법 제4조)·외부세무조정(법인세법 제60조제9항)·국제거래 자료 제출 의무(국조법 제16조·제34조·제36조·제58조) 판정.
    언제: 법인 사업연도 종료 후 외부감사 대상 여부, 외부세무조정(세무대리인 조정) 의무, 국제거래명세서·요약손익계산서·
    정상가격산출방법신고서·국제거래정보통합보고서·해외직접투자명세서 제출 의무를 한 번에 판정할 때.
    입력: year — 사업연도(2016~2026, 개시일이 속하는 해). corp_type — '주식회사'|'유한회사'(기본 주식회사).
      사업연도 개시일·종료일 → fy_start·fy_end(선택, 사업연도가 역년과 다를 때).
      수익·자산·부채·종업원 → revenue·revenue_prev·assets·liabilities·employees.
      유한회사 사원 수 → members(선택). 설립일 → established_on(선택).
      외국자회사·국외사업장·특례·준비금·결정경정·합병분할·해외직접투자 → 각 bool.
      국외특수관계인 거래 합계·상대방별 최대 → related_goods/services/intangibles, party_max_goods/services/intangibles.
      국외특수관계 없는 자와의 국제거래 금액 → third_party_goods/services/intangibles(선택 — 정상가격 산출방법 신고서 면제 가목의 전체 금액에만 더함, 사전-2022-법규국조-0527).
    결과: 외부감사는 대상 여부·충족조건, 외부세무조정은 대상 여부·사유(제1~7호) 목록,
      국제거래명세서·요약손익계산서·정상가격산출방법신고서·국제거래정보통합보고서 각각 대상 여부,
      해외직접투자명세는 대상 여부·기한. 판단·근거.
    연도별 기준:
      외부감사 — 2019.10.31. 이전 개시 사업연도(fy_start, 없으면 역년) 구 기준: 자산 120억 / 상장 / 부채 70억+자산 70억 / 종업원 300명+자산 70억, 주식회사만.
        2020년부터 자산 또는 매출 500억, 4개(자산 120억·부채 70억·매출 100억·종업원 100명) 중 2개(유한회사 5개 중 3개). 값은 모두 직전 사업연도 기준.
      국제거래명세서 — 2022년까지 국외특수관계인 거래가 있으면 제출, 2023년부터 재화 5억·용역 1억·무형 1억 모두 이하면 면제.
      요약손익계산서·정상가격 산출방법 신고서 — 2022년까지 재화·용역 금액만, 2023년부터 무형자산 금액 포함.
      해외현지법인 명세서등·국제거래명세서 기한 — 사업연도 종료일이 속하는 달의 말일부터 6개월. 2021.1.1. 전 개시 사업연도는 종전 기한(법인세 신고기한)이
        2021.1.1. 현재 지나지 않았을 때만 6개월, 지났으면 종전 기한(법률 제17651호 부칙 제5조·제17조·제23조·제28조). 12월 결산이면 2019 사업연도까지 3.31., 2020 사업연도부터 6.30."""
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
    해외직접투자 외국환 신고·사후보고·청산 판정. 해외법인 설립·대여·증자·청산 시 외국환거래법 의무와 세무(국조법 §58, 법인세 손금) 연결을 함께 본다.

    언제: 해외법인 신설출자·증자·지분양수·금전대여·임원파견·지점설치·지분매각·청산·내용변경 이벤트의 해외직접투자 해당 여부,
    신고(사전신고/사후보고) 구분·기한·기관·첨부서류, 사후관리 보고서 일정(외화증권취득·송금·연간사업실적·청산·지분매각 등),
    국조법 제58조 해외직접투자명세 제출 기한을 한 번에 판정할 때.

    입력: event — 반드시 허용값 중 하나. ownership_ratio_after — 출자 후 소유 비율(소수, 지분 10%↑면 해외직접투자).
      loan_term_months — 금전대여 기간(개월, 기투자 법인 + 12개월↑면 해외직접투자).
      amount_usd — 이번 건 금액(USD). cumulative_usd — 누적 투자금액 합계(USD, 기본 amount_usd).
      main_bank_type — 신고기관(주채권은행/여신최다은행/지정은행, 기본 지정은행).
      financial_business — 금융·보험업 여부(기본 False, 해당 시 제9-10조 별도 안내).
      event_date — 이벤트 날짜(YYYY-MM-DD, 필수). fiscal_year_end — 사업연도 종료일(YYYY-MM-DD, 선택 시 event_date 연도 12-31).
      counterparty_resident — 지분양수·지분매각 상대가 거주자면 사후보고/지분매각보고 3개월 적용.
      paid_in — 납입·대여 실행 여부(기본 True, False면 외화증권취득보고서 미생성).
      recovered_usd — 청산 시 회수액(USD, 선택).

    날짜별 규정(외국환거래규정 제9-5조·제9-9조, event_date 2016~2026만 지원):
      유보금증자 사후보고 — 2019.5.2.까지 최대주주 아닌 경우만(largest_shareholder), 2023.7.3.까지 기한 규정 없음, 2023.7.4.부터 3개월.
      거주자로부터 지분양수 — 2023.7.3.까지 사전신고, 2023.7.4.부터 3개월 사후보고.
      누적 50만불 이내 — 2023.7.3.까지 1개월 사후보고, 2025.2.9.까지 3개월, 2025.2.10. 삭제.
      내용변경 — 2017년까지 변경신고(사전), 2018.1.1.부터 3개월, 2023.7.4.부터 회계기간 종료 후 5월. 지분매각(거주자에게) — 2018.1.1. 즉시, 2021.6.18. 7영업일, 2022.1.3.부터 3개월.
      연간사업실적보고서 — 면제 가능·투자현황표 갈음 기준 50만·100만불(2018년까지) → 100만·200만불(2019.1.1.) → 200만·300만불(2022.1.3.) → 300만불 초과만 대상(2025.2.10.).

    결과: 해외직접투자_해당(bool), 사유, 신고({구분:'사전신고'|'사후보고'|'해당없음', 기관, 기한, 서류:[...], 비고?}),
      사후관리([{보고서, 기한|'즉시'|'대상 아님', 근거}]), 세무({해외직접투자명세_기한, 안내:[...]}).
    판단·근거·주의 포함."""
    # 허용값 검증 — 엔진의 목록을 그대로 씀(중복 정의 금지)
    if event not in F._EVENT_TYPES:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"event='{event}' 은(는) 허용값이 아님"],
                "허용값": {"event": sorted(F._EVENT_TYPES)}}
    
    r = F.foreign_exchange_reporting(
        event=event,
        ownership_ratio_after=ownership_ratio_after,
        loan_term_months=loan_term_months,
        amount_usd=amount_usd,
        cumulative_usd=cumulative_usd,
        main_bank_type=main_bank_type,
        financial_business=financial_business,
        event_date=event_date,
        fiscal_year_end=fiscal_year_end,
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
def individual_foreign_tax_credit(
    year: YEAR,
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
      year — 귀속연도(2016~2026).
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
def overseas_account_reporting(
    year: YEAR,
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
      year — 신고대상 연도(2016~2026).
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
    주의: 신고기한은 공휴일 조정 없음(법 제53조(1항)), 기한 후 신고 감경은 영 제147조(4항2호) 표 확인.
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

# ── 도구: 특정외국법인(CFC) 유보소득 배당간주액 (국조법 제27조~제31조, 영 제61조·제62조·제64조~제67조, 법 제55조) ──
# SPEC_cfc0310_1111. 근거: 국제조세조정에 관한 법률 제27조①②·제28조·제29조①②·제30조①②·제31조,
# 시행령 제61조·제62조·제64조①·제65조·제66조①·제67조①④, 법인세법 제55조.

@mcp.tool(annotations=CALC)
@_guard
def cfc_deemed_dividend(
    year: Annotated[int, Field(description="특정외국법인 사업연도 개시일이 속하는 연도(2016~2026)")],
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
    listed_industry: Annotated[str | None, Field(description="허용 업종명: 도매업·금융 및 보험업·부동산업·전문,과학·기술 서비스업·사업시설관리,사업지원,임대서비스업(선택)")] = None,
    listed_industry_share: Annotated[float | None, Field(description="그 업종 수입금액 비중(0~1, 선택)")] = None,
    listed_industry_related_share: Annotated[float | None, Field(description="그 업종 거래 중 특수관계자 비중(0~1, 선택)")] = None,
    same_country_unrelated_sales_share: Annotated[float | None, Field(description="도매업의 같은 국가등 비특수관계자 판매 비중(0~1, 선택 — 영 제65조)")] = None,
    passive_main_business: Annotated[bool, Field(description="주식·채권 보유, 지식재산 제공, 선박·항공기·장비 임대, 투자신탁·기금 투자가 총 수입금액 50% 초과(법 제29조2호, 영 제65조3호), 기본 False")] = False,
    passive_income: Annotated[int | None, Field(description="수동소득 합계(원, 선택)")] = None,
    passive_excluded_dividends: Annotated[int | None, Field(description="수동소득에서 빼는 배당금(영 제65조4호 단서, 선택)")] = None,
    total_revenue: Annotated[int | None, Field(description="총 수입금액(원, 선택)")] = None,
    current_year_income: Annotated[int | None, Field(description="해당 사업연도 실제발생소득(원, 선택) — 2021 사업연도까지 2억원 적용배제 판정용(없으면 pretax_incomes 첫 값). "
                                                               "2022 사업연도부터는 영 제61조제1항 3년 연평균으로 판정해 쓰지 않음")] = None,
) -> dict:
    """CFC deemed dividend of retained earnings of low-tax foreign subsidiaries (특정외국법인 배당간주).
    특정외국법인 유보소득 배당간주액 — 저세율국 자회사가 배당하지 않고 쌓아 둔 이익을 내국인 주주가 배당받은 것으로 보는 금액(국제조세조정에 관한 법률 제27조~제31조).

    언제: 해외 지주회사·페이퍼컴퍼니·저세율국 자회사의 유보소득이 합산과세 대상인지와 배당간주금액을 계산할 때.
    연도: 2016~2026 사업연도. 저세율 기준은 2021년까지 15%, 2022년 17.5%, 2023~2025년 16.8%, 2026년 17.5%(법인세 최고세율의 70%)이고,
    근거 조문 번호(2019년까지 구 법 제17조~제19조, 2020년 제17조~제17조의3, 2021년부터 제27조~)와 수동소득 범위도 연도에 맞춰 낸다.
    입력:
      year — 특정외국법인 사업연도 개시일이 속하는 연도(2016~2026).
      pretax_incomes — 최근 3개 사업연도 이내 조정 후 세전이익(원) 목록(1~3개, 음수=0으로 봄).
      taxes_paid — 같은 길이 실제 부담 세액(원, 0 이상).
      ownership_chains — 내국인에서 특정외국법인까지 단계별 보유비율 목록의 목록(곱의 합 = 보유비율).
      ownership_with_related_ratio — 10% 판정용 비율(특수관계인 직접 보유 포함, 없으면 보유비율과 같음).
      related_party — 특수관계 요건(법 제27조2호) 기본 True.
      months — 사업연도 개월 수(1~12, 기본 12).
      fy_end — 특정외국법인 사업연도 종료일(YYYY-MM-DD, 선택).
      distributable — dict: unappropriated_retained_earnings 등 키(모두 원, 0 이상, 없으면 0).
      fixed_facility_active_business — 고정 시설 실질 사업(법 제28조2호) 여부 기본 False.
      holding_company_exemption — 해외지주회사 예외(법 제28조3호) 여부 기본 False(호출자 판정).
      listed_industry — 허용 업종명(선택).
      listed_industry_share / listed_industry_related_share — 그 업종 수입금액·특수관계 비중(선택, 0~1).
      same_country_unrelated_sales_share — 도매업 같은 국가 비특수관계 판매 비중(선택, 0~1).
      passive_main_business — 수동소득 주된 사업(법 제29조2호) 여부 기본 False.
      passive_income / passive_excluded_dividends / total_revenue — 수동소득·배제배당·총수입금액(원, 선택).
    결과: 특정외국법인_해당·배당간주_적용·적용방식·적용제외_사유·실제발생소득_연평균·실제부담세액_연평균·
          기준세율_만분율·실제부담세율_만분율·주식보유비율_만분율·배당가능_유보소득·배당간주금액·
          익금귀속_기준일·익금귀속_과세연도·단계별_계산, 판정 명세서 확인 값(판정보유비율·조정후세전이익_합계·납부세액_합계·실제부담세율·수동소득비율).
    서식: export_workbook(layout='forms')에서 2021 사업연도부터 별지 제30호서식(갑, 배당간주 적용 때)·제31호서식(갑·을·병)·제32호서식(갑: 해외지주회사, 을: 고정 시설 실질 사업) 틀을 채움 — pretax_incomes·taxes_paid는 첫 값을 해당 사업연도, 다음을 직전·전전 사업연도로 적음.
    """
    r = CF.cfc_deemed_dividend(
        year=year, pretax_incomes=pretax_incomes, taxes_paid=taxes_paid,
        ownership_chains=ownership_chains,
        ownership_with_related_ratio=ownership_with_related_ratio,
        related_party=related_party, months=months, fy_end=fy_end,
        distributable=distributable,
        fixed_facility_active_business=fixed_facility_active_business,
        holding_company_exemption=holding_company_exemption,
        listed_industry=listed_industry,
        listed_industry_share=listed_industry_share,
        listed_industry_related_share=listed_industry_related_share,
        same_country_unrelated_sales_share=same_country_unrelated_sales_share,
        passive_main_business=passive_main_business,
        passive_income=passive_income, passive_excluded_dividends=passive_excluded_dividends,
        total_revenue=total_revenue,
        current_year_income=current_year_income,
    )
    if "error" in r:
        return r
    res = r["결과"]
    # 서식 틀용 값 — 국조30갑은 배당간주를 적용한 경우에만(틀 when), 국조31갑·을·병·32갑·을(판정 명세서)은 판정 결과와 무관하게
    import math as _math
    from fractions import Fraction as _Fr
    _own = sum(_math.prod(_Fr(str(v)) for v in ch) for ch in ownership_chains)
    _direct = sum(_math.prod(_Fr(str(v)) for v in ch) for ch in ownership_chains if len(ch) == 1)
    _d = {k: int((distributable or {}).get(k) or 0) for k in CF._DIST_KEYS}
    _passive = res.get("적용방식") == "수동소득"
    if res.get("배당간주_적용"):
        res["주식보유비율"] = float(_own)
        res["배당간주금액_전부"] = 0 if _passive else res["배당간주금액"]
        res["배당간주금액_수동"] = res["배당간주금액"] if _passive else 0
    _ratio = ((int(passive_income or 0) - int(passive_excluded_dividends or 0)) / int(total_revenue)) if (_passive and total_revenue) else 0
    # 판정 명세서(국조31갑·을·병, 32을) 확인 값 — 새 키(기존 키 값은 그대로)
    _inc = [max(0, int(v)) for v in pretax_incomes]
    _판정비율 = _Fr(str(ownership_with_related_ratio)) if ownership_with_related_ratio is not None else _own
    res["판정보유비율"] = float(_판정비율)
    res["조정후세전이익_합계"] = sum(_inc)
    res["납부세액_합계"] = sum(int(v) for v in taxes_paid)
    res["실제부담세율"] = (res["납부세액_합계"] / res["조정후세전이익_합계"]) if res["조정후세전이익_합계"] > 0 else None
    res["수동소득비율"] = ((int(passive_income) - int(passive_excluded_dividends or 0)) / int(total_revenue)
                      if passive_income is not None and total_revenue else None)
    _half = _Fr(1, 2)
    _업종 = (listed_industry is not None and listed_industry_share is not None and listed_industry_related_share is not None
            and _Fr(str(listed_industry_share)) > _half and _Fr(str(listed_industry_related_share)) > _half
            and not (listed_industry == "도매업" and same_country_unrelated_sales_share is not None
                     and _Fr(str(same_country_unrelated_sales_share)) > _half))
    _수동기준 = (2 if res["수동소득비율"] is None else 1 if _Fr(int(passive_income) - int(passive_excluded_dividends or 0)) > _Fr(int(total_revenue)) * _Fr(5, 100) else 0)
    _31 = [("직접보유비율", float(_direct)), ("간접보유비율", float(_own - _direct)), ("판정보유비율", float(_판정비율)),
           ("특수관계인비율입력", 0 if ownership_with_related_ratio is None else 1), ("연수", len(pretax_incomes)),
           ("저세율기준", float(CF._기준세율(year))), ("고정시설", 1 if fixed_facility_active_business else 0),
           ("업종기준", (1 if _업종 else 0) if fixed_facility_active_business else 2),
           ("주된사업기준", (1 if passive_main_business else 0) if fixed_facility_active_business else 2),
           ("수동소득기준", _수동기준 if fixed_facility_active_business else 2), ("해외지주회사", 1 if holding_company_exemption else 0)]
    _31 += [(f"세전이익_{i + 1}", int(v)) for i, v in enumerate(pretax_incomes)]
    _31 += [(f"납부세액_{i + 1}", int(v)) for i, v in enumerate(taxes_paid)]
    _31 += [(n, v) for n, v in (("업종명", listed_industry), ("업종비율", listed_industry_share), ("특수관계거래비율", listed_industry_related_share),
                                ("비특수관계매출비율", same_country_unrelated_sales_share), ("수동소득", passive_income),
                                ("수동소득배제배당", passive_excluded_dividends if passive_income is not None else None),
                                ("총수입금액", total_revenue)) if v is not None]
    r["계산식_입력"] = [{"이름": n, "값": v} for n, v in (
        ("사업연도", year), ("처분전이익잉여금", _d["unappropriated_retained_earnings"]), ("적용제외유보소득", _d["pre_cfc_earnings_undistributed"]),
        ("배당금", _d["dividends"]), ("상여금등", _d["bonuses_and_outflows"]), ("의무적립금", _d["mandatory_reserves"]),
        ("기과세간주배당잔여액", _d["previously_taxed_undistributed"]), ("미실현평가이익", _d["unrealized_stock_gains"]),
        ("월할2억원", 200_000_000 * months // 12), ("수동소득방식", 1 if _passive else 0), ("수동소득비율", _ratio), ("주식보유비율", float(_own)),
        *_31)]
    세무조정, 주의 = [], list(r.get("주의", []))
    if res.get("배당간주_적용") and res.get("배당간주금액"):
        _cfc_b = ("구 국제조세조정에 관한 법률 제17조①·제19조①" if year <= 2019 else "구 국제조세조정에 관한 법률 제18조①·제19조" if year == 2020
                  else "국제조세조정에 관한 법률 제27조①·제31조")
        세무조정.append(_adj("특정외국법인 배당간주금액", "익금산입", res["배당간주금액"], "유보", _cfc_b + ", 법인세법 시행령 제106조①2호"))
        주의.append("세무조정의 유보: 배당간주금액은 사외로 나간 금액이 아니어서 법인세법 시행령 제106조①2호(사외에 유출되지 않은 금액)에 따라 유보로 둠 — 이 처분을 직접 다룬 해석례는 근거 없음(국세법령정보시스템 해석·판례 검색 '특정외국법인 배당간주 유보 소득처분' 등, 2026-11-14·11-15), 서면질의 필요. 가까운 회신: 국업46017-76(2000.2.10., 요지 — 실제 배당 전 주식을 매각해도 이미 과세된 간주배당분은 세무조정 없이 비망계정으로 관리). "
                  "실제 배당을 받는 해에 그 금액을 익금불산입(국조법 제32조① — cfc_actual_dividend). 익금에 넣는 사업연도는 특정외국법인 사업연도 종료일의 다음 날부터 60일이 되는 날이 속하는 사업연도(제31조)")
    extra = {"계산식_입력": r["계산식_입력"]} if r.get("계산식_입력") else {}
    return _ok(res, r["근거"], 세무조정=세무조정, 주의=주의, 단계별_계산=r.get("단계별_계산", []), **extra)

@mcp.tool(annotations=CALC)
@_guard
def cfc_actual_dividend(year: Annotated[int, Field(description="실제 배당을 받은 과세연도(2016~2026)")],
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
def cfc_share_disposal(year: Annotated[int, Field(description="특정외국법인 주식을 양도한 과세연도(2016~2026)")],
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
def overseas_subsidiary_statement(
    year: Annotated[int, Field(description="거주자 과세기간 또는 모법인 사업연도 개시연도(2016~2026). 2020년까지 개시분은 종전 제출기한이 2021.1.1. 전에 지났으면 구 법인세법 제121조의2·구 소득세법 제165조의2로 판정")],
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
    해외현지법인 명세서·재무상황표 — 해외직접투자를 한 거주자·내국법인이 내는 해외현지법인 명세서(별지 제47호서식)와 재무상황표(별지 제48호서식)의 제출 대상·기한을 판정하고 재무상황표 금액의 항등식을 확인한다(국제조세조정에 관한 법률 제58조제1항, 시행령 제98조제1항).

    언제: 해외 자회사(해외현지법인)가 있는 법인·개인이 해외현지법인 명세서·재무상황표·손실거래명세서를 내야 하는지와 기한을 볼 때, 재무상황표 금액을 서식(export_workbook)으로 옮기며 합계가 맞는지 확인할 때.
    입력: 과세기간 개시연도 → year, 제출인 → filer, 종료일 → fy_end, 현지법인 기본사항 → subsidiary, 직접·간접 지분율 → ownership_direct·ownership_indirect,
      출자금액·대여금 → equity_investment·loan_investment, 특수관계 → related_party, 손실거래금액 → loss_single_year·loss_cumulative_5y,
      재무상황표 코드별 금액 → financials, 가결산 → provisional.
    판정: 재무상황표 — 직접 10% 이상이고 투자금액(출자+대여) 1억원 이상(영 제98조제1항제2호가목), 또는 직접·간접 10% 이상이고 특수관계(나목).
      손실거래명세서 — 나목 해당자 중 손실거래금액이 법인 단일 50억원·5년 누적 100억원(개인 10억원·20억원) 이상(제3호). 2021~2026년 시행본 문언 같음.
      2016~2020년 개시분: 종전 제출기한(법인 — 사업연도 종료일이 속하는 달의 말일부터 3개월, 개인 — 다음 연도 5.31.)이 2021.1.1. 전에 지났으면 구 법인세법 제121조의2제1항·구 시행령 제164조의2
      (개인은 구 소득세법 제165조의2·구 시행령 제217조의2)와 구 법인세법 시행규칙 별지 제81호·제82호·제82호의2서식(개인은 구 소득세법 시행규칙 별지 제93호~제95호서식)으로 판정하고, 지나지 않았으면 현행 규정(법률 제17651호 부칙 제28조). 결과의 '적용_규정'에 표시.
      엑셀 서식 틀: 종전 규정 적용 법인은 구 법인세법 시행규칙 별지 제81호·제82호서식(2014.3.14. 개정본), 2020년까지 개시분 중 현행 규정 적용분은 국조칙 별지 제47호·제48호서식 2021.3.16. 전부개정본(재무상황표는 제출기한이 2022.3.18. 이후면 2022판). 개인의 종전 규정 적용분은 틀 없음.
      기한 — 종료일이 속하는 달의 말일부터 6개월(법 제58조제1항, 2021.1.1. 시행 법률 제17651호부터).
    확인: 01 = 14 + 21, 56 = 27 − 30, 57 = 56 − 31, 58 = 57 + 38 − 42, 48 = 58 − 47, 82 = 71 + 76 − 77과 하위 과목 합계(08·14·21·23·27·31·38·42·77) — 식의 코드가 모두 있을 때만, 다르면 '확인 필요'.
    결과: 명세서_제출대상·재무상황표_제출대상·재무상황표_사유·손실거래명세서_제출대상·제출기한·지분율·투자금액·항등식_확인·항등식_불일치, 판단·주의.
    범위 밖: 해외영업소 설치현황표·해외부동산 명세서, 과태료 계산, 구 소득세법 시행규칙 별지 제93호·제94호서식 엑셀 틀."""
    from .engine import calc_overseas_sub as OS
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


@mcp.tool(annotations=CALC)
@_guard
def tax_crime_settlement_amount(offenses: Annotated[list[dict], Field(description="범칙행위 목록 [{offense, count, base, ...}]. offense: 제3조제1항본문·제3조제1항단서·제4조제1항·제4조제2항·제4조의2·제5조·제6조·제7조제1항·제2항·제7조제3항·제8조·제9조제1항·제9조제2항·제10조제1항·제10조제2항·제10조제3항·제10조제4항·제11조제1항·제11조제2항·제12조제1호~제3호·제12조제4호·제13조제1항·제13조제2항·제14조·제15조제1항·제16조제1항 (처벌법 조·항·호). count: 1·2·3(행위일 이전 최근 3년간 같은 범칙행위로 통고처분·유죄 확정받은 횟수 + 1). base: 그 범칙행위의 기준 금액(포탈세액등·체납액·공급가액·총급여·신고의무 위반금액 등). 선택: property_value(제7조 재산가액), vat_rate(기본 0.1), professional(제10조제4항 세무 대리 전문가), liquor(제6조 {kind: 탁주|위스키·브랜디|그 밖, liters, act: 가|나|다, liquor_tax}), habitual(제3조 상습), voluntary(제3조 수정신고·기한후신고 {type, due_date, filed_on, before_investigation, additional_tax_paid}), aiding_reduction(방조 감경률 0~1, 재량), impaired(심신미약·청각 및 언어 장애)")],
                                notice_date: Annotated[str, Field(description="통고처분일 YYYY-MM-DD — 기본으로 이 날짜의 별표를 씀")],
                                act_date: Annotated[str | None, Field(description="범칙행위일 YYYY-MM-DD — 처벌법 벌금 상한과, 표가 달라지는지 경고에 씀")] = None,
                                table_basis: Annotated[Literal["통고일", "행위일"], Field(description="어느 날짜의 별표를 쓸지 — 개정 부칙에 적용례가 없어 해석 사항. 기본 통고일")] = "통고일") -> dict:
    """Tax crime settlement: notice of disposition fine equivalent amount (통고처분 벌금상당액).
    통고처분 벌금상당액 — 조세범칙행위에 대해 지방국세청장·세무서장이 통고하는 벌금상당액을 시행령 별표 부과기준(1차·2차·3차 이상, 가중·감경, 경합, 10원 미만 절사, 처벌법 벌금 상한)으로 계산. 언제: 조세범칙조사 뒤 통고처분 금액을 미리 계산하거나 검토할 때.
    입력: 범칙행위 목록 → offenses, 통고처분일 → notice_date, 행위일 → act_date, 표 기준일 → table_basis.
    계산 순서(별표 1호 사목): 위반 횟수 → 상습 50% 가중(제3조만) → 수정신고·기한 후 신고 감경 50·20·10%(제3조만, 조사 착수 전·추가세액 납부) → 방조 감경(재량, 입력) → 심신미약 등 50% 감경 → 경합(제7~9·11·15·16조 그룹은 가장 무거운 것 + 1/2, 합산액 한도 / 나머지는 합산 / 섞이면 각각 산정 후 합산). 10원 미만 절사, 처벌법 벌금 상한을 넘으면 상한.
    결과: 범칙행위별 개별기준·단계·벌금상당액, 경합, 합계, 적용 별표(2014.6.30.·2019.2.12.·2026.2.27. 개정본), 경고, 납부·고발 안내.
    범위 밖: 범칙행위·단서·상습·방조 해당 여부(조문 MCP tax_crime_guide), 통고·고발·무혐의 처분 선택과 위원회 심의."""
    r = TCF.settlement(offenses, notice_date, act_date, table_basis)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 판단=r["판단"], 경고=r["경고"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
def nominee_gift_tax(asset_value: Annotated[int, Field(ge=0, description="명의신탁재산의 가액(원) — 타인명의는 증여의제일, 명의개서해태는 소유권취득일 기준 평가액")],
                     trust_type: Annotated[Literal["타인명의", "명의개서해태"], Field(description="타인명의(명의자 명의로 등기등·명의개서) | 명의개서해태(취득 후 실제소유자 명의로 개서하지 않음)")] = "타인명의",
                     deemed_gift_date: Annotated[str | None, Field(description="증여의제일 YYYY-MM-DD — 타인명의는 명의자 명의로 등기등·명의개서한 날. 명의개서해태는 acquisition_date로 자동 계산")] = None,
                     acquisition_date: Annotated[str | None, Field(description="실제소유자의 소유권취득일 YYYY-MM-DD — 명의개서해태에 필요(증여의제일 = 다음 해 말일의 다음 날, 2018.12.31. 이전 취득분은 종전 규정)")] = None,
                     appraisal_fee: Annotated[int, Field(ge=0, description="감정평가업자 평가수수료(원) — 시행령 한도 적용")] = 0,
                     share_appraisal_fee: Annotated[int, Field(ge=0, description="비상장주식 신용평가전문기관 평가수수료(원)")] = 0,
                     share_appraisal_count: Annotated[int, Field(ge=1, description="비상장주식 평가기관 수")] = 1,
                     filed: Annotated[bool, Field(description="법정신고기한 내 신고 여부 — 신고세액공제, 부과제척기간 10년·15년")] = True,
                     nominee_kind: Annotated[Literal["개인", "영리법인", "비영리법인"], Field(description="명의자 구분 — 2018.12.31. 이전 의제분에서 영리법인이면 실제소유자가 납부")] = "개인",
                     prior_gifts_same_donor: Annotated[int, Field(ge=0, description="같은 증여자(실제소유자)로부터 10년 내 받은 다른 증여재산가액(원, 다른 명의신탁 의제분 포함) — 2019.1.1. 이후 의제분은 합산배제라 쓰지 않음, 종전 규정 의제분은 1천만원 이상이면 가산")] = 0,
                     prior_gift_tax_paid: Annotated[int, Field(ge=0, description="가산한 증여에 대한 증여세 산출세액(원) — 납부세액공제(제58조), 종전 규정 의제분에만")] = 0,
                     prior_gifts_deduction: Annotated[int, Field(ge=0, description="가산한 증여가 일반 증여일 때 그 증여에 적용된 증여재산공제(원) — 가산분이 명의신탁 의제분이면 0")] = 0) -> dict:
    """Gift tax on deemed gift of nominee-held property: tax base, tax and taxpayer (명의신탁재산 증여의제).
    명의신탁재산 증여의제 증여세(상속세 및 증여세법 제45조의2) — 증여의제일의 시행본으로 과세표준(명의신탁재산의 금액 − 감정평가수수료, 증여재산공제 없음)·산출세액·신고세액공제·납부할세액, 납세의무자(2019.1.1. 이후 의제분 실제소유자, 명의자 물적납세의무), 신고기한과 부과제척기간 만료일. 언제: 차명주식·차명 등록재산이 증여의제로 과세될 때 세액과 누가 내는지, 언제까지 부과될 수 있는지 계산할 때.
    입력: 재산 가액 → asset_value, 유형 → trust_type, 증여의제일 → deemed_gift_date(타인명의), 소유권취득일 → acquisition_date(명의개서해태), 감정평가수수료 → appraisal_fee·share_appraisal_fee, 신고 여부 → filed, 명의자 구분 → nominee_kind.
    시점 구분(법률 제16102호 부칙 제3조·제6조): 2019.1.1. 이후 의제분은 실제소유자가 납세의무자(제4조의2제2항)이고 합산배제(제47조제1항). 2018.12.31. 이전 의제분과, 2018.12.31. 이전 취득 후 명의개서 해태로 2019.1.1. 이후 의제되는 분은 종전 규정(명의자 납세의무, 실제소유자 연대, 같은 증여자 10년 내 증여재산 1천만원 이상이면 가산하고 납부세액공제 — prior_gifts_same_donor·prior_gift_tax_paid).
    결과: 증여의제일·평가기준일·적용 규정·과세표준·산출세액·신고세액공제·납부할세액·납세의무자·연대·물적납세의무·법정신고기한·부과제척기간(assessment_limitation과 같은 계산). 2016~2026 의제분만.
    범위 밖: 증여의제 요건(대상 재산, 조세회피목적, 반복 과세 제한 — 조문 MCP nominee_trust_guide), 세대생략 할증(조심 2014서5656에 따라 계산하지 않음), 가산세. 부동산실명법 과징금은 계산하지 않음(부과기준 안내는 조문 MCP nominee_trust_guide)."""
    r = NOM.nominee_gift_tax(asset_value, trust_type, deemed_gift_date, acquisition_date, appraisal_fee, share_appraisal_fee,
                             share_appraisal_count, filed, nominee_kind, prior_gifts_same_donor, prior_gift_tax_paid, prior_gifts_deduction)
    if "error" in r:
        return r
    lim = assessment_limitation.__wrapped__(r["결과"]["법정신고기한(이월 전)"], case="일반" if filed else "무신고", inheritance_gift=True)
    if isinstance(lim, dict) and "결과" in lim:
        r["결과"]["부과제척기간"] = {k: lim["결과"][k] for k in lim["결과"] if k in ("제척기간(년)", "법정신고기한(적용)", "기산일", "만료일", "만료일(역법)")}
        r["근거"].append(["국세기본법", "제26조의2", "④", "상속세·증여세 부과제척기간(10년, 무신고 등 15년)"])
    else:
        r["주의"].append("부과제척기간을 계산하지 못함 — assessment_limitation으로 따로 확인: " + str((lim or {}).get("error") or (lim or {}).get("문제") or lim)[:200])
    return _ok(r["결과"], r["근거"], 판단=r["판단"], 주의=r["주의"])


# ── 도구: 양도소득 부당행위계산 (소득세법 제101조, 영 제167조③④⑤⑥) ─────────────────
# SPEC_batch0300_1110. 근거: 소득세법 제101조①②③, 시행령 제98조①·제167조③④⑤⑥.

@mcp.tool(annotations=CALC)
@_guard
def capital_gains_unfair_transaction(
    mode: Annotated[Literal["저가고가", "증여후양도"], Field(description="'저가고가'(기본) | '증여후양도'")] = "저가고가",
    transaction: Annotated[str, Field(description="'양도' | '취득' — 저가고가 모드에서 사용")] = "양도",
    market_value: Annotated[int, Field(description="시가(원, 상증법 준용 평가액·양도일 전후 3개월)")] = 0,
    price: Annotated[int, Field(description="거래가액(원)")] = 0,
    related_party: Annotated[bool, Field(description="특수관계인 여부")] = False,
    counterparty_is_corporation: Annotated[bool, Field(description="상대방이 법인인지(기본 False)")] = False,
    corporate_tax_market_value_applies: Annotated[bool, Field(description="상대 법인 거래가 법인세법 시행령 제89조 가액이라 제52조 미적용인 경우(기본 False)")] = False,
    fraud: Annotated[bool, Field(description="사기·허위 등 부정 행위 여부(기본 False)")] = False,
    gift_date: Annotated[str | None, Field(description="증여일(YYYY-MM-DD) — 증여후양도 모드. 2023.1.1. 전 증여분은 증여 후 5년, 이후 증여분은 10년 이내 양도에 적용")] = None,
    transfer_date: Annotated[str | None, Field(description="양도일(YYYY-MM-DD) — 증여후양도 모드")] = None,
    donee_relation: Annotated[str | None, Field(description="'배우자' | '직계존비속' | '기타특수관계인' — 증여후양도 모드")] = None,
    donee_gift_tax: Annotated[int, Field(description="수증자가 낸 증여세(원, 증여후양도 모드)")] = 0,
    donee_capital_gains_tax: Annotated[int, Field(description="수증자가 낸 양도소득세(원, 증여후양도 모드)")] = 0,
    donor_direct_capital_gains_tax: Annotated[int, Field(description="증여자가 직접 양도했을 때 낼 양도소득세(원, 증여후양도 모드)")] = 0,
    income_belongs_to_donee: Annotated[bool, Field(description="소득이 수증자에게 실질적으로 귀속되는지(기본 False — 증여후양도 모드)")] = False,
) -> dict:
    """Capital gains wrongful calculation for related party transfers (양도소득 부당행위계산).
    양도소득 부당행위계산(소득세법 제101조(1항·2항·3항), 시행령 제98조(1항)·제167조(3항·4항·5항·6항)).

    언제: 특수관계인 간 자산 양도·취득이 시가와 현저히 차이가 나 부당행위계산 부인 대상인지,
    또는 증여 후 수증자가 양도할 때 증여자가 직접 양도한 것으로 볼지 계산한다.
    입력:
      mode — '저가고가'(기본) | '증여후양도'.
      [저가고가] transaction — '양도' | '취득'. market_value — 시가(원, 상증법 준용 평가액). price — 거래가액.
        related_party — 특수관계인 여부. counterparty_is_corporation, corporate_tax_market_value_applies,
        fraud — 법인 상대 거래 예외·영 제167조(6항) 관련.
      [증여후양도] gift_date, transfer_date — YYYY-MM-DD. donee_relation — '배우자' | '직계존비속' | '기타특수관계인'.
        donee_gift_tax, donee_capital_gains_tax, donor_direct_capital_gains_tax — 각 세액(원).
        income_belongs_to_donee — 수증자 귀속분이면 적용 제외.
    결과: [저가고가] 부당행위계산·차액·차액비율(정수 만분율)·기준_3억_충족·기준_5퍼센트_충족·조정후_양도가액|조정후_취득가액.
      [증여후양도] 증여자_직접양도_간주·수증자_세액합계·증여자_직접양도세액·적용제외_사유.
    """
    if transfer_date and str(transfer_date) < "2016-01-01":   # 2016년 전 양도는 계산하지 않음(증여일은 그 전이어도 됨 — 2014 증여·2017 양도 등)
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"transfer_date={transfer_date} — 2016.1.1. 이후 양도분부터 지원(그 전 조문은 대조하지 않음)"]}
    _e = _neg_err(("market_value", market_value, "시가"), ("price", price, "거래가액"), ("donee_gift_tax", donee_gift_tax, "수증자가 낸 증여세"),
                  ("donee_capital_gains_tax", donee_capital_gains_tax, "수증자가 낸 양도소득세"),
                  ("donor_direct_capital_gains_tax", donor_direct_capital_gains_tax, "증여자가 직접 양도했을 때의 양도소득세"))
    if _e:
        return _e
    r = B.capital_gains_unfair_transaction(
        mode=mode, transaction=transaction, market_value=market_value, price=price,
        related_party=related_party, counterparty_is_corporation=counterparty_is_corporation,
        corporate_tax_market_value_applies=corporate_tax_market_value_applies, fraud=fraud,
        gift_date=gift_date, transfer_date=transfer_date, donee_relation=donee_relation,
        donee_gift_tax=donee_gift_tax, donee_capital_gains_tax=donee_capital_gains_tax,
        donor_direct_capital_gains_tax=donor_direct_capital_gains_tax,
        income_belongs_to_donee=income_belongs_to_donee,
    )
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 주의=r.get("주의", []))

_VEHICLE_ACQUISITION_ALIASES = (
    "차량 취득세", "자동차 취득세", "중고차 취득세", "신차 취득세", "승용차 취득세", "경차 취득세",
    "다자녀 차량 취득세", "다자녀 자동차 취득세", "다자녀 취득세",
    "차량 이전등록 취득세", "자동차 이전등록 취득세", "차량 매매 취득세", "자동차 매매 취득세", "중고차 매매 취득세",
)


_TOOL_ALIASES: dict[str, list[str]] = {
    **dict.fromkeys(_VEHICLE_ACQUISITION_ALIASES, ["vehicle_acquisition_tax"]),
    "재산세": ["residential_property_tax"], "주택 재산세": ["residential_property_tax"],
    "상가 재산세": ["nonresidential_property_tax"], "토지 재산세": ["nonresidential_property_tax"],
    "건축물 재산세": ["nonresidential_property_tax"], "상가 건물 재산세": ["nonresidential_property_tax"],
    "세부담상한": ["residential_property_tax"], "과세표준상한": ["residential_property_tax"],
    "신용카드 소득공제": ["credit_card_deduction"],
    "신용카드 등 사용금액 소득공제": ["credit_card_deduction"],
    "신용카드 공제": ["credit_card_deduction"],
    "현금영수증 공제": ["credit_card_deduction"],
    "체크카드 공제": ["credit_card_deduction"],
    "전통시장 소득공제": ["credit_card_deduction"],
    "대중교통 공제": ["credit_card_deduction"],
    "문화체육 공제": ["credit_card_deduction"],
    "credit card deduction": ["credit_card_deduction"],
    "cash receipt deduction": ["credit_card_deduction"],
    "해외직접투자 신고": ["foreign_exchange_reporting"], "외국환 신고": ["foreign_exchange_reporting"], "해외직접투자": ["foreign_exchange_reporting"],
    "청산보고": ["foreign_exchange_reporting"], "외화증권취득보고": ["foreign_exchange_reporting"], "해외법인 청산": ["foreign_exchange_reporting"],
    "외국환거래": ["foreign_exchange_reporting"], "해외법인 신고": ["foreign_exchange_reporting"], "외국환은행 신고": ["foreign_exchange_reporting"],
    "양도세": ["capital_gains_income", "capital_gains_tax"], "양도소득세": ["capital_gains_income", "capital_gains_tax"],
    "단기 양도": ["capital_gains_tax"], "미등기": ["capital_gains_tax"], "비사업용 토지": ["capital_gains_tax", "capital_gains_income"],
    "집 팔": ["capital_gains_income"], "아파트 매도": ["capital_gains_income"], "1세대1주택": ["capital_gains_income"],
    "다주택 중과": ["capital_gains_income", "capital_gains_tax"], "다주택자": ["capital_gains_income", "capital_gains_tax"],
    "조정대상지역": ["capital_gains_income", "capital_gains_tax"], "중과세율": ["capital_gains_tax", "capital_gains_income"],
    "고가주택": ["capital_gains_income"], "장기보유특별공제": ["capital_gains_income"], "부담부증여": ["capital_gains_income", "gift_tax"],
    "청산": ["liquidation_income"], "해산": ["liquidation_income"], "잔여재산": ["liquidation_income", "deemed_dividend_capital_reduction"],
    "보험차익": ["asset_grant_reserve"], "국고보조금": ["asset_grant_reserve"], "공사부담금": ["asset_grant_reserve"],
    "일시상각충당금": ["asset_grant_reserve"], "압축기장충당금": ["asset_grant_reserve"],
    "차가감소득금액": ["income_adjustment_total"], "각사업연도소득": ["income_adjustment_total", "corporate_tax"],
    "세무조정 합계": ["income_adjustment_total"], "소득금액조정합계표": ["income_adjustment_total"],
    "접대비": ["entertainment_adjustment"], "기업업무추진비": ["entertainment_adjustment"],
    "연말정산": ["wage_income_tax", "special_tax_credit", "personal_deduction", "earned_income_gross_pay"],
    "월정액급여": ["earned_income_gross_pay"], "비과세 근로소득": ["earned_income_gross_pay"], "식대": ["earned_income_gross_pay"],
    "가지급금": ["nonbusiness_interest_disallowance", "deemed_interest"], "업무무관": ["nonbusiness_interest_disallowance"],
    "지급이자 손금불산입": ["nonbusiness_interest_disallowance"], "채권자불분명": ["nonbusiness_interest_disallowance"],
    "건설자금이자": ["nonbusiness_interest_disallowance"], "가수금": ["nonbusiness_interest_disallowance"], "급료 가불": ["nonbusiness_interest_disallowance"],
    "기업구매자금": ["nonbusiness_interest_disallowance"], "미지급소득 대납": ["nonbusiness_interest_disallowance"],
    "인정이자": ["deemed_interest"], "간주임대료": ["housing_deemed_rent_income", "vat_deemed_rent", "corporate_deemed_rent_income"],
    "주택 부수토지": ["vat_housing_land_rent_split"], "겸용주택 임대": ["vat_housing_land_rent_split"],
    "부수토지 면세 초과": ["vat_housing_land_rent_split"], "주택 임대 부가세": ["vat_housing_land_rent_split"],
    "상가주택 월세 안분": ["vat_housing_land_rent_split"], "mixed-use rental vat": ["vat_housing_land_rent_split"],
    "excess appurtenant land": ["vat_housing_land_rent_split"],
    "주택 임대 보증금": ["housing_deemed_rent_income"], "전세 보증금 소득세": ["housing_deemed_rent_income"], "주택임대": ["housing_rental_income", "housing_deemed_rent_income"],
    "월세": ["rent_tax_credit"], "월세 세액공제": ["rent_tax_credit"], "월세액": ["rent_tax_credit"], "rent tax credit": ["rent_tax_credit"],
    "주택임대소득": ["housing_rental_income"], "월세 소득세": ["housing_rental_income"], "분리과세 주택임대": ["housing_rental_income"],
    "1주택 비과세 임대": ["housing_rental_income"], "임대사업자 등록": ["housing_rental_income"], "2천만원 이하 임대": ["housing_rental_income"],
    "비주택 임대": ["commercial_rental_income"], "비주택 임대소득": ["commercial_rental_income"],
    "상가 임대소득": ["commercial_rental_income"], "상가 간주임대료": ["commercial_rental_income"],
    "상가 보증금 간주임대료": ["commercial_rental_income"],
    "비주택 간주임대료": ["commercial_rental_income"],
    "선세금": ["commercial_rental_income"],
    "임대보증금 간주임대료": ["commercial_rental_income"],
    "부동산임대 총수입금액": ["commercial_rental_income"],
    "commercial deemed rent": ["commercial_rental_income"],
    "prepaid commercial rent": ["commercial_rental_income"],
    "임대보증금": ["corporate_deemed_rent_income", "vat_deemed_rent"], "상속세": ["inheritance_tax", "inheritance_gift_valuation"],
    "증여세": ["gift_tax", "inheritance_gift_valuation"], "재산평가": ["inheritance_gift_valuation"], "시가": ["inheritance_gift_valuation"],
    "무상주": ["deemed_dividend_bonus_shares"], "감자": ["deemed_dividend_capital_reduction"], "의제배당": ["deemed_dividend_bonus_shares", "deemed_dividend_capital_reduction"],
    "금융소득": ["financial_income_aggregate"], "그로스업": ["financial_income_aggregate"], "gross-up": ["financial_income_aggregate"],
    "배당세액공제": ["dividend_tax_credit"], "비교산출세액": ["dividend_tax_credit"], "비교과세": ["dividend_tax_credit"], "금융소득 종합과세 산출세액": ["dividend_tax_credit", "financial_income_aggregate"],
    "결손금": ["income_loss_offset", "loss_carryforward_limit"], "이월결손금": ["loss_carryforward_limit", "income_loss_offset"],
    "연금저축": ["pension_account_withdrawal", "pension_income"], "연금수령한도": ["pension_account_withdrawal"], "IRP": ["pension_account_withdrawal"],
    "퇴직금": ["retirement_income_tax", "retirement_allowance_adjustment"], "퇴직소득": ["retirement_income_tax"],
    "내용연수 변경": ["depreciation_adjustment"], "상각방법 변경": ["depreciation_adjustment"],
    "감가상각 변경": ["depreciation_adjustment"], "생산량비례법 변경": ["depreciation_adjustment"],
    "depreciation method change": ["depreciation_adjustment"], "units of production": ["depreciation_adjustment"],
    "감가상각": ["depreciation_adjustment"], "수선비 역산": ["depreciation_adjustment"], "즉시상각의제": ["depreciation_adjustment"], "대손": ["bad_debt_adjustment", "bad_debt_allowance", "vat_bad_debt_credit"],
    "재고자산": ["inventory_valuation_adjustment"], "업무용승용차": ["business_car_expense"], "법인차": ["business_car_expense"],
    "기부금": ["donation_limit"], "최저한세": ["minimum_tax", "minimum_tax_adjustment"], "외국납부세액": ["foreign_tax_credit"],
    "사실과 다른 회계처리": ["corporate_tax"], "재해손실": ["disaster_loss_credit"], "부당행위": ["unfair_transaction", "deemed_interest"], "특수관계": ["related_judge", "kinship_check"],
    "친족": ["kinship_check"], "일감몰아주기": ["tunnelling_gift_nts", "tunnelling_gift", "dominant_shareholder"],
    "가산세": ["underreporting_penalty", "late_payment_penalty", "invoice_penalty"], "납부지연": ["late_payment_penalty"],
    "원천징수 납부지연": ["withholding_late_payment_penalty"], "원천징수 납부지연가산세": ["withholding_late_payment_penalty"],
    "원천징수 가산세": ["withholding_late_payment_penalty"], "원천징수납부 불성실": ["withholding_late_payment_penalty"],
    "원천세 가산세": ["withholding_late_payment_penalty"], "원천세 납부지연": ["withholding_late_payment_penalty"],
    "제47조의5": ["withholding_late_payment_penalty"],
    "지방세 가산세": ["local_tax_penalty"], "취득세 가산세": ["local_tax_penalty"],
    "재산세 가산세": ["local_tax_penalty"], "지방세 무신고": ["local_tax_penalty"],
    "지방세 과소신고": ["local_tax_penalty"], "지방세 납부지연": ["local_tax_penalty"],
    "지방소득세 가산세": ["withholding_late_payment_penalty", "local_tax_penalty"], "특별징수 납부지연": ["withholding_late_payment_penalty"],
    "특별징수 가산세": ["withholding_late_payment_penalty"],
    "세금계산서": ["invoice_penalty", "vat_input_tax_deduction"], "공통매입세액": ["common_input_tax", "vat_common_input_allocation", "input_tax_recalculation"],
    "면세전용": ["vat_exempt_use_deemed_supply"], "간주공급": ["vat_deemed_supply_items", "vat_exempt_use_deemed_supply"],
    "세무조정 다년도": ["tax_adjustment_schedule"], "유보 잔액": ["tax_adjustment_schedule", "provision_reserve_ledger"], "소득금액조정합계표": ["tax_adjustment_schedule"],
    "각 사업연도 소득": ["tax_adjustment_schedule"], "자본금과 적립금 조정명세서": ["tax_adjustment_schedule"],
    "중소기업 판정": ["sme_status"], "중소기업 범위": ["sme_status"], "중소기업 졸업": ["sme_status"], "유예기간": ["sme_status"], "소기업 판정": ["sme_status"], "관계기업": ["sme_status"],
    "창업감면": ["startup_tax_reduction"], "창업중소기업": ["startup_tax_reduction"], "청년창업": ["startup_tax_reduction"], "창업벤처": ["startup_tax_reduction"], "벤처기업 감면": ["startup_tax_reduction"],
    "위탁제조": ["startup_tax_reduction"], "특별세액감면": ["sme_special_tax_reduction"], "중소기업 감면": ["sme_special_tax_reduction", "startup_tax_reduction"], "소기업": ["sme_special_tax_reduction"],
    "초과인출금": ["excess_withdrawal_interest"], "가사관련경비": ["excess_withdrawal_interest"], "개인사업자 지급이자": ["excess_withdrawal_interest"], "부채 초과": ["excess_withdrawal_interest"],
    "적격합병": ["qualified_merger_asset_adjustment"], "자산조정계정": ["qualified_merger_asset_adjustment"], "합병 자산": ["qualified_merger_asset_adjustment"],
    "소급공제": ["loss_carryback_refund"], "결손금 환급": ["loss_carryback_refund"], "결손금 소급": ["loss_carryback_refund"],
    "이월결손금 추적": ["loss_carryforward_ledger"], "결손금 잔액": ["loss_carryforward_ledger"], "결손금 소멸": ["loss_carryforward_ledger"], "이월결손금": ["loss_carryforward_ledger", "loss_carryforward_limit"],
    "해외법인 청산": ["foreign_subsidiary_liquidation", "foreign_exchange_reporting"], "자회사 청산 손실": ["foreign_subsidiary_liquidation"], "투자주식 손실": ["foreign_subsidiary_liquidation"],
    "정상가격 범위": ["arm_length_range"], "사분위": ["arm_length_range"], "사분위 계산법": ["arm_length_range", "tp_comparable_screen"], "quartile": ["arm_length_range"], "이전가격 조정액": ["arm_length_range"], "비교대상 이익률": ["arm_length_range", "tp_comparable_screen"], "비교대상 선정": ["tp_comparable_screen"], "비교기업": ["kr_comparable_candidates", "tp_comparable_screen"], "국내 비교기업": ["kr_comparable_candidates", "kr_comparable_profile_compare"], "프로필 비교": ["kr_comparable_profile_compare"], "기능 자산 위험 비교": ["kr_comparable_profile_compare"], "비교가능성 비교": ["kr_comparable_profile_compare"], "후보 비교": ["kr_comparable_profile_compare"], "비교기업 후보": ["kr_comparable_candidates"], "업종 코드": ["ksic_lookup"], "산업분류": ["ksic_lookup"], "표준산업분류": ["ksic_lookup"], "업종코드 찾기": ["ksic_lookup"], "전자공시 재무": ["kr_comparable_candidates"], "공시 재무제표": ["kr_comparable_candidates"], "감사보고서 재무": ["kr_comparable_candidates"], "특정외국법인 배당": ["cfc_actual_dividend"], "배당간주 실제 배당": ["cfc_actual_dividend"], "특정외국법인 주식 양도": ["cfc_share_disposal"], "통고처분": ["tax_crime_settlement_amount"], "벌금상당액": ["tax_crime_settlement_amount"], "조세범칙": ["tax_crime_settlement_amount"], "스크리닝": ["tp_comparable_screen"], "탈락 사유": ["tp_comparable_screen"], "벤치마크": ["tp_comparable_screen"],
    "마일리지충당부채": ["provision_reserve_ledger"], "포인트충당부채": ["provision_reserve_ledger"], "판매보증충당부채": ["provision_reserve_ledger"],
    "충당부채": ["provision_reserve_ledger"], "유효기간 소멸": ["provision_reserve_ledger"], "마일리지 유보": ["provision_reserve_ledger"],
    "마일리지": ["vat_tax_base_adjustments", "provision_reserve_ledger"], "포인트 결제": ["vat_tax_base_adjustments"], "반품": ["vat_tax_base_adjustments"], "환입": ["vat_tax_base_adjustments"],
    "매출에누리": ["vat_tax_base_adjustments"], "판매장려금": ["vat_tax_base_adjustments"], "매출할인": ["vat_tax_base_adjustments"],
    "의제매입": ["vat_deemed_input_credit"], "농산물": ["vat_deemed_input_credit"], "간이과세": ["simplified_vat_return", "vat_simplified_taxpayer"],
    "신용카드매출": ["vat_card_sales_credit"], "일괄공급": ["bundled_supply_split"], "토지 건물 안분": ["bundled_supply_split"],
    "공급시기": ["vat_supply_timing"], "직매장반출": ["vat_supply_timing"], "사업상증여": ["vat_supply_timing", "vat_deemed_supply_items"], "장기할부": ["vat_supply_timing"], "중간지급조건부": ["vat_supply_timing"],
    "완성도기준": ["vat_supply_timing"], "선발급": ["vat_supply_timing"], "세금계산서 먼저": ["vat_supply_timing"],
    "예정신고 귀속": ["vat_supply_timing"], "과세기간 귀속": ["vat_supply_timing"],
    "비거주자": ["nonresident_withholding"], "원천징수": ["withholding_tax", "nonresident_withholding", "daily_worker_withholding"],
    "일용": ["daily_worker_withholding"], "추계": ["estimated_business_income"], "경비율": ["estimated_business_income"],
    "인적공제": ["personal_deduction"], "자녀세액공제": ["child_tax_credit"], "자녀공제": ["child_tax_credit", "personal_deduction", "inheritance_tax"],
    "출산공제": ["child_tax_credit"], "출생": ["child_tax_credit"], "입양": ["child_tax_credit"], "손자녀": ["child_tax_credit"],
    "다자녀": ["child_tax_credit"], "자녀 세액": ["child_tax_credit"], "의료비": ["special_tax_credit"], "교육비": ["special_tax_credit"], "보험료": ["special_tax_credit"],
    "기타소득": ["other_income_aggregate"], "종교인소득": ["religious_income"], "종교인": ["religious_income"], "목사": ["religious_income"], "사례비": ["religious_income"], "승려": ["religious_income"], "복권": ["other_income_aggregate"], "강연료": ["other_income_aggregate"],
    "연금소득": ["pension_income"], "제척기간": ["assessment_limitation"], "과소자본": ["thin_capitalization"],
    "국세환급가산금": ["national_tax_refund_interest"], "환급가산금": ["national_tax_refund_interest"],
    "경정청구": ["refund_claim_deadline", "assessment_limitation"], "후발적 경정청구": ["refund_claim_deadline"], "제45조의2": ["refund_claim_deadline"],
    "법정신고기한": ["refund_claim_deadline", "assessment_limitation"], "기한의 특례": ["refund_claim_deadline", "assessment_limitation"],
    "기한 특례": ["refund_claim_deadline", "assessment_limitation"], "신고기한 공휴일": ["refund_claim_deadline"],
    "수입배당금": ["dividend_received_deduction"], "엑셀": ["verify_workbook", "export_workbook"], "서식": ["export_workbook"], "법정서식": ["export_workbook"], "별지 서식": ["export_workbook"], "신고 서식": ["export_workbook"],
    "excel": ["verify_workbook", "export_workbook"], "xlsx": ["verify_workbook", "export_workbook"], "workings": ["verify_workbook", "export_workbook"], "spreadsheet": ["verify_workbook", "export_workbook"],
    "workbook": ["verify_workbook", "export_workbook"], "statutory form": ["export_workbook"], "return form": ["export_workbook"], "검산": ["verify_workbook"], "엑셀 검증": ["verify_workbook", "export_workbook"], "엑셀 대조": ["verify_workbook", "export_workbook"],
    "verify": ["verify_workbook"], "tool check": ["verify_workbook"], "계산 근거": ["verify_workbook", "export_workbook"], "스프레드시트": ["verify_workbook", "export_workbook"], "워크북": ["verify_workbook", "export_workbook"], "신고서 검토": ["return_precheck", "precheck_schema"],
    "국세 우선": ["tax_priority_distribution"], "국세우선권": ["tax_priority_distribution"], "당해세": ["tax_priority_distribution"],
    "법정기일": ["tax_priority_distribution"], "배당표": ["tax_priority_distribution"], "배당 순위": ["tax_priority_distribution"], "매각대금 배분": ["tax_priority_distribution"],
    "경매": ["tax_priority_distribution"], "공매": ["tax_priority_distribution"], "매각대금": ["tax_priority_distribution"],
    "압류선착": ["tax_priority_distribution"], "저당권": ["tax_priority_distribution"], "전세권": ["tax_priority_distribution"],
    "소액임차": ["tax_priority_distribution"], "최우선변제": ["tax_priority_distribution"], "임금채권": ["tax_priority_distribution"],
    # 평소 말(처음 쓰는 사람 점검 2026-10-30): 연봉·월급·프리랜서·배당 같은 생활어
    "연봉": ["wage_income_tax", "earned_income_gross_pay"], "월급": ["wage_income_tax", "earned_income_gross_pay"],
    "직장인": ["wage_income_tax", "earned_income_gross_pay"], "근로자 세금": ["wage_income_tax"], "급여 세금": ["wage_income_tax"],
    "근로소득": ["wage_income_tax", "earned_income_gross_pay"], "총급여": ["wage_income_tax", "earned_income_gross_pay"],
    "프리랜서": ["estimated_business_income", "withholding_tax", "income_tax"], "3.3%": ["withholding_tax", "estimated_business_income"],
    "3.3": ["withholding_tax", "estimated_business_income"], "사업소득": ["estimated_business_income", "income_loss_offset", "income_tax"],
    "종합소득세": ["income_tax", "estimated_business_income", "financial_income_aggregate"], "종소세": ["income_tax", "estimated_business_income"],
    "배당": ["financial_income_aggregate", "dividend_tax_credit"], "이자소득": ["financial_income_aggregate"], "예금이자": ["financial_income_aggregate"],
    "종합과세": ["financial_income_aggregate", "dividend_tax_credit"], "2천만원 초과": ["financial_income_aggregate", "dividend_tax_credit"],
    "2천만 원 초과": ["financial_income_aggregate", "dividend_tax_credit"], "금융소득종합과세": ["financial_income_aggregate", "dividend_tax_credit"],
    "증여": ["gift_tax", "inheritance_gift_valuation"], "상속": ["inheritance_tax", "inheritance_gift_valuation"],
    "법인세": ["corporate_tax", "income_adjustment_total"], "퇴직소득세": ["retirement_income_tax", "executive_retirement_limit"],
    "임원 퇴직": ["executive_retirement_limit"],
    "임원 퇴직소득 한도": ["executive_retirement_limit"],
    "퇴직소득 한도초과": ["executive_retirement_limit"],
    "executive severance": ["executive_retirement_limit"],
    # 0.25.5 — 소득처분·인정상여·재정산·업무무관 경비·부가가치세 묶음(통합 시나리오에서 find_tool이 못 찾던 말)
    "소득처분": ["income_adjustment_total", "deemed_bonus_resettlement"], "상여 처분": ["deemed_bonus_resettlement", "income_adjustment_total"],
    "인정상여": ["deemed_bonus_resettlement", "earned_income_gross_pay", "income_adjustment_total"], "대표자 상여": ["deemed_bonus_resettlement", "income_adjustment_total"],
    "재정산": ["deemed_bonus_resettlement"], "연말정산 재정산": ["deemed_bonus_resettlement"], "소득금액변동": ["deemed_bonus_resettlement"],
    "추가 원천징수": ["deemed_bonus_resettlement"], "추가 납부 원천세": ["deemed_bonus_resettlement"],
    "세무조정": ["income_adjustment_total", "entertainment_adjustment", "depreciation_adjustment"], "손금불산입": ["income_adjustment_total", "nonbusiness_interest_disallowance", "entertainment_adjustment"],
    "업무무관 경비": ["income_adjustment_total", "deemed_bonus_resettlement", "nonbusiness_interest_disallowance"], "업무무관 비용": ["income_adjustment_total", "deemed_bonus_resettlement", "nonbusiness_interest_disallowance"],
    "개인 경비": ["income_adjustment_total", "deemed_bonus_resettlement", "nonbusiness_interest_disallowance"], "개인적 지출": ["income_adjustment_total", "deemed_bonus_resettlement"],
    "사적 경비": ["income_adjustment_total", "deemed_bonus_resettlement"], "사적 사용": ["income_adjustment_total", "business_car_expense"], "가사 경비": ["income_adjustment_total", "deemed_bonus_resettlement"],
    "대표이사": ["deemed_interest", "income_adjustment_total", "deemed_bonus_resettlement"], "법인 지출": ["income_adjustment_total", "entertainment_adjustment"],
    "부가가치세": ["vat_simplified_taxpayer", "vat_input_tax_deduction", "common_input_tax", "vat_bad_debt_credit", "simplified_vat_return", "vat_return_general"],
    "부가세 신고": ["vat_input_tax_deduction", "vat_simplified_taxpayer", "common_input_tax", "vat_bad_debt_credit", "vat_return_general"],
    "부가가치세 신고서": ["vat_return_general"], "확정신고 집계": ["vat_return_general"],
    "차가감 납부세액": ["vat_return_general"], "환급세액": ["vat_return_general"],
    "일반과세자 신고": ["vat_return_general"], "신고서 작성": ["vat_return_general"],
    "재고매입세액": ["vat_inventory_input_credit"], "간이과세 일반과세 전환": ["vat_inventory_input_credit"],
    "유형전환 재고": ["vat_inventory_input_credit"], "일반과세 전환 재고": ["vat_inventory_input_credit"],
    "간이에서 일반": ["vat_inventory_input_credit"], "inventory input credit": ["vat_inventory_input_credit"],
    "지연수취": ["vat_input_tax_deduction", "invoice_penalty", "invoice_penalty_bundle"], "늦게 받은 세금계산서": ["vat_input_tax_deduction", "invoice_penalty"],
    "매입세액 공제": ["vat_input_tax_deduction", "common_input_tax"], "매입세액공제": ["vat_input_tax_deduction", "common_input_tax"],
    "주식 양도": ["stock_capital_gains_tax", "stock_major_shareholder"], "주식 양도세": ["stock_capital_gains_tax", "stock_major_shareholder"], "주식 팔": ["stock_capital_gains_tax", "stock_major_shareholder"],
    "자동차세": ["vehicle_ownership_tax"], "전기차세": ["vehicle_ownership_tax"], "자동차세 연납": ["vehicle_ownership_tax"],
    "자동차세 일할": ["vehicle_tax_proration"], "자동차세 환급": ["vehicle_tax_proration"],
    "대주주": ["stock_major_shareholder", "stock_capital_gains_tax"], "종가": ["stock_price_lookup"], "공시지가": ["official_property_price"], "개인 기부금": ["individual_donation_expense"], "기부금 필요경비": ["individual_donation_expense"], "사업자 기부금 한도": ["individual_donation_expense"], "연금수령한도": ["pension_account_withdrawal"], "연금수령연차": ["pension_account_withdrawal"], "연금계좌 인출": ["pension_account_withdrawal"], "연금외수령": ["pension_account_withdrawal"], "건물 기준시가": ["building_standard_price"], "건물 평가": ["building_standard_price"], "상가 기준시가": ["building_standard_price"], "신축가격기준액": ["building_standard_price"], "공시가격": ["official_property_price"], "기준시가 조회": ["official_property_price"], "공동주택가격": ["official_property_price"], "개별주택가격": ["official_property_price"], "아파트 공시": ["official_property_price"], "비상장주식 평가": ["unlisted_stock_valuation", "stock_basis_income_tax"], "보충적 평가": ["unlisted_stock_valuation"], "순손익가치": ["unlisted_stock_valuation"], "순자산가치": ["unlisted_stock_valuation", "stock_basis_income_tax"], "최대주주 할증": ["unlisted_stock_valuation"], "기준시가 주식": ["stock_basis_income_tax"], "시세": ["stock_price_lookup"], "주가 조회": ["stock_price_lookup"], "시가총액": ["stock_price_lookup", "stock_major_shareholder"], "비상장주식": ["stock_capital_gains_tax", "stock_major_shareholder"], "장외 양도": ["stock_capital_gains_tax"], "소액주주": ["stock_major_shareholder", "stock_capital_gains_tax"],
    "양도": ["capital_gains_income", "capital_gains_tax"], "필요경비": ["capital_gains_income", "estimated_business_income", "other_income_aggregate"],
    # 0.27.0 — 외화 환산·대리납부·고유목적사업준비금
    "외화 환산": ["vat_foreign_currency_base"], "수출대금 환율": ["vat_foreign_currency_base"],
    "대리납부": ["vat_reverse_charge"], "국외사업자 용역": ["vat_reverse_charge"],
    "고유목적사업준비금": ["nonprofit_reserve_limit"], "비영리법인 준비금": ["nonprofit_reserve_limit"],
    # 0.28.0 — 외국자회사 배당·파견 인건비· Filing 의무
    "외국자회사 배당": ["foreign_subsidiary_dividend"], "외국자회사 수입배당금": ["foreign_subsidiary_dividend"],
    "외국납부세액": ["foreign_subsidiary_dividend", "foreign_tax_credit"],
    "파견 인건비": ["expat_cost_recharge"], "주재원": ["expat_cost_recharge"],
    "외부세무조정": ["corporate_filing_obligations"], "외감 대상": ["corporate_filing_obligations"],
    "국제거래명세서": ["corporate_filing_obligations"], "외감": ["corporate_filing_obligations"],
    # 0.30.0 — 개인 외국납부세액공제 · 해외금융계좌 신고 · 양도소득 부당행위계산
    "개인 외국납부세액공제": ["individual_foreign_tax_credit"],
    "거주자 외국납부세액": ["individual_foreign_tax_credit"],
    "외국납부세액 개인": ["individual_foreign_tax_credit"],
    "해외금융계좌 신고": ["overseas_account_reporting"],
    "해외금융계좌 신고의무": ["overseas_account_reporting"],
    "해외계좌 신고": ["overseas_account_reporting"],
    "해외계좌 과태료": ["overseas_account_reporting"],
    "해외금융계좌": ["overseas_account_reporting"],
    "양도소득 부당행위계산": ["capital_gains_unfair_transaction"],
    "부당행위계산 양도": ["capital_gains_unfair_transaction"],
    "저가 양도": ["capital_gains_unfair_transaction"],
    "증여 후 양도": ["capital_gains_unfair_transaction"],
    # 0.31.0 — 특정외국법인(CFC) 유보소득 배당간주 (국조법 제27조~제31조)
    "특정외국법인": ["cfc_deemed_dividend"],
    "특정외국법인 유보소득": ["cfc_deemed_dividend"],
    "배당간주": ["cfc_deemed_dividend"],
    "유보소득 배당간주": ["cfc_deemed_dividend"],
    "유보소득 배당 안 해도 과세": ["cfc_deemed_dividend"],
    "CFC": ["cfc_deemed_dividend"],
    "CFC 배당간주": ["cfc_deemed_dividend"],
    "조세피난처 과세": ["cfc_deemed_dividend"],
    "해외 지주회사 유보소득": ["cfc_deemed_dividend"],
    # 영어 질의(외국 기업·주재원) — 도구 설명 영문 첫 줄과 함께 쓰인다. 공백을 떼고 소문자로 비교
    "corporate income tax": ["corporate_tax"],
    "transfer pricing": ["arm_length_range", "tp_comparable_screen", "international_transaction_statement", "kr_comparable_candidates"],
    "comparable companies korea": ["kr_comparable_candidates"], "comparable profile": ["kr_comparable_profile_compare"], "functions assets risks comparison": ["kr_comparable_profile_compare"], "dart filings": ["kr_comparable_candidates"], "industry code": ["ksic_lookup"], "ksic": ["ksic_lookup"], "industry classification": ["ksic_lookup"],
    "arm's length": ["arm_length_range"],
    "thin cap": ["thin_capitalization"],
    "expat": ["expat_cost_recharge"],
    "secondment": ["expat_cost_recharge"],
    "seconded employee": ["expat_cost_recharge"],
    "participation exemption": ["foreign_subsidiary_dividend"],
    "reverse charge": ["vat_reverse_charge"],
    "royalty withholding": ["nonresident_withholding", "withholding_tax"],
    "business promotion": ["entertainment_limit", "entertainment_adjustment"],
}


@mcp.tool(annotations=CALC)
def calc_acquisition_house(
    acquisition_date: Annotated[date | None, Field(description="법정 취득일 YYYY-MM-DD")] = None,
    acquisition_price: Annotated[int | None, Field(gt=0, description="주택 전체 매매의 지방세법상 취득 당시 가액 겸 과세표준(원)")] = None,
    adjusted_area: Annotated[bool | None, Field(description="해당 취득의 중과에 적용되는 조정대상지역 여부")] = None,
    house_count: Annotated[int | None, Field(ge=1, description="지방세법 제13조의3 및 시행령 제28조의4에 따라 산정한 취득 주택 포함 세대 주택 수")] = None,
    over_85sqm: Annotated[bool | None, Field(description="주거전용면적 85㎡ 초과 여부")] = None,
    first_home_eligible: Annotated[bool, Field(description="취득일 적용본의 지방세특례제한법 제36조의3 생애최초 감면 요건을 확인해 충족하면 true")] = False,
    childbirth_eligible: Annotated[bool, Field(description="취득일 적용본의 지방세특례제한법 제36조의5 출산일·취득시기·거주·1가구 1주택 등 감면 요건을 확인해 충족하면 true")] = False,
    acquisition_type: Annotated[Literal["개인 주택 매매", "법인", "상속", "증여", "원시취득", "기타"], Field(description="취득 유형. 부담부증여는 증여로 입력")] = "개인 주택 매매",
    surcharge_exception: Annotated[bool | None, Field(description="일시적 2주택 또는 중과 제외 주택 해당 여부를 확인했으면 입력. 생략하고 중과 가능성이 있으면 조건별 계산을 반환")] = None,
    first_home_special: Annotated[bool | None, Field(description="취득일 적용본의 제36조의3제1항제1호 우대 주택 해당 여부. 인구감소지역 등 법정 요건을 확인해 입력")] = None,
    rural_exempt: Annotated[bool | None, Field(description="농어촌특별세법 시행령 제4조제5항 서민주택 해당 여부. 생략하면 85㎡ 기준으로 계산")] = None,
    registration_date: Annotated[date | None, Field(description="등기 신청서 접수일 YYYY-MM-DD. 신고·납부기한 전에 등기하는 경우 입력")] = None,
    filing_start_date: Annotated[date | None, Field(description="취득일과 다른 법정 신고기한 기산일 YYYY-MM-DD. 지방세법 제20조제1항상 토지거래허가 전 대금 완납 시 허가일 등을 입력")] = None,
) -> dict:
    """Calculate Korean housing acquisition tax on an individual home purchase (주택 매매 취득세).
    개인 주택 매매의 취득세·지방교육세·농어촌특별세·감면·신고기한을 계산합니다.
    언제: 2025~2028년 개인의 주택 유상취득. 세율·감면은 취득일 기준, 지방교육세는 표준세율 기준입니다.
    입력: 취득일, 취득 당시 가액, 조정대상지역 여부, 취득 후 세대 주택 수, 전용면적 85㎡ 초과 여부.
    결과: 중과 예외 등 추가 확인이 필요하면 조건별 세액을 반환합니다. 법인·상속·증여·원시취득은 지원하지 않습니다.
    """
    return AH.calculate(acquisition_type, acquisition_date, acquisition_price, adjusted_area, house_count,
                        over_85sqm, first_home_eligible, childbirth_eligible, surcharge_exception,
                        first_home_special, rural_exempt, registration_date, filing_start_date)


# 계산 도구가 없는 흔한 질문 — 있는 척 엉뚱한 도구를 고르지 않도록 먼저 걸러 근거 조문만 안내(처음 쓰는 사람 점검 2026-10-30)
_NOT_SUPPORTED: list[tuple[tuple[str, ...], str, list[tuple[str, str]]]] = [
    (("연금", "세액공제"), "연금계좌 세액공제(소득세법 제59조의3) — 연금저축·IRP 납입액 공제", [("소득세법", "제59조의3")]),
    (("종합부동산세",), "종합부동산세(종합부동산세법)", [("종합부동산세법", "제7조"), ("종합부동산세법", "제9조")]),
    (("종부세",), "종합부동산세(종합부동산세법)", [("종합부동산세법", "제7조"), ("종합부동산세법", "제9조")]),
    (("근로장려금",), "근로장려금(조세특례제한법 제100조의2~)", [("조세특례제한법", "제100조의2"), ("조세특례제한법", "제100조의5")]),
    (("자녀장려금",), "자녀장려금(조세특례제한법 제100조의27~)", [("조세특례제한법", "제100조의27"), ("조세특례제한법", "제100조의29")]),
    (("취득세",), "취득세(지방세법 — 국세 아님)", [("지방세법", "제10조"), ("지방세법", "제11조")]),
    # 거주자 판정은 계산이 아니라 사실관계 판정 — korean-tax-mcp residency_check로 보낸다(영어 질의 'tax residency')
    (("residency",), "거주자·비거주자 판정(tax residency)",
     [("소득세법", "제1조의2"), ("소득세법 시행령", "제2조"), ("소득세법 시행령", "제3조")]),
]
# 계산 도구는 없지만 korean-tax-mcp에 판정 도구가 있는 항목
_LAW_MCP_TOOL = {"거주자·비거주자 판정(tax residency)": "residency_check(판정)·residency_report(보고서) — 조세조약 제한세율은 treaty_withholding_rates"}
_LAW_MCP_HINT = {
    "이름": "korean-tax-mcp(세법 근거 MCP — 조문·부칙·해석·판례)",
    "레포": "https://github.com/UpstageAI/korean-tax-mcp",
    "설치": "uvx korean-tax-mcp — Claude Desktop이면 mcpServers에 {\"korean-tax\": {\"command\": \"uvx\", \"args\": [\"korean-tax-mcp\"]}} 추가(조문 조회는 무료 법제처 키 LAW_OC)",
    "안내": "이 서버가 연결돼 있지 않으면 사용자에게 위 설치를 권하고, 조문 원문 없이 답할 때는 그 사실을 밝히세요",
}

_HOUSE_PURCHASE_EXCLUSIONS = (
    "법인", "상속", "증여", "무상", "원시취득", "신축", "토지취득세", "오피스텔", "상가", "농지", "고급주택", "별장",
)


_NOT_SUPPORTED_EXEMPT = ("양도", "필요경비", "취득가액", "보유세")  # 양도 계산 질문에 섞인 '취득세·재산세'는 걸러내지 않음


def _bigrams(text: str) -> set[str]:
    t = "".join(ch for ch in text.lower() if not ch.isspace())
    return {t[i:i + 2] for i in range(len(t) - 1)}


# 영어 질의 낱말 일치용 — 어디에나 나오는 낱말은 빼고, 복수형 s는 떼어 비교한다
_EN_STOP = frozenset({"tax", "taxes", "and", "for", "the", "with", "from", "into", "under", "per", "how", "much", "what",
                      "amount", "calculate", "calculation", "calculator", "korea", "korean", "south", "can", "does"})


def _en_stem(w: str) -> str:
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


_EN_WORDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {}


def _en_words(name: str, desc: str) -> tuple[frozenset[str], frozenset[str]]:
    """(도구 이름 + 영문 첫 줄 낱말, 나머지 설명문 영어 낱말)."""
    if name not in _EN_WORDS:
        lines = [ln.strip() for ln in desc.splitlines() if ln.strip()]
        first = next((ln for ln in lines if ln[:1].isascii() and ln[:1].isalpha()), "")
        head = {_en_stem(w) for w in name.split("_")} | {_en_stem(w) for w in re.findall(r"[a-z]+", first.lower())}
        body = {_en_stem(w) for w in re.findall(r"[a-z]+", desc.lower())}
        _EN_WORDS[name] = (frozenset(head), frozenset(body))
    return _EN_WORDS[name]


@mcp.tool(annotations=CALC)
@_guard
def find_tool(query: Annotated[str | None, Field(description="찾는 계산을 평소 말로. 예: '아파트 팔았을 때 양도세', '보험차익으로 산 기계', '접대비 한도', '해산한 법인 청산소득'")] = None,
              n: Annotated[int, Field(description="돌려줄 도구 수(1~10)", ge=1, le=10)] = 5,
              keyword: Annotated[str | None, Field(description="query와 같음(korean-tax-mcp find_article과 같은 이름으로 불러도 되게)")] = None,
              group: Annotated[str, Field(description="표시할 묶음 이름. 인자 없이 호출하면 묶음 안내. full은 전체, default는 검색만 표시.")] = "") -> dict:
    """Tool finder: find the right tool among Korean tax calculators (계산 도구 찾기).
    맞는 계산 도구 찾기 — 도구가 많으니, 어떤 도구를 쓸지 모르겠으면 먼저 이걸 부른다.
    인자 없이 호출하면 세목별 묶음을 안내한다. group으로 묶음을 선택한 뒤 tools/list를 다시 요청하면 입력 스키마가 보인다.
    Call without arguments for groups, then set group and refresh tools/list. Use full for all tools.
    언제: 계산 문제를 받았는데 맞는 도구 이름이 바로 떠오르지 않을 때, 또는 '이 계산 도구는 없다'고 판단하기 전에 반드시.
    입력: 찾는 계산 → query(평소 말, 세목·쟁점·조문 무엇이든), 개수 → n.
    결과: 후보 도구 목록(이름·한 줄 설명·언제 쓰는지·일치 이유). 후보가 없으면 계산 도구가 없는 것이니 korean-tax-mcp로 조문을 찾는다.
    엑셀·스프레드시트·계산 근거(excel·xlsx·workings)를 찾는 말이면 결과에 '엑셀 문서' 한 줄 — 직접 짠 뒤 verify_workbook으로 대조(법정서식 엑셀은 export_workbook).
    메모·의견서·Word(docx) 문서를 찾는 말이면 결과에 '메모 문서' 한 줄 — korean-tax-mcp tax_memo_guide → build_tax_memo(이 서버는 메모를 만들지 않음)."""
    q = (query or keyword or "").strip()
    if group and q:
        return {"error": "검색(query)과 묶음 선택(group)은 한 번에 하나씩 요청하세요."}
    if not q:
        if query is not None or keyword is not None:
            return {"error": "입력 확인 필요 — query(찾는 계산)를 넣으세요"}
        return _entry_catalog.browse(group)
    out = _find_tool(q, n)
    if _EXCEL_QUERY.search(q) and isinstance(out.get("결과"), dict):      # 엑셀을 찾는 말 — 담을 곳이 없어 보이는 표도 이 도구로
        out["결과"]["엑셀 문서"] = _EXCEL_HINT
    if _MEMO_QUERY.search(q) and isinstance(out.get("결과"), dict):      # 메모·의견서·Word 문서는 이 서버가 만들지 않음 — 한 줄 안내만
        out["결과"]["메모 문서"] = _MEMO_HINT
    return out


_EXCEL_QUERY = re.compile(r"엑셀|스프레드시트|계산 근거|워크북|\b(?:excel|xlsx|workings?|spreadsheets?|workbooks?)\b", re.I)
_EXCEL_HINT = ("계산 근거·보고용 Excel은 직접 짠다(구성·시트·이름은 자유 — 읽는 사람의 질문 단위로, 필요한 줄만). 금액은 계산 도구를 호출해 얻고(시나리오마다 한 번씩), 저장한 뒤 "
               "verify_workbook으로 금액 칸을 대조한다(checks에 {cell, call: 호출_id} — 또는 auto=true). 대조하지 않은 금액은 사용자에게 밝힌다. "
               "한국 법정서식(별지 서식) 엑셀은 export_workbook. "
               "Build Excel workings yourself, take the amounts from calculation tool calls, then run verify_workbook on the saved file; export_workbook is for Korean statutory return forms.")
_MEMO_QUERY = re.compile(r"메모|의견서|\b(?:memo|memorandum|word|docx)\b", re.I)
_MEMO_HINT = ("세무 메모·의견서(Word .docx)는 이 서버가 만들지 않음 — korean-tax-mcp의 tax_memo_guide로 구성을 받은 뒤 build_tax_memo로 작성(계산 값은 이 서버 도구 결과를 넣음). "
              "Tax memos (Word .docx) are built by korean-tax-mcp: tax_memo_guide, then build_tax_memo.")


def _find_tool(q: str, n: int) -> dict:
    tools = _tool_catalog()
    qn = q.replace(" ", "").lower()
    vehicle_acquisition = any(alias.replace(" ", "") in qn for alias in _VEHICLE_ACQUISITION_ALIASES)
    house_purchase = ("취득세" in qn and ("주택" in qn or "아파트" in qn)
                      and not any(word in qn for word in _HOUSE_PURCHASE_EXCLUSIONS + ("양도", "필요경비", "보유세")))
    for words, what, arts in _NOT_SUPPORTED:
        if words == ("취득세",) and (house_purchase or vehicle_acquisition):
            continue
        if all(w.replace(" ", "").lower() in qn for w in words) and not (words[0] == "취득세" and any(e in qn for e in _NOT_SUPPORTED_EXEMPT)):
            res = {"후보": [], "없는 계산": what,
                   "근거 조회": [{"도구": "law_article", "law_name": ln, "article": ar} for ln, ar in arts],
                   "근거 서버": _LAW_MCP_HINT,
                   "안내": f"{what}은(는) 이 서버에 계산 도구가 없습니다. 위 '근거 조회'대로 korean-tax-mcp law_article을 불러 조문 원문을 읽고 그에 따라 직접 계산하되, "
                           "계산 도구 없이 계산했다는 사실을 답에 밝히세요. (지방세는 korean-tax-mcp에도 없을 수 있음 — 그러면 법제처 원문으로)"}
            if what in _LAW_MCP_TOOL:
                res["korean-tax-mcp 도구"] = _LAW_MCP_TOOL[what]
                res["안내"] = (f"{what}은(는) 이 서버에 계산 도구가 없습니다. korean-tax-mcp 도구를 쓰세요 — {_LAW_MCP_TOOL[what]}. "
                              "근거는 위 '근거 조회' 조문으로 확인합니다. (No calculator here — use the korean-tax-mcp tools above.)")
            return {"결과": res, "근거": "도구 목록 검색(세무 자문 아님)"}
    qb = _bigrams(q)
    scores: dict[str, float] = {}
    why: dict[str, list[str]] = {}
    if house_purchase:
        scores["calc_acquisition_house"] = 10.0
        why["calc_acquisition_house"] = ["주택 취득세"]
    if "간주임대료" in qn:
        # 상가 보증금은 여러 세목에서 쓰이므로 명시한 세목을 별칭보다 우선한다.
        for terms, name in ((("부가세", "부가가치세"), "vat_deemed_rent"),
                            (("법인",), "corporate_deemed_rent_income")):
            if any(term in qn for term in terms):
                scores[name] = 5.0
                why[name] = ["간주임대료 세목 일치"]
                break
    matched = [alias for alias in _TOOL_ALIASES if alias.replace(" ", "").lower() in qn]
    # 긴 별칭이 맞으면 그 안에 든 짧은 별칭은 세지 않음('수입배당금'이 맞으면 '배당'은 무시)
    matched = [a for a in matched if not any(a != b and a.replace(" ", "").lower() in b.replace(" ", "").lower() for b in matched)]
    for alias in matched:
        for rank, name in enumerate(_TOOL_ALIASES[alias]):
            scores[name] = scores.get(name, 0) + 3.0 - rank * 0.5
            why.setdefault(name, []).append(f"'{alias}'")
    ql = q.lower()
    words = {_en_stem(w) for w in re.findall(r"[a-z]+", ql) if len(w) > 2 and w not in _EN_STOP}
    for name, desc in tools.items():
        if name == "calc_acquisition_house" and not house_purchase and any(
            word in qn for word in _HOUSE_PURCHASE_EXCLUSIONS + _NOT_SUPPORTED_EXEMPT
        ):
            continue
        if name.lower() in ql or name.replace("_", " ") in ql:
            scores[name] = scores.get(name, 0) + 5.0
            why.setdefault(name, []).append("도구 이름")
        if words:
            # 도구 이름·영문 첫 줄의 낱말은 무겁게, 나머지 설명문 낱말은 가볍게 센다
            head, body = _en_words(name, desc)
            hit_head = words & head
            hit_body = (words & body) - hit_head
            if hit_head or hit_body:
                sc = 2.0 * len(hit_head) + 0.5 * len(hit_body)
                if hit_head == words:  # 질의 낱말이 모두 이름·영문 첫 줄에 있음
                    sc += 1.5
                scores[name] = scores.get(name, 0) + sc
                why.setdefault(name, []).append("영어 낱말 " + ", ".join(sorted(hit_head | hit_body)))
        db = _bigrams(desc[:800])
        if qb and db:
            ov = len(qb & db) / len(qb)
            if ov > 0:
                scores[name] = scores.get(name, 0) + ov * 2.0
    # 별칭·이름 일치가 없고 글자 겹침만 약하면(점수 < 1.0) 맞는 도구가 없는 것으로 본다
    ranked = [k for k in sorted((k for k in scores if k in tools), key=lambda k: -scores[k]) if scores[k] >= 1.0][:n]
    if not ranked:
        return {"결과": {"후보": [], "안내": "맞는 계산 도구가 없습니다. 조문·기한·절차 질문이면 korean-tax-mcp(find_article·law_article)로 근거를 찾아 답하고, 계산 도구가 없다는 사실을 답에 밝히세요."},
                "근거": "도구 목록 검색(세무 자문 아님)"}
    out = []
    for name in ranked:
        desc = tools[name]
        lines = [ln.strip() for ln in desc.splitlines() if ln.strip()]
        en, ko, 언제 = _desc_parts(lines)
        out.append({"도구": name, "묶음": _entry_catalog.by_name[name],
                    "설명": _clip_text(en, 160), "국문 설명": _clip_text(ko, 160), "언제": _clip_text(언제, 200),
                    "일치": ", ".join(why.get(name, [])) or "설명문 낱말 겹침", "점수": round(scores[name], 2)})
    return {"결과": {"후보": out,
                    "안내": "후보의 설명·입력 스키마를 확인한 뒤 호출하세요. 후보에 맞는 도구가 없으면 이 서버에 해당 계산이 없는 것이니 "
                            "조문 계산은 korean-tax-mcp(find_article·law_article)로 근거를 찾아 직접 계산하고 그 사실을 답에 밝히세요.",
                    "근거 조회": "계산 결과의 '근거'에 적힌 조문(예: 소득세법 제47조①)은 korean-tax-mcp law_article(law_name, article, as_of=귀속연도 말일)로 원문을 확인해 답에 함께 인용하세요. "
                                "사실관계가 조문의 요건에 맞는지(비과세·공제 요건, 적용 시기)는 도구가 아니라 조문으로 판단합니다.",
                    "근거 서버": _LAW_MCP_HINT},
            "근거": "도구 목록 검색(세무 자문 아님)"}


def _desc_parts(lines: list[str]) -> tuple[str, str, str]:
    """도구 설명 줄 → (영문 첫 줄, 국문 설명, 언제). 국문 설명은 둘째 줄부터 '언제:'·'입력:' 앞까지 이은 글, 언제는 '언제:'부터 '입력:'·'결과:' 앞까지."""
    en = lines[0] if lines else ""
    ko_parts: list[str] = []
    when_parts: list[str] = []
    cur = ko_parts
    for ln in lines[1:]:
        if ln.startswith(("입력", "결과", "·", "-")):
            break
        if "언제:" in ln:
            head, _, tail = ln.partition("언제:")
            if head.strip() and cur is ko_parts:
                ko_parts.append(head.strip())
            cur = when_parts
            when_parts.append("언제:" + tail)
            continue
        cur.append(ln)
    return en, " ".join(ko_parts).strip(), " ".join(when_parts).strip()


def _clip_text(text: str, limit: int) -> str:
    """limit 자 안에서 문장·괄호 경계로 자른다 — 괄호 안에서 끊지 않고, 문장 끝(. ; 。)을 먼저, 없으면 쉼표·가운뎃점 뒤에서 자르고 '…'."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    depth, sent, soft = 0, -1, -1
    closers = {")": "(", "]": "[", "」": "「"}
    for i, ch in enumerate(text[:limit]):
        if ch in "([「":
            depth += 1
        elif ch in closers and depth:
            depth -= 1
        if depth:
            continue
        nxt = text[i + 1] if i + 1 < len(text) else " "
        if ch in ".;。" and nxt == " " and not (i and text[i - 1].isdigit()):
            sent = i + 1
        elif ch in ",·—" or (ch == " " and i):
            soft = i
    if sent > limit // 3:
        return text[:sent].rstrip()
    if soft > 0:
        return text[:soft].rstrip(" ,·—") + " …"
    return text[:sent].rstrip() if sent > 0 else text[:limit].rstrip() + " …"


_CATALOG: dict[str, str] | None = None


def _tool_catalog() -> dict[str, str]:
    global _CATALOG
    if _CATALOG is None:
        cat = {}
        for t in mcp._tool_manager.list_tools():
            if t.name != "find_tool":
                cat[t.name] = (t.title or "") + "\n" + (t.description or "")
        _CATALOG = cat
    return _CATALOG


_DISCOVERED_TOOLS = _register_tools(mcp)
_entry_catalog.configure(mcp._tool_manager.list_tools(), _DISCOVERED_TOOLS)


if __name__ == "__main__":
    main()
