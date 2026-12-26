"""국외 증여 증여세(국제조세조정에 관한 법률 제35조) — 손계산 대조.

상증법 제56조 세율: 1억 이하 10%, 1억~5억 20%(누진공제 1천만원), 신고세액공제 3%(제69조②).
외국납부세액공제 한도(국조령 제72조②): 산출세액 × 외국 과세표준 ÷ 국내 과세표준, 산출세액을 넘지 않음.
"""
from korean_tax_calc_mcp import server as S

M = 1_000_000
F = S.foreign_gift_tax


def test_hand_calc_with_foreign_credit_two_branches():
    r = F(gift_date="2025-06-10", gift_value=500 * M, relation="직계비속", foreign_tax_paid=30 * M, foreign_tax_base=400 * M)
    a, b = r["결과"]["증여재산공제_적용"], r["결과"]["증여재산공제_미적용"]
    assert r["결과"]["두_결과"] is True and r["결과"]["신고기한"] == "2025-09-30"
    # 공제 적용: 과세표준 4.5억, 산출 = 1천만 + 3.5억×20% = 8천만, 한도 = 8천만 × 4억/4.5억 = 71,111,111
    assert (a["과세표준"], a["산출세액"], a["외국납부세액공제_한도"], a["외국납부세액공제"]) == (450 * M, 80 * M, 71_111_111, 30 * M)
    assert (a["신고세액공제"], a["납부할세액"]) == (1_500_000, 48_500_000)       # (8천만 − 3천만) × 3%
    # 공제 미적용: 과세표준 5억, 산출 9천만, 한도 = 9천만 × 4억/5억 = 7,200만
    assert (b["과세표준"], b["산출세액"], b["외국납부세액공제_한도"], b["신고세액공제"], b["납부할세액"]) == (500 * M, 90 * M, 72 * M, 1_800_000, 58_200_000)


def test_limit_binds_when_foreign_base_is_smaller():
    b = F(gift_date="2025-06-10", gift_value=500 * M, foreign_tax_paid=100 * M, foreign_tax_base=200 * M)["결과"]["증여재산공제_미적용"]
    assert (b["외국납부세액공제_한도"], b["외국납부세액공제"]) == (36 * M, 36 * M)     # 9천만 × 2억/5억
    assert b["납부할세액"] == 90 * M - 36 * M - (90 * M - 36 * M) * 3 // 100


def test_limit_never_exceeds_computed_tax():
    b = F(gift_date="2025-06-10", gift_value=100 * M, foreign_tax_paid=50 * M, foreign_tax_base=300 * M)["결과"]["증여재산공제_미적용"]
    assert b["외국납부세액공제_한도"] == b["산출세액"] == 10 * M and b["납부할세액"] == 0


def test_no_deduction_relation_gives_one_answer():
    r = F(gift_date="2025-06-10", gift_value=100 * M, relation="기타")
    assert r["결과"]["두_결과"] is False and r["결과"]["증여재산공제_적용"] == r["결과"]["증여재산공제_미적용"]


def test_exempt_and_input_errors():
    assert F(gift_date="2025-06-10", gift_value=100 * M, exempt=True)["결과"]["납세의무"] == "면제"
    assert "확인 필요" in F(gift_date="2020-12-31", gift_value=100 * M)["문제"][0]
    assert "foreign_tax_base" in F(gift_date="2025-06-10", gift_value=100 * M, foreign_tax_paid=1)["문제"][0]


def test_marriage_birth_deduction_not_applied_and_2023_wording():
    r24 = F(gift_date="2024-03-10", gift_value=200 * M, relation="직계비속")
    assert r24["결과"]["증여재산공제_적용"]["증여재산공제"] == 50 * M       # 제53조만 — 제53조의2(혼인·출산 1억) 없음
    assert "<개정 2023.12.31>" in r24["판단"]["혼인출산공제"]["결론"]
    t23 = F(gift_date="2023-03-10", gift_value=200 * M)["판단"]["혼인출산공제"]["결론"]
    assert "'제53조부터 제58조까지'" in t23 and "2024.1.1. 이후 증여분부터" in t23 and "<개정 2023.12.31>" not in t23


def test_2027_gift_cites_checked_amendments_and_holiday_table():
    r = F(gift_date="2027-12-15", gift_value=100 * M, foreign_tax_paid=5 * M, foreign_tax_base=100 * M)
    assert "법률 제22146호" in r["판단"]["2027년_적용_규정"]["결론"] and "공휴일표" in r["판단"]["신고기한"]["결론"]
    assert r["결과"]["증여재산공제_미적용"]["납부할세액"] == 10 * M - 5 * M - 150_000


def test_generation_skip_limit_caveat():
    r = F(gift_date="2025-06-10", gift_value=500 * M, relation="직계비속", generation_skip=True, foreign_tax_paid=10 * M, foreign_tax_base=500 * M)
    assert r["결과"]["증여재산공제_미적용"]["할증세액"] == 27 * M                  # 9천만 × 30%
    assert "확인 필요" in r["판단"]["외국납부세액공제"]["결론"]


def test_2021_2022_gifts_use_same_article():
    # 제35조 본문은 2021.1.1.·2022.1.1.·2023.1.1. 시행본이 같음 — 2022년 증여도 같은 계산
    r22 = F(gift_date="2022-06-10", gift_value=500 * M, relation="직계비속", foreign_tax_paid=30 * M, foreign_tax_base=400 * M)["결과"]
    r25 = F(gift_date="2025-06-10", gift_value=500 * M, relation="직계비속", foreign_tax_paid=30 * M, foreign_tax_base=400 * M)["결과"]
    assert r22["증여재산공제_적용"]["납부할세액"] == r25["증여재산공제_적용"]["납부할세액"] == 48_500_000
    assert F(gift_date="2021-02-17", gift_value=100 * M, foreign_tax_paid=1 * M, foreign_tax_base=100 * M)["결과"]["증여재산공제_미적용"]["외국납부세액공제"] == 1 * M
    # 2021.1.1.~2.16.: 공제 전 세액은 계산, 외국납부세액공제는 확인 필요
    assert "확인 필요" in F(gift_date="2021-02-16", gift_value=100 * M, foreign_tax_paid=1 * M, foreign_tax_base=100 * M)["문제"][0]
    assert F(gift_date="2021-02-16", gift_value=100 * M)["결과"]["증여재산공제_미적용"]["납부할세액"] == 9_700_000
