"""1.x 입력·응답 호환성 기준. python -m scripts.release_shape 로 다시 만든다.

판을 배포한 뒤 그 판에서 다시 만들어 커밋한다(직전 배포판 기준). 저장소 맨 위에서, 배포 태그(v1.2.0 꼴)가
가리키는 커밋을 꺼낸 상태로 돌린다(태그가 없으면 멈춘다).
2.0이 아니면 기록을 고쳐 시험을 통과시키지 않는다.

release_shape_calls.json의 기본 표본은 tool_contract_calls.json에서 골랐다.
가상 종목과 이름 없는 대여금 사례를 쓰고, r3·r5 호출 기록과 기존 시험의
잘못된 입력도 함께 부른다. _파일·_먼저·_mock은 기존 오프라인 표본과 같다.
응답은 객체 키와 배열 위치를 보존하고 끝 칸에는 JSON 형만 쓴다.
두 호출에서 값이 다른 객체 칸은 생략하고 배열에서 그 자리는 null로 비운다.
"""

import json
import re
import socket
import subprocess
from unittest.mock import patch

from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from korean_tax_calc_mcp import server
from scripts.generate_tool_contract import ROOT, VOLATILE, call

DATA = ROOT / "tests" / "data"
CALLS = DATA / "release_shape_calls.json"
RECORD = DATA / "release_shape.json"
KINDS = {dict: "object", list: "array", str: "string", int: "integer",
         float: "number", bool: "boolean", type(None): "null"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def response(name, args):
    """실제 MCP 본문과 인자 검증에서 SDK가 던지는 오류를 구별한다."""
    server._reset_call_log()
    offline = OSError("오프라인 표본 호출")
    try:
        # call이 connect를 막기 전에 이름 조회가 나가는 것도 막는다.
        with patch.object(socket, "getaddrinfo", side_effect=offline), \
             patch.object(socket.socket, "connect_ex", side_effect=offline):
            return call(name, args)
    except UnexpectedToolError:
        raise
    except ToolError as exc:
        return {"ToolError": str(exc)}


def stable_shape(first, second, *, root=True):
    if type(first) is not type(second):
        return None
    if isinstance(first, dict):
        shape = {}
        for key in sorted(first.keys() & second.keys()):
            if key == "호출_id" or (root and key in VOLATILE):
                continue
            child = stable_shape(first[key], second[key], root=False)
            if child is not None:
                shape[key] = child
        return shape
    if isinstance(first, list):
        return [stable_shape(a, b, root=False) for a, b in zip(first, second)]
    return KINDS[type(first)] if first == second else None


def schema_shape(node):
    """속성·참조·배열 원소·선택형 안까지 입력 약속에 쓰는 키워드만 남긴다."""
    if isinstance(node, bool):
        return node
    shape = {k: node[k] for k in ("type", "$ref", "enum") if k in node}
    if isinstance(shape.get("type"), list):
        shape["type"] = sorted(shape["type"])
    if "const" in node:
        shape["enum"] = [node["const"]]
    if node.get("required"):
        shape["required"] = sorted(node["required"])
    for key in ("properties", "$defs"):
        if key in node:
            shape[key] = {k: schema_shape(v) for k, v in sorted(node[key].items())}
    for key in ("items", "additionalProperties"):
        if key in node:
            shape[key] = schema_shape(node[key])
    if "anyOf" in node:
        shape["anyOf"] = [schema_shape(option) for option in node["anyOf"]]
    return shape


# 세율·한도·판 경계는 data/rates/ 표에 둔다(engine/rate_table.py). 코드 안 연도 비교 분기와 date(20xx, …) 상수는
# 직전 배포판보다 늘면 안 된다 — 새 판 표는 처음부터 data/rates/에 넣는다.
_YEAR_BRANCH = re.compile(r"(?:\b\w*(?:year|yr|연도|년도)\w*\b|\by\b|\b연\b)\s*(?:<=|>=|<|>|==|!=)\s*20\d\d"
                          r"|20\d\d\s*(?:<=|>=|<|>)\s*(?:\w*(?:year|yr|연도|년도)\w*|y)\b")
_DATE_LITERAL = re.compile(r"\bdate\(\s*20\d\d\s*,")


def year_literals():
    """패키지 안 .py의 연도 비교 분기·date 상수 수(파일별과 합)."""
    files = {}
    for path in sorted((ROOT / "korean_tax_calc_mcp").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        n = len(_YEAR_BRANCH.findall(text)) + len(_DATE_LITERAL.findall(text))
        if n:
            files[path.relative_to(ROOT).as_posix()] = n
    return {"합": sum(files.values()), "파일": files}


def release_record():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    tag = git("describe", "--tags", "--exact-match", "--match", "v[0-9]*")
    record = {"release": tag.removeprefix("v"), "commit": git("rev-parse", "HEAD"),
              "연도_상수": year_literals(), "tools": {}}
    tools = {t.name: t for t in server.mcp._tool_manager.list_tools()}
    samples = read_json(CALLS)
    if samples.keys() != tools.keys():
        raise ValueError(f"배포판 등록 목록과 표본이 다름: {sorted(samples.keys() ^ tools.keys())}")
    for name, cases in samples.items():
        outputs = {}
        for case, args in cases.items():
            first, second = response(name, args), response(name, args)
            shape = stable_shape(first, second)
            if shape is None:
                raise ValueError(f"{name}.{case}: 호출마다 응답 형이 다름")
            outputs[case] = shape
        if not any(isinstance(s, dict) and ("error" in s or "ToolError" in s) for s in outputs.values()):
            raise ValueError(f"{name}: 잘못된 입력으로 실패하는 표본이 필요함")
        basic = outputs.get("기본")
        if not isinstance(basic, dict) or "error" in basic or "ToolError" in basic:
            raise ValueError(f"{name}: 성공하는 기본 표본이 필요함")
        record["tools"][name] = {"input": schema_shape(tools[name].parameters), "output": outputs}
    return record


if __name__ == "__main__":
    RECORD.write_text(json.dumps(release_record(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
