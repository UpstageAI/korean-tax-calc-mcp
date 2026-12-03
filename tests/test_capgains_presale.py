import pytest

from korean_tax_calc_mcp import server


def test_nts_adjusted_area_presale_right():
    report = server.capital_gains_income(
        asset_type="분양권",
        acquisition_date="2019-05-01",
        transfer_date="2020-01-15",
        transfer_price=240_000_000,
        acquisition_price=160_000_000,
        transfer_expenses=5_000_000,
        adjusted_area=True,
        registered=False,
        apply_basic_deduction=True,
    )
    result = report["결과"]
    assert result["양도차익"] == 75_000_000
    assert result["장기보유특별공제액"] == 0
    assert result["양도소득_기본공제"] == 2_500_000
    assert result["양도소득_과세표준"] == 72_500_000
    assert result["산출세액"] == 36_250_000
    assert report["계산"]["세율구분_코드"] == "1-21"


def test_existing_land_tax_without_presale_inputs():
    result = server.capital_gains_tax(
        base=190_000_000, asset_type="토지", acquisition_date="2018-01-01",
        transfer_date="2025-01-01", registered=False,
    )["결과"]
    assert result["산출세액"] == 133_000_000
    assert result["지방소득세"] == 13_300_000


@pytest.mark.parametrize("transfer_date", ["2017-12-31", "2021-05-31", "2027-01-01"])
def test_presale_unsupported_transfer_date(transfer_date):
    dates = dict(asset_type="분양권", acquisition_date="2017-01-01", transfer_date=transfer_date)
    tax = server.capital_gains_tax(base=72_500_000, **dates)
    income = server.capital_gains_income(transfer_price=240_000_000, acquisition_price=160_000_000, **dates)
    assert "지원 안 함" in tax["error"]
    assert "지원 안 함" in income["error"]


@pytest.mark.parametrize(
    "acquisition_date, transfer_date, adjusted_area, excluded, rate, tax",
    [
        ("2017-01-01", "2020-12-31", True, False, 0.50, 36_250_000),
        ("2019-01-01", "2020-12-31", True, True, 0.40, 29_000_000),
        ("2018-01-01", "2020-12-31", False, False, 0.24, 12_180_000),
        ("2020-06-02", "2021-06-01", False, False, 0.70, 50_750_000),
        ("2020-06-01", "2021-06-01", True, False, 0.60, 43_500_000),
        ("2019-06-01", "2021-06-01", None, False, 0.60, 43_500_000),
    ],
)
def test_presale_rates(acquisition_date, transfer_date, adjusted_area, excluded, rate, tax):
    report = server.capital_gains_tax(
        base=72_500_000, asset_type="분양권", acquisition_date=acquisition_date,
        transfer_date=transfer_date, adjusted_area=adjusted_area, presale_flat_rate_excluded=excluded,
    )
    assert report["결과"]["산출세액"] == tax
    assert report["계산"]["세율"] == rate


def test_long_held_presale_right_has_no_holding_deduction():
    result = server.capital_gains_income(
        asset_type="분양권", acquisition_date="2020-01-01", transfer_date="2026-01-01",
        transfer_price=240_000_000, acquisition_price=160_000_000, apply_basic_deduction=True,
    )["결과"]
    assert result["장기보유특별공제액"] == 0
    assert result["산출세액"] == 46_500_000
