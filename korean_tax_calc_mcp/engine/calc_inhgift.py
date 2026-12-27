"""상속세·증여세 계산 (2016~2026 상속개시일·증여일 기준) — 손계산·조문 대조. 작성 Mia(윤승미)"""
# 2027년 상속개시·증여분도 계산한다 — 2026.12.22. 공포 개정(법률 제22150호)과 조 단위로 대조한 기록(verified2027)을 판단에 붙인다.
import math
from datetime import date
from typing import Literal

from .. import vocab
from .exact import floor_won as _floor, tier
from .inputs import parse_named_date
from .rate_table import rate_applies, rate_bounds, rate_row_from_first
from . import verified2027 as V27

M = 1_000_000

# ── 2027년분 대조 기록 ─────────────────────────────────────────────────────────
# 2026.12.22. 공포 상속세 및 증여세법 개정(법률 제22150호)의 2027.1.1. 시행분은 제4조의2·제5조·제18조의2제10항·제39조·제39조의2·
# 제45조의3~제45조의5·제46조·제48조·제52조의2·제60조·제63조·제65조·제83조·제84조만 바꾼다. 과세가액·공제·세율·신고세액공제 조문은 그대로.
# 2027.7.1. 시행분(제18조의2 가업상속공제·제72조의2·제87조·별표)과 2028.1.1. 시행분(제67조~제69조 등)은 부칙 적용례가 따로 있다.
_2027_상속 = {
    "결론": "; ".join([
        V27.same("상속세 및 증여세법", "제13조~제15조·제18조·제19조~제24조·제25조~제27조·제29조·제67조·제69조"),
        V27.no_pending("상속세 및 증여세법 시행령"),
        "가업상속공제(제18조의2)는 2027.7.1. 이후 상속개시분부터 개정 규정 적용(법률 제22150호 부칙 제1조제1호·제2조제2항) — "
        "가업·영농상속공제는 입력값이므로 그 규정으로 계산한 금액을 넣는다",
    ]) + ". " + V27.LIMIT,
    "근거": f"법제처 국가법령정보 시행본 대조(대조일 {V27.VERIFIED_ON_TEXT})"}
_2027_증여 = {
    "결론": "; ".join([
        V27.same("상속세 및 증여세법", "제47조·제53조·제53조의2·제55조~제59조·제68조·제69조"),
        V27.no_pending("상속세 및 증여세법 시행령"),
        "제68조(신고)·제69조(신고세액공제) 개정은 2028.1.1. 이후 증여분부터(법률 제22150호 부칙 제11조·제12조)",
    ]) + ". " + V27.LIMIT,
    "근거": f"법제처 국가법령정보 시행본 대조(대조일 {V27.VERIFIED_ON_TEXT})"}


def _won(x):
    return int(math.floor(x))


def _parse_legal_share(s):
    """'분자/분모' 또는 0 초과 1 이하 소수 → (분자, 분모)."""
    from fractions import Fraction
    if isinstance(s, str):
        parts = s.split("/")
        if len(parts) != 2:
            raise ValueError("spouse.legal_share는 '3/5' 같은 분수 문자열 또는 0 초과 1 이하 소수")
        num, den = int(parts[0]), int(parts[1])
        if den <= 0 or num <= 0 or num > den:
            raise ValueError("spouse.legal_share는 '3/5' 같은 분수 문자열 또는 0 초과 1 이하 소수")
        return num, den
    # 숫자(소수)
    x = float(s)
    if x <= 0 or x > 1:
        raise ValueError("spouse.legal_share는 '3/5' 같은 분수 문자열 또는 0 초과 1 이하 소수")
    f = Fraction(x).limit_denominator(100)
    return f.numerator, f.denominator


def _rate_table():
    """상속세·증여세 공통 세율표(법 제26조 준용). 2016.9.1. 현재 시행본과 2026.1.2. 시행본의 표가 같아 year로 나누지 않는다(법제처 대조 2026-11-15)."""
    return [(100 * M, 0.10), (500 * M, 0.20), (1_000 * M, 0.30), (3_000 * M, 0.40), (None, 0.50)]


def _tier(amount, tiers):
    """누진세액 — 세율을 분수로 곱해(10% → 1/10) 부동소수 절사 오차 없이 원 미만 버림(exact.tier)."""
    return _floor(tier(amount, tiers))


def _calc_tax(amount, year):
    return _tier(amount, _rate_table())


def _장례비용(funeral_cost, enshrinement_cost):
    """영 제9조②: clamp(funeral_cost, 500만, 1,000만) + min(enshrinement_cost, 500만)."""
    voc = vocab.rule("상속_장례비용", 2025)  # 연도별 변동 없음
    lower, upper, enshr = voc["하한"], voc["상한"], voc["봉안"]
    return _won(max(lower, min(funeral_cost, upper))) + _won(min(enshrinement_cost, enshr))


def _인적공제(year, children, minors, seniors, disabled, sole_spouse_heir, filed):
    """기초공제 + 그밖의인적공제 + 일괄공제 선택. filed = 제21조제1항 단서의 '신고'가 있는지(기한내 신고, 2020.1.1. 이후 기한후신고 포함)."""
    voc = vocab.rule("상속세_인적공제", year)
    기초 = voc["기초공제"]  # 2억
    자녀 = voc["자녀공제"]  # 5천만
    미성년 = voc["미성년공제"]  # 1천만
    연로 = voc["연로공제"]  # 5천만
    장애 = voc["장애공제"]  # 1천만
    일괄 = voc["일괄공제"]  # 5억

    연수_끝수 = voc.get("연수_끝수", "올림")

    # 그밖의인적공제
    other = children * 자녀
    for m in minors:
        if 연수_끝수 == "버림":
            y = int(m) if m >= 1 else 1  # 1 미만이면 1
        else:
            y = math.ceil(m)
        other += 미성년 * y
    other += seniors * 연로
    for d in disabled:
        if 연수_끝수 == "버림":
            y = int(d) if d >= 1 else 1
        else:
            y = math.ceil(d)
        other += 장애 * y

    인적 = 기초 + other

    # 배우자 단독상속
    if sole_spouse_heir:
        return 인적, False  # 일괄공제 적용 안 함

    # 무신고
    if not filed:
        return 일괄, True  # 일괄공제 강제

    # 일괄공제 vs 인적공제 중 큰 것
    적용 = max(인적, 일괄)
    return 적용, 적용 == 일괄


def _배우자공제(year, estate_value, deemed_estate, nontaxable, public_charges, debts, excluded,
                bequest_to_non_heirs, prior_gifts_heirs, spouse, presumed=0):
    """법 제19조제1항제1호 한도금액 = (A − B + C) × D − E, 영 제17조제1항.
    A(상속으로 인하여 얻은 자산총액 − 비과세·공과금·채무·과세가액 불산입)의 자산총액에는 추정상속재산(제15조)이 들어간다 —
    시행규칙 별지 제9호서식 부표 3(배우자 상속공제 명세서)의 '총 상속재산가액'이 부표 1의 '총상속재산가액 합계'
    (상속재산가액 + 상속개시 전 처분재산등 산입액)를 옮겨 적게 함(2026.3.20. 시행 서식). 영 제17조제1항 문언은 2016~2026 시행본이 같다(2017.2.7. 자구 정비).
    E = 가산한 증여재산 중 배우자가 사전증여받은 재산의 증여세 과세표준(spouse['prior_gift_tax_base'], 없으면 0)."""
    if spouse is None:
        return 0, None

    voc = vocab.rule("배우자상속공제", year)
    최소, 최대 = voc["최소"], voc["최대"]

    A = estate_value + deemed_estate + presumed - nontaxable - public_charges - debts - excluded
    num, den = _parse_legal_share(spouse["legal_share"])
    E = spouse.get("prior_gift_tax_base") or 0
    한도 = _won((A - bequest_to_non_heirs + prior_gifts_heirs) * num / den) - E
    한도 = max(0, 한도)

    actual = spouse["actual"]
    공제 = max(최소, min(actual, 한도, 최대))
    return 공제, 한도


def _금융재산공제(year, net_financial_assets):
    """법 제22조①."""
    voc = vocab.rule("금융재산상속공제", year)
    기준 = voc["전액기준"]  # 2천만
    율 = voc["율"]  # 0.2
    최소 = voc["최소"]  # 2천만
    한도 = voc["한도"]  # 2억
    if net_financial_assets <= 기준:
        return net_financial_assets
    return min(max(_floor(net_financial_assets, 율), 최소), 한도)


def _동거주택공제(year, cohabiting_house):
    """법 제23조의2①."""
    if cohabiting_house is None:
        return 0
    voc = vocab.rule("동거주택상속공제", year)
    율 = voc["율"]
    한도 = voc["한도"]
    차감 = voc.get("담보채무차감", False)
    value = cohabiting_house["value"]
    secured = cohabiting_house.get("secured_debt", 0)
    if 차감:
        base = value - secured
    else:
        base = value
    return min(_floor(base, 율), 한도)


def _감정평가수수료(year, appraisal_fee, share_appraisal_fee, share_appraisal_count):
    """영 제20조의3③."""
    voc = vocab.rule("상증_감정평가수수료", year)
    한도1 = voc["1호"]  # 500만
    한도2 = voc["2호"]  # 1천만
    return _won(min(appraisal_fee, 한도1)) + _won(min(share_appraisal_fee, 한도2 * share_appraisal_count))


def _추정상속재산(year, presumed_items):
    """법 제15조①, 영 제11조④."""
    voc = vocab.rule("상속_추정상속재산", year)
    기준1 = voc["1년_기준"]  # 2억
    기준2 = voc["2년_기준"]  # 5억
    율 = voc["율"]  # 0.2
    한도 = voc["한도"]  # 2억

    total = 0
    details = []
    for _pi, item in enumerate(presumed_items):
        window = item["window"]
        amount = item["amount"]
        if isinstance(amount, bool) or not isinstance(amount, int):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"presumed_items[{_pi}].amount: 금액(원)을 넣으세요 — true/false 아님"]}
        unexplained = item["unexplained"]
        if isinstance(unexplained, bool) or not isinstance(unexplained, int):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"presumed_items[{_pi}].unexplained: 금액(원)을 넣으세요 — true/false 아님"]}
        item["kind"]   # 필수 칸 — 없으면 KeyError

        if window == "1년":
            기준 = 기준1
        else:
            기준 = 기준2

        if amount < 기준:
            details.append({"요건충족": False, "차감액": 0, "추정액": 0,
                           "사유": f"요건 미충족({'1년 2억' if window == '1년' else '2년 5억'} 미만)"})
            continue

        차감 = _floor(amount, 율)
        차감 = min(차감, 한도)
        if unexplained < 차감:
            추정 = 0
        else:
            추정 = unexplained - 차감

        details.append({"요건충족": True, "차감액": 차감, "추정액": 추정})
        total += 추정

    return total, details


def _foreign_credit(kind, imposed, base, 산출세액, 과세표준, room):
    """외국납부세액공제(상증법 제29조·제59조, 시행령 제21조제1항·제48조) — (계산식 금액, 공제액, 판단 문구).
    계산식 = 산출세액 × 외국 법령에 따른 과세표준 ÷ 국내 과세표준, 외국에서 부과된 세액을 넘으면 그 세액까지(제21조제1항 단서).
    산출세액은 세율을 곱한 세액(제26조·제56조) — 세대생략 할증은 넣지 않음(납부세액공제 한도와 같은 읽기). 공제도 산출세액(앞선 공제 뺀 것)까지:
    제69조가 '산출세액(제27조·제57조에 따라 산출세액에 가산하는 금액을 포함한다)'으로 할증을 산출세액과 따로 부르기 때문."""
    식 = _floor(산출세액, base, div=과세표준) if 과세표준 else 0
    공제 = max(0, min(식, imposed, room))
    문구 = (f"min(계산식 {식:,}, 외국 부과 {kind}세 {imposed:,}) = {min(식, imposed):,}원 — 계산식 = 산출세액 {산출세액:,} × 외국 과세표준 {base:,} ÷ 과세표준 {과세표준:,}"
           + (f", 산출세액에서 공제하므로 {공제:,}원까지" if 공제 < min(식, imposed) else ""))
    return 식, 공제, 문구


def inheritance_tax(
    year: int,
    estate_value: int,
    deemed_estate: int = 0,
    presumed_items: list = None,
    nontaxable: int = 0,
    excluded: int = 0,
    public_charges: int = 0,
    funeral_cost: int = 0,
    enshrinement_cost: int = 0,
    debts: int = 0,
    prior_gifts_heirs: int = 0,
    prior_gifts_others: int = 0,
    prior_gift_deductions: int = 0,
    bequest_to_non_heirs: int = 0,
    renounced_to_next: int = 0,
    spouse: dict = None,
    sole_spouse_heir: bool = False,
    children: int = 0,
    minors: list = None,
    seniors: int = 0,
    disabled: list = None,
    net_financial_assets: int = 0,
    cohabiting_house: dict = None,
    business_farm_deduction: int = 0,
    appraisal_fee: int = 0,
    share_appraisal_fee: int = 0,
    share_appraisal_count: int = 1,
    generation_skip_surcharge: int = 0,
    gift_tax_credit: int = 0,
    other_credits: int = 0,
    filed: bool = True,
    late_filed_on: str | None = None,
    resident: bool = True,
    foreign_tax_imposed: int = 0,
    foreign_tax_base: int | None = None,
    *, recapture_inclusion: int = 0,
):
    """상속세 과세가액·공제·과세표준·산출세액·납부할세액 계산.
    resident=False(비거주자 피상속인): 기초공제 2억원만(제18조 '거주자나 비거주자'), 제19조~제23조의2·가업·영농상속공제는 '거주자의 사망'
    요건이라 없음, 일괄공제(제21조)도 없음, 장례비용은 빼지 않음(제14조제2항은 공과금·담보채무·국내사업장 장부 채무만).
    입력 금액은 국내 소재 재산 기준이어야 한다(제3조제2호·제13조제2항) — 호출하는 쪽이 국내분만 넣는다.
    filed = 법정신고기한(제67조) 안 신고. late_filed_on = 기한후신고일(국세기본법 제45조의3, filed=False일 때만).
    제21조제1항 단서(신고가 없으면 일괄공제 5억원)의 '신고'는 2019.12.31. 개정으로 기한후신고를 포함 — 법률 제16846호 부칙 제5조:
    2020.1.1. 이후 기한후신고하는 분부터(상속개시일이 아니라 기한후신고일 기준). 신고세액공제(제69조)는 기한내 신고만.
    foreign_tax_imposed·foreign_tax_base = 외국에 있는 상속재산에 외국 법령으로 부과된 상속세와 그 외국 과세표준(원화) — 제29조 외국납부세액공제."""
    if foreign_tax_imposed:
        _f = []
        if not resident:
            _f.append("외국납부세액공제(제29조)는 거주자의 사망으로 상속세를 부과하는 경우만 — 비거주자 피상속인은 국내 재산만 과세")
        if not foreign_tax_base:
            _f.append("foreign_tax_imposed를 넣으면 foreign_tax_base(외국 법령에 따른 상속세 과세표준, 원화, 0보다 큰 값)도 넣어야 함 — "
                      "공제액 = 산출세액 × 외국 과세표준 ÷ 과세표준(외국 부과세액 한도, 시행령 제21조제1항)")
        if _f:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": _f}
    if not resident:
        _비거주_불가 = [n for n, v in (("spouse", spouse), ("sole_spouse_heir", sole_spouse_heir), ("children", children), ("minors", minors),
                                      ("seniors", seniors), ("disabled", disabled), ("net_financial_assets", net_financial_assets),
                                      ("cohabiting_house", cohabiting_house), ("business_farm_deduction", business_farm_deduction),
                                      ("funeral_cost", funeral_cost), ("enshrinement_cost", enshrinement_cost)) if v]
        if _비거주_불가:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"비거주자 피상속인에게 없는 공제·차감 입력: {', '.join(_비거주_불가)} — 배우자·그 밖의 인적·일괄·금융재산·동거주택·가업·영농상속공제는 "
                           "'거주자의 사망' 요건(상증법 제18조의2·제18조의3·제19조~제23조의2, 2022년까지는 제18조제2항), 장례비용은 제14조제2항에 없음"]}
    if spouse is None and sole_spouse_heir:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["배우자 단독상속인데 spouse 입력 없음"]}

    if spouse is not None:
        _빠짐 = [k for k in ("actual", "legal_share") if spouse.get(k) is None]
        if _빠짐:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"spouse에 {', '.join(_빠짐)} 없음 — actual(배우자가 실제 상속받은 금액, 원. 받은 것이 없으면 0 — 그래도 최소 5억원 공제), "
                           "legal_share(배우자의 법정상속분, '3/5' 같은 분수나 0.6 같은 소수)를 함께 넣으세요"],
                    "근거": "상속세 및 증여세법 제19조"}
        _a = spouse["actual"]
        if isinstance(_a, bool) or not isinstance(_a, (int, float)) or _a < 0:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["spouse.actual — 배우자가 실제 상속받은 금액(0 이상, 원)"]}
        try:
            _parse_legal_share(spouse["legal_share"])
        except ValueError as e:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
        _e = spouse.get("prior_gift_tax_base")
        if _e is not None and (isinstance(_e, bool) or not isinstance(_e, (int, float)) or _e < 0):
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["spouse.prior_gift_tax_base — 배우자가 사전증여받은 재산의 증여세 과세표준(0 이상, 원)"]}

    late_d = None
    if late_filed_on:
        try:
            late_d = date.fromisoformat(late_filed_on)
        except ValueError:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"late_filed_on={late_filed_on!r} — 기한후신고일 YYYY-MM-DD"]}
        if filed:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["late_filed_on(기한후신고일)은 법정신고기한 안에 신고하지 않은 경우(filed=false)에만 — 기한 안 신고면 비움"]}
        if late_d.year < year:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"late_filed_on={late_filed_on} — 상속개시연도 {year}보다 앞일 수 없음"]}
    # 제21조제1항 단서의 '신고' — 기한내 신고, 또는 2020.1.1. 이후 기한후신고(법률 제16846호 부칙 제5조)
    기한후_선택 = (not filed) and late_d is not None and rate_applies("adj_inhgift.late_filing", late_d)
    신고있음 = filed or 기한후_선택

    if prior_gift_deductions > prior_gifts_heirs + prior_gifts_others:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["사전증여 공제액이 사전증여재산가액보다 큼"]}

    if cohabiting_house is not None:
        if cohabiting_house.get("secured_debt", 0) > cohabiting_house["value"]:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["동거주택 담보채무가 주택가액보다 큼"]}

    presumed_items = presumed_items or []
    minors = minors or []
    disabled = disabled or []

    # 1. 추정상속재산
    추정_합계, 추정_내역 = _추정상속재산(year, presumed_items)

    # 2. 상속재산가액 합계
    상속재산가액 = estate_value + deemed_estate + 추정_합계

    # 3. 장례비용
    장례 = _장례비용(funeral_cost, enshrinement_cost) if resident else 0   # 비거주자: 제14조제2항에 장례비용 없음

    # 4. 차감액
    차감 = public_charges + 장례 + debts

    # 5. 과세가액
    과세가액 = max(0, 상속재산가액 - nontaxable - excluded - 차감) + prior_gifts_heirs + prior_gifts_others

    과세가액 += recapture_inclusion  # 가업상속 사후관리 추징분은 당초 과세가액에 산입

    # 6. 인적공제
    if resident:
        인적적용액, 일괄적용 = _인적공제(year, children, minors, seniors, disabled, sole_spouse_heir, 신고있음)
    else:   # 비거주자: 기초공제만(제18조), 제20조·제21조는 '거주자의 사망'
        인적적용액, 일괄적용 = vocab.rule("상속세_인적공제", year)["기초공제"], False

    # 7. 배우자공제
    배우자공제, 배우자한도 = _배우자공제(year, estate_value, deemed_estate, nontaxable,
                                          public_charges, debts, excluded, bequest_to_non_heirs,
                                          prior_gifts_heirs, spouse, presumed=추정_합계)

    # 8. 금융재산공제
    금융공제 = _금융재산공제(year, net_financial_assets)

    # 9. 동거주택공제
    동거주택공제 = _동거주택공제(year, cohabiting_house)

    # 10. 상속공제 한도 전 합계
    공제한도전 = 인적적용액 + 배우자공제 + 금융공제 + 동거주택공제 + business_farm_deduction

    # 11. 공제적용한도
    if 과세가액 > 500 * M:
        제24조3호 = max(0, prior_gifts_heirs + prior_gifts_others - prior_gift_deductions)
    else:
        제24조3호 = 0
    공제적용한도 = max(0, 과세가액 - bequest_to_non_heirs - renounced_to_next - 제24조3호)

    # 12. 상속공제 합계
    상속공제합계 = min(공제한도전, 공제적용한도)

    # 13. 감정평가수수료
    감정수수료 = _감정평가수수료(year, appraisal_fee, share_appraisal_fee, share_appraisal_count)

    # 14. 과세표준
    과세표준 = max(0, 과세가액 - 상속공제합계 - 감정수수료)

    # 15. 과세최저한
    voc = vocab.rule("상증_과세최저한", year)
    최저한 = voc["금액"]  # 50만
    과세최저한 = 과세표준 < 최저한

    if 과세최저한:
        산출세액 = 0
    else:
        산출세액 = _calc_tax(과세표준, year)

    # 15의2. 외국납부세액공제(제29조)
    외국공제 = 0
    if foreign_tax_imposed:
        외국_식, 외국공제, 외국_문구 = _foreign_credit("상속", foreign_tax_imposed, foreign_tax_base, 산출세액, 과세표준,
                                                   max(0, 산출세액 - gift_tax_credit))   # 할증(제27조)은 산출세액과 따로 — 상한도 산출세액

    # 16. 신고세액공제
    신고율행 = rate_row_from_first("adj_inhgift.inheritance_filing_credit", year)
    신고율 = 신고율행.value
    if filed:
        신고공제 = _floor(max(0, 산출세액 + generation_skip_surcharge - gift_tax_credit - 외국공제 - other_credits), 신고율)
    else:
        신고공제 = 0

    # 17. 납부할세액
    납부할세액 = max(0, 산출세액 + generation_skip_surcharge - gift_tax_credit - 외국공제 - other_credits - 신고공제)

    근거 = [
        ["상속세 및 증여세법", "제13조", "①", "과세가액"],
        ["상속세 및 증여세법", "제14조", "①", "공과금·장례비용·채무 차감"],
        ["상속세 및 증여세법", "제15조", "①", "추정상속재산"],
        ["상속세 및 증여세법", "제18조", "①", "기초공제"],
        ["상속세 및 증여세법", "제20조", "①", "그밖의 인적공제"],
        ["상속세 및 증여세법", "제21조", "①", "일괄공제"],
        ["상속세 및 증여세법", "제19조", "①", "배우자상속공제"],
        ["상속세 및 증여세법", "제22조", "①", "금융재산 상속공제"],
        ["상속세 및 증여세법", "제23조의2", "①", "동거주택 상속공제"],
        ["상속세 및 증여세법", "제24조", "", "공제 적용 한도"],
        ["상속세 및 증여세법", "제25조", "①", "과세표준"],
        ["상속세 및 증여세법", "제26조", "①", "세율"],
        ["상속세 및 증여세법", "제69조", "①", "신고세액공제"],
    ]

    판단 = {
        "과세최저한": 과세최저한,
        "배우자단독상속": sole_spouse_heir,
        "신고여부": filed,
        "입력값_사용": [],
        "확인필요": [],
    }
    if resident and not filed and not sole_spouse_heir:
        if 기한후_선택:
            판단["일괄공제_선택"] = {"결론": f"기한후신고({late_filed_on}) — 기초공제와 그 밖의 인적공제 합계와 일괄공제(5억원) 중 큰 금액. 신고세액공제는 없음",
                               "근거": "상속세 및 증여세법 제21조제1항(2019.12.31. 개정), 법률 제16846호 부칙 제5조(2020.1.1. 이후 국세기본법 제45조의3에 따라 신고하는 분부터)"}
        elif late_d is not None:
            판단["일괄공제_선택"] = {"결론": f"기한후신고일 {late_filed_on}이 2020.1.1. 전 — 종전 제21조제1항 단서(제67조 신고가 없으면 5억원)로 일괄공제 5억원",
                               "근거": "구 상속세 및 증여세법 제21조제1항 단서, 법률 제16846호 부칙 제5조"}
        else:
            판단["일괄공제_선택"] = {"결론": "무신고로 보고 일괄공제 5억원 — 2020.1.1. 이후 기한후신고를 했으면 late_filed_on에 기한후신고일을 넣는다(인적공제 합계와 5억원 중 큰 금액)",
                               "근거": "상속세 및 증여세법 제21조제1항 단서, 법률 제16846호 부칙 제5조"}
    if 일괄적용:
        판단["일괄공제_적용"] = True
    if business_farm_deduction:
        판단["입력값_사용"].append("가업·영농상속공제: 입력값 사용")
    if generation_skip_surcharge:
        판단["입력값_사용"].append("세대생략 할증: 입력값 사용")
    if gift_tax_credit:
        판단["입력값_사용"].append("증여세액공제: 입력값 사용")
    if resident and rate_applies("adj_inhgift.fractional_years", year) and any(float(v) != int(v) for v in list(minors) + list(disabled)):
        # 2016.1.1.~12.31. 시행본(법률 제13557호)만 제20조제1항제2호 괄호 '소수점 이하는 버린다. 이하 이 항에서 같다'와 제3항 '1년 미만의 기간은 1년으로'가 함께 있음
        # (괄호는 법률 제14388호로 2017.1.1. 삭제). 해석례를 찾지 못해(국세법령정보시스템 검색 2026-11-15) 두 계산을 함께 보여 준다.
        _v = vocab.rule("상속세_인적공제", year)
        _올림 = sum(_v["미성년공제"] * math.ceil(m) for m in minors) + sum(_v["장애공제"] * math.ceil(d) for d in disabled)
        _버림 = sum(_v["미성년공제"] * (int(m) if m >= 1 else 1) for m in minors) + sum(_v["장애공제"] * (int(d) if d >= 1 else 1) for d in disabled)
        판단["2016년_연수_두_해석"] = {
            "적용": "버림(1년 미만이면 1년)", "미성년자·장애인공제_버림": _버림, "미성년자·장애인공제_올림": _올림, "차이": _올림 - _버림,
            "결론": "2016년 상속개시분은 제20조제1항제2호 괄호(연수의 소수점 이하는 버린다, 이 항에서 같다)와 제3항(1년 미만의 기간은 1년으로)이 함께 있어 "
                  "연수의 끝수 처리가 두 가지로 읽힘 — 이 계산은 버림(전체가 1년 미만이면 1년). 올림으로 보면 공제가 '차이'만큼 큼(일괄공제를 적용하면 세액은 같음)",
            "근거": "상속세 및 증여세법 제20조제1항제2호·제3항(법률 제13557호, 2016.1.1. 시행본), 법률 제14388호(2017.1.1. 괄호 삭제). 근거 없음 — 국세법령정보시스템 검색(2026-11-15), 서면질의 필요"}
    if spouse is not None:
        판단["배우자공제_한도식"] = {
            "결론": f"한도금액 = (A − B + C) × 법정상속분 − E = {배우자한도:,}원. A의 자산총액에 추정상속재산 {추정_합계:,}원 포함, "
                  f"E(배우자 사전증여재산의 증여세 과세표준) {int(spouse.get('prior_gift_tax_base') or 0):,}원",
            "근거": "상속세 및 증여세법 제19조제1항제1호, 시행령 제17조제1항, 시행규칙 별지 제9호서식 부표 3 배우자 상속공제 명세서(총 상속재산가액 = 부표 1의 총상속재산가액 합계 — 상속개시 전 처분재산등 산입액 포함)"}
    if 신고율 != 0.03:
        # 원문 대조(2026-12-26): 2016 시행본 100분의 10, 2017 시행본 100분의 7(법률 제14388호 부칙 제2조 — 시행 이후 상속개시분),
        # 2018 시행본 본문은 100분의 3이지만 법률 제15224호 부칙 제8조가 2018.1.1.~12.31. 상속개시분을 100분의 5로 함
        판단["신고세액공제율"] = {"결론": f"{신고율*100:.0f}% — year를 상속개시일이 속하는 해로 보고 적용",
                           "근거": 신고율행.source}

    if not resident:
        근거 = [
            ["상속세 및 증여세법", "제3조", "2호", "비거주자 피상속인 — 국내에 있는 모든 상속재산"],
            ["상속세 및 증여세법", "제13조", "①②", "과세가액 — 사전증여는 국내에 있는 재산을 증여한 경우만 가산"],
            ["상속세 및 증여세법", "제14조", "②", "비거주자 — 해당 상속재산 공과금·담보채무·국내사업장 장부 공과금·채무만 차감(장례비용 없음)"],
            ["상속세 및 증여세법", "제18조", "", "기초공제(거주자나 비거주자, 2억원)"],
            ["상속세 및 증여세법", "제24조", "", "공제 적용 한도"],
            ["상속세 및 증여세법", "제25조", "①", "과세표준"],
            ["상속세 및 증여세법", "제26조", "①", "세율"],
            ["상속세 및 증여세법", "제69조", "①", "신고세액공제"],
        ]
        판단["비거주자"] = {"결론": "비거주자 피상속인 — 기초공제 2억원만. 배우자·그 밖의 인적·일괄·금융재산·재해손실·동거주택·가업·영농상속공제 없음, 장례비용 차감 없음",
                        "근거": "상속세 및 증여세법 제18조(거주자나 비거주자), 제18조의2·제18조의3·제19조~제23조의2('거주자의 사망'), 제14조제2항"}

    계산 = {
        "장례비용": 장례,
        "공과금_장례비용_채무": 차감,
        "기초공제": vocab.rule("상속세_인적공제", year)["기초공제"],
        "그밖의인적공제": 인적적용액 - vocab.rule("상속세_인적공제", year)["기초공제"],
        "인적공제_적용액": 인적적용액,
        "일괄공제_적용": 일괄적용,
        "배우자상속공제": 배우자공제,
        "배우자공제_한도": 배우자한도,
        "금융재산상속공제": 금융공제,
        "동거주택상속공제": 동거주택공제,
        "가업영농상속공제": business_farm_deduction,
        "상속공제_한도전": 공제한도전,
        "공제적용한도": 공제적용한도,
        "추정상속_내역": 추정_내역,
        "신고세액공제율": 신고율,
    }
    if late_d is not None:
        계산["기한후신고일"] = late_filed_on

    결과 = {
        "상속재산가액": 상속재산가액,
        "추정상속재산": 추정_합계,
        "과세가액": 과세가액,
        "상속공제_합계": 상속공제합계,
        "감정평가수수료": 감정수수료,
        "과세표준": 과세표준,
        "산출세액": 산출세액,
        "세대생략할증": generation_skip_surcharge,
        "증여세액공제": gift_tax_credit,
        "외국납부세액공제": 외국공제,
        "신고세액공제": 신고공제,
        "납부할세액": 납부할세액,
    }
    if foreign_tax_imposed:
        계산.update({"외국_부과세액": foreign_tax_imposed, "외국_과세표준": foreign_tax_base, "외국납부세액공제_계산식": 외국_식})
        판단["외국납부세액공제"] = {"결론": 외국_문구 + (". 세대생략 할증은 계산식의 산출세액에 넣지 않음 — 넣는 읽기면 공제가 늘 수 있음(확인 필요)"
                                                    if generation_skip_surcharge else ""),
                             "근거": "상속세 및 증여세법 제29조, 시행령 제21조제1항(2012.2.2. 개정 뒤 같음)"}
        근거.insert(-1, ["상속세 및 증여세법", "제29조", "", "외국 납부세액 공제(시행령 제21조제1항)"])

    if year == 2027:
        판단["2027년_적용_규정"] = dict(_2027_상속)   # 복사 — 호출한 쪽이 문구를 덧붙여도 원본이 바뀌지 않게
    return {"결과": 결과, "계산": 계산, "판단": 판단, "근거": 근거}


def 증여세_산출세액(amount, year):
    """법 제56조 → 제26조 준용."""
    return _calc_tax(amount, year)


def gift_tax(
    gift_date: str,
    gift_value: int,
    relation: Literal["배우자", "직계존속", "직계비속", "기타친족", "기타"],
    recipient_minor: bool = False,
    prior_gifts_same_donor: int = 0,
    nontaxable: int = 0,
    excluded: int = 0,
    assumed_debt: int = 0,
    prior_deduction_used: int = 0,
    marriage_birth: bool = False,
    marriage_birth_used: int = 0,
    appraisal_fee: int = 0,
    share_appraisal_fee: int = 0,
    share_appraisal_count: int = 1,
    generation_skip: bool = False,
    prior_gift_tax_paid: int = 0,
    other_credits: int = 0,
    filed: bool = True,
    prior_deduction_same_donor: int | None = None,
    prior_tax_base_same_donor: int | None = None,
    kin_type: str | None = None,
    kin_degree: int | None = None,
    prior_gifts_before_2016: int | None = None,
    prior_surcharge_before_2016: int = 0,
    recipient_resident: bool = True,
    foreign_tax_imposed: int = 0,
    foreign_tax_base: int | None = None,
    *,
    _offshore_rules: dict | None = None,
):
    """증여세 과세가액·증여재산공제·과세표준·산출세액·납부할세액 계산.
    공제 입력 계약(상증법 제47조②·제53조): prior_deduction_used = 10년 안에 '이번에 합산하지 않는' 증여(다른 증여자, 예: 조부모)에서 받은 증여재산공제.
    prior_deduction_same_donor = 합산하는 같은 증여자 사전증여에서 받은 공제 — 합산 과세가액에서 공제를 한 번 다시 계산하므로 빼지 않는다
    (합산하지 않을 때만 사용분으로 뺌). 합산하면서 prior_deduction_used만 들어오면 어느 쪽인지 몰라 계산하지 않는다.
    납부세액공제(제58조): prior_gift_tax_paid = 합산한 사전증여에 대해 납부했거나 납부할 증여세액(그때 증여세산출세액),
    한도(②) = 이번 산출세액 × 가산한 증여재산의 과세표준(prior_tax_base_same_donor, 생략하면 prior_gifts_same_donor − prior_deduction_same_donor)
    ÷ 합친 금액의 과세표준.
    기타친족(제53조제4호): 2025.3.14. 이후 증여는 4촌 이내 혈족·3촌 이내 인척, 그 전은 6촌 이내 혈족·4촌 이내 인척(법률 제20777호 부칙 제4조).
    kin_type(혈족|인척)·kin_degree(촌수)를 주면 범위 밖이면 공제 0. 촌수 기준은 vocab 증여재산공제 블록(기타친족_혈족_촌수·기타친족_인척_촌수).
    세대생략 40% 할증(미성년·20억원 초과)에서 합산한 사전증여 중 2016.1.1. 전 조부모 등 증여분(prior_gifts_before_2016)은
    상증령 부칙(제26960호, 2016.2.5.) 제9조 계산식 — {산출세액 × (그 재산가액 ÷ 총 증여재산가액) × 30/100} − 종전에 납부한 할증과세액
    (prior_surcharge_before_2016). 나머지 재산분은 산출세액 × 나머지 비율 × 40%."""
    gift_date_dt = parse_named_date("gift_date", gift_date)
    연도 = gift_date_dt.year
    연도_int = 연도 * 10000 + gift_date_dt.month * 100 + gift_date_dt.day

    # 오류 검사
    if _offshore_rules is None and not rate_applies("adj_inhgift.gift_year", 연도):
        # 연도표(공제·세율·신고세액공제율, 상증법 제69조②: 2016 10% → 2017 7% → 2018 5% → 2019~ 3%)가 없는 해는 추정 계산하지 않음
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"gift_date={gift_date} — 2016~2027 증여분만 지원(연도표 없는 해는 계산하지 않음. "
                       "2028.1.1. 이후 증여분은 제68조·제69조 등 개정 규정이 적용됨 — 법률 제22150호 부칙 제11조·제12조)"]}
    if marriage_birth and gift_date < rate_bounds("adj_inhgift.marriage_birth")[0].isoformat():
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["혼인·출산 증여재산공제는 2024.1.1 이후 증여분부터(법 제53조의2, 부칙 제19932호 제3조)"]}
    if foreign_tax_imposed and not recipient_resident:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["외국납부세액공제(제59조)는 외국에 있는 증여재산에 대한 것 — 비거주자 수증자는 국내에 있는 증여재산만 과세(제4조의2)라 이 계산에서 받지 않음"]}
    if foreign_tax_imposed and not foreign_tax_base:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["foreign_tax_imposed를 넣으면 foreign_tax_base(외국 법령에 따른 증여세 과세표준, 원화, 0보다 큰 값)도 넣어야 함 — "
                       "공제액 = 산출세액 × 외국 과세표준 ÷ 과세표준(외국 부과세액 한도, 시행령 제48조 → 제21조제1항)"]}
    if marriage_birth and not recipient_resident:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["비거주자 수증자는 혼인·출산 증여재산공제 없음 — 제53조의2제1항·제2항은 '거주자가 직계존속으로부터' 받는 증여"]}
    if marriage_birth and relation != "직계존속":
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["혼인·출산 증여재산공제는 직계존속으로부터 받은 증여만"]}
    if assumed_debt > gift_value:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["인수채무가 증여재산가액보다 큼"]}
    if kin_degree is not None or kin_type is not None:
        if relation != "기타친족":
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["kin_type·kin_degree(촌수)는 relation='기타친족'일 때만"]}
        if kin_type not in ("혈족", "인척") or isinstance(kin_degree, bool) or not isinstance(kin_degree, int) or kin_degree < 1:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["kin_type(혈족|인척)과 kin_degree(촌수, 1 이상 정수)를 함께 — 예: 형제자매 혈족 2촌, 사촌 혈족 4촌, 배우자의 형제자매 인척 2촌"]}
    if prior_gifts_before_2016:
        if prior_gifts_before_2016 < 0 or prior_gifts_before_2016 > prior_gifts_same_donor:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"prior_gifts_before_2016 {prior_gifts_before_2016:,}원 — 합산하는 사전증여(prior_gifts_same_donor {prior_gifts_same_donor:,}원) 가운데 2016.1.1. 전 증여분(0 이상, 그 이하)"]}
        if gift_date >= rate_bounds("adj_inhgift.prior_gift_expired")[0].isoformat():
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"prior_gifts_before_2016 — 증여일 {gift_date}부터 10년 안(제47조제2항)에 2016.1.1. 전 증여는 없음"]}
    if prior_surcharge_before_2016 and not prior_gifts_before_2016:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["prior_surcharge_before_2016(종전에 납부한 할증과세액)은 prior_gifts_before_2016과 함께"]}

    # 1. 합산 여부
    # 제47조② "동일인으로부터 받은 증여재산가액을 합친 금액이 1천만원 이상" — 2014 판과 현행 문언이 같으므로
    # 구 국조법이 준용하는 판(2014~2015)도 이번 증여와 종전 증여를 합쳐 판정한다(판마다 결과가 갈리지 않게).
    합산여부 = prior_gifts_same_donor > 0 and gift_value + prior_gifts_same_donor >= 10 * M
    if 합산여부 and prior_deduction_used > 0 and prior_deduction_same_donor is None:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"prior_gifts_same_donor {prior_gifts_same_donor:,}원을 합산하는데 prior_deduction_used {prior_deduction_used:,}원도 들어옴 — "
                       "합산하는 같은 증여자 사전증여에서 받은 공제면 prior_deduction_same_donor로 넣고 prior_deduction_used=0(합산 과세가액에서 공제를 한 번만 계산, 다시 빼지 않음), "
                       "합산하지 않는 다른 증여자(예: 조부모) 증여에서 받은 공제면 prior_deduction_same_donor도 함께(없으면 0) 넣으세요"],
                "근거": "상속세 및 증여세법 제47조②·제53조"}
    같은증여자_기공제 = prior_deduction_same_donor or 0
    if prior_gift_tax_paid > 0 and not 합산여부:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"prior_gift_tax_paid {prior_gift_tax_paid:,}원 — 납부세액공제는 제47조②로 합산(가산)한 같은 증여자 사전증여에 대한 증여세만(제58조①). "
                       "합산할 사전증여(prior_gifts_same_donor)가 없거나 합계 1천만원 미만"],
                "근거": "상속세 및 증여세법 제58조①"}

    # 2. 과세가액
    과세가액 = max(0, gift_value - nontaxable - excluded - assumed_debt)
    if 합산여부:
        과세가액 += prior_gifts_same_donor

    # 3. 증여재산공제
    voc = _offshore_rules["deductions"] if _offshore_rules else vocab.rule_on("증여재산공제", 연도_int)
    if relation == "직계존속" and recipient_minor:
        한도 = voc.get("직계존속_미성년", 0)
    else:
        한도 = voc.get(relation, 0)
    촌수_판단 = None
    if relation == "기타친족":
        개정후 = rate_applies("adj_inhgift.revised_kinship", gift_date_dt)
        상한 = {"혈족": voc["기타친족_혈족_촌수"], "인척": voc["기타친족_인척_촌수"]}
        기준 = "법률 제20777호 부칙 제4조 — 2025.3.14. 이후 증여분" if 개정후 else "2025.3.14. 전 증여분(법률 제20777호 부칙 제4조로 종전)"
        if kin_degree is not None:
            if kin_degree > 상한[kin_type]:
                한도 = 0
                촌수_판단 = {"결론": f"{kin_type} {kin_degree}촌 — 기타친족 범위({상한['혈족']}촌 이내 혈족·{상한['인척']}촌 이내 인척) 밖이라 증여재산공제 없음",
                          "근거": f"상속세 및 증여세법 제53조제4호, {기준}"}
            else:
                촌수_판단 = {"결론": f"{kin_type} {kin_degree}촌 — 기타친족 범위({상한['혈족']}촌 이내 혈족·{상한['인척']}촌 이내 인척) 안", "근거": f"상속세 및 증여세법 제53조제4호, {기준}"}
        elif 개정후:
            촌수_판단 = {"결론": f"촌수 미입력 — 기타친족(1천만원 공제)으로 계산. 2025.3.14. 이후 증여는 {상한['혈족']}촌 이내 혈족·{상한['인척']}촌 이내 인척만 — "
                              "5·6촌 혈족이나 4촌 인척이면 공제 없음(kin_type·kin_degree로 확인)", "근거": f"상속세 및 증여세법 제53조제4호, {기준}", "확인필요": True}
    if not recipient_resident:   # 제53조 '거주자가 … 증여를 받은 경우'(2016~2026 같음) — 비거주자 수증자는 증여재산공제 없음
        한도 = 0
    # 합산하는 같은 증여자분의 기공제액은 합산 과세가액에서 공제를 다시 계산하므로 빼지 않음(이중 차감 방지), 합산 안 하면 사용분
    기사용 = prior_deduction_used + (0 if 합산여부 else 같은증여자_기공제)
    증여공제 = min(max(0, 한도 - 기사용), 과세가액)

    # 4. 혼인·출산 공제
    혼인출산공제 = 0
    혼인출산_남은한도 = None
    if marriage_birth and relation == "직계존속":
        voc2 = vocab.rule_on("혼인출산_증여재산공제", 연도_int)      # 연도_int는 증여일 YYYYMMDD
        _한도2 = voc2.get("한도", 0)                              # 2024.1.1. 전 증여분에는 한도가 없다(앞에서 입력 확인으로 막음)
        혼인출산공제 = min(max(0, _한도2 - marriage_birth_used), 과세가액 - 증여공제)
        혼인출산_남은한도 = _한도2 - marriage_birth_used - 혼인출산공제
        if 혼인출산_남은한도 < 0:
            혼인출산_남은한도 = 0

    # 5. 감정평가수수료
    감정수수료 = _감정평가수수료(연도, appraisal_fee, share_appraisal_fee, share_appraisal_count)

    # 6. 과세표준
    과세표준 = max(0, 과세가액 - 증여공제 - 혼인출산공제 - 감정수수료)

    # 7. 과세최저한
    voc3 = vocab.rule("상증_과세최저한", 연도)
    과세최저한 = 과세표준 < voc3["금액"]
    if 과세최저한:
        산출세액 = 0
    else:
        산출세액 = 증여세_산출세액(과세표준, 연도)

    # 8. 할증세액
    할증율 = 0
    if generation_skip:
        if _offshore_rules:
            할증율 = _offshore_rules["skip_rate"]
        elif recipient_minor and (gift_value + (prior_gifts_same_donor if 합산여부 else 0)) > 2_000 * M:   # 20억원 초과(상증법 제57조①, 2016~2026 같음) — 종전 20*M(2천만원)은 오류
            할증율 = 0.4
        else:
            할증율 = 0.3
    할증세액 = _floor(산출세액, 할증율) if 할증율 > 0 else 0
    할증_판단 = None
    할증_계산 = None
    if 할증율 == 0.4 and 합산여부 and prior_gifts_before_2016:
        # 상증령 부칙(제26960호, 2016.2.5.) 제9조: 2016.1.1. 전 부모 제외 직계존속 증여재산분의 할증과세액
        #   = {증여세 산출세액 × (그 재산가액 ÷ 총 증여재산가액) × 30/100} − 종전에 납부한 할증과세액. 나머지 재산분은 제57조·영 제46조의3(40%)
        총 = gift_value + prior_gifts_same_donor
        구분 = _floor(산출세액, prior_gifts_before_2016, 0.3, div=총) - prior_surcharge_before_2016
        신분 = _floor(산출세액, 총 - prior_gifts_before_2016, 0.4, div=총)
        할증세액 = 신분 + max(0, 구분)
        할증_계산 = {"총_증여재산가액": 총, "2016년_전_증여분": prior_gifts_before_2016, "2016년_전분_할증": max(0, 구분),
                  "종전_납부_할증세액": prior_surcharge_before_2016, "나머지분_할증_40%": 신분}
        할증_판단 = {"결론": f"2016.1.1. 전 증여분 {prior_gifts_before_2016:,}원: 산출세액 {산출세액:,} × {prior_gifts_before_2016:,}/{총:,} × 30% − 종전 납부 할증세액 {prior_surcharge_before_2016:,}"
                         f" = {구분:,}원" + (" (음수라 0으로 봄 — 부칙 제9조에는 규정이 없고, 본칙 시행령 제46조의3제2항 후단 '음수인 경우에는 영으로 한다'와 같게 처리)" if 구분 < 0 else "")
                         + f" / 나머지 {총 - prior_gifts_before_2016:,}원: 산출세액 × {총 - prior_gifts_before_2016:,}/{총:,} × 40% = {신분:,}원",
                   "근거": "상속세 및 증여세법 시행령 부칙(대통령령 제26960호, 2016.2.5.) 제9조, 시행령 제46조의3제2항, 상속세 및 증여세법 제57조제1항, 서면-2017-법령해석재산-2641(2017.12.18.)"}
    elif 할증율 == 0.4 and 합산여부 and prior_gifts_before_2016 is None and gift_date < rate_bounds("adj_inhgift.prior_gift_expired")[0].isoformat():
        할증_판단 = {"결론": "합산한 사전증여 중 2016.1.1. 전에 받은 조부모 등(부모 제외 직계존속) 증여분이 있으면 prior_gifts_before_2016(그 재산가액)·prior_surcharge_before_2016(그때 낸 할증세액)을 넣는다 — "
                         "그 재산분은 30% 기준 계산식(상증령 부칙 제9조)으로 할증. 넣지 않아 합산 전체에 40% 적용", "근거": "상속세 및 증여세법 시행령 부칙(대통령령 제26960호, 2016.2.5.) 제9조", "확인필요": True}

    # 8의2. 납부세액공제(제58조) — 한도: 산출세액(제56조) × 가산한 증여재산 과세표준 ÷ 합친 금액의 과세표준(②)
    납부세액공제 = 0
    납부세액공제_한도 = None
    가산분_과세표준 = None
    if prior_gift_tax_paid > 0:
        가산분_과세표준 = (prior_tax_base_same_donor if prior_tax_base_same_donor is not None
                      else max(0, prior_gifts_same_donor - 같은증여자_기공제))
        납부세액공제_한도 = _floor(산출세액, 가산분_과세표준, div=과세표준) if 과세표준 else 0
        납부세액공제 = min(prior_gift_tax_paid, 납부세액공제_한도, 산출세액 + 할증세액)   # 산출세액에서 공제 — 넘는 부분은 없음

    # 8의3. 외국납부세액공제(제59조)
    외국공제 = 0
    if foreign_tax_imposed:
        외국_식, 외국공제, 외국_문구 = _foreign_credit("증여", foreign_tax_imposed, foreign_tax_base, 산출세액, 과세표준,
                                                   max(0, 산출세액 - 납부세액공제))   # 할증(제57조)은 산출세액과 따로 — 상한도 산출세액

    # 9. 신고세액공제
    신고율 = _offshore_rules["filing_rate"] if _offshore_rules else vocab.rule_on("상증_신고세액공제율", 연도_int)["율"]
    if filed:
        신고공제 = _floor(max(0, 산출세액 + 할증세액 - 납부세액공제 - 외국공제 - other_credits), 신고율)
    else:
        신고공제 = 0

    # 10. 납부할세액
    납부할세액 = max(0, 산출세액 + 할증세액 - 납부세액공제 - 외국공제 - other_credits - 신고공제)

    # 남은 공제한도
    남은한도 = 한도 - 기사용 - 증여공제
    if 남은한도 < 0:
        남은한도 = 0

    기타친족_범위 = voc.get("기타친족_범위", "")

    판단 = [
        {"항목": "관계", "결론": relation, "근거": "상속세 및 증여세법 제53조"},
        {"항목": "합산여부", "결론": f"{'합산' if 합산여부 else '미합산'}(10년 내 동일 증여자 합계 {'1천만원 이상' if 합산여부 else '1천만원 미만'})", "근거": "상속세 및 증여세법 제47조②"},
    ]
    if relation == "기타":
        판단.append({"항목": "친족 아님", "결론": "기타 — 증여재산공제 없음", "근거": "상속세 및 증여세법 제53조"})
    if not 합산여부:
        판단.append({"항목": "합산미대상", "결론": "10년 내 동일 증여자 증여재산가액 합계 1천만원 미만 — 합산 안 함", "근거": "상속세 및 증여세법 제47조②"})
    if marriage_birth:
        판단.append({"항목": "혼인출산공제", "결론": f"혼인·출산 증여재산공제 {혼인출산공제:,}원 적용", "근거": "상속세 및 증여세법 제53조의2"})
    if generation_skip:
        판단.append({"항목": "할증", "결론": f"세대생략 할증 {할증율*100:.0f}% 적용", "근거": "상속세 및 증여세법 제57조①"})

    근거 = [
        ["상속세 및 증여세법", "제47조", "①②", "과세가액·합산"],
        ["상속세 및 증여세법", "제53조", "", "증여재산공제"],
        ["상속세 및 증여세법", "제53조의2", "①", "혼인·출산 증여재산공제(2024.1.1. 이후)"],
        ["상속세 및 증여세법", "제55조", "①", "과세표준"],
        ["상속세 및 증여세법", "제56조", "", "세율(법 제26조 준용)"],
        ["상속세 및 증여세법", "제57조", "①", "세대생략 할증"],
        ["상속세 및 증여세법", "제69조", "②", "신고세액공제"],
    ]
    if prior_gift_tax_paid > 0:
        근거.insert(-1, ["상속세 및 증여세법", "제58조", "①②", "납부세액공제·한도"])

    결과 = {
        "과세가액": 과세가액,
        "증여재산공제": 증여공제,
        "혼인출산_증여재산공제": 혼인출산공제,
        "감정평가수수료": 감정수수료,
        "과세표준": 과세표준,
        "산출세액": 산출세액,
        "할증세액": 할증세액,
        "기납부세액공제": 납부세액공제,
        "외국납부세액공제": 외국공제,
        "신고세액공제": 신고공제,
        "납부할세액": 납부할세액,
    }

    계산 = {
        "합산_증여재산가액": gift_value + (prior_gifts_same_donor if 합산여부 else 0),
        "인수채무": assumed_debt,
        "할증율": 할증율,
        "신고세액공제율": 신고율,
    }
    if 할증_계산:
        계산["세대생략할증_2016년전_분할"] = 할증_계산
    if prior_gift_tax_paid > 0:
        계산.update({"납부세액공제_입력": prior_gift_tax_paid, "가산분_과세표준": 가산분_과세표준, "납부세액공제_한도": 납부세액공제_한도})

    판단 = {
        "관계": {"결론": relation, "근거": "상속세 및 증여세법 제53조"},
        "합산여부": 합산여부,
        "증여재산공제_한도": {"결론": f"{한도:,}원", "근거": "상속세 및 증여세법 제53조"},
        "기공제액": {"결론": f"{기사용:,}원" + (f"(합산한 같은 증여자분 기공제 {같은증여자_기공제:,}원은 합산 과세가액에서 공제를 다시 계산하므로 빼지 않음)"
                                              if 합산여부 and 같은증여자_기공제 else ""),
                    "근거": "상속세 및 증여세법 제47조②·제53조(10년 합산)"},
        "남은_공제한도": 남은한도,
        "혼인출산_남은_한도": 혼인출산_남은한도,
        "과세최저한": 과세최저한,
        "기타친족_범위": 기타친족_범위,
    }
    if 촌수_판단:
        판단["기타친족_촌수"] = 촌수_판단
    if 할증_판단:
        판단["세대생략할증_2016년전_증여"] = 할증_판단
    if prior_gift_tax_paid > 0:
        출처 = ("prior_tax_base_same_donor" if prior_tax_base_same_donor is not None else
               f"prior_gifts_same_donor {prior_gifts_same_donor:,} − prior_deduction_same_donor {같은증여자_기공제:,}"
               + ("(같은 증여자분 공제 미입력 — 0으로 봄, 그때 공제를 받았으면 prior_deduction_same_donor 또는 prior_tax_base_same_donor)"
                  if prior_deduction_same_donor is None else ""))
        판단["납부세액공제"] = {
            "결론": f"min(입력 {prior_gift_tax_paid:,}, 한도 {납부세액공제_한도:,}) = {min(prior_gift_tax_paid, 납부세액공제_한도):,}원 — 한도 = 산출세액 {산출세액:,} × 가산분 과세표준 {가산분_과세표준:,}"
                    f"({출처}) ÷ 과세표준 {과세표준:,}" + (" — 한도 적용" if 납부세액공제_한도 < prior_gift_tax_paid else "")
                    + (f", 산출세액에서 공제하므로 {납부세액공제:,}원까지" if 납부세액공제 < min(prior_gift_tax_paid, 납부세액공제_한도) else ""),
            "근거": "상속세 및 증여세법 제58조①(공제)·제58조②(한도 — 산출세액은 제56조, 세대생략 할증 제외)"}

    if foreign_tax_imposed:
        계산.update({"외국_부과세액": foreign_tax_imposed, "외국_과세표준": foreign_tax_base, "외국납부세액공제_계산식": 외국_식})
        판단["외국납부세액공제"] = {"결론": 외국_문구 + (". 세대생략 할증은 계산식의 산출세액에 넣지 않음 — 넣는 읽기면 공제가 늘 수 있음(확인 필요)"
                                                    if 할증세액 else ""),
                             "근거": "상속세 및 증여세법 제59조, 시행령 제48조(제21조제1항 준용)"}
        근거.insert(-1, ["상속세 및 증여세법", "제59조", "", "외국 납부세액 공제(시행령 제48조 → 제21조제1항)"])

    if 연도 == 2027:
        판단["2027년_적용_규정"] = dict(_2027_증여)   # 복사 — 호출한 쪽이 문구를 덧붙여도 원본이 바뀌지 않게
    return {"결과": 결과, "계산": 계산, "판단": 판단, "근거": 근거}
