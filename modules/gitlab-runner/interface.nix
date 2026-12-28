# Keep the existing declaration boundary: the first instance's directory.
{ lib, configFiles }:
let
  fail = reason: throw "invalid Runner configuration: ${reason}";
  root = builtins.dirOf (builtins.head configFiles);
  prefix = "${toString root}/";
  relative = file: lib.removePrefix prefix (toString file);
  contained = lib.all (file: lib.hasPrefix prefix (toString file)) configFiles;
in
if configFiles == [ ] then
  fail "select at least one instance"
else if !contained then
  fail "instance files must stay under the first instance's directory"
else
  {
    inherit root;
    configFiles = map relative configFiles;
  }
