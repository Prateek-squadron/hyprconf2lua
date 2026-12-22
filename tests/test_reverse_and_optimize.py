import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from hyprconf2lua.converter import convert, convert_reverse


def test_optimize_merges_fragmented_hl_config():
    src = """general {
    gaps_in = 5
    gaps_out = 20
}

decoration {
    rounding = 10
    blur {
        enabled = true
        size = 3
    }
}

general {
    border_size = 2
}

decoration {
    blur {
        passes = 2
    }
}
"""
    res = convert(src, optimize=True)
    assert res.success
    assert res.lua.count("hl.config({") == 1
    assert "gaps_in = 5" in res.lua
    assert "border_size = 2" in res.lua
    assert "rounding = 10" in res.lua
    assert "size = 3" in res.lua
    assert "passes = 2" in res.lua
    assert res.report["flagged"] == 0


def test_optimize_merges_consecutive_matching_windowrules():
    src = """windowrulev2 = float, class:^(pavucontrol)$
windowrulev2 = size 700 600, class:^(pavucontrol)$
windowrulev2 = center, class:^(pavucontrol)$
windowrulev2 = opacity 0.9 0.8, class:^(kitty)$
"""
    res = convert(src, optimize=True)
    assert res.success
    assert res.lua.count("hl.window_rule({") == 2
    assert "float = true," in res.lua
    assert "size = { 700, 600 }," in res.lua
    assert "center = true," in res.lua
    assert 'opacity = "0.9 0.8",' in res.lua
    assert res.report["translated"] == 4


def test_reverse_basic_constructs():
    lua = """local mainMod = "SUPER"

hl.config({
    general = {
        gaps_in = 5,
        gaps_out = 20,
        col = {
            active_border = { colors = { "rgba(33ccffee)", "rgba(00ff99ee)" }, angle = 45 },
        },
    },
})

hl.monitor({
    output = "DP-1",
    mode = "2560x1440@165",
    position = "0x0",
    scale = 1,
    vrr = 1,
})

hl.permission({ binary = "^(/usr/lib/xdg-desktop-portal-hyprland)$", type = "screencopy", mode = "allow" })

hl.bind(mainMod .. " + " .. "Return", hl.dsp.exec_cmd("kitty"), { description = "Open terminal" })
hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd("wpctl set-volume 5%+"), { locked = true, repeating = true })

hl.window_rule({
    name = "pavu",
    match = { class = "^(pavucontrol)$" },
    float = true,
    size = { 700, 600 },
})
"""
    res = convert_reverse(lua)
    assert res.success
    assert "$mainMod = SUPER" in res.lua
    assert "general {" in res.lua
    assert "gaps_in = 5" in res.lua
    assert "col.active_border = rgba(33ccffee) rgba(00ff99ee) 45deg" in res.lua
    assert "monitorv2 {" in res.lua
    assert "vrr = 1" in res.lua
    assert "permission = ^(/usr/lib/xdg-desktop-portal-hyprland)$, screencopy, allow" in res.lua
    assert "bindd = $mainMod, Return, Open terminal, exec, kitty" in res.lua
    assert "bindle = , XF86AudioRaiseVolume, exec, wpctl set-volume 5%+" in res.lua
    assert "windowrulev2 = float, class:^(pavucontrol)$" in res.lua
    assert "windowrulev2 = size 700 600, class:^(pavucontrol)$" in res.lua
    assert res.report["flagged"] == 0


def test_reverse_unrolls_for_loop():
    lua = """for i = 1, 4 do
    hl.bind("SUPER + " .. i, hl.dsp.focus({ workspace = i }))
end
"""
    res = convert_reverse(lua)
    assert res.success
    for i in range(1, 5):
        assert f"bind = SUPER, {i}, workspace, {i}" in res.lua
    assert res.report["flagged"] == 0


def test_roundtrip_conf_to_lua_to_conf():
    original = """$mainMod = SUPER

monitor = DP-1, 2560x1440@165, 0x0, 1

general {
    gaps_in = 5
    gaps_out = 15
    border_size = 2
}

permission = ^(/usr/lib/xdg-desktop-portal-hyprland)$, screencopy, allow

bindd = $mainMod, Return, Terminal, exec, kitty
bind = $mainMod, 1, workspace, 1
bind = $mainMod, 2, workspace, 2
bind = $mainMod, 3, workspace, 3

windowrulev2 = float, class:^(pavucontrol)$
windowrulev2 = size 700 600, class:^(pavucontrol)$
"""
    to_lua = convert(original, optimize=True)
    assert to_lua.success
    assert "for i = 1, 3 do" in to_lua.lua
    assert to_lua.lua.count("hl.window_rule({") == 1

    back_to_conf = convert_reverse(to_lua.lua)
    assert back_to_conf.success
    assert "$mainMod = SUPER" in back_to_conf.lua
    assert "monitor = DP-1, 2560x1440@165, 0x0, 1" in back_to_conf.lua
    assert "gaps_in = 5" in back_to_conf.lua
    assert "permission = ^(/usr/lib/xdg-desktop-portal-hyprland)$, screencopy, allow" in back_to_conf.lua
    assert "bindd = $mainMod, Return, Terminal, exec, kitty" in back_to_conf.lua
    assert "bind = $mainMod, 1, workspace, 1" in back_to_conf.lua
    assert "bind = $mainMod, 3, workspace, 3" in back_to_conf.lua
    assert "windowrulev2 = float, class:^(pavucontrol)$" in back_to_conf.lua
    assert "windowrulev2 = size 700 600, class:^(pavucontrol)$" in back_to_conf.lua
    assert back_to_conf.report["flagged"] == 0


def test_reverse_flags_unknown_statement():
    lua = "some_custom_helper(42)\n"
    res = convert_reverse(lua)
    assert res.success
    assert "# TODO: manual review: some_custom_helper(42)" in res.lua
    assert res.report["flagged"] == 1


def test_cli_reverse_flag():
    lua = 'hl.bind("SUPER + Q", hl.dsp.window.close())\n'
    proc = subprocess.run(
        [sys.executable, "-m", "hyprconf2lua.cli", "--reverse"],
        input=lua,
        text=True,
        capture_output=True,
        env={"PYTHONPATH": str(Path(__file__).parent.parent / "src")},
    )
    assert proc.returncode == 0
    assert "bind = SUPER, Q, killactive" in proc.stdout
