# The Secret Service of the desktop: gnome-keyring keeps the secrets of the
# applications and of Git. The password that opens the session lock unlocks it.
{
  config,
  lib,
  pkgs,
  ...
}:
let
  baseline = (import ../../lib/baseline.nix lib).value;
  cfg = config.services.gnomeKeyring;
  nixos = config.deployment.platform == "nixos";
  patched = import ./source.nix { inherit pkgs; };
  archPatch = cfg.active && cfg.patch && !nixos;
  version = "${patched.epoch}:${patched.version}-${patched.release}";
  # The PKGBUILD follows Arch's extra/gnome-keyring, with the patched store
  # source in place of the signed Git tag, so the build needs no network or
  # keyring. It leaves out the autostart patch for Cinnamon, and the tests, whose
  # result Arch ignores: they would start daemons in the account of the user.
  pkgbuild = pkgs.runCommand "gnome-keyring-${patched.version}-pkgbuild" { } ''
    mkdir "$out"
    cp ${./gnome-keyring.install} "$out/gnome-keyring.install"
    cp ${../../platforms/arch/files/patched-makepkg.conf} "$out/makepkg.conf"
    cat > "$out/PKGBUILD" <<'EOF'
    pkgname=gnome-keyring
    pkgver=${patched.version}
    pkgrel=${patched.release}
    epoch=${patched.epoch}
    pkgdesc='Stores passwords and encryption keys (nix-config build)'
    arch=('x86_64')
    url='https://gitlab.gnome.org/GNOME/gnome-keyring'
    license=('GPL-2.0-or-later' 'LGPL-2.1-or-later')
    depends=(dconf gcr gcr-4 glib2 glibc libcap-ng libgcc libgcrypt pam systemd-libs)
    makedepends=(docbook-xsl glib2-devel meson p11-kit python)
    provides=(org.freedesktop.secrets)
    groups=(gnome)
    install=gnome-keyring.install
    source=()

    prepare() {
      cp -r --no-preserve=mode,ownership ${patched.source} "$srcdir/$pkgname"
    }

    build() {
      arch-meson "$pkgname" build -D selinux=disabled
      meson compile -C build
    }

    package() {
      meson install -C build --no-rebuild --destdir "$pkgdir"
      printf '%s\n' '${patched.marker}' > nix-config-source
      install -Dm 644 nix-config-source "$pkgdir/usr/share/gnome-keyring/nix-config-source"
    }
    EOF
  '';
  # The PAM module starts the daemon of its own package, so both come from here.
  package = if cfg.patch then patched.package else pkgs.gnome-keyring;
in
{
  options.services.gnomeKeyring = {
    enable = lib.mkEnableOption "gnome-keyring as the Secret Service of the desktop session" // {
      default = true;
    };
    patch = lib.mkEnableOption null // {
      description = "Whether the keyring has the client registration patch of Forma. Without it, the daemon can abort on the first call of an application or of Git. The keyring then stays locked until the next unlock of the session. On Arch, `forma upgrade system` compiles the patched package. It gets a new Arch release after the daily update of Forma.";
    };
    active = lib.mkOption {
      type = lib.types.bool;
      readOnly = true;
      internal = true;
      default = config.desktop.enable && cfg.enable;
      description = "Whether the desktop session has the keyring.";
    };
    pamModule = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      internal = true;
      # The PAM of NixOS searches only its own module directory.
      default = if nixos then "${package}/lib/security/pam_gnome_keyring.so" else "pam_gnome_keyring.so";
      defaultText = lib.literalMD "the PAM module of the platform";
      description = "PAM module that unlocks the keyring.";
    };
  };

  config = lib.mkIf cfg.active {
    # On Arch, the package enables its user socket for all users, and its removal
    # disables it. So Forma declares no unit.
    packageInventory.keyring = {
      enable = true;
      required = [ "gnome-keyring" ];
    };
    # On Arch, `forma upgrade system` builds the patched package.
    packageInventory.keyring-build = {
      enable = archPatch;
      required = [
        "base-devel"
        "docbook-xsl"
        "glib2-devel"
        "meson"
        "p11-kit"
        "python"
      ];
    };
    # No `unit`: a restart of the daemon would lock the keyring of the session.
    # The new build starts with the next session.
    arch.patched = lib.optional archPatch {
      name = "gnome-keyring";
      inherit version;
      inherit (patched) marker;
      pkgbuild = "${pkgbuild}";
      program = "gnome-keyring-daemon";
      option = "services.gnomeKeyring.patch";
    };
    # The keyring takes the new password when the user changes the login password.
    environment.etc."pam.d/passwd" = lib.mkIf (!nixos) {
      adopt = baseline true;
      text = baseline ''
        #%PAM-1.0
        auth		include		system-auth
        account		include		system-auth
        password	include		system-auth
        password	optional	${cfg.pamModule}
      '';
    };
    nixos.modulePackages = [ "gnome-keyring" ];
    # nixpkgs builds the daemon without a user unit. The login service of PAM
    # starts it with the session.
    nixos.modules = [
      {
        nixpkgs.overlays = lib.optional cfg.patch (_final: _prev: { gnome-keyring = package; });
        services.gnome.gnome-keyring.enable = true;
        # It would replace the SSH agent of the user.
        services.gnome.gcr-ssh-agent.enable = false;
        security.pam.services.passwd = {
          enableGnomeKeyring = true;
          # The `sufficient` of nixpkgs ends the stack before the keyring line.
          rules.password.unix.control = lib.mkOverride 90 "requisite";
        };
      }
    ];
  };
}
