"""해외 자산 신고·자료 제출 의무 한 장 — 해외금융계좌, 해외직접투자, 해외부동산, 해외신탁의 대상·기한·과태료·출처 소명.

근거: 국제조세조정에 관한 법률 제53조·제54조·제58조·제59조·제90조·제91조, 국세기본법 제5조(기한의 특례).
거주자·내국법인 해당 여부, 실질적 소유자, 면제 사유, 해외신탁의 실질 통제 요건은 조문 MCP(korean-tax-mcp)에서 확인한 값을 받는다.
계좌 과태료의 구간별 금액은 overseas_account_reporting, 현지법인 명세서 종류는 overseas_subsidiary_statement가 계산한다.
"""
from datetime import date, timedelta

from . import calc_deadline as DL
from .inputs import need

_ACCOUNT_LIMIT = 500_000_000        # 시행령으로 정하는 금액 — 2018년 보유분부터 5억원(overseas_account_reporting과 같은 값)
_RE_LIMIT = 200_000_000             # 제58조제2항 — 취득가액·처분가액 2억원
_FIRST, _LAST = date(2022, 1, 1), date(2027, 12, 31)


def _due(raw: date, 이름: str, 주의: list) -> dict:
    day, note, outside = DL.due_with_notes(raw, 이름)
    out = {"기한": day.isoformat(), "기한(이월 전)": raw.isoformat()}
    if note:
        out["기한 이월"] = note
    if outside and outside not in 주의:
        주의.append(outside)
    return out


def overseas_reporting_obligations(fiscal_end: date, account_peak: int = 0, direct_investment: bool = False, ownership: float = 0.0,
                                   real_estate_acquired: int = 0, real_estate_disposed: int = 0,
                                   trust_value: int = 0, trust_controlled: bool = False, explanation_notice: date | None = None,
                                   fiscal_start: date | None = None) -> dict:
    need(_FIRST <= fiscal_end <= _LAST, f"fiscal_end={fiscal_end.isoformat()} — {_FIRST.isoformat()}~{_LAST.isoformat()}에 끝나는 과세기간·사업연도만 지원")
    need(all(type(v) is int and v >= 0 for v in (account_peak, real_estate_acquired, real_estate_disposed, trust_value)),
         "account_peak·real_estate_acquired·real_estate_disposed·trust_value는 0 이상의 정수(원)")
    need(0 <= ownership <= 1, "ownership(해외직접투자를 받은 법인 지분율)은 0~1의 소수")
    need(not ownership or direct_investment, "ownership은 direct_investment=true일 때만")
    need(not trust_controlled or trust_value, "trust_controlled는 trust_value(해외신탁재산 가액)가 있을 때만")
    need(explanation_notice is None or _FIRST <= explanation_notice <= _LAST, "explanation_notice(소명 요구 통지를 받은 날)는 2022-01-01~2027-12-31")
    주의, rows = [], []
    nxt = fiscal_end + timedelta(days=1)   # 기본 개시일 = 종료일 다음 날의 1년 전(2.29.이 없으면 3.1.)
    start = fiscal_start or (date(nxt.year - 1, 3, 1) if (nxt.month, nxt.day) == (2, 29) else date(nxt.year - 1, nxt.month, nxt.day))
    need(start <= fiscal_end and (fiscal_end - start).days < 366, "fiscal_start(과세기간·사업연도 개시일)는 fiscal_end 이전 1년 안")
    신탁_적용 = bool(trust_value) and start >= date(2025, 1, 1)
    계좌_대상 = account_peak > _ACCOUNT_LIMIT
    제58조_대상 = direct_investment or real_estate_acquired >= _RE_LIMIT or real_estate_disposed >= _RE_LIMIT or 신탁_적용
    소명_대상 = (direct_investment and ownership >= 0.1) or real_estate_acquired >= _RE_LIMIT or real_estate_disposed >= _RE_LIMIT or 신탁_적용
    need(explanation_notice is None or 소명_대상 or 계좌_대상, "explanation_notice(소명 요구 통지를 받은 날)는 소명 요구 대상(계좌 5억원 초과, 지분 10% 이상 해외직접투자, 해외부동산 2억원 이상, 해외신탁)이 있을 때만")
    자료기한 = _due(DL.month_end_plus(fiscal_end, 6), "제출기한", 주의) if 제58조_대상 else {}
    자료계산 = "과세기간·사업연도 종료일이 속하는 달의 말일부터 6개월"

    # 1. 해외금융계좌(제53조) — 그 해 매월 말일 중 어느 하루의 잔액 합계가 5억원 초과
    y = fiscal_end.year
    if account_peak > _ACCOUNT_LIMIT:
        계좌기한 = _due(date(y + 1, 6, 30), "신고기한", 주의)
        rows.append({"자료": "해외금융계좌 신고", "의무": "있음", "판단": f"{y}년 매월 말일 잔액 합계의 최고 {account_peak:,}원이 5억원 초과",
                     "기간": f"{y + 1}-06-01~{y + 1}-06-30", **계좌기한,
                     "불이행": "미신고·과소신고 금액의 20% 이하 과태료, 출처를 소명하지 않거나 거짓 소명한 금액의 20% 과태료 — 금액은 overseas_account_reporting",
                     "근거": "국제조세조정에 관한 법률 제53조제1항·제56조·제90조"})
    else:
        rows.append({"자료": "해외금융계좌 신고", "의무": "없음", "판단": (f"{y}년 매월 말일 잔액 합계의 최고 {account_peak:,}원이 5억원 이하" if account_peak else "계좌 잔액을 넣지 않음"),
                     "근거": "국제조세조정에 관한 법률 제53조제1항"})

    # 2. 해외직접투자(제58조①)
    if direct_investment:
        큰 = ownership >= 0.1
        rows.append({"자료": "해외직접투자명세등(해외현지법인 명세서 등)", "의무": "있음", "판단": "해외직접투자를 한 거주자·내국법인" + (f" — 지분 {ownership:.2%}(10% 이상)" if 큰 else (f" — 지분 {ownership:.2%}(10% 미만)" if ownership else "")),
                     **자료기한, "계산": 자료계산,
                     "불이행": ("5천만원 이하 과태료(제91조제1항). 해외직접투자의 명세(제58조제1항제1호 자료)를 내지 않거나 거짓으로 내면 주식·출자지분 취득에 든 금액의 출처 소명 요구 대상(제59조제1항제1호)" if 큰
                             else "제58조제1항제1호~제4호 자료의 과태료는 지분 10% 이상을 직접·간접 소유한 경우만(제91조제1항 괄호), 취득자금 출처 소명(제1호 자료를 내지 않거나 거짓으로 낸 경우)도 지분 10% 이상인 경우만(제59조제1항제1호) — 제5호·제6호 자료는 지분과 관계없이 5천만원 이하 과태료"),
                     "근거": "국제조세조정에 관한 법률 제58조제1항·제91조제1항 — 서식별 제출 대상은 overseas_subsidiary_statement"})

    # 3. 해외부동산등(제58조②)
    if real_estate_acquired or real_estate_disposed:
        if real_estate_acquired >= _RE_LIMIT:
            의무, 내용 = "있음", f"취득가액 {real_estate_acquired:,}원이 2억원 이상 — 취득·투자운용(임대 포함)·처분 명세와 종료일 현재 보유현황"
        elif real_estate_disposed >= _RE_LIMIT:
            의무, 내용 = "있음", f"취득가액 {real_estate_acquired:,}원은 2억원 미만이나 처분가액 {real_estate_disposed:,}원이 2억원 이상 — 처분 명세"
        else:
            의무, 내용 = "없음", f"취득가액 {real_estate_acquired:,}원·처분가액 {real_estate_disposed:,}원 모두 2억원 미만"
        row = {"자료": "해외부동산등명세", "의무": 의무, "판단": 내용, "근거": "국제조세조정에 관한 법률 제58조제2항·제7항"}
        if 의무 == "있음":
            row |= {**자료기한, "계산": 자료계산,
                    "불이행": "대통령령으로 정하는 취득가액·처분가액·투자운용 소득의 10% 이하 과태료(1억원 한도) — 위반 내용별 기준 금액은 시행령을 조문 MCP에서 확인. "
                           "명세를 내지 않거나 거짓으로 내면 취득에 든 금액의 출처 소명 요구 대상(제59조제1항제2호)", "근거": row["근거"] + "·제91조제2항"}
        rows.append(row)

    # 4. 해외신탁(제58조③) — 2025.1.1. 이후 개시하는 과세기간·사업연도부터(법률 제19928호 부칙 제3조)
    if trust_value and not 신탁_적용:
        rows.append({"자료": "해외신탁명세", "의무": "없음",
                     "판단": f"과세기간·사업연도 개시일 {start.isoformat()}이 2025-01-01 전 — 해외신탁명세 제출 규정 적용 전",
                     "근거": "국제조세조정에 관한 법률 제58조제3항, 법률 제19928호(2023.12.31.) 부칙 제3조"})
    elif trust_value:
        rows.append({"자료": "해외신탁명세", "의무": "있음",
                     "판단": ("위탁자가 해외신탁재산을 실질적으로 통제하는 등 요건을 충족하는 해외신탁 — 설정일부터 종료일까지의 기간이 속하는 과세기간·사업연도마다 제출"
                            "(2025.1.1. 전에 설정했어도 이 과세기간·사업연도 개시일 현재 유지하면 대상)" if trust_controlled
                            else "그 밖의 해외신탁 — 설정일이 속하는 과세기간·사업연도분만 제출(2025.1.1. 이후 개시하는 과세기간·사업연도에 설정한 해외신탁부터)"),
                     **자료기한, "계산": 자료계산,
                     "불이행": f"해외신탁재산 가액의 10% 이하 과태료(1억원 한도) — 상한 {min(trust_value // 10, 100_000_000):,}원. 해외신탁재산 취득에 든 금액의 출처 소명 요구 대상(제59조제1항제3호)",
                     "근거": "국제조세조정에 관한 법률 제58조제3항·제8항·제91조제4항, 법률 제19928호 부칙 제3조"})
        주의.append("해외신탁명세를 낼 때 해외금융계좌정보를 함께 내면 계좌 신고의무는 면제(제54조제6호)")

    out = {"신고·제출 의무": rows}
    if explanation_notice is not None:
        소명 = _due(explanation_notice + timedelta(days=90), "소명기한", 주의)
        연장 = "부득이한 사유로 신청하면 60일 범위에서 한 차례 연장"
        if 소명_대상:
            out["취득자금 출처 소명(해외직접투자·해외부동산·해외신탁)"] = {
                **소명, "계산": f"통지를 받은 날부터 90일({연장})",
                "기준": "소명 요구일 전 10년 안에 취득·설정한 것으로 명세를 내지 않거나 거짓으로 낸 경우 — 요구받은 금액의 80% 이상을 소명하면 전액 소명한 것으로 봄",
                "불이행": "소명하지 않거나 거짓으로 소명한 금액의 20% 과태료", "근거": "국제조세조정에 관한 법률 제59조·제91조제3항"}
        if 계좌_대상:
            out["신고의무 위반금액 출처 소명(해외금융계좌)"] = {
                **소명, "계산": f"소명 요구를 받은 날부터 90일({연장})",
                "기준": "신고기한까지 신고하지 않거나 과소 신고한 금액 — 수정신고·기한 후 신고를 했으면 적용하지 않음(과태료 부과를 미리 알고 한 신고는 제외)",
                "불이행": "소명하지 않거나 거짓으로 소명한 금액의 20% 과태료", "근거": "국제조세조정에 관한 법률 제56조·제90조제2항"}
        주의.append("출처 소명 요구의 상대방은 조문상 제56조는 계좌신고의무자, 제59조는 거주자 또는 내국법인 — 실제 요구 대상·소명 방법은 조문 MCP에서 확인")
    주의 += ["자료 제출·보완을 요구받으면 요구받은 날부터 60일 안에 제출(제58조제6항). 기한까지 제출이 불가능하다고 인정되는 등 부득이한 사유가 있으면 과태료를 부과하지 않음",
             "거주자·내국법인 해당 여부(소득세법 제3조제1항 단서에 따른 외국인 거주자만 제외 — 모든 외국인 거주자가 빠지는 것이 아님), 실질적 소유자·공동명의, 계좌 신고 면제(제54조), 해외신탁의 실질 통제 요건은 조문 MCP(korean-tax-mcp)에서 확인",
             "외국환거래법상 신고(해외직접투자·해외부동산 취득 신고와 사후관리)는 foreign_exchange_reporting, 신고하지 않은 해외 소득에 대한 세금의 부과제척기간(역외거래 7년·무신고 10년·부정행위 15년)은 assessment_limitation(offshore=true)"]
    return {"결과": out, "주의": 주의, "근거": "국제조세조정에 관한 법률 제53조·제54조·제56조·제58조·제59조·제90조·제91조, 국세기본법 제5조"}
