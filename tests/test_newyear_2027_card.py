"""2027 귀속 신용카드 등 사용금액 소득공제 — 조세특례제한법 제126조의2 개정(법률 제22152호, 2026.12.22. 공포·2027.1.1. 시행).

제2항제2호(대중교통이용분 40%) 삭제, 문화체육사용분 30%의 총급여 7천만원 요건 삭제,
제11항제1호 추가한도 전통시장·문화체육 합계 100만원(총급여 7천만원 이하 200만원). 부칙 제68조: 시행 전 사용분은 종전.
"""
import json

import pytest

from tests._helpers import call

M = 1_000_000
VERIFIED = "2026-12-24"


def text(x):
    return json.dumps(x, ensure_ascii=False)


def card(year, gross, **kw):
    return call("credit_card_deduction", {"year": year, "gross_pay": gross, **kw})


def test_2027_hand_calculation_low_pay():
    # 최저사용금액 1,250만. 산출 150만+150만+80만+30만 = 410만. 차감 = 1,000만×15% + 250만×30% = 225만 → 185만
    r = card(2027, 50 * M, summary={"신용카드": 10 * M, "직불현금": 5 * M, "전통시장": 2 * M, "문화체육": 1 * M})
    assert r["결과"]["최저사용금액"] == 12_500_000
    assert r["계산"]["최저사용금액_차감액"] == 2_250_000
    assert r["결과"]["신용카드등_소득공제금액"] == 1_850_000
    assert "법률 제22152호" in text(r["대조"]) and "부칙 제68조" in text(r["대조"]) and VERIFIED in text(r["대조"])


def test_2027_additional_limit_is_2m_low_pay_and_was_3m_in_2026():
    summary = {"신용카드": 20 * M, "직불현금": 20 * M, "전통시장": 5 * M, "문화체육": 5 * M}
    r27, r26 = card(2027, 50 * M, summary=summary), card(2026, 50 * M, summary=summary)
    # 산출 1,250만 − 차감 187.5만 = 1,062.5만. 기본한도 300만 + 추가 min(762.5만, min(350만, 한도))
    assert r27["결과"]["기본공제액"] == 3 * M and r27["결과"]["추가공제액"] == 2 * M
    assert r27["계산"]["추가한도"] == 2 * M
    assert r26["결과"]["추가공제액"] == 3 * M and r26["계산"]["추가한도"] == 3 * M
    assert "대조" not in r26


def test_2027_high_pay_gets_culture_rate_and_1m_additional():
    summary = {"신용카드": 30 * M, "직불현금": 10 * M, "전통시장": 5 * M, "문화체육": 5 * M}
    r = card(2027, 100 * M, summary=summary)
    # 산출 450만+300만+200만+150만 = 1,100만 − 2,500만×15% = 725만. 기본 250만 + 추가 min(475만, 100만)
    assert r["계산"]["한도적용전_공제액"] == 7_250_000
    assert r["결과"]["기본공제액"] == 2_500_000 and r["결과"]["추가공제액"] == 1 * M
    # 2026 귀속은 총급여 7천만원 초과이면 문화체육 구분을 받지 않는다(그대로)
    assert "결과" not in card(2026, 100 * M, summary=summary)


def test_2027_min_usage_takes_credit_then_30pct_then_market():
    # 최저사용금액 1,250만 > 신용 500만 + 직불 300만 + 문화 200만 = 1,000만 → 다목: 500만×15% + 500만×30% + 250만×40% = 325만
    r = card(2027, 50 * M, summary={"신용카드": 5 * M, "직불현금": 3 * M, "문화체육": 2 * M, "전통시장": 4 * M})
    assert r["계산"]["최저사용금액_차감액"] == 3_250_000
    # 산출 75만+90만+60만+160만 = 385만 − 325만 = 60만
    assert r["결과"]["신용카드등_소득공제금액"] == 600_000


def test_2027_transit_follows_payment_method():
    items = [{"금액": 20 * M, "수단": "신용카드"},
             {"금액": 1 * M, "수단": "신용카드", "구분": "대중교통"},
             {"금액": 1 * M, "수단": "직불카드", "구분": "대중교통"}]
    r27, r26 = card(2027, 40 * M, items=items), card(2026, 40 * M, items=items)
    assert r27["계산"]["구분별_사용액"] == {"신용카드": 21 * M, "직불현금": 1 * M, "전통시장": 0, "문화체육": 0}
    assert "대중교통" in text(r27["주의"])
    assert r26["계산"]["구분별_사용액"]["대중교통"] == 2 * M
    # 2027: 산출 315만+30만 = 345만 − 1,000만×15% = 195만 / 2026: 300만+80만 − 150만 = 230만
    assert r27["결과"]["신용카드등_소득공제금액"] == 1_950_000
    assert r26["결과"]["신용카드등_소득공제금액"] == 2_300_000


def test_2027_summary_transit_key_is_refused_with_reason():
    r = card(2027, 40 * M, summary={"신용카드": 20 * M, "대중교통": 1 * M})
    assert "결과" not in r and "제2항제2호 삭제" in text(r)
    assert "결과" in card(2026, 40 * M, summary={"신용카드": 20 * M, "대중교통": 1 * M})


@pytest.mark.parametrize(("gross", "children", "limit"), [
    (70 * M, 0, 3_000_000), (70 * M, 1, 3_500_000), (70 * M, 2, 4_000_000), (70 * M, 3, 4_000_000),
    (70 * M + 1, 0, 2_500_000), (70 * M + 1, 1, 2_750_000), (70 * M + 1, 2, 3_000_000),
])
def test_2027_basic_limit_same_as_2026(gross, children, limit):
    summary = {"신용카드": 100 * M}
    for year in (2026, 2027):
        assert card(year, gross, summary=summary, eligible_children=children)["계산"]["기본한도"] == limit


def test_2027_culture_item_high_pay_and_2028_blocked():
    items = [{"금액": 30 * M, "수단": "신용카드"}, {"금액": 2 * M, "수단": "신용카드", "구분": "도서공연"}]
    assert card(2027, 100 * M, items=items)["계산"]["구분별_사용액"]["문화체육"] == 2 * M
    assert card(2026, 100 * M, items=items)["계산"]["구분별_사용액"]["신용카드"] == 32 * M
    try:
        r = card(2028, 50 * M, summary={"신용카드": 20 * M})
    except Exception:
        return
    assert "결과" not in r
