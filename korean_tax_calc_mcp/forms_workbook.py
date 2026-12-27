"""엑셀 법정서식 틀 렌더러 — template JSON → openpyxl 시트.

SPEC_form_templates.md 3절: 틀 JSON 형식·렌더 규칙.
"""
from __future__ import annotations

import re as _re
from datetime import date as _date
from typing import Any, cast

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.pagebreak import Break

from .engine.rate_table import rate_rows, year_values

_LINKED_TAX_YEARS = year_values("cit.linked_tax_year")

# ── 공통 서식 ──
MONEY_FMT = "#,##0"
AL_MAP = {"l": "left", "c": "center", "r": "right"}


# ── 셀 주소 / 범위 파싱 ──
def _parse_cell(addr: str) -> tuple[int, int]:
    """'D13' → (13, 4)."""
    m = _re.match(r"([A-Z]+)(\d+)", addr)
    if not m:
        raise ValueError(f"잘못된 셀 주소: {addr}")
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - 64)
    return (int(m.group(2)), col)


def _col_letter(ci: int) -> str:
    """1-based 열 번호 → 'A' 형태."""
    s = ""
    while ci > 0:
        ci, rem = divmod(ci - 1, 26)
        s = chr(65 + rem) + s
    return s


def _parse_range(rng_s: str) -> tuple[int, int, int, int]:
    """'A2:D3' → (1, 4, 2, 3). 'Sheet!A2:D3'이면 rng 부분만 사용."""
    rng_s = rng_s.split("!")[-1]
    if ":" not in rng_s:
        r, c = _parse_cell(rng_s)
        return (c, c, r, r)
    c1_s, c2_s = rng_s.split(":")
    r1, c1 = _parse_cell(c1_s)
    r2, c2 = _parse_cell(c2_s)
    return (min(c1, c2), max(c1, c2), min(r1, r2), max(r1, r2))


# ── 도구 값 조회 (순수 함수) ──
def tool_value(res: dict | None, path: str) -> Any:
    """'결과.키'→res['결과'][키], '계산.키'→res['계산'][키] (점으로 더 깊이 가능). 없으면 None.

    SPEC_form_resolver 3절: 렌더러에서 도구 결과 값을 조회할 때 쓰는 순수 함수.
    """
    if not path or not isinstance(res, dict):
        return None
    parts = path.split(".")
    prefix = parts[0]
    if prefix in ("결과", "계산") and prefix in res:
        parts = parts[1:]
        cur = res.get(prefix)
    else:
        cur = res
    for p in parts:
        if isinstance(cur, dict):
            cur = cur.get(p)
        else:
            return None
        if cur is None:
            return None
    return cur


def _read_template_files() -> list[dict]:
    """data/form_templates의 틀 JSON을 파일 이름 순으로 읽는다.

    `extends`(다른 틀 key)가 있으면 그 틀을 바탕으로 이 파일에 적은 키만 덮어쓴다 —
    같은 서식 모양을 다른 도구에 묶을 때(예: 별지84를 capital_gains_tax에) 모양을 두 번 적지 않기 위함.
    `cells_add`는 바탕 틀 cells 뒤에 덧붙인다."""
    import copy as _copy
    import json as _json
    import os as _os
    tpl_dir = _os.path.join(_os.path.dirname(__file__), "data", "form_templates")
    if not _os.path.isdir(tpl_dir):
        return []
    raw: list[dict] = []
    for fname in sorted(_os.listdir(tpl_dir)):
        if not fname.endswith(".json"):
            continue
        with open(_os.path.join(tpl_dir, fname), encoding="utf-8") as f:
            raw.append(_json.load(f))
    by_key = {t.get("key"): t for t in raw if t.get("key") and not t.get("extends")}
    out: list[dict] = []
    for t in raw:
        base_key = t.get("extends")
        if not base_key:
            out.append(t)
            continue
        if base_key not in by_key:
            raise KeyError(f"틀 '{t.get('key')}': extends 대상 '{base_key}' 없음")
        merged = _copy.deepcopy(by_key[base_key])
        for k, v in t.items():
            if k in ("extends", "cells_add"):
                continue
            merged[k] = _copy.deepcopy(v)
        merged["cells"] = merged.get("cells", []) + _copy.deepcopy(t.get("cells_add", []))
        out.append(merged)
    return out


def load_templates() -> dict[str, dict]:
    """data/form_templates의 모든 틀 JSON을 로드하여 {key: 틀}로 반환한다."""
    result: dict[str, dict] = {}
    for tpl in _read_template_files():
        key = tpl.get("key", "")
        if key:
            result[key] = tpl
    return result


def cross_fallback_value(ref_key: str, ref_id: str, *, templates: dict[str, dict],
                         results: dict[str, Any]) -> Any:
    """교차 참조 대상이 이번 내보내기에 없을 때, 대상 틀 slot의 check 경로로 도구 결과에서 값을 조회한다.

    대상 틀(ref_key)의 슬롯 중 id==ref_id인 slot의 check 경로를 대상 틀 tool의 도구 결과
    (results[tool])에서 tool_value로 읽는다. check가 없거나 결과·값이 없으면 KeyError.
    """
    tpl = templates.get(ref_key)
    if tpl is None:
        raise KeyError(f"교차 참조 대상 틀 '{ref_key}' 없음")
    slot = next((s for s in tpl.get("slots", []) if s.get("id") == ref_id), None)
    if slot is None:
        raise KeyError(f"틀 '{ref_key}'에 슬롯 id '{ref_id}' 정의 없음")
    check_path = slot.get("check")
    if not check_path:
        raise KeyError(f"슬롯 '{ref_id}'에 check 경로 없음")
    tool = tpl.get("tool", "")
    if not tool:
        raise KeyError(f"틀 '{ref_key}'에 tool 없음")
    res = results.get(tool)
    if not isinstance(res, dict):
        raise KeyError(f"도구 '{tool}' 결과 없음")
    val = tool_value(res, check_path)
    if val is None:
        raise KeyError(f"도구 '{tool}' 결과 경로 '{check_path}' 값 없음")
    return val


def resolve_formula(f: str, *, res: dict | None, call_idx: int,
                    local: dict[str, str], cross: dict[tuple[str, str], tuple[str, str]],
                    sheet_name_map: dict[str, str] | None = None,
                    all_slots: dict[str, dict[str, tuple[str, str]]] | None = None,
                    templates: dict[str, dict] | None = None,
                    results: dict[str, Any] | None = None) -> str:
    """서식 틀 수식 토큰의 토큰을 해석한 엑셀 수식 문자열을 반환한다.

    SPEC_form_resolver 3절:
    - [입력.이름] → 호출{call_idx+1}_이름 (계산식_입력에 있고 무한대 아닐 때만).
      [입력.이름|d]는 없으면 d. 기본값 없이 없으면 KeyError.
    - [계산.경로]·[결과.경로] → tool_value 값을 숫자 문자열로(정수는 정수, bool은 TRUE/FALSE).
      |d 기본값 규칙 같음. 없으면 KeyError.
    - {id} → local[id], {틀key!id} → '시트이름'!셀 (cross[(틀key,id)] = (시트이름, 셀)).
      없으면 KeyError. 대상 틀 없으면 cross_fallback_value 호출.
    - 그 밖 문자는 그대로.
    """
    if not isinstance(res, dict):
        res = {}

    calc_inputs = res.get("계산식_입력", [])
    # 입력 이름 → 값 맵 (무한대 아닌 것만)
    input_map: dict[str, Any] = {}
    for inp in calc_inputs:
        name = inp.get("이름", "")
        val = inp.get("값")
        if name and not (isinstance(val, float) and val == float("inf")):
            input_map[name] = val

    def _fmt_val(v: Any) -> str:
        """도구 값을 엑셀 수식용 숫자 문자열로 변환."""
        if isinstance(v, bool):
            return "TRUE" if v else "FALSE"
        if isinstance(v, int):
            return str(v)
        if isinstance(v, float):
            if v == int(v):
                return str(int(v))
            return str(v)
        return str(v)

    def _replace_input(m: _re.Match) -> str:
        full = m.group(1)
        if "|" in full:
            name, default = full.split("|", 1)
        else:
            name, default = full, None
        if name in input_map:
            return f"호출{call_idx + 1}_{name}"
        if default is not None:
            return default
        raise KeyError(f"입력 이름 '{name}' 없음 (기본값 없음)")

    def _replace_calc_result(m: _re.Match) -> str:
        prefix = m.group(1)       # "계산" 또는 "결과"
        path_part = m.group(2)    # "기본한도" 등 (기본값 포함 가능)
        if "|" in path_part:
            key, default = path_part.split("|", 1)
            path = f"{prefix}.{key}"
        else:
            path = f"{prefix}.{path_part}"
            default = None
        v = tool_value(res, path)
        if v is not None:
            return _fmt_val(v)
        if default is not None:
            return default
        raise KeyError(f"경로 '{path}' 값 없음 (기본값 없음)")

    out = f
    # {id}·{틀key!id}를 먼저 치환 ({i} 등 → resolve_formula의 local 치환)
    def _replace_slot(m: _re.Match) -> str:
        rest = m.group(1)
        if "!" in rest:
            ref_key, ref_id = rest.split("!", 1)
            key = (ref_key, ref_id)
            if key in cross:
                sheet_name, cell = cross[key]
                return f"'{sheet_name}'!{cell}"
            # cross에 없지만 all_slots에 있으면 직접 조회
            if all_slots is not None and ref_key in all_slots and ref_id in all_slots[ref_key]:
                sheet_name, cell = all_slots[ref_key][ref_id]
                return f"'{sheet_name}'!{cell}"
            # 대상 틀이 이번 내보기에 없음 → cross_fallback_value로 도구 결과 조회
            if all_slots is not None and ref_key not in all_slots:
                return str(cross_fallback_value(ref_key, ref_id,
                                                templates=templates or {}, results=results or {}))
            # ref_key가 all_slots에 있지만 ref_id가 해당 틀에 정의되지 않음 → 오류
            if all_slots is not None and ref_id not in all_slots.get(ref_key, {}):
                raise KeyError(f"교차 참조 '{rest}': '{ref_key}' 틀에 슬롯 id '{ref_id}' 정의 없음")
            if sheet_name_map is not None and ref_key in sheet_name_map:
                raise KeyError(f"교차 참조 '{rest}': '{ref_key}' 틀에 슬롯 id '{ref_id}' 정의 없음")
            raise KeyError(f"교차 참조 '{rest}': 알 수 없는 틀 '{ref_key}'")
        if rest not in local:
            raise KeyError(f"알 수 없는 slot id '{rest}' (local에 없음)")
        return local[rest]

    out = _re.sub(r"\{([^}]+)\}", _replace_slot, out)
    # [식.단계;이름=칸;…] → 계산식 단계의 식을 입력 이름(호출N_이름)으로 펼친 수식(다른 단계는 괄호로 펼침, ;이름=칸은 그 이름을 칸으로)
    out = _re.sub(r"\[식\.([^]]+)\]", lambda m: expand_step(m.group(1), res=res, call_idx=call_idx), out)
    # 그다음 [입력...]·[계산...]·[결과...] 치환
    out = _re.sub(r"\[입력\.([^]]+)\]", _replace_input, out)
    out = _re.sub(r"\[(계산|결과)\.([^]]+)\]", _replace_calc_result, out)
    return out


def expand_step(spec: str, *, res: dict | None, call_idx: int) -> str:
    """`단계;이름=칸;…` → res['계산식']의 그 단계 식을 엑셀 수식으로. 입력 이름은 호출N_이름, 다른 단계는 (펼친 식),
    `이름=칸`으로 준 이름은 그 칸 주소로 바꾼다. 단계가 없으면 KeyError."""
    res = res if isinstance(res, dict) else {}
    name, *pairs = spec.split(";")
    subst = dict(p.split("=", 1) for p in pairs if "=" in p)
    steps = {s["이름"]: s["식"] for s in res.get("계산식") or [] if isinstance(s, dict) and s.get("식") is not None}
    inputs = {i["이름"] for i in res.get("계산식_입력") or [] if isinstance(i, dict)}
    if name not in steps:
        raise KeyError(f"계산식 단계 '{name}' 없음")
    names = sorted(set(steps) | inputs | set(subst), key=len, reverse=True)
    pat = _re.compile(r"(?<![가-힣A-Za-z0-9_.])(" + "|".join(map(_re.escape, names)) + r")(?![가-힣A-Za-z0-9_])")

    def _ex(n: str, depth: int) -> str:
        if depth > 20:
            raise KeyError(f"계산식 단계 '{name}' 순환 참조")

        def _one(m: _re.Match) -> str:
            k = m.group(1)
            if k in subst:
                return subst[k]
            if k in steps and k != n:
                return f"({_ex(k, depth + 1)})"
            return f"호출{call_idx + 1}_{k}"
        return pat.sub(_one, str(steps[n]))
    return _ex(name, 0)


def fill_text(t: str | None, *, res: dict | None, meta: dict[str, Any]) -> str:
    """문구 placeholder 치환: {{키}}→meta[키], {{입력.이름}}→계산식_입력 값(정수면 정수).
    없으면 빈 문자열. {{계정과목}}은 meta에 없으면 '기업업무추진비'.

    SPEC_form_resolver 3절.
    """
    if not t:
        return t or ""

    if not isinstance(res, dict):
        res = {}

    calc_inputs = res.get("계산식_입력", [])
    input_map: dict[str, Any] = {}
    for inp in calc_inputs:
        name = inp.get("이름", "")
        val = inp.get("값")
        if name:
            input_map[name] = val

    def _fmt_input_val(v: Any) -> str:
        if isinstance(v, bool):
            return str(v)
        if isinstance(v, int):
            return str(v)
        if isinstance(v, float):
            if v == int(v):
                return str(int(v))
            return str(v)
        return str(v) if v is not None else ""

    def replace(match):
        key = match.group("key")
        if match.group("sep") is not None:
            if not meta.get("기간_시작") and not meta.get("기간_끝"):
                if match.group("year"):
                    if meta.get("기간"):
                        return str(meta["기간"]) + " 귀속"
                    year = meta.get("귀속연도")
                    return f"{year}년 귀속" if year else "귀속연도 미입력"
                return str(meta.get("기간") or meta.get("과세기간") or "사업연도 미입력")
            return (str(meta.get("기간_시작", "")) + match.group("sep")
                    + str(meta.get("기간_끝", "")) + (match.group("year") or ""))
        path = match.group("path")
        if key == "입력" and path:
            return _fmt_input_val(input_map.get(path))
        if key in ("결과", "계산") and path:
            value = tool_value(res, f"{key}.{path}")
            return "" if isinstance(value, (dict, list)) else _fmt_input_val(value)
        return str(meta.get(key, "기업업무추진비" if key == "계정과목" else ""))

    pattern = r"\{\{기간_시작\}\}(?P<sep>\s*~\s*)\{\{기간_끝\}\}(?P<year> 귀속)?|\{\{(?P<key>\w+)(?:\.(?P<path>[^}]+))?\}\}"
    out = _re.sub(pattern, replace, t)

    # 법인명 등이 비어 끝에 남은 구분점(' · ') 제거
    out = _re.sub(r"\s*·\s*$", "", out)

    return out


_REV_RE = _re.compile(r"\s*<개정\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*>")


def strip_late_revision(txt: str, deadline) -> tuple[str, str | None]:
    """서식 머리의 '<개정 YYYY. M. D.>'가 신고기한(deadline, datetime.date)보다 뒤면 그 표기를 뺀다.

    그 과세기간 신고 때 쓰던 서식 판이 아니므로 개정일을 찍지 않는다(서식 모양은 현행). 뺀 개정일 문자열을 함께 돌려준다."""
    if not txt or deadline is None:
        return txt, None
    m = _REV_RE.search(txt)
    if not m:
        return txt, None
    import datetime as _dt
    try:
        rev = _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return txt, None
    if rev <= deadline:
        return txt, None
    return txt.replace(m.group(0), "", 1), m.group(0).strip()


# ── 메인 렌더러 ──
def render_form_sheet(ws, tpl: dict, res: dict | None, input_map: dict[str, Any],
                      sheet_name_map: dict[str, str],
                      slot_map_all: dict[str, str] | None = None,
                      slot_map_cross: dict[tuple[str, str], tuple[str, str]] | None = None,
                      tkey_override: str | None = None,
                      call_idx: int | None = None,
                      company: str = "",
                      period: str = "",
                      biz_no: str = "",
                      source_data: dict[str, list[dict]] | None = None,
                      all_slots: dict[str, dict[str, tuple[str, str]]] | None = None,
                      label: str = "",
                      과세기간: str = "",
                      templates: dict[str, dict] | None = None,
                      results: dict[str, Any] | None = None,
                      other_calls: dict[str, tuple[int, dict]] | None = None,
                      form_deadline: Any = None,
                      귀속연도: Any = None) -> dict:
    """폼 템플릿 JSON을 엑셀 시트로 렌더링한다. (SPEC_form_templates 3절)

    렌더러의 slot 수식·table 열 수식·문구·검증 값은 모두 tool_value·resolve_formula·fill_text
    세 함수만 써서 처리한다. (SPEC_form_resolver)

    - slot `from_tool`: 그 칸은 이 틀의 call이 아니라 other_calls[도구] = (call_idx, 결과)로 푼다(없으면 빈칸).
    - slot `needs`: 나열한 도구가 other_calls에 모두 있을 때만 쓴다. `needs_source`: 그 표 source에 행이 있을 때만.
    - 틀 `check_block_row`: 도구 값·확인을 오른쪽 열 대신 서식 아래(그 행부터) 표로 쓴다 — 오른쪽 서식 줄과 겹쳐 보이지 않게.
    - form_deadline(신고기한)보다 뒤에 개정된 서식이면 머리의 '<개정 …>' 표기를 뺀다.
    돌려주는 값: {"개정일_생략": 뺀 개정일 표기 또는 None}.
    """
    info: dict[str, Any] = {"개정일_생략": None}
    other_calls = other_calls or {}
    if tkey_override is None:
        tpl["key"]   # 필수 칸 — 없으면 KeyError
    local_slot_map = {s["id"]: s["cell"] for s in tpl.get("slots", [])}

    def _slot_on(s: dict) -> bool:
        if s.get("from_tool") and s["from_tool"] not in other_calls:
            return False
        if any(t not in other_calls for t in s.get("needs", [])):
            return False
        if s.get("needs_source") and not (source_data or {}).get(s["needs_source"]):
            return False
        return True

    def _slot_res(s: dict) -> tuple[Any, Any]:
        """slot을 풀 (call_idx, 결과) — from_tool이면 그 도구 call."""
        if s.get("from_tool"):
            return other_calls[s["from_tool"]]
        return call_idx, res

    if not ws.title.startswith(tpl["sheet"]):
        ws.title = tpl["sheet"]  # 같은 틀 둘째 call은 호출 쪽이 붙인 " (2)" 이름 유지

    # ── 기간 파싱 (fill_text용 meta 구성) ──
    d1, d2 = "", ""
    if period:
        parts = period.split("~", 1)
        if len(parts) == 2:
            d1, d2 = parts[0].strip(), parts[1].strip()

    meta: dict[str, Any] = {
        "법인명": company,
        "사업자등록번호": biz_no,
        "기간": (period or "").strip(),
        "기간_시작": d1,
        "기간_끝": d2,
        "계정과목": "기업업무추진비",
        "label": label,
        "과세기간": 과세기간,
        "귀속연도": 귀속연도,
    }

    # ── 열 너비 ──
    for col, w in tpl.get("widths", {}).items():
        ws.column_dimensions[col].width = w

    # ── 행 높이: default_row_height → print_area 모든 행 → row_heights 덮어쓰기 ──
    if tpl.get("default_row_height"):
        pa = tpl.get("print_area", "")
        if pa:
            _, _, pa_rs, pa_re = _parse_range(pa)
            for ri in range(pa_rs, pa_re + 1):
                ws.row_dimensions[ri].height = tpl["default_row_height"]
    for row_s, h in tpl.get("row_heights", {}).items():
        ws.row_dimensions[int(row_s)].height = h

    # ── 셀 채우기 (문구) — fill_text 사용, 셀 단위 fill 적용 ──
    from .workbook_blend import as_text

    for mc in tpl.get("cells", []):
        rng_s = mc["r"]
        txt = fill_text(mc.get("t"), res=res, meta=meta)
        txt, dropped = strip_late_revision(txt, form_deadline)
        if dropped:
            info["개정일_생략"] = dropped
        al = AL_MAP.get(mc.get("al", "l"), mc.get("al", "l"))
        font = Font(name="맑은 고딕",
                    size=mc.get("size") if mc.get("size") else 10,
                    bold=mc.get("bold", False))
        cell_fill = mc.get("fill")
        if cell_fill is not None:
            fill = cell_fill if isinstance(cell_fill, PatternFill) else PatternFill("solid", fgColor=cell_fill)
        if ":" in rng_s:
            c1, c2 = rng_s.split(":")
            ws.merge_cells(rng_s)
            ws[c1].value = txt
            as_text(ws[c1])
            ws[c1].alignment = Alignment(horizontal=al, vertical="center", wrap_text=True)
            ws[c1].font = font
            if cell_fill is not None:
                cs, ce, rs, re_ = _parse_range(rng_s)
                for ci in range(cs, ce + 1):
                    for ri in range(rs, re_ + 1):
                        ws.cell(ri, ci).fill = fill
        else:
            ws[rng_s].value = txt
            as_text(ws[rng_s])
            ws[rng_s].alignment = Alignment(horizontal=al, vertical="center", wrap_text=True)
            ws[rng_s].font = font
            if cell_fill is not None:
                ws[rng_s].fill = fill

    # ── 괘선(box) — 모든 칸 얇은 선 ──
    thin = Side(style="thin")
    medium = Side(style="medium")
    for rng_s in tpl.get("box", []):
        cs, ce, rs, re_ = _parse_range(rng_s)
        for ci in range(cs, ce + 1):
            for ri in range(rs, re_ + 1):
                cell = ws.cell(ri, ci)
                cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # ── 바깥 테두리(outer) — 굵은 선 ──
    for rng_s in tpl.get("outer", []):
        cs, ce, rs, re_ = _parse_range(rng_s)
        for ci in range(cs, ce + 1):
            for ri in range(rs, re_ + 1):
                cell = ws.cell(ri, ci)
                left_b = medium if ci == cs else cell.border.left
                right_b = medium if ci == ce else cell.border.right
                top_b = medium if ri == rs else cell.border.top
                bottom_b = medium if ri == re_ else cell.border.bottom
                cell.border = Border(left=left_b, right=right_b, top=top_b, bottom=bottom_b)

    # ── 틀 fill(회색 칸) 적용 ──
    for rng_s, color in tpl.get("fill", {}).items():
        cs, ce, rs, re_ = _parse_range(rng_s)
        fill = color if isinstance(color, PatternFill) else PatternFill("solid", fgColor=color)
        for ci in range(cs, ce + 1):
            for ri in range(rs, re_ + 1):
                ws.cell(ri, ci).fill = fill

    # ── 슬롯(수식) 처리 — resolve_formula 사용 ──
    cross_map: dict[tuple[str, str], tuple[str, str]] = dict(slot_map_cross) if slot_map_cross else {}

    for s in tpl.get("slots", []):
        cell_addr = s["cell"]
        f = s.get("f", "")
        if not f or not _slot_on(s):
            continue
        # merge 키 처리 (슬롯용 병합 셀)
        if s.get("merge"):
            ws.merge_cells(s["merge"])
        s_idx, s_res = _slot_res(s)
        if s_idx is not None:
            f_rendered = resolve_formula(f, res=s_res, call_idx=s_idx,
                                         local=local_slot_map, cross=cross_map,
                                         sheet_name_map=sheet_name_map, all_slots=all_slots,
                                         templates=templates, results=results)
        else:
            # call_idx 없으면 {id}만 치환 (local_slot_map 사용)
            def _local_only(m: _re.Match) -> str:
                rest = m.group(1)
                if rest in local_slot_map:
                    return local_slot_map[rest]
                raise KeyError(f"알 수 없는 slot id '{rest}' (call_idx 없음)")
            f_rendered = _re.sub(r"\{([^}]+)\}", _local_only, f)
        ws[cell_addr].value = f_rendered
        ws[cell_addr].font = Font(name="맑은 고딕", size=10)

    # ── 반복 행 tables 렌더링 ──
    for tbl in tpl.get("tables", []):
        tbl_id = tbl["id"]
        source_name = tbl["source"]
        first_row = tbl["first_row"]
        max_rows = tbl["max_rows"]
        cols = tbl["cols"]
        center_cols = set(tbl.get("center", []))
        source_rows = (source_data or {}).get(source_name, [])
        step = int(tbl.get("step", 1))  # 한 source 행이 차지하는 서식 행 수(별지26(갑) 상단·하단 2행)
        if len(source_rows) > max_rows:
            raise ValueError(f"table '{tbl_id}': source 행 {len(source_rows)}개 > max_rows {max_rows}")
        for ri, src_row in enumerate(source_rows):
            base_row = first_row + ri * step
            for col_key, col_spec in cols.items():
                # 열 키 'D' 또는 'D+1'(같은 source 행의 아래 칸 — 서식 하단 칸)
                m_col = _re.match(r"^([A-Z]+)(?:\+(\d+))?$", col_key)
                if not m_col:
                    raise ValueError(f"table '{tbl_id}': 열 키 '{col_key}' 형식 오류")
                col_letter = m_col.group(1)
                row_num = base_row + int(m_col.group(2) or 0)
                cell_addr = f"{col_letter}{row_num}"
                if isinstance(col_spec, str) and col_spec.startswith("="):
                    # 수식 열: {r}→row_num(문자열), {i}→ri+1(문자열), {p}·{n}→위·아래 행, resolve_formula
                    # local_slot_map의 slot id도 참조 가능 (예: {비율} → C7)
                    formula_tpl = col_spec
                    local_tbl = {"r": str(row_num), "i": str(ri + 1), "p": str(row_num - 1), "n": str(row_num + 1)}
                    local_tbl.update(local_slot_map)
                    f_resolved = resolve_formula(formula_tpl, res=res, call_idx=call_idx if call_idx is not None else 0,
                                                 local=local_tbl, cross=cross_map,
                                                 sheet_name_map=sheet_name_map, all_slots=all_slots,
                                                 templates=templates, results=results)
                    ws[cell_addr].value = f_resolved
                else:
                    # 값 열: source 행의 키 값
                    key = col_spec
                    val = src_row.get(key)
                    if isinstance(val, (int, float)):
                        ws[cell_addr].value = val
                    elif isinstance(val, str) and val.startswith("="):
                        # source 값이 수식 문자열: resolve_formula
                        local_tbl2 = {"r": str(row_num), "i": str(ri + 1), "p": str(row_num - 1), "n": str(row_num + 1)}
                        local_tbl2.update(local_slot_map)
                        f_resolved = resolve_formula(val, res=res, call_idx=call_idx if call_idx is not None else 0,
                                                     local=local_tbl2, cross=cross_map,
                                                     sheet_name_map=sheet_name_map, all_slots=all_slots,
                                                     templates=templates, results=results)
                        ws[cell_addr].value = f_resolved
                    else:
                        ws[cell_addr].value = val if val is not None else ""
                # center 정렬 적용
                if col_letter in center_cols or (isinstance(col_spec, str) and col_spec in center_cols):
                    ws[cell_addr].alignment = Alignment(horizontal="center", vertical="center")
                else:
                    ws[cell_addr].alignment = Alignment(horizontal="left", vertical="center")
                ws[cell_addr].font = Font(name="맑은 고딕", size=10)

    # ── 금액 열 서식 — slots 작성 후 적용, formats{셀:서식} 우선 ──
    formats = tpl.get("formats", {})
    for col_l in tpl.get("amount_cols", []):
        ci = ord(col_l) - 64
        pa = tpl.get("print_area", "")
        if pa:
            _, _, pa_rs, pa_re = _parse_range(pa)
            for ri in range(pa_rs, pa_re + 1):
                c = ws.cell(ri, ci)
                if tpl.get("amount_only_numbers") and not (
                        isinstance(c.value, (int, float)) or (isinstance(c.value, str) and c.value.startswith("="))):
                    continue  # 틀이 원하면 금액 열의 문구 칸(코드·기간 표기)은 문구 정렬 유지
                # 금액·수식 칸만(문구 칸 — 머리·'합 계' — 은 틀 정렬 유지)
                if c.value is not None and not (isinstance(c.value, str) and not c.value.startswith("=")):
                    cell_addr = f"{_col_letter(ci)}{ri}"
                    if cell_addr in formats:
                        c.number_format = formats[cell_addr]
                    else:
                        c.number_format = MONEY_FMT
                    c.alignment = Alignment(horizontal="right", vertical="center")

    # ── 검증 칸(check_col) — tool_value 사용 ──
    # slot별 check_col: slot에 check_col이 있으면 그 열, 없으면 틀의 check_col.
    # 각 check_col 위치마다 "도구 값"/"확인" 헤더와 검증 수식을 작성.
    tpl_check_col = tpl.get("check_col", "")
    # check_optional: 입력이 있을 때만 생기는 값(별지22 정산)은 도구 값이 없으면 검증 칸을 만들지 않는다
    check_rows = [s for s in tpl["slots"] if s.get("check") and _slot_on(s)
                  and not (s.get("check_optional") and tool_value(_slot_res(s)[1], s["check"]) is None)]
    block_row = tpl.get("check_block_row")
    if check_rows and block_row:
        # 서식 아래 표: 서식 줄 | 도구 값 | 확인 — 같은 행 오른쪽 서식 줄(예: 별지3 136·139)과 섞이지 않게
        hdr_font = Font(name="맑은 고딕", size=9, bold=True)
        r0 = int(block_row)
        ws.cell(r0, 1, "도구 확인 — 서식 칸과 계산 도구 값 대조(서식 밖)").font = hdr_font
        lab_c, val_c, ok_c = tpl.get("check_block_cols", ["D", "F", "J"])
        for c_l, h in ((lab_c, "서식 줄(칸)"), (val_c, "도구 값"), (ok_c, "확인")):
            ws[f"{c_l}{r0 + 1}"].value = h
            ws[f"{c_l}{r0 + 1}"].font = hdr_font
            ws[f"{c_l}{r0 + 1}"].alignment = Alignment(horizontal="center", vertical="center")
        rr = r0 + 2
        for s in check_rows:
            cell_addr = s["cell"]
            tool_val = tool_value(_slot_res(s)[1], s["check"])
            ws[f"{lab_c}{rr}"].value = f"{s.get('label') or s['id']} ({cell_addr})"
            ws[f"{lab_c}{rr}"].font = Font(name="맑은 고딕", size=9)
            tv = ws[f"{val_c}{rr}"]
            tv.font = Font(name="맑은 고딕", size=9, color="808080")
            tv.alignment = Alignment(horizontal="right", vertical="center")
            if tool_val is None:
                tv.value = None
            elif isinstance(tool_val, float) and tool_val == float("inf"):
                tv.value = "상한 없음"
            else:
                tv.value = tool_val
                tv.number_format = MONEY_FMT
            ok = ws[f"{ok_c}{rr}"]
            _dg = int(s.get("check_digits", 0))   # 비율 칸은 소수 자리까지 대조(기본 원 단위)
            ok.value = (f'=IF(ROUND({cell_addr},{_dg})=ROUND(IF(ISNUMBER({val_c}{rr}),{val_c}{rr},0),{_dg}),'
                        f'"일치","확인 필요")')
            ok.font = Font(name="맑은 고딕", size=9)
            ok.alignment = Alignment(horizontal="center", vertical="center")
            rr += 1
        if tpl.get("block_note"):
            ws.cell(rr, 1, tpl["block_note"]).font = Font(name="맑은 고딕", size=8, color="808080")
        check_rows = []
    if check_rows and (tpl_check_col or any(s.get("check_col") for s in check_rows)):
        # slot별 check_col 수집 (중복 제거, 정렬)
        check_col_positions: list[str] = []
        for s in check_rows:
            cc = s.get("check_col") or tpl_check_col
            if cc and cc not in check_col_positions:
                check_col_positions.append(cc)
        check_col_positions.sort(key=lambda c: ord(c) - 64)
        # 각 check_col 위치마다 헤더 작성
        for cc in check_col_positions:
            cci = ord(cc) - 64
            first_r = min(_parse_cell(s["cell"])[0] for s in check_rows
                         if (s.get("check_col") or tpl_check_col) == cc)
            ws.cell(first_r - 1, cci, "도구 값").font = Font(name="맑은 고딕", size=9, bold=True)
            ws.cell(first_r - 1, cci).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(first_r - 1, cci + 1, "확인").font = Font(name="맑은 고딕", size=9, bold=True)
            ws.cell(first_r - 1, cci + 1).alignment = Alignment(horizontal="center", vertical="center")
            # 도구 값 열은 억 단위 금액도 "####"로 가리지 않게
            ws.column_dimensions[cc].width = max(ws.column_dimensions[cc].width or 0, 16)
        # 각 슬롯마다 해당 check_col 위치에 도구 값·확인 수식 작성
        for s in check_rows:
            cell_addr = s["cell"]
            r = _parse_cell(cell_addr)[0]
            check_path = s["check"]
            cc = s.get("check_col") or tpl_check_col
            cci = ord(cc) - 64
            tool_val = tool_value(_slot_res(s)[1], check_path)
            tv_cell = ws.cell(r, cci)
            tv_cell.font = Font(name="맑은 고딕", size=9, color="808080")
            tv_cell.alignment = Alignment(horizontal="right", vertical="center")
            if tool_val is None:
                tv_cell.value = None
            elif isinstance(tool_val, float) and tool_val == float("inf"):
                tv_cell.value = "상한 없음"
            else:
                tv_cell.value = tool_val
                tv_cell.number_format = ("0." + "0" * max(0, int(s.get("check_digits")) - 2) + "%") if s.get("check_digits") else MONEY_FMT   # 대조 자릿수와 같은 표시(소수 n자리 = 백분율 n−2자리)
            amt_col_letter = _col_letter(_parse_cell(cell_addr)[1])
            _dg = int(s.get("check_digits", 0))   # 비율 칸은 소수 자리까지 대조(기본 원 단위)
            ws.cell(r, cci + 1,
                    f'=IF(ROUND({amt_col_letter}{r},{_dg})=ROUND(IF(ISNUMBER({cc}{r}),{cc}{r},0),{_dg}),"일치","확인 필요")')
            ws.cell(r, cci + 1).font = Font(name="맑은 고딕", size=9)
            ws.cell(r, cci + 1).alignment = Alignment(horizontal="center", vertical="center")

    # ── 인쇄 영역, 눈금선, 페이지 설정 ──
    if tpl.get("print_area"):
        ws.print_area = tpl["print_area"]
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = tpl.get("fit_height", 1)
    ws.page_setup.paperSize = 9  # A4
    # 행 페이지 나누기
    for rb in tpl.get("row_breaks", []):
        ws.row_breaks.append(Break(id=rb))
    return info


def _load_form_templates() -> dict[str, list[dict]]:
    """form_templates JSON 디렉터리에서 도구별 템플릿 목록을 로드한다 (모듈 수준 캐시)."""
    result: dict[str, list[dict]] = {}
    for tpl in _read_template_files():
        # `tools`: 같은 서식 칸을 여러 도구가 채울 때(신고서 (4)란 ← 간주공급·면세전용) — 도구마다 같은 틀을 등록
        for tool in tpl.get("tools") or [tpl.get("tool", "")]:
            if tool:
                result.setdefault(tool, []).append(tpl)
    return result


# ── 별지 제26호서식(갑)·(을) source (nonbusiness_interest_disallowance 결과 → 표 행) ──
_NB_EXCLUDED_LOANS = ("기업구매자금", "금융회사제외차입금")  # 영 제53조④ — 총차입금에서 제외, 서식 2.에 적지 않음


def _nb_date(s: str) -> str:
    """'2025-05-01' → '2025.05.01'(서식 ①연월일 표기)."""
    return s.replace("-", ".") if isinstance(s, str) else s


def nonbusiness_form_data(data: dict | None, args: dict | None) -> dict:
    """적수를 직접 넣은 단순 호출(가지급금 판정 없음 — 도구 결과에 `계산` 없음)이면 서식 칸용 `계산`을 args로 채운 사본.
    도구 출력은 그대로 두고(하위 호환) 내보내기에서만 쓴다. 판정 호출(`계산` 있음)은 그대로 반환."""
    data = data or {}
    if isinstance(data.get("계산"), dict):
        return data
    args = args or {}
    loans = [{"차입금": i, "구분": "일반", "지급이자": int(l.get("interest", 0)), "적수": int(l.get("jeoksu") or 0)}
             for i, l in enumerate(args.get("loans", []) or []) if isinstance(l, dict)]
    calc = {"차입금": loans, "업무무관자산적수": int(args.get("nonbusiness_jeoksu") or 0),
            "가지급금적수_합계": 0, "가수금적수_합계": 0, "가수금_상계초과적수": 0, "불분명이자_합계": 0,
            "적수표": {"가지급금": [], "가수금": []}}
    return {**data, "계산": calc}


def nonbusiness_form_sources(data: dict | None) -> dict[str, list[dict]]:
    """nonbusiness_interest_disallowance 결과(data = {결과, 계산, …})로 별지26 (갑)·(을) 표 source를 만든다.

    - `26_차입금`(갑 2.): 계산.차입금 중 영 제53조④ 제외 차입금 뺀 행. 채권자불분명은 ⑬·⑭ 상단, 비실명은 하단,
      건설자금은 <16>·<17> 상단(작성요령 6·7). 해당 없는 칸은 None(빈칸).
    - `26_업무무관자산`(을 1.): 직접 입력한 업무무관자산 적수가 있으면 한 행(부동산·동산 구분 입력 없음).
    - `26_가지급금`·`26_가수금`(을 3. ⑧·⑨): 계산.적수표 행. ⑤잔액은 사람별 첫 행부터 이어지는 수식.
    """
    calc: Any = (data or {}).get("계산") or {}
    names: dict[Any, Any] = {i.get("이름"): i.get("값") for i in (data or {}).get("계산식_입력") or [] if isinstance(i, dict)}
    loans: list[dict] = []
    for row in calc.get("차입금", []) or []:
        kind = row.get("구분", "일반")
        if kind in _NB_EXCLUDED_LOANS:
            continue
        it = row.get("지급이자", 0)
        j = row.get("적수")
        n = row.get("차입금")
        # ⑪ 적수: 입력 적수 또는 원금 × 일수('입력·가정' 이름) — 값이 같을 때만
        if j is not None and names.get(f"차입금{n}_적수") == j:
            jf = f"=[입력.차입금{n}_적수]"
        elif j is not None and f"차입금{n}_원금" in names and names[f"차입금{n}_원금"] * names.get(f"차입금{n}_일수", 0) == j:
            jf = f"=[입력.차입금{n}_원금]*[입력.차입금{n}_일수]"
        else:
            jf = j
        out = {"이자율": row.get("이자율"), "지급이자": it, "적수": jf,
               "불분명_이자": None, "불분명_적수": None, "비실명_이자": None, "비실명_적수": None,
               "건설_이자": None, "건설_적수": None}
        # ⑬·⑭(<16>·<17>): 같은 줄 ⑩ 지급이자·⑪ 적수(비실명은 서식 아래 칸 → 위 행 참조)
        if kind == "채권자불분명":
            out["불분명_이자"], out["불분명_적수"] = "=B{r}", ("=C{r}" if j is not None else None)
        elif kind == "비실명":
            out["비실명_이자"], out["비실명_적수"] = "=B{p}", ("=C{p}" if j is not None else None)
        elif kind == "건설자금":
            out["건설_이자"], out["건설_적수"] = "=B{r}", ("=C{r}" if j is not None else None)
        loans.append(out)

    assets: list[dict] = []
    nb = calc.get("업무무관자산적수") or 0
    if nb:
        assets.append({"일자": "", "적요": "업무무관자산 적수(직접 입력)", "적수": nb})

    end = names.get("사업연도종료일")

    def _d(ref: str) -> str:
        return f"DATE(VALUE(LEFT({ref},4)),VALUE(MID({ref},6,2)),VALUE(RIGHT({ref},2)))"

    def _ledger(rows: list[dict] | None, deposit: bool) -> list[dict]:
        out, prev = [], None
        rows = list(rows or [])
        for k, r in enumerate(rows):
            who = r.get("이름")
            inc, dec = ("F", "E") if deposit else ("E", "F")
            head = "G{p}+" if who == prev else ""   # 사람이 바뀌면 그 사람 첫 행부터 잔액을 새로 쌓음
            # 경과일수: 같은 사람 다음 행 일자 − 이 행 일자, 그 사람 마지막 행은 사업연도 종료일 − 일자 + 1 (도구 값과 같을 때만)
            days = r.get("일수", 0)
            nxt = rows[k + 1] if k + 1 < len(rows) and rows[k + 1].get("이름") == who else None
            try:
                d0 = _date.fromisoformat(r.get("일자", ""))
                if nxt is not None:
                    if (_date.fromisoformat(nxt.get("일자", "")) - d0).days == days:
                        days = f"={_d('C{n}')}-{_d('C{r}')}"
                elif end and (_date.fromisoformat(end.replace(".", "-")) - d0).days + 1 == days:
                    days = f"={_d('[입력.사업연도종료일]')}-{_d('C{r}')}+1"
            except (TypeError, ValueError):
                pass
            out.append({"일자": _nb_date(r.get("일자", "")), "적요": r.get("적요", ""),
                        "차변": r.get("차변") or None, "대변": r.get("대변") or None,
                        "잔액": f"={head}N({inc}{{r}})-N({dec}{{r}})",
                        "일수": days})
            prev = who
        return out

    table = calc.get("적수표") or {}
    return {"26_차입금": loans, "26_업무무관자산": assets,
            "26_가지급금": _ledger(table.get("가지급금"), False),
            "26_가수금": _ledger(table.get("가수금"), True)}


# ── 부가·증여·원천징수 서식 칸용 입력(내보내기 전용) ──
# 이 도구들은 결과에 `계산식_입력`이 없다. 서식 칸 수식이 '입력·가정' 시트의 이름(호출N_이름)을 가리키도록
# 내보내기에서만 call 입력·도구 값으로 `계산식_입력`을 만든다(도구 출력·계산은 그대로).
_FORM_INPUT_NOTE = "서식 칸용(내보내기)"
_NONRESIDENT_CODE = {"사용료": "61", "인적용역": "42", "기타": "62"}   # 별지 제23호서식(5) 작성방법 4. 소득구분코드
_GIFT_BRACKETS = [(100_000_000, 0.10, 0), (500_000_000, 0.20, 10_000_000), (1_000_000_000, 0.30, 60_000_000),
                  (3_000_000_000, 0.40, 160_000_000), (float("inf"), 0.50, 460_000_000)]   # 상증법 제26조(제56조 준용)


def _inp(name: str, value: Any, desc: str = "") -> dict:
    return {"이름": name, "값": value, "설명": f"{desc} — {_FORM_INPUT_NOTE}" if desc else _FORM_INPUT_NOTE}


def _rate_fraction(r: float) -> tuple[int, int]:
    """1일 이율 → (분자, 분모) 정수 — 엑셀에서 소수 곱셈 오차 없이 쓰려고. 0.00022 → (11, 50000)."""
    from fractions import Fraction
    f = Fraction(str(r)).limit_denominator(10_000_000)
    return f.numerator, f.denominator


def vat_period_text(args: dict | None) -> str:
    """부가 서식 머리 '{year}년 제N기 ( … )' — args의 period('YYYY-1'·'YYYY-2'·'YYYY-2기'), year+period('1기'), supplied_on으로."""
    a = args or {}
    y = h = None
    p = str(a.get("period") or "")
    m = _re.match(r"^(\d{4})-([12])(?:기)?$", p)
    if m:
        y, h = int(m.group(1)), int(m.group(2))
    elif p in ("1기", "2기", "1", "2") and isinstance(a.get("year"), int):
        y, h = a["year"], int(p[0])
    else:
        m = _re.match(r"^(\d{4})-(\d{2})-\d{2}$", str(a.get("supplied_on") or ""))
        if m:
            y, h = int(m.group(1)), 1 if int(m.group(2)) <= 6 else 2
    if y is None:
        return ""
    return f"{y}년 제{h}기 ( {'1월 1일 ~ 6월 30일' if h == 1 else '7월 1일 ~ 12월 31일'} )"


def export_form_inputs(tool: str, args: dict | None, data: dict | None) -> dict | None:
    """내보내기 전용: 도구 결과 data에 서식 칸용 `계산식_입력`(원천징수 납부지연가산세는 `계산식`도)을 덧붙인 사본.
    해당 없는 도구·오류·이미 `계산식_입력`이 있으면 그대로."""
    if not isinstance(data, dict) or "error" in data or data.get("계산식_입력"):
        return data
    a = args or {}
    res: Any = data.get("결과") or {}
    calc: Any = data.get("계산") or {}
    판단: Any = data.get("판단") if isinstance(data.get("판단"), dict) else {}
    out: list[dict] = []
    steps: list[dict] = []
    if tool == "vat_deemed_rent":
        import calendar
        p = a.get("period")
        y = int(str(p)[:4]) if p else 2026
        out = [_inp("보증금", a.get("deposit", 0), "⑭ 보증금"),
               _inp("이자율", res.get("적용_이자율"), "정기예금 이자율(부가규칙 제47조)"),
               _inp("일수", a.get("days", 0), "해당 과세기간 임대 일수"),
               _inp("연일수", 366 if calendar.isleap(y) else 365, "365(윤년 366)")]
    elif tool == "vat_deemed_input_credit":
        out = [_inp("매입가액", res.get("공제대상_매입가액", 0), "⑦ 공제대상 면세농산물등 매입가액"),
               _inp("공제율_분자", res.get("공제율_분자")), _inp("공제율_분모", res.get("공제율_분모")),
               _inp("과세표준", a.get("base") or a.get("taxable_supply") or 0, "⑭ 과세기간 과세표준"),
               _inp("한도율", res.get("한도율") or 0, "⑰ 한도율(예정신고·과세표준 없음이면 0 — 한도 계산 안 함)")]
    elif tool == "vat_card_sales_credit":
        from . import vocab
        on = str(a.get("supplied_on") or "")
        if not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", on):
            return data
        y = int(on[:4])
        prior = a.get("prior_year_supply")
        ok = a.get("individual", True) and not (prior is not None and prior > vocab.rule("직전연도_공급가액_한도", y)["한도"])
        caps = rate_rows("vat.card_cap")
        cap = next((r.value for r in reversed(caps) if (y, on) >= (cast(_date, r.start).year, cast(_date, r.start).isoformat())), caps[0].value)
        out = [_inp("발행금액", a.get("amount", 0), "(20) 금액 — 신용카드매출전표등 발행금액"),
               _inp("공제율_천분율", 13, "13/1,000"),
               _inp("연간한도", cap, "연간 한도"),
               _inp("기공제액", a.get("used_this_year", 0), "같은 해 이미 공제받은 금액"),
               _inp("공제대상", 1 if ok else 0, "개인사업자이고 직전 연도 공급가액 한도 이하면 1")]
    elif tool == "vat_deemed_supply_items":
        rows = calc.get("항목별") or []
        out = [_inp(f"항목{i}_과세표준", r.get("과세표준", 0), f"{r.get('항목', '')} ({r.get('거래', '')})")
               for i, r in enumerate(rows, 1)]
        판매 = sum(r.get("과세표준", 0) or 0 for r in rows if r.get("거래") in ("판매", "타사업장반출"))
        out.append(_inp("판매등_과세표준", 판매, "'판매'·'타사업장반출' 항목 합계(세금계산서 발급 여부를 도구가 모름)"))
        out.append(_inp("간주공급_과세표준", (res.get("과세표준") or 0) - 판매, "(4) 기타(정규영수증 외 매출분)"))
    elif tool == "invoice_penalty":
        out = [_inp("공급가액", a.get("supply_amount", 0)), _inp("가산세율", res.get("세율")),
               _inp("가산세유형", a.get("kind", ""))]
    elif tool == "vat_bad_debt_credit":
        out = [_inp("대손금액", a.get("bad_debt_incl_vat", 0), "⑦ 대손금액(부가세 포함)" if not res.get("회수")
                    else "회수한 대손금액(부가세 포함) — 매출세액 가산(부가가치세법 제45조① 단서)")]
    elif tool == "vat_exempt_use_deemed_supply":
        out = [_inp("판매등_과세표준", 0, "면세전용 — 세금계산서 발급분 없음"),
               _inp("간주공급_과세표준", res.get("과세표준") or 0, "(4) 기타 — 면세전용 간주공급(부가가치세법 제10조①)")]
    elif tool == "gift_tax":
        from . import vocab
        gd = str(a.get("gift_date") or "")
        if not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", gd):
            return data
        y, ymd = int(gd[:4]), int(gd.replace("-", ""))
        rel = ((판단.get("관계") or {}).get("결론")) or a.get("relation", "")
        voc = vocab.rule_on("증여재산공제", ymd)          # 증여일 기준 — rule(연도)에 날짜를 넣으면 늘 최신 구간이 잡힌다
        limit = voc.get("직계존속_미성년", 0) if (rel == "직계존속" and a.get("recipient_minor")) else voc.get(rel, 0)
        합산 = bool(판단.get("합산여부"))
        used = (a.get("prior_deduction_used") or 0) + (0 if 합산 else (a.get("prior_deduction_same_donor") or 0))
        base = res.get("과세표준", 0) or 0
        rate, prog = next((r, p) for top, r, p in _GIFT_BRACKETS if base <= top)
        mb = bool(a.get("marriage_birth")) and rel == "직계존속"
        out = [_inp("증여일자", gd, "⑩"),
               _inp("증여재산가액", a.get("gift_value", 0), "⑰"), _inp("비과세재산가액", a.get("nontaxable", 0), "⑱"),
               _inp("과세가액불산입", a.get("excluded", 0), "⑲~㉑ 합계(구분 입력 없음)"),
               _inp("채무액", a.get("assumed_debt", 0), "㉒ 수증자가 인수한 채무"),
               _inp("증여재산가산액", (a.get("prior_gifts_same_donor") or 0) if 합산 else 0, "㉓ 10년 내 동일인 증여 합산(제47조②)"),
               _inp("관계구분", {"배우자": 1, "직계존속": 2, "직계비속": 3, "기타친족": 4}.get(rel, 0),
                    "1 배우자 · 2 직계존속 · 3 직계비속 · 4 그 밖의 친족 · 0 친족 아님"),
               _inp("증여재산공제한도", limit, "제53조 관계별 10년 한도"),
               _inp("기공제액", used, "10년 내 이미 받은 공제(합산하는 같은 증여자분 제외)"),
               _inp("혼인출산한도", vocab.rule_on("혼인출산_증여재산공제", ymd).get("한도", 0) if mb else 0, "제53조의2 한도(해당 없으면 0)"),
               _inp("혼인출산기공제액", (a.get("marriage_birth_used") or 0) if mb else 0),
               _inp("감정평가수수료", res.get("감정평가수수료", 0), "㉝ 공제 한도 적용 후"),
               _inp("과세최저한", vocab.rule("상증_과세최저한", y)["금액"], "과세표준이 이 금액 미만이면 산출세액 0(제55조②)"),
               _inp("세율", rate, "㉟ 과세표준 구간 세율(제26조)"), _inp("누진공제", prog, "구간 누진공제액"),
               _inp("할증율", calc.get("할증율", 0), "㊲ 세대생략 할증(제57조)"),
               _inp("기납부세액", a.get("prior_gift_tax_paid", 0), "㊷ 합산분 기납부세액(입력값)"),
               _inp("그밖의공제감면", a.get("other_credits", 0), "㊺"),
               _inp("신고세액공제율", calc.get("신고세액공제율", 0) if a.get("filed", True) else 0, "㊹ 기한 내 신고면 공제율")]
    elif tool == "nonresident_withholding":
        kind = a.get("income_kind", "")
        out = [_inp("소득종류", kind), _inp("소득구분코드", _NONRESIDENT_CODE.get(kind, ""), "별지 제23호서식(5) ⑨"),
               _inp("거주지국", a.get("residence_country", "")),
               _inp("지급액", res.get("과세표준", a.get("amount", 0)), "지급총액(세금부담 약정이면 역산한 과세표준)"),
               _inp("적용세율", res.get("적용세율"), "min(국내세율, 조약 제한세율)"),
               _inp("조약지방세포함", 1 if str(res.get("조약_대상조세_지방소득세", "")).startswith("포함") else 0,
                    "조약 대상조세에 지방소득세가 들면 1 — 국세분 세율 = 적용세율 × 10/11"),
               _inp("법인여부", 1 if a.get("recipient_type") == "법인" else 0, "1이면 법인세 칸, 0이면 소득세 칸"),
               _inp("거주구분", "[ ] 거주자  [√] 비거주자"),
               _inp("제한세율근거", data.get("근거", "") if a.get("treaty_rate") is not None else "", "조세조약 제한세율 근거(도구 근거 문구)")]
    elif tool == "withholding_tax":
        out = [_inp("소득종류", a.get("kind", "")), _inp("지급액", a.get("amount", 0), "지급액(소득금액)"),
               _inp("적용세율", res.get("세율"), "소득세법 제129조"), _inp("조약지방세포함", 0), _inp("법인여부", 0),
               _inp("거주구분", "[√] 거주자  [ ] 비거주자"), _inp("거주지국", "")]
    elif tool == "withholding_late_payment_penalty":
        if a.get("tax") == "local":      # 지방소득세 특별징수분(지방세기본법 제56조)은 이율·경과조치가 달라 국세 계산식을 붙이지 않는다 — 도구 값 그대로
            return data
        import datetime as _dt
        from .engine import calc_vat as V
        try:        # 기한·납부일은 도구가 휴일을 넘겨 실제로 쓴 날짜(국세기본법 제5조제1항) — 없으면 입력값
            d0 = _dt.date.fromisoformat(str(res.get("법정납부기한(적용)") or a.get("due")))
        except ValueError:
            return data
        segs = V.late_payment_rate_segments((d0 + _dt.timedelta(days=1)).isoformat(), int(res.get("일수") or 0))
        out = [_inp("미납세액", a.get("unpaid_tax", 0), "미납·과소납부 세액")]
        terms = []
        for i, (n, r) in enumerate(segs, 1):
            num, den = _rate_fraction(r)
            out += [_inp(f"일수{i}", n, f"기간 {i} 일수"), _inp(f"이율{i}_분자", num), _inp(f"이율{i}_분모", den, f"1일 이율 {num}/{den}")]
            terms.append(f"미납세액*일수{i}*이율{i}_분자/이율{i}_분모")
        daily = "+".join(terms) or "0"
        try:        # 납부일이 법정납부기한 이내면 1호(3%)도 없음 — 도구와 같게
            late = _dt.date.fromisoformat(str(res.get("납부일·고지일(적용)") or a.get("until"))) > d0 or bool(a.get("notice_due"))
        except ValueError:
            late = True
        fixed = "미납세액*3/100" if late else "0"
        steps = [
            {"이름": "기본가산세", "식": f"ROUNDDOWN({fixed},0)", "값": res.get("3%분"), "설명": "1호: 미납세액 × 3%"},
            {"이름": "일수분", "식": f"ROUNDDOWN({daily},0)", "값": res.get("일수분"),
             "설명": "2호: 미납세액 × 일수 × 1일 이율(국세기본법 시행령 제27조의4, 이율 변경일로 기간 안분)"},
            {"이름": "한도", "식": "ROUNDDOWN(미납세액/10,0)", "값": res.get("한도_10%"), "설명": "납부고지 전 기간 한도 — 미납세액 × 10%"},
            {"이름": "가산세", "식": f"ROUNDDOWN(MIN({fixed}+{daily},미납세액/10),0)", "값": res.get("가산세"),
             "설명": "min(1호 + 2호, 10% 한도), 원 미만 절사(국세기본법 제47조의5①)"},
        ]
        # 납부고지 후분·전체 50% 한도가 있으면 위 식은 '납부고지 전' 금액이다 — 가산세 합계라고 적지 않는다(합계는 결과의 가산세).
        from fractions import Fraction as _Fr
        try:
            u = _Fr(int(a.get("unpaid_tax", 0)))
            pre = int(min((u * 3 / 100 if late else 0) + sum(u * n * _Fr(*_rate_fraction(r)) for n, r in segs), u / 10))
        except (TypeError, ValueError):
            pre = None
        if pre is not None and res.get("가산세") != pre:
            steps[-1] = {"이름": "납부고지_전_가산세", "식": steps[-1]["식"], "값": pre,
                         "설명": "납부고지 전 — min(1호 + 2호, 10% 한도), 원 미만 절사(국세기본법 제47조의5①). 납부고지 후분·전체 50% 한도를 더한 가산세는 결과의 '가산세'(도구 값)"}
    elif tool == "donation_limit":
        from .engine.calc_cit import loss_limit_ratio, YEAR
        y = cast(Any, a.get("year"))
        year = int(y) if y is not None else None
        sme = a.get("sme", True)
        social = a.get("social_enterprise", False)
        if year is not None:
            ytbl = YEAR[min(year, 2026)]
            loss_ratio = loss_limit_ratio(year, sme) if ytbl.get("기부금_결손금한도") else 1.0
            carry_first = ytbl.get("기부금_이월우선", False)
            social_ratio = ytbl.get("기부금_사회적기업_비율")
            _gj = data.get("기준") or {}                       # 도구가 신고일로 고른 값(fy_start·fy_end·filing_date 입력 시)
            if "이월분_먼저" in _gj:
                carry_first = _gj["이월분_먼저"]
            if "사회적기업_비율" in _gj:
                social_ratio = _gj["사회적기업_비율"]
        else:
            loss_ratio = 1.0 if sme else 0.8
            carry_first = True
            social_ratio = 0.2 if social else None
        gen_rate = social_ratio if (social and social_ratio is not None) else 0.1
        out = [_inp("소득금액계", a.get("base_income", 0), "기준소득금액(기부금 손금산입 전 소득)"),
               _inp("이월결손금", min(a.get("carried_loss", 0), int(a.get("base_income", 0) * loss_ratio)),
                        "적용 이월결손금(한도 적용 후)"),
               _inp("특례기부금", a.get("special", 0), "특례기부금 지출액"),
               _inp("일반기부금", a.get("general", 0), "일반기부금 지출액"),
               _inp("특례이월잔액", a.get("special_carry", 0), "특례기부금 이월잔액"),
               _inp("일반이월잔액", a.get("general_carry", 0), "일반기부금 이월잔액"),
               _inp("이월우선", 1 if carry_first else 0, "이월분 먼저 공제 여부(2019 사업연도부터)"),
               _inp("일반한도율", gen_rate, "일반기부금 한도율(사회적기업 연도별: 2017 이전 10%, 2018~2025 20%, 2026~ 30%)")]
        carry_next = res.get("차기이월", {})
        carry_sum = carry_next.get("특례", 0) + carry_next.get("일반", 0)
        # 결과에 별칭 추가 (서식 확인 칸용)
        result = dict(res)
        result["한도초과"] = res.get("한도초과(기타사외유출)")
        result["차기이월_합계"] = carry_sum
        steps = [
            {"이름": "한도초과", "식": str(res.get("한도초과(기타사외유출)")), "값": res.get("한도초과(기타사외유출)"),
             "설명": "한도초과액(기타사외유출)"},
            {"이름": "차기이월_합계", "식": str(carry_sum), "값": carry_sum,
             "설명": "차기이월 특례+일반 합계"},
        ]
        # 계산 단계 값 추가 (계산 시트용)
        calc_steps = dict(calc)
        calc_steps["한도초과"] = res.get("한도초과(기타사외유출)")
        calc_steps["차기이월_합계"] = carry_sum
    elif tool == "business_car_expense":
        plate_text = ""
        acc = a.get("acquisition_cost")
        if acc is not None and acc < 80_000_000:
            plate_text = "해당 없음"
        elif a.get("plate_ok", True):
            plate_text = "부착"
        else:
            plate_text = "미부착"
        from .engine.calc_cit import YEAR
        ytbl = YEAR[min(a.get("year", 2026), 2026)]
        cap = ytbl.get("승용차_상각한도_임대" if a.get("rental_corp") and "승용차_상각한도_임대" in ytbl else "승용차_상각한도", 8_000_000)
        out = [_inp("업무사용비율", res.get("업무사용비율"), "운행기록부 기준 업무사용비율(미작성 시 기준비율)"),
               _inp("취득가액", acc if acc is not None else "", "차량 취득가액(임차는 기준가액)"),
               _inp("보유월수", a.get("months", 12), "해당 사업연도 보유·임차 월수"),
               _inp("감가상각비", a.get("depreciation", 0), "세법상 감가상각비(5년 정액)"),
               _inp("유지비", a.get("upkeep", 0), "유지비(유류·보험·수선 등 합계)"),
               _inp("상각한도", cap, "업무용승용차 감가상각비 한도(임대법인 400만원, 일반 800만원)"),
               _inp("차량번호", "", "차량 번호(빈칸)"),
               _inp("차종", "", "차종(빈칸)"),
               _inp("임차여부", "", "임차 여부(빈칸)"),
               _inp("보험가입", "", "의무보험 가입 여부(빈칸)"),
               _inp("번호판", plate_text, "법인업무용 번호판 부착 여부"),
               _inp("운행기록", "여" if a.get("log_kept") else "부", "운행기록부 작성 여부"),
               _inp("임대법인_해당", "[√]" if a.get("rental_corp") else "[ ]", "부동산임대업 주업 등 특정법인 해당"),
               _inp("임대법인_미해당", "[ ]" if a.get("rental_corp") else "[√]", "부동산임대업 주업 등 특정법인 미해당")]
        # 결과에 별칭 추가 (서식 확인 칸용)
        result = dict(res)
        result["감가상각_사적사용"] = res.get("감가상각 사적사용 손금불산입(상여)")
        result["유지비_업무외사용"] = res.get("유지비 손금불산입(상여)")
        result["감가상각_한도초과"] = res.get("감가상각 한도초과(유보)")
        steps = [
            {"이름": "감가상각_사적사용", "식": str(res.get("감가상각 사적사용 손금불산입(상여)")), "값": res.get("감가상각 사적사용 손금불산입(상여)"),
             "설명": "감가상각비 사적사용분(상여)"},
            {"이름": "유지비_업무외사용", "식": str(res.get("유지비 손금불산입(상여)")), "값": res.get("유지비 손금불산입(상여)"),
             "설명": "유지비 업무외 사용금액(상여)"},
            {"이름": "감가상각_한도초과", "식": str(res.get("감가상각 한도초과(유보)")), "값": res.get("감가상각 한도초과(유보)"),
             "설명": "감가상각비 한도초과액(유보)"},
        ]
    elif tool == "entertainment_limit":
        from .engine.calc_cit import YEAR, ent_term
        y = cast(Any, a.get("year"))
        year = int(y) if y is not None else 2026
        ytbl = YEAR[min(year, 2026)]
        base_sme = ytbl["접대비_기본"]["중소"]
        base_gen = ytbl["접대비_기본"]["일반"]
        rev_tiers = ytbl["접대비_수입"]
        out = [_inp("중소기업여부", 1 if a.get("sme") else 0, "중소기업 여부"),
               _inp("기본한도_중소", base_sme, "기본한도(중소기업)"),
               _inp("기본한도_일반", base_gen, "기본한도(일반)"),
               _inp("월수", a.get("months", 12), "사업연도 월수"),
               _inp("문화금액", a.get("culture", 0), "문화 기업업무추진비 지출액"),
               _inp("일반수입금액", a.get("general_revenue", 0), "일반수입금액(매출액)"),
               _inp("특수관계수입금액", a.get("related_revenue", 0), "특수관계 수입금액"),
               _inp("수입구간1_한도", rev_tiers[0][0], "수입구간1 한도(100억원)"),
               _inp("수입구간1_비율", rev_tiers[0][1], "수입구간1 비율(일반수입금액 기준)"),
               _inp("수입구간2_한도", rev_tiers[1][0], "수입구간2 한도(500억원)"),
               _inp("수입구간2_비율", rev_tiers[1][1], "수입구간2 비율(일반수입금액 기준)"),
               _inp("수입구간3_비율", rev_tiers[2][1], "수입구간3 비율(일반수입금액 기준)"),
               _inp("전통시장등비율", (calc or {}).get("전통시장등비율", ytbl.get("전통시장등_비율", 0)), "전통시장등 추가한도 비율(신고일 기준 — 도구 계산값)"),
               _inp("전통시장등금액", a.get("market", 0), "전통시장·지역사랑상품권·온누리상품권 지출액")]
        # 결과에 별칭 추가 (서식 확인 칸용)
        result = dict(res)
        result["시부인_대상"] = res.get(f"세무상 {ent_term(year)}")
        result["직부인_기타사외유출"] = res.get("직부인(기타사외유출)")
        result["직부인_대표자상여"] = 0
        result["한도초과"] = res.get("한도초과(기타사외유출)")
        result["전통시장_지출"] = a.get("market", 0)
        result["지역사랑상품권_지출"] = 0
        result["온누리상품권_지출"] = 0
        # 계산에도 별칭 추가 (서식 확인 칸용)
        calc_dict = dict(calc)
        calc_dict["기본한도"] = res.get("기본한도")
        calc_dict["수입금액한도"] = res.get("수입금액한도")
        calc_dict["일반한도"] = res.get("일반한도")
        calc_dict["문화한도"] = res.get("문화한도")
        calc_dict["전통시장한도"] = res.get("전통시장한도")
        steps = [
            {"이름": "기본한도", "식": str(res.get("기본한도")), "값": res.get("기본한도"), "설명": "기본한도(월수 반영)"},
            {"이름": "수입금액한도", "식": str(res.get("수입금액한도")), "값": res.get("수입금액한도"), "설명": "수입금액 기준 한도"},
            {"이름": "일반한도", "식": str(res.get("일반한도")), "값": res.get("일반한도"), "설명": "일반한도(기본+수입금액)"},
            {"이름": "문화한도", "식": str(res.get("문화한도")), "값": res.get("문화한도"), "설명": "문화한도초과"},
            {"이름": "전통시장한도", "식": str(res.get("전통시장한도")), "값": res.get("전통시장한도"), "설명": "전통시장등 추가한도"},
            {"이름": "시부인_대상", "식": f"결과.시부인_대상", "값": res.get(f"세무상 {ent_term(year)}"),
             "설명": "세무상 기업업무추진비(직부인 차감 전)"},
            {"이름": "직부인_기타사외유출", "식": str(res.get("직부인_기타사외유출")), "값": res.get("직부인(기타사외유출)"),
             "설명": "직부인(기타사외유출)"},
            {"이름": "직부인_대표자상여", "식": str(res.get("직부인_대표자상여")), "값": 0, "설명": "직위인 대표자상여(0)"},
            {"이름": "한도초과", "식": str(res.get("한도초과")), "값": res.get("한도초과(기타사외유출)"),
             "설명": "한도초과액(기타사외유출)"},
            {"이름": "전통시장_지출", "식": str(res.get("전통시장_지출")), "값": a.get("market", 0),
             "설명": "전통시장·지역사랑상품권·온누리상품권 지출액"},
            {"이름": "지역사랑상품권_지출", "식": str(res.get("지역사랑상품권_지출")), "값": 0, "설명": "지역사랑상품권 지출액(0)"},
            {"이름": "온누리상품권_지출", "식": str(res.get("온누리상품권_지출")), "값": 0, "설명": "온누리상품권 지출액(0)"},
        ]
    if not out:
        return data
    for st in steps:        # 식이 엑셀 수식이 아니면(값이 없어 "None", 이름 없는 "결과.…") 값을 그대로 적는다 — 수식 칸에 #NAME?이 나지 않게
        f = str(st.get("식"))
        if f == "None" or f.startswith("결과."):
            v = st.get("값")
            st["식"] = str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else "0"
    new_data = dict(data)
    new_data["계산식_입력"] = out
    if steps:
        new_data["계산식"] = steps
    # 결과에 별칭 추가 (donation_limit, entertainment_limit, business_car_expense)
    if tool in ("donation_limit", "entertainment_limit", "business_car_expense") and isinstance(new_data.get("결과"), dict):
        new_data["결과"] = result
        if tool == "entertainment_limit":
            new_data["계산"] = calc_dict
        elif tool == "donation_limit":
            new_data["계산"] = calc_steps
    return new_data


def _bp(r: float) -> int:
    """세율(소수) → 만분율 정수(0.19 → 1900). 서식 세액 수식은 만분율 정수로 곱해 부동소수 오차 없이 원 단위로 맞춘다."""
    return int(round(r * 10000))


def _tier_inputs(prefix: str, tiers: list, n: int, what: str) -> list[dict]:
    """구간표 [(상한, 세율)…] → n구간 입력(상한 n−1개·세율 n개, 만분율). 구간이 n보다 적으면 마지막 구간을 되풀이(차이 0)."""
    caps = [c for c, _ in tiers][:-1]
    rates = [r for _, r in tiers]
    while len(rates) < n:
        caps.append(caps[-1] if caps else 0)
        rates.append(rates[-1])
    out = [_inp(f"{prefix}_구간{k + 1}_상한", caps[k], f"{what} {k + 1}구간 상한(원)") for k in range(n - 1)]
    out += [_inp(f"{prefix}율{k + 1}_만분율", _bp(rates[k]), f"{what} {k + 1}구간 세율 {rates[k] * 100:g}% (만분율)") for k in range(n)]
    return out


def form_cell_inputs(tool: str, args: dict | None, data: dict | None) -> dict | None:
    """내보내기 전용: 서식 금액 칸이 숫자 대신 '입력·가정' 이름·앞 칸을 가리키도록 `계산식_입력`에 이름을 덧붙인 사본
    (export_form_inputs 뒤에 부름. 이미 있는 이름은 그대로). 법정 세율·구간은 그 사업연도 연도표 값. 도구 출력은 그대로."""
    if not isinstance(data, dict) or "error" in data:
        return data
    a = args or {}
    res: Any = data.get("결과") if isinstance(data.get("결과"), dict) else {}
    calc: Any = data.get("계산") if isinstance(data.get("계산"), dict) else {}
    add: list[dict] = []
    new_data = dict(data)
    if tool in ("corporate_tax", "minimum_tax_adjustment"):
        from .engine.calc_cit import YEAR as _CY
        y: Any = a.get("year")
        table_year = _LINKED_TAX_YEARS.get(y, y)
        if table_year in _CY:
            if tool == "corporate_tax":
                add.append(_inp("과세표준", a.get("base", res.get("과세표준", 0)), "법인세 과세표준(별지3 112)"))
            add.append(_inp("사업연도월수", a.get("months", 12) or 12, "사업연도 월수(1년 미만이면 연 환산)"))
            add += _tier_inputs("법인세", _CY[table_year]["세율"], 4, f"{y} 사업연도 법인세율(법인세법 제55조①)")
            if tool == "minimum_tax_adjustment":
                mt = _CY[table_year]["최저한세"]
                sme, grace = a.get("sme", True), int(a.get("grace_year") or 0)
                if sme or grace:
                    r = mt["중소"] if sme else (mt["유예1_3"] if grace <= 3 else mt["유예4_5"])
                    tiers, what = [(mt["일반"][0][0], r), (mt["일반"][1][0], r), (float("inf"), r)], "최저한세율(중소·유예, 단일)"
                else:
                    tiers, what = mt["일반"], "최저한세율(일반, 조특법 제132조①)"
                add += _tier_inputs("최저한세", tiers, 3, f"{y} {what}")
                sr = res.get("세율") if isinstance(res.get("세율"), dict) else {}
                add += [_inp("세율_감면후", sr.get("감면후"), "121② 세율(과세표준에 걸린 가장 높은 구간)"),
                        _inp("세율_최저한세", sr.get("최저한세"), "121③ 최저한세율")]
                배제: dict[Any, Any] = {}
                for b in res.get("배제_내역") or []:
                    배제.setdefault(b.get("코드"), b.get("배제액", 0))       # 도구와 같게 코드별 첫 배제액
                for code, v in (res.get("별지8") or {}).items():
                    for k in ("대상세액", "전기이월액", "당기발생액"):
                        if k in v:
                            add.append(_inp(f"별지8_{code}_{k}", v[k], f"별지8(갑) 코드 {code} {k}"))
                    add.append(_inp(f"별지8_{code}_배제액", 배제.get(code, 0), f"별지8(갑) 코드 {code} 최저한세 배제액(조특법 제132조)"))
    elif tool == "entertainment_adjustment":
        for k, d in (("전통시장_지출", "⑪ 전통시장 지출"), ("지역사랑상품권_지출", "⑫ 지역사랑상품권 지출"),
                     ("온누리상품권_지출", "⑬ 온누리상품권 지출")):
            if isinstance(calc.get(k), (int, float)):
                add.append(_inp(k, calc[k], f"별지23(갑) {d}(장부 항목 중 그 성격 합계)"))
    elif tool == "retirement_allowance_adjustment":
        if a.get("succeeded_disallowed"):
            add.append(_inp("승계부인누계", a["succeeded_disallowed"], "합병 등으로 승계한 부인누계(유보)"))
        if calc.get("퇴직연금충당금_상계"):
            add.append(_inp("연금충당금_상계", calc["퇴직연금충당금_상계"], "퇴직연금충당금 상계액(퇴직급여충당금 유보에서 뺌)"))
    elif tool == "common_input_tax":
        if isinstance(calc.get("공통매입세액_과세기간합계"), (int, float)):
            add.append(_inp("공통매입세액", calc["공통매입세액_과세기간합계"], "⑪ 공통매입세액(장부 사용처 '공통' 매입세액 합계)"))
    elif tool == "nonbusiness_interest_disallowance":
        for i, l in enumerate(a.get("loans") or []):
            if not isinstance(l, dict):
                continue
            if l.get("jeoksu") is not None:
                add.append(_inp(f"차입금{i}_적수", int(l["jeoksu"]), f"차입금 {i + 1} 적수(입력)"))
            elif l.get("principal") is not None and l.get("days") is not None:
                add += [_inp(f"차입금{i}_원금", int(l["principal"]), f"차입금 {i + 1} 원금"),
                        _inp(f"차입금{i}_일수", int(l["days"]), f"차입금 {i + 1} 일수")]
        fy = str(calc.get("사업연도") or "")
        if "~" in fy:
            add.append(_inp("사업연도종료일", _nb_date(fy.split("~")[1].strip()), "사업연도 종료일(별지26(을) 경과일수)"))
    elif tool == "bad_debt_adjustment":
        rows = (data.get("서식_표") or {}).get("34_대손금")
        if rows:
            add.append(_inp("비망가액", 1000, "부도어음·수표 비망가액 1,000원(법인세법 시행령 제19조의2②)"))
            new_rows = []
            for r in rows:
                r = dict(r)
                amt, cs, cb = r.get("금액", 0), r.get("상계_시인", 0), r.get("상계_부인", 0)
                js, jb = r.get("손비_시인", 0), r.get("손비_부인", 0)
                인정 = cs + js
                if 인정 == amt:
                    r["손비_시인"] = "=E{r}-G{r}"
                elif 인정 == amt - 1000 and r.get("비고") == "1천원 비망":
                    r["손비_시인"] = "=E{r}-[입력.비망가액]-G{r}"
                else:
                    new_rows.append(r)
                    continue
                if jb == amt - cs - cb - js:
                    r["손비_부인"] = "=E{r}-F{r}-J{r}"
                new_rows.append(r)
            new_data["서식_표"] = {**data["서식_표"], "34_대손금": new_rows}
    if not add and new_data == data:
        return data
    have = {i.get("이름") for i in data.get("계산식_입력") or [] if isinstance(i, dict)}
    new_data["계산식_입력"] = list(data.get("계산식_입력") or []) + [x for x in add if x["이름"] not in have]
    return new_data


# 같은 서식 한 장에 여러 call을 행으로 모으는 틀(틀 `one_sheet`) — 표 source와 합계(도구 값 대조용)
# 신고서(별지 제21호서식) 제4쪽 (29) 가산세액 명세 줄 → (64)부터 0-기준 순번. 작성방법 6쪽 1.나~사·(82)
_INVOICE_LINE = {"지연발급": 1, "지연수취": 2, "미발급": 3, "가공": 3, "지연전송": 4, "미전송": 5,
                 "매출처별합계표_미제출": 6, "매출처별합계표_예정분확정제출": 7, "신용카드매입공제": 18}
_INVOICE_ROWS = 19   # (64)~(82)


def merged_form_sources(tool: str, entries: list[tuple[int, dict, dict]], calls: list[dict] | None = None) -> tuple[dict[str, list[dict]], dict[str, Any], list[str]]:
    """entries = [(call_idx, args, data)] (calls 순서) → (표 source, 합계 {계산 키: 값}, 서식에 넣지 않은 call 메모).
    표 칸은 각 call의 '입력·가정' 이름(호출N_…)을 가리키는 수식."""
    src: dict[str, list[dict]] = {}
    tot: dict[str, Any] = {}
    memo: list[str] = []
    if tool == "vat_deemed_rent":
        # 열: J ⑭ 보증금, L ⑯ 합계(⑰+⑱), M ⑰ 보증금 이자(계), N ⑱ 월 임대료(계)
        src["25_임대"] = [{"보증금": f"=호출{i + 1}_보증금", "합계": "=M{r}+N{r}", "월임대료계": 0,
                          "이자": f"=ROUNDDOWN(ROUND(호출{i + 1}_보증금*호출{i + 1}_이자율*호출{i + 1}_일수/호출{i + 1}_연일수,4),0)"}
                         for i, _, _ in entries]
        tot["간주임대료_합계"] = sum(((d.get("결과") or {}).get("간주임대료") or 0) for _, _, d in entries)
    elif tool == "invoice_penalty":
        amt: dict[int, list[str]] = {}
        tax: dict[int, list[str]] = {}
        tot["가산세_합계"] = 0
        for i, a, d in entries:
            k = _INVOICE_LINE.get(a.get("kind", ""))
            if k is None:
                memo.append(f"호출 {i + 1}: 가산세 유형 '{a.get('kind', '')}' — 신고서 가산세액 명세의 어느 줄인지 작성방법만으로 "
                            f"정할 수 없어 넣지 않음(계산 시트 참고)")
                continue
            n = f"호출{i + 1}_"
            amt.setdefault(k, []).append(f"{n}공급가액")
            tax.setdefault(k, []).append(f"ROUNDDOWN(ROUND({n}공급가액*{n}가산세율,4),0)")
            tot["가산세_합계"] += (d.get("결과") or {}).get("가산세") or 0
        src["21_가산세"] = [{"금액": ("=" + "+".join(amt[k])) if k in amt else None,
                             "세액": ("=" + "+".join(tax[k])) if k in tax else None} for k in range(_INVOICE_ROWS)]
    elif tool in ("vat_deemed_supply_items", "vat_exempt_use_deemed_supply"):
        # 신고서 (4) 기타: 간주공급(개인적공급·사업상증여 등)과 면세전용 call 과세표준 합계
        # 면세전용 call의 assets가 같은 파일의 vat_deemed_supply_items call 중 '면세전용' 항목과
        # 같은 자산(취득일·취득가액 같고 use_date==공급일)이면 중복이므로 (4)란 수식·tot에서 뺌
        def _asset_key(asset):
            return (str(asset.get("취득일", "")), int(asset.get("취득가액", 0) or 0))

        # 1) 모든 vat_deemed_supply_items call의 '면세전용' 항목을
        #    {(취득일, 취득가액, 공급일): entries 내 인덱스} 사전으로 모은다
        item_asset_map: dict[tuple[str, int, str], int] = {}
        for i, args, _ in entries:
            if calls and calls[i].get("tool") == "vat_deemed_supply_items":
                for it in args.get("items") or []:
                    if it.get("거래") == "면세전용":
                        dg = it.get("감가상각") or {}
                        key = (str(dg.get("취득일", "")),
                               int(dg.get("취득가액", 0) or 0),
                               str(dg.get("공급일", "")))
                        item_asset_map[key] = i

        # 2) 면세전용 call마다 자산 키를 사전에서 찾아 판정
        exempt_indices: set[int] = set()  # (4)란에서 제외할 면세전용 call 인덱스들
        for i, args, data in entries:
            if calls and calls[i].get("tool") == "vat_exempt_use_deemed_supply":
                use_date = str(args.get("use_date", ""))
                assets = args.get("assets") or []
                asset_keys = [_asset_key(a) for a in assets]

                # 이 call 자산 중 item_asset_map에 있는 것 찾기
                found: list[tuple[tuple[str, int], int]] = []  # ((취득일, 취득가액), 항목별 call idx)
                for akey in asset_keys:
                    full_key = (akey[0], akey[1], use_date)
                    if full_key in item_asset_map:
                        found.append((akey, item_asset_map[full_key]))

                if len(found) == len(assets) and assets:
                    # 자산 전부 일치 → 이 call 제외, 각 매칭 항목별 call에 대해 메모
                    exempt_indices.add(i)
                    for j in sorted(set(j for _, j in found)):
                        memo.append(
                            f"호출 {i + 1}: 면세전용 자산이 호출 {j + 1} 간주공급 항목별 "
                            f"'면세전용' 항목과 같아 중복 — (4)란에는 한 번만 더함"
                        )
                elif found:
                    # 일부만 일치 → 제외하지 않고 확인 요청 메모(같은 자산의 취득일·취득가액 명시)
                    details = []
                    for akey, j in found:
                        details.append(f"취득일 {akey[0]}·취득가액 {akey[1]}원")
                    for j in sorted(set(j for _, j in found)):
                        memo.append(
                            f"호출 {i + 1}: 면세전용 자산 일부({'·'.join(details)})가 "
                            f"호출 {j + 1} 간주공급 항목별 '면세전용' 항목과 같은 자산 — "
                            f"중복이면 한 call에서 빼고 다시 내보내기"
                        )

        formula_items = []
        tot_합계 = 0
        for i, args, data in entries:
            if i in exempt_indices:
                continue
            formula_items.append(f"호출{i + 1}_간주공급_과세표준")
            tot_합계 += next((x.get("값") or 0 for x in data.get("계산식_입력") or [] if x.get("이름") == "간주공급_과세표준"), 0)
        src["21_간주공급"] = [{"금액": ("=" + "+".join(formula_items)) if formula_items else None}]
        tot["간주공급_합계"] = tot_합계
    elif tool == "vat_bad_debt_credit":
        # 신고서 (8) 대손세액 가감: 공제분 △, 회수분 가산
        terms, total = [], 0
        for i, _, d in entries:
            r = d.get("결과") or {}
            terms.append(("+" if r.get("회수") else "-") + f"ROUNDDOWN(ROUND(호출{i + 1}_대손금액*10/110,4),0)")
            total += (r.get("대손세액") or 0) * (1 if r.get("회수") else -1)
        f = "".join(terms)
        src["21_대손"] = [{"세액": "=" + (f[1:] if f.startswith("+") else f)}]
        tot["대손세액_가감_합계"] = total
    return src, tot, memo
