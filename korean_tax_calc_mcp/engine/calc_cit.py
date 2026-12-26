"""법인세 세무조정 계산 — 국세청 「법인세 신고안내」 계산 예시로 검증. 작성 Mia(윤승미)
한도·세율은 사업연도별 표(YEAR)에서 고른다(사실관계 시점의 법 적용). 표에 없는 연도는 법령 확인 후 추가.
플레이북: knowledge/07_법인세_신고안내_조사포인트.md
"""
import math
import re
from datetime import date, timedelta
from fractions import Fraction

from .calc import won
from . import calc_deadline as _DLN
from .errors import NoYearTable
from .exact import exact as _x, floor_won as _floor, round_won as _round, trunc_won, tier
from .periods import month_end_months_later, same_day_months_later

# 키 = 사업연도(개시일이 속하는 연도). 값은 모두 법제처 efYd=그해1231 원문 + 개정 부칙 적용시기 대조(2026-09-30, knowledge/16 §법인 연도표).
_T_OLD = [(200_000_000, 0.10), (20_000_000_000, 0.20), (math.inf, 0.22)]                                   # 제55조 2016·2017
_T_25 = [(200_000_000, 0.10), (20_000_000_000, 0.20), (300_000_000_000, 0.22), (math.inf, 0.25)]           # 2018~2022(법률 15222 부칙§2)
_T_24 = [(200_000_000, 0.09), (20_000_000_000, 0.19), (300_000_000_000, 0.21), (math.inf, 0.24)]           # 2023~(법률 19193 부칙§18)
_T_26 = [(200_000_000, 0.10), (20_000_000_000, 0.20), (300_000_000_000, 0.22), (math.inf, 0.25)]             # 2026.1.1. 이후 개시 (법률 21043, 2025.12.23. 개정, 부칙§3 — 법인세법 제55조①)
_REV_OLD = [(10_000_000_000, 0.002), (50_000_000_000, 0.001), (math.inf, 0.0003)]                          # 제25조 2019까지
_REV_NEW = [(10_000_000_000, 0.003), (50_000_000_000, 0.002), (math.inf, 0.0003)]                          # 2020~(법률 16833 부칙§2)
_REV_2020 = [(10_000_000_000, 0.0035), (50_000_000_000, 0.0025), (math.inf, 0.0006)]                       # 조특법 제136조④ 2020 지출분
_MIN_TAX = {"중소": 0.07, "유예1_3": 0.08, "유예4_5": 0.09,
            "일반": [(10_000_000_000, 0.10), (100_000_000_000, 0.12), (math.inf, 0.17)]}                   # 조특법 제132조① 2016~2025 동일


def _year(y):
    """사업연도 y의 표. 각 값의 조문·부칙 근거는 knowledge/16 '법인 연도표' 표."""
    d = {"세율": _T_OLD if y <= 2017 else _T_25 if y <= 2022 else _T_24 if y <= 2025 else _T_26,
         "접대비_명칭": "접대비" if y <= 2023 else "기업업무추진비",                       # 법률 19193 부칙§1 1호(제25조 2024.1.1.)
         "접대비_기본": {"중소": 24_000_000 if y <= 2019 else 36_000_000, "일반": 12_000_000},  # 2016 제25조① 괄호, 2017·2018 조특§136①, 2020~ 법률 16833
         "접대비_수입": _REV_2020 if y == 2020 else (_REV_OLD if y <= 2019 else _REV_NEW),
         "접대비_임대법인_50": y >= 2017,                                                    # 제25조①(2016.12.20.) 법률 14386 부칙§2
         "문화접대비_비율": 0.20,                                                            # 조특§136③ 각 연도 일몰 연장본
         "적격증빙_기준": 10_000 if y <= 2020 else 30_000, "적격증빙_기준_경조금": 200_000,   # 영§41① (영 31443 부칙§9: 2021.1.1. 이후 지출분)
         "승용차_상각한도": 8_000_000,                                                       # 제27조의2③
         "승용차_유지한도": 10_000_000 if y <= 2019 else 15_000_000,                         # 영§50조의2⑦ (영 30396 부칙§2: 2020.1.1. 이후 개시)
         "최저한세": _MIN_TAX,
         "기부금_명칭": ("법정", "지정") if y <= 2022 else ("특례", "일반"),                  # 법률 19193
         "기부금_이월기간": 5 if y <= 2017 else 10,                                          # 제24조⑤ 법률 16008 부칙§4②(2019.1.1. 이후 신고분)
         "기부금_이월우선": y >= 2019,                                                       # 제24조⑥ 법률 16833 부칙§4(2020.1.1. 이후 신고분)
         "기부금_사회적기업_비율": 0.3 if y >= 2026 else (0.2 if y >= 2018 else None),     # 제24조③2호: 2018~(법률 16008 부칙§4①) 20%, 2026~(법률 21217 부칙§3) 30%, 그 전 None(10%)
         "기부금_결손금한도": y >= 2021,                                                     # 제24조②2호(법률 17652 부칙§6: 2021.1.1. 이후 개시 사업연도 지출분)
         }
    if y == 2020: d["접대비_수입_법"] = _REV_NEW                                             # 조특§136⑤ 일할 안분용(법 제25조④2호 표)
    if y >= 2017:                                                                            # 제27조의2⑤(법률 14386), 영§50조의2⑮(영 27828)
        d["승용차_상각한도_임대"] = 4_000_000; d["승용차_유지한도_임대"] = 5_000_000
    if y in (2023, 2024): d["전통시장등_비율"] = 0.10                                        # 조특§136⑥ 법률(제19936호 부칙§35: 2024.1.1. 이후 신고분부터)
    if y == 2025: d["전통시장등_비율"] = 0.20                                                # 조특§136⑥ — 법률 제21223호 부칙§31: 2026.1.1. 이후 신고분부터 20% → 2025 사업연도 신고분 적용(시험 당시 법령으로 풀면 10%)
    if 2026 <= y <= 2028: d["전통시장등_비율"] = 0.20                                        # 조특§136⑥ 법률(온누리·지역사랑상품권 포함)
    if y >= 2024: d["승용차_번호판요건"] = True                                               # 영§50조의2④ 단서(영 34266 부칙§7: 2024.1.1. 이후 지출분)
    if y == 2025: d["세율_소규모"] = [(20_000_000_000, 0.19), (300_000_000_000, 0.21), (math.inf, 0.24)]  # 제55조①2호, 법률 20613 부칙§5 (2억 이하 구간 없음: 200억 이하 전액 19%)
    if y >= 2026: d["세율_소규모"] = [(20_000_000_000, 0.20), (300_000_000_000, 0.22), (math.inf, 0.25)]  # 제55조①2호(2025.12.23. 개정) 부칙§5 (2026.1.1. 이후 개시): 200억 이하 20%, 3천억 이하 40억+22%, 초과 656억+25%
    return d


YEAR = {y: _year(y) for y in range(2016, 2027)}  # 2016~2026 (2026: 법률 21043, 2025.12.23. 개정 법인세법 제55조)


def _tier(amount, tiers):
    """누진 구간 세액(부동소수 누적 그대로 — exact.tier 참고). 호출 쪽이 won()으로 원 미만 반올림."""
    return tier(amount, tiers, float_accumulate=True)


def months_in(start, end):
    """역에 따른 월수, 1월 미만 일수는 1월."""
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    n, y, m = 0, a.year, a.month
    while True:
        n += 1; m += 1
        if m > 12: y, m = y + 1, 1
        try: nxt = date(y, m, a.day)
        except ValueError: nxt = date(y, m + 1, 1) if m < 12 else date(y + 1, 1, 1)
        if nxt > b: return n


def corp_tax(base, year, months=12, small_rental=False):
    """법인세 산출세액(제55조). 1년 미만: {(과세표준×12/월수)×세율}×월수/12. small_rental=제60조의2①1호 법인.
    원 미만은 절사(세액의 원 미만 처리 규정은 없어 최종 금액에서만 버림 — 종전 반올림을 0.25.5에서 고침. 국고금 관리법 제47조는 과세표준 1원 미만·납부할 때 10원 미만). 분수로 계산해 부동소수 오차 없이 내림."""
    tiers = YEAR[year]["세율_소규모" if small_rental and "세율_소규모" in YEAR[year] else "세율"]
    return math.floor(tier(_x(base) * 12 / months, tiers) * months / 12)


def ent_term(year):
    """법인세법 제25조 명칭 — 2024.1.1. 이후 개시 사업연도부터 '기업업무추진비'(법률 제19193호, 2022.12.31.), 그 전 '접대비'."""
    return "기업업무추진비" if year >= 2024 else "접대비"


# 조특법 제136조⑥ 전통시장등 추가한도 — 적용 시기는 부칙마다 기준이 다르다(사업연도 개시일이 아님).
#   법률 제19936호(2023.12.31.) 부칙 제35조: 2024.1.1. 이후 과세표준을 신고하는 경우부터(전통시장, 10%)
#   법률 제21223호(2025.12.23.) 부칙 제31조: 2026.1.1. 이후 과세표준을 신고하는 경우부터(지역사랑상품권 추가, 20%)
#   제136조⑥ 시행본 대조(2026-11-15): 2026.1.1. 시행본 = 전통시장 + 지역사랑상품권 <신설 2023.12.31, 2025.12.23>,
#   2026.5.12. 시행본 = 전통시장 + 온누리상품권 + 지역사랑상품권 <… 2026.5.12> — 지역사랑상품권은 제21223호, 온누리상품권은 제21612호에서 들어감
#   법률 제21612호(2026.5.12.) 부칙 제4조: 시행일(2026.5.12.)이 속하는 과세연도에 지출하는 분부터(온누리상품권 추가)
# 비율 값은 연도표(YEAR)에서 읽는다 — 각 구간의 비율을 가진 대표 사업연도 키(2023: 19936 구간, 2026: 21223 구간).
_MARKET_BY_FILING = ((date(2026, 1, 1), 2026, ("전통시장", "지역사랑상품권"), "법률 제21223호 부칙 제31조"),
                     (date(2024, 1, 1), 2023, ("전통시장",), "법률 제19936호 부칙 제35조"))
_ONNURI_FROM = date(2026, 5, 12)          # 법률 제21612호 시행일 — 이 날이 속하는 사업연도의 지출분부터


def market_regime(filed: date, fy_end: date) -> dict:
    """신고일·사업연도 종료일 → {비율, 대상(성격 목록), 부칙}. 신고일이 2024.1.1. 전이면 추가한도 없음."""
    for since, ykey, kinds, basis in _MARKET_BY_FILING:
        if filed >= since:
            kinds = kinds + (("온누리상품권",) if fy_end >= _ONNURI_FROM else ())
            if "온누리상품권" in kinds:
                basis += "·법률 제21612호 부칙 제4조"
            return {"비율": YEAR[ykey]["전통시장등_비율"], "대상": kinds, "부칙": basis}
    return {"비율": 0, "대상": (), "부칙": "법률 제19936호 부칙 제35조(2024.1.1. 전 신고분은 추가한도 없음)"}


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


def jeoksu(movements, year_end):
    """movements=[(날짜, 증감액)] → 잔액×일수 합(일별 잔액, 기말 포함)."""
    mv = sorted(movements); total, bal = 0, 0
    for i, (d, amt) in enumerate(mv):
        bal += amt
        nxt = date.fromisoformat(mv[i + 1][0]) if i + 1 < len(mv) else date.fromordinal(date.fromisoformat(year_end).toordinal() + 1)
        total += bal * (nxt - date.fromisoformat(d)).days
    return total


def nonbusiness_interest(loans, unknown_creditor=None):
    """업무무관자산 등 관련 지급이자(법인세법 제28조①4호). loans=[(이자, 차입금적수)], unknown_creditor=(이자, 적수, 원천세)는 먼저 부인.
    → 지급이자 × min(1, 업무무관 적수 합 ÷ 차입금 적수)"""
    out = {}
    if unknown_creditor:
        i, _, wh = unknown_creditor
        out["채권자불분명 사채이자(상여)"] = i - wh; out["원천세(기타사외유출)"] = wh
    def f(unrelated_jeoksu):
        interest = sum(i for i, _ in loans); borrow = sum(j for _, j in loans)
        return {**out, "지급이자": interest, "차입금적수": borrow, "업무무관적수": unrelated_jeoksu,
                "손금불산입(기타사외유출)": interest * min(unrelated_jeoksu, borrow) // borrow}  # 원 미만 절사(책자 233쪽)
    return f


# ── 업무무관 가지급금 등 지급이자 판정(Claude 2026-10-28) ─────────────────────────
# 연도표 — 법제처 efYd=각 연도 1231 원문 대조(법인세법 제28조, 시행령 제51조·제53조·제55조·제106조, 시행규칙 제28조·제44조).
#  · 규칙 제44조 각 호(영 제53조① 단서 → 규칙 제28조① → 제44조): 2016~2026 1·2·3·4·5·6·7·8호 내용 같음
#    (2019.3.20. '사용인'→'직원' 용어 정비, 2021 '소득할 주민세'→'개인지방소득세', 2026 '제132조'→'제131조' 인용 정비).
#  · 7의2호(중소기업 직원 주택구입·전세자금 대여액) 신설 — 규칙 제774호(2020.3.13.) 부칙 제2조
#    "이 규칙은 2020년 1월 1일 이후 개시하는 사업연도분부터 적용한다." → 개시일 2020-01-01 이후 사업연도만.
#  · 동시 적용 순위(영 제55조 1·2·4·6호, 2016~2026 같음). 법률 조항은 2018 사업연도까지 법 제28조⑤,
#    2019.1.1. 이후 개시 사업연도부터 법 제28조③(법률 제16008호 2018.12.24. 부칙 제2조 일반적 적용례).
#  · 영 제53조②산식(지급이자 × 자산가액 합계(총차입금 한도) ÷ 총차입금), ③적수·동일인 가수금 상계, ④차입금 제외
#    (1호 금융회사 등 차입금, 2호 기업구매자금대출) — 2016~2026 문언 같음. 규칙 제28조②(약정 있어 상계 불가) 같음.
#  · 적수의 초일·말일: 영 제53조③은 "적수로 계산"만 정함 — 대여일 산입·회수일 불산입·사업연도 말일 산입(실무 관행)으로 계산하고 판단에 표시.
_NB_RULE_7_2_FROM = date(2020, 1, 1)

_NB_LOAN_KIND = {  # 입력 표기 → (구분, 영 제55조 순위)
    None: ("일반", 6), "일반": ("일반", 6), "차입금": ("일반", 6),
    "채권자불분명": ("채권자불분명", 1), "채권자불분명사채": ("채권자불분명", 1),
    "비실명": ("비실명", 2), "비실명채권": ("비실명", 2), "지급받은자불분명": ("비실명", 2),
    "건설자금": ("건설자금", 4), "건설자금이자": ("건설자금", 4),
    "기업구매자금": ("기업구매자금", 0), "기업구매자금대출": ("기업구매자금", 0),
    "금융회사제외차입금": ("금융회사제외차입금", 0),
}

_NB_TARGETS = {"대표이사": "임원", "대표자": "임원", "임원": "임원", "직원": "직원", "주주": "주주",
               "특수관계법인": "법인", "기타특수관계인": "기타", "비특수관계인": "비특수관계인"}

_NB_REASONS = {  # 사유 → 규칙 제44조 호(None이면 가지급금 등에 포함)
    "업무무관대여": None, "가지급금": None, "기타": None,
    "미지급소득세대납": "1호", "국외투자법인비용대납": "2호", "우리사주취득자금": "3호", "퇴직금전환금": "4호",
    "대표자상여소득세대납": "5호", "급료가불": "6호", "경조사비대여": "7호", "학자금대여": "7호",
    "주택자금대여": "7의2호", "자산관리공사출자법인대여": "8호",
}


def _nb_d(s, what):
    try:
        return date.fromisoformat(str(s))
    except ValueError:
        raise ValueError(f"{what} 날짜 형식 확인 필요(YYYY-MM-DD): {s}")


def _nb_jeoksu(moves, fs, fe):
    """[(date, 증감)] → 사업연도(fs~fe) 잔액 적수. 대여일 산입·회수일 불산입·말일 산입. 개시 전 증감은 개시일 잔액."""
    mv = sorted(moves)
    bal = sum(a for d, a in mv if d < fs)
    pts = [(d, a) for d, a in mv if fs <= d <= fe]
    total, cur = 0, fs
    for d, a in pts:
        if bal < 0:
            raise ValueError("잔액이 음수 — 증감 입력 확인 필요")
        total += bal * (d - cur).days
        bal += a; cur = d
    if bal < 0:
        raise ValueError("잔액이 음수 — 증감 입력 확인 필요")
    return total + bal * ((fe - cur).days + 1)


def _nb_ledger(who, moves, fs, fe, deposit=False):
    """별지 제26호서식(을) ①연월일~⑦적수 행 — 같은 날 증감은 한 행, 개시 전 증감은 개시일 전기이월 행.
    가지급금은 증가=③차변·감소=④대변, 가수금은 증가=④대변·감소=③차변. Σ⑦ = _nb_jeoksu(moves)."""
    days = {}
    for d, a in moves:
        if d > fe:
            continue
        days.setdefault(max(d, fs), []).append((d < fs, a))
    rows, bal = [], 0
    keys = sorted(days)
    for k, d in enumerate(keys):
        up = sum(a for _, a in days[d] if a > 0)
        down = -sum(a for _, a in days[d] if a < 0)
        bal += up - down
        nxt = keys[k + 1] if k + 1 < len(keys) else fe + timedelta(days=1)
        n = (nxt - d).days
        carry = all(pre for pre, _ in days[d])
        what = "전기이월" if carry else ("증가" if up and not down else "감소" if down and not up else "증감")
        dr, cr = (down, up) if deposit else (up, down)
        rows.append({"이름": who, "일자": d.isoformat(), "적요": f"{who} {('가수금 ' if deposit else '')}{what}",
                     "차변": dr, "대변": cr, "잔액": bal, "일수": n, "적수": bal * n})
    return rows


def _nb_moves(item, amount, fs, fe, label):
    """금액·지급일·회수일 또는 movements → [(date, 증감)]."""
    mvs = item.get("movements")
    if mvs:
        out = []
        for m in mvs:
            d = m.get("일자", m.get("date")); a = m.get("증감", m.get("amount"))
            if d is None or a is None:
                raise ValueError(f"{label}: movements 항목은 {{일자, 증감}}")
            out.append((_nb_d(d, label), int(a)))
        return out
    if amount is None or not item.get("지급일", item.get("일자")):
        raise ValueError(f"{label}: 금액과 지급일(또는 movements [{{일자, 증감}}]) 필요")
    out = [(_nb_d(item.get("지급일", item.get("일자")), label), int(amount))]
    back = item.get("회수일", item.get("반환일"))
    if back:
        bd = _nb_d(back, label)
        if bd < out[0][0]:
            raise ValueError(f"{label}: 회수일이 지급일보다 앞섬")
        out.append((bd, -int(amount)))
    return out


def _nb_advance(i, a, fs):
    """규칙 제44조 각 호 판정 → (포함액 또는 None(=movements 그대로), 제외액, 판단, 근거)."""
    label = f"가지급금[{i}]"
    t = a.get("대상"); why = a.get("사유", "업무무관대여")
    if t not in _NB_TARGETS:
        raise ValueError(f"{label}: 대상은 {', '.join(_NB_TARGETS)} 중 하나")
    if why not in _NB_REASONS:
        raise ValueError(f"{label}: 사유는 {', '.join(_NB_REASONS)} 중 하나")
    amt = a.get("금액")
    amt = None if amt is None else int(amt)
    ho = _NB_REASONS[why]
    whole_out = lambda msg, basis: (0, amt, msg, basis)
    whole_in = lambda msg, basis: (amt, 0, msg, basis)
    if _NB_TARGETS[t] == "비특수관계인":
        return whole_out("특수관계인이 아닌 자에 대한 대여 — 법 제28조①4호나목 가지급금 등 아님", "법인세법 제28조①4호나목")
    if ho is None:
        return whole_in("특수관계인에게 업무와 관련 없이 지급한 가지급금 등 — 적수 포함", "법인세법 제28조①4호나목, 시행령 제53조①")
    rule = f"시행규칙 제44조 {ho}(영 제53조① 단서, 규칙 제28조①)"
    need_amt = ho in ("1호", "6호")
    if need_amt and (amt is None or a.get("movements")):
        raise ValueError(f"{label}: {why}는 한도 비교가 필요해 금액·지급일·회수일로 입력(movements 불가)")
    if ho in ("6호", "7호", "7의2호") and _NB_TARGETS[t] != "직원":
        return whole_in(f"{why}: {ho}는 직원(2019.3.20. 전 문언 '사용인') 대상 — {t}이면 제외 안 됨", rule)
    if ho == "1호":
        try:
            tax, unpaid, inc = int(a["총결정세액"]), int(a["미지급소득"]), int(a["종합소득금액"])
        except KeyError:
            raise ValueError(f"{label}: 미지급소득세대납은 총결정세액·미지급소득·종합소득금액 필요(규칙 제44조1호 산식)")
        if inc <= 0:
            raise ValueError(f"{label}: 종합소득금액은 0보다 커야 함")
        lim = tax * unpaid // inc
        out = min(amt, lim)
        return (amt - out, out, f"미지급소득 소득세 대납 — 한도 {tax:,} × {unpaid:,} ÷ {inc:,} = {lim:,}원까지 제외, "
                f"초과 {amt - out:,}원은 가지급금 등(해당 소득을 실제 지급할 때까지의 기간에 한정 — 회수일에 실제 지급일 입력)", rule)
    if ho == "3호":
        if "해당법인주식" not in a:
            raise ValueError(f"{label}: 우리사주취득자금은 해당법인주식(우리사주조합이 설립된 회사 주식 여부, true/false) 필요")
        if a["해당법인주식"]:
            return whole_out("우리사주조합(원)에게 해당 회사 주식 취득자금 대여 — 제외(상환할 때까지)", rule)
        return whole_in("우리사주조합이 설립된 회사가 아닌 회사(자회사 등) 주식 취득자금 — 3호 아님, 가지급금 등 포함", rule)
    if ho == "6호":
        if "월정급여" not in a:
            raise ValueError(f"{label}: 급료가불은 월정급여 필요(규칙 제44조6호 '월정급여액의 범위')")
        m = int(a["월정급여"]); out = min(amt, m)
        return (amt - out, out, f"직원 급료 가불 — 월정급여 {m:,}원 범위 제외, 초과 {amt - out:,}원은 가지급금 등", rule)
    if ho == "7의2호":
        if fs < _NB_RULE_7_2_FROM:
            return whole_in("중소기업 직원 주택자금 대여 제외(7의2호)는 2020.1.1. 이후 개시 사업연도부터(규칙 제774호 부칙 제2조) — 이 사업연도는 포함",
                            "시행규칙 제44조(2020.3.13. 개정 전)")
        if "중소기업" not in a or "지배주주등" not in a:
            raise ValueError(f"{label}: 주택자금대여는 중소기업(조특령 제2조)·지배주주등 여부(true/false) 필요")
        if a["중소기업"] and not a["지배주주등"]:
            return whole_out("중소기업 직원(지배주주등 아님) 주택구입·전세자금 대여 — 제외", rule)
        return whole_in("중소기업이 아니거나 지배주주등인 직원 — 7의2호 아님, 가지급금 등 포함", rule)
    return whole_out(f"{why} — 규칙 제44조 {ho} 해당, 제외(각 호의 기간 한정 — 회수일로 기간 입력)", rule)


_NB_EMPLOYEE_ONLY = ("6호", "7호", "7의2호")      # 규칙 제44조 중 직원 여부가 결론을 바꾸는 호


def _nb_related(i, a, company, case, fe):
    """가지급금 상대방 ↔ 법인(company)의 법인세법 특수관계인 판정(법 제2조12호, 영 제2조⑧ — 2019.2.12. 전 영 제87조①,
    2019.2.12.~2023.12.31. 영 제2조⑤; 법 제2조12호는 2019.1.1. 시행, 그 전 법 제52조①) → (대상, 판정 정보). 판정은 related.judge_pair(law="법인")를 그대로 쓴다.
    기준일: advance.기준일, 없으면 사업연도 종료일. 대상과 판정이 어긋나면 ValueError(입력 확인 필요) — 덮어쓰지 않는다."""
    from ..audit.agents import related as _rel
    from ..audit.agents.related_intake import norm_name
    label = f"가지급금[{i}]"
    other = norm_name(a["상대방"])
    if other not in case["people"]:
        raise ValueError(f"{label}: 상대방 {other}이(가) relations.people에 없음 — 관계 자료에 넣거나 대상을 직접 입력")
    if other == company:
        raise ValueError(f"{label}: 상대방이 법인 자신({company})")
    on = str(a.get("기준일") or fe.isoformat())[:10]
    _nb_d(on, f"{label}.기준일")
    case["_notes"], case["_livelihood"] = [], []
    hits = _rel.judge_pair(case, company, other, "법인", on)
    name, jo, _ = _rel._cite_fixed("법인", on)
    for h in hits:  # 기준일 시행 조문 위치로 표기(호 번호 유지)
        h["근거"] = re.sub(r"법인세법 시행령 제2조⑧|법인세 특수관계인", f"{name} {jo}", h["근거"])
    shared = [{k: v for k, v in r.items() if k != "세법"} for r in case.get("_livelihood", [])]
    for r in shared:
        if r.get("근거"): r["근거"] = re.sub(r"법인세법 시행령 제2조⑧", f"{name} {jo}", r["근거"])
    if not hits:  # 생계를 함께하는 친족(⑧3호) 사실관계가 모자라면 비특수관계인으로 넘기지 않는다
        todo = [r for r in shared if r["결론"] == "입력 확인 필요"]
        if todo:
            r = todo[0]
            raise ValueError(f"{label}: {other}↔{r['상대방']} 생계를 함께하는 친족({name} {jo}3호) 판정 입력 확인 필요 — "
                             f"{'; '.join(r['사유'])} / 확인할 항목: {', '.join(r.get('확인할_항목', []))} / "
                             f"필요 자료: {' · '.join(r.get('필요_자료', []))}")
    notes = list(case.get("_notes", []))
    corp_other = case["people"][other].get("구분") == "법인"
    roles = []
    if hits:
        if corp_other:
            roles = ["특수관계법인"]
        else:
            if other in (case.get("officers") or {}).get(company, []): roles.append("임원")
            if other in (case.get("employees") or {}).get(company, []): roles.append("직원")
            if _rel.direct(case["stakes"], other, company) > 0: roles.append("주주")
    if not hits:
        derived = "비특수관계인"
    elif corp_other:
        derived = "특수관계법인"
    elif not roles:
        derived = "기타특수관계인"
    else:
        derived = roles[0]
    info = {"상대방": other, "법인": company, "기준일": on, "특수관계": bool(hits),
            "판정_대상": derived, "역할": roles, "호": [h["근거"] for h in hits], "내용": [h["내용"] for h in hits],
            **({"참고": notes} if notes else {}), **({"생계를_함께하는_친족": shared} if shared else {})}
    ho = _NB_REASONS.get(a.get("사유", "업무무관대여"))
    given = a.get("대상")
    if given is None:
        if "직원" in roles and len(roles) > 1 and ho in _NB_EMPLOYEE_ONLY:
            raise ValueError(f"{label}: 상대방 {other}의 역할이 {'·'.join(roles)}로 여럿이고 사유({a.get('사유')})는 직원 여부로 결론이 갈림 — 대상 직접 입력")
        target = derived
    else:
        if given not in _NB_TARGETS:
            raise ValueError(f"{label}: 대상은 {', '.join(_NB_TARGETS)} 중 하나")
        g_rel = _NB_TARGETS[given] != "비특수관계인"
        if g_rel != bool(hits):
            why = "; ".join(f"{h['근거']}: {h['내용']}" for h in hits) or "주어진 관계 자료로는 특수관계 해당 없음"
            raise ValueError(f"{label}: 대상={given}인데 {company}↔{other} 법인세법 특수관계 판정은 "
                             f"{'해당' if hits else '해당 없음'}({why}) — 대상 또는 relations 확인 필요")
        if hits and ho in _NB_EMPLOYEE_ONLY and (_NB_TARGETS[given] == "직원") != ("직원" in roles):
            raise ValueError(f"{label}: 대상={given}인데 relations.employees[{company}]의 {other} 직원 여부와 다름 — "
                             f"규칙 제44조 {ho}는 직원 여부로 결론이 갈려 확인 필요")
        if hits and _NB_TARGETS[given] != _NB_TARGETS.get(derived) and not (derived == "기타특수관계인"):
            info["경고"] = f"대상={given}, 관계 자료로 본 역할={derived} — 결론(특수관계·직원 여부)은 같아 대상 그대로 씀"
        target = given
    law_ref = "법인세법 제2조제12호" if on >= "2019-01-01" else "법인세법 제52조①"
    if hits:
        msg = (f"{company}↔{other} 법인세법 특수관계인(기준일 {on}): " +
               "; ".join(f"{h['근거']} — {h['내용']}" for h in hits) + f" → 대상 {target}")
        basis = ", ".join([law_ref, *dict.fromkeys(re.sub(r"\(.*", "", h["근거"]) for h in hits)])
    else:
        msg = f"{company}↔{other} 법인세법 특수관계 해당 없음(기준일 {on}, 주어진 관계 자료 기준 — {name} {jo} 각 호 미해당) → 대상 {target}"
        basis = f"{law_ref}, {name} {jo}"
    if info.get("경고"):
        msg += f" [경고: {info['경고']}]"
    info["판단"], info["근거"] = msg, basis
    return target, info


def nonbusiness_interest_judge(loans, advances=None, deposits=None, nonbusiness_jeoksu=0, year=None,
                               fiscal_start=None, fiscal_end=None, company=None, relations=None):
    # 2027 사업연도: 제28조·영 제51조·제53조·제55조·규칙 제28조·제44조가 2027.1.1. 시행본에서 그대로(engine/verified2027.py)
    """법 제28조① 각 호 지급이자 손금불산입 판정 — 영 제55조 순위, 영 제53조 가지급금 적수·가수금 상계·차입금 제외."""
    advances, deposits = list(advances or []), deposits or []
    if (advances or deposits) and year is None and fiscal_start is None:
        raise ValueError("가지급금·가수금을 넣으면 year(사업연도, 개시일이 속하는 연도) 또는 fiscal_start 필요")
    if fiscal_start:
        fs = _nb_d(fiscal_start, "fiscal_start")
    else:
        fs = date(year or 2026, 1, 1)
    if fiscal_end:
        fe = _nb_d(fiscal_end, "fiscal_end")
    else:
        try:
            fe = date.fromordinal(fs.replace(year=fs.year + 1).toordinal() - 1)
        except ValueError:
            fe = date(fs.year + 1, 2, 28)
    if not (fs <= fe and (fe - fs).days < 366):
        raise ValueError("사업연도 기간 확인 필요(1년 이내)")
    if year is not None and fs.year != year:
        raise ValueError(f"year({year})와 fiscal_start({fs})의 연도가 다름 — year는 사업연도 개시일이 속하는 연도")
    if not (2016 <= fs.year <= 2027):
        raise NoYearTable(f"{fs.year} 사업연도 — 2016~2027만 지원(추정 계산 안 함)")
    ydays = (fe - fs).days + 1
    judge = []

    # 1) 차입금 구분·적수
    rows, by = [], {1: 0, 2: 0, 4: 0}
    unclear = []
    interest, borrow = 0, 0
    for i, l in enumerate(loans):
        kind = l.get("kind")
        if kind not in _NB_LOAN_KIND:
            raise ValueError(f"loans[{i}].kind는 {', '.join(k for k in _NB_LOAN_KIND if k)} 중 하나")
        name, order = _NB_LOAN_KIND[kind]
        it = int(l["interest"])
        if order in (1, 2, 4):
            by[order] += it
            if order in (1, 2):
                unclear.append((order, it, l.get("withholding")))
            row = {"차입금": i, "구분": name, "지급이자": it, "처리": f"영 제55조 {order}호 순위로 먼저 손금불산입, 업무무관 산식의 지급이자·차입금에서 뺌"}
            if l.get("jeoksu") is not None:   # 서식 26(갑) ⑪·⑭(<17>)용 — 산식에는 쓰지 않음
                row["적수"] = int(l["jeoksu"])
            elif l.get("principal") is not None and l.get("days") is not None:
                row["적수"] = int(l["principal"]) * int(l["days"])
            elif l.get("rate"):
                row["적수"] = round(it * ydays / float(l["rate"]))
            if l.get("rate"):
                row["이자율"] = float(l["rate"])
            rows.append(row)
            continue
        if order == 0:
            rows.append({"차입금": i, "구분": name, "지급이자": it,
                         "처리": "총차입금에서 제외(영 제53조④" + ("2호 기업구매자금대출)" if name == "기업구매자금" else "1호 금융회사 등 차입금)") + " — 이자도 산식에서 뺌"})
            continue
        if l.get("jeoksu") is not None:
            j = int(l["jeoksu"]); how = "입력 적수"
        elif l.get("principal") is not None and l.get("days") is not None:
            j = int(l["principal"]) * int(l["days"]); how = f"원금 {int(l['principal']):,} × {int(l['days'])}일"
        elif l.get("rate"):
            j = round(it * ydays / float(l["rate"])); how = f"이자 {it:,} ÷ 이자율 {float(l['rate'])} × {ydays}일"
        else:
            raise ValueError(f"loans[{i}]: 차입금 적수(jeoksu) 또는 원금·일수(principal·days) 또는 이자율(rate) 필요")
        interest += it; borrow += j
        rows.append({"차입금": i, "구분": "일반", "지급이자": it, "적수": j, "적수_계산": how,
                     **({"이자율": float(l["rate"])} if l.get("rate") else {})})

    # 2) 가지급금 등 적수(동일인별) — 상대방이 있으면 법인세법 특수관계인 판정으로 대상을 정하거나 대조
    rels = {}
    if any(a.get("상대방") for a in advances):
        if not company or not relations:
            raise ValueError("가지급금에 상대방을 넣으면 company(법인 이름)와 relations(related_judge 관계 자료) 필요")
        if company not in relations["people"] or relations["people"][company].get("구분") != "법인":
            raise ValueError(f"company {company}이(가) relations.people에 법인으로 없음")
        for i, a in enumerate(advances):
            if a.get("상대방"):
                t, info = _nb_related(i, a, company, relations, fe)
                advances[i] = {**a, "대상": t}
                rels[i] = info
    adv_rows, persons, di_moves = [], {}, {}
    for i, a in enumerate(advances):
        incl, excl, msg, basis = _nb_advance(i, a, fs)
        if i in rels:
            msg, basis = f"{rels[i]['판단']} / {msg}", f"{rels[i]['근거']}, {basis}"
        who = a.get("이름") or (rels[i]["상대방"] if i in rels else None) or a.get("대상")
        if incl is None or (a.get("movements") and incl and not excl):
            # movements가 있고 전액 포함(제외액 0)이면 입력한 일자별 증감 그대로 — 금액으로 덮어쓰지 않는다
            mv = _nb_moves(a, None, fs, fe, f"가지급금[{i}]")
        elif incl == 0:
            mv = []
        else:
            mv = [(d, incl if x > 0 else -incl) for d, x in _nb_moves(a, incl, fs, fe, f"가지급금[{i}]")]
        j = _nb_jeoksu(mv, fs, fe) if mv else 0
        persons.setdefault(who, {"가지급금적수": 0, "가수금적수": 0, "상계불가_가수금적수": 0})["가지급금적수"] += j
        di_moves.setdefault(who, []).extend({"date": d.isoformat(), "amount": x} for d, x in mv)
        adv_rows.append({"가지급금": i, "대상": a.get("대상"), "이름": who, "사유": a.get("사유", "업무무관대여"),
                         **({"금액": a["금액"]} if "금액" in a else {}), "제외액": "전액" if excl is None else excl,
                         "포함액": "movements 전액" if incl is None else incl,
                         "적수": j, "판단": msg, "근거": basis,
                         **({"특수관계_판정": rels[i]} if i in rels else {})})
    dep_moves = {}
    for i, dpo in enumerate(deposits):
        who = dpo.get("이름") or dpo.get("대상")
        if not who:
            raise ValueError(f"가수금[{i}]: 이름 또는 대상 필요(동일인 상계)")
        dmv = _nb_moves(dpo, dpo.get("금액"), fs, fe, f"가수금[{i}]")
        j = _nb_jeoksu(dmv, fs, fe)
        p = persons.setdefault(who, {"가지급금적수": 0, "가수금적수": 0, "상계불가_가수금적수": 0})
        p["상계불가_가수금적수" if dpo.get("상계불가") else "가수금적수"] += j
        if not dpo.get("상계불가"):
            dep_moves.setdefault(who, []).extend(dmv)
    per = []
    adv_total = 0
    for who, p in persons.items():
        net = max(0, p["가지급금적수"] - p["가수금적수"])
        adv_total += net
        per.append({"이름": who, **p, "상계후_적수": net})
    if deposits:
        judge.append("동일인 가지급금 등과 가수금은 적수로 상계(영 제53조③ 후단), 가수금이 더 크면 0. "
                     "발생 시 상환기간·이자율 약정이 있어 상계할 수 없는 가수금은 상계하지 않음(규칙 제28조②).")
    if rels:
        judge.append("특수관계인 판정(법인세법 기준, 주어진 relations 자료 기준): " + "; ".join(
            f"{v['상대방']} → {v['판정_대상'] if v['특수관계'] else '비특수관계인'}"
            f"({', '.join(v['호']) if v['호'] else '각 호 미해당'}, 기준일 {v['기준일']})" for v in rels.values()))
    if advances:
        judge.append("적수: 영 제53조③은 '적수로 계산'만 정함 — 대여일 산입·회수일 불산입·사업연도 말일 산입으로 계산(실무 관행).")

    # 3) 영 제55조 순위
    asset = int(nonbusiness_jeoksu) + adv_total
    if interest and not borrow:
        raise ValueError("업무무관 산식 대상 지급이자가 있는데 차입금 적수가 0 — 입력 확인 필요")
    used = min(asset, borrow)
    nb = interest * used // borrow if borrow else 0   # 원 미만 절사
    if asset > borrow:
        judge.append(f"업무무관자산·가지급금 적수 {asset:,}가 총차입금 적수 {borrow:,}보다 커서 총차입금을 한도로 함(영 제53조② 산식 괄호, 법 제28조①4호 괄호) — 지급이자 전액 {interest:,}원")
    law_order = "법인세법 제28조⑤" if fs.year <= 2018 else "법인세법 제28조③"
    steps = []
    for order, name, basis in ((1, "채권자불분명 사채이자", "법 제28조①1호, 영 제51조①"),
                               (2, "지급받은 자 불분명 채권·증권 이자(비실명)", "법 제28조①2호, 영 제51조②")):
        amt = by[order]
        if not amt:
            continue
        whs = [w for o, _, w in unclear if o == order]
        if all(w is not None for w in whs):
            wh = sum(int(w) for w in whs)
            steps.append({"순위": order, "구분": name, "손금불산입": amt, "근거": basis,
                          "소득처분": [{"금액": amt - wh, "처분": "대표자 상여(귀속 불분명, 영 제106조①1호 단서)"},
                                    {"금액": wh, "처분": "기타사외유출(원천징수세액 상당액, 영 제106조①3호라목)"}]})
        else:
            steps.append({"순위": order, "구분": name, "손금불산입": amt, "근거": basis,
                          "소득처분": [{"금액": amt, "처분": "대표자 상여 — 단, 원천징수세액 상당액은 기타사외유출(영 제106조①1호 단서·3호라목); "
                                                        "loans[].withholding을 넣으면 나눠 줌"}]})
    if by[4]:
        steps.append({"순위": 4, "구분": "건설자금이자(특정차입금)", "손금불산입": by[4], "근거": "법 제28조①3호, 영 제52조",
                      "소득처분": [{"금액": by[4], "처분": "유보(해당 자산 원가)"}]})
    steps.append({"순위": 6, "구분": "업무무관자산·가지급금 등 지급이자", "손금불산입": nb, "근거": "법 제28조①4호, 영 제53조②",
                  "산식": f"{interest:,} × min({asset:,}, {borrow:,}) ÷ {borrow:,}" if borrow else "지급이자 0",
                  "소득처분": [{"금액": nb, "처분": "기타사외유출(영 제106조①3호마목)"}]})
    total = by[1] + by[2] + by[4] + nb
    r = {"손금불산입_합계": total,
         "채권자불분명 사채이자": by[1], "비실명 채권·증권이자": by[2], "건설자금이자(유보)": by[4],
         "지급이자": interest, "차입금적수": borrow, "업무무관적수": asset,
         "업무무관자산적수(입력)": int(nonbusiness_jeoksu), "가지급금적수(상계후)": adv_total,
         "손금불산입(기타사외유출)": nb}
    # 별지 제26호서식(을) 3. ⑧가지급금 등·⑨가수금 등 적수 행(사람별, 일자순) — 서식 (갑) ④ = ⑧계 − ⑨계 + 가수금_상계초과적수
    ledger_adv, ledger_dep = [], []
    for who, mvs in di_moves.items():
        if mvs:
            ledger_adv += _nb_ledger(who, [(date.fromisoformat(m["date"]), m["amount"]) for m in mvs], fs, fe)
    for who, mvs in dep_moves.items():
        ledger_dep += _nb_ledger(who, mvs, fs, fe, deposit=True)
    calc_ = {"사업연도": f"{fs.isoformat()}~{fe.isoformat()}", "적용순서": steps, "차입금": rows,
             "가지급금": adv_rows, "동일인별": per,
             "업무무관자산적수": int(nonbusiness_jeoksu),
             "가지급금적수_합계": sum(p["가지급금적수"] for p in persons.values()),
             "가수금적수_합계": sum(p["가수금적수"] for p in persons.values()),
             "가수금_상계초과적수": sum(max(0, p["가수금적수"] - p["가지급금적수"]) for p in persons.values()),
             "불분명이자_합계": by[1] + by[2],
             "적수표": {"가지급금": ledger_adv, "가수금": ledger_dep},
             "순위_근거": f"{law_order}, 시행령 제55조(채권자불분명 → 비실명 → 건설자금 → 업무무관)"}
    pointer = None
    has_gajib = any(v for v in di_moves.values())
    has_gupum = any(v for v in dep_moves.values())
    if has_gajib or has_gupum:
        pointer = {"도구": "deemed_interest",
                   "안내": "같은 가지급금 등(규칙 제44조 제외분은 영 제89조⑤ 단서로 인정이자에서도 제외)에 인정이자를 계산하려면 "
                         "사람별 movements를 deemed_interest에 넣는다. 이자율은 가중평균차입이자율 원칙, 예외 시 당좌대출이자율(영 제89조③). "
                         "가수금이 있으면 deposits에도 사람별 가수금[{date, amount(원, 입금 +, 반환 -), offset_blocked(상계 불가 여부), 이름?}]을 넣는다.",
                   "movements_사람별": {k: v for k, v in di_moves.items() if v},
                   "deposits_사람별": {k: v for k, v in dep_moves.items() if v} if has_gupum else {},
                   "year_end": fe.isoformat(), "fiscal_start": fs.isoformat()}
    return r, calc_, judge, pointer


def depreciation(assets):
    """개별 자산별 시부인(법인세법 제23조). assets={자산: (상각범위액, 회사계상액)} — 자산 간 상계 안 함."""
    rows = {k: c - r for k, (r, c) in assets.items()}
    return {"자산별": rows, "손금불산입(유보)": sum(v for v in rows.values() if v > 0)}


def depreciation_recover(prior_disallowed, limit, booked):
    """전기 부인누계는 당기 시인부족액 한도로 추인(시행령 제32조①)."""
    short = max(0, limit - booked)
    return {"추인(△유보)": min(prior_disallowed, short), "차기이월": prior_disallowed - min(prior_disallowed, short)}


# 법인세법 제27조의2③2호(법률 제22148호, 2026.12.22. 공포·2027.1.1. 시행) — 감가상각비(상당액) 연 한도.
#   부칙 제7조: 시행 전에 취득하거나 임차한 업무용승용차는 종전(800만원). 부동산임대업 주업 등 법인은 400만원(같은 조 ⑤, 종전과 같음).
CAR_CAP_NEW_FROM = date(2027, 1, 1)
CAR_CAP_NEW = {"전기": 10_000_000, "수소": 10_000_000, "그밖": 7_000_000}


def car_depreciation_cap(acquired_on, vehicle_type):
    """취득·임차일과 차량 구분 → (연 한도, 설명). 2027.1.1. 전 취득·임차 차량은 종전 800만원."""
    if acquired_on < CAR_CAP_NEW_FROM:
        return 8_000_000, f"취득·임차일 {acquired_on.isoformat()} — 2027.1.1. 전 차량은 종전 800만원(법률 제22148호 부칙 제7조)"
    cap = CAR_CAP_NEW[vehicle_type]
    kind = "전기자동차·수소전기자동차 1,000만원(제27조의2③2호가목)" if cap == 10_000_000 else "그 밖의 업무용승용차 700만원(제27조의2③2호나목)"
    return cap, f"취득·임차일 {acquired_on.isoformat()} — 2027.1.1. 이후 취득·임차 차량: {kind}"


def business_car(year, upkeep, depreciation_amt, booked_depreciation, log_kept, business_ratio=None, months=12, rental_corp=False,
                 plate_ok=True, dep_cap=None):
    """업무용승용차(법인세법 제27조의2, 2016.1.1. 이후 개시 사업연도). 감가상각 5년 정액 강제.
    운행기록 작성: 업무사용비율 그대로. 미작성: min(1, 기준 ÷ 총비용) — 기준 2019 이전 1,000만·2020 이후 1,500만, 임대법인(2017~) 500만.
    plate_ok=False: 2024.1.1. 이후 지출분은 전용번호판 미부착 시 업무사용금액 0원(영 제50조의2④ 단서).
    dep_cap: 감가상각비 연 한도를 취득·임차일·차량 구분으로 고른 값(car_depreciation_cap) — None이면 연도표(800만원). 임대법인 400만원은 그대로."""
    y = YEAR[year]
    total = upkeep + depreciation_amt
    cap_key = "승용차_유지한도_임대" if rental_corp and "승용차_유지한도_임대" in y else "승용차_유지한도"
    ratio = business_ratio if log_kept else min(1, y[cap_key] * months / 12 / total)
    if not plate_ok and y.get("승용차_번호판요건"): ratio = 0
    out = {"업무사용비율": ratio, "감가상각 미계상 손금산입(유보)": depreciation_amt - booked_depreciation}
    out["유지비 손금불산입(상여)"] = won(upkeep * (1 - ratio))
    out["감가상각 사적사용 손금불산입(상여)"] = won(depreciation_amt * (1 - ratio))
    biz_dep = depreciation_amt * ratio
    cap = y["승용차_상각한도_임대" if rental_corp and "승용차_상각한도_임대" in y else "승용차_상각한도"]
    if dep_cap is not None and not (rental_corp and "승용차_상각한도_임대" in y):
        cap = dep_cap
    out["감가상각 한도초과(유보)"] = won(biz_dep - min(biz_dep, cap * months / 12))
    return out


def pension(estimate, book_reserve, reserve_disallowed, deposits_end, prior_reserve, prior_disallowed, withdrawn, booked, dc_reserve=0):
    """퇴직연금부담금 조정(시행령 제44조의2④, 별지 제33호). 신고조정 기준.
    ⑥ 누적한도 = 추계액 − (장부 충당금 − DC 설정분 − 충당금 부인누계)
    ⑦ 이미 손금산입 = 기초 충당금 등 − 부인누계 − 기중 수령·해약
    ⑧ 한도 = ⑥ − ⑦, ⑨ 손금산입대상 = 기말 예치금 − ⑦, ⑩ = min(⑧, ⑨), ⑫ = ⑩ − 회사계상"""
    cum = estimate - (book_reserve - dc_reserve - reserve_disallowed)
    already = prior_reserve - prior_disallowed - withdrawn
    limit, target = cum - already, deposits_end - already
    allowed = max(0, min(limit, target))
    return {"누적한도": cum, "이미손금산입": already, "한도": limit, "손금산입대상": target, "손금산입범위": allowed,
            "조정": allowed - booked,  # 음수 = 손금불산입(유보), 양수 = 추가 손금산입(△유보, 신고조정)
            }


def bad_debt_allowance(receivables, loss_rate, set_amount, prior_disallowed=0):
    """대손충당금 한도(법인세법 제34조, 시행령 제61조②): 채권잔액 × max(1%, 대손실적률). 한도초과 손금불산입(유보).
    전기 한도초과액은 당기 충당금 환입으로 손금 추인(△유보, 총액법 가정)."""
    limit = won(receivables * max(0.01, loss_rate))
    return {"한도": limit, "한도초과(유보)": max(0, set_amount - limit), "전기초과 추인(△유보)": prior_disallowed}


def donation(base_income, carried_loss, special, general, special_carry=0, general_carry=0, sme=True, social_enterprise=False,
             year=None, carry_first=None, social_ratio=None):
    """기부금 손금산입 한도(법인세법 제24조). base_income=기준소득금액(기부금 손금산입 전 소득, 양도손익 제외).
    year=None(종전 호출): 결손금 차감 비중소 기준소득 80% 한도, 이월분 먼저, 사회적기업 20%.
    year 지정: 연도표 — 결손금 차감 한도는 2021 이후 개시 사업연도만(제13조 한도율 60%/80%, 그 전은 전액 차감),
    이월분 먼저 공제는 2019 사업연도부터(그 전은 당기분 먼저, 남은 한도에서 이월분), 사회적기업 일반한도율은 연도별(2017 이전 없음→10%, 2018~2025 20%, 2026~ 30%).
    carry_first·social_ratio: 신고일로 고른 값(도구가 filing_date·fy_end로 정함) — None이면 연도표."""
    _cf, _sr = carry_first, social_ratio
    if year is None:
        cap_ratio, carry_first = (1.0 if sme else 0.8), True
        social_ratio = YEAR[2018]["기부금_사회적기업_비율"] if _sr is None else (_sr or None)   # 종전 호출: 20%(2018~2025 표)
    else:
        y = YEAR[year]
        cap_ratio = loss_limit_ratio(year, sme) if y["기부금_결손금한도"] else 1.0
        carry_first, social_ratio = y["기부금_이월우선"], y["기부금_사회적기업_비율"]
        if _cf is not None:
            carry_first = _cf
        if _sr is not None:
            social_ratio = _sr or None
    loss = min(carried_loss, base_income * cap_ratio)

    def use(carry, cur, lim):
        if carry_first:
            c = min(carry, lim); return c, min(cur, lim - c)
        u = min(cur, lim); return min(carry, lim - u), u
    sp_limit = won(max(0, (base_income - loss) * 0.5))          # 한도는 원 단위로 먼저 확정 — 한도와 한도초과가 지출액과 맞도록
    sp_carry_used, sp_used = use(special_carry, special, sp_limit)
    gen_limit = won(max(0, (base_income - loss - sp_carry_used - sp_used) * (social_ratio if social_enterprise and social_ratio else 0.1)))
    gen_carry_used, gen_used = use(general_carry, general, gen_limit)
    return {"특례한도": won(sp_limit), "일반한도": won(gen_limit),
            "이월분 손금산입": won(sp_carry_used + gen_carry_used),
            "한도초과(기타사외유출)": won(special - sp_used + general - gen_used),
            "차기이월": {"특례": won(special - sp_used + special_carry - sp_carry_used), "일반": won(general - gen_used + general_carry - gen_carry_used)}}


# 임대보증금 간주익금의 정기예금이자율 — 법인세법 시행규칙 제6조(조세특례제한법 시행규칙 제59조제4항이 이 조를 가리킴).
# 부가가치세법 시행규칙 제47조·소득세법 시행규칙 제23조의 이율과 지금까지 값은 같지만 근거가 다른 표라 따로 둔다.
# 값: 각 연도 12월 31일 기준 시행본(조회일 2026-12-26). 2026·2027.1.1. 시행본도 1천분의 31.
# 적용: 개정 규칙 부칙이 '그 해 1월 1일 전에 개시한 사업연도는 종전 규정'(2020 제774호 부칙 제6조, 2021 제844호 제5조, 2023 제965호 제5조,
#   2024 제1041호 제3조, 2025 제1112호 제5조) — 사업연도 개시일이 속하는 연도의 이율. 2018·2019는 그 해 3월 개정(2018.3.21. 제671호 →1.8%,
#   2019.3.20. 제730호 →2.1%)의 부칙 제2조 '그 해 1월 1일 이후 개시하는 사업연도분부터'(조회 2026-12-26).
#   2016·2017은 해 중간 개정(2016.11.2. 제575호 2.5%→1.8%, 2017.10.31. 제639호 1.8%→1.6%)이고 두 부칙에는 시행일과 기부금 적용례뿐 이율 적용례가 없다 —
#   표 값은 그 해 연말 시행본이고, 사업연도가 그 시행일 전에 끝나면 종전 이율일 수 있어 주의로 알린다(CORP_DEEMED_RENT_MIDYEAR).
#   2026년은 이율 개정이 없어 앞 해 이율 그대로(2026.1.2. 개정은 부령 이름만 바뀜). 2022년은 개정 없음(2022.3.17. 시행본도 2021.10.28. 시행본의 1천분의 12).
CORP_DEEMED_RENT_RATE = {
    2016: 0.018, 2017: 0.016, 2018: 0.018, 2019: 0.021, 2020: 0.018,
    2021: 0.012, 2022: 0.012, 2023: 0.029, 2024: 0.035, 2025: 0.031, 2026: 0.031,
}
CORP_DEEMED_RENT_MIDYEAR = {
    2016: "2016년 이율 1천분의 18은 2016.11.2. 시행 개정(법인세법 시행규칙 제575호)의 값 — 그 부칙에 이율 적용례가 없어, 사업연도가 2016.11.1. 이전에 끝나면 종전 1천분의 25일 수 있음. 해당하면 rate=0.025로 다시 계산해 비교",
    2017: "2017년 이율 1천분의 16은 2017.10.31. 시행 개정(법인세법 시행규칙 제639호)의 값 — 그 부칙에 이율 적용례가 없어, 사업연도가 2017.10.30. 이전에 끝나면 종전 1천분의 18일 수 있음. 해당하면 rate=0.018로 다시 계산해 비교",
}


def min_tax(base_before_incentives, sme=True, grace_year=0, year=None):
    """최저한세(조특법 제132조①): 감면 전 과세표준 × 중소 7%(졸업 후 1~3년 8%, 4~5년 9%), 일반 100억 이하 10%, 1천억 이하 12%, 초과 17%. 원 미만 절사.
    year 지정 시 연도표(YEAR[year]['최저한세']) 사용 — 2016~2025 원문 동일. year=None은 같은 값(종전 호출 유지)."""
    if year is not None: require_year(year)
    t = _MIN_TAX if year is None else YEAR[year]["최저한세"]
    # 원 미만 절사(세액의 원 미만 처리 규정은 없어 최종 금액에서만 버림 — 종전 반올림을 0.25.5에서 고침)
    if sme: return _floor(base_before_incentives, t["중소"])
    if grace_year: return _floor(base_before_incentives, t["유예1_3"] if grace_year <= 3 else t["유예4_5"])
    return math.floor(tier(base_before_incentives, t["일반"]))


def apply_min_tax(calc_tax, reductions_subject, reductions_exempt, min_tax_amt):
    """감면 적용 후 세액이 최저한세 미달 시 최저한세 대상 감면을 배제. → (인정 감면, 배제액)."""
    after = calc_tax - reductions_subject
    cut = max(0, min_tax_amt - after)
    allowed = max(0, reductions_subject - cut)
    return {"최저한세대상 감면 인정": allowed, "배제": reductions_subject - allowed,
            "결정세액": max(0, calc_tax - allowed - reductions_exempt)}


def _load_code_table():
    """cit_credit_codes.json 로드 → {코드: 항목} 맵. 모듈 수준 캐시."""
    import json as _json
    import os as _os
    if hasattr(_load_code_table, "_cache"):
        return _load_code_table._cache
    p = _os.path.join(_os.path.dirname(__file__), "..", "data", "cit_credit_codes.json")
    with open(p, encoding="utf-8") as f:
        data = _json.load(f)
    tbl = {e["코드"]: e for e in data["코드"]}
    _load_code_table._cache = tbl
    return tbl


# 최저한세 적용대상 감면(조특법 제132조①4호)의 연도별 차이 — 코드표는 2026.3.20. 개정 별지 제8호서식(갑) 한 벌이므로
# 그 전 사업연도에는 묶음을 바꿔 읽는다(부칙: 법률 제16009호·제16835호 제2조① "시행 이후 개시하는 과세연도분부터").
#  - 2019년 이전 개시: 제99조의9·제121조의8·제121조의9·제121조의17·제121조의20·제121조의21 감면은 적용대상이 아님(2020년 개시부터 4호에 추가)
#  - 2019년 이전 개시: 제12조의2·제121조의22 감면은 100% 감면 연도도 적용대상(100% 연도 제외는 2020년 개시부터)
#  - 2018년 이전 개시: 제6조 감면은 100% 감면 연도·제7항 추가감면도 적용대상(제외 괄호는 2019년 개시부터)
_MINTAX_NOT_SUBJECT_TO_2019 = {(99, 9), (121, 8), (121, 9), (121, 17), (121, 20), (121, 21)}
_MINTAX_ALL_SUBJECT_TO_2019 = {(12, 2), (121, 22)}


# 2027.1.1. 이후 개시 과세연도 — 조세특례제한법 제132조① 개정(법률 제22152호, 부칙 제34조).
#  - 4호에 제63조의2·제104조의24 추가(가목: 100% 감면 과세연도는 제외) → 종전 적용제외 코드가 100% 연도가 아니면 적용대상
#  - 3호에서 종전 제29조의2·제29조의3 삭제(부칙 제34조②는 시행 전 개시 과세연도만 종전 규정) → 이월분 취급이 원문만으로 정해지지 않아 계산하지 않음
MINTAX_2027_NEWLY_SUBJECT = {"109": "제63조의2(본사의 수도권 밖 이전)", "11F": "제104조의24(해외진출기업의 국내복귀)", "11H": "제104조의24(해외진출기업의 국내복귀)"}
MINTAX_2027_UNSETTLED = ("14S", "14X", "18J")


def _code_table_for_year(year):
    """사업연도(개시 연도)에 맞게 감면 코드의 최저한세 적용대상·제외 묶음을 바꾼 코드표 사본과 바뀐 코드 목록."""
    tbl = _load_code_table()
    바뀜 = []
    out = {}
    for code, e in tbl.items():
        art = tuple(e.get("조문순서", [0, 0])[:2])
        묶음 = e.get("묶음")
        new = 묶음
        if 묶음 in ("대상감면", "제외감면"):
            if year <= 2019 and art in _MINTAX_NOT_SUBJECT_TO_2019:
                new = "제외감면"
            elif year <= 2019 and art in _MINTAX_ALL_SUBJECT_TO_2019:
                new = "대상감면"
            elif year <= 2018 and art == (6, 0):
                new = "대상감면"
        if new != 묶음:
            out[code] = {**e, "묶음": new}
            바뀜.append(f"{code}({e.get('구분', '')[:20]}…): {묶음} → {new}")
        else:
            out[code] = e
    return out, 바뀜


def _min_tax_rate(sme, grace_year, year):
    """최저한세율(소수). sme면 중소, grace_year 1~3이면 유예1_3, 4~5면 유예4_5, 아니면 일반 구간표에서 과세표준 기준 상단 세율."""
    t = YEAR[year]["최저한세"]
    if sme:
        return t["중소"]
    if grace_year:
        return t["유예1_3"] if grace_year <= 3 else t["유예4_5"]
    return None  # 일반은 과세표준별 구간 → _tier로 계산


def _min_tax_amount(base, sme, grace_year, year, months):
    """최저한세 금액(원). months < 12면 연 환산(corp_tax와 같은 식)."""
    if months >= 12:
        if sme or grace_year:
            rate = _min_tax_rate(sme, grace_year, year)
            return won(base * rate)
        return won(_tier(base, YEAR[year]["최저한세"]["일반"]))
    # 연 환산: 과세표준 × 12/월수 → 세율 → × 월수/12
    if sme or grace_year:
        rate = _min_tax_rate(sme, grace_year, year)
        return won(_tier(base * 12 / months, [(math.inf, rate)]) * months / 12)
    return won(_tier(base * 12 / months, YEAR[year]["최저한세"]["일반"]) * months / 12)


def _top_rate_for_base(base, year, months):
    """과세표준(연 환산 시)에 걸린 가장 높은 구간 세율(float) — 법인세율 표."""
    if months < 12:
        base = base * 12 / months
    tiers = YEAR[year]["세율"]
    prev = 0
    top = 0.0
    for cap, r in tiers:
        if base > prev:
            top = r
        prev = cap
    return top


def _min_tax_top_rate(base, year, months):
    """최저한세 세율 표시: 과세표준(연 환산 시)에 걸린 가장 높은 최저한세 구간 세율(float)."""
    if months < 12:
        base = base * 12 / months
    tiers = YEAR[year]["최저한세"]["일반"]
    prev = 0
    top = 0.0
    for cap, r in tiers:
        if base > prev:
            top = r
        prev = cap
    return top


def _exclude_order_codegen(codes, code_tbl):
    """코드 목록(소득/세액 항목)을 법정 배제 순서로 정렬: 조문순서 오름차순 → 번호 오름차순. 같은 공제 코드는 당기분 먼저, 이월분은 발생연도 내림차순(나중 발생분부터 배제)."""
    enriched = []
    for c in codes:
        ct = code_tbl.get(c["코드"])
        if ct is None:
            continue
        order = tuple(ct["조문순서"])
        enriched.append((order, ct["번호"], c))
    enriched.sort(key=lambda x: (x[0], x[1]))
    return [e[2] for e in enriched]


def min_tax_adjust(
    year, sme=True, grace_year=0, months=12, *,
    net_income, income_add, income_deduct,
    reserve=0, special_depreciation=0,
    donation_excess=0, donation_carryover=0,
    loss_carryforward=0, nontaxable=0, nontaxable_mt=0,
    exclusion_mt=0, income_deduction=0, income_deduction_mt=0,
    reductions=None, credits=None, exclusion_order=None, carry10=None,
):
    """최저한세 조정(조세특례제한법 제132조제1항, 시행령 제126조제5항, 미공제 이월 제144조).
    반환: {결과, 계산, 근거} — 도구에서 _ok로 감싼다.
    결과 키: 감면전_산출세액(감면 등을 모두 배제했을 때의 산출세액, corp_tax(max(0,③118), year, months)),
    감면전_산출세액 < 최저한세이면 server.py minimum_tax_adjustment가 판단에 "최저한세가 산출세액보다 큼" 항목을 추가."""
    문제 = []
    # ── 입력 확인 ──
    if reserve + special_depreciation + exclusion_mt > income_deduct:
        문제.append(f"income_deduct={income_deduct:,} — 손금산입(103)은 그 안에 든 준비금(105) {reserve:,} + 특별상각(106) {special_depreciation:,} + 최저한세 대상 익금불산입·손금산입(114) {exclusion_mt:,}의 합계 이상이어야 함. 103 전체 금액을 넣거나 105·106·114를 확인하세요")
    if nontaxable_mt > nontaxable:
        문제.append(f"nontaxable_mt={nontaxable_mt:,} — 최저한세 대상 비과세(113)는 비과세소득(nontaxable, 112) {nontaxable:,}을 넘을 수 없음. 112에 비과세소득 전체를 넣으세요")
    if income_deduction_mt > income_deduction:
        문제.append(f"income_deduction_mt={income_deduction_mt:,} — 최저한세 대상 소득공제(117)는 소득공제(income_deduction, 116) {income_deduction:,}을 넘을 수 없음. 116에 소득공제 전체를 넣으세요")
    if sme and grace_year != 0:
        문제.append("sme=True면 grace_year는 0이어야 함")
    if not (1 <= months <= 12):
        문제.append(f"months={months} — 사업연도 월수는 1~12(1년 미만 사업연도면 그 월수)")
    # 2027 사업연도: 법인세법 제55조·조세특례제한법 제132조① 각 호 외의 부분(최저한세율)·시행령 제126조가 2027.1.1. 시행본에서 그대로 — 세율표는 늘리지 않고 2026 표로 계산
    세율연도 = min(year, 2026)
    코드표, 코드표_연도변경 = _code_table_for_year(year)
    reductions = reductions or []
    credits = credits or []
    if year >= 2027:
        # 조세특례제한법 제132조① 개정(법률 제22152호, 부칙 제34조①: 2027.1.1. 이후 개시하는 과세연도부터)
        코드표 = dict(코드표)
        for rd in reductions:
            코드 = rd.get("code", "")
            if 코드 in MINTAX_2027_NEWLY_SUBJECT and 코드 in 코드표:
                전액 = rd.get("full_exemption")
                if not isinstance(전액, bool):
                    문제.append(f"reductions 코드 {코드}({코드표[코드]['구분']}) — 2027.1.1. 이후 개시 과세연도부터 {MINTAX_2027_NEWLY_SUBJECT[코드]} 감면이 최저한세 적용대상이 되고, "
                                "법인세의 100분의 100을 감면받는 과세연도만 제외됨(조세특례제한법 제132조①4호·가목, 법률 제22152호 부칙 제34조①). "
                                "이 과세연도가 100% 감면 연도인지 full_exemption(true/false)으로 넣으세요")
                elif not 전액:
                    코드표[코드] = {**코드표[코드], "묶음": "대상감면"}
                    코드표_연도변경.append(f"{코드}({코드표[코드].get('구분', '')[:20]}…): 제외감면 → 대상감면(2027 개시분부터, 100% 감면 연도 아님 — 개정 서식의 코드는 공포 전이라 종전 코드로 표시)")
        for 항목 in list(reductions) + list(credits):
            코드 = 항목.get("code", "")
            if 코드 in MINTAX_2027_UNSETTLED:
                문제.append(f"코드 {코드}({코드표.get(코드, {}).get('구분', '')}) — 2027 사업연도에는 계산하지 않음: 조세특례제한법 제132조①3호에서 종전 제29조의2·제29조의3이 빠졌고"
                            "(두 조는 2027.1.1.부터 다른 내용의 조문), 부칙 제34조②는 시행 전에 개시한 과세연도만 종전 규정에 따르도록 정함. "
                            "종전 규정에 따라 이월된 이 공제가 2027.1.1. 이후 개시 과세연도에 최저한세 적용대상인지는 법률 원문만으로 정해지지 않음"
                            "(부칙 제46조·제47조·제69조는 공제·이월공제를 종전 규정에 따르게 할 뿐) — 예규·개정 서식 확인 뒤 판단")
    reductions = reductions or []
    credits = credits or []
    codes_used = set()
    red_codes = []
    cred_codes = []
    for rd in reductions:
        코드 = rd.get("code", "")
        if 코드 not in 코드표:
            문제.append(f"reductions 코드 {코드!r} — 최저한세조정계산서(별지 제4호서식) 감면 코드표에 없는 코드. 서식의 세액감면 코드(예: 중소기업 특별세액감면)로 넣으세요 — 이 연도 코드표는 오류의 '허용값'")
            continue
        ct = 코드표[코드]
        if ct["묶음"] not in ("제외감면", "대상감면"):
            if ct["묶음"] == "참고":
                문제.append(f"reductions 코드 {코드}({ct['구분']}) — 최저한세조정계산서에 참고로만 적는 코드라 따로 넣지 않음(외국납부세액공제 세부 줄 189·1E5는 101 외국납부세액공제에 합산)")
            else:
                문제.append(f"{코드}는 세액공제 코드 — reductions가 아니라 credits에 넣을 것(감면 아님)")
            continue
        if 코드 in codes_used:
            문제.append(f"reductions 코드 {코드} 중복 — 같은 코드는 한 번만, 금액을 합쳐 넣으세요")
            continue
        codes_used.add(코드)
        red_codes.append(코드)
    for cr in credits:
        코드 = cr.get("code", "")
        if 코드 not in 코드표:
            문제.append(f"credits 코드 {코드!r} — 최저한세조정계산서(별지 제4호서식) 공제 코드표에 없는 코드. 서식의 세액공제 코드(예: 통합투자세액공제 13W)로 넣으세요 — 이 연도 코드표는 오류의 '허용값'")
            continue
        ct = 코드표[코드]
        if ct["묶음"] not in ("제외공제", "대상공제"):
            if ct["묶음"] == "참고":
                문제.append(f"credits 코드 {코드}({ct['구분']}) — 최저한세조정계산서에 참고로만 적는 코드라 따로 넣지 않음(외국납부세액공제 세부 줄 189·1E5는 101 외국납부세액공제에 합산)")
            else:
                문제.append(f"{코드}는 세액감면 코드 — credits가 아니라 reductions에 넣을 것(공제 아님)")
            continue
        if 코드 in codes_used:
            문제.append(f"credits 코드 {코드} 중복 — 같은 코드가 reductions·credits에 두 번 있음. 한 번만, 금액을 합쳐 넣으세요")
            continue
        codes_used.add(코드)
        cred_codes.append(코드)
        # carryforward 검증
        for cf in (cr.get("carryforward") or []):
            cy = cf.get("year")
            ca = cf.get("amount")
            if cy is not None and (ca is None or ca < 0):
                문제.append(f"credits {코드} carryforward(year={cy})의 amount={ca!r} — 이월 세액공제액(0원 이상)을 넣으세요(이월공제기간 10년 안 발생분)")
                continue
            if cy is not None and (ca is None or ca >= 0):
                if cy < year - 10 or cy >= year:
                    문제.append(f"credits {코드} carryforward.year={cy} — 이월분 발생 사업연도는 {year - 10}~{year - 1}(직전 10년 안, 조세특례제한법 제144조①)이어야 함. "
                                "당기 발생분은 current에 넣으세요")
                else:
                    # 조세특례제한법 제144조① 이월공제기간 — 2020.12.29. 개정(법률 제17759호) 전: 5년(창업 중소기업 제5조 7년·제10조 10년, 제10조①1호 10년),
                    # 개정 후 10년. 부칙 제35조: 2021.1.1. 이후 신고분부터 / 제51조: 시행 전에 종전 기간이 지난 세액은 종전 규정
                    # (서면-2022-법인-1779: 12월 결산 2015년 발생분은 10년). period=종전 규정의 기간(5·7·10, 기본 5).
                    old = cf.get("period", 5)
                    new_period = (year >= 2020) if carry10 is None else carry10   # 부칙 제35조: 2021.1.1. 이후 신고분 — 도구가 신고일로 정해 넘김
                    if old not in (5, 7, 10):
                        문제.append(f"carryforward.period={old} — 종전 이월공제기간은 5·7·10 중 하나(2020.12.29. 개정 전 조세특례제한법 제144조①)")
                    elif not new_period and cy < year - old:
                        문제.append(f"이월공제기간 경과 — {cy} 사업연도 발생분은 {year} 사업연도에 공제할 수 없음(당시 조세특례제한법 제144조①: {old}년, {cy + old} 사업연도까지). "
                                    "창업 중소기업의 제5조(7년)·제10조(10년), 제10조①1호(10년) 세액이면 carryforward에 period를 넣는다")
                    elif new_period and cy + old <= 2019 and cy + old < year:   # 이 사업연도가 종전 기간 안이면(비역년 2019 개시 등) 아직 지나지 않음
                        문제.append(f"이월공제기간 경과 — {cy} 사업연도 발생분은 종전 {old}년이 2021.1.1. 전에 지나 10년으로 늘어나지 않음"
                                    f"(조세특례제한법 법률 제17759호 부칙 제51조, {cy + old} 사업연도까지). 종전 기간이 7·10년인 세액이면 carryforward에 period를 넣는다")
        # current 음수 검증은 아래에서
    # sme 여부 검증: 적용제외 코드
    if sme:
        for 코드 in list(codes_used):
            ct = 코드표.get(코드)
            if ct and ct["코드"] in ("13L", "10E", "13M"):
                문제.append(f"코드 {ct['코드']}({ct['구분']}) — sme=True(중소기업)인데 최저한세 적용대상 코드. 중소기업이면 적용제외 코드(16A·10D·16B)로, 중소기업이 아니면 sme=False로 넣으세요")
    if not sme:
        for 코드 in list(codes_used):
            ct = 코드표.get(코드)
            if ct and ct["코드"] in ("16A", "10D", "16B"):
                문제.append(f"코드 {ct['코드']}({ct['구분']}) — sme=False(중소기업 아님)인데 최저한세 적용제외 코드. 중소기업이 아니면 적용대상 코드(13L·10E·13M)로, 중소기업이면 sme=True로 넣으세요")
    # exclusion_order 검증
    if exclusion_order:
        ex_set = set()
        for eo in exclusion_order:
            if eo in ("105", "106", "114", "113", "117"):
                항목금액 = {"105": reserve, "106": special_depreciation,
                            "114": exclusion_mt, "113": nontaxable_mt, "117": income_deduction_mt}.get(eo, 0)
                if 항목금액 <= 0:
                    문제.append(f"exclusion_order {eo} — 이 항목 금액이 0이라 배제할 것이 없음. 금액이 있는 항목만 넣으세요")
                continue
            if eo not in 코드표:
                문제.append(f"exclusion_order {eo!r} — 코드표에 없는 코드. 105·106·114·113·117 또는 reductions·credits에 넣은 최저한세 대상 코드만")
                continue
            ct = 코드표[eo]
            if ct["묶음"] not in ("대상감면", "대상공제"):
                문제.append(f"exclusion_order {eo} — 최저한세 적용 대상이 아닌 코드(적용제외·참고)는 배제 순서에 넣지 않음")
                continue
            if ct["묶음"] == "대상감면" and eo not in red_codes:
                문제.append(f"exclusion_order {eo} — reductions에 없는 감면 코드. reductions에 넣은 코드만 순서에 넣으세요")
                continue
            if ct["묶음"] == "대상공제" and eo not in cred_codes:
                문제.append(f"exclusion_order {eo} — credits에 없는 공제 코드. credits에 넣은 코드만 순서에 넣으세요")
                continue
            if eo in ex_set:
                문제.append(f"exclusion_order {eo} 중복 — 한 번만 넣으세요")
                continue
            ex_set.add(eo)
    # 음수 검증 (net_income 제외)
    for name, val in [("income_add", income_add), ("income_deduct", income_deduct),
                      ("reserve", reserve), ("special_depreciation", special_depreciation),
                      ("donation_excess", donation_excess), ("donation_carryover", donation_carryover),
                      ("loss_carryforward", loss_carryforward), ("nontaxable", nontaxable),
                      ("nontaxable_mt", nontaxable_mt), ("exclusion_mt", exclusion_mt),
                      ("income_deduction", income_deduction), ("income_deduction_mt", income_deduction_mt)]:
        if val < 0:
            문제.append(f"{name}={val:,} — 음수일 수 없음(0원 이상). 줄어드는 금액은 해당 차감 칸(손금산입 등)에 양수로 넣으세요")
    for rd in reductions:
        if rd.get("amount", 0) < 0:
            문제.append(f"reductions {rd.get('code', '')} 감면세액 amount={rd.get('amount')} — 0원 이상으로 넣으세요")
    for cr in credits:
        if cr.get("current", 0) < 0:
            문제.append(f"credits {cr.get('code', '')} 당기 세액공제 current={cr.get('current')} — 0원 이상으로 넣으세요")
        for cf in (cr.get("carryforward") or []):
            if cf.get("amount", 0) < 0:
                문제.append(f"credits {cr.get('code', '')} 이월 세액공제 amount={cf.get('amount')} — 0원 이상으로 넣으세요")
    if 문제:
        out = {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
        if any("코드표에 없는 코드" in x for x in 문제):     # 다시 부를 때 한 번에 맞히도록 이 연도 코드표를 함께
            빼기 = set(MINTAX_2027_UNSETTLED) if year >= 2027 else set()     # 2027에 계산을 거절하는 코드는 싣지 않음
            out["허용값"] = {"reductions": {k: v["구분"] for k, v in 코드표.items() if v["묶음"] in ("제외감면", "대상감면") and k not in 빼기},
                          "credits": {k: v["구분"] for k, v in 코드표.items() if v["묶음"] in ("제외공제", "대상공제") and k not in 빼기}}
        return out

    # ── ② 감면 후 ──
    c101 = net_income
    c102 = income_add
    c103 = income_deduct
    c104 = c101 + c102 - c103
    c105 = reserve
    c106 = special_depreciation
    c107 = c104 + c105 + c106
    c108 = donation_excess
    c109 = donation_carryover
    c110_2 = c104 + c108 - c109  # ② 110
    c111 = loss_carryforward
    c112 = nontaxable
    c113 = nontaxable_mt
    c114 = exclusion_mt
    c115_2 = c110_2 - c111 - c112  # ② 115
    c116 = income_deduction
    c117 = income_deduction_mt
    c118_2 = c115_2 - c116  # ② 118

    # ③ 최저한세
    c110_3 = c107 + c108 - c109  # ③ 110
    c115_3 = c110_3 - c111 - c112 + c113 + c114  # ③ 115
    c118_3 = c115_3 - c116 + c117  # ③ 118

    # 산출세액
    base_tax = max(0, c118_2)
    calc_tax = corp_tax(base_tax, 세율연도, months)
    # 최저한세
    min_tax_amt = _min_tax_amount(c118_3, sme, grace_year, 세율연도, months)

    # 대상 감면·공제 합계
    대상감면합계 = 0
    for rd in reductions:
        코드 = rd.get("code", "")
        ct = 코드표.get(코드)
        if ct and ct["묶음"] == "대상감면":
            대상감면합계 += rd.get("amount", 0)
    대상공제합계 = 0
    for cr in credits:
        코드 = cr.get("code", "")
        ct = 코드표.get(코드)
        if ct and ct["묶음"] == "대상공제":
            대상공제합계 += cr.get("current", 0)
            for cf in (cr.get("carryforward") or []):
                대상공제합계 += cf.get("amount", 0)

    after_tax = calc_tax - 대상감면합계 - 대상공제합계
    미달 = after_tax < min_tax_amt

    조정감 = {"준비금": 0, "특별상각": 0, "익금불산입손금산입": 0, "소득공제": 0, "비과세": 0,
              "세액공제": 0, "감면세액": 0}
    조정 = None
    배제내역 = []
    이월미공제 = []
    적용제외감면 = 0
    적용제외공제 = 0

    if 미달:
        # 배제 순서 구성
        # 법정 순서: (2의2) 106 → 105 → 114, (3) 대상 공제, (4) 대상 감면, (5) 117 → 113
        # 105·106·114·113·117은 서식 줄 번호이지 감면·공제 코드가 아니므로 코드표로 정렬하지 않는다.
        소득맵 = {"106": "특별상각 및 특례자산 감가상각비", "105": "준비금",
                  "114": "최저한세 적용대상 익금불산입·손금산입",
                  "113": "최저한세 적용대상 비과세소득", "117": "최저한세 적용대상 소득공제"}
        # 2019년 이전 개시 사업연도: 영 제126조⑤2호(준비금)가 2의2호(특별상각 등)보다 앞 — 2호는 2020.2.11. 삭제
        소득순서 = ["105", "106", "114", "117", "113"] if year <= 2019 else ["106", "105", "114", "117", "113"]
        # 대상 공제·감면 정렬
        대상공제목록 = [cr for cr in credits
                        if 코드표.get(cr.get("code", ""), {}).get("묶음") == "대상공제"]
        대상감면목록 = [rd for rd in reductions
                        if 코드표.get(rd.get("code", ""), {}).get("묶음") == "대상감면"]
        대상공제정렬 = _exclude_order_codegen(
            [{"코드": cr.get("code", ""), "현재": cr.get("current", 0),
              "이월": [(cf.get("year", 0), cf.get("amount", 0)) for cf in (cr.get("carryforward") or [])]}
             for cr in 대상공제목록], 코드표)
        대상감면정렬 = _exclude_order_codegen(
            [{"코드": rd.get("code", ""), "amount": rd.get("amount", 0)} for rd in 대상감면목록], 코드표)

        # exclusion_order 우선 적용
        우선배제 = []
        남은대상공제 = list(대상공제정렬)
        남은대상감면 = list(대상감면정렬)
        남은소득 = dict((c, 소득맵[c]) for c in 소득순서 if c in ("105", "106", "114", "113", "117"))
        # exclusion_order 항목 처리
        if exclusion_order:
            for eo in exclusion_order:
                if eo == "106":
                    if eo in 남은소득:
                        우선배제.append(("소득", eo, 남은소득.pop(eo)))
                elif eo == "105":
                    if eo in 남은소득:
                        우선배제.append(("소득", eo, 남은소득.pop(eo)))
                elif eo == "114":
                    if eo in 남은소득:
                        우선배제.append(("소득", eo, 남은소득.pop(eo)))
                elif eo == "117":
                    if eo in 남은소득:
                        우선배제.append(("소득", eo, 남은소득.pop(eo)))
                elif eo == "113":
                    if eo in 남은소득:
                        우선배제.append(("소득", eo, 남은소득.pop(eo)))
                else:
                    ct = 코드표.get(eo, {})
                    if ct.get("묶음") in ("대상공제", "제외공제"):
                        # 세액공제 — 당기/이월 찾기 (내부 형식으로 변환)
                        cr_found = None
                        for cr in credits:
                            if cr.get("code") == eo:
                                cr_found = cr
                                break
                        if cr_found:
                            우선배제.append(("공제", eo, {
                                "코드": eo,
                                "현재": cr_found.get("current", 0),
                                "이월": [(cf.get("year", 0), cf.get("amount", 0))
                                         for cf in (cr_found.get("carryforward") or [])]}))
                    elif ct.get("묶음") in ("대상감면", "제외감면"):
                        rd_found = None
                        for rd in reductions:
                            if rd.get("code") == eo:
                                rd_found = rd
                                break
                        if rd_found:
                            우선배제.append(("감면", eo, {"코드": eo, "amount": rd_found.get("amount", 0)}))
        # 법정 순서로 이어가기: (2의2) 106→105→114 → 대상공제 → 대상감면 → (5) 117→113
        법정배제 = []
        소득_2의2 = [c for c in 소득순서 if c in ("106", "105", "114")]   # 2019년 이전 개시분은 105(2호 준비금) 먼저
        소득_5 = ["117", "113"]
        for c in 소득_2의2:
            if c in 남은소득:
                법정배제.append(("소득", c, 남은소득[c]))
        for cr in 남은대상공제:
            법정배제.append(("공제", cr.get("코드"), cr))
        for rd in 남은대상감면:
            법정배제.append(("감면", rd.get("코드"), rd))
        for c in 소득_5:
            if c in 남은소득:
                법정배제.append(("소득", c, 남은소득[c]))
        # 순서 결합: 우선배제 → 법정배제 (이미 배제된 건 건너뜀)
        모두배제 = []
        배제된코드 = set()
        for 항목 in 우선배제:
            모두배제.append(항목)
            배제된코드.add(항목[1])
        for 항목 in 법정배제:
            if 항목[1] not in 배제된코드:
                모두배제.append(항목)
                배제된코드.add(항목[1])

        # 미달액 채우기
        남은미달 = min_tax_amt - after_tax
        총소득배제 = 0
        총감면배제 = 0
        총공제배제 = 0
        배제내역목록 = []
        이월미공제목록 = []

        for 항목 in 모두배제:
            종류 = 항목[0]
            코드 = 항목[1]
            if 종류 == "소득":
                항목금액 = {"105": reserve, "106": special_depreciation,
                            "114": exclusion_mt, "113": nontaxable_mt, "117": income_deduction_mt}.get(코드, 0)
                if 항목금액 <= 0 or 남은미달 <= 0:
                    continue
                ct = 코드표.get(코드, {})
                # 이분 탐색: X만큼 추가 → corp_tax(base + 총소득배제 + X) - 남은 감면 - 남은 공제 ≥ min_tax_amt
                # X 상한 = 항목금액. 전부 배제해도 모자라면 항목 전부를 배제하고 남은 미달을 다음 항목으로 넘긴다.
                # mid=0이 조건을 만족하면 best=0(찾음). 못 찾았을 때만 항목금액 전부로 대체.
                lo, hi = 0, 항목금액
                best = 0
                found = False
                while lo <= hi:
                    mid = (lo + hi) // 2
                    시험세액 = corp_tax(max(0, c118_2 + 총소득배제 + mid), 세율연도, months)
                    if 시험세액 - (대상감면합계 - 총감면배제) - (대상공제합계 - 총공제배제) >= min_tax_amt:
                        best = mid
                        found = True
                        hi = mid - 1
                    else:
                        lo = mid + 1
                if not found:
                    best = 항목금액
                if best <= 0:
                    continue
                총소득배제 += best
                조정감["준비금" if 코드 == "105" else
                       "특별상각" if 코드 == "106" else
                       "익금불산입손금산입" if 코드 == "114" else
                       "비과세" if 코드 == "113" else
                       "소득공제"] += best
                처리 = {"105": "손금불산입(유보)", "106": "손금불산입(유보)",
                        "114": "익금산입·손금불산입", "113": "과세표준에 포함(적용 배제)",
                        "117": "과세표준에 포함(적용 배제)"}.get(코드, "")
                배제내역목록.append({"코드": 코드, "구분": 소득맵.get(코드, ct.get("구분", "")),
                                     "배제액": best, "처리": 처리})
                # 남은미달 재계산 (한 번만)
                현재세액 = corp_tax(max(0, c118_2 + 총소득배제), 세율연도, months)
                현재후 = 현재세액 - (대상감면합계 - 총감면배제) - (대상공제합계 - 총공제배제)
                남은미달 = max(0, min_tax_amt - 현재후)
            elif 종류 == "감면":
                rd = 항목[2]
                금액 = rd.get("amount", 0)
                if 금액 <= 0 or 남은미달 <= 0:
                    continue
                배제액 = min(금액, 남은미달)
                총감면배제 += 배제액
                조정감["감면세액"] += 배제액
                ct = 코드표.get(코드, {})
                배제내역목록.append({"코드": 코드, "구분": ct.get("구분", ""),
                                     "배제액": 배제액, "처리": "소멸(이월 없음)"})
                남은미달 -= 배제액
            elif 종류 == "공제":
                cr = 항목[2]
                현재분 = cr.get("현재", 0)
                이월분 = sorted(cr.get("이월", []), key=lambda x: x[0], reverse=True)
                총공제금액 = 현재분 + sum(cf[1] for cf in 이월분)
                if 총공제금액 <= 0 or 남은미달 <= 0:
                    continue
                # 당기분 먼저 배제
                배제액 = 0
                잔여 = 남은미달
                if 현재분 > 0:
                    d = min(현재분, 잔여)
                    배제액 += d
                    잔여 -= d
                    당기배제 = d
                else:
                    당기배제 = 0
                이월배제내역 = []
                이월배제합계 = 0
                for cf in 이월분:
                    if 잔여 <= 0:
                        break
                    d = min(cf[1], 잔여)
                    배제액 += d
                    이월배제합계 += d
                    잔여 -= d
                    이월배제내역.append((cf[0], d))
                if 배제액 > 0:
                    총공제배제 += 배제액
                    조정감["세액공제"] += 배제액
                    ct = 코드표.get(코드, {})
                    통합처리 = "이월(조세특례제한법 제144조)"
                    # 배제내역: 당기+이월 합쳐서 한 줄 (이월_미공제는 연도별)
                    배제내역목록.append({"코드": 코드, "구분": ct.get("구분", ""),
                                         "배제액": 배제액, "처리": 통합처리})
                    if 당기배제 > 0:
                        이월미공제목록.append({"코드": 코드, "발생연도": year, "금액": 당기배제})
                    for cy, amt in 이월배제내역:
                        이월미공제목록.append({"코드": 코드, "발생연도": cy, "금액": amt})
                    남은미달 -= 배제액

        # ⑤ 조정 후
        adj_base = c118_2 + 총소득배제
        adj_tax = corp_tax(max(0, adj_base), 세율연도, months)
        adj_reductions = 대상감면합계 - 총감면배제
        adj_credits = 대상공제합계 - 총공제배제
        adj_after = adj_tax - adj_reductions - adj_credits
        조정 = {"과세표준": adj_base, "세율": _top_rate_for_base(adj_base, 세율연도, months),
                "산출세액": adj_tax, "감면세액": adj_reductions, "세액공제": adj_credits,
                "차감세액": adj_after}
        조정감 = {"준비금": 조정감["준비금"], "특별상각": 조정감["특별상각"],
                  "익금불산입손금산입": 조정감["익금불산입손금산입"], "소득공제": 조정감["소득공제"],
                  "비과세": 조정감["비과세"], "세액공제": 조정감["세액공제"], "감면세액": 조정감["감면세액"]}
        배제내역 = 배제내역목록
        이월미공제 = 이월미공제목록

    # ── 적용제외 ──
    for rd in reductions:
        코드 = rd.get("code", "")
        ct = 코드표.get(코드, {})
        if ct.get("묶음") == "제외감면":
            적용제외감면 += rd.get("amount", 0)
    차감세액 = (조정["차감세액"] if 조정 else after_tax)
    # 적용제외 공제의 한도와 이월(0.39.0): 조세특례제한법 제144조①에 적힌 공제(제10조 연구·인력개발비 등)는 납부할 세액이 없어 공제받지 못한 부분도 10년 이월.
    #   순서는 법인세법 제59조① — 감면, 이월되지 않는 공제, 이월되는 공제(이월분 먼저, 먼저 발생한 것부터 — 제144조②).
    #   외국납부(101)·재해손실(102)·동업기업 배분액(12D)은 종전처럼 한도 없이 차감(각 규정의 한도·이월은 따로 계산).
    _CARRY_EXEMPT = ("16A", "10D", "16B", "10A", "10B", "10C")
    남은세액 = max(0, 차감세액 - 적용제외감면)
    제외공제_적용 = {}
    이월미공제 = list(이월미공제 or [])
    for cr in credits:
        코드 = cr.get("code", "")
        ct = 코드표.get(코드, {})
        if ct.get("묶음") == "제외공제" and 코드 not in _CARRY_EXEMPT:
            amt = cr.get("current", 0) + sum(cf.get("amount", 0) for cf in (cr.get("carryforward") or []))
            적용제외공제 += amt
            제외공제_적용[코드] = amt
            남은세액 = max(0, 남은세액 - amt)
    for cr in credits:
        코드 = cr.get("code", "")
        if 코드표.get(코드, {}).get("묶음") != "제외공제" or 코드 not in _CARRY_EXEMPT:
            continue
        lots = sorted(((cf.get("year", 0), cf.get("amount", 0)) for cf in (cr.get("carryforward") or [])), key=lambda x: x[0]) + [(year, cr.get("current", 0))]
        used_total = 0
        for yr, amt in lots:
            used = min(남은세액, amt)
            남은세액 -= used
            used_total += used
            if amt - used > 0:
                이월미공제.append({"코드": 코드, "발생연도": yr, "금액": amt - used})
        적용제외공제 += used_total
        제외공제_적용[코드] = used_total
    적용제외차감후세액 = 남은세액

    # ── 별지8 ──
    별지8 = {}
    for rd in reductions:
        코드 = rd.get("code", "")
        if 코드 not in 코드표:
            continue
        ct = 코드표[코드]
        if ct["묶음"] in ("제외감면", "대상감면"):
            amount = rd.get("amount", 0)
            if ct["묶음"] == "제외감면":
                별지8[코드] = {"대상세액": amount, "감면세액": amount}
            else:
                배제 = 0
                for bn in 배제내역:
                    if bn["코드"] == 코드:
                        배제 = bn["배제액"]
                        break
                별지8[코드] = {"대상세액": amount, "감면세액": amount - 배제}
    for cr in credits:
        코드 = cr.get("code", "")
        if 코드 not in 코드표:
            continue
        ct = 코드표[코드]
        if ct["묶음"] in ("제외공제", "대상공제"):
            current = cr.get("current", 0)
            carryforward = cr.get("carryforward") or []
            이월합계 = sum(cf.get("amount", 0) for cf in carryforward)
            총공제 = current + 이월합계
            if ct["묶음"] == "제외공제":
                적용 = 제외공제_적용.get(코드, 총공제)
                별지8[코드] = {"대상세액": 총공제, "감면세액": 적용}
                if 적용 != 총공제 or 이월합계:
                    별지8[코드].update({"전기이월액": 이월합계, "당기발생액": current, "공제세액": 적용})
            else:
                배제 = 0
                for bn in 배제내역:
                    if bn["코드"] == 코드:
                        배제 = bn["배제액"]
                        break
                별지8[코드] = {"전기이월액": 이월합계, "당기발생액": current, "공제세액": 총공제 - 배제}

    공제감면세액총계 = 적용제외감면 + 적용제외공제
    if 조정:
        공제감면세액총계 += adj_reductions + adj_credits
    else:
        공제감면세액총계 += 대상감면합계 + 대상공제합계

    감면전_산출세액 = corp_tax(max(0, c118_3), 세율연도, months)
    결과 = {
        "최저한세_미달": 미달,
        "과세표준": {"감면후": c118_2, "최저한세": c118_3},
        "세율": {"감면후": _top_rate_for_base(c118_2, 세율연도, months),
                 "최저한세": _min_tax_rate(sme, grace_year, 세율연도) if (sme or grace_year) else _min_tax_top_rate(c118_3, 세율연도, months)},
        "산출세액": {"감면후": calc_tax, "최저한세": min_tax_amt},
        "최저한세": min_tax_amt,
        "감면전_산출세액": 감면전_산출세액,
        "감면세액": 대상감면합계,
        "세액공제": 대상공제합계,
        "감면후세액": after_tax,
        "조정감": 조정감,
        "조정": 조정,
        "차감세액": 조정["차감세액"] if 조정 else after_tax,
        "배제_내역": 배제내역,
        "이월_미공제": 이월미공제,
        "최저한세_적용제외": {"감면세액": 적용제외감면, "세액공제": 적용제외공제},
        "적용제외_차감후세액": 적용제외차감후세액,
        "별지8": 별지8,
        "공제감면세액_총계": 공제감면세액총계,
    }
    쓴_코드_변경 = [b for b in 코드표_연도변경 if b.split("(")[0] in codes_used]
    if 쓴_코드_변경:
        결과["연도별_적용대상_변경"] = {
            "내용": 쓴_코드_변경,
            "근거": "조세특례제한법 제132조①4호(사업연도 개시일 시행본) — 2019년 이전 개시분은 제99조의9·제121조의8·9·17·20·21 감면이 적용대상 아님, "
                    "제12조의2·제121조의22는 100% 감면 연도도 적용대상, 2018년 이전 개시분은 제6조 100% 감면·제7항 추가감면도 적용대상"
                    "(법률 제16009호·제16835호 부칙 제2조①)"}
    if year <= 2025:
        결과["연도_주의"] = "세액공제(제132조①3호) 목록의 연도별 차이는 반영하지 않음 — 코드표는 2026.3.20. 개정 별지 제8호서식(갑) 기준"
    return 결과


def deemed_interest_check(rate_market, rate_charged, balance_jeoksu, days=365):
    """가지급금 인정이자(시행령 제89조③, 제88조③): 시가(가중평균차입이자율 원칙, 예외 당좌대출이자율)와의 차액이
    3억 이상 또는 시가의 5% 이상이면 부당행위 → 차액 익금산입.
    시가이자·수령이자·차액은 원 미만 절사(trunc_won), 부당행위 판정(3억·5%)은 절사 전 정확값(Fraction) 기준."""
    from fractions import Fraction
    market_exact = Fraction(balance_jeoksu) * Fraction(rate_market) / days
    charged_exact = Fraction(balance_jeoksu) * Fraction(rate_charged) / days
    diff_exact = market_exact - charged_exact
    hit = diff_exact >= 300_000_000 or (market_exact > 0 and diff_exact >= market_exact * Fraction(5, 100))
    return {"시가이자": trunc_won(market_exact), "수령이자": trunc_won(charged_exact),
            "차액": trunc_won(diff_exact), "부당행위": bool(hit),
            "익금산입": trunc_won(diff_exact) if hit else 0}


def loss_limit_ratio(year, sme):
    """이월결손금 공제 한도(법인세법 제13조① 단서, 사업연도 개시일 기준): 중소기업 등 100%.
    그 외 — 2017 이전 80%, 2018 70%, 2019~2022 60%, 2023 이후 80% (법제처 efYd 2016~2025 원문 대조, 2026-09-30)."""
    if sme: return 1.0
    if year <= 2017: return 0.8
    if year == 2018: return 0.7
    if year <= 2022: return 0.6
    return 0.8


def late_payment_penalty(tax, due, until, notice=False, pre2020=None):
    """납부지연가산세 일수분(국세기본법 제47조의4①1호, 영 제27조의4): 1일 1만분의 3 → 2019.2.12.부터 10만분의 25
    → 2022.2.15.부터 10만분의 22. 시행일 전 기간분은 종전 이율 — 부칙 원문 대조(법제처 2019.2.12.·2022.2.15. 시행본, 2026-11-15):
      대통령령 제29534호 부칙 제9조 "이 영 시행 전에 납부기한이 지났거나 환급받은 경우로서 이 영 시행 이후 납부 또는 부과하는 경우 … 이 영 시행일 전일까지의
      기간에 대한 이자율은 … 종전의 규정에 따른다", 대통령령 제32424호 부칙 제6조 "이 영 시행일 전의 기간분 … 종전의 규정 … 이 영 시행 이후의 기간분 … 개정규정"
    — 기간을 나눠 각각의 율 적용(calc_vat.late_payment_rate_segments). due=법정납부기한, until=납부일·고지일.
    일수 끝점(납세의무 성립일 기준 — pre2020=2020.1.1. 전 성립, None이면 due가 2020.1.1. 전인지로 봄):
      2020.1.1. 전 성립분: 구 제47조의4①1호 "납부기한의 다음 날부터 자진납부일 또는 납세고지일까지" — 끝날 포함(법률 제16097호 부칙 제11조).
      2020.1.1. 이후 성립분: 제47조의4①1호(법률 제16097호) "법정납부기한의 다음 날부터 납부일까지의 기간(납세고지일부터 납세고지서에 따른
        납부기한까지의 기간은 제외)" — 납부고지(notice=True)면 고지일 제외, 자진납부면 납부일 포함.
      until이 2026.7.1. 이후(법률 제21212호): "납부고지일(납부고지일 전에 납부한 경우에는 그 납부일)의 전날까지" — 끝날 제외.
      법정납부기한이 2027.1.1. 이후(법률 제22143호, 부칙 제5조①): "납부고지일의 전날(납부고지일 전에 납부한 경우에는 그 납부일)까지"
        — 자진납부는 납부일 포함, 납부고지는 고지일 전날까지."""
    from datetime import date as _d, timedelta
    from .calc_vat import late_payment_rate_segments
    d0, b = _d.fromisoformat(due), _d.fromisoformat(until)
    if b < d0:
        raise ValueError(f"until={until}이 법정납부기한 due={due}보다 앞섬 — 납부일·고지일은 납부기한 이후 날짜")
    if pre2020 is None:
        pre2020 = d0 < _d(2020, 1, 1)
    a = d0 + timedelta(days=1)
    days = max(0, (b - a).days + 1)
    if d0 >= _d(2027, 1, 1):
        if notice:
            days = max(0, days - 1)
    elif not pre2020 and (b >= _d(2026, 7, 1) or notice):
        days = max(0, days - 1)
    seg = late_payment_rate_segments(a.isoformat(), days) if days else []
    n = {r: k for k, r in seg}
    out = {"일수": days}
    if n.get(0.0003):
        out["0.03%일수"] = n[0.0003]
    out.update({"0.025%일수": n.get(0.00025, 0), "0.022%일수": n.get(0.00022, 0),
                "가산세": _round(sum(_x(tax) * _x(r) * k for k, r in seg))})
    return out


def require_year(year):
    if year not in YEAR:
        raise NoYearTable(f"{year} 사업연도 세율·한도표 없음 — 법제처 efYd={year}1231 원문 대조 후 calc_cit.YEAR에 추가해야 계산함(추정 계산 안 함)")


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
        base = 200_000 if it.get("경조금") else (10_000 if day < "2021-01-01" else 30_000)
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


def thin_cap_basis(year=None):
    """과소자본 조문 — 국조법은 2021.1.1. 전부개정으로 제14조 → 제22조, 시행령은 2021.2.17. 전부개정으로
    제24조~제26조 → 제46조~제50조. 2020 사업연도까지는 개정 전 조문. → (법 조, 시행령 조 범위)"""
    return ("제14조", "제24조~제26조") if year is not None and year <= 2020 else ("제22조", "제46조~제50조")


def thin_capitalization(equity, borrowings, total_interest, ratio=2, year=None):
    """과소자본 손금불산입(국제조세조정에 관한 법률 제22조, 2020년까지 제14조). 국외지배주주 출자금액 대비 차입금 배수가
    기준비율(기본 2배, 금융업 등은 배수 선택)을 초과하는 경우 초과 차입금에 상당하는 지급이자를 손금불산입.
    borrowings = 직접차입금 + 특수관계인 차입금 + 지급보증으로 인한 차입금 합계.
    → 한도 차입금, 초과 차입금, 손금불산입 이자, 처분(배당/기타사외유출)."""
    limit = equity * ratio
    excess = max(0, borrowings - limit)
    disallowed = int(total_interest * excess / borrowings) if borrowings else 0
    # 직접차입금이 별도 주어지지 않으면 전체 손금불산입을 배당으로 처분(가장 보수적 가정)
    return {
        "출자금액": equity,
        "총차입금": borrowings,
        "적용배수": ratio,
        "한도차입금": limit,
        "초과차입금": excess,
        "지급이자": total_interest,
        "손금불산입 이자": disallowed,
        "처분": "배당" if disallowed else "해당없음",
        "근거": f"국제조세조정에 관한 법률 {thin_cap_basis(year)[0]}(과소자본 손금불산입), 동법 시행령 {thin_cap_basis(year)[1]}",
    }


# ── 과소자본: 차입금별 계산(0.59.0) ──────────────────────────────────────────
# 원문(조문 MCP law_article로 대조, 2026-11-16):
#  · 2021 사업연도부터: 국조법 제22조제2항(1호 국외지배주주 차입, 2호 그 특수관계인 차입, 3호 지급보증 제3자 차입)·제6항(높은 이자율부터),
#    시행령 제48조제1항(초과차입금적수 × 각 차입금 이자율)·제2항(높은 이자율 → 같은 이자율이면 차입시기가 늦은 것 → 둘 다 같으면 차입금 비율로 안분),
#    제49조(1호분 배당, 2호·3호분 기타사외유출), 제50조제1항(금융업 6배), 시행규칙 별지 제24호서식(갑) 손금불산입액 = 이자율 × 차입금 적수 ÷ 연중 일수.
#  · 2016~2020 사업연도: 구 국조법 제14조제1항, 구 시행령 제25조제1항(이자율 높은 차입금부터, 같은 이자율이면 차입시기가 늦은 것부터 —
#    이자율과 차입시기가 모두 같은 경우의 규정은 없음)·제6항(처분), 구 시행령 제26조(금융업 6배).
THIN_CAP_KINDS = {"직접": "직접", "국외지배주주": "직접", "direct": "직접",
                  "특수관계인": "특수관계인", "related": "특수관계인", "related_party": "특수관계인",
                  "보증": "보증", "지급보증": "보증", "guarantee": "보증", "guaranteed": "보증"}


def thin_cap_loans_basis(year):
    """사업연도 → 차입금별 계산 근거 문자열 묶음."""
    if year is not None and year <= 2020:
        return {"법": "구 국제조세조정에 관한 법률 제14조제1항", "배정": "구 시행령 제25조제1항",
                "처분": "구 시행령 제25조제6항", "상계": "구 국제조세조정에 관한 법률 제14조제4항",
                "배수": "구 시행령 제26조", "출자금액": "구 시행령 제25조제3항·제4항"}
    return {"법": "국제조세조정에 관한 법률 제22조제2항·제6항", "배정": "시행령 제48조제1항·제2항",
            "처분": "시행령 제49조", "상계": "국제조세조정에 관한 법률 제22조제5항",
            "배수": "시행령 제50조제1항", "출자금액": "시행령 제47조"}


def thin_cap_order_note(year):
    """제22조(구 제14조)와 소득 대비 과다이자(제24조, 구 제15조의2)의 관계 — 연도별 원문."""
    if year is None or year >= 2021:
        return ("소득 대비 과다 지급이자(국제조세조정에 관한 법률 제24조)도 적용되면 둘 중 손금불산입액이 큰 것 하나만 적용, 같으면 제22조"
                "(같은 법 제26조제1항) — 이 도구는 제24조 금액을 계산하지 않음")
    if year >= 2019:
        return ("소득 대비 과다이자비용(구 국제조세조정에 관한 법률 제15조의2, 2019.1.1. 이후 개시 과세연도분부터 — 법률 제17651호 부칙 제6조)도 "
                "적용되면 둘 중 큰 것 하나만 적용, 같으면 제14조(구 같은 법 제16조제1항) — 이 도구는 그 금액을 계산하지 않음")
    return "2018 사업연도까지는 소득 대비 과다이자비용 규정(구 제15조의2)이 적용되지 않음(법률 제17651호 부칙 제6조: 2019.1.1. 이후 개시 과세연도분부터)"


def thin_capitalization_loans(equity, loans, ratio=2, year=None, days_in_year=None):
    """차입금별 과소자본 손금불산입. loans = [{name?, kind, rate, jeoksu | average_balance | balance, borrowed_on?, interest?}]
    → {"결과", "계산", "주의"} 또는 {"error", "문제"}. 금액은 Fraction으로 계산하고 차입금별 손금불산입액은 원 미만 버림."""
    from fractions import Fraction as Fr
    from calendar import isleap
    from .inputs import to_date

    문제, 주의 = [], []
    if not loans:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["loans가 비어 있음 — 차입금을 1건 이상 넣는다"]}
    if days_in_year is not None and int(days_in_year) <= 0:
        문제.append(f"days_in_year={days_in_year} — 1 이상")
    D = int(days_in_year) if days_in_year else (366 if (year and isleap(year)) else 365)
    rows = []
    for n, l in enumerate(loans):
        tag = f"loans[{n}]" + (f"({l.get('name')})" if l.get("name") else "")
        n_err = len(문제)
        kind_in = l.get("kind")
        kind = THIN_CAP_KINDS.get(str(kind_in).strip()) if kind_in is not None else None
        if kind is None:
            문제.append(f"{tag}.kind={kind_in!r} — 허용값: '직접'(제2항제1호 국외지배주주로부터 차입), '특수관계인'(제2호), '보증'(제3호 지급보증 제3자 차입)")
        rate = l.get("rate")
        if rate is None or not (0 < float(rate) < 1):
            문제.append(f"{tag}.rate={rate!r} — 연 이자율을 소수로(예: 0.05 = 5%), 0 초과 1 미만")
        given = [k for k in ("jeoksu", "average_balance", "balance") if l.get(k) is not None]
        if len(given) != 1:
            문제.append(f"{tag} — jeoksu(차입금 적수, 원·일)·average_balance(적수 ÷ 연중 일수)·balance(잔액) 중 하나만 넣는다(받은 것: {given or '없음'})")
        elif int(l[given[0]]) < 0:
            문제.append(f"{tag}.{given[0]} — 음수 불가")
        if l.get("interest") is not None and int(l["interest"]) < 0:
            문제.append(f"{tag}.interest — 음수 불가")
        bd = None
        if l.get("borrowed_on"):
            try:
                bd = to_date(f"{tag}.borrowed_on", l["borrowed_on"])
            except ValueError as e:
                문제.append(str(e))
        if len(문제) > n_err:
            continue
        src = given[0]
        S = Fr(int(l[src])) if src == "jeoksu" else Fr(int(l[src])) * D
        rows.append({"순번": n, "이름": l.get("name") or f"차입금{n + 1}", "구분": kind,
                     "이자율": Fr(str(rate)), "이자율_표시": float(rate), "차입일": bd, "적수": S, "입력": src,
                     "interest": None if l.get("interest") is None else int(l["interest"])})
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}

    # 같은 이자율 차입금은 차입시기가 있어야 순서를 정할 수 있음(영 제48조②, 구 영 제25조①)
    by_rate = {}
    for r in rows:
        by_rate.setdefault(r["이자율"], []).append(r)
    no_date = [r["이름"] for g in by_rate.values() if len(g) > 1 for r in g if r["차입일"] is None]
    if no_date:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"같은 이자율 차입금 {no_date} — borrowed_on(차입일)이 필요. 같은 이자율이면 차입시기가 늦은 차입금부터 초과분에 넣음"
                       f"({thin_cap_loans_basis(year)['배정']})"]}
    if any(r["입력"] == "balance" for r in rows):
        주의.append("balance(잔액)로 넣은 차입금은 사업연도 중 잔액 변동이 없다고 보고 적수 = 잔액 × 연중 일수로 계산 — "
                  "변동이 있으면 jeoksu(일별 잔액 합계) 또는 average_balance(적수 ÷ 연중 일수)를 넣는다")
    if any(r["입력"] == "jeoksu" for r in rows) and not days_in_year:
        주의.append(f"연중 일수를 {D}일(역년 사업연도)로 봄 — 사업연도가 역년과 다르거나 1년이 아니면 days_in_year를 넣는다")

    old = year is not None and year <= 2020
    B = thin_cap_loans_basis(year)
    # 순서: 이자율 높은 것 → 차입일 늦은 것 → (같으면) 묶음
    rows_sorted = sorted(rows, key=lambda r: (-r["이자율"], -(r["차입일"].toordinal() if r["차입일"] else 0), r["순번"]))
    groups = []
    for r in rows_sorted:
        if groups and groups[-1][0]["이자율"] == r["이자율"] and groups[-1][0]["차입일"] == r["차입일"]:
            groups[-1].append(r)
        else:
            groups.append([r])
    tie_groups = [g for g in groups if len(g) > 1]
    if tie_groups and old:
        주의.append("이자율과 차입시기가 모두 같은 차입금 " + str([[r["이름"] for r in g] for g in tie_groups]) +
                  " — 2020 사업연도까지의 구 시행령 제25조제1항에는 이 경우의 순서 규정이 없음(차입금 비율 안분은 2021.2.17. 전부개정 시행령 제48조제2항에서 둠). "
                  "입력 순서대로 배정함 — 확인 필요")
    total_S = sum(r["적수"] for r in rows)
    eq_S = Fr(int(equity)) * D
    limit_S = eq_S * Fr(str(ratio))
    excess_S = max(Fr(0), total_S - limit_S)

    remaining = excess_S
    rank = 0
    for g in groups:
        if old or len(g) == 1:
            for r in g:
                rank += 1
                a = min(r["적수"], remaining)
                r["배정"], r["순위"] = a, rank
                remaining -= a
        else:
            rank += 1
            gs = sum(r["적수"] for r in g)
            take = min(gs, remaining)
            for r in g:
                r["배정"] = take * r["적수"] / gs if gs else Fr(0)
                r["순위"] = rank
            remaining -= take
    from math import floor
    out_rows, 배당, 기타 = [], 0, 0
    for r in rows:
        amt = floor(r["배정"] * r["이자율"] / D)
        disp = ("배당" if r["구분"] == "직접" else "기타사외유출") if amt else "해당없음"
        if r["구분"] == "직접":
            배당 += amt
        else:
            기타 += amt
        row = {"이름": r["이름"], "구분": {"직접": "국외지배주주 차입(제1호)", "특수관계인": "국외지배주주의 특수관계인 차입(제2호)",
                                       "보증": "국외지배주주 지급보증 제3자 차입(제3호)"}[r["구분"]] if not old else
               {"직접": "국외지배주주 차입", "특수관계인": "국외지배주주의 특수관계인 차입", "보증": "국외지배주주 지급보증 제3자 차입"}[r["구분"]],
               "이자율": r["이자율_표시"], "차입일": r["차입일"].isoformat() if r["차입일"] else None,
               "차입금 적수": int(r["적수"]) if r["적수"].denominator == 1 else float(r["적수"]),
               "배정 순위": r["순위"],
               "초과차입금적수 배정": int(r["배정"]) if r["배정"].denominator == 1 else round(float(r["배정"]), 2),
               "손금불산입 이자": amt, "소득처분": disp}
        if r["interest"] is not None:
            row["지급이자(입력)"] = r["interest"]
            if amt > r["interest"]:
                주의.append(f"{r['이름']}: 손금불산입 이자 {amt:,}원이 입력한 지급이자 {r['interest']:,}원보다 큼 — 이자율·적수 입력 확인")
        out_rows.append(row)
    total = 배당 + 기타
    처분 = ("배당·기타사외유출" if 배당 and 기타 else "배당" if 배당 else "기타사외유출" if 기타 else "해당없음")
    as_int = lambda x: int(x) if x.denominator == 1 else float(x)
    결과 = {
        "출자금액": int(equity),
        "연중 일수": D,
        "총차입금(평균잔액)": as_int(total_S / D),
        "적용배수": ratio,
        "한도차입금": as_int(limit_S / D),
        "초과차입금(평균잔액)": as_int(excess_S / D),
        "차입금 적수 합계": as_int(total_S),
        "출자금액 적수": as_int(eq_S),
        "초과차입금적수": as_int(excess_S),
        "손금불산입 이자": total,
        "배당 처분": 배당,
        "기타사외유출 처분": 기타,
        "처분": 처분,
        "차입금별": out_rows,
        "근거": f"{B['법']}, {B['배정']}, {B['처분']}" + ("" if old else ", 시행규칙 별지 제24호서식(갑)"),
    }
    계산 = {
        "산식": "초과차입금적수 = 차입금 적수 합계 − 출자금액 적수 × 배수. 이자율 높은 차입금부터(같은 이자율이면 차입일이 늦은 것부터"
              + (", 이자율·차입일이 모두 같으면 차입금 적수 비율로 안분" if not old else "") +
              ") 초과차입금적수를 채우고, 차입금별 손금불산입 이자 = 배정 적수 × 이자율 ÷ 연중 일수(원 미만 버림)",
        "출자금액": "equity를 사업연도 종료일 현재 출자금액(" + B["출자금액"] + ": 자산 − 부채(충당금 포함, 미지급 법인세 제외)와 납입자본금 중 큰 금액 × 국외지배주주 납입자본금비율)으로 보고 × 연중 일수로 적수 환산. "
                  "사업연도 중 증자·감자 등으로 자본이 변동했으면 나누어 계산한 적수 ÷ 연중 일수를 넣는다",
        "처분": f"제1호(국외지배주주 직접) 차입분 배당, 제2호(특수관계인)·제3호(지급보증 제3자) 차입분 기타사외유출({B['처분']})",
    }
    if tie_groups and not old:
        계산["안분"] = "이자율과 차입일이 모두 같은 차입금 " + str([[r["이름"] for r in g] for g in tie_groups]) + "은 차입금 적수 비율로 안분(시행령 제48조제2항)"
    return {"결과": 결과, "계산": 계산, "주의": 주의, "근거표": B}


# 영 제26조①·④, 제27조⑤·⑥, 제29조①·⑤: 2016~2026 계산 규칙 동일.
_PRODUCTION_METHODS = {
    "광업권": ("생산량비례법", "정액법"),
    "폐기물매립시설": ("생산량비례법", "정액법"),
    "광업용_유형자산": ("생산량비례법", "정률법", "정액법"),
}
_RATE_DEPRECIATION_METHODS = ("정액법", "정률법")
_DEPRECIATION_METHODS = (*_RATE_DEPRECIATION_METHODS, "생산량비례법")
_LIFE_CHANGE_LIMITS = {
    "부식마모": 50, "가동률증가": 50, "신기술": 50, "가동률감소": 50,
    "KIFRS최초": 25, "기준내용연수변경": 25,
}
# 사업연도가 아닌 신고·결정·경정일의 연도표. 대통령령 제36130호 부칙 제4조.
_MINE_REMAINING_UNITS_FROM = date(2026, 2, 27)      # 이날 이후 신고·결정·경정분. 시행령 제26조는 2027.1.1. 시행본에서 그대로


def _depreciation_error(field, problem):
    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [problem], "필요 입력": [field]}


def _depreciation_changes(method, useful_life, method_change, life_change, fy_start):
    from .calc_deadline import add_months
    from .inputs import to_date

    method_detail = life_detail = None
    if method_change is not None:
        if not isinstance(method_change, dict):
            raise ValueError("method_change는 객체로 입력하세요")
        prior = method_change.get("prior_method")
        approved = method_change.get("approved", True)
        change_year = method_change.get("is_change_year", True)
        if prior not in _DEPRECIATION_METHODS or method not in _DEPRECIATION_METHODS:
            raise ValueError("method와 prior_method에 구체적인 상각방법이 필요합니다(영 제27조) — 다음 중 하나: " + ", ".join(_DEPRECIATION_METHODS))
        if type(approved) is not bool or type(change_year) is not bool:
            raise ValueError("approved와 is_change_year는 참·거짓으로 입력하세요")
        method_detail = {
            "변경전": prior, "변경후": method, "승인": approved, "변경연도": change_year,
            "적용조문": "법인세법 시행령 제27조" + (
                "⑤" if not approved else "⑥" + {"정액법": "1호", "정률법": "2호", "생산량비례법": "3호"}[method]
                if prior != method else "①"),
        }
        if not approved:
            method = prior

    if life_change is not None:
        if not isinstance(life_change, dict):
            raise ValueError("useful_life_change는 객체로 입력하세요")
        prior = life_change.get("prior_useful_life")
        approved = life_change.get("approved", True)
        if type(prior) is not int or prior < 1 or type(approved) is not bool:
            raise ValueError("prior_useful_life(양의 정수)와 approved(참·거짓)를 확인하세요")
        if type(useful_life) is not int or useful_life < 1:
            raise ValueError("변경 후 useful_life(양의 정수)가 필요합니다")
        life_detail = {"변경전": prior, "변경후": useful_life, "승인": approved, "법정범위": None}
        if approved:
            reason = life_change.get("reason")
            base = life_change.get("base_useful_life")
            book = life_change.get("book_useful_life")
            if reason is not None and reason not in _LIFE_CHANGE_LIMITS:
                raise ValueError("영 제29조①에 해당하는 내용연수 변경 사유가 필요합니다 — 다음 중 하나: " + ", ".join(_LIFE_CHANGE_LIMITS))
            for field, value in (("base_useful_life", base), ("book_useful_life", book)):
                if value is not None and (type(value) is not int or value < 1):
                    raise ValueError(f"{field}는 양의 정수로 입력하세요")
            if base is not None:
                if reason is None:
                    raise ValueError("base_useful_life와 함께 변경 사유 reason을 입력하세요")
                pct = _LIFE_CHANGE_LIMITS[reason]
                lower = _x(base) * (100 - pct) / 100
                upper = _x(base) * (100 + pct) / 100
                if not lower <= useful_life <= upper:
                    raise ValueError(f"변경 후 내용연수가 기준내용연수 ±{pct}% 범위 밖입니다(영 제29조①)")
                life_detail["법정범위"] = [float(lower), float(upper)]
            if reason in ("KIFRS최초", "기준내용연수변경") and useful_life < prior:
                if book is None:
                    raise ValueError("내용연수 단축 시 book_useful_life가 필요합니다(영 제29조①5·6호)")
                if reason == "기준내용연수변경" and base is None:
                    raise ValueError("결산내용연수 하한 판정에는 변경된 base_useful_life가 필요합니다(영 제29조①6호)")
                # 제6호 단서: 결산내용연수가 변경된 기준내용연수의 ±25% 안에 있는 경우에만 하한 적용.
                if (reason == "KIFRS최초" or lower <= book <= upper) and useful_life < book:
                    raise ValueError("변경 후 내용연수는 결산내용연수 이상이어야 합니다(영 제29조①5·6호)")
            prior_end = life_change.get("prior_change_fy_end")
            if prior_end is not None:
                earliest = add_months(to_date("prior_change_fy_end", prior_end), 36)
                if earliest > to_date("fy_start", fy_start):
                    raise ValueError("최초 변경 적용 사업연도 종료일부터 3년이 지나야 합니다(영 제29조⑤)")
                life_detail["재변경_가능일"] = earliest.isoformat()
        else:
            useful_life = prior
    return method, useful_life, method_detail, life_detail


def _changed_depreciation_base(change):
    base = change.get("change_year_tax_base")
    if type(base) is not int or base < 0:
        raise ValueError("후속 사업연도의 change_year_tax_base(0 이상 정수)가 필요합니다")
    return base


def _production_quantity(units, field, default=None, *, positive=False):
    value = units.get(field, default)
    if (type(value) not in (int, float) or (isinstance(value, float) and not math.isfinite(value))
            or value < 0 or (positive and value == 0)):
        raise ValueError(f"{field}에 {'양수' if positive else '0 이상의 수'}를 입력하세요")
    return value


def _production_depreciation(units, asset_class, change, converted, tax_action_date,
                             acquisition, opening, deemed_capex):
    from .inputs import supported_year, to_date

    if not isinstance(units, dict):
        raise ValueError("생산량비례법에는 production_units 객체가 필요합니다")
    current = _production_quantity(units, "current_output")
    total = _production_quantity(units, "total_estimated", positive=True)
    cumulative = _production_quantity(units, "prior_cumulative_output", 0)
    inferred_basis = None
    if asset_class in _PRODUCTION_METHODS:
        inferred_basis = "폐기물매립시설" if asset_class == "폐기물매립시설" else "광구"
    change_year = converted and change.get("is_change_year", True)
    unit_basis = units.get("unit_basis")
    if unit_basis is None:
        unit_basis = inferred_basis
    if ((unit_basis is not None or not change_year) and unit_basis not in ("광구", "폐기물매립시설")
            or (inferred_basis and inferred_basis != unit_basis)):
        raise ValueError("자산 종류에 맞는 unit_basis(광구 또는 폐기물매립시설)가 필요합니다")

    revised = False
    if unit_basis == "광구" and not change_year:
        action = to_date("tax_action_date", tax_action_date)
        supported_year("tax_action_date", action, max_year=2027)
        revised = action >= _MINE_REMAINING_UNITS_FROM
    article = "법인세법 시행령 제26조②3호" + ("가목" if unit_basis == "광구" else "나목")
    if change_year or revised:
        base = opening
        denominator = _x(total) - _x(cumulative)
        source = "기초미상각"
        if change_year:
            article = "법인세법 시행령 제27조⑥3호"
        else:
            article += " (대통령령 제36130호 부칙 제4조)"
    elif converted:
        base = _changed_depreciation_base(change) + deemed_capex
        denominator = _x(_production_quantity(change, "change_year_remaining_estimated", positive=True))
        source = "변경연도"
        article = "법인세법 시행령 제27조⑥3호 (변경 시점 기준)"
    else:
        base, denominator, source = acquisition, _x(total), "취득가액"
    if denominator <= 0:
        raise ValueError("총채굴(매립)예정량은 기준일 전 누적 채굴(매립)량보다 커야 합니다")
    ratio = _x(current) / denominator
    detail = {
        "기준금액": base, "기준금액_구분": source, "당기생산량": current,
        "총예정량": total, "변경전_누적생산량": cumulative,
        "분모_기준예정량": int(denominator) if denominator.denominator == 1 else float(denominator),
        "적용조문": article,
    }
    return ratio, detail


def depreciation_adjustment(year, method, acquisition_cost, booked_depreciation,
                            useful_life=None, rate=None, asset_class=None,
                            accumulated_dep_begin=None, accumulated_dep_end=None,
                            expensed_capex=0, repair_total=None, periodic_repair=False,
                            prior_book_value=None, prior_deemed_capex=0, prior_disallowed=0,
                            in_service_date=None, fy_start=None, fy_end=None, tax_exempt=False,
                            method_change=None, useful_life_change=None, production_units=None,
                            tax_action_date=None):
    """법인세 감가상각 시부인(법인세법 제23조, 시행령 제26조·제28조·제30조·제31조·제32조)."""
    from .. import vocab
    from .inputs import supported_year

    try:
        supported_year("year", year, 2027)   # 제23조·영 제24조~제32조·규칙 별표가 2027.1.1. 시행본에서 그대로(engine/verified2027.py)
    except ValueError as exc:
        return _depreciation_error("year", str(exc))

    # ── 연도별 판단 규칙 ──────────────────────────────────────────────
    rule_data = vocab.rule("감가상각_시부인", year)
    상각률표 = rule_data["상각률표"]
    무신고_상각방법 = rule_data["무신고_상각방법"]
    정액법만_허용 = rule_data["정액법만_허용"]
    정률법_잔존가액_비율 = rule_data["정률법_잔존가액_비율"]
    상각종료_비망가액 = rule_data["상각종료_비망가액"]
    수선비_장부가액_비율 = rule_data["수선비_장부가액_비율"]
    소액수선비_기준 = rule_data["소액수선비_기준"]

    판단_목록 = []

    # ── 사업연도 기간 ──────────────────────────────────────────────────
    fy_s = fy_start or f"{year}-01-01"
    fy_e = fy_end or f"{year}-12-31"
    총월수 = months_in(fy_s, fy_e)
    if 총월수 != 12:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"사업연도 월수가 {총월수}개월 — 12개월만 지원"],
                "필요 입력": ["사업연도 12개월 확인"]}

    try:
        적용방법, useful_life, 방법변경, 연수변경 = _depreciation_changes(
            method, useful_life, method_change, useful_life_change, fy_s)
    except (ValueError, TypeError, OverflowError) as exc:
        return _depreciation_error("method_change 또는 useful_life_change", str(exc))
    방법전환 = bool(방법변경 and 방법변경["승인"] and 방법변경["변경전"] != 적용방법)
    if 연수변경:
        판단_목록.append({"항목": "내용연수 변경", "결론": f"{useful_life}년 적용",
                          "근거": "법인세법 시행령 제29조①·⑤",
                          "이유": "변경 승인" if 연수변경["승인"] else "미승인으로 종전 내용연수 유지"})
        if not 연수변경["승인"]:
            rate = None

    # ── 기타 무형자산(영 제24조제1항제2호차목, 대통령령 제35350호 2025.2.28.) ──────────
    # 부칙 제6조: 제24조①2호·제26조①④·제28조①2호 개정규정은 "이 영 시행일이 속하는 사업연도에 감가상각하는 경우부터".
    # 신고: 제26조①9호 — 연 단위 신고 내용연수(기업회계기준 내용연수)에 따라 매 사업연도별 경과월수에 비례.
    # 무신고: 제26조④6호 — 5년 동안 매년 균등액. 내용연수범위(제28조①2호)·별표4 상각률은 적용하지 않음.
    기타무형 = asset_class == "기타무형자산"
    if 기타무형:
        문제 = []
        if fy_e < "2025-02-28":
            문제.append(f"사업연도 {fy_s}~{fy_e} — 영 제24조①2호차목(기타 무형자산)은 2025.2.28.이 속하는 사업연도부터(대통령령 제35350호 부칙 제6조). "
                      "그 전 사업연도에는 차목이 없어 감가상각자산 목록 밖 — 이 도구 범위 밖(확인 필요)")
        if 적용방법 in ("정률법", "생산량비례법"):
            문제.append("기타 무형자산은 영 제26조①9호(신고 내용연수 경과월수 비례) 또는 ④6호(무신고 5년 균등)만 — method='정액법'(내용연수 신고) 또는 '무신고'")
        if rate is not None:
            문제.append("기타 무형자산은 별표4 상각률을 쓰지 않음 — rate 대신 useful_life(신고) 또는 method='무신고'")
        if method == "정액법" and (useful_life is None or useful_life < 1):
            문제.append("기타 무형자산 신고분은 useful_life에 연 단위로 신고한 내용연수(기업회계기준 내용연수, 1년 이상) 필요(영 제26조①9호)")
        if 문제:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제, "필요 입력": ["기타 무형자산 적용 조건 확인"]}

    # ── 상각 방법 결정 (무신고) ──────────────────────────────────────
    실제방법 = 적용방법
    if 기타무형:
        실제방법 = "정액법"
        n = useful_life if method == "정액법" else 5
        판단_목록.append({"항목": "상각방법(기타 무형자산)",
                          "결론": (f"신고 내용연수 {n}년(기업회계기준) — 매 사업연도별 경과월수에 비례: 취득가액 × 경과월수 ÷ ({n} × 12)"
                                   if method == "정액법" else "무신고 — 5년 동안 매년 균등액: 취득가액 ÷ 5"),
                          "근거": ("법인세법 시행령 제26조①9호" if method == "정액법" else "법인세법 시행령 제26조④6호")
                                  + "(대통령령 제35350호, 부칙 제6조: 2025.2.28.이 속하는 사업연도부터)",
                          "이유": "영 제24조①2호차목 무형자산 — 내용연수범위·별표4 상각률 미적용(영 제28조①2호)"})
        if method == "무신고" and in_service_date is not None and in_service_date > fy_s:
            # 영 제26조⑨(2025.2.28. 시행본): "제1항의 규정을 적용함에 있어서 사업연도 중에 취득하여 사업에 사용한 감가상각자산에 대한 상각범위액은
            # 사업에 사용한 날부터 당해 사업연도종료일까지의 월수에 따라 계산" — 자산 종류를 가리지 않는 문언이라 ④6호 균등액에도 적용.
            판단_목록.append({"항목": "사업연도 중 사용개시(무신고 기타 무형자산)",
                              "결론": "취득가액 ÷ 5의 균등액을 사업에 사용한 날부터 사업연도 종료일까지의 월수로 계산(1월 미만은 1월)",
                              "근거": "법인세법 시행령 제26조⑨·④6호",
                              "이유": "⑨은 '감가상각자산에 대한 상각범위액' 전체에 적용되는 문언. 이 경우를 직접 다룬 해석·판례는 없음"
                                      "(국세법령정보시스템 검색 '기타 무형자산 무신고 5년 균등 월할'·'시행령 제26조 제4항 제6호', 2026-11-15)"})
    elif method == "무신고":
        if asset_class is None:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["무신고 시 asset_class 필요 (영 제26조④)"],
                    "필요 입력": ["asset_class"]}
        실제방법 = (_PRODUCTION_METHODS[asset_class][0] if asset_class in _PRODUCTION_METHODS
                  else 무신고_상각방법.get(asset_class))
        판단_목록.append({"항목": "상각방법(무신고)", "결론": f"무신고 → {asset_class} 법정방법 {실제방법} 적용",
                          "근거": "법인세법 시행령 제26조④", "이유": f"자산 구분 '{asset_class}'의 무신고 법정 상각방법"})
    else:
        판단_목록.append({"항목": "상각방법", "결론": f"신고방법 {실제방법} 적용",
                          "근거": "법인세법 제23조①", "이유": "신고한 상각방법"})

    허용방법 = _PRODUCTION_METHODS.get(asset_class, _RATE_DEPRECIATION_METHODS)
    if asset_class in 정액법만_허용 or 기타무형:
        허용방법 = ("정액법",)
    if (실제방법 not in 허용방법 or
            (방법변경 and (방법변경["변경전"] not in 허용방법 or 방법변경["변경후"] not in 허용방법))):
        return _depreciation_error("method, prior_method, asset_class",
                                   f"자산 구분 '{asset_class}'의 허용 상각방법: {', '.join(허용방법)}만 허용(영 제26조①)")
    if 방법변경:
        판단_목록.append({"항목": "상각방법 변경", "결론": f"{실제방법} 적용",
                          "근거": 방법변경["적용조문"],
                          "이유": "변경 승인" if 방법변경["승인"] else "미승인 임의 변경으로 종전 방법 유지"})
    생산량비례 = 실제방법 == "생산량비례법"
    if 생산량비례:
        useful_life = rate = None

    # ── 상각률 결정 ─────────────────────────────────────────────────
    표상각률 = None
    if 기타무형:
        최종상각률 = 1 / n          # 표시·엑셀용. 계산은 분수 1/n
        useful_life = None          # 별표4 조회 건너뜀
        rate = None
    useful_life_key = str(useful_life) if useful_life is not None else None
    if useful_life is not None:
        if useful_life_key not in 상각률표:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"내용연수 {useful_life}년 — 별표4 범위(2~60년) 벗어남"],
                    "필요 입력": ["useful_life (2~60년)"]}
        표상각률 = 상각률표[useful_life_key][실제방법]
        판단_목록.append({"항목": "상각률", "결론": f"별표4 {useful_life}년 {실제방법} 상각률 {표상각률:.4f}",
                          "근거": "법인세법 시행규칙 별표4", "이유": f"내용연수 {useful_life}년"})

    if rate is not None:
        if useful_life is not None and 표상각률 is not None:
            if abs(rate - 표상각률) > 1e-9:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"rate({rate})와 별표4 상각률({표상각률}) 불일치"],
                        "필요 입력": ["rate 또는 useful_life 하나만으로 계산"]}
            판단_목록.append({"항목": "상각률(직접 입력)", "결론": f"직접 입력 rate={rate} ≅ 별표4 {표상각률} (일치 확인)",
                              "근거": "법인세법 시행규칙 별표4", "이유": "useful_life와 rate 모두 주어짐"})
        최종상각률 = rate
    elif 표상각률 is not None:
        최종상각률 = 표상각률
    elif 기타무형 or 생산량비례:
        pass
    else:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["useful_life 또는 rate 필요 — 상각률 미확정"],
                "필요 입력": ["useful_life 또는 rate"]}

    # ── 기초/기말 감가상각누계액 ─────────────────────────────────────
    기초누계 = accumulated_dep_begin
    기말누계 = accumulated_dep_end
    if 기초누계 is None and 기말누계 is not None:
        기초누계 = 기말누계 - booked_depreciation
    elif 기초누계 is not None and 기말누계 is None:
        기말누계 = 기초누계 + booked_depreciation
    elif 기초누계 is not None and 기말누계 is not None:
        if 기초누계 + booked_depreciation != 기말누계:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"기초 누계({기초누계}) + 당기 감가상각비({booked_depreciation}) ≠ 기말 누계({기말누계})"],
                    "필요 입력": ["accumulated_dep_begin 또는 accumulated_dep_end — 기초 또는 기말 감가상각누계액 (둘 다 주면 일치해야 함)"]}
    else:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["accumulated_dep_begin 또는 accumulated_dep_end 필요"],
                "필요 입력": ["accumulated_dep_begin 또는 accumulated_dep_end — 기초 또는 기말 감가상각누계액"]}

    # ── 사용월수 ───────────────────────────────────────────────────
    사용월수 = 총월수
    if 생산량비례:
        판단_목록.append({"항목": "월할", "결론": "월할 미적용", "근거": "법인세법 시행령 제26조②3호",
                          "이유": "사업연도의 실제 채굴량·매립량을 사용"})
    elif in_service_date is not None:
        사용개시일 = in_service_date if in_service_date > fy_s else fy_s
        사용월수 = months_in(사용개시일, fy_e)
        판단_목록.append({"항목": "사용월수(월할)", "결론": f"{사용월수}개월 (사용개시일 {사용개시일} ~ 사업연도 종료 {fy_e})",
                          "근거": "법인세법 시행령 제26조⑨·제28조④", "이유": "사업연도 중 취득·사용개시"})

    # ── 즉시상각의제 여부 판단 (영 제31조③) ──────────────────────
    당기즉시상각의제 = expensed_capex
    if repair_total is None:
        repair_total = expensed_capex

    소액기준충족 = repair_total < 소액수선비_기준
    장부가액5퍼센트충족 = (prior_book_value is not None
                            and prior_book_value > 0
                            and repair_total < prior_book_value * 수선비_장부가액_비율)
    주기적수선충족 = periodic_repair  # 3년 미만 주기적 수선

    # 수선비 총액이 소액수선비 기준 이상이고 주기적 수선도 아니며
    #   prior_book_value가 없으면 5% 기준을 판단할 수 없으므로 error
    if not 소액기준충족 and not 주기적수선충족 and prior_book_value is None:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"수선비 총액 {repair_total:,}원 >= 소액수선비 기준 {소액수선비_기준:,}원, "
                         f"prior_book_value 없음 — 수선비 5% 기준 판단 불가 (영 제31조③2호)"],
                "필요 입력": ["prior_book_value — 직전 사업연도말 장부가액(수선비 5% 기준)"]}

    # 영 제31조③: 아래 중 하나라도 해당하면 즉시상각의제 아님(비용 처리 지출 그대로 손금)
    면제사유 = []
    if 소액기준충족:
        면제사유.append(f"수선비 총액 {repair_total:,}원 < 소액수선비 기준 {소액수선비_기준:,}원 (영 제31조③1호)")
    if prior_book_value is not None and prior_book_value > 0 and 장부가액5퍼센트충족:
        면제사유.append(f"수선비 총액 {repair_total:,}원 < 직전 장부가액 {prior_book_value:,}원의 5%({prior_book_value * 수선비_장부가액_비율:,.0f}원) 미만 (영 제31조③2호)")
    if 주기적수선충족:
        면제사유.append("3년 미만 주기적 수선 (영 제31조③3호)")

    if 면제사유:
        당기즉시상각의제 = 0
        판단_목록.append({"항목": "즉시상각의제 예외(영 제31조③)", "결론": "즉시상각의제 아님(비용 처리 지출 그대로 손금)",
                          "근거": "법인세법 시행령 제31조③", "이유": " · ".join(면제사유)})
    elif expensed_capex > 0:
        판단_목록.append({"항목": "즉시상각의제(법 제23조④2호, 영 제31조②)", "결론": f"즉시상각의제 해당 → 당기 즉시상각의제액 {당기즉시상각의제:,}원",
                          "근거": "법인세법 제23조④2호, 시행령 제31조②(③ 예외 해당 없음)", "이유": "비용 처리한 자본적 지출은 당기 감가상각비에 합산"})

    # ── 세무상 취득가액 / 기초 미상각잔액 ──────────────────────────
    세무상취득가액 = acquisition_cost + prior_deemed_capex + 당기즉시상각의제

    # 기초 세무상 미상각잔액 (정률법)
    기초세무상미상각 = acquisition_cost - 기초누계 + prior_disallowed + 당기즉시상각의제

    # ── 상각범위액 ─────────────────────────────────────────────────
    월할계수 = _x(사용월수) / 12   # 분수로 계산(상각률 0.451 같은 곱의 부동소수 절사 오차 방지), 원 미만은 아래에서 버림

    비망가액 = min(_x(acquisition_cost) * _x(상각종료_비망가액["비율"]), 상각종료_비망가액["한도"])
    상각종료상한 = max(0, 기초세무상미상각 - 비망가액)
    정액기준 = 세무상취득가액 if 실제방법 == "정액법" else None
    기준구분 = "취득가액" if 실제방법 == "정액법" else "기초미상각"
    정액상한 = False
    생산량내역 = None
    if 생산량비례:
        try:
            ratio, 생산량내역 = _production_depreciation(
                production_units, asset_class, method_change, 방법전환, tax_action_date,
                세무상취득가액, 기초세무상미상각, 당기즉시상각의제)
        except (ValueError, TypeError, OverflowError) as exc:
            return _depreciation_error("production_units, tax_action_date 또는 method_change", str(exc))
        기준구분 = 생산량내역["기준금액_구분"]
        최종상각률 = float(ratio)
        범위액 = min(max(0, _x(생산량내역["기준금액"]) * ratio), 상각종료상한)
        판단_목록.append({"항목": "생산량비례법", "결론": f"{기준구분} 기준",
                          "근거": 생산량내역["적용조문"], "이유": "당기 생산량을 기준예정량으로 나눈 비율"})
    elif 기타무형:
        from fractions import Fraction as _F
        범위액 = max(0, _x(세무상취득가액) * _F(1, n) * 월할계수)
        if 범위액 > max(0, 기초세무상미상각):   # 5년(신고 내용연수) 균등 — 누계가 취득가액을 넘지 않게 미상각잔액에서 멈춤
            범위액 = max(0, 기초세무상미상각)
            판단_목록.append({"항목": "상각범위액 상한", "결론": f"세무상 미상각잔액 {기초세무상미상각:,}원에서 멈춤",
                              "근거": "법인세법 시행령 제26조①9호·④6호", "이유": "균등 상각 누계는 취득가액 이내"})
    elif 실제방법 == "정액법":
        if 방법전환:
            if 방법변경["변경연도"]:
                정액기준, 기준구분 = 기초세무상미상각, "기초미상각"
            else:
                try:
                    정액기준 = _changed_depreciation_base(method_change) + 당기즉시상각의제
                except ValueError as exc:
                    return _depreciation_error("method_change.change_year_tax_base", str(exc))
                기준구분 = "변경연도"
        범위액 = max(0, _x(정액기준) * _x(최종상각률) * 월할계수)
        정액상한 = bool(방법변경 or 연수변경 or 범위액 > 기초세무상미상각)
        if 정액상한:
            범위액 = min(범위액, 상각종료상한)
    else:  # 정률법 — 영 제26조⑥⑦: 잔존가액 5%를 미리 빼지 않음
        # 기본 상각범위액 = 기초 미상각잔액 × 상각률 × 월할 (잔존가액 차감 없음)
        기본범위액 = max(0, _x(기초세무상미상각) * _x(최종상각률) * 월할계수)
        # 미상각잔액 − 기본범위액 ≤ 취득가액×5% 가 처음 되는 해 → 잔존가액(5%) 가산 (영 제26조⑥)
        상각후잔액 = 기초세무상미상각 - 기본범위액
        # 미상각잔액 − 기본범위액 ≤ 취득가액×5% 이면 잔존가액(5%) 가산 (영 제26조⑥)
        if 상각후잔액 <= _x(acquisition_cost) * _x(정률법_잔존가액_비율):
            기본범위액 += _x(acquisition_cost) * _x(정률법_잔존가액_비율)
        # 상각범위액 상한 = 미상각잔액 − 비망가액 (영 제26조⑦)
        상한 = 기초세무상미상각 - 비망가액
        범위액 = max(0, min(기본범위액, 상한))

    범위액 = _floor(범위액)

    # ── 회사계상액 ────────────────────────────────────────────────
    회사계상액 = booked_depreciation + 당기즉시상각의제

    # ── 상각부인액 / 시인부족액 ───────────────────────────────────
    상각부인액 = max(0, 회사계상액 - 범위액)
    시인부족액 = max(0, 범위액 - 회사계상액)

    # ── 전기부인액 추인 (영 제32조①) ─────────────────────────────
    전기부인추인 = 0
    if 시인부족액 > 0 and prior_disallowed > 0:
        전기부인추인 = min(시인부족액, prior_disallowed)

    # 추인 후 남은 시인부족액
    추인후시인부족 = 시인부족액 - 전기부인추인

    # ── 감가상각의제 (영 제30조, 감면법인) ───────────────────────
    감가상각의제액 = 0
    if tax_exempt and 추인후시인부족 > 0:
        감가상각의제액 = 추인후시인부족

    소멸시인부족 = 추인후시인부족 - 감가상각의제액

    # ── 기말 상각부인누계액 ───────────────────────────────────────
    # formula: prior_disallowed + 상각부인액 − 전기부인추인 − 감가상각의제 (max(0, …) 자르기 금지)
    기말부인누계 = prior_disallowed + 상각부인액 - 전기부인추인 - 감가상각의제액

    # ── 세무상 미상각잔액 (명세서 정의) ───────────────────────────
    # 기말_상각부인누계액 = prior_disallowed + 상각부인액 − 전기부인추인 − 감가상각의제 (자르기 금지)
    기말상각부인누계 = prior_disallowed + 상각부인액 - 전기부인추인 - 감가상각의제액
    세무상미상각잔액 = acquisition_cost - 기말누계 + 기말상각부인누계
    # 원 미만 버림, 음수면 0
    세무상미상각잔액 = max(0, int(세무상미상각잔액))

    # ── 세무조정 구성 ────────────────────────────────────────────
    settlements = []
    if 상각부인액 > 0:
        settlements.append({"구분": "상각부인액", "조정": "손금불산입", "금액": 상각부인액, "소득처분": "유보"})
    if 전기부인추인 > 0:
        settlements.append({"구분": "전기 상각부인액 추인", "조정": "손금산입", "금액": 전기부인추인, "소득처분": "△유보"})
    if 감가상각의제액 > 0:
        settlements.append({"구분": "감가상각의제", "조정": "손금산입", "금액": 감가상각의제액, "소득처분": "△유보"})

    처분별 = {}
    for s in settlements:
        처분별[s["소득처분"]] = 처분별.get(s["소득처분"], 0) + s["금액"]
    처분별 = {k: v for k, v in 처분별.items() if v != 0}
    손금불산입 = sum(v for k, v in 처분별.items() if k != "△유보")

    # ── 계산 근거 판단 ──────────────────────────────────────────
    if 방법변경:
        방법변경["기준금액_구분"] = 기준구분
    계산_근거 = []
    계산_근거.append({"항목": f"상각범위액({실제방법})",
                      "금액": 범위액,
                      "산식": (f"({세무상취득가액:,}) × 1/{n} × {사용월수}/{12} (기타 무형자산)" if 기타무형 else
                               f"기준금액 {생산량내역['기준금액']:,} × {생산량내역['당기생산량']} ÷ {생산량내역['분모_기준예정량']} (비망가액 상한 적용)"
                               if 생산량비례 else
                               f"({정액기준:,}) × {최종상각률} × {사용월수}/{12}"
                               if 실제방법 == "정액법" else
                               f"기초 미상각잔액 {기초세무상미상각:,} × 상각률 {최종상각률} × {사용월수}/{12} (잔존가액 5% 사전차감 없음, 상각 종료 시 비망가액 적용, 영 제26조⑥⑦)")})

    # ── 결과 조립 ────────────────────────────────────────────────
    결과 = {
        "세무조정": settlements,
        "소득처분별_합계": 처분별,
        "손금불산입_합계": 손금불산입,
        "상각범위액": 범위액,
        "회사계상액": 회사계상액,
        "상각부인액": 상각부인액,
        "시인부족액": 시인부족액,
        "전기부인액_추인": 전기부인추인,
        "감가상각의제": 감가상각의제액,
        "기말_상각부인누계액": 기말부인누계,
        "세무상_미상각잔액": 세무상미상각잔액,
    }
    계산 = {
        "상각방법": 실제방법,
        "상각방법_변경": 방법변경,
        "내용연수_변경": 연수변경,
        "정액법_적용기준액": 정액기준,
        "정액법_상각종료_상한적용": 정액상한,
        "생산량비례_내역": 생산량내역,
        "비망가액": float(비망가액),
        "정률법_잔존가액": float(_x(acquisition_cost) * _x(정률법_잔존가액_비율)),
        "상각률": 최종상각률,
        "사용월수": 사용월수,
        "즉시상각의제액": 당기즉시상각의제,
        "세무상 취득가액": 세무상취득가액,
        "기초 미상각잔액(즉시상각의제 포함)": 기초세무상미상각,
        "기초 감가상각누계액": 기초누계,
        "기말 감가상각누계액": 기말누계,
        "소멸 시인부족액": 소멸시인부족,
    }
    return {"결과": 결과, "계산": 계산, "판단": 판단_목록, "산식": 계산_근거}


def reverse_deemed_repair(year, method, acquisition_cost, booked_depreciation,
                          observed_disallowed, prior_book_value, periodic_repair=False, **options):
    """비용 처리한 자본적 성격의 수선비 전액이 해당 자산의 당기 수선비 총액인 경우."""
    from bisect import bisect_left, bisect_right

    if min(acquisition_cost, booked_depreciation, observed_disallowed, prior_book_value) < 0:
        raise ValueError("금액은 0원 이상")

    def forward(repair):
        return depreciation_adjustment(
            year, method, acquisition_cost, booked_depreciation,
            expensed_capex=repair, prior_book_value=prior_book_value,
            periodic_repair=periodic_repair, **options,
        )

    baseline = forward(0)
    if "error" in baseline:
        return baseline
    if not 0 < baseline["계산"]["상각률"] < 1:
        raise ValueError("수선비 역산에는 0 초과 1 미만 상각률 필요")

    def disallowed(repair):
        return forward(repair)["결과"]["상각부인액"]

    if baseline["결과"]["상각부인액"] > observed_disallowed:
        lowest = highest = None
    elif periodic_repair:
        lowest, highest = (0, None) if baseline["결과"]["상각부인액"] == observed_disallowed else (None, None)
    else:
        # 두 상각방법 모두 상각범위액의 증가폭은 수선비 증가폭 이하이다.
        # 정률법 잔존가액 가산이 끝나는 경계에서는 상각부인액이 위로 뛸 수 있다.
        upper = max(1, observed_disallowed)
        while disallowed(upper) <= observed_disallowed:
            upper *= 2
        candidates = range(upper + 1)
        lowest = bisect_left(candidates, observed_disallowed, key=disallowed)
        highest = bisect_right(candidates, observed_disallowed, key=disallowed) - 1
        if highest < lowest:
            lowest = highest = None

    status = "해 없음" if lowest is None else "금액 확정" if lowest == highest else "복수 가능"
    result = {"판정": status, "수선비": lowest if status == "금액 확정" else None,
              "가능_최소": lowest, "가능_최대": highest}
    if status == "금액 확정":
        check = forward(lowest)
        result.update(즉시상각의제액=check["계산"]["즉시상각의제액"],
                      상각범위액=check["결과"]["상각범위액"],
                      상각부인액=check["결과"]["상각부인액"])
    citation = ("법인세법 제23조①, 시행령 제26조②·⑥·⑦·⑨·제31조①~③" if year < 2019
                else "법인세법 제23조①·④2호, 시행령 제26조②·⑥·⑦·⑨·제31조②·③")
    return {"결과": result, "근거": f"{citation} ({year}년 사업연도)"}


def accounting_correction_credit(correction_year, overpaid_tax, available_tax,
                                prior_amended_tax=0):
    """제58조의3 대상 과납액 한 건의 수정신고 우선공제와 사업연도별 이월."""
    if not 2021 <= correction_year <= 2026:
        raise ValueError("경정 사업연도는 2021~2026년 지원")
    if not available_tax:
        raise ValueError("경정 사업연도부터 연속된 공제 전 법인세액을 입력")
    if any(type(amount) is not int or amount < 0
           for amount in (overpaid_tax, prior_amended_tax, *available_tax)):
        raise ValueError("세액은 0 이상의 정수(원)로 입력")
    limit = overpaid_tax // 5
    initial_credit = min(limit, prior_amended_tax)
    balance = overpaid_tax - initial_credit
    rows = []
    for year, tax in enumerate(available_tax, correction_year):
        credit = min(tax, limit, balance)
        rows.append({"사업연도": year, "기초잔액": balance, "공제전_법인세액": tax,
                     "공제액": credit, "공제후_법인세액": tax - credit,
                     "이월잔액": balance - credit})
        balance -= credit
    return {"사업연도별_한도": limit, "수정신고_우선공제": initial_credit,
            "수정신고_공제후세액": prior_amended_tax - initial_credit,
            "사업연도별": rows, "이월잔액": balance}


def foreign_tax_credit(year, base, base_includes_grossup, method, countries, months=12):
    """법인세 외국납부세액공제(직접·간주·간접, 국가별 한도, 한도초과 이월).

    입력:
      year — 사업연도(2016~2026)
      base — 과세표준(원). base_includes_grossup — base에 Gross-up 포함 여부.
      method — '세액공제'|'손금산입'(2020년까지).
      countries — 국가별 [{country, foreign_income, direct_tax, deemed_tax?, related_costs?, reduction_excluded?,
                             subsidiaries?}]
      months — 사업연도 월수.

    반환: 결과 dict (국가별, 산출세액, 공제액, 이월액 등).
    """
    from .. import vocab

    # ── 입력 검증 ───────────────────────────────────────────────────
    if not countries or len(countries) == 0:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "필요 입력": {"countries": ["국가별 foreign_income, direct_tax 등"]},
                "안내": "최소 1개 이상 국가 정보가 필요합니다"}

    # ── 연도별 규칙·근거 ──────────────────────────────────────────
    fta_rule = vocab.rule("외국납부세액공제", year)       # 방법, 이월공제기간 등
    indirect_rule = vocab.rule("간접외국납부세액", year)  # 지분율, 보유기간, 익금불산입 배당 제외 여부
    fta_basis = vocab.basis("외국납부세액공제", year)
    indirect_basis = vocab.basis("간접외국납부세액", year)

    # ── method 검증 ────────────────────────────────────────────────
    허용방법 = fta_rule.get("방법", ["세액공제"])
    if method not in 허용방법:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "필요 입력": {"method": 허용방법},
                "안내": f"{year} 사업연도부터 손금산입방법은 삭제됨 — method='세액공제' 사용"}

    # 이월공제기간: 발생 사업연도 다음 사업연도부터 10년
    # 2021.1.1. 이후 개시 사업연도 발생분 → 10년 (법 제57조②, 법률 17652)
    # 2020년 이전 개시 사업연도 발생분 중 2021년 이후까지 남은 금액 → 부칙으로 10년
    start_year = year + 1
    end_year = year + 10
    이월공제기간_str = f"{start_year}~{end_year}"

    # ── 1차 패스: 국가별 중간 정보 수집 (Gross-up·간접세액·원천징수세 합산 등) ──
    country_intermediate = []
    총간접외국납부세액 = 0
    총Grossup익금산입액 = 0
    총손금산입대상직접 = 0
    산식목록 = []
    세무조정목록 = []
    오류 = None

    for ci, c in enumerate(countries):
        country = c.get("country", f"국가{ci+1}")
        foreign_income = c.get("foreign_income", 0) or 0
        direct_tax = c.get("direct_tax", 0) or 0
        deemed_tax = c.get("deemed_tax", 0) or 0
        related_costs = c.get("related_costs", 0) or 0
        reduction_excluded = c.get("reduction_excluded", 0) or 0
        subsidiaries = c.get("subsidiaries", []) or []

        # ── 국외원천소득 < 자회사 배당금 합계 검사 (익금불산입 배당 제외) ──
        과세대상배당금합계 = 0
        for si, s in enumerate(subsidiaries):
            dividend = s.get("dividend", 0) or 0
            if dividend <= 0:
                continue
            received_on = s.get("received_on", "")
            pe = s.get("participation_exempt", None)
            if received_on >= "2023-01-01":
                if pe is None:
                    누락키 = f"countries[{ci}].subsidiaries[{si}].participation_exempt"
                    오류 = {
                        "error": "입력 확인 필요 — 계산하지 않음",
                        "필요 입력": {누락키: [
                            "제18조의4 익금불산입 적용 여부 (2023.1.1. 이후 받은 배당 필수)"
                        ]},
                        "안내": "2023년 이후 받은 배당은 participation_exempt(적용 여부) 입력이 필요함"
                    }
                    break
                if not pe:
                    과세대상배당금합계 += dividend
            else:
                과세대상배당금합계 += dividend
        if 오류:
            break
        if subsidiaries and foreign_income < 과세대상배당금합계:
            오류 = {
                "error": "입력 확인 필요 — 계산하지 않음",
                "필요 입력": {f"countries[{ci}].foreign_income": [
                    f"국외원천소득({foreign_income:,}원)이 과세 대상 수입배당금 합({과세대상배당금합계:,}원)보다 작음 (익금불산입 배당 제외)"
                ]},
                "안내": "국외원천소득에 수입배당금이 포함되어야 함 (영 §94②). 익금불산입(participation_exempt) 배당은 제외됨"
            }
            break

        간접외국납부세액_국가 = 0
        Grossup익금산입액_국가 = 0
        국가원천징수세합계 = 0
        자회사결과목록 = []

        for si, sub in enumerate(subsidiaries):
            # ── 자회사 필수 사실 검사 ─────────────────────────────
            name = sub.get("name", f"자회사{si+1}")
            missing = []
            dividend = sub.get("dividend", None)
            if dividend is None or dividend == 0:
                missing.append("dividend — 수입배당금(원천징수 전)")
            dividend = dividend or 0

            received_on = sub.get("received_on", None)
            if not received_on:
                missing.append("received_on — 배당 받은 날")
            received_on = received_on or ""

            ownership = sub.get("ownership", None)
            if ownership is None:
                missing.append("ownership — 직접 보유비율(소수)")
            ownership = ownership or 0

            holding_months = sub.get("holding_months", None)
            if holding_months is None:
                missing.append("holding_months — 배당기준일 현재 보유 개월수")
            holding_months = holding_months or 0

            resource_dev = sub.get("resource_dev", None)
            if resource_dev is None:
                missing.append("resource_dev — 해외자원개발사업 법인 여부")
            resource_dev = bool(resource_dev)

            sub_income = sub.get("sub_income", None)
            if sub_income is None:
                missing.append("sub_income — 자회사 소득금액")
            sub_income = sub_income or 0

            sub_tax = sub.get("sub_tax", None)
            if sub_tax is None:
                missing.append("sub_tax — 자회사 법인세액")
            sub_tax = sub_tax or 0

            withholding_tax = sub.get("withholding_tax", 0) or 0

            participation_exempt = sub.get("participation_exempt", None)
            if received_on >= "2023-01-01":
                participation_exempt = bool(participation_exempt) if participation_exempt is not None else False
            else:
                participation_exempt = bool(participation_exempt) if participation_exempt is not None else False

            if missing:
                오류 = {
                    "error": "입력 확인 필요 — 계산하지 않음",
                    "필요 입력": {f"countries[{ci}].subsidiaries[{si}]": missing},
                    "안내": "자회사 필수 사실이 누락됨 — 계산하지 않음"
                }
                break

            if 오류:
                break

            # ── 요건 판정 ──────────────────────────────────────────
            # 지분율 요건은 배당 받은 날(received_on) 기준(2022.12.31.까지 25%, 2023.1.1.~ 10%)
            if received_on:
                ymd = int(received_on.replace("-", ""))
                date_rule = vocab.rule_on("간접외국납부세액", ymd)
            else:
                date_rule = indirect_rule
            기준지분율 = date_rule.get("지분율", 0.1)
            해외자원지분율 = date_rule.get("해외자원개발_지분율", 0.05)
            보유기간_개월 = date_rule.get("보유기간_개월", 6)
            익금불산입배당공제제외 = date_rule.get("익금불산입배당_공제제외", False)

            요구지분율 = 해외자원지분율 if resource_dev else 기준지분율
            요건충족 = (ownership >= 요구지분율 and holding_months >= 보유기간_개월)

            # participation_exempt 처리
            익금불산입 = False
            if participation_exempt and 익금불산입배당공제제외:
                요건충족 = False
                익금불산입 = True

            간접세액 = 0
            공제대상원천징수세 = 0
            처리 = ""
            산식 = ""

            if sub_income > 0 and sub_tax > 0 and dividend > 0 and (sub_income - sub_tax) > 0:
                if method == "손금산입":
                    # 손금산입 method: 간접세액 0, Gross-up 0
                    처리 = "손금산입 방법 — 간접외국납부세액 공제 대상 아님"
                    산식 = "손금산입 방법 선택 → 간접외국납부세액·Gross-up 없음"
                elif 요건충족:
                    분자 = sub_tax * dividend
                    분모2 = sub_income - sub_tax
                    간접세액 = int(분자 / 분모2)
                    Grossup익금산입액_국가 += 간접세액
                    간접외국납부세액_국가 += 간접세액
                    공제대상원천징수세 = withholding_tax
                    처리 = "간접외국납부세액 공제대상·익금산입(Gross-up)"
                    산식 = f"{sub_tax:,} × {dividend:,} ÷ ({sub_income:,} − {sub_tax:,}) = {간접세액:,}"
                else:
                    처리 = "요건 미충족 — 간접외국납부세액 공제 제외"
                    산식 = f"지분율 {ownership:.0%} < {요구지분율:.0%} 또는 보유 {holding_months}개월 < {보유기간_개월}개월"
                    if participation_exempt and 익금불산입배당공제제외:
                        처리 = "제18조의4 익금불산입 대상 — 간접외국납부세액 공제 제외"
                        산식 = f"수입배당금 익금불산입(법 §18조의4) 적용 → 간접외국납부세액 제외"
                        익금불산입 = True
                    익금불산입 = True
            elif dividend > 0 and sub_income <= 0:
                처리 = "자회사 소득금액 없음 — 간접외국납부세액 계산 불가"
                산식 = "자회사 소득금액 ≤ 0 → 계산 불가"
                익금불산입 = True
            elif sub_tax <= 0:
                처리 = "자회사 법인세액 없음 — 간접외국납부세액 없음"
                산식 = "자회사 법인세액 ≤ 0 → 간접외국납부세액 0"
                익금불산입 = True
            else:
                처리 = "입력 확인 — 간접외국납부세액 계산 불가"
                산식 = "배당금·자회사소득·법인세액 확인 필요"

            # withholding_tax: 간접요건 무관, participation_exempt 여부에 따라 공제 대상 포함
            if participation_exempt and 익금불산입배당공제제외:
                공제대상원천징수세 = 0  # 익금불산입 배당의 원천징수세는 공제 대상 아님
            else:
                공제대상원천징수세 = withholding_tax

            국가원천징수세합계 += 공제대상원천징수세

            자회사결과목록.append({
                "외국자회사": name,
                "수입배당금": dividend,
                "받은날": received_on,
                "요건": f"지분율 {ownership:.0%} (≥{요구지분율:.0%}), 보유 {holding_months}개월 (≥{보유기간_개월}개월)" + (", 해외자원개발" if resource_dev else ""),
                "요건충족": 요건충족,
                "간접외국납부세액": 간접세액,
                "공제대상_원천징수세": 공제대상원천징수세,
                "산식": 산식,
                "처리": 처리,
                "익금불산입": 익금불산입,
            })

        if 오류:
            break

        # ── 국가별 외국납부세액 계 ────────────────────────────────────
        직접세액_합산 = direct_tax + 국가원천징수세합계
        외국납부세액_계 = 직접세액_합산 + deemed_tax + (간접외국납부세액_국가 if method == "세액공제" else 0)

        중간 = {
            "country": country,
            "foreign_income": foreign_income,
            "direct_tax": direct_tax,
            "deemed_tax": deemed_tax,
            "related_costs": related_costs,
            "reduction_excluded": reduction_excluded,
            "간접외국납부세액_국가": 간접외국납부세액_국가,
            "Grossup익금산입액_국가": Grossup익금산입액_국가,
            "국가원천징수세합계": 국가원천징수세합계,
            "직접세액_합산": 직접세액_합산,
            "외국납부세액_계": 외국납부세액_계,
            "자회사결과목록": 자회사결과목록,
        }
        country_intermediate.append(중간)

        총간접외국납부세액 += 간접외국납부세액_국가
        총Grossup익금산입액 += Grossup익금산입액_국가
        총손금산입대상직접 += 직접세액_합산 + deemed_tax if method == "손금산입" else 0

    if 오류:
        return 오류

    # ── 과세표준·산출세액 결정 (방법별) ─────────────────────────────
    # 2027 사업연도: 제55조가 2027.1.1. 시행본에서 그대로라 2026 세율표로 계산(법인세 연도표는 늘리지 않음 — engine/verified2027.py)
    rate_year = min(year, 2026)
    if method == "손금산입":
        과세표준 = base
        산출세액 = corp_tax(base, rate_year, months) if base > 0 else 0
        분모 = 과세표준 if 과세표준 > 0 else 1
    else:
        # 세액공제 method: base_includes_grossup=false면 Gross-up합산액을 더함
        과세표준 = base + (총Grossup익금산입액 if not base_includes_grossup else 0)
        산출세액 = corp_tax(과세표준, rate_year, months) if 과세표준 > 0 else 0
        분모 = 과세표준 if 과세표준 > 0 else 1

    # ── 2차 패스: 한도·공제액·이월액 계산 (세액공제 method만) ──────
    국가별결과 = []
    총공제한도 = 0
    총공제액 = 0
    총한도초과이월액 = 0
    총이월배제액 = 0

    for 중간 in country_intermediate:
        country = 중간["country"]
        foreign_income = 중간["foreign_income"]
        related_costs = 중간["related_costs"]
        reduction_excluded = 중간["reduction_excluded"]
        Grossup익금산입액_국가 = 중간["Grossup익금산입액_국가"]
        외국납부세액_계 = 중간["외국납부세액_계"]
        직접세액_합산 = 중간["직접세액_합산"]
        deemed_tax = 중간["deemed_tax"]
        간접외국납부세액_국가 = 중간["간접외국납부세액_국가"]
        국가원천징수세합계 = 중간["국가원천징수세합계"]
        자회사결과목록 = 중간["자회사결과목록"]

        if method == "손금산입":
            # 손금산입: 공제액 0, 한도 0, 모든 이월액 0
            국가별결과.append({
                "국가": country,
                "직접외국납부세액": 직접세액_합산,
                "간주외국납부세액": deemed_tax,
                "간접외국납부세액": 0,
                "Gross-up_익금산입액": 0,
                "외국납부세액_계": 외국납부세액_계,
                "외국자회사": 자회사결과목록,
                "국외원천소득": foreign_income + Grossup익금산입액_국가,
                "공제한도": 0,
                "공제액": 0,
                "한도초과액": 0,
                "이월배제액(대응비용 관련)": 0,
                "한도초과_이월액": 0,
                "손금산입_대상(직접)": 직접세액_합산 + deemed_tax,
            })
            continue

        # ── 한도 계산 ──────────────────────────────────────────────────
        분자 = foreign_income - related_costs - reduction_excluded + Grossup익금산입액_국가
        if 산출세액 > 0 and 분모 > 0:
            공제한도 = (산출세액 * 분자) // 분모
            공제한도 = min(공제한도, 산출세액)  # 비율 1.0 상한 (과세표준 한도)
        else:
            공제한도 = 0

        분자_전 = foreign_income
        if 산출세액 > 0 and 분모 > 0:
            한도_대응비용차감전 = (산출세액 * 분자_전) // 분모
            한도_대응비용차감전 = min(한도_대응비용차감전, 산출세액)
        else:
            한도_대응비용차감전 = 0

        공제액 = min(외국납부세액_계, 공제한도)
        한도초과액 = 외국납부세액_계 - 공제액
        이월배제액_국가 = max(0, min(외국납부세액_계, 한도_대응비용차감전) - 공제액)
        한도초과_이월액 = 한도초과액 - 이월배제액_국가  # 이월배제액을 뺀 나머지만 이월

        국가별결과.append({
            "국가": country,
            "직접외국납부세액": 직접세액_합산,
            "간주외국납부세액": deemed_tax,
            "간접외국납부세액": 간접외국납부세액_국가,
            "Gross-up_익금산입액": Grossup익금산입액_국가,
            "외국납부세액_계": 외국납부세액_계,
            "외국자회사": 자회사결과목록,
            "국외원천소득": foreign_income + Grossup익금산입액_국가,
            "공제한도": 공제한도,
            "공제액": 공제액,
            "한도초과액": 한도초과액,
            "이월배제액(대응비용 관련)": 이월배제액_국가,
            "한도초과_이월액": 한도초과_이월액,
            "손금산입_대상(직접)": 0,
        })

        총공제한도 += 공제한도
        총공제액 += 공제액
        총한도초과이월액 += 한도초과_이월액
        총이월배제액 += 이월배제액_국가

        산식목록.append(
            f"{country}: 한도 = {산출세액:,} × ({foreign_income:,} − {related_costs:,} − {reduction_excluded:,} + {Grossup익금산입액_국가:,}) ÷ {과세표준:,} = {공제한도:,}원, "
            f"공제액 = min({외국납부세액_계:,}, {공제한도:,}) = {공제액:,}원"
        )
        if 한도_대응비용차감전 > 공제한도:
            산식목록.append(
                f"{country}: 대응비용 차감 전 한도 = {산출세액:,} × {foreign_income:,} ÷ {과세표준:,} = {한도_대응비용차감전:,}원, "
                f"이월배제액 = min({외국납부세액_계:,}, {한도_대응비용차감전:,}) − {공제액:,} = {이월배제액_국가:,}원 (영 §94⑮)"
            )

    # ── Gross-up 익금산입 세무조정 ───────────────────────────────────
    if method == "세액공제" and 총Grossup익금산입액 > 0 and not base_includes_grossup:
        세무조정목록.append({
            "구분": "간접외국납부세액 익금산입(Gross-up)",
            "조정": "익금산입",
            "금액": 총Grossup익금산입액,
            "소득처분": "기타사외유출",
        })
        산식목록.insert(0, f"Gross-up 익금산입액 = {총Grossup익금산입액:,}원 (간접외국납부세액, 법 §15②2호·§57④)")

    # ── 결과 조립 ─────────────────────────────────────────────────────
    if method == "손금산입":
        확인필요문장 = "손금산입액은 과세표준 계산 전에 각 사업연도 소득에서 빼야 함 (법 §57②)"
        결과 = {
            "외국납부세액공제액": 0,
            "산출세액": 산출세액,
            "과세표준": base,
            "간접외국납부세액": 0,
            "Gross-up_익금산입액": 0,
            "공제한도_합계": 0,
            "한도초과_이월액": 0,
            "이월배제액": 0,
            "이월공제기간": 이월공제기간_str,
            "국가별": 국가별결과,
            "이월기간경과분": "",
            "산식": 산식목록,
            "세무조정": [],
            "이월공제기간_참고": "발생 당시 5년 — 법률 제17652호 부칙으로 10년",
            "손금산입_대상(직접)": 총손금산입대상직접,
            "확인 필요": 확인필요문장,
        }
    else:
        결과 = {
            "외국납부세액공제액": 총공제액,
            "산출세액": 산출세액,
            "과세표준": 과세표준,
            "간접외국납부세액": 총간접외국납부세액,
            "Gross-up_익금산입액": 총Grossup익금산입액,
            "공제한도_합계": 총공제한도,
            "한도초과_이월액": 총한도초과이월액,
            "이월배제액": 총이월배제액,
            "이월공제기간": 이월공제기간_str,
            "국가별": 국가별결과,
            "이월기간경과분": "",
            "산식": 산식목록,
            "세무조정": 세무조정목록,
            "이월공제기간_참고": "발생 당시 5년 — 법률 제17652호 부칙으로 10년" if year <= 2020 else "10년 (법 제57조②, 법률 제17652호)",
            "손금산입_대상(직접)": 0,
            "확인 필요": (f"2023.1.1. 이후 발생한 국외원천소득분이면 이월배제액 {총이월배제액:,}원은 공제받지 못한 사업연도의 다음 사업연도 소득금액 계산 때 손금 산입 가능"
                         "(법인세법 시행령 제94조제15항 후단, 대통령령 제33265호 부칙 제10조). 2023.1.1. 전 발생분은 종전 규정에 따름(같은 부칙 제10조제2항)"
                         if 총이월배제액 > 0 and year >= 2022 else ""),
        }

    if not 결과.get("확인 필요"):     # 해당 사항이 없으면 빈 '확인 필요' 칸을 내지 않음
        결과.pop("확인 필요", None)
    근거목록 = list(fta_basis) + list(indirect_basis)
    _seen = set()
    _uniq = []
    for _x in 근거목록:
        _key = tuple(_x) if isinstance(_x, list) else _x
        if _key not in _seen:
            _seen.add(_key)
            _uniq.append(_x)

    return {
        "결과": 결과,
        "근거": _uniq,
        "연도별_근거": {
            "외국납부세액공제": fta_basis,
        },
    }


# ── 수입배당금 익금불산입 ──────────────────────────────────────────


def _date_key(s):
    """YYYY-MM-DD 문자열 → YYYYMMDD 정수."""
    return int(s.replace("-", ""))


def _within_3m_cutoff(record_date):
    """배당기준일(record_date)의 3개월 이전 기준일(YYYYMMDD). 민법 초일 불산입 기준."""
    y, m, d = map(int, record_date.split("-"))
    # 3개월 전: 같은 날짜 - 3개월 (월만 이동)
    nm = m - 3
    ny = y
    if nm <= 0:
        nm += 12
        ny -= 1
    # 경계: record_date가 12-31이면 09-30, 10-01이면 07-01
    # 민법 초일 불산입: record_date 전 3개월 "이내" = record_date부터 역산 3개월
    # 예: record_date 12-31 → 09-30 취득분은 3개월 이상(09-30은 경계, 10-01부터 이내)
    return f"{ny:04d}-{nm:02d}-{d:02d}"


def _calc_ownership_ratio(inv):
    """피출자법인의 출자비율과 3개월 이내 취득분 배당금을 계산.

    inv: Investee dict
    returns: (출자비율 float, 제외배당 int)
    """
    # ratio 방식
    if "ratio" in inv:
        ratio = inv["ratio"]
        within_3m_div = inv.get("within_3m_dividend", 0)
        return ratio, within_3m_div

    # shares 방식
    if "shares" in inv:
        s = inv["shares"]
        issued = s["issued"]
        held = s["held"]
        within_3m = s.get("within_3m", 0)
        ratio = (held - within_3m) / issued if issued > 0 else 0
        # 제외 배당 = floor(dividend × within_3m / held)
        dividend = inv["dividend"]
        if held > 0:
            within_3m_div = int(dividend * within_3m / held)
        else:
            within_3m_div = 0
        return ratio, within_3m_div

    # lots 방식 (선입선출 양도)
    if "lots" in inv:
        lots = sorted(inv["lots"], key=lambda x: x["date"])
        record_date = inv["record_date"]
        shares_issued = inv["shares_issued"]
        record_key = _date_key(record_date)
        cutoff_date = _within_3m_cutoff(record_date)
        cutoff_key = _date_key(cutoff_date)

        # record_date 이하만 반영, 양수(+)는 취득, 음수(-)는 양도
        balance = 0
        lot_balances = []  # [(date, shares)] 남은 취득 묶음
        for lot in lots:
            dk = _date_key(lot["date"])
            if dk > record_key:
                continue  # record_date 이후는 반영 안 함
            shares = lot["shares"]
            if shares > 0:
                lot_balances.append([lot["date"], shares])
                balance += shares
            else:  # 양도 (선입선출: 가장 먼저 취득한 묶음부터 차감)
                to_remove = -shares
                remaining = to_remove
                new_lot_balances = []
                for lb_date, lb_shares in lot_balances:
                    if remaining <= 0:
                        new_lot_balances.append((lb_date, lb_shares))
                        continue
                    if lb_shares <= remaining:
                        remaining -= lb_shares
                        # 해당 묶음 전체 차감
                    else:
                        lb_shares -= remaining
                        new_lot_balances.append((lb_date, lb_shares))
                        remaining = 0
                lot_balances = new_lot_balances
                balance -= to_remove

        # 이제 lot_balances에 남은 묶음으로 3개월 이상/이내 판정
        held_total = balance
        within_3m_shares = 0
        for lb_date, lb_shares in lot_balances:
            if _date_key(lb_date) > cutoff_key:  # 취득일 > cutoff → 3개월 이내
                within_3m_shares += lb_shares

        held_over_3m = held_total - within_3m_shares
        ratio = held_over_3m / shares_issued if shares_issued > 0 else 0

        # 제외 배당 = floor(dividend × within_3m_shares / held)
        dividend = inv["dividend"]
        if held_total > 0:
            within_3m_div = int(dividend * within_3m_shares / held_total)
        else:
            within_3m_div = 0
        return ratio, within_3m_div

    return 0, 0


# 법인세법 제18조의2② 제외 종류 → 그 날 이후 받는 배당부터(investees[].exclusion 허용값)
_EXCLUSION_FROM = {
    "소득공제법인": 19000101,   # 2019.1.1~ (법률 제16833호 부칙 제3조로 2020.12.22 추가)
    "감면법인": 19000101,       # 2019.1.1~ (구 조문 포함 전 기간)
    "신탁재산": 20210101,       # 2021.1.1~ (법률 제17652호 부칙 제3조①)
    "재평가적립금감액": 20240101,  # 2024.1.1~ (법률 제19930호 부칙 제3조)
    "자본준비금감액": 20240101,    # 2024.1.1~ (법률 제19930호 부칙 제3조)
    "감자등의제배당": 20240101,    # 2024.1.1~ (법률 제19930호 부칙 제3조)
}


def _is_exclusion_applicable(exclusion_kind, received_on_key):
    """특정 exclusion kind가 받은 날(received_on_key)에 제외 대상인지 판정.

    returns: (적용됨 bool, 사유 str|None)
    """
    if exclusion_kind is None:
        return False, None

    exclusion_map = _EXCLUSION_FROM

    threshold = exclusion_map.get(exclusion_kind)
    if threshold is None:
        return False, f"알 수 없는 제외 종류: {exclusion_kind} — 다음 중 하나: {', '.join(_EXCLUSION_FROM)}"

    if received_on_key >= threshold:
        return True, None
    else:
        return False, f"해당 연도에는 제18조의2② 제외 대상 아님(2024.1.1 이후 받는 분부터)"


def _get_integrated_exclusion_rate(ratio):
    """2023.1.1 이후 통합 표: 50%↑ 100%, 20~50% 80%, 20%↓ 30%."""
    if ratio >= 0.5:
        return 1.0
    elif ratio >= 0.2:
        return 0.8
    else:
        return 0.3


def _get_general_rate_2019_2022(received_on_key):
    """2019~2022 일반 익금불산입률 (받은 날 기준)."""
    if received_on_key >= 20200101:
        # 2020~2022: 30% 이상~100% 미만 50%, 30% 미만 30% / 상장 구분 없음
        # 상장·비상장 구분: 100% 100%, 50% 이상~100% 미만 50%, 50% 미만 30%
        return None  # 호출측에서 비율 기준으로 판정
    else:
        # 2019: 30% 초과~100% 미만 50%, 30% 이하 30% / 상장·비상장 구분
        return None


def _get_general_exclusion_rate_2019_2022(ratio, listed, received_on_key):
    """2019~2022 일반 익금불산입률."""
    if received_on_key >= 20200101:
        # 2020~2022: 상장 100% 100, 30% 이상~100% 미만 50, 30% 미만 30
        #            비상장 100% 100, 50% 이상~100% 미만 50, 50% 미만 30
        if ratio >= 1.0:
            return 1.0
        elif listed:
            if ratio >= 0.3:  # 30% 이상
                return 0.5
            else:
                return 0.3
        else:
            if ratio >= 0.5:  # 50% 이상
                return 0.5
            else:
                return 0.3
    else:
        # 2019: 100% 100%, 30% 초과~100% 미만 50%, 30% 이하 30%
        # 비상장법인 50% 초과~100% 미만 50%, 50% 이하 30%
        if ratio >= 1.0:
            return 1.0
        elif listed:
            if ratio > 0.3:  # 30% 초과
                return 0.5
            else:
                return 0.3
        else:
            if ratio > 0.5:  # 50% 초과
                return 0.5
            else:
                return 0.3


def _get_general_rate_2016_2018(received_on_key):
    """2016~2018 일반(구 제18조의3) 익금불산입률."""
    return None  # 호출측에서 비율 기준으로 판정


def _get_general_exclusion_rate_2016_2018(ratio, listed):
    """2016~2018 일반(구 제18조의3) 익금불산입률."""
    # 상장: 100% 100%, 30% 초과 50%, 30% 이하 30%
    # 비상장: 100% 100%, 50% 초과 50%, 50% 이하 30%
    if ratio >= 1.0:
        return 1.0
    elif listed:
        if ratio > 0.3:
            return 0.5
        else:
            return 0.3
    else:
        if ratio > 0.5:
            return 0.5
        else:
            return 0.3


def _get_holding_exclusion_rate_2019_2022(ratio, listed, received_on_key, is_subsidiary):
    """2019~2022 지주회사 익금불산입률."""
    if not is_subsidiary:
        # 자회사 아니면 일반 규정 적용 (법 제18조의2)
        if received_on_key >= 20200101:
            if ratio >= 1.0:
                return 1.0
            elif ratio >= 0.5:
                return 0.5
            else:
                return 0.3
        else:
            if ratio >= 1.0:
                return 1.0
            elif ratio > 0.5:
                return 0.5
            else:
                return 0.3

    # 자회사: 법 제18조의3 표
    if received_on_key >= 20200101:
        # 2020~2022: 40% 이상 100%, 30% 이상~40% 미만 90%, 30% 미만 80%
        # 비상장: 80% 이상 100%, 50% 이상~80% 미만 90%, 50% 미만 80%
        if listed:
            if ratio >= 0.4:
                return 1.0
            elif ratio >= 0.3:
                return 0.9
            else:
                return 0.8
        else:
            if ratio >= 0.8:
                return 1.0
            elif ratio >= 0.5:
                return 0.9
            else:
                return 0.8
    else:
        # 2019: 40% 초과 100%, 30% 초과~40% 이하 90%, 30% 이하 80%
        # 비상장: 80% 초과 100%, 50% 초과~80% 이하 90%, 50% 이하 80%
        if listed:
            if ratio > 0.4:
                return 1.0
            elif ratio > 0.3:
                return 0.9
            else:
                return 0.8
        else:
            if ratio > 0.8:
                return 1.0
            elif ratio > 0.5:
                return 0.9
            else:
                return 0.8


def _get_holding_rate_2016_2018(received_on_key):
    """2016~2018 지주회사(구 제18조의2) 익금불산입률."""
    return None


def _get_holding_exclusion_rate_2016_2018(ratio, listed, is_subsidiary):
    """2016~2018 지주회사(구 제18조의2) 익금불산입률."""
    if not is_subsidiary:
        # 자회사 아니면 구 제18조의3(일반) 적용
        return _get_general_exclusion_rate_2016_2018(ratio, listed)

    # 자회사: 구 법 제18조의2①1·2호
    # 상장 자회사: 40% 초과 100%, 이하 80%
    # 비상장 자회사: 80% 초과 100%, 이하 80%
    if listed:
        if ratio > 0.4:
            return 1.0
        else:
            return 0.8
    else:
        if ratio > 0.8:
            return 1.0
        else:
            return 0.8


def _check_subsidiary(ratio, listed, venture, subsidiary_flag):
    """지주회사 자회사 요건 판정.

    구 영 제17조의2②·영 제17조의3②: 직접 발행주식총수의 40%(상장·벤처 20%) 이상 보유
    subsidiary_flag가 있으면 그 값 사용, 없으면 출자비율로 판정
    """
    if subsidiary_flag is not None:
        return subsidiary_flag

    if listed or venture:
        return ratio >= 0.2
    else:
        return ratio >= 0.4


def _build_rule_text(received_on_key, company_type):
    """적용 규정 텍스트 생성."""
    if received_on_key >= 20230101:
        return "법인세법 제18조의2(2023.1.1 이후)"
    elif received_on_key >= 20190101:
        if company_type == "지주회사":
            return "법인세법 제18조의3(지주회사, 2019.1.1~2022.12.31)"
        return "법인세법 제18조의2(2019.1.1~2022.12.31)"
    else:
        if company_type == "지주회사":
            return "구 법인세법 제18조의2(지주회사, 2016.1.1~2018.12.31)"
        return "구 법인세법 제18조의3(일반, 2016.1.1~2018.12.31)"


def dividend_received_deduction(
    year: int,
    investees: list,
    interest_paid: int = 0,
    interest_excluded: int = 0,
    total_assets_jeoksu: int = 0,
    fy_start: str = None,
    fy_end: str = None,
    company_type: str = "일반",
    holding_legacy_election: bool = False,
) -> dict:
    """내국법인 수입배당금액 익금불산입(피출자법인별 익금불산입률·지급이자 차감·세무조정)."""

    # ── 1. 입력 검사 ──
    problems = []
    needed = []

    if year < 2016 or year > 2027:   # 2027: 제18조의2·영 제17조의2가 2027.1.1. 시행본에서 그대로
        problems.append(f"year({year})가 2016~2027 범위 밖")

    if not investees:
        problems.append("investees 목록이 비어 있음")

    # 사업연도 설정
    if fy_start is None:
        fy_start = f"{year}-01-01"
    if fy_end is None:
        fy_end = f"{year}-12-31"

    fy_start_key = _date_key(fy_start)
    fy_end_key = _date_key(fy_end)
    is_calendar_year = (fy_start == f"{year}-01-01" and fy_end == f"{year}-12-31")

    # 차감 이자 계산
    A = max(0, interest_paid - interest_excluded)
    if interest_excluded > interest_paid:
        problems.append(f"interest_excluded({interest_excluded}) > interest_paid({interest_paid})")

    # 사채권자의 이자 등(idx) 계산 필요 여부

    per_investee_results = []
    대상액_합계 = 0
    차감액_합계 = 0
    산식_목록 = []
    판단_목록 = []

    for i, inv in enumerate(investees):
        name = inv.get("name", f"피출자법인{i+1}")

        # 출자비율 정보 확인
        has_ratio = "ratio" in inv
        has_shares = "shares" in inv
        has_lots = "lots" in inv

        if has_ratio + has_shares + has_lots != 1:
            problems.append(f"{name}: ratio·shares·lots 중 정확히 하나만 필요")
            continue

        dv = inv.get("dividend")
        if dv is not None and (isinstance(dv, bool) or not isinstance(dv, int)):
            problems.append(f"{name}: dividend={dv!r} — 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")

        # 배당 받은 날
        received_on = inv.get("received_on")
        if received_on is None:
            if is_calendar_year:
                received_on = f"{year}-06-30"
            else:
                problems.append(f"{name}: received_on 필요 (사업연도가 역년 아님)")
                continue
        received_on_key = _date_key(received_on)

        # 사업연도 밖 배당인지 확인
        if received_on_key < fy_start_key or received_on_key > fy_end_key:
            problems.append(f"{name}: received_on({received_on})이 사업연도 밖")
            continue

        # 출자비율·제외 배당 계산
        ratio, within_3m_dividend = _calc_ownership_ratio(inv)

        if ratio < 0 or ratio > 1:
            problems.append(f"{name}: ratio({ratio})가 0~1 범위 밖")
            continue

        dividend = inv["dividend"]
        if within_3m_dividend > dividend:
            problems.append(f"{name}: within_3m_dividend > dividend")
            continue

        # shares 검증
        if has_shares:
            s = inv["shares"]
            if s["held"] > s["issued"]:
                problems.append(f"{name}: shares.held > issued")
                continue
            if s.get("within_3m", 0) > s["held"]:
                problems.append(f"{name}: within_3m > held")
                continue
            if s["held"] == 0 and dividend > 0:
                problems.append(f"{name}: held=0인데 dividend>0")
                continue

        # lots 검증
        if has_lots:
            if "record_date" not in inv:
                problems.append(f"{name}: lots 입력 시 record_date 필요")
                continue
            if "shares_issued" not in inv:
                problems.append(f"{name}: lots 입력 시 shares_issued 필요")
                continue

        # 차감 이자 관련 검증
        if A > 0 and total_assets_jeoksu <= 0:
            problems.append(f"차감 이자(A={A}) > 0인데 total_assets_jeoksu 없음")
            continue

        exclusion_kind = inv.get("exclusion")
        if not exclusion_kind:          # 없음·""·false·0은 제외 대상 아님(전과 같음)
            exclusion_kind = None
        elif exclusion_kind not in _EXCLUSION_FROM:
            problems.append(f"{name}: exclusion={exclusion_kind!r} — 다음 중 하나(제외 대상이 아니면 넣지 않음): {', '.join(_EXCLUSION_FROM)}")
            continue
        is_excluded, exclude_reason = _is_exclusion_applicable(exclusion_kind, received_on_key)

        if not is_excluded and A > 0:
            if "book_value_jeoksu" not in inv:
                problems.append(f"{name}: 차감 이자 > 0이고 익금불산입률 적용 대상인데 book_value_jeoksu 없음")
                continue

        # 제외 대상 처리
        if is_excluded:
            대상_배당금 = 0
            제외_배당금 = dividend
            제외_사유 = exclusion_kind
            if exclude_reason:
                판단_목록.append({"항목": f"{name} 제외 대상", "결론": exclude_reason, "근거": "법인세법 제18조의2②"})
        else:
            제외_배당금 = within_3m_dividend
            제외_사유 = "3개월 이내 취득 주식분 배당금" if within_3m_dividend > 0 else None
            대상_배당금 = dividend - 제외_배당금

        # 지주회사 자회사 요건 판정 (2016~2022)
        is_subsidiary = None
        if company_type == "지주회사" and received_on_key < 20230101:
            is_subsidiary = _check_subsidiary(
                ratio,
                inv.get("listed", False),
                inv.get("venture", False),
                inv.get("subsidiary"),
            )

        # 지주회사 종전 선택(holding_legacy_election)이면 subsidiary 여부도 판정
        if company_type == "지주회사" and holding_legacy_election and received_on_key >= 20230101 and received_on_key <= 20261231:
            if is_subsidiary is None:
                is_subsidiary = _check_subsidiary(
                    ratio,
                    inv.get("listed", False),
                    inv.get("venture", False),
                    inv.get("subsidiary"),
                )

        # 적용 규정 텍스트
        rule_text = _build_rule_text(received_on_key, company_type)

        # 익금불산입률 계산
        if is_excluded:
            exclusion_rate = 0
        elif received_on_key >= 20230101:
            if company_type == "지주회사" and holding_legacy_election and received_on_key <= 20261231 and is_subsidiary:
                exclusion_rate = _get_holding_exclusion_rate_2019_2022(ratio, inv.get("listed", False), received_on_key, True)
            else:
                exclusion_rate = _get_integrated_exclusion_rate(ratio)
        elif received_on_key >= 20190101:
            if company_type == "지주회사":
                if is_subsidiary:
                    exclusion_rate = _get_holding_exclusion_rate_2019_2022(ratio, inv.get("listed", False), received_on_key, True)
                else:
                    exclusion_rate = _get_general_exclusion_rate_2019_2022(ratio, inv.get("listed", False), received_on_key)
            else:
                exclusion_rate = _get_general_exclusion_rate_2019_2022(ratio, inv.get("listed", False), received_on_key)
        else:
            if company_type == "지주회사":
                if is_subsidiary:
                    exclusion_rate = _get_holding_exclusion_rate_2016_2018(ratio, inv.get("listed", False), True)
                else:
                    exclusion_rate = _get_general_exclusion_rate_2016_2018(ratio, inv.get("listed", False))
            else:
                exclusion_rate = _get_general_exclusion_rate_2016_2018(ratio, inv.get("listed", False))

        # 익금불산입 대상액 = floor(대상 배당 × 익금불산입률)
        대상액 = _floor(대상_배당금, exclusion_rate)
        대상액_합계 += 대상액

        # 차감액 = floor(A × B / C × D), where B는 익금불산입 대상 주식의 장부가액 적수
        # 3개월 이내 취득분 배당을 제외했으면 그 몫에 대응하는 주식 적수도 차감에서 뺀다
        #   (법 제18조의2①2호·영 제17조의2③: 익금불산입 대상 주식의 장부가액 적수)
        book_value = inv.get("book_value_jeoksu", 0)
        if A > 0 and not is_excluded:
            # 차감 대상 주식 적수 = book_value_jeoksu × (대상_배당금 ÷ 수입배당금액)
            # 즉, 3개월 이내 취득분이 제외되었으면 그 배당만큼 주식 적수도 차감에서 뺀다
            # (법 제18조의2①2호·영 제17조의2③: 익금불산입 대상 주식의 장부가액 적수)
            if within_3m_dividend > 0 and dividend > 0:
                target_ratio = _x(dividend - within_3m_dividend) / dividend
            elif dividend == 0:
                target_ratio = 0
            else:
                target_ratio = 1
            차감액 = _floor(A, book_value, target_ratio, exclusion_rate, div=total_assets_jeoksu)
        else:
            차감액 = 0
        차감액_합계 += 차감액

        산식_목록.append(f"{name}: 대상액 = {대상_배당금:,} × {exclusion_rate} = {대상액:,}원, 차감액 = {A:,} × {book_value:,} / {total_assets_jeoksu:,} × {exclusion_rate} = {차감액:,}원")

        per_investee_results.append({
            "이름": name,
            "적용규정": rule_text,
            "출자비율": ratio,
            "익금불산입률": exclusion_rate,
            "수입배당금액": dividend,
            "제외_배당금": 제외_배당금,
            "제외_사유": 제외_사유,
            "대상_배당금": 대상_배당금,
            "익금불산입_대상액": 대상액,
            "차감액": 차감액,
            "익금불산입액": max(0, 대상액 - 차감액),
        })

    if problems:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": problems, "필요 입력": needed}

    # ── 8. 합계 익금불산입액 = max(0, Σ대상액 - Σ차감액) ──
    총익금불산입액 = max(0, 대상액_합계 - 차감액_합계)

    # ── 9. 세무조정 ──
    세무조정 = []
    if 총익금불산입액 > 0:
        세무조정.append({
            "구분": "수입배당금 익금불산입",
            "조정": "익금불산입",
            "금액": 총익금불산입액,
            "소득처분": "기타",
            "근거": "법인세법 제18조의2①",
            "이유": f"수입배당금 익금불산입 합계 {총익금불산입액:,}원",
        })

    return {
        "결과": {
            "세무조정": 세무조정,
            "익금불산입액": 총익금불산입액,
            "피출자법인별": per_investee_results,
        },
        "계산": {
            "차입금이자": A,
            "자산총액_적수": total_assets_jeoksu if A > 0 else None,
            "익금불산입_대상액_합계": 대상액_합계,
            "차감액_합계": 차감액_합계,
            "산식": 산식_목록,
        },
        "판단": 판단_목록,
        "근거": "법인세법 제18조의2, 시행령 제17조의2·제17조의3",
    }


# ── 일시상각충당금·압축기장충당금 ──────────────────────────────────

def asset_grant_reserve(
    kind: str,
    received: int,
    assets: list,
    lost_book_value: int = None,
    receipt_year: bool = True,
    planned_use: int = 0,
    expired_unused: int = 0,
    claim_by_return: bool = True,
) -> dict:
    """국고보조금·공사부담금·보험차익 일시상각충당금·압축기장충당금 세무조정."""
    # 입력 검증: 알 수 없는 키는 모델 검증에서 처리됨 (extra='forbid')
    if not assets:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["assets 목록이 비어 있음"]}

    if kind == "보험차익":
        if lost_book_value is None:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["보험차익은 멸실자산 장부가액(lost_book_value) 필요"]}
        if len(assets) > 1:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["보험차익은 자산 1개만"]}
        보험차익 = max(0, received - lost_book_value)
    else:
        보험차익 = None

    # used > received 검사는 국고보조금·공사부담금에만 적용 (보험차익은 used 개념 없음)
    if kind in ("국고보조금", "공사부담금") and received > 0:
        for ai, a in enumerate(assets):
            used_v = a.get("used", a["cost"])
            if isinstance(used_v, bool) or not isinstance(used_v, int):
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"assets[{ai}].used: 금액(원)을 넣으세요 — true/false 아님"]}
            cost_v = a["cost"]
            if isinstance(cost_v, bool) or not isinstance(cost_v, int) or cost_v < 0:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"assets[{ai}].cost: 금액(원)을 넣으세요 — true/false 아님"]}
        if sum(a.get("used", a["cost"]) for a in assets) > received:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["사용액 합계가 수령액을 넘음"]}

    사용기한 = {"국고보조금": 1, "공사부담금": 1, "보험차익": 2}[kind]

    손금산입한도 = 0
    설정액 = 0
    상계액 = 0
    처분익금 = 0
    사용계획손금 = 0
    미사용익금 = 0
    자산별 = []
    세무조정 = []

    for a in assets:
        asset_name = a["asset"]
        cost = a["cost"]
        if isinstance(cost, bool) or not isinstance(cost, int) or cost < 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"assets[{a}].cost: 금액(원)을 넣으세요 — true/false 아님"]}
        used = a.get("used", cost)
        if isinstance(used, bool) or not isinstance(used, int) or used < 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"assets[{a}].used: 금액(원)을 넣으세요 — true/false 아님"]}
        depreciable = a["depreciable"]
        dep_this_year = a.get("depreciation_this_year", 0)
        if isinstance(dep_this_year, bool) or not isinstance(dep_this_year, int) or dep_this_year < 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"assets[{a}].depreciation_this_year: 금액(원)을 넣으세요 — true/false 아님"]}
        disposed = a.get("disposed", False)
        disposed_ratio = a.get("disposed_ratio", 1.0)
        prior_dep = a.get("prior_dep_on_grant", 0)
        book_provision = a.get("book_provision", 0)
        if isinstance(book_provision, bool) or not isinstance(book_provision, int):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"assets[{a}].book_provision: 금액(원)을 넣으세요 — true/false 아님"]}
        book_reversal = a.get("book_reversal", 0)
        if isinstance(book_reversal, bool) or not isinstance(book_reversal, int):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"assets[{a}].book_reversal: 금액(원)을 넣으세요 — true/false 아님"]}

        if receipt_year:
            if kind == "보험차익":
                한도 = min(보험차익, max(0, cost - lost_book_value))
                if not depreciable:
                    한도 = 0
            else:
                한도 = max(0, used - prior_dep)

            구분 = "일시상각충당금" if depreciable else "압축기장충당금"

            if book_provision > 한도:
                손금불산입 = book_provision - 한도
                adj = {"과목": f"{구분} 한도초과", "조정": "손금불산입", "금액": 손금불산입,
                                    "소득처분": "유보"}
                세무조정.append(adj)
                설정액 = 한도
            else:
                설정액 = book_provision
                if claim_by_return:
                    추가손금 = 한도 - book_provision
                    if 추가손금 > 0:
                        adj = {"과목": f"{구분} 설정", "조정": "손금산입", "금액": 추가손금,
                                            "소득처분": "△유보"}
                        세무조정.append(adj)
                        설정액 = 한도

            손금산입한도 += 설정액

            # 상계
            if depreciable and cost > 0 and dep_this_year > 0:
                상계액 = min(int(dep_this_year * 설정액 / cost), 설정액)
            else:
                상계액 = 0

            기말 = 설정액 - 상계액 - (처분익금 if disposed else 0)
        else:
            reserve_initial = a.get("reserve_initial", 0)
            reserve_opening = a.get("reserve_opening", 0)
            설정액 = reserve_initial

            if book_provision > 0:
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["이후 연도는 book_provision 설정 불가"]}

            구분 = "일시상각충당금" if depreciable else "압축기장충당금"

            if depreciable and cost > 0 and dep_this_year > 0:
                상계액 = min(int(dep_this_year * reserve_initial / cost), reserve_opening)
            else:
                상계액 = 0

            if disposed:
                if depreciable:
                    처분익금 = _floor(reserve_opening - 상계액, disposed_ratio)
                else:
                    처분익금 = _floor(reserve_opening, disposed_ratio)
            else:
                처분익금 = 0

            기말 = reserve_opening - 상계액 - 처분익금

        # 회사 환입과 비교
        세무상환입 = 상계액 + 처분익금
        if book_reversal == 0:
            # 회사가 환입을 계상하지 않은 경우: 세무상 상계액·처분익금을 그대로 익금산입
            if 상계액 > 0:
                adj = {"과목": f"{구분} 환입", "조정": "익금산입", "금액": 상계액,
                                    "소득처분": "유보"}
                세무조정.append(adj)
            if 처분익금 > 0:
                adj = {"과목": f"{구분} 처분", "조정": "익금산입", "금액": 처분익금,
                                    "소득처분": "유보"}
                세무조정.append(adj)
        elif 세무상환입 > book_reversal:
            차액 = 세무상환입 - book_reversal
            adj = {"과목": f"{구분} 환입 차액", "조정": "익금산입", "금액": 차액,
                                "소득처분": "유보"}
            세무조정.append(adj)
        elif 세무상환입 < book_reversal:
            차액 = book_reversal - 세무상환입
            adj = {"과목": f"{구분} 환입 차액", "조정": "익금불산입", "금액": 차액,
                                "소득처분": "△유보"}
            세무조정.append(adj)

        자산별.append({
            "asset": asset_name,
            "구분": 구분,
            "손금산입_한도": 손금산입한도 if receipt_year else 0,
            "세무상_설정액": 설정액,
            "회사_설정액": book_provision,
            "기초_잔액": reserve_opening if not receipt_year else 0,
            "상계액": 상계액,
            "처분_익금산입": 처분익금,
            "회사_환입액": book_reversal,
            "기말_잔액": 기말,
        })

        손금산입한도 = 0

    # 사용계획
    if planned_use > 0:
        자가사용 = received - sum(a.get("used", a["cost"]) for a in assets)
        if kind == "보험차익":
            미사용 = 보험차익 - sum(자산별[i]["손금산입_한도"] for i in range(len(자산별)))
        else:
            미사용 = 자가사용
        사용계획손금 = min(planned_use, 미사용)
        if 사용계획손금 > 0:
            adj = {"과목": "사용계획 손금산입", "조정": "손금산입", "금액": 사용계획손금,
                                "소득처분": "△유보"}
            세무조정.append(adj)
        미사용익금 = 미사용 - 사용계획손금

    # 미사용 익금산입
    if expired_unused > 0:
        adj = {"과목": "사용계획분 미사용 익금산입", "조정": "익금산입", "금액": expired_unused,
                            "소득처분": "유보"}
        세무조정.append(adj)
    for t in 세무조정:   # 다른 세무조정 도구와 같은 키(구분)도 함께 — 과목은 호환용으로 둠
        t.setdefault("구분", t["과목"])

    # 소득금액 순영향
    익금합계 = sum(t["금액"] for t in 세무조정 if t["조정"] == "익금산입")
    손금합계 = sum(t["금액"] for t in 세무조정 if t["조정"] == "손금산입")
    손금불산입합계 = sum(t["금액"] for t in 세무조정 if t["조정"] == "손금불산입")
    익금불산입합계 = sum(t["금액"] for t in 세무조정 if t["조정"] == "익금불산입")
    순영향 = (익금합계 + 손금불산입합계) - (손금합계 + 익금불산입합계)

    return {
        "결과": {
            "보험차익": 보험차익,
            "손금산입_한도": sum(a["손금산입_한도"] for a in 자산별) if receipt_year else 0,
            "충당금_설정액": sum(a["세무상_설정액"] for a in 자산별) if receipt_year else 0,
            "상계액": sum(a["상계액"] for a in 자산별),
            "처분_익금산입": sum(a["처분_익금산입"] for a in 자산별),
            "사용계획_손금산입": 사용계획손금,
            "미사용_익금산입": 미사용익금,
            "기말_충당금_잔액": sum(a["기말_잔액"] for a in 자산별),
            "사용기한_연": 사용기한,
            "소득금액_순영향": 순영향,
        },
        "세무조정": 세무조정,
        "계산": {"자산별": 자산별},
        "판단": [],
        "근거": "법인세법 제36조·제37조·제38조, 시행령 제64조·제65조·제66조·제98조②",
    }


# ── 재고자산 평가 세무조정 ──────────────────────────────────────
_METHOD_LITERALS = ("개별법", "선입선출법", "후입선출법", "총평균법", "이동평균법", "매출가격환원법")
_CATEGORY_LITERALS = ("제품·상품", "반제품·재공품", "원재료", "저장품", "매매목적부동산")


def _date_sub_months(dt, months):
    """날짜에서 months 개월을 뺀 날짜(일은 그대로, 월만 차감). 그 달에 해당일이 없으면 말일."""
    return same_day_months_later(dt, -months)


_date_add_months_last = month_end_months_later   # dt + months 개월 후 그 달의 말일


def inventory_valuation_adjustment(
    year: int,
    items: list,
    fy_start: str = None,
    fy_end: str = None,
    new_corp: bool = False,
) -> dict:
    """재고자산 평가 세무조정(세법상 평가방법 결정·평가차 유보). 근거: 법인세법 제42조, 시행령 제73조·제74조.

    입력:
      year — 사업연도 개시 연도(2016~2027)
      fy_start/fy_end — 사업연도 개시일·종료일(YYYY-MM-DD). 생략 시 year-01-01/year-12-31
      new_corp — 설립(수익사업 개시) 첫 사업연도인지 (최초 신고기한 적용)
      items — [{'category': '제품·상품'|..., 'name'?, 'reported_method': ...,
                'reported_lcm'?, 'used_method': ..., 'used_lcm'?,
                'change_report'?: {method, lcm?, filed_on}, 'book_value': int,
                'valuations': {방법별: int, 시가?}, 'prior_adjustment'?: int}]
    """
    # ── 입력 검사 ──────────────────────────────────────────────────────────
    if not (2016 <= year <= 2027):   # 2027: 제42조·영 제73조·제74조가 2027.1.1. 시행본에서 그대로
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"year={year}은(는) 2016~2027 범위를 벗어남"]}

    if fy_start is None:
        fy_start = f"{year}-01-01"
    if fy_end is None:
        fy_end = f"{year}-12-31"

    fy_s = date.fromisoformat(fy_start)
    fy_e = date.fromisoformat(fy_end)
    if fy_s > fy_e:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"사업연도 시작일({fy_start})이 종료일({fy_end})보다 늦음"]}
    mos = months_in(fy_start, fy_end)
    if mos > 12:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"사업연도가 {mos}개월로 12개월 초과"]}

    problems = []
    if not isinstance(items, list) or not items:
        problems.append("items가 비어 있음")
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            problems.append(f"항목 {i+1}: {{키: 값}} 꼴의 객체로 넣으세요")
            continue
        cat = it.get("category")
        if cat not in _CATEGORY_LITERALS:
            problems.append(f"항목 {i+1}: category='{cat}' 허용값 아님 "
                            f"({_CATEGORY_LITERALS})")
        rm = it.get("reported_method")
        if rm not in _METHOD_LITERALS + ("무신고",):
            problems.append(f"항목 {i+1}: reported_method='{rm}' 허용값 아님")
        if rm == "무신고" and it.get("reported_lcm") is True:
            problems.append(f"항목 {i+1}: reported_method='무신고'인데 reported_lcm=True")
        um = it.get("used_method")
        if um not in _METHOD_LITERALS:
            problems.append(f"항목 {i+1}: used_method='{um}' 허용값 아님 "
                            f"({_METHOD_LITERALS})")
        cr = it.get("change_report")
        if cr is not None:
            if not isinstance(cr, dict):
                problems.append(f"항목 {i+1}: change_report — {{method: 신고한 평가방법, filed_on: 신고일(YYYY-MM-DD)}} 꼴의 객체로 넣으세요")
            else:
                cm = cr.get("method")
                if cm not in _METHOD_LITERALS:
                    problems.append(f"항목 {i+1}: change_report.method='{cm}' 허용값 아님")
                fo = cr.get("filed_on")
                if not isinstance(fo, str):
                    problems.append(f"항목 {i+1}: change_report.filed_on 형식 오류")
                else:
                    try:
                        date.fromisoformat(fo)
                    except Exception:
                        problems.append(f"항목 {i+1}: change_report.filed_on='{fo}' 형식 오류")
        bv = it.get("book_value")
        if isinstance(bv, bool) or not isinstance(bv, int) or bv < 0:
            problems.append(f"항목 {i+1}: book_value={bv!r} — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
        vals = it.get("valuations")
        if not isinstance(vals, dict):
            problems.append(f"항목 {i+1}: valuations — 평가방법별 금액(원)을 {{평가방법: 금액}} 꼴의 객체로 넣으세요(예: 총평균법 1000000, 시가 900000)")
        pa = it.get("prior_adjustment")
        if pa is not None and (isinstance(pa, bool) or not isinstance(pa, int)):
            problems.append(f"항목 {i+1}: prior_adjustment={pa!r} — 원 단위 정수로 넣으세요(손실·감소는 음수, 예: -1500000)")

    if problems:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": problems}

    if not isinstance(items, list) or not items:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["items가 비어 있음"]}

    # ── 기한 계산 ──────────────────────────────────────────────────────────
    if fy_e.month == 12 and fy_e.day == 31:
        change_deadline = date(fy_e.year, 9, 30)
    elif fy_e.month == 3 and fy_e.day == 31:
        change_deadline = date(fy_e.year - 1, 12, 31)
    else:
        change_deadline = _date_sub_months(fy_e, 3)

    if new_corp:
        first_deadline = _date_add_months_last(fy_e, 3)
    else:
        first_deadline = None

    change_dl_str = change_deadline.isoformat()
    first_dl_str = first_deadline.isoformat() if first_deadline else None

    # ── 구분별 계산 ──────────────────────────────────────────────────────────
    정산 = []
    구분별 = []
    익금합계 = 0
    손금합계 = 0

    for item in items:
        cat = item["category"]
        name = item.get("name", "")
        재고구분 = name if name else cat
        rm = item["reported_method"]
        rlcm = item.get("reported_lcm", False)
        um = item["used_method"]
        ulcm = item.get("used_lcm", False)
        cr = item.get("change_report")
        bv = item["book_value"]
        vals = item["valuations"]
        prior = item.get("prior_adjustment", 0)

        is_realestate = (cat == "매매목적부동산")

        # ── (가) 유효 신고 방법 결정 ──────────────────────────────────────────
        if rm == "무신고":
            # 무신고 + change_report 있는 경우
            if cr is not None and isinstance(cr, dict):
                fo_str = cr.get("filed_on", "")
                try:
                    fo_date = date.fromisoformat(fo_str)
                except Exception:
                    fo_date = None
                if fo_date is not None:
                    if new_corp:
                        on_time = (fo_date <= first_deadline)
                    else:
                        on_time = (fo_date <= change_deadline)
                    filed_ok = on_time
                else:
                    fo_date = None
                    filed_ok = False
            else:
                fo_date = None
                filed_ok = False

            if filed_ok and cr and cr.get("method") in _METHOD_LITERALS:
                # 기한 내 신고 → (나)로 이어짐 (판정=None)
                eff_method = cr["method"]
                eff_lcm = cr.get("lcm", False)
                판정 = None
            else:
                # 무신고 또는 기한 후 신고 → 무신고 판정
                eff_method = None
                eff_lcm = False
                if cr is not None and isinstance(cr, dict) and fo_date is not None:
                    판정 = "기한후신고(무신고 준용)"
                else:
                    판정 = "무신고"
        else:
            # 신고 방법 있음 → (나)로 이어짐 (판정=None)
            eff_method = None
            eff_lcm = False
            판정 = None

        # ── (나) 신고된 방법대로 평가했는지 판정 ──────────────────────────────
        if 판정 is None:
            # 유효 신고 방법 결정 (변경신고 반영)
            is_late = False
            eff_method = rm
            eff_lcm = rlcm
            if cr is not None and isinstance(cr, dict):
                try:
                    fo_date = date.fromisoformat(cr.get("filed_on", ""))
                    if fo_date <= change_deadline:
                        eff_method = cr.get("method", rm)
                        eff_lcm = cr.get("lcm", rlcm)
                        if cr.get("method") == rm and cr.get("lcm", rlcm) == rlcm:
                            판정 = "신고방법"
                        else:
                            판정 = "변경신고(기한 내)"
                    else:
                        eff_method = cr.get("method", rm)
                        eff_lcm = cr.get("lcm", rlcm)
                        판정 = "기한후변경신고(임의변경)"
                        is_late = True
                except Exception:
                    eff_method = cr.get("method", rm) if cr else rm
                    eff_lcm = cr.get("lcm", rlcm) if cr else rlcm
                    판정 = "신고방법"
            else:
                eff_method = rm
                eff_lcm = rlcm
                판정 = "신고방법"
                # 세방법·평가액 결정 (신고방법과 같음)
                세법상방법 = eff_method
                if eff_lcm:
                    if "시가" not in vals:
                        return {"error": "입력 확인 필요 — 계산하지 않음",
                                "문제": [f"{재고구분}: 저가법 판정에 필요한 valuations['시가'] 없음"]}
                    세법상평가액 = min(vals[eff_method], vals["시가"])
                    이유 = f"신고({eff_method}·저가법)대로 평가, min({eff_method} {vals[eff_method]:,}원, 시가 {vals['시가']:,}원) = {세법상평가액:,}원"
                else:
                    if eff_method not in vals:
                        return {"error": "입력 확인 필요 — 계산하지 않음",
                                "문제": [f"{재고구분}: 신고 방법 판정에 필요한 valuations['{eff_method}'] 없음"]}
                    세법상평가액 = vals[eff_method]
                    이유 = f"신고({eff_method})대로 평가"
                근거 = "법인세법 시행령 제74조①·③"

            # ── 세법상 방법·평가액 결정 ────────────────────────────────────────
            if eff_method is None:
                # 무신고 (위 (가)에서 처리됨)
                세법상방법 = "개별법" if is_realestate else "선입선출법"
                key = "개별법" if is_realestate else "선입선출법"
                if key not in vals:
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"{재고구분}: 무신고 판정에 필요한 valuations['{key}'] 없음"]}
                세법상평가액 = vals[key]
                근거 = "법인세법 시행령 제74조④1호"
                if 판정 == "기한후신고(무신고 준용)":
                    근거 = "법인세법 시행령 제74조④1호·⑤"
                이유 = f"신고 없음 → {세법상방법} (영 제74조④1호)"
            elif (eff_method == um) and (eff_lcm == ulcm):
                # 신고한 방법대로 평가 → 신고 방법 적용
                세법상방법 = eff_method
                if eff_lcm:
                    if "시가" not in vals:
                        return {"error": "입력 확인 필요 — 계산하지 않음",
                                "문제": [f"{재고구분}: 저가법 판정에 필요한 valuations['시가'] 없음"]}
                    if is_late:
                        old_rm_val = vals.get(rm, 0)
                        eff_val_new = min(vals[eff_method], vals["시가"])
                        세법상평가액 = max(old_rm_val, eff_val_new)
                        이유 = (f"기한 후 변경신고({eff_method}·저가법)대로 평가 → "
                                f"영 제74조④3호·⑤ max(종전{rm} {old_rm_val:,}원, {eff_method} {eff_val_new:,}원) = {세법상평가액:,}원")
                    else:
                        세법상평가액 = min(vals[eff_method], vals["시가"])
                        이유 = (f"신고({eff_method}·저가법)대로 평가, "
                                f"min({eff_method} {vals[eff_method]:,}원, 시가 {vals['시가']:,}원) = {세법상평가액:,}원")
                else:
                    if eff_method not in vals:
                        return {"error": "입력 확인 필요 — 계산하지 않음",
                                "문제": [f"{재고구분}: 신고 방법 판정에 필요한 valuations['{eff_method}'] 없음"]}
                    if is_late:
                        old_rm_val = vals.get(rm, 0)
                        eff_val_new = vals[eff_method]
                        세법상평가액 = max(old_rm_val, eff_val_new)
                        이유 = (f"기한 후 변경신고({eff_method})대로 평가 → "
                                f"영 제74조④3호·⑤ max(종전{rm} {old_rm_val:,}원, {eff_method} {eff_val_new:,}원) = {세법상평가액:,}원")
                    else:
                        세법상평가액 = vals[eff_method]
                        이유 = f"신고({eff_method})대로 평가"
                근거 = "법인세법 시행령 제74조①·③"
            else:
                # 임의변경 → max(선입선출법(부동산 개별법), 유효 신고 방법 평가액)
                ref_method = "개별법" if is_realestate else "선입선출법"
                if ref_method not in vals:
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"{재고구분}: 임의변경 판정에 필요한 valuations['{ref_method}'] 없음"]}
                ref_val = vals[ref_method]
                if eff_lcm:
                    if "시가" not in vals:
                        return {"error": "입력 확인 필요 — 계산하지 않음",
                                "문제": [f"{재고구분}: 임의변경·저가법 판정에 필요한 valuations['시가'] 없음"]}
                    eff_val = min(vals[eff_method], vals["시가"])
                else:
                    eff_val = vals[eff_method]
                세법상평가액 = max(ref_val, eff_val)
                세법상방법 = eff_method
                if 판정 == "기한후변경신고(임의변경)":
                    이유 = (f"회사 평가({um}{'+저가' if ulcm else ''}) ≠ 유효 신고({eff_method}{'+저가' if eff_lcm else ''}) → "
                            f"영 제74조④3호·⑤ max({ref_method} {ref_val:,}원, {eff_method} {eff_val:,}원) = {세법상평가액:,}원")
                else:
                    판정 = "임의변경"
                    이유 = (f"회사 평가({um}{'+저가' if ulcm else ''}) ≠ 유효 신고({eff_method}{'+저가' if eff_lcm else ''}) → "
                            f"영 제74조④2호 단서 max({ref_method} {ref_val:,}원, {eff_method} {eff_val:,}원) = {세법상평가액:,}원")
                근거 = "법인세법 시행령 제74조④2·3호 단서"
        else:
            # 무신고 판정 (위 (가)에서 처리)
            세법상방법 = "개별법" if is_realestate else "선입선출법"
            key = "개별법" if is_realestate else "선입선출법"
            if key not in vals:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"{재고구분}: 무신고 판정에 필요한 valuations['{key}'] 없음"]}
            세법상평가액 = vals[key]
            근거 = "법인세법 시행령 제74조④1호"
            if 판정 == "기한후신고(무신고 준용)":
                근거 = "법인세법 시행령 제74조④1호·⑤"
            이유 = f"신고 없음 → {세법상방법} (영 제74조④1호)"

        # ── 조정액 계산 ───────────────────────────────────────────────────────
        조정액 = 세법상평가액 - bv

        # 구분별 결과
        구분별판정 = 판정 if 판정 else "신고방법"
        구분별방법 = 세법상방법
        구분별.append({
            "재고구분": 재고구분,
            "판정": 구분별판정,
            "세법상_방법": 구분별방법,
            "세법상_평가액": 세법상평가액,
            "회사_평가액": bv,
            "조정액": 조정액,
            "이유": 이유,
            "근거": 근거,
        })

        # 세무조정 항목 구성
        if 조정액 > 0:
            정산.append({
                "재고구분": 재고구분,
                "구분": "재고자산평가감",
                "조정": "익금산입",
                "금액": 조정액,
                "소득처분": "유보",
                "근거": 근거,
                "이유": 이유,
            })
            익금합계 += 조정액
        elif 조정액 < 0:
            정산.append({
                "재고구분": 재고구분,
                "구분": "재고자산평가증",
                "조정": "손금산입",
                "금액": -조정액,
                "소득처분": "△유보",
                "근거": 근거,
                "이유": 이유,
            })
            손금합계 += -조정액

    # ── 전기 유보 추인 (세무조정 목록 앞쪽에 추가) ───────────────────────────
    추인목록 = []
    for item in items:
        prior = item.get("prior_adjustment", 0)
        if prior == 0:
            continue
        cat = item["category"]
        name = item.get("name", "")
        재고구분 = name if name else cat
        if prior > 0:
            추인목록.append({
                "재고구분": 재고구분,
                "구분": "전기 재고자산평가감 추인",
                "조정": "손금산입",
                "금액": prior,
                "소득처분": "△유보",
                "근거": "법인세법 시행령 제74조(전기 유보 추인)",
                "이유": f"전기말 재고자산 평가 유보 {prior:,}원 전액 추인(당기 출고 간주)",
            })
            손금합계 += prior
        else:
            추인목록.append({
                "재고구분": 재고구분,
                "구분": "전기 재고자산평가증 추인",
                "조정": "익금산입",
                "금액": -prior,
                "소득처분": "유보",
                "근거": "법인세법 시행령 제74조(전기 유보 추인)",
                "이유": f"전기말 재고자산 평가 유보 {prior:,}원 전액 추인(당기 출고 간주)",
            })
            익금합계 += -prior

    정산 = 추인목록 + 정산
    순조정액 = 익금합계 - 손금합계

    # ── 최종 결과 구성 ────────────────────────────────────────────────────────
    결과 = {
        "세무조정": 정산,
        "구분별": 구분별,
        "익금산입_합계": 익금합계,
        "손금산입_합계": 손금합계,
        "순조정액": 순조정액,
    }
    계산 = {
        "사업연도": f"{fy_start}~{fy_end}",
        "변경신고_기한": change_dl_str,
        "최초신고_기한": first_dl_str,
        "산식": [f"세법상 평가액 − 회사 장부 평가액 = 조정액 (원 단위)"],
    }
    판단 = [
        {"항목": "변경신고 기한", "결론": f"{change_dl_str} (사업연도 종료일 − 3개월, 영 제74조③2호)", "근거": "법인세법 시행령 제74조③2호"},
        {"항목": "최초 신고기한" if new_corp else "최초 신고기한(해당 없음)",
         "결론": first_dl_str if new_corp else "신설법인 아님",
         "근거": "법인세법 제60조①, 시행령 제74조③1호"} if new_corp else
        {"항목": "최초 신고기한(해당 없음)", "결론": "신설법인 아님", "근거": "해당 없음"},
    ]
    return {
        "결과": 결과,
        "계산": 계산,
        "판단": 판단,
        "근거": "법인세법 제42조①2호·②, 시행령 제73조1호·제74조①~⑥",
    }


# ── 도구 1: 외국자회사 수입배당금 — 익금불산입 vs 외국납부세액공제 ──────────────────────
# SPEC_foreign_sub_tools_1110 §1. 근거: 법인세법 제18조의4·제57조·시행령 제18조·제57조·제94조·제21조, 부칙 법률 19193호.


def foreign_subsidiary_dividend(args: dict):
    """외국자회사 수입배당금: 익금불산입(제18조의4) vs 외국납부세액공제(제57조) 판정·계산.

    입력(dict): received_on(YYYY-MM-DD 필수), ownership_ratio(0<r≤1 필수), held_months(int≥0 필수),
      dividend(원 int>0 필수), foreign_withholding(원 int≥0, 기본 0), subsidiary_tax(원, 선택),
      subsidiary_income(원, 선택), hybrid(bool 기본 False), cfc_low_tax(bool 기본 False),
      resource_development(bool 기본 False), cfc_no_retained_earnings(bool 기본 False — 배당간주금액이 없는 특정외국법인, 조특법 제23조의2제2항),
      borrowing_interest·subsidiary_book_value_daily_sum·total_assets_daily_sum(원, 선택 — 조특법 제23조의2제3항 차입금 이자 차감).
    2026.1.1.~2026.12.31. 수령분은 조세특례제한법 제23조의2(법률 제21549호)로 익금불산입률 100%(차입금 이자 차감 후).
    반환: {"결과": {제도, 수입배당금액, 익금불산입액, 익금산입액, 직접외국납부세액, 간접외국납부세액,
                     공제대상_외국법인세액, Gross_up_익금산입, 외국세_손금불산입},
           "판단": [...], "근거": "...", "서식": "..."} 또는 {"error": ...}.
    """
    received_on = args.get("received_on", "")
    ownership = args.get("ownership_ratio", 0)
    held_months = args.get("held_months", 0)
    dividend = args.get("dividend", 0)
    foreign_withholding = args.get("foreign_withholding", 0) or 0
    _tax_in, _inc_in = args.get("subsidiary_tax", None), args.get("subsidiary_income", None)
    subsidiary_tax = _tax_in or 0
    subsidiary_income = _inc_in or 0
    hybrid = bool(args.get("hybrid", False))
    cfc_low_tax = bool(args.get("cfc_low_tax", False))
    resource_dev = bool(args.get("resource_development", False))
    cfc_no_retained = args.get("cfc_no_retained_earnings", False)
    borrowing_interest = args.get("borrowing_interest", None)
    sub_book_days = args.get("subsidiary_book_value_daily_sum", None)
    assets_days = args.get("total_assets_daily_sum", None)

    # ── 입력 검증 ──────────────────────────────────────────────────────
    in_kind = args.get("in_kind_restructuring", False)
    if not isinstance(in_kind, bool):
        return {"error": "입력 오류: in_kind_restructuring — true 또는 false로 넣으세요"}
    if not isinstance(cfc_no_retained, bool):
        return {"error": "입력 오류: cfc_no_retained_earnings — true 또는 false로 넣으세요"}
    for _k, _v in (("borrowing_interest", borrowing_interest), ("subsidiary_book_value_daily_sum", sub_book_days),
                   ("total_assets_daily_sum", assets_days)):
        if _v is not None and (not isinstance(_v, int) or isinstance(_v, bool) or _v < 0):
            return {"error": f"입력 오류: {_k} — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if borrowing_interest and (sub_book_days is None or not assets_days):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["borrowing_interest(차입금 이자)를 넣으면 subsidiary_book_value_daily_sum(외국자회사 주식 장부가액 일별 잔액 합계)과 "
                         "total_assets_daily_sum(자산총액 일별 잔액 합계, 0 초과)도 필요 — 조세특례제한법 시행령 제20조제2항 차감금액 = 이자 × 장부가액 합계 ÷ 자산총액 합계"]}
    if sub_book_days is not None and assets_days and sub_book_days > assets_days:
        return {"error": "입력 오류: subsidiary_book_value_daily_sum이 total_assets_daily_sum보다 큼"}
    if not isinstance(received_on, str) or received_on == "":
        return {"error": "입력 오류: received_on(YYYY-MM-DD) 필요"}
    try:
        ymd = int(received_on.replace("-", ""))
        if len(received_on) != 10 or received_on[4] != "-" or received_on[7] != "-":
            raise ValueError
    except Exception:
        return {"error": "입력 오류: received_on — YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)"}
    if not (0 < ownership <= 1):
        return {"error": "입력 오류: ownership_ratio는 0 초과 1 이하"}
    if not isinstance(held_months, int) or held_months < 0:
        return {"error": "입력 오류: held_months — 0 이상의 정수로 넣으세요(예: 12)"}
    if not isinstance(dividend, int) or dividend <= 0:
        return {"error": "입력 오류: dividend — 0보다 큰 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(foreign_withholding, int) or foreign_withholding < 0:
        return {"error": "입력 오류: foreign_withholding — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(hybrid, bool):
        return {"error": "입력 오류: hybrid — true 또는 false로 넣으세요"}
    if not isinstance(cfc_low_tax, bool):
        return {"error": "입력 오류: cfc_low_tax — true 또는 false로 넣으세요"}
    if not isinstance(resource_dev, bool):
        return {"error": "입력 오류: resource_development — true 또는 false로 넣으세요"}
    if not isinstance(subsidiary_tax, int) or subsidiary_tax < 0:
        return {"error": "입력 오류: subsidiary_tax — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(subsidiary_income, int):
        return {"error": "입력 오류: subsidiary_income — 원 단위 정수로 넣으세요(손실·감소는 음수, 예: -1500000)"}
    # 자회사 법인세액·소득금액은 선택 입력 — 둘 다 넣었을 때만 대소를 본다(안 넣으면 간접외국납부세액 없이 계산)
    if _tax_in is not None and _inc_in is not None and subsidiary_income <= subsidiary_tax:
        return {"error": "입력 오류: subsidiary_income(≤ subsidiary_tax) — 간접외국납부세액 계산 불가 (소득 ≤ 법인세)"}

    if in_kind and ymd < 20270101:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"in_kind_restructuring — 법인세법 제18조의4제5항(현물배당 100% 익금불산입)은 2027.1.1. 이후 받는 수입배당금액부터(법률 제22148호 부칙 제4조). received_on={received_on}"]}
    if in_kind and ownership != 1:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"in_kind_restructuring — 내국법인이 발행주식총수를 전부 소유한 외국자회사여야 함(제18조의4제5항제1호). ownership_ratio={ownership}"]}

    # ── 지분율 요건 ─────────────────────────────────────────────────────
    # 2023.1.1. 이후 수령: 10%(자원개발 5%), 그 전: 25%
    if ymd >= 20230101:
        기준지분 = 0.10 if not resource_dev else 0.05
    else:
        기준지분 = 0.25 if not resource_dev else 0.05
    지분충족 = ownership >= 기준지분
    보유충족 = held_months >= 6

    # ── 조세특례제한법 제23조의2(법률 제21549호, 2026.4.21. 신설) — 2026.1.1.~2026.12.31. 받은 수입배당금액 100% 익금불산입 ──
    # 부칙 제2조: 2026.1.1. 이후 외국자회사로부터 수입배당금액을 받는 경우부터 적용. 기간은 조문 자체가 2026.12.31.까지로 정함.
    특례기간 = 20260101 <= ymd <= 20261231
    # 제2항: 배당 가능한 유보소득이 없어 배당간주금액이 없는 특정외국법인(국조법 제27조제1항)에서 받은 배당은
    # 법인세법 제18조의4제4항제1호에도 불구하고 100% 익금불산입
    cfc_특례 = 특례기간 and cfc_low_tax and cfc_no_retained
    if not 특례기간 and cfc_no_retained:
        cfc_no_retained = False   # 특례기간 밖이면 의미 없음 — 판단에만 남김

    # ── 익금불산입 요건 판정 ─────────────────────────────────────────────
    요건충족 = (ymd >= 20230101) and 지분충족 and 보유충족 and (not hybrid) and ((not cfc_low_tax) or cfc_특례)

    판단 = []
    if ymd < 20230101:
        판단.append({"항목": "적용 시기", "결론": f"수령일 {received_on} → 2023.1.1. 이전(부칙 제19조 종전 규정 적용)", "근거": "법률 19193호 부칙 제19조"})
    elif ymd >= 20230101:
        판단.append({"항목": "적용 시기", "결론": f"수령일 {received_on} → 2023.1.1. 이후(부칙 제4조)", "근거": "법률 19193호 부칙 제4조"})
    if not 보유충족:
        판단.append({"항목": "보유기간", "결론": f"보유 {held_months}개월 < 6개월 → 익금불산입 대상 아님(시행령 제18조제1항)", "근거": "법인세법 시행령 제18조제1항"})
    if not 지분충족:
        판단.append({"항목": "지분율", "결론": f"지분율 {ownership:.0%} < {기준지분:.0%}{'(자원개발 5%)' if resource_dev else ''} → 익금불산입 대상 아님", "근거": "법인세법 제18조의4제1항"})
    if hybrid:
        판단.append({"항목": "혼성금융상품", "결론": "혼성금융상품 해당 → 익금불산입 제외(제18조의4제4항제2호)", "근거": "법인세법 제18조의4제4항제2호"})
    if cfc_low_tax and not cfc_특례:
        판단.append({"항목": "특정외국법인", "결론": "특정외국법인 저세율(국조법 제27조) → 익금불산입 제외(제18조의4제4항제1호)", "근거": "법인세법 제18조의4제4항제1호"})

    주의 = []
    if cfc_특례:
        판단.append({"항목": "특정외국법인 배당 특례", "결론": "배당 가능한 유보소득이 없어 배당간주금액이 없는 특정외국법인에서 2026년에 받은 배당 → "
                     "법인세법 제18조의4제4항제1호에도 불구하고 100% 익금불산입(조세특례제한법 제23조의2제2항)", "근거": "조세특례제한법 제23조의2제2항"})
    if 요건충족 and 특례기간:
        제도 = "익금불산입"
        # 조세특례제한법 제23조의2제1항·제2항: 수입배당금액의 100분의 100. 제3항: 차입금 이자가 있으면 시행령 제20조제2항 차감금액을 뺌(0 미만이면 0)
        # 원 미만 처리 규정이 조문에 없음 → 중간값(차감금액)은 자르지 않고 분수 그대로 빼고, 최종 익금불산입액만 원 미만 절사
        차감금액 = Fraction(0)
        if borrowing_interest:
            차감금액 = Fraction(borrowing_interest * sub_book_days, assets_days)
        익금불산입액 = max(int(Fraction(dividend) - 차감금액), 0)        # int(): 0 이상 값의 원 미만 절사
        익금산입액 = dividend - 익금불산입액
        if borrowing_interest:
            주의.append("원 미만 처리 규정 없음 — 최종 금액에서 절사")
        판단.append({"항목": "적용 시기(조특법 특례)", "결론": f"수령일 {received_on} → 2026.1.1.~2026.12.31. 수령분, 익금불산입률 100%(법인세법 제18조의4제1항의 95% 대신)",
                     "근거": "조세특례제한법 제23조의2제1항, 법률 제21549호(2026.4.21.) 부칙 제2조"})
        if borrowing_interest:
            _차감표시 = (f"{int(차감금액):,}원" if 차감금액.denominator == 1
                        else f"{int(차감금액):,}원 + {차감금액 - int(차감금액)}원(원 미만 그대로)")
            판단.append({"항목": "차입금 이자 차감", "결론": f"{borrowing_interest:,} × {sub_book_days:,} ÷ {assets_days:,} = {_차감표시} → "
                         f"익금불산입액 {dividend:,} − {_차감표시} = {익금불산입액:,}(최종 금액에서 원 미만 절사)",
                         "근거": "조세특례제한법 제23조의2제3항, 시행령 제20조제2항"})
        else:
            주의.append("2026년 수령분 100% 특례는 그 사업연도에 지급한 차입금 이자가 있으면 '이자 × 외국자회사 주식 장부가액 일별 잔액 합계 ÷ 자산총액 일별 잔액 합계'를 빼고 익금불산입함"
                        "(조세특례제한법 제23조의2제3항, 시행령 제20조제2항) — 이자가 있으면 borrowing_interest·subsidiary_book_value_daily_sum·total_assets_daily_sum을 넣을 것. 지금은 이자 없음으로 계산")
        주의.append("차감금액은 외국자회사별 금액의 합계를 그 사업연도 수입배당금액 합계에서 뺌(제23조의2제3항) — 외국자회사가 여럿이면 자회사별로 따로 넣은 결과를 합산해 확인")
        직접외국납부세액 = 0
        간접외국납부세액 = 0
        공제대상_외국법인세액 = 0
        grossup = 0
        외국세_손금불산입 = foreign_withholding
        판단.append({"항목": "제도 적용", "결론": "조세특례제한법 제23조의2에 따라 법인세법 제18조의4제1항을 적용(익금불산입률 100%) — 제57조제7항에 따라 외국납부세액공제 불가",
                     "근거": "조세특례제한법 제23조의2·법인세법 제18조의4제1항·제57조제7항"})
        근거 = ("조세특례제한법 제23조의2(외국자회사 수입배당금의 익금불산입 특례, 2026.1.1.~12.31. 수령분 100%)·시행령 제20조, 법률 제21549호 부칙 제2조, "
                "법인세법 제18조의4(수입배당금 익금불산입)·제57조제7항(익금불산입 배당은 외국납부세액공제 배제)·제21조제1호(외국납부 세액은 손금불산입)")
        서식 = "외국자회사 수입배당금액 명세서(제18조의4제5항)"
    elif 요건충족:
        제도 = "익금불산입"
        익금불산입액 = dividend if in_kind else int(dividend * 95 // 100)          # trunc(dividend × 95/100), 원 미만 절사
        익금산입액 = dividend - 익금불산입액
        직접외국납부세액 = 0
        간접외국납부세액 = 0
        공제대상_외국법인세액 = 0
        grossup = 0
        외국세_손금불산입 = foreign_withholding
        if in_kind:
            판단.append({"항목": "현물배당 100% 익금불산입", "결론": "외국손자회사 주식 전부의 현물배당으로 제5항 세 요건을 모두 충족한다고 입력됨 → 95% 대신 100% 익금불산입. 요건 충족 여부는 판단하지 않음",
                         "근거": "법인세법 제18조의4제5항, 법률 제22148호 부칙 제4조"})
            주의.append("과세표준 신고 때 제5항 각 호의 사실을 증명하는 서류를 명세서와 함께 제출(법인세법 제18조의4제6항제2호)")
        판단.append({"항목": "제도 적용", "결론": "제18조의4 제1항 익금불산입 적용 — 제57조제7항에 따라 외국납부세액공제 불가",
                     "근거": "법인세법 제18조의4제1항·제57조제7항"})
        근거 = "법인세법 제18조의4(수입배당금 익금불산입)·제57조제7항(익금불산입 배당은 외국납부세액공제 배제)·제21조제1호(외국납부 세액은 손금불산입)"
        서식 = "외국자회사 수입배당금액 명세서(제18조의4제5항)"
    else:
        제도 = "외국납부세액공제"
        익금불산입액 = 0
        익금산입액 = dividend
        직접외국납부세액 = foreign_withholding
        # 간접외국납부세액: 지분율 충족 + subsidiary_tax·subsidiary_income 있으면 계산
        간접충족 = 지분충족 and (subsidiary_tax is not None and subsidiary_tax > 0) and (subsidiary_income is not None and subsidiary_income > 0)
        if 간접충족 and (subsidiary_income - subsidiary_tax) > 0:
            간접외국납부세액 = int(subsidiary_tax * dividend // (subsidiary_income - subsidiary_tax))
        else:
            간접외국납부세액 = 0
        grossup = 간접외국납부세액
        if 지분충족 and (_tax_in is None or _inc_in is None):
            판단.append({"항목": "간접외국납부세액", "결론": "자회사 법인세액·소득금액(subsidiary_tax·subsidiary_income)을 넣지 않아 간접외국납부세액은 0으로 둠 — 둘 다 넣으면 계산",
                         "근거": "법인세법 제57조제4항"})
        공제대상_외국법인세액 = 직접외국납부세액 + 간접외국납부세액
        외국세_손금불산입 = 0
        # 사유 기록
        if ymd < 20230101:
            판단.append({"항목": "제도 적용", "결론": "수령일이 2023.1.1. 전 → 종전 규정 적용, 외국납부세액공제(부칙 제19조)", "근거": "법률 19193호 부칙 제19조"})
        if not 보유충족:
            판단.append({"항목": "제도 적용", "결론": "보유 6개월 미만 → 외국납부세액공제", "근거": "법인세법 시행령 제18조제1항"})
        if not 지분충족:
            판단.append({"항목": "제도 적용", "결론": f"지분율 {ownership:.0%} < {기준지분:.0%} → 외국납부세액공제", "근거": "법인세법 제18조의4제1항"})
        if cfc_low_tax:
            판단.append({"항목": "제도 적용", "결론": "특정외국법인 저세율 → 외국납부세액공제(제18조의4제4항제1호)", "근거": "법인세법 제18조의4제4항제1호"})
        if hybrid:
            판단.append({"항목": "제도 적용", "결론": "혼성금융상품 → 외국납부세액공제(제18조의4제4항제2호)", "근거": "법인세법 제18조의4제4항제2호"})
        근거 = "법인세법 제57조(외국납부세액공제) — 직접·간접외국납부세액, 공제대상 외국법인세액"
        서식 = "외국납부세액공제 세액계산서(제57조)"

    결과 = {
        "제도": 제도,
        "수입배당금액": dividend,
        "익금불산입액": 익금불산입액,
        "익금산입액": 익금산입액,
        "직접외국납부세액": 직접외국납부세액,
        "간접외국납부세액": 간접외국납부세액,
        "공제대상_외국법인세액": 공제대상_외국법인세액,
        "Gross_up_익금산입": grossup,
        "외국세_손금불산입": 외국세_손금불산입,
    }
    return {
        "결과": 결과,
        "판단": 판단,
        "근거": 근거,
        "서식": 서식,
        "주의": 주의,
    }


# ── 도구 2: 해외 파견 인건비 청구 — 원가·정상가격·손금·비과세 ──────────────────────────
# SPEC_foreign_sub_tools_1110 §2. 근거: 법인세법 제15조·제19조, 시행령 제106조제1항제1호 라목,
# 국조법 제7조, 소득세법 제12조제3호거목·시행령 제16조제1항제1호.


def _국조_정상가격_조문(year):
    """정상가격 과세조정 조문 — 2021.1.1. 전부개정 전(2020 사업연도까지)은 구 법 제4조, 그 뒤 제7조."""
    return "구 국제조세조정에 관한 법률 제4조" if year <= 2020 else "국제조세조정에 관한 법률 제7조"


def expat_cost_recharge(args: dict):
    """해외 파견 인건비 청구액·손금·비과세 계산.

    입력(dict): year(2016~2027), items: [{이름?, 급여(원≥0), 사회보험(원≥0, 기본0), 체재비(원≥0, 기본0),
      귀속:'본사'|'현지법인'|'공통'(필수), 공통비율(0~1, 공통일 때 필수), 마크업(소수 기본0.05),
      청구액(원≥0 기본0), 국외근로_개월(0~12 기본0), 국외근로_유형:'일반'|'건설·선박'(기본'일반'),
      거주자(bool 기본True)}].
    반환: {"결과": {합계:{원가,현지법인_귀속원가,정상청구액,청구액,미청구,본사_손금,본사_손금불산입,
                           정상가격_조정_익금산입,근로자_비과세},
                     항목별:[{이름,원가,현지법인_귀속원가,정상청구액,청구액,미청구,본사_손금,
                              본사_손금불산입,소득처분,정상가격_조정_익금산입,근로자_비과세}]},
           "판단": [...], "근거": "..."} 또는 {"error": ..., "허용값": ...}.
    """
    year = args.get("year", 0)
    items = args.get("items", None)
    # 2027: 법인세법 제15조·제19조, 영 제19조제3호·제106조, 국조법 제7조, 소득세법 제12조제3호 거목·영 제16조가 2027.1.1. 시행본에서 그대로(engine/verified2027.py)
    if not isinstance(year, int) or year < 2016 or year > 2027:
        return {"error": "입력 오류: year은 2016~2027"}
    if not isinstance(items, list) or not items:
        return {"error": "입력 오류: items(목록) 필요"}
    sme_or_midsize = args.get("sme_or_midsize", None)
    if sme_or_midsize is not None and not isinstance(sme_or_midsize, bool):
        return {"error": "입력 오류: sme_or_midsize — true 또는 false로 넣으세요"}
    특례시대 = _파견인건비_특례_시대(year)

    귀속허용 = {"본사", "현지법인", "공통"}
    유형허용 = {"일반", "건설·선박"}
    # 국외근로 비과세(소득세법 시행령 제16조①1호): 일반 월 100만원, 원양어업·국외항행 선박·국외 건설현장은 월 300만원(2023년까지) →
    # 월 500만원(2024.2.29. 개정, 대통령령 제34265호 부칙 제2조: 2024년 과세기간에 지급받는 소득부터)
    _건설선박 = 5_000_000 if int(args.get("year") or 0) >= 2024 else 3_000_000
    월별비과세 = {"일반": 1_000_000, "건설·선박": _건설선박}

    항목목록 = []
    합계 = {"원가": 0, "현지법인_귀속원가": 0, "정상청구액": 0, "청구액": 0, "미청구": 0,
             "본사_손금": 0, "본사_손금불산입": 0, "정상가격_조정_익금산입": 0, "근로자_비과세": 0}
    비거주자있음 = False
    특례판정 = []
    미청구_특례_정상청구합 = 0      # 특례 대상인데 청구하지 않은 항목의 정상청구액 합계 — 국조법 제7조를 적용할 때의 익금산입액(두 결과 병기용)

    for i, it in enumerate(items):
        이름 = it.get("이름", f"항목{i+1}")
        급여 = it.get("급여", 0) or 0
        사회보험 = it.get("사회보험", 0) or 0
        체재비 = it.get("체재비", 0) or 0
        귀속 = it.get("귀속", "")
        공통비율 = it.get("공통비율", None)
        마크업 = it.get("마크업", 0.05) or 0.0
        청구액 = it.get("청구액", 0) or 0
        국외근로_개월 = it.get("국외근로_개월", 0) or 0
        국외근로_유형 = it.get("국외근로_유형", "일반") or "일반"
        거주자 = bool(it.get("거주자", True))
        if not 거주자:
            비거주자있음 = True

        # 입력 검증
        if 귀속 not in 귀속허용:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"항목 {i+1}({이름}): 귀속='{귀속}' 은(는) 지원하지 않음 — '본사'|'현지법인'|'공통'"],
                    "허용값": {"귀속": ["본사", "현지법인", "공통"]}}
        if not isinstance(급여, int) or 급여 < 0:
            return {"error": "입력 오류: 급여 — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
        if not isinstance(사회보험, int) or 사회보험 < 0:
            return {"error": "입력 오류: 사회보험 — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
        if not isinstance(체재비, int) or 체재비 < 0:
            return {"error": "입력 오류: 체재비 — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
        if not isinstance(마크업, (int, float)) or 마크업 < 0:
            return {"error": "입력 오류: 마크업 — 0 이상의 소수로 넣으세요(예: 5%면 0.05)"}
        if not isinstance(청구액, int) or 청구액 < 0:
            return {"error": "입력 오류: 청구액 — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
        if not isinstance(국외근로_개월, int) or not (0 <= 국외근로_개월 <= 12):
            return {"error": "입력 오류: 국외근로_개월은 0~12"}
        if 국외근로_유형 not in 유형허용:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"항목 {i+1}({이름}): 국외근로_유형='{국외근로_유형}' 은(는) 지원하지 않음 — '일반'|'건설·선박'"],
                    "허용값": {"국외근로_유형": ["일반", "건설·선박"]}}
        if 귀속 == "공통":
            if 공통비율 is None:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"항목 {i+1}({이름}): 공통 귀속인데 공통비율 없음"],
                        "허용값": {"공통비율": ["0~1 사이 소수"]}}
            try:
                공통비율_x = _x(공통비율)
            except Exception:
                return {"error": "입력 오류: 공통비율은 0~1"}
            if not (0 <= 공통비율_x <= 1):
                return {"error": "입력 오류: 공통비율은 0~1"}
        if not isinstance(거주자, bool):
            return {"error": "입력 오류: 거주자 — true 또는 false로 넣으세요"}
        완전자회사 = it.get("완전자회사", None)
        현지법인_지급인건비 = it.get("현지법인_지급인건비", None)
        내국법인_지급인건비 = it.get("내국법인_지급인건비", None)
        원천징수 = it.get("근로소득_원천징수", None)
        for _k, _v in (("완전자회사", 완전자회사), ("근로소득_원천징수", 원천징수)):
            if _v is not None and not isinstance(_v, bool):
                return {"error": f"입력 오류: {_k} — true 또는 false로 넣으세요"}
        for _k, _v in (("현지법인_지급인건비", 현지법인_지급인건비), ("내국법인_지급인건비", 내국법인_지급인건비)):
            if _v is not None and (not isinstance(_v, int) or isinstance(_v, bool) or _v < 0):
                return {"error": f"입력 오류: {_k} — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}

        # 원가
        원가 = 급여 + 사회보험 + 체재비
        # 현지법인 귀속원가
        if 귀속 == "현지법인":
            현지법인_귀속원가 = 원가
        elif 귀속 == "본사":
            현지법인_귀속원가 = 0
        else:  # 공통
            현지법인_귀속원가 = trunc_won(원가, 공통비율_x)
        # 정상청구액 = trunc(현지법인_귀속원가 × (1+마크업))
        정상청구액 = trunc_won(현지법인_귀속원가, _x(1 + 마크업)) if 현지법인_귀속원가 > 0 else 0
        미청구 = max(0, 정상청구액 - 청구액)

        # 본사 손금불산입·소득처분
        본사_손금불산입 = 0
        소득처분 = ""
        정상가격_조정_익금산입 = 0
        특례 = _파견인건비_특례(특례시대, sme_or_midsize, 완전자회사, 원천징수,
                               원가 if 내국법인_지급인건비 is None else 내국법인_지급인건비, 현지법인_지급인건비)
        if 현지법인_귀속원가 > 0 and 특례시대 != "없음":
            특례판정.append({"이름": 이름, **특례})
        if 청구액 == 0 and 현지법인_귀속원가 > 0 and 특례["적용"]:
            소득처분 = ""          # 법인세법 시행령 제19조제3호 괄호 — 손비에 포함(손금불산입하지 않음)
            미청구_특례_정상청구합 += 정상청구액
        elif 청구액 == 0 and 현지법인_귀속원가 > 0:
            본사_손금불산입 = 현지법인_귀속원가
            소득처분 = "기타소득(해외현지법인 귀속 — 시행령 제106조제1항제1호 라목)"
        elif 0 < 청구액 < 정상청구액:
            정상가격_조정_익금산입 = 정상청구액 - 청구액
            소득처분 = ""

        # 본사 손금
        본사_손금 = 원가 - 본사_손금불산입
        # 청구액 익금
        청구액_익금 = 청구액
        # 근로자 비과세
        if 거주자:
            개월 = min(국외근로_개월, 12)
            근로자_비과세 = 개월 * 월별비과세.get(국외근로_유형, 1_000_000)
        else:
            근로자_비과세 = 0

        항목 = {
            "이름": 이름,
            "원가": 원가,
            "현지법인_귀속원가": 현지법인_귀속원가,
            "정상청구액": 정상청구액,
            "청구액": 청구액_익금,
            "청구액_익금": 청구액_익금,
            "미청구": 미청구,
            "본사_손금": 본사_손금,
            "본사_손금불산입": 본사_손금불산입,
            "소득처분": 소득처분,
            "정상가격_조정_익금산입": 정상가격_조정_익금산입,
            "근로자_비과세": 근로자_비과세,
            "파견인건비_손비특례": bool(특례["적용"]) if 현지법인_귀속원가 > 0 else False,
        }
        항목목록.append(항목)
        for k in 합계:
            합계[k] += 항목[k]

    판단 = []
    if any(it.get("소득처분", "") for it in 항목목록):
        판단.append({"항목": "소득처분", "결론": "청구액 0 & 현지법인 귀속원가 있음 → 기타소득(해외현지법인 귀속, 시행령 제106조제1항제1호 라목)",
                     "근거": "법인세법 시행령 제106조제1항제1호 라목"})
    if any(it.get("정상가격_조정_익금산입", 0) > 0 for it in 항목목록):
        판단.append({"항목": "정상가격 조정", "결론": "청구액 < 정상청구액 → 국조법 제7조 정상가격 조정 익금산입",
                     "근거": _국조_정상가격_조문(year)})
    if any(it.get("근로자_비과세", 0) > 0 for it in 항목목록):
        판단.append({"항목": "국외근로 비과세", "결론": f"거주자 국외근로 월 100만원(건설·선박 {_건설선박 // 10_000}만원 — 2023년까지 300만원, 2024년부터 500만원) 비과세 — 소득세법 시행령 제16조제1항제1호",
                     "근거": "소득세법 제12조제3호거목, 시행령 제16조제1항제1호"})
    if 비거주자있음:
        판단.append({"항목": "비거주자", "결론": "비거주자 국외근로 비과세 적용 안 됨 — 소득세법 시행령 제16조제1항제1호",
                     "근거": "소득세법 제12조제3호거목, 시행령 제16조제1항제1호"})
    판단.append({"항목": "본사 인건비", "결론": "파견 인건비는 법인세법 제19조 손금 — 현지법인 귀속분은 정상가격 청구 시 손금",
                 "근거": "법인세법 제15조(익금)·제19조(손금), 서면-2017-법인-3468"})
    주의 = []
    for t in 특례판정:
        판단.append({"항목": f"파견 인건비 손비 특례({t['이름']})", "결론": t["결론"], "근거": t["근거"]})
        주의 += [m for m in t["주의"] if m not in 주의]
    if any(t["적용"] for t in 특례판정):
        주의.append("쟁점 — 시행령 제19조제3호 특례 대상 인건비를 현지법인에 청구하지 않은 경우 국제조세조정에 관한 법률 제7조 정상가격 조정을 하는지, "
                    "100분의 50 판정을 사람별로 하는지 파견 인건비 전체로 하는지. 검색: 국세법령정보시스템 해석·판례·심판(검색어 '해외현지법인 파견 임직원 인건비 시행령 제19조 제3호 정상가격', "
                    "'해외현지법인 파견직원 인건비 손금 국제조세조정에 관한 법률 제7조 미청구', 2026-11-15) — 직접 답한 것 없음(조심 2024서3382는 파견직원이 내국법인 업무를 했다는 사실 판단으로 끝남). "
                    "근거 없음 — 확정하려면 서면질의 또는 전문가 의견 필요. 도구는 일부 청구(0 < 청구액 < 정상청구액)분의 정상가격 조정은 종전대로 계산하고, "
                    "미청구분은 조정하지 않은 값을 결과로 두되 제7조를 적용할 때의 익금산입액"
                    + (f" {미청구_특례_정상청구합:,}원(정상청구액 합계)" if 미청구_특례_정상청구합 else "")
                    + "을 함께 보여 줌(항목별 50% 판정)")
    if 특례판정 and year == 2023:
        주의.append("2023년에 개시한 사업연도라도 2024.2.29.이 그 사업연도에 들어 있으면 2024.2.29. 개정 시행령 제19조제3호(모든 내국법인, 원천징수 요건)를 적용함"
                    "(대통령령 제34266호 부칙 제5조 '시행일이 속하는 사업연도부터') — 그런 경우 year=2024로 넣어 계산")
    if 특례판정 and 특례시대 != "없음":
        주의.append("50퍼센트 판정은 항목(임직원)별로 '내국법인 지급 인건비 < 해외출자법인 지급 인건비'(합계의 50% 미만)로 봄. "
                    "내국법인_지급인건비를 넣지 않으면 급여+사회보험+체재비, 현지법인에 청구해 돌려받은 금액은 해외출자법인 지급분에 넣지 않음")

    근거 = f"법인세법 제15조·제19조, 시행령 제106조제1항제1호 라목, {_국조_정상가격_조문(year)}, 소득세법 제12조제3호거목·시행령 제16조제1항제1호"
    if 특례시대 != "없음":
        근거 += ", 법인세법 시행령 제19조제3호(" + ("대통령령 제30396호 2020.2.11. 개정, 부칙 제2조" if 특례시대 == "중소중견"
                                                 else "대통령령 제34266호 2024.2.29. 개정, 부칙 제5조") + ")"
    return {
        "결과": {"합계": 합계, "항목별": 항목목록,
               **({"미청구_특례분_정상가격조정_적용시_익금산입": 미청구_특례_정상청구합} if 미청구_특례_정상청구합 else {})},
        "판단": 판단,
        "근거": 근거,
        **({"주의": 주의} if 주의 else {}),
    }


def _파견인건비_특례_시대(year: int) -> str:
    """법인세법 시행령 제19조제3호 괄호(해외현지법인 파견 임직원 인건비) 연도표 — 사업연도 개시연도 기준.
    2019 이전: 규정 없음(2019.9.16.·2016.11.29. 시행본 '3. 인건비'만).
    2020~2023: 중소기업·중견기업만, 원천징수 요건 없음(대통령령 제30396호 2020.2.11. 신설, 부칙 제2조 2020.1.1. 이후 개시 사업연도분).
      2023.12.21. 시행본 제19조제3호 문언(중소·중견기업, 100분의 100 직접·간접 출자 해외현지법인, 내국법인 지급분이 합계의 100분의 50 미만)도 같음(법제처 2026-11-15 대조).
    2024~: 모든 내국법인, 소득세법 제127조제1항 근로소득세 원천징수 요건(대통령령 제34266호 2024.2.29. 개정,
      부칙 제5조 '이 영 시행일(2024.2.29.)이 속하는 사업연도부터')."""
    if year <= 2019:
        return "없음"
    return "중소중견" if year <= 2023 else "원천징수"


def _파견인건비_특례(시대, sme, 완전자회사, 원천징수, 내국지급, 현지지급) -> dict:
    """항목 하나의 시행령 제19조제3호 괄호 판정. 반환 {적용, 결론, 근거, 주의}."""
    근거 = ("법인세법 시행령 제19조제3호(2020.2.11. 개정, 중소·중견기업 한정)" if 시대 == "중소중견"
            else "법인세법 시행령 제19조제3호(2024.2.29. 개정, 소득세법 제127조제1항 원천징수 요건)")
    out = {"적용": False, "결론": "", "근거": 근거, "주의": []}
    if 시대 == "없음":
        return out
    미입력, 불충족 = [], []
    if 완전자회사 is None:
        미입력.append("완전자회사(발행주식총수·출자지분 100% 직접·간접 출자 여부)")
    elif not 완전자회사:
        불충족.append("100% 직접·간접 출자 해외현지법인이 아님")
    if 시대 == "중소중견":
        if sme is None:
            미입력.append("sme_or_midsize(조세특례제한법 시행령상 중소기업·중견기업 여부)")
        elif not sme:
            불충족.append("중소기업·중견기업이 아님(2023 사업연도까지는 중소·중견만)")
    else:
        if 원천징수 is None:
            미입력.append("근로소득_원천징수(소득세법 제127조제1항 근로소득세 원천징수 여부)")
        elif not 원천징수:
            불충족.append("근로소득세가 원천징수되지 않음")
    if 현지지급 is None:
        미입력.append("현지법인_지급인건비(해외출자법인이 그 임직원에게 지급한 인건비)")
    elif not (내국지급 < 현지지급):          # 내국 < (내국+현지) × 50%  ⇔  내국 < 현지
        불충족.append(f"내국법인 지급 인건비 {내국지급:,}원이 합계 {내국지급 + 현지지급:,}원의 50% 미만이 아님")
    if 불충족:
        out["결론"] = "특례 미적용 — " + "; ".join(불충족)
    elif 미입력:
        out["결론"] = "특례 판정 못 함(미적용으로 계산) — 입력 필요: " + ", ".join(미입력)
        out["주의"].append("해외현지법인 파견 인건비 손비 특례(" + 근거 + ") 판정에 필요한 입력이 없어 특례 없이 계산함 — " + ", ".join(미입력))
    else:
        out["적용"] = True
        out["결론"] = (f"특례 적용 — 100% 출자 해외현지법인 파견, 내국법인 지급 인건비 {내국지급:,}원 < 합계 {내국지급 + 현지지급:,}원의 50%"
                      + ("" if 시대 == "중소중견" else ", 근로소득세 원천징수") + " → 내국법인 손비(현지법인 귀속분 손금불산입 안 함)")
    return out


# ── 도구 3: 외감·외부세무조정·국제거래 자료 제출 의무 판정 ─────────────────────────────
# SPEC_foreign_sub_tools_1110 §3. 근거: 외감법 제4조·시행령 제5조, 법인세법 제60조제9항·시행령 제97조의2,
# 국조법 제16조·시행령 제34조·제36조, 제58조.


def corporate_filing_obligations(args: dict):
    """외감·외부세무조정·국제거래 자료 제출 의무 판정.

    입력(dict): year(2016~2027), corp_type:'주식회사'|'유한회사'(기본 주식회사),
      revenue(당기 수입금액), revenue_prev(직전), assets, liabilities, employees,
      members(유한회사 사원 수, 선택), established_on(YYYY-MM-DD 선택), listed(주권상장법인 여부),
      ※ 외부감사 판정의 assets·liabilities·employees는 직전 사업연도 말, 매출액은 revenue_prev(직전 사업연도).
      foreign_subsidiary(bool, 지분 10%↑), foreign_branch(bool),
      tax_incentive(bool), reserve_balance(원 기본0), assessed(bool),
      merger_within_3y(bool), foreign_direct_investment(bool),
      related_goods·related_services·related_intangibles(국외특수관계인 거래 합계, 원 기본0),
      party_max_goods·party_max_services·party_max_intangibles(국외특수관계인별 최대, 기본0),
      third_party_goods·third_party_services·third_party_intangibles(국외특수관계 없는 자와의 국제거래 금액, 기본0 —
        정상가격 산출방법 신고서 면제 가목의 '국제거래' 전체 금액에만 더함: 사전-2022-법규국조-0527).
    반환: {"결과": {외부감사:{대상,충족조건:...}, 외부세무조정:{대상,사유:[...]},
                     국제거래명세서, 요약손익계산서, 정상가격산출방법신고서,
                     국제거래정보통합보고서, 해외직접투자명세:{대상,기한}},
           "판단": [...], "근거": "..."} 또는 {"error": ..., "허용값": ...}.
    """
    year = args.get("year", 0)
    corp_type = args.get("corp_type", "주식회사") or "주식회사"
    if corp_type not in ("주식회사", "유한회사"):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"corp_type='{corp_type}' 은(는) 지원하지 않음 — '주식회사'|'유한회사'"],
                "허용값": {"corp_type": ["주식회사", "유한회사"]}}
    revenue = args.get("revenue", 0) or 0
    revenue_prev = args.get("revenue_prev", 0) or 0
    assets = args.get("assets", 0) or 0
    liabilities = args.get("liabilities", 0) or 0
    employees = args.get("employees", 0) or 0
    members = args.get("members", None)
    established_on = args.get("established_on", None)
    foreign_subsidiary = bool(args.get("foreign_subsidiary", False))
    foreign_branch = bool(args.get("foreign_branch", False))
    tax_incentive = bool(args.get("tax_incentive", False))
    reserve_balance = args.get("reserve_balance", 0) or 0
    assessed = bool(args.get("assessed", False))
    merger_within_3y = bool(args.get("merger_within_3y", False))
    foreign_direct_investment = bool(args.get("foreign_direct_investment", False))
    관련물품 = args.get("related_goods", 0) or 0
    관련용역 = args.get("related_services", 0) or 0
    관련무형 = args.get("related_intangibles", 0) or 0
    상대최대물품 = args.get("party_max_goods", 0) or 0
    상대최대용역 = args.get("party_max_services", 0) or 0
    상대최대무형 = args.get("party_max_intangibles", 0) or 0
    제3자물품 = args.get("third_party_goods", 0) or 0
    제3자용역 = args.get("third_party_services", 0) or 0
    제3자무형 = args.get("third_party_intangibles", 0) or 0

    # 2027: 외부감사법 시행령 제5조, 법인세법 제60조⑨·시행령 제97조의2, 국조법 제16조·제58조·시행령 제34조·제36조가 2027.1.1. 기준 시행본에서 그대로(대조일 2026-12-24)
    if not isinstance(year, int) or isinstance(year, bool) or year < 2016 or year > 2027:
        return {"error": "입력 오류: year은 2016~2027"}
    from .calc_deadline import add_months
    from .date_basis import fiscal_year, corp_filing_due, month_end_plus
    fs, fe, fy_given = fiscal_year(year, args.get("fy_start"), args.get("fy_end"))
    if corp_type not in ("주식회사", "유한회사"):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"corp_type='{corp_type}' 은(는) 지원하지 않음 — '주식회사'|'유한회사'"],
                "허용값": {"corp_type": ["주식회사", "유한회사"]}}
    if not isinstance(revenue, int) or revenue < 0:
        return {"error": "입력 오류: revenue — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(revenue_prev, int) or revenue_prev < 0:
        return {"error": "입력 오류: revenue_prev — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(assets, int) or assets < 0:
        return {"error": "입력 오류: assets — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(liabilities, int) or liabilities < 0:
        return {"error": "입력 오류: liabilities — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(employees, int) or employees < 0:
        return {"error": "입력 오류: employees — 0 이상의 정수로 넣으세요(예: 12)"}
    if members is not None and (not isinstance(members, int) or members < 0):
        return {"error": "입력 오류: members — 0 이상의 정수로 넣으세요(예: 12)"}
    if established_on is not None:
        try:
            if not isinstance(established_on, str) or len(established_on) != 10:
                raise ValueError
            _est = date.fromisoformat(established_on)
        except ValueError:
            return {"error": "입력 오류: established_on — YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)"}
        # 최초 사업연도는 설립등기일에 시작(법인세법 시행령 제4조제1항제1호) — 설립일이 그 사업연도 종료일보다 뒤면 그 사업연도가 있을 수 없음(0.59.1)
        if _est > fe:
            return {"error": f"입력 오류: established_on={established_on} — 설립일이 사업연도 종료일({fe.isoformat()}, year={year})보다 뒤. "
                             "설립 전 사업연도는 없음(법인세법 시행령 제4조제1항) — year·fy_end 또는 설립일을 확인하세요"}
    if not isinstance(reserve_balance, int) or reserve_balance < 0:
        return {"error": "입력 오류: reserve_balance — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(관련물품, int) or 관련물품 < 0:
        return {"error": "입력 오류: related_goods — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(관련용역, int) or 관련용역 < 0:
        return {"error": "입력 오류: related_services — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(관련무형, int) or 관련무형 < 0:
        return {"error": "입력 오류: related_intangibles — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(상대최대물품, int) or 상대최대물품 < 0:
        return {"error": "입력 오류: party_max_goods — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(상대최대용역, int) or 상대최대용역 < 0:
        return {"error": "입력 오류: party_max_services — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(상대최대무형, int) or 상대최대무형 < 0:
        return {"error": "입력 오류: party_max_intangibles — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    for _nm, _v in (("third_party_goods", 제3자물품), ("third_party_services", 제3자용역), ("third_party_intangibles", 제3자무형)):
        if isinstance(_v, bool) or not isinstance(_v, int) or _v < 0:
            return {"error": f"입력 오류: {_nm} — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}

    # ── 외부감사 ───────────────────────────────────────────────────────────
    # 판정 값은 모두 '직전 사업연도' 기준(자산·부채·종업원은 직전 사업연도 말, 매출액은 직전 사업연도) — assets·liabilities·employees·revenue_prev.
    # 2019.10.31. 이전 개시 사업연도(12월 결산 2019년까지): 구 「주식회사의 외부감사에 관한 법률 시행령」 제2조① —
    #   자산 120억 이상 / 주권상장법인 / 부채 70억 + 자산 70억 이상 / 종업원 300명 + 자산 70억 이상. 주식회사만.
    #   (대통령령 제29269호 부칙 제2조: 2019.11.1. 전 개시 사업연도는 종전 제2조① — 1호 가목 회사(종전·신기준 모두 해당)는 2018.11.1.이 속하는 사업연도부터
    #    신기준이지만 신·구 모두 대상이라 결과 같음, 1호 나목·2호 회사는 2019.11.1. 이후 시작 사업연도부터 신기준)
    # 2019.11.1. 이후 개시 사업연도(12월 결산 2020년부터): 「주식회사 등의 외부감사에 관한 법률 시행령」 제5조 —
    #   자산 500억 또는 매출 500억 이상 / 4개(자산 120억·부채 70억·매출 100억·종업원 100명) 중 2개 이상, 유한회사는 사원 50명을 더한 5개 중 3개 이상.
    listed = bool(args.get("listed", False))
    매출 = revenue_prev
    충족조건 = []
    구기준 = fs < date(2019, 11, 1)          # 대통령령 제29269호 부칙 제2조(코드 근거): 신기준은 2019.11.1. 이후 시작하는 사업연도부터
    if 구기준:
        if corp_type == "주식회사":
            if assets >= 12_000_000_000: 충족조건.append("직전 사업연도 말 자산 120억 원 이상")
            if listed: 충족조건.append("주권상장법인")
            if liabilities >= 7_000_000_000 and assets >= 7_000_000_000: 충족조건.append("직전 사업연도 말 부채 70억 원 이상 + 자산 70억 원 이상")
            if employees >= 300 and assets >= 7_000_000_000: 충족조건.append("직전 사업연도 말 종업원 300명 이상 + 자산 70억 원 이상")
        외감대상 = bool(충족조건)
    else:
        요건수 = 0
        자산500억 = assets >= 50_000_000_000
        매출500억 = 매출 >= 50_000_000_000
        if listed: 충족조건.append("주권상장법인")
        if 자산500억: 충족조건.append("직전 사업연도 말 자산 500억 원 이상")
        if 매출500억: 충족조건.append("직전 사업연도 매출액 500억 원 이상")
        for ok_, 문구 in ((assets >= 12_000_000_000, "직전 사업연도 말 자산 120억 원 이상"), (liabilities >= 7_000_000_000, "직전 사업연도 말 부채 70억 원 이상"),
                         (매출 >= 10_000_000_000, "직전 사업연도 매출액 100억 원 이상"), (employees >= 100, "직전 사업연도 말 종업원 100명 이상")):
            if ok_:
                요건수 += 1
                if not ((문구.endswith("120억 원 이상") and 자산500억) or (문구.endswith("100억 원 이상") and 매출500억)): 충족조건.append(문구)
        if corp_type == "유한회사" and members is not None and members >= 50:
            요건수 += 1; 충족조건.append("직전 사업연도 말 사원 50명 이상")
        외감대상 = listed or 자산500억 or 매출500억 or 요건수 >= (2 if corp_type == "주식회사" else 3)
    외감근거 = ("구 주식회사의 외부감사에 관한 법률 제2조·시행령 제2조①(2019.10.31. 이전 개시 사업연도, 대통령령 제29269호 부칙 제2조)" if 구기준
               else "주식회사 등의 외부감사에 관한 법률 제4조·시행령 제5조")

    외부감사 = {"대상": 외감대상, "충족조건": 충족조건 if 외감대상 else []}

    # ── 외부세무조정 (법인세법 제60조제9항·시행령 제97조의2 제1항) ────────────
    세무조정사유 = []
    # 1호: 직전 수입 70억↑ 또는 외감 대상
    if revenue_prev >= 7_000_000_000 or 외감대상:
        세무조정사유.append("제1호 직전 사업연도 수입금액 70억 원 이상(또는 외부감사 대상)")
    # 2호: 직전 사업연도 수입 3억↑ + 조특 특례(영 제97조의2①2호 — 20161231·20261111 시행본 모두 '직전 사업연도의 수입금액')
    if revenue_prev >= 300_000_000 and tax_incentive:
        세무조정사유.append("제2호 직전 사업연도 수입금액 3억 원 이상 + 조세특례 적용")
    # 3호: 직전 사업연도 수입 3억↑ + 준비금 잔액 3억↑
    if revenue_prev >= 300_000_000 and reserve_balance >= 300_000_000:
        세무조정사유.append("제3호 직전 사업연도 수입금액 3억 원 이상 + 준비금 잔액 3억 원 이상")
    # 4호: 설립 2년 이내 + 당기 수입 3억↑ (법인세법 시행령 제97조의2 제1항4호)
    if established_on is not None:
        if fe <= add_months(date.fromisoformat(established_on), 24) and revenue >= 300_000_000:
            세무조정사유.append("제4호 설립 2년 이내 사업연도 + 당기 수입금액 3억 원 이상")
    # 5호: 결정·경정
    if assessed:
        세무조정사유.append("제5호 법인세 결정·경정")
    # 6호: 3년 내 합병·분할
    if merger_within_3y:
        세무조정사유.append("제6호 3년 내 합병·분할")
    # 7호: 국외사업장·외국자회사
    if foreign_subsidiary or foreign_branch:
        사유 = "제7호"
        if foreign_subsidiary:
            사유 += " 외국자회사(지분 10% 이상)"
        if foreign_branch:
            사유 += " 국외사업장"
        세무조정사유.append(사유)

    외부세무조정 = {"대상": bool(세무조정사유), "사유": 세무조정사유}

    # ── 국제거래 자료(연도별) ───────────────────────────────────────────────
    # 2023.1.1. 이후 개시 과세연도(영 제36조, 대통령령 제33272호 부칙 제2조): 국제거래명세서 면제(재화 5억·용역 1억·무형 1억 모두 이하) 신설,
    #   요약손익계산서·정상가격 산출방법 신고서 면제 요건에 무형자산 기준 추가.
    # 2022년까지: 국제거래명세서는 국외특수관계인과 국제거래가 있으면 제출(면제 금액 기준 없음 — 구 법 제11조①, 2021·2022년 영 제36조),
    #   요약손익계산서는 재화 10억·용역 2억 이하면 생략(구 시행규칙 제6조② → 2021년 영 제36조1호), 정상가격 신고서는 재화·용역 기준만(구 영 제7조① → 영 제36조2호).
    국제거래합계 = 관련물품 + 관련용역 + 관련무형
    무형포함 = year >= 2023
    if 무형포함:
        국제거래명세서 = (관련물품 > 500_000_000) or (관련용역 > 100_000_000) or (관련무형 > 100_000_000)
    else:
        국제거래명세서 = 국제거래합계 > 0
    요약손익 = (관련물품 > 1_000_000_000 or 관련용역 > 200_000_000 or (무형포함 and 관련무형 > 200_000_000))
    # 정상가격 산출방법 신고서 면제 가목(전체 50억·10억, 2023년부터 무형 10억)은 '해당 사업연도의 국제거래' 전체 금액 —
    #   국외특수관계 없는 자와의 국제거래도 들어감(사전-2022-법규국조-0527, 2022.5.27. — 2021·2022년 영 제36조제2호가목에 대한 회신).
    #   문언: 구 영 제7조①1호(2016.2.5.·2020.2.11. 시행본) "전체 재화거래 금액의 합계", 영 제36조2호가목(2021.2.17.), 제3호가목(2023.2.28.~) "해당 사업연도의 국제거래".
    #   나목(국외특수관계인별)·요약손익계산서·국제거래명세서 면제는 '국외특수관계인과의' 거래라 더하지 않음.
    전체물품, 전체용역, 전체무형 = 관련물품 + 제3자물품, 관련용역 + 제3자용역, 관련무형 + 제3자무형
    전체모두이하 = (전체물품 <= 5_000_000_000 and 전체용역 <= 1_000_000_000 and (not 무형포함 or 전체무형 <= 1_000_000_000))
    상대모두이하 = (상대최대물품 <= 1_000_000_000 and 상대최대용역 <= 200_000_000 and (not 무형포함 or 상대최대무형 <= 200_000_000))
    정상가격신고서 = 국제거래합계 > 0 and not 전체모두이하 and not 상대모두이하
    if year >= 2021:
        국조근거 = "국제조세조정에 관한 법률 제16조·시행령 제34조·제36조" + ("(2023.1.1. 이후 개시 과세연도, 대통령령 제33272호 부칙 제2조)" if 무형포함 else "(2022년까지 — 재화·용역 기준만, 국제거래명세서 면제 없음)")
    else:
        국조근거 = "구 국제조세조정에 관한 법률 제11조, 구 시행령 제7조①·제21조의2(2020년은 제21조의3), 구 시행규칙 제6조②(2020.12.22. 전부개정 전)"

    # ── 국제거래정보통합보고서: 매출 1,000억 초과 & 국외특수관계인 거래 500억 초과(구 영 제21조의2 → 영 제34조, 금액 같음) ─────────
    통합보고서 = revenue > 100_000_000_000 and 국제거래합계 > 50_000_000_000

    # ── 해외현지법인 명세서등 ─────────────────────────────────────────────
    # 2019 사업연도까지: 법인세 신고기한(구 법인세법 제121조의2① — 12월 결산 다음 해 3.31.)
    # 2020 사업연도부터: 사업연도 종료일이 속하는 달의 말일부터 6개월(국조법 제58조① — 2021.1.1. 시행, 법률 제17651호 부칙 제17조:
    #   시행 전에 개시한 사업연도분도 종전 제출기한이 지나지 않았으면 적용 → 2020 사업연도분부터 6.30.)
    #   비역년 사업연도는 종전 기한(법인세 신고기한 = 종료일이 속하는 달의 말일부터 3개월)이 2021.1.1. 현재 지나지 않았는지로 나눈다(부칙 제17조·제28조).
    해외직접 = {"대상": foreign_direct_investment}
    종전기한 = corp_filing_due(fe)
    해외_6개월 = fs >= date(2021, 1, 1) or 종전기한 >= date(2021, 1, 1)
    # 기한이 토·일·공휴일이면 그 다음 날(국세기본법 제5조제1항). 경과규정 판정(해외_6개월)은 이월 전 날짜로 한다
    _국조기한 = month_end_plus(fe, 6) if 해외_6개월 else 종전기한
    _국조적용, _국조알림, _국조표밖 = _DLN.due_with_notes(_국조기한)
    해외직접["기한"] = _국조적용.isoformat() if foreign_direct_investment else None
    if foreign_direct_investment:
        해외직접["기한(이월 전)"] = _국조기한.isoformat()
    해외근거 = ("국제조세조정에 관한 법률 제58조①(사업연도 종료일이 속하는 달의 말일부터 6개월)" + ("" if fs >= date(2021, 1, 1) else ", 법률 제17651호 부칙 제17조(종전 기한이 2021.1.1. 현재 지나지 않은 분)") if 해외_6개월
               else "구 법인세법 제121조의2①(법인세 신고기한까지), 법률 제17651호 부칙 제28조(2021.1.1. 전에 종전 기한이 지난 분)")

    결과 = {
        "외부감사": 외부감사,
        "외부세무조정": 외부세무조정,
        "국제거래명세서": 국제거래명세서,
        "요약손익계산서": 요약손익,
        "정상가격산출방법신고서": 정상가격신고서,
        "국제거래정보통합보고서": 통합보고서,
        "해외직접투자명세": 해외직접,
    }

    판단 = []
    if 외부감사["대상"]:
        판단.append({"항목": "외부감사", "결론": f"외부감사 대상 — 충족조건: {', '.join(외부감사['충족조건'])}", "근거": 외감근거})
    else:
        판단.append({"항목": "외부감사", "결론": "외부감사 대상 아님" + (" — 유한회사는 2019.11.1. 이후 시작 사업연도부터 대상" if 구기준 and corp_type == "유한회사" else ""),
                     "근거": 외감근거})
    if 외부세무조정["대상"]:
        판단.append({"항목": "외부세무조정", "결론": f"외부세무조정 대상 — 사유: {', '.join(외부세무조정['사유'])}",
                     "근거": "법인세법 제60조제9항·시행령 제97조의2 제1항"})
    else:
        판단.append({"항목": "외부세무조정", "결론": "외부세무조정 대상 아님", "근거": "법인세법 제60조제9항·시행령 제97조의2 제1항"})
    # ── 통합·개별기업보고서 제출자와 국제거래명세서 등의 관계(12월 결산 사업연도 기준) ─────────
    # ~2018: 구 법 제11조① — 국제거래명세서를 내고 통합보고서는 추가 제출(갈음 단서 없음, 2016·2019.1.1. 시행본 대조)
    # 2020.1.1. 이후 개시 사업연도: 구 법 제11조① 단서(통합·개별기업보고서 제출로 국제거래명세서 제출을 갈음할 수 있음) —
    #   법률 제16843호(2019.12.31., 2020.1.1. 시행) 부칙 제2조 "이 법 시행 이후 개시하는 과세연도분부터"(2019.1.1.·2020.1.1. 시행본 제11조, 부칙 대조 2026-11-15).
    #   따라서 2019.12.31. 이전 개시 사업연도분에는 갈음 단서가 없음
    # 2020~2023: 법 제16조② 괄호 "통합기업보고서 및 개별기업보고서를 제출하여야 하는 납세의무자는 제외"(법률 제17651호, 부칙: 종전 국제거래명세서 기한이
    #   지나지 않았으면 2021.1.1. 전 개시 사업연도에도 적용 → 12월 결산 2020 사업연도분부터)
    # 2024~: 괄호 삭제(법률 제19928호, 부칙: 2024.1.1. 전 개시 사업연도분은 종전 규정) → 함께 제출
    if 통합보고서 and (국제거래명세서 or 요약손익 or 정상가격신고서):
        if 해외_6개월 and year <= 2023:      # 법률 제17651호 부칙 제5조②: 종전 국제거래명세서 기한(=종전기한)이 2021.1.1. 현재 지나지 않은 분부터
            결과["통합보고서_제출자_제외"] = True
            판단.append({"항목": "통합·개별기업보고서 제출자", "결론": "통합·개별기업보고서 제출 대상이라 국제거래명세서·요약손익계산서·정상가격 산출방법 신고서 제출 대상에서 제외(법 제16조② 괄호)",
                         "근거": "국제조세조정에 관한 법률 제16조②(법률 제17651호, 2021.1.1. 시행 — 부칙에 따라 12월 결산 2020 사업연도분부터), 2023.12.31. 개정 전"})
            국제거래명세서 = 요약손익 = 정상가격신고서 = False
            결과.update({"국제거래명세서": False, "요약손익계산서": False, "정상가격산출방법신고서": False})
        elif year >= 2024:
            판단.append({"항목": "통합·개별기업보고서 제출자", "결론": "통합·개별기업보고서와 별도로 국제거래명세서 등도 제출해야 함 — 2023.12.31. 개정으로 제출자 제외 괄호 삭제",
                         "근거": "국제조세조정에 관한 법률 제16조②(법률 제19928호, 2024.1.1. 시행 — 부칙: 시행 전 개시 사업연도분은 종전 규정)"})
        elif fs >= date(2020, 1, 1):
            결과["국제거래명세서_갈음_가능"] = True
            판단.append({"항목": "통합·개별기업보고서 제출자", "결론": "통합·개별기업보고서를 제출하면 국제거래명세서 제출을 갈음할 수 있음(선택) — 갈음하지 않으면 국제거래명세서도 제출",
                         "근거": "구 국제조세조정에 관한 법률 제11조① 단서(법률 제16843호, 2020.1.1. 시행 — 부칙 제2조: 시행 이후 개시하는 과세연도분부터)"})
        else:
            판단.append({"항목": "통합·개별기업보고서 제출자", "결론": "국제거래명세서를 내고 국제거래정보통합보고서를 추가로 제출(갈음 규정 없음 — 갈음 단서는 2020.1.1. 이후 개시 과세연도분부터)",
                         "근거": "구 국제조세조정에 관한 법률 제11조①(2019.1.1. 시행본), 법률 제16843호 부칙 제2조"})
    if 국제거래명세서 or 요약손익 or 정상가격신고서:
        # 법률 제17651호 부칙 제5조①·제23조①: 2021.1.1. 전 개시 사업연도도 종전 기한(법인세 신고기한)이 2021.1.1. 현재 지나지 않았으면 6개월
        결과["제출기한"] = (f"{_국조적용.isoformat()}(사업연도 종료일이 속하는 달의 말일부터 6개월)" if 해외_6개월
                       else f"{_국조적용.isoformat()}(법인세 신고기한)")
        결과["제출기한(이월 전)"] = _국조기한.isoformat()
    if 국제거래명세서:
        판단.append({"항목": "국제거래명세서", "결론": ("국제거래명세서 제출 대상 — 국외특수관계인 거래 재화 5억·용역 1억·무형자산 1억 중 하나 초과(영 제36조 1호)" if 무형포함
                                                    else "국제거래명세서 제출 대상 — 국외특수관계인과 국제거래가 있음(금액 기준 면제는 2023.1.1. 이후 개시 과세연도부터)")
                                                   + f" — 기한 {결과['제출기한']}",
                     "근거": 국조근거 + (", 법률 제17651호 부칙 제5조①(종전 기한이 2021.1.1. 현재 지나지 않은 분도 6개월)" if 해외_6개월 and fs < date(2021, 1, 1) else "")})
    elif 국제거래합계 > 0 and not 결과.get("통합보고서_제출자_제외"):
        판단.append({"항목": "국제거래명세서", "결론": "국제거래명세서 제출 면제 — 재화 5억·용역 1억·무형자산 1억 모두 이하(영 제36조 1호)", "근거": 국조근거})
    if 요약손익:
        판단.append({"항목": "요약손익계산서", "결론": ("요약손익계산서 제출 대상 — 국외특수관계인 거래 재화 10억·용역 2억" + ("·무형자산 2억" if 무형포함 else "")
                                                    + " 중 하나 초과(해외현지법인 명세서·재무상황표를 제출하면 면제)"), "근거": 국조근거})
    if 정상가격신고서:
        판단.append({"항목": "정상가격산출방법신고서", "결론": ("정상가격 산출방법 신고서 제출 대상 — 전체 재화 50억·용역 10억" + ("·무형자산 10억" if 무형포함 else "")
                                                        + " 이하도 아니고 국외특수관계인별 재화 10억·용역 2억" + ("·무형자산 2억" if 무형포함 else "") + " 이하도 아님"),
                     "근거": 국조근거})
    if 제3자물품 or 제3자용역 or 제3자무형:
        결과["정상가격신고서_가목_전체금액"] = {"재화": 전체물품, "용역": 전체용역, **({"무형자산": 전체무형} if 무형포함 else {})}
        판단.append({"항목": "정상가격산출방법신고서 가목 금액",
                   "결론": (f"국제거래 전체 금액(국외특수관계인 + 국외특수관계 없는 자) 재화 {전체물품:,}원·용역 {전체용역:,}원" + (f"·무형자산 {전체무형:,}원" if 무형포함 else "")
                          + " — 재화 50억·용역 10억" + ("·무형자산 10억" if 무형포함 else "") + (" 모두 이하" if 전체모두이하 else " 중 하나 초과")
                          + ("" if 무형포함 or not 제3자무형 else ". 2022년까지는 무형자산 금액 기준이 없어 third_party_intangibles는 쓰지 않음")),
                   "근거": "사전-2022-법규국조-0527(2022.5.27. — 영 제36조제2호가목의 '국제거래'에는 국외특수관계 없는 자와의 국제거래도 포함), " + 국조근거})
    if not 무형포함 and 관련무형 > 0:
        판단.append({"항목": "무형자산 거래", "결론": "2022년까지는 요약손익계산서·정상가격 산출방법 신고서 면제 요건에 무형자산 금액 기준이 없음 — 재화·용역 금액만으로 판정",
                     "근거": 국조근거})
    if 통합보고서:
        판단.append({"항목": "국제거래정보통합보고서", "결론": "국제거래정보 통합보고서 제출 대상 — 매출 1,000억↑ & 국외특수관계인 거래 500억↑",
                     "근거": "국제조세조정에 관한 법률 제16조·시행령 제34조" if year >= 2021 else "구 국제조세조정에 관한 법률 제11조②, 구 시행령 제21조의2(2020년 제21조의3)"})
    if 해외직접["대상"]:
        판단.append({"항목": "해외직접투자명세", "결론": f"해외현지법인 명세서등 제출 대상 — 기한: {해외직접['기한']}" + ("" if fy_given else "(12월 결산 기준)"), "근거": 해외근거})

    주의 = []
    if (foreign_direct_investment or 결과.get("제출기한")) and _국조알림:
        주의.append(_국조알림)
    if (foreign_direct_investment or 결과.get("제출기한")) and _국조표밖:
        주의.append(_국조표밖)
    if not fy_given and year in (2019, 2020):
        주의.append(f"사업연도를 역년({year}.1.1.~{year}.12.31.)으로 보고 판정 — 사업연도가 역년과 다르면 fy_start·fy_end를 넣는다"
                  "(외부감사 신기준은 2019.11.1. 이후 시작 사업연도, 국제거래명세서·해외현지법인 자료 6개월 기한은 종전 기한이 2021.1.1. 현재 지나지 않은 분부터)")
    근거 = (외감근거 + ", 법인세법 제60조제9항·시행령 제97조의2 제1항, " + 국조근거 + ", " + 해외근거)
    out = {
        "결과": 결과,
        "판단": 판단,
        "근거": 근거,
    }
    if fy_given:
        out["사업연도"] = {"개시일": fs.isoformat(), "종료일": fe.isoformat()}
    if 주의:
        out["주의"] = 주의
    return out
