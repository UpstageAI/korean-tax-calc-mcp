"""기간 셈 모듈 — 첫날을 넣는 셈과 빼는 셈이 섞이지 않게, 옛 이름이 같은 함수를 가리키는지와 경계 날짜를 확인한다."""
from datetime import date

from korean_tax_calc_mcp.engine import calc_capgains, calc_cit, calc_deadline, calc_foreign_worker, calc_gold_gaps6, calc_income
from korean_tax_calc_mcp.engine import calc_intl_statement, calc_overseas_sub, calc_stock, calc_stock_price, date_basis, periods


def test_old_names_point_to_one_place():
    assert calc_deadline.add_months is calc_gold_gaps6._add_months is calc_stock._add_months is calc_stock_price._add_months is periods.same_day_months_later
    assert calc_deadline.period_last_day is periods.period_end_counting_first_day
    assert calc_deadline.after_months is periods.period_end_excluding_first_day
    assert (calc_deadline.month_end_plus is date_basis.month_end_plus is calc_overseas_sub._month_end_plus
            is calc_intl_statement._month_end_plus is calc_cit._date_add_months_last is periods.month_end_months_later)
    assert calc_capgains.held_years is periods.full_years_counting_first_day
    assert calc_capgains.full_years is periods.full_years_excluding_first_day
    assert calc_capgains.add_years is calc_gold_gaps6._add_years is periods.same_day_years_later
    assert calc_foreign_worker.add_years is date_basis.shift_year is periods.same_day_years_later_or_march_1
    assert calc_income._civil_months_elapsed is periods.months_elapsed_counting_first_day


def test_boundaries():
    D = date
    assert periods.same_day_months_later(D(2026, 1, 31), 1) == D(2026, 2, 28)
    assert periods.same_day_months_later(D(2026, 3, 31), -1) == D(2026, 2, 28)
    assert calc_cit._date_sub_months(D(2026, 12, 31), 3) == D(2026, 9, 30)
    assert periods.period_end_counting_first_day(D(2024, 5, 1), 12) == D(2025, 4, 30)
    assert periods.period_end_counting_first_day(D(2024, 1, 31), 1) == D(2024, 2, 29)
    assert periods.period_end_excluding_first_day(D(2026, 4, 30), 3) == D(2026, 7, 31)
    assert periods.period_end_excluding_first_day(D(2023, 2, 28), 60) == D(2028, 2, 29)
    assert periods.month_end_months_later(D(2026, 3, 15), 3) == D(2026, 6, 30)
    assert periods.month_end_months_later(D(2026, 11, 30), 3) == D(2027, 2, 28)
    assert periods.full_years_counting_first_day(D(2024, 5, 1), D(2026, 4, 30)) == 2
    assert periods.full_years_excluding_first_day(D(2024, 5, 1), D(2026, 4, 30)) == 1
    assert periods.full_years_excluding_first_day(D(2016, 2, 29), D(2019, 2, 28)) == 3
    assert periods.same_day_years_later(D(2024, 2, 29), 1) == D(2025, 2, 28)
    assert periods.same_day_years_later_or_march_1(D(2024, 2, 29), 1) == D(2025, 3, 1)
    assert periods.months_elapsed_counting_first_day(D(2026, 1, 31), D(2026, 2, 28)) == 1
    assert periods.months_elapsed_counting_first_day(D(2026, 1, 31), D(2026, 2, 27)) == 0
    assert periods.months_elapsed_counting_first_day(D(2026, 1, 1), D(2026, 12, 31), cap=5) == 5
