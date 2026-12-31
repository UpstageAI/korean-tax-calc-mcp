"""Connection-local views of the registered calculation tools."""

from collections import Counter
from contextlib import asynccontextmanager
from contextvars import ContextVar

from mcp.server.subscriptions import InMemorySubscriptionBus, ToolsListChanged
from mcp.types import ToolListChangedNotification
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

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


class StreamScope:
    """Remembers the group chosen on one stdio stream."""


# Marks a caller whose choice cannot be carried to its next request.
STATELESS = object()


def selection_scope(ctx):
    """Return the object that holds this client's group choice, or None without a connection."""
    if getattr(ctx, "request", None) is None:
        # From 2026-07-28 the SDK builds a connection per request, so on stdio
        # the choice belongs to the lifespan, which lasts as long as the stream.
        scope = getattr(ctx, "lifespan_context", None)
        return scope if isinstance(scope, StreamScope) else request_connection(ctx)
    # All HTTP clients share one lifespan, so a choice must never be stored there.
    if ctx.protocol_version in MODERN_PROTOCOL_VERSIONS:
        return STATELESS
    return request_connection(ctx)


class ToolCatalog:
    def __init__(self):
        self.initial = "default"
        self.by_name = {}
        self.scope = ContextVar("tool_catalog_scope", default=None)
        self.changes = InMemorySubscriptionBus()

    @asynccontextmanager
    async def lifespan(self, server):
        yield StreamScope()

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

    def selected(self, scope):
        return getattr(scope, "_ktcm_tool_group", self.initial)

    def browse(self, group):
        scope = self.scope.get()
        counts = Counter(self.by_name.values())
        menu = {key: {"설명": LEGACY_GROUPS[key]["titles"]["ko"], "도구 수": size}
                for key, size in counts.items()}
        if group:
            if group not in counts and group not in {"full", "default"}:
                return errors.with_kind({"error": "알 수 없는 묶음입니다.", "묶음": menu})
            if scope is not None and scope is not STATELESS:
                scope._ktcm_tool_group = group
        if scope is STATELESS:
            return {"결과": {
                "선택": self.initial, "묶음": menu,
                "안내": ("묶음을 켜지 않았습니다. " if group else "")
                      + "이 연결 방식(HTTP, 2026-07-28 규약)에서는 선택이 다음 요청으로 이어지지 않습니다. "
                        "서버를 띄울 때 환경변수 KTCM_TOOL_GROUPS(묶음 이름, 쉼표로 구분)나 --tool-profile full로 정하세요. "
                        "기존 도구명은 바로 호출할 수 있습니다."}}
        guide = ("연결 없이 호출하면 묶음 선택은 이번 응답에만 적용됩니다." if scope is None else
                 "find_tool(group=묶음 이름)으로 선택하고 tools/list를 다시 요청하세요.")
        return {"결과": {"선택": group or self.selected(scope), "묶음": menu,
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
            group = self.selected(selection_scope(ctx))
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
            scope = selection_scope(ctx)
            previous = self.selected(scope)
            reset = self.scope.set(scope)
            try:
                result = await call_next(ctx)
                if previous != self.selected(scope):
                    await ctx.session.send_notification(ToolListChangedNotification(), related_request_id=ctx.request_id)
                    if ctx.protocol_version in MODERN_PROTOCOL_VERSIONS:
                        # Clients on 2026-07-28 hear about changes through subscriptions/listen.
                        await self.changes.publish(ToolsListChanged())
                return result
            finally:
                self.scope.reset(reset)
        return await call_next(ctx)
