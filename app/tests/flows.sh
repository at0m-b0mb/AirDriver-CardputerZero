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

# 7. The stuck USB port. Enter on the adapter is "Bluetooth off", not an
#    install; the plan is reviewed, Y runs it, and the run is the btoff one.
out="$(run stuck 'enter,enter' AIRDRIVER_CZ_DEMO_STUCK=1)"
expect "on a stuck port Enter opens the Bluetooth-off plan" "$out" flow=review run=btoff plan=bt_off fault=6
out="$(run stuck-run 'enter,enter,y,wait,wait,wait,wait' AIRDRIVER_CZ_DEMO_STUCK=1)"
expect "the Bluetooth-off plan runs to its result" "$out" flow=result run=btoff end=ok
out="$(run stuck-keys 'enter,i,b,t' AIRDRIVER_CZ_DEMO_STUCK=1)"
expect "install, build and radio test are not offered on a stuck port" "$out" flow=detail fault=6
# K is the same step by its own key, and without the fault nothing offers it.
out="$(run stuck-k 'enter,k' AIRDRIVER_CZ_DEMO_STUCK=1)"
expect "K opens the Bluetooth-off plan too" "$out" flow=review run=btoff
out="$(run plain-k 'enter,k')"
expect "K does nothing for an adapter with no Bluetooth half" "$out" flow=detail fault=0

# 8. The radio test wants tools this board does not have. I on its review
#    opens the tools install, which runs and comes back to the adapter (not
#    to the Device page), where Enter is the test again.
out="$(run radio-tools 'enter,enter,i' AIRDRIVER_CZ_DEMO_WORKING=1)"
expect "I on the radio test opens the tools install" "$out" page=adapters flow=review run=tools plan=tools
out="$(run radio-tools-run 'enter,enter,i,y,wait,wait,wait,wait,enter' AIRDRIVER_CZ_DEMO_WORKING=1)"
expect "after installing, the panel is back on the adapter" "$out" page=adapters flow=detail run=tools
out="$(run radio-tools-esc 'enter,enter,i,esc' AIRDRIVER_CZ_DEMO_WORKING=1)"
expect "Esc on that install goes back to the adapter" "$out" page=adapters flow=detail
# From the Device page the same install still ends on the Device page.
out="$(run device-tools 'tab,tab,t,y,wait,wait,wait,wait,enter')"
expect "tools installed from the Device page end there" "$out" page=device flow=none run=tools
# I means install tools only on the radio test, never on another plan.
out="$(run build-i 'down,enter,b,i')"
expect "I on a build plan does nothing" "$out" flow=review run=build

# 9. A restart, where one is needed. The Bluetooth-off result offers R, which
#    opens a reviewed restart; Y runs it. Once the Bluetooth half is off, Enter
#    on the stuck adapter is the restart itself.
out="$(run restart-offer 'enter,enter,y,wait,wait,wait,wait,r' AIRDRIVER_CZ_DEMO_STUCK=1)"
expect "R on a result that needs a restart opens the restart plan" "$out" flow=review run=restart plan=restart
out="$(run restart-run 'enter,enter,y,wait,wait,wait,wait,r,y,wait,wait,wait' AIRDRIVER_CZ_DEMO_STUCK=1)"
expect "the restart is reviewed and runs" "$out" flow=result run=restart end=ok
out="$(run restart-no 'enter,enter,y,wait,wait,wait,wait,r,n' AIRDRIVER_CZ_DEMO_STUCK=1)"
expect "N on the restart goes back to the adapter and restarts nothing" "$out" page=adapters flow=detail run=restart
out="$(run restart-first 'enter,enter' AIRDRIVER_CZ_DEMO_STUCK=btoff)"
expect "stuck with its Bluetooth half already off: Enter is the restart" "$out" flow=review run=restart plan=restart
out="$(run restart-none 'enter,i,y,wait,wait,wait,wait,r')"
expect "R on a result that needs no restart does nothing" "$out" flow=result run=install end=ok
out="$(run restart-twice 'enter,enter,y,wait,wait,wait,wait,r,y,wait,wait,wait,r' AIRDRIVER_CZ_DEMO_STUCK=1)"
expect "the restart's own result does not offer another" "$out" flow=result run=restart

# 10. Light or dark from the first page: D switches, and D again switches back.
out="$(run dark-first 'd')"
expect "D on the Adapters page switches to dark" "$out" page=adapters flow=none theme=dark
out="$(run dark-back 'd,d')"
expect "D again switches back to light" "$out" page=adapters flow=none theme=light

[ $fail -eq 0 ] && echo "flows: all passed" || echo "flows: FAILURES"
exit $fail
