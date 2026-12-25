"""해외직접투자 외국환 신고·사후관리·세무 연결 판정 (외국환거래법 제18조, 시행령 제8조, 외국환거래규정 제9-5조·제9-6조·제9-9조, 국조법 제58조).

0.29.0 신규 도구. 해외법인 설립·대여·증자·청산 시나리오에서 외국환 신고 의무와 세무(국조법 해외직접투자명세, 법인세 손금) 연결을 함께 본다.
"""
from datetime import date

from .calc_deadline import after_months, due_with_notes, month_end_plus
from . import verified2027 as V27

_EVENT_TYPES = frozenset({
    "신설출자", "증액출자", "지분양수", "유보금증자", "금전대여", "임원파견",
    "지점설치", "지분매각", "청산", "내용변경",
})


def _fmt(d: date) -> str:
    return d.isoformat()


def _is_fdi(event: str, ownership_ratio_after: float | None,
            loan_term_months: int | None, financial_business: bool) -> tuple[bool, str]:
    """해외직접투자 해당 여부(시행령 제8조)."""
    if financial_business:
        return False, "금융·보험업은 제9-10조에 따라 별도(한국은행 등) — 이 도구 범위 밖"
    if event == "임원파견":
        return True, "임원파견을 수반하므로 시행령 제8조 해외직접투자 해당"
    if event == "지점설치":
        return True, "지점 설치비·영업기금 송금 — 시행령 제8조②1호 해당"
    if event == "금전대여":
        if loan_term_months is None:
            return False, "금전대여 이벤트인데 loan_term_months 없음"
        if loan_term_months >= 12:
            return True, "기투자 법인에 1년 이상 대여 — 시행령 제8조 해외직접투자 해당"
        return False, "1년 미만 대여는 해외직접투자 아님 — 다른 자본거래 신고 검토"
    if event == "청산":
        # 청산은 이미 신고한 해외직접투자를 끝내는 절차 — 청산 뒤 지분율(0)로 해당 여부를 다시 가리지 않는다
        return True, "이미 신고한 해외직접투자의 청산 — 제9-6조 청산보고·잔여재산 회수 대상"
    if ownership_ratio_after is not None and ownership_ratio_after >= 0.10:
        return True, f"출자 지분 {ownership_ratio_after:.0%}(10% 이상) — 시행령 제8조 해외직접투자 해당"
    if ownership_ratio_after is not None and ownership_ratio_after < 0.10:
        return False, f"지분 {ownership_ratio_after:.0%} — 10% 미만으로 해외직접투자 요건 미충족(임원파견·기술제공·매매계약 등 관계 수립 없으면 해당 아님)"
    if event in {"신설출자", "증액출자"}:
        return False, "출자 이벤트인데 ownership_ratio_after 없이 지분 요건 판정 불가"
    return False, "해외직접투자 요건 미충족"


def fx_rule(d: date) -> dict:
    """외국환거래규정 제9-5조·제9-9조의 날짜별 규정(기획재정부 고시, 법제처 등록 연혁 2015~2026 전 판을 대조 — 2026-11-11).
    - 유보금(자체이익유보금·자본잉여금) 증액투자: 2019.5.2.까지 '거주자가 최대주주가 아닌 경우'만 사후보고(기한 규정 없음),
      2019.5.3.(제2019-12호)부터 조건 없이 사후보고(기한 규정 없음), 2023.7.4.(제2023-26호)부터 거래일부터 3개월 이내.
    - 거주자로부터 지분 양수: 2023.7.3.까지 신고(사전), 2023.7.4.부터 3개월 이내 사후보고.
    - 누적 투자금액 미화 50만불 이내: 2023.7.3.까지 지급일부터 1개월 이내 사후보고, 2023.7.4.~2025.2.9. 3개월 이내, 2025.2.10.(제2025-4호) 삭제.
    - 신고 내용 변경: 2017.12.31.까지 변경신고(사전, 일부 사유만 3개월 사후보고), 2018.1.1.(제2017-40호)부터 변경사유 발생 후 3개월 이내 보고(제9-5조②),
      2023.7.4.부터 변경사유가 발생한 회계기간 종료 후 5월 이내(제9-9조①8호).
    - 다른 거주자에게 지분 매각: 2018.1.1.부터 즉시 보고, 2021.6.18.(제2021-11호)부터 7영업일 이내, 2022.1.3.(제2021-37호)부터 3개월 이내
      (2023.7.4.부터 제9-9조①9호). 2017.12.31.까지는 따로 정한 문구 없음(변경신고 대상).
    - 연간사업실적보고서(제9-9조①5호, 부동산관련업 외): 면제 가능·현지법인 투자현황표 갈음 기준이
      2018.12.31.까지 50만·100만불, 2019.1.1.(제2018-28호)부터 100만·200만불, 2022.1.3.부터 200만·300만불, 2025.2.10.부터 '300만불 초과만 대상'."""
    return {
        "retained": "최대주주 아닌 경우만" if d < date(2019, 5, 3) else "사후보고" if d < date(2023, 7, 4) else "3개월",
        "transfer_post": d >= date(2023, 7, 4),
        "small": "1개월" if d < date(2023, 7, 4) else "3개월" if d < date(2025, 2, 10) else None,
        "change": "변경신고" if d < date(2018, 1, 1) else "3개월" if d < date(2023, 7, 4) else "회계기간 후 5월",
        "sale": None if d < date(2018, 1, 1) else "즉시" if d < date(2021, 6, 18) else "7영업일" if d < date(2022, 1, 3) else "3개월",
        "sale_basis": "제9-5조②" if d < date(2023, 7, 4) else "제9-9조① 제9호",
        "annual": ((500_000, 1_000_000) if d < date(2019, 1, 1) else (1_000_000, 2_000_000) if d < date(2022, 1, 3)
                   else (2_000_000, 3_000_000) if d < date(2025, 2, 10) else (3_000_000, None)),
    }


_DOCS = ["사업계획서(자금조달·운용계획)", "신용정보 채무불이행 미등록 증빙", "조세체납 없음 증빙", "기타 필요 서류"]
_SMALL_EVENTS = {"신설출자", "증액출자", "지분양수", "금전대여", "지점설치"}


def _reporting_deadline(event: str, event_date: date,
                        ownership_ratio_after: float, loan_term_months: int | None,
                        counterparty_resident: bool, cumulative_usd: float,
                        main_bank_type: str, largest_shareholder: bool | None = None) -> dict:
    """신고 구분·기한·서류(규정 제9-5조·제9-6조·제9-9조) — 이벤트 날짜의 규정(fx_rule)으로."""
    fdi, _ = _is_fdi(event, ownership_ratio_after, loan_term_months, False)
    if not fdi:
        return {"구분": "해당없음", "기관": "", "기한": "", "서류": []}
    R = fx_rule(event_date)

    def post(due, 비고):
        return {"구분": "사후보고", "기관": main_bank_type, "기한": due, "서류": list(_DOCS), "비고": 비고}

    if event == "유보금증자":
        if R["retained"] == "3개월":
            return post(_fmt(after_months(event_date, 3)), "거래가 있은 날부터 3개월 이내(제9-5조② 제2호)")
        if R["retained"] == "사후보고":
            return post("사후(기한 규정 없음)", "유보금·자본잉여금 증액투자는 사후에 보고할 수 있음 — 2023.7.3.까지는 기한을 정한 문구 없음(제9-5조① 단서)")
        if largest_shareholder is False:
            return post("사후(기한 규정 없음)", "2019.5.2.까지는 거주자가 최대주주가 아닌 경우에만 사후보고(제9-5조① 단서)")
        return {"구분": "사전신고", "기관": main_bank_type, "기한": "거래 전(사전)", "서류": list(_DOCS),
                "비고": ("2019.5.2.까지 유보금 증액투자의 사후보고는 거주자가 최대주주가 아닌 경우만(제9-5조① 단서)"
                        + (" — largest_shareholder 미입력이라 사전신고로 봄" if largest_shareholder is None else " — 최대주주라 사전신고"))}
    if event == "지분양수" and counterparty_resident and R["transfer_post"]:
        return post(_fmt(after_months(event_date, 3)), "거주자로부터 지분 양수 — 거래가 있은 날부터 3개월 이내(제9-5조② 제1호, 2023.7.4. 이후)")
    # 금융·보험업은 사전신고라도 별도 안내
    out = {"구분": "사전신고", "기관": main_bank_type, "기한": "거래 전(사전)", "서류": list(_DOCS)}
    # 누적 투자금액 미화 50만불 이내: 사후보고를 '할 수 있다'(선택) — 기본 답은 사전신고로 두고 선택지를 따로 표시
    if event in _SMALL_EVENTS and cumulative_usd <= 500_000 and R["small"]:
        n = 1 if R["small"] == "1개월" else 3
        out["사후보고_가능"] = {"기한": _fmt(after_months(event_date, n)),
                           "기준": f"{'투자금 지급일' if n == 1 else '거래가 있은 날'}부터 {n}개월 이내",
                           "근거": f"누적 투자금액 미화 50만불 이내 — {'제9-5조① 단서(2023.7.3.까지 1개월)' if n == 1 else '제9-5조② 제3호(2023.7.4.~2025.2.9. 3개월)'}"}
    if event == "지분양수" and counterparty_resident:
        out["비고"] = "거주자로부터 지분 양수의 3개월 사후보고는 2023.7.4. 이후 — 그 전은 신고(사전) 대상(제9-5조①)"
    return out


def _aftercare_schedule(event: str, event_date: date, paid_in: bool,
                        cumulative_usd: float, ownership_ratio_after: float,
                        loan_term_months: int | None,
                        counterparty_resident: bool,
                        fiscal_year_end: date) -> list[dict]:
    """사후관리 보고서 일정(규정 제9-9조①)."""
    sched = []
    fdi, _ = _is_fdi(event, ownership_ratio_after, loan_term_months, False)

    # 1호 외화증권취득보고서: 납입·대여 후 6월 이내 (paid_in 일 때)
    if paid_in and fdi and event in {"신설출자", "증액출자", "지분양수", "유보금증자", "금전대여"}:
        sched.append({
            "보고서": "외화증권취득보고서",
            "기한": _fmt(after_months(event_date, 6)),
            "근거": "제9-9조① 제1호",
        })

    # 4호 송금(투자)보고서: 즉시
    if fdi and event in {"신설출자", "증액출자", "지분양수", "유보금증자", "지점설치"}:
        sched.append({
            "보고서": "송금보고서",
            "기한": "즉시",
            "근거": "제9-9조① 제4호",
        })

    # 5호 연간사업실적보고서: 회계기간 종료 후 5월 이내. 면제 가능·투자현황표 갈음 기준은 제출기한 당시 규정(fx_rule)
    if fdi:
        due = month_end_plus(fiscal_year_end, 5)
        exempt_cap, table_cap = fx_rule(due)["annual"]
        row = {"보고서": "연간사업실적보고서", "근거": "제9-9조① 제5호"}
        if table_cap is None:                                   # 2025.2.10. 이후: 투자금액 합계 300만불 초과만 대상
            row["기한"] = _fmt(due) if cumulative_usd > exempt_cap else "대상 아님"
        elif cumulative_usd > table_cap:
            row["기한"] = _fmt(due)
        elif cumulative_usd > exempt_cap:
            row["기한"] = _fmt(due)
            row["비고"] = f"투자금액 합계 미화 {table_cap // 10_000:,}만불 이하 — 현지법인 투자현황표로 갈음할 수 있음(부동산관련업 제외)"
        else:
            row["기한"] = "면제 가능"
            row["비고"] = (f"투자금액 합계 미화 {exempt_cap // 10_000:,}만불 이하 — 신고기관의 장이 제출을 면제할 수 있음(부동산관련업 제외). "
                         f"면제받지 못하면 {_fmt(due)}까지")
        if fx_rule(fiscal_year_end)["annual"] != (exempt_cap, table_cap):
            row["주의"] = "회계기간 종료일과 제출기한 사이에 기준 금액이 개정됨 — 제출기한 당시 규정으로 판단(부칙에 적용례 없음, 신고기관 확인)"
        sched.append(row)

    # 6호 청산보고서: 청산 이벤트 → 회수 즉시
    if event == "청산":
        sched.append({
            "보고서": "청산보고서",
            "기한": "즉시",
            "근거": "제9-9조① 제6호, 제9-6조",
        })

    R = fx_rule(event_date)
    # 신고 내용 변경: 2023.7.4.부터 회계기간 종료 후 5월(제9-9조①8호) / 2018.1.1.~2023.7.3. 변경사유 발생 후 3개월(제9-5조②) / 그 전 변경신고(사전)
    if event == "내용변경" and fdi:
        if R["change"] == "회계기간 후 5월":
            sched.append({"보고서": "신고 내용 변경 보고서", "기한": _fmt(month_end_plus(fiscal_year_end, 5)), "근거": "제9-9조① 제8호"})
        elif R["change"] == "3개월":
            sched.append({"보고서": "신고 내용 변경 보고", "기한": _fmt(after_months(event_date, 3)), "근거": "제9-5조②(2018.1.1.~2023.7.3.)"})
        else:
            sched.append({"보고서": "변경신고", "기한": "변경 전(사전)", "근거": "제9-5조②(2017.12.31.까지)",
                          "비고": "상호·대표자·소재지 변경, 자회사·손자회사 지분율 변경 등 일부 사유는 변경사유 발생 후 3개월 이내 사후보고"})

    # 다른 거주자에게 지분 매각: 2018.1.1. 즉시 → 2021.6.18. 7영업일 → 2022.1.3. 3개월(2023.7.4.부터 제9-9조①9호)
    if event == "지분매각" and counterparty_resident:
        if R["sale"] == "3개월":
            sched.append({"보고서": "지분매각보고", "기한": _fmt(after_months(event_date, 3)), "근거": R["sale_basis"]})
        elif R["sale"] in ("즉시", "7영업일"):
            sched.append({"보고서": "지분매각보고", "기한": "즉시" if R["sale"] == "즉시" else "7영업일 이내", "근거": "제9-5조② 단서"})
        else:
            sched.append({"보고서": "변경신고", "기한": "변경 전(사전)", "근거": "제9-5조②(2017.12.31.까지)",
                          "비고": "지분 매각 보고를 따로 정한 문구 없음 — 신고 내용 변경으로 변경신고 대상"})

    return sched


def _tax_connection(event: str, fdi: bool, fiscal_year_end: date,
                    loan_term_months: int | None) -> dict:
    """세무 연결(국조법 제58조, 법인46012-3838, 법인46012-1986)."""
    안내 = []
    기한 = None
    if fdi:
        # 국조법 제58조①: 사업연도 종료일이 속하는 달의 말일부터 6개월(2021.1.1. 시행).
        # 종전 기한(법인세 신고기한 — 구 법인세법 제121조의2①)이 2021.1.1. 전에 지난 사업연도분은 종전 기한(법률 제17651호 부칙 제17조·제28조)
        종전 = month_end_plus(fiscal_year_end, 3)
        신법 = 종전 >= date(2021, 1, 1)
        기한, 알림, 표밖 = due_with_notes(month_end_plus(fiscal_year_end, 6) if 신법 else 종전)
        안내.append((f"국조법 제58조 해외직접투자명세등 — 기한: {기한.isoformat()}(사업연도 종료일 속하는 달 말일 + 6개월)" if 신법 else
                   f"해외현지법인 명세서등 — 기한: {기한.isoformat()}(법인세 신고기한 — 구 법인세법 제121조의2①, 2021.1.1. 전에 종전 기한이 지난 사업연도분: 법률 제17651호 부칙 제28조)")
                  + (f". {알림}" if 알림 else "") + (f". {표밖}" if 표밖 else ""))
    if event == "청산":
        안내.append("회수 잔여재산 없음이 확인되면 주식가액 청산일 사업연도 손금(법인46012-3838) — 회수 가능 재산을 남기고 청산 보고하면 손금 부인·가지급금 위험")
    if event == "금전대여" and loan_term_months is not None and loan_term_months >= 12:
        안내.append("신고수리된 대여는 업무무관가지급금 아님(법인46012-1986), 인정이자는 별도(deemed_interest)")
    return {"해외직접투자명세_기한": _fmt(기한) if fdi else "",
            "안내": 안내}


def foreign_exchange_reporting(
    event: str,
    ownership_ratio_after: float | None = None,
    loan_term_months: int | None = None,
    amount_usd: float = 0,
    cumulative_usd: float | None = None,
    main_bank_type: str = "지정은행",
    financial_business: bool = False,
    event_date: str = "",
    fiscal_year_end: str = "",
    counterparty_resident: bool = False,
    paid_in: bool = True,
    recovered_usd: float | None = None,
    largest_shareholder: bool | None = None,
) -> dict:
    """해외직접투자 외국환 신고·사후보고·청산 판정. 외국환거래법 제18조·시행령 제8조·외국환거래규정 제9-5조·제9-6조·제9-9조, 국조법 제58조.
    규정은 이벤트 날짜의 판으로(fx_rule) — 2016.1.1.~2027.12.31.만 지원(2027년은 대조일 현재 시행 판 기준, 주의에 표시).

    이벤트 종류(event)가 허용값 밖이면 ValueError(호출부에서 {"error":"입력 확인 필요 — 계산하지 않음","문제":[…],"허용값":…}로 변환).
    """
    # 입력 검증
    if event not in _EVENT_TYPES:
        raise ValueError(f"허용되지 않은 event: {event!r}. 허용값: {sorted(_EVENT_TYPES)}")
    if amount_usd < 0:
        raise ValueError("amount_usd는 0 이상")
    if cumulative_usd is not None and cumulative_usd < 0:
        raise ValueError("cumulative_usd는 0 이상")
    if recovered_usd is not None and recovered_usd < 0:
        raise ValueError("recovered_usd는 0 이상")
    if event == "금전대여" and loan_term_months is None:
        raise ValueError("금전대여 이벤트에는 loan_term_months 필요")
    try:
        ed = date.fromisoformat(event_date)
    except (ValueError, TypeError):
        raise ValueError(f"event_date 날짜 형식 오류: {event_date!r} (YYYY-MM-DD)")
    if not (date(2016, 1, 1) <= ed <= V27.YEAR_2027_END):
        raise ValueError(f"event_date={event_date} — 2016.1.1.~2027.12.31.만 지원(외국환거래규정 연혁을 그 범위만 대조, 대조일 {V27.VERIFIED_ON_TEXT})")
    if not fiscal_year_end:
        fy = date(ed.year, 12, 31)
    else:
        try:
            fy = date.fromisoformat(fiscal_year_end)
        except (ValueError, TypeError):
            raise ValueError(f"fiscal_year_end 날짜 형식 오류: {fiscal_year_end!r} (YYYY-MM-DD)")

    cumulative_usd = cumulative_usd if cumulative_usd is not None else amount_usd
    ownership_ratio_after = ownership_ratio_after if ownership_ratio_after is not None else 0.0

    fdi, 사유 = _is_fdi(event, ownership_ratio_after, loan_term_months, financial_business)

    # 신고
    신고 = _reporting_deadline(event, ed, ownership_ratio_after,
                                loan_term_months, counterparty_resident, cumulative_usd,
                                main_bank_type, largest_shareholder)

    # 사후관리 일정
    사후관리 = _aftercare_schedule(event, ed, paid_in, cumulative_usd,
                                    ownership_ratio_after, loan_term_months,
                                    counterparty_resident, fy)

    # 세무 연결
    세무 = _tax_connection(event, fdi and event != "청산", fy, loan_term_months)
    if event == "청산":
        # 청산은 새 신고가 아니라 사후관리(청산보고서) — 지분·금액으로 만든 신고 안내를 붙이지 않는다
        신고 = {"구분": "해당없음", "기관": "", "기한": "", "서류": [], "비고": "청산은 새 신고가 아니라 사후관리(청산보고서, 제9-6조) 대상"}
        세무["안내"].insert(0, "청산한 사업연도분 해외현지법인 명세서등(국조법 제58조) 제출 여부는 따로 확인 — 이 도구는 기한을 정하지 않음")

    # 판단
    판단 = [사유] if 사유 else []
    if financial_business:
        판단.append("금융·보험업 해외직접투자는 제9-10조에 따라 별도(한국은행 등) — 이 도구 범위 밖")
    if event == "청산" and recovered_usd == 0:
        판단.append("청산 시 분배 잔여재산은 즉시 국내로 회수함이 원칙(제9-6조) — 불가능 시 분할 회수, 청산 후 인정된 자본거래면 미회수 가능")

    주의 = [
        "금융·보험업·해외부동산·개인 투자자는 범위 밖",
        f"외국환거래규정은 이벤트 날짜({ed.isoformat()}) 당시 판 기준 — 2015~2026.12.3. 시행본(재정경제부고시 제2026-117호)을 판별로 대조"
        "(2026.12.3. 판은 제9-5조·제9-6조·제9-9조가 2026.11.2. 판과 같음. 개정 잦음, 이후 개정은 korean-tax-mcp law_article로 확인)",
    ]
    if V27.in_2027(ed):
        # 고시는 연도별 값이 아니라 개정될 때까지 그대로 적용된다 — 대조일 현재 시행 판으로 판정하고 한계를 알린다.
        주의.append("2027년 이벤트: " + "; ".join([
            V27.no_pending("외국환거래규정", "제9-5조·제9-6조·제9-9조"),
            V27.no_pending("외국환거래법", "제18조"), V27.no_pending("외국환거래법 시행령", "제8조"),
            V27.same("국제조세조정에 관한 법률", "제58조"),
        ]) + ". " + V27.LIMIT)
    if financial_business:
        주의.append("금융·보험업은 제9-10조 별도(한국은행 등) — 범위 밖")

    return {
        "결과": {
            "해외직접투자_해당": fdi,
            "사유": 사유,
            "신고": 신고,
            "사후관리": 사후관리,
            "세무": 세무,
        },
        "근거": "외국환거래법 제18조(자본거래 신고), 시행령 제8조(해외직접투자 정의), "
                "외국환거래규정 제9-5조(신고기관·사후보고·첨부서류), 제9-6조(청산), "
                "제9-9조(사후관리), 국조법 제58조(해외직접투자명세등)",
        "판단": 판단,
        "주의": 주의,
    }


# ── 특수관계인 거래: 법인세법 제52조(부당행위계산 부인) vs 국조법 정상가격 조정 — 공용 분기 ──────────────
# 국제거래에는 법인세법 제52조를 적용하지 않는다(국조법 제4조②, 2020년까지 제3조②). 다만 시행령이 정한 "자산의 증여 등" 네 가지는
# 국제거래라도 법인세법 제52조(국조령 제4조, 2019년까지 개시분 제3조의2·2020년 개시분 제3조의3 — 2016~2021·2023·2026 시행본 대조, 네 호 내용 동일).
INTL_EXCEPTION_TYPES = {
    "무상이전·채무면제": "자산을 무상으로 이전(현저히 저렴한 대가를 받고 이전하는 경우는 제외)하거나 채무를 면제하는 경우(1호)",
    "무수익자산": "수익이 없는 자산을 매입하거나 현물출자를 받는 경우 또는 그 자산에 대한 비용을 부담하는 경우(2호)",
    "출연금대납": "출연금을 대신 부담하는 경우(3호)",
    "자본거래": "법인세법 시행령 제88조①8호 각 목 또는 제8호의2의 자본거래(증자·감자·합병·분할 등)(4호)",
}
INTL_TRANSACTION_TYPES = ("일반",) + tuple(INTL_EXCEPTION_TYPES)


def related_party_law(foreign_related: bool, transaction_type: str = "일반", year: int | None = None) -> dict:
    """특수관계인 거래에 적용할 규정 판정. → {"적용": "법인세법"|"국조법", "결론", "근거", "주의"?}.
    foreign_related: 거래 상대가 국외특수관계인(국조법 제2조①3호 — 지분 50% 이상 소유·공통 지배 등, 법인세법 특수관계와 범위 다름)인지.
    year: 거래가 속한 사업연도(조문 번호 표기용, 생략하면 현행)."""
    if transaction_type not in INTL_TRANSACTION_TYPES:
        raise ValueError(f"transaction_type={transaction_type!r} — 허용값: {list(INTL_TRANSACTION_TYPES)}")
    if not foreign_related:
        return {"적용": "법인세법", "결론": "국내 특수관계인 거래 — 법인세법 제52조 부당행위계산 부인(시가와 차액 3억원 이상 또는 시가의 5% 이상)",
                "근거": "법인세법 제52조, 시행령 제88조"}
    old = year is not None and year <= 2020
    법 = "구 국제조세조정에 관한 법률 제3조②" if old else "국제조세조정에 관한 법률 제4조②"
    정상 = "구 국제조세조정에 관한 법률 제4조" if old else "국제조세조정에 관한 법률 제7조"
    # 구 시행령: 2020.2.10.까지 제3조의2, 대통령령 제30405호(2020.2.11.)로 제3조의3으로 이동 — 부칙 제2조: 2020.1.1. 이후 개시 과세연도분부터(2026-11-15 2016~2020 시행본 대조)
    영 = (("구 시행령 제3조의3" if year == 2020 else "구 시행령 제3조의2") if old else "시행령 제4조")
    out = {}
    if transaction_type in INTL_EXCEPTION_TYPES:
        out = {"적용": "법인세법",
               "결론": f"국제거래지만 {INTL_EXCEPTION_TYPES[transaction_type]} — 법인세법 제52조 부당행위계산 부인 적용({법} 단서)",
               "근거": f"{법} 단서, {영}, 법인세법 제52조"}
    else:
        out = {"적용": "국조법",
               "결론": ("국외특수관계인과의 국제거래 — 법인세법 제52조를 적용하지 않고 정상가격으로 조정. "
                        "3억원·5% 기준 없이 정상가격과의 차액이 조정 대상(거주자 소득이 줄어드는 방향)"),
               "근거": f"{법}, {정상}"}
    return out
