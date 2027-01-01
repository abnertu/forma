# The session lock on Arch: a VM with the packages of Arch boots the files that
# Forma deploys, and the NixOS test driver types into the real hyprlock.
# scripts/arch_lock.py builds the disk and starts the driver.
{
  lib,
  pkgs,
  # The fixture machine on Arch.
  configuration,
}:
let
  etc = lib.listToAttrs (map (entry: lib.nameValuePair entry.name entry) configuration.arch.etc);
  # A name that the configuration no longer holds stops the evaluation.
  files = map (name: etc.${name}) [
    "nix-config/hyprlock.conf"
    "nix-config/session-lock"
    "nix-config/session-start"
    "pam.d/nix-config-session-lock"
    "systemd/system/getty@tty1.service.d/overrides.conf"
  ];
  session = "/usr/local/bin/in-session";
  # The guest side of the test driver, as test-instrumentation.nix of NixOS has it.
  backdoor = pkgs.writeText "backdoor.service" ''
    [Unit]
    Requires=dev-hvc0.device dev-ttyS0.device
    After=dev-hvc0.device dev-ttyS0.device

    [Service]
    Environment=HOME=/root PAGER= USER=root
    ExecStart=/usr/bin/bash -c 'exec </dev/hvc0 >/dev/hvc0 2>/dev/ttyS0; stty -F /dev/hvc0 raw -echo; echo "Spawning backdoor root shell..."; PS1= exec bash --norc /dev/hvc0'
    KillSignal=SIGHUP

    [Install]
    WantedBy=multi-user.target
  '';
  containerfile = pkgs.writeText "Containerfile" ''
    ARG IMAGE
    FROM $IMAGE
    ARG MIRRORLIST
    RUN printf '%s' "$MIRRORLIST" >/etc/pacman.d/mirrorlist
    # Its configuration must exist before the kernel package builds the initramfs.
    RUN pacman -Syu --noconfirm --needed mkinitcpio && \
      printf '%s\n' 'MODULES=(virtio_pci virtio_blk ext4)' 'HOOKS=(base systemd modconf block)' >/etc/mkinitcpio.conf
    # The archive can stall. The second try keeps the finished downloads.
    RUN install() { pacman -S --noconfirm --needed e2fsprogs foot gnome-keyring grim hyprland hyprlock linux python ttf-dejavu uwsm; }; \
      install || install && pacman -Scc --noconfirm
    RUN useradd --create-home --uid 1000 fixture && \
      echo fixture:synthetic | chpasswd
    COPY --chmod=0755 in-session ${session}
    COPY --chmod=0644 backdoor.service /etc/systemd/system/
    RUN systemctl enable backdoor.service getty@tty1.service && \
      systemctl set-default multi-user.target
    COPY --chown=fixture:fixture hyprland.lua /home/fixture/.config/hypr/
    ${lib.concatMapStrings (entry: ''
      COPY --chmod=${entry.mode} etc/${entry.name} ${entry.path}
    '') files}
  '';
  start = pkgs.writeShellScript "run-machine-vm" ''
    exec ${pkgs.qemu_test}/bin/qemu-system-x86_64 \
      -name machine -accel kvm -cpu host -smp 4 -m 3072 -nic none \
      -vga none -device virtio-gpu-pci -device virtio-keyboard-pci \
      -drive file="$ARCH_LOCK/disk.img",if=virtio,format=raw,snapshot=on \
      -kernel "$ARCH_LOCK/vmlinuz-linux" -initrd "$ARCH_LOCK/initramfs-linux.img" \
      -append 'root=/dev/vda rw systemd.firstboot=off systemd.getty_auto=no console=ttyS0 console=tty0' \
      "$@"
  '';
  shared = import ../../../modules/session-lock/tests/vm.nix;
  helpers = shared.helpers {
    inherit session;
    terminal = "foot";
  };
  script = pkgs.writeText "arch-lock-test.py" (
    helpers
    + ''

      KEYRING = "test -s /home/fixture/.local/share/keyrings/login.keyring"

      with subtest("the machine has the programs of Arch"):
          # The command fails and names each package that is missing.
          machine.log(machine.succeed("pacman -Q hyprland hyprlock linux pam python"))

      with subtest("the first session is locked, and a key binding opens nothing"):
          wait_for_lock()
          assert_locked()

      with subtest("a wrong password leaves the same locker"):
          locker = machine.succeed(f"pgrep -u fixture -f '{LOCKER}'")
          machine.send_chars("wrong\n")
          refused = "journalctl -b | grep -q 'nix-config-session-lock:auth): authentication failure'"
          machine.wait_until_succeeds(refused, timeout=30)
          assert_locked()
          assert machine.succeed(f"pgrep -u fixture -f '{LOCKER}'") == locker
          machine.fail(KEYRING)

      with subtest("a killed locker leaves the session locked, and a new one comes"):
          kill_until_new_lock(LOCKER)
          assert_locked()

      with subtest("the right password opens the session and creates the keyring"):
          unlock()
          machine.wait_until_succeeds(KEYRING, timeout=10)
          # Without this, a broken binding would pass the subtests above.
          open_terminal()
          machine.wait_until_succeeds(in_session("hyprctl -j clients") + " | grep -q foot", timeout=60)
    ''
  );
in
pkgs.linkFarm "forma-arch-lock" {
  context = pkgs.runCommand "forma-arch-lock-context" { } ''
    mkdir "$out"
    cp ${containerfile} "$out/Containerfile"
    cp ${backdoor} "$out/backdoor.service"
    cp ${pkgs.writeText "in-session" "#!/usr/bin/bash\n${shared.inSession}"} "$out/in-session"
    cp ${pkgs.writeText "hyprland.lua" ''
      hl.bind("SUPER + RETURN", hl.dsp.exec_raw("foot"))
    ''} "$out/hyprland.lua"
    ${lib.concatMapStrings (entry: ''
      install -D -m 0644 ${pkgs.writeText "file" entry.text} "$out/etc/${entry.name}"
    '') files}
  '';
  driver = pkgs.nixos-test-driver;
  "driver.json" = pkgs.writeText "driver.json" (
    builtins.toJSON {
      vms.machine = {
        name = "machine";
        start_script = start;
      };
      containers = { };
      vlans = [ ];
      # Seconds. The test takes less than one minute.
      global_timeout = 300;
      enable_ssh_backdoor = false;
      test_script = script;
    }
  );
}
