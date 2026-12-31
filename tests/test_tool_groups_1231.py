"""Pin the initial tool list and group selection for stdio and HTTP on both protocol eras."""

from contextlib import contextmanager
import itertools
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

import pytest
from starlette.testclient import TestClient

from korean_tax_calc_mcp import security, server

LEGACY, MODERN = "2025-11-25", "2026-07-28"
TIMEOUT = 60      # seconds to wait for a stdio server before failing
CHANGED = "notifications/tools/list_changed"
MARKER = "notifications/prompts/list_changed"
SUBSCRIPTION_ID = "io.modelcontextprotocol/subscriptionId"
ENVELOPE = {"_meta": {"io.modelcontextprotocol/protocolVersion": MODERN,
                      "io.modelcontextprotocol/clientCapabilities": {}}}
SERVER = ("-m", "korean_tax_calc_mcp")
# The same server, but its first two group choices overlap: neither proceeds until both have
# started, and an unknown group is answered only after the other call has made its choice.
# Asking for the menu also publishes a prompt list change, which marks a point in the subscription.
OVERLAPPING_SERVER = ("-c", """
import itertools, threading
import anyio.from_thread
from mcp.server.subscriptions import PromptsListChanged
from korean_tax_calc_mcp import server
browse, turns = server._entry_catalog.browse, itertools.count()
both, chosen = threading.Barrier(2), threading.Event()
def overlapping(group):
    if not group:
        anyio.from_thread.run(server._entry_catalog.changes.publish, PromptsListChanged())
    if group and next(turns) < 2:
        both.wait(30)
        if group == "unknown":
            assert chosen.wait(30)
    try:
        return browse(group)
    finally:
        chosen.set()
server._entry_catalog.browse = overlapping
server.main()
""")


def group_names(*groups):
    return {"find_tool"} | {name for name, group in server._entry_catalog.by_name.items() if group in groups}


class Peer:
    """Speaks JSON-RPC directly, so every notification on the wire is visible."""

    def __init__(self, exchange, version):
        self.exchange, self.version = exchange, version
        self.ids = itertools.count(1)
        self.notifications = []
        if version == LEGACY:
            self.opening = self.request("initialize", {"protocolVersion": LEGACY, "capabilities": {},
                                                       "clientInfo": {"name": "groups-test", "version": "1"}})
            self.exchange({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def message(self, method, params=None):
        params = {**(params or {}), **(ENVELOPE if self.version == MODERN else {})}
        return {"jsonrpc": "2.0", "id": next(self.ids), "method": method, "params": params}

    def request(self, method, params=None):
        message = self.message(method, params)
        messages = self.exchange(message)
        self.notifications.extend(msg for msg in messages if "method" in msg)
        reply, = (msg for msg in messages if msg.get("id") == message["id"])
        assert "error" not in reply, reply
        return reply["result"]

    def listing(self):
        names = [tool["name"] for tool in self.request("tools/list")["tools"]]
        assert len(names) == len(set(names))
        return set(names)

    def find(self, **arguments):
        reply = self.request("tools/call", {"name": "find_tool", "arguments": arguments})
        return json.loads(reply["content"][0]["text"])

    def changes(self):
        return [msg for msg in self.notifications if msg["method"] == CHANGED]

    def subscribed_changes(self):
        return [msg for msg in self.changes() if SUBSCRIPTION_ID in ((msg.get("params") or {}).get("_meta") or {})]


@contextmanager
def stdio_peer(version, program=SERVER, **settings):
    env = {key: value for key, value in os.environ.items() if not key.startswith("KTCM_")}
    with subprocess.Popen(
        [sys.executable, *program], env={**env, **settings},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
        cwd=Path(__file__).resolve().parents[1],
    ) as process:
        lines = queue.Queue()

        def pump():      # a pipe read has no timeout, so read in a thread and wait on the queue
            for line in process.stdout:
                lines.put(line)
            lines.put(None)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()

        def exchange(message, *others, until=None):
            """Send the messages, then read until the first one's reply, or until the message that `until` accepts."""
            until = until or (lambda msg: msg.get("id") == message["id"])
            late = f"no answer to {message['method']} within {TIMEOUT} seconds"
            deadline = time.monotonic() + TIMEOUT
            process.stdin.write("".join(json.dumps(each) + "\n" for each in (message, *others)))
            process.stdin.flush()
            messages = []
            while "id" in message:
                try:
                    line = lines.get(timeout=max(0, deadline - time.monotonic()))
                except queue.Empty:
                    pytest.fail(late)
                if time.monotonic() > deadline:      # an answer that was read too late does not count
                    pytest.fail(late)
                if line is None:
                    pytest.fail(f"the server closed its output before answering {message['method']}")
                messages.append(json.loads(line))
                if until(messages[-1]):
                    break
            return messages

        try:
            yield Peer(exchange, version)
        finally:
            try:
                process.stdin.close()
                process.wait(TIMEOUT)      # let the server finish writing before the pipe closes
            finally:
                process.kill()      # does nothing if the server has already exited
                reader.join(TIMEOUT)


def http_peer(client, version):
    headers = {"accept": "application/json, text/event-stream"}

    def exchange(message):
        extra = {}
        if version == MODERN:
            extra = {"mcp-protocol-version": MODERN, "mcp-method": message["method"]}
            if message["method"] == "tools/call":
                extra["mcp-name"] = message["params"]["name"]
        response = client.post("/mcp", headers={**headers, **extra}, json=message)
        response.raise_for_status()
        if message["method"] == "initialize":
            headers["mcp-session-id"] = response.headers["mcp-session-id"]
        if response.headers.get("content-type", "").startswith("application/json") and response.content:
            return [response.json()]
        return [json.loads(line[6:]) for line in response.text.splitlines()
                if line.startswith("data: ") and line[6:].strip()]

    return Peer(exchange, version)


@pytest.fixture
def http_client(monkeypatch):
    monkeypatch.delenv("KTCM_HTTP_TOKEN", raising=False)
    monkeypatch.setattr(server._entry_catalog, "initial", "default")
    with TestClient(security.http_app(server.mcp, "localhost"), base_url="http://localhost") as client:
        yield client


@pytest.fixture(params=[("stdio", LEGACY), ("stdio", MODERN), ("http", LEGACY), ("http", MODERN)],
                ids=lambda param: "-".join(param))
def peers(request):
    transport, version = request.param
    if transport == "stdio":
        with stdio_peer(version) as first, stdio_peer(version) as second:
            yield transport, first, second
    else:
        client = request.getfixturevalue("http_client")
        yield transport, http_peer(client, version), http_peer(client, version)


def test_initial_list_is_find_tool_only(peers):
    _, first, second = peers
    assert first.listing() == {"find_tool"}
    assert second.listing() == {"find_tool"}


def test_group_choice_switches_resets_and_stays_on_its_connection(peers):
    transport, first, second = peers
    if (transport, first.version) == ("http", MODERN):
        pytest.skip("this connection cannot remember a choice; see the stateless tests")
    assert first.find(group="corporate")["결과"]["선택"] == "corporate"
    assert first.listing() == group_names("corporate") != {"find_tool"}
    assert len(first.changes()) == 1
    assert second.listing() == {"find_tool"}

    # The last choice replaces the previous one, and connections choose independently.
    first.find(group="vat")
    second.find(group="income")
    assert first.listing() == group_names("vat")
    assert second.listing() == group_names("income")
    assert first.find()["결과"]["선택"] == "vat"

    assert "error" in first.find(group="unknown")
    assert first.listing() == group_names("vat")
    first.find(group="vat")
    assert len(first.changes()) == 2      # an error or a repeated choice changes nothing

    first.find(group="full")
    assert first.listing() == set(server._entry_catalog.by_name)
    first.find(group="default")
    assert first.listing() == {"find_tool"}
    assert len(first.changes()) == 4
    assert second.listing() == group_names("income")
    assert len(second.changes()) == 1


def test_new_stdio_connection_starts_from_the_initial_list():
    with stdio_peer(MODERN) as first:
        first.find(group="vat")
        assert first.listing() == group_names("vat")
        with stdio_peer(MODERN) as later:
            assert later.listing() == {"find_tool"}


def test_startup_groups_stay_until_a_choice_on_modern_stdio():
    with stdio_peer(MODERN, KTCM_TOOL_GROUPS="local_tax,valuation") as peer:
        assert peer.listing() == group_names("local_tax", "valuation")
        peer.find(group="vat")
        assert peer.listing() == group_names("vat")
        peer.find(group="default")
        assert peer.listing() == {"find_tool"}


def subscribe(peer):
    # The reply only arrives when the subscription ends, so wait for the acknowledgement instead.
    peer.notifications += peer.exchange(
        {"jsonrpc": "2.0", "method": "subscriptions/listen", "id": "listen",
         "params": {"notifications": {"toolsListChanged": True, "promptsListChanged": True}, **ENVELOPE}},
        until=lambda msg: msg.get("method") == "notifications/subscriptions/acknowledged")
    assert peer.subscribed_changes() == []


def test_modern_stdio_tells_subscribers():
    with stdio_peer(MODERN) as peer:
        subscribe(peer)
        peer.find(group="vat")
        for _ in range(20):      # the subscription writes from its own task
            peer.listing()
            if peer.subscribed_changes():
                break
        peer.listing()
        assert len(peer.subscribed_changes()) == 1


@pytest.mark.parametrize("version", [LEGACY, MODERN])
@pytest.mark.parametrize(("groups", "changed"), [
    (("vat", "unknown"), 1),      # only the call that switched the group tells the client
    (("vat", "vat"), 1),          # the second of two equal choices changes nothing
    (("vat", "income"), 2),       # two real switches are both reported
])
def test_overlapping_choices_on_stdio_report_only_real_changes(version, groups, changed):
    with stdio_peer(version, OVERLAPPING_SERVER) as peer:
        if version == MODERN:
            subscribe(peer)
        calls = [peer.message("tools/call", {"name": "find_tool", "arguments": {"group": group}}) for group in groups]
        waiting = {call["id"] for call in calls}
        messages = peer.exchange(*calls, until=lambda msg: waiting.discard(msg.get("id")) or not waiting)
        peer.notifications += [msg for msg in messages if "method" in msg]
        replies = {msg["id"]: json.loads(msg["result"]["content"][0]["text"]) for msg in messages if "result" in msg}
        assert ["error" in replies[call["id"]] for call in calls] == [group == "unknown" for group in groups]
        assert peer.listing() in [group_names(group) for group in groups if group != "unknown"]

        def check(expected):
            if version == MODERN:
                # A subscription delivers in order, so everything published before the marker arrives before it.
                menu = peer.message("tools/call", {"name": "find_tool", "arguments": {}})
                messages = peer.exchange(menu, until=lambda msg: msg.get("method") == MARKER)
                peer.notifications += [msg for msg in messages if "method" in msg]
            subscribed = len(peer.subscribed_changes())
            assert subscribed == (expected if version == MODERN else 0)
            assert len(peer.changes()) - subscribed == expected

        check(changed)      # the overlapping calls alone, before another change could hide a duplicate
        peer.find(group="default")
        check(changed + 1)


@pytest.mark.parametrize("initial", ["default", "full", ("local_tax", "valuation")])
def test_modern_http_reports_that_nothing_was_turned_on(http_client, monkeypatch, initial):
    catalog = server._entry_catalog
    monkeypatch.setattr(catalog, "initial", initial)
    published = []
    unsubscribe = catalog.changes.subscribe(published.append)
    try:
        peer = http_peer(http_client, MODERN)
        before = peer.listing()
        assert before == {"default": {"find_tool"}, "full": set(catalog.by_name)}.get(
            initial, group_names("local_tax", "valuation"))
        shown = list(initial) if isinstance(initial, tuple) else initial
        menu = peer.find()["결과"]
        assert menu["선택"] == shown
        assert "KTCM_TOOL_GROUPS" in menu["안내"] and "find_tool(group=" not in menu["안내"]
        answer = peer.find(group="vat")["결과"]
        assert answer.keys() == menu.keys() == {"선택", "묶음", "안내"}
        assert answer["선택"] == shown
        assert answer["묶음"] == menu["묶음"]
        assert answer["안내"].startswith("묶음을 켜지 않았습니다.")
        assert "KTCM_TOOL_GROUPS" in answer["안내"] and "--tool-profile full" in answer["안내"]
        assert peer.listing() == before
        assert "error" in peer.find(group="unknown")
        assert peer.find(query="부가세 간주임대료")["결과"]["후보"][0]["도구"] == "vat_deemed_rent"
        assert peer.notifications == [] and published == []
    finally:
        unsubscribe()


def test_only_modern_http_instructions_point_to_the_startup_settings(peers):
    transport, peer, _ = peers
    opening = peer.opening if peer.version == LEGACY else peer.request("server/discover")
    text, usual = opening["instructions"], server.mcp.instructions
    sentence = "find_tool()로 묶음을 보고 find_tool(group=묶음 이름)으로 이 연결의 도구 목록을 펼친다. "
    before, after = usual.split(sentence)
    if (transport, peer.version) != ("http", MODERN):
        assert text == usual
        return
    assert text.startswith(before) and text.endswith(after)      # nothing else differs
    changed = text[len(before):len(text) - len(after)]
    assert "find_tool(group=" not in text and "대화 중에 묶음을 켤 수 없다" in changed
    assert "KTCM_TOOL_GROUPS" in changed and "--tool-profile full" in changed


def test_http_eras_do_not_share_a_choice(http_client):
    legacy, modern = http_peer(http_client, LEGACY), http_peer(http_client, MODERN)
    legacy.find(group="vat")
    modern.find(group="income")
    assert legacy.listing() == group_names("vat")
    assert modern.listing() == {"find_tool"}
    assert http_peer(http_client, LEGACY).listing() == {"find_tool"}
