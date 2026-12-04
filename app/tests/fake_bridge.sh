#!/bin/sh
# Stands in for the bridge in test_proc: echoes stdin's first line back in a
# JSON event, writes CRLF lines the way sudo's pty does, says something on
# stderr, and can be asked to hang until it is stopped.
case "$1" in
  echo)
    IFS= read -r secret
    printf '{"t":"log","s":"got %s chars"}\r\n' "${#secret}"
    printf 'plain line\r\n'
    printf 'to stderr\n' >&2
    printf 'no newline at end'
    exit 3 ;;
  hang)
    trap 'printf "{\"t\":\"end\",\"code\":\"stopped\"}\n"; exit 130' TERM
    printf '{"t":"begin"}\n'
    while :; do sleep 0.05; done ;;
esac
