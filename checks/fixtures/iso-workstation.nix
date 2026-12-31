{
  networking.hostname.name = "iso-restore";
  deployment.username = "fixture";
  hardware.initramfs.images = [ "/boot/initramfs-linux.img" ];
  boot.grub.kernelParams = [ "forma_fixture=restored" ];
  # The ISO test writes this file; its reboot must need no password.
  boot.grub.password.hashFile = "/etc/forma-fixture/grub-password";
  networking.hotspot.enable = false;
  # The Build Patched Packages workflow builds the patched package.
  desktop.noctalia.patch = false;
  arch.mirrors = [ "https://geo.mirror.pkgbuild.com/$repo/os/$arch" ];
  programs.sunshine.enable = false;
  environment.etc."forma-iso-fixture".text = "restored native policy\n";
  packages = {
    linux-lts = { };
    nano = { };
  };
  arch.extensions.iso-fixture = {
    label = "iso-fixture";
    adapter = ./iso-prerequisite.py;
    manifest.required = "/var/lib/nix-config/iso-fixture-ready";
  };

  users.users.fixture = {
    description = "Synthetic workstation";
    homeDirectory = "/home/fixture";
    stateVersion = "26.05";
    admin = true;
    home.xdg.configFile."forma-iso-fixture".text = "restored home policy\n";
  };
}
