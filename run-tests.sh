#!/bin/bash
# Every host-runnable suite: the bridge (pytest or unittest), the panel (CTest,
# from the simulator build) and the panel's run flow driven through the
# simulator. None of them needs a device. The privileged path under real sudo
# is tools/sudo-e2e.sh, which needs Docker or Colima and is run separately.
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
echo "=== flows ==="
if [ -x "$BUILD/Debug/airdriver-cz" ]; then
  app/tests/flows.sh || fail=1
else
  echo "no simulator binary in $BUILD: the flow tests were not run"; fail=1
fi
echo "=== store ==="
# The store's validator refuses a package whose install scripts match this
# pattern (CardputerZero/packages, validate-package-pr.sh). Checked here so
# it is found before a submission, not by it.
STORE_RE='rm[[:space:]]+(-[a-zA-Z]+[[:space:]]+)*(/([[:space:]]|$)|/(bin|etc|usr|var|home|boot|lib))|(curl|wget)[^|]*\|[[:space:]]*(ba)?sh|mkfs|/etc/(passwd|shadow|sudoers)|dd[[:space:]][^|]*of=/dev/'
for s in app/packaging/preinst app/packaging/postinst app/packaging/prerm app/packaging/postrm; do
  [ -f "$s" ] || continue
  if grep -nE "$STORE_RE" "$s"; then
    echo "FAIL $s has a pattern the store refuses"; fail=1
  else
    echo "ok   $s"
  fi
done
echo
[ $fail -eq 0 ] && echo "ALL SUITES PASS" || echo "SUITE FAILURES"
exit $fail
