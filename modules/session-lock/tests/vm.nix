# What the VM tests of the session lock share on NixOS and Arch.
{
  # Runs a command in the fixture's session, with its Wayland and D-Bus environment.
  inSession = ''
    export XDG_RUNTIME_DIR=/run/user/$(id -u)
    export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
    while IFS= read -r line; do
      case "$line" in
        WAYLAND_DISPLAY=* | HYPRLAND_INSTANCE_SIGNATURE=* | XDG_CURRENT_DESKTOP=*) export "$line" ;;
      esac
    done < <(systemctl --user show-environment)
    exec "$@"
  '';
  # Functions for the NixOS test driver. `session` is the path of the script above, and
  # `terminal` is in the class of the window that SUPER+RETURN opens.
  helpers =
    { session, terminal }:
    ''
      import json
      import re
      import time


      def in_session(command):
          return f"su - fixture -c '${session} {command}'"


      def user(command):
          return machine.succeed(in_session(command))


      def terminals():
          return [c for c in json.loads(user("hyprctl -j clients")) if "${terminal}" in c["class"]]


      def count(pattern):
          return int(machine.execute(f"pgrep -u fixture -c -f '{pattern}'")[1])


      LOCKER = "[h]yprlock --config"
      # The arguments of the compositor name the program too.
      LOOP = "python3 -I /etc/nix-config/session-lock( --reason idle)?$"


      # The background of the lock without a valid theme.
      OWN_COLOR = "26 27 38"
      THEME = "/home/fixture/.local/state/nix-config/session-lock-theme"


      def corner():
          """The color in the corner of the screen, or nothing before it has one."""
          shot = in_session('timeout 5 grim -g "0,0 1x1" -t ppm - | tail -c 3 | od -An -tu1')
          return " ".join(machine.execute(shot)[1].split())


      def wait_for_lock(*colors):
          """Wait for the surface of the locker, which takes no key before."""
          machine.wait_until_succeeds(f"pgrep -u fixture -f '{LOCKER}'", timeout=120)
          machine.wait_until_succeeds(in_session("hyprctl monitors") + " | grep -q '^Monitor '", timeout=60)
          if not colors:
              theme = machine.execute(f"cat {THEME}")[1]
              background = re.findall(r"(?m)^background ([0-9a-f]{6})$", theme)
              # The theme can come after the start of the locker.
              colors = (OWN_COLOR, *(" ".join(map(str, bytes.fromhex(b))) for b in background))
          # A bar of the unlocked desktop can have the same color.
          machine.wait_until_succeeds(in_session("timeout 5 hyprctl locked") + " | grep -qx true", timeout=60)
          end = time.monotonic() + 60
          while (found := corner()) not in colors:
              assert time.monotonic() < end, f"the corner is {found!r}, not one of {colors}"
              time.sleep(0.2)


      def kill_until_new_lock(pattern):
          """Kill the processes of `pattern`, and wait for another locker."""
          old = machine.succeed(f"pgrep -u fixture -f '{LOCKER}'").strip()
          machine.succeed(f"pkill -KILL -u fixture -f '{pattern}'")
          machine.wait_until_succeeds(f"pgrep -u fixture -f '{LOCKER}' | grep -vx '{old}'", timeout=60)
          wait_for_lock()


      def wait_for_refusal():
          refused = "journalctl -b | grep -q 'nix-config-session-lock:auth): authentication failure'"
          machine.wait_until_succeeds(refused, timeout=30)
          assert_locked()


      def unlock(password="synthetic"):
          machine.send_chars(f"{password}\n")
          machine.wait_until_fails(f"pgrep -u fixture -f '{LOCKER}'", timeout=30)


      def open_terminal():
          machine.send_key("meta_l-ret")


      def assert_locked():
          """A key binding does nothing, and one locker with one loop runs."""
          open_terminal()
          machine.sleep(3)
          assert terminals() == [], terminals()
          assert (count(LOCKER), count(LOOP)) == (1, 1), machine.succeed("ps -u fixture -f")
    '';
}
