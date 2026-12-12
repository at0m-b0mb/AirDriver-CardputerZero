#!/bin/bash
# The panel's run flow, driven through the simulator with replayed keys and
# checked on the panel's own state line. These are the properties a unit test
# of one function cannot see: what is on screen when a key lands.
#
# Needs the simulator build (see README, Build). Nothing is installed: the
# simulator's bridge is the demo.
set -uo pipefail
cd "$(dirname "$0")/.."
BIN=./build/darwin-arm64/Debug/airdriver-cz
[ -x "$BIN" ] || BIN=./build/linux-x86-64/Debug/airdriver-cz
[ -x "$BIN" ] || { echo "no simulator build: configure it first (see README, Build)"; exit 1; }
SLOW="$PWD/tests/slow_bridge.py"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
fail=0

# run <name> <keys> [env...]: every "state:" line the run logged, one per line.
run() {
  local name="$1" keys="$2"; shift 2
  env "$@" XDG_CONFIG_HOME="$TMP/config" AIRDRIVER_CZ_THEME=light AIRDRIVER_CZ_PAGE=adapters \
      AIRDRIVER_CZ_KEYS="$keys" AIRDRIVER_CZ_SHOT=500 AIRDRIVER_CZ_SHOT_PATH="$TMP/$name.png" \
      timeout 60 "$BIN" 2>&1 | sed -n 's/.*state: //p'
}
# expect <what> <line> <words...>: the line must contain every word.
expect() {
  local what="$1" line="$2"; shift 2
  for w in "$@"; do
    case " $line " in
      *" $w "*) ;;
      *) echo "FAIL $what: wanted '$w' in: ${line:-<nothing>}"; fail=1; return ;;
    esac
  done
  echo "ok   $what"
}

# 1. Install, Esc, Build, quickly. The install plan's answer arrives while
#    "Build plan" is loading. It must not be shown under that title, where Y
#    would have run a build nobody had read.
out="$(run stale 'down,enter,i,!esc,!b,!wait,!dump' AIRDRIVER_CZ_BRIDGE="$SLOW")"
expect "a plan for another question is not shown" "$(sed -n 1p <<<"$out")" flow=loading run=build
expect "the build plan is the one reviewed"       "$(sed -n 2p <<<"$out")" flow=review run=build plan=apt

# 2. Y the instant the plan arrives, before it can have been read: ignored.
out="$(run early 'enter,i,~y' )"
expect "a Y aimed at the screen before does not run the plan" "$out" flow=review run=install stopping=0

# 3. Y once the plan has been on screen runs it, to the end.
out="$(run runs 'enter,i,y,wait,wait,wait,wait')"
expect "a reviewed plan runs to its result" "$out" flow=result run=install end=ok

# 4. Esc then Y during a run stops it, and the result says stopped.
out="$(run stop 'enter,i,y,!esc,!y,wait,wait')"
expect "a stopped run ends as stopped" "$out" flow=result stopping=1 end=stopped

# 4b. Every step ran and the adapter still has no interface: that is not "ok".
out="$(run unproven 'enter,i,y,wait,wait,wait,wait' AIRDRIVER_CZ_BRIDGE="$PWD/tests/unproven_bridge.py")"
expect "a run that leaves the adapter not working does not say Done" "$out" flow=result run=install end=unproven

# 4c. Undo: from the Device page, U opens the list of what AirDriver added,
# and Y runs it; with nothing added there is nothing to run.
out="$(run undo 'tab,tab,u,y,wait,wait,wait,wait')"
expect "undo is reviewed and runs to its result" "$out" page=device flow=result run=restore plan=restore end=ok
out="$(run undo-none 'tab,tab,u,y,wait' AIRDRIVER_CZ_DEMO_ADDED=none)"
expect "with nothing added, Y on the undo does nothing" "$out" page=device flow=review run=restore

# 5. The USB-SW slider on USB: the port is off, nothing is listed, and the
#    keys that act on an adapter have nothing to act on.
out="$(run portoff 'enter,i,b,t' AIRDRIVER_CZ_DEMO_PORT=off)"
expect "with the USB-A port off the switch page is all there is" "$out" page=adapters flow=none adapters=0 port=off

# 6. The slider on HUB with nothing plugged in is the ordinary empty page.
out="$(run empty 'enter,i' AIRDRIVER_CZ_DEMO_PORT=empty)"
expect "an empty live port is not the switch page" "$out" page=adapters flow=none adapters=0 port=on

[ $fail -eq 0 ] && echo "flows: all passed" || echo "flows: FAILURES"
exit $fail
