#!/bin/bash
# The privileged path, end to end, under the Cardputer Zero's own sudo.
#
# The simulator's runs execute nothing and need no root, and the host tests
# use a stand-in for the bridge, so neither ever meets sudo. This does: in a
# throwaway Debian trixie container (the device's release, arm64 under Docker
# or Colima on Apple Silicon) it installs this tree's bridge where the package
# puts it, makes a user who needs a password for sudo, and starts, refuses and
# stops real runs the way the panel does, with no terminal, as under the
# launcher. See tools/sudo_e2e.py for what is checked.
#
# It then installs for real, leaves a file, a changed setting and a source
# tree behind as a driver build does, and checks that the undo (and, apart,
# the package purge) puts the system back exactly as it was.
#
# It proves the sudo, signal, stop and undo behaviour. It does not prove anything
# about a Wi-Fi adapter: there is none in a container.
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm -i --platform linux/arm64 -v "$PWD:/src:ro" debian:trixie-slim bash -euc '
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends sudo python3 procps >/dev/null
  mkdir -p /usr/lib/airdriver-cz
  cp -r /src/bridge/airdriver /src/bridge/airdriver_cz /src/bridge/run.py /usr/lib/airdriver-cz/
  find /usr/lib/airdriver-cz -name __pycache__ -prune -exec rm -rf {} +
  mkdir -p /etc/modprobe.d /usr/src
  printf "blacklist floppy\n" > /etc/modprobe.d/existing.conf
  useradd -m -G sudo tester
  E2E_PASSWORD="$(head -c 18 /dev/urandom | base64)"
  echo "tester:$E2E_PASSWORD" | chpasswd
  echo "sudo $(sudo -V | sed -n "1s/.*version //p"), use_pty: $(grep -qs use_pty /etc/sudoers && echo on || echo off), terminal: none"
  export E2E_PASSWORD
  runuser -u tester --preserve-environment -- /usr/bin/python3 -I /src/tools/sudo_e2e.py
'
