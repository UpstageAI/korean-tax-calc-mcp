"""지급 행 여러 개의 원천징수세액을 한 번에 — 행마다 이미 있는 계산 도구를 그대로 부르고 합계만 낸다.

판정(소득 구분·세율 선택·조약 적용)은 하지 않는다. 행의 도구와 인자는 조문 MCP(korean-tax-mcp)의
`sponsorship_payment_guide`가 돌려주는 '넘길 값'(도구·인자) 그대로이거나 사용자가 직접 정한 값이다.
"""

import asyncio
import json
from typing import Annotated, Any

from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from ..engine.rounding import LOCAL_ROUNDING_BASIS, pay_amount
from . import Tool

ROW_TOOLS = ("withholding_tax", "other_income_aggregate", "nonresident_withholding")
_PREFIX = "계산 MCP "       # 조문 MCP '넘길 값'의 도구 표기("계산 MCP withholding_tax")


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: Annotated[str, Field(description="그 행을 계산할 도구 — withholding_tax(거주자 사업·기타 등), other_income_aggregate(거주자 기타소득 필요경비 반영), "
                                           "nonresident_withholding(비거주자·외국법인). '계산 MCP ' 접두는 떼고 읽음")]
    args: Annotated[dict[str, Any], Field(description="그 도구에 넘길 인자 그대로(amount 포함)")]
    label: Annotated[str | None, Field(description="행 이름(받는 사람 구분 등, 선택)")] = None


def _body(result) -> dict:
    content = result.content if hasattr(result, "content") else result[0]
    return json.loads(content[0].text)


def _amounts(tool: str, body: dict) -> tuple[int, int | None, str]:
    """(원천징수세액, 도구가 낸 지방소득세 또는 None, 세액을 읽은 칸)."""
    r = body.get("결과") or {}
    if tool == "other_income_aggregate":
        return int(r.get("기납부_원천징수세액", 0)) + int(r.get("분리과세_원천징수세액", 0)), None, "기납부_원천징수세액 + 분리과세_원천징수세액"
    if tool == "nonresident_withholding":
        return int(r["원천징수세액"]), int(r["지방소득세"]), "원천징수세액·지방소득세"
    return int(r["원천징수세액"]), None, "원천징수세액"


def payment_withholding_rows(
    rows: Annotated[list[Row], Field(min_length=1, max_length=50, description="지급 행 목록 [{tool, args, label?}] — 행마다 받는 사람 한 명·한 번 지급분")],
) -> dict:
    """Withholding on several payment rows at once, each computed by the existing tool, with totals (지급 행 묶음 원천징수 — 협찬비·용역비 등).
    언제: 협찬비·용역비처럼 받는 사람이 여럿인 지급을 행별 원천징수세액과 합계로 한 번에 볼 때.
    입력: 행마다 도구(withholding_tax·other_income_aggregate·nonresident_withholding)와 그 인자. 조문 MCP sponsorship_payment_guide의 '넘길 값'을 그대로 넣을 수 있다.
    소득 구분·세율·조약 적용은 판정하지 않고 행의 도구가 계산한 값을 모은다. 계산하지 못한 행은 사유와 함께 따로 내고 합계에서 뺀다."""
    from ..server import mcp      # 등록이 끝난 뒤에만 부름(순환 가져오기 방지)

    out_rows, skipped = [], []
    total_tax = total_local = 0
    for i, row in enumerate(rows, 1):
        tool = row.tool.strip()
        if tool.startswith(_PREFIX):
            tool = tool[len(_PREFIX):].strip()
        head = {"행": i, **({"이름": row.label} if row.label else {}), "도구": tool}
        if tool not in ROW_TOOLS:
            out_rows.append({**head, "상태": "계산하지 않음", "사유": f"tool={row.tool!r} — {'·'.join(ROW_TOOLS)}만 받음"})
            skipped.append(i)
            continue
        try:
            body = _body(asyncio.run(mcp.call_tool(tool, dict(row.args))))      # 서버의 다른 묶음 도구와 같은 방식
        except Exception as exc:      # 인자 형식 오류 등 — 그 행만 건너뜀
            out_rows.append({**head, "상태": "계산하지 않음", "사유": str(exc)[:500]})
            skipped.append(i)
            continue
        if "error" in body:
            out_rows.append({**head, "상태": "계산하지 않음", "사유": body["error"], **({"문제": body["문제"]} if body.get("문제") else {})})
            skipped.append(i)
            continue
        try:
            tax, local, read_from = _amounts(tool, body)
        except (KeyError, TypeError, ValueError):
            out_rows.append({**head, "상태": "계산하지 않음", "사유": "도구 결과에서 원천징수세액을 읽지 못함", "도구 결과": body.get("결과")})
            skipped.append(i)
            continue
        local_basis = None
        if local is None:             # 거주자 행 — 원천징수하는 소득세의 10%를 특별징수(지방세법 제103조의13제1항)
            local = pay_amount(tax * 10 // 100)
            local_basis = "지방세법 제103조의13제1항(원천징수하는 소득세의 100분의 10을 개인지방소득세로 특별징수), " + LOCAL_ROUNDING_BASIS
        item = {**head, "상태": "계산함", "원천징수세액": tax, "지방소득세": local, "합계": tax + local,
                "세액을 읽은 칸": read_from, "근거": body.get("근거"), "도구 결과": body.get("결과")}
        if local_basis:
            item["지방소득세 근거"] = local_basis
        for key in ("판단", "대조", "항목별", "호출_id"):
            if body.get(key):
                item[key] = body[key]
        out_rows.append(item)
        total_tax += tax
        total_local += local
    result = {"원천징수세액 합계": total_tax, "지방소득세 합계": total_local, "합계": total_tax + total_local,
              "계산한 행": len(rows) - len(skipped), "계산하지 않은 행": skipped}
    return {
        "결과": result,
        "행": out_rows,
        "근거": "행별 근거는 각 행의 도구 결과 — 이 도구는 더하기만 함",
        "한계": [
            "소득 구분(사업·기타·인적용역 등), 세율 선택, 조세조약 적용은 판정하지 않음 — 조문 MCP(korean-tax-mcp) sponsorship_payment_guide·other_income_guide·royalty_withholding_guide로 먼저 확인",
            "행마다 받는 사람 한 명에게 한 번 지급하는 것으로 계산 — 같은 사람에게 같은 날 여러 건을 지급하면 그 사람 몫을 더한 뒤 10원 미만을 버리므로 한 행으로 합쳐 넣음",
            "거주자 행의 지방소득세는 원천징수세액 × 10%(10원 미만 버림)로 이 도구가 붙임 — 특별징수 납부·신고 절차는 다루지 않음",
            "계산하지 않은 행은 합계에 없음 — 사유를 고쳐 다시 계산",
        ],
    }


TOOLS = (
    Tool(
        fn=payment_withholding_rows, group="income",
        ko="지급 행 묶음 원천징수 — 협찬비·용역비 등 받는 사람이 여럿인 지급을 행별 원천징수세액·지방소득세와 합계로(행마다 기존 원천징수 도구로 계산)",
        en="Withholding on several payment rows at once (sponsorship or service fees), each computed by the existing withholding tool, with totals",
        sample={"rows": [
            {"label": "국내 개인(계속·반복)", "tool": "withholding_tax",
             "args": {"kind": "사업", "amount": 500_000, "year": 2026, "paid_date": "2026-11-10", "continuous_personal_service": True}},
            {"label": "해외 개인", "tool": "nonresident_withholding",
             "args": {"income_kind": "인적용역", "amount": 1_000_000, "recipient_type": "개인", "residence_country": "US",
                      "service_location": "국내", "year": 2026}},
        ]},
        options={"annotations": ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False,
        )},
    ),
)
