"""호출별 계산 시트의 수식, 결과, 세무조정, 확인 칸과 세부 표를 원래 순서로 쓴다."""

from typing import Any

from openpyxl.styles import Alignment

from .cells import MONEY_FORMAT, _cell_value, _numeric_items, _set_money, write_input_value, write_header
from .details import _write_detail_blocks
from .formulas import define_row_name, _sanitize_dname, _이름_치환
from .state import WorkbookState


def _write_error(ws, cd, bold):
    for rr, (k, v) in enumerate((("label", cd.get("label", "")), ("도구", cd.get("tool", "")),
                                  ("오류", cd.get("error") or "결과 없음"),
                                  ("안내", _cell_value(cd.get("basis")) if cd.get("basis") else "")), 1):
        ws.cell(rr, 1, k).font = bold
        ws.cell(rr, 2, v)
    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 60


def _write_formulas(wb, ws, sh_name, calc_idx, cd, formula, bold, header_fill):
    호출접두사 = f"호출{calc_idx}_"
    dname_map: dict[str, str] = {}
    for inp in (cd.get("data") or {}).get("계산식_입력", []) or []:
        dname_map[inp["이름"]] = _sanitize_dname(f"{호출접두사}{inp['이름']}", wb=wb)
    for s in formula:
        dname_map[s["이름"]] = _sanitize_dname(f"{호출접두사}{s['이름']}", wb=wb)

    행 = 1
    write_header(ws, 행, ["이름", "값", "설명"], bold, header_fill)
    행 += 1
    for inp in (cd.get("data") or {}).get("계산식_입력", []) or []:
        ws.cell(행, 1, inp["이름"])
        vc = ws.cell(행, 2)
        v = inp["값"]
        write_input_value(vc, v)
        _nm = dname_map[inp["이름"]]
        define_row_name(wb, _nm, sh_name, 행)
        ws.cell(행, 3, inp.get("설명", ""))
        행 += 1

    write_header(ws, 행, ["단계", "수식", "도구 값", "확인", "설명"], bold, header_fill)
    행 += 1
    for s in formula:
        단계명 = s["이름"]
        dname = dname_map[단계명]
        ws.cell(행, 1, 단계명)
        수식셀 = ws.cell(행, 2, f"={_이름_치환(s['식'], dname_map)}")
        수식셀.number_format = MONEY_FORMAT
        define_row_name(wb, dname, sh_name, 행)
        도구값 = s["값"]
        vc = ws.cell(행, 3)
        if isinstance(도구값, (int, float)):
            _set_money(vc, 도구값)
        else:
            vc.value = 도구값
        ws.cell(행, 4, f'=IF(B{행}=C{행},"일치","확인 필요")')
        ws.cell(행, 5, s.get("설명", ""))
        행 += 1
    return 행


def _write_result_rows(ws, 행, res, calc_dict, bold, header_fill):
    ws.cell(행, 1, "항목").font = bold
    ws.cell(행, 2, "금액").font = bold
    ws.cell(행, 1).fill = header_fill
    ws.cell(행, 2).fill = header_fill
    행 += 1

    all_items: list[tuple[str, Any]] = []
    all_items.extend(_numeric_items(res))
    if isinstance(calc_dict, dict):
        all_items.extend(_numeric_items(calc_dict))

    항목맵: dict[str, Any] = {}
    for k, v in all_items:
        항목맵[k] = v

    for k, v in 항목맵.items():
        ws.cell(행, 1, k)
        if isinstance(v, (int, float)):
            _set_money(ws.cell(행, 2), v)
        else:
            ws.cell(행, 2, _cell_value(v))
        행 += 1
    return 행


def _write_settlements(ws, 행, res, bold, header_fill):
    settlements = res.get("세무조정", [])
    if not settlements:
        return 행
    행 += 1
    ws.cell(행, 1, "구분").font = bold
    ws.cell(행, 2, "조정").font = bold
    ws.cell(행, 3, "금액").font = bold
    ws.cell(행, 4, "소득처분").font = bold
    for cc in range(1, 5):
        ws.cell(행, cc).fill = header_fill
    행 += 1
    처분별: dict[str, int] = {}
    가산first_row = 행
    for s in settlements:
        raw = s.get("금액", 0)
        if isinstance(raw, (int, float)):
            amt = raw; numeric = True
        else:
            amt = raw; numeric = False
        raw_조정 = s.get("조정", "")
        if s.get("구분") == "기부금 한도초과" and "조정구분" not in s:
            # income_adjustment_total: 차가감소득금액 뒤에 더하는 줄(별지3 105) — 익금산입_손금불산입 합계 밖
            조정 = "차가감 후 가산"
        elif raw_조정 in ("익금산입", "손금불산입"):
            조정 = "가산"
        elif raw_조정 in ("손금산입", "익금불산입"):
            조정 = "차감"
        elif raw_조정 == "":
            처분_tmp = s.get("소득처분", "")
            조정 = "차감" if 처분_tmp.startswith("△") else "가산"
        else:
            조정 = raw_조정
        처분 = s.get("소득처분", "")
        ws.cell(행, 1, s.get("구분", ""))
        ws.cell(행, 2, 조정)
        if numeric:
            _set_money(ws.cell(행, 3), amt)
        else:
            ws.cell(행, 3, amt)
        ws.cell(행, 4, 처분)
        if numeric:
            처분별[처분] = 처분별.get(처분, 0) + amt
        행 += 1
    처분last_row = 행 - 1

    가산_sumif_cond = f"B{가산first_row}:B{처분last_row}"
    차감_sumif_cond = f"B{가산first_row}:B{처분last_row}"
    금액_sumif_addr = f"C{가산first_row}:C{처분last_row}"

    ws.cell(행, 1, "가산 합계").font = bold
    ws.cell(행, 3, f'=SUMIF({가산_sumif_cond},"가산",{금액_sumif_addr})')
    ws.cell(행, 3).number_format = MONEY_FORMAT
    ws.cell(행, 3).font = bold
    가산_수식행 = 행; 행 += 1

    ws.cell(행, 1, "차감 합계").font = bold
    ws.cell(행, 3, f'=SUMIF({차감_sumif_cond},"차감",{금액_sumif_addr})')
    ws.cell(행, 3).number_format = MONEY_FORMAT
    ws.cell(행, 3).font = bold
    차감_수식행 = 행; 행 += 1

    ws.cell(행, 1, "순액").font = bold
    ws.cell(행, 3, f"=C{가산_수식행}-C{차감_수식행}")
    ws.cell(행, 3).number_format = MONEY_FORMAT
    ws.cell(행, 3).font = bold
    행 += 1

    ws.cell(행, 1, "금액 합계(방향 무관)").font = bold
    ws.cell(행, 3, f"=SUM({금액_sumif_addr})")
    ws.cell(행, 3).number_format = MONEY_FORMAT
    ws.cell(행, 3).font = bold
    행 += 1

    ws.cell(행, 1, "소득처분별 합계").font = bold
    ws.cell(행, 2, "소득처분").font = bold
    ws.cell(행, 3, "금액").font = bold
    for cc in range(1, 4):
        ws.cell(행, cc).fill = header_fill
    행 += 1
    for 처분 in 처분별:
        ws.cell(행, 1, "")
        ws.cell(행, 2, 처분)
        sumif_cond = f"D{가산first_row}:D{처분last_row}"
        ws.cell(행, 3, f'=SUMIF({sumif_cond},"{처분}",{금액_sumif_addr})')
        ws.cell(행, 3).number_format = MONEY_FORMAT
        행 += 1
    v_익금 = res.get("익금산입_손금불산입")
    v_손금 = res.get("손금산입_익금불산입")
    if isinstance(v_익금, (int, float)) and isinstance(v_손금, (int, float)):
        ws.cell(행, 1, "확인 (익금산입_손금불산입)").font = bold
        ws.cell(행, 3, f'=IF(C{가산_수식행}={v_익금},"일치","확인 필요")')
        행 += 1
        ws.cell(행, 1, "확인 (손금산입_익금불산입)").font = bold
        ws.cell(행, 3, f'=IF(C{차감_수식행}={v_손금},"일치","확인 필요")')
        행 += 1
    else:
        도구합계 = None; 도구합계키 = None
        for key in ("손금불산입_합계", "한도초과", "소득처분별_합계"):
            v = res.get(key)
            if isinstance(v, (int, float)):
                도구합계 = v; 도구합계키 = key; break
        if 도구합계 is not None:
            # 손금불산입_합계·한도초과는 가산(손금불산입·익금산입) 줄의 합 — 손금산입(△유보)까지 더한 '금액 합계'와 비교하지 않음
            ws.cell(행, 1, f"확인 ({도구합계키})").font = bold
            ws.cell(행, 3, f'=IF(C{가산_수식행}={도구합계},"일치","확인 필요")')
            행 += 1
    return 행


def write_calculation_sheets(book: WorkbookState, *, form_layout):
    calc_sheets = {}
    for _ci, cd in enumerate(book.results):
        calc_idx = _ci + 1
        sh_name = f"계산 {calc_idx}"
        ws = book.wb.create_sheet(sh_name)
        book.sheet_names.append(sh_name)
        if form_layout:
            calc_sheets[_ci] = sh_name
        if cd["error"] or not cd["result"]:
            _write_error(ws, cd, book.bold)
            continue
        res = (cd.get("result", {}) if form_layout else cd["result"]) or {}
        calc_dict = (cd.get("data") or {}).get("계산") if isinstance(cd.get("data"), dict) else None
        formula = (cd.get("data") or {}).get("계산식") if isinstance(cd.get("data"), dict) else None
        행 = _write_formulas(book.wb, ws, sh_name, calc_idx, cd, formula, book.bold, book.header_fill) if formula else 1
        행 = _write_result_rows(ws, 행, res, calc_dict, book.bold, book.header_fill)
        행 = _write_settlements(ws, 행, res, book.bold, book.header_fill)
        산식 = (cd.get("data") or {}).get("산식") or ""
        if 산식:
            행 += 1
            ws.cell(행, 1, "산식").font = book.bold
            # 산식이 문장 목록이면 줄바꿈으로(JSON 대괄호·따옴표가 보이지 않게)
            ac = ws.cell(행, 2, "\n".join(산식) if isinstance(산식, list) and all(isinstance(x, str) for x in 산식)
                         else _cell_value(산식))
            ac.alignment = Alignment(wrap_text=True)

        # 세부: 중첩 판정·항목별·연도별 산출 등 위 표에 안 나온 값
        _write_detail_blocks(ws, ws.max_row + 2, res, calc_dict,
                             bold=book.bold, header_fill=book.header_fill, money_fmt=MONEY_FORMAT)

        ws.column_dimensions["A"].width = 32
        ws.column_dimensions["B"].width = 20
        ws.column_dimensions["C"].width = 16
        ws.freeze_panes = "A2"
    return calc_sheets
