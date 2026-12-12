# Changelog

## [Unreleased]

- **Roomy rows.** With one or two adapters plugged in, the list gives each a
  taller row: the name set in the serif, and the readiness chain with its six
  stations named, so the first page says how far each adapter has got. Three
  or more keep the compact rows.
- **Light or dark from the first page.** D switches the theme on the Adapters
  page as well as on Device, and is shown at the foot.
- **The injection test keeps its verdict.** Found on the device: with many
  access points in range aireplay-ng ran past its time limit, was killed, and
  everything it had printed, "Injection is working!" included, was dropped,
  so the result read "not tested". Its output is now read as it comes, the
  test stops at the verdict, and what was printed before a time-out is kept.
- A review no longer shows the bridge's internal word for the plan
  ("Method: tools").
- **Purge is stricter.** Removing the package with purge deletes the app's
  state folder only when it is a real directory, never through a link put in
  its place. The test run now also checks the install scripts against the
  pattern the store's validator refuses.
- Store listing: categories from the store's list, a share code (AIRD) and
  the source link.

- **Restart from the app.** When a run says a restart is needed, its result
  offers R; on an adapter whose USB port is stuck with nothing left to turn
  off, Enter is the restart. Either opens a plan of one step, reviewed and
  confirmed with the password like every other: nothing restarts by itself.

- **Install tools from the radio test.** When iw or aircrack-ng is missing,
  the test's review and its result offer I, which opens the same reviewed
  tools install the Device page has and comes back to the adapter afterwards.
  Before, the review only said to go to the Device page, and a test without
  aircrack-ng left injection untested with no way on from there.
- **An installed tool is no longer called missing.** iw and the aircrack-ng
  tools live in `/usr/sbin`, which is on root's PATH and not always on a
  user's. The bridge looked as the user, so an installed iw could read as
  missing. It now looks in the sbin directories as well.

- **"USB stuck", and what causes it.** Found on the device with an MT7921AU:
  the adapter's Bluetooth half fails its first commands on this board, btusb
  resets the adapter in a loop, and each reset leaves the USB controller
  (dwc2) unable to stop a request. After that the controller stops noticing
  plug changes and the Wi-Fi driver times out. That was shown as "Won't
  start" with advice about power, which was wrong. A driver that cannot get
  through on a controller that has logged that fault is now "USB stuck", and
  says that only a restart clears it. While a fault is logged the Adapters
  page no longer promises that adapters appear by themselves.
- **Bluetooth off.** For an adapter with a Bluetooth half, the page offers to
  turn that half off: one udev rule for that adapter model's Bluetooth
  interfaces, nothing else. Reviewed like every plan, recorded in the ledger,
  removed by Undo and by a package purge. The ledger now pictures
  `/etc/udev/rules.d` as well.

- **An adapter whose driver keeps retrying it no longer freezes the list.**
  Found on the device: with an MT7921AU whose driver was timing out on every
  request, the kernel held the USB device locked for minutes. The reader ran
  `lsusb`, which opens every device and waited on that lock; a time limit did
  not help, because the kernel does not let the waiting process go. The panel
  sat on "Looking for a Wi-Fi adapter" with the adapter plugged in. Names now
  come from the `usb.ids` file itself, the device's own strings are read with
  a bound, and nothing in a look at the bus opens a device.
- **"Not answering its driver".** A driver that is bound to an adapter and
  logging a failure every few seconds is shown as that, with the error and
  the count, instead of "Starting" for the minutes the kernel keeps at it.
- **A dropped helper is collected.** Closing the panel while a bridge call
  was still ending left it as a dead entry under the launcher until the next
  boot (five were found on the bench device). The runner now waits up to half
  a second for its child before letting go.
- **Both sockets.** The left USB-C socket takes adapters as well as USB-A
  (hub ports 3 and 2); the pages and cautions now say so instead of "USB-A
  port".
- **A question to the bridge has a time limit** (30 s). One that is stuck is
  stopped and the page says so, instead of showing a stale page for ever.

Undo, a list that keeps itself up to date, and a look at every screen.

- **Undo (U on the Device page).** Every run now writes down exactly what it
  added: packages that were not installed before, built drivers, files and
  source trees it created, settings files it changed (with their old
  contents), modules it loaded. U removes exactly that, in order, after the
  usual review and password, and nothing that was there before. A package
  something else has come to need is kept and named. The Device page says what
  is currently added, or that the system is as it was.
- **`apt purge airdriver-cz` cleans up too**: built drivers no package owns,
  created files, changed settings, its own records and each user's theme
  setting; it prints the packages it cannot remove from inside a package
  removal, with the command for them.
- **Adapters are found by themselves.** The bus watch now also sees a driver
  binding or letting go and an interface appearing, not only a device arriving,
  and keeps looking while an adapter is Starting. The empty page says it is
  looking, the list says the port is watched, and a short note names what was
  found.
- **A look at an adapter takes 3 s instead of 14 s on the device.** Matching
  one adapter against the kernel's nine thousand driver aliases compiled a
  pattern for each. Plain aliases are now compared directly. This was the wait
  before the list updated, on "Working out the plan", and before a run's first
  line.
- **Plans in plain words.** Step names and summaries written for a desktop
  terminal ("Ensure firmware blob ... is installed", "Selected 'apt' driver
  path.") are reworded for this screen; what runs is unchanged. "(optional)"
  is no longer appended to steps. Cautions on an adapter's page are separate
  notes, not one amber paragraph.
- Test: the real-sudo container test now installs for real, leaves a file, a
  changed setting and a source tree, and checks that undo, and separately the
  purge, put the system back exactly; its stop check no longer races a quick
  first step.

First run on a Cardputer Zero (2026-12-12), and what it showed.

- **It says when the USB-A port is off.** With the USB-SW slider on USB no
  adapter can appear; the Adapters page now says so and shows the slider moving
  to HUB (the photographs and the animation come from the P4wnP1 panel).
- **"Won't start" and "Starting".** An adapter whose driver is already loaded
  was offered "Load / install" even after the kernel had tried it and given up,
  and the install then changed nothing. The verdict now reads the kernel's own
  record: Starting while the driver is bound and working on it, Won't start
  with the kernel's reason once it has failed, and no install is offered.
- **A run that leaves the adapter not working no longer says Done.** It ends as
  "Not working yet", in amber.
- **The run leaves the board's own radio alone.** The bring-up steps taken from
  desktop AirDriver unblocked and raised every wireless interface, `wlan0`
  included. They now skip the board's radio by name, and a plan that acts on
  every radio at once is refused.
- **No hardware addresses on screen.** They are masked in the run log and in
  the result's notes; advice written for the desktop command line ("run
  airdriver scan", "try another USB port") is replaced with what applies here.
- **A new icon**: a gold aerial over the six readiness marks on a black tile
  with a gold rim, in the family of the P4wnP1 and Quish icons. The list draws
  the readiness chain as the same six round marks.

A cleaner, calmer panel; nothing it does changed.

- Every screen leads with its answer: the verdict, the plan or the result sits
  alone in a soft tinted card, in Source Serif 4, with the detail below it.
- Enter on an adapter's page does the next step it shows (install, or the
  radio test when there is nothing to install). A build stays an explicit B.
- Keys at the foot are drawn as keycaps, and only the keys that do something
  on that screen are shown.
- Adapter rows are taller, with the verdict as a chip and the readiness chain
  as six segments. An empty list shows the USB-A port and one sentence.
- Long pages (detail, device, result) are split by small brass section labels;
  the device page opens with whether the board is ready for drivers.
- The run shows one segment per step. Tints and keycaps are in the contrast
  suite, in both themes.

Made solid: found by running the privileged path under real sudo for the first
time, and by comparing with the P4wnP1 panel, which has been on the device.

- **Stop now stops.** A stop that landed in an optional step (refreshing the
  package lists, depmod) was taken for that step failing, so the run went on to
  the next step and, having spent its one stop, could not be stopped again. A
  stop now ends the run wherever it lands.
- **What you reviewed is what runs.** Every plan carries a digest of exactly
  what it would execute, and the run is started with `--expect <digest>`: if
  the system changed in between and the plan is no longer the same, the run
  refuses and nothing is executed.
- A plan that arrives for a question you have already left is no longer shown.
  Install, Esc, Build in quick succession could put the install plan under the
  "Build plan" title.
- Y on a plan does nothing until the plan has been on screen for a moment, so
  a key aimed at the screen before cannot approve it.
- Questions to the bridge wait in line, one per kind. A re-read after a
  hotplug can no longer throw away the plan someone is waiting for.
- While a run is stopping the screen says so and offers no key, instead of
  offering Esc to stop again.
- Hold F or X to keep moving through a list or a long page, and hold Backspace
  to erase. Every command and answer is still one press.
- Letting go of one key while still holding Esc no longer sends a long-press
  Esc 700 ms later, which could exit the app.
- The password page fits on one screen for every command, and ids and commands
  are no longer split across lines at a colon or a dash.
- A page that scrolls says so in the foot (detail, lookup, device).
- The panel no longer dies if sudo or python3 cannot be started while a
  password is being handed over, and log lines reach the journal as they are
  written.
- New checks: `tools/sudo-e2e.sh` (the privileged path under Debian trixie's
  sudo, in a container) and `app/tests/flows.sh` (the run flow through the
  simulator), the second part of `./run-tests.sh`.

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
