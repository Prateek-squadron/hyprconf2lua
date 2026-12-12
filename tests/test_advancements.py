import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from hyprconf2lua.converter import convert, convert_bundle


def test_optimize_workspace_loop():
    src = "\n".join(f"bind = SUPER, {i}, workspace, {i}" for i in range(1, 10)) + "\n"
    res = convert(src, optimize=True)
    assert res.success
    assert "for i = 1, 9 do" in res.lua
    assert 'hl.bind("SUPER + " .. i, hl.dsp.focus({ workspace = i }))' in res.lua
    assert res.report["translated"] == 9


def test_optimize_movetoworkspace_with_var_and_hyprctl():
    src = "$mainMod = SUPER\n" + "\n".join(
        f"bind = $mainMod SHIFT, {i}, exec, hyprctl dispatch movetoworkspace {i}"
        for i in range(1, 6)
    ) + "\n"
    res = convert(src, optimize=True)
    assert res.success
    assert "for i = 1, 5 do" in res.lua
    assert 'hl.bind(mainMod .. " + " .. "SHIFT" .. " + " .. i, hl.dsp.window.move({ workspace = i }))' in res.lua
    assert res.report["translated"] == 6


def test_optimize_skips_short_or_noncontiguous_runs():
    src = (
        "bind = SUPER, 1, workspace, 1\n"
        "bind = SUPER, 2, workspace, 2\n"
        "bind = SUPER, 4, workspace, 4\n"
    )
    res = convert(src, optimize=True)
    assert res.success
    assert "for i =" not in res.lua
    assert res.report["translated"] == 3


def test_resolve_sources_emits_require():
    src = "source = ~/.config/hypr/keybinds.conf\n"
    res = convert(src, resolve_sources=True)
    assert res.success
    assert 'local keybinds = require("keybinds")' in res.lua
    assert "TODO" not in res.lua
    assert res.report["translated"] == 1
    assert res.report["passthrough"] == 0


def test_convert_bundle_shares_variables_and_resolves_sources():
    files = {
        "hyprland.conf": "$mainMod = SUPER\nsource = ~/.config/hypr/binds.conf\n",
        "binds.conf": (
            "bind = $mainMod, 1, workspace, 1\n"
            "bind = $mainMod, 2, workspace, 2\n"
            "bind = $mainMod, 3, workspace, 3\n"
        ),
    }
    outputs, agg = convert_bundle(files, optimize=True)
    assert "hyprland.lua" in outputs
    assert "binds.lua" in outputs
    assert 'local binds = require("binds")' in outputs["hyprland.lua"]
    assert "for i = 1, 3 do" in outputs["binds.lua"]
    assert "local_var_mainMod" not in outputs["binds.lua"]
    assert "mainMod" in outputs["binds.lua"]
    assert agg["files"] == 2
    assert agg["flagged"] == 0


def test_cli_optimize_and_resolve_sources():
    sample = (
        "source = ~/.config/hypr/monitors.conf\n"
        "bind = SUPER, 1, workspace, 1\n"
        "bind = SUPER, 2, workspace, 2\n"
        "bind = SUPER, 3, workspace, 3\n"
    )
    proc = subprocess.run(
        [sys.executable, "-m", "hyprconf2lua.cli", "--optimize", "--resolve-sources"],
        input=sample,
        text=True,
        capture_output=True,
        env={"PYTHONPATH": str(Path(__file__).parent.parent / "src")},
    )
    assert proc.returncode == 0
    assert 'local monitors = require("monitors")' in proc.stdout
    assert "for i = 1, 3 do" in proc.stdout
