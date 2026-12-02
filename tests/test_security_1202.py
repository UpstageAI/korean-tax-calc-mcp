from io import BytesIO

import pytest
from starlette.testclient import TestClient

from korean_tax_calc_mcp import security, server


def initialize(client, headers):
    headers = {**headers, "accept": "application/json, text/event-stream"}
    response = client.post("/mcp", headers=headers, json={
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                   "clientInfo": {"name": "security-test", "version": "1"}},
    })
    assert response.status_code == 200, response.text
    headers["mcp-session-id"] = response.headers["mcp-session-id"]
    assert client.post("/mcp", headers=headers, json={
        "jsonrpc": "2.0", "method": "notifications/initialized",
    }).status_code == 202
    return headers


def test_sec_01_auth_and_host_origin_policy(monkeypatch):
    monkeypatch.delenv("KTCM_HTTP_TOKEN", raising=False)
    monkeypatch.delenv("KTCM_HTTP_HOSTS", raising=False)
    with pytest.raises(ValueError):
        security.http_app(server.mcp, "0.0.0.0")

    monkeypatch.setenv("KTCM_HTTP_TOKEN", "test-token")
    monkeypatch.setenv("KTCM_HTTP_HOSTS", "testserver")
    monkeypatch.setenv("KTCM_HTTP_ORIGINS", "https://client.example")
    with TestClient(security.http_app(server.mcp, "0.0.0.0")) as client:
        assert client.post("/mcp").status_code == 401
        headers = {"authorization": "Bearer test-token", "accept": "application/json, text/event-stream"}
        assert client.post("/mcp", headers={**headers, "host": "unexpected.example"}, json={}).status_code == 421
        assert client.post("/mcp", headers={**headers, "origin": "https://unexpected.example"}, json={}).status_code == 403
        initialize(client, {**headers, "origin": "https://client.example"})


def test_sec_02_pdf_and_spreadsheet_read_fences(tmp_path, monkeypatch):
    from korean_tax_calc_mcp.audit.agents.upstage import _pdf_data
    from korean_tax_calc_mcp.engine.calc_tp_screen import load_rows

    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setenv("KTCM_WORK_DIR", str(work))
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF-")
    alias = work / "alias.pdf"
    alias.symlink_to(outside)
    with pytest.raises(ValueError, match="허용 작업 폴더"):
        _pdf_data(alias)
    bad = work / "bad.pdf"
    bad.write_bytes(b"not-a-pdf")
    with pytest.raises(ValueError, match="PDF 헤더"):
        _pdf_data(bad)
    with pytest.raises(ValueError):
        load_rows(file_path=bad)


def test_sec_03_export_rejects_outside_directory(tmp_path, monkeypatch):
    from korean_tax_calc_mcp.tools_export import export_workbook_impl

    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setenv("KTCM_WORK_DIR", str(work))
    result = export_workbook_impl("test", [{"tool": "corporate_income_tax", "args": {}}], str(tmp_path))
    assert "output_dir" in result["error"]
    reset = security.HTTP_MODE.set(True)
    try:
        with pytest.raises(ValueError, match="HTTP 모드"):
            security.workspace_path(work)
    finally:
        security.HTTP_MODE.reset(reset)


def test_sec_04_history_is_scoped_to_http_session(monkeypatch):
    monkeypatch.setenv("KTCM_HTTP_HOSTS", "testserver")
    monkeypatch.delenv("KTCM_HTTP_TOKEN", raising=False)
    captured = []

    async def probe(name, arguments, context):
        captured.append((server.call_record("c1"), security.HTTP_MODE.get()))
        server._record_call(name, ("test", 1), {}, {"amount": 1})
        from mcp.types import CallToolResult
        return CallToolResult(content=[])

    monkeypatch.setattr(server, "_call_tool_original", probe)
    with TestClient(security.http_app(server.mcp, "127.0.0.1")) as client:
        first = initialize(client, {})
        second = initialize(client, {})
        for headers in (first, first, second):
            response = client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "probe", "arguments": {}},
            })
            assert response.status_code == 200, response.text
    assert [record is not None for record, _ in captured] == [False, True, False]
    assert all(is_http for _, is_http in captured)


@pytest.mark.parametrize("text", ["=text", "+text", "-text", "@text", "  =text", "\ttext", "\rtext"])
def test_sec_05_text_stays_text(text):
    from openpyxl import Workbook
    from korean_tax_calc_mcp.forms_workbook import render_form_sheet

    ws = Workbook().active
    template = {"key": "test", "sheet": "Test", "slots": [], "cells": [
        {"r": "A1:B1", "t": "{{법인명}} · {{label}}"},
        {"r": "A2", "t": "{{법인명}} · {{label}}"},
    ]}
    render_form_sheet(ws, template, None, {}, {}, company=text + "{{label}}", label="suffix")
    for coordinate in ("A1", "A2"):
        cell = ws[coordinate]
        assert cell.data_type == "s" and cell.quotePrefix
        assert cell.value == text + "{{label}} · suffix"


def test_sec_06_formula_range_limit():
    from openpyxl import Workbook
    from korean_tax_calc_mcp.workbook_cache import evaluate_workbook

    book = Workbook()
    book.active["A1"] = "=SUM(B1:B20001)"
    _, skipped = evaluate_workbook(book)
    assert any(coord == "A1" and "범위" in why for _, coord, why in skipped)


def test_sec_08_vworld_key_is_env_only_and_masked(tmp_path, monkeypatch):
    from urllib.error import URLError
    from korean_tax_calc_mcp.engine import calc_official_price as price

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("VWORLD_KEY", raising=False)
    (tmp_path / ".env").write_text("VWORLD_KEY=ignored")
    assert price._key() is None

    def fail(url, **kwargs):
        raise URLError(url)

    monkeypatch.setenv("VWORLD_KEY", "test+secret")
    monkeypatch.setattr(price.urllib.request, "urlopen", fail)
    with pytest.raises(RuntimeError) as error:
        price.vworld_fetch("/test", {})
    assert "test+secret" not in str(error.value)
    assert "test%2Bsecret" not in str(error.value)


def test_sec_10_dependency_floors():
    from importlib.metadata import version
    from packaging.version import Version
    import openpyxl

    assert Version(version("pypdf")) >= Version("7.0.1")
    assert Version(version("mcp")) >= Version("2.3.0")
    assert openpyxl.DEFUSEDXML


def test_sec_11_file_response_and_row_limits(tmp_path, monkeypatch):
    from korean_tax_calc_mcp.engine.calc_tp_screen import load_rows

    monkeypatch.setenv("KTCM_WORK_DIR", str(tmp_path))
    source = tmp_path / "sample.csv"
    source.write_text("company_id\ncompany")
    monkeypatch.setattr(security, "MAX_FILE_BYTES", 4)
    with pytest.raises(ValueError, match="크기"):
        load_rows(file_path=source)
    with pytest.raises(ValueError, match="행 수"):
        load_rows(rows=[{}] * 50_001)
    with pytest.raises(ValueError, match="크기"):
        security.bounded_read(BytesIO(b"12345"), 4)
