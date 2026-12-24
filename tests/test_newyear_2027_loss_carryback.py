"""2027 결손 연도 — 개인 결손금 소급공제·소급공제 뒤 경정·소급 대 이월 비교(2027.1.1. 시행본 대조).

소득세법 제85조의2·법인세법 제72조와 시행령 제149조의2·제110조가 2026.12.22. 공포 개정에서 그대로다.
2027 결손 연도의 환급세액은 직전(2026) 세율표로 계산하므로 세율표를 늘리지 않고 답한다.
"""
import json
from pathlib import Path

import pytest

from korean_tax_calc_mcp.engine import calc_income as INC
from tests._helpers import call
from tests.test_newyear_2027_cit_adjust import norm, shift

CALLS = json.loads((Path(__file__).parent / "data" / "blend_sweep_calls.json").read_text(encoding="utf-8"))
TOOLS = ["personal_loss_carryback_refund", "loss_carryback_reassessment", "loss_carryback_vs_carryforward"]


@pytest.mark.parametrize("tool", TOOLS)
def test_2027_runs_with_record_and_2028_blocked(tool):
    args = CALLS[tool]
    r26 = call(tool, shift(args, 2026 - args["year"]))
    r27 = call(tool, shift(args, 2027 - args["year"]))
    assert "error" not in r26 and "error" not in r27, (r26, r27)
    assert "대조" not in r26
    rec = " ".join(r27["대조"])
    assert "2026-12-24" in rec and ("제72조" in rec or "제85조의2" in rec)
    r28 = call(tool, shift(args, 2028 - args["year"]))
    assert "error" in r28, r28


def test_personal_refund_2027_uses_2026_rates():
    # 2027 결손금 3,000만을 직전(2026) 과세표준 8,000만에서 소급: 2026 세율표로 계산한 세액 차이
    a = {"loss": 30_000_000, "prior_base": 80_000_000, "prior_decided_tax": 50_000_000, "prior_all_business": True}
    r = call("personal_loss_carryback_refund", {**a, "year": 2027})
    want = INC.income_tax(80_000_000, 2026) - INC.income_tax(50_000_000, 2026)
    assert want == 7_200_000                      # 8,000만 구간 24%: 3,000만 × 24%
    assert str(want) in json.dumps(r, ensure_ascii=False).replace(",", "")
    # 직전 연도 세율표가 같은 해(2025 → 2026 결손)와 금액이 같음
    assert norm(call("personal_loss_carryback_refund", {**a, "year": 2026})) == norm(r)


def test_choice_2027_corporate_refund_matches_refund_tool():
    a = {"kind": "법인", "year": 2027, "loss": 300_000_000, "prior_base": 500_000_000,
         "future_bases": [100_000_000, 150_000_000, 400_000_000]}
    r = call("loss_carryback_vs_carryforward", a)
    assert "error" not in r, r
    direct = call("loss_carryback_refund", {"year": 2027, "loss": 300_000_000, "prior_base": 500_000_000})
    refund = direct["결과"]["환급세액"]
    assert refund == 60_000_000                   # 2026 사업연도 세율표(2억 초과 200억 이하 20%): 3억 × 20%
    assert str(refund) in json.dumps(r, ensure_ascii=False).replace(",", "")
    assert "제13조제1항" in " ".join(r["대조"])
