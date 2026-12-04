#!/bin/bash
# Every host-runnable suite: the bridge (pytest or unittest) and the panel
# (CTest, from the simulator build). None of them needs a device.
set -uo pipefail
cd "$(dirname "$0")"
fail=0
echo "=== bridge ==="
if python3 -c "import pytest" 2>/dev/null; then
  (cd bridge && python3 -m pytest -q tests) || fail=1
else
  (cd bridge && python3 -m unittest discover -s tests -q) || fail=1
fi
echo "=== panel ==="
BUILD=app/build/darwin-arm64
[ "$(uname)" = Linux ] && BUILD=app/build/linux-x86-64
if [ -d "$BUILD" ]; then
  cmake --build "$BUILD" --config Debug >/dev/null && \
    (cd "$BUILD" && ctest -C Debug --output-on-failure) || fail=1
else
  echo "no panel build at $BUILD: configure it first (see README, Build)"; fail=1
fi
echo
[ $fail -eq 0 ] && echo "ALL SUITES PASS" || echo "SUITE FAILURES"
exit $fail
