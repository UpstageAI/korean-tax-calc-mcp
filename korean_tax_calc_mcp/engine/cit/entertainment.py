"""기업업무추진비 한도와 건별 적격증빙을 판정한다."""

from datetime import date

from ..calc import won
from ..rate_table import rate_bounds, rate_rows, select_rate
from .rates import _REV_2020, YEAR, _tier


def ent_term(year):
    """법인세법 제25조 명칭 — 2024.1.1. 이후 개시 사업연도부터 '기업업무추진비'(법률 제19193호, 2022.12.31.), 그 전 '접대비'."""
    old, revised = rate_rows("cit_year.접대비_명칭")
    return revised.value if year >= revised.start else old.value


# 조특법 제136조⑥ 전통시장등 추가한도 — 적용 시기는 부칙마다 기준이 다르다(사업연도 개시일이 아님).
#   법률 제19936호(2023.12.31.) 부칙 제35조: 2024.1.1. 이후 과세표준을 신고하는 경우부터(전통시장, 10%)
#   법률 제21223호(2025.12.23.) 부칙 제31조: 2026.1.1. 이후 과세표준을 신고하는 경우부터(지역사랑상품권 추가, 20%)
#   제136조⑥ 시행본 대조(2026-11-15): 2026.1.1. 시행본 = 전통시장 + 지역사랑상품권 <신설 2023.12.31, 2025.12.23>,
#   2026.5.12. 시행본 = 전통시장 + 온누리상품권 + 지역사랑상품권 <… 2026.5.12> — 지역사랑상품권은 제21223호, 온누리상품권은 제21612호에서 들어감
#   법률 제21612호(2026.5.12.) 부칙 제4조: 시행일(2026.5.12.)이 속하는 과세연도에 지출하는 분부터(온누리상품권 추가)
_MARKET_BY_FILING = tuple(
    (row.start, row.value["year_key"], tuple(row.value["kinds"]), row.source)
    for row in reversed(rate_rows("cit_expense.market_filed"))
)
_ONNURI_FROM = rate_bounds("cit_expense.market_onnuri")[0]
_RECEIPT_OLD, _RECEIPT_REVISED = rate_rows("cit_expense.receipt")


def market_regime(filed: date, fy_end: date, *, statutory_due=False) -> dict:
    """신고일(기한후 대안은 법정기한)과 사업연도 종료일로 전통시장등 추가한도를 고른다."""
    name = "cit_expense.market_due" if statutory_due else "cit_expense.market_filed"
    row = select_rate(name, filed)
    if row is None:
        return {"비율": 0, "대상": (), "부칙": "법률 제19936호 부칙 제35조(2024.1.1. 전 신고분은 추가한도 없음)"}
    kinds, basis = tuple(row.value["kinds"]), row.source
    if fy_end >= _ONNURI_FROM:
        kinds += ("온누리상품권",)
        basis += "·법률 제21612호 부칙 제4조"
    return {"비율": row.value["rate"], "대상": kinds, "부칙": basis}


def entertain(year, sme, general_revenue, related_revenue, expensed, asset_part=0, no_card_over=0, culture=0, months=12,
              market=0, rental_corp=False, gov_invested=False, days_2020=None, market_ratio=None):
    """접대비 한도초과(법인세법 제25조). expensed=비용 계상 접대비(증빙 미수취분 포함), asset_part=자산(건설가계정 등) 계상분,
    no_card_over=1회 기준금액(YEAR 적격증빙_기준, receipt_disallowed) 초과 적격증빙 미수취분(직부인, 기타사외유출), culture=문화접대비.
    days_2020=(2020년에 속하는 일수, 사업연도 일수): 2020년이 2개 이상 사업연도에 걸친 법인의 수입금액별 한도 일할 안분(조특법 제136조⑤).
    market_ratio: 전통시장등 추가한도 비율을 신고일로 고른 값(market_regime) — None이면 사업연도 표(YEAR[year])의 비율."""
    y = YEAR[year]
    base = y["접대비_기본"]["중소" if sme else "일반"] * months / 12
    def rev_limit(tiers):
        g = _tier(general_revenue, tiers)
        return g + (_tier(general_revenue + related_revenue, tiers) - g) * 0.10  # 특수관계 수입금액 10%
    if days_2020:
        d20, dt = days_2020
        statute = y.get("접대비_수입_법", y["접대비_수입"])
        rev = rev_limit(_REV_2020) * d20 / dt + rev_limit(statute) * (dt - d20) / dt
    else:
        rev = rev_limit(y["접대비_수입"])
    general_limit = base + rev
    if rental_corp and y.get("접대비_임대법인_50", True): general_limit *= 0.5      # 제25조⑤(2017 이후 개시 사업연도) 부동산임대 등 요건 법인
    if gov_invested: general_limit *= 0.7     # 조특법 제136조② 정부출자기관 등
    culture_limit = min(culture, general_limit * y["문화접대비_비율"])
    ratio = y.get("전통시장등_비율", 0) if market_ratio is None else market_ratio
    market_limit = min(market, general_limit * ratio)  # 조특법 제136조⑥ — 비율은 신고일 기준(법률 19936 부칙§35·21223 부칙§31)
    limit = general_limit + culture_limit + market_limit
    total = expensed + asset_part - no_card_over
    over = max(0, total - limit)
    return {"직부인(기타사외유출)": no_card_over, f"세무상 {ent_term(year)}": won(total),
            "기본한도": won(base), "수입금액한도": won(rev), "일반한도": won(general_limit),
            "문화한도": won(culture_limit), "전통시장한도": won(market_limit),
            "한도": won(limit), "한도초과(기타사외유출)": won(over),
            "자산감액": won(max(0, over - (expensed - no_card_over)))}


def receipt_disallowed(year, items):
    """적격증빙 미수취 직부인(법인세법 제25조②, 영 제41조①): items=[(1회 지출액, 적격증빙 여부, 경조금 여부)].
    기준금액 초과 + 적격증빙 없음 → 손금불산입. 기준: 경조금 20만원, 그 외 2020 이전 1만원·2021 이후 3만원(2021.1.1. 이후 지출분)."""
    y = YEAR[year]
    return sum(a for a, ok, gift in items
               if not ok and a > (y["적격증빙_기준_경조금"] if gift else y["적격증빙_기준"]))


QUALIFIED = {"신용카드", "직불카드", "외국신용카드", "기명식선불카드", "직불전자지급수단", "기명식선불전자지급수단", "기명식전자화폐",
             "현금영수증", "세금계산서", "계산서", "매입자발행세금계산서", "매입자발행계산서", "원천징수영수증"}
CARDLIKE = {"신용카드", "직불카드", "외국신용카드", "기명식선불카드", "직불전자지급수단", "기명식선불전자지급수단", "기명식전자화폐"}


def receipt_check(items):
    """기업업무추진비 적격증빙 건별 판정(법인세법 제25조②③, 영 제41조, 지출일 기준).
    items=[{지출일, 금액, 증빙, 법인명의(카드류), 가맹점일치(카드류), 경조금, 국외현금불가피, 농어민송금명세제출, 미등록자용역(원천징수영수증)}]
    - 기준금액(영 §41①): 경조금 20만원, 그 외 3만원 — 2021.1.1. 전 지출분 1만원(영 31443 부칙§9). 초과분만 적격증빙 요구.
    - 신용카드등은 법인 명의(영 §41⑥), 다른 가맹점 명의 매출전표는 불인정(법 §25③, 영 §41⑤).
    - 원천징수영수증은 사업자등록 안 한 자의 용역만(영 §41④). 간이영수증·거래명세서·없음은 불인정.
    - 예외(법 §25② 단서, 영 §41②): 국외 현금 외 수단 없음, 농어민 직접 공급 + 금융회사 지급 + 송금명세서 제출.
    → {'부인합계', '건별': [{지출일, 금액, 판정, 근거}]}"""
    out, total = [], 0
    for it in items:
        amt, day = it["금액"], it["지출일"]
        base = 200_000 if it.get("경조금") else (_RECEIPT_OLD.value if day < _RECEIPT_REVISED.start.isoformat() else _RECEIPT_REVISED.value)
        kind = it.get("증빙", "없음")
        if amt <= base:
            r, why = "인정", f"1회 {amt:,}원 ≤ 기준 {base:,}원(영 §41①)"
        elif it.get("국외현금불가피"):
            r, why = "인정", "국외 현금 외 지출수단 없음(영 §41②1호)"
        elif it.get("농어민송금명세제출"):
            r, why = "인정", "농어민 직접 공급·금융회사 지급·송금명세서(영 §41②2호)"
        elif kind not in QUALIFIED:
            r, why = "부인", f"{kind} — 적격증빙 아님(법 §25②)"
        elif kind in CARDLIKE and it.get("법인명의") is False:
            r, why = "부인", "임직원 개인 명의 카드(영 §41⑥ 법인 명의만)"
        elif kind in CARDLIKE and it.get("가맹점일치") is False:
            r, why = "부인", "실제 공급자와 다른 가맹점 명의 매출전표(법 §25③, 영 §41⑤)"
        elif kind == "원천징수영수증" and not it.get("미등록자용역"):
            r, why = "부인", "원천징수영수증은 사업자등록 없는 자의 용역만(영 §41④)"
        else:
            r, why = "인정", f"{kind}(법 §25②)"
        if r == "부인": total += amt
        out.append({"지출일": day, "금액": amt, "증빙": kind, "판정": r, "근거": why})
    return {"부인합계": total, "건별": out}
