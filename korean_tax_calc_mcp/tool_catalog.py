"""Connection-local views of the registered calculation tools."""

from collections import Counter
from contextvars import ContextVar

from mcp.types import ToolListChangedNotification

from .engine import errors
from .tool_groups import LEGACY_GROUPS


def registered_groups(discovered):
    """Combine legacy registrations with Tool declarations from discovered modules."""
    groups = {key: {**group, "rows": dict(group["rows"])} for key, group in LEGACY_GROUPS.items()}
    for name, tool in sorted(discovered.items()):
        groups[tool.group]["rows"][name] = {"ko": tool.ko, "en": tool.en}
    return groups


_LITERAL_KEYS = frozenset({"default", "const", "enum", "examples"})


def without_auto_titles(schema):
    """Drop generated `title` strings from a tool's input schema.

    The SDK derives them from parameter names, so they add no meaning.
    A property that is itself named "title" maps to a schema object and is kept.
    """
    if isinstance(schema, list):
        return [without_auto_titles(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    return {key: value if key in _LITERAL_KEYS else without_auto_titles(value)
            for key, value in schema.items()
            if not (key == "title" and isinstance(value, str))}


def request_connection(ctx):
    # The SDK's per-request session proxy may not expose a persistent connection.
    return getattr(getattr(ctx, "session", None), "_connection", None)


class ToolCatalog:
    def __init__(self):
        self.initial = "default"
        self.by_name = {}
        self.connection = ContextVar("tool_catalog_connection", default=None)

    def configure(self, registered, discovered):
        groups = registered_groups(discovered)
        by_name = {}
        for key, group in groups.items():
            for name in group["rows"]:
                if name in by_name:
                    raise ValueError(f"Duplicate group declaration for {name}")
                by_name[name] = key
        names = {tool.name for tool in registered}
        if names != by_name.keys():
            raise ValueError(f"Tool group declarations differ from registrations: {sorted(names ^ by_name.keys())}")
        self.by_name = by_name

    def startup_selection(self, cli_profile, environ):
        if cli_profile is not None:
            return cli_profile
        groups = environ.get("KTCM_TOOL_GROUPS", "").strip()
        if groups:
            keys = tuple(dict.fromkeys(key.strip() for key in groups.split(",")))
            if any(key not in LEGACY_GROUPS for key in keys):
                raise ValueError("KTCM_TOOL_GROUPS expects comma-separated group names: " + ", ".join(LEGACY_GROUPS))
            return keys[0] if len(keys) == 1 else keys
        profile = environ.get("KTCM_TOOL_PROFILE", "").strip() or "default"
        if profile not in ("default", "full"):
            raise ValueError("KTCM_TOOL_PROFILE expects default or full")
        return profile

    def selected(self, connection):
        return getattr(connection, "_ktcm_tool_group", self.initial)

    def browse(self, group):
        connection = self.connection.get()
        counts = Counter(self.by_name.values())
        menu = {key: {"설명": LEGACY_GROUPS[key]["titles"]["ko"], "도구 수": size}
                for key, size in counts.items()}
        if group:
            if group not in counts and group not in {"full", "default"}:
                return errors.with_kind({"error": "알 수 없는 묶음입니다.", "묶음": menu})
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
            tools = result["tools"]
            if group != "full":
                selected_groups = (group,) if isinstance(group, str) else group
                tools = [tool for tool in tools
                         if tool["name"] == "find_tool" or self.by_name[tool["name"]] in selected_groups]
            return {**result, "tools": [
                {**tool, "inputSchema": without_auto_titles(tool["inputSchema"])} if "inputSchema" in tool else tool
                for tool in tools
            ]}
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
