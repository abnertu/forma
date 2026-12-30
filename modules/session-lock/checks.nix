# The start entry of the session lock on a pty.
{ pkgs }:
{
  session-start =
    pkgs.runCommand "session-start"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.bash
          pkgs.coreutils
        ];
      }
      ''
        python ${./tests/test_session_start.py} ${./session-start.sh} ${pkgs.bash}/bin/bash
        touch "$out"
      '';
}
