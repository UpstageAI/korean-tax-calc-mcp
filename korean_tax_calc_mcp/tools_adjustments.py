"""server.py에서 옮긴 세무조정(사실관계·원장 → 조정) 도구 본문 — 도구 등록(스키마·설명·_guard)은 server.py의 얇은 래퍼가 맡는다."""
import math
from datetime import date, timedelta
from typing import Any, cast

from .engine import errors
from . import vocab
from .engine.rate_table import rate_applies, rate_bounds, rate_rows, select_rate
from .engine import calc_cit as C, calc_deadline as DL, inputs as _chk, verified2027 as _V27
from .engine.date_basis import ymd
from .engine.exact import exact as _exact, floor_won as _floor_won, trunc_won as _trunc_won

_MARKET_RATE_RAISE_YEAR = rate_rows("cit_year.전통시장등_비율")[1].start


def bad_debt_adjustment_impl(year, sme, book, receivables_prev_end_book, receivables_end_book, writeoffs, prior_excess, loss_rate_digits, excluded_receivables_prev_end_book, excluded_receivables_end_book, fy_start, fy_end) -> dict:
    """server.bad_debt_adjustment의 본문(서명·설명은 그쪽 참조)."""
    from .server import (_BD_EXCL_REASON, _BD_GUARANTEE, _BD_GUARANTEE_TEL, _BD_RECIPIENT, _build_tax_adjustment_result, _loss_rate_floor, _ok,
        _specs_from_vocab, _validate_items)   # 순환 import 회피 — 호출 시점에 가져옴

    원래_종류 = [(w or {}).get("kind") if isinstance(w, dict) else None for w in (writeoffs or [])]   # 별칭(파산 등)을 표시용으로 보관
    화해_주의: list[str] = []
    from .engine import date_basis as _DB
    _bd_fs, _bd_fe0, _bd_fy_given = _DB.fiscal_year(year, fy_start, fy_end)
    _bd_fy = (_bd_fs, _bd_fe0)
    _extra = []
    for field in ("opening", "offset", "provision", "closing", "reversal"):
        if isinstance(book, dict) and isinstance(book.get(field), bool):
            _extra.append(f"book.{field} — 원 단위 금액을 넣으세요")
    for i, w in enumerate(writeoffs or []):
        # 0.59.1: 대손 사유일(date)이 사업연도 뒤면 그 사업연도의 대손이 아닐 수 있음 — 계산은 하되 알림
        if isinstance(w, dict) and isinstance(w.get("date"), str) and _chk._ISO_HEAD.fullmatch(w["date"][:10]):
            try:
                event_date = _chk.to_date(f"writeoffs[{i}].date", w["date"])
            except ValueError as exc:
                _extra.append(str(exc))
            else:
                if event_date > _bd_fe0:
                    화해_주의.append(f"항목 {i+1}: date {event_date}이 사업연도({_bd_fs.isoformat()}~{_bd_fe0.isoformat()}) 뒤 — 입력대로 이 사업연도에 넣어 계산했음. "
                                  "이 사업연도의 대손인지, 날짜·year를 잘못 넣지 않았는지 확인")
        if isinstance(w, dict) and isinstance(w.get("amount"), bool):
            _extra.append(f"항목 {i+1}: amount — 대손금은 0 이상의 원 단위 금액")
        if isinstance(w, dict) and _chk.is_number(w.get("amount")) and w["amount"] < 0:
            _extra.append(f"항목 {i+1}: amount {w['amount']:,}원 — 음수는 받지 않음(대손금은 0 이상)")
        if isinstance(w, dict) and w.get("booked") not in (None, "상계", "손비", "전기부인"):
            _extra.append(f"항목 {i+1}: booked='{w.get('booked')}' — '상계'|'손비'|'전기부인' 중 하나")
        if isinstance(w, dict) and w.get("arose_in") not in (None, "전기", "당기"):
            _extra.append(f"항목 {i+1}: arose_in='{w.get('arose_in')}' — '전기'|'당기' 중 하나")
        if isinstance(w, dict) and w.get("excluded_reason") not in (None, *_BD_EXCL_REASON):
            _extra.append(f"항목 {i+1}: excluded_reason='{w.get('excluded_reason')}' — {'|'.join(_BD_EXCL_REASON)} 중 하나(법 제19조의2②)")
        if isinstance(w, dict) and w.get("recipient") not in (None, *_BD_RECIPIENT):
            _extra.append(f"항목 {i+1}: recipient='{w.get('recipient')}' — {'|'.join(_BD_RECIPIENT)} 중 하나(영 제106조①1호 귀속자)")
        if isinstance(w, dict) and w.get("lent_on") is not None and not _chk.is_ymd(w["lent_on"]):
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
            연도행 = select_rate("adj.settlement_year", year)
            시기 = 연도행.value if 연도행 else "시행 전"
            시행일 = cast(date, rate_bounds("adj.settlement")[0])
            if 확정일 is None and 시기 == "시행 연도":
                return errors.input_error("화해·확정판결 대손(영 제19조의2①10호)은 2019.2.12. 이후 확정분부터 — 2019 사업연도는 writeoffs 항목에 date(확정일 YYYY-MM-DD) 필요")
            # 대통령령 제29529호 부칙 제7조는 '확정되는 분'(확정일) 기준 — 사업연도 개시일과 관계없음. 2018 개시 사업연도도 그 사업연도 안에서 2019.2.12. 이후 확정되면 10호.
            #   사업연도는 fy_start·fy_end(없으면 역년). 확정일이 사업연도 밖이면 이 사업연도의 10호 대손이 아님(종전처럼 시행 전으로 처리하고 주의).
            _bd_fe = _bd_fy[1]
            if 확정일 is not None:
                _d = _chk.to_date("writeoffs.date", 확정일)
                if _d > _bd_fe and _d >= 시행일 and 시기 in ("시행 전", "직전 연도"):
                    화해_주의.append(f"화해·확정판결 확정일 {확정일}이 사업연도({_bd_fy[0].isoformat()}~{_bd_fe.isoformat()}) 뒤 — 이 사업연도 10호 대손으로 보지 않았음. "
                                  "사업연도가 역년과 다르면 fy_start·fy_end를 넣는다(대통령령 제29529호 부칙 제7조: 2019.2.12. 이후 확정되는 분부터)")
                    시행전 = True
                else:
                    시행전 = 확정일 < 시행일.isoformat()
            else:
                if 시기 == "직전 연도" and not _bd_fy_given:
                    화해_주의.append("화해·확정판결 대손 — 확정일(date)이 없어 2018 개시 사업연도를 10호 시행(2019.2.12.) 전으로 봤음. 사업연도가 2019년까지 걸쳐 "
                                  "2019.2.12. 이후 확정됐으면 fy_start·fy_end와 date를 넣는다(대통령령 제29529호 부칙 제7조: 확정되는 분부터)")
                elif 시기 == "직전 연도" and _bd_fy[1] >= 시행일:
                    return errors.input_error(f"화해·확정판결 대손 — 사업연도 {_bd_fy[0].isoformat()}~{_bd_fy[1].isoformat()}가 10호 시행일(2019.2.12.)을 걸침. writeoffs 항목에 date(확정일) 필요")
                시행전 = 시기 in ("시행 전", "직전 연도")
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
            if not rate_applies("adj.overdue_receivables", year): 사유.append("9의2호는 2020.1.1. 이후 개시 사업연도분부터(영 2020.2.11. 개정 부칙 제2조)")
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
            if lent and lent >= cast(date, rate_bounds("adj.related_at_loan")[0]).isoformat():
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


def entertainment_adjustment_impl(year, sme, months, include_vat, ledger, revenue, ledger_total, fy_start, fy_end, filing_date) -> dict:
    """server.entertainment_adjustment의 본문(서명·설명은 그쪽 참조)."""
    from .server import _build_tax_adjustment_result, _ent_2027, _ent_dates, _ok, _specs_from_vocab   # 순환 import 회피 — 호출 시점에 가져옴

    한도연도 = select_rate("adj.entertainment_table_year", year)
    _table_year = 한도연도.value if 한도연도 else year   # 2027 사업연도: 제25조·조특법 제136조가 그대로 — 2026 연도표 값(법인세 연도표는 늘리지 않음)
    _용어 = C.ent_term(year)   # 2024.1.1. 이후 개시 사업연도부터 '기업업무추진비'(법률 제19193호), 그 전은 '접대비'

    # ── 빈 원장 거부 ──
    if not ledger:
        return errors.with_kind({"error": "입력 확인 필요 — 원장 항목이 없음",
                "허용값": {"증빙": _specs_from_vocab("entertainment_adjustment", "evidence")}})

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
            return errors.error("입력 확인 필요 — 수입금액이 음수: 매출액·특수관계매출·매출할인등 확인")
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
    elif (시장행 := select_rate("adj.market", year)) is not None:  # 날짜가 없으면 사업연도 표(역년 가정)
        시장비율 = C.YEAR[_table_year].get("전통시장등_비율", 0)
        시장대상 = tuple(시장행.value["대상"])
        시장부칙 = 시장행.value["부칙"]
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
            return errors.with_kind({"error": "입력 확인 필요 — 증빙 허용값 아님",
                    "허용값": {"증빙": 증빙_허용값},
                    "문제": [f"증빙='{증빙}' 은(는) {list(증빙_허용값)} 중 하나여야 함"]})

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
                return errors.error("입력 확인 필요 — 현물 항목인데 금액·시가·장부가액 중 하나 필요")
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
        elif 증빙 == "영수증 등" and 성격 == "지역사랑상품권" and item.get("현금구입증명") and rate_applies("adj.voucher_receipt", year):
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
                시행일 = cast(date, rate_bounds("adj.receipt_change")[0])
                _span = (_fs_fe[0] < 시행일 <= _fs_fe[1]) if _fs_fe else rate_applies("adj.receipt_review_year", year)
                _lo = vocab.rule_on("기업업무추진비_적격증빙미수취", ymd(시행일 - timedelta(days=1))).get("기준", {}).get("일반")
                _hi = vocab.rule_on("기업업무추진비_적격증빙미수취", ymd(시행일)).get("기준", {}).get("일반")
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
    ent = C.entertain(_table_year, sme, revenue_general, revenue_related, si_bu_shin, culture=culture_total,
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
    tiers = C.YEAR[_table_year]["접대비_수입"]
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
        if year == _MARKET_RATE_RAISE_YEAR and dd["regime"] is None:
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
    if year == _V27.YEAR_2027_START.year:
        extra["대조"] = _ent_2027()
    return _ok(unified, 근거_문자열, 세무조정=settlements, 판단=judgments, 계산=calc_dict,
               산식=f"기본한도 = 중소 {기본한도_중소:,}원·일반 {기본한도_일반:,}원 × 월수/12, 수입금액 한도 = 수입금액 구간별 비율을 적용한 금액(+ 특수관계 10%), 문화한도 = min(문화비, 일반한도 × 20%), 전통시장등한도 = min(전통시장등 지출, (기본한도+수입금액한도) × {시장비율}) [신고일 기준 대상·비율], 한도 = 기본 + 수입금액 + 문화 + 전통시장등, 한도초과 = 시부인 대상 − 한도",
               계산식_입력=계산식_입력, 계산식=계산식, **extra,
               **({"신고기한기준_결과": {"전통시장등_비율": dd["regime_due"]["비율"], "전통시장등_대상": list(dd["regime_due"]["대상"]), "부칙": dd["regime_due"]["부칙"],
                                         "안내": "신고기한 기준 금액은 filing_date를 비우고 다시 호출하면 나옴"}} if dd.get("regime_due") else {}))


def deemed_dividend_bonus_shares_impl(year, source, capitalized_amount, par_value, shareholders, self_stock_allotment, shareholder_type, capitalized_on) -> dict:
    """server.deemed_dividend_bonus_shares의 본문(서명·설명은 그쪽 참조)."""
    from .server import _NON_TAXABLE_SOURCES, _TAXABLE_SOURCES, _TAXABLE_SOURCES_GU_FALSE, _income_basis, _neg_err, _ok, _rows   # 순환 import 회피 — 호출 시점에 가져옴
    _e = _neg_err(("par_value", par_value, "1주당 액면가"),
                  *[(f"shareholders[{_i}].shares", _x.get("shares"), "보유 주식 수") for _i, _x in _rows(shareholders)])
    if _e:
        return _e
    source = source.strip()
    if source not in _NON_TAXABLE_SOURCES and source not in _TAXABLE_SOURCES and source not in _TAXABLE_SOURCES_GU_FALSE:
        return errors.with_kind({"error": f"지원하지 않는 재원 '{source}' — facts_vocab.json '의제배당_잉여금자본전입.판단.재원별' 허용값 확인 필요",
                "허용값": {"과세 제외(의제배당 아님, 단 자기주식 미배정 시 지분율 상승분은 과세)": list(_NON_TAXABLE_SOURCES),
                           "과세 대상·Gross-up 대상": list(_TAXABLE_SOURCES),
                           "과세 대상·Gross-up 비대상": list(_TAXABLE_SOURCES_GU_FALSE)}})

    from fractions import Fraction

    if source == "자기주식처분이익" and rate_applies("adj.check_treasury_gain", year):
        return errors.input_error(
            "2027 사업연도의 자기주식처분이익 자본전입은 계산하지 않음 — 2026.12.22. 개정(법률 제22148호)으로 2027.1.1. 이후 처분하는 자기주식등의 처분이익이 "
            "익금불산입 금액(법인세법 제17조제1항제7호, 부칙 제3조)이 됨. 자본전입 때 의제배당에서 빼는 자본준비금은 시행령 제12조제1항이 "
            "'법 제17조제1항 각 호의 금액'으로 정하므로, 2027.1.1. 이후 처분분의 처분이익을 전입하면 의제배당이 아닌 것으로 읽히나 "
            "(2026.12.31. 이전 처분분은 종전대로 과세 대상) 이에 맞춘 시행령 개정은 대조일(2026-12-24) 현재 공포 전",
            "필요한 것: 전입 재원이 된 자기주식의 처분일(2027.1.1. 전·후)과 개정 시행령 제12조제1항(공포 뒤) — korean-tax-mcp law_article(as_of=자본전입일)로 확인",
            kind=errors.OUT_OF_RANGE)
    _chk.need(par_value > 0, f"par_value={par_value} — 신주 1주의 액면금액(원)은 1 이상")
    taxable_source = source in _TAXABLE_SOURCES or source in _TAXABLE_SOURCES_GU_FALSE
    전입시기_주의 = None
    if _chk.is_impossible_ymd(capitalized_on, allow_time=False):
        return errors.with_kind({"error": f"capitalized_on='{capitalized_on}' — YYYY-MM-DD 형식", "허용값": {"capitalized_on": "YYYY-MM-DD"}})
    if source == "상환주식_주식발행초과금":
        # 법인세법 시행령 제12조①5호(2024.2.29. 신설), 부칙 제4조: 시행 이후 자본에 전입하는 경우부터 (Claude 11-11, 연도 점검)
        if capitalized_on is not None:
            try:
                과세시기 = rate_applies("adj.redemption_premium", date.fromisoformat(capitalized_on))
            except ValueError:
                return errors.with_kind({"error": f"capitalized_on='{capitalized_on}' — YYYY-MM-DD 형식", "허용값": {"capitalized_on": "YYYY-MM-DD"}})
        else:
            연도행 = select_rate("adj.redemption_year", year)
            if 연도행 is not None and 연도행.value == "전입일 필요":
                return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": ["상환주식_주식발행초과금은 2024.2.29. 이후 전입분부터 과세 — year=2024이면 capitalized_on(자본전입일)이 필요"],
                        "허용값": {"capitalized_on": "YYYY-MM-DD"}})
            과세시기 = 연도행 is not None and 연도행.value == "과세"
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


def depreciation_adjustment_impl(year, method, acquisition_cost, booked_depreciation, useful_life, rate, asset_class, accumulated_dep_begin, accumulated_dep_end, expensed_capex, repair_total, periodic_repair, prior_book_value, prior_deemed_capex, prior_disallowed, in_service_date, fy_start, fy_end, tax_exempt, observed_disallowed, method_change, useful_life_change, production_units, tax_action_date) -> dict:
    """server.depreciation_adjustment의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok   # 순환 import 회피 — 호출 시점에 가져옴
    if observed_disallowed is not None:
        if (
            method == "생산량비례법"
            or (method == "무신고" and asset_class in C._PRODUCTION_METHODS)
            or any(value is not None for value in (
                method_change, useful_life_change, production_units, tax_action_date,
            ))
        ):
            return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["상각방법·내용연수 변경 및 생산량비례법 입력은 정방향 시부인에서 지원합니다"],
                    "필요 입력": ["observed_disallowed 생략"]})
        if prior_book_value is None or expensed_capex != 0 or repair_total is not None:
            raise ValueError("수선비 역산에는 prior_book_value 필요, expensed_capex·repair_total 생략")
        if asset_class in ("무형자산", "기타무형자산", "광업권"):
            raise errors.OutOfRange("수선비 역산은 유형자산 지원")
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


def deemed_dividend_capital_reduction_impl(shareholder_type, event, resolution_date, acquisitions, cash_received, property_value, cancelled_shares, par_value, on_market) -> dict:
    """server.deemed_dividend_capital_reduction의 본문(서명·설명은 그쪽 참조)."""
    from .server import _capital_reduction_필요입력, _ok, _range_err, _treasury_acquisition_error, _treasury_on_market_result   # 순환 import 회피 — 호출 시점에 가져옴
    _e = _range_err(("resolution_date", resolution_date if isinstance(resolution_date, str) and len(resolution_date) == 10 else None))
    if _e:
        return _e
    # ── dates ──
    try:
        res_dt = date.fromisoformat(resolution_date)
    except (ValueError, TypeError):
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"resolution_date='{resolution_date}' YYYY-MM-DD 형식 아님"],
                "필요 입력": ["resolution_date (YYYY-MM-DD)"]})

    res_yyyymmdd = res_dt.year * 10000 + res_dt.month * 100 + res_dt.day

    # ── vocab 규칙 ──
    rule = vocab.rule_on("의제배당_감자", res_yyyymmdd)

    단기소각_기간_년 = rule.get("단기소각_기간_년", 2)
    단기소각_적용사유 = rule.get("단기소각_적용사유", [])
    단기소각_재원 = rule.get("단기소각_재원", {})
    사유별근거 = rule.get("사유별_근거", {})
    취득가액근거 = rule.get("취득가액_근거", {})

    # ── event·shareholder_type 검증 ──
    if event == "자기주식취득":
        _e = _treasury_acquisition_error(res_dt, on_market)
        if _e:
            return _e
        사유별근거 = {**사유별근거, event: {"법인": "법인세법 제16조제1항제1호의2(법률 제22148호 부칙 제2조: 2027.1.1. 이후 취득분).",
                                    "개인": "소득세법 제17조제2항제1호의2(법률 제22151호: 2027.1.1. 이후 취득분)."}}
    if event not in 사유별근거:
        허용 = list(사유별근거.keys())
        return errors.with_kind({"error": f"지원하지 않는 사유 '{event}' — 계산 안 함",
                "허용값": {"event": 허용}})
    if shareholder_type not in ("법인", "개인"):
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"shareholder_type='{shareholder_type}' 은(는) 지원하지 않음"],
                "허용값": {"shareholder_type": ["법인", "개인"]}})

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
            problems.append(f"항목 {i+1}: kind='{k}' 지원하지 않음 — 다음 중 하나: 유상취득, 무상주_과세, 무상주_비과세, 처분")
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
    treasury_on_market = event == "자기주식취득" and on_market is True
    if event == "자기주식취득" and not (treasury_on_market and cancelled_shares is None) and (type(cancelled_shares) is not int or cancelled_shares <= 0):
        problems.append("자기주식취득은 cancelled_shares(발행법인에 넘긴 주식 수, 양수 정수) 필수")
    if event == "자기주식취득":
        problems += [f"{name}={v!r} — 0 이상의 정수(원)" for name, v in (("cash_received", cash_received), ("property_value", property_value)) if type(v) is not int or v < 0]
    if short_term_event and (cancelled_shares is None or not isinstance(cancelled_shares, int) or cancelled_shares <= 0):
        problems.append(f"{event}은(는) cancelled_shares(소멸 주식 수, 양수 정수) 필수")

    has_missing_unit_cost = any(a.get("kind") == "유상취득" and a.get("unit_cost") is None for a in (acquisitions or []))

    if problems:
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                "문제": problems,
                "필요 입력": _capital_reduction_필요입력(has_taxable_bonus, short_term_event, problems, event, has_missing_unit_cost),
                "허용값": {"kind": {"유상취득": "주식 유상 매입", "무상주_과세": "과세 무상주(액면가)", "무상주_비과세": "비과세 무상주(취득가액 0)", "처분": "보유 주식 처분"},
                           "단기소각_재원": {"주식발행초과금": "주식발행초과금 전입", "자본준비금": "자본준비금 전입", "재평가적립금": "재평가적립금 전입"}}})

    if treasury_on_market:
        return _treasury_on_market_result(shareholder_type)

    # ── cutoff 계산 + short_term_event 판정 ──
    cutoff = DL.add_months(res_dt, -12 * 단기소각_기간_년)      # 그 달에 해당일이 없으면(2월 29일) 말일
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
                    return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"항목 ({a['date']}, 무상주_비과세): 개인 주주의 단기소각기간 내 비과세 무상주는 source(재원) 필요"],
                            "필요 입력": ["acquisitions[i].source — 무상주 재원(주식발행초과금·자본준비금·재평가적립금)"],
                            "허용값": {"kind": {"유상취득": "주식 유상 매입", "무상주_과세": "과세 무상주(액면가)", "무상주_비과세": "비과세 무상주(취득가액 0)", "처분": "보유 주식 처분"},
                                       "단기소각_재원": {"주식발행초과금": "주식발행초과금 전입", "자본준비금": "자본준비금 전입", "재평가적립금": "재평가적립금 전입"}}})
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
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"취득이력상 보유 주식 음수({held}) — 처분의 합계 > 취득 합계"],
                "필요 입력": ["취득·처분 이력 합계 확인"]})

    # 처분 후 단기소각 대상 프로필 재구성
    단기소각_대상_프로필 = [(dp_key, dp_val["shares"], dp_val["source"]) for dp_key, dp_val in 단기_프로필_상태.items() if dp_val["shares"] > 0]
    단기소각_대상_주식수 = sum(dp[1] for dp in 단기소각_대상_프로필)

    # ── 소멸 주식 수 결정 ──
    if event in ("퇴사·탈퇴", "해산"):
        cs = held if cancelled_shares is None else int(cancelled_shares)
    else:
        cs = int(cancelled_shares)

    if cs > held:
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"cancelled_shares({cs}) > 결의일 보유 주식({held})"],
                "필요 입력": [f"cancelled_shares ≤ 결의일 보유 주식({held})"]})

    if cs == 0:
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["소멸 주식 수 0 — 계산할 대상 없음"],
                "필요 입력": ["cancelled_shares ≥ 1"]})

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
    if event == "자기주식취득":
        주의.append("결의일 전 2년 이내 비과세 무상주를 먼저 소각한 것으로 보는 규정(법인세법 시행령 제14조제3항·소득세법 시행령 제27조제3항)은 주식소각·자본감소에만 있어 적용하지 않고 총평균 단가로 계산 — "
                  "제1호의2에 맞춘 시행령 개정은 대조일(2026-12-24) 현재 공포 전")
        if shareholder_type == "개인":
            주의.append("배당가산(Gross-up): 소각을 위해 이익잉여금으로 취득한 것이 아니고 법인세가 과세되지 않은 소득에서 나온 배당이면 대상에서 뺌(소득세법 제17조제3항제1호의2)")
    elif event == "주식소각" and res_dt >= _V27.YEAR_2027_START:
        주의.append("발행법인이 먼저 취득해 둔 자기주식을 소각하는 것은 2027.1.1. 이후 의제배당에서 빠짐(법인세법 제16조제1항제1호 단서, 소득세법 제17조제2항제1호 단서) — "
                  "주주에게서 사들이는 단계는 event='자기주식취득'으로 계산")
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


def income_adjustment_total_impl(net_income, items, donation_excess, donation_carryover_deduction) -> dict:
    """server.income_adjustment_total의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok, _세무조정_종류_별칭, _소득처분_가산만, _소득처분_별칭, _소득처분_허용, _조정_근거, _조정_방향   # 순환 import 회피 — 호출 시점에 가져옴
    kinds = vocab.INCOME_ADJUSTMENT_KINDS
    문제, _모름 = [], []
    정리: list[dict[str, Any]] = []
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
        kd: Any = kinds.get(종류)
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
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제, "허용 종류": list(kinds), "허용 소득처분": list(_소득처분_허용)})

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
