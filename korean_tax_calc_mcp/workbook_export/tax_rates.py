"""서식의 과세표준으로 한계세율과 누진공제를 찾는다. 구간 경계 원은 낮은 구간에 속한다."""

from openpyxl.utils import get_column_letter, quote_sheetname

from ..engine.calc_capgains import rate_year
from ..engine.calc_income import RATES
from ..engine.calc_inhgift import _rate_table


def write_brackets(ws, tiers, title, *, column=14):
    """첫 구간은 0원부터, 다음 구간은 직전 상한 + 1원부터 적용한다."""
    cols = [get_column_letter(column + i) for i in range(3)]
    ws.cell(1, column, title)
    for i, heading in enumerate(("과세표준 하한(원)", "세율", "누진공제(원)")):
        ws.cell(2, column + i, heading)
        ws.column_dimensions[cols[i]].width = 22
    lower, deduction, previous = 0, 0, 0
    for row, (cap, rate) in enumerate(tiers, 3):
        pct = round(rate * 100)
        deduction += lower * (pct - previous) // 100
        ws.cell(row, column, lower + int(row > 3)).number_format = "#,##0"
        ws.cell(row, column + 1, pct / 100).number_format = "0%"
        ws.cell(row, column + 2, deduction).number_format = "#,##0"
        lower, previous = cap, pct
    return cols, row


def bracket_formulas(base, table):
    # IF는 엑셀·LibreOffice와 저장 시 캐시 계산기에서 모두 지원한다.
    (threshold, rate, deduction), last = table

    def lookup(col):
        expr = f"{col}3"
        for row in range(4, last + 1):
            expr = f"IF({base}>={threshold}{row},{col}{row},{expr})"
        return "=" + expr

    return lookup(rate), lookup(deduction)


def link_form_rates(book, ws, key, call_idx, data):
    if key == "증여10":
        tiers = _rate_table()
        base, title = "D25", "증여세율 (상증법 제26조)"
    else:
        calc = data["계산"]
        code, surcharge = calc["세율구분_코드"], calc["가산세율"]
        fixed = code != "1-10" and not surcharge
        flat_candidate = any(
            s["이름"].startswith("후보") and "기본세율세액" not in s["식"] for s in data.get("계산식", [])
        )
        if fixed or surcharge or flat_candidate:
            note = (
                "양도 당시 판정한 세율 구분과 가산율을 고정했습니다. "
                "단기·중과 후보의 적용 여부가 달라지면 다시 계산하세요."
            )
            ws["F12"] = "세율 구분 고정"
            ws["N12"] = note
            book.results[call_idx]["서식_주의"] = note
        if fixed:
            return
        year = calc["귀속연도"]
        tiers = RATES[rate_year(year)]
        base, title = "E11", f"{year}년 귀속 기본세율"
    table = write_brackets(ws, tiers, title)
    rate, deduction = bracket_formulas(base, table)
    prefix = f"호출{call_idx + 1}_"
    for name, cell, formula in (("세율", "O14", rate), ("누진공제", "P14", deduction)):
        ws[cell] = formula
        sheet, addr = next(book.wb.defined_names[prefix + name].destinations)
        book.wb[sheet][addr] = f"={quote_sheetname(ws.title)}!{cell}"
    ws["N14"] = "적용 구간"
    ws["O14"].number_format = "0%"
    ws["P14"].number_format = "#,##0"
