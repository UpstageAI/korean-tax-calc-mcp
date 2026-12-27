"""호출 인자를 입력·가정 시트에 펼치고 신고 서식이 참조할 이름을 등록한다."""

from decimal import Decimal
from typing import Any

from openpyxl.workbook.defined_name import DefinedName

from . import asset_tax, step_links
from .cells import _set_money, write_input_value, write_scalar
from .formulas import define_row_name, _sanitize_dname, _이름_치환
from .state import WorkbookState


def _flatten_args(args, prefix: str = "") -> list[tuple[str, Any]]:
    """중첩 dict/list를 경로|값 튜플 목록으로 펼침. 예: revenue.매출액, ledger[0].금액."""
    rows: list[tuple[str, Any]] = []
    if isinstance(args, dict):
        for k, v in args.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, (dict, list)):
                rows.extend(_flatten_args(v, path))
            else:
                rows.append((path, v))
    elif isinstance(args, list):
        for i, v in enumerate(args):
            path = f"{prefix}[{i}]"
            if isinstance(v, (dict, list)):
                rows.extend(_flatten_args(v, path))
            else:
                rows.append((path, v))
    else:
        rows.append((prefix, args))
    return rows


def create_input_sheet(book: WorkbookState):
    ws_inp = book.wb.create_sheet("입력·가정")
    book.sheet_names.append("입력·가정")
    return ws_inp


def write_input_rows(book: WorkbookState, ws_inp, *, steps=False):
    행 = 1
    ws_inp.cell(행, 1, "call").font = book.bold
    ws_inp.cell(행, 2, "경로").font = book.bold
    ws_inp.cell(행, 3, "값").font = book.bold
    for cc in range(1, 4):
        ws_inp.cell(행, cc).fill = book.header_fill
    행 += 1
    for i, cd in enumerate(book.results):
        if cd["error"]:
            continue
        label = cd["label"]
        args = (book.calls[i] or {}).get("args", {})
        for 경로, 값 in _flatten_args(args):
            ws_inp.cell(행, 1, label)
            ws_inp.cell(행, 2, 경로)
            vc = ws_inp.cell(행, 3)
            write_scalar(vc, 값)
            if 값 is not None and not book.values_only:
                name = asset_tax.input_name(cd["tool"], 경로)
                if 경로 in step_links.raw_inputs(cd):
                    name = 경로
                if name:
                    vc.value = 값 if isinstance(값, bool) else int(Decimal(str(값)))
                    name = f"호출{i + 1}_{name}"
                    book.wb.defined_names[name] = DefinedName(name, attr_text=f"'입력·가정'!$C${행}")
                elif cd["tool"] in ("inheritance_tax", "foreign_gift_tax"):
                    ws_inp.cell(행, 4, "이 조건을 바꾸면 다시 내보내야 맞음")
            if cd.get("상각범위액_참조") or (steps and cd["tool"] == "depreciation_adjustment"):
                name = {"acquisition_cost": "취득가액", "booked_depreciation": "장부상각비",
                        "accumulated_dep_begin": "기초감가상각누계", "prior_disallowed": "전기부인누계",
                        "prior_deemed_capex": "전기즉시상각의제누계"}.get(경로)
                prefix = f"호출{i + 1}_"
                if 경로 == "expensed_capex" and cd["data"]["계산"]["즉시상각의제액"] == 값:
                    name = "즉시상각의제"
                if 경로 == "accumulated_dep_end":
                    vc.value = f"={prefix}기초감가상각누계+{prefix}장부상각비"
                elif name:
                    vc.value = f"={prefix}{name}"
            행 += 1
    return 행


def _write_named_inputs(wb, ws_inp, 행, 호출접두사, inputs, names):
    for row, inp in enumerate(inputs, 행):
        name = _sanitize_dname(호출접두사 + inp["이름"], wb=wb)
        define_row_name(wb, name, ws_inp.title, row)
        names[inp["이름"]] = name
    for inp in inputs:
        ws_inp.cell(행, 1, 호출접두사 + inp["이름"])
        vc = ws_inp.cell(행, 2)
        write_input_value(vc, inp["값"])
        if "입력식" in inp:
            vc.value = "=" + _이름_치환(inp["입력식"], names)
        ws_inp.cell(행, 3, inp.get("설명", ""))
        행 += 1
    return 행


def write_form_input_names(book: WorkbookState, ws_inp, 행):
    # forms 모드: 계산식_입력·계산식 단계별 정의된 이름 생성 (입력·가정 시트 아래)
    행 += 1
    for i, cd in enumerate(book.results):
        if cd["error"]:
            continue
        호출접두사 = f"호출{i + 1}_"
        cd["입력_이름"] = {name: 호출접두사 + name for name in step_links.raw_inputs(cd)}
        for key in ("계산식_입력", "계산식"):
            names = cd["입력_이름"] if key == "계산식_입력" else {}
            행 = _write_named_inputs(book.wb, ws_inp, 행, 호출접두사, (cd.get("data") or {}).get(key, []) or [], names)
        # 결과 dict 항목도 정의된 이름으로 등록 (템플릿 [결과.경로] 참조용)
        res = cd.get("result", {}) or {}
        for k, v in res.items():
            if isinstance(v, (int, float)):
                ws_inp.cell(행, 1, 호출접두사 + "결과_" + k)
                vc = ws_inp.cell(행, 2)
                _set_money(vc, v)
                _nm = _sanitize_dname(f"{호출접두사}결과_{k}", wb=book.wb)
                define_row_name(book.wb, _nm, "입력·가정", 행)
                행 += 1
        # calc_dict(=계산 단계 값) 항목도 정의된 이름으로 등록 (템플릿 [계산.경로] 참조용)
        calc_dict = (cd.get("data") or {}).get("계산") if isinstance((cd.get("data") or {}), dict) else None
        if isinstance(calc_dict, dict):
            for k, v in calc_dict.items():
                if isinstance(v, (int, float)) and not (isinstance(v, float) and v == float("inf")):
                    ws_inp.cell(행, 1, 호출접두사 + k)
                    vc = ws_inp.cell(행, 2)
                    _set_money(vc, v)
                    _nm = _sanitize_dname(f"{호출접두사}{k}", wb=book.wb)
                    define_row_name(book.wb, _nm, "입력·가정", 행)
                    ws_inp.cell(행, 3, "")
                    행 += 1


def format_input_sheet(ws_inp):
    ws_inp.column_dimensions["A"].width = 20
    ws_inp.column_dimensions["B"].width = 36
    ws_inp.column_dimensions["C"].width = 18
    ws_inp.freeze_panes = "A2"
