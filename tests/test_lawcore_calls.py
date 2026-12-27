"""계산 MCP의 법령 전송·캐시·도구 응답에 정본의 프로세스 공용 상한을 적용한다."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request
from unittest.mock import Mock

import pytest

from korean_tax_calc_mcp.audit.agents import law, related
from korean_tax_calc_mcp.lawcore import calls, source

FAKE_OC = "example-law-credential"


@pytest.fixture
def settings(monkeypatch):
    law._versions.cache_clear()
    monkeypatch.setattr(related, "_CITE_CACHE", {})
    monkeypatch.setenv("LAW_OC", FAKE_OC)
    with monkeypatch.context() as patch:
        def configure(*, budget=None, log=None):
            for name, value in (("LAWCORE_CALL_BUDGET", budget), ("LAWCORE_CALL_LOG", log)):
                if value is None:
                    patch.delenv(name, raising=False)
                else:
                    patch.setenv(name, str(value))
            calls.reset_for_tests()
        yield configure
    calls.reset_for_tests()
    law._versions.cache_clear()


@pytest.fixture
def transport(monkeypatch):
    def reply(request: Request, **kwargs):
        url = urlsplit(request.full_url)
        if url.path.endswith("/lawSearch.do"):
            name, = parse_qs(url.query)["query"]
            row = {"법령명한글": name, "법령일련번호": "101", "시행일자": "20260101"}
            data = {"LawSearch": {"law": row}}
        else:
            data = {"법령": {"조문내용": "① 예시 본문"}}
        return BytesIO(json.dumps(data).encode())

    mock = Mock(side_effect=reply)
    monkeypatch.setattr("urllib.request.urlopen", mock)
    return mock


def records(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_log_appends_once_per_send_and_masks_oc(settings, transport, tmp_path):
    log = tmp_path / "calls.jsonl"
    log.write_text('{"previous":true}\n', encoding="utf-8")
    settings(log=log)
    for _ in range(2):
        assert law.article("예시법 " + FAKE_OC, "제1조", "20260102") == "① 예시 본문"

    previous, *rows = records(log)
    assert previous == {"previous": True}
    assert len(rows) == transport.call_count == 3  # 시행본 목록은 한 번, 본문은 두 번 전송한다.
    for i, row in enumerate(rows, 1):
        assert datetime.fromisoformat(row.pop("time")).utcoffset() == timedelta(hours=9)
        identifiers = ({"endpoint": "lawSearch.do", "query": "예시법 ***"} if i == 1 else
                       {"endpoint": "lawService.do", "MST": "101", "efYd": "20260101", "JO": "000100"})
        assert row == {"site": "law", "attempt": i, "blocked": False, "target": "eflaw", **identifiers}
    assert FAKE_OC not in log.read_text(encoding="utf-8")


@pytest.mark.parametrize("limit", [0, 1])
def test_related_judge_stops_at_blocked_lookup(limit, settings, transport, tmp_path, call):
    log = tmp_path / "calls.jsonl"
    settings(budget=limit, log=log)
    result = call("related_judge", {"a": "갑", "b": "을", "on": "2026-01-02",
                                    "people": {"갑": {"구분": "개인"}, "을": {"구분": "개인"}},
                                    "family": [], "stakes": [], "with_citation": True})
    assert result["error"] == str(calls.CallBudgetExceeded(limit, limit))
    assert transport.call_count == limit
    assert [row["blocked"] for row in records(log)] == [False] * limit + [True]
    assert not related._CITE_CACHE
    assert FAKE_OC not in log.read_text(encoding="utf-8")


def test_failed_send_consumes_budget(settings, transport):
    settings(budget=1)
    transport.side_effect = TimeoutError("시간 초과")
    with pytest.raises(RuntimeError, match="시간 초과"):
        law._get("lawSearch.do", "target=eflaw")
    with pytest.raises(calls.CallBudgetExceeded, match="상한 1회, 사용 1회"):
        law._get("lawService.do", "target=eflaw")
    assert transport.call_count == 1


def test_missing_key_and_recorded_source_use_no_budget(settings, transport, tmp_path, monkeypatch):
    log = tmp_path / "calls.jsonl"
    settings(budget=0, log=log)
    monkeypatch.delenv("LAW_OC")
    with pytest.raises(law.NoKey):
        law.version("예시법", "20260102")
    with source.use(source=source.RecordedSource(handler=lambda path, query: {})):
        assert law.version("예시법", "20260102") == (None, None)
    transport.assert_not_called()
    assert not log.exists()


def test_concurrent_limit(settings, transport, tmp_path):
    limit = 5
    log = tmp_path / "calls.jsonl"
    settings(log=log, budget=limit)

    def send(i):
        try:
            law._get("lawService.do", f"target=eflaw&MST={i}")
        except calls.CallBudgetExceeded as error:
            assert (error.limit, error.used) == (limit, limit)
            return False
        return True

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(send, range(32)))
    rows = records(log)
    assert transport.call_count == sum(results) == limit
    assert [row["attempt"] for row in rows] == list(range(1, len(results) + 1))
    assert [row["blocked"] for row in rows] == [False] * limit + [True] * (len(results) - limit)


def test_unwritable_log_warns_once_and_enforces_limit(settings, transport, tmp_path, capsys):
    settings(budget=2, log=tmp_path)
    for _ in range(2):
        law._get("lawService.do", "target=eflaw")
    with pytest.raises(calls.CallBudgetExceeded):
        law._get("lawService.do", "target=eflaw")
    assert transport.call_count == 2
    line, = capsys.readouterr().err.splitlines()
    assert "LAWCORE_CALL_LOG" in line and FAKE_OC not in line


def test_disabled(settings, transport, monkeypatch, tmp_path):
    settings()
    monkeypatch.chdir(tmp_path)
    for _ in range(20):
        law._get("lawService.do", "target=eflaw")
    assert transport.call_count == 20
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("invalid", ["", "-1", "1.5", "example-invalid-budget"])
def test_invalid_budget_stops_startup(invalid):
    process = subprocess.run([sys.executable, "-c", "import korean_tax_calc_mcp.server"],
                             env={**os.environ, "LAWCORE_CALL_BUDGET": invalid},
                             capture_output=True, text=True, timeout=30, check=False)
    assert process.returncode != 0
    assert "LAWCORE_CALL_BUDGET에는 0 이상의 정수" in process.stderr
    assert "example-invalid-budget" not in process.stderr
