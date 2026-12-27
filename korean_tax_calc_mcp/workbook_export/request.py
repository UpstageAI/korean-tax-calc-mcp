"""내보내기 요청을 검사하고 등록된 계산 도구를 호출한다. pipeline에서 사용한다."""

import asyncio
import json as _json
import os
import re

from ..engine import errors
from ..engine.errors import input_error
from ..forms_workbook import export_form_inputs, form_cell_inputs
from ..security import mask_secrets
from .reserves import check_reserve_inputs


def prepare_request(calls, output_dir, extra_sheets, actions, key_figures, scenarios, sources, issues, detail, labels, lang):
    # ── calls가 문자열이면 JSON으로 풀기 ──
    if isinstance(calls, str):
        try:
            parsed = _json.loads(calls)
        except Exception:
            return errors.with_kind({"error": "입력 확인 필요 — calls는 [{label, tool, args}] 목록(JSON 배열)", "안내": "calls가 올바른 JSON 배열이 아님"})
        if not isinstance(parsed, list):
            return errors.with_kind({"error": "입력 확인 필요 — calls는 [{label, tool, args}] 목록(JSON 배열)", "안내": "calls가 JSON 객체 등으로 넘어옴 — 배열이어야 함"})
        calls = parsed

    # ── 입력 검증 ──
    if not calls:
        return errors.with_kind({"error": "입력 확인 필요 — calls가 비어 있음", "안내": "1~30개 call을 주세요"})
    if len(calls) > 30:
        return errors.with_kind({"error": "입력 확인 필요 — calls가 30개 초과", "안내": "최대 30개까지"})
    if output_dir is None or output_dir == "":
        return errors.with_kind({"error": "입력 확인 필요 — output_dir 없음", "안내": "output_dir을 지정하세요"})
    from ..security import workspace_path

    try:
        output_dir = workspace_path(output_dir, allow_local_absolute=True)
    except (ValueError, OSError) as e:
        return errors.with_kind({"error": "입력 확인 필요 — output_dir이 허용되지 않음", "안내": str(e)}, errors.exception_kind(e))
    if not os.path.isdir(output_dir):
        return errors.with_kind({"error": "입력 확인 필요 — output_dir이 폴더가 아님", "안내": f"'{output_dir}'은(는) 폴더가 아님"})

    # ── 통합 문서 선택 입력(scenarios·sources·issues) — 셋 다 없으면 _blend는 None이고 기존 출력 그대로 ──
    # ── 자유 형식 시트(extra_sheets)·조치·기한(actions) — 둘 다 없으면 기존 출력 그대로. actions는 통합 문서(요약 시트)에 실린다 ──
    from ..workbook_extra import normalize_actions as _norm_actions, normalize_extra as _norm_extra, normalize_key_figures as _norm_figs
    _extra, _extra_err = _norm_extra(extra_sheets)
    if _extra_err:
        return _extra_err
    _actions, _actions_err = _norm_actions(actions)
    if _actions_err:
        return _actions_err
    _figs, _figs_err = _norm_figs(key_figures)
    if _figs_err:
        return _figs_err
    from ..workbook_blend import normalize as _blend_normalize
    _blend, _blend_err = _blend_normalize(scenarios, sources, issues, calls if all(isinstance(c, dict) for c in calls) else [], _actions, _figs)
    if _blend_err:
        return _blend_err
    if detail not in (None, "", "compact", "forms", "full"):
        return errors.with_kind({"error": "입력 확인 필요 — detail은 'compact'·'forms'·'full' 가운데 하나",
                "안내": "compact = 앞 시트 + '계산 상세' 한 장(scenarios·sources·issues를 줄 때 기본), forms = compact + 신고 서식 시트, full = 서식·계산 N·입력·가정·판단·근거 전부"})
    _detail = detail or "compact"     # 통합 문서일 때만 쓰임 — 선택 입력이 없으면 기존 출력 그대로
    # ── labels: 호출자가 주는 라벨 치환 표 {원래 키·라벨: 표시할 글} — 파일을 열어 고치지 않고 표기를 바꾸는 길 ──
    _labels = None
    if labels not in (None, "", {}, []):
        _표 = labels
        if isinstance(_표, str):
            try:
                _표 = _json.loads(_표)
            except Exception:
                _표 = None
        if not isinstance(_표, dict) or not all(isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip() for k, v in _표.items()):
            return errors.with_kind({"error": "입력 확인 필요 — labels는 {원래 키·라벨: 표시할 글} 꼴의 객체(글자 → 글자)",
                    "안내": "예: {\"약정_순액\": \"Agreed net amount\"} — 키는 시트에 찍힌 원래 이름(결과 키, 경로는 마디마다), 값은 표시할 글"})
        if any(v.lstrip().startswith("=") for v in _표.values()):
            return errors.with_kind({"error": "입력 확인 필요 — labels의 표시할 글은 '='로 시작할 수 없음", "안내": "수식이 아니라 글만 받음"})
        from ..workbook_i18n import Labels
        _labels = Labels(_표, en=lang == "en")
    return calls, output_dir, _extra, _blend, _detail, _labels


# SDK 검증 오류는 판·환경에 따라 문구가 달라진다(도움말 주소의 pydantic 판, 입력값 표시 여부).
# 같은 입력이면 같은 오류가 되도록 위치·문구·종류만으로 다시 쓴다. 검증 오류가 아니면 원래 문구 그대로.
_SDK_HELP = re.compile(r"\n\s*For further information visit https://errors\.pydantic\.dev/\S+")


def sdk_message(error):
    cause = error if hasattr(error, "errors") else getattr(error, "__cause__", None)
    if cause is not None and hasattr(cause, "errors"):
        try:
            items = cause.errors(include_url=False, include_input=False)
        except TypeError:
            items = cause.errors()
        return "; ".join(f"{'.'.join(str(x) for x in item['loc']) or '(인자)'} — {item['msg']} [{item['type']}]"
                         for item in items)
    return _SDK_HELP.sub("", mask_secrets(str(error)))


def _failed_call(label, tool, error):
    # 응답에는 하위 도구의 사전을, 엑셀 오류 칸에는 같은 사전의 JSON을 쓴다.
    error = {k: v for k, v in error.items() if k != errors.ERROR_KIND}
    return {"label": label, "tool": tool, "data": error, "result": None,
            "error": _json.dumps(error, ensure_ascii=False), "basis": ""}


def execute_calls(mcp, calls, *, link_inputs=False):
    from ..workbook_blend import _tool_args
    from .step_links import TOOLS

    결과들: list[dict] = []  # 각 call의 (label, tool, result_or_error, basis)

    # 뒷행의 기초잔액이 참거짓이어도 앞행의 계산을 시작하기 전에 거부한다.
    for i, call in enumerate(calls):
        if isinstance(call, dict):
            check_reserve_inputs(call.get("tool"), call.get("args"), i)

    # ── 각 call 실행 ──
    for i, call in enumerate(calls):
        label = call.get("label", "")
        tool = call.get("tool", "")
        args = call.get("args", {})
        if isinstance(args, str):
            try:
                parsed_args = _json.loads(args)
            except (ValueError, RecursionError):
                결과들.append(_failed_call(label, tool, input_error("args — 올바른 JSON이 아님")))
                continue
            if not isinstance(parsed_args, dict):
                결과들.append(_failed_call(label, tool, input_error("args — {인자 이름: 값} 꼴의 JSON 객체로 넣으세요")))
                continue
            args = parsed_args
            call["args"] = args  # 뒷부분의 calls[i].get("args", …)도 dict를 받게 갱신

        if not tool or tool == "export_workbook":
            return errors.with_kind({"error": "입력 확인 필요 — 도구 이름 없음 또는 export_workbook 재귀 호출 금지",
                    "안내": "calls에서 tool 이름을 확인하세요"})

        try:
            r = asyncio.run(mcp.call_tool(tool, args))
            raw = r.content[0].text if hasattr(r, "content") else r[0][0].text
            data = _json.loads(raw)
        except Exception as e:
            data = input_error(sdk_message(e))
        if not isinstance(data, dict):   # 하위 도구는 모두 dict를 돌려주지만, 아니면 오류로 다룬다(검토 12/27)
            data = input_error("하위 도구 응답이 JSON 객체가 아님")

        if "error" in data:
            결과들.append(_failed_call(label, tool, data))
            continue

        data.pop("엑셀", None)   # 공통 꼬리(호출자에게 하는 안내)와 호출 번호는 엑셀에 싣지 않음
        data.pop("호출_id", None)
        if link_inputs and tool in TOOLS | {"inheritance_tax", "foreign_gift_tax", "minimum_tax_adjustment"}:
            args = _tool_args(tool, args)
            calls[i] = {**call, "args": args}
        # 부가·증여·원천징수 도구: 서식 칸 수식이 가리킬 '입력·가정' 이름을 내보내기에서만 덧붙임(도구 출력은 그대로)
        data = export_form_inputs(tool, args, data)
        data = form_cell_inputs(tool, args, data)   # 서식 금액 칸이 가리킬 이름(세율 구간·별지8 코드별 금액 등)
        결과들.append({"label": label, "tool": tool,
                       "error": "",
                       "basis": data.get("근거", ""),
                       "result": data.get("결과", data),
                       "data": data})
    return 결과들
