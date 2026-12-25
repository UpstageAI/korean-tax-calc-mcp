"""2027 입력에서 멈추는 도구가 까닭(무엇이 아직 안 나왔는지·나오면 어디서 확인하는지)을 말하는지, 법인 임대보증금 간주익금 2027 열기.

조문 근거(법제처 시행본, 2026-12-26·2027-01-01·2027-12-31 기준 조회 — 조회일 2026-12-26):
- 조세특례제한법 제10조제1항제3호·제24조제1항제2호가목: 2027.1.1. 시행본(법률 제22152호)에서 지방우대권역별 비율(100·110·130·150%)을 곱함.
  부칙 제41조·제44조: 시행 전에 개시한 과세연도분은 종전 규정. 시행령 제9조·제21조의 2027.1.1. 시행본은 2026 시행본과 글자가 같음. 지방우대권역은 법 제6조제1항제2호가 정의(대통령령으로 정하는 권역)하는데
  시행령 제5조·제9조·제21조의 2027.1.1. 시행본 본문에 '지방우대' 글자가 없음.
- 제29조의7: 세 기준일 본문 같음 — 증가분은 2024.12.31.이 속하는 과세연도까지, 공제는 종료일부터 2년(일반 1년), 사후관리 2년.
- 제138조·시행령 제132조·시행규칙 제59조: 세 기준일 본문 같음. 정기예금이자율은 법인세법 시행규칙 제6조(2027.1.1. 시행본도 1천분의 31).
- 소득세법 시행령 제143조·시행규칙 제67조: 세 기준일 본문 같음.
"""
import pytest

from _helpers import call

RND = {"size": "중소기업", "current": 100_000_000, "prior4": [80_000_000, 0, 0, 0]}
IIC = {"size": "중소기업", "investments": [{"kind": "일반", "amount": 100_000_000}]}
EIC = {"size": "중소기업", "headcounts": [{"year": 2026, "total": 10, "youth": 2}, {"year": 2027, "total": 12, "youth": 3}]}
BLD = {"area_m2": 100, "structure": "철근콘크리트", "use": "사무실", "land_price_per_m2": 1_000_000, "built_year": 2010}
EST = {"industry_group": "나", "prior_year_revenue": 100_000_000, "revenues": [{"구분": "매출", "금액": 100_000_000}], "expenses": [],
       "base_rate": 0.2, "simple_rate": 0.6}
RENT = [{"구분": "비주택", "보증금": 1_000_000_000, "건설비": 300_000_000}]


def _why(tool, args):
    r = call(tool, args)
    assert r["error"] == "입력 확인 필요 — 계산하지 않음", r
    assert len(r["문제"]) == 1
    return r["문제"][0]


@pytest.mark.parametrize("tool,args,words", [
    ("rnd_tax_credit", RND, ["제10조제1항제3호", "법률 제22152호", "부칙 제41조", "1권역 100%·2권역 110%·3권역 130%·4권역 150%", "100분의 50 한도",
                             "시행령 2027.1.1. 시행본의 제5조·제9조·제21조에서 찾지 못해", "다른 조는 보지 않음", "조회일 2026-12-26", "korean-tax-mcp law_article", "12월 결산 기준"]),
    ("integrated_investment_credit", IIC, ["제24조제1항제2호가목", "법률 제22152호", "부칙 제44조", "1권역 100%·2권역 110%·3권역 130%·4권역 150%",
                                           "대통령령 규정(제10조제1항제1호나목·제24조제5항)을 시행령 2027.1.1. 시행본의 제5조·제9조·제21조에서 찾지 못해", "기본공제금액은 종전 규정",
                                           "다른 조는 보지 않음", "조회일 2026-12-26", "korean-tax-mcp law_article", "12월 결산 기준"]),
    ("employment_increase_credit", EIC, ["연차가 남지 않음", "2024년 12월 31일이 속하는 과세연도", "제29조의7제1항", "2년(일반기업 1년)", "제2항",
                                         "글자가 같고", "조회일 2026-12-26", "minimum_tax_adjustment", "부칙 제69조", "2027 과세연도의 통합고용세액공제는 integrated_employment_credit", "12월 결산이 아닌"]),
    ("building_standard_price", BLD, ["건물 기준시가 계산방법 고시", "표에 아직 없어", "국세청고시 제2025-39호", "국가법령정보센터 행정규칙", "year=2026"]),
    ("estimated_business_income", EST, ["확인한 것", "시행령 제143조", "시행규칙 제67조", "아직 안 본 것", "제208조제5항", "국세청 고시", "조회일 2026-12-26",
                                        "korean-tax-mcp law_article"]),
])
def test_2027_stop_says_why(tool, args, words):
    why = _why(tool, {"year": 2027, **args})
    assert why.startswith("year=2027 — ")
    for w in words:
        assert w in why, (w, why)


@pytest.mark.parametrize("tool,args,text", [
    ("rnd_tax_credit", RND, "year=2028 — 2016~2026 과세연도"),
    ("estimated_business_income", EST, "year=2028 — 2016~2026 귀속연도"),
    ("building_standard_price", BLD, None),
])
def test_2028_stays_plain_range_error(tool, args, text):
    why = _why(tool, {"year": 2028, **args})
    if text:
        assert why == text
    else:
        assert why.startswith("year=2028 — 2028년에 적용할 국세청") and "2027" not in why


def test_2026_results_unchanged():
    # 중소기업 당기분 1억 × 25% = 2,500만원, 증가분 (1억 − 8천만) × 50% = 1,000만원 → 당기분
    r = call("rnd_tax_credit", {"year": 2026, **RND})
    assert r["결과"]["공제_대상_세액"] == 25_000_000 and r["결과"]["증가분"] == 10_000_000 and "대조" not in r
    r = call("integrated_investment_credit", {"year": 2026, **IIC})
    assert r["결과"]["기본공제"] == 10_000_000
    r = call("building_standard_price", {"year": 2026, **BLD})
    # 860,000 × 1.00 × 1.15 × 1.04 × 0.712 = 732,334 → ㎡당 732,000원(1,000원 미만 버림) × 100㎡
    assert r["결과"]["기준시가_원"] == 73_200_000
    # 기준경비율: 1억 − 주요경비 0 − 1억 × 20% = 8,000만원
    r = call("estimated_business_income", {"year": 2026, **EST})
    assert r["결과"]["사업소득금액"] == 80_000_000
    r = call("employment_increase_credit", {"year": 2026, "size": "중소기업",
                                            "headcounts": [{"year": 2025, "total": 10, "youth": 2}, {"year": 2026, "total": 12, "youth": 3}]})
    assert "연차가 남지 않음" not in str(r)


def test_deemed_rent_rate_table_covers_2016_to_2026():
    """요건에 해당하지 않을 때 rate를 보지 않게 순서를 바꿨다 — 2016~2026이 모두 표에 있어야 종전 결과와 같다."""
    from korean_tax_calc_mcp.engine import calc_vat as V
    assert sorted(V.DEEMED_RENT_RATE) == list(range(2016, 2027))
    assert min(V.DEEMED_RENT_RATE.values()) == 0.012 and max(V.DEEMED_RENT_RATE.values()) == 0.035


def test_corporate_deemed_rent_2027_needs_rate():
    why = _why("corporate_deemed_rent_income", {"year": 2027, "rentals": RENT})
    for w in ["rate: 2027 사업연도", "조세특례제한법 시행규칙 제59조제4항", "법인세법 시행규칙 제6조", "1천분의 31", "시행규칙 개정으로 바뀌어 왔으므로", "지난해 이율로 대신하지 않음",
              "조회일 2026-12-26", "korean-tax-mcp law_article", "부칙 적용례"]:
        assert w in why, (w, why)


def test_corporate_deemed_rent_2027_with_rate():
    # (10억 × 365 − 3억 × 365) ÷ 365 × 3.1% = 21,700,000원 (2027년은 평년 365일)
    r = call("corporate_deemed_rent_income", {"year": 2027, "rentals": RENT, "rate": "3.1%"})
    assert r["결과"]["간주익금"] == 21_700_000
    assert r["계산"]["보증금적수"] == 365_000_000_000 and r["계산"]["건설비상당액적수"] == 109_500_000_000
    rec = r["대조"]
    assert len(rec) == 5
    assert rec[0].startswith("조세특례제한법 제138조 — ") and "부칙에 제138조 적용례·경과조치 없음" in rec[0]
    assert rec[1].startswith("조세특례제한법 시행령 제132조 — ")
    assert rec[2].startswith("조세특례제한법 시행규칙 제59조 — ")
    assert "rate로 입력한 값만 씀" in rec[3] and "부칙 적용례로 확인" in rec[3]
    assert rec[4].startswith("조회일(2026-12-26) 뒤에 공포되는 개정")
    # 금융수익 차감
    r2 = call("corporate_deemed_rent_income", {"year": 2027, "rentals": RENT, "rate": 0.031, "financial_income": 1_700_000})
    assert r2["결과"]["간주익금"] == 20_000_000


def test_corporate_deemed_rent_2027_not_applicable_needs_no_rate():
    r = call("corporate_deemed_rent_income", {"year": 2027, "rentals": RENT, "debt_over_2x": False})
    assert r["결과"]["간주익금"] == 0 and "대조" in r
    r = call("corporate_deemed_rent_income", {"year": 2027, "rentals": RENT, "rental_main_business": False})
    assert r["결과"]["간주익금"] == 0
    r = call("corporate_deemed_rent_income", {"year": 2027, "rentals": RENT, "rate": 0.031, "debt_over_2x": False})
    assert r["결과"]["간주익금"] == 0 and len(r["대조"]) == 5
    assert "대조" not in call("corporate_deemed_rent_income", {"year": 2027, "rentals": RENT})   # 오류에는 대조를 붙이지 않음


def test_corporate_deemed_rent_2026_unchanged():
    r = call("corporate_deemed_rent_income", {"year": 2026, "rentals": RENT})
    assert r["결과"]["간주익금"] == 21_700_000 and "대조" not in r
    r = call("corporate_deemed_rent_income", {"year": 2026, "rentals": RENT, "debt_over_2x": False})
    assert r["결과"]["간주익금"] == 0 and "대조" not in r
    r = call("corporate_deemed_rent_income", {"year": 2019, "rentals": RENT, "rental_main_business": False})
    assert r["결과"]["간주익금"] == 0
    # 2019년 2.1%: (10억 − 3억) × 2.1% = 14,700,000원
    assert call("corporate_deemed_rent_income", {"year": 2019, "rentals": RENT})["결과"]["간주익금"] == 14_700_000


def test_corporate_deemed_rent_2028_rejected():
    with pytest.raises(Exception) as e:
        call("corporate_deemed_rent_income", {"year": 2028, "rentals": RENT, "rate": 0.03})
    assert "2027" in str(e.value)
