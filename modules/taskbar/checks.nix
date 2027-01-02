# The scene helper of the taskbar against a stand-in for Hyprland.
{ pythonTest }:
{
  taskbar-scene = pythonTest "taskbar-scene" {
    file = ./tests/test_scene.py;
    inputs.scene = ./scene.py;
  };
}
