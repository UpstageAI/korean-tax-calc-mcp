"""판정·쟁점·근거를 행으로 펼쳐 판단·근거 시트에 쓰고 호출별 행 수를 돌려준다."""

from typing import Any

from openpyxl.styles import Alignment

from .cells import _cell_value, _format_basis_short, _is_basis_list, _is_wrapped_basis_list, _set_money, write_header
from .state import WorkbookState


def _judgement_rows(data: dict, calc_sheet: str) -> list[dict]:
    """'판단·근거' 시트에 쓸 행. 도구가 '판단'을 주면 그대로, 없으면 판정·쟁점을, 그것도 없으면 그 사실을 한 줄로."""
    판단목록 = data.get("판단") or []
    if isinstance(판단목록, dict):      # religious_income·inheritance_gift_valuation 등 {항목: 결론} 형태
        # 값이 {결론, 근거} dict면(gift_tax) 칸을 나눠 쓴다 — JSON 문자열로 보이지 않게
        판단목록 = [{"항목": k, **{kk: vv for kk, vv in v.items() if kk in ("결론", "근거", "이유", "금액")}}
                 if isinstance(v, dict) and "결론" in v else {"항목": k, "결론": v}
                 for k, v in 판단목록.items()]
    elif isinstance(판단목록, str):
        판단목록 = [판단목록]
    out = [j if isinstance(j, dict) else {"결론": j} for j in 판단목록]   # 문장 목록인 도구(예: nonbusiness_interest_disallowance)
    if out:
        return out
    판정 = data.get("판정")
    if isinstance(판정, dict):          # related_judge — 법별 판정
        조문: Any = data.get("적용조문") if isinstance(data.get("적용조문"), dict) else {}
        근거: Any = data.get("근거") if isinstance(data.get("근거"), dict) else {}
        for k, v in 판정.items():
            g = 근거.get(k) or []
            c = 조문.get(k) or []
            out.append({"항목": f"판정({k})", "결론": v,
                        "근거": ", ".join(map(str, g)) if isinstance(g, list) and g else (" ".join(map(str, c[:2])) if isinstance(c, list) else str(c)),
                        "이유": "; ".join(map(str, data.get("참고") or [])) if isinstance(data.get("참고"), list) else ""})
    for q in data.get("쟁점") or []:     # nonresident_withholding 등 — 확인할 쟁점
        if isinstance(q, dict) and q.get("쟁점"):
            out.append({"항목": "쟁점", "결론": q["쟁점"], "근거": ", ".join(map(str, q.get("참고") or [])),
                        "이유": q.get("판단") or ("확인할 자료: " + ", ".join(map(str, q["확인할 자료"])) if q.get("확인할 자료") else "")})
    if out:
        return out
    근거 = data.get("근거", "")
    if isinstance(근거, list) and (_is_basis_list(근거) or _is_wrapped_basis_list(근거)):
        근거 = _format_basis_short(근거)
    return [{"항목": "(판단 항목 없음)", "결론": f"이 도구 결과에는 판단 항목이 없음 — 계산 값은 '{calc_sheet}' 시트",
             "근거": 근거 if isinstance(근거, str) else _cell_value(근거), "이유": data.get("주의", "")}]


def write_judgements(book: WorkbookState):
    # ── 6. 판단·근거 시트 (두 모드 공통) ──
    ws_jud = book.wb.create_sheet("판단·근거")
    book.sheet_names.append("판단·근거")
    행 = 1
    write_header(ws_jud, 행, ["call", "항목", "결론", "금액", "근거", "이유"], book.bold, book.header_fill)
    행 += 1
    _판단_줄수: dict[int, int] = {}
    for _ci, cd in enumerate(book.results):
        if cd["error"]:
            continue
        label = cd["label"]
        rows = _judgement_rows(cd.get("data") or {}, f"계산 {_ci + 1}")
        _판단_줄수[_ci] = len(rows)
        # 판단이 없는 도구(원천징수·가산세·제척기간 등)도 call마다 한 줄 이상 — 판정·쟁점, 없으면 '판단 항목 없음'
        for j in rows:
            ws_jud.cell(행, 1, label)
            ws_jud.cell(행, 2, j.get("항목", ""))
            ws_jud.cell(행, 3, _cell_value(j.get("결론", "")))
            amt = j.get("금액")      # 금액이 없는 문장 판단은 빈칸(0으로 채우지 않음)
            if isinstance(amt, bool):
                ws_jud.cell(행, 4, "예" if amt else "아니오")
            elif isinstance(amt, (int, float)):
                _set_money(ws_jud.cell(행, 4), amt)
            elif amt not in (None, ""):
                ws_jud.cell(행, 4, _cell_value(amt))
            근거_val = j.get("근거", "")
            근거_cell = ws_jud.cell(행, 5, _cell_value(근거_val))
            if isinstance(근거_val, list) and _is_basis_list(근거_val):
                근거_cell.alignment = Alignment(wrap_text=True)
            이유_val = j.get("이유", "")
            이유_cell = ws_jud.cell(행, 6, _cell_value(이유_val))
            if isinstance(이유_val, list) and (_is_basis_list(이유_val) or _is_wrapped_basis_list(이유_val)):
                이유_cell.alignment = Alignment(wrap_text=True)
            행 += 1
    ws_jud.column_dimensions["A"].width = 20
    ws_jud.column_dimensions["B"].width = 16
    ws_jud.column_dimensions["C"].width = 40
    ws_jud.column_dimensions["D"].width = 16
    ws_jud.column_dimensions["E"].width = 30
    ws_jud.column_dimensions["F"].width = 36
    ws_jud.freeze_panes = "A2"
    return _판단_줄수
