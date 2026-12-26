"""상속·증여 외국납부세액공제(상증법 제29조·제59조, 시행령 제21조제1항·제48조) — 손계산 대조.

공제액 = 산출세액 × 외국 법령에 따른 과세표준 ÷ 국내 과세표준, 외국에서 부과된 세액을 넘으면 그 세액까지.
"""
from korean_tax_calc_mcp import server as S

M = 1_000_000


def test_gift_credit_capped_by_foreign_tax():
    r = S.gift_tax(gift_date="2025-06-10", gift_value=500 * M, relation="직계비속", foreign_tax_imposed=30 * M, foreign_tax_base=200 * M)
    g = r["결과"]
    # 과세표준 4.5억, 산출 8천만, 계산식 = 8천만 × 2억/4.5억 = 35,555,555 → 외국 부과 3천만까지
    assert (g["산출세액"], g["외국납부세액공제"], r["계산"]["외국납부세액공제_계산식"]) == (80 * M, 30 * M, 35_555_555)
    assert (g["신고세액공제"], g["납부할세액"]) == (1_500_000, 48_500_000)    # (8천만 − 3천만) × 3%


def test_gift_credit_formula_binds():
    g = S.gift_tax(gift_date="2025-06-10", gift_value=500 * M, relation="직계비속", foreign_tax_imposed=50 * M, foreign_tax_base=90 * M)["결과"]
    assert g["외국납부세액공제"] == 16 * M                                     # 8천만 × 0.9억/4.5억


def test_inheritance_credit_hand_calc():
    r = S.inheritance_tax(year=2025, estate_value=3000 * M, children=2, foreign_tax_imposed=200 * M, foreign_tax_base=1000 * M)
    g = r["결과"]
    # 과세표준 24.95억: 산출 = 4.6억 + (24.95억 − 10억) × 40% = 8.38억, 계산식 = 8.38억 × 10억/24.95억 = 335,871,743 → 부과 2억까지
    assert (g["과세표준"], g["산출세액"], g["외국납부세액공제"]) == (2495 * M, 838 * M, 200 * M)
    assert g["신고세액공제"] == (838 * M - 200 * M) * 3 // 100 and g["납부할세액"] == 838 * M - 200 * M - g["신고세액공제"]


def test_default_is_zero_and_unchanged():
    a = S.gift_tax(gift_date="2025-06-10", gift_value=500 * M, relation="직계비속")["결과"]
    assert a["외국납부세액공제"] == 0 and a["납부할세액"] == 77_600_000


def test_input_errors():
    assert "foreign_tax_base" in S.gift_tax(gift_date="2025-06-10", gift_value=1, relation="기타", foreign_tax_imposed=1)["문제"][0]
    assert "foreign_tax_base" in S.inheritance_tax(year=2025, estate_value=1, foreign_tax_imposed=1)["문제"][0]


def test_2016_and_2027_years():
    g16 = S.gift_tax(gift_date="2016-06-10", gift_value=500 * M, relation="직계비속", foreign_tax_imposed=10 * M, foreign_tax_base=450 * M)
    assert g16["결과"]["외국납부세액공제"] == 10 * M
    g27 = S.gift_tax(gift_date="2027-06-10", gift_value=500 * M, relation="직계비속", foreign_tax_imposed=10 * M, foreign_tax_base=450 * M)
    assert "제55조~제59조" in g27["판단"]["2027년_적용_규정"]["결론"]


def test_zero_foreign_base_is_an_input_error():
    assert "0보다 큰" in S.gift_tax(gift_date="2025-06-10", gift_value=1, relation="기타", foreign_tax_imposed=1, foreign_tax_base=0)["문제"][0]
    assert "0보다 큰" in S.foreign_gift_tax(gift_date="2025-06-10", gift_value=1, foreign_tax_paid=1, foreign_tax_base=0)["문제"][0]


def test_foreign_gift_2027_text_has_one_limit_and_no_53_2_conflict():
    from korean_tax_calc_mcp.engine import verified2027 as V27
    t = S.foreign_gift_tax(gift_date="2027-03-10", gift_value=100 * M)["판단"]["2027년_적용_규정"]["결론"]
    assert t.count(V27.LIMIT) == 1 and t.endswith(V27.LIMIT) and "제53조의2는 이 특례에 준용하지 않음" in t
    assert "2024.1.1." not in S.foreign_gift_tax(gift_date="2025-03-10", gift_value=100 * M)["판단"]["혼인출산공제"]["결론"]


def test_inheritance_credit_rejected_for_nonresident_engine_path():
    from korean_tax_calc_mcp.engine import calc_inhgift as IG
    r = IG.inheritance_tax(year=2025, estate_value=100 * M, resident=False, foreign_tax_imposed=1, foreign_tax_base=1)
    assert "거주자의 사망" in r["문제"][0]


def test_credit_never_exceeds_computed_tax_with_surcharge():
    g = S.gift_tax(gift_date="2025-06-10", gift_value=1500 * M, relation="직계비속", recipient_minor=True, generation_skip=True,
                   foreign_tax_imposed=900 * M, foreign_tax_base=3000 * M)
    r = g["결과"]
    assert r["외국납부세액공제"] == r["산출세액"] and r["할증세액"] > 0
    assert r["납부할세액"] == r["할증세액"] - r["신고세액공제"] and "확인 필요" in g["판단"]["외국납부세액공제"]["결론"]
    i = S.inheritance_tax(year=2025, estate_value=3000 * M, children=2, generation_skip_surcharge=40 * M,
                          foreign_tax_imposed=2000 * M, foreign_tax_base=5000 * M)["결과"]
    assert i["외국납부세액공제"] == i["산출세액"] == 838 * M
