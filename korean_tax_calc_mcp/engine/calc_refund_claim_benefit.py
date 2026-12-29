"""경정청구 실익 — 기한, 환급 본세, 환급가산금, 뒤따르는 지방소득세 환급을 한 번에 낸다.

대조한 원문(2026-12-24)
  국세기본법 제45조의2제1항·제2항(법정신고기한이 지난 후 5년, 후발적 사유를 안 날부터 3개월), 제52조
  국세기본법 시행령 제43조의3제1항제1호(납부일 다음 날, 중간예납·원천징수 납부액은 법정신고기한 만료일에 납부된 것으로 봄)
    — 경정청구 환급을 따로 정하던 제5호는 2021.2.17. 삭제, 부칙 제4조제1항에 따라 시행 이후 경정분부터 제1호
  지방세기본법 제50조·제62조, 시행령 제43조제1항제1호
    — 제1호 전단 개정은 2022.1.1. 시행(부칙 제2조제1항), 경정청구 없이 세무서 자료로 환급하던 제6호가목은 2025.1.1. 삭제
기한 계산은 경정청구 기한 도구와 같은 함수(calc_deadline, calc_local_procedure)를 쓴다.
"""
from datetime import date
from typing import TYPE_CHECKING, Any, cast

from . import errors
from . import calc_deadline as DL
from .calc_deadline import rolled_skip_reasons as _skips
from . import calc_local_procedure as LP
from . import calc_refund_interest as RI
from .rate_table import rate_applies, rate_rows, select_rate
from .inputs import need

TAXES = ("소득세", "법인세", "부가가치세")
LOCAL_NAME = {"소득세": "개인지방소득세", "법인세": "법인지방소득세"}
FIRST_END = max(RI.NATIONAL_CLAIM_RULE_FROM, RI.LOCAL_CLAIM_RULE_FROM)   # 2022-01-01
FIRST_EVENT = rate_rows("proc_deadline.claim_event")[0].start
UNKNOWN = "○○○"


def national_deadline(kind: str, due_date: date, event_date: date | None) -> dict:
    """국세기본법 제45조의2제1항 본문·제2항의 기한. refund_claim_deadline 도구와 같은 계산."""
    due = DL.roll(due_date)                                   # 제5조제1항
    old_end = DL.roll(DL.after_months(due["날짜"], 36))["날짜"]
    rule = select_rate("proc_deadline.claim_months", old_end)
    errors.require_range(rule is not None,
         f"due_date={due_date.isoformat()} — 종전 3년 청구기간이 2015.1.1. 전에 끝나 5년 규정을 적용하지 않음"
         "(국세기본법 부칙 법률 제12848호 제7조제2항)")
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert rule is not None  # 위 require_range에서 None이면 이미 예외
    five_raw = DL.after_months(due["날짜"], rule.value)
    five = DL.roll(five_raw)
    outside = list(due["표_밖_연도"]) + list(five["표_밖_연도"])
    out = {"법정신고기한(적용)": DL.fmt(due["날짜"]), "5년 기한": five["날짜"].isoformat()}
    notes = []
    if due["건너뜀"]:
        notes.append(f"법정신고기한 {DL.fmt(due_date)}은 {_skips(due)} — 기한은 {DL.fmt(due['날짜'])}(제5조제1항)")
    if five["건너뜀"]:
        notes.append(f"5년 말일 {DL.fmt(five_raw)}은 {_skips(five)} — {DL.fmt(five['날짜'])}까지(제5조제1항)")
    if kind == "통상":
        end, basis = five["날짜"], "국세기본법 제45조의2제1항 본문"
    else:
        raw = DL.after_months(cast(date, event_date), 3)  # 통상이 아니면 event_date 필수(호출한 쪽 need)
        three = DL.roll(raw)
        outside += three["표_밖_연도"]
        if three["건너뜀"]:
            notes.append(f"3개월 말일 {DL.fmt(raw)}은 {_skips(three)} — {DL.fmt(three['날짜'])}까지(제5조제1항)")
        out["3개월 기한"] = three["날짜"].isoformat()
        end, basis = three["날짜"], "국세기본법 제45조의2제2항"
    out["경정청구_기한"] = end.isoformat()
    return {"기한": end, "결과": out, "근거": basis, "참고": notes, "표_밖_연도": sorted(set(outside))}


def _refusal(claim_date: date, end: date, basis: str, kind: str, other: date | None = None, tax: str = "") -> str:
    text = f"경정청구일 {DL.fmt(claim_date)}이 기한 {DL.fmt(end)} 뒤 — {basis}의 청구기간이 지남"
    if kind == "후발적" and other is not None and claim_date <= other:
        text += f". 신고 세액이 과다한 통상 사유라면 5년 기한 {DL.fmt(other)}까지는 kind='통상'으로 다시 계산"
    if kind == "통상" and tax in ("소득세", "법인세") and rate_applies("proc_deadline.carry_claim", claim_date):
        text += (". 다만 이월하여 공제받는 세액공제액(조세특례제한법 제144조제1항, 법인세법·소득세법 제57조제2항 본문)의 경정청구였다면 5년이 지났어도 2025.12.31.까지 "
                 "청구할 수 있었음(국세기본법 부칙 법률 제20611호 제6조제2항·제3항) — 이 도구는 그 특례의 환급액을 계산하지 않으니 기한은 refund_claim_deadline(carryforward_credit=true)로 확인")
    return text


def _total(principal: int, interest) -> int | str:
    return UNKNOWN if interest == UNKNOWN else principal + interest


def refund_claim_benefit(
    tax: str, refund_amount: int, payments: list[tuple[date, int]], due_date: date, claim_date: date, end_date: date,
    kind: str = "통상", event_date: date | None = None,
    local_refund_amount: int | None = None, local_payments: list[tuple[date, int]] | None = None,
    local_due_date: date | None = None, local_end_date: date | None = None,
) -> dict:
    need(tax in TAXES, "tax는 소득세·법인세·부가가치세 중 하나여야 합니다.")
    need(kind in ("통상", "후발적"), "kind는 통상·후발적 중 하나여야 합니다.")
    need(kind == "통상" or event_date is not None, "kind='후발적'은 event_date(사유가 발생한 것을 안 날)가 필요합니다.")
    errors.require_range(event_date is None or rate_applies("proc_deadline.claim_event", event_date), "event_date는 2016-01-01 이후만 계산합니다.")
    need(event_date is None or event_date <= claim_date, "event_date(안 날)는 경정청구일 이하여야 합니다.")
    need(claim_date <= end_date, "end_date(예상 지급결정일)는 경정청구일 이후여야 합니다.")
    errors.require_range(end_date >= FIRST_END,
         f"end_date={end_date.isoformat()} — 지급결정일 2022-01-01 이후만 계산합니다(그 전에는 경정청구 환급의 기산일 규정이 달랐음).")
    has_local = local_refund_amount is not None or local_payments or local_due_date is not None or local_end_date is not None
    need(not (tax == "부가가치세" and has_local), "부가가치세에는 뒤따르는 지방소득세가 없습니다. local_* 입력을 빼세요.")
    if has_local:
        need(local_refund_amount is not None and local_payments and local_due_date is not None,
             "지방소득세를 함께 계산하려면 local_refund_amount·local_payments·local_due_date가 모두 필요합니다.")
    local_end = local_end_date or end_date
    need(claim_date <= local_end, "local_end_date는 경정청구일 이후여야 합니다.")
    errors.require_range(local_end >= FIRST_END, "local_end_date는 2022-01-01 이후만 계산합니다.")

    for amount, paid, label in ((refund_amount, payments, "refund_amount"), (local_refund_amount, local_payments, "local_refund_amount")):
        if amount is None:
            continue
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert paid is not None  # amount가 있으면 같은 짝의 납부내역도 있음(국세는 필수 인자, 지방은 위 need)
        need(amount > 0, f"{label}는 양의 정수 원이어야 합니다.")
        need(all(x > 0 for _, x in paid), "납부액은 양의 정수 원이어야 합니다.")
        need(sum(x for _, x in paid) >= amount, f"납부액 합계가 {label}보다 적습니다.")
        need(all(d <= claim_date for d, _ in paid), "납부일은 경정청구일 이하여야 합니다.")

    근거, 주의 = [], []
    nat = national_deadline(kind, due_date, event_date)
    근거.append(nat["근거"] + ", 제5조제1항")
    국세 = {"세목": tax, **nat["결과"], "경정청구일": DL.fmt(claim_date)}
    if nat["참고"]:
        국세["기한 참고"] = nat["참고"]
    nat_ok = claim_date <= nat["기한"]
    국세["청구 가능"] = nat_ok
    합계: list = []
    if nat_ok:
        interest = RI.national_tax_refund_interest(refund_amount, payments, end_date)
        가산금 = interest["국세환급가산금"]
        국세.update({"환급 본세": refund_amount, "국세환급가산금": 가산금, "환급 합계": _total(refund_amount, 가산금),
                   "가산금 계산종료일": end_date.isoformat(), "납부별내역": interest["납부별내역"]})
        for key in ("확인 필요", "한계"):
            if key in interest:
                국세[key] = interest[key]
        합계.append(국세["환급 합계"])
        근거 += ["국세기본법 제52조제1항, 시행령 제43조의3제1항제1호·제2항 본문, 시행규칙 제19조의3", "국고금 관리법 제47조제1항"]
    else:
        five = date.fromisoformat(nat["결과"]["5년 기한"])
        국세["청구 불가 까닭"] = _refusal(claim_date, nat["기한"], nat["근거"], kind, five, tax)

    out: dict = {"국세": 국세}
    if tax != "부가가치세":
        name = LOCAL_NAME[tax]
        if not has_local:
            out["지방소득세"] = {"세목": name, "계산": "하지 않음",
                             "까닭": "지방소득세 감소액 입력이 없음 — 지방소득세는 따로 계산하는 세목이라 국세 감소액의 비율로 추정하지 않음. "
                                   "줄어드는 세액을 지방소득세 도구로 다시 계산해 local_refund_amount·local_payments·local_due_date로 넣으세요"}
        else:
            지방: dict[str, Any] = {"세목": name, "경정청구일": DL.fmt(claim_date)}
            try:
                loc = LP.refund_claim_deadline(kind="통상" if kind == "통상" else "후발적", due_date=local_due_date,
                                               known_on=event_date if kind == "후발적" else None)
            except ValueError as exc:
                지방.update({"계산": "하지 않음", "까닭": str(exc)})
                loc = None
            if loc is not None:
                r = loc["결과"]
                지방.update({k: r[k] for k in ("법정신고기한(적용)", "5년 기한", "90일 기한", "경정청구_기한") if k in r})
                if loc.get("판단"):
                    지방["기한 참고"] = [f"{x['항목']}: {x['결론']}({x['근거']})" for x in loc["판단"]]
                주의 += [x for x in loc["주의"] if "공휴일표" in x and x not in 주의]
                loc_end = date.fromisoformat(r["경정청구_기한"])
                loc_ok = claim_date <= loc_end
                지방["청구 가능"] = loc_ok
                근거.append(loc["근거"])
                if loc_ok:
                    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
                        assert local_refund_amount is not None and local_payments is not None  # has_local이면 위 need로 보장
                    li = RI.local_tax_refund_interest(local_refund_amount, local_payments, local_end)
                    가산금 = li["지방세환급가산금(10원 미만 버림)"]
                    지방.update({"환급 본세": local_refund_amount, "지방세환급가산금": 가산금,
                               "환급 합계": _total(local_refund_amount, 가산금),
                               "가산금 계산종료일": local_end.isoformat(), "납부별내역": li["납부별내역"]})
                    for key in ("확인 필요", "한계"):
                        if key in li:
                            지방[key] = li[key]
                    합계.append(지방["환급 합계"])
                    근거 += ["지방세기본법 제62조제1항, 시행령 제43조제1항제1호·제2항", "지방세기본법 제59조"]
                else:
                    loc_five = date.fromisoformat(r["5년 기한"]) if "5년 기한" in r else None
                    지방["청구 불가 까닭"] = _refusal(claim_date, loc_end, loc["근거"], kind, loc_five)
            out["지방소득세"] = 지방

    # 세목별 환급 합계(가산금은 세목별로 10원 미만 버림)를 그대로 더한다.
    out["환급 총액(본세+가산금)"] = UNKNOWN if UNKNOWN in 합계 else sum(합계)
    loc_ok = out.get("지방소득세", {}).get("청구 가능")      # 지방소득세를 계산하지 않았으면 None
    if nat_ok and loc_ok is False:
        out["판정"] = "국세는 청구 가능, 지방소득세는 경정청구 기한이 지남 — 총액은 국세분만"
    elif nat_ok:
        out["판정"] = "청구 가능 — 예상 지급결정일 기준 환급액"
    elif loc_ok:
        out["판정"] = "국세는 경정청구 기한이 지남, 지방소득세는 기한 안 — 총액은 지방소득세분만"
    else:
        out["판정"] = "청구 불가 — 경정청구 기한이 지남"

    주의 = [
        "청구 요건(신고 세액이 과다한지, 후발적 사유에 해당하는지)과 인용 여부는 판정하지 않음 — 요건은 조문 원문으로 확인",
        "가산금은 넣은 예상 지급결정일(충당이면 충당일)까지로 계산한 값 — 실제 결정일에 따라 달라짐. 세무서장·지방자치단체의 장은 청구를 받은 날부터 2개월 이내에 결정·경정하거나 이유 없음을 통지함(국세기본법 제45조의2제3항, 지방세기본법 제50조제3항)",
        "중간예납·원천징수로 낸 세액은 법정신고기한 만료일을 납부일로 넣음(시행령 제43조의3제1항제1호 단서)",
        RI.YEAR_DAYS_NOTE,
    ] + 주의
    if tax != "부가가치세":
        주의.append("지방소득세는 지방세기본법 제50조에 따라 경정청구한 것으로 계산함. 경정청구 없이 세무서 통보 자료로 환급받는 경우 "
                  "2024.12.31.까지 결정·경정한 분은 결정·경정일부터 30일이 지난 날이 기준이었음(시행령 제43조제1항제6호가목, 2025.1.1. 삭제) — 그 경우는 계산하지 않음")
        if tax == "법인세":
            주의.append("납세지·지방자치단체별 안분세액 오류를 고치는 경정청구로 생긴 환급에는 지방세환급가산금을 지급하지 않음(지방세법 제103조의24제4항) — 해당 여부는 판정하지 않음")
    if nat["표_밖_연도"]:
        note = DL.outside_note(nat["표_밖_연도"])
        if note not in 주의:
            주의.append(note)
    out["근거"] = list(dict.fromkeys(근거))
    out["주의"] = 주의
    return out
