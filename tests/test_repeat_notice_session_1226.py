"""반복 호출 알림("같은 입력으로 n번째 계산입니다")은 같은 연결 안에서만 붙는다.
HTTP 서버 한 프로세스에 여러 사용자가 붙어도, 다른 세션이 같은 입력을 넣었다는 사실이 새지 않는다."""
import json

from starlette.testclient import TestClient

from korean_tax_calc_mcp import security, server
from tests.test_security_1202 import initialize

ARGS = {"base": 300_000_000, "year": 2026}


def _call(client, headers):
    response = client.post("/mcp", headers=headers, json={
        "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "corporate_tax", "arguments": ARGS}})
    assert response.status_code == 200, response.text
    body = response.text
    if "data:" in body:                       # text/event-stream
        body = next(line[5:] for line in body.splitlines() if line.startswith("data:"))
    return json.loads(json.loads(body)["result"]["content"][0]["text"])


def test_repeat_notice_stays_inside_one_http_session(monkeypatch):
    monkeypatch.setenv("KTCM_HTTP_HOSTS", "testserver")
    monkeypatch.delenv("KTCM_HTTP_TOKEN", raising=False)
    with TestClient(security.http_app(server.mcp, "127.0.0.1")) as client:
        first = initialize(client, {})
        second = initialize(client, {})
        a1, a2, b1 = _call(client, first), _call(client, first), _call(client, second)
    assert "안내" not in a1 and a1["결과"]["산출세액"] == 40_000_000
    assert a2["안내"].startswith("같은 입력으로 2번째")          # 같은 세션의 두 번째 호출
    assert "안내" not in b1 and b1["결과"] == a1["결과"]         # 다른 세션은 처음 부른 것으로 본다
    assert b1["호출_id"] == "c1"                                 # 호출 기록 번호도 세션마다 따로
    assert a1["엑셀"] == b1["엑셀"] and "export_workbook" in a1["엑셀"]
    assert a2["엑셀"] == 'verify_workbook 대조: {cell: "시트!칸", call: "c1"}'


def _text(r):
    return json.loads((r.content[0] if hasattr(r, "content") else r[0][0]).text)


def test_http_request_without_persistent_connection_gets_a_fresh_history_each_call(monkeypatch):
    """연결을 가를 수 없는 HTTP 호출(요청은 있는데 세션에 이어지는 연결 객체가 없음)은 호출마다 새 기록을 쓴다 —
    앞선 호출(누구의 것이든)을 세지 않으니 알림이 붙지 않는다."""
    import asyncio
    from types import SimpleNamespace

    context = SimpleNamespace(request_context=SimpleNamespace(request=object()), session=SimpleNamespace())
    seen = []

    async def probe(name, arguments, ctx):
        seen.append(server._CALL_HISTORY.get())

    monkeypatch.setattr(server, "_call_tool_original", probe)

    async def three_times():
        for _ in range(3):
            await server._call_tool_with_history("corporate_tax", ARGS, context)

    asyncio.run(three_times())
    assert len(seen) == 3 and len({id(h) for h in seen}) == 3 and all(h is not server._LOCAL_HISTORY for h in seen)


def test_no_repeat_notice_in_http_mode_without_context():
    """HTTP 방식인데 context 없이 불려도(세 번) 알림이 없다 — 호출마다 새 기록."""
    import asyncio

    async def three_times():
        reset = security.HTTP_MODE.set(True)
        try:
            return [_text(await server.mcp.call_tool("corporate_tax", ARGS)) for _ in range(3)]
        finally:
            security.HTTP_MODE.reset(reset)

    assert not any("안내" in r for r in asyncio.run(three_times()))


def test_http_excel_guidance_on_each_request_without_a_connection():
    import asyncio
    from types import SimpleNamespace

    ctx = SimpleNamespace(request_context=SimpleNamespace(request=object()), session=SimpleNamespace())
    for _ in range(2):
        result = _text(asyncio.run(server.mcp.call_tool("corporate_tax", ARGS, ctx)))
        assert result["호출_id"] == "c1" and 'call: "c1"' in result["엑셀"]
        assert "verify_workbook" in result["엑셀"] and "export_workbook" in result["엑셀"]


def test_no_repeat_notice_when_http_call_bypasses_the_session_wrapper():
    """HTTP 방식에서 도구 함수가 연결별 기록 없이(프로세스 공용 기록으로) 불리면 알림을 붙이지 않는다 — 다른 사용자의 호출이 섞였을 수 있다."""
    reset = security.HTTP_MODE.set(True)
    try:
        results = [server.corporate_tax(base=ARGS["base"], year=ARGS["year"]) for _ in range(3)]
    finally:
        security.HTTP_MODE.reset(reset)
    assert not any("안내" in r for r in results) and results[0]["결과"]["산출세액"] == 40_000_000
    # stdio(한 사용자)에서는 종전대로 두 번째부터 알린다
    assert "안내" in server.corporate_tax(base=ARGS["base"], year=ARGS["year"])
