"""korean-tax-calc-mcp — 한국어 세금 계산 MCP 서버(코드 계산, AI 없음).

세율·한도·가산세는 사업연도·과세기간·공급일 기준 연도표(2016~2026)로 계산하고, 표에 없는 연도는 추정하지 않고 멈춘다.
결과마다 근거 조문을 붙인다. 근거 원문은 korean-tax-mcp(law_article)로 확인한다.

도구 선언은 server_tools/에 있다. 법인세는 corporate_*, 국제조세는 transfer_pricing·
branch_and_exit·nonresidents·international_filings, 소득세는 withholding·retirement·
employment_income·financial_income·personal_deductions·business_income에서 찾는다.
부가세는 vat_*, 양도·상속증여는 personal_assets·stocks, 지방세는 local_tax,
절차·조사는 procedure·audit·tax_enforcement, 엑셀은 workbooks가 맡는다.
대손금·의제배당은 debt_and_dividends, 검색 별칭은 _search에 있다. 이 파일에 남은
단일 도구와 주제별 register 호출은 공개 도구 목록과 같은 순서다. 새 도구는 tools/의
개별 모듈에 선언하고 그 모듈의 TOOLS에 추가한다.
"""
import json as _json
import os
import re
from collections import OrderedDict
from contextvars import ContextVar
from datetime import date
from importlib.metadata import PackageNotFoundError, version as _pkg_version
from threading import Lock
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.func_metadata import FuncMetadata
from pydantic import ConfigDict, Field, create_model, field_validator
from pydantic_core import to_json

from .engine import (
    calc_acquisition_house as AH,
    calc_donation_ind as DI,
    calc_tax_priority as TP,
    calc_vat as V,
    verified2027 as _V27,
    inputs as _chk,
)
from .engine.errors import NoYearTable as _NoYearTable
from .server_tools._calendar_dates import DATE_FIELDS, calendar_input_error
from .engine.errors import input_error as _input_error
from .engine import errors as _errors
from .engine.rounding import attach_pay_amount as _attach_pay_amount, tidy_amounts as _tidy_amounts
from .security import HTTP_MODE, mask_secrets
from .tool_catalog import ToolCatalog, request_connection
from .tools import register_tools as _register_tools
from .tools.commercial_rental_income import (
    commercial_rental_income as _commercial_rental_income,
    input_error as _commercial_rental_input_error,
)
from .tools_cit import dividend_received_deduction_impl as _dividend_received_deduction_impl
from .tools_export import _이름_치환  # noqa: F401
from .tools_income import (
    capital_gains_tax_impl as _capital_gains_tax_impl,
    estimated_business_income_impl as _estimated_business_income_impl,
)
from .tools_vat import vat_exempt_use_deemed_supply_impl as _vat_exempt_use_deemed_supply_impl

from .server_tools import (
    corporate_tax as _corporate_tax,
    branch_and_exit as _branch_and_exit,
    corporate_limits as _corporate_limits,
    transfer_pricing as _transfer_pricing,
    corporate_ledgers as _corporate_ledgers,
    corporate_reliefs as _corporate_reliefs,
    procedure as _procedure,
    withholding as _withholding,
    nonresidents as _nonresidents,
    retirement as _retirement,
    vat_base as _vat_base,
    corporate_expenses as _corporate_expenses,
    vat_credits as _vat_credits,
    employment_income as _employment_income,
    audit as _audit,
    debt_and_dividends as _debt_and_dividends,
    financial_income as _financial_income,
    vat_returns as _vat_returns,
    corporate_adjustments as _corporate_adjustments,
    personal_assets as _personal_assets,
    personal_deductions as _personal_deductions,
    business_income as _business_income,
    corporate_assets as _corporate_assets,
    corporate_income as _corporate_income,
    workbooks as _workbooks,
    stocks as _stocks,
    local_tax as _local_tax,
    international_filings as _international_filings,
    tax_enforcement as _tax_enforcement,
)
from .server_tools._common import (  # noqa: F401
    CALC,
    WON,
    _NO_TIDY,
    _adj,
    _executive_retirement_error,
    _front,
    _inventory_credit_error,
    _neg_err,
    _nonneg_int,
    _ok,
    _range_err,
    _re_iso,
    _rows,
)
from .server_tools._item_specs import _specs_from_vocab, _validate_items  # noqa: F401
from .server_tools._search import (
    _EN_STOP,
    _EXCEL_HINT,
    _EXCEL_QUERY,
    _HOUSE_PURCHASE_EXCLUSIONS,
    _LAW_MCP_HINT,
    _LAW_MCP_TOOL,
    _MEMO_HINT,
    _MEMO_QUERY,
    _NOT_SUPPORTED,
    _NOT_SUPPORTED_EXEMPT,
    _TOOL_ALIASES,
    _VEHICLE_ACQUISITION_ALIASES,
    _bigrams,
    _clip_text,
    _desc_parts,
    _en_stem,
)
from .server_tools._year_rules import (  # noqa: F401
    YEAR_TO_2027,
    _dates_2027,
    _open_2027,
    _rate_year,
    _year_or_today,
)
# 기존 도구 본문이 가져오는 도우미와 Python 호출자가 쓰는 입력 모델.
from .server_tools.audit import (  # noqa: F401
    AI_GENERATED,
    AUDIT_INSTRUCTIONS,
    FamilyLink,
    GroupEntry,
    GroupExemptEntry,
    InfluenceEntry,
    LivelihoodLink,
    OfficerEntry,
    PersonEntry,
    StakeEntry,
    _add_ai_mark,
)
from .server_tools.business_income import _등록임대_판정, _주택간주임대료, _주택임대_고가기준, 주택간주임대료_이자율  # noqa: F401
from .server_tools.corporate_adjustments import (  # noqa: F401
    _capital_reduction_필요입력,
    _treasury_acquisition_error,
    _treasury_on_market_result,
)
from .server_tools.corporate_assets import _rate_norm  # noqa: F401
from .server_tools.corporate_expenses import ReceiptItem, ThinCapLoan  # noqa: F401
from .server_tools.corporate_income import (  # noqa: F401
    _세무조정_종류_별칭,
    _소득처분_가산만,
    _소득처분_별칭,
    _소득처분_허용,
    _조정_근거,
    _조정_방향,
)
from .server_tools.corporate_limits import (  # noqa: F401
    Borrowing,
    Deposit,
    Loan,
    Movement,
    _LATE_NOTE,
    _ent_2027,
    _ent_dates,
    _late_due,
    _weighted_average_rate,
)
from .server_tools.corporate_tax import AccountingCorrection  # noqa: F401
from .server_tools.debt_and_dividends import (  # noqa: F401
    _BD_EXCL_REASON,
    _BD_GUARANTEE,
    _BD_GUARANTEE_TEL,
    _BD_RECIPIENT,
    _NON_TAXABLE_SOURCES,
    _TAXABLE_SOURCES,
    _TAXABLE_SOURCES_GU_FALSE,
    _bonus_share_sources,
    _build_tax_adjustment_result,
    _income_basis,
    _loss_rate_floor,
)
from .server_tools.employment_income import _FE_LIMITS, _FE_VERIFIED, _FW_LIMITS, _FW_VERIFIED, _ymd  # noqa: F401
from .server_tools.financial_income import (  # noqa: F401
    _DTC_비영업대금,
    _fin_2027,
    _기타소득_분리_원천징수,
    _연도값,
    _종교인_보육_월한도,
    _종교인_식사대_월한도,
    _종교인_자가운전_임차포함,
    _종교인_필요경비_표,
)
from .server_tools.personal_assets import (  # noqa: F401
    _GIFT_KIN_DEGREE,
    _GIFT_RELATION_ALIAS,
    _residence_note,
    _자본이득_기간키_설명,
)
from .server_tools.personal_deductions import ChildEntry  # noqa: F401
from .server_tools.procedure import (  # noqa: F401
    NationalTaxRefundPayment,
    _BUNDLE_KINDS,
    _claim_due,
    _local_withholding_penalty,
)
from .server_tools.transfer_pricing import _TP_DISP, _TP_LIMIT_2027, _tp_disp  # noqa: F401
from .server_tools.vat_credits import (  # noqa: F401
    _USAGE_ERROR_FORMAT,
    _merge_items_with_same_identity,
    _normalize_usage,
    _simplified_annualize,
)
from .server_tools.vat_returns import MISSING, _attach_vat_filing, _bundled_supply_general  # noqa: F401


_entry_catalog = ToolCatalog()

try:  # initialize 응답 serverInfo.version — 넘기지 않으면 빈 문자열로 나간다
    _SERVER_VERSION = _pkg_version("korean-tax-calc-mcp")
except PackageNotFoundError:
    _SERVER_VERSION = ""

class _CompactToolOutput(FuncMetadata):
    def convert_result(self, result):
        def compact(value):
            if isinstance(value, dict):
                return to_json(value, fallback=str).decode()
            if isinstance(value, (list, tuple)):
                return [compact(item) for item in value]
            return value

        if self.output_schema is None:
            return super().convert_result(compact(result))
        # 구조화 출력은 SDK가 원래 값으로 검증한다. text에만 같은 공백 규칙을 쓴다.
        response = super().convert_result(result)
        if isinstance(result, (dict, list, tuple)):
            response.content = FuncMetadata(arg_model=self.arg_model).convert_result(compact(result)).content
        return response


class _TaxCalculatorServer(MCPServer):
    def add_tool(self, fn, *args, **options):
        # 인자 오류와 직렬화한 Python 함수 참조에는 기존 server.<도구 이름>을 쓴다.
        if fn.__module__.startswith(f"{__package__}.server_tools."):
            wrapped = fn
            while wrapped is not None:
                wrapped.__module__ = __name__
                wrapped.__qualname__ = wrapped.__name__
                wrapped = getattr(wrapped, "__wrapped__", None)
        # 모듈로 선언한 계산에도 이 서버의 날짜 정규화와 호출 기록을 적용한다.
        if fn.__module__.startswith(f"{__package__}.tools.") and options.get("annotations") == CALC:
            fn = _guard(fn)
        super().add_tool(fn, *args, **options)
        # 응답 text는 공백 없는 JSON으로(SDK 기본은 들여쓰기 2칸) — 바꾸는 곳은 _CompactToolOutput 한 곳
        tool = self._tool_manager.get_tool(options.get("name") or (args[0] if args else None) or fn.__name__)
        if tool is not None:
            tool.fn_metadata = _CompactToolOutput.model_validate(tool.fn_metadata, from_attributes=True)


mcp = _TaxCalculatorServer(
    "korean-tax-calc-mcp", title="Korea Tax Calculator (한국 세금 계산)", version=_SERVER_VERSION,
    instructions="도구가 많으므로 맞는 도구 이름을 모르면 먼저 find_tool(query=평소 말)로 찾고, '도구가 없다'고 판단하기 전에도 find_tool을 부를 것. "
                 "답에 들어가는 금액과 판단마다 직접 계산하기 전에 맞는 도구가 있는지 먼저 확인하고, 도구가 있는 항목은 직접 계산보다 먼저 도구를 부를 것. 질문의 자료를 도구 입력으로 옮겨 계산하고, 도구 없이 답을 끝내지 않는다. "
                 "이 서버는 주어진 사실과 세율로 금액을 계산한다. 요건·소득 구분·적용 세율·조약 적용 같은 판단의 출발점은 짝 서버 korean-tax-mcp의 요건 안내 도구(이름이 _guide로 끝남 — 예: 외국에 지급하는 사용료는 royalty_withholding_guide)이고, 거기서 따질 요건과 확인할 사실을 받은 뒤 이 서버로 금액을 구한다. 메모·의견서(Word)는 korean-tax-mcp의 tax_memo_guide·build_tax_memo, 계산 근거·보고용 Excel은 직접 짠 뒤 이 서버의 verify_workbook으로 금액 칸을 대조한다(한국 법정서식 엑셀만 export_workbook). "
                 "귀속·공급시기·성립시기 판단은 korean-tax-mcp의 timing_rules를 먼저 본다. "
                 "세액공제·세액감면처럼 요건과 과세연도에 따라 적용 여부가 갈리는 제도는 계산하기 전에 korean-tax-mcp로 그 과세연도의 요건을 먼저 확인한다"
                 "(연구·인력개발비는 rnd_credit_requirements_guide, 고용증대·통합고용은 employment_credit_requirements_guide, 중소기업 조세지원은 sme_tax_incentives_guide, 그 밖은 law_article에 as_of=과세연도 말). 계산 도구는 요건을 갖춘 금액을 받아 계산만 하고 요건은 판정하지 않는다 — 사용자에게도 이 점을 알린다. "
                 "금액은 계산 기준일에 맞는 세율로 구한다. 계산 결과는 세무 자문이 아니며 답에는 결과의 단계별 금액과 근거 조문을 함께 제시한다. "
                 "도구 결과가 직접 계산이나 기억과 다르면 바로 어느 쪽을 고르지 않는다. 입력을 다시 확인하고, 두 값을 가르는 조문을 korean-tax-mcp의 law_article로 열어 요건을 사실관계에 하나씩 대조한다. "
                 "입력 오류나 도구가 틀렸다는 조문 근거를 찾지 못하면 도구 값을 최종 답으로 쓴다. 도구 값과 다른 값을 쓸 때는 그 이유(입력 오류 내용 또는 조문 번호)를 한 줄 밝힌다. "
                 "같은 항목에 값이 둘 나오면(안분 전후, 전체와 과세분 등) 질문이 묻는 금액 하나만 최종 답으로 쓰고 다른 값은 과정에만 둔다. "
                 "연도표가 없는 해는 오류로 멈추므로 추정하지 않는다. 계산 근거 원문·해석은 korean-tax-mcp로 확인한다. "
                 "사용자가 엑셀·스프레드시트·계산 근거·workings를 원하면: 계산 근거·보고용 Excel은 직접 짠다(구성·시트·이름은 자유 — 읽는 사람의 질문 단위로, 필요한 줄만). "
                 "금액은 계산 도구를 호출해 얻고(시나리오마다 한 번씩 — 각 결과의 엑셀 칸에 그 호출의 호출_id가 call로 표시된다), 저장한 뒤 verify_workbook으로 금액 칸을 대조한다(checks에 {cell, call: 호출_id}만 적으면 되고, auto=true면 금액 칸 전체를 보관된 호출 결과와 맞춰 본다). "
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
    middleware=[_entry_catalog.middleware], lifespan=_entry_catalog.lifespan, subscriptions=_entry_catalog.changes,
)


CALL_LOG_MAX = 300


class _CallHistory:
    def __init__(self):
        self.memo = OrderedDict()
        self.log = OrderedDict()
        self.keys = {}
        self.sequence = 0
        self.long_tail_shown = False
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


setattr(mcp, "call_tool", _call_tool_with_history)


def _unknown_arg_message(name, arguments, allowed):
    """맨 위 모르는 인자 → 세법 MCP(korean-tax-mcp)와 같은 꼴의 오류 문구, 비슷한 인자 이름을 함께. 없으면 None."""
    import difflib
    unknown = [k for k in arguments if k not in allowed]
    if not unknown:
        return None
    low = {a.lower(): a for a in allowed}
    tips, near = [], []          # 대소문자만 다름 → '이 이름을 쓰세요', 철자가 아주 비슷함 → '비슷한 인자'(세법 MCP와 같은 두 칸)
    for k in unknown:
        if k.lower() in low:
            tips.append(f"{k} → {low[k.lower()]}")
            continue
        # 세법 MCP와 같은 꼴: 3개까지 'X → Y | Z', 철자 유사 + 앞부분이 같은 이름. 유사도는 0.8(0.6은 amount → months처럼 뜻이 다른 이름을 권함)
        hits = difflib.get_close_matches(k, sorted(allowed), n=3, cutoff=0.8)
        # 앞부분이 같은 이름은 넣은 이름으로 시작하는 쪽만, 그런 이름이 둘 이상일 때만(같은 계열 목록) —
        # 반대 방향(year_end → year, tax_rate → tax)이나 하나뿐인 것(rate → rate_mode)은 뜻이 다른 칸을 권하게 됨
        fam = [a for a in sorted(allowed) if a not in hits and len(k) >= 4 and a.startswith(k)]
        if len(fam) >= 2:
            hits += fam[:3 - len(hits)]
        if hits:
            near.append(f"{k} → {' | '.join(hits)}")
    return (f"{name}: 모르는 인자 {', '.join(unknown)} — 계산하지 않음."
            + (f" 이 이름을 쓰세요: {'; '.join(tips)}." if tips else "")
            + (f" 비슷한 인자: {'; '.join(near)}." if near else "")
            + f" 쓸 수 있는 인자: {', '.join(sorted(allowed))}")


_call_tool_lenient = mcp.call_tool


async def _call_tool_strict(name, arguments, context=None):
    """모르는 맨 위 인자를 조용히 버리지 않고 오류로 — 버려지면 기본값으로 계산된 결과가 맞는 것처럼 나온다(1.0 전 동작 변경)."""
    tool = mcp._tool_manager.get_tool(name)
    if tool is not None and isinstance(arguments, dict):
        properties = (tool.parameters or {}).get("properties", {})
        allowed = set(properties)
        # 선택 기능을 쓰지 않은 기존 호출은 오류의 인자 목록까지 종전 계약을 따른다.
        if arguments.keys() - allowed:
            additions = {key for key, schema in properties.items() if schema.get("x-opt-in")}
            allowed -= additions.difference(arguments)
        msg = _unknown_arg_message(name, arguments, allowed)
        if msg:
            from mcp.server.mcpserver.exceptions import ToolError
            raise ToolError(msg)
    token = _CALL_DEPTH.set(_CALL_DEPTH.get() + 1)
    try:
        return await _call_tool_lenient(name, arguments, context)
    finally:
        _CALL_DEPTH.reset(token)


# 도구 호출이 겹친 깊이 — 도구가 안에서 mcp.call_tool로 다시 부르면 2 이상
_CALL_DEPTH = ContextVar("call_depth", default=0)


setattr(mcp, "call_tool", _call_tool_strict)


def _reset_call_memo() -> None:
    with _LOCAL_HISTORY.lock:
        _LOCAL_HISTORY.memo.clear()


def _reset_call_log() -> None:
    with _LOCAL_HISTORY.lock:
        _LOCAL_HISTORY.log.clear()
        _LOCAL_HISTORY.keys.clear()
        _LOCAL_HISTORY.sequence = 0
        _LOCAL_HISTORY.long_tail_shown = False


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




def _claim_long_tail() -> bool:
    """이 기록에서 호출자에게 긴 엑셀 안내를 처음 보일 차례면 참(한 번만)."""
    if _CALL_DEPTH.get() > 1:      # 도구 안에서 다시 부른 계산(export_workbook 등)은 호출자에게 보이지 않는다
        return False
    history = _CALL_HISTORY.get()
    with history.lock:
        if history.long_tail_shown:
            return False
        history.long_tail_shown = True
        return True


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


def _excel_tail(cid: str, first: bool) -> str:
    # 계산 도구에는 언어 인자가 없다 — 처음 한 번은 국문·영문 한 줄씩 붙인 한 줄, 그다음은 호출 번호만 담은 짧은 꼴
    check = f'{{cell: "시트!칸", call: "{cid}"}}'
    if first:
        return (f"엑셀은 직접 만들어 저장한 뒤 verify_workbook의 checks에 {check}를 넣어 대조한다. "
                "대조하지 않은 금액은 밝힌다. 법정서식에만 export_workbook을 쓴다. "
                "Excel: save your own workbook, run verify_workbook with these checks, report unchecked amounts; "
                "export_workbook only for Korean statutory forms.")
    return f"verify_workbook 대조: {check}"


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


# 지원하지 않는 경우에 붙이는 고정 안내 — 사용자가 넣은 값이나 오류 내용을 섞지 않는다(언어 인자가 없어 한·영 함께)
_ISSUE_FIELD = "알릴 곳"
_ISSUE_GUIDE = (
    "이 도구가 지원하지 않는 경우입니다. 필요한 기능이면 여기에 알려 주세요: "
    "https://github.com/UpstageAI/korean-tax-calc-mcp/issues/new/choose (개인정보·API 키는 넣지 마세요) / "
    "Not supported by this tool. If you need it, tell us here: "
    "https://github.com/UpstageAI/korean-tax-calc-mcp/issues/new/choose (do not include personal data or API keys)"
)
# _guard가 겹친 깊이 — 도구가 다른 도구를 직접 또는 mcp.call_tool로 다시 부르면 2 이상(asyncio.run과 SDK 작업 스레드도 이 값을 물려받는다)
_GUARD_DEPTH = ContextVar("guard_depth", default=0)


def _issue_fields() -> dict:
    """사용자가 부른 도구면 안내 칸 하나, 도구 안에서 다시 부른 도구면 빈 dict."""
    return {_ISSUE_FIELD: _ISSUE_GUIDE} if _GUARD_DEPTH.get() <= 1 else {}


def _guard(fn):
    import functools
    import inspect
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        sig = None

    date_fields = DATE_FIELDS.get(fn.__name__)
    nested_fields = _chk.NESTED_NUMERIC_FIELDS.get(fn.__name__)
    json_rows = _chk.JSON_ROW_ARGUMENTS.get(fn.__name__, ())

    def run(*a, **k):
        if nested_fields or date_fields:
            args = dict(zip(sig.parameters, a), **k) if a and sig is not None else k
        if nested_fields:
            issue = _chk.nested_numeric_bool_issue(args, nested_fields, json_rows=json_rows)
            if issue:
                return _input_error(issue)
        if date_fields:
            error = calendar_input_error(fn.__name__, args, date_fields)
            if error:
                return error
        try:
            a, k = _normalize_call_dates(fn.__name__, sig, a, k)
        except ValueError as e:
            if fn.__name__ == "vat_inventory_input_credit":
                return _inventory_credit_error(e)
            if fn.__name__ == "executive_retirement_limit":
                return _executive_retirement_error(e)
            if fn.__name__ == "commercial_rental_income":
                return _commercial_rental_input_error(e)
            return _errors.error(f"입력 오류: {e}", kind=_errors.exception_kind(e))
        key = (fn.__name__, _call_key(fn.__name__, a, k))
        count = _CALL_HISTORY.get().repeat_count(key)
        # HTTP인데 연결별 기록으로 바뀌지 않은 채 불렸다면(프로세스 공용 기록) 다른 사용자의 호출이 섞였을 수 있어 알리지 않는다
        repeat = count >= 2 and not (HTTP_MODE.get() and _CALL_HISTORY.get() is _LOCAL_HISTORY)
        try:
            with _chk.years_to(_chk.YEAR_MAX):   # 다른 도구가 넓힌 연도 상한을 물려받지 않게
                inner = _attach_pay_amount(fn.__name__, fn(*a, **k))
            if fn.__name__ not in _NO_TIDY:
                inner = _tidy_amounts(inner)   # 금액 키의 25000000.0 → 25000000(값 그대로, 표기만)
            r = _front(inner)
            if isinstance(r, dict) and "error" in r and _errors.ERROR_KIND in r:
                r[_errors.ERROR_KIND] = r.pop(_errors.ERROR_KIND)  # 도구가 덧붙인 안내 뒤에 놓는다
        except _NoYearTable as e:
            r = _errors.with_kind({"error": str(e), "주의": "연도표 없는 해는 추정 계산하지 않음"}, _errors.exception_kind(e))
        except _chk.NumericBoolError as e:
            return _input_error(str(e))
        except (ValueError, KeyError, TypeError) as e:
            r = _errors.error(f"입력 오류: {mask_secrets(_friendly_error(e, a, k))}", kind=_errors.exception_kind(e))
        except Exception as e:
            # Pydantic ValidationError 등 프레임워크 검증 오류 — 문제 필드명을 결과에 포함
            msg = mask_secrets(str(e))
            r = _input_error(msg, kind=_errors.exception_kind(e))
        if isinstance(r, dict) and "결과" in r and "error" not in r and fn.__name__ not in _NO_EXCEL_TAIL:
            args = dict(k)
            if a and sig is not None:
                try:
                    args = dict(sig.bind_partial(*a, **k).arguments)
                except TypeError:
                    pass
            cid = _record_call(fn.__name__, key, args, r)
            r = {**r, "호출_id": cid, "엑셀": _excel_tail(cid, _claim_long_tail())}
        if repeat:
            r = {"안내": f"같은 입력으로 {count}번째 계산입니다. 결과는 처음과 같습니다 — 빠진 사실이나 잘못 넣은 값이 없다면 이 결과를 그대로 쓰세요", **r}
        return r

    @functools.wraps(fn)
    def w(*a, **k):
        # run의 이른 return까지 모두 여기를 지난다
        token = _GUARD_DEPTH.set(_GUARD_DEPTH.get() + 1)
        try:
            r = run(*a, **k)
            if isinstance(r, dict) and "error" in r and r.get(_errors.ERROR_KIND) == _errors.OUT_OF_RANGE:
                r = {**r, **_issue_fields()}
            return r
        finally:
            _GUARD_DEPTH.reset(token)
    return w


commercial_rental_income = _guard(_commercial_rental_income)


# 모듈 안에서는 선언 순서대로 등록한다. 주제가 중간에 바뀌는 곳에는 기존 선언을 둔다.
_corporate_tax.register(mcp, _guard)
_branch_and_exit.register(mcp, _guard)
_corporate_limits.register(mcp, _guard)
_transfer_pricing.register(mcp, _guard)
_corporate_ledgers.register(mcp, _guard)
_corporate_reliefs.register(mcp, _guard)
assessment_limitation = _procedure.register(mcp, _guard)
_withholding.register(mcp, _guard)
_nonresidents.register(mcp, _guard)
_retirement.register(mcp, _guard)
_vat_base.register(mcp, _guard)


@mcp.tool(annotations=CALC)
@_guard
@_dates_2027([_V27.same("부가가치세법", "제29조제3항·제5항·제6항(공급가액)"), _V27.no_pending("부가가치세법 시행령", "제61조·제70조")])
def vat_tax_base_adjustments(period: Annotated[str, Field(description="과세기간('YYYY-1' 또는 'YYYY-2', 2016-1~2027-2)")],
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
    연도: 제29조제5항·제6항은 2016~2027 같음. 마일리지등 규정은 2017.4.1. 공급분부터(대통령령 제27838호 부칙 제1조·제2조). 2017.3.31.까지 공급분은 적립 마일리지 결제액을 에누리액으로 본 대법원 2015두58959 전원합의체·2019두58766 기준 금액과 구 시행령 제61조제4항 문언(마일리지 상당액 포함) 기준 금액을 함께 돌려줌.
    결과: 과세표준·조정 전 매출·차감 합계·마일리지등 거래 공급가액·매출세액, 계산(항목별), 판단·근거."""
    r = V.vat_tax_base_adjustments(period, sales, adjustments, mileage_sales, vat_included)
    if "error" in r:
        return r
    return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])


@mcp.tool(annotations=CALC)
@_guard
@_dates_2027([_V27.same("부가가치세법", "제10조·제29조(간주공급과 공급가액)"), _V27.no_pending("부가가치세법 시행령", "제19조의2·제20조·제66조")])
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


_corporate_expenses.register(mcp, _guard)
_vat_credits.register(mcp, _guard)
_employment_income.register(mcp, _guard)
_audit.register(mcp, _guard)
_debt_and_dividends.register(mcp, _guard)
_financial_income.register(mcp, _guard)
_vat_returns.register(mcp, _guard)
_corporate_adjustments.register(mcp, _guard)
_personal_assets.register(mcp, _guard)


# ── 수입배당금 익금불산입 ──────────────────────────────────────────
@mcp.tool(annotations=CALC)
@_guard
@_open_2027("제18조의2(내국법인 수입배당금액 익금불산입)", "제17조의2")
def dividend_received_deduction(
    year: YEAR_TO_2027,
    investees: Annotated[list, Field(description="[{name, listed?, ratio|shares|lots, dividend, book_value_jeoksu?, exclusion?}] — exclusion(법인세법 제18조의2제2항 제외 대상일 때만): 소득공제법인 | 감면법인 | 신탁재산 | 재평가적립금감액 | 자본준비금감액 | 감자등의제배당")],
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
    return _dividend_received_deduction_impl(year, investees, interest_paid, interest_excluded, total_assets_jeoksu, fy_start, fy_end, company_type, holding_legacy_election)


_personal_deductions.register(mcp, _guard)


@mcp.tool(annotations=CALC)
@_guard
def capital_gains_tax(base: Annotated[int, Field(description="양도소득 과세표준(원)", ge=0)],
                      asset_type: Annotated[Literal["토지", "건물", "주택", "분양권"], Field(description="양도자산 종류")],
                      acquisition_date: Annotated[str, Field(description="취득일 YYYY-MM-DD(세율 보유기간 계산용)")],
                      transfer_date: Annotated[str, Field(description="양도일 YYYY-MM-DD(2016-01-01 ~ 2027-12-31)")],
                      registered: Annotated[bool, Field(description="등기 여부(False = 미등기 70%)")] = True,
                      non_business_land: Annotated[bool, Field(description="토지만: 비사업용 토지(기본세율+10%p)")] = False,
                      designated_area: Annotated[bool, Field(description="비사업용 토지가 지정지역(제104조의2제2항)에 있으면 True — 2018.1.1. 이후 양도분 기본세율+20%p(제104조제4항제3호)")] = False,
                      heavy_multi_home: Annotated[bool | None, Field(description="주택만: 조정대상지역 다주택 중과(제104조제7항) 대상 여부(이전 입력). True만 주면 2018.4.1. 전 양도·한시 배제(2022.5.10.~2026.5.9. 양도·보유 2년 이상)만 계산하고, 중과 기간은 houses_count·adjusted_area를 요구")] = None,
                      houses_count: Annotated[int | None, Field(description="주택만: 양도일 현재 1세대 주택 수(조합원입주권·분양권 포함, 분양권은 2021.1.1. 이후 취득분부터 — 법률 제17477호 부칙 제4조). 영 제167조의3제1항·제167조의10제1항 괄호로 주택 수에서 빼는 주택은 사용자가 판단해 뺀 수", ge=1)] = None,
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
    지원하지 않음: 2018.4.1. 전 양도 지정지역 3주택 이상 가산(제104조제4항제1호·제2호), 주택 수 계산(사용자 판단), 분양권 지원 기간(2018~2020년, 2021.6.1.~2027.12.31.) 밖의 양도, 2027년 양도 조정대상지역 다주택 중과 세율(제104조제8항 대상 주택 대통령령 미공포), 2028년 이후 양도, 조합원입주권·주식.
    결과: 산출세액·지방소득세(10%)·적용 세율·세율 후보·근거."""
    return _capital_gains_tax_impl(base, asset_type, acquisition_date, transfer_date, registered, non_business_land, designated_area, heavy_multi_home, houses_count, adjusted_area, exclusion_reason, exclusion_basis, presale_flat_rate_excluded)


_business_income.register(mcp, _guard)
_corporate_assets.register(mcp, _guard)


_ESTIMATED_2027 = [
    "소득세법 제19조(사업소득)·제80조(결정과 경정)·제160조(장부의 비치·기록) — 2026-12-26 기준(2026.7.1. 시행본)과 2027-01-01 기준(2027.1.1. 시행본)의 본문이 같음(조회일 2026-12-26)",
    "소득세법 시행령 제143조(추계 산식·단순경비율 대상 수입금액 기준)·제208조제5항(간편장부대상자 수입금액 기준) — 2026-12-26 기준(2026.12.3. 시행본)과 "
    "2027-01-01·2027-12-31 기준(2027.1.1. 시행본)의 본문이 같음. 두 조를 고친 부칙 가운데 가장 최근 것은 2025.12.30. 대통령령 제35947호(부처 이름 변경)이고 "
    "2027.1.1. 시행본에 두 조를 고친 개정령 부칙이 없음(조회일 2026-12-26)",
    "소득세법 시행규칙 제67조(배율 3.4, 간편장부대상자 2.8) — 2026-12-26 기준(2026.7.1. 시행본)과 2027-01-01·2027-12-31 기준(2027.1.1. 시행본)의 본문이 같음(조회일 2026-12-26)",
    "기준경비율·단순경비율은 입력값 — 2027년 귀속분 경비율은 국세청 고시로 확인"]


@mcp.tool(annotations=CALC)
@_guard
@_open_2027(records=_ESTIMATED_2027, limit=_TP_LIMIT_2027)
def estimated_business_income(
    year: Annotated[int, Field(description="귀속연도(2016~2027)", ge=2016)],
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
입력: 귀속연도(2016~2027) → year, 업종군(가·나·다) → industry_group, 직전연도 수입금액(원) → prior_year_revenue, 수입금액 목록 [{구분, 금액}] → revenues, 증빙 입증 지출 목록 [{구분, 금액}] → expenses, 기준경비율 → base_rate, 단순경비율 → simple_rate, 신규 사업 여부 → new_business, 배율(소수·% 허용, 생략 시 귀속연도 기본) → multiplier.
연도: 단순경비율 대상의 '해당 과세기간 수입금액' 요건은 2019년 귀속부터(영 제143조제4항, 2018.2.13. 개정), 2018년까지는 신규사업자에만 적용.
복식부기의무자의 사업용 유형자산 처분액 수입금액 산입은 2018년 귀속부터(법 제19조제1항제20호, 2017.12.19. 신설).
배율(규칙 제67조): 2019 과세기간까지 간편 2.6·복식 3.2, 2020 과세기간부터 간편 2.8·복식 3.4 — 기획재정부령 제781호(2020.3.13.) 부칙 제9조: 시행일이 속하는 과세기간 전 발생 소득분은 종전 배율(결정·경정 시점과 무관).
수리 및 기타 개인서비스업 중 부가령 제42조제1호 인적용역(personal_service=true, 다군)은 2023 과세기간부터 단순경비율 직전 수입 기준 3,600만원(영 2023.2.28. 개정 부칙 제7조제1항: 시행일이 속하는 과세기간 발생 소득부터) — 간편장부·당해 수입 기준은 다군 그대로.
결과: 사업소득금액·계산(수입금액·장부구분·적용방법·주요경비·기준경비율_소득·한도), 판단(수입금액 구성·제외·적용방법 사유·주요경비 제외), 근거(소득세법 시행령 제143조·제208조제5항)."""
    return _estimated_business_income_impl(year, industry_group, prior_year_revenue, revenues, expenses, base_rate, simple_rate, new_business, multiplier, personal_service)


@mcp.tool(annotations=CALC)
@_guard
@_dates_2027([_V27.same("부가가치세법", "제10조제1항·제29조제3항제4호·제11항"), _V27.no_pending("부가가치세법 시행령", "제63조·제66조")])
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
    return _vat_exempt_use_deemed_supply_impl(use_date, mode, assets, supplies)


_corporate_income.register(mcp, _guard)


# 1.0.0에서 여기까지 등록한 도구의 검증 오류에는 모델 이름 끝에 _NoExtra가 붙었다.
_LEGACY_NO_EXTRA_NAMES = frozenset(tool.name for tool in mcp._tool_manager.list_tools())

_workbooks.register(mcp, _guard, call_record, call_records)


# ── 국세 우선권에 따른 매각대금 배분(국세기본법 제35조·제36조) ──────────────────────
@mcp.tool(annotations=CALC)
@_guard
def tax_priority_distribution(
    sale_amount: Annotated[int, Field(description="매각대금(원) — 경매 매각대금 또는 공매 매각금액", ge=0)],
    sale_date: Annotated[str, Field(description="매각결정일·매각허가결정일 YYYY-MM-DD(2016-01-01~2027-12-31) — 2023.4.1.·2024.1.1. 개정 적용을 이 날짜로 판정")],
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
    지원 연도: 2016.1.1.~2027.12.31. 매각결정분(2027년은 2026.12.22. 공포 개정 대조분). 2023.4.1. 이후 매각결정분은 제1항제3호의2(양도 전 설정 담보 > 현 소유자 국세, 직전 보유자 체납액 한도 안 국세는 우선)·제3항 후단(3호의2 재산은 종부세만 당해세 우선)·제7항(주택 임차인 당해세 순위 대신 변제), 2024.1.1. 이후는 한도 안 국세를 법정기일이 설정일보다 빠른 것으로 한정. 지방세 당해세·법정기일 비교(지방세기본법 제71조), 국세·지방세 상호간 압류선착(제36조·지방세기본법 제73조, 압류 없으면 동순위 안분).
    지원하지 않음(입력 확인 필요로 반환): 가압류채권과 후순위 담보권 안분·흡수배당, 담보권 사이 순환관계, 공과금, 납세담보(제37조), 3호·3호의2 담보 혼재·3호의2 담보 둘 이상, 일반임금채권과 전세권·확정일자 임차권의 순위, 제35조제7항 대상 임차인 둘 이상. 소액임차 일정액·최우선임금 범위는 계산된 금액을 넣는다(2분의 1 한도만 적용).
    결과: 채권별 배분액·미배분액·단계별 근거, 배분 순서, 잔여(소유자 몫), 판단(적용한 개정·특례), 적용표."""
    try:
        return TP.distribute(sale_amount, execution_cost, sale_date, property_type, claims, prior_owner)
    except TP.입력확인 as e:
        return _errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": e.문제, **e.extra}, e.kind)


_stocks.register(mcp, _guard)
_local_tax.register(mcp, _guard)


@mcp.tool(annotations=CALC)
@_guard
@_open_2027(records=[_V27.same("소득세법", "제34조(기부금의 필요경비 산입)"),
                     "조세특례제한법 제58조 — 제1항 세액공제 계산식이 지역별로 나뉘고 제4항(둘 이상 지방자치단체 기부 시 합계 기준·적용순서는 대통령령) 신설(법률 제22152호). 사업자의 10만원 초과분 필요경비 산입(제1항 단서·제2항)은 그대로이고 세액공제액은 이 도구가 계산하지 않음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
                     "소득세법 시행령 제79조·제81조"" — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")"])
def individual_donation_expense(year: YEAR_TO_2027,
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


_international_filings.register(mcp, _guard)
_tax_enforcement.register(mcp, _guard, assessment_limitation)


@mcp.tool(annotations=CALC)
def calc_acquisition_house(
    acquisition_date: Annotated[date | None, Field(description="법정 취득일 YYYY-MM-DD")] = None,
    acquisition_price: Annotated[int | None, Field(gt=0, description="취득 당시 주택 전체 매매 과세표준(원)")] = None,
    adjusted_area: Annotated[bool | None, Field(description="해당 취득의 중과에 적용되는 조정대상지역 여부")] = None,
    house_count: Annotated[int | None, Field(ge=1, description="취득 주택 포함 세대 주택 수(지방세법 제13조의3·영 제28조의4)")] = None,
    over_85sqm: Annotated[bool | None, Field(description="주거전용면적 85㎡ 초과 여부")] = None,
    first_home_eligible: Annotated[bool, Field(description="취득일 기준 지방세특례제한법 제36조의3 생애최초 감면 요건 충족 여부")] = False,
    childbirth_eligible: Annotated[bool, Field(description="취득일 기준 제36조의5 출산·취득시기·거주·1가구 1주택 요건 충족 여부")] = False,
    acquisition_type: Annotated[Literal["개인 주택 매매", "법인", "상속", "증여", "원시취득", "기타"], Field(description="취득 유형. 부담부증여는 증여로 입력")] = "개인 주택 매매",
    surcharge_exception: Annotated[bool | None, Field(description="확인된 일시적 2주택·중과 제외 여부. 미확인 시 조건별 계산")] = None,
    first_home_special: Annotated[bool | None, Field(description="취득일 현재 제36조의3제1항제1호 우대 주택 여부(인구감소지역 등)")] = None,
    rural_exempt: Annotated[bool | None, Field(description="농어촌특별세법 시행령 제4조제5항 서민주택 해당 여부. 생략하면 85㎡ 기준으로 계산")] = None,
    registration_date: Annotated[date | None, Field(description="기한 전 등기 시 신청서 접수일 YYYY-MM-DD")] = None,
    filing_start_date: Annotated[date | None, Field(description="취득일과 다른 신고 기산일 YYYY-MM-DD(토지거래허가 전 완납 시 허가일 등)")] = None,
    contract_date: Annotated[date | None, Field(description="매매계약일(분양계약 포함) YYYY-MM-DD — 2019.12.31. 이전(법률 제16855호 부칙 제14조)·2020.7.10. 이전(법률 제17473호 부칙 제6조) 경과조치 판단에 씀")] = None,
    presale: Annotated[bool | None, Field(description="공동주택 분양계약으로 취득하는지 — 2019.12.31. 이전 계약의 종전 세율 경과기간이 3개월이 아니라 3년(법률 제16855호 부칙 제14조)")] = None,
) -> dict:
    """Calculate Korean housing acquisition tax on an individual home purchase (주택 매매 취득세).
    언제: 2020~2028년 개인 주택 매매 취득세·지방교육세·농어촌특별세와 신고기한을 계산할 때. 2020.8.11. 이전 취득은 다주택 중과 전 규정(1세대 4주택 이상 4%), 2020.8.12. 이후는 제13조의2 중과.
    입력: 취득일 기준 가액·조정대상지역·취득 후 세대 주택 수·전용면적과 확인된 감면 요건을 넣는다. 감면은 2025년 이후 취득분만. 지방교육세는 표준세율 기준. 법인·상속·증여·원시취득 제외."""
    return AH.calculate(acquisition_type, acquisition_date, acquisition_price, adjusted_area, house_count,
                        over_85sqm, first_home_eligible, childbirth_eligible, surcharge_exception,
                        first_home_special, rural_exempt, registration_date, filing_start_date,
                        contract_date, presale)


@mcp.tool(annotations=CALC)
@_guard
def find_tool(query: Annotated[str | None, Field(description="계산할 세목·거래·쟁점(평소 말)")] = None,
              n: Annotated[int, Field(description="돌려줄 도구 수(1~10)", ge=1, le=10)] = 5,
              keyword: Annotated[str | None, Field(description="query의 별칭")] = None,
              group: Annotated[str, Field(description="표시할 묶음 이름. 인자 없이 호출하면 묶음 안내. full은 전체, default는 검색만 표시.")] = "") -> dict:
    """Tool finder: find the right tool among Korean tax calculators (계산 도구 찾기).
    언제: 도구가 많으니 계산기 이름이 떠오르지 않으면 세목·거래로 검색한다.
    입력: query로 후보를 찾는다. 인자 없이 묶음을 보고 group으로 선택한 뒤 tools/list를 새로 요청한다. full은 전체 목록이다.
    Call without arguments for groups, then set group and refresh tools/list."""
    q = (query or keyword or "").strip()
    if group and q:
        return _errors.error("검색(query)과 묶음 선택(group)은 한 번에 하나씩 요청하세요.")
    if not q:
        if query is not None or keyword is not None:
            return _errors.error("입력 확인 필요 — query(찾는 계산)를 넣으세요")
        return _entry_catalog.browse(group)
    out = _find_tool(q, n)
    if _EXCEL_QUERY.search(q) and isinstance(out.get("결과"), dict):      # 엑셀을 찾는 말 — 담을 곳이 없어 보이는 표도 이 도구로
        out["결과"]["엑셀 문서"] = _EXCEL_HINT
    if _MEMO_QUERY.search(q) and isinstance(out.get("결과"), dict):      # 메모·의견서·Word 문서는 이 서버가 만들지 않음 — 한 줄 안내만
        out["결과"]["메모 문서"] = _MEMO_HINT
    return out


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
            else:      # 이어 줄 도구가 있으면 풀 길이 있으므로 붙이지 않는다
                res.update(_issue_fields())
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
    en_words = {_en_stem(w) for w in re.findall(r"[a-z]+", ql) if len(w) > 2 and w not in _EN_STOP}
    for name, desc in tools.items():
        if name == "calc_acquisition_house" and not house_purchase and any(
            word in qn for word in _HOUSE_PURCHASE_EXCLUSIONS + _NOT_SUPPORTED_EXEMPT
        ):
            continue
        if name.lower() in ql or name.replace("_", " ") in ql:
            scores[name] = scores.get(name, 0) + 5.0
            why.setdefault(name, []).append("도구 이름")
        if en_words:
            # 도구 이름·영문 첫 줄의 낱말은 무겁게, 나머지 설명문 낱말은 가볍게 센다
            head, body = _en_words(name, desc)
            hit_head = en_words & head
            hit_body = (en_words & body) - hit_head
            if hit_head or hit_body:
                sc = 2.0 * len(hit_head) + 0.5 * len(hit_body)
                if hit_head == en_words:  # 질의 낱말이 모두 이름·영문 첫 줄에 있음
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
        return {"결과": {"후보": [], "안내": "맞는 계산 도구가 없습니다. 조문·기한·절차 질문이면 korean-tax-mcp(find_article·law_article)로 근거를 찾아 답하고, 계산 도구가 없다는 사실을 답에 밝히세요.",
                       **_issue_fields()},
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
                    "근거 조회": "계산 결과의 '근거'에 적힌 조문은 korean-tax-mcp law_article(law_name, article, as_of=적용 기준일)로 확인하세요.",
                    "근거 서버": _LAW_MCP_HINT},
            "근거": "도구 목록 검색(세무 자문 아님)"}


_CATALOG: dict[str, str] | None = None


def _tool_catalog() -> dict[str, str]:
    global _CATALOG
    if _CATALOG is None:
        cat = {}
        for t in mcp._tool_manager.list_tools():
            if t.name != "find_tool":
                # 일반 검색 점수는 기본 기능 설명을 사용한다. 선택 기능의 검색어는 별칭으로 등록한다.
                summary = re.split(r"(?m)^\s*선택 입력:", t.description or "", maxsplit=1)[0]
                cat[t.name] = (t.title or "") + "\n" + summary
        _CATALOG = cat
    return _CATALOG


# 기존 Python 호출자도 server.<도구 이름>으로 MCP와 같은 함수를 호출한다.
globals().update((tool.name, tool.fn) for tool in mcp._tool_manager.list_tools())


def _keep_bool_for_engine(value, handler):
    """해당 숫자 칸은 엔진이 원래 참거짓 값으로 도구 고유의 오류를 돌려준다."""
    return value if isinstance(value, bool) else handler(value)


def _reject_numeric_bool(value):
    if isinstance(value, bool):
        raise ValueError(_chk.NUMERIC_BOOL_MESSAGE)
    return value


def _keep_nested_bool_for_guard(fields, json_rows=()):
    """SDK가 행 모델의 int 칸을 0·1로 바꾸기 전에 오류가 있는 인자만 원래 값으로 넘긴다."""
    def validate(value, handler, info):
        rows = _chk.json_row_list(value) if info.field_name in json_rows else value
        if _chk.nested_numeric_bool_issue(rows, fields[info.field_name], info.field_name):
            return value
        return handler(value)
    return validate


def _schema_types(schema):
    kind = schema.get("type")
    types = set(kind if isinstance(kind, list) else [kind] if kind else [])
    for part in schema.get("anyOf", ()):
        types |= _schema_types(part)
    return types


def _numeric_schema(schema):
    """숫자를 받는 칸(문자열·객체·배열 겸용 포함). 참거짓을 정상 값으로 받는 칸은 뺀다."""
    types = _schema_types(schema)
    return bool(types & {"integer", "number"}) and "boolean" not in types


def _configure_tool_arguments():
    """공개 스키마를 보존하면서 SDK 호출용 입력 모델에 검사를 붙인다."""
    engine_checks = {
        "provision_reserve_ledger": ("expected_usage_rate", "cost_ratio"),
        "resident_tax_business": ("area",),
        "tunnelling_gift": ("sales_total",),
        "tunnelling_gift_nts": ("sales_total",),
        # 확정되지 않은 버림 단위는 두 도구 모두 '미확인'과 필요한 입력을 돌려준다.
        "vehicle_tax_proration": ("truncate_unit",),
        "vehicle_tax_prepaid_refund": ("truncate_unit",),
    }
    for tool in mcp._tool_manager.list_tools():
        model = tool.fn_metadata.arg_model
        fields = engine_checks.get(tool.name, ())
        numeric_fields = [key for key, schema in tool.parameters.get("properties", {}).items()
                          if key not in fields and _numeric_schema(schema)]
        validators = {}
        if numeric_fields:
            validators["reject_bool"] = field_validator(*numeric_fields, mode="before")(_reject_numeric_bool)
        if fields:
            validators["keep_bool"] = field_validator(*fields, mode="wrap")(_keep_bool_for_engine)
        nested = _chk.NESTED_NUMERIC_FIELDS.get(tool.name)
        if nested:
            check = _keep_nested_bool_for_guard(nested, _chk.JSON_ROW_ARGUMENTS.get(tool.name, ()))
            validators["keep_nested_bool"] = field_validator(*nested, mode="wrap")(check)
        if model.model_config.get("extra") == "forbid" and not validators:
            continue
        name = model.__name__
        if tool.name in _LEGACY_NO_EXTRA_NAMES:
            name += "_NoExtra"
        tool.fn_metadata.arg_model = create_model(name, __base__=model, __config__=ConfigDict(extra="forbid"),
                                                  __validators__=validators)


_DISCOVERED_TOOLS = _register_tools(mcp)
_configure_tool_arguments()
_entry_catalog.configure(mcp._tool_manager.list_tools(), _DISCOVERED_TOOLS)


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


if __name__ == "__main__":
    main()
