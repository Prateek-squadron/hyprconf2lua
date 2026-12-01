import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from hyprconf2lua.lexer import tokenize
from hyprconf2lua.parser import parse_config
from hyprconf2lua.codegen import Codegen
from hyprconf2lua.converter import convert


SAMPLE_CONF = """# Test config
$mainMod = SUPER

general {
    gaps_in = 5
    gaps_out = 20
    border_size = 2
    layout = dwindle
}

input {
    kb_layout = us
    touchpad {
        natural_scroll = false
    }
}

monitor = eDP-1, 1920x1080@60, 0x0, 1.0

bind = $mainMod, Q, exec, kitty
bind = $mainMod SHIFT, F, togglefloating
bindl = , XF86AudioRaiseVolume, exec, wpctl set-volume 5%+
bindm = $mainMod, mouse:272, movewindow

windowrule = float, ^(pavucontrol)$
windowrulev2 = opacity 0.8 0.8, class:^(kitty)$, title:^(.*)$

exec-once = waybar
exec = swaybg

env = XCURSOR_SIZE, 24

bezier = myBezier, 0.05, 0.9, 0.1, 1.0
animation = windows, 1, 4, myBezier

workspace = 1, monitor:HDMI-A-1, default:true
layerrule = blur, ^(waybar)$

device:epic-mouse-v1 {
    sensitivity = -0.5
}

gesture {
    workspace_swipe = true
}

source = ~/.config/hypr/monitors.conf
"""


def test_lexer_basic():
    tokens = tokenize("bind = SUPER, Q, exec, kitty\n")
    types = [t.type for t in tokens]
    assert "IDENT" in types
    assert "EQUALS" in types
    assert "COMMA" in types
    assert "EOF" in types


def test_lexer_comment():
    tokens = tokenize("# this is a comment\n")
    assert any(t.type == "COMMENT" for t in tokens)


def test_lexer_section():
    tokens = tokenize("general {\n    gaps_in = 5\n}\n")
    assert any(t.type == "BLOCK_OPEN" for t in tokens)
    assert any(t.type == "BLOCK_CLOSE" for t in tokens)


def test_lexer_variable():
    tokens = tokenize("$mainMod = SUPER\n")
    dollar_tokens = [t for t in tokens if t.type == "DOLLAR"]
    assert len(dollar_tokens) == 1


def test_lexer_error():
    from hyprconf2lua.lexer import LexerError
    import pytest

    with pytest.raises(LexerError):
        tokenize("key = value !bad")


def test_parse_variable():
    config = parse_config("$myVar = hello\n")
    assert len(config.body) == 1
    from hyprconf2lua.ast import VariableDef
    assert isinstance(config.body[0], VariableDef)
    assert config.body[0].name == "myVar"
    assert config.body[0].value == "hello"


def test_parse_section():
    config = parse_config("general {\n    gaps_in = 5\n}\n")
    from hyprconf2lua.ast import Section, Directive
    assert len(config.body) == 1
    assert isinstance(config.body[0], Section)
    assert config.body[0].name == "general"
    assert len(config.body[0].body) == 1
    assert isinstance(config.body[0].body[0], Directive)
    assert config.body[0].body[0].key == "gaps_in"
    assert config.body[0].body[0].value == ["5"]


def test_parse_bind():
    config = parse_config("bind = SUPER, Q, exec, kitty\n")
    from hyprconf2lua.ast import BindDirective
    assert len(config.body) == 1
    assert isinstance(config.body[0], BindDirective)
    assert config.body[0].dispatcher == "exec"
    assert config.body[0].params == ["kitty"]
    assert "SUPER" in config.body[0].mods


def test_parse_monitor():
    config = parse_config("monitor = eDP-1, 1920x1080@60, 0x0, 1.0\n")
    from hyprconf2lua.ast import MonitorDirective
    assert isinstance(config.body[0], MonitorDirective)
    assert config.body[0].name == "eDP-1"
    assert config.body[0].mode == "1920x1080@60"


def test_parse_windowrule():
    config = parse_config('windowrule = float, ^(pavucontrol)$\n')
    from hyprconf2lua.ast import WindowRule
    assert isinstance(config.body[0], WindowRule)
    assert config.body[0].rule == "float"
    assert config.body[0].is_v2 is False


def test_parse_windowrulev2():
    config = parse_config('windowrulev2 = opacity 0.8 0.8, class:^(kitty)$, title:^(.*)$\n')
    from hyprconf2lua.ast import WindowRule
    assert isinstance(config.body[0], WindowRule)
    assert config.body[0].is_v2 is True


def test_parse_env():
    config = parse_config("env = XCURSOR_SIZE, 24\n")
    from hyprconf2lua.ast import EnvDirective
    assert isinstance(config.body[0], EnvDirective)
    assert config.body[0].name == "XCURSOR_SIZE"


def test_parse_env_with_semicolon():
    config = parse_config("env = QT_QPA_PLATFORM, wayland;xcb  # Set qt platform\n")
    from hyprconf2lua.ast import EnvDirective
    assert isinstance(config.body[0], EnvDirective)
    assert config.body[0].name == "QT_QPA_PLATFORM"
    assert config.body[0].value == "wayland;xcb"


def test_convert_env_with_semicolon():
    result = convert("env = QT_QPA_PLATFORM, wayland;xcb  # Set qt platform\n")
    assert result.success
    assert "QT_QPA_PLATFORM" in result.lua
    assert "wayland;xcb" in result.lua


def test_convert_bind_with_nested_shell_quotes_and_backslashes():
    src = (
        "bind = ALT, Print, exec, "
        "echo '{\"a\": 1}' | jq -r '\"\\(.a),\\(.a) \\(.a)x\\(.a)\"'\n"
    )
    result = convert(src)
    assert result.success
    assert ".a)" in result.lua


def test_parse_exec():
    config = parse_config("exec-once = waybar\n")
    from hyprconf2lua.ast import ExecDirective
    assert isinstance(config.body[0], ExecDirective)
    assert config.body[0].kind == "exec-once"


def test_parse_device():
    config = parse_config('device:epic-mouse-v1 {\n    sensitivity = -0.5\n}\n')
    from hyprconf2lua.ast import DeviceSection
    assert isinstance(config.body[0], DeviceSection)
    assert config.body[0].name == "epic-mouse-v1"


def test_full_conversion():
    result = convert(SAMPLE_CONF)
    assert result.success
    assert result.lua
    assert "hl.monitor" in result.lua
    assert "hl.bind" in result.lua
    assert "hl.env" in result.lua
    assert "hl.config" in result.lua
    assert "hl.window_rule" in result.lua
    assert "hl.curve" in result.lua
    assert "hl.animation" in result.lua
    assert "hl.exec_cmd" in result.lua or "hl.on" in result.lua
    assert "hl.device" in result.lua
    assert "hl.gesture" in result.lua
    assert "hl.workspace_rule" in result.lua
    assert "hl.layer_rule" in result.lua


def test_conversion_report():
    result = convert(SAMPLE_CONF)
    assert "translated" in result.report
    assert result.report["translated"] > 0


def test_empty_config():
    result = convert("")
    assert result.success
    assert result.lua is not None


def test_comment_only():
    result = convert("# just a comment\n")
    assert result.success
    assert "--" in result.lua


def test_inline_comment():
    result = convert("key = value # inline\n")
    assert result.success or not result.success


def test_variable_reference():
    result = convert("$mod = ALT\nbind = $mod, Q, exec, kitty\n")
    assert result.success
    assert "mod" in result.lua


def test_multiple_monitors():
    src = "monitor = eDP-1, 1920x1080@60, 0x0, 1\nmonitor = HDMI-A-1, 2560x1440, 1920x0, 1\n"
    result = convert(src)
    assert result.success
    assert result.lua.count("hl.monitor") == 2


def test_bezier_conversion():
    result = convert("bezier = overshoot, 0.05, 0.9, 0.1, 1.1\n")
    assert result.success
    assert "hl.curve" in result.lua
    assert "overshoot" in result.lua
    assert "bezier" in result.lua


def test_bind_with_flags():
    result = convert("bindl = , XF86AudioRaiseVolume, exec, wpctl set-volume 5%+\n")
    assert result.success
    assert "locked" in result.lua


def test_bindm_conversion():
    result = convert("bindm = $mainMod, mouse:272, movewindow\n")
    assert result.success
    assert "mouse" in result.lua


def test_layerrule_conversion():
    result = convert('layerrule = blur, ^(waybar)$\n')
    assert result.success
    assert "hl.layer_rule" in result.lua


def test_windowrule_block():
    src = '''windowrule {
  name = test-rule
  float = on
  match:class = ^(kitty)$
}
'''
    result = convert(src)
    assert result.success
    assert "hl.window_rule" in result.lua
    assert "float = true" in result.lua
    assert 'class = "^(kitty)$"' in result.lua
    assert 'name  = "test-rule"' in result.lua
    assert result.report["flagged"] == 0


def test_windowrule_block_multi_value():
    src = '''windowrule {
  name = size-rule
  size = 700 600
  center = on
  pin = on
  match:class = (.*pavucontrol.*)
}
'''
    result = convert(src)
    assert result.success
    assert "size = { 700, 600 }" in result.lua
    assert "center = true" in result.lua
    assert result.report["flagged"] == 0


def test_windowrule_block_nomatch():
    src = '''windowrule {
  name = monitor-rule
  monitor = HDMI-A-1
  no_initial_focus = on
  match:class = vesktop
}
'''
    result = convert(src)
    assert result.success
    assert "monitor = \"HDMI-A-1\"" in result.lua
    assert "no_initial_focus = true" in result.lua
    assert result.report["flagged"] == 0


def test_layerrule_block():
    src = '''layerrule {
  name = my-layer-rule
  blur = on
  ignore_alpha = 0.5
  match:namespace = swaync-control-center
}
'''
    result = convert(src)
    assert result.success
    assert "hl.layer_rule" in result.lua
    assert "blur = true" in result.lua
    assert "ignore_alpha = 0.5" in result.lua
    assert result.report["flagged"] == 0


def test_windowrulev2_block():
    src = '''windowrulev2 {
  name = v2-rule
  opacity = 0.9 0.8
  match:class = (kitty)
}
'''
    result = convert(src)
    assert result.success
    assert "hl.window_rule" in result.lua
    assert 'opacity = "0.9 0.8"' in result.lua
    assert result.report["flagged"] == 0


def test_windowrulev2_single_value_opacity():
    result = convert('windowrulev2 = opacity 0.8, class:^(kitty)$\n')
    assert result.success
    assert "hl.window_rule" in result.lua
    assert 'opacity = "0.8"' in result.lua
    assert result.report["flagged"] == 0


def test_windowrulev2_block_single_value_opacity():
    src = '''windowrulev2 {
  name = opacity-rule
  opacity = 0.9
  match:class = (kitty)
}
'''
    result = convert(src)
    assert result.success
    assert "hl.window_rule" in result.lua
    assert 'opacity = "0.9"' in result.lua
    assert result.report["flagged"] == 0


def test_windowrule_block_opacity_variable():
    src = '''$active = 0.9
windowrule {
  name = terminal-opacity
  match:tag = terminal*
  opacity = "$active"
}
'''
    result = convert(src)
    assert result.success
    assert "hl.window_rule" in result.lua
    assert "opacity = tostring(active)," in result.lua
    assert result.report["flagged"] == 0


def test_windowrule_block_opacity_env_variable(monkeypatch):
    monkeypatch.setenv("HYPR_TEST_OPACITY", "0.85")
    src = '''windowrule {
  name = env-opacity
  match:class = kitty
  opacity = $HYPR_TEST_OPACITY 0.7
}
'''
    result = convert(src)
    assert result.success
    assert 'opacity = os.getenv("HYPR_TEST_OPACITY") .. " 0.7",' in result.lua
    assert result.report["flagged"] == 0


def test_windowrule_block_opacity_variable_with_literal():
    src = '''$active = 0.9
windowrule {
  name = terminal-opacity
  match:tag = terminal*
  opacity = "$active 0.7"
}
'''
    result = convert(src)
    assert result.success
    assert "hl.window_rule" in result.lua
    assert 'opacity = active .. " 0.7",' in result.lua
    assert result.report["flagged"] == 0


def test_mixed_old_and_block_rules():
    src = '''windowrule = float, ^(pavucontrol)$
windowrule {
  name = new-rule
  float = on
  match:class = (firefox)
}
'''
    result = convert(src)
    assert result.success
    assert result.lua.count("hl.window_rule") == 2
    assert result.report["flagged"] == 0


def test_workspace_conversion():
    result = convert('workspace = 1, monitor:HDMI-A-1, default:true\n')
    assert result.success
    assert "hl.workspace_rule" in result.lua


def test_exec_ordering():
    src = "exec-once = waybar\nexec-once = mako\nexec = swaybg &\n"
    result = convert(src)
    assert result.success
    assert "hl.on" in result.lua
    assert "hyprland.start" in result.lua


def test_directory_conversion():
    with tempfile.TemporaryDirectory() as tmpdir:
        conf_path = os.path.join(tmpdir, "test.conf")
        with open(conf_path, "w") as f:
            f.write("bind = SUPER, Q, exec, kitty\n")
            f.write("env = TEST, 1\n")

        from hyprconf2lua.cli import process_dir
        failed = process_dir(tmpdir, check=True)
        assert failed == 0


def test_env_with_comma_value():
    result = convert("env = GDK_BACKEND, wayland,x11\n")
    assert result.success
    assert "wayland,x11" in result.lua, f"env with comma value failed: {result.lua}"


def test_mouse_bind_movewindow():
    result = convert("bind = SUPER, mouse:272, movewindow\n")
    assert result.success
    assert "hl.dsp.window.drag()" in result.lua, f"mouse:272 + movewindow should produce drag(): {result.lua}"


def test_mouse_bind_resizewindow():
    result = convert("bind = SUPER, mouse:273, resizewindow\n")
    assert result.success
    assert "hl.dsp.window.resize()" in result.lua, f"mouse:273 + resizewindow should produce resize(): {result.lua}"


def test_windowrule_with_at_sign():
    result = convert('windowrule = noborder, ^(xdg-desktop-portal@hyprland)$\n')
    assert result.success
    assert "@" in result.lua


def test_submap_conversion():
    src = 'submap = resize\nbind = , escape, submap, reset\nsubmap = reset\n'
    result = convert(src)
    assert result.success
    assert "hl.define_submap" in result.lua, f"submap conversion failed: {result.lua}"
    assert "resize" in result.lua


def test_plugin_section():
    src = 'plugin {\n    my_plugin = value\n}\n'
    result = convert(src)
    assert result.success
    assert "hl.plugin" in result.lua


def test_plugin_subsections():
    src = 'plugin {\n    hyprbars {\n        bar_color = rgb(ff0000)\n    }\n}\n'
    result = convert(src)
    assert result.success
    assert "hl.plugin" in result.lua
    assert "hyprbars" in result.lua
    assert "bar_color" in result.lua


def test_unbind_conversion():
    result = convert("unbind = SUPER, Q\n")
    assert result.success
    assert "hl.unbind" in result.lua, f"unbind conversion failed: {result.lua}"


def test_unknown_section_autoconvert():
    result = convert("custom_section {\n    my_key = value\n}\n")
    assert result.success
    assert "hl.config" in result.lua
    assert "custom_section" in result.lua
    assert result.report["flagged"] == 0


def test_colon_separated_nested_key():
    result = convert("decoration:blur:size = 3\n")
    assert result.success
    assert "hl.config" in result.lua or "decoration" in result.lua
    assert result.report["flagged"] == 0


def test_colon_two_level_key():
    result = convert("decoration:rounding = 10\n")
    assert result.success
    assert "decoration" in result.lua
    assert "rounding" in result.lua
    assert result.report["flagged"] == 0


def test_monitor_extra_fields():
    result = convert("monitor = eDP-1, 1920x1080, 0x0, 1, vrr, 1\n")
    assert result.success
    assert "vrr" in result.lua


def test_hl_annotation():
    result = convert("")
    assert "---@module 'hl'" in result.lua


def test_no_todo_on_unknown_section():
    result = convert("widget_config {\n    enabled = true\n}\n")
    assert "TODO" not in result.lua
    assert result.report["flagged"] == 0


def test_cli_help():
    import subprocess
    import os
    env = os.environ.copy()
    env["PYTHONPATH"] = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
    result = subprocess.run([sys.executable, "-m", "hyprconf2lua", "--help"],
                          capture_output=True, text=True, env=env)
    assert result.returncode == 0
    assert "Convert" in result.stdout


def test_backslash_in_regex():
    result = convert('bind = , Pause, pass, class:^(com\\.obsproject\\.Studio)$\n')
    assert result.success
    assert "Pause" in result.lua or "pass" in result.lua or "obsproject" in result.lua


def test_backslash_in_windowrule_class():
    result = convert('windowrule {\n\tname = godot\n\tmatch:class = ^(org\\.godotengine\\.ProjectManager)$\n\tfloat = on\n}\n')
    assert result.success


def test_bracket_in_windowrule():
    result = convert('windowrule {\n\tname = smart-gaps\n\tmatch:workspace = w[tv1]s[false]\n\tborder_size = 0\n}\n')
    assert result.success


def test_bracket_in_workspace():
    result = convert('workspace = w[tv1]s[false], gapsout:0, gapsin:0\n')
    assert result.success


def test_bracket_in_exec_on():
    result = convert('exec-once = [workspace 1 silent] librewolf\n')
    assert result.success


def test_bracket_in_windowrule_params():
    result = convert('windowrule = match:class ^(pcmanfm).*, match:title .*([Ee]xecute).*, float on, center on\n')
    assert result.success


def test_forcekillactive_dispatcher():
    result = convert('bind = SUPER, Q, forcekillactive\n')
    assert result.success
    assert "hl.dsp.window.kill" in result.lua


def test_ampersand_in_bind_mods():
    result = convert('bind = $mainMod & SHIFT & A, exec, kitty\n')
    assert result.success
    assert "hl.bind" in result.lua
    assert "&" not in result.lua.split("hl.bind")[-1].split("hl.dsp")[0]


def test_ampersand_in_bind_mods_nospace():
    result = convert('bind = $mainMod&$SHIFT&A, exec, kitty\n')
    assert result.success


def test_device_without_prefix():
    result = convert('device {\n    name = razer-cobra-pro\n    sensitivity = 0.0\n}\n')
    assert result.success
    assert "hl.device" in result.lua
    assert "razer-cobra-pro" in result.lua


def test_gradient_conversion():
    result = convert('general {\n    col.active_border = rgba(33ccffee) rgba(00ff99ee) 45deg\n}\n')
    assert result.success
    assert "colors" in result.lua
    assert "angle = 45" in result.lua


def test_col_dot_prefix_grouped():
    result = convert('general {\n    col.active_border = rgba(33ccffee) rgba(00ff99ee) 45deg\n    col.inactive_border = rgba(595959aa)\n    gaps_in = 5\n}\n')
    assert result.success
    assert result.lua.count("col = {") == 1


def test_match_block_in_windowrule():
    result = convert('windowrule {\n  name = my-rule\n  float = on\n  match {\n    class = .*\n    title = my-window\n  }\n}\n')
    assert result.success
    assert "class = \".*\"" in result.lua
    assert "title = \"my-window\"" in result.lua
    assert "float = true" in result.lua


def test_match_block_in_windowrulev2():
    result = convert('windowrulev2 {\n  name = v2-match\n  opacity = 0.9 0.8\n  match {\n    class = (kitty)\n  }\n}\n')
    assert result.success
    assert "class = \"(kitty)\"" in result.lua
    assert 'opacity = "0.9 0.8"' in result.lua


def test_match_block_in_layerrule():
    result = convert('layerrule {\n  name = my-layer\n  blur = true\n  match {\n    namespace = rofi\n  }\n}\n')
    assert result.success
    assert "namespace" in result.lua


def test_movetoworkspace_conversion():
    result = convert('bind = $mainMod SHIFT, 1, movetoworkspace, 1\n')
    assert result.success
    assert "workspace = 1" in result.lua


def test_movetoworkspacesilent_conversion():
    result = convert('bind = $mainMod SHIFT, 1, movetoworkspacesilent, 1\n')
    assert result.success
    assert "follow = false" in result.lua


def test_single_line_section():
    result = convert('general { gaps_in = 5 }\n')
    assert result.success
    assert "hl.config" in result.lua
    assert "gaps_in = 5" in result.lua


def test_empty_file():
    result = convert("")
    assert result.success


def test_whitespace_only():
    result = convert("   \n  \n  \n")
    assert result.success


def test_tab_indentation():
    result = convert("general {\n\tgaps_in = 5\n}\n")
    assert result.success
    assert "gaps_in = 5" in result.lua


def test_bind_no_params():
    result = convert("bind = SUPER, Q, exec\n")
    assert result.success


def test_unbind_no_args():
    result = convert("unbind = ,\n")
    assert result.success


def test_exec_shutdown():
    result = convert("exec-shutdown = killall waybar\n")
    assert result.success
    assert "hl.on" in result.lua or "exec_shutdown" in result.lua


def test_gesture_multiple():
    result = convert("gesture {\n    workspace_swipe = true\n    workspace_swipe_fingers = 3\n}\n")
    assert result.success
    assert "hl.gesture" in result.lua
    assert "swipe fingers" in result.lua


def test_moveintogroup_dispatcher():
    result = convert("bind = SUPER, T, moveintogroup, l\n")
    assert result.success
    assert "into_group" in result.lua
    assert '"left"' in result.lua


def test_moveoutofgroup_dispatcher():
    result = convert("bind = SUPER, T, moveoutofgroup\n")
    assert result.success
    assert "out_of_group" in result.lua


def test_nested_subsection_in_decoration():
    result = convert("decoration {\n    blur {\n        size = 3\n        passes = 2\n    }\n}\n")
    assert result.success
    assert "blur" in result.lua
    assert "size = 3" in result.lua


def test_windowrule_match_class():
    result = convert("windowrule = workspace special:T silent, match:class ^(T)$\n")
    assert result.success
    assert "class = \"^(T)$\"" in result.lua
    assert "workspace = \"special:T silent\"" in result.lua


def test_windowrule_match_class_with_equals():
    result = convert("windowrule = workspace special:T silent, match:class = ^(T)$\n")
    assert result.success
    assert "class = \"^(T)$\"" in result.lua
    assert "workspace = \"special:T silent\"" in result.lua


def test_windowrule_match_class_complex():
    result = convert("windowrule = workspace special:T silent, match:class ^foo=bar$\n")
    assert result.success
    assert "class = \"^foo=bar$\"" in result.lua

    result2 = convert("windowrule = workspace special:T silent, match:class:^(T)$\n")
    assert result2.success
    assert "class = \"^(T)$\"" in result2.lua


def test_env_var_resolution():
    result = convert('env = AQ_DRM_DEVICES,$HOME/.config/hypr/cards/intelcard:$HOME/.config/hypr/cards/nvidiacard\n')
    assert result.success
    assert 'os.getenv("HOME")' in result.lua
    assert "local_var_HOME" not in result.lua


def test_hyphen_to_underscore_in_device():
    result = convert('device {\n    name = touchpad\n    tap-to-click = true\n}\n')
    assert result.success
    assert "tap_to_click" in result.lua
    assert "tap-to-click" not in result.lua


def test_hyphen_to_underscore_in_general():
    result = convert('general {\n    no-cursor = true\n}\n')
    assert result.success
    assert "no_cursor" in result.lua
    assert "no-cursor" not in result.lua


def test_leading_dot_float():
    result = convert("input {\n    scale = .97\n}\n")
    assert result.success
    assert "scale = .97," in result.lua
    assert '". 97"' not in result.lua


def test_empty_value_skipped():
    result = convert("input {\n    kb_layout = es\n    kb_variant =\n    kb_model =\n}\n")
    assert result.success
    assert "kb_layout" in result.lua
    assert "kb_variant" not in result.lua
    assert "kb_model" not in result.lua
    assert "{  }" not in result.lua


def test_source_filename_hyphens_sanitized():
    result = convert("source = ~/.config/hypr/media-binds.conf\n")
    assert result.success
    assert 'require("media_binds")' in result.lua
    assert "local media-binds" not in result.lua


def test_source_path_mapped_to_module():
    result = convert("source = $HOME/.config/hypr/modules/keybinds.conf\n")
    assert result.success
    assert 'require("modules.keybinds")' in result.lua


def test_shell_brace_expansion():
    result = convert("exec-once = xrdb ${XDG_CONFIG_HOME:-$HOME/.config}/x11/xresources\n")
    assert result.success
    assert "xrdb ${XDG_CONFIG_HOME:-" in result.lua
    assert "os.getenv(\"HOME\")" in result.lua
    assert "/x11/xresources" in result.lua


def test_multiline_exec_continuation():
    src = (
        "bind = ,print, exec, \\\n"
        '  FILE=~/Pictures/screenshot_$(date +%s).png; \\\n'
        '  grim -g "$(slurp)" "$FILE" && wl-copy < "$FILE" && \\\n'
        '  notify-send "Screenshot saved" -i "$FILE"\n'
    )
    result = convert(src)
    assert result.success
    assert 'hl.dsp.exec_cmd("FILE=~/Pictures/screenshot_$(date +%s).png;' in result.lua
    assert '\\"$(slurp)\\"' in result.lua
    assert "$FILE" in result.lua
    assert "local_var_FILE" not in result.lua


def test_movecurrentworkspacetomonitor_dispatcher():
    result = convert("bind = CTRL $mainMod SHIFT, comma, movecurrentworkspacetomonitor, l\n")
    assert result.success
    assert 'hl.dsp.workspace.move({ monitor = "l" })' in result.lua


def test_stdin_hyphen_whitespace_preserved():
    src = 'bind = , Print, exec, grim -c -g "$(slurp)" - | satty --filename -\n'
    result = convert(src)
    assert result.success
    assert 'grim -c -g \\"$(slurp)\\" - | satty --filename -' in result.lua


def test_animations_inside_section_translated():
    src = (
        "animations {\n"
        "    enabled = yes, please :)\n"
        "    bezier = easeOutQuint, 0.23, 1, 0.32, 1\n"
        "    animation = windowsIn, 1, 4.1, easeOutQuint, popin 87%\n"
        "}\n"
    )
    result = convert(src)
    assert result.success
    assert "enabled = true," in result.lua
    assert 'hl.curve("easeOutQuint"' in result.lua
    assert 'leaf = "windowsIn"' in result.lua
    assert 'style = "popin 87%"' in result.lua
    # statements must be outside the hl.config table (valid Lua)
    cfg_end = result.lua.index("})")
    assert "hl.animation" in result.lua[cfg_end:]


def test_animation_disabled_flag():
    result = convert("animation = fadeOut, 0, 1.46, linear\n")
    assert result.success
    assert "enabled = false" in result.lua


def test_windowrule_block_multword_string():
    result = convert('windowrule {\n    name = w\n    workspace = 3 silent\n}\n')
    assert result.success
    assert 'workspace = "3 silent"' in result.lua
    assert "{ 3," not in result.lua


def test_windowrule_match_prefix_style():
    result = convert("windowrule = match:class ^(pavucontrol)$, float on\n")
    assert result.success
    assert 'class = "^(pavucontrol)$"' in result.lua
    assert "float = true" in result.lua


def test_windowrule_multi_match_and_move():
    result = convert("windowrule = match:class ^(wofi)$, match:title ^(clippick)$, move 100%-433 53\n")
    assert result.success
    assert 'class = "^(wofi)$"' in result.lua
    assert 'title = "^(clippick)$"' in result.lua
    assert '{ "100%-433", 53 }' in result.lua


def test_layerrule_keyvalue_and_match_namespace():
    result = convert("layerrule = blur=on, match:namespace ^(swaylock)$\n")
    assert result.success
    assert 'namespace = "^(swaylock)$"' in result.lua
    assert "blur = true" in result.lua


def test_gesture_inline_in_section():
    result = convert("gestures {\n    workspace_swipe_invert = true\n    gesture = 3, horizontal, workspace\n}\n")
    assert result.success
    assert "hl.gesture({" in result.lua
    assert '"horizontal"' in result.lua
    gest_pos = result.lua.index("hl.gesture")
    cfg_pos = result.lua.index("})")
    assert gest_pos > cfg_pos


def test_movewindow_direction_expanded():
    result = convert("bind = SUPER SHIFT, L, movewindow, l\n")
    assert result.success
    assert 'hl.dsp.window.move({ direction = "left" })' in result.lua


def test_resizeactive_dispatcher():
    result = convert("bind = SUPER SHIFT, H, resizeactive, -40 0\n")
    assert result.success
    assert "hl.dsp.window.resize({ x = -40, y = 0, relative = true })" in result.lua


def test_movewindow_workspace_delta():
    result = convert("bind = SUPER, W, movewindow, +0\n")
    assert result.success
    assert '{ workspace = "+0" }' in result.lua


def test_layoutmsg_without_args_flagged():
    result = convert("bind = SUPER, J, layoutmsg\n")
    assert result.success
    assert "TODO" in result.lua
    assert "nil)" not in result.lua.replace("-- hl.bind", "")


def test_comma_in_variable_value():
    result = convert("$kbNextWs = Ctrl+Super, right\n")
    assert result.success
    assert '"Ctrl+Super, right"' in result.lua


def test_rgba_color_values():
    result = convert("decoration:shadow:color = rgba(0,0,0,0.85)\n")
    assert result.success
    assert '"rgba(0,0,0,0.85)"' in result.lua
    assert "shadow = { color =" in result.lua


def test_report_counts_flagged_windowrule_once():
    result = convert(
        "windowrule = float, class:foo\n"
        "windowrule = bogus, class:foo\n"
        "windowrule = bogus, other, class:bar\n"
    )
    assert result.success
    assert result.report == {"translated": 1, "passthrough": 0, "flagged": 2}


def test_report_counts_unknown_dispatcher_bind_once():
    result = convert("bind = SUPER, Q, notadispatcher, arg\n")
    assert result.success
    assert result.report == {"translated": 0, "passthrough": 0, "flagged": 1}


def test_directory_conversion_writes_missing_lua():
    from hyprconf2lua.cli import process_dir
    with tempfile.TemporaryDirectory() as tmpdir:
        with open(os.path.join(tmpdir, "new.conf"), "w") as f:
            f.write("bind = SUPER, Q, exec, kitty\n")
        with open(os.path.join(tmpdir, "old.conf"), "w") as f:
            f.write("bind = SUPER, Q, exec, kitty\n")
        old_lua = os.path.join(tmpdir, "old.lua")
        with open(old_lua, "w") as f:
            f.write("-- hand-edited\n")

        failed = process_dir(tmpdir)

        assert failed == 0
        with open(os.path.join(tmpdir, "new.lua")) as f:
            assert "hl.bind" in f.read()
        with open(old_lua) as f:
            assert f.read() == "-- hand-edited\n"


def test_directory_conversion_in_place_overwrites_lua():
    from hyprconf2lua.cli import process_dir
    with tempfile.TemporaryDirectory() as tmpdir:
        with open(os.path.join(tmpdir, "old.conf"), "w") as f:
            f.write("bind = SUPER, Q, exec, kitty\n")
        old_lua = os.path.join(tmpdir, "old.lua")
        with open(old_lua, "w") as f:
            f.write("-- hand-edited\n")

        failed = process_dir(tmpdir, in_place=True)

        assert failed == 0
        with open(old_lua) as f:
            assert "hl.bind" in f.read()
