"""합성 사례의 확정 귀속기간과 기납부 본세로 일할 정산액을 검산한다."""

from datetime import date, datetime

import pytest

from korean_tax_calc_mcp.engine.calc_vehicle_tax_proration import prorate_vehicle_tax


@pytest.fixture
def new_registration():
    # 평년 말 신규. 100,000 × 2 / 365 = 547원과 나머지 → 10원 단위로 540원.
    return dict(
        year=2026, period_start=date(2026, 1, 1), period_end=date(2026, 12, 31),
        owned_start=date(2026, 12, 30), owned_end=date(2026, 12, 31),
        period_tax=100_000, paid_tax=0, truncate_unit=10, confirmed_basis="합성 확정 입력",
    )


@pytest.mark.parametrize(("paid", "due", "refund"), [(0, 540, 0), (400, 140, 0),
                                                     (540, 0, 0), (600, 0, 60)])
def test_new_registration_before_and_after_payment(new_registration, paid, due, refund):
    output = prorate_vehicle_tax(**{**new_registration, "paid_tax": paid})
    assert output["상태"] == "계산"
    assert output["근거"] == "합성 확정 입력"
    assert output["결과"] == {
        "적용연도": 2026, "과세기간_시작일": "2026-01-01", "과세기간_종료일": "2026-12-31",
        "귀속_시작일": "2026-12-30", "귀속_종료일": "2026-12-31",
        "과세기간_일수": 365, "귀속_일수": 2, "기간_기준세액": 100_000, "버림_단위": 10,
        "부과액": 540, "기납부액": paid, "추가납부액": due, "환급액": refund,
    }


def test_transfer_on_leap_day(new_registration):
    # 같은 이전일(2/29)이 양수인에게 귀속된다고 확정한 사례.
    common = {**new_registration, "year": 2024, "period_start": date(2024, 1, 1),
              "period_end": date(2024, 12, 31)}
    seller = prorate_vehicle_tax(**{**common, "owned_start": date(2024, 1, 1),
                                   "owned_end": date(2024, 2, 28), "paid_tax": 100_000})["결과"]
    buyer = prorate_vehicle_tax(**{**common, "owned_start": date(2024, 2, 29),
                                  "owned_end": date(2024, 12, 31)})["결과"]
    # 양도인 31+28일, 양수인 1+306일. 각자 100,000 × 귀속일수 / 366 후 10원 미만 버림.
    assert (seller["귀속_일수"], seller["부과액"], seller["환급액"]) == (59, 16_120, 83_880)
    assert (buyer["귀속_일수"], buyer["부과액"], buyer["추가납부액"]) == (307, 83_870, 83_870)
    assert seller["과세기간_일수"] == buyer["과세기간_일수"] == 366


def test_cancellation_after_payment(new_registration):
    # 말소 건의 마지막 귀속일이 2/29로 확정됨. 100,000 × 60 / 366 → 16,390원.
    out = prorate_vehicle_tax(**{**new_registration, "year": 2024,
                              "period_start": date(2024, 1, 1), "period_end": date(2024, 12, 31),
                              "owned_start": date(2024, 1, 1), "owned_end": date(2024, 2, 29),
                              "paid_tax": 100_000})["결과"]
    assert (out["귀속_일수"], out["부과액"], out["추가납부액"], out["환급액"]) == (60, 16_390, 0, 83_610)


def test_one_day_in_confirmed_half_year(new_registration):
    # 7~12월 184일 기준세액 106,400원. 마지막 하루 × 106,400 / 184 → 578원.
    out = prorate_vehicle_tax(**{**new_registration, "period_start": date(2026, 7, 1),
                              "owned_start": date(2026, 12, 31), "period_tax": 106_400,
                              "truncate_unit": 1})["결과"]
    assert (out["과세기간_일수"], out["귀속_일수"], out["부과액"]) == (184, 1, 578)


def test_missing_inputs_are_named(new_registration):
    assert set(prorate_vehicle_tax()["필요_입력"]) == set(new_registration)
    for field in new_registration:
        args = new_registration.copy()
        del args[field]
        assert prorate_vehicle_tax(**args) == {"상태": "미확인", "필요_입력": [field]}


@pytest.mark.parametrize(("field", "value"), [
    ("confirmed_basis", "  "), ("confirmed_basis", "미확인"),
    ("truncate_unit", True), ("truncate_unit", 100),
])
def test_unconfirmed_basis_or_truncation(new_registration, field, value):
    out = prorate_vehicle_tax(**{**new_registration, field: value})
    assert out["상태"] == "미확인" and out["필요_입력"] == [field] and "결과" not in out


@pytest.mark.parametrize(("field", "value"), [
    ("year", True), ("year", 2027), ("period_start", date(2025, 12, 31)),
    ("owned_start", date(2027, 1, 1)), ("owned_end", date(2026, 12, 29)),
    ("owned_start", datetime(2026, 12, 30)), ("period_tax", -1), ("paid_tax", False),
    ("period_tax", 100_000.25), ("paid_tax", -1),
])
def test_inconsistent_inputs(new_registration, field, value):
    with pytest.raises(ValueError):
        prorate_vehicle_tax(**{**new_registration, field: value})
