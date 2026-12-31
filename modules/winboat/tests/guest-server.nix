# What the guest server test installs on Windows: `patched` is the OEM directory
# that Forma gives a new guest, `upstream` the one of an unpatched WinBoat.
{ inputs, pkgs }:
let
  inherit ((import ../overlay.nix { inherit inputs; } pkgs pkgs)) winboat;
in
pkgs.runCommand "winboat-guest-server-fixture" { } ''
  mkdir "$out"
  cp -r ${winboat}/share/winboat/resources/guest_server "$out/patched"
  cp -r ${winboat.src}/guest_server "$out/upstream"
  chmod u+w "$out/upstream"
  cp ${pkgs.lib.getExe winboat.upstream.guest-server} "$out/upstream/winboat_guest_server.exe"
  echo ${winboat.version} > "$out/version"
''
