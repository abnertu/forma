# The CLI reference: the output of `forma --help`.
{ pkgs, forma }:
pkgs.runCommand "cli.md" { } ''
  {
    printf '# CLI reference\n\n'
    printf 'Generated from `forma --help` by `just docs`. Do not edit it.\n\n'
    printf '```text\n'
    NO_COLOR=1 HOME="$TMPDIR" ${forma}/bin/forma --help
    printf '```\n'
  } > "$out"
''
