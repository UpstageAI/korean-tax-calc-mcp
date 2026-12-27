"""deef3b0의 서식 입력·엑셀 수식, 성립시기 안내와 지방세 가산세 확인일을 대조한다."""
import json
from datetime import date, timedelta
from importlib.resources import files

import openpyxl
import pytest

from korean_tax_calc_mcp import forms_workbook
from korean_tax_calc_mcp.engine import calc_local_penalty as local
from korean_tax_calc_mcp.engine import tax_accrual
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, select_rate
from test_form_templates import build


@pytest.mark.parametrize("name,first,value,article", [
    ("adj_accrual.current_wording", date(2020, 1, 1), True, "국세기본법 제21조"),
    ("proc_local.penalty_verification", date(2026, 12, 26),
     {"verified_through": "2026-12-26", "pending_checked_until": "2028-12-31"}, "지방세기본법 제53조~제57조"),
])
def test_new_date_rows(name, first, value, article):
    group, item = name.split(".")
    path = files("korean_tax_calc_mcp") / "data" / "rates" / (group + ".json")
    spec = json.loads(path.read_text(encoding="utf-8"))[item]
    assert spec["kind"] == "date" and spec["basis"].strip()
    assert rate_bounds(name) == (first, None)
    assert select_rate(name, first - timedelta(days=1)) is None
    row = select_rate(name, first)
    assert row.start == first and type(row.start) is date
    assert type(row.value) is type(value) and row.value == value
    assert article in row.source


@pytest.mark.parametrize("day,expected", [
    ("2017-12-31", 5_000_000), ("2018-01-01", 5_000_000),
    ("2018-06-30", 5_000_000), ("2018-07-01", 10_000_000),
    ("2018-12-31", 10_000_000), ("2019-01-01", 10_000_000),
])
def test_card_sales_form_cap(day, expected):
    result = forms_workbook.export_form_inputs("vat_card_sales_credit", {"supplied_on": day}, {})
    cap, = (row for row in result["계산식_입력"] if row["이름"] == "연간한도")
    assert type(cap["값"]) is int and cap["값"] == expected


@pytest.mark.parametrize("tool", ["corporate_tax", "minimum_tax_adjustment"])
@pytest.mark.parametrize("year", [2025, 2026, 2027, 2028, None])
def test_corporate_form_linked_year(tool, year):
    result = forms_workbook.form_cell_inputs(tool, {"year": year}, {})
    if year is None or year == 2028:
        assert result == {}
        return
    inputs = {row["이름"]: row for row in result["계산식_입력"]}
    rates = [inputs[f"법인세율{i}_만분율"]["값"] for i in range(1, 5)]
    assert rates == ([900, 1900, 2100, 2400] if year == 2025 else [1000, 2000, 2200, 2500])
    assert inputs["법인세율1_만분율"]["설명"].startswith(f"{year} 사업연도 법인세율")
    if tool == "minimum_tax_adjustment":
        assert inputs["최저한세율1_만분율"]["값"] == 700


@pytest.mark.parametrize("tax,base,accrued,old_note,new_note", [
    ("무신고·과소신고가산세", "2019-12-31", "2020-01-01", True, False),
    ("소득세", "2020-01-01", "2020-01-01", False, False),
    ("소득세", "2026-12-31", "2026-12-31", False, False),
    ("무신고·과소신고가산세", "2026-12-31", "2027-01-01", False, True),
    ("소득세", "2027-01-01", "2027-01-01", False, True),
    ("소득세", "2028-01-01", "2028-01-01", False, True),
])
def test_accrual_notes_follow_base_and_accrued_dates(tax, base, accrued, old_note, new_note):
    result = tax_accrual.accrual(tax, date.fromisoformat(base))
    notes = result.get("판단", [])
    assert result["성립일"] == accrued
    assert any(s.startswith("현행 국세기본법 제21조 문구로 계산함") for s in notes) is old_note
    assert (tax_accrual._NOTE_2027 in notes) is new_note


@pytest.mark.parametrize("due,new_note", [("2026-12-31", False), ("2027-01-01", True)])
def test_collection_note_follows_input_due_date(due, new_note):
    result = tax_accrual.collection_prescription(10_000, "신고", date.fromisoformat(due))
    assert (tax_accrual._NOTE_2027 in result["주의"]) is new_note


def test_local_verification_dates_match_original_constants():
    assert local.VERIFIED_THROUGH == local.PENDING_CHECKED_ON == date(2026, 12, 26)
    assert local.PENDING_CHECKED_UNTIL == date(2028, 12, 31)
    assert local.PENDING_FROM is None


@pytest.mark.parametrize("filed,note,mentions_check", [
    ("2026-12-25", False, False), ("2026-12-26", False, False), ("2026-12-27", True, True),
    ("2028-12-30", True, True), ("2028-12-31", True, True), ("2029-01-01", True, False),
])
def test_local_filing_note_through_each_last_day(filed, note, mentions_check):
    result = local.filing_verification_note({"무신고가산세": 2000}, date(2026, 1, 1), date.fromisoformat(filed), None)
    assert (result is not None) is note
    assert ("2026-12-26 조회 기준 없음" in (result or "")) is mentions_check


@pytest.mark.usefixtures("workbook_work_dir")
@pytest.mark.parametrize("late,amount,lump", [
    (None, 500000000, 1), ("2019-12-31", 500000000, 1), ("2020-01-01", 600000000, 0),
])
def test_inheritance_formulas_follow_late_filing_date(tmp_path, late, amount, lump):
    args = dict(year=2019, estate_value=2_000_000_000, children=4, seniors=2, minors=[10], filed=False)
    if late:
        args["late_filed_on"] = late
    book = openpyxl.load_workbook(build(tmp_path, [{"tool": "inheritance_tax", "args": args}]))
    cells = {a.value: b.value for a, b in book["계산 1"].iter_rows(max_col=2)}
    assert cells["인적공제_적용액"] == f"=IF(호출1_filed,600000000,{amount})"
    assert cells["일괄공제_적용"] == f"=IF(호출1_filed,0,{lump})"


@pytest.mark.usefixtures("workbook_work_dir")
@pytest.mark.parametrize("departure,exempt,group,progressive,foreign", [
    ("2018-12-31", False, "국내", False, False), ("2019-01-01", False, "중소", False, False),
    ("2019-12-31", False, "중소", False, False), ("2020-01-01", False, "국내", True, False),
    ("2026-12-31", False, "국내", True, False), ("2027-01-01", False, "국내", True, True),
    ("2027-01-01", True, "국내", True, False),
])
def test_exit_tax_formula_text_at_departure_boundaries(tmp_path, departure, exempt, group, progressive, foreign):
    holdings = [
        {"market_value": 800_000_000, "acquisition_cost": 100_000_000, "sme": True},
        {"market_value": 750_000_000, "acquisition_cost": 100_000_000, "sme": True, "foreign": True},
        {"market_value": 400_000_000, "acquisition_cost": 100_000_000},
    ]
    args = dict(departure_date=departure, holdings=holdings, residence_years_in_10=10,
                major_shareholder=True, foreign_worker_exempt=exempt)
    book = openpyxl.load_workbook(build(tmp_path, [{"tool": "emigration_exit_tax", "args": args}]))
    sheet = book["계산 1"]
    assert sheet["K2"].value == ('=SUMIF(I5:I7,"국외",J5:J7)>500000000' if foreign else "=0")
    assert (sheet["M5"].value, sheet["M6"].value, sheet["M7"].value) == (group, "국외중소", "국내")
    rows = {cell.value: cell.row for cell in sheet["A"]}
    row = rows[group]
    rate, deduction = (sheet[f"{col}{row}"].value for col in "GH")
    assert rate == (f"=IF(E{row}>=P4,Q4,Q3)" if progressive else 0.2)
    assert deduction == (f"=IF(E{row}>=P4,R4,R3)" if progressive else 0)
    if group == "중소":
        general = rows["국내"]
        assert sheet[f"G{general}"].value == f"=IF(E{general}>=P4,Q4,Q3)"
        assert sheet[f"H{general}"].value == f"=IF(E{general}>=P4,R4,R3)"
    assert sheet[f"G{rows['국외중소']}"].value == 0.1
