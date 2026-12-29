"""공휴일 표(data/kr_holidays.json)는 세법 MCP(korean-tax-mcp)의 korean_tax_mcp/data/kr_holidays.json과 같은 파일이다.

한쪽만 고치면 두 MCP의 신고·납부 기한 계산이 갈린다. 이 시험은 계산 쪽 사본이 함께 맞춰 둔 판과
바이트까지 같은지 지킨다. 공휴일을 고칠 때는 두 저장소를 같은 내용으로 고치고 아래 해시를 함께 바꾼다.
"""
import hashlib
import json
from importlib.resources import files

# 2026-12-29 세법 MCP main의 같은 파일과 대조한 해시
CANON_SHA256 = "72767d3b22f9f6fd0cc5a3f8053984e5b35ada226ec9ced2f187cb5d16137931"


def _raw() -> bytes:
    return files("korean_tax_calc_mcp").joinpath("data/kr_holidays.json").read_bytes()


def test_holiday_table_matches_shared_canon():
    assert hashlib.sha256(_raw()).hexdigest() == CANON_SHA256, (
        "kr_holidays.json이 세법 MCP와 맞춰 둔 판과 다릅니다 — 세법 MCP의 같은 파일도 함께 고치고 CANON_SHA256을 바꾸세요")


def test_holiday_table_is_valid_json_with_header():
    data = json.loads(_raw())
    for key in ("설명", "범위", "작성 기준일"):
        assert key in data
