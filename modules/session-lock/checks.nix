# The start entry of the session lock on a pty.
{ pkgs, pythonTest }:
{
  session-start = pythonTest "session-start" {
    file = ./tests/test_session_start.py;
    packages = [
      pkgs.bash
      pkgs.coreutils
    ];
    inputs = {
      entry = ./session-start.sh;
      bash = "${pkgs.bash}/bin/bash";
    };
  };
}
