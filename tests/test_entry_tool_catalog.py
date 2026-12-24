"""Exercise tool discovery over the stdio entry point and the streamable HTTP app."""

import asyncio
from contextlib import contextmanager
import itertools
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from korean_tax_calc_mcp import security, server


@pytest.mark.parametrize(("query", "expected", "max_rank"), [
    ("아파트 매매 취득세", "calc_acquisition_house", 1),
    ("전기차 연납 자동차세", "vehicle_ownership_tax", 1),
    ("자동차 매매 취득세", "vehicle_acquisition_tax", 1),
    ("근저당권 설정 등록면허세", "registration_license_tax", 2),
    ("상가 건물분 재산세", "nonresidential_property_tax", 2),
    ("자동차세 일할 정산", "vehicle_tax_proration", 1),
    ("주택 재산세 도시지역분", "residential_property_tax", 1),
    ("종합소득 개인지방소득세", "local_comprehensive_income_tax", 1),
    ("법인세 최저한세 조정", "minimum_tax_adjustment", 1),
    ("감가상각 시부인", "depreciation_adjustment", 1),
    ("증여재산공제", "gift_tax", 1),
    ("비거주자 사용료 원천징수", "nonresident_withholding", 1),
    ("비상장주식 상속 평가", "unlisted_stock_valuation", 1),
    ("간이과세자 확정신고", "simplified_vat_return", 1),
    ("일반과세자 부가가치세 신고서", "vat_return_general", 1),
    ("외국인 근로자 단일세율", "foreign_worker_flat_tax", 1),
    ("이전가격 정상가격 범위", "arm_length_range", 1),
    ("부동산 양도 장기보유특별공제", "capital_gains_income", 1),
    ("국외지배주주 과소자본", "thin_capitalization", 1),
    ("해외현지법인 명세서 제출", "overseas_subsidiary_statement", 1),
])
def test_find_tool_ranks_tax_questions(query, expected, max_rank):
    candidates = server.find_tool(query=query)["결과"]["후보"]
    top = {item["도구"]: item for item in candidates[:max_rank]}
    assert expected in top
    assert top[expected]["국문 설명"]


@pytest.mark.parametrize("group", ["full", "default", "vat"])
def test_direct_find_tool_previews_group(group):
    guide = server.find_tool()["결과"]
    preview = server.find_tool(group=group)["결과"]
    assert preview["선택"] == group
    assert preview["묶음"] == guide["묶음"]
    assert server.find_tool()["결과"] == guide
    assert "error" in server.find_tool(group="unknown")


@pytest.mark.parametrize("initial", ["default", "full"])
def test_middleware_without_connection_uses_startup_profile(monkeypatch, initial):
    catalog = server._entry_catalog
    monkeypatch.setattr(catalog, "initial", initial)
    ctx = SimpleNamespace(session=SimpleNamespace(), method="tools/call", params={"name": "find_tool"})
    group = "full" if initial == "default" else "default"

    async def call_find_tool(ctx):
        return server.find_tool(group=group)

    preview = asyncio.run(catalog.middleware(ctx, call_find_tool))
    assert preview["결과"]["선택"] == group

    tools = [{"name": "find_tool"}, {"name": "vat_deemed_rent"}]

    async def list_tools(ctx):
        return {"tools": tools}

    ctx.method = "tools/list"
    listing = asyncio.run(catalog.middleware(ctx, list_tools))
    assert listing["tools"] == (tools if initial == "full" else [{"name": "find_tool"}])


def test_http_calls_without_connection_keep_history_local_to_request(monkeypatch):
    ctx = SimpleNamespace(session=SimpleNamespace(), request_context=SimpleNamespace(request=object()))

    async def record(name, arguments, context):
        assert security.HTTP_MODE.get()
        assert server.call_record("c1") is None
        return server._record_call(name, ("test",), arguments, {})

    monkeypatch.setattr(server, "_call_tool_original", record)
    assert asyncio.run(server.mcp.call_tool("probe", {}, ctx)) == "c1"
    assert asyncio.run(server.mcp.call_tool("probe", {}, ctx)) == "c1"


class Peer:
    def __init__(self, exchange):
        self.exchange = exchange
        self.ids = itertools.count(1)
        self.notifications = []
        hello = self.request("initialize", {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "catalog-test", "version": "1"},
        })
        assert hello["capabilities"]["tools"]["listChanged"]
        self.exchange({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def request(self, method, params=None):
        request = {"jsonrpc": "2.0", "id": next(self.ids), "method": method}
        if params is not None:
            request["params"] = params
        messages = self.exchange(request)
        self.notifications.extend(msg["method"] for msg in messages if "method" in msg)
        reply, = (msg for msg in messages if msg.get("id") == request["id"])
        assert "error" not in reply, reply
        return reply["result"]

    def listing(self):
        tools = self.request("tools/list")["tools"]
        by_name = {tool["name"]: tool for tool in tools}
        assert len(tools) == len(by_name)
        return by_name

    def call(self, name, **arguments):
        reply = self.request("tools/call", {"name": name, "arguments": arguments})
        assert not reply.get("isError"), reply
        return json.loads(reply["content"][0]["text"])


@contextmanager
def stdio_peer(*options):
    with subprocess.Popen(
        [sys.executable, "-m", "korean_tax_calc_mcp", *options],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
        cwd=Path(__file__).resolve().parents[1],
    ) as process:
        def exchange(message):
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
            messages = []
            if "id" in message:
                for line in process.stdout:
                    reply = json.loads(line)
                    messages.append(reply)
                    if reply.get("id") == message["id"]:
                        break
            return messages

        try:
            yield Peer(exchange)
        finally:
            process.stdin.close()


def http_peer(client):
    headers = {"accept": "application/json, text/event-stream"}

    def exchange(message):
        response = client.post("/mcp", headers=headers, json=message)
        response.raise_for_status()
        if message["method"] == "initialize":
            headers["mcp-session-id"] = response.headers["mcp-session-id"]
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]

    return Peer(exchange)


@pytest.fixture(params=["stdio", "http"])
def peers(request, monkeypatch):
    if request.param == "stdio":
        with stdio_peer() as first, stdio_peer() as second:
            yield first, second
    else:
        monkeypatch.delenv("KTCM_HTTP_TOKEN", raising=False)
        with TestClient(security.http_app(server.mcp, "localhost"), base_url="http://localhost") as client:
            yield http_peer(client), http_peer(client)


def test_entry_search_select_call_and_isolation(peers):
    first, second = peers
    entry = first.listing()
    assert set(entry) == {"find_tool"}
    assert second.listing() == entry
    guide = first.call("find_tool")["결과"]
    assert guide["선택"] == "default"
    candidate = first.call("find_tool", query="부가세 간주임대료")["결과"]["후보"][0]
    assert (candidate["도구"], candidate["묶음"]) == ("vat_deemed_rent", "vat")
    # A previously configured client can call an unlisted tool by name.
    rent = first.call(candidate["도구"], deposit=300_000_000, days=182, period="2024-1")
    assert rent["결과"]["간주임대료"] == 5_221_311

    assert first.call("find_tool", group="vat")["결과"]["선택"] == "vat"
    assert "notifications/tools/list_changed" in first.notifications
    visible = first.listing()
    assert second.listing() == entry
    second.call("find_tool", group="income")
    income = second.listing()
    commercial = second.call("find_tool", query="비주택 임대소득")["결과"]["후보"][0]
    assert (commercial["도구"], commercial["묶음"]) == ("commercial_rental_income", "income")
    assert commercial["도구"] in income and commercial["도구"] not in visible
    assert candidate["도구"] not in income
    sample = server._DISCOVERED_TOOLS[commercial["도구"]].sample
    assert second.call(commercial["도구"], **sample)["결과"]["간주임대료"] == 2_036_311
    assert "error" in first.call("find_tool", group="unknown")
    assert first.listing() == visible

    first.call("find_tool", group="full")
    full = first.listing()
    expected_names = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    assert full.keys() == expected_names
    assert len(visible.keys() - entry.keys()) == guide["묶음"]["vat"]["도구 수"]
    assert visible[candidate["도구"]] == full[candidate["도구"]]
    assert "income_tax" not in visible
    assert second.listing() == income
    for tool in server._DISCOVERED_TOOLS.values():
        assert (tool.name in visible) == (tool.group == "vat")

    first.call("find_tool", group="default")
    assert first.listing() == entry


def check_full_startup(peer):
    assert peer.listing().keys() == {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    peer.call("find_tool", group="default")
    assert set(peer.listing()) == {"find_tool"}


def test_full_startup_stdio():
    with stdio_peer("--tool-profile", "full") as peer:
        check_full_startup(peer)


def test_full_startup_http(monkeypatch):
    import uvicorn

    def serve(app, host, port):
        with TestClient(app, base_url=f"http://{host}:{port}") as client:
            check_full_startup(http_peer(client))

    monkeypatch.setattr(uvicorn, "run", serve)
    monkeypatch.setattr(server._entry_catalog, "initial", "default")
    monkeypatch.delenv("KTCM_HTTP_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["korean-tax-calc-mcp", "--http", "--tool-profile", "full"])
    server.main()


def test_every_registered_tool_has_a_declared_group():
    from korean_tax_calc_mcp.tool_groups import LEGACY_GROUPS

    by_name = server._entry_catalog.by_name
    assert by_name.keys() == {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    assert set(by_name.values()) == set(LEGACY_GROUPS)
    assert "other" not in by_name.values()


def test_local_tax_and_valuation_membership():
    local_tax = {
        "calc_acquisition_house", "vehicle_acquisition_tax", "vehicle_ownership_tax",
        "vehicle_tax_proration", "registration_license_tax", "residential_property_tax",
        "nonresidential_property_tax", "local_comprehensive_income_tax", "local_tax_penalty",
        "housing_holding_tax",
    }
    valuation = {
        "stock_major_shareholder", "stock_capital_gains_tax", "unlisted_stock_valuation",
        "stock_basis_income_tax", "stock_price_lookup", "official_property_price", "building_standard_price",
    }
    by_name = server._entry_catalog.by_name
    assert {by_name[name] for name in local_tax} == {"local_tax"}
    assert {by_name[name] for name in valuation} == {"valuation"}


def test_initial_groups_then_select_one(monkeypatch):
    monkeypatch.setenv("KTCM_TOOL_GROUPS", "local_tax, valuation,local_tax")
    monkeypatch.setenv("KTCM_TOOL_PROFILE", "full")
    with stdio_peer() as peer:
        assert peer.call("find_tool")["결과"]["선택"] == ["local_tax", "valuation"]
        by_name = server._entry_catalog.by_name
        local = {name for name, key in by_name.items() if key == "local_tax"} | {"find_tool"}
        valuation = {name for name, key in by_name.items() if key == "valuation"}
        assert peer.listing().keys() == local | valuation
        peer.call("find_tool", group="local_tax")
        assert "notifications/tools/list_changed" in peer.notifications
        assert peer.listing().keys() == local
        peer.call("find_tool", group="default")
        assert peer.listing().keys() == {"find_tool"}


def test_profile_environment_and_cli_precedence(monkeypatch):
    monkeypatch.delenv("KTCM_TOOL_GROUPS", raising=False)
    monkeypatch.setenv("KTCM_TOOL_PROFILE", "full")
    with stdio_peer() as peer:
        check_full_startup(peer)
    monkeypatch.setenv("KTCM_TOOL_GROUPS", "valuation")
    with stdio_peer("--tool-profile", "default") as peer:
        assert peer.listing().keys() == {"find_tool"}


@pytest.mark.parametrize(("variable", "value"), [
    ("KTCM_TOOL_GROUPS", "local_tax,unknown"), ("KTCM_TOOL_PROFILE", "unknown"),
])
def test_invalid_startup_selection_exits_with_usage_error(monkeypatch, capsys, variable, value):
    monkeypatch.delenv("KTCM_TOOL_GROUPS", raising=False)
    monkeypatch.setenv(variable, value)
    monkeypatch.setattr(sys, "argv", ["korean-tax-calc-mcp"])
    with pytest.raises(SystemExit) as exc:
        server.main()
    assert exc.value.code == 2
    assert variable in capsys.readouterr().err


def test_listing_drops_generated_titles_but_keeps_meaning():
    from korean_tax_calc_mcp.tool_catalog import without_auto_titles

    schema = {"title": "fooArguments", "type": "object", "properties": {
        "title": {"title": "Title", "type": "string", "description": "문서 제목", "default": {"title": "보존"}},
        "amount": {"anyOf": [{"title": "X", "type": "integer"}, {"type": "null"}], "enum": [{"title": "보존"}]},
    }}
    assert without_auto_titles(schema) == {"type": "object", "properties": {
        "title": {"type": "string", "description": "문서 제목", "default": {"title": "보존"}},
        "amount": {"anyOf": [{"type": "integer"}, {"type": "null"}], "enum": [{"title": "보존"}]},
    }}
    with stdio_peer("--tool-profile", "full") as peer:
        listing = peer.listing()
    registered = {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}
    assert listing.keys() == registered.keys()
    for name, tool in listing.items():
        original = registered[name].model_dump(mode="json", by_alias=True, exclude_none=True)["inputSchema"]
        assert tool["inputSchema"] == without_auto_titles(original)
        assert tool["inputSchema"].get("required", []) == original.get("required", [])
        assert tool["inputSchema"]["properties"].keys() == original["properties"].keys()
