# The drop-ins that the native generator sources after the distribution's defaults.
{
  lib,
  parameters ? [ ],
  # The checked boot.grub.password; a null hash file declares no password.
  password ? {
    user = "root";
    hashFile = null;
  },
}:
let
  dropin = name: text: {
    inherit name text;
    path = "/etc/${name}";
    source = null;
    target = null;
    mode = "0644";
    group = "root";
    adopt = false;
    replaces = [ ];
    unit = null;
    dropin = false;
    restartIfChanged = true;
  };
  kernelParams = dropin "default/grub.d/zz-nix-config-kernel-params.cfg" (
    lib.concatMapStrings (argument: ''
      case " ''${GRUB_CMDLINE_LINUX-} ''${GRUB_CMDLINE_LINUX_DEFAULT-} " in
        *[[:space:]]${lib.escapeShellArg argument}[[:space:]]*) ;;
        *) GRUB_CMDLINE_LINUX_DEFAULT="''${GRUB_CMDLINE_LINUX_DEFAULT:+$GRUB_CMDLINE_LINUX_DEFAULT }${argument}" ;;
      esac
    '') parameters
  );
  # Each `exit` ends grub-mkconfig before it writes, so the last menu stays.
  passwordPolicy = dropin "default/grub.d/zz-nix-config-password.cfg" ''
    # Normal entries boot without a password. The editor, the command line and
    # recovery entries need the superuser.
    if [ "''${GRUB_DEFAULT-}" = saved ]; then
      echo "GRUB_DEFAULT=saved can select an entry that asks for the password" >&2
      exit 1
    fi
    nix_config_hash=$(cat ${lib.escapeShellArg (toString password.hashFile)})
    case "$nix_config_hash" in
      "" | *[!0-9A-Za-z.]*)
        echo "the GRUB password file does not hold one hash" >&2
        exit 1
        ;;
    esac
    GRUB_USERS="${password.user};0;pbkdf2;$nix_config_hash"
    GRUB_UNRESTRICTED_ACCESS_LEVEL=1
    GRUB_SIMPLE_ACCESS_LEVEL=1
    GRUB_ADVANCED_ACCESS_LEVEL=1
    GRUB_RECOVERY_ACCESS_LEVEL=0
    unset nix_config_hash
  '';
in
{
  entries =
    lib.optional (parameters != [ ]) kernelParams
    ++ lib.optional (password.hashFile != null) passwordPolicy;
  names = [
    kernelParams.name
    passwordPolicy.name
  ];
}
