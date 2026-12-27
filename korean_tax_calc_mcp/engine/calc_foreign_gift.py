"""국외 증여에 대한 증여세 과세특례 — 거주자가 비거주자에게 국외 재산을 증여하면 증여자가 낸다(국제조세조정에 관한 법률 제35조).

대조한 원문(법제처, 2026-12-26 조회 — 검토용 원문은 인증값을 가려 저장):
- 국제조세조정에 관한 법률 제35조: 2021.1.1.·2022.1.1.·2023.1.1. 시행본(세 판의 제35조 본문이 글자까지 같음, ⑥ '제53조부터 제58조까지'), 2026.1.2. 시행본(⑥ '제53조, 제54조부터 제58조까지' <개정 2023.12.31>
  — 혼인·출산 증여재산공제 제53조의2는 준용하지 않음). 2027.1.1. 시행본도 같음(법률 제22146호 대조 — verified2027).
- 같은 법 시행령 제72조(외국납부세액공제): 2021.2.17. 시행본, 2026.2.27. 시행본 — ② 공제한도 계산식은 두 시행본이 같고 ②에 개정 표시 없음
  (2022.2.15. 개정은 ①의 '가산세 및 가산금' → '가산세', ⑤ 2개월 → 3개월). 제71조(시가 산정)는 2026.2.27. 시행본만 — 평가는 호출자라 계산에 쓰지 않음.
- 2021.1.1.~2.16. 증여분의 외국납부세액공제는 시행령 제72조(2021.2.17. 시행) 전이라 그때 시행령을 대조하지 않아 계산하지 않음(공제 전 세액은 계산).
계산은 기존 증여세 엔진(calc_inhgift.gift_tax)을 그대로 쓴다 — ⑥이 상증법 제47조(합산)·제53조(증여재산공제)·제54조~제58조(공제·세율·할증·납부세액공제)·
제68조(신고기한)·제69조②(신고세액공제)를 준용하기 때문.
"""
from __future__ import annotations

from datetime import date
from fractions import Fraction
import math

from .rate_table import rate_bounds, select_rate
from . import calc_inhgift as IG
from . import calc_deadline as DL
from . import rounding as RD
from . import verified2027 as V27
from .errors import input_error as _err

_START, _LAST = rate_bounds("intl_transfer.foreign_gift")          # 법률 제17651호(2020.12.22. 전부개정) 부칙 제1조: 2021.1.1. 시행 — 그 전 증여는 구 제21조(대조 전)
_RYEONG72 = rate_bounds("intl_transfer.gift_credit")[0]      # 대조한 시행령 제72조 시행본 중 가장 이른 것 — 그 전 증여분의 외국납부세액공제는 확인 필요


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


def foreign_gift_tax(gift_date, gift_value, relation="기타", exempt=False, recipient_minor=False, generation_skip=False,
                     prior_gifts_same_donor=0, prior_gift_tax_paid=0, prior_tax_base_same_donor=None, prior_deduction_same_donor=None,
                     assumed_debt=0, appraisal_fee=0, foreign_tax_paid=0, foreign_tax_base=None, filed=True) -> dict:
    try:
        d = date.fromisoformat(str(gift_date)[:10])
    except ValueError:
        return _err(f"gift_date={gift_date!r} — 증여일 YYYY-MM-DD")
    if d < _START:
        return _err(f"gift_date={gift_date} — 2021.1.1. 전 증여분은 계산하지 않음: 구 국제조세조정에 관한 법률 제21조가 적용되는데 "
                    "이 도구는 대조 전 — 확인 필요"
                    "(korean-tax-mcp law_article(as_of=증여일)로 그날 조문)")
    if d > _LAST:
        return _err(f"gift_date={gift_date} — 2028.1.1. 이후 증여분은 대조 전")
    if foreign_tax_paid and d < _RYEONG72:
        return _err(f"gift_date={gift_date} — 2021.1.1.~2.16. 증여분의 외국납부세액공제는 시행령 제72조(2021.2.17. 시행) 전 시행령이 적용되는데 대조 전 — 확인 필요. "
                    "외국 납부세액 없이(foreign_tax_paid=0) 부르면 공제 전 세액은 계산함")
    if foreign_tax_paid and not foreign_tax_base:
        return _err("foreign_tax_paid를 넣으면 foreign_tax_base(외국 법령에 따른 증여세 과세표준, 원화 환산, 0보다 큰 값)도 넣어야 함 — 공제한도 = 산출세액 × 외국 과세표준 ÷ 국내 과세표준(시행령 제72조②)")
    last = DL.month_end_plus(d, 3)
    due = DL.roll(last)["날짜"]
    근거 = [["국제조세조정에 관한 법률", "제35조", "②~⑥", "국외 증여에 대한 증여세 과세특례"]]
    if exempt:
        return {"결과": {"납세의무": "면제", "납부할세액": 0, "신고기한": None},
                "판단": {"면제": {"결론": "수증자가 증여자의 특수관계인이 아니고 외국 법령에 따라 증여세(실질적으로 같은 성질의 조세 포함)가 부과된 경우(세액을 면제받은 경우 포함) — 납부의무 면제",
                               "근거": "국제조세조정에 관한 법률 제35조제3항(요건 판정은 호출자 — korean-tax-mcp)"}},
                "근거": 근거, "한계": ["면제 요건(특수관계·외국 증여세 부과)은 입력값 exempt — 판정하지 않음"]}
    kw = dict(recipient_minor=recipient_minor, generation_skip=generation_skip, prior_gifts_same_donor=prior_gifts_same_donor,
              prior_gift_tax_paid=prior_gift_tax_paid, prior_tax_base_same_donor=prior_tax_base_same_donor,
              prior_deduction_same_donor=prior_deduction_same_donor, assumed_debt=assumed_debt, appraisal_fee=appraisal_fee, filed=filed)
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
    return {"결과": 결과, "판단": 판단, "근거": 근거,
            "한계": ["gift_value는 국외 재산의 시가(시행령 제71조: 증여일 전후 6개월 매매·감정·보상가액, 어려우면 상증법 제61조~제65조 준용)를 원화로 환산한 값 — 평가·환산은 호출자",
                    "외국 납부세액·외국 과세표준의 원화 환산(시행령 제72조③: 과세표준은 증여일 기준환율·재정환율, 납부세액은 재정경제부령)은 호출자",
                    "면제 요건(제35조③)·거주자 판정·국외 재산 여부·사인증여 여부는 판정하지 않음(korean-tax-mcp)",
                    "원 미만: 공제한도는 원 미만 버림, 나머지는 기존 증여세 계산과 같음. 국고에 낼 때 10원 미만 끝수 버림 — " + RD.ROUNDING_BASIS]}
