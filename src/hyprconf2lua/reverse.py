"""Reverse transpiler: convert Hyprland Lua (hl.* API) back to legacy hyprlang (.conf)."""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from hyprconf2lua.mappings import BIND_FLAGS_TO_OPTIONS, DISPATCHER_MAP, WINDOW_RULE_MAP

# Reverse mappings
_OPT_TO_BIND_FLAG: Dict[str, str] = {
    opt_key: flag for flag, (opt_key, _) in BIND_FLAGS_TO_OPTIONS.items()
}
_DSP_FUNC_TO_NAME: Dict[str, str] = {}
for _name, (_func, _) in DISPATCHER_MAP.items():
    if _func not in _DSP_FUNC_TO_NAME:
        _DSP_FUNC_TO_NAME[_func] = _name

_REVERSE_RULE_BOOL: Dict[Tuple[str, bool], str] = {}
for _legacy, (_lua_key, _lua_val) in WINDOW_RULE_MAP.items():
    if _lua_val in ("true", "false"):
        _REVERSE_RULE_BOOL[(_lua_key, _lua_val == "true")] = _legacy

_DIR_SHORT = {"left": "l", "right": "r", "up": "u", "down": "d"}
_STANDARD_MONITOR_KEYS = {"output", "mode", "position", "scale"}
_MAX_LOOP_ITERS = 100


def _split_top_level(s: str, sep: str = ",") -> List[str]:
    """Split s by sep while ignoring separators inside quotes, parens, or braces."""
    parts: List[str] = []
    cur: List[str] = []
    depth_paren = 0
    depth_brace = 0
    in_str: Optional[str] = None
    escaped = False

    for ch in s:
        if in_str:
            cur.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            continue

        if ch in ('"', "'"):
            in_str = ch
            cur.append(ch)
        elif ch == "(":
            depth_paren += 1
            cur.append(ch)
        elif ch == ")":
            depth_paren = max(0, depth_paren - 1)
            cur.append(ch)
        elif ch == "{":
            depth_brace += 1
            cur.append(ch)
        elif ch == "}":
            depth_brace = max(0, depth_brace - 1)
            cur.append(ch)
        elif ch == sep and depth_paren == 0 and depth_brace == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)

    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _strip_lua_comment(line: str) -> str:
    """Strip inline -- comment outside of string literals."""
    in_str: Optional[str] = None
    escaped = False
    i = 0
    while i < len(line):
        ch = line[i]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
        elif ch in ('"', "'"):
            in_str = ch
        elif ch == "-" and i + 1 < len(line) and line[i + 1] == "-":
            return line[:i].rstrip()
        i += 1
    return line


def _unescape_lua_str(val: str) -> str:
    return (
        val.replace('\\"', '"')
        .replace("\\'", "'")
        .replace("\\n", "\n")
        .replace("\\r", "\r")
        .replace("\\\\", "\\")
    )


def _extract_balanced(text: str, start: int, open_ch: str, close_ch: str) -> Tuple[str, int]:
    """Return (inner_content, index_after_close) starting at open_ch."""
    depth = 0
    in_str: Optional[str] = None
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            continue
        if ch in ('"', "'"):
            in_str = ch
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[start + 1 : i], i + 1
    return text[start + 1 :], len(text)


def _parse_lua_table(inner: str) -> Tuple[List[Tuple[Optional[str], object]], bool]:
    """Parse a Lua table body into a list of (key_or_None, value). Returns (entries, is_array)."""
    entries: List[Tuple[Optional[str], object]] = []
    # Strip full-line comments inside table
    cleaned_lines = []
    for ln in inner.splitlines():
        st = ln.strip()
        if st.startswith("--"):
            continue
        cleaned_lines.append(_strip_lua_comment(ln))
    cleaned = "\n".join(cleaned_lines)

    has_keys = False
    for item in _split_top_level(cleaned, ","):
        item = item.strip()
        if not item:
            continue
        # Check for key = value at top level (not ==)
        eq_parts = _split_key_value(item)
        if eq_parts is not None:
            k, v_str = eq_parts
            has_keys = True
            entries.append((k, _parse_lua_value(v_str)))
        else:
            entries.append((None, _parse_lua_value(item)))
    return entries, not has_keys


def _split_key_value(item: str) -> Optional[Tuple[str, str]]:
    in_str: Optional[str] = None
    escaped = False
    depth_p = 0
    depth_b = 0
    for i, ch in enumerate(item):
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            continue
        if ch in ('"', "'"):
            in_str = ch
        elif ch == "(":
            depth_p += 1
        elif ch == ")":
            depth_p = max(0, depth_p - 1)
        elif ch == "{":
            depth_b += 1
        elif ch == "}":
            depth_b = max(0, depth_b - 1)
        elif ch == "=" and depth_p == 0 and depth_b == 0:
            if i + 1 < len(item) and item[i + 1] == "=":
                continue
            key = item[:i].strip()
            if key.startswith("[") and key.endswith("]"):
                key = key[1:-1].strip().strip('"\'')
            val = item[i + 1 :].strip()
            if re.match(r"^[a-zA-Z_][a-zA-Z0-9_.-]*$", key):
                return key, val
            return None
    return None


def _parse_lua_value(raw: str) -> object:
    raw = raw.strip()
    if raw.startswith("{") and raw.endswith("}"):
        entries, is_array = _parse_lua_table(raw[1:-1])
        if is_array:
            return [v for _, v in entries]
        return {k: v for k, v in entries if k is not None}
    if len(raw) >= 2 and ((raw[0] == '"' and raw[-1] == '"') or (raw[0] == "'" and raw[-1] == "'")):
        return _unescape_lua_str(raw[1:-1])
    if raw == "true":
        return True
    if raw == "false":
        return False
    if raw == "nil":
        return None
    if re.match(r"^-?\d+$", raw):
        return int(raw)
    if re.match(r"^-?\d+\.\d+$", raw):
        return float(raw)
    # Return raw expression (variable name, concat, os.getenv, etc.)
    return ("__expr__", raw)


def _table_dict(val: object) -> Dict[str, object]:
    return val if isinstance(val, dict) else {}


def _format_conf_val(val: object, known_vars: Dict[str, str], loop_env: Optional[Dict[str, str]] = None) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        return " ".join(_format_conf_val(v, known_vars, loop_env) for v in val)
    if isinstance(val, dict):
        # Gradient table: { colors = { ... }, angle = 45 }
        if "colors" in val and isinstance(val["colors"], list):
            parts = [_format_conf_val(c, known_vars, loop_env) for c in val["colors"]]
            if "angle" in val:
                parts.append(f"{val['angle']}deg")
            return " ".join(parts)
        return " ".join(f"{k}:{_format_conf_val(v, known_vars, loop_env)}" for k, v in val.items())
    if isinstance(val, tuple) and val[0] == "__expr__":
        return _resolve_expr(val[1], known_vars, loop_env)
    return str(val)


def _resolve_expr(expr: str, known_vars: Dict[str, str], loop_env: Optional[Dict[str, str]] = None) -> str:
    expr = expr.strip()
    # Unwrap tostring(...)
    m_ts = re.match(r"^tostring\((.+)\)$", expr)
    if m_ts:
        expr = m_ts.group(1).strip()

    # Concatenation chain: a .. b .. c
    parts = _split_concat(expr)
    out: List[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        m_env = re.match(r'^os\.getenv\("([A-Za-z_][A-Za-z0-9_]*)"\)$', p)
        if m_env:
            out.append(f"${m_env.group(1)}")
        elif len(p) >= 2 and ((p[0] == '"' and p[-1] == '"') or (p[0] == "'" and p[-1] == "'")):
            out.append(_unescape_lua_str(p[1:-1]))
        elif loop_env and p in loop_env:
            out.append(loop_env[p])
        elif p in known_vars:
            out.append(f"${p}")
        elif re.match(r"^-?\d+(\.\d+)?$", p):
            out.append(p)
        else:
            out.append(p)
    return "".join(out)


def _split_concat(expr: str) -> List[str]:
    parts: List[str] = []
    cur: List[str] = []
    in_str: Optional[str] = None
    escaped = False
    depth_p = 0
    i = 0
    while i < len(expr):
        ch = expr[i]
        if in_str:
            cur.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            cur.append(ch)
        elif ch == "(":
            depth_p += 1
            cur.append(ch)
        elif ch == ")":
            depth_p = max(0, depth_p - 1)
            cur.append(ch)
        elif ch == "." and i + 1 < len(expr) and expr[i + 1] == "." and depth_p == 0:
            parts.append("".join(cur).strip())
            cur = []
            i += 2
            continue
        else:
            cur.append(ch)
        i += 1
    if cur:
        parts.append("".join(cur).strip())
    return parts


class LuaToConfConverter:
    def __init__(self):
        self.lines: List[str] = []
        self.known_vars: Dict[str, str] = {}
        self.translated_count = 0
        self.passthrough_count = 0
        self.flag_count = 0

    def emit(self, line: str = ""):
        self.lines.append(line)

    def convert(self, source: str) -> Tuple[str, dict]:
        import hyprconf2lua
        self.lines = [
            f"# Converted from Lua by hyprconf2lua v{hyprconf2lua.__version__} (--reverse)",
            "# https://github.com/Prateek-squadron/hyprconf2lua",
            "",
        ]
        stmts = self._split_statements(source)
        for stmt in stmts:
            self._process_stmt(stmt, loop_env=None)

        # Clean excessive blank lines
        cleaned: List[str] = []
        prev_blank = False
        for ln in self.lines:
            is_blank = not ln.strip()
            if is_blank and prev_blank:
                continue
            cleaned.append(ln)
            prev_blank = is_blank

        report = {
            "translated": self.translated_count,
            "passthrough": self.passthrough_count,
            "flagged": self.flag_count,
        }
        return "\n".join(cleaned).rstrip() + "\n", report

    def _split_statements(self, source: str) -> List[str]:
        """Group multiline hl.*(...) calls and for ... end blocks into top-level statement strings."""
        raw_lines = source.splitlines()
        stmts: List[str] = []
        i = 0
        while i < len(raw_lines):
            line = raw_lines[i]
            stripped = line.strip()
            if not stripped:
                i += 1
                continue
            # Comment line
            if stripped.startswith("--"):
                if (
                    stripped.startswith("-- Generated by hyprconf2lua")
                    or stripped.startswith("-- https://github.com/Prateek-squadron/hyprconf2lua")
                    or stripped.startswith("-- Manual review may be needed for complex directives")
                    or stripped.startswith("---@module")
                ):
                    i += 1
                    continue
                stmts.append(stripped)
                i += 1
                continue
            # For loop block
            if re.match(r"^for\s+\w+\s*=\s*", stripped):
                buf = [line]
                depth = 1
                i += 1
                while i < len(raw_lines) and depth > 0:
                    nxt = raw_lines[i]
                    ns = _strip_lua_comment(nxt).strip()
                    if re.match(r"^(for|if|while|function)\b", ns) and not ns.endswith("end"):
                        depth += 1
                    elif ns == "end":
                        depth -= 1
                    buf.append(nxt)
                    i += 1
                stmts.append("\n".join(buf))
                continue
            # Function call / statement spanning multiple lines (balanced parens & braces)
            buf = [line]
            i += 1
            while i < len(raw_lines) and not self._is_balanced("\n".join(buf)):
                buf.append(raw_lines[i])
                i += 1
            stmts.append("\n".join(buf))
        return stmts

    @staticmethod
    def _is_balanced(text: str) -> bool:
        p = b = 0
        in_str: Optional[str] = None
        escaped = False
        for ln in text.splitlines():
            clean = _strip_lua_comment(ln)
            for ch in clean:
                if in_str:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == in_str:
                        in_str = None
                elif ch in ('"', "'"):
                    in_str = ch
                elif ch == "(":
                    p += 1
                elif ch == ")":
                    p -= 1
                elif ch == "{":
                    b += 1
                elif ch == "}":
                    b -= 1
        return p <= 0 and b <= 0 and in_str is None

    def _process_stmt(self, stmt: str, loop_env: Optional[Dict[str, str]]):
        stripped = stmt.strip()
        if not stripped:
            return
        if stripped.startswith("--"):
            self.passthrough_count += 1
            self.emit("#" + stripped[2:])
            return

        # for i = start, end do ... end
        m_for = re.match(r"^for\s+(\w+)\s*=\s*(-?\d+)\s*,\s*(-?\d+)\s+do\s*\n(.*)\n\s*end\s*$", stripped, re.DOTALL)
        if m_for:
            var_name = m_for.group(1)
            start = int(m_for.group(2))
            end = int(m_for.group(3))
            body_text = m_for.group(4)
            if abs(end - start) + 1 > _MAX_LOOP_ITERS:
                self.flag_count += 1
                self.emit(f"# TODO: manual review (loop exceeds {_MAX_LOOP_ITERS} iterations): {stripped.splitlines()[0]}")
                return
            step = 1 if end >= start else -1
            sub_stmts = self._split_statements(body_text)
            for val in range(start, end + step, step):
                env = dict(loop_env) if loop_env else {}
                env[var_name] = str(val)
                for sub in sub_stmts:
                    self._process_stmt(sub, loop_env=env)
            return

        # local x = require("mod")
        m_req = re.match(r'^local\s+\w+\s*=\s*require\(["\']([^"\']+)["\']\)\s*$', stripped)
        if m_req:
            mod = m_req.group(1).replace(".", "/")
            self.translated_count += 1
            self.emit(f"source = {mod}.conf")
            return

        # bare require("mod")
        m_req_bare = re.match(r'^require\(["\']([^"\']+)["\']\)\s*$', stripped)
        if m_req_bare:
            mod = m_req_bare.group(1).replace(".", "/")
            self.translated_count += 1
            self.emit(f"source = {mod}.conf")
            return

        # local var = value
        m_var = re.match(r"^local\s+(\w+)\s*=\s*(.+)$", stripped, re.DOTALL)
        if m_var:
            name, raw_val = m_var.group(1), _strip_lua_comment(m_var.group(2)).strip()
            parsed = _parse_lua_value(raw_val)
            self.known_vars[name] = name
            self.translated_count += 1
            self.emit(f"${name} = {_format_conf_val(parsed, self.known_vars, loop_env)}")
            return

        # hl.<fn>(...)
        m_hl = re.match(r"^hl\.([a-zA-Z_][a-zA-Z0-9_.]*)\s*\(", stripped)
        if m_hl:
            fn_name = m_hl.group(1)
            paren_idx = stripped.index("(", m_hl.start())
            inner, _ = _extract_balanced(stripped, paren_idx, "(", ")")
            if self._handle_hl_call(fn_name, inner.strip(), loop_env):
                return

        self.flag_count += 1
        self.emit(f"# TODO: manual review: {stripped.splitlines()[0]}")

    def _handle_hl_call(self, fn_name: str, args_str: str, loop_env: Optional[Dict[str, str]]) -> bool:
        if fn_name == "config":
            return self._emit_config(args_str, loop_env)
        if fn_name == "monitor":
            return self._emit_monitor(args_str, loop_env)
        if fn_name == "permission":
            return self._emit_permission(args_str, loop_env)
        if fn_name == "bind":
            return self._emit_bind(args_str, loop_env)
        if fn_name in ("window_rule", "windowrule"):
            return self._emit_window_rule(args_str, loop_env)
        if fn_name in ("layer_rule", "layerrule"):
            return self._emit_layer_rule(args_str, loop_env)
        if fn_name == "exec_once":
            cmd = _format_conf_val(_parse_lua_value(args_str), self.known_vars, loop_env)
            self.translated_count += 1
            self.emit(f"exec-once = {cmd}")
            return True
        if fn_name == "exec_cmd":
            cmd = _format_conf_val(_parse_lua_value(args_str), self.known_vars, loop_env)
            self.translated_count += 1
            self.emit(f"exec = {cmd}")
            return True
        if fn_name == "env":
            parts = _split_top_level(args_str, ",")
            if len(parts) >= 2:
                k = _format_conf_val(_parse_lua_value(parts[0]), self.known_vars, loop_env)
                v = _format_conf_val(_parse_lua_value(parts[1]), self.known_vars, loop_env)
                self.translated_count += 1
                self.emit(f"env = {k}, {v}")
                return True
        if fn_name == "curve":
            parts = _split_top_level(args_str, ",")
            if len(parts) >= 2:
                name = _format_conf_val(_parse_lua_value(parts[0]), self.known_vars, loop_env)
                pts = _parse_lua_value(parts[1])
                if isinstance(pts, list):
                    pts_str = ", ".join(str(x) for x in pts)
                    self.translated_count += 1
                    self.emit(f"bezier = {name}, {pts_str}")
                    return True
        if fn_name == "animation":
            tbl = _table_dict(_parse_lua_value(args_str))
            if "leaf" in tbl or "name" in tbl:
                name = _format_conf_val(tbl.get("leaf", tbl.get("name")), self.known_vars, loop_env)
                enabled = "1" if tbl.get("enabled", True) else "0"
                speed = _format_conf_val(tbl.get("speed", 4), self.known_vars, loop_env)
                curve = _format_conf_val(tbl.get("curve", tbl.get("bezier", "default")), self.known_vars, loop_env)
                style = tbl.get("style")
                extra = f", {_format_conf_val(style, self.known_vars, loop_env)}" if style else ""
                self.translated_count += 1
                self.emit(f"animation = {name}, {enabled}, {speed}, {curve}{extra}")
                return True
        if fn_name == "workspace":
            tbl = _table_dict(_parse_lua_value(args_str))
            ws_id = tbl.get("id", tbl.get("name", ""))
            if ws_id != "":
                opts = [f"{ws_id}"]
                for k, v in tbl.items():
                    if k in ("id", "name"):
                        continue
                    opts.append(f"{k}:{_format_conf_val(v, self.known_vars, loop_env)}")
                self.translated_count += 1
                self.emit(f"workspace = {', '.join(opts)}")
                return True
        return False

    def _emit_config(self, args_str: str, loop_env: Optional[Dict[str, str]]) -> bool:
        tbl = _table_dict(_parse_lua_value(args_str))
        if not tbl:
            return False
        self.translated_count += 1
        for section, body in tbl.items():
            if isinstance(body, dict):
                self.emit(f"{section} {{")
                self._emit_conf_table_body(body, indent=1, loop_env=loop_env)
                self.emit("}")
                self.emit()
            else:
                self.emit(f"{section} = {_format_conf_val(body, self.known_vars, loop_env)}")
        return True

    def _emit_conf_table_body(self, tbl: dict, indent: int, loop_env: Optional[Dict[str, str]]):
        pad = "    " * indent
        for k, v in tbl.items():
            if isinstance(v, dict) and "colors" not in v:
                if k == "col":
                    for ck, cv in v.items():
                        self.emit(f"{pad}col.{ck} = {_format_conf_val(cv, self.known_vars, loop_env)}")
                else:
                    self.emit(f"{pad}{k} {{")
                    self._emit_conf_table_body(v, indent + 1, loop_env)
                    self.emit(f"{pad}}}")
            else:
                self.emit(f"{pad}{k} = {_format_conf_val(v, self.known_vars, loop_env)}")

    def _emit_monitor(self, args_str: str, loop_env: Optional[Dict[str, str]]) -> bool:
        tbl = _table_dict(_parse_lua_value(args_str))
        if not tbl:
            return False
        self.translated_count += 1
        extra_keys = set(tbl.keys()) - _STANDARD_MONITOR_KEYS
        if extra_keys:
            self.emit("monitorv2 {")
            for k, v in tbl.items():
                self.emit(f"    {k} = {_format_conf_val(v, self.known_vars, loop_env)}")
            self.emit("}")
        else:
            out = _format_conf_val(tbl.get("output", ""), self.known_vars, loop_env)
            mode = _format_conf_val(tbl.get("mode", "preferred"), self.known_vars, loop_env)
            pos = _format_conf_val(tbl.get("position", "auto"), self.known_vars, loop_env)
            scale = _format_conf_val(tbl.get("scale", 1), self.known_vars, loop_env)
            self.emit(f"monitor = {out}, {mode}, {pos}, {scale}")
        return True

    def _emit_permission(self, args_str: str, loop_env: Optional[Dict[str, str]]) -> bool:
        tbl = _table_dict(_parse_lua_value(args_str))
        if not all(k in tbl for k in ("binary", "type", "mode")):
            return False
        binary = _format_conf_val(tbl["binary"], self.known_vars, loop_env)
        ptype = _format_conf_val(tbl["type"], self.known_vars, loop_env)
        mode = _format_conf_val(tbl["mode"], self.known_vars, loop_env)
        self.translated_count += 1
        self.emit(f"permission = {binary}, {ptype}, {mode}")
        return True

    def _emit_bind(self, args_str: str, loop_env: Optional[Dict[str, str]]) -> bool:
        args = _split_top_level(args_str, ",")
        if len(args) < 2:
            return False
        combo_raw = _resolve_expr(args[0], self.known_vars, loop_env)
        combo_parts = [p.strip() for p in combo_raw.split("+") if p.strip()]
        if len(combo_parts) >= 2:
            mods = " ".join(combo_parts[:-1])
            key = combo_parts[-1]
        elif combo_parts:
            mods = ""
            key = combo_parts[0]
        else:
            mods = ""
            key = ""

        dsp_name, dsp_args = self._reverse_dispatcher(args[1].strip(), loop_env)
        flags = ""
        desc: Optional[str] = None
        if len(args) >= 3:
            opts = _table_dict(_parse_lua_value(args[2]))
            for ok, ov in opts.items():
                if ok == "description" and isinstance(ov, str):
                    desc = ov
                    flags += "d"
                elif ok in _OPT_TO_BIND_FLAG and ov is True:
                    f = _OPT_TO_BIND_FLAG[ok]
                    if f not in flags:
                        flags += f

        keyword = f"bind{flags}"
        fields = [mods, key]
        if desc is not None:
            fields.append(desc)
        fields.append(dsp_name)
        fields.extend(dsp_args)
        self.translated_count += 1
        self.emit(f"{keyword} = {', '.join(fields)}")
        return True

    def _reverse_dispatcher(self, expr: str, loop_env: Optional[Dict[str, str]]) -> Tuple[str, List[str]]:
        m = re.match(r"^(hl\.dsp(?:\.[a-zA-Z_][a-zA-Z0-9_]*)*)\s*\(", expr)
        if not m:
            return expr, []
        func = m.group(1)
        paren_idx = expr.index("(", m.start())
        inner, _ = _extract_balanced(expr, paren_idx, "(", ")")
        inner = inner.strip()

        if func == "hl.dsp.exec_cmd":
            return "exec", [_format_conf_val(_parse_lua_value(inner), self.known_vars, loop_env)]
        if func == "hl.dsp.exec_raw":
            return "execr", [_format_conf_val(_parse_lua_value(inner), self.known_vars, loop_env)]
        if func == "hl.dsp.focus":
            tbl = _table_dict(_parse_lua_value(inner))
            if "workspace" in tbl:
                return "workspace", [_format_conf_val(tbl["workspace"], self.known_vars, loop_env)]
            if "direction" in tbl:
                d = _format_conf_val(tbl["direction"], self.known_vars, loop_env)
                return "movefocus", [_DIR_SHORT.get(d, d)]
            if "monitor" in tbl:
                return "focusmonitor", [_format_conf_val(tbl["monitor"], self.known_vars, loop_env)]
            if "window" in tbl:
                return "focuswindow", [_format_conf_val(tbl["window"], self.known_vars, loop_env)]
            if tbl.get("last") is True:
                return "focuscurrentorlast", []
            if tbl.get("urgent_or_last") is True:
                return "focusurgentorlast", []
        if func == "hl.dsp.window.move":
            tbl = _table_dict(_parse_lua_value(inner))
            if "workspace" in tbl:
                name = "movetoworkspacesilent" if tbl.get("follow") is False else "movetoworkspace"
                return name, [_format_conf_val(tbl["workspace"], self.known_vars, loop_env)]
            if "direction" in tbl:
                d = _format_conf_val(tbl["direction"], self.known_vars, loop_env)
                return "movewindow", [_DIR_SHORT.get(d, d)]
        if func == "hl.dsp.window.fullscreen":
            if inner:
                tbl = _table_dict(_parse_lua_value(inner))
                if "mode" in tbl:
                    return "fullscreen", [_format_conf_val(tbl["mode"], self.known_vars, loop_env)]
            return "fullscreen", []
        if func == "hl.dsp.window.resize":
            if inner:
                tbl = _table_dict(_parse_lua_value(inner))
                if tbl.get("keep_aspect_ratio") is True:
                    return "resizewindow", ["1"]
                if tbl.get("keep_aspect_ratio") is False:
                    return "resizewindow", ["2"]
            return "resizewindow", []
        if func == "hl.dsp.window.drag":
            return "movewindow", []

        name = _DSP_FUNC_TO_NAME.get(func, func.replace("hl.dsp.", ""))
        if not inner:
            return name, []
        arg_parts = _split_top_level(inner, ",")
        return name, [_format_conf_val(_parse_lua_value(a), self.known_vars, loop_env) for a in arg_parts]

    def _emit_window_rule(self, args_str: str, loop_env: Optional[Dict[str, str]]) -> bool:
        tbl = _table_dict(_parse_lua_value(args_str))
        if not tbl:
            return False
        match = _table_dict(tbl.get("match", {}))
        match_parts = [
            f"{mk}:{_format_conf_val(mv, self.known_vars, loop_env)}"
            for mk, mv in match.items()
        ]
        effects: List[str] = []
        for k, v in tbl.items():
            if k in ("name", "match"):
                continue
            if isinstance(v, bool) and (k, v) in _REVERSE_RULE_BOOL:
                effects.append(_REVERSE_RULE_BOOL[(k, v)])
            elif isinstance(v, bool):
                if v:
                    effects.append(k)
            elif isinstance(v, list):
                effects.append(f"{k} {' '.join(_format_conf_val(x, self.known_vars, loop_env) for x in v)}")
            else:
                effects.append(f"{k} {_format_conf_val(v, self.known_vars, loop_env)}")

        if not effects:
            return False
        self.translated_count += len(effects)
        suffix = f", {', '.join(match_parts)}" if match_parts else ""
        for eff in effects:
            self.emit(f"windowrulev2 = {eff}{suffix}")
        return True

    def _emit_layer_rule(self, args_str: str, loop_env: Optional[Dict[str, str]]) -> bool:
        tbl = _table_dict(_parse_lua_value(args_str))
        if not tbl:
            return False
        match = _table_dict(tbl.get("match", {}))
        ns = _format_conf_val(match.get("namespace", tbl.get("namespace", "")), self.known_vars, loop_env)
        for k, v in tbl.items():
            if k in ("name", "match", "namespace"):
                continue
            self.translated_count += 1
            if isinstance(v, bool):
                eff = k if v else f"no{k}"
            else:
                eff = f"{k} {_format_conf_val(v, self.known_vars, loop_env)}"
            self.emit(f"layerrule = {eff}, {ns}" if ns else f"layerrule = {eff}")
        return True


def convert_lua_to_conf(source: str) -> Tuple[str, dict]:
    """Convert Hyprland Lua (hl.* API) back to legacy hyprlang (.conf)."""
    return LuaToConfConverter().convert(source)
