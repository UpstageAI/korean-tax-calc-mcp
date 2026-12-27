"""통합 문서를 새 파일에 저장하고 수식 캐시를 채운 뒤 내보내기 결과와 경고를 조립한다."""

import os
from typing import Any
from .state import WorkbookState


# ── export_workbook: 계산 근거 엑셀 내보내기 ─────────────────────────────
_INVALID_NAME_CHARS = frozenset("/\\:*?\"<>|")


def _sanitize_name(s: str) -> str:
    return "".join("_" if c in _INVALID_NAME_CHARS else c for c in s)


def _unique_path(dir_path: str, base_name: str, ext: str = ".xlsx") -> str:
    """이미 있으면 (2), (3)… 접미사를 붙여 새 경로 반환."""
    safe = _sanitize_name(base_name)
    for n in range(1, 1001):
        suffix = "" if n == 1 else f" ({n})"
        candidate = os.path.join(dir_path, safe + suffix + ext)
        if not os.path.lexists(candidate):
            return candidate
    raise ValueError("사용할 수 있는 출력 파일명이 없습니다")


def save_workbook(book: WorkbookState, output_dir, filename, title):
    # ── 저장 ──
    base = filename if filename else title
    fpath = _unique_path(output_dir, base)
    with open(fpath, "xb") as stream:
        book.wb.save(stream)
    # ── 수식 칸에 계산 값(캐시 값)을 써 넣음 — 휴대폰 뷰어·미리보기는 수식을 다시 계산하지 않아 값이 없으면 0·빈칸으로 보임 ──
    from ..workbook_cache import fill_cached_values, uncached_warning
    try:
        _캐시_경고 = uncached_warning(fill_cached_values(book.wb, fpath), "en" if book.translator is not None else "ko")
    except Exception as e:      # 값 쓰기가 실패해도 파일(수식)은 그대로 — Excel에서는 열 때 계산됨
        _캐시_경고 = (f"Stored values could not be written ({type(e).__name__}) — formula cells may show blank or 0 in phone viewers and previews"
                   if book.translator is not None else f"수식 칸의 계산 값을 써 넣지 못함({type(e).__name__}) — 휴대폰 뷰어·미리보기에서 값이 안 보일 수 있음")
    return fpath, _캐시_경고


def export_result(book: WorkbookState, fpath, _통합, _detail, _자유, _자유_경고, _캐시_경고):
    failures = [(number, call) for number, call in enumerate(book.results, 1) if call["error"]]
    out: dict[str, Any] = {
        "결과": {
            "파일": os.path.abspath(fpath),
            "시트": book.sheet_names,
            "call_수": len(book.calls),
            "오류_call": [call["label"] for _, call in failures],
        },
        "근거": "계산 도구 결과 정리(세무 자문 아님)",
    }
    if failures:
        number_key, error_key = ("call_number", "error") if book.translator is not None else ("순번", "오류")
        out["결과"]["오류_call_상세"] = [
            {number_key: number, "label": call["label"], "tool": call["tool"], error_key: call["data"]}
            for number, call in failures
        ]
    if book.translator is not None:   # lang='ko' 결과는 그대로(키를 더하지 않음)
        out["결과"]["lang"] = "en"
        out["결과"]["번역_라벨_수"] = len(book.translator.translated)
        out["결과"]["번역_없음"] = list(book.translator.missing)
        out["warnings"] = book.warnings
    if _통합 is not None:   # 선택 입력이 없으면 결과 키도 그대로
        out["결과"]["통합_시트"] = _통합["시트"]
        out["결과"]["detail"] = _detail
        out["결과"]["시트_안내"] = _통합["시트_안내"]      # 뒤 시트 구성 — 시트에는 찍지 않고 여기로만(호출자에게 하는 말)
        if _detail == "compact" and _통합["서식_수"]:
            out["결과"]["서식_안내"] = f"신고 서식 {_통합['서식_수']}장은 detail='forms'로 받을 수 있음(call별 개별 시트까지는 detail='full')"
        if book.translator is not None:
            out["결과"]["번역_라벨_수"] = len(book.translator.translated)
            out["결과"]["번역_없음"] = list(book.translator.missing)
        if book.warnings:
            out["warnings"] = book.warnings
    if _자유 is not None:      # 자유 형식 시트 — 이름과 칸 자리(다음 호출에서 수식을 고칠 때 쓸 주소)
        out["결과"]["자유_시트"] = _자유
        out["결과"]["자유_시트_안내"] = ("호출자가 넣은 표 — 계산 도구의 검증을 거치지 않음(시트 머리와 요약 범례에 표시). 사용자에게도 이 표가 계산 도구 검증을 거치지 않았음을 밝힘. "
                                 "Preparer's own tables, not verified by the calculation tools (marked on each sheet and on the summary).")
        if _자유_경고 and "warnings" not in out:
            out["warnings"] = book.warnings
    if _캐시_경고:
        out["warnings"] = list(out.get("warnings") or []) + [_캐시_경고]
    if book.labels is not None:
        out["결과"]["labels_적용"] = sorted(book.labels.used)
        _안쓴 = book.labels.unused()
        if _안쓴:
            out["warnings"] = list(out.get("warnings") or []) + [
                ("labels: no label with this name on the sheets (not applied) — " if book.translator is not None else "labels: 시트에서 이 이름의 라벨을 찾지 못해 적용하지 않음 — ")
                + "; ".join(_안쓴)]
    if book.translator is not None and book.translator.missing:
        out["결과"]["번역_없음_안내"] = ("영문 표기가 필요하면 파일을 열어 고치지 말고 labels={원래 라벨·근거 구절: 영문}에 넣어 다시 호출 — "
                                 "To show these in English, pass labels={Korean label or basis phrase: English text} and call again; do not edit the saved file.")
    out["결과"]["파일_안내"] = ("이 파일을 openpyxl 등으로 다시 저장하면 저장된 계산값이 지워져 휴대폰·미리보기에서 0으로 보임 — 글·라벨·쟁점·출처는 입력(labels·scenarios·sources·issues·review_notes)을 "
                          "고쳐 다시 호출해 바꾸고, 다시 저장했다면 verify_workbook을 거치면 계산값이 다시 채워짐. "
                          "Re-saving this file with openpyxl or similar drops the stored values (phone viewers show 0) — change the inputs and call again, or run verify_workbook on the re-saved file.")
    return out
