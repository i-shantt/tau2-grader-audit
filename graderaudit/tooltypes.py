"""Read tool types (READ / WRITE / GENERIC / THINK) from tau2-style tool source.

tau2 marks tools with ``@is_tool(ToolType.WRITE)`` decorators. This module reads
them with ``ast`` and never imports or runs the source. Other benchmarks can pass
a plain {tool_name: type} mapping instead.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path


def _decorator_type(dec: ast.expr) -> str | None:
    if not isinstance(dec, ast.Call):
        return None
    fn = dec.func
    name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
    if name != "is_tool":
        return None
    tool_type = "READ"  # tau2's default
    mutates = None
    args = list(dec.args)
    if args and isinstance(args[0], ast.Attribute):
        tool_type = args[0].attr
    for kw in dec.keywords:
        if kw.arg == "tool_type" and isinstance(kw.value, ast.Attribute):
            tool_type = kw.value.attr
        if kw.arg == "mutates_state" and isinstance(kw.value, ast.Constant):
            mutates = bool(kw.value.value)
    if mutates is True and tool_type != "WRITE":
        return "WRITE"
    if mutates is False and tool_type == "WRITE":
        return "GENERIC"
    return tool_type


def tool_types_from_source(*paths: str | Path) -> dict[str, str]:
    """Map tool name -> type for every ``@is_tool``-decorated function."""
    out: dict[str, str] = {}
    for p in paths:
        tree = ast.parse(Path(p).read_text(), filename=str(p))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in node.decorator_list:
                    t = _decorator_type(dec)
                    if t is not None:
                        out[node.name] = t
    return out


def load_tool_types(spec: str | Path) -> dict[str, str]:
    """Load from a JSON mapping file or from tool source (.py)."""
    p = Path(spec)
    if p.suffix == ".json":
        return {k: str(v).upper() for k, v in json.loads(p.read_text()).items()}
    return tool_types_from_source(p)
