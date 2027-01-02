# The scene helper of the taskbar against a stand-in for Hyprland, the plugin
# against the lint of Noctalia, and the width of the strip.
{
  pkgs,
  pythonTest,
  noctalia,
}:
{
  taskbar = pkgs.runCommand "taskbar-plugin-lint" { nativeBuildInputs = [ noctalia ]; } ''
    cp -r ${./plugin/taskbar} taskbar
    chmod u+w taskbar
    # The home writes this module.
    echo 'return {}' > taskbar/paths.luau
    noctalia plugins lint taskbar
    touch "$out"
  '';
  taskbar-strip = pkgs.runCommand "taskbar-strip" { nativeBuildInputs = [ pkgs.luau ]; } ''
    cat ${./tests/test_strip.luau} ${./plugin/taskbar/taskbar.luau} > strip.luau
    luau strip.luau
    touch "$out"
  '';
  taskbar-scene = pythonTest "taskbar-scene" {
    file = ./tests/test_scene.py;
    inputs.scene = ./scene.py;
  };
}
