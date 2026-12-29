"""특수관계·일감몰아주기 판정과 신고서 사전검토를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import functools
from datetime import date
from typing import Annotated, Literal, cast

from pydantic import BaseModel, Field

from ..engine import errors
from ..audit.agents import related as _R
from ..audit.agents.precheck import run as _precheck_run
from ..audit.agents.related_intake import norm_name
from ..engine import verified2027 as _V27, inputs as _chk
from ..lawcore.calls import CallBudgetExceeded
from ..security import mask_secrets

from ._common import CALC, CALC_OPEN, _neg_err
from ._year_rules import _TUNNEL_2027, _dates_2027, _same_text_2027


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


def _pdf_guard(fn):
    """PDF 도구용 가드: 키 없으면 mode=host_ai로 로컬 추출, 있으면 solar_cloud."""
    @functools.wraps(fn)
    def w(*a, **k):
        try:
            if not _upstage_key():
                return _host_ai_response(a[0] if a else k.get("pdf_path", ""), fn.__name__)
            return fn(*a, **k)
        except Exception as e:
            return errors.with_kind({"error": mask_secrets(str(e)), "안내": "PDF 처리 중 오류 — 문서 형식·내용을 확인하세요"}, errors.exception_kind(e))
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
    from ..audit.agents import upstage
    raw = upstage.extract_text_local(pdf_path)
    text = raw.strip()
    scanned = len(text) < 200  # 텍스트 거의 없음 → 스캔 PDF

    extraction_text = text[:20000] if text else ""
    next_tool_fn = _NEXT_TOOLS.get(cast(str, tool_name), "해당 도구")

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


def _cleanup_guide(tool_name: str | None) -> str:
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


def _tunnel_fy(fiscal_year_end, fiscal_year_start):
    """일감몰아주기 사업연도 인자 검증 → (on, fiscal_start, 주의 목록, 오류 dict|None)."""
    if fiscal_year_end is None:
        return "2099-12-31", None, ["fiscal_year_end 생략 — 2018.1.1. 이후 종료 사업연도 규정(중소 50%·10%, 중견 40%·10%의 각 1/2, 일반 5% 초과 × 보유비율)과 "
                                    "현행 친족 범위(4촌 혈족·3촌 인척)로 계산. 2017.12.31. 이전 종료분·2023.2.28. 이전 종료분은 사업연도 종료일을 넣어야 함"], None
    try:
        e = _chk.to_date("fiscal_year_end", fiscal_year_end)
        st = _chk.to_date("fiscal_year_start", fiscal_year_start) if fiscal_year_start else None
    except ValueError as ex:
        return None, None, [], errors.input_error(str(ex), kind=errors.exception_kind(ex))
    if not (date(_chk.YEAR_MIN, 1, 1) <= e <= date(_chk.year_limit(), 12, 31)):
        return None, None, [], errors.input_error(f"fiscal_year_end={fiscal_year_end} — 2016.1.1.~{_chk.year_limit()}.12.31. 종료 사업연도만 지원(그 밖은 시행본을 대조하지 않음)", kind=errors.OUT_OF_RANGE)
    if st is not None and st > e:
        return None, None, [], errors.input_error(f"fiscal_year_start={fiscal_year_start}가 fiscal_year_end={fiscal_year_end}보다 뒤")
    return e.isoformat(), (st.isoformat() if st else None), [], None


def _tunnel_sales_err(sales_total, sales_by_corp, excluded) -> dict | None:
    """매출액은 음수일 수 없고, 특수관계법인 매출 합계는 총 매출액을 넘을 수 없음(특수관계법인거래비율 = 특관매출 ÷ 총매출, 법 제45조의3①1호가목)."""
    sbc = sales_by_corp if isinstance(sales_by_corp, dict) else {}
    if isinstance(sales_total, bool):
        return errors.input_error(f"sales_total={sales_total!r} — 총 매출액(원)은 0 이상의 숫자")
    err = _tunnel_amounts_err("sales_by_corp", sbc)
    if err:
        return err
    e = _neg_err(("sales_total", sales_total, "총 매출액"), (excluded[0], excluded[1], "과세제외매출액"),
                 *[(f"sales_by_corp[{k!r}]", v, "특수관계법인 매출액") for k, v in sbc.items()])
    if e:
        return e
    tot = sum(v for v in sbc.values() if _chk.is_number(v))
    if _chk.is_number(sales_total) and tot > sales_total:
        return errors.input_error(f"sales_by_corp 합계 {tot:,.0f}원이 sales_total {sales_total:,.0f}원보다 큼 — 특수관계법인 매출은 총 매출액의 일부입니다. 두 금액을 확인하세요")
    return None


def _tunnel_amounts_err(field, values):
    for k, v in (values or {}).items():
        if isinstance(v, bool):
            return errors.input_error(f"{field}[{k!r}]={v!r} — 숫자로 넣으세요")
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


def _precheck_summary(out):
    """return_precheck detail='요약': 같은 칸을 두고 '이상 없음'·'자료 부족' 목록만 비운다.
    건수는 '요약', 무엇을 받으면 판정되는지는 '자료 부족 안내'(주제별)에 그대로 있다."""
    short = dict(out)
    short["이상 없음"] = []
    short["자료 부족"] = []
    short["세부"] = (f"요약 — 이상 없음 {len(out['이상 없음'])}건·자료 부족 {len(out['자료 부족'])}건의 규칙별 목록은 뺐습니다. "
                   "건수는 '요약', 받을 자료는 '자료 부족 안내'에 있습니다. 규칙별 목록은 같은 입력에 detail='전체'로.")
    return short


def register(mcp, _guard):
    # ───────── 세무조사 판정 도구 10개 ─────────
    @mcp.tool(annotations=CALC_OPEN, description="""Related party test between two persons under national tax, corporate tax and gift tax acts (특수관계 판정).
언제: 두 당사자의 특수관계와 적용 호수를 국세기본법·법인세법·상증법별로 확인할 때.
입력: 2016~2026년 사실관계 기준일, 친족·지분·임직원 관계를 입력한다. 생계를 함께하는 친족은 livelihood_shared에 동거·생활비·독립생계 자료를 넣는다. 친족 범위는 2023.3.1. 전후가 다르다.""")
    @_guard
    @_dates_2027([_V27.no_pending("국세기본법 시행령", "제1조의2"), _same_text_2027("법인세법 시행령", "제2조제8항"), _V27.no_pending("상속세 및 증여세법 시행령", "제2조의2")])
    def related_judge(a: Annotated[str, Field(description='당사자 a(이름)')], b: Annotated[str, Field(description='당사자 b(이름)')],
                      on: Annotated[str, Field(description='사실관계 시점 YYYY-MM-DD(필수, 친족 범위·조문 위치가 시점마다 다름)')],
                      people: Annotated[dict, Field(description="사람·법인 목록 {이름: {\"구분\": \"개인\"|\"법인\"}")],
                      family: Annotated[list, Field(description="친족 관계 목록 [[a, b, \"부모자녀\"|\"배우자\"]] — [부모, 자녀] 순서")],
                      stakes: Annotated[list, Field(description="직접보유비율 목록 [[보유자, 법인, 지분율(0~1)]]")],
                      officers: Annotated[dict | None, Field(description="임원 목록 {법인: [이름]}")] = None,
                      employees: Annotated[dict | None, Field(description="직원 목록 {법인: [이름]}")] = None,
                      livelihood: Annotated[list | None, Field(description="부양 관계 [[부양자, 피부양자]]")] = None,
                      livelihood_shared: Annotated[list | None, Field(description="생계를 함께하는 친족 사실관계 [{친족, 상대방(임원·사용인·생계유지자), 주민등록_동일세대: true|false|모름, 동거_사실: 같은집_공유구조|같은집_독립구조|따로거주|모름, 생활비_공동부담: 공동|각자분담_증빙있음|각자분담_증빙없음|일방지원|모름, 독립생계_소득: 안정소득_있음|소액_일시|없음|모름, 경제적_지원: 정기송금_있음|차입후상환|용돈수준|제3자_지원|없음|모름, 별거_사유: 취학|질병요양|근무|사업|혼인파탄|독립|해당없음, 별도_임대차: bool, 별거_증빙_유형: [공과금·관리비_명의|금융_송금|출입국|전화·인터넷_가입|임대차_중개확인|진술서만|없음], 연말정산_부양가족_등록: bool, 수입_상대방계좌_입금: bool, 혼인_독립가구: bool, 친족관계?: 배우자|혈족|인척, 촌수?}]")] = None,
                      influence: Annotated[list | None, Field(description="사실상 영향력 [[사실상 영향력자, 법인]]")] = None,
                      group: Annotated[dict | None, Field(description="기업집단 {기업집단: [계열회사]}")] = None,
                      group_exempt: Annotated[dict | None, Field(description="공정위 계열편입 유예·제외 통지 {법인: 통지 내용}")] = None,
                      with_citation: Annotated[bool, Field(description='법령 인용 포함 여부(기본 True)')] = True) -> dict:
        from ..audit.agents.related_intake import normalize, to_case
        _chk.supported_year("on", on)   # 2016~2026 밖 기준일은 판정하지 않음(그 전 시행령의 친족 범위·호 구조를 대조하지 않음)
        try:
            case = to_case(normalize({"people": people, "family": family, "stakes": stakes, "officers": officers, "employees": employees,
                                      "livelihood": livelihood, "livelihood_shared": livelihood_shared, "influence": influence, "group": group}))
            case["group_exempt"] = {norm_name(k): v for k, v in (group_exempt or {}).items()}
            a, b = norm_name(a), norm_name(b)
            return _R.judge_all_at(case, a, b, on) if with_citation else _R.judge_all(case, a, b, on)
        except CallBudgetExceeded as e:
            return errors.error(str(e), kind=errors.LOOKUP_FAILED)
        except ValueError as e:
            return errors.with_kind({"error": "입력 확인 필요 — 판정하지 않음", "문제": [str(e)]}, errors.exception_kind(e))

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
                return errors.input_error(str(ex), kind=errors.exception_kind(ex))
        who, why = _R.dominant_shareholder(people, [tuple(x) for x in family], _R.stake_rows(stakes), corp, on or "2099-12-31")
        out = {"지배주주": who, "판정": why}
        if on:
            blood, inlaw = _R.kin_limits(on)
            out["친족 범위"] = f"{blood}촌 이내 혈족·{inlaw}촌 이내 인척(기준일 {on}, 국세기본법 시행령 제1조의2① — 2023.3.1. 시행 개정 전후)"
        else:
            out["주의"] = "on 생략 — 현행 친족 범위(4촌 혈족·3촌 인척)로 판정. 2023.2.28. 이전 종료 사업연도는 on을 넣어야 함(당시 6촌·4촌)"
        return out

    @mcp.tool(annotations=CALC, description="""Gift tax: deemed gift profit from intra-group business transfer, simplified formula (일감몰아주기 증여의제이익).
일감몰아주기 증여의제이익(상증법 제45조의3, 제10항 과세제외매출액 직접 입력, 제14항·제15항 미반영). 언제: 일감몰아주기 검토에서 증여의제이익을 간단히 계산할 때(국세청 신고안내 전체 산식은 tunnelling_gift_nts 사용).
입력: 수혜자(이름) → beneficiary, 기업 규모(중소|중견|일반) → size, 총 매출액 → sales_total, sales_by_corp={거래처 법인: 매출액} → sales_by_corp, 세후영업이익 → after_tax_op_profit, people={이름: {구분: "개인"|"법인"}} → people, family=[[a, b, "부모자녀"|"배우자"]] → family, stakes=[[보유자, 법인, 지분율(0~1)]] → stakes, 제10항·제14항 과세제외매출액 → excluded_sales.
사업연도: 수혜법인 사업연도 종료일 → fiscal_year_end(개시일 → fiscal_year_start). 2017.12.31. 이전 종료분은 종전 계산식(일반: 정상거래비율의 1/2인 15% 초과 거래비율 × 3% 초과 보유비율, 중소·중견: 정상거래비율 초과 × 10% 초과), 중견 정상거래비율은 2017년 개시 사업연도부터 40%(그 전 50%). 2018.1.1. 이후 종료분은 현행식. 친족 범위는 2023.2.28.까지 6촌 혈족·4촌 인척. 2016~2026 종료 사업연도만 지원.
결과: 증여의제이익, 근거(상증법 제45조의3, 시행령 제34조의3 — 2020.2.10.까지는 제34조의2). 일감몰아주기 증여의제이익(상증법 제45조의3).""")
    @_guard
    @_dates_2027([_TUNNEL_2027, _V27.no_pending("상속세 및 증여세법 시행령", "제34조의3")])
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
언제: 일감몰아주기 증여의제이익을 국세청 신고안내 산식으로 구할 때.
입력: 수혜법인 사업연도 종료일(2016~2026)과 개시일, 출자관계별 매출·배당을 넣는다. 2017년까지 종료분은 종전 산식이다. 종료일 생략 시 2018년 이후 규정이 적용된다.""")
    @_guard
    @_dates_2027([_TUNNEL_2027, _V27.no_pending("상속세 및 증여세법 시행령", "제34조의3")])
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
        for field, values in (("relations", relations), ("holdings_in_related", holdings_in_related), ("excluded_by_corp", excluded_by_corp)):
            err = _tunnel_amounts_err(field, values)
            if err:
                return err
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
        from ..audit.agents import related_intake
        return _add_ai_mark(related_intake.from_pdf(pdf_path))

    @mcp.tool(annotations=CALC_OPEN, description="""Gift tax intra-group business transfer PDF review: extract tables and compute deemed gift (일감몰아주기 PDF 검토).
일감몰아주기 검토 자료 PDF → 표 추출 → 코드가 지배주주·출자관계·증여의제이익 계산. 언제: PDF로 된 일감몰아주기 검토 자료에서 관계표를 추출해 tunnelling_gift_nts 입력으로 정리할 때.
입력: PDF 파일 경로 → pdf_path.
결과: 지배주주·출자관계·증여의제이익 계산 결과(초안) + AI 생성 표시(필요 시). 자료의 사업연도를 읽어 그 사업연도 규정으로 계산(2017.12.31. 이전 종료분은 종전 계산식), 못 읽으면 2018.1.1. 이후 규정으로 계산하고 '확인 필요'에 표시. UPSTAGE_API_KEY 없이도 pypdf 로컬 추출 후 정리 가능(기본), 키 설정 시 Document Parse + Solar Pro 4로 더 정교한 표 추출. 결과는 사람 확인. 일감몰아주기 검토 자료 PDF에서 표를 뽑는다.""")
    @_pdf_guard
    def tunnelling_from_pdf(pdf_path: Annotated[str, Field(description="PDF 파일 경로")]) -> dict:
        from ..audit.agents import tunnel_intake
        return _add_ai_mark(tunnel_intake.from_pdf(pdf_path))

    @mcp.tool(annotations=CALC, description="""Tax return precheck: list of suspected errors before a tax audit (신고서 사전검토).
신고서 사전검토(조사 착수 전 오류 의심 목록). 언제: 세무조사 착수 전에 신고서 값으로 오류 의심 항목을 미리 점검할 때. 입력: data={입력키: 값}, tax=법인|부가|소득(생략 시 전체) — 입력키는 precheck_schema로 먼저 확인.
연도: 소득은 "귀속연도"(2016~2027 — 2027은 시행본과 대조한 규칙만, 중소기업 취업자 감면 등은 자료 부족), 부가는 "신고.과세기간"('YYYY-1'|'YYYY-2', 2016-1~2027-2 — 2027은 간주임대료 제외)을 넣어야 그 연도 시행 규정(세율·공제·비과세 한도·감면 요건·공제율·이자율)으로 판정 — 없거나 범위 밖이면 연도에 따라 달라지는 규칙은 자료 부족.
결과: 오류 의심·이상 없음·자료 부족·사실 확인 필요. detail='요약'이면 '이상 없음'·'자료 부족' 목록은 건수와 주제별 '자료 부족 안내'로만 주어 응답이 약 1/3로 줄어든다(오류 의심·사실 확인 필요는 그대로).""")
    @_guard
    def return_precheck(data: Annotated[dict, Field(description='신고서 입력키·값 사전(dictionary). 입력키는 precheck_schema로 확인')], tax: Annotated[str | None, Field(description="세목('법인'|'부가'|'소득'), 생략 시 전체")] = None,
                        detail: Annotated[Literal["전체", "요약"], Field(description="'전체'(기본) | '요약' — 요약은 '이상 없음'·'자료 부족' 목록을 건수·주제별 안내로 줄임", json_schema_extra={"x-opt-in": True})] = "전체") -> dict:
        out = _precheck_run(data, tax)
        return _precheck_summary(out) if detail == "요약" else out

    @mcp.tool(annotations=CALC, description="""Tax return precheck input schema: keys, units and required fields (사전검토 입력스키마).
신고서 사전검토 입력스키마. 언제: return_precheck·영어로 된 신고서 PDF 도구 입력 전에 어떤 키를 넣어야 하는지 확인할 때. 입력: tax=법인|부가|소득. 결과: 각 입력키의 의미·단위·필수 여부를 목록으로 반환한다.""")
    @_guard
    def precheck_schema(tax: Annotated[Literal["법인", "부가", "소득"], Field(description="사전검토 세목('법인'|'부가'|'소득')")] ) -> dict:
        from ..audit.agents.precheck import REGISTRY
        from ..audit.agents.precheck import corp as _c, vat as _v, income as _i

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

    @mcp.tool(annotations=CALC_OPEN, description="""Corporate tax return PDF precheck: extract forms and list suspected errors (법인세 신고서 PDF 사전검토).
법인세 신고서 PDF(별지 1·3·50호) → 표 추출 → 사전검토(오류 의심 목록). 언제: 법인세 신고서 PDF에서 값을 추출해 return_precheck 입력으로 정리할 때.
입력: PDF 파일 경로 → pdf_path.
결과: 오류 의심·이상 없음·자료 부족·사실 확인 필요 목록 + 서식 간 대사·세액 체인 재계산 + AI 생성 표시(필요 시). UPSTAGE_API_KEY 없이도 pypdf 로컬 추출 후 return_precheck 입력으로 정리 가능(기본), 키 설정 시 Document Parse + Solar Pro 4로 더 정교한 표 추출. 법인세 신고서 PDF에서 표를 추출해 사전검토한다.""")
    @_pdf_guard
    def return_precheck_pdf(pdf_path: Annotated[str, Field(description="PDF 파일 경로")]) -> dict:
        from ..audit.agents import return_intake
        return _add_ai_mark(return_intake.precheck_pdf(pdf_path))
