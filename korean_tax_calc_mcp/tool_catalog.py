"""Connection-local views of the registered calculation tools."""

import re
from collections import Counter
from contextvars import ContextVar
from importlib.metadata import metadata
from pathlib import Path

from mcp.types import ToolListChangedNotification


# Stable selectors for the published Korean table headings.
_GROUPS = {
    "법인세": "corporate",
    "국제조세·해외 거래": "international",
    "조세범·명의신탁": "tax_crime",
    "조세특례(세액공제·감면)·최저한세": "incentives",
    "소득세·원천·양도·상속증여": "income",
    "부가세·가산세·제척기간·경정청구·환급": "vat",
    "사실관계·원장 → 세무조정": "adjustments",
    "주식·재산 평가·지방세": "local_tax",
    "세무조사 판정": "audit",
    "PDF 표 추출": "pdf",
    "국세징수": "collection",
    "엑셀 내보내기·검산": "excel",
    "도구 찾기": "finder",
}


def _published_groups():
    # The same generated README is the wheel's project description.
    root = Path(__file__).resolve().parents[1]
    if (root / "scripts" / "legacy_tool_tables.json").is_file():
        readme = (root / "README.md").read_text(encoding="utf-8")
    else:
        readme = metadata("korean-tax-calc-mcp").get_payload()
    tables = readme.partition("<!-- 도구표 시작 -->")[2].partition("<!-- 도구표 끝 -->")[0]
    groups = {}
    for heading, body in re.findall(r"<summary><b>([^<]+)</b>.*?</summary>(.*?)</details>", tables, re.S):
        for name in re.findall(r"^\| `(\w+)` \|", body, re.M):
            groups[name] = _GROUPS.get(heading, heading)
    return groups


def request_connection(ctx):
    # The SDK's per-request session proxy may not expose a persistent connection.
    return getattr(getattr(ctx, "session", None), "_connection", None)


class ToolCatalog:
    def __init__(self):
        self.initial = "default"
        self.by_name = {}
        self.connection = ContextVar("tool_catalog_connection", default=None)

    def configure(self, registered, discovered):
        published = _published_groups()
        self.by_name = {
            tool.name: discovered[tool.name].group if tool.name in discovered else published.get(tool.name, "other")
            for tool in registered
        }

    def selected(self, connection):
        return getattr(connection, "_ktcm_tool_group", self.initial)

    def browse(self, group):
        connection = self.connection.get()
        counts = Counter(self.by_name.values())
        titles = {code: title for title, code in _GROUPS.items()}
        menu = {code: {"설명": titles.get(code, code), "도구 수": size} for code, size in counts.items()}
        if group:
            if group not in counts and group not in {"full", "default"}:
                return {"error": "알 수 없는 묶음입니다.", "묶음": menu}
            if connection is not None:
                connection._ktcm_tool_group = group
        guide = ("연결 없이 호출하면 묶음 선택은 이번 응답에만 적용됩니다." if connection is None else
                 "find_tool(group=묶음 이름)으로 선택하고 tools/list를 다시 요청하세요.")
        return {"결과": {"선택": group or self.selected(connection), "묶음": menu,
                       "안내": guide + " full은 전체, default는 검색만 표시합니다. 기존 도구명은 바로 호출할 수 있습니다."}}

    async def middleware(self, ctx, call_next):
        if ctx.method == "initialize":
            result = await call_next(ctx)
            capabilities = result["capabilities"]
            return {**result, "capabilities": {
                **capabilities, "tools": {**capabilities["tools"], "listChanged": True},
            }}
        if ctx.method == "tools/list":
            result = await call_next(ctx)
            group = self.selected(request_connection(ctx))
            if group != "full":
                result = {**result, "tools": [
                    tool for tool in result["tools"]
                    if tool["name"] == "find_tool" or self.by_name.get(tool["name"]) == group
                ]}
            return result
        if ctx.method == "tools/call" and (ctx.params or {}).get("name") == "find_tool":
            connection = request_connection(ctx)
            previous = self.selected(connection)
            reset = self.connection.set(connection)
            try:
                result = await call_next(ctx)
                if previous != self.selected(connection):
                    await ctx.session.send_notification(ToolListChangedNotification(), related_request_id=ctx.request_id)
                return result
            finally:
                self.connection.reset(reset)
        return await call_next(ctx)
