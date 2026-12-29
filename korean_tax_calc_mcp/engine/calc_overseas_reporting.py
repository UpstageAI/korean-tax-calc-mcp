"""해외 자산 신고·자료 제출의 기한·과태료 금액 계산 — 해외금융계좌, 해외직접투자명세등, 해외부동산등명세, 해외신탁명세.

근거: 국제조세조정에 관한 법률 제53조·제56조·제58조·제59조·제90조·제91조, 국세기본법 제5조(기한의 특례).
누가 어떤 신고·제출·소명 대상인지와 적용 시기는 판정하지 않는다 — 조문 MCP(korean-tax-mcp)의 offshore_case_guide에서 확인한 것을 입력으로 받는다.
계좌 과태료의 구간별 금액은 overseas_account_reporting, 현지법인 명세서 종류는 overseas_subsidiary_statement가 계산한다.
"""
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, cast

from . import errors
from .rate_table import rate_bounds, rate_rows, select_rate, known_rate
from . import calc_deadline as DL
from .inputs import need

FILINGS = ("해외금융계좌 신고", "해외직접투자명세등", "해외부동산등명세", "해외신탁명세")
EXPLANATIONS = ("해외금융계좌", "취득자금")
_GUIDE_HOLDING = {"해외금융계좌 신고": "해외금융계좌", "해외직접투자명세등": "해외현지법인", "해외부동산등명세": "해외부동산", "해외신탁명세": "해외신탁"}
_GUIDE_LAST_YEAR = 2027             # offshore_case_guide의 year 범위 끝(2016~2027) — 조문 MCP 범위가 바뀌면 이 값만 맞춘다
_PENALTY = {
    "해외금융계좌 신고": ("기한까지 신고하지 않거나 과소 신고하면 미신고·과소신고 금액의 20% 이하 과태료 — 금액은 overseas_account_reporting", "국제조세조정에 관한 법률 제53조제1항·제90조제1항"),
    "해외직접투자명세등": ("기한까지 내지 않거나 거짓으로 내면 5천만원 이하 과태료(부과 대상 범위는 조문 MCP에서 확인)", "국제조세조정에 관한 법률 제58조제1항·제91조제1항"),
    "해외부동산등명세": ("기한까지 내지 않거나 거짓으로 내면 대통령령으로 정하는 취득가액·처분가액·투자운용 소득의 10% 이하 과태료(1억원 한도)", "국제조세조정에 관한 법률 제58조제2항·제91조제2항"),
    "해외신탁명세": ("기한까지 내지 않거나 거짓으로 내면 해외신탁재산 가액의 10% 이하 과태료", "국제조세조정에 관한 법률 제58조제3항·제91조제4항"),
}
_FIRST, _LAST = rate_bounds("intl_filings.reporting_period")
# 해외신탁명세 과태료 한도(제91조제4항): 시행일 → 한도. 2026.12.22. 개정으로 2027.1.1.부터 10억원(제90조 과태료 부과대상 금액에 포함된 해외신탁재산은 제외)
_TRUST_CAP = tuple((r.start, r.value) for r in rate_rows("intl_filings.trust_cap"))
_TRUST_CAP_NEW = _TRUST_CAP[-1][0]
_TRUST_FIRST = rate_bounds("intl_filings.trust_fiscal_end")[0]         # 제58조제3항 개정규정 시행일 — 이 날 이후 개시하는 과세기간·사업연도부터(법률 제19928호 부칙 제1조 단서·제3조)
_PENALTY_ARTICLES_FROM = rate_bounds("intl_filings.renumbered_penalty_articles")[0]
_NOTICE_LAST = rate_bounds("intl_filings.report_notice")[1]       # 요구·통지일 상한 — 공휴일표 밖 연도는 기한에 알림이 붙음


def _due(raw: date, 이름: str, 주의: list) -> dict:
    day, note, outside = DL.due_with_notes(raw, 이름)
    out = {"기한": day.isoformat(), "기한(이월 전)": raw.isoformat()}
    if note:
        out["기한 이월"] = note
    if outside and outside not in 주의:
        주의.append(outside)
    return out


def overseas_reporting_obligations(fiscal_end: date | None = None, filings: list | None = None, trust_value: int = 0,
                                   explanation_notice: date | None = None, explanation_for: str | None = None, unexplained_amount: int = 0,
                                   request_date: date | None = None, requested_amount: int = 0, allow_empty: bool = False,
                                   violation_date: date | None = None) -> dict:
    filings = list(dict.fromkeys(filings or []))
    need(fiscal_end is not None or not filings, "filings(신고·제출 기한)를 계산하려면 fiscal_end(과세기간·사업연도 종료일)가 필요")
    errors.require_range(fiscal_end is None or select_rate("intl_filings.reporting_period", fiscal_end) is not None, f"fiscal_end — {_FIRST.isoformat()}~{_LAST.isoformat()}에 끝나는 과세기간·사업연도만 지원")
    need(all(f in FILINGS for f in filings), f"filings 원소는 {' | '.join(FILINGS)}")
    need(filings or explanation_notice or request_date or allow_empty, "filings(대상으로 확인된 신고·제출), explanation_notice, request_date 중 하나는 필요")
    need(all(type(v) is int and v >= 0 for v in (trust_value, unexplained_amount, requested_amount)), "trust_value·unexplained_amount·requested_amount는 0 이상의 정수(원)")
    need(not trust_value or "해외신탁명세" in filings, "trust_value(해외신탁재산 가액)는 filings에 '해외신탁명세'가 있을 때만")
    errors.require_range("해외신탁명세" not in filings or fiscal_end >= _TRUST_FIRST,
         f"해외신탁명세는 {_TRUST_FIRST.isoformat()} 전에 끝난 과세기간·사업연도에는 이 도구가 다루지 않음 — 제58조제3항 개정규정은 2025.1.1. 시행이고 "
         "2025.1.1. 이후 개시하는 과세기간·사업연도부터 적용(법률 제19928호 부칙 제1조 단서·제3조)")
    need(violation_date is None or "해외신탁명세" in filings, "violation_date(해외신탁명세 위반행위일)는 filings에 '해외신탁명세'가 있을 때만")
    errors.require_range(violation_date is None or select_rate("intl_filings.trust_cap", violation_date) is not None, f"violation_date — 2025-01-01~{_NOTICE_LAST.isoformat()}")
    need(violation_date is None or violation_date > cast(date, fiscal_end),
         f"violation_date({violation_date}) — 과세기간·사업연도 종료일({fiscal_end}) 뒤의 날이어야 함. 명세 제출 기간이 종료일이 속하는 달의 말일부터라(제58조제3항) 그 과세기간 명세를 내지 않거나 거짓으로 낸 위반은 종료일 뒤에 생기는 것으로 봄")
    need((explanation_notice is None) == (explanation_for is None), "explanation_notice(소명 요구를 받은 날)와 explanation_for(해외금융계좌 | 취득자금)는 함께")
    need(explanation_for is None or explanation_for in EXPLANATIONS, f"explanation_for는 {' | '.join(EXPLANATIONS)}")
    need(not unexplained_amount or explanation_notice is not None, "unexplained_amount(소명하지 않은 금액)는 explanation_notice가 있을 때만")
    need(not requested_amount or explanation_for == "취득자금", "requested_amount(소명을 요구받은 금액)는 explanation_for='취득자금'일 때만 — 80% 기준(제59조제2항) 계산용")
    need(not requested_amount or unexplained_amount <= requested_amount, "unexplained_amount(소명하지 않은 금액)가 requested_amount(요구받은 금액)보다 큼")
    need(request_date is None or not filings or any(f != "해외금융계좌 신고" for f in filings), "request_date(자료 제출·보완 요구를 받은 날)는 명세서(해외직접투자·해외부동산·해외신탁)에만 — 제58조제5항")
    for 이름, d in (("explanation_notice", explanation_notice), ("request_date", request_date)):
        errors.require_range(d is None or select_rate("intl_filings.report_notice", d) is not None, f"{이름}는 {_FIRST.isoformat()}~{_NOTICE_LAST.isoformat()}")
    주의: list[str] = []
    rows: list[dict[str, Any]] = []
    out: dict[str, Any] = {}
    y = fiscal_end.year if fiscal_end else None
    for f in filings:
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert fiscal_end is not None and y is not None  # filings가 있으면 위 need()로 fiscal_end가 보장됨
        불이행, 근거 = _PENALTY[f]
        row: dict[str, Any]
        if f == "해외금융계좌 신고":
            row = {"자료": f, "기간": f"{y + 1}-06-01~{y + 1}-06-30", **_due(date(y + 1, 6, 30), "신고기한", 주의),
                   "계산": f"{y}년 보유분 — 다음 연도 6월 1일부터 30일까지"}
        else:
            row = {"자료": f, **_due(DL.month_end_plus(fiscal_end, 6), "제출기한", 주의), "계산": "과세기간·사업연도 종료일이 속하는 달의 말일부터 6개월"}
        if f == "해외신탁명세":
            옛, 새 = _TRUST_CAP[0][1], _TRUST_CAP[1][1]
            요구기한 = DL.roll(request_date + timedelta(days=60))["날짜"] if request_date is not None else None     # 제58조⑥ — 아래 '자료 제출·보완 요구' 칸과 같은 날
            기한 = date.fromisoformat(row["기한"])
            제외 = "제90조 과태료 부과대상 금액에 포함된 해외신탁재산은 제외"
            액 = lambda cap, 이름: f"min(가액 {trust_value:,}원 × 10%, {이름}) = {min(trust_value // 10, cap):,}원"
            # 법률 제22146호 부칙 제4조: "이 법 시행 전의 위반행위에 대하여 과태료를 부과할 때에는 … 종전의 규정에 따른다" — 2027.1.1. 전의 위반행위는 1억원, 그 뒤는 10억원
            if violation_date is not None:
                if known_rate("intl_filings.trust_cap", violation_date).start == _TRUST_CAP_NEW:
                    불이행 += f"(위반행위일 {violation_date.isoformat()} — 2027.1.1. 이후의 위반행위라 개정 한도 10억원, {제외}. 법률 제22146호 부칙 제4조)"
                    불이행 += f" — 과태료 최고액 = {액(새, '10억원')}" if trust_value else ""
                else:
                    불이행 += f"(위반행위일 {violation_date.isoformat()} — 2027.1.1. 시행 전의 위반행위라 종전 한도 1억원. 법률 제22146호 부칙 제4조)"
                    불이행 += f" — 과태료 최고액 = {액(옛, '1억원')}" if trust_value else ""
            elif fiscal_end >= _TRUST_CAP_NEW - timedelta(days=1):     # 종료일이 2026.12.31. 이후 — 그 과세기간 명세의 위반행위는 모두 종료일 뒤, 곧 2027.1.1. 이후
                불이행 += f"(과세기간·사업연도가 2026.12.31. 이후에 끝나 위반행위가 2027.1.1. 이후 — 개정 한도 10억원, {제외}. 법률 제22146호 부칙 제4조)"
                불이행 += f" — 과태료 최고액 = {액(새, '10억원')}" if trust_value else ""
            elif 기한 >= _TRUST_CAP_NEW - timedelta(days=1) or (요구기한 is not None and 요구기한 >= _TRUST_CAP_NEW - timedelta(days=1)):
                # 제출기한(제58조③) 또는 자료 요구 뒤 60일 기한(제58조⑥ — 제91조④2호 위반)이 2026.12.31. 이후 — 기한을 넘기는 때가 시행일에 걸치거나 그 뒤
                if 기한 >= _TRUST_CAP_NEW:
                    까닭 = f"기한({기한.isoformat()})까지 내지 않은 위반은 2027.1.1. 이후지만, 2026년 안에 거짓으로 낸 경우 등은 시행 전 위반행위일 수 있음"
                elif 기한 == _TRUST_CAP_NEW - timedelta(days=1):
                    까닭 = "제출기한이 2026.12.31.이라 기한이 지나는 때가 시행일과 맞닿음"
                else:
                    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
                        assert 요구기한 is not None  # 위 elif 조건에서 기한이 시행 전이면 요구기한 쪽이 참이었음
                    까닭 = (f"제출기한({기한.isoformat()})은 시행 전에 지났지만, 자료 제출·보완 요구에 따른 기한({요구기한.isoformat()})이 2026.12.31. 이후라 "
                          "그 요구가 해외신탁명세에 대한 것이면 그 기한을 넘기는 위반(제91조제4항제2호)은 시행 뒤일 수 있음")
                불이행 += (f"(2027.1.1. 이후의 위반행위는 개정 한도 10억원({제외}), 그 전의 위반행위는 종전 한도 1억원 — 법률 제22146호 부칙 제4조. "
                        f"{까닭}. 어느 날을 위반행위일로 볼지는 조문 글자로 정해지지 않아 판정하지 않음 — violation_date(위반행위일)를 넣으면 한 금액으로 계산)")
                if trust_value:
                    불이행 += f" — 과태료 최고액: 위반행위가 2027.1.1. 이후면 {액(새, '10억원')}, 그 전이면 {액(옛, '1억원')}"
            else:
                불이행 += "(1억원 한도 — 제출기한이 2027.1.1. 시행 전에 지남. 2027.1.1. 이후에 한 위반행위라면 개정 한도 10억원이니 violation_date를 넣어 계산. 법률 제22146호 부칙 제4조)"
                if trust_value:
                    불이행 += f" — 과태료 최고액 = {액(옛, '1억원')}"
        rows.append(row | {"과태료": 불이행, "근거": 근거})
    if rows:
        out["신고·제출 기한"] = rows
    if explanation_notice is not None:
        계좌 = explanation_for == "해외금융계좌"
        금액 = f" — {unexplained_amount:,}원 × 20% = {unexplained_amount // 5:,}원" if unexplained_amount else ""
        if not 계좌 and requested_amount and unexplained_amount * 5 <= requested_amount:
            금액 = f" — 요구받은 {requested_amount:,}원 중 {requested_amount - unexplained_amount:,}원(80% 이상)을 소명해 전액 소명한 것으로 봄 → 0원"
        elif not 계좌 and unexplained_amount and not requested_amount:
            금액 += "(요구받은 금액의 80% 이상을 소명했으면 전액 소명으로 보아 과태료 없음 — requested_amount를 넣으면 계산)"
        소명 = {"대상": "신고의무 위반금액의 출처(해외금융계좌)" if 계좌 else "취득자금의 출처(해외직접투자·해외부동산·해외신탁)",
              **_due(explanation_notice + timedelta(days=90), "소명기한", 주의),
              "계산": ("소명 요구를 받은 날부터 90일" if 계좌 else "통지를 받은 날부터 90일") + "(부득이한 사유로 연장을 신청해 과세당국이 승인하면 60일 범위에서 한 차례만 연장)",
              "소명하지 않거나 거짓으로 소명한 경우": "그 금액의 20% 과태료" + 금액,
              "근거": "국제조세조정에 관한 법률 제56조·제90조제2항" if 계좌 else "국제조세조정에 관한 법률 제59조·제91조제3항"}
        if not 계좌:
            소명["기준"] = "요구받은 금액의 80% 이상을 소명하면 전액 소명한 것으로 봄(제59조제2항)"
        out["출처 소명"] = 소명
    if request_date is not None:
        out["자료 제출·보완 요구"] = {**_due(request_date + timedelta(days=60), "제출기한", 주의), "계산": "해외현지법인명세서등(해외직접투자명세등·해외부동산등명세·해외신탁명세)의 제출·보완 요구를 받은 날부터 60일",
                               "과태료": "이 기한까지 내지 않거나 거짓으로 내면 명세서 종류별 과태료 대상(제91조제1항·제2항·제4항 각 제2호)",
                               "근거": "국제조세조정에 관한 법률 제58조제5항·제6항"}
    인자: dict[str, Any] = {"holdings": [_GUIDE_HOLDING[f] for f in filings]} if filings else {}
    if y is not None and y <= _GUIDE_LAST_YEAR:
        인자 = {"year": y} | 인자
    out["조문 MCP에서 확인"] = {"도구": "offshore_case_guide(korean-tax-mcp)", "인자": 인자, "추가로 넣을 인자": "actor(개인 | 법인), unreported(내지 않은 것)",
                           "확인할 것": "누가 신고·제출·소명 대상인지(금액 기준, 지분율, 거주자 범위, 면제 사유)와 연도별 적용 시기, 과태료를 부과하지 않는 사유, "
                                   "수정신고·기한 후 신고를 해서 계좌 출처 소명 규정이 적용되지 않는 경우인지(제56조제3항)"}
    if "해외금융계좌 신고" in filings and (cast(date, fiscal_end).month, cast(date, fiscal_end).day) != (12, 31):
        주의.append(f"해외금융계좌는 역년 기준 — fiscal_end가 속하는 {y}년 보유분으로 계산함")
    개정_관련 = any(f != "해외금융계좌 신고" for f in filings) or explanation_for == "취득자금" or request_date is not None
    if "해외신탁명세" in filings and select_rate("intl_filings.trust_full_year", cast(date, fiscal_end)) is not None:
        주의.append("해외신탁명세는 법률 제19928호 부칙 제3조의 적용례(2025.1.1. 이후 개시하는 과세기간·사업연도, 신탁 종류별로 다름)가 있음 — 조문 MCP에서 확인")
    if 개정_관련 and (fiscal_end is None or select_rate("intl_filings.trust_full_year", fiscal_end) is None):   # 과세기간·사업연도가 2025.1.1. 전에 개시했을 수 있음
        주의.append("결과 문구는 현행 조문 기준 — 제58조제3항~제8항·제59조제1항·제91조제1항·제2항·제4항·제5항 개정규정은 2025.1.1. 시행(법률 제19928호 부칙 제1조)이고 "
                  "해외신탁명세는 부칙 제3조의 적용례가 있음. 2025.1.1. 전에 개시한 과세기간·사업연도에 적용되던 조문은 조문 MCP에서 as_of로 확인")
    if request_date is not None and (not filings or any(f in ("해외직접투자명세등", "해외부동산등명세") for f in filings)):
        주의.append("자료 제출·보완 요구에는 기간 제한이 걸릴 수 있음(해외직접투자명세등·해외부동산등명세) — 2024.1.1. 시행본 제58조제3항 단서: '제1항 각 호 외의 부분 또는 제2항 각 호 외의 부분에 따른 기한의 다음 날부터 "
                  "2년이 지난 경우에는 해외현지법인명세서등의 제출이나 보완을 요구할 수 없다'. 2025.1.1. 시행본 제58조제5항에는 이 단서가 없고(제58조제3항부터 제8항까지의 개정규정은 2025.1.1. 시행 — 법률 제19928호 부칙 제1조 단서), "
                  "부칙 제3조의2는 '제58조제5항의 개정규정은 이 법 시행 전에 … 기한이 도래한 경우로서 이 법 시행 당시 그 기한의 다음 날부터 2년이 지나지 아니한 경우에 대해서도 적용한다'고 정함"
                  "(부칙 제1조 본문의 시행일은 2024.1.1., 단서의 시행일은 2025.1.1. — '이 법 시행 당시'를 어느 날로 볼지는 이 도구가 정하지 않음). "
                  "이 도구는 요구가 그 기간 안인지 가리지 않고 요구받은 날부터 60일만 계산 — 제출기한이 2025.1.1. 전이면 조문 MCP에서 확인")
    옛날 = [d for d in (explanation_notice, request_date) if d is not None] + [date.fromisoformat(r["기한(이월 전)"]) for r in rows]
    if any(d < _PENALTY_ARTICLES_FROM for d in 옛날):
        주의.append("근거의 제90조·제91조는 2023.1.1. 시행본부터의 조 번호 — 2022.1.1. 시행본에서는 같은 과태료가 제62조(해외금융계좌)·제63조(해외현지법인 등)에 있었고 "
                  "이 도구가 쓰는 비율·금액(20%, 5천만원, 10%·1억원 한도)은 같음. 그때 적용되던 조문은 조문 MCP에서 as_of로 확인")
    주의.append("이 도구는 대상 여부를 판정하지 않음 — 대상으로 확인된 신고·제출의 기한과 금액만 계산. 대상·적용 시기는 조문 MCP(korean-tax-mcp)의 offshore_case_guide에서 확인")
    주의.append("외국환거래법상 신고는 foreign_exchange_reporting, 신고하지 않은 해외 소득에 대한 세금의 부과제척기간은 tax_due_date를 넣거나 assessment_limitation(offshore=true)")
    return {"결과": out, "주의": 주의, "근거": "국제조세조정에 관한 법률 제53조·제56조·제58조·제59조·제90조·제91조, 국세기본법 제5조"}
