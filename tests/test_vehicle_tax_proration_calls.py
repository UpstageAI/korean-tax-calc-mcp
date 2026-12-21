"""자동차세 일할 정산을 공개 MCP에서 찾아 호출하고 손계산과 대조한다."""

import pytest

from tests.test_entry_tool_catalog import stdio_peer


TOOL = "vehicle_tax_proration"
NEW = {
    "year": 2026, "period_start": "2026-01-01", "period_end": "2026-12-31",
    "owned_start": "2026-12-30", "owned_end": "2026-12-31", "period_tax": 100_000,
    "paid_tax": 0, "truncate_unit": 10, "confirmed_basis": "합성 사례의 확정 근거",
}
LEAP = {**NEW, "year": 2024, "period_start": "2024-01-01", "period_end": "2024-12-31"}


@pytest.fixture(scope="module")
def peer():
    with stdio_peer() as connection:
        yield connection


def test_discover_and_select(peer):
    assert peer.call("find_tool", query="자동차세 일할 계산")["결과"]["후보"][0]["도구"] == TOOL
    peer.call("find_tool", group="local_tax")
    listing = peer.listing()
    schema = listing[TOOL]["inputSchema"]
    assert schema["properties"].keys() == NEW.keys()
    assert not schema.get("required")
    for field in ("period_start", "period_end", "owned_start", "owned_end"):
        assert {"format": "date", "type": "string"} in schema["properties"][field]["anyOf"]
    annual = peer.call("vehicle_ownership_tax", year=2026, electric=True)["결과"]
    assert (annual["자동차세_연세액"], annual["지방교육세_연세액"]) == (100_000, 30_000)


@pytest.mark.parametrize(("inputs", "expected"), [
    pytest.param(NEW, (365, 2, 540, 540, 0), id="new-unpaid"),
    pytest.param({**NEW, "paid_tax": 400}, (365, 2, 540, 140, 0), id="new-partly-paid"),
    pytest.param({**NEW, "paid_tax": 540}, (365, 2, 540, 0, 0), id="new-paid"),
    pytest.param({**NEW, "paid_tax": 600}, (365, 2, 540, 0, 60), id="new-overpaid"),
    pytest.param({**LEAP, "owned_start": "2024-01-01", "owned_end": "2024-02-28", "paid_tax": 100_000},
                 (366, 59, 16_120, 0, 83_880), id="transfer-seller"),
    pytest.param({**LEAP, "owned_start": "2024-02-29", "owned_end": "2024-12-31"},
                 (366, 307, 83_870, 83_870, 0), id="transfer-buyer"),
    pytest.param({**LEAP, "owned_start": "2024-01-01", "owned_end": "2024-02-29", "paid_tax": 100_000},
                 (366, 60, 16_390, 0, 83_610), id="cancellation"),
    pytest.param({**NEW, "period_start": "2026-07-01", "owned_start": "2026-12-31",
                  "period_tax": 106_400, "truncate_unit": 1}, (184, 1, 578, 578, 0), id="half-year"),
])
def test_settlement(peer, inputs, expected):
    out = peer.call(TOOL, **inputs)
    assert out["상태"] == "계산" and out["근거"] == inputs["confirmed_basis"]
    result = out["결과"]
    assert tuple(result[k] for k in ("과세기간_일수", "귀속_일수", "부과액", "추가납부액", "환급액")) == expected


@pytest.mark.parametrize(("inputs", "missing"), [
    ({}, set(NEW)),
    ({k: v for k, v in NEW.items() if k != "confirmed_basis"}, {"confirmed_basis"}),
    ({**NEW, "confirmed_basis": "  "}, {"confirmed_basis"}),
    ({**NEW, "confirmed_basis": "미확인"}, {"confirmed_basis"}),
    ({**NEW, "paid_tax": None}, {"paid_tax"}),
    ({**NEW, "truncate_unit": 100}, {"truncate_unit"}),
    ({**NEW, "truncate_unit": True}, {"truncate_unit"}),
])
def test_unconfirmed(peer, inputs, missing):
    out = peer.call(TOOL, **inputs)
    assert out["상태"] == "미확인" and set(out["필요_입력"]) == missing
    assert "결과" not in out


@pytest.mark.parametrize(("field", "invalid"), [
    ("owned_start", "2026-02-29"), ("period_end", "2026-12-31T00:00:00"),
    ("owned_end", 0), ("period_start", "20260101"),
    ("paid_tax", False), ("period_tax", 0.5), ("year", True),
])
def test_malformed_input(peer, field, invalid):
    reply = peer.request("tools/call", {"name": TOOL, "arguments": {**NEW, field: invalid}})
    assert reply["isError"] and field in reply["content"][0]["text"]


@pytest.mark.parametrize(("field", "invalid", "reason"), [
    ("year", 2027, "적용연도"), ("owned_start", "2025-12-31", "과세기간"),
    ("owned_end", "2026-12-29", "귀속"), ("period_tax", -1, "period_tax"), ("paid_tax", -1, "paid_tax"),
])
def test_inconsistent_input(peer, field, invalid, reason):
    out = peer.call(TOOL, **{**NEW, field: invalid})
    assert reason in out["error"] and "결과" not in out
