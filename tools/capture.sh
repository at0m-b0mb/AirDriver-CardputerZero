#!/bin/bash
# Screenshot every screen of the simulator, light and dark, into $1
# (default: screenshot/). Uses the demo bridge: nothing is installed.
set -uo pipefail
cd "$(dirname "$0")/../app"
OUT="${1:-../screenshot}"
mkdir -p "$OUT"
BIN=./build/darwin-arm64/Debug/airdriver-cz
[ -x "$BIN" ] || BIN=./build/darwin-arm64/Release/airdriver-cz

# name | page | keys | extra env
SHOTS=(
  "adapters|adapters||"
  "adapters-switch|adapters||AIRDRIVER_CZ_DEMO_PORT=off"
  "adapters-empty|adapters||AIRDRIVER_CZ_DEMO_PORT=empty"
  "adapters-failing|adapters||AIRDRIVER_CZ_DEMO_FAILING=1"
  "detail-failing|adapters|enter|AIRDRIVER_CZ_DEMO_FAILING=1"
  "adapters-stuck|adapters||AIRDRIVER_CZ_DEMO_STUCK=1"
  "adapters-pair|adapters||AIRDRIVER_CZ_DEMO_STUCK=pair"
  "adapters-pair-second|adapters|down|AIRDRIVER_CZ_DEMO_STUCK=pair"
  "detail-stuck|adapters|enter|AIRDRIVER_CZ_DEMO_STUCK=1"
  "btoff-review|adapters|enter,enter|AIRDRIVER_CZ_DEMO_STUCK=1"
  "btoff-result|adapters|enter,enter,y,wait,wait,wait,wait|AIRDRIVER_CZ_DEMO_STUCK=1"
  "adapters-empty-fault|adapters||AIRDRIVER_CZ_DEMO_STUCK=1 AIRDRIVER_CZ_DEMO_PORT=empty"
  "restart-review|adapters|enter,enter,y,wait,wait,wait,wait,r|AIRDRIVER_CZ_DEMO_STUCK=1"
  "restart-result|adapters|enter,enter,y,wait,wait,wait,wait,r,y,wait,wait,wait|AIRDRIVER_CZ_DEMO_STUCK=1"
  "detail-stuck-btoff|adapters|enter|AIRDRIVER_CZ_DEMO_STUCK=btoff"
  "review-radio|adapters|enter,enter|AIRDRIVER_CZ_DEMO_WORKING=1"
  "review-radio-tools|adapters|enter,enter,i|AIRDRIVER_CZ_DEMO_WORKING=1"
  "review-undo|device|u|"
  "result-undo|device|u,y,wait,wait,wait,wait|"
  "device-clean|device||AIRDRIVER_CZ_DEMO_ADDED=none"
  "detail|adapters|down,enter|"
  "detail-scrolled|adapters|down,enter,down,down,down|"
  "review-build|adapters|down,enter,b|"
  "password|adapters|enter,i,y,h,u,n,t,e,r|AIRDRIVER_CZ_ASK_PASSWORD=1"
  "running|adapters|enter,i,y|"
  "stop-ask|adapters|enter,i,y,esc|"
  "result|adapters|enter,i,y,wait,wait,wait|"
  "unsupported|adapters|down,down,enter|"
  "lookup|lookup|8,8,1,2,a,u,enter|"
  "lookup-empty|lookup||"
  "device|device||"
  "device-scrolled|device|down,down,down,down|"
)

fail=0
for theme in light dark; do
  for spec in "${SHOTS[@]}"; do
    IFS='|' read -r name page keys extra <<<"$spec"
    file="$OUT/$name-$theme.png"
    rm -f "$file"
    env ${extra:+$extra} AIRDRIVER_CZ_THEME=$theme AIRDRIVER_CZ_PAGE=$page \
        AIRDRIVER_CZ_KEYS="$keys" AIRDRIVER_CZ_SHOT=500 AIRDRIVER_CZ_SHOT_PATH="$file" \
        timeout 60 "$BIN" >"$OUT/.last.log" 2>&1
    rc=$?
    if [ $rc -ne 0 ] || [ ! -s "$file" ]; then
      echo "FAIL $name-$theme (exit $rc)"; tail -5 "$OUT/.last.log"; fail=1
    else
      echo "ok   $name-$theme"
    fi
  done
done
rm -f "$OUT/.last.log"
exit $fail
