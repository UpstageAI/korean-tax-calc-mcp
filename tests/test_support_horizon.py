"""지원 범위의 끝이 다가오면 미리 실패하는 시험.

연도표·이율표·공휴일표의 마지막 날 30일 전부터 실패한다. 표를 늘리거나(원문 대조 뒤),
아직 늘릴 수 없으면 tests/data/support_horizon_ack.json에 확인한 날·사유·다시 볼 날을 적는다.
다시 볼 날은 확인한 날부터 45일 안이어야 하고, 그날이 지나면 다시 실패한다.
"""
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from korean_tax_calc_mcp.engine import calc_capgains, calc_deadline, calc_income, calc_refund_interest
from korean_tax_calc_mcp.engine import calc_vehicle_acquisition, inputs

WARN_DAYS = 30
ACK_MAX_DAYS = 45
ACK_PATH = Path(__file__).parent / "data" / "support_horizon_ack.json"

HORIZONS = {
    "공통 연도 상한(YEAR_MAX)": lambda: date(inputs.YEAR_MAX, 12, 31),
    "소득세 세율표": lambda: date(max(calc_income.RATES), 12, 31),
    "환급가산금 이율표": lambda: max(end for _, end, rate in calc_refund_interest._RATE_PERIODS if rate is not None),
    "공휴일표": lambda: date(calc_deadline.table_range()[1], 12, 31),
    "차량 취득세": lambda: calc_vehicle_acquisition._END,
    "분양권 양도소득세": lambda: calc_capgains._분양권_지원_종료,
}


def _acks() -> dict:
    return json.loads(ACK_PATH.read_text(encoding="utf-8"))


def check(name: str, horizon: date, today: date, acks: dict) -> str | None:
    """실패 사유를 돌려준다. 문제가 없으면 None."""
    if today < horizon - timedelta(days=WARN_DAYS):
        return None
    left = (horizon - today).days
    state = f"{-left}일 지남" if left < 0 else f"{left}일 남음"
    ack = acks.get(name)
    if not ack:
        return f"{name}: 지원 범위 끝 {horizon}({state}) — 표를 늘리거나 확인 기록을 남기세요"
    seen, again = date.fromisoformat(ack["확인한 날"]), date.fromisoformat(ack["다시 볼 날"])
    if not ack.get("사유", "").strip():
        return f"{name}: 확인 기록에 사유가 없습니다"
    if again > seen + timedelta(days=ACK_MAX_DAYS):
        return f"{name}: 다시 볼 날은 확인한 날부터 {ACK_MAX_DAYS}일 안이어야 합니다"
    if today > again:
        return f"{name}: 다시 볼 날 {again}이 지났습니다(지원 범위 끝 {horizon}, {state}) — 표를 늘리거나 다시 확인하세요"
    return None


@pytest.mark.parametrize("name", sorted(HORIZONS))
def test_support_horizon_is_not_near(name):
    problem = check(name, HORIZONS[name](), date.today(), _acks())
    assert problem is None, problem


def test_ack_entries_match_known_horizons():
    assert set(_acks()) <= set(HORIZONS)


H = date(2026, 12, 31)
ACK = {"표": {"확인한 날": "2026-12-24", "사유": "다음 해 고시 전", "다시 볼 날": "2027-01-31"}}


@pytest.mark.parametrize(("today", "acks", "fails"), [
    (date(2026, 11, 30), {}, False),                 # 31일 전 — 통과
    (date(2026, 12, 1), {}, True),                   # 30일 전 — 실패
    (date(2027, 1, 5), {}, True),                    # 지난 뒤 — 실패
    (date(2026, 12, 24), ACK, False),                # 확인 기록이 있으면 통과
    (date(2027, 1, 31), ACK, False),
    (date(2027, 2, 1), ACK, True),                   # 다시 볼 날이 지나면 실패
    (date(2026, 12, 24), {"표": {**ACK["표"], "다시 볼 날": "2027-03-01"}}, True),   # 45일 넘게 미룸
    (date(2026, 12, 24), {"표": {**ACK["표"], "사유": " "}}, True),
])
def test_check_rule(today, acks, fails):
    assert (check("표", H, today, acks) is not None) is fails
