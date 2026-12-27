"""국외 증여에 대한 증여세 과세특례 — 거주자가 비거주자에게 국외 재산을 증여하면 증여자가 낸다(국제조세조정에 관한 법률 제35조).

대조한 원문(법제처, 2026-12-26 조회 — 검토용 원문은 인증값을 가려 저장):
- 국제조세조정에 관한 법률 제35조: 2021.1.1.·2022.1.1.·2023.1.1. 시행본(세 판의 제35조 본문이 글자까지 같음, ⑥ '제53조부터 제58조까지'), 2026.1.2. 시행본(⑥ '제53조, 제54조부터 제58조까지' <개정 2023.12.31>
  — 혼인·출산 증여재산공제 제53조의2는 준용하지 않음). 2027.1.1. 시행본도 같음(법률 제22146호 대조 — verified2027).
- 같은 법 시행령 제72조(외국납부세액공제): 2021.2.17. 시행본, 2026.2.27. 시행본 — ② 공제한도 계산식은 두 시행본이 같고 ②에 개정 표시 없음
  (2022.2.15. 개정은 ①의 '가산세 및 가산금' → '가산세', ⑤ 2개월 → 3개월). 제71조(시가 산정)는 2026.2.27. 시행본만 — 평가는 호출자라 계산에 쓰지 않음.
- 구법 제21조와 구 시행령 제38조·제38조의2를 증여일로 선택한다. 2021.1.1.~2.16.에는 두 시행령의 공제한도가 같다.
계산은 기존 증여세 엔진(calc_inhgift.gift_tax)을 그대로 쓴다 — ⑥이 상증법 제47조(합산)·제53조(증여재산공제)·제54조~제58조(공제·세율·할증·납부세액공제)·
제68조(신고기한)·제69조②(신고세액공제)를 준용하기 때문.
"""
from __future__ import annotations

from datetime import date
from fractions import Fraction
from typing import Any
import math

from . import errors
from .rate_table import rate_bounds, select_rate
from . import calc_inhgift as IG
from . import calc_deadline as DL
from . import rounding as RD
from . import verified2027 as V27
from .errors import input_error as _err

_START, _LAST = rate_bounds("intl_transfer.foreign_gift")
_OLD_START = rate_bounds("intl_transfer.old_foreign_gift")[0]
_RYEONG72 = rate_bounds("intl_transfer.gift_credit")[0]
_TRANSITION = ("구 시행령 제38조의2②와 신 시행령 제72조② 대조. 두 시행령의 한도 식이 같아 어느 쪽을 적용해도 같은 금액. "
               "대통령령 제31448호 부칙 제3조는 과세연도, 제15조는 소득세·법인세에 관한 규정이어서 증여일에 적용할 시행령은 확인 필요")


def _floor(x) -> int:
    return math.floor(x)


def _one(d, gift_value, relation, resident_deduction, kw, foreign_tax_paid, foreign_tax_base):
    """증여재산공제를 적용하는지(resident_deduction)에 따른 한 갈래 계산."""
    kw = dict(kw)
    if not resident_deduction and kw.get("prior_gifts_same_donor"):
        kw["prior_deduction_same_donor"] = 0      # 공제 미적용 갈래 — 사전증여에서도 공제가 없었던 것으로
    base_kw = dict(gift_date=d.isoformat(), gift_value=gift_value, relation=relation, recipient_resident=resident_deduction, **kw)
    r0 = IG.gift_tax(**base_kw)
    if "error" in r0:
        return r0, None
    g = r0["결과"]
    과표, 산출 = g["과세표준"], g["산출세액"]
    한도 = 공제 = 0
    if foreign_tax_paid:
        한도 = min(산출, _floor(Fraction(산출) * Fraction(foreign_tax_base) / 과표)) if 과표 else 0
        공제 = min(foreign_tax_paid, 한도, max(0, 산출 + g["할증세액"] - g["기납부세액공제"]))
    r = IG.gift_tax(**base_kw, other_credits=공제) if 공제 else r0
    if "error" in r:
        return r, None
    g = r["결과"]
    out = {"과세표준": g["과세표준"], "증여재산공제": g["증여재산공제"], "감정평가수수료": g["감정평가수수료"], "산출세액": g["산출세액"],
           "할증세액": g["할증세액"], "기납부세액공제": g["기납부세액공제"], "외국납부세액공제_한도": 한도, "외국납부세액공제": 공제,
           "신고세액공제": g["신고세액공제"], "납부할세액": g["납부할세액"]}
    if g["납부할세액"]:
        out[RD.PAY_KEY] = RD.pay_amount(g["납부할세액"])
    return r, out


def _old_gift(d, row, gift_value, relation, exempt, domestic_gift_tax, kw, paid, foreign_base):
    rule = row.value
    basis = [["국제조세조정에 관한 법률", "제21조", "", row.source],
             ["국제조세조정에 관한 법률 시행령", "제38조", "", "국외 증여재산의 시가 산정"]]
    exception = rule["excluded_property"]
    exemption = ("수증자가 특수관계인이 아니고 외국 증여세가 부과된 경우(세액 면제 포함)" if rule["unrelated_required"]
                 else "특수관계 여부와 관계없이 상증법 또는 외국 법령에 따라 증여세가 부과된 경우(세액 면제 포함)")
    judgment = {"납세의무": {"결론": "거주자가 비거주자에게 국외 재산을 증여하면 증여자가 납부. 사인증여 제외", "근거": row.source},
                "면제": {"결론": exemption, "근거": "구 국조법 제21조제1항 단서"},
                "시가": {"결론": "재산 소재국에서 증여 당시 현황을 반영한 시가를 원화로 입력", "근거": rule["valuation"] + ", 구 시행령 제38조"},
                "준용": {"결론": "상속세 및 증여세법 " + rule["references"], "근거": rule["incorporation"]}}
    if exception:
        judgment["제외재산"] = {"결론": f"상증법 {exception}에 따른 재산 중 국외에 있는 재산은 제외", "근거": row.source}
    if exception and domestic_gift_tax:
        result = {"납세의무": "특례 대상 아님", "납부할세액": 0, "신고기한": None}
        return {"결과": result, "판단": judgment, "근거": basis, "한계": ["상증법에 따른 별도 납세의무는 이 금액에 포함하지 않음"]}
    if exempt:
        return {"결과": {"납세의무": "면제", "납부할세액": 0, "신고기한": None},
                "판단": judgment, "근거": basis, "한계": ["제21조 특례에 따른 납부세액"]}
    due = DL.month_end_plus(d, 3)
    result = {"납세의무": "있음(증여자)", "신고기한": DL.roll(due)["날짜"].isoformat()}
    limits = ["증여 당시의 시가 평가·원화 환산과 면제 요건에 해당하는 사실은 호출자 확인 필요"]
    if note := DL.outside_note_for(due):
        limits.append(note)
    issues = []
    domestic = select_rate("intl_transfer.old_gift_domestic", d)
    credit_rule = select_rate("intl_transfer.old_gift_credit", d)
    credit_pending = None
    if domestic:
        kw = dict(kw, _offshore_rules=domestic.value)
        edition = select_rate("intl_transfer.old_gift_edition", d)
        basis.append(["상속세 및 증여세법", "제26·47·53·55~58·68조, 제69조②", "", f"{edition.value}, {edition.source}"])
        # 종전 단일 납부세액 칸은 유지하고, 계산한 금액은 제53조 적용·미적용 칸에 각각 싣는다.
        result["납부할세액"] = None
        limits.append("상증법 제53조를 적용한 경우와 미적용한 경우의 납부할세액은 각 갈래에 표시")
        # 감정평가수수료: 2014~2015 시행령 제46조의2가 제20조의3을 준용하고, 한도(1호·3호 500만원, 2호 1천만원)는 2016 이후와 같다.
        if kw["appraisal_fee"] > 0:
            basis.append(["상속세 및 증여세법 시행령", "제46조의2, 제20조의3①·③", "",
                          "증여재산 감정평가수수료 — 감정평가(1호·3호) 500만원, 비상장주식 신용평가(2호) 기관·법인별 1천만원 한도"])
            limits.append("감정평가법인 평가 수수료(1호)는 그 평가가액으로 신고·납부한 경우에만 공제(시행령 제20조의3②, 제46조의2 준용) — "
                          "appraisal_fee에는 그 경우의 수수료만 입력")
            if select_rate("intl_transfer.old_gift_fee_item3", d) is None:
                limits.append("증여일이 2014.2.21. 전 — 당시 시행령 제20조의3①에는 유형재산 감정수수료(3호)가 없음. "
                              "appraisal_fee에는 감정평가법인 평가 수수료(1호)만 넣음")
        if kw["generation_skip"]:
            limits.append("제57조 단서의 최근친 사망 예외에 해당하면 세대생략 할증을 적용하지 않음(generation_skip=false)")
        if kw["assumed_debt"]:
            limits.append("제47조③에 따라 배우자·직계존비속 간에는 객관적으로 인정되는 인수채무를 입력")
    if rule["foreign_credit"]:
        judgment["외국납부세액공제"] = {"결론": "실제 외국에 납부한 세액을 한도 내 공제(가산세·가산금 제외)", "근거": "구 국조법 제21조제3항"}
        if not credit_rule:
            transition = ("제38조의2 신설 전(MST 151405에는 제38조 다음이 제39조, MST 168111에서 신설). "
                          "대통령령 제26078호 부칙 제1조는 공포일 시행, 제2조는 2015.1.1. 이후 개시 과세연도, "
                          "제3조는 제38조②에 따른 평가에 관한 적용례. 시행 전 증여에 제38조의2를 적용하는지는 확인 필요")
            basis.append(["국제조세조정에 관한 법률 시행령", "부칙 제26078호", "제1~3조", transition])
            judgment["외국납부세액공제"] = {"결론": "실제 외국에 납부한 세액에 대한 법률상 공제. 시행 전 증여의 한도 적용은 확인 필요",
                                     "근거": "구 국조법 제21조제3항. " + transition}
            if paid:
                credit_pending = transition
        elif paid:
            basis.append(["국제조세조정에 관한 법률 시행령", "제38조의2", "①~③", "외국납부세액공제·한도·환산"])
            judgment["외국납부세액공제"]["결론"] += ". 한도는 산출세액 × min(1, 외국 과세표준 ÷ 국내 과세표준)"
            if domestic:
                basis[-1][-1] += " (2015.2.3. 시행본 MST 168111)"
            if not foreign_base:
                message = "foreign_tax_paid를 넣으면 foreign_tax_base(외국 과세표준, 원화로 0보다 큰 값)도 넣어야 함 — 구 시행령 제38조의2제2항"
                if not domestic:
                    return _err(message)
                credit_pending = message
            if kw["generation_skip"]:
                limits.append("한도의 산출세액에 세대생략 할증을 포함할지는 확인 필요. 할증 전 금액으로 계산")
    if credit_pending:
        issues.append(credit_pending)
    amounts = []
    for resident in (True, False):
        r, amounts_for_case = _one(d, gift_value, relation, resident, kw, 0 if credit_pending else paid, foreign_base)
        if amounts_for_case is None:
            return r
        if resident:
            for key, value in r["판단"].items():
                if key not in ("증여재산공제_한도", "남은_공제한도"):
                    judgment.setdefault(key, value)
        if credit_pending and paid and amounts_for_case["산출세액"] != 0:
            amounts_for_case["외국납부세액공제_한도"] = amounts_for_case["외국납부세액공제"] = None
            if amounts_for_case["납부할세액"]:
                amounts_for_case["납부할세액"] = None
            if amounts_for_case["신고세액공제"]:
                amounts_for_case["신고세액공제"] = None
        if amounts_for_case["납부할세액"] is None:
            amounts_for_case.pop(RD.PAY_KEY, None)
        amounts.append(amounts_for_case)
    a, b = amounts
    result.update(두_결과=a != b, 증여재산공제_적용=a, 증여재산공제_미적용=b)
    judgment["증여재산공제"] = {"결론": "비거주자 수증자에게 제53조 공제를 적용하는지는 해석 확인 필요. 적용·미적용 금액을 함께 표시",
                         "근거": rule["incorporation"] + ", 상증법 제53조"}
    if domestic and not issues:
        issues.append("상증법 제53조의 비거주자 준용 여부는 해석 확인 필요. 납부할세액은 두 갈래에 표시" if a != b else
                      "상증법 제53조의 증여재산공제 적용·미적용 금액이 같음")
    return {"결과": result, "판단": judgment, "근거": basis, "한계": limits, "문제": issues or [limits[0]]}


# 국외 증여와 같은 증여자·같은 수증자의 국내 재산 증여의 제47조② 합산 — 국세청 해석(구 국조법 제21조 때).
# 원문: tests/fixtures/law_records/offshore/nts_*.txt. 국외 증여끼리 이어지는 경우는 받은 해석이 없다.
_AGG_TAXED = ("같은 증여자가 같은 수증자에게: 국외 증여세를 납부한 뒤 국내 재산을 증여하면 합산(법규재산2013-187), "
              "국내 재산 증여 뒤 국외 재산을 증여하면 합산(서면-2020-상속증여-1044). 국외 증여끼리 이어지는 경우는 받은 해석 없음",
              "법규재산2013-187(2013.8.23.), 서면-2020-상속증여-1044(2020.11.30.) — 구 국조법 제21조에 대한 해석")
_AGG_EXEMPT = ("국외 재산에 외국 법령으로 증여세가 부과돼 면제된 경우, 같은 증여자가 같은 수증자에게 뒤에 하는 국내 재산 증여에 "
               "제47조②로 합산하지 않음",
               "사전-2014-법령해석재산-20870(2015.1.14.) — 구 국조법 제21조에 대한 해석")


def foreign_gift_tax(gift_date, gift_value, relation="기타", exempt=False, recipient_minor=False, generation_skip=False,
                     prior_gifts_same_donor=0, prior_gift_tax_paid=0, prior_tax_base_same_donor=None, prior_deduction_same_donor=None,
                     assumed_debt=0, appraisal_fee=0, foreign_tax_paid=0, foreign_tax_base=None, filed=True,
                     related_party=None, foreign_tax_assessed=None, domestic_gift_tax=False) -> dict:
    """국외 증여 증여세. 계산은 _foreign_gift_tax, 여기서는 국내 재산 증여와의 합산 해석을 판단에 붙인다."""
    out = _foreign_gift_tax(gift_date, gift_value, relation, exempt, recipient_minor, generation_skip, prior_gifts_same_donor,
                            prior_gift_tax_paid, prior_tax_base_same_donor, prior_deduction_same_donor, assumed_debt, appraisal_fee,
                            foreign_tax_paid, foreign_tax_base, filed, related_party, foreign_tax_assessed, domestic_gift_tax)
    if "error" in out or not isinstance(out.get("판단"), dict):
        return out
    duty = out["결과"].get("납세의무")
    old = select_rate("intl_transfer.old_foreign_gift", date.fromisoformat(str(gift_date)[:10])) is not None
    tag = "" if old else "(구 국조법 제21조 때의 해석 — 제35조 판에 대한 해석은 받지 않음) "
    if duty == "있음(증여자)":
        note = {"결론": tag + _AGG_TAXED[0], "근거": _AGG_TAXED[1]}
        if prior_gifts_same_donor:
            out.setdefault("한계", []).append("prior_gifts_same_donor에 같은 증여자에게 받은 국내 재산 증여를 넣음(서면-2020-상속증여-1044). "
                                            "앞선 국외 증여를 넣을지는 받은 해석 없음 — 호출자 판단")
    elif duty == "면제":
        foreign_assessed = foreign_tax_assessed is True or bool(foreign_tax_paid)
        if domestic_gift_tax and not foreign_assessed:
            note = {"결론": "상증법에 따른 증여세 부과로 면제된 경우의 합산은 받은 해석 없음", "근거": "구 국조법 제21조제1항 단서"}
        else:
            cond = "" if foreign_assessed else "(외국 증여세 부과가 면제 사유인 경우) "
            note = {"결론": tag + cond + _AGG_EXEMPT[0], "근거": _AGG_EXEMPT[1] + ("" if foreign_assessed else ". 면제 사유는 입력 exempt를 따름")}
    else:
        return out
    out["판단"]["다른 증여와 합산"] = note
    return out


def _foreign_gift_tax(gift_date, gift_value, relation="기타", exempt=False, recipient_minor=False, generation_skip=False,
                      prior_gifts_same_donor=0, prior_gift_tax_paid=0, prior_tax_base_same_donor=None, prior_deduction_same_donor=None,
                      assumed_debt=0, appraisal_fee=0, foreign_tax_paid=0, foreign_tax_base=None, filed=True,
                      related_party=None, foreign_tax_assessed=None, domestic_gift_tax=False) -> dict:
    try:
        d = date.fromisoformat(str(gift_date)[:10])
    except ValueError:
        return _err(f"gift_date={gift_date!r} — 증여일 YYYY-MM-DD")
    if d < _OLD_START:
        return _err(f"gift_date={gift_date} — 2014.1.1. 전 증여분은 계산하지 않음: 구 국제조세조정에 관한 법률 제21조가 적용되는데 "
                    "이 도구는 대조 전 — 확인 필요"
                    "(korean-tax-mcp law_article(as_of=증여일)로 그날 조문)", kind=errors.OUT_OF_RANGE)
    if d > _LAST:
        return _err(f"gift_date={gift_date} — 2028.1.1. 이후 증여분은 대조 전", kind=errors.OUT_OF_RANGE)
    kw = dict(recipient_minor=recipient_minor, generation_skip=generation_skip, prior_gifts_same_donor=prior_gifts_same_donor,
              prior_gift_tax_paid=prior_gift_tax_paid, prior_tax_base_same_donor=prior_tax_base_same_donor,
              prior_deduction_same_donor=prior_deduction_same_donor, assumed_debt=assumed_debt, appraisal_fee=appraisal_fee, filed=filed)
    old = select_rate("intl_transfer.old_foreign_gift", d)
    if foreign_tax_assessed is False and foreign_tax_paid:
        return _err("foreign_tax_assessed=false와 실제 외국 증여세 납부액을 함께 입력할 수 없음")
    assessed = bool(foreign_tax_paid) if foreign_tax_assessed is None else foreign_tax_assessed
    needs_unrelated = old is None or old.value["unrelated_required"]
    if exempt and foreign_tax_assessed is False and (needs_unrelated or not domestic_gift_tax):
        return _err("입력한 외국 증여세 미부과 사실과 면제 판정(exempt=true)이 일치하지 않음")
    if not needs_unrelated:
        exempt = exempt or assessed or domestic_gift_tax
    elif related_party is not None:
        if exempt and related_party:
            return _err("특수관계인(related_party=true)은 납부의무 면제(exempt=true) 대상이 아님")
        exempt = exempt or (not related_party and assessed)
    if old:
        return _old_gift(d, old, gift_value, relation, exempt, domestic_gift_tax, kw, foreign_tax_paid, foreign_tax_base)
    if foreign_tax_paid and not foreign_tax_base and not (d < _RYEONG72 and exempt):
        return _err("foreign_tax_paid를 넣으면 foreign_tax_base(외국 법령에 따른 증여세 과세표준, 원화 환산, 0보다 큰 값)도 넣어야 함 — 공제한도 = 산출세액 × 외국 과세표준 ÷ 국내 과세표준(시행령 제72조②)")
    last = DL.month_end_plus(d, 3)
    due = DL.roll(last)["날짜"]
    근거 = [["국제조세조정에 관한 법률", "제35조", "②~⑥", "국외 증여에 대한 증여세 과세특례"]]
    if exempt:
        return {"결과": {"납세의무": "면제", "납부할세액": 0, "신고기한": None},
                "판단": {"면제": {"결론": "수증자가 증여자의 특수관계인이 아니고 외국 법령에 따라 증여세(실질적으로 같은 성질의 조세 포함)가 부과된 경우(세액을 면제받은 경우 포함) — 납부의무 면제",
                               "근거": "국제조세조정에 관한 법률 제35조제3항(요건 판정은 호출자 — korean-tax-mcp)"}},
                "근거": 근거, "한계": ["면제 요건(특수관계·외국 증여세 부과)은 입력값 exempt — 판정하지 않음"]}
    rA, a = _one(d, gift_value, relation, True, kw, foreign_tax_paid, foreign_tax_base)
    if a is None:
        return rA
    rB, b = _one(d, gift_value, relation, False, kw, foreign_tax_paid, foreign_tax_base)
    if b is None:
        return rB
    같음 = a == b
    판단 = {k: v for k, v in rA["판단"].items() if k not in ("증여재산공제_한도", "남은_공제한도", "2027년_적용_규정")}
    판단 |= {
        "납세의무": {"결론": "거주자가 비거주자에게 국외에 있는 재산을 증여 — 증여자가 증여세 납부(사인증여 제외)",
                  "근거": "국제조세조정에 관한 법률 제35조제2항"},
        "증여재산공제": {"결론": ("관계상 증여재산공제가 없어 두 갈래가 같음" if 같음 else
                            "두 결과 — ⑥이 상증법 제53조(증여재산공제)를 준용하지만 제53조는 '거주자가' 증여받는 경우의 공제라, 수증자가 비거주자인 이 특례에 "
                            "공제가 들어가는지 문언으로 갈리지 않음. 해석(서면질의)으로 확인 — 공제 적용·미적용 두 결과를 함께 적음"),
                    "근거": "국제조세조정에 관한 법률 제35조제6항, 상속세 및 증여세법 제53조"},
        "혼인출산공제": {"결론": ("혼인·출산 증여재산공제(상증법 제53조의2)는 준용하지 않음(제35조⑥ <개정 2023.12.31> 시행본의 '제53조, 제54조부터 제58조까지')"
                             if select_rate("intl_transfer.gift_marriage", d.year) is not None else
                             "혼인·출산 증여재산공제 없음 — 그때 제35조⑥은 '제53조부터 제58조까지'를 준용했고, 상증법 제53조의2는 2024.1.1. 이후 증여분부터 있음"),
                     "근거": "국제조세조정에 관한 법률 제35조제6항"},
        "신고기한": {"결론": f"증여일이 속하는 달의 말일부터 3개월 — {last.isoformat()}" + (f"(공휴일·토요일·일요일이라 {due.isoformat()})" if due != last else "")
                         + (f". {DL.outside_note_for(last)}" if DL.outside_note_for(last) else ""),
                 "근거": "국제조세조정에 관한 법률 제35조제6항 → 상속세 및 증여세법 제68조제1항, 국세기본법 제5조"},
    }
    if foreign_tax_paid:
        판단["외국납부세액공제"] = {"결론": f"외국 납부 증여세 {foreign_tax_paid:,}원 — 한도 = 산출세액 × 외국 과세표준 {foreign_tax_base:,} ÷ 국내 과세표준(산출세액 넘지 않음), "
                                   "가산세 제외, 외국정부(지방자치단체 포함)에 실제 낸 세액과 그 부가세액. 사전증여를 합산하면 분모는 합산 뒤 과세표준. "
                                   "신고세액공제는 이 공제를 뺀 금액에 곱함(상증법 제69조제2항제2호 '다른 법률에 따라 산출세액에서 공제되는 금액')",
                             "근거": "국제조세조정에 관한 법률 제35조제5항, 시행령 제72조①②"}
        if generation_skip and (a["할증세액"] or b["할증세액"]):
            판단["외국납부세액공제"]["결론"] += (". 한도의 '증여세 산출세액'에 세대생략 할증(제57조)을 넣는지는 문언이 갈리지 않아 할증 전 산출세액(제56조)으로 셈 — "
                                         f"할증을 넣으면 한도가 늘 수 있음(확인 필요)")
    if d.year == 2027:
        판단["2027년_적용_규정"] = {"결론": "; ".join([V27.same("국제조세조정에 관한 법률", "제35조"),
                                                    V27.no_pending("국제조세조정에 관한 법률 시행령", "제71조·제72조"),
                                                    "아래 상증법 조문 중 제53조의2는 이 특례에 준용하지 않음",
                                                    rA["판단"]["2027년_적용_규정"]["결론"]]),
                              "근거": "2027.1.1. 시행 개정 법률과 대조"}
    결과 = {"납세의무": "있음(증여자)", "신고기한": due.isoformat(), "두_결과": not 같음,
            "증여재산공제_적용": a, "증여재산공제_미적용": b}
    근거 += [["국제조세조정에 관한 법률 시행령", "제71조", "", "국외 증여재산의 시가 산정"], ["상속세 및 증여세법", "제53조~제58조·제68조·제69조②", "", "준용"]]
    if foreign_tax_paid:
        근거.append(["국제조세조정에 관한 법률 시행령", "제72조", "①②", "외국납부세액공제·한도"])
    out: dict[str, Any] = {"결과": 결과, "판단": 판단, "근거": 근거,
            "한계": ["gift_value는 국외 재산의 시가(시행령 제71조: 증여일 전후 6개월 매매·감정·보상가액, 어려우면 상증법 제61조~제65조 준용)를 원화로 환산한 값 — 평가·환산은 호출자",
                    "외국 납부세액·외국 과세표준의 원화 환산(시행령 제72조③: 과세표준은 증여일 기준환율·재정환율, 납부세액은 재정경제부령)은 호출자",
                    "면제 요건(제35조③)·거주자 판정·국외 재산 여부·사인증여 여부는 판정하지 않음(korean-tax-mcp)",
                    "원 미만: 공제한도는 원 미만 버림, 나머지는 기존 증여세 계산과 같음. 국고에 낼 때 10원 미만 끝수 버림 — " + RD.ROUNDING_BASIS]}
    if foreign_tax_paid and d < _RYEONG72:
        out["한계"][1] = "외국 과세표준은 증여일 기준환율·재정환율, 납부세액은 기획재정부령에 따라 원화 환산한 값을 입력(구 제38조의2③·신 제72조③)"
        판단["외국납부세액공제"]["근거"] = "국조법 제35조제5항. " + _TRANSITION
        근거.append(["국제조세조정에 관한 법률 시행령", "구 제38조의2·신 제72조", "②", _TRANSITION])
        out["문제"] = [_TRANSITION]
    return out
