# The password of the GRUB menu. The boot loader installer of NixOS reads the
# hash file, so the hash never enters the store.
{ checked }:
{
  config,
  lib,
  pkgs,
  ...
}:
let
  inherit (checked.boot.grub) password;
  loader = config.boot.loader.grub;
in
lib.mkIf (password.hashFile != null) {
  boot.loader.grub = {
    users.${password.user}.hashedPasswordFile = password.hashFile;
    # The installer runs this directly before it writes grub.cfg.tmp, which it
    # then renames. It keeps the mode of an existing file, and its own would be
    # readable by all users. It ignores a failure here, so a refusal ends the
    # installer, the parent of this shell, and the last menu stays.
    extraPrepareConfig = lib.mkAfter ''
      (
        PATH=${lib.makeBinPath [ pkgs.coreutils ]}
        menu=@bootPath@/grub/grub.cfg.tmp
        refuse() {
          echo "boot.grub.password: $1" >&2
          rm -f "$menu"
          kill "$PPID"
          exit 1
        }
        rm -f "$menu"
        case "$(stat -c %u:%a:%F ${lib.escapeShellArg password.hashFile})" in
          "0:600:regular file" | "0:400:regular file") ;;
          *) refuse "the hash file must be a regular file of root with mode 0600 or 0400" ;;
        esac
        install -m 600 /dev/null "$menu" || refuse "the menu cannot be created"
        case "$(stat -c %a "$menu")" in
          ?00) ;;
          *) refuse "the boot file system cannot keep the menu private; mount it with fmask=0077 and dmask=0077" ;;
        esac
      )
    '';
  };
  assertions = [
    {
      assertion = loader.enable;
      message = "boot.grub.password needs GRUB; set boot.loader.grub.enable, or remove the option";
    }
    {
      assertion =
        loader.default == "0"
        && !loader.extraEntriesBeforeNixOS
        && loader.entryOptions != null
        && lib.hasInfix "--unrestricted" loader.entryOptions;
      message = "boot.grub.password needs the first NixOS entry as the unrestricted default; the machine would wait for the password at boot";
    }
  ];
}
