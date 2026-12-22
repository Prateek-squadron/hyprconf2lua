from __future__ import annotations
import os
from typing import Dict, Optional, Tuple

from hyprconf2lua.ast import VariableDef
from hyprconf2lua.lexer import tokenize, LexerError
from hyprconf2lua.parser import parse_config, ParserError
from hyprconf2lua.codegen import Codegen


class ConversionError(Exception):
    pass


class ConversionResult:
    def __init__(self, lua: str, report: dict, errors: list, warnings: list):
        self.lua = lua
        self.report = report
        self.errors = errors
        self.warnings = warnings

    @property
    def success(self) -> bool:
        return len(self.errors) == 0

    @property
    def coverage(self) -> float:
        total = self.report.get("translated", 0) + self.report.get("passthrough", 0) + self.report.get("flagged", 0)
        if total == 0:
            return 100.0
        return round(self.report.get("translated", 0) / total * 100, 1)


def convert(
    source: str,
    optimize: bool = False,
    resolve_sources: bool = False,
    shared_variables: Optional[Dict[str, str]] = None,
) -> ConversionResult:
    errors: list = []
    warnings: list = []

    try:
        tokens = tokenize(source)
    except LexerError as e:
        errors.append(str(e))
        return ConversionResult("", {"translated": 0, "passthrough": 0, "flagged": 0}, errors, warnings)

    try:
        config = parse_config(source)
    except ParserError as e:
        errors.append(str(e))
        return ConversionResult("", {"translated": 0, "passthrough": 0, "flagged": 0}, errors, warnings)

    gen = Codegen(
        optimize=optimize,
        resolve_sources=resolve_sources,
        shared_variables=shared_variables,
    )
    try:
        lua = gen.generate(config)
    except Exception as e:
        errors.append(f"Code generation error: {e}")
        return ConversionResult("", {"translated": 0, "passthrough": 0, "flagged": 0}, errors, warnings)

    report = gen.get_report()

    if report["flagged"] > 0:
        warnings.append(f"{report['flagged']} directive(s) flagged for manual review")

    return ConversionResult(lua, report, errors, warnings)


def collect_shared_variables(sources: Dict[str, str]) -> Dict[str, str]:
    """Scan .conf files for top-level $variable definitions to share across split files."""
    shared: Dict[str, str] = {}
    ordered = sorted(sources.keys(), key=lambda p: (0 if os.path.basename(p) == "hyprland.conf" else 1, p))
    for path in ordered:
        try:
            config = parse_config(sources[path])
        except Exception:
            continue
        for stmt in config.body:
            if isinstance(stmt, VariableDef):
                shared[stmt.name] = stmt.name
    return shared


def convert_bundle(files: Dict[str, str], optimize: bool = False) -> Tuple[Dict[str, str], dict]:
    """Convert a mapping of {rel_conf_path: content} to {rel_lua_path: lua_content}."""
    shared_vars = collect_shared_variables(files)
    outputs: Dict[str, str] = {}
    agg = {"translated": 0, "passthrough": 0, "flagged": 0, "files": 0, "errors": []}

    for path in sorted(files.keys()):
        if not path.endswith(".conf"):
            continue
        res = convert(
            files[path],
            optimize=optimize,
            resolve_sources=True,
            shared_variables=shared_vars,
        )
        lua_path = path[:-5] + ".lua"
        outputs[lua_path] = res.lua
        agg["files"] += 1
        agg["translated"] += res.report.get("translated", 0)
        agg["passthrough"] += res.report.get("passthrough", 0)
        agg["flagged"] += res.report.get("flagged", 0)
        if res.errors:
            agg["errors"].extend(f"{path}: {e}" for e in res.errors)

    return outputs, agg


def convert_reverse(source: str) -> ConversionResult:
    """Convert Hyprland Lua (hl.* API) back into legacy hyprlang (.conf)."""
    from hyprconf2lua.reverse import convert_lua_to_conf
    errors: list = []
    warnings: list = []
    try:
        conf, report = convert_lua_to_conf(source)
    except Exception as e:
        errors.append(f"Reverse conversion error: {e}")
        return ConversionResult("", {"translated": 0, "passthrough": 0, "flagged": 0}, errors, warnings)
    if report["flagged"] > 0:
        warnings.append(f"{report['flagged']} statement(s) flagged for manual review")
    return ConversionResult(conf, report, errors, warnings)
