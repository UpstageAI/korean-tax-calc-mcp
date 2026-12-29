"""server.py에서 옮긴 가산세·제척기간·경정청구 도구 본문 — 도구 등록(스키마·설명·_guard)은 server.py의 얇은 래퍼가 맡는다."""
import re
from datetime import date, timedelta
from typing import Any, cast

from .engine import errors
from .engine import calc as K, calc_cit as C, calc_deadline as DL, calc_income as I, calc_vat as V, inputs as _chk
from .engine import offshore_scope as _OS
from .engine import tax_accrual as _ACC
from .engine import verified2027 as _V27
from .engine.rate_table import rate_applies, rate_rows, select_rate
from .engine.exact import floor_won as _floor_won


def underreporting_penalty_impl(additional_tax, fraud, reduction, due, amended_on, foreknown, prior_amended_on, fraud_tax, offshore, fraud_revenue, zero_rated_base,
                                traded_on=None, offshore_kind=None) -> dict:
    """server.underreporting_penalty의 본문(서명·설명은 그쪽 참조). 역외거래 부정행위는 거래일·거래 종류로 60%인지 먼저 가른다(engine.offshore_scope)."""
    문제 = _OS.check_kind(offshore, offshore_kind)
    if traded_on is not None and not offshore:
        문제.append("traded_on(거래일)은 역외거래 부정행위(offshore=true)일 때만")
    try:
        거래일 = _chk.to_date("traded_on", traded_on) if traded_on else None
        기한 = _chk.to_date("due", due) if due else None
    except ValueError as e:
        문제.append(errors.problem_text(e))
    if 문제:
        return errors.input_error(*문제)
    if not (offshore and fraud):
        return _underreporting_core(additional_tax, fraud, reduction, due, amended_on, foreknown, prior_amended_on, fraud_tax, offshore, fraud_revenue, zero_rated_base)
    율, 판단 = _OS.penalty_offshore(offshore_kind, 거래일, 기한)
    args = (additional_tax, fraud, reduction, due, amended_on, foreknown, prior_amended_on, fraud_tax)
    if 율 is None:
        a = _underreporting_core(*args, True, fraud_revenue, zero_rated_base)
        b = _underreporting_core(*args, False, fraud_revenue, zero_rated_base, split=True)
        if "error" in a or "error" in b:
            return a if "error" in a else b
        return _OS.both(_OS.CASE60, a, _OS.CASE40, b, 판단)
    out = _underreporting_core(*args, 율 == 60, fraud_revenue, zero_rated_base, split=True)
    if "error" not in out:
        out["판단"] = [판단] + (out.get("판단") or [])
        if "확인할 것" in 판단:
            out["확인할 것"] = 판단["확인할 것"]
    return out


def _underreporting_core(additional_tax, fraud, reduction, due, amended_on, foreknown, prior_amended_on, fraud_tax, offshore, fraud_revenue, zero_rated_base, split=False) -> dict:
    from .server import _ok   # 순환 import 회피 — 호출 시점에 가져옴
    나눔 = split or fraud_tax is not None or offshore or fraud_revenue is not None or zero_rated_base is not None
    계산줄 = []
    if 나눔:
        감면전, 계산줄 = K.underreport_parts(additional_tax, fraud, fraud_tax, offshore, fraud_revenue, zero_rated_base)
    else:
        감면전 = K.penalty_underreport(additional_tax, fraud)
    가산세 = 감면전
    감면율 = 0.0
    감면액 = 0
    기한_넘김 = 표_밖 = None

    if reduction and not (due and amended_on):
        return errors.input_error("reduction을 주면 due(법정신고기한)와 amended_on(수정신고일)이 둘 다 필요")
    종전_재수정 = False
    if prior_amended_on:
        try:
            _pa = date.fromisoformat(prior_amended_on)
            _am = date.fromisoformat(amended_on) if amended_on else None
        except ValueError as e:
            return errors.input_error(str(e), kind=errors.exception_kind(e))
        if not reduction or _am is None:
            return errors.input_error("prior_amended_on은 수정신고 감면(reduction·due·amended_on)과 함께")
        if _pa >= _am:
            return errors.input_error(f"prior_amended_on={prior_amended_on} — 이번 수정신고일 amended_on={amended_on}보다 앞이어야 함")
        old_prior = not rate_applies("proc_filing.prior_amend", _pa)
        종전_재수정 = old_prior and _am >= cast(date, rate_rows("proc_filing.amend_relief")[1].start)
    # 감면 적용
    if reduction and due and amended_on:
        from .engine.calc_deadline import after_months, due_with_notes, span_end, span_outside_note

        due_d, 기한_넘김, 표_밖 = due_with_notes(date.fromisoformat(due), "법정신고기한")
        amended_d = date.fromisoformat(amended_on)
        if amended_d <= due_d:
            return errors.input_error(f"amended_on={amended_on} — 법정신고기한({due_d.isoformat()})까지 고친 신고라 수정신고 감면을 계산할 일이 아님. "
                                                             "법정신고기한 다음 날 이후 날짜를 입력하세요" + (f". {기한_넘김}" if 기한_넘김 else "") + (f". {표_밖}" if 표_밖 else ""))

        # 감면 구간의 마지막 날 — 말일이 토요일·공휴일이면 그 다음 날(국세기본법 제4조·민법 제161조)
        _말일_주의: list[str] = []

        def _upto(months):
            raw = after_months(due_d, months)
            end, msg = span_end(raw)
            if msg and raw < amended_d <= end and not _말일_주의:
                _말일_주의.append(f"감면 구간({months}개월)의 마지막 날 {msg}")
            return end

        # foreknown=True면 감면 없음
        if not foreknown:
            # 시행 전에 신고한 분을 다시 수정하면 그때의 감면 구간을 쓴다(부칙 제22조).
            rule = select_rate("proc_filing.amend_relief", _pa if 종전_재수정 else amended_d)
            bands = rule.value if rule else rate_rows("proc_filing.amend_relief")[0].value
            for months, rate in bands:
                if amended_d <= _upto(months):
                    감면율 = rate
                    break

            _밖 = span_outside_note([after_months(due_d, m) for m in (1, 3, 6, 12, 18, 24)], amended_d)
            if _밖:
                _말일_주의.append(_밖)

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

    결과 = {"가산세": 가산세, "세율": (0.6 if offshore else 0.4) if fraud else 0.1}
    if reduction and due and amended_on:
        결과["감면전_가산세"] = 감면전
        결과["감면율"] = 감면율
        결과["감면액"] = 감면액

    if 나눔:
        근거[0] = "국세기본법 제47조의3제1항·제2항"
    out = _ok(결과, ", ".join(근거))
    if 나눔:
        out["계산"] = {"감면_전": 계산줄 + [f"합계 {감면전:,}원"]}
        if fraud_revenue is not None:
            out["주의"] = ["수입금액 기준은 소득세법 제70조·제124조 또는 법인세법 제60조·제76조의17·제97조의 신고를 한 복식부기의무자·법인만(제47조의3제2항제1호)"]
    if 기한_넘김:
        out["주의"] = out.get("주의", []) + [기한_넘김]
    if 표_밖:
        out["주의"] = out.get("주의", []) + [표_밖]
    if reduction and due and amended_on and _말일_주의:
        out["주의"] = out.get("주의", []) + _말일_주의
    if 종전_재수정 and not foreknown:
        out["판단"] = [{"항목": "감면율", "결론": f"{prior_amended_on}(2020.1.1. 전)에 수정신고한 분을 {amended_on}에 다시 수정신고 — 종전 제48조제2항제1호 비율(6개월 50%·1년 20%·2년 10%)",
                       "근거": "법률 제16841호 부칙 제22조 후단, 구 국세기본법 제48조제2항제1호"}]
    return out


def _rolled_due(d0, d1, 이름):
    """기한이 토·일·공휴일·대체공휴일·노동절이면 그 다음 날(국세기본법 제5조제1항). 원래 기한과 넘긴 기한 사이에 낸 것은 기한 안의 납부.
    (적용 기한, 그 ISO 문자열, until 날짜, 그 ISO 문자열, 알림 문장 또는 None)"""
    r = DL.roll(d0)
    eff = r["날짜"]
    note = None
    if eff != d0:
        note = (f"{이름} {DL.fmt(d0)}은 " + DL.skip_reasons(r["건너뜀"]) + f" — 그 다음 날인 {DL.fmt(eff)}을 기한으로 보고 계산(국세기본법 제5조제1항)")
        if d0 <= d1 < eff:
            note += f". 납부일·고지일 {d1.isoformat()}은 넘긴 기한 안이라 기한 당일로 봄"
            d1 = eff
    if r["표_밖_연도"]:
        note = (note + ". " if note else "") + DL.outside_note(r["표_밖_연도"])
    return eff, eff.isoformat(), d1, d1.isoformat(), note


_LPP_EXCLUSIONS = {
    "1호": "「부가가치세법」에 따른 사업자가 납부기한까지 어느 사업장에 대한 부가가치세를 다른 사업장에 대한 부가가치세에 더하여 신고납부한 경우",
    "2호": "「부가가치세법」 제45조제3항 단서에 따른 대손세액에 상당하는 부분",
    "4호": "법인세 과세표준·세액의 결정·경정으로 「상속세 및 증여세법」 제45조의3부터 제45조의5까지의 증여의제이익이 변경되는 경우(부정행위로 법인세를 결정·경정하는 경우는 제외)",
    "5호": "제4호에 해당하는 사유로 「소득세법」 제88조제2호에 따른 주식등의 취득가액이 감소된 경우",
    "6호": "상속세·증여세를 신고한 자가 법정신고기한까지 납부한 경우로서 그 뒤 대통령령으로 정하는 방법으로 재산을 평가하여 결정·경정한 경우",
    "7호": "부담부증여의 양도로 보는 부분에 양도소득세를 신고한 자가 법정신고기한까지 납부한 경우로서 그 뒤 대통령령으로 정하는 방법으로 재산을 평가하여 결정·경정한 경우",
}
_LPP_OVERLAPS = {
    "원천징수 등 납부지연가산세": ("제47조의5에 따른 가산세가 부과되는 부분에는 국세의 납부와 관련하여 제1항의 가산세를 부과하지 않음", "국세기본법 제47조의4제4항"),
    "중간예납·예정신고납부": ("중간예납·예정신고납부·중간신고납부와 관련하여 제1항의 가산세가 부과되는 부분에는 확정신고납부와 관련하여 다시 부과하지 않음", "국세기본법 제47조의4제5항"),
}
_LPP_CLOSED = "이 도구가 다루지 않는 경우 — 계산하지 않음"
_LPP_STRADDLE = ("법정납부기한이 2026.6.30. 이전이고 고지 없이 2026.7.1. 이후에 납부한 경우 — 개정규정(법률 제21212호, 2026.7.1. 시행: 납부일의 전날까지)으로 계산. 종전 규정은 '법"
                 "정납부기한의 다음 날부터 납부일까지'(납부일 포함)이고, 법률 제21212호 부칙은 이 경우 어느 규정으로 세는지 따로 정하지 않음(제3조·제4조는 2026.6.30. 이전에 지정납부기한이 지난 경우만 종전 규정) "
                 '— 적용례 원문 미확인. ')


def late_payment_penalty_impl(unpaid_tax, due, until, notice, accrued_on, tax_item="일반", exclusion="", overlap="") -> dict:
    """server.late_payment_penalty의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok   # 순환 import 회피 — 호출 시점에 가져옴
    if tax_item not in ("일반", "인지세") or exclusion not in ("", *_LPP_EXCLUSIONS) or overlap not in ("", *_LPP_OVERLAPS):
        return errors.input_error(f"tax_item은 일반·인지세, exclusion은 {'·'.join(_LPP_EXCLUSIONS)}(없으면 비움), overlap은 {' | '.join(_LPP_OVERLAPS)}(없으면 비움)")
    if tax_item == "인지세":
        # 제47조의4제1항 괄호: 「인지세법」 제8조제1항에 따른 인지세는 제외 — 일수분을 내지 않는다
        if str(due)[:4] < str(rate_rows("proc_payment.stamp")[0].start):     # 제9항은 2018.12.31. 신설 — 그 전 기한에는 현행 문언을 단정해 알리지 않는다
            return errors.with_kind({"error": _LPP_CLOSED,
                    "문제": [f"due={due} — 인지세의 납부지연가산세를 따로 정한 국세기본법 제47조의4제9항과 제1항의 인지세 제외 괄호는 2018.12.31. 개정으로 생김. "
                           "그 전 법정납부기한의 인지세에 적용되는 규정은 이 도구가 대조하지 않음 — 조문 MCP law_article(as_of=그 기한)로 확인. 일수분을 계산하지 않음"]}, errors.OUT_OF_RANGE)
        return errors.with_kind({"error": _LPP_CLOSED,
                "문제": ["「인지세법」 제8조제1항에 따른 인지세는 일수분 납부지연가산세(국세기본법 제47조의4제1항) 대상이 아님(같은 항 괄호). 제9항: 납부하지 않거나 과소납부한 세액의 100분의 300 — "
                       "법정납부기한이 지난 후 3개월 이내 납부 100분의 100, 3개월 초과 6개월 이내 납부 100분의 200(과세표준과 세액을 경정할 것을 미리 알고 납부하는 경우는 제외). "
                       "부동산의 소유권 이전에 관한 증서에 대한 인지세는 제9항에서 빠져 있으니 적용 규정을 조문 MCP에서 확인. 이 도구는 제9항 금액을 계산하지 않음. "
                       "제9항은 2018.12.31. 신설 뒤 2020.12.22.·2022.12.31. 개정 — 기한 무렵 문언과 적용례는 조문 MCP law_article(as_of)로 확인"]}, errors.OUT_OF_RANGE)
    try:
        _d0 = _chk.to_date("due", due)
        _d1 = _chk.to_date("until", until)
        _da = _chk.to_date("accrued_on", accrued_on) if accrued_on else None
    except ValueError as e:
        return errors.input_error(str(e), kind=errors.exception_kind(e))
    if not rate_applies("proc_payment.due", _d0):
        return errors.input_error(f"due={due} — 2016.1.1. 이후 법정납부기한만 지원(그 전 이율·규정은 대조하지 않음)", kind=errors.OUT_OF_RANGE)
    if _da is not None and _da > _d0:
        return errors.input_error(f"accrued_on={accrued_on} — 납세의무 성립일이 법정납부기한 due={due}보다 뒤일 수 없음")
    _d0, due, _d1, until, 주의 = _rolled_due(_d0, _d1, "법정납부기한")      # 기한이 토·일·공휴일·노동절이면 그 다음 날이 기한(국세기본법 제5조①)
    성립일_추정 = False
    if _da is None:
        assumed = select_rate("proc_payment.assumed", _d0)
        pre2020 = assumed is None
        성립일_추정 = assumed is not None and assumed.value == "개정 추정"
    else:
        pre2020 = not rate_applies("proc_payment.accrued", _da)
    revised_end = rate_applies("proc_payment.payment_end", _d1)
    out = _ok(C.late_payment_penalty(unpaid_tax, due, until, notice=bool(notice), pre2020=pre2020), "국세기본법 제47조의4, 시행령 제27조의4")
    주의목록 = []
    if pre2020:
        판단 = {"항목": "일수", "결론": "2020.1.1. 전 성립분 — 법정납부기한 다음 날부터 " + ("납세고지일" if notice else "납부일(납세고지일)") + "까지(끝날 포함)",
              "근거": "구 국세기본법 제47조의4제1항제1호(법률 제16097호 개정 전), 같은 법률 부칙 제11조"}
        if notice:
            주의목록.append("2020.1.1. 전 성립분의 납세고지 후 체납은 구 국세징수법 가산금(3%)·중가산금 대상 — 이 도구는 계산하지 않음")
        if revised_end:
            _alt = C.late_payment_penalty(unpaid_tax, due, until, notice=bool(notice), pre2020=False)
            out["결과"]["달리_볼_때"] = {"가정": "법률 제21212호 개정규정(납부고지일 또는 납부일의 전날까지)을 적용", "일수": _alt["일수"], "가산세": _alt["가산세"]}
            주의목록.append("2020.1.1. 전 성립분을 2026.7.1. 이후 납부·고지한 경우 — 법률 제16097호 부칙 제11조(종전 규정)로 끝날을 포함해 계산. "
                        "법률 제21212호 부칙(제1조 단서·제3조)은 2026.6.30. 이전에 지정납부기한이 지난 경우만 종전 규정으로 두고 2020.1.1. 전 성립분은 따로 정하지 않음 — "
                        "근거 없음(국세법령정보시스템 검색 '납부지연가산세 2020년 1월 1일 전 납세의무 성립 종전 규정 납부일' 2026-11-15, 해당 문서 없음), 서면질의 필요. "
                        f"개정규정으로 보면 {_alt['일수']}일·{_alt['가산세']:,}원(결과의 '달리_볼_때')")
    elif rate_applies("proc_payment.include_payment", _d0):
        판단 = {"항목": "일수", "결론": "법정납부기한이 2027.1.1. 이후 — 법정납부기한 다음 날부터 " + ("납부고지일의 전날까지" if notice else "납부일까지(납부일 포함)"),
              "근거": "국세기본법 제47조의4①1호(법률 제22143호, 2027.1.1. 시행), 부칙 제5조①"}
    elif revised_end:
        판단 = {"항목": "일수", "결론": "법정납부기한 다음 날부터 납부고지일(고지 전 납부는 납부일)의 전날까지 — 2026.7.1. 시행 개정. 제1호에는 따로 적용례가 없어 "
                                    "납부일·고지일이 시행일 이후인지로 가름", "근거": "국세기본법 제47조의4①1호(법률 제21212호), 같은 법률 부칙 제1조 단서"}
        if not rate_applies("proc_payment.payment_due_revised", _d0) and not notice:
            # 걸친 경우(기한은 시행 전, 고지 없는 납부는 시행 후): 종전 문언은 납부일 포함 — 적용례가 없어 두 금액을 함께 보인다. 고지분은 두 규정 모두 고지일 전날까지라 같다.
            _alt = C.late_payment_penalty(unpaid_tax, due, until, notice=False, pre2020=True)
            out["결과"]["달리_볼_때"] = {"가정": "종전 규정(법률 제21212호 개정 전 제47조의4①1호 — 법정납부기한의 다음 날부터 납부일까지)을 적용", "일수": _alt["일수"], "가산세": _alt["가산세"]}
            주의목록.append(_LPP_STRADDLE + f"종전 규정으로 보면 {_alt['일수']}일·{_alt['가산세']:,}원(결과의 '달리_볼_때')")
    elif notice:
        판단 = {"항목": "일수", "결론": "2020.1.1. 이후 성립분 — 법정납부기한 다음 날부터 납세고지일 전날까지(납세고지일부터 고지서 납부기한까지 제외)",
              "근거": "국세기본법 제47조의4제1항제1호(법률 제16097호, 2020.1.1. 시행)"}
    else:
        판단 = {"항목": "일수", "결론": "2020.1.1. 이후 성립분 — 법정납부기한 다음 날부터 납부일까지"
                                    + ("" if notice is False else "(notice 미입력 — 자진납부로 봄. until이 납부고지일이면 notice=true: 납세고지일부터 고지서 납부기한까지를 빼므로 고지일이 빠져 하루 적어짐)"),
              "근거": "국세기본법 제47조의4제1항제1호(법률 제16097호, 2020.1.1. 시행)"}
    out["판단"] = [판단]
    if 성립일_추정 and (notice or revised_end):
        주의목록.append("법정납부기한이 2020년이라 2020.1.1. 이후 성립분으로 보고 계산 — 2019년에 성립한 세금(예: 2019 과세기간 소득세·법인세)이면 accrued_on에 성립일을 넣는다(종전 규정은 끝날 포함)")
    if 주의:
        주의목록.insert(0, 주의)
        out["결과"]["법정납부기한(적용)"] = due
    if 주의목록:
        out["주의"] = 주의목록 if len(주의목록) > 1 else 주의목록[0]
    가정 = []
    if exclusion:
        _전 = out["결과"]["가산세"]
        out["결과"]["적용 제외 전 금액"] = _전
        out["결과"]["가산세"] = 0
        out["판단"].append({"항목": "적용 제외", "결론": f"제3항 {exclusion}에 해당한다고 입력 — 제1항제1호·제2호의 가산세를 적용하지 않음(0원, 제외 전 {_전:,}원). {exclusion}: {_LPP_EXCLUSIONS[exclusion]}. "
                          "해당 여부는 입력을 그대로 따름 — 요건과 그 호가 기한 당시에 있었는지는 조문 MCP에서 확인. "
                          "넣은 미납 세액 전부가 그 호에 해당한다고 보고 0원 — 일부만 해당하면(예: 제2호는 대손세액에 상당하는 부분만) 해당하지 않는 세액만 unpaid_tax로 넣어 다시 계산",
                          "근거": f"국세기본법 제47조의4제3항제{exclusion}"})
    else:
        가정.append("제47조의4제3항 각 호(가산세를 적용하지 않는 경우)에 해당하지 않는다고 보고 계산 — 해당하면 exclusion에 그 호를 넣음")
    if overlap:
        _전 = out["결과"].get("적용 제외 전 금액", out["결과"]["가산세"])
        out["결과"]["적용 제외 전 금액"] = _전
        out["결과"]["가산세"] = 0
        out["판단"].append({"항목": "중복 배제", "결론": f"{_LPP_OVERLAPS[overlap][0]} — 넣은 미납 세액 전부가 그 부분이라고 보고 0원(제외 전 {_전:,}원). 일부만 겹치면 겹치지 않는 세액만 unpaid_tax로 넣어 다시 계산",
                          "근거": _LPP_OVERLAPS[overlap][1]})
    else:
        가정.append("원천징수 등 납부지연가산세(제47조의5)나 중간예납·예정신고납부분 가산세가 이미 부과되는 부분이 아니라고 보고 계산(제4항·제5항) — 겹치면 overlap에 넣음")
    if (exclusion or overlap) and "달리_볼_때" in out["결과"]:
        # 적용 제외·중복 배제는 일수를 어떻게 세든 가산세가 없다 — 다른 해석의 금액도 0으로 두고 원래 값은 제외 전 금액으로 남긴다
        _alt = out["결과"]["달리_볼_때"]
        _alt["적용 제외 전 금액"], _alt["가산세"] = _alt["가산세"], 0
        _고침 = lambda m: (m.replace("개정규정으로 보면", "적용 제외·중복 배제 전 금액으로는 개정규정으로 보면")
                         .replace("종전 규정으로 보면", "적용 제외·중복 배제 전 금액으로는 종전 규정으로 보면"))
        if "주의" in out:
            out["주의"] = _고침(out["주의"]) if isinstance(out["주의"], str) else [_고침(m) for m in out["주의"]]
    가정.append("소득세·법인세·부가가치세를 과세기간을 잘못 적용해 신고납부한 경우(제6항, 부정행위로 무신고하거나 과소신고·초과신고한 경우 제외)는 실제 신고납부한 날에 그 금액 범위에서 자진납부한 것으로 봄 — "
              "그 경우 until에 실제 신고납부일을 넣고 notice=false")
    가정.append("「인지세법」 제8조제1항에 따른 인지세가 아니라고 보고 계산 — 인지세면 tax_item='인지세'(제9항으로 따로 정함)")
    out["가정"] = 가정
    return out


def withholding_late_payment_penalty_impl(unpaid_tax, due, until, notice_due, paid_on, dunning_fee, notice_amount, accrued_on, tax) -> dict:
    """server.withholding_late_payment_penalty의 본문(서명·설명은 그쪽 참조). 휴일로 넘긴 기한이 있으면 결과에 적용한 날짜를 함께 적는다."""
    applied: dict = {}
    out = _withholding_late_payment_penalty(unpaid_tax, due, until, notice_due, paid_on, dunning_fee, notice_amount, accrued_on, tax, applied)
    if applied and isinstance(out, dict) and isinstance(out.get("결과"), dict):
        out["결과"].update(applied)
    return out


def _withholding_late_payment_penalty(unpaid_tax, due, until, notice_due, paid_on, dunning_fee, notice_amount, accrued_on, tax, applied) -> dict:
    from .server import _local_withholding_penalty, _ok   # 순환 import 회피 — 호출 시점에 가져옴
    if tax == "local":
        return _local_withholding_penalty(unpaid_tax, due, until, notice_due, paid_on, dunning_fee, notice_amount, accrued_on)
    if tax != "national":
        return errors.input_error(f"tax={tax!r} — 'national'(국세) 또는 'local'(지방소득세 특별징수분)만")
    try:
        d0, d1 = _chk.to_date("due", due), _chk.to_date("until", until)
        nd = _chk.to_date("notice_due", notice_due) if notice_due else None
        pd = _chk.to_date("paid_on", paid_on) if paid_on else None
    except ValueError as e:
        return errors.input_error(str(e), kind=errors.exception_kind(e))
    문제 = []
    주의 = None
    if d1 >= d0 and rate_applies("proc_payment.withholding_due", d0):
        _raw0, _raw1 = d0, d1
        d0, due, d1, until, 주의 = _rolled_due(d0, d1, "법정납부기한")      # 국세기본법 제5조① — 기한이 휴일이면 그 다음 날
        if d0 != _raw0:
            applied["법정납부기한(적용)"] = due
        if d1 != _raw1:
            applied["납부일·고지일(적용)"] = until
    if nd is not None:
        _rn = DL.roll(nd)                                                   # 지정납부기한도 납부 기한 — 같은 특례
        if _rn["날짜"] != nd or _rn["표_밖_연도"]:
            _m = (f"지정납부기한 {DL.fmt(nd)}은 " + DL.skip_reasons(_rn["건너뜀"]) + f" — 그 다음 날인 {DL.fmt(_rn['날짜'])}을 기한으로 보고 계산(국세기본법 제5조제1항)"
                  if _rn["날짜"] != nd else "")
            if _rn["표_밖_연도"]:
                _m = (_m + ". " if _m else "") + DL.outside_note(_rn["표_밖_연도"])
            주의 = (주의 + " / " + _m) if 주의 else _m
            if _rn["날짜"] != nd:
                applied["지정납부기한(적용)"] = _rn["날짜"].isoformat()
            nd, notice_due = _rn["날짜"], _rn["날짜"].isoformat()
    if d1 < d0:
        문제.append(f"until={until} — 법정납부기한 due={due}보다 앞 날짜(기한 안 납부면 가산세 없음 — 기한 당일 납부는 until=due로 넣으면 가산세 0)")
    if not rate_applies("proc_payment.withholding_due", d0):
        문제.append(errors.RangeProblem(f"due={due} — 2016.1.1. 이후 법정납부기한만 지원"))
    assumed = select_rate("proc_payment.withholding_assumed", d0)
    pre2020 = assumed is None or assumed.value == "종전 추정"
    성립일_추정 = accrued_on is None and assumed is not None and pre2020
    if accrued_on is not None:
        try:
            ad = _chk.to_date("accrued_on", accrued_on)
            pre2020 = not rate_applies("proc_payment.withholding_accrued", ad)
            if ad > d0:
                문제.append(f"accrued_on={accrued_on} — 납세의무 성립일(지급일)이 법정납부기한 due={due}보다 뒤일 수 없음")
        except ValueError as e:
            문제.append(errors.problem_text(e))
    if (nd is None) != (pd is None):
        문제.append("notice_due(지정납부기한)와 paid_on(고지 후 납부일)은 함께 — 고지 없이 납부했으면 둘 다 비우고 until=납부일")
    if nd is not None and nd < d1:
        문제.append(f"notice_due={notice_due} — 납부고지일 until={until}보다 앞일 수 없음")
    if nd is not None and pd is not None and pd < d1:
        문제.append(f"paid_on={paid_on} — 납부고지일 until={until}보다 앞(고지 전 납부면 until=납부일, notice_due·paid_on 비움)")
    if dunning_fee and not (nd is not None and pd is not None and pd > nd and rate_applies("proc_payment.notice_revised", nd)):
        문제.append("dunning_fee — 독촉비용(제47조의5①4호)은 개정 규정(지정납부기한이 2026.7.1. 이후)의 지정납부기한 후 납부분에만")
    if notice_amount is not None and nd is None:
        문제.append("notice_amount — 납부고지가 있을 때만(notice_due와 함께)")
    if 문제:
        return errors.input_error(*문제)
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
    if r["고지전_규정"] == "2027 개정":
        판단.append({"항목": "고지 전 일수", "결론": f"{r['일수']}일 — 법정납부기한이 2027.1.1. 이후: 법정납부기한 다음 날부터 {'납부고지일의 전날까지' if nd else '납부일까지(납부일 포함)'}",
                   "근거": "국세기본법 제47조의5①2호(법률 제22143호, 2027.1.1. 시행), 부칙 제5조①"})
    elif r["고지전_규정"] == "개정":
        판단.append({"항목": "고지 전 일수", "결론": f"{r['일수']}일 — 법정납부기한 다음 날부터 {'납부고지일' if nd else '납부일'}의 전날까지",
                   "근거": "국세기본법 제47조의5①2호(법률 제21212호, 2026.7.1. 시행)"})
    else:
        판단.append({"항목": "고지 전 일수", "결론": f"{r['일수']}일 — " + ("법정납부기한 다음 날부터 납부고지일 전날까지(납부고지일부터 납부고지서에 따른 납부기한까지 제외)" if nd else "법정납부기한 다음 날부터 납부일까지"),
                   "근거": "국세기본법 제47조의5①2호(2026.7.1. 개정 전)"})
    if r["고지후_규정"] == "종전":
        revised_payment = rate_applies("proc_payment.paid_after_notice", cast(date, pd))
        근거.append("법률 제21212호 부칙 제4조(2026.6.30. 이전 지정납부기한 경과분 종전 규정)" if revised_payment else "국세기본법 제47조의5①2호·④·⑤(2026.7.1. 개정 전)")
        판단.append({"항목": "고지 후", "결론": (f"{r['소액기준'] // 10_000}만원 미만 — 고지 후 일수분 없음" if r["150만원미만_제외"] else
                                             f"종전 2호 일수분 {r['고지후분']:,}원 — 지정납부기한 다음 날부터 납부일까지 {r['고지후_일수']}일(5년 한도)"),
                   "근거": "국세기본법 제47조의5①2호·④·⑤(종전)" + (", 법률 제21212호 부칙 제4조" if revised_payment else "")})
        if r.get("소액기준_분할"):
            근거.append("법률 제18586호 부칙 제7조(시행 전 100만원 이상 150만원 미만 체납분의 미납기간 성립 가산세는 종전)")
            판단.append({"항목": "제5항 소액 기준 경과조치", "결론": f"납부고지서별·세목별 세액 {r['납부고지서_세액']:,}원(100만원 이상 150만원 미만) — "
                         "가산세는 1일마다 성립하므로 2021.12.31.까지의 날은 종전 100만원 기준으로 부과, 2022.1.1.부터의 날은 150만원 미만이라 없음",
                         "근거": "법률 제18586호 부칙 제7조, 국세기본법 제21조제2항제11호나목·제47조의5제5항"})
    elif r["고지후_규정"] == "개정":
        근거.append("국세기본법 제47조의5①3호·4호·④·⑤(법률 제21212호, 2026.7.1. 시행), 시행령 제27조의4②③")
        if r.get("고지후_끝날") == "납부일":
            근거.append("제47조의5①3호(법률 제22143호 — 지정납부기한이 2027.1.1. 이후면 납부일까지 경과한 개월 수, 부칙 제5조②)")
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
    if (nd is None and not pre2020 and not rate_applies("proc_payment.payment_due_revised", d0)
            and rate_applies("proc_payment.payment_end", d1)):
        # 걸친 경우: 고지 전 일수분을 종전 규정(납부일 포함)으로 센 금액을 함께 보인다
        _alt = I.withholding_late_penalty_full(unpaid_tax, d0, d1, nd, pd, dunning_fee, notice_amount, pre2020=pre2020, old_pre_rule=True)
        out["결과"]["달리_볼_때"] = {"가정": "종전 규정(법률 제21212호 개정 전 제47조의5①2호 — 법정납부기한의 다음 날부터 납부일까지)을 적용",
                                "일수": _alt["일수"], "일수분": _alt["일수분"], "가산세": _alt["가산세"]}
        _걸침 = _LPP_STRADDLE + f"종전 규정으로 보면 {_alt['일수']}일·{_alt['가산세']:,}원(결과의 '달리_볼_때')"
        주의 = ([주의] if isinstance(주의, str) else list(주의 or [])) + [_걸침]
        주의 = 주의[0] if len(주의) == 1 else 주의
    if nd is not None and pd is not None and pd > nd and rate_applies("proc_payment.notice_boundary", nd):
        경계 = ("지정납부기한이 2026.6.30.인 경우 — 법률 제21212호 부칙 제4조 '2026년 6월 30일 이전에 지정납부기한이 경과한 경우'로 보아 종전 규정(일수분)으로 계산. "
              "기한 당일이 지나는 때를 2026.7.1.로 보아 개정규정(경과 개월 수 × 이자율·독촉비용)을 적용하는지는 근거 없음"
              "(국세법령정보시스템 검색 2026-11-15, 해당 문서 없음), 서면질의 필요 — 개정규정 쪽 금액은 notice_due를 2026-07-01로 넣어 비교")
        주의 = [주의, 경계] if 주의 else 경계
    if 주의:
        out["주의"] = 주의
    return out


def invoice_penalty_impl(supply_amount, kind, supplied_on, e_invoice_transmitted, issued_on) -> dict:
    """server.invoice_penalty의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok, _range_err   # 순환 import 회피 — 호출 시점에 가져옴
    _e = _range_err(("supplied_on", supplied_on), ("issued_on", issued_on))
    if _e:
        return _e
    if kind == "가공":
        발급일 = issued_on or supplied_on
        if not 발급일:
            return errors.input_error("kind='가공' — 세율이 세금계산서등 발급·수취일로 갈림(2017.12.31. 이전 2%, 2018.1.1. 이후 3%, 2026.1.1. 이후 4% — 부가가치세법 제60조제3항제1호·제2호, "
                            "법률 제15223호 부칙 제6조·제21218호 부칙 제3조). issued_on(발급·수취일 YYYY-MM-DD)을 넣는다")
        return _ok({"가산세": K.penalty_fake_invoice(supply_amount, 발급일), "세율": K.fake_invoice_rate(발급일), "기준일": 발급일},
                   "부가가치세법 제60조③1호·2호" + (", 법률 제21218호 부칙 제3조(2026.1.1. 전 발급·수취분은 종전 3%)" if 발급일 < cast(date, rate_rows("proc_filing.fake_invoice")[0].start).isoformat() else ""))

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


def invoice_penalty_bundle_impl(items) -> dict:
    """server.invoice_penalty_bundle의 본문(서명·설명은 그쪽 참조)."""
    from .server import _BUNDLE_KINDS, _nonneg_int, _ok, _range_err   # 순환 import 회피 — 호출 시점에 가져옴
    _e = _range_err(*[(f"items[{_i}].{_k}", (_it or {}).get(_k)) for _i, _it in enumerate(items or []) if isinstance(_it, dict)
                      for _k in ("supplied_on", "issued_on")])
    if _e:
        return _e
    _no_date = [f"items[{_i}] kind='가공' — 세율이 세금계산서등 발급·수취일로 갈림(2017.12.31. 이전 2%, 2018.1.1. 이후 3%, 2026.1.1. 이후 4%). issued_on(발급·수취일)을 넣는다"
                for _i, _it in enumerate(items or []) if isinstance(_it, dict) and _it.get("kind") == "가공"
                and not (_it.get("issued_on") or _it.get("supplied_on"))]
    if _no_date:
        return errors.input_error(*_no_date)
    # 공급가액은 음수일 수 없음(단건 invoice_penalty의 supply_amount도 0 이상) — 음수 항목이 다른 거래 가산세를 깎지 않게 막는다
    _neg = [f"items[{_i}].supply_amount={_it.get('supply_amount')!r} — 공급가액은 음수일 수 없음. 0원 이상의 정수(원)로 넣으세요"
            for _i, _it in enumerate(items or []) if isinstance(_it, dict) and not _nonneg_int(_it.get("supply_amount", 0))]
    if _neg:
        return errors.input_error(*_neg)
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
                return errors.input_error(f"kind '{kind}' — 허용값: {', '.join(sorted(_BUNDLE_KINDS))}")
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


# 제척기간을 따로 세지 않는 세목 — 예정신고·중간예납 등은 본세의 확정신고기한에서, 가산세는 본세를 따라 센다
_LIM_NO_TAX = ("예정신고납부 소득세", "중간예납", "부가가치세 예정신고", "수시부과",
               "무신고·과소신고가산세", "납부지연가산세(일수분)", "납부지연가산세(지정납부기한 후 월분)", "납부지연가산세(지정납부기한 후 3%분)",
               "원천징수 등 납부지연가산세(3%분)", "그 밖의 가산세")


def assessment_limitation_impl(due_date, case, offshore, inheritance_gift, withholding, accrued_on, start="신고기한", tax=None, accrual_base=None,
                               offshore_kind=None) -> dict:
    """server.assessment_limitation의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok   # 순환 import 회피 — 호출 시점에 가져옴
    문제 = _OS.check_kind(offshore, offshore_kind)
    if 문제:
        return errors.input_error(*문제)
    국제_부정 = case == "부정행위" and offshore_kind == "국제거래"    # 종전에도 15년 — 성립일로 가를 일이 없음
    try:
        d = _chk.to_date("due_date", due_date)
        acc = _chk.to_date("accrued_on", accrued_on) if accrued_on else None
        성립 = None
        if tax or accrual_base:                      # 세목과 그 세목의 기준일로 성립일을 정한다 — 공용 함수(engine.tax_accrual, 국세기본법 제21조)
            _chk.need(bool(tax and accrual_base), "tax(세목)와 accrual_base(그 세목의 기준일)는 함께 넣음 — 기준일의 뜻은 tax_accrual_date 설명 참조")
            성립 = _ACC.accrual(tax, _chk.to_date("accrual_base", accrual_base))
            계산 = date.fromisoformat(성립["성립일"])
            _chk.need(acc is None or acc == 계산, f"accrued_on={accrued_on} — {tax}의 성립일은 {계산.isoformat()}({성립['성립시기']}, {성립['근거']})라 서로 다름. 둘 중 하나만 넣거나 맞춰 넣음")
            acc = 계산
            _chk.need(tax not in _LIM_NO_TAX, f"tax={tax} — 예정신고·중간예납·수시부과분과 가산세는 따로 제척기간을 세지 않음"
                      "(예정신고·중간예납기한은 과세표준신고기한이 아님 — 국세기본법 시행령 제12조의3제1항제1호 후문). 본세의 세목과 확정신고기한을 넣음")
            _chk.need((tax in ("상속세", "증여세")) == bool(inheritance_gift), f"tax={tax}와 inheritance_gift={inheritance_gift}가 맞지 않음 — 상속세·증여세면 inheritance_gift=true")
            _chk.need((tax in ("원천징수", "납세조합 징수 소득세")) == bool(withholding), f"tax={tax}와 withholding={withholding}이 맞지 않음 — "
                      "원천징수의무자·납세조합에 부과하는 분이면 tax='원천징수'(또는 '납세조합 징수 소득세'), withholding=true, due_date는 법정납부기한(국세기본법 시행령 제12조의3제2항제1호)")
            _chk.need(not (tax == "종합부동산세" and start == "신고기한"), "종합부동산세는 고지받든 신고하든(종합부동산세법 제16조제3항) 납세의무가 성립한 날(과세기준일 6.1.)부터 셈 — "
                      "start='성립일', due_date=과세기준일(국세기본법 시행령 제12조의3제1항제1호 괄호·제2호)")
            if start == "성립일":
                _chk.need(tax in ("종합부동산세", "인지세"), f"start='성립일'은 종합부동산세·인지세만(국세기본법 시행령 제12조의3제1항제2호) — tax={tax}는 확정신고기한을 due_date로 넣고 start='신고기한'")
                _chk.need(d == 계산, f"due_date={due_date} — start='성립일'이면 due_date가 성립일({계산.isoformat()})이어야 함")
            elif start == "신고기한":
                _chk.need(계산 <= d, f"due_date={due_date} — 신고기한(납부기한)이 납세의무 성립일({계산.isoformat()})보다 앞설 수 없음")
        if start == "성립일":                          # 넣은 날이 곧 성립일
            _chk.need(tax is not None or (d.month, d.day) == (6, 1), f"due_date={due_date} — start='성립일'에 세목이 없으면 종합부동산세(과세기준일 6월 1일)로 보는데 6월 1일이 아님. "
                      "인지세면 tax='인지세'와 accrual_base(작성일)를 함께 넣음(작성일 다음 날부터 셈)")
            _chk.need(not inheritance_gift, "start='성립일'은 종합부동산세·인지세만 — 상속세·증여세는 신고기한을 due_date로 넣고 start='신고기한'")
            _chk.need(acc is None or acc == d, f"accrued_on={accrued_on} — start='성립일'이면 due_date({due_date})가 성립일이라 서로 같아야 함")
            acc = d
        if start == "추징사유발생일" and offshore and not inheritance_gift and not 국제_부정:
            _chk.need(acc is not None, "start='추징사유발생일'이고 offshore면 accrued_on(당초 공제·감면받은 세금의 납세의무 성립일) 또는 tax+accrual_base가 필요 — "
                      "역외거래 가중(일반 7년·무신고 10년, 국제거래가 아닌 역외거래의 부정행위 15년)은 2019.1.1. 이후 성립분부터라 사유 발생일만으로는 가를 수 없음")
    except ValueError as e:
        return errors.error(f"입력 오류: {e}", kind=errors.exception_kind(e))
    if not rate_applies("proc_deadline.limitation_due", d):
        return errors.input_error(f"due_date={due_date} — 법정신고기한 2016.1.1. 이후만 지원(그 전 제척기간 조문은 대조하지 않음)", kind=errors.OUT_OF_RANGE)
    # 역외거래 가산(일반 7년·무신고 10년)과 역외거래 전체의 부정행위 15년은 2019.1.1. 이후 납세의무 성립분부터(법률 제16097호 부칙 제10조).
    # 그 전 성립분은 일반 5년·무신고 7년이고, 부정행위 15년은 국제거래에서 발생한 부정행위만(구 제26조의2제1항제1호) — 거주자끼리의 국외 자산·용역 거래는 10년.
    역외_종전 = 부정_종전 = False
    if offshore and not inheritance_gift and not 국제_부정:
        if acc is not None:
            종전 = acc < cast(date, _OS.LIMIT_ALL_OFFSHORE_FROM)
        elif d < cast(date, _OS.LIMIT_ALL_OFFSHORE_FROM):
            종전 = True
        elif rate_applies("proc_deadline.offshore_uncertain", d):
            무엇 = ("국제거래가 아닌 역외거래(거주자끼리의 국외 자산·용역 거래)의 부정행위 15년" if case == "부정행위" else "역외거래 7년·10년")
            return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"{무엇}은 2019.1.1. 이후 납세의무 성립분부터 — 법정신고기한이 2019년이면 성립일에 따라 갈리므로 accrued_on(납세의무 성립일)이 필요"
                             + (". 국제거래에서 발생한 부정행위면 offshore_kind='국제거래'(종전에도 15년)" if case == "부정행위" else "")],
                    "허용값": {"accrued_on": "YYYY-MM-DD (예: 2018년 귀속 소득세·12월 결산 법인세 2018-12-31, 2018년 2기 부가가치세 2018-12-31)",
                                "tax + accrual_base": "세목과 그 기준일을 넣으면 성립일을 계산(예: tax='법인세', accrual_base='2018-12-31')"}})
        else:
            종전 = False
        if case == "부정행위":
            부정_종전 = 종전
        else:
            역외_종전 = 종전
    if 부정_종전 and offshore_kind is None:
        a = assessment_limitation_impl(due_date, case, offshore, inheritance_gift, withholding, accrued_on, start, tax, accrual_base, offshore_kind="국제거래")
        b = assessment_limitation_impl(due_date, case, offshore, inheritance_gift, withholding, accrued_on, start, tax, accrual_base, offshore_kind="국외자산·용역")
        if "error" in a or "error" in b:
            return a if "error" in a else b
        언제 = f"납세의무 성립일 {acc.isoformat()}" if acc is not None else f"법정신고기한 {d.isoformat()}(성립일이 2019.1.1. 전)"
        판단0 = {"항목": "역외거래 부정행위 제척기간", "결론": f"확인 필요 — {언제}이라 종전 규정: 국제거래에서 발생한 부정행위만 15년, 거주자끼리의 국외 자산·용역 거래에서 발생한 부정행위는 10년. "
                 "두 결과를 함께 보임. 가르려면 offshore_kind를 넣어 다시 계산",
                 "근거": _OS.LIMIT_BASIS_OLD,
                 "확인할 것": [f"거래 상대방이 비거주자·외국법인(그 국내사업장 제외)인지 — 그렇다면 {_OS.INTL}라 15년(offshore_kind='국제거래')",
                              f"아니면 {_OS.DOMESTIC} — 10년(offshore_kind='국외자산·용역')"]}
        return _OS.both(_OS.CASE15, a, _OS.CASE10, b, 판단0)
    if case == "거짓·누락신고" and not inheritance_gift:
        return errors.input_error("case='거짓·누락신고'는 상속세·증여세(inheritance_gift=true)에만 있음(국세기본법 제26조의2제4항제3호)")
    if inheritance_gift: n = 10 if case == "일반" else 15
    else: n = {"일반": (5, 7), "무신고": (7, 10), "부정행위": (10, 15)}[case][1 if (offshore and not 역외_종전 and not 부정_종전) else 0]
    # 부과할 수 있는 날(시행령 제12조의3): 신고기한·납부기한이면 그 다음 날, 성립일(종합부동산세·인지세)·추징 사유 발생일이면 그 날
    if start != "신고기한":
        if withholding or case == "무신고":
            return errors.input_error(f"start='{start}'는 신고기한이 없는 경우라 withholding·case='무신고'와 함께 쓸 수 없음 — "
                             "종합부동산세는 신고하는 경우(종합부동산세법 제16조제3항)도 과세기준일부터 세고 case는 '일반' 또는 '부정행위'")
        due: dict[str, Any] = {"날짜": d, "건너뜀": [], "표_밖_연도": []}
        da = d
        # 기간 셈(국세기본법 제4조·민법 제157조): 종합부동산세는 과세기준일 0시에 성립하므로 그 날을 넣어 세고,
        # 인지세(문서를 작성한 때)와 추징 사유(사유가 생긴 때)는 하루의 중간이라 그 다음 날부터 센다(조세심판 결정례도 사유 발생일의 다음 날부터 — 번호는 조문 MCP에서 찾음)
        초일산입 = start == "성립일" and tax != "인지세"
        raw_end = DL.period_last_day(d, 12 * n) if 초일산입 else DL.after_months(d, 12 * n)
        첫날 = d if 초일산입 else d + timedelta(days=1)
        if start == "성립일":
            기산일 = ("납세의무가 성립한 날(종합부동산세 — 과세기준일, 국세기본법 시행령 제12조의3①2호)" if 초일산입
                     else "납세의무가 성립한 날(인지세 — 과세문서 작성일, 국세기본법 시행령 제12조의3①2호)의 다음 날부터 셈")
        else:
            기산일 = "공제세액등을 징수할 수 있는 사유가 발생한 날(국세기본법 시행령 제12조의3②3호)의 다음 날부터 셈"
        기한명 = "납세의무 성립일" if start == "성립일" else "추징 사유 발생일"
    else:
        due = DL.roll(d)                                 # 국세기본법 제5조제1항 — 신고·납부 기한
        da = due["날짜"]
        raw_end = DL.after_months(da, 12 * n)              # 기산일(da 다음 날)부터 n년의 말일(민법 제160조)
        기산일 = ("법정납부기한 다음 날(원천징수분, 국세기본법 시행령 제12조의3②1호)" if withholding
                 else "법정신고기한 다음 날(국세기본법 시행령 제12조의3①1호)")
        기한명 = "법정납부기한" if withholding else "법정신고기한"   # 원천징수분은 법정납부기한(시행령 제12조의3②1호)
        첫날 = da + timedelta(days=1)
    end = DL.roll(raw_end, labor_day=False)          # 민법 제161조(국세기본법 제4조) — 토요일·공휴일이면 다음 날 만료
    결과 = {"제척기간(년)": n, (f"{기한명}(적용)" if start == "신고기한" else 기한명): DL.fmt(da), "기산일": f"{기산일} — {DL.fmt(첫날)}",
            "만료일": end["날짜"].isoformat(), "만료일(역법)": DL.fmt(raw_end)}
    판단 = []
    if 성립:
        결과["납세의무 성립일"] = 성립["성립일"]
        판단.append({"항목": "납세의무 성립일", "결론": f"{tax} — {성립['성립시기']}: {성립['성립일']}", "근거": 성립["근거"]})
    if due["건너뜀"]:
        판단.append({"항목": 기한명, "결론": f"{DL.fmt(d)}은 " + DL.skip_reasons(due["건너뜀"]) +
                    f" — 기한은 {DL.fmt(da)}", "근거": "국세기본법 제5조제1항"})
    if end["건너뜀"]:
        판단.append({"항목": "만료일", "결론": f"역법상 만료일 {DL.fmt(raw_end)}이 " + DL.skip_reasons(end["건너뜀"]) +
                    f" — {DL.fmt(end['날짜'])} 만료", "근거": "국세기본법 제4조(민법 제161조), 기본통칙 4-0…2"})
    주의 = []
    if start == "신고기한" and not withholding and not inheritance_gift:
        # 예정신고·중간예납기한은 과세표준신고기한이 아니다(시행령 제12조의3①1호 후문) — 날짜 모양으로 짚을 수 있는 것만 알린다
        의심 = {(4, 25): "부가가치세 1기 예정신고기한", (10, 25): "부가가치세 2기 예정신고기한", (11, 30): "소득세 중간예납 납부기한",
                (8, 31): "12월 결산 법인의 법인세 중간예납기한"}.get((d.month, d.day))
        if 의심:
            확정 = {(4, 25): f"{d.year}-07-25", (10, 25): f"{d.year + 1}-01-25", (11, 30): f"{d.year + 1}-05-31", (8, 31): f"{d.year + 1}-03-31"}[(d.month, d.day)]
            판단.append({"항목": "기한 종류 확인", "결론": f"{DL.fmt(d)}은 {의심}과 같은 날 — 예정신고·중간예납기한이면 제척기간은 그 과세기간의 확정신고기한({확정}) 다음 날부터 셈. "
                         "입력한 날이 확정신고기한(예: 결산월이 다른 법인, 폐업 확정신고)이 맞으면 이 결과 그대로", "근거": "국세기본법 시행령 제12조의3제1항제1호 후문"})
        주의.append("due_date는 과세표준 확정신고기한 — 중간예납·예정신고기한(부가가치세 예정신고, 양도소득 예정신고 포함)과 수정신고기한은 과세표준신고기한이 아니라 "
                  "기산일이 되지 않음(국세기본법 시행령 제12조의3제1항제1호 후문). 양도소득세는 양도한 해의 다음 해 5.31.이 확정신고기한")
    if inheritance_gift and case == "일반":
        주의.append("상속세·증여세 신고서를 냈더라도 대통령령으로 정하는 거짓신고·누락신고를 한 부분은 15년(제26조의2제4항제3호, 그 부분만) — 해당하면 case='거짓·누락신고'로 다시 계산. 해당 여부(시행령 제12조의2제2항)는 조문 MCP에서 확인")
    if inheritance_gift and case == "거짓·누락신고":
        판단.append({"항목": "거짓·누락신고", "결론": "신고서를 낸 자가 거짓신고·누락신고를 한 부분만 15년 — 나머지 부분은 10년(case='일반')", "근거": "국세기본법 제26조의2제4항제3호"})
    if case == "부정행위" and not inheritance_gift:
        주의.append("부정행위로 세금계산서·계산서 관련 가산세(소득세법 제81조의10제1항제4호 등) 부과 대상이 되는 경우 그 가산세는 10년(제26조의2제2항제3호) — 역외거래 15년은 포탈·환급·공제받은 국세(제2호)에만. 이 도구는 그 가산세를 따로 계산하지 않음")
    if end["날짜"] > _V27.YEAR_2027_END:
        주의.append("만료일까지 시행될 조문은 대조일 현재 공포된 2027.1.1. 시행본까지만 반영 — 그 뒤 개정은 조문 MCP에서 확인")
    주의 += ["국세기본법 제26조의2의 다른 특례 — 이월결손금을 공제한 과세기간(제3항), 상속세·증여세를 안 날부터 1년(제5항) — 와 2019.12.31. 개정 전 기간은 이 도구가 계산하지 않음. 원문은 korean-tax-mcp law_article",
          "쟁송·경정청구 특례(제26조의2제6항): 불복 결정·판결 확정일부터 1년(제1호·제5호), 상호합의 종료일부터 1년(제2호), "
          "경정청구(제45조의2제1항·제2항·제5항·제6항)가 있으면 경정청구일부터 2개월(제3호) — 제척기간이 지나도 그 기간 안에는 경정 가능. "
          "경정청구 기한은 refund_claim_deadline"]
    # 2027.1.1. 시행 제26조의2 개정(법률 제22143호) — 계산값은 그대로, 해당하는 금액만 기간이 달라짐
    if not inheritance_gift and case != "부정행위" and rate_applies("proc_deadline.limitation_revised", end["날짜"]):
        if case == "일반":
            주의.append("법인세를 신고하지 않은 법인의 소득처분(법인세법 제67조) 금액: 2027.1.1. 이후 처분분부터 그 금액에 대한 소득세·법인세의 제척기간도 "
                      "무신고와 같은 7년(역외거래 10년)(제26조의2제2항제1호 후단, 법률 제22143호 부칙 제3조) — 해당하면 case='무신고'로 다시 계산")
        주의.append("이월된 외국소득세액·외국법인세액을 제척기간이 끝난 뒤의 과세기간에 공제하면, 그 세액이 발생한 과세기간의 제척기간은 공제한 과세기간의 법정신고기한부터 1년"
                  "(제26조의2제3항제3호 신설, 법률 제22143호 부칙 제4조: 2027.1.1. 이후 개시하는 과세기간에 발생한 세액부터) — 이 도구는 계산하지 않음")
    outside = sorted(set(due["표_밖_연도"] + end["표_밖_연도"]))
    if outside:
        주의.append(DL.outside_note(outside))
    if 역외_종전:
        판단.append({"항목": "역외거래", "결론": f"2019.1.1. 전 납세의무 성립분 — 역외거래 가산(7년·10년) 없이 {n}년", "근거": "국세기본법 제26조의2(2018.12.31. 개정 전), 법률 제16097호 부칙 제10조"})
    if 부정_종전:
        판단.append({"항목": "역외거래 부정행위 제척기간", "결론": f"2019.1.1. 전 납세의무 성립분 — 종전 규정은 국제거래에서 발생한 부정행위만 15년이라 {_OS.DOMESTIC}에서 발생한 부정행위는 {n}년",
                    "근거": _OS.LIMIT_BASIS_OLD})
    if 국제_부정 and not inheritance_gift and ((acc is not None and acc < cast(date, _OS.LIMIT_ALL_OFFSHORE_FROM)) or d < cast(date, _OS.LIMIT_ALL_OFFSHORE_FROM)):
        판단.append({"항목": "역외거래 부정행위 제척기간", "결론": f"국제거래에서 발생한 부정행위 — 2019.1.1. 전 성립분도 종전 규정(국제거래 15년)으로 {n}년", "근거": _OS.LIMIT_BASIS_OLD})
    # 근거: 제척기간 조문 + 기산일(시행령 제12조의3) + 실제로 적용한 기한 특례(제5조①)·만료일 이월(제4조)만
    근거 = "국세기본법 제26조의2" + ("④" if inheritance_gift else ("②" if case != "일반" else "①"))
    if due["건너뜀"]:
        근거 += ", 제5조제1항"
    if end["건너뜀"]:
        근거 += ", 제4조(민법 제161조)"
    근거 += ", 시행령 제12조의3" + ({"성립일": "①2호", "추징사유발생일": "②3호"}.get(start) or ("②1호" if withholding else "①1호"))
    if start == "성립일":
        주의.append("성립일 기산은 종합부동산세(고지받는 경우와 종합부동산세법 제16조제3항에 따라 신고하는 경우 모두)와 인지세만 — 종합부동산세 성립일은 과세기준일(매년 6.1.), 인지세는 과세문서 작성일(국세기본법 제21조제2항제6호·제10호). 날짜는 tax_accrual_date로 확인")
        if tax == "인지세":
            판단.append({"항목": "기간 셈", "결론": f"문서를 작성한 때 성립하므로 작성일 다음 날({DL.fmt(첫날)})부터 {n}년 — 작성일을 넣어 세면 하루 이른 {DL.fmt(raw_end - timedelta(days=1))}. "
                         "인지세 제척기간의 첫날을 직접 다룬 회신은 확인하지 못함(민법 제157조 본문에 따름)", "근거": "국세기본법 제4조(민법 제157조)"})
        else:
            주의.append("종합부동산세로 보고 과세기준일(0시 성립)을 넣어 셈 — 인지세면 tax='인지세', accrual_base=작성일을 함께 넣음(작성일 다음 날부터 셈)")
    if start == "추징사유발생일":
        판단.append({"항목": "추징 사유 발생일", "결론": "'징수할 수 있는 사유가 발생한 날'은 의무를 어긴 시점 자체가 아니라 과세관청이 징수절차에 나아갈 수 있게 된 날 — "
                     "감면세액을 '사유가 발생한 과세연도의 과세표준신고를 할 때 납부'하게 한 추징 규정(예: 조세특례제한법 제63조의2제7항)이면 그 과세연도 신고기한의 다음 날이 기산일. "
                     "그런 규정이면 start='신고기한'에 그 신고기한을 넣어 다시 계산", "근거": "국세기본법 시행령 제12조의3제2항제3호 — 대법원 판결 취지(판결 번호와 원문은 korean-tax-mcp search_tax_rulings '감면세액 추징 부과제척기간 기산일 신고기한의 다음 날')"})
        판단.append({"항목": "기간 셈", "결론": f"사유가 발생한 날의 다음 날({DL.fmt(첫날)})부터 {n}년", "근거": "국세기본법 제4조(민법 제157조) — 조세심판 결정례도 사유 발생일의 다음 날부터 셈(korean-tax-mcp search_tax_rulings '과세이연세액 추징 부과제척기간 만료')"})
        주의.append("공제·면제·비과세·낮은 세율을 적용받은 세액을 의무불이행 등으로 징수하는 경우만 — 사유 발생일은 입력한 대로 봄. 연장된 기한이 있으면 연장된 기한을 due_date로 넣고 start='신고기한'(시행령 제12조의3②2호)")
    out = _ok(결과, 근거, 주의=주의)
    if 판단:
        out["판단"] = 판단
    return out


def refund_claim_deadline_impl(kind, tax, due_date, year, fiscal_year_end, period, tax_base_date, event_date, sincere_filing, abroad,
                               closed_on="", vat_type="일반", special="", consolidated=False,
                               holding_tax_filed=False, carryforward_credit=False) -> dict:
    """server.refund_claim_deadline의 본문(서명·설명은 그쪽 참조)."""
    _CPT = "종합부동산세"
    from .server import _claim_due, _ok   # 순환 import 회피 — 호출 시점에 가져옴
    try:
        ev: Any = _chk.to_date("event_date", event_date) if event_date else None
        if kind in ("후발적", "증액경정") and ev is None:
            raise ValueError(f"kind={kind!r}는 event_date(" + ("사유가 발생한 것을 안 날" if kind == "후발적" else "처분 통지를 받은 날") + ")가 필요")
        if ev is not None and not rate_applies("proc_deadline.claim_event", ev):
            raise errors.OutOfRange(f"event_date={event_date} — 2016년 전 사유·통지는 지원하지 않음(2015.12.15. 개정 부칙 경과조치 확인)")
        have_due = bool(due_date or tax)
        if kind in ("통상", "증액경정") and not have_due:
            raise ValueError("due_date(법정신고기한) 또는 tax(세목)와 그 기간이 필요 — 증액경정분도 법정신고기한 후 5년 한도를 봐야 함")
        if holding_tax_filed and tax != _CPT:
            raise ValueError("holding_tax_filed는 tax='종합부동산세'일 때만 씀(종합부동산세법 제16조제3항에 따라 신고한 경우)")
        if carryforward_credit and (kind != "통상" or tax not in ("", "법인세", "소득세")):
            raise ValueError("carryforward_credit은 kind='통상'이고 법인세·소득세(또는 due_date만 준 경우)일 때만 씀 — "
                             "이월하여 공제받는 세액공제액의 경정청구 특례(법률 제20611호 부칙 제6조제3항)")
        due_raw: Any = None
        basis_due = how_due = 성립키 = None
        if have_due:
            due_raw, how_due, basis_due, 성립키 = _claim_due(tax, due_date, year, fiscal_year_end, period, tax_base_date, sincere_filing, abroad,
                                                          closed_on, vat_type, special, consolidated)
            # 2014.12.23. 개정(3년 → 5년, 2015.1.1. 시행) 부칙 제7조제2항: 시행 전에 종전 3년 청구기간이 지난 분은 종전 규정
            if kind in ("통상", "증액경정"):
                _old_end = DL.roll(DL.after_months(DL.roll(due_raw)["날짜"], 36))["날짜"]
                if select_rate("proc_deadline.claim_months", _old_end) is None:
                    raise ValueError(f"법정신고기한 {due_raw.isoformat()} — 종전 규정(법정신고기한이 지난 후 3년)의 청구기간이 {_old_end.isoformat()}에 끝나 "
                                     "2015.1.1. 시행 5년 규정을 적용하지 않음(국세기본법 부칙 법률 제12848호 제7조제2항). 이 도구는 5년 규정 적용분만 계산")
            if tax == _CPT and holding_tax_filed:
                basis_due = "국세기본법 제45조의2제1항(법정신고기한 기준), 종합부동산세법 제16조"
            _five = DL.roll(DL.after_months(DL.roll(due_raw)["날짜"], 60))["날짜"]
            if tax == _CPT and not holding_tax_filed and kind in ("통상", "증액경정"):
                # 제45조의2제6항(2022.12.31. 신설) 부칙 제5조제3항제1호: 2023.1.1. 당시 납부기한이 지난 날부터 5년이 지나지 않은 경우만
                if not rate_applies("proc_deadline.holding_five", _five):
                    raise ValueError(f"종합부동산세 납부기한 {due_raw.isoformat()} — 납부기한이 지난 날부터 5년({_five.isoformat()})이 2023.1.1. 전에 지나 "
                                     "부과·고지받은 자의 경정청구(국세기본법 제45조의2제6항)가 적용되지 않음(법률 제19189호 부칙 제5조제3항). "
                                     "종합부동산세법 제16조제3항에 따라 신고한 경우면 holding_tax_filed=true")
            if kind == "증액경정":
                _cap = _five
                if tax == _CPT and not holding_tax_filed and not rate_applies("proc_deadline.holding_event", ev):
                    _e = DL.roll(ev + timedelta(days=90))["날짜"]            # 2024년까지 안 날은 90일
                    if not rate_applies("proc_deadline.holding_end", min(_e, _cap)):
                        raise ValueError(f"event_date={event_date} — 통지받은 날부터 90일({min(_e, _cap).isoformat()})이 2023.1.1. 전에 끝남. 종합부동산세를 부과·고지받은 자의 경정청구"
                                         "(국세기본법 제45조의2제6항)는 2023.1.1. 시행(법률 제19189호 부칙 제1조)이라 그 전에 끝나는 기한은 이 도구가 내지 않음(휴일로 미룬 기한 기준). "
                                         "2023.1.1. 뒤 제6항에 따라 청구할 수 있는지는 조문 MCP에서 확인. 신고한 경우면 holding_tax_filed=true")
                if _cap < ev:
                    raise ValueError(f"event_date={event_date} — 통지를 받은 날이 법정신고기한 후 5년({_cap.isoformat()})보다 뒤. 증가된 세액의 경정청구는 "
                                     "'법정신고기한이 지난 후 5년 이내로 한정'(국세기본법 제45조의2제1항 단서 괄호)이라 통지 전에 청구기간이 끝나 기한을 내지 않음. "
                                     "그 처분에는 불복 청구(심사청구는 처분이 있음을 안 날부터 90일 — 제61조제1항)를 조문 MCP에서 확인")
    except ValueError as e:
        return errors.error(f"입력 오류: {e}", kind=errors.exception_kind(e))

    준용 = {"원천징수": "제5항(원천징수 — 제1항부터 제4항까지 준용, 납부기한 기준)",
          _CPT: "" if holding_tax_filed else "제6항(종합부동산세를 부과·고지받은 자 — 제1항부터 제4항까지 준용, 납부기한 기준)"}.get(tax, "")
    근거 = ["국세기본법 제45조의2" + {"통상": "제1항 본문", "후발적": "제2항", "증액경정": "제1항 단서"}[kind] + (f"·{준용}" if 준용 else ""), "제5조제1항(기한의 특례)", "제4조(기간 계산 — 민법 제157조·제159조·제160조)"]
    산식, 판단, outside = [], [], []
    결과: dict = {"청구_종류": kind}
    ordinary: Any = None
    if due_raw is not None:
        due = DL.roll(due_raw)
        outside += due["표_밖_연도"]
        da = due["날짜"]
        결과["법정신고기한"] = {"법령상": DL.fmt(due_raw), "적용": DL.fmt(da), "건너뛴 날": due["건너뜀"], "계산": how_due, "근거": basis_due}
        if 성립키:                                     # 세목·기간으로 정한 경우 성립일도 함께 — 공용 함수(engine.tax_accrual)
            _성립 = _ACC.accrual(*성립키)
            결과["납세의무 성립일"] = {"날짜": _성립["성립일"], "성립시기": _성립["성립시기"], "근거": _성립["근거"]}
            if tax == "양도소득세":
                결과["납세의무 성립일"]["안내"] = "확정신고분 기준 — 예정신고납부분은 양도일이 속하는 달의 말일에 성립(국세기본법 제21조제3항제2호)"
        five_raw = DL.after_months(da, 60)
        five = DL.roll(five_raw)
        outside += five["표_밖_연도"]
        ordinary = {"말일": five_raw, "기한": five}
        산식.append(f"법정신고기한 {DL.fmt(due_raw)}" + (f" → 기한 특례 {DL.fmt(da)}" if due["건너뜀"] else "") + f" ({how_due}, {basis_due})")
        if due["건너뜀"]:
            판단.append({"항목": "법정신고기한", "결론": f"{DL.fmt(due_raw)}은 " + DL.skip_reasons(due["건너뜀"]) + f" — 기한은 {DL.fmt(da)}",
                       "근거": "국세기본법 제5조제1항"})

    if kind == "통상":
        end_raw, end = ordinary["말일"], ordinary["기한"]
        산식.append(f"법정신고기한 {DL.fmt(da)}이 지난 후 5년 → {DL.fmt(end_raw)}" + (f" → 기한 특례 {DL.fmt(end['날짜'])}" if end["건너뜀"] else ""))
        결과["적용_기간"] = "5년"
        판정 = f"법정신고기한({DL.fmt(da)})이 지난 후 5년 — {DL.fmt(end['날짜'])}까지"
        extension = select_rate("proc_deadline.carry_extension", end["날짜"])
        if carryforward_credit and extension:
            carry_end = date.fromisoformat(extension.value)
            결과["통상_5년_기한"] = end["날짜"].isoformat()
            end_raw, end = carry_end, DL.roll(carry_end)
            결과["적용_기간"] = "5년 경과 — 이월세액공제 특례(2025.12.31.까지)"
            산식.append(f"이월하여 공제받는 세액공제액 — 5년이 지났어도 {DL.fmt(carry_end)}까지(법률 제20611호 부칙 제6조제3항)")
            근거.append("법률 제20611호 부칙 제6조제2항·제3항")
            판정 = f"이월하여 공제받는 세액공제액의 경정청구 — 통상 5년({결과['통상_5년_기한']})이 지났어도 {DL.fmt(end['날짜'])}까지"
            판단.append({"항목": "이월세액공제 특례", "결론": "조세특례제한법 제144조제1항, 법인세법 제57조제2항 본문, 소득세법 제57조제2항 본문에 따라 이월하여 공제받는 세액공제액이 "
                         "제45조의2제1항제2호(세액공제액이 신고하여야 할 금액에 미치지 못할 때)에 해당하는 청구만 — 해당 여부는 조문 MCP로 확인. 제1항제2호 개정규정은 2025.1.1. 이후 청구분부터",
                       "근거": "국세기본법 부칙(법률 제20611호, 2024.12.31.) 제6조제2항·제3항"})
        elif carryforward_credit:
            판단.append({"항목": "이월세액공제 특례", "결론": f"통상 5년 기한({DL.fmt(end['날짜'])})이 2025.12.31. 이후라 특례(청구기간이 지난 경우 2025.12.31.까지)가 기한을 늦추지 않음",
                       "근거": "국세기본법 부칙(법률 제20611호, 2024.12.31.) 제6조제3항"})
    elif kind == "후발적":
        end_raw = DL.after_months(ev, 3)
        end = DL.roll(end_raw)
        산식.append(f"사유가 발생한 것을 안 날 {DL.fmt(ev)}부터 3개월 → {DL.fmt(end_raw)}" + (f" → 기한 특례 {DL.fmt(end['날짜'])}" if end["건너뜀"] else ""))
        결과["적용_기간"] = "3개월"
        판정 = f"안 날({DL.fmt(ev)})부터 3개월 — {DL.fmt(end['날짜'])}까지(통상 5년 기간과 별개)"
        if ordinary:
            결과["통상_경정청구_기한"] = ordinary["기한"]["날짜"].isoformat()
            판단.append({"항목": "통상 경정청구", "결론": f"제1항 사유(신고한 세액이 과다 등)라면 통상 기한 {DL.fmt(ordinary['기한']['날짜'])}까지도 청구 가능 — 둘 중 늦은 날까지",
                       "근거": "국세기본법 제45조의2제1항·제2항"})
        판단.append({"항목": "후발적 사유", "결론": "판결 등으로 다른 것으로 확정, 귀속 변경 결정, 상호합의, 연동 세목·과세기간 증액, 시행령 제25조의2 사유 — 해당 여부는 사실관계로 판단(도구는 기한만 계산). "
                           "심사청구·심판청구·감사원 심사청구 결정으로 확정된 경우(제1호)는 2023.1.1. 이후 결정이 확정되는 분부터, 제4호의 2022.12.31. 개정규정은 2023.1.1. 이후 결정·경정되는 분부터 — "
                           "그 전에 결정·경정된 분은 종전 제4호(종전 문언은 조문 MCP에서 확인)",
                   "근거": "국세기본법 제45조의2제2항 각 호, 시행령 제25조의2, 법률 제19189호 부칙 제5조제1항·제2항"})
        if due_raw is not None and ev <= da:
            _뒤 = "납부기한" if (tax == "원천징수" or (tax == _CPT and not holding_tax_filed)) else "법정신고기한"
            판단.append({"항목": "사유 발생 시점", "결론": f"안 날({DL.fmt(ev)})이 {_뒤}({DL.fmt(da)}) 이전 — 시행령으로 정하는 사유(제5호)는 {_뒤}이 지난 후에 발생한 것만 해당. "
                         "다른 호의 사유도 최초의 신고·결정·경정과의 앞뒤와 날짜를 다시 확인",
                       "근거": "국세기본법 제45조의2제2항제5호"})
        if tax == _CPT and not holding_tax_filed and due_raw is not None:
            _밖 = [x for x in (("납부기한이 지난 날부터 5년(" + _five.isoformat() + ")이 2023.1.1. 전에 지남") if not rate_applies("proc_deadline.holding_five", _five) else "",
                               "안 날이 2023.1.1. 전이라 사유도 그 전에 발생" if not rate_applies("proc_deadline.holding_event", ev) else "") if x]
            판단.append({"항목": "종합부동산세 고지분", "결론": "제6항 준용에 따른 후발적 경정청구는 2023.1.1. 당시 납부기한이 지난 날부터 5년이 지나지 않았고 2023.1.1. 이후 사유가 발생한 경우만"
                         "(안 날이 아니라 사유가 발생한 날 기준)"
                         + (f" — 이 건은 {', '.join(_밖)} → 제6항 준용으로는 대상이 아님. 제2항 본문의 '결정을 받은 자'로 청구할 수 있는지는 조문 MCP에서 확인(아래 기한은 그 경우의 3개월)" if _밖 else ""),
                       "근거": "국세기본법 제45조의2제2항·제6항, 법률 제19189호 부칙 제5조제3항제2호"})
    else:  # 증액경정
        three_month_end = DL.after_months(ev, 3)
        claim_span = cast(Any, select_rate("proc_deadline.increase_period", three_month_end)).value  # 표에 이 시점 행이 있음
        if "months" in claim_span:
            end_raw = DL.after_months(ev, claim_span["months"])
            결과["적용_기간"] = "3개월"
            산식.append(f"처분 통지를 받은 날 {DL.fmt(ev)}부터 3개월 → {DL.fmt(end_raw)}")
            if not rate_applies("proc_deadline.increase_notice", ev):
                근거.append("법률 제20611호 부칙 제6조제1항")
                판단.append({"항목": "개정 적용", "결론": "2025.1.1. 시행 당시 안 날부터 3개월이 지나지 않아 개정 규정(3개월) 적용",
                           "근거": "국세기본법 부칙(법률 제20611호, 2024.12.31.) 제6조제1항"})
        else:
            end_raw = ev + timedelta(days=claim_span["days"])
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
        판단.append({"항목": "기간 말일", "결론": f"{DL.fmt(end_raw)}은 " + DL.skip_reasons(end["건너뜀"]) + f" — 기한은 {DL.fmt(end['날짜'])}",
                   "근거": "국세기본법 제5조제1항"})
    결과.update({"경정청구_기한": end["날짜"].isoformat(), "요일": "월화수목금토일"[end["날짜"].weekday()],
               "기간_말일": DL.fmt(end_raw), "건너뛴 날": end["건너뜀"], "판정": 판정})
    주의 = ["경정청구가 있으면 과세관청은 부과제척기간이 지나도 경정청구일부터 2개월 안에 경정할 수 있음(국세기본법 제26조의2제6항제3호) — 제척기간은 assessment_limitation",
          "기한 특례는 국세정보통신망 장애(제5조제3항)·천재지변 기한 연장(제6조)을 반영하지 않음",
          "세무서장은 청구를 받은 날부터 2개월 안에 결정·경정하거나 이유가 없다는 뜻을 통지해야 하고, 2개월 안에 통지를 받지 못하면 2개월이 되는 날의 다음 날부터 "
          "이의신청·심사청구·심판청구·감사원 심사청구를 할 수 있음(국세기본법 제45조의2제3항)"]
    if tax == "원천징수":
        주의.append("원천징수분(제45조의2제5항)은 연말정산·원천징수하여 납부하고 지급명세서를 제출기한까지 제출한 원천징수의무자 또는 원천징수대상자만 청구할 수 있음. "
                  "비거주자·외국법인인 원천징수대상자는 제외(원천징수의무자의 폐업 등 대통령령으로 정하는 사유가 있는 경우는 예외) — 비거주자·외국법인의 경정청구는 "
                  "그 예외 사유가 없으면 이 도구의 날짜를 쓸 수 없으니 소득세법·법인세법의 해당 조문을 조문 MCP에서 확인")
    elif tax == _CPT:
        주의.append("종합부동산세법 제16조제3항에 따라 신고한 경우는 제45조의2제1항(holding_tax_filed=true), 부과·고지받은 경우는 제6항(2022.12.31. 신설, 기본)"
                  if not holding_tax_filed else "신고한 경우(종합부동산세법 제16조제3항)로 계산 — 부과·고지받은 경우면 holding_tax_filed를 빼고 다시 계산(제45조의2제6항, 부칙 적용 시기가 다름)")
    elif kind in ("통상", "증액경정"):
        주의.append("통상·증액경정 청구는 과세표준신고서를 법정신고기한까지 낸 자와 기한후과세표준신고서를 낸 자만 할 수 있음(국세기본법 제45조의2제1항) — 5년은 기한후신고일이 아니라 법정신고기한부터. "
                  "신고 없이 결정을 받은 경우는 후발적 사유(제2항)에 해당할 때만")
    if kind == "통상" and not carryforward_credit and tax in ("", "법인세", "소득세") and extension:
        주의.append("이월하여 공제받는 세액공제액(조세특례제한법 제144조제1항, 법인세법·소득세법 제57조제2항 본문)의 경정청구였다면 5년이 지났어도 2025.12.31.까지 청구할 수 있었음"
                  "(법률 제20611호 부칙 제6조제3항) — carryforward_credit=true로 다시 계산")
    if carryforward_credit and not tax:
        주의.append("세목(tax)을 넣지 않고 이월세액공제 특례를 켬 — 특례는 조세특례제한법 제144조제1항, 법인세법·소득세법 제57조제2항 본문에 따라 이월하여 공제받는 세액공제액(법인세·소득세분)에만 해당")
    if not tax:
        주의.append("세목(tax)을 넣지 않음 — 원천징수분·종합부동산세면 tax를 함께 넣어야 청구 요건과 부칙 적용 시기(제45조의2제5항·제6항)를 봄")
    _날짜들 = [d for d in (end["날짜"], ev, due_raw) if d is not None]
    if any(d >= _V27.YEAR_2027_START for d in _날짜들):
        주의.append("2027년 이후 날짜가 걸림 — 2027.1.1. 시행 국세기본법 개정(법률 제22143호)에서 제45조의2·제5조가 바뀌었는지는 대조하지 못함. 2027년분은 개정 여부를 조문 MCP에서 확인")
    if tax == "부가가치세" and vat_type == "예정" and not due_date and kind in ("통상", "증액경정"):
        # 예정신고기간분: 신고기간별로 경정청구할 수 있다는 회신은 있으나 5년을 어느 기한부터 세는지 직접 다룬 회신은 찾지 못함 → 이른 쪽으로 냄
        _y, _h = (int(x) for x in cast(re.Match[str], re.fullmatch(r"\s*(\d{4})\s*-\s*([12])\s*", period)).groups())
        _r_fin = DL.roll(date(_y, 7, 25) if _h == 1 else date(_y + 1, 1, 25))
        _fin = _r_fin["날짜"]
        _r_end = DL.roll(DL.after_months(_fin, 60))
        _fin_end = _r_end["날짜"]
        outside = list(outside) + _r_fin["표_밖_연도"] + _r_end["표_밖_연도"]      # 확정신고기한 기준 날짜도 공휴일표 밖이면 알림
        결과["확정신고기한_기준_5년"] = _fin_end.isoformat()
        _fin_txt = (f"확정신고기한({DL.fmt(_fin)}) 기준이면 {DL.fmt(_fin_end)}까지" if kind == "통상" else
                    f"5년 한도를 확정신고기한({DL.fmt(_fin)})부터 세면 한도는 {DL.fmt(_fin_end)} — 증액경정분의 기한은 '처분이 있음을 안 날부터 3개월(2024년까지는 90일)'과 그 한도 중 이른 날")
        판단.append({"항목": "예정신고기간분", "결론": f"예정신고기한 기준으로 계산(이른 쪽). {_fin_txt} — "
                     "신고기간별로 경정청구할 수 있다는 회신(서면-2020-법규기본-6397, 2023.3.16.)은 있으나 5년을 예정신고기한과 확정신고기한 중 어느 날부터 세는지 직접 다룬 회신은 "
                     "찾지 못함. 이른 날 안에 청구하면 어느 쪽으로 보든 기한 내",
                     "근거": "부가가치세법 제48조제1항·제49조제1항, 국세기본법 제45조의2제1항"})
    if tax == "양도소득세" and not due_date and kind != "후발적":
        판단.append({"항목": "양도소득세 예정신고분", "결론": "예정신고만 한 경우에도 법정신고기한은 확정신고기한(다음 해 5.31.) — 확정신고기한 전에도 경정청구할 수 있음",
                     "근거": "국세청 징세과-106(2014.1.24.), 서면인터넷방문상담5팀-594(2007.2.15.)"})
    if tax == "소득세" and special == "사망" and "제74조제2항" in str(결과.get("법정신고기한")):
        판단.append({"항목": "직전 과세기간분", "결론": "6개월 기한은 피상속인이 직전 과세기간 확정신고를 하지 않고 1.1.~5.31. 사이에 사망한 경우만 — "
                     "사망 전에 이미 확정신고를 했으면 법정신고기한은 5.31.이라 special 없이 year만 넣어 다시 계산(그쪽이 더 이른 날)", "근거": "소득세법 제74조제2항"})
    if tax == "양도소득세" and not due_date and kind != "후발적":
        주의.append("토지거래허가 대상 토지를 허가 전에 대금 청산한 경우 확정신고기한은 허가일(해제일)이 속하는 연도의 다음 해 5.31.(소득세법 제110조제1항 괄호) — year에 그 연도를 넣음")
    if tax == "부가가치세" and vat_type == "예정":
        주의.append("예정고지(부가가치세법 제48조제3항)로 납부한 분은 신고가 아니라 경정청구 대상이 아님 — 예정신고를 한 경우만. 간이과세자 예정부과기간 신고분은 이 도구가 계산하지 않음(기한 7.25.을 due_date로 넣음)")
    if tax == "소득세" and special == "사망":
        주의.append("상속인이 그 6개월 안에 출국하면 출국일 전날이 기한(소득세법 제74조제1항 괄호) — 그 경우 due_date로 넣음")
    outside = sorted(set(outside))
    if outside:
        주의.insert(0, DL.outside_note(outside))
    out = _ok(결과, ", ".join(근거), 산식=산식, 주의=주의)
    out["판단"] = 판단
    return out
