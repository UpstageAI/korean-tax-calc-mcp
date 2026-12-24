"""2027 사업연도 업무용승용차 — 법인세법 제27조의2제3항·제4항·제5항(법률 제22148호, 2026.12.22. 공포·2027.1.1. 시행) 대조.

감가상각비 연 한도 800만원 → 전기·수소차 1,000만원, 그 밖 700만원(부동산임대업 주업 등 법인 400만원은 그대로).
부칙 제7조: 시행 전에 취득하거나 임차한 업무용승용차는 종전.
"""
import json

import pytest

from korean_tax_calc_mcp.engine import calc_cit
from tests._helpers import call

M = 1_000_000
BASE = {"upkeep": 6 * M, "depreciation": 14 * M, "booked_depreciation": 14 * M, "log_kept": True, "business_ratio": 1.0}


def over(year, **kw):
    r = call("business_car_expense", {"year": year, **BASE, **kw})
    return r, r["결과"]["감가상각 한도초과(유보)"]


def test_2027_needs_acquisition_date():
    r = call("business_car_expense", {"year": 2027, **BASE})
    assert "error" in r and "acquired_on" in json.dumps(r, ensure_ascii=False) and "부칙 제7조" in json.dumps(r, ensure_ascii=False)


def test_2027_needs_vehicle_type_for_new_vehicle():
    r = call("business_car_expense", {"year": 2027, **BASE, "acquired_on": "2027-01-01"})
    assert "error" in r and "vehicle_type" in json.dumps(r, ensure_ascii=False)


@pytest.mark.parametrize("kw, expected", [
    ({"acquired_on": "2026-12-31"}, 6 * M),                               # 종전 800만 → 1,400만 − 800만
    ({"acquired_on": "2026-12-31", "vehicle_type": "전기"}, 6 * M),        # 시행 전 취득은 차량 구분과 무관
    ({"acquired_on": "2027-01-01", "vehicle_type": "전기"}, 4 * M),        # 1,000만
    ({"acquired_on": "2027-03-15", "vehicle_type": "수소"}, 4 * M),
    ({"acquired_on": "2027-01-01", "vehicle_type": "그밖"}, 7 * M),        # 700만
    ({"rental_corp": True}, 10 * M),                                       # 400만 — 취득일 없어도 계산
    ({"rental_corp": True, "acquired_on": "2027-02-01", "vehicle_type": "전기"}, 10 * M),
])
def test_2027_depreciation_cap(kw, expected):
    r, v = over(2027, **kw)
    assert v == expected
    t = json.dumps(r["대조"], ensure_ascii=False)
    assert "법률 제22148호" in t and "부칙 제7조" in t and "2026-12-24" in t
    assert "감가상각한도_기준" in r


def test_2027_months_proration_and_ratio():
    # 2027.7.1. 취득한 그 밖 차량 6개월: 한도 700만 × 6/12 = 350만, 업무사용비율 80% → 업무사용 감가상각 560만 − 350만 = 210만
    r, v = over(2027, acquired_on="2027-07-01", vehicle_type="그밖", months=6, depreciation=7 * M, booked_depreciation=7 * M, business_ratio=0.8)
    assert v == 2_100_000 and r["결과"]["감가상각 사적사용 손금불산입(상여)"] == 1_400_000


def test_2027_unlogged_ratio_same_as_2026():
    # 운행기록 미작성 기준금액 1,500만원(영 제50조의2⑦)은 그대로
    kw = {"upkeep": 10 * M, "depreciation": 20 * M, "booked_depreciation": 20 * M, "log_kept": False}
    r27 = call("business_car_expense", {"year": 2027, **kw, "acquired_on": "2026-06-01"})
    r26 = call("business_car_expense", {"year": 2026, **kw})
    assert r27["결과"] == r26["결과"] and r27["결과"]["업무사용비율"] == 0.5


def test_2026_and_earlier_unchanged():
    for y in (2016, 2020, 2024, 2026):
        r, v = over(y)
        assert v == 6 * M and "대조" not in r and "감가상각한도_기준" not in r
    # 취득일을 주어도 2027.1.1. 전 차량은 800만 그대로
    r, v = over(2026, acquired_on="2025-05-01")
    assert v == 6 * M and "800만원" in r["감가상각한도_기준"]


def test_2026_fiscal_year_vehicle_acquired_in_2027():
    # 2026 개시 사업연도가 2027년까지 걸치고 그 안에서 2027.1.1. 이후 취득한 차량 — 개정 한도 + 주의
    r, v = over(2026, acquired_on="2027-02-01", vehicle_type="그밖")
    assert v == 7 * M and "부칙" in json.dumps(r["주의"], ensure_ascii=False)
    assert "error" in call("business_car_expense", {"year": 2025, **BASE, "acquired_on": "2027-02-01", "vehicle_type": "그밖"})


def test_2028_blocked_and_table_not_extended():
    with pytest.raises(Exception):
        call("business_car_expense", {"year": 2028, **BASE, "acquired_on": "2027-02-01", "vehicle_type": "그밖"})
    assert 2027 not in calc_cit.YEAR and calc_cit.YEAR[2026]["승용차_상각한도"] == 8 * M
    assert calc_cit.car_depreciation_cap(calc_cit.date(2026, 12, 31), None)[0] == 8 * M
