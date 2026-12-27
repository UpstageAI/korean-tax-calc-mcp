"""중첩 숫자 입력의 오류 경로와 참거짓 이외의 입력에 대한 기존 응답을 확인한다."""
import asyncio
import hashlib
import json
import re
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

import pytest

from korean_tax_calc_mcp.engine.errors import ERROR_KINDS
from jsonschema import Draft202012Validator
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from korean_tax_calc_mcp import server
from scripts.generate_tool_contract import CALLS, call


SAMPLES = json.loads(CALLS.read_text(encoding="utf-8"))
BASELINE = json.loads((CALLS.parent / "nested_numeric_results.json").read_text(encoding="utf-8"))
NORMAL = object()
MISSING = object()


def numeric_leaves(value, path=()):
    if isinstance(value, dict):
        for key, item in value.items():
            if path or key not in ("_파일", "_먼저", "_mock"):
                yield from numeric_leaves(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from numeric_leaves(item, (*path, index))
    elif len(path) > 1 and type(value) in (int, float):
        yield path


def path_text(path):
    return "".join(f"[{key}]" if isinstance(key, int) else f".{key}" for key in path).lstrip(".")


def with_value(sample, path, value):
    args = deepcopy(sample)
    parent = args
    for key in path[:-1]:
        parent = parent[key]
    if value is MISSING:
        del parent[path[-1]]
    elif value is not NORMAL:
        parent[path[-1]] = value
    return args


def schema_samples(samples):
    estate = samples["inheritance_tax"]
    yield "inheritance_tax/repeat", "inheritance_tax", {**estate, "recapture": {
        **estate["recapture"], "disposal_ratio": 0.70, "prior_recaptured_ratio": 0.45,
        "prior_included_amount": 225_000_000,
    }}
    yield "corporate_tax/correction", "corporate_tax", {**samples["corporate_tax"], "accounting_correction": {
        "overpaid_tax": 20_000_000, "available_tax": [1_000_000], "prior_amended_tax": 7_000_000,
    }}
    yield "deemed_interest/weighted", "deemed_interest", {
        "movements": samples["deemed_interest"]["movements"], "fiscal_start": "2026-01-01",
        "year_end": "2026-12-31", "rate_mode": "가중평균",
        "borrowings": [{"borrowed_on": "2025-01-01", "amount": 1_000_000_000, "rate": 0.05}],
        "deposits": [{"date": "2026-07-01", "amount": 50_000_000}],
    }
    name = "nonbusiness_interest_disallowance"
    for field, loan in (("rate", {"rate": 0.05}), ("jeoksu", {"jeoksu": 365_000_000_000}),
                        ("withholding", {"kind": "채권자불분명", "withholding": 10_000_000})):
        yield f"{name}/{field}", name, {**samples[name], "loans": [{"interest": 50_000_000, **loan}]}
    yield "child_tax_credit/birth", "child_tax_credit", {"year": 2025, "children": [
        {"birth_year": 2025, "order": 2, "basic_deduction": True, "born_or_adopted_this_year": True},
    ]}
    for field, value in (("average_balance", 300_000_000), ("balance", 300_000_000), ("jeoksu", 109_500_000_000)):
        yield f"thin_capitalization/{field}", "thin_capitalization", {"year": 2025, "equity": 100_000_000, "loans": [
            {"kind": "직접", "rate": 0.05, field: value, "interest": 15_000_000},
        ]}
    yield "corporate_local_income_tax/sites", "corporate_local_income_tax", {
        **samples["corporate_local_income_tax"], "sites": [
            {"name": "가", "employees": 60, "floor_area": 1000}, {"name": "나", "employees": 40, "floor_area": 3000},
        ],
    }
    name = "housing_holding_tax"
    yield f"{name}/homes", name, {"year": 2026, "homes": [
        {"year": 2026, "home_id": "가", "official_price": 800_000_000, "assessed_property_tax": 300_000},
        {"year": 2026, "home_id": "나", "attributed_price": 1_000_000_000, "assessed_property_tax": 600_000},
    ], "assessment": {"source": "명세서", "year": 2026, "overlap_standard_tax": 400_000,
                      "total_standard_tax": 1_200_000, "cap_deduction": 10_000}}
    yield f"{name}/assessment", name, {"year": 2026, "house_count": 2, "assessment": {
        "source": "명세서", "year": 2026, "tax_base": 300_000_000, "assessed_property_tax": 400_000,
        "overlap_standard_tax": 100_000, "total_standard_tax": 200_000,
    }}
    yield "tp_comparable_screen/years", "tp_comparable_screen", {
        **samples["tp_comparable_screen"], "tested_years": [2022, 2023, 2024],
    }
    yield "loss_carryback_vs_carryforward/options", "loss_carryback_vs_carryforward", {
        **samples["loss_carryback_vs_carryforward"], "carryback_options": [120_000_000],
    }
    yield "refund_claim_benefit/local", "refund_claim_benefit", {
        **samples["refund_claim_benefit"], "local_refund_amount": 365_000, "local_due_date": "2024-05-31",
        "local_payments": [{"paid_on": "2024-05-31", "amount": 500_000}],
    }


def target_samples():
    samples = deepcopy(SAMPLES)
    # 기본 표본에 없는 선택 칸도 정상값에서 시작한다.
    samples["expat_cost_recharge"]["items"][0].update(귀속="공통", 공통비율=0.5)
    samples["pension_income"] = {"year": 2025, "public_pension_detail": {
        "수령액": 10_000_000, "환산소득_2002이후": 1, "환산소득_전체": 2, "과세제외기여금": 100,
    }}
    yield from schema_samples(samples)
    for name, sample in samples.items():
        yield name, name, sample
    for name in ("bad_debt_adjustment", "retirement_allowance_adjustment", "tax_adjustment_schedule"):
        args = deepcopy(samples[name])
        if name == "bad_debt_adjustment":
            args["prior_excess"] = 100
        elif name == "retirement_allowance_adjustment":
            args["pension"] = {"asset_closing": 1000, "prior_deducted": 100}
        yield f"export_workbook/{name}", "export_workbook", {
            "title": "유보", "calls": [{"label": "기초", "tool": name, "args": args}],
        }


def target_cases():
    samples = {label: (name, sample) for label, name, sample in target_samples()}
    for label, fields in BASELINE.items():
        name, sample = samples[label]
        paths = {path_text(path): path for path in numeric_leaves(sample)}
        for field, expected in fields.items():
            yield pytest.param(name, sample, paths[field], expected, id=f"{label}.{field}")


CASES = list(target_cases())


@pytest.mark.parametrize("name,sample,path,expected", CASES)
@pytest.mark.parametrize("flag", [True, False])
def test_rejects_nested_bool(name, sample, path, expected, flag, monkeypatch, tmp_path):
    if name == "export_workbook":
        monkeypatch.setenv("KTCM_WORK_DIR", str(tmp_path))
    args = with_value(sample, path, flag)
    error = {"error": "입력 확인 필요 — 계산하지 않음",
             "문제": [f"{path_text(path)} — 숫자 칸에 참거짓을 넣을 수 없습니다"], "오류 종류": "입력"}
    assert call(name, args) == error
    sdk_args = {key: val for key, val in args.items() if key not in ("_파일", "_먼저", "_mock")}
    assert asyncio.run(server.mcp._tool_manager.call_tool(name, sdk_args, context=None)) == error
    assert not list(tmp_path.glob("*.xlsx"))


def response_digest(name, args):
    """고정 날짜·호출 기록에서 나온 응답을 비교한다. 임시 폴더와 SDK 판별 도움말은 제외한다."""
    server._reset_call_log()
    try:
        result = call(name, args)
    except ToolError as exc:
        cause = exc.__cause__
        if not isinstance(cause, ValidationError):
            raise
        result = {"검증 오류": [(item["loc"], item["type"]) for item in cause.errors()]}
    if name == "export_workbook" and "파일" in result.get("결과", {}):
        result["결과"]["파일"] = Path(result["결과"]["파일"]).name
    # 1.6에서 더한 '오류 종류' 칸은 지문에서 뺀다(나머지 응답이 예전과 같은지만 본다).
    if isinstance(result, dict) and "error" in result:
        assert result["오류 종류"] in ERROR_KINDS
        result = {k: v for k, v in result.items() if k != "오류 종류"}
    raw = json.dumps(result, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


@pytest.mark.parametrize("name,sample,path,expected", CASES)
def test_preserves_non_bool_responses(name, sample, path, expected):
    # 기준 응답 지문 순서: 표본값, 숫자 0, 문자열 "0", null, 칸 생략.
    for value, digest in zip((NORMAL, 0, "0", None, MISSING), expected.split(), strict=True):
        assert response_digest(name, with_value(sample, path, value)) == digest, (path_text(path), value)


@pytest.mark.parametrize("name", sorted(name for name, args in SAMPLES.items() if any(numeric_leaves(args))))
def test_all_sampled_nested_numbers_stop_calculation(name):
    # 검사 경로 표와 독립적으로 모든 표본·모든 행을 훑어 새 도구나 누락된 칸도 드러낸다.
    sample = SAMPLES[name]
    for path in numeric_leaves(sample):
        for flag in (True, False):
            args = with_value(sample, path, flag)
            try:
                result = call(name, args)
            except ToolError as exc:
                assert isinstance(exc.__cause__, ValidationError)
                continue
            if "error" in result:
                assert "결과" not in result
            elif name == "export_workbook" and path[0] == "calls":
                item = args["calls"][path[1]]
                assert item["label"] in result["결과"]["오류_call"]
                details = {d["순번"]: d for d in result["결과"]["오류_call_상세"]}
                detail = details[path[1] + 1]
                assert (detail["label"], detail["tool"]) == (item["label"], item["tool"])
                assert "error" in detail["오류"]
            elif name == "payment_withholding_rows" and path[0] == "rows":
                assert path[1] + 1 in result["결과"]["계산하지 않은 행"]
            else:
                pytest.fail(f"{name}.{path_text(path)}={flag} 입력을 계산함")


def test_workbook_checks_later_reserve_before_first_call(tmp_path, monkeypatch):
    monkeypatch.setenv("KTCM_WORK_DIR", str(tmp_path))
    def unexpected_call(*args, **kwargs):
        pytest.fail("기초잔액을 확인하기 전에 하위 도구를 호출함")

    monkeypatch.setattr(server.mcp, "call_tool", unexpected_call)
    calls = [{"tool": "corporate_tax", "args": {"year": 2025, "base": 100}},
             {"tool": "bad_debt_adjustment", "args": json.dumps({"prior_excess": False})}]
    assert server.export_workbook("기초잔액", json.dumps(calls)) == {
        "error": "입력 확인 필요 — 계산하지 않음",
        "문제": ["calls[1].args.prior_excess — 숫자 칸에 참거짓을 넣을 수 없습니다"],
        "오류 종류": "입력",
    }
    assert not list(tmp_path.glob("*.xlsx"))


def test_stdio_checks_encoded_rows_and_preserves_boolean_fields():
    from tests.test_entry_tool_catalog import stdio_peer

    args = deepcopy(SAMPLES["child_tax_credit"])
    with stdio_peer() as peer:
        original = peer.call("child_tax_credit", **args)["결과"]
        children = args["children"]
        children[1]["age"] = False
        args["children"] = json.dumps(children)
        assert peer.call("child_tax_credit", **args) == {
            "error": "입력 확인 필요 — 계산하지 않음",
            "문제": ["children[1].age — 숫자 칸에 참거짓을 넣을 수 없습니다"],
            "오류 종류": "입력",
        }
        children[1]["age"] = str(SAMPLES["child_tax_credit"]["children"][1]["age"])
        args["children"] = json.dumps(children)
        assert peer.call("child_tax_credit", **args)["결과"] == original


def schema_branches(schema, root):
    yield schema
    if "$ref" in schema:
        target = root
        for token in schema["$ref"].removeprefix("#/").split("/"):
            target = target[token.replace("~1", "/").replace("~0", "~")]
        yield from schema_branches(target, root)
    for union in ("anyOf", "oneOf", "allOf"):
        for branch in schema.get(union, ()):
            yield from schema_branches(branch, root)


def schema_nodes(schema, root, path=()):
    yield path, schema
    for branch in schema_branches(schema, root):
        for name, child in branch.get("properties", {}).items():
            key = name.replace(".", r"\.")
            yield from schema_nodes(child, root, (*path, "." + key))
        if isinstance(branch.get("items"), dict):
            yield from schema_nodes(branch["items"], root, (*path, "[]"))
        if isinstance(branch.get("additionalProperties"), dict):
            yield from schema_nodes(branch["additionalProperties"], root, (*path, ".*"))
        for i, child in enumerate(branch.get("prefixItems", [])):
            yield from schema_nodes(child, root, (*path, f"[{i}]"))


def schema_numeric_paths(schema):
    by_path = defaultdict(list)
    for path, node in schema_nodes(schema, schema):
        if len(path) > 1:
            by_path[path].append(node)
    for path, nodes in by_path.items():
        types = set()
        for node in nodes:
            for branch in schema_branches(node, schema):
                kind = branch.get("type", [])
                types.update([kind] if isinstance(kind, str) else kind)
        if types & {"integer", "number"}:
            union = {"anyOf": nodes, "$defs": schema.get("$defs", {})}
            validator = Draft202012Validator(union)
            if not any(validator.is_valid(flag) for flag in (True, False)):
                yield "".join(path).removeprefix(".")


@pytest.fixture(scope="module")
def public_numeric_paths():
    return {tool.name: set(schema_numeric_paths(tool.input_schema)) for tool in asyncio.run(server.mcp.list_tools())}


def test_all_registered_schemas_cover_nested_numeric_leaves(public_numeric_paths):
    from korean_tax_calc_mcp.engine.nested_numeric_paths import GUARDED_PATHS

    missing = {}
    for name, paths in public_numeric_paths.items():
        absent = paths.difference(GUARDED_PATHS.get(name, ()))
        if absent:
            missing[name] = sorted(absent)
    assert not missing, missing


def test_schema_inventory_distinguishes_nullable_and_boolean_unions_behind_refs():
    root = {"$defs": {"Row": {"type": "object", "properties": {
        "optional": {"anyOf": [{"type": "number"}, {"type": "null"}]},
        "flag_or_count": {"oneOf": [{"type": "integer"}, {"$ref": "#/$defs/Flag"}]},
        "anything": {"anyOf": [{"type": "integer"}, {"title": "자유 입력"}]},
    }}, "Flag": {"type": "boolean"}}, "properties": {
        "count": {"type": "integer"}, "rows": {"type": "array", "items": {"$ref": "#/$defs/Row"}},
    }}
    assert set(schema_numeric_paths(root)) == {"rows[].optional"}


def engine_source_rows():
    rows = (CALLS.parent / "nested_numeric_sources.tsv").read_text(encoding="utf-8").splitlines()
    for line in rows[1:]:
        name, source, *paths = line.split("\t")
        yield name, source, paths


def test_catalog_matches_schema_engine_sources_and_baselines(public_numeric_paths):
    from korean_tax_calc_mcp.engine.inputs import _NESTED_NUMERIC_PATHS

    evidence = defaultdict(set)
    for name, paths in public_numeric_paths.items():
        evidence[name].update(paths)
    for name, source, paths in engine_source_rows():
        evidence[name].update(paths)
    for case in CASES:
        name, _, path, _ = case.values
        # 통합 문서의 calls[].args는 각 하위 도구에 따라 다른 경로를 쓴다.
        if name != "export_workbook" or path[0] != "calls":
            evidence[name].add(re.sub(r"\[\d+\]", "[]", path_text(path)))
    assert {name: set(paths) for name, paths in _NESTED_NUMERIC_PATHS.items()} == {
        name: paths for name, paths in evidence.items() if paths
    }


def concrete_field(path):
    # []는 두 번째 행에서, 고정 인덱스는 지정한 위치에서 확인한다.
    parts = []
    for part in re.split(r"(?<!\\)\.|(?=\[)", path):
        if part.startswith("["):
            parts.append(int(part[1:-1] or "1"))
        else:
            parts.append("항목" if part == "*" else part.replace(r"\.", "."))
    return parts


def test_engine_numeric_fields_at_documented_paths():
    from korean_tax_calc_mcp.engine.nested_numeric_paths import ENGINE_CHECKED_PATHS, GUARDED_PATHS

    for name, source, paths in engine_source_rows():
        tool = server.mcp._tool_manager.get_tool(name)
        for path in paths:
            if path in ENGINE_CHECKED_PATHS.get(name, ()):
                # 자료 확보 상태나 행별 진단에 따라 해당 엔진이 검사한다.
                continue
            assert path in GUARDED_PATHS[name], (name, source, path)
            parts = concrete_field(path)
            for flag in (True, False):
                args = flag
                for key in reversed(parts):
                    args = [None] * key + [args] if isinstance(key, int) else {key: args}
                assert tool.fn(**args) == {
                    "error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"{path_text(parts)} — 숫자 칸에 참거짓을 넣을 수 없습니다"],
                    "오류 종류": "입력",
                }, (name, source, path)


@pytest.mark.parametrize("flag,gross", [(True, 0), (False, 50_000)])
def test_actual_cost_is_a_flag_for_travel_and_an_amount_for_lottery(flag, gross):
    travel = {"kind": "실비변상여비", "amount": 50_000, "facts": {"actual_cost": flag}}
    assert call("earned_income_gross_pay", {"year": 2025, "items": [travel]})["결과"]["총급여액"] == gross
    lottery = {"kind": "복권당첨금", "amount": 50_000, "actual_cost": flag}
    assert call("other_income_aggregate", {"year": 2025, "items": [lottery]}) == {
        "error": "입력 확인 필요 — 계산하지 않음",
        "문제": ["items[0].actual_cost — 숫자 칸에 참거짓을 넣을 수 없습니다"],
        "오류 종류": "입력",
    }


def test_stdio_strict_nested_integer_precedes_sdk_validation():
    from tests.test_entry_tool_catalog import stdio_peer

    args = deepcopy(SAMPLES["national_tax_refund_interest"])
    with stdio_peer() as peer:
        for flag in (True, False):
            args["payments"][0]["amount"] = flag
            assert peer.call("national_tax_refund_interest", **args) == {
                "error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["payments[0].amount — 숫자 칸에 참거짓을 넣을 수 없습니다"],
                "오류 종류": "입력",
            }


@pytest.mark.parametrize("name", ["national_tax_refund_interest", "local_tax_refund_interest", "refund_claim_benefit"])
@pytest.mark.parametrize("value", ["오입력", 1.5])
def test_refund_payments_keep_sdk_integer_errors(name, value):
    args = with_value(SAMPLES[name], ("payments", 0, "amount"), value)
    with pytest.raises(ToolError) as exc:
        call(name, args)
    errors = exc.value.__cause__.errors()
    assert [(e["loc"], e["type"]) for e in errors] == [(("payments", 0, "amount"), "int_type")]


@pytest.mark.parametrize("name,field,item,suffix", [
    ("verify_workbook", "checks", {"tolerance": False}, "tolerance"),
    ("export_workbook", "sources", {"less": True}, "less"),
    ("export_workbook", "scenarios", {"columns": [{"call": False}]}, "columns[0].call"),
    ("export_workbook", "key_figures", {"call": True}, "call"),
    ("export_workbook", "extra_sheets", {"rows": [[{"from_call": False}]]}, "rows[0][0].from_call"),
])
def test_workbook_json_list_and_single_row(name, field, item, suffix):
    required = {"path": "sample.xlsx"} if name == "verify_workbook" else {"title": "대조", "calls": []}
    for encoded in (json.dumps(item), json.dumps([item])):
        assert call(name, {**required, field: encoded}) == {
            "error": "입력 확인 필요 — 계산하지 않음",
            "문제": [f"{field}[0].{suffix} — 숫자 칸에 참거짓을 넣을 수 없습니다"],
            "오류 종류": "입력",
        }


def test_weighted_rate_skips_zero_amount_borrowing():
    # 금액 0인 차입금은 가중평균차입이자율(규칙 제43조①)의 분모·분자에 들지 않는다 — 1.0.2는 0으로 나눠 'Fraction(1, 0)'을 냈다.
    name, sample, path, _ = next(c.values if hasattr(c, "values") else c for c in CASES
                                 if path_text((c.values if hasattr(c, "values") else c)[2]) == "borrowings[0].amount")
    r = call(name, with_value(sample, path, 0))
    assert "error" not in r
    assert all("Fraction" not in str(v) for v in r.values())
