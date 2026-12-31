# The host side of the WinBoat guest, for each account.
{
  lib,
  pkgs,
  formaConfig,
  ...
}:
{
  # The container of the guest mounts this link (overlay.nix).
  home.file = lib.mkIf formaConfig.programs.winboat.enable {
    ${pkgs.winboat.dockurAnswerTarget}.source = "${pkgs.winboat}/share/winboat/dockur-answer.sh";
  };

  # The guest writes its report here through the shared home. Without the
  # directory, the Samba server of the guest creates one that each host account
  # can write. The guest does not know XDG_STATE_HOME. A parent that exists
  # keeps its mode, because other features use it.
  home.activation.createWinboatReportDirectory = lib.mkIf formaConfig.programs.winboat.enable (
    lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      reports=$HOME/.local/state/nix-config/winboat
      # `install` would follow a symlink and change the mode of its target.
      if [ -L "$reports" ] || { [ -e "$reports" ] && [ ! -d "$reports" ]; }; then
        echo "forma: $reports must be a directory; remove it" >&2
        exit 1
      fi
      run mkdir -p -m 0700 "''${reports%/*}"
      run install -d -m 0700 "$reports"
    ''
  );
}
