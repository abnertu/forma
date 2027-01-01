# The session lock on Arch: a VM with the packages of Arch boots the files that
# Forma deploys, and the NixOS test driver types into the real hyprlock.
# scripts/arch_lock.py builds the disk and starts the driver. One VM has
# gnome-keyring, and one has Cifra.
{
  lib,
  pkgs,
  # The fixture machine on Arch.
  machine,
  # The same one with the package `fixture` of Cifra.
  cifraMachine,
}:
let
  # A name that the configuration no longer holds stops the evaluation.
  filesOf =
    from: names:
    let
      etc = lib.listToAttrs (
        map (entry: lib.nameValuePair entry.name entry) from.lib.configuration.arch.etc
      );
    in
    map (name: etc.${name}) (
      [
        "nix-config/hyprlock.conf"
        "nix-config/session-lock"
        "nix-config/session-start"
        "pam.d/nix-config-session-lock"
        "systemd/system/getty@tty1.service.d/overrides.conf"
      ]
      ++ names
    );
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
  containerfile =
    files: last:
    pkgs.writeText "Containerfile" ''
      ARG IMAGE
      FROM $IMAGE
      ARG MIRRORLIST
      RUN printf '%s' "$MIRRORLIST" >/etc/pacman.d/mirrorlist
      # Its configuration must exist before the kernel package builds the initramfs.
      RUN pacman -Syu --noconfirm --needed mkinitcpio && \
        printf '%s\n' 'MODULES=(virtio_pci virtio_blk ext4)' 'HOOKS=(base systemd modconf block)' >/etc/mkinitcpio.conf
      # The archive can stall. The second try keeps the finished downloads.
      RUN install() { pacman -S --noconfirm --needed e2fsprogs foot gnome-keyring grim hyprland hyprlock libsecret linux python ttf-dejavu uwsm; }; \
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
      ${last}
    '';
  # The links of Cifra in the home generation, and the command that it brings.
  cifraHome =
    let
      home = cifraMachine.homeConfigurations."fixture@fixture".config;
      links = lib.filter (
        file:
        lib.any (part: lib.hasInfix part file.target) [
          "cifra"
          "dbus-1"
          "gnome-keyring"
        ]
      ) (lib.attrValues home.home.file);
    in
    pkgs.writeText "cifra-home.sh" (
      "set -eu\ncd /home/fixture\n"
      + lib.concatMapStrings (file: ''
        mkdir -p "$(dirname '${file.target}')"
        ln -s '${file.source}' '${file.target}'
      '') links
    );
  cifraPackage = cifraMachine.lib.configuration.services.cifra.package;
  # The links and the PAM lines name files in the store of the host.
  cifraSetup = ''
    RUN echo 'nix-store /nix/store 9p trans=virtio,version=9p2000.L,msize=131072,cache=loose,ro 0 0' >/etc/fstab
    RUN ln -s ${cifraPackage}/bin/cifra /usr/local/bin/cifra
    COPY cifra-home.sh /root/
    RUN runuser -u fixture -- bash </root/cifra-home.sh
  '';
  # The changes go to a file in the directory of the driver, so they outlive a
  # restart.
  start = pkgs.writeShellScript "run-machine-vm" ''
    set -eu
    test -e machine.qcow2 ||
      ${pkgs.qemu_test}/bin/qemu-img create -q -f qcow2 -b "$ARCH_LOCK/disk.img" -F raw machine.qcow2
    exec ${pkgs.qemu_test}/bin/qemu-system-x86_64 \
      -name machine -accel kvm -cpu host -smp 4 -m 3072 -nic none \
      -vga none -device virtio-gpu-pci -device virtio-keyboard-pci \
      -drive file=machine.qcow2,if=virtio,format=qcow2 \
      -virtfs local,path=/nix/store,security_model=none,mount_tag=nix-store,readonly=on \
      -kernel "$ARCH_LOCK/vmlinuz-linux" -initrd "$ARCH_LOCK/initramfs-linux.img" \
      -append 'root=/dev/vda rw systemd.firstboot=off systemd.getty_auto=no console=ttyS0 console=tty0' \
      "$@"
  '';
  shared = import ../../../modules/session-lock/tests/vm.nix;
  helpers = shared.helpers {
    inherit session;
    terminal = "foot";
  };
  # The command fails and names each package that is missing.
  versions = ''

    machine.log(machine.succeed("pacman -Q gnome-keyring hyprland hyprlock linux pam python"))
  '';
  keyringScript =
    helpers
    + versions
    + ''

      KEYRING = "test -s /home/fixture/.local/share/keyrings/login.keyring"

      with subtest("the first session is locked, and a key binding opens nothing"):
          wait_for_lock()
          assert_locked()

      with subtest("a wrong password leaves the same locker"):
          locker = machine.succeed(f"pgrep -u fixture -f '{LOCKER}'")
          machine.send_chars("wrong\n")
          wait_for_refusal()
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
    '';
  cifraScript =
    helpers
    + versions
    + import ../../../modules/cifra/tests/vm.nix
    + ''


      def check_provider():
          """The package gnome-keyring is installed, and nothing starts its daemon."""
          ping = "busctl --user call {} / org.freedesktop.DBus.Peer Ping"
          user(ping.format("org.freedesktop.secrets"))
          for name in ("org.gnome.keyring", "org.freedesktop.impl.portal.Secret"):
              machine.fail(in_session(ping.format(name)))
          bus = "org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus"
          owner = user(f"busctl --user call {bus} GetConnectionUnixProcessID s org.freedesktop.secrets")
          program = machine.succeed(f"ps -o comm= -p {owner.split()[-1]}").strip()
          assert program == "cifrad", program
          machine.fail("pgrep -f '[g]nome-keyring-daemon'")
          state = machine.execute(in_session("systemctl --user is-enabled gnome-keyring-daemon.socket"))[1]
          assert state.strip() == "masked", state


      with subtest("no client starts gnome-keyring before the unlock"):
          wait_for_lock()
          check_provider()

      check_cifra()

      with subtest("no client starts gnome-keyring after the unlock"):
          check_provider()
    '';
  contextOf =
    {
      files,
      last ? "",
      copies ? "",
    }:
    pkgs.runCommand "forma-arch-lock-context" { } ''
      mkdir "$out"
      cp ${containerfile files last} "$out/Containerfile"
      cp ${backdoor} "$out/backdoor.service"
      cp ${pkgs.writeText "in-session" "#!/usr/bin/bash\n${shared.inSession}"} "$out/in-session"
      cp ${pkgs.writeText "hyprland.lua" ''
        hl.bind("SUPER + RETURN", hl.dsp.exec_raw("foot"))
      ''} "$out/hyprland.lua"
      ${lib.concatMapStrings (entry: ''
        install -D -m 0644 ${pkgs.writeText "file" entry.text} "$out/etc/${entry.name}"
      '') files}
      ${copies}
    '';
  driverOf =
    script:
    pkgs.writeText "driver.json" (
      builtins.toJSON {
        vms.machine = {
          name = "machine";
          start_script = start;
        };
        containers = { };
        vlans = [ ];
        # Less than the limit of arch_lock.py, so that the driver stops QEMU itself.
        global_timeout = 500;
        enable_ssh_backdoor = false;
        test_script = pkgs.writeText "arch-lock-test.py" script;
      }
    );
in
pkgs.linkFarm "forma-arch-lock" {
  driver = pkgs.nixos-test-driver;
  "gnome-keyring/context" = contextOf { files = filesOf machine [ ]; };
  "gnome-keyring/driver.json" = driverOf keyringScript;
  "cifra/context" = contextOf {
    files = filesOf cifraMachine [ "pam.d/passwd" ];
    last = cifraSetup;
    copies = ''cp ${cifraHome} "$out/cifra-home.sh"'';
  };
  "cifra/driver.json" = driverOf cifraScript;
}
