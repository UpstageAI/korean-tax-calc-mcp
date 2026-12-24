"""2027 새해 경계 — 양도소득세(소득세법 일부개정법률 제22151호, 2026.12.22. 공포·2027.1.1. 시행).

그대로인 조문(제55조·제89조·제95조·제104조제1항)은 2027년 양도분도 2026년과 같은 값으로 계산하고 대조 기록을 붙인다.
대통령령이 아직 없는 두 가지(장기거주주택 기본공제, 2027년 다주택 중과 세율)는 계산하지 않고 사유를 알린다.
"""
import json

from tests._helpers import call

VERIFIED = "2026-12-24"


def text(x):
    return json.dumps(x, ensure_ascii=False)


LAND = {"asset_type": "토지", "acquisition_date": "2015-03-01", "transfer_price": 1_000_000_000,
        "acquisition_price": 400_000_000, "apply_basic_deduction": True}


def _income(base, day, **kw):
    return call("capital_gains_income", {**base, "transfer_date": day, **kw})


def test_land_sold_on_new_years_day_computes_like_the_day_before():
    r26, r27 = _income(LAND, "2026-12-31"), _income(LAND, "2027-01-01")
    # 양도차익 6억, 장기보유특별공제 11년 22% = 1.32억, 기본공제 250만 → 과세표준 4억6,550만
    # 산출세액 = 9,406만 + (4억6,550만 − 3억) × 40% = 1억6,026만
    for r in (r26, r27):
        assert r["결과"]["양도소득_과세표준"] == 465_500_000 and r["결과"]["산출세액"] == 160_260_000
    assert r27["결과"] == r26["결과"]
    note = [x for x in r27["판단"] if x["항목"] == "2027년 양도분 적용 규정"]
    assert len(note) == 1 and "법률 제22151호" in note[0]["결론"] and VERIFIED in note[0]["결론"]
    assert "2,500만원" in note[0]["결론"]            # 신설 단서를 알림
    assert "2027년 양도분 적용 규정" not in text(r26["판단"])


def test_2027_12_31_is_last_supported_day_and_2028_says_why():
    assert "error" not in _income(LAND, "2027-12-31")
    r = _income(LAND, "2028-01-01")
    assert "error" in r and "2027-12-31" in text(r) and "제95조" in text(r) and "법률 제22151호" in text(r)


HOUSE = {"asset_type": "주택", "acquisition_date": "2010-03-01", "transfer_price": 2_000_000_000,
         "acquisition_price": 500_000_000, "apply_basic_deduction": True, "one_house": True, "exempt_met": True}


def test_long_residence_one_house_basic_deduction_is_refused_in_2027_only():
    # 1세대 1주택·거주 12년·양도가액 20억(30억 이하) — 2027.1.1. 이후 양도는 제103조① 단서 대상일 수 있음
    r27 = _income(HOUSE, "2027-01-01", residence_years=12)
    assert "error" in r27 and "제103조제1항 단서" in text(r27) and "대통령령" in text(r27) and VERIFIED in text(r27)
    r26 = _income(HOUSE, "2026-12-31", residence_years=12)
    assert "error" not in r26 and r26["결과"]["양도소득_기본공제"] == 2_500_000
    # 기본공제를 빼지 않는 계산(양도소득금액까지)은 2027년에도 한다
    r = _income({**HOUSE, "apply_basic_deduction": False}, "2027-01-01", residence_years=12)
    assert "error" not in r and r["결과"]["양도소득금액"] == r26["결과"]["양도소득금액"]


def test_one_house_under_ten_years_or_over_3bn_still_computes_in_2027():
    r9 = _income(HOUSE, "2027-03-01", residence_years=9)
    assert "error" not in r9 and r9["결과"]["양도소득_기본공제"] == 2_500_000
    assert _income(HOUSE, "2027-03-01", residence_years=10).get("error")
    big = {**HOUSE, "transfer_price": 3_000_000_001}
    assert "error" not in _income(big, "2027-03-01", residence_years=12)       # 30억원 초과 — 장기거주주택 아님
    assert _income({**HOUSE, "transfer_price": 3_000_000_000}, "2027-03-01", residence_years=12).get("error")


MULTI = {"asset_type": "주택", "acquisition_date": "2010-03-01", "transfer_price": 2_000_000_000,
         "acquisition_price": 500_000_000, "apply_basic_deduction": True, "one_house": False,
         "houses_count": 2, "adjusted_area": True}


def test_multi_home_surcharge_2026_keeps_rate_and_adds_transition_note():
    r = _income(MULTI, "2026-12-31")
    assert "error" not in r and r["결과"]["다주택_중과"] == {"적용": True, "가산세율": 0.2, "구분": "2주택"}
    assert "부칙 제14조제2항" in text(r["판단"]) and "5%p" in text(r["판단"])
    # 2026.5.10. 전 양도분에는 경과 안내가 없다(한시 배제 기간: 보유 2년 이상이면 중과 자체가 없음)
    assert "부칙 제14조제2항" not in text(_income(MULTI, "2026-05-09"))


def test_multi_home_surcharge_2027_is_refused_but_non_surcharge_cases_compute():
    r = _income(MULTI, "2027-01-01")
    assert "error" in r and "제8항" in text(r) and "대통령령" in text(r) and VERIFIED in text(r)
    # 조정대상지역 밖·배제 사유는 일반 세율로 계산
    assert "error" not in _income({**MULTI, "adjusted_area": False}, "2027-01-01")
    assert "error" not in _income(MULTI, "2027-01-01", exclusion_reason="상속주택")
    # 과세표준부터 넣는 도구도 같다
    t = call("capital_gains_tax", {"base": 100_000_000, "asset_type": "주택", "acquisition_date": "2010-03-01",
                                   "transfer_date": "2027-01-01", "houses_count": 3, "adjusted_area": True})
    assert "error" in t and "제8항" in text(t)


def test_capital_gains_tax_rate_table_2027_same_as_2026_and_2028_refused():
    args = {"base": 100_000_000, "asset_type": "토지", "acquisition_date": "2020-01-01"}
    r26 = call("capital_gains_tax", {**args, "transfer_date": "2026-12-31"})
    r27 = call("capital_gains_tax", {**args, "transfer_date": "2027-01-01"})
    # 1,536만 + (1억 − 8,800만) × 35% = 1,956만
    assert r26["결과"]["산출세액"] == r27["결과"]["산출세액"] == 19_560_000
    assert "법률 제22151호" in text(r27["판단"]) and VERIFIED in text(r27["판단"])
    assert "법률 제22151호" not in text(r26.get("판단", []))
    assert "error" in call("capital_gains_tax", {**args, "transfer_date": "2028-01-01"})


def test_presale_right_rates_in_2027():
    args = {"base": 100_000_000, "asset_type": "분양권"}
    one = call("capital_gains_tax", {**args, "acquisition_date": "2025-01-01", "transfer_date": "2027-12-31"})
    short = call("capital_gains_tax", {**args, "acquisition_date": "2026-06-01", "transfer_date": "2027-01-01"})
    assert one["결과"]["산출세액"] == 60_000_000 and short["결과"]["산출세액"] == 70_000_000
    assert "error" in call("capital_gains_tax", {**args, "acquisition_date": "2025-01-01", "transfer_date": "2028-01-01"})
