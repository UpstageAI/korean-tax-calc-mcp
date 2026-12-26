"""세법 MCP(korean-tax-mcp) 요건 도구 → 계산 MCP 연결 시험의 공통 부분.

고정본(tests/data/tax_mcp_<종류>_handoff.json)은 세법 MCP 출력을 그대로 옮긴 것 — scripts/make_tax_mcp_handoff.py로 다시 만든다.
판정 값('충족'·'해당' 등)은 항목 이름별로 뜻이 다르다(요건 '해당'은 요건을 갖춤, 배제·제외 '해당'은 빠짐).
그래서 항목 이름마다 읽는 법을 정해 두고, 모르는 이름이 나오면 시험이 깨지게 한다.
"""
import json
from pathlib import Path

_DATA = Path(__file__).parent / "data"
CONTRACT = json.loads((_DATA / "tool_contract.json").read_text(encoding="utf-8"))
VALUES = {"충족", "미충족", "해당", "해당 없음", "확인 필요"}
_JSON = {"string": str, "boolean": bool, "number": (int, float), "integer": int, "array": list, "object": dict, "null": type(None)}


def load(kind):
    return json.loads((_DATA / f"tax_mcp_{kind}_handoff.json").read_text(encoding="utf-8"))["사례"]


def tool_name(case):
    """'계산 MCP cfc_deemed_dividend' → 'cfc_deemed_dividend'(없으면 None)."""
    return case["도구"].split()[-1] if case["도구"] else None


def check_args(case):
    """넘기는 인자의 이름·형이 계산 MCP 입력 칸과 맞고, 넘기는 인자 + 채울 인자가 필수 칸을 모두 덮는지."""
    name = tool_name(case)
    assert name in CONTRACT, f"세법 MCP가 가리키는 {name}은 계산 MCP에 없는 도구"
    props, required = CONTRACT[name]["입력"]["properties"], set(CONTRACT[name]["입력"].get("required", []))
    for k, v in case["인자"].items():
        assert k in props, f"세법 MCP가 넘기는 {k}는 계산 MCP {name}에 없는 인자"
        p = props[k]
        kinds = [p["type"]] if "type" in p else [x.get("type") for x in p.get("anyOf", [])]
        kinds = [x for t in kinds for x in (t if isinstance(t, list) else [t])]
        ok = any(isinstance(v, _JSON[t]) and not (t != "boolean" and isinstance(v, bool)) for t in kinds)
        assert ok, (name, k, v, kinds)
        if "enum" in p:
            assert v in p["enum"], (name, k, v, p["enum"])
    if case["인자"] or case["채울 인자"]:
        assert required <= set(case["인자"]) | set(case["채울 인자"]), (name, required - set(case["인자"]) - set(case["채울 인자"]))


def read(case, rules):
    """판정을 항목 이름별 규칙으로 읽어 {항목: 'ok'|'no'|'?'|'skip'} — rules[이름] = 요건을 갖춘 쪽 값(집합) 또는 None(결론에 쓰지 않음)."""
    out = {}
    for k, v in case["판정"].items():
        assert v in VALUES, (k, v)
        assert k in rules, f"세법 MCP에 새 판정 항목 '{k}' — 읽는 법을 이 시험 규칙에 넣을 것"
        good = rules[k]
        out[k] = "skip" if good is None else "?" if v == "확인 필요" else "ok" if v in good else "no"
    return out
