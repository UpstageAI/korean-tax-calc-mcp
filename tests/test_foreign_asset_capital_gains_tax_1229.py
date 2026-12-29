"""국외자산 양도소득세(소득세법 제118조의2~제118조의8)를 MCP 입구에서 손계산과 대조한다.

국세청 숫자 계산 예는 찾지 못해 원문 한도식(제118조의6①1호, 구 제118조의6①1호)·해석(부동산거래관리과-629)·
책자 「해외부동산과 세금」 2024~2026판 식(한도액 = 국외자산 산출세액 × 해당 국외자산 양도소득금액 / 국외자산 양도소득금액)과
아래 독립 손계산으로 대조한다. 제55조① 구간표(양도일이 속한 해):
  2018~2020년: 1,200만 6% / 4,600만 15% / 8,800만 24% / 1억5천만 35% / 3억 38% / 5억 40% / 초과 42%
  2021~2022년: 위와 같고 5억~10억 42% / 10억 초과 45%
  2023년~:     1,400만 6% / 5,000만 15% / 8,800만 24% / 1억5천만 35% / 3억 38% / 5억 40% / 10억 42% / 초과 45%
"""
from unittest import TestCase

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from tests._helpers import call, dumps

CHECK = TestCase()
TOOL = "foreign_asset_capital_gains_tax"


def asset(**kw):
    base = {"asset_type": "부동산", "transfer_date": "2026-03-15", "acquisition_date": "2015-06-01",
            "transfer_price": 600_000_000, "acquisition_price": 400_000_000, "actual_price_confirmed": True}
    return {**base, **kw}


def run(assets, **kw):
    return call(TOOL, {"assets": assets, "resident_5y": True, **kw})


# 1. 개정 사이(2019-12-31 / 2020-01-01) -------------------------------------------------------
# 국외 부동산 한 건: 양도가액 600,000,000 − (취득가액 400,000,000 + 양도비 10,000,000) = 양도차익 190,000,000
#   장기보유특별공제 0 → 양도소득금액 190,000,000 − 기본공제 2,500,000 = 과세표준 187,500,000
#   2019·2020년 구간표(같은 표): 12,000,000×6% = 720,000
#     + 34,000,000×15% = 5,100,000 + 42,000,000×24% = 10,080,000 + 62,000,000×35% = 21,700,000
#     + (187,500,000 − 150,000,000)×38% = 14,250,000  → 산출세액 51,850,000, 지방소득세 5,185,000
HOUSE = {"transfer_price": 600_000_000, "acquisition_price": 400_000_000, "transfer_expenses": 10_000_000,
         "acquisition_date": "2012-04-01", "name": "주택"}


@pytest.mark.parametrize("day", ["2019-12-31", "2020-01-01"])
def test_real_estate_same_across_2020(day):
    out = run([asset(transfer_date=day, **HOUSE)])["결과"]
    CHECK.assertEqual((out["과세표준"], out["산출세액"], out["결정세액"], out["지방소득세"]),
                      (187_500_000, 51_850_000, 51_850_000, 5_185_000))
    CHECK.assertEqual(out["자산별"][0]["장기보유특별공제"], 0)


# 국외 주식 2019-12-31: 양도가액 100,000,000 − 취득가액 60,000,000 = 40,000,000 − 기본공제(주식 묶음) 2,500,000 = 37,500,000
#   중소기업 10% → 3,750,000 / 그 밖 20% → 7,500,000 (구 제118조의5①2호)
STOCK = {"asset_type": "주식", "transfer_price": 100_000_000, "acquisition_price": 60_000_000,
         "acquisition_date": "2017-01-10", "name": "해외주식"}


@pytest.mark.parametrize("sme,tax", [(True, 3_750_000), (False, 7_500_000)])
def test_foreign_stock_before_2020(sme, tax):
    out = run([asset(transfer_date="2019-12-31", sme=sme, **STOCK)])
    CHECK.assertEqual(out["결과"]["산출세액"], tax)
    CHECK.assertEqual(out["결과"]["과세표준"], 37_500_000)
    CHECK.assertIn("10%" if sme else "20%", out["결과"]["자산별"][0]["세율 근거"])
    CHECK.assertIsNone(out["결과"]["신고기한"]["예정신고"][0]["기한"])
    CHECK.assertIn("확인할 것", out["결과"]["신고기한"]["예정신고"][0]["설명"])


def test_foreign_stock_from_2020_is_handed_off():
    out = run([asset(transfer_date="2020-01-01", sme=True, **STOCK)])
    CHECK.assertEqual(out["오류 종류"], "범위 밖")
    args = out["넘길 도구"]["stock_capital_gains_tax"]
    CHECK.assertEqual(args, [{"transfer_date": "2020-01-01", "market": "국외", "transfer_price": 100_000_000,
                              "acquisition_price": 60_000_000, "expenses": 0, "acquisition_date": "2017-01-10", "sme": True}])
    # 넘긴 인자로 기존 도구를 부르면: 40,000,000 − 2,500,000 = 37,500,000 × 10%(제104조①12호 중소기업) = 3,750,000
    CHECK.assertEqual(call("stock_capital_gains_tax", args[0])["결과"]["산출세액"], 3_750_000)


# 부동산 + 주식(그 밖 20%) 같은 해
#   2019: 부동산 묶음 과세표준 187,500,000 → 51,850,000 / 주식 묶음 40,000,000 − 2,500,000 = 37,500,000 × 20% = 7,500,000
#         기본공제 2,500,000 + 2,500,000 = 5,000,000, 산출세액 51,850,000 + 7,500,000 = 59,350,000
#   2020: 이 도구는 부동산만 — 기본공제 2,500,000, 산출세액 51,850,000. 주식은 stock_capital_gains_tax로 넘김
#         (넘긴 쪽: 37,500,000 × 20% = 7,500,000 — 주식등 묶음 기본공제는 그 도구가 따로 250만원 뺌)
@pytest.mark.parametrize("day,deduction,tax,handed", [("2019-12-31", 5_000_000, 59_350_000, False),
                                                       ("2020-01-01", 2_500_000, 51_850_000, True)])
def test_mixed_real_estate_and_stock(day, deduction, tax, handed):
    out = run([asset(transfer_date=day, **HOUSE), asset(transfer_date=day, sme=False, **STOCK)])
    CHECK.assertEqual(out["결과"]["기본공제"]["합계"], deduction)
    CHECK.assertEqual(out["결과"]["산출세액"], tax)
    CHECK.assertEqual("stock_capital_gains_tax" in out["넘길 도구"], handed)
    if handed:
        stock = call("stock_capital_gains_tax", out["넘길 도구"]["stock_capital_gains_tax"][0])["결과"]
        CHECK.assertEqual(stock["산출세액"], 7_500_000)
    else:
        CHECK.assertEqual(out["결과"]["산출세액(묶음별)"], {"제1·2·5호 자산": 51_850_000, "제3호 주식등": 7_500_000})


# 2. 외국납부세액공제 한도(자산마다 A×B/C) ---------------------------------------------------
# 갑(세금 많은 나라): 900,000,000 − 600,000,000 = 300,000,000, 외국 세액 120,000,000 (3월 양도 — 기본공제 먼저)
# 을(세금 적은 나라): 300,000,000 − 200,000,000 = 100,000,000, 외국 세액 5,000,000 (8월 양도)
# 과세표준 = 400,000,000 − 2,500,000 = 397,500,000
# 산출세액(A) = 720,000 + 5,100,000 + 10,080,000 + 21,700,000 + 150,000,000×38% 57,000,000
#            + (397,500,000 − 300,000,000)×40% 39,000,000 = 133,600,000  (2019·2021 구간표가 5억 이하에서 같음)
# C = 400,000,000
# 갑 한도 = 133,600,000 × 300,000,000 / 400,000,000 = 100,200,000 → 공제 min(120,000,000, 100,200,000) = 100,200,000
# 을 한도 = 133,600,000 × 100,000,000 / 400,000,000 = 33,400,000 → 공제 min(5,000,000, 33,400,000) = 5,000,000
# 공제 합계 105,200,000, 결정세액 133,600,000 − 105,200,000 = 28,400,000
# (합계로 한도를 보면 125,000,000을 다 뺄 수 있으나, 자산마다 한도라 갑의 초과분 19,800,000은 을의 남는 한도에 못 씀)
def _two_countries(year):
    return [asset(name="갑", transfer_date=f"{year}-03-10", transfer_price=900_000_000, acquisition_price=600_000_000,
                  foreign_tax_paid=120_000_000, foreign_tax_qualifies=True),
            asset(name="을", transfer_date=f"{year}-08-20", transfer_price=300_000_000, acquisition_price=200_000_000,
                  foreign_tax_paid=5_000_000, foreign_tax_qualifies=True)]


@pytest.mark.parametrize("year,old", [(2019, True), (2021, False)])
def test_credit_limit_per_asset(year, old):
    out = run(_two_countries(year), foreign_tax_method="세액공제")["결과"]
    CHECK.assertEqual(out["산출세액"], 133_600_000)
    box = out["외국납부세액공제"]
    rows = {r["이름"]: (r["A"], r["B"], r["C"], r["한도"], r["낸 세액"], r["공제액"]) for r in box["자산별"]}
    CHECK.assertEqual(rows, {"갑": (133_600_000, 300_000_000, 400_000_000, 100_200_000, 120_000_000, 100_200_000),
                             "을": (133_600_000, 100_000_000, 400_000_000, 33_400_000, 5_000_000, 5_000_000)})
    CHECK.assertEqual((box["합계"], out["결정세액"]), (105_200_000, 28_400_000))
    note = "옛 판 문언은 합계로 읽힐 수 있으나 국세청 해석은 국외분(부동산거래관리과-629, 서면인터넷방문상담4팀-962)"
    CHECK.assertEqual(note in box["근거 문언"], old)
    CHECK.assertIn("그 과세기간의 양도소득금액에서 차지하는 비율" if old else "A × B / C", box["근거 문언"][0])


# 3. 환율 — 받은 날·낸 날마다 다른 환율, 원 미만 버림 ----------------------------------------------
# 양도가액 650,000.55 × 1,350.35(2024-07-15) = 877,728,242.6925 → 877,728,242
# 취득가액 400,000 × 1,105.7(2017-03-02) = 442,280,000
# 자본적지출액 10,000 × 1,200(2019-05-01) + 5,000 × 1,300.5(2021-09-01) = 12,000,000 + 6,502,500 = 18,502,500
# 양도비 12,345.67 × 1,349.9(2024-07-20) = 16,665,419.933 → 16,665,419
# 필요경비 442,280,000 + 18,502,500 + 16,665,419 = 477,447,919
# 양도차익 877,728,242 − 477,447,919 = 400,280,323, 과세표준 397,780,323
# 2024 구간표: 840,000 + 5,400,000 + 9,120,000 + 21,700,000 + 57,000,000 + (397,780,323 − 300,000,000)×40% 39,112,129.2
#   = 133,172,129.2 → 133,172,129
FX = asset(transfer_date="2024-07-15", acquisition_date="2017-03-02",
           transfer_price={"amount": 650_000.55, "rate": 1350.35, "date": "2024-07-15"},
           acquisition_price={"amount": 400_000, "rate": 1105.7, "date": "2017-03-02"},
           capital_expenditure=[{"amount": 10_000, "rate": 1200, "date": "2019-05-01"},
                                {"amount": 5_000, "rate": 1300.5, "date": "2021-09-01"}],
           transfer_expenses={"amount": 12_345.67, "rate": 1349.9, "date": "2024-07-20"})


def test_fx_conversion_and_floor():
    out = run([FX])
    row = out["결과"]["자산별"][0]
    CHECK.assertEqual((row["양도가액"], row["취득가액"], row["자본적지출액"], row["양도비"]),
                      (877_728_242, 442_280_000, 18_502_500, 16_665_419))
    CHECK.assertEqual((row["필요경비"], row["양도차익"]), (477_447_919, 400_280_323))
    CHECK.assertEqual((out["결과"]["과세표준"], out["결과"]["산출세액"]), (397_780_323, 133_172_129))
    CHECK.assertIn("877,728,242.6925 → 877,728,242원(원 미만 버림)", row["원화 환산"]["양도가액"])
    CHECK.assertIn("1,300.5(2021-09-01)", row["원화 환산"]["자본적지출액"])
    text = dumps(out["확인할 것"])
    CHECK.assertIn("장기할부조건(시행령 제162조제1항제3호)", text)
    CHECK.assertIn("시행령 제178조의5제2항", text)
    CHECK.assertIn("기준환율 또는 재정환율", text)
    CHECK.assertIn("추정", dumps(out["가정"]))


# 4. 장기보유특별공제 0, 1년 미만 보유도 제55조① 세율 -----------------------------------------------
# 2025-09-01 취득 → 2026-02-10 양도(1년 미만): 300,000,000 − 250,000,000 = 50,000,000 − 2,500,000 = 47,500,000
# 2026 구간표: 14,000,000×6% 840,000 + (47,500,000 − 14,000,000)×15% 5,025,000 = 5,865,000
#   (국내 주택이면 1년 미만 70%·그 밖 50% 단기 세율 — 국외자산에는 없음)
# 15년 보유도 장기보유특별공제 0이라 양도소득금액 = 양도차익
@pytest.mark.parametrize("acquired", ["2025-09-01", "2011-01-01"])
def test_no_long_term_deduction_and_basic_rates(acquired):
    out = run([asset(transfer_date="2026-02-10", acquisition_date=acquired, transfer_price=300_000_000, acquisition_price=250_000_000)])
    row = out["결과"]["자산별"][0]
    CHECK.assertEqual((row["양도차익"], row["장기보유특별공제"], row["양도소득금액"]), (50_000_000, 0, 50_000_000))
    CHECK.assertEqual(out["결과"]["산출세액"], 5_865_000)
    CHECK.assertIn("제118조의8 단서", dumps(out["판단"]))
    CHECK.assertIn("단기 보유 세율·중과 없음", dumps(out["판단"]))


# 5. 기본공제 순서 — 옛 판 주식 두 건(중소 10%·그 밖 20%), 양도소득금액 각 10,000,000
#   중소 먼저(3월): 중소 (10,000,000 − 2,500,000)×10% 750,000 + 그 밖 10,000,000×20% 2,000,000 = 2,750,000
#   그 밖 먼저(3월): 그 밖 (10,000,000 − 2,500,000)×20% 1,500,000 + 중소 10,000,000×10% 1,000,000 = 2,500,000
def _stocks(sme_first):
    first, second = ("2018-03-01", "2018-09-01") if sme_first else ("2018-09-01", "2018-03-01")
    return [asset(asset_type="주식등", name="중소", sme=True, transfer_date=first, acquisition_date="2016-05-01",
                  transfer_price=30_000_000, acquisition_price=20_000_000),
            asset(asset_type="해외주식", name="그 밖", sme=False, transfer_date=second, acquisition_date="2016-05-01",
                  transfer_price=30_000_000, acquisition_price=20_000_000)]


@pytest.mark.parametrize("sme_first,tax,who", [(True, 2_750_000, "중소"), (False, 2_500_000, "그 밖")])
def test_basic_deduction_order(sme_first, tax, who):
    out = run(_stocks(sme_first))
    CHECK.assertEqual(out["결과"]["산출세액"], tax)
    group = out["결과"]["기본공제"]["묶음별"]
    CHECK.assertEqual([g["묶음"] for g in group], ["제3호 주식등"])
    CHECK.assertEqual(group[0]["순서(먼저 양도한 자산부터)"][0], {"이름": who, "양도일": "2018-03-01", "양도소득금액": 10_000_000, "기본공제": 2_500_000})
    CHECK.assertIn("asset_type '주식등' → '주식'", dumps(out["입력 해석"]))


# 6. 세액공제 vs 필요경비 산입 --------------------------------------------------------------
# 2025 양도: 500,000,000 − 300,000,000 = 200,000,000, 외국 세액 30,000,000
#   세액공제: 과세표준 197,500,000 → 840,000 + 5,400,000 + 9,120,000 + 21,700,000 + 47,500,000×38% 18,050,000 = 55,110,000
#            한도 55,110,000 × 200,000,000 / 200,000,000 = 55,110,000 → 공제 30,000,000 → 결정세액 25,110,000
#   필요경비: 양도차익 200,000,000 − 30,000,000 = 170,000,000, 과세표준 167,500,000
#            → 37,060,000 + 17,500,000×38% 6,650,000 = 43,710,000 = 결정세액
ONE = asset(transfer_date="2025-04-01", transfer_price=500_000_000, acquisition_price=300_000_000,
            foreign_tax_paid=30_000_000, foreign_tax_qualifies=True)


def test_both_methods_when_empty():
    out = run([ONE])["결과"]
    cases = out["경우별"]
    CHECK.assertEqual((cases["세액공제"]["산출세액"], cases["세액공제"]["외국납부세액공제"]["합계"], cases["세액공제"]["결정세액"]),
                      (55_110_000, 30_000_000, 25_110_000))
    CHECK.assertEqual((cases["필요경비"]["과세표준"], cases["필요경비"]["결정세액"]), (167_500_000, 43_710_000))
    CHECK.assertEqual(out["세액이 적은 방법"], "세액공제")


@pytest.mark.parametrize("method,tax", [("세액공제", 25_110_000), ("필요경비", 43_710_000)])
def test_one_method(method, tax):
    out = run([ONE], foreign_tax_method=method)["결과"]
    CHECK.assertNotIn("경우별", out)
    CHECK.assertEqual((out["외국납부세액 방법"], out["결정세액"]), (method, tax))
    CHECK.assertEqual("외국납부세액공제" in out, method == "세액공제")


def test_foreign_tax_needs_confirmation():
    out = run([{**ONE, "foreign_tax_qualifies": None}], foreign_tax_method="세액공제")
    CHECK.assertIn("assets[0].foreign_tax_qualifies", out["필요한 입력"])
    CHECK.assertIn("시행령 제178조의7제1항", dumps(out["확인할 것"]))
    unused = run([{**ONE, "foreign_tax_qualifies": False}], foreign_tax_method="세액공제")["결과"]
    CHECK.assertEqual((unused["산출세액"], unused["결정세액"]), (55_110_000, 55_110_000))   # 쓸 외국 세액이 없어 공제 0


# 7. 5년 거주 — 첫날 2021-05-01 → 5년의 마지막 날 2026-04-30(민법 제160조, 초일 산입)
#   2026-04-29 양도: 미충족 → 납세의무 없음 / 2026-04-30 양도: 충족 → 계산
#   (계산: 600,000,000 − 400,000,000 = 200,000,000 − 2,500,000 = 197,500,000 → 2026 구간표 55,110,000)
@pytest.mark.parametrize("day,tax", [("2026-04-29", 0), ("2026-04-30", 55_110_000)])
def test_five_year_residence(day, tax):
    out = call(TOOL, {"assets": [asset(transfer_date=day)], "domicile_start": "2021-05-01"})
    CHECK.assertEqual(out["결과"]["산출세액"], tax)
    CHECK.assertIn("2026-04-30", dumps(out["판단"]))
    if tax == 0:
        CHECK.assertIn("납세의무 없음", dumps(out["결과"]["제외한 자산"]))
    CHECK.assertNotIn("resident_5y 또는 domicile_start", out["필요한 입력"])


def test_residence_missing_and_conflict():
    out = call(TOOL, {"assets": [asset()]})
    CHECK.assertIn("resident_5y 또는 domicile_start", out["필요한 입력"])
    CHECK.assertIn("5년 요건 미충족이면 납세의무 없음(제118조의2 본문", dumps(out["확인할 것"]))
    CHECK.assertEqual(out["결과"]["산출세액"], 55_110_000)
    bad = call(TOOL, {"assets": [asset(transfer_date="2026-04-29")], "domicile_start": "2021-05-01", "resident_5y": True})
    CHECK.assertEqual(bad["오류 종류"], "입력")
    none = call(TOOL, {"assets": [asset()], "resident_5y": False})["결과"]
    CHECK.assertEqual((none["산출세액"], len(none["제외한 자산"])), (0, 1))


# 8. 입력 오류·범위 밖 ---------------------------------------------------------------------
@pytest.mark.parametrize("assets,kind,text", [
    ([asset(transfer_date="2025-12-31"), asset(transfer_date="2026-01-02")], "입력", "같은 과세기간"),
    ([asset(transfer_date="2015-12-31", acquisition_date="2010-01-01")], "범위 밖", "2016.1.1."),
    ([asset(transfer_date="2027-01-04")], "범위 밖", "2026.12.31."),
    ([asset(asset_type="파생상품", transfer_date="2017-06-30")], "범위 밖", "파생상품"),
    ([asset(name="손실", acquisition_price=700_000_000)], "범위 밖", "손실: 양도차익 -100,000,000원(양도차손)"),
    ([asset(actual_price_confirmed=False)], "범위 밖", "시가·환산"),
    ([asset(reduction_claimed=True)], "범위 밖", "감면"),
    ([asset(asset_type="자동차")], "입력", "허용값"),
    ([asset(sme=True)], "입력", "sme는 주식에만"),
    ([asset(acquisition_date="2026-03-16")], "입력", "acquisition_date"),
    ([asset(asset_type="주식", transfer_date="2019-06-30")], "입력", "assets[0].sme"),
])
def test_errors(assets, kind, text):
    out = run(assets)
    CHECK.assertEqual(out["오류 종류"], kind)
    CHECK.assertIn(text, dumps(out))
    CHECK.assertNotIn("결과", out)


@pytest.mark.parametrize("field,value", [("transfer_price", -1), ("acquisition_price", {"amount": -5, "rate": 1300, "date": "2026-01-01"}),
                                         ("transfer_expenses", {"amount": 5, "rate": 0, "date": "2026-01-01"})])
def test_negative_or_bad_amounts(field, value):
    with pytest.raises(ToolError):
        run([asset(**{field: value})])


@pytest.mark.parametrize("field,value,path", [("transfer_price", True, "assets[0].transfer_price"),
                                              ("acquisition_price", {"amount": False, "rate": 1300, "date": "2026-01-01"},
                                               "assets[0].acquisition_price.amount")])
def test_boolean_amounts(field, value, path):
    out = run([asset(**{field: value})])
    CHECK.assertEqual(out["오류 종류"], "입력")
    CHECK.assertIn(path, dumps(out["문제"]))


# 9. 연도 경계 — 과세표준 12억(양도소득금액 1,202,500,000 = 1,502,500,000 − 300,000,000)
#   2020(2018 구간표): 5억까지 720,000 + 5,100,000 + 10,080,000 + 21,700,000 + 57,000,000 + 80,000,000 = 174,600,000
#                    + (1,200,000,000 − 500,000,000)×42% 294,000,000 = 468,600,000
#   2021(45% 신설):    174,600,000 + 500,000,000×42% 210,000,000 + 200,000,000×45% 90,000,000 = 474,600,000
@pytest.mark.parametrize("day,tax", [("2020-07-01", 468_600_000), ("2021-07-01", 474_600_000)])
def test_bracket_follows_transfer_year(day, tax):
    out = run([asset(transfer_date=day, transfer_price=1_502_500_000, acquisition_price=300_000_000)])["결과"]
    CHECK.assertEqual((out["과세표준"], out["산출세액"]), (1_200_000_000, tax))


# 신고기한: 2026-03-15 양도 → 예정 3월 말일부터 2개월 2026-05-31(일) → 2026-06-01(월), 확정 2027-05-01~05-31
def test_deadlines():
    due = run([asset()])["결과"]["신고기한"]
    CHECK.assertEqual((due["예정신고"][0]["기한(이월 전)"], due["예정신고"][0]["기한"]), ("2026-05-31", "2026-06-01"))
    CHECK.assertEqual(due["확정신고"]["기간"], "2027-05-01 ~ 2027-05-31")


def test_review_followups_handoff_sme_and_bad_fx():
    # 2020 이후 국외 주식을 sme 없이 넘기면 그 도구가 sme를 요구하므로 확인할 것에 적는다
    out = run([asset(transfer_date="2020-03-02", **STOCK)])
    CHECK.assertNotIn("sme", out["넘길 도구"]["stock_capital_gains_tax"][0])
    CHECK.assertIn("sme", dumps(out.get("확인할 것", out)))
    # 외화 금액·환율에 무한대·지나치게 큰 값은 스키마에서 막는다
    for bad in ({"amount": float("inf"), "rate": 1300.0, "date": "2021-03-02"},
                {"amount": 1e300, "rate": 1300.0, "date": "2021-03-02"},
                {"amount": 1000.0, "rate": float("nan"), "date": "2021-03-02"}):
        with pytest.raises(ToolError):
            run([asset(transfer_date="2021-03-02", transfer_price=bad)])


def test_rights_before_2019_check_names_both_editions():
    out = run([asset(asset_type="부동산권리", transfer_date="2017-06-30", acquisition_date="2015-01-05")])
    text = dumps(out)
    CHECK.assertIn("2016.1.1. 판이 '대통령령으로 정하는 부동산에 관한 권리', 2019.1.1. 판이 가·나·다목", text)
