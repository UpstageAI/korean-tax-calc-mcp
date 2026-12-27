"""서식 목록의 앞부분과 렌더링 뒤의 확인 메모·호출별 시트 대응표를 쓴다."""

from openpyxl.styles import Font

from .cells import write_call_error, write_disclaimer, write_header
from .state import WorkbookState


def start_index(book: WorkbookState, plan, templates):
    # ── 1. 목록 시트 ──
    ws_list = book.wb.active
    ws_list.title = "목록"
    book.sheet_names.append("목록")
    행 = 1

    ws_list.cell(행, 1, "서식 시트").font = book.bold
    ws_list.cell(행, 2, "서식 표기").font = book.bold
    for cc in range(1, 3):
        ws_list.cell(행, cc).fill = book.header_fill
    행 += 1

    for tinfo in plan.entries:
        ws_list.cell(행, 1, tinfo["sheet"])
        ws_list.cell(행, 2, tinfo["form"])
        행 += 1

    # 자료 원칙에 따른 줄: 법인세 도구 call이 하나라도 있으면
    has_corp_tool = any(
        cd.get("tool") in ("entertainment_adjustment", "income_adjustment_total",
                            "depreciation_adjustment", "dividend_received_deduction",
                            "nonbusiness_interest_disallowance")
        for cd in book.results if not cd.get("error")
    )
    if has_corp_tool:
        ws_list.cell(행, 1, "별지 제50호서식(갑)")
        ws_list.cell(행, 2, "자본금과 적립금조정명세서 — 자료 없음(재무상태표 자본 자료 필요)")
        행 += 1
        ws_list.cell(행, 1, "별지 제50호서식(병)")
        ws_list.cell(행, 2, "해당 없음(해외현지기업 출자)")
        행 += 1

    # 틀의 `목록`([[이름, 설명]]) — 서식 중 이번에 만들지 않은 부분(자료 없음 등)을 렌더된 틀마다 한 번
    _목록_본: set[str] = set()
    for tinfo in plan.entries:
        _t = next((t for t in templates.get(tinfo["tool"], []) if t["key"] == tinfo["key"]), None)
        for 이름, 설명 in (_t or {}).get("목록", []):
            if 이름 in _목록_본:
                continue
            _목록_본.add(이름)
            ws_list.cell(행, 1, 이름)
            ws_list.cell(행, 2, 설명)
            행 += 1

    # when 조건으로 만들지 않은 틀에 `목록_생략` 문구가 있으면 그 줄(다른 call에서 만들었으면 쓰지 않음)
    for _tool_tpls in templates.values():
        for _t in _tool_tpls:
            if (_t["key"] in plan.skipped and _t["key"] not in plan.groups and _t.get("목록_생략")
                    and _t["sheet"] not in _목록_본):
                _목록_본.add(_t["sheet"])
                ws_list.cell(행, 1, _t["sheet"])
                ws_list.cell(행, 2, _t["목록_생략"])
                행 += 1

    for 이름, 설명 in plan.omissions:
        if 이름 in _목록_본:
            continue
        _목록_본.add(이름)
        ws_list.cell(행, 1, 이름)
        ws_list.cell(행, 2, 설명)
        행 += 1

    # 종소배당이 when 조건으로 skipped된 경우 목록 줄에 해당 없음 추가
    if "종소배당" in plan.skipped:
        ws_list.cell(행, 1, "종소 배당·이자소득명세서")
        ws_list.cell(행, 2, "❻ 배당소득명세서·❺ 이자소득명세서 — 해당 없음(금융소득 2천만원 이하 분리과세)")
        행 += 1

    ws_list.column_dimensions["A"].width = 30
    ws_list.column_dimensions["B"].width = 55
    ws_list.freeze_panes = "A2"
    return ws_list, 행


def finish_index(book: WorkbookState, ws_list, 행, plan, _개정일_생략, _시트별_메모, _other_calls, source_data, _vid,
                 _재계산_calls, _calc_sheets):
    for sh, rev in _개정일_생략:
        ws_list.cell(행, 1, sh)
        ws_list.cell(행, 2, f"서식 머리 개정일 표기 생략 — {rev}은 이 과세기간 신고기한 뒤 개정(서식 모양은 현행)")
        행 += 1
    for sh, notes in _시트별_메모.items():
        for n in notes:
            ws_list.cell(행, 1, sh)
            ws_list.cell(행, 2, n).font = Font(color="C00000")
            행 += 1
    if any(len(v) > 1 and v[0]["per_return"] for v in plan.groups.values()):
        ws_list.cell(행, 1, "같은 서식 여러 call")
        ws_list.cell(행, 2, "신고서 한 부에 한 장인 서식은 마지막 call이 본 시트(이름 그대로), "
                                   "앞선 call은 '(호출 N)' 시트로 따로 둠")
        행 += 1
    # 다른 도구 시트의 칸·표로 들어간 call(별지3 112·115, 부가 별지22 2.·5.절)
    _들어간_곳: dict[int, list[str]] = {}
    if "corporate_tax" in _other_calls and "별지3" in plan.sheet_names:
        _들어간_곳.setdefault(_other_calls["corporate_tax"][0], []).append(plan.sheet_names["별지3"] + " 112·115")
    if "minimum_tax_adjustment" in _other_calls and "별지3" in plan.sheet_names:
        _들어간_곳.setdefault(_other_calls["minimum_tax_adjustment"][0], []).append(plan.sheet_names["별지3"] + " 110·111")
    if "부가22" in plan.sheet_names:
        if source_data.get("22_불공제") and _vid is not None:
            _들어간_곳.setdefault(_vid, []).append(plan.sheet_names["부가22"] + " 2.절")
        if source_data.get("22_재계산"):
            for _i in _재계산_calls:
                _들어간_곳.setdefault(_i, []).append(plan.sheet_names["부가22"] + " 5.절")
    for _k, _idx in plan.merged_calls.items():   # one_sheet 틀: 앞선 call도 그 한 장의 행으로 들어감
        for _i in _idx[:-1]:
            if _k in plan.sheet_names:
                _들어간_곳.setdefault(_i, []).append(plan.sheet_names[_k])
    _서식_곳 = {_ci: [t["sheet"] for t in plan.entries if t["call_idx"] == _ci and t["tool"] != "*"] + _들어간_곳.get(_ci, [])
              for _ci in range(len(book.results))}
    # 서식 틀이 없는 도구(부가 공급시기, 일반 납부지연가산세, 제척기간 등) — 서식 시트를 만들지 않은 이유를 적는다
    if not plan.entries:
        ws_list.cell(행, 1, "서식 시트")
        ws_list.cell(행, 2, "이번 call로 만든 서식 시트 없음 — 아래 '서식 틀 없음' 줄과 '계산 N' 시트 참고")
        행 += 1
    _틀없는_도구: dict[str, list[str]] = {}
    for _ci, cd in enumerate(book.results):
        if not cd["error"] and cd.get("result") and not _서식_곳[_ci]:
            _틀없는_도구.setdefault(cd.get("tool", ""), []).append(_calc_sheets.get(_ci, f"계산 {_ci + 1}"))
    for _tool, _sheets in _틀없는_도구.items():
        ws_list.cell(행, 1, f"서식 틀 없음 — {_tool}")
        ws_list.cell(행, 2, "이 도구 결과를 담는 서식 틀이 없음(법정서식이 없거나 아직 만들지 않음) — 값은 "
                     + ", ".join(f"'{x}'" for x in _sheets) + " 시트")
        행 += 1
    행 += 1
    # call ↔ 시트 대응표('계산 N' = N번째 call)
    write_header(ws_list, 행, ["call", "label", "계산 시트", "서식 시트"], book.bold, book.header_fill)
    행 += 1
    for _ci, cd in enumerate(book.results):
        ws_list.cell(행, 1, _ci + 1)
        ws_list.cell(행, 2, cd.get("label", ""))
        ws_list.cell(행, 3, _calc_sheets.get(_ci, ""))
        _곳 = _서식_곳[_ci]
        if not _곳 and cd["error"]:
            write_call_error(ws_list, 행, 4, cd["error"])
        else:
            ws_list.cell(행, 4, ", ".join(_곳) or "서식 틀 없음 — 계산 시트 참고")
        행 += 1
    행 += 1
    write_disclaimer(ws_list, 행)
