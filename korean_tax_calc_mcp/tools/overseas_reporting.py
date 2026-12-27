"""해외 자산 신고·자료 제출 기한과 과태료 금액의 MCP 입력."""

from typing import Annotated, Literal

from pydantic import Field

from ..engine import errors
from ..engine.rate_table import select_rate
from ..engine import calc_overseas_reporting as _o
from . import Tool
from ._common import CalendarDate, Won, _READ_ONLY

Filing = Literal["해외금융계좌 신고", "해외직접투자명세등", "해외부동산등명세", "해외신탁명세"]


def _limitation_2019(due, case, impl):
    """법정신고기한 2019년 — 역외거래 가중(일반 7년·무신고 10년, 국제거래가 아닌 역외거래의 부정행위 15년)은 2019.1.1. 이후 성립분부터
    (법률 제16097호 부칙 제10조). 성립일 두 경우의 결과를 경우별로."""
    from ..engine import offshore_scope as OS
    new = impl(due, case, True, False, False, "2019-01-01")
    if case == "부정행위":
        old = impl(due, case, True, False, False, "2018-12-31", offshore_kind="국외자산·용역")
        a, b = "15년: 국제거래에서 발생한 부정행위, 또는 2019.1.1. 이후 성립분", "10년: 2018.12.31.까지 성립한 거주자끼리의 국외 자산·용역 거래에서 발생한 부정행위"
    else:
        old = impl(due, case, True, False, False, "2018-12-31")
        a, b = "2019.1.1. 이후 성립분(역외거래 가중)", "2018.12.31.까지 성립분(가중 없음)"
    if "error" in new or "error" in old:
        return new if "error" in new else old
    판단 = {"항목": "역외거래 부과제척기간", "결론": f"법정신고기한 {due} — 납세의무 성립일이 2019.1.1. 전인지에 따라 기간이 갈려 두 결과를 함께 보임",
            "근거": "국세기본법 제26조의2제1항, 법률 제16097호 부칙 제10조"}
    return OS.both(a, new, b, old, 판단)


def overseas_reporting_obligations(
    fiscal_end: Annotated[CalendarDate | None, Field(description="과세기간·사업연도 종료일(YYYY-MM-DD, 개인은 12-31). 2022-01-01~2027-12-31. filings를 넣으면 필수. 해외금융계좌는 이 날이 속하는 연도 보유분. 소명·자료 요구만 계산할 때는 그 요구의 대상이 된 과세기간 종료일(선택)")] = None,
    filings: Annotated[list[Filing] | None, Field(description="대상으로 확인된 신고·제출(여러 개) — 대상 여부는 조문 MCP offshore_case_guide에서 먼저 확인")] = None,
    trust_value: Annotated[Won, Field(description="해외신탁재산 가액(원, 선택, 제58조제8항의 시가) — 해외신탁명세 과태료 상한 계산. 개정 한도(10억원) 쪽은 제90조 과태료 부과대상 금액에 포함된 해외신탁재산을 뺀 가액이 바탕이니 해당하면 뺀 금액으로 따로 계산")] = 0,
    explanation_notice: Annotated[CalendarDate | None, Field(description="출처 소명 요구(통지)를 받은 날(선택) — explanation_for와 함께")] = None,
    explanation_for: Annotated[Literal["해외금융계좌", "취득자금"] | None, Field(description="무엇의 출처 소명인지: 해외금융계좌(신고의무 위반금액) / 취득자금(해외직접투자·해외부동산·해외신탁)")] = None,
    unexplained_amount: Annotated[Won, Field(description="소명하지 않거나 거짓으로 소명한 금액(원, 선택) — 20% 과태료 계산")] = 0,
    requested_amount: Annotated[Won, Field(description="소명을 요구받은 금액(원, 선택, 취득자금만) — 80% 이상 소명하면 전액 소명으로 보는 기준 계산")] = 0,
    request_date: Annotated[CalendarDate | None, Field(description="해외직접투자·해외부동산·해외신탁 명세의 제출·보완 요구를 받은 날(선택) — 60일 기한 계산")] = None,
    violation_date: Annotated[CalendarDate | None, Field(description="해외신탁명세 위반행위일(선택, YYYY-MM-DD) — 2027.1.1. 전이면 종전 한도 1억원, 이후면 개정 한도 10억원(법률 제22146호 부칙 제4조). 어느 날이 위반행위일인지는 도구가 판정하지 않음. 과세기간·사업연도 종료일 뒤의 날만. 비우면 제출기한 또는 자료 요구 뒤 60일 기한이 2026.12.31. 이후일 때 두 경우 금액을 함께 냄")] = None,
    tax_due_date: Annotated[CalendarDate | None, Field(description="관련 세금의 법정신고기한(선택) — 넣으면 그 세금이 역외거래에 해당할 때의 부과제척기간 만료일을 함께 냄(역외거래 해당 여부는 조문 MCP에서 확인)")] = None,
    tax_case: Annotated[Literal["일반", "무신고", "부정행위"], Field(description="제척기간용(tax_due_date와 함께): 일반(과소신고) / 무신고 / 부정행위")] = "일반",
) -> dict:
    """Due dates and penalty amounts for Korean overseas-asset filings (foreign financial accounts, outbound direct investment, overseas real estate, foreign trusts), source-of-funds explanation deadline and offshore limitation period (해외 자산 신고 기한).
    언제: 해외 계좌·현지법인·부동산·신탁의 신고·명세서 대상으로 확인된 뒤, 언제까지 내야 하고 안 내면 과태료가 얼마인지, 소명 요구를 받았으면 언제까지 소명해야 하는지 날짜와 금액을 볼 때.
    입력: 과세기간 종료일 → fiscal_end, 대상으로 확인된 신고·제출 → filings, 소명 요구를 받은 날 → explanation_notice·explanation_for, 자료 요구를 받은 날 → request_date.
    결과: 자료별 기한(휴일이면 다음 날)과 과태료, 소명기한(90일)·과태료(20%), 자료 요구 뒤 제출기한(60일), 역외거래에 해당할 때의 부과제척기간, 조문 MCP에 넘길 인자.
    예: 2026년분 해외금융계좌 → 2027-06-01~06-30. 12월 결산 해외직접투자명세등 → 2027-06-30. 2026-03-10 소명 요구 → 2026-06-08.
    대상 여부(금액 기준·지분율·거주자 범위·적용 시기)는 판정하지 않음 — 조문 MCP(korean-tax-mcp)의 offshore_case_guide. 계좌 과태료 금액은 overseas_account_reporting, 현지법인 서식은 overseas_subsidiary_statement."""
    try:
        if tax_due_date is None and tax_case != "일반":
            raise ValueError("tax_case는 tax_due_date(관련 세금의 법정신고기한)를 넣을 때만")
        r = _o.overseas_reporting_obligations(fiscal_end=fiscal_end, filings=filings, trust_value=trust_value, explanation_notice=explanation_notice,
                                              explanation_for=explanation_for, unexplained_amount=unexplained_amount, request_date=request_date,
                                              requested_amount=requested_amount, allow_empty=tax_due_date is not None,
                                              violation_date=violation_date)
        if tax_due_date is not None:
            from ..tools_procedure import assessment_limitation_impl
            lim = assessment_limitation_impl(tax_due_date.isoformat(), tax_case, True, False, False, None)
            if "error" in lim and select_rate("intl_filings.limitation_transition", tax_due_date.year) is not None:
                # 법정신고기한이 2019년이면 성립일(2018년인지 2019년인지)로 갈리는데 이 도구는 성립일을 받지 않는다 — 두 경우를 함께 보인다
                lim = _limitation_2019(tax_due_date.isoformat(), tax_case, assessment_limitation_impl)
            if "error" in lim:
                return lim
            res = lim.get("결과", lim)
            _keep = ("제척기간(년)", "기산일", "만료일")
            if "경우별" in res:          # 2018.12.31.까지 성립분의 부정행위 — 국제거래 15년 / 거주자끼리의 국외 자산·용역 거래 10년
                _body = {"경우별": {c: {k: v[k] for k in _keep if k in v} for c, v in res["경우별"].items()},
                         "확인할 것": lim["판단"][0]["결론"] + " — assessment_limitation의 offshore_kind·accrued_on"}
            else:
                _body = {k: res[k] for k in _keep if k in res}
            r["결과"]["역외거래 부과제척기간"] = ({"전제": "관련 세금이 역외거래에 해당할 때의 기간 — 해당 여부는 조문 MCP에서 확인"}
                                    | _body
                                    | {"근거": "국세기본법 제26조의2 — 자세한 계산은 assessment_limitation(offshore=true)"})
            r["결과"]["조문 MCP에서 확인"]["확인할 것"] += ", 관련 세금이 역외거래(국세기본법 제26조의2)에 해당하는지"
            _주의 = lim.get("주의") or []
            for _m in ([_주의] if isinstance(_주의, str) else _주의):
                if "공휴일표" in _m and _m not in r["주의"]:
                    r["주의"].append(_m)       # 만료일이 공휴일표 밖의 해면 그 알림을 함께 싣는다
        return r
    except ValueError as exc:
        return errors.error(str(exc), kind=errors.exception_kind(exc))


TOOLS = (
    Tool(
        fn=overseas_reporting_obligations, group="international",
        ko="해외 자산 신고 기한 — 해외금융계좌·해외직접투자·해외부동산·해외신탁 신고·명세서의 기한, 과태료, 출처 소명 기한, 역외 제척기간",
        en="Overseas asset filing due dates: accounts, direct investment, real estate, trusts, penalties, explanation deadline and limitation period",
        sample={"fiscal_end": "2026-12-31", "filings": ["해외금융계좌 신고", "해외직접투자명세등", "해외부동산등명세"]},
        options=_READ_ONLY,
    ),
)
