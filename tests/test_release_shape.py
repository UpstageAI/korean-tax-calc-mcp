"""직전 배포판의 가상 입력을 현재 MCP에 보내 응답과 입력 스키마의 호환성을 검사한다."""

import json

import pytest

from korean_tax_calc_mcp import server
from scripts.release_shape import CALLS, KINDS, RECORD, read_json, response, schema_shape

BASE = read_json(RECORD)["tools"]
CASES = read_json(CALLS)
TOOLS = {t.name: t for t in server.mcp._tool_manager.list_tools()}


def fail(path, before, after):
    pytest.fail(f"{path}: {before} → {after}", pytrace=False)


def shape_kind(shape):
    return KINDS[type(shape)] if isinstance(shape, (dict, list)) else shape


def check_output(before, value, path):
    if before is None:  # 배포판에서 두 번 불러 값이 달랐던 배열 위치
        return
    old, new = shape_kind(before), KINDS[type(value)]
    if old != new:
        fail(path, old, new)
    if isinstance(before, dict):
        for key, child in before.items():
            field = f"{path}.{key}"
            if key not in value:
                fail(field, shape_kind(child), "빠짐")
            check_output(child, value[key], field)
    if isinstance(before, list):
        # 목록 길이(주의 문구 수 등)는 값이라 고정하지 않는다 — 비어 있지 않던 목록이 비면 실패, 남은 원소는 꼴을 본다.
        if any(child is not None for child in before) and not value:
            fail(f"{path}[]", "원소 있음", "빈 목록")
        for i, child in enumerate(before[:len(value)]):
            if child is None:
                continue
            check_output(child, value[i], f"{path}[{i}]")


def schema_kind(node):
    if isinstance(node, bool):
        return "제한 없음" if node else "허용 안 함"
    if "anyOf" in node:
        return " | ".join(sorted({schema_kind(v) for v in node["anyOf"]}))
    kind = node.get("$ref") or node.get("type", "제한 없음")
    return " | ".join(kind) if isinstance(kind, list) else kind


def schema_changes(before, after, path):
    """같은 형의 대안을 찾는다. anyOf 순서와 enum 순서는 계약에 포함되지 않는다."""
    if before is False:
        return
    if after is False or schema_kind(before) != schema_kind(after):
        yield path, schema_kind(before), schema_kind(after)
        return
    before = {} if before is True else before
    after = {} if after is True else after
    old_enum, new_enum = before.get("enum"), after.get("enum")
    if new_enum is not None:
        allowed = {json.dumps(v, sort_keys=True) for v in new_enum}
        if old_enum is None or any(json.dumps(v, sort_keys=True) not in allowed for v in old_enum):
            yield f"{path}.enum", old_enum if old_enum is not None else "제한 없음", new_enum
    old_required, new_required = before.get("required", []), after.get("required", [])
    if set(new_required) - set(old_required):
        yield f"{path}.required", old_required, new_required
    for key in ("properties", "$defs"):
        current = after.get(key, {})
        for name, child in before.get(key, {}).items():
            field = f"{path}.{key}.{name}"
            if name not in current:
                yield field, schema_kind(child), "빠짐"
            else:
                yield from schema_changes(child, current[name], field)
    for key in ("items", "additionalProperties"):
        if key in before or key in after:
            yield from schema_changes(before.get(key, True), after.get(key, True), f"{path}.{key}")
    if "anyOf" not in before and "anyOf" not in after:
        return
    current = after.get("anyOf", [after])
    for index, option in enumerate(before.get("anyOf", [before])):
        field = f"{path}.anyOf[{index}]"
        candidates = [v for v in current if schema_kind(v) == schema_kind(option)]
        if not candidates:
            yield field, schema_kind(option), " | ".join(map(schema_kind, current)) or "빠짐"
            continue
        # 같은 형의 대안이 여럿이면 하나만 종전의 입력을 모두 받아도 된다.
        changes = (list(schema_changes(option, v, field)) for v in candidates)
        yield from min(changes, key=len)


@pytest.mark.parametrize("name", sorted(BASE))
def test_release_input(name):
    if name not in TOOLS:
        fail(f"{name}.입력", "도구", "빠짐")
    for change in schema_changes(BASE[name]["input"], schema_shape(TOOLS[name].parameters), f"{name}.입력"):
        fail(*change)


@pytest.mark.parametrize(("name", "case"), [(n, c) for n, t in BASE.items() for c in t["output"]])
def test_release_output(name, case):
    path = f"{name}[{case}].응답"
    if name not in TOOLS:
        fail(path, "도구", "빠짐")
    if case not in CASES.get(name, {}):
        fail(path, "표본", "빠짐")
    check_output(BASE[name]["output"][case], response(name, CASES[name][case]), path)


def test_additions_preserve_existing_paths_and_relax_input():
    check_output({"행": [{"금액": "integer"}]}, {"행": [{"금액": 2, "메모": "추가"}, {}]}, "응답")
    old = {"type": "object", "properties": {"kind": {"anyOf": [
        {"type": "string", "enum": ["가", "나"]}, {"type": "null"}]}}, "required": ["kind"]}
    new = {"type": "object", "properties": {"extra": {"type": "integer"}, "kind": {"anyOf": [
        {"type": "null"}, {"type": "string", "enum": ["나", "다", "가"]}]}}}
    assert not list(schema_changes(old, new, "입력"))


@pytest.mark.parametrize(("before", "after", "path"), [
    ({"properties": {"x": {"type": "integer"}}}, {"properties": {}}, "입력.properties.x"),
    ({"items": {"type": "integer"}}, {"items": {"type": "boolean"}}, "입력.items"),
    ({"$defs": {"Row": {"required": []}}}, {"$defs": {"Row": {"required": ["x"]}}}, "입력.$defs.Row.required"),
    ({"type": "string"}, {"type": "string", "enum": ["가"]}, "입력.enum"),
    ({"type": "string"}, {"anyOf": [{"type": "string", "enum": ["가"]}]}, "입력.anyOf[0].enum"),
])
def test_restricted_inputs_report_the_field(before, after, path):
    assert next(schema_changes(before, after, "입력"))[0] == path


def test_year_literals_not_increased():
    """코드 안 연도 비교 분기·date 상수가 직전 배포판보다 늘면 실패 — 새 판 표·세율은 data/rates/에 넣는다."""
    from scripts.release_shape import year_literals

    before = read_json(RECORD)["연도_상수"]
    now = year_literals()
    if now["합"] > before["합"]:
        grown = {f: (before["파일"].get(f, 0), n) for f, n in now["파일"].items() if n > before["파일"].get(f, 0)}
        pytest.fail(f"연도 비교·date 상수 {before['합']} → {now['합']}곳 (직전 배포판 {read_json(RECORD)['release']}). "
                    f"늘어난 파일: {grown} — data/rates/ 표와 engine/rate_table.py로 옮기세요", pytrace=False)
