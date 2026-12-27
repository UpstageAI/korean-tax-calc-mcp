"""요약·계산·입력 시트에 쓸 값, 법령 근거 문구와 금액 서식."""

import json as _json
import re as _re
from typing import Any, cast


def write_call_error(ws, row, column, text, *, vertical=False):
    """오류 JSON을 글자로 쓴다. 한 칸의 글자 수를 넘으면 이웃 칸에 이어 쓴다."""
    from ..workbook_blend import as_text

    if not hasattr(ws, "_ktc_error_cells"):
        ws._ktc_error_cells = set()
    cell_limit = 32767
    offsets = range(0, len(text), cell_limit)
    for part, offset in enumerate(offsets):
        cell = ws.cell(row + (part if vertical else 0), column + (0 if vertical else part))
        cell.value = text[offset:offset + cell_limit]
        cell.data_type = "s"
        as_text(cell)
        # 시트 이름을 바꿀 때 오류 원문에 들어 있는 같은 이름까지 치환하지 않는다.
        ws._ktc_error_cells.add(cell)
    return len(offsets)


def _numeric_items(d: dict) -> list[tuple[str, Any]]:
    """결과 dict에서 숫자·문자 값을 (키, 값) 튜플로 추출."""
    out: list[tuple[str, Any]] = []
    for k, v in d.items():
        if isinstance(v, (int, float)) or (isinstance(v, str) and v):
            out.append((str(k), v))
    return out


def _cell_value(v: Any) -> Any:
    """엑셀 셀에 쓸 수 있는 스칼라 값으로 변환. 목록·dict는 규칙에 따라 문자열로."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        if _is_basis_list(v):
            return _format_basis(v)
        # 항목마다 한 겹 더 감싼 근거 목록인가? (earned_income_gross_pay)
        if _is_wrapped_basis_list(v):
            return "\n".join(_format_basis(inner) for inner in v if _is_basis_list(inner))
        return _json.dumps(v, ensure_ascii=False)
    if isinstance(v, dict):
        return _json.dumps(v, ensure_ascii=False)
    return str(v)


def _is_basis_list(v: list) -> bool:
    """v가 [법령, 조, 항, 요지] 목록의 목록인가? (근거 목록 판정)"""
    if not v or not isinstance(v, list):
        return False
    for item in v:
        if not isinstance(item, list):
            return False
        if not (3 <= len(item) <= 4):
            return False
        if not all(isinstance(x, str) for x in item):
            return False
        # 둘째 요소가 조 번호인가? (예: "제40조", "제81조①")
        if len(item) >= 2 and not _looks_like_article(item[1]):
            return False
    return True


def _looks_like_article(s: str) -> bool:
    """s가 조 번호처럼 보이는가? (예: "제40조", "제81조①")"""
    if not s.startswith("제"):
        return False
    조_idx = s.find("조")
    if 조_idx <= 1:
        return False
    return s[1:조_idx].isdigit()


def _is_wrapped_basis_list(v: list) -> bool:
    """v가 근거 목록들을 한 겹 더 감싼 목록인가? (earned_income_gross_pay 근거)"""
    if not v or not isinstance(v, list):
        return False
    for item in v:
        if not _is_basis_list(item):
            return False
    return True


def _basis_entries(v):
    for item in v:
        if not item:
            continue
        law_name = item[0] if len(item) > 0 and item[0] else ""
        article = item[1] if len(item) > 1 and item[1] else ""
        clause = item[2] if len(item) > 2 and item[2] else ""
        gist = item[3] if len(item) > 3 and item[3] else ""
        if not law_name:
            continue

        # 법령 + 조항(+ 항)
        law_article = law_name
        if article:
            law_article += " " + article
        if clause:
            law_article += clause
        yield law_article, clause, gist


def _format_basis(v: list) -> str:
    """근거 목록([법령, 조, 항, 요지] 목록)을 사람이 읽는 문장으로 변환.

    각 항목의 자리(0 법령·1 조·2 항·3 요지)로 먼저 읽고, 빈 값만 생략한다.
    빈 값을 먼저 걸러내면 요지가 항 자리에 붙는 문제(예: 제40조실지귀속)가 생긴다.
    """
    lines = []
    for law_article, _, gist in _basis_entries(v):
        # 요지 추가
        if gist:
            lines.append(f"{law_article} — {gist}")
        else:
            lines.append(law_article)

    return "\n".join(lines)


def _format_basis_short(v: list) -> str:
    """근거 목록([법령, 조, 항, 요지] 목록)을 법조문 번호만 중복 없이 `, `로 이어 한 줄로 변환.

    요약 시트용: 요지 문장 없이 법령 조항만 추출하며, 중복 제거 후 한 줄로 연결한다.
    4번째 칸(요지)이 ``N호…``로 시작하면 ``N호``까지만 조항에 붙이고 나머지 문장은 버린다.

    항목별로 한 겹 더 감싼 근거 목록(wrapped basis list)도 같은 규칙으로 펼쳐 한 줄로 만든다.
    """
    # 항목별로 한 겹 더 감싼 근거 목록이면 내부 항목만 평면화
    if _is_wrapped_basis_list(v):
        v = [inner for wrapper in v for inner in (wrapper if _is_basis_list(wrapper) else [])]
    seen: list[str] = []
    for law_article, clause, gist in _basis_entries(v):
        # 요지가 'N호…'로 시작하면 호까지만 조항에 붙이고 나머지 문장은 버림.
        # 항이 비어 있으면 조와 호 사이 한 칸 띄움(예: "제17조의4 1호"), 항이 있으면 바로 붙임(예: "제20조①1호").
        if gist and _re.match(r"^\d+호", gist):
            ho = cast(_re.Match[str], _re.match(r"^\d+호", gist)).group(0)
            if clause:
                law_article += ho
            else:
                law_article += " " + ho
        if law_article not in seen:
            seen.append(law_article)
    return ", ".join(seen)


MONEY_FORMAT = "#,##0"


def _set_money(cell, val):
    cell.value = val
    cell.number_format = MONEY_FORMAT


def write_input_value(cell, value):
    if isinstance(value, bool):
        cell.value = value
    elif isinstance(value, (int, float)):
        _set_money(cell, value)
    else:
        cell.value = value


def write_header(ws, row, headings, bold, header_fill):
    for column, heading in enumerate(headings, 1):
        cell = ws.cell(row, column, heading)
        cell.font = bold
        cell.fill = header_fill


def write_scalar(cell, value):
    if isinstance(value, (int, float)):
        _set_money(cell, value)
    else:
        cell.value = _cell_value(value)


def write_disclaimer(ws, row):
    from openpyxl.styles import Font

    ws.cell(row, 1, "이 파일은 계산 도구의 결과를 정리한 참고 자료이며 세무 자문이 아닙니다. 판단과 신고는 세무 전문가와 확인하세요.")
    ws.cell(row, 1).font = Font(italic=True, color="C00000")
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
