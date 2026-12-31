"""오류 응답 끝 칸과 호출자가 고칠 수 있는 문제의 우선순위를 확인한다."""
import json
from datetime import date
from pathlib import Path
from urllib.error import URLError

import pytest

from korean_tax_calc_mcp import kst, server
from korean_tax_calc_mcp.engine import calc_intl_statement
from korean_tax_calc_mcp.lawcore.calls import CallBudgetExceeded
from scripts.release_shape import response

DATA = Path(__file__).parent / "data"
KINDS = {"입력", "범위 밖", "조회 실패", "시간 초과"}


def _samples(filename):
    return json.loads((DATA / filename).read_text(encoding="utf-8"))


CONTRACT = _samples("tool_contract_calls.json")
RELEASE = _samples("release_shape_calls.json")


def _check(body, kind=None, *, guarded=True):
    """guarded: 사용자가 부른 도구의 답인가 — '범위 밖'이면 이슈 안내(알릴 곳)가 '오류 종류' 뒤에 하나 더 붙는다."""
    guide = ["알릴 곳"] if guarded and body["오류 종류"] == "범위 밖" else []
    tail = ["오류 종류", *guide]
    assert list(body)[-len(tail):] == tail
    assert ("알릴 곳" in body) == bool(guide)
    assert body["오류 종류"] in KINDS
    if kind is not None:
        assert body["오류 종류"] == kind


def test_samples_cover_registered_tools():
    assert RELEASE.keys() == CONTRACT.keys() == {t.name for t in server.mcp._tool_manager.list_tools()}


@pytest.mark.parametrize("name,cases", list(RELEASE.items()))
def test_tool_samples(name, cases):
    contract = CONTRACT[name]
    samples = [contract, *cases.values()]
    if "year" in server.mcp._tool_manager.get_tool(name).parameters["properties"]:
        samples.append({**contract, "year": 1900})
    rejected = False
    for args in samples:
        body = response(name, args)
        if "error" in body:
            _check(body)
        else:
            assert "오류 종류" not in body
        rejected |= "error" in body or "ToolError" in body
    assert rejected, name


def _additional_calls():
    yield from _samples("blend_sweep_calls.json").items()
    for pattern in ("r3_*_calls.json", "r5_*_calls.json", "workbook_forms_calls.json"):
        for path in sorted(DATA.glob(pattern)):
            for step in _samples(path.name):
                yield step["tool"], step["args"]
    for steps in _samples("forms_vat_gift_wh_calls.json").values():
        for step in steps:
            yield step["tool"], step["args"]
    for book in _samples("workbook_all_forms_calls.json"):
        for step in book["calls"]:
            yield step["tool"], step["args"]


@pytest.mark.parametrize("name,args", list(_additional_calls()))
def test_other_sample_errors(name, args):
    body = response(name, args)
    if "error" in body:
        _check(body)
    else:
        assert "오류 종류" not in body


@pytest.mark.parametrize("year,revenue,kind", [
    (2010, None, "범위 밖"),
    (2010, 100, "입력"),
    (2025, 100, "입력"),
])
def test_mixed_problems(year, revenue, kind):
    body = response("amended_return_timing_compare", {"due": f"{year}-05-31", "additional_tax": 100, "revenue": revenue})
    _check(body, kind)


@pytest.mark.parametrize("args,kind", [
    ({}, "입력"), ({"year": "연도"}, "입력"), ({"year": 2040}, "범위 밖"),
])
def test_statement_year(args, kind):
    _check(calc_intl_statement.statement(args), kind, guarded=False)


def test_missing_year_after_last_table(monkeypatch):
    monkeypatch.setattr(kst, "today", lambda: date(2040, 1, 1))
    body = response("daily_worker_withholding", {"daily_wage": 200_000})
    _check(body, "입력")


@pytest.mark.parametrize("market,kind", [("모르는 시장", "입력"), ("국외", "범위 밖")])
def test_major_shareholder_market(market, kind):
    body = response("stock_major_shareholder", {"market": market, "transfer_date": "2025-03-31"})
    _check(body, kind)


@pytest.mark.parametrize("started,kind", [("2026-03-01", "범위 밖"), ("2026-05-01", "입력")])
def test_agreement_before_adjustment_or_after_result(started, kind):
    args = {**CONTRACT["tp_adjustment_followup"], "start_date": "2026-03-10",
            "map_notice_date": "2026-04-01", "map_start_date": started}
    body = response("tp_adjustment_followup", args)
    assert "map_start_date" in body["error"]
    _check(body, kind)


@pytest.mark.parametrize("pairs,kind", [
    ([("시작", 2010), ("끝", 2040)], "범위 밖"),
    ([("시작", 2010), ("끝", "날짜 아님")], "입력"),
    ([("시작", "날짜 아님"), ("끝", 2040)], "입력"),
])
def test_range_helper_keeps_each_cause(pairs, kind):
    body = server._range_err(*pairs)
    assert len(body["문제"]) == len(pairs)
    _check(body, kind, guarded=False)


def test_message_cannot_set_kind():
    echo = "만 지원(연도표 없는 해는 계산하지 않음)"
    body = response("stock_price_lookup", {"ticker": echo, "day": "2025-03-31"})
    assert echo in body["문제"][0]
    _check(body, "입력")


def _raise(exc):
    def fail(*args, **kwargs):
        raise exc
    return fail


@pytest.mark.parametrize("exc,kind", [
    (URLError("연결 실패"), "조회 실패"),
    (URLError(TimeoutError("응답 기한 경과")), "시간 초과"),
])
def test_property_price_transport(monkeypatch, exc, kind):
    from korean_tax_calc_mcp.engine import calc_official_price as price

    monkeypatch.setattr(price, "_key", lambda: "test")
    monkeypatch.setattr(price.urllib.request, "urlopen", _raise(exc))
    body = response("official_property_price", {"pnu": "1" * 19, "kind": "토지"})
    assert "대안" in body
    _check(body, kind)


def test_law_budget(monkeypatch):
    from korean_tax_calc_mcp.audit.agents import related

    monkeypatch.setattr(related, "judge_all_at", _raise(CallBudgetExceeded(1, 1)))
    args = CONTRACT["related_judge"]
    body = response("related_judge", {**args, "with_citation": True})
    _check(body, "조회 실패")


@pytest.mark.parametrize("name", ["extract_relations", "tunnelling_from_pdf", "return_precheck_pdf"])
@pytest.mark.parametrize("exc,kind", [
    (ValueError("PDF 형식"), "입력"),
    (URLError("조회 실패"), "조회 실패"),
    (TimeoutError("응답 기한 경과"), "시간 초과"),
])
def test_pdf_errors(monkeypatch, name, exc, kind):
    from korean_tax_calc_mcp.audit.agents import upstage
    from korean_tax_calc_mcp.server_tools import audit

    monkeypatch.setattr(audit, "_upstage_key", lambda: "test")
    monkeypatch.setattr(upstage, "parse", _raise(exc))
    body = response(name, {"pdf_path": "input.pdf"})
    assert body["error"] == str(exc)
    _check(body, kind)


def test_range_problem_survives_only_untransformed():
    from korean_tax_calc_mcp.engine import errors as E
    assert E.input_error(E.RangeProblem("year=2015 — 2016~2027만 지원"))[E.ERROR_KIND] == E.OUT_OF_RANGE
    assert E.input_error(E.RangeProblem("a") + " b")[E.ERROR_KIND] == E.INPUT


def test_year_typos_are_input_not_out_of_range():
    from korean_tax_calc_mcp.engine import errors as E
    assert [E.year_kind(y) for y in (-1, 0, 20, 3000, None, "2020")] == [E.INPUT] * 6
    assert [E.year_kind(y) for y in (1990, 2015, 2028)] == [E.OUT_OF_RANGE] * 3


def test_raw_network_errors_are_lookup_failures():
    import socket
    import ssl
    import http.client
    from korean_tax_calc_mcp.engine import errors as E
    for exc in (ssl.SSLError("x"), socket.gaierror("x"), http.client.IncompleteRead(b""), ConnectionResetError()):
        assert E.exception_kind(exc) == E.LOOKUP_FAILED
    assert E.exception_kind(socket.timeout()) == E.TIMED_OUT
    for exc in (FileNotFoundError("x"), PermissionError("x")):
        assert E.exception_kind(exc) == E.INPUT
