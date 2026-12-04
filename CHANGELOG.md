# Changelog

## [0.1.0] — unreleased

First version. Built and tested in the macOS simulator and in an arm64 Debian
trixie container; **not yet run on a Cardputer Zero** (see the on-device
checklist in the README).

- Adapters page: every plugged-in USB Wi-Fi adapter with its verdict
  (Working, Load, Firmware, Build, Check, No driver) and a six-stage readiness
  chain (Seen, Known, Driver, Interface, Monitor, Injection), each stage
  proven, claimed or not yet. Updates on hotplug.
- Detail: what this kernel would bind, the chipset's claimed capabilities,
  missing firmware, cautions (USB power draw, where the injection record
  comes from), and every stage's reason.
- Install loads the in-kernel driver when one claims the device. An
  out-of-tree build is a separate, explicit choice (B), with the memory, disk
  and network risks shown first and a four-hour per-step limit.
- Radio test: takes the adapter from NetworkManager, proves monitor mode and
  tries injection, then always hands it back. A proof is kept per driver.
- Lookup: any vid:pid or name, answered from AirDriver's database and from
  this kernel's own module table.
- Device page: kernel, headers, tools, memory, disk, internet, DKMS drivers;
  installs iw and aircrack-ng (T) and rebuilds DKMS drivers (R).
- The board's own Wi-Fi (brcmfmac over SDIO) is never offered, unloaded,
  blacklisted or removed, and `airmon-ng check kill` is refused.
- Privileged runs go through `sudo` after the plan is shown; the password is
  typed on the keyboard, sent on sudo's stdin and wiped.
- AirDriver engine 1.0.0, with a fix found here: an SDIO board interface is
  no longer paired with an unclaimed USB adapter.
