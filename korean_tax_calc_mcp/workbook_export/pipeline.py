"""계산 근거 통합 문서의 입력 검증부터 시트 작성·저장까지의 실행 순서."""

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from ..forms_workbook import _load_form_templates
from .calculation import write_calculation_sheets
from .depreciation import move_step_inputs
from .forms import write_forms
from .inputs import create_input_sheet, format_input_sheet, write_input_rows
from .judgement import write_judgements
from .postprocess import _labels_as_text, add_blended_sheets, add_extra_sheets, apply_labels, translation_warnings
from .request import execute_calls, prepare_request
from .save import export_result, save_workbook
from .summary import write_forms_summary, write_steps_summary
from . import step_links
from .state import WorkbookState


def export_workbook_impl(title: str, calls, output_dir: str = ".", filename: str | None = None, layout: str = "forms",
                        company: str = "", period: str = "", biz_no: str = "", review_notes=None, lang: str = "ko",
                        scenarios=None, sources=None, issues=None, detail: str | None = None, labels=None,
                        extra_sheets=None, actions=None, key_figures=None) -> dict:
    """server.export_workbook의 본문(서명·설명은 그쪽 참조). mcp는 순환 import를 피해 호출 시점에 가져온다."""
    from ..server import mcp

    prepared = prepare_request(calls, output_dir, extra_sheets, actions, key_figures, scenarios, sources,
                               issues, detail, labels, lang)
    if isinstance(prepared, dict):
        return prepared
    calls, output_dir, extra, blend, detail, labels = prepared

    calls = list(calls)
    values_only = blend is not None and detail == "compact"
    executed = execute_calls(mcp, calls, link_inputs=not values_only)
    if isinstance(executed, dict):
        return executed
    results, errors = executed

    wb = Workbook()
    bold = Font(bold=True)
    header_fill = PatternFill("solid", fgColor="D9E1F2")
    templates = _load_form_templates()
    translator = None
    if lang == "en":
        from ..workbook_i18n import Translator
        translator = Translator(labels)

    book = WorkbookState(wb, calls, results, bold, header_fill, labels, translator,
                         retain_forms=layout == "forms" and (blend is None or detail != "compact"),
                         values_only=values_only)
    if not book.values_only:
        for i, cd in enumerate(results):
            if not cd["error"] and cd["tool"] in step_links.TOOLS:
                step_links.prepare_steps(cd, calls[i]["args"])
    if layout == "steps":
        write_steps_summary(book, title)
        write_calculation_sheets(book, form_layout=False)
    else:
        ws_inp = write_forms(book, templates, layout, company, period, biz_no)
        if isinstance(ws_inp, dict):
            return ws_inp

    if layout != "forms":
        ws_inp = create_input_sheet(book)
    # 서식 모드에서도 정의된 이름과 유보 표를 쓴 뒤 처음 행부터 입력을 다시 쓴다.
    steps_links = layout == "steps" and not book.values_only
    next_row = write_input_rows(book, ws_inp, steps=steps_links)
    if steps_links:
        move_step_inputs(book, ws_inp, next_row)
    format_input_sheet(ws_inp)
    judgement_counts = write_judgements(book)

    _labels_as_text(wb, [calls, [cd.get("data") or cd.get("result") for cd in results]])
    if layout == "forms":
        review_notes = write_forms_summary(book, title, company, period, review_notes)
    roles, renamed = apply_labels(book, layout, title, blend)
    blended = None
    if blend is not None:
        blended = add_blended_sheets(book, blend, lang, title, company, period, detail, roles, judgement_counts,
                                     extra, renamed)
        if "error" in blended:
            return blended
    _labels_as_text(wb, [title, company, period, biz_no, review_notes, calls, scenarios, sources, issues,
                        blend, [cd.get("data") or cd.get("result") for cd in results]])

    extra_info, extra_warnings = None, None
    if extra:
        drawn = add_extra_sheets(book, extra, blended, detail, lang)
        if isinstance(drawn, dict):
            return drawn
        extra_info, extra_warnings = drawn
    if translator is not None:
        book.warnings = translation_warnings(translator, book.warnings)
    path, cache_warning = save_workbook(book, output_dir, filename, title)
    return export_result(book, path, errors, blended, detail, extra_info, extra_warnings, cache_warning)
