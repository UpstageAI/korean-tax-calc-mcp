"""서식 모드의 목록·입력·서식·계산 시트를 생성 순서대로 구성한다."""

from .calculation import write_calculation_sheets
from .form_index import finish_index, start_index
from .form_render import other_form_calls, render_form_sheets, write_form_notes
from .form_sources import add_financial_sources, add_vat_sources, corporate_sources, link_adjustment_sources
from .form_templates import prepare_form_references, select_templates
from .inputs import create_input_sheet, write_form_input_names, write_input_rows
from .reserves import write_reserve_source
from .state import WorkbookState


def write_forms(book: WorkbookState, templates, layout, company, period, biz_no):
    plan = select_templates(book.calls, book.results, templates)
    ws_list, list_row = start_index(book, plan, templates)
    ws_inp = create_input_sheet(book)
    input_row = write_input_rows(book, ws_inp)
    write_form_input_names(book, ws_inp, input_row)

    reserve_call, adj_slots = prepare_form_references(plan, templates, book.results)
    source_data, call_sources = corporate_sources(plan, book.results)
    source_data["유보"] = write_reserve_source(plan, book.calls, book.results, reserve_call, ws_inp, book.bold, book.header_fill)
    vat_call, recalc_calls = add_vat_sources(plan, book.calls, book.results, source_data, call_sources)
    add_financial_sources(plan, book.results, source_data, call_sources)
    link_adjustment_sources(book.results, source_data, call_sources, adj_slots)

    other_calls = other_form_calls(plan, book.results)
    notes = render_form_sheets(book, plan, company, period, biz_no, source_data, call_sources, other_calls)
    if isinstance(notes, dict):
        return notes
    omitted_dates, sheet_notes = notes
    write_form_notes(book.wb, plan, book.results, sheet_notes)
    calc_sheets = write_calculation_sheets(book, form_layout=True)
    finish_index(book, ws_list, list_row, plan, omitted_dates, sheet_notes, other_calls, source_data, vat_call,
                 recalc_calls, calc_sheets)
    if layout == "forms":
        _move_input_sheet(book.wb, len(plan.entries), len(calc_sheets))
    return ws_inp


def _move_input_sheet(wb, form_count, calc_count):
    sheets = wb._sheets
    inp_idx = None
    for i, s in enumerate(sheets):
        if s.title == "입력·가정":
            inp_idx = i
            break
    if inp_idx is not None:
        # 목록(1) + 틀 시트들 + 계산 N 시트들
        틀시트들_끝 = 1 + form_count + calc_count
        if inp_idx != 틀시트들_끝:
            sheet = sheets.pop(inp_idx)
            sheets.insert(틀시트들_끝, sheet)
