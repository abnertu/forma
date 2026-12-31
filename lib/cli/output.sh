# shellcheck shell=bash
# The Just recipes source this file. The deployment wrappers and home-switch
# hold a copy of its text.

# Whether file descriptor $1 takes styles and progress bars, by the rule of
# host_engine.output.decorated. Verbose output, with $2 set to 1, stays plain.
decorated() {
  [[ -t $1 && ${TERM:-dumb} != dumb && ! -v NO_COLOR && -z ${CI:-} && ${2:-0} == 0 ]]
}

# Print the heading $1 on stderr, in the style of the CLI. A program that
# takes --verbose sets verbose_seen.
heading() {
  local style='' reset=''
  if decorated 2 "${verbose_seen:-0}"; then
    style=$'\e[1;36m' reset=$'\e[0m'
  fi
  printf '\n%s%s%s\n' "$style" "$1" "$reset" >&2
}
