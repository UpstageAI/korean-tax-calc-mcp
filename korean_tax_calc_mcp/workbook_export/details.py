"""계산 시트의 중첩 결과를 세부 항목과 표로 펼쳐 쓴다."""

from typing import Any

from .cells import _cell_value, _is_basis_list, _is_wrapped_basis_list, write_header


# ── '계산 N' 세부 표 · '판단·근거' 보충 (서식 틀이 없는 도구도 결과를 다 보이게) ─────────────────
# 위쪽 '항목·금액' 표는 결과·계산의 숫자·문자 한 줄 값만 보인다. 중첩 dict(판정 등)·dict 목록(항목별·연도별 산출)·
# 문자 목록은 여기서 '세부' 블록으로 펼친다. 이미 다른 표로 그린 키는 뺀다.
_DETAIL_SKIP_TOP = frozenset({"세무조정", "판단", "산식", "계산식", "계산식_입력", "계산", "쟁점", "입력 해석"})


def _detail_blocks(res: dict, calc_dict) -> tuple[list[tuple[str, Any]], list[tuple[str, list[str], list[list[Any]]]]]:
    """결과·계산 dict에서 한 줄 값으로 못 보인 것을 (경로, 값) 줄과 (제목, 머리글, 행) 표로 돌려준다."""
    lines: list[tuple[str, Any]] = []
    tables: list[tuple[str, list[str], list[list[Any]]]] = []

    def _scalar(v):
        return v is None or isinstance(v, (str, int, float, bool))

    def _row_dicts(items: list, parent: dict | None = None) -> list[dict]:
        # dict 목록 → 평평한 행. 안쪽 dict 목록(예: 연도별 '산출')은 바깥 칸을 앞에 붙여 행으로 편다
        out: list[dict] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            base = dict(parent or {})
            nested = None
            for k, v in it.items():
                if isinstance(v, list) and v and all(isinstance(x, dict) for x in v) and nested is None:
                    nested = (k, v)
                elif _scalar(v):
                    base[k] = v
                else:
                    base[k] = _cell_value(v)
            if nested:
                out.extend(_row_dicts(nested[1], base))
            else:
                out.append(base)
        return out

    def _walk(d: dict, prefix: str, top: bool):
        for k, v in d.items():
            if top and k in _DETAIL_SKIP_TOP:
                continue
            path = f"{prefix}{k}"
            if _scalar(v):
                if not top and v is not None and v != "":
                    lines.append((path, v))
                continue
            if isinstance(v, dict):
                if v:
                    _walk(v, path + ".", False)
                continue
            if isinstance(v, list):
                if not v:
                    continue
                if all(isinstance(x, dict) for x in v):
                    rws = _row_dicts(v)
                    hdr: list[str] = []
                    for rw in rws:
                        for kk in rw:
                            if kk not in hdr:
                                hdr.append(kk)
                    tables.append((path, hdr, [[rw.get(h) for h in hdr] for rw in rws]))
                elif _is_basis_list(v) or _is_wrapped_basis_list(v):
                    if not top:
                        lines.append((path, _cell_value(v)))
                elif all(_scalar(x) for x in v):
                    lines.append((path, ", ".join("" if x is None else str(x) for x in v)))
                else:
                    lines.append((path, _cell_value(v)))

    if isinstance(res, dict):
        _walk(res, "", True)
    if isinstance(calc_dict, dict) and calc_dict is not res:
        _walk(calc_dict, "", True)
    return lines, tables


def _write_detail_blocks(ws, start_row: int, res: dict, calc_dict, *, bold, header_fill, money_fmt) -> int:
    """'계산 N' 시트 아래에 세부 블록을 쓴다. 쓴 것이 없으면 start_row를 그대로 돌려준다."""
    from openpyxl.styles import Alignment
    lines, tables = _detail_blocks(res, calc_dict)
    if not lines and not tables:
        return start_row
    행 = start_row

    def _put(r, c, v, key=""):
        cell = ws.cell(r, c)
        if isinstance(v, bool):
            cell.value = "예" if v else "아니오"
        elif isinstance(v, (int, float)):
            cell.value = v
            # 금액만 천 단위 쉼표 — 연도(사업연도 2024)·비율(0.2)은 그대로
            if not ("연도" in key or key.endswith("년")) and (float(v).is_integer() or abs(v) >= 1000):
                cell.number_format = money_fmt
        else:
            cell.value = v
            if isinstance(v, str) and len(v) > 40:
                cell.alignment = Alignment(wrap_text=True, vertical="top")

    if lines:
        write_header(ws, 행, ["세부 항목", "값"], bold, header_fill)
        행 += 1
        for k, v in lines:
            ws.cell(행, 1, k)
            _put(행, 2, v, k)
            행 += 1
        행 += 1
    for title, hdr, rws in tables:
        ws.cell(행, 1, title).font = bold
        행 += 1
        write_header(ws, 행, hdr, bold, header_fill)
        행 += 1
        for rw in rws:
            for cc, v in enumerate(rw, 1):
                _put(행, cc, v, str(hdr[cc - 1]))
            ws.__dict__.setdefault("_ktc_value_rows", set()).add(행)   # 자료 행 표시(lang='en' 후처리가 A열을 라벨로 보지 않게)
            행 += 1
        행 += 1
    return 행
