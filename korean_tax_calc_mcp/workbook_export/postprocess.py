"""사용자 문구를 글자로 보존하고 영문 표기·통합 문서·자유 형식 시트를 차례로 적용한다."""

from typing import Any
from ..engine import errors
from .state import WorkbookState


def _eq_strings(obj, out: set) -> set:
    """중첩 dict·list에서 '='로 시작하는 문자열을 모은다."""
    if isinstance(obj, str):
        if obj.lstrip().startswith(("=", "+", "-", "@")) or obj.startswith(("\t", "\r", "\n")):
            out.add(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _eq_strings(k, out)
            _eq_strings(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _eq_strings(v, out)
    return out


def _labels_as_text(wb, sources) -> int:
    """openpyxl은 '='로 시작하는 문자열을 수식으로 저장한다. 도구 결과·입력에서 온 문구('= 순손익액' 같은 산출 과정 라벨)는
    수식이 아니므로 문자열 칸(앞 따옴표 표시)으로 바꾼다. 서버가 만든 수식은 '=' 뒤에 공백을 두지 않으므로 '= '로 시작하는 칸도 문구로 본다.
    바꾼 칸 수를 돌려준다."""
    from ..workbook_blend import as_text

    texts = _eq_strings(sources, set())
    n = 0
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                v = c.value
                # quotePrefix가 켜진 칸은 앞서 글로 적은 칸 — 값을 다시 적으며(영문 표기 등) 수식으로 바뀌었으면 글로 되돌린다
                if isinstance(v, str) and (v in texts or v.startswith("= ") or c.quotePrefix):
                    was_quoted = c.quotePrefix and c.data_type == "s"
                    as_text(c)
                    n += int(c.quotePrefix and not was_quoted)
    return n


def apply_labels(book: WorkbookState, layout, title, _blend):
    _구실 = None
    if _blend is not None:      # 통합 문서: 기존 시트의 구실을 적어 둠(영문 표기로 이름이 바뀌기 전) — detail로 뒤 시트를 줄일 때 씀
        _계산시트 = {i: book.wb[f"계산 {i + 1}"] for i in range(len(book.results)) if f"계산 {i + 1}" in book.wb.sheetnames}
        _고정 = {n: book.wb[n] if n in book.wb.sheetnames else None for n in ("요약", "목록", "입력·가정", "판단·근거")}
        _구실 = {"calc": _계산시트, "summary": _고정["요약"], "list": _고정["목록"], "inputs": _고정["입력·가정"], "jud": _고정["판단·근거"],
               "forms": [w for w in book.wb.worksheets if w.title not in _고정 and all(w is not x for x in _계산시트.values())]}
    _ren: dict[str, str] = {}
    if book.translator is not None:
        from ..workbook_i18n import apply_english
        _ren = apply_english(book.wb, book.translator, layout=layout, title=title, form_info=book.form_info, results=book.results, guide=_blend is None)
        book.sheet_names = [_ren.get(n, n) for n in book.sheet_names]
        book.warnings.append(None)      # '번역 없음' 한 줄의 자리 — 통합 시트까지 그린 뒤 채운다(근거 구절이 더해질 수 있음)
    elif book.labels is not None:      # 국문: '계산 N' 시트의 항목 이름을 호출자가 준 글로
        from ..workbook_i18n import apply_labels_ko
        apply_labels_ko(book.wb, book.labels)
    return _구실, _ren


def add_blended_sheets(book: WorkbookState, _blend, lang, title, company, period, _detail, _구실, _판단_줄수,
                       _extra, _ren):
    from ..workbook_blend import add_sheets as _blend_add
    try:
        _통합 = _blend_add(
            book.wb, _blend, lang=lang, title=title, company=company, period=period,
            calls=book.calls, results=book.results, label=book.translator.label if book.translator else None,
            cite=book.translator.basis if book.translator else None, detail=_detail, roles=_구실,
            judgement_counts=_판단_줄수, labels=book.labels, extra=_extra,
        )
    except ValueError as e:      # key_figures·issues의 amount가 가리키는 곳을 찾지 못함 — 쓸 수 있는 이름을 알려 줌
        return errors.with_kind({"error": f"입력 확인 필요 — {e}", "안내": "call은 calls의 label 또는 1부터 세는 순번, row·from_row는 그 결과의 줄 이름"}, errors.exception_kind(e))
    if _detail == "full":
        book.sheet_names = _통합["시트"] + [_통합["이름_바꿈"].get(n, n) for n in book.sheet_names]
        if book.translator is not None and _구실["summary"] is not None:      # 영문 시트 안내 표 — 앞에 더한 시트까지 나열
            from ..workbook_i18n import append_guide
            append_guide(_구실["summary"], book.wb, book.translator, form_info=book.form_info, ren={o: _통합["이름_바꿈"].get(n, n) for o, n in _ren.items()},
                         results=book.results, front=_통합["안내"])
    else:
        book.sheet_names = list(book.wb.sheetnames)
    book.warnings += _통합["warnings"]
    return _통합


def add_extra_sheets(book: WorkbookState, _extra, _통합, _detail, lang):
    from ..workbook_extra import draw as _extra_draw, verify as _extra_verify
    from ..workbook_blend import _sheet_name as _blend_sheet_name, _spec as _blend_spec, make_resolver as _make_resolver
    _en = lang == "en"
    if _통합 is not None:
        _names, _at, _resolve = _통합["자유_시트"], _통합["자유_위치"], _통합["resolve"]
    else:       # 기존 출력: 요약 시트 바로 뒤에. 계산 도구 결과 링크는 가리킬 칸이 없어 도구 값을 옮긴다
        _taken: set[str] = set()
        _names, _at = [_blend_sheet_name(book.wb, x["sheet"], _taken) for x in _extra], 1
        _specs: dict[int, Any] = {}

        def _spec_of(i):
            if i not in _specs:
                cd = book.results[i]
                _specs[i] = _blend_spec(cd.get("tool", ""), (book.calls[i] or {}).get("args") or {}, cd.get("data") or {}, book.translator.label if book.translator else (lambda x: x))
            return _specs[i]
        _resolve = _make_resolver(book.calls, book.results, _spec_of, None)
    _before = list(book.wb._sheets)
    try:
        _자유, _자유_경고 = _extra_draw(book.wb, _extra, _names, en=_en, resolve=_resolve)
    except ValueError as e:
        return errors.with_kind({"error": f"입력 확인 필요 — extra_sheets: {e}", "안내": "칸 값 {from_call, from_row}의 from_call은 calls의 label 또는 1부터 세는 순번, from_row는 그 결과의 줄 이름"}, errors.exception_kind(e))
    _why = _extra_verify(book.wb, _names)
    if _why:
        return errors.with_kind({"error": "입력 확인 필요 — " + _why, "안내": "extra_sheets의 수식은 같은 시트의 표 안 칸만 가리킴 — 머리 행 4행, 첫 행 5행, 첫 열 A"})
    _new = [w for w in book.wb._sheets if all(w is not b for b in _before)]
    book.wb._sheets = _before[:_at] + _new + _before[_at:]
    book.wb.active = 0
    if _통합 is None:       # 기존 요약 시트 끝에 범례 한 줄(통합 문서는 요약 시트 범례에 이미 있음)
        _ws0 = book.wb.worksheets[0]
        if _ws0.title in ("요약", "Summary (요약)"):
            from ..workbook_blend import _t as _blend_t
            from openpyxl.styles import Font as _Font
            _ws0.cell(_ws0.max_row + 2, 1, _blend_t("extra_key", _en, s=", ".join(f"'{n}'" for n in _names))).font = _Font(italic=True, size=9, color="555555")
        book.sheet_names = book.sheet_names[:1] + _names + book.sheet_names[1:]
    elif _detail == "full":
        book.sheet_names = book.sheet_names[:_at] + _names + book.sheet_names[_at:]
    else:
        book.sheet_names = list(book.wb.sheetnames)
    book.warnings += _자유_경고
    return _자유, _자유_경고


def translation_warnings(_T, _경고):
    from ..workbook_i18n import UNTRANSLATED_TITLE

    _줄 = (f"{UNTRANSLATED_TITLE}: {len(_T.missing)} label(s) or basis phrase(s) have no glossary entry and are kept in Korean "
          f"(to show them in English pass them in `labels` and call again — do not edit the saved file) — " + "; ".join(_T.missing)) if _T.missing else None
    return [w for w in ((_줄 if w is None else w) for w in _경고) if w]
