"""Discover tool declarations from public modules in this package."""

from dataclasses import dataclass, field
from importlib import import_module
from pkgutil import iter_modules
from typing import Any, Callable

from mcp.server.mcpserver import MCPServer


@dataclass(frozen=True)
class Tool:
    fn: Callable[..., Any]
    group: str
    ko: str
    en: str
    sample: dict[str, Any]
    options: dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.options.get("name") or self.fn.__name__


def register_tools(mcp: MCPServer) -> dict[str, Tool]:
    """Register each module's TOOLS in module-name order."""
    existing = {tool.name for tool in mcp._tool_manager.list_tools()}
    discovered = {}
    for module in sorted(iter_modules(__path__), key=lambda item: item.name):
        if module.ispkg or module.name.startswith("_"):
            continue
        for tool in import_module(f".{module.name}", __name__).TOOLS:
            if tool.name in existing or tool.name in discovered:
                raise ValueError(f"Duplicate MCP tool name: {tool.name} ({module.name})")
            discovered[tool.name] = tool

    for tool in discovered.values():
        mcp.add_tool(tool.fn, **tool.options)
    return discovered
