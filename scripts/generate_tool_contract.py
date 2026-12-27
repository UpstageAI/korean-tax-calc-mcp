"""도구마다 입력·출력 칸 목록을 뽑아 tests/data/tool_contract.json에 고정한다(1.0 뒤 실수로 칸을 깨지 않게).

- 입력: 인자 이름·필수 여부·형(type·anyOf)·고를 수 있는 값(enum)·기본값, 묶음 입력($defs)의 칸 이름과 형. 설명 글·숫자 범위는 넣지 않는다.
- 출력: 표본 호출(tests/data/tool_contract_calls.json, 도구마다 1건)의 맨 위 키와 '결과' 안 키.
- 표본은 네트워크를 막고, '오늘'을 FIXED_TODAY로 고정해(kst.now) 두 번 불러 같은 키가 나오는 것만 쓴다 — year·기준일을 비운 표본이
  해가 바뀌어 저절로 깨지지 않게. 표본이 없는 도구는 출력이 null(입력만 고정).
- 표본 호출마다 새 임시 작업 폴더(KTCM_WORK_DIR·KR_COMPARABLES_CACHE_DIR)를 쓰고 외부 서비스 키(LAW_OC·VWORLD_KEY·UPSTAGE_API_KEY·DART_API_KEY)는
  비운다 — CI와 같은 조건. 표본의 특별 칸(도구에 넘기지 않음):
  · "_파일": 저장소 기준 경로 목록 — 작업 폴더에 같은 이름으로 복사(PDF·CSV 입력)
  · "_먼저": [{tool, args}] — 본 호출 전에 같은 작업 폴더에서 차례로 부름(예: 엑셀을 만든 뒤 verify_workbook)
  · "_mock": tests/contract_mocks.py의 가짜 외부 응답 이름(시세·공시가격·OpenDART)
- 숫자 범위(minimum·maximum)·글자 꼴(pattern)·목록 길이는 고정하지 않는다 — 연도 상한을 해마다 올리기 때문. 범위를 좁히는 변경은 이 시험이 잡지 못한다.

다시 만들기: uv run --with pytest python -m scripts.generate_tool_contract   (가짜 외부 응답이 기존 시험 모듈을 불러 pytest가 있어야 함)
표본 새로 고르기(기존 표본 유지, 없는 도구만 후보에서): uv run --with pytest python -m scripts.generate_tool_contract --candidates 파일.json
"""

import argparse
import asyncio
import contextlib
import importlib
import json
import os
import shutil
import socket
import tempfile
from datetime import datetime
from pathlib import Path

from korean_tax_calc_mcp import kst, server

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "tests/data/tool_contract.json"
CALLS = ROOT / "tests/data/tool_contract_calls.json"
VOLATILE = {"호출_id", "엑셀", "안내"}       # 호출마다 달라지거나 같은 입력을 거듭 불렀을 때만 붙는 키
_SECRET_ENV = ("LAW_OC", "VWORLD_KEY", "UPSTAGE_API_KEY", "DART_API_KEY", "KR_COMPARABLES_DAILY_CAP")
FIXED_TODAY = datetime(2026, 12, 26, 12, 0, tzinfo=kst.KST)
_SCHEMA_KEYS = ("type", "enum", "const", "default", "items", "anyOf", "$ref", "additionalProperties")


def _shape(node):
    """JSON Schema 노드에서 칸의 꼴만 남긴다(설명·제목·숫자 범위 뺌)."""
    if isinstance(node, list):
        return [_shape(x) for x in node]
    if not isinstance(node, dict):
        return node
    out = {k: _shape(node[k]) for k in _SCHEMA_KEYS if k in node}
    if "properties" in node:
        out["properties"] = {k: _shape(v) for k, v in sorted(node["properties"].items())}
        out["required"] = sorted(node.get("required", []))
    return out


def input_shape(tool):
    p = tool.parameters or {}
    return {"properties": {k: _shape(v) for k, v in sorted(p.get("properties", {}).items())},
            "required": sorted(p.get("required", [])),
            "$defs": {k: _shape(v) for k, v in sorted(p.get("$defs", {}).items())}}


def output_keys(result):
    if not isinstance(result, dict):
        return None
    out = {"맨위": sorted(set(result) - VOLATILE)}
    if isinstance(result.get("결과"), dict):
        out["결과"] = sorted(result["결과"])
    return out


class _NoNetwork:
    """네트워크를 막고 '오늘'을 FIXED_TODAY로, 외부 키는 비우고 작업 폴더는 work로."""
    def __init__(self, work=None):
        self.work = work

    def __enter__(self):
        self._orig, self._now = socket.socket.connect, kst.now
        self._env = {k: os.environ.get(k) for k in (*_SECRET_ENV, "KTCM_WORK_DIR", "KR_COMPARABLES_CACHE_DIR")}

        def deny(*a, **k):
            raise OSError("표본 호출에서 네트워크 금지")
        socket.socket.connect = deny
        kst.now = lambda: FIXED_TODAY
        for k in _SECRET_ENV:
            os.environ.pop(k, None)
        if self.work:
            os.environ["KTCM_WORK_DIR"] = self.work
            os.environ["KR_COMPARABLES_CACHE_DIR"] = os.path.join(self.work, "_cache")
        return self

    def __exit__(self, *exc):
        socket.socket.connect, kst.now = self._orig, self._now
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _raw(tool, args):
    r = asyncio.run(server.mcp.call_tool(tool, json.loads(json.dumps(args))))
    text = r.content[0].text if hasattr(r, "content") else r[0][0].text
    return json.loads(text)


def call(tool, args):
    args = dict(args)
    files, setup, mock = args.pop("_파일", []), args.pop("_먼저", []), args.pop("_mock", None)
    server._reset_call_memo()
    work = tempfile.mkdtemp(prefix="ktcm_contract_")
    try:
        for f in files:
            shutil.copy(ROOT / f, os.path.join(work, Path(f).name))
        ctx = importlib.import_module("tests.contract_mocks").MOCKS[mock]() if mock else contextlib.nullcontext()
        with _NoNetwork(work), ctx:
            for step in setup:
                _raw(step["tool"], step["args"])
            return _raw(tool, args)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _usable(tool, args):
    s = json.dumps(args, ensure_ascii=False)
    if any(x in s for x in ("/Users", "/tmp", "/private", "/home", "C:\\")):
        return None
    try:
        a, b = call(tool, args), call(tool, args)
    except Exception:
        return None
    if not isinstance(a, dict) or "error" in a or output_keys(a) != output_keys(b):
        return None
    return output_keys(a)


def build(candidates=None, samples=None):
    tools = sorted(server.mcp._tool_manager.list_tools(), key=lambda t: t.name)
    calls = json.loads(CALLS.read_text(encoding="utf-8")) if CALLS.exists() else {}
    if samples:
        unknown = samples.keys() - {tool.name for tool in tools}
        if unknown:
            raise ValueError(f"등록되지 않은 표본 도구: {sorted(unknown)}")
        calls.update(samples)
    for t in tools:
        if t.name in calls or not candidates:
            continue
        for args in candidates.get(t.name, []):
            if _usable(t.name, args) is not None:
                calls[t.name] = args
                break
    names = {t.name for t in tools}
    calls = {k: v for k, v in sorted(calls.items()) if k in names}
    contract = {}
    for t in tools:
        out = None
        if t.name in calls:
            out = _usable(t.name, calls[t.name])
            if out is None:
                raise SystemExit(f"{t.name}: 표본 호출이 더는 성공하지 않음 — 표본을 고치거나 지우세요")
        contract[t.name] = {"입력": input_shape(t), "출력": out}
    return contract, calls


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", help="{도구: [args, ...]} 후보 표본 JSON")
    ap.add_argument("--samples", help="추가·갱신할 표본 호출 {도구: 인자} JSON")
    ns = ap.parse_args()
    cand = json.loads(Path(ns.candidates).read_text(encoding="utf-8")) if ns.candidates else None
    extra = json.loads(Path(ns.samples).read_text(encoding="utf-8")) if ns.samples else None
    contract, calls = build(cand, extra)
    CALLS.write_text(json.dumps(calls, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    CONTRACT.write_text(json.dumps(contract, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    n_out = sum(1 for v in contract.values() if v["출력"] is not None)
    print(f"도구 {len(contract)}개 — 입력 고정 {len(contract)}, 출력 고정 {n_out}, 출력 표본 없음 {len(contract) - n_out}")


if __name__ == "__main__":
    main()
