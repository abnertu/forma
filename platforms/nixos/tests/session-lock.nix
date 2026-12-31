# The session lock on a NixOS desktop whose account has a password: tty1 starts
# a locked compositor, and only the password opens it. `start` tests the lock at
# the start, `recovery` its failures and restarts, `idle` the idle lock,
# `keyring` the secrets behind the lock.
{ inputs, pkgs }:
let
  inherit (inputs.nixpkgs) lib;
  mkFlake = import ../../../lib/mk-flake.nix { inherit inputs; };
  desktop =
    module:
    mkFlake {
      modules = [
        ../../../checks/fixtures/nixos-desktop/configuration.nix
        module
        {
          # As an autostart unit without an order: its enablement would make the
          # target wait for it.
          desktop.sessionLock.waitingUnits = [ "waiting.service" ];
          users.users.fixture.home.systemd.user.services.waiting = {
            Service.ExecStart = "/run/current-system/sw/bin/sleep infinity";
            Install.WantedBy = [ "graphical-session.target" ];
          };
        }
      ];
    };
  # An own look that names a PAM service which refuses each password.
  ownLook =
    (desktop { desktop.sessionLock.configFile = ../../../checks/fixtures/hyprlock.conf; })
    .lib.configuration;
  # The answer of a systemctl that hangs, with a child that keeps the output open.
  hangingSystemctl = pkgs.writeShellScriptBin "systemctl" ''
    ${pkgs.coreutils}/bin/sleep 600 &
    exec ${pkgs.coreutils}/bin/sleep 600
  '';
  hangingNmcli = pkgs.writeShellScriptBin "nmcli" "exec ${pkgs.coreutils}/bin/sleep 600";
  # Runs a command in the fixture's session, with its Wayland and D-Bus environment.
  session = pkgs.writeShellScript "in-session" ''
    export XDG_RUNTIME_DIR=/run/user/$(id -u)
    export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
    while IFS= read -r line; do
      case "$line" in
        WAYLAND_DISPLAY=* | HYPRLAND_INSTANCE_SIGNATURE=* | XDG_CURRENT_DESKTOP=*) export "$line" ;;
      esac
    done < <(systemctl --user show-environment)
    exec "$@"
  '';
  helpers = ''
    import json
    import re
    import time


    def in_session(command):
        return f"su - fixture -c '${session} {command}'"


    def user(command):
        return machine.succeed(in_session(command))


    def terminals():
        return [c for c in json.loads(user("hyprctl -j clients")) if "ghostty" in c["class"]]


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


    def unlock():
        machine.send_chars("synthetic\n")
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
  test =
    name: module: testScript:
    pkgs.testers.runNixOSTest {
      inherit name;
      node.pkgsReadOnly = false;
      nodes.machine = {
        imports = [ (desktop module).nixosModules.default ];
        users.users.fixture.initialPassword = "synthetic";
        # The test VM turns timesyncd off; Forma's timesyncd settings need it.
        services.timesyncd.enable = lib.mkForce true;
        # The test VM boots its kernel directly; it has no boot loader to install.
        boot.loader.grub.enable = lib.mkForce false;
        environment.systemPackages = [ pkgs.libsecret ];
        virtualisation.memorySize = 4096;
        virtualisation.cores = 4;
        virtualisation.diskSize = 4096;
        # The default VGA has no KMS driver that Hyprland can use.
        virtualisation.qemu.options = [ "-vga none -device virtio-gpu-pci" ];
      };
      testScript = helpers + testScript;
    };
in
{
  start = test "nixos-session-lock" { } ''
    machine.wait_for_unit("multi-user.target")

    with subtest("the session starts locked"):
        wait_for_lock()
        machine.screenshot("locked-at-start")

    with subtest("the locker knows when the user types, and when not"):
        typing = "ls /run/user/$(id -u fixture)/session-lock-*.typing"
        machine.wait_until_fails(typing, timeout=10)
        # The state lasts 0.6 seconds, so a slow machine can miss one key.
        for _ in range(10):
            machine.send_key("a")
            if machine.execute(typing)[0] == 0:
                break
        else:
            raise AssertionError("no key counted as input")
        machine.wait_until_fails(typing, timeout=10)
        machine.send_key("esc")

    with subtest("only the password opens the session"):
        assert_locked()
        machine.send_chars("wrong\n")
        machine.sleep(5)
        machine.screenshot("wrong-password")
        assert_locked()
        unlock()
        # The package of nixpkgs, which `keyring` replaces, creates the keyring.
        machine.wait_until_succeeds("test -s /home/fixture/.local/share/keyrings/login.keyring", timeout=10)
        # A binding that the lock only held back would open its terminal now.
        machine.sleep(5)
        assert terminals() == [], terminals()
        open_terminal()
        machine.wait_until_succeeds(in_session("hyprctl -j clients") + " | grep -q ghostty", timeout=60)

    with subtest("the lock takes the colors of the Noctalia theme, and its own without them"):
        machine.wait_until_succeeds(f"test $(wc -l <{THEME}) -eq 6", timeout=60)
        for change, expected in (
            (f"sed -i 's/^background .*/background 102030/' {THEME}", "16 32 48"),
            (f"sed -i 's/^accent .*/accent $(id)/' {THEME}", OWN_COLOR),
            (f"rm {THEME}", OWN_COLOR),
        ):
            machine.succeed(change)
            machine.succeed(in_session("systemd-run --user --quiet --collect /etc/nix-config/session-lock"))
            wait_for_lock(expected)
            unlock()

    with subtest("the notices name each cause, and end with it"):
        notices = "/etc/nix-config/session-lock --status notices"
        machine.wait_until_succeeds(f"test -z \"$({in_session(notices)})\"", timeout=60)
        machine.fail("systemd-run --quiet --wait --unit=broken false")
        machine.wait_until_succeeds(in_session(notices) + " | grep -q '1 service failed'", timeout=10)
        machine.succeed("nmcli networking off")
        machine.wait_until_succeeds(in_session(notices) + " | grep 'No network' | grep -q '1 service failed'", timeout=10)
        # A slow command hides only its own notice.
        slow = "env PATH=${hangingNmcli}/bin:/run/current-system/sw/bin"
        machine.wait_until_succeeds(in_session(f"{slow} {notices}") + " | grep -q '1 service failed'", timeout=10)
        machine.succeed("nmcli networking on; systemctl reset-failed broken")
        machine.wait_until_succeeds(f"test -z \"$({in_session(notices)})\"", timeout=60)

    with subtest("a systemctl that hangs stops neither the line nor the unlock"):
        hang = "env PATH=${hangingSystemctl}/bin:/run/current-system/sw/bin"
        output = machine.succeed("timeout 5 " + in_session(f"{hang} timeout 1 /etc/nix-config/session-lock --status notices") + " | cat")
        assert output.strip() == "", output
        for _ in range(2):
            machine.succeed(in_session("systemd-run --user --quiet --collect --setenv=PATH=${hangingSystemctl}/bin:/run/current-system/sw/bin /etc/nix-config/session-lock"))
            wait_for_lock()
            unlock()

  '';
  # Without the patch, the daemon sometimes aborts on a read of this test.
  keyring = test "nixos-session-keyring" { services.gnomeKeyring.patch = true; } ''
    SECRETS = "org.freedesktop.secrets /org/freedesktop/secrets"
    LOGIN = "/org/freedesktop/secrets/collection/login"


    def assert_open():
        alias = user(f"busctl --user call {SECRETS} org.freedesktop.Secret.Service ReadAlias s default")
        assert LOGIN in alias, alias
        # The first question starts the service, which then adds its collections.
        locked = f"busctl --user get-property org.freedesktop.secrets {LOGIN} org.freedesktop.Secret.Collection Locked"
        machine.wait_until_succeeds(in_session(locked) + " | grep -qx 'b false'", timeout=15)


    def state(unit):
        return machine.execute(in_session(f"systemctl --user is-active {unit}"))[1].strip()


    machine.wait_for_unit("multi-user.target")

    with subtest("a wrong password creates no keyring, and only listed units wait"):
        wait_for_lock()
        machine.send_chars("wrong\n")
        machine.sleep(5)
        machine.succeed("test -z \"$(find /home/fixture/.local/share/keyrings -type f 2>/dev/null)\"")
        assert state("graphical-session.target") == "active"
        assert state("waiting.service") == "activating"

    with subtest("the login password creates and opens the keyring, then the units start"):
        # The locker must fail once without a start of the units.
        kill_until_new_lock(LOCKER)
        assert state("waiting.service") == "activating"
        unlock()
        machine.wait_until_succeeds(in_session("systemctl --user is-active waiting.service"), timeout=10)
        assert_open()
        machine.succeed("""su - fixture -c '${session} sh -c "printf synthetic | secret-tool store --label=test test one"'""")

    with subtest("the keyring follows a new login password, also after a restart"):
        machine.succeed("su - fixture -c 'printf \"synthetic\\nother-Synthetic-7\\nother-Synthetic-7\\n\" | ${session} passwd'")
        machine.shutdown()
        machine.start()
        machine.wait_for_unit("multi-user.target")
        wait_for_lock()
        machine.send_chars("other-Synthetic-7\n")
        machine.wait_until_fails(f"pgrep -u fixture -f '{LOCKER}'", timeout=30)
        assert_open()
        assert user("secret-tool lookup test one") == "synthetic"
  '';
  recovery = test "nixos-session-recovery" { } ''
    machine.wait_for_unit("multi-user.target")
    wait_for_lock()
    unlock()

    with subtest("a new session and a new compositor are locked"):
        # An old login profile that still starts UWSM must not open the session.
        machine.succeed("""su - fixture -c 'printf "if uwsm check may-start; then exec uwsm start hyprland.desktop; fi\\n" >.zprofile'""")
        machine.execute(in_session("uwsm stop"))
        wait_for_lock()
        assert_locked()
        kill_until_new_lock("bin/Hyprland --watchdog-fd")
        assert_locked()

    with subtest("a killed locker comes back, also without the setting of the bundled configuration"):
        user('hyprctl eval "hl.config({ misc = { allow_session_lock_restore = false } })"')
        kill_until_new_lock(LOCKER)
        assert_locked()

    with subtest("a locker that cannot start leaves the session locked until the repair"):
        machine.succeed("mv /etc/nix-config/hyprlock.conf /root/hyprlock.conf")
        machine.succeed(f"pkill -KILL -u fixture -f '{LOCKER}'")
        machine.wait_until_succeeds("test $(journalctl -b -t session-lock | grep -c 'hyprlock ended with status 1; trying again') -ge 3", timeout=30)
        open_terminal()
        machine.sleep(3)
        assert terminals() == [], terminals()
        user("systemctl --user is-active wayland-wm@hyprland.desktop.service")
        # An own look must not change the PAM service.
        machine.copy_from_host("${
          ownLook.environment.etc."nix-config/hyprlock-look.conf".sourcePath
        }", "/etc/nix-config/hyprlock-look.conf")
        machine.copy_from_host("${
          pkgs.writeText "hyprlock.conf" ownLook.environment.etc."nix-config/hyprlock.conf".text
        }", "/etc/nix-config/hyprlock.conf")
        wait_for_lock("32 48 64")
        machine.screenshot("own-look")
        unlock()
        machine.succeed("mv /root/hyprlock.conf /etc/nix-config/hyprlock.conf")

    with subtest("the skip file opens one session, which shows a notice"):
        machine.succeed("su - fixture -c 'mkdir -p .local/state/nix-config; touch .local/state/nix-config/session-lock-skip'")
        machine.execute(in_session("uwsm stop"))
        # The timer logs the first line, and the program the second one.
        machine.wait_until_succeeds("test $(journalctl -b | grep -c 'Started .*notify-send') -eq 2", timeout=90)
        machine.sleep(3)
        machine.screenshot("skip-notice")
        # notify-send fails without a program that shows notifications.
        assert "notify-send" not in user("systemctl --user list-units --failed")
        assert count(LOCKER) == 0
        open_terminal()
        machine.wait_until_succeeds(in_session("hyprctl -j clients") + " | grep -q ghostty", timeout=60)

    with subtest("tty1 gives no shell while the compositor cannot start"):
        machine.succeed("su - fixture -c 'mkdir -p .local/share/wayland-sessions'")
        machine.succeed("su - fixture -c 'printf \"[Desktop Entry]\\nName=Broken\\nType=Application\\nExec=/run/current-system/sw/bin/false\\n\" >.local/share/wayland-sessions/hyprland.desktop'")
        machine.execute(in_session("uwsm stop"))
        restarts = int(machine.succeed("systemctl show getty@tty1 -P NRestarts"))
        machine.wait_until_succeeds(f"test $(systemctl show getty@tty1 -P NRestarts) -ge {restarts + 3}", timeout=120)
        for _ in range(5):
            shells = machine.execute("ps -t tty1 -o args= | grep -E '^-|zsh( -l)?$'")[1]
            assert shells == "", shells
            machine.sleep(1)
  '';
  idle = test "nixos-session-idle" { desktop.sessionLock.idleTimeout = 8; } ''
    machine.wait_for_unit("multi-user.target")

    with subtest("an idle time under the lock adds no second locker"):
        wait_for_lock()
        machine.sleep(12)
        user("systemctl --user is-active hypridle.service")
        assert_locked()
        unlock()

    with subtest("an idle session locks"):
        wait_for_lock()
        machine.screenshot("locked-after-idle")
        assert_locked()
        unlock()
  '';
}
