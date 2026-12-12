# AirDriver for Cardputer Zero

Plug a USB Wi-Fi adapter into the Cardputer Zero and this app tells you what
it is, whether the running kernel already has a driver for it, and what
getting it working involves. Then it does that, after showing you the plan.

It is the [AirDriver](https://github.com/at0m-b0mb/AirDriver) engine with a
panel built for the Cardputer Zero's 320×170 screen and keyboard.

| | |
|---|---|
| ![Adapters](screenshot/adapters-light.png) | ![Detail](screenshot/detail-light.png) |
| ![Build plan](screenshot/review-build-dark.png) | ![Running](screenshot/running-dark.png) |
| ![Lookup](screenshot/lookup-light.png) | ![Device](screenshot/device-dark.png) |

> **Status: 0.1.0, first run on a Cardputer Zero on 2026-12-12.** It installs,
> opens from the launcher, reads the board, and took an install through sudo to
> its result there (that was the build before the fixes listed under
> Unreleased in the changelog). No adapter has been brought to Working on the device yet:
> the one tried so far cannot be started by its in-kernel driver on this port.
> The checklist at the end marks what the device has confirmed and what is open.

## What it shows

**Adapters.** Every USB Wi-Fi adapter plugged in, best supported first, with a
verdict and a six-mark readiness chain. The list keeps itself up to date: the
panel watches the USB bus once a second (devices, the driver bound to each,
network interfaces), reads again when any of it changes, and keeps looking
while a driver is still starting an adapter, so a verdict moves from Starting
to Working or Won't start by itself. R reads again by hand.

| Stage | Proven means | Claimed means |
|---|---|---|
| Seen | the adapter is on the USB bus | — |
| Known | AirDriver's database has this vid:pid | — |
| Driver | a driver is bound to it right now | a driver exists for it here |
| Interface | it has a network interface (`wlan1`) | — |
| Monitor | the radio test switched it to monitor mode | the database says it can |
| Injection | the radio test's injection test passed | the database says it can |

Solid marks are proven on this board, rings are claims, faint dots are not yet
known, a red mark failed here. The verdicts:

| Verdict | Meaning |
|---|---|
| Working | a driver is bound and the interface is up |
| Starting | the driver is loaded and bound, and the interface has not appeared yet |
| Load | this kernel ships a driver that is not loaded; install loads it, no build |
| Firmware | the driver is here but its firmware file is missing; install fetches it |
| Build | only an out-of-tree driver supports it |
| Check | the vid:pid is shared by several chipsets; the detail says which way to bet |
| Won't start | the driver is already loaded and the kernel already tried it on this adapter and gave up; the page gives the kernel's reason, and offers no install because one would change nothing |
| USB stuck | the driver cannot reach the adapter and the board's USB controller has logged the fault that explains it; nothing on the port starts until the Cardputer restarts |
| No driver | neither this kernel nor the database has one |

**A Wi-Fi and Bluetooth adapter on this board.** Measured with an MT7921AU:
its Bluetooth half fails its first commands here, the Bluetooth driver (btusb)
resets the adapter over and over, and each reset leaves the board's USB
controller unable to stop a request. After a few of those the controller no
longer notices an adapter being plugged in or pulled out, and the Wi-Fi
driver's requests time out, which reads as "Won't start". With btusb kept off
that half from a clean start, the same adapter comes up. So for an adapter
that has a Bluetooth half the page offers **Bluetooth off** (Enter when the
adapter is not starting, K otherwise). It writes one udev rule,
`/etc/udev/rules.d/60-airdriver-cz-bluetooth-off-<vid>-<pid>.rules`, that
leaves that adapter model's Bluetooth interfaces unused: the Wi-Fi half, the
board's own Bluetooth and any other Bluetooth device are not touched. The
rule is in the ledger, so Undo on the Device page removes it. When the port
is already stuck, or btusb is already loaded, it takes effect at the next
restart; otherwise at the next plug-in. The result then offers the restart
(R), which is its own reviewed plan of one step, `systemctl reboot`: the app
never restarts anything by itself. While the controller has a fault
logged, the Adapters page says so instead of promising that adapters appear
by themselves.

**The USB sockets.** The Cardputer Zero has one USB controller and a slider,
USB-SW, that gives it either to a link to a computer or to the board's hub.
The hub carries the two sockets an adapter can go into: USB-A, and the USB-C
on the left. With the slider on USB both are off and no adapter can appear, so instead of an empty list the page says so and shows the
slider moving to HUB. It knows from the USB bus: with the sockets on, the board's
own hub is there.

**Detail.** The kernel module that would claim it (read from this kernel's
own `modules.alias`, the way `modprobe` matches), the chipset's claimed
capabilities, missing firmware, and cautions: high-draw adapters on the
board's unmeasured sockets, an injection record that belongs to the out-of-tree
driver rather than the in-kernel one, and so on.

**Lookup.** Type any vid:pid or name to see what AirDriver and this kernel
know about an adapter before you buy or plug it.

**Device.** Kernel, headers, build tools, DKMS, iw, aircrack-ng, memory,
swap, disk and internet; the DKMS drivers installed and whether each is built
for the running kernel; the colophon.

## What it does

| Key | Where | Does |
|---|---|---|
| Enter | detail | the next step the page shows: install when a driver can be loaded, Bluetooth off when the adapter is not starting and has a Bluetooth half, restart when the USB port is stuck and nothing else is left to do, otherwise the radio test; never a build |
| I | detail | install: load the in-kernel driver (plus firmware if missing) |
| B | detail | build the out-of-tree driver instead, even if the kernel has one |
| T | detail | radio test: prove monitor mode and injection |
| I | radio test | install iw and aircrack-ng when either is missing, then back to the adapter |
| K | detail | Bluetooth off: leave a Wi-Fi and Bluetooth adapter's Bluetooth half unused (see below) |
| R | result | restart the Cardputer, offered when the run that just finished needs one; reviewed and confirmed like any plan |
| T | device | install iw and aircrack-ng |
| R | device | rebuild DKMS drivers for the running kernel |
| U | device | undo: remove everything AirDriver added to the system (see below) |
| R | adapters | read the adapters again (the list also updates by itself) |
| D | adapters, device | light / dark; the choice is kept |
| Tab | anywhere | next page |
| F X / Z C | lists | up, down / back, open (as on the other Cardputer apps); hold F or X to keep moving |
| Esc | | back; hold on a page to exit |

Every change goes through the same flow: **plan → review → password →
running → result**. The review lists each step, which run as root, and the
risks for this board (memory, disk, network, a long compile). Nothing runs
until you press Y.

### The rules it keeps

- **Load before build.** When the kernel has a driver, install loads it. A
  build is never the default; it is B, with the risks shown first.
- **The board's own Wi-Fi is off limits.** `wlan0` (brcmfmac over SDIO) is
  never listed, and any plan that would unload, blacklist or remove its driver
  is refused, as is `airmon-ng check kill`. AirDriver's database has a USB
  brcmfmac entry, so this case is real.
- **Only the adapter is touched.** The steps that unblock and raise a radio
  after a driver loads skip the board's own radio by name, and a plan that
  would act on every radio at once is refused. Hardware addresses in a run's
  output are masked before they reach the screen.
- **Nothing it adds is lost track of.** Whatever a run adds is in the ledger
  before the run's result is shown, even when the run fails or is stopped, and
  U takes all of it away again.
- **Done means working.** A run whose steps all succeeded but left the adapter
  without an interface ends as "Not working yet", in amber, with the kernel's
  reason, not as "Done".
- **Claims are not proofs.** The database's "supports monitor mode" is drawn
  hollow until the radio test proves it on this board with this driver. A
  proof made with one driver does not carry over to another.
- **The radio test always gives the adapter back**, to managed mode and to
  NetworkManager, even when it fails or is stopped.
- **Stopping is honest.** Esc during a run stops the step in progress and no
  later step starts; if that was a package install, the result says to run
  `sudo dpkg --configure -a`.
- **What you reviewed is what runs.** A plan that arrives for a question you
  have already left is not shown, Y does nothing until the plan has been on
  screen for a moment, and the run carries the reviewed plan's digest.

### Undo: taking it all back

Every run that changes the system is bracketed by two pictures of the places a
driver install writes to: the installed packages, the DKMS tree, the loaded
modules, `/etc/modprobe.d` and `/etc/modules-load.d` (with their contents),
the firmware and module trees, and `/usr/src`. The difference is written to a
ledger, `/var/lib/airdriver-cz/ledger.json`: the packages that were not there
before, the built drivers, the files and source trees created (less anything a
package owns), the settings files changed, with what they held before.

**U on the Device page** shows that list as a plan and, after the same review
and password as any other change, removes exactly that:

1. unloads the modules a run loaded (never the board's own driver or anything
   it stands on);
2. removes the built drivers from DKMS;
3. purges the packages a run installed. apt is asked first what else would go
   with them; a package something else has come to need is kept and named;
4. puts changed settings files back as they were, and deletes the files and
   source trees that were created;
5. forgets its own records and the radio-test results.

A package that was installed before AirDriver ran is never in the ledger, so
it is never removed. Packages a run merely updated stay updated, and the plan
says so. A run that was killed is settled by the next one, and the plan says
that too. What an undo does not touch: apt's downloaded package lists, and
the light or dark setting in `~/.config/airdriver-cz`.

**Removing the app.** `sudo apt purge airdriver-cz` runs the part of the undo
a package removal can do (built drivers no package owns, created files,
changed settings, its records, and each user's light/dark setting). dpkg
cannot remove other packages while it is running, so it ends by printing the
packages AirDriver installed and the one command that removes them. Running U
first is the complete way. `apt remove` (without purge) keeps everything,
ledger included.

### How it gets root

Apps launched from the Cardputer Zero's launcher run as the user. Reading
anything needs no privilege; changing drivers does. After you confirm a plan,
the panel shows the exact command it will run:

```
sudo -S -k -p "" -- /usr/bin/python3 -I /usr/lib/airdriver-cz/run.py run install 0bda:8812 --expect e5f9e006021655b3
```

and asks for your password on the keyboard. `--expect` is the digest of the
plan you just reviewed. The run works the plan out again, as root, from the
system as it is by then; if what it would do is no longer what was on screen,
it refuses and runs nothing. The password goes to sudo on its
standard input, the pipe is closed, and the buffer is overwritten. `-k` means
a cached sudo ticket is never used silently: each run is its own decision.
If `sudo -n -k true` succeeds for this user (a NOPASSWD rule; a cached
ticket does not count), the prompt is skipped.

## How it is built

```
app/      the panel: C++17, LVGL 9.5, FreeType; one binary, airdriver-cz
bridge/   Python: the AirDriver engine plus the Cardputer Zero layer
tools/    kernel table generator, icon generator, screenshot capture
```

The panel never parses human text. It runs the bridge, which answers in JSON:
one document for questions (`snapshot`, `lookup`, `plan`, `drivers`) and one
JSON event per line for anything that runs (`run`, `radio`). The bridge works
on its own from a shell too:

```bash
python3 -I /usr/lib/airdriver-cz/run.py snapshot
```

```bash
python3 -I /usr/lib/airdriver-cz/run.py lookup 0bda:8812
```

On the device the kernel table is the running kernel's `modules.alias`.
Off the device (the simulator) it is a reference table generated by
`tools/gen_kernel_ids.py` from the pinned Cardputer Zero kernel package
(`linux-image-6.18.39+rpt-rpi-v8`, sha256 recorded in the file), and the panel
says so wherever a kernel answer appears.

## Install

From a release, on the device:

```bash
sudo apt install ./airdriver-cz_0.1.0-1_arm64.deb
```

It depends on `python3` and `sudo` (both on the stock image) and suggests
`iw`, `aircrack-ng`, `dkms` and `git`, which the app offers to install when a
radio test or a build needs them. Removing the package leaves any drivers it
installed in place; purging also forgets radio-test results.

## Build

Simulator (macOS, Homebrew `sdl2 freetype libpng jpeg-turbo fmt cmake ninja`):

```bash
cd app && cmake --preset darwin-arm64 && cmake --build build/darwin-arm64 --config Debug
```

```bash
./app/build/darwin-arm64/Debug/airdriver-cz
```

The simulator runs the bridge in demo mode: three made-up adapters, and runs
that announce each step without executing it.

The device package, built natively for arm64 in a Debian trixie container
(Docker or Colima on Apple Silicon):

```bash
./build-deb.sh
```

## Tests

```bash
./run-tests.sh
```

That runs the bridge suite (pytest: kernel alias matching, verdicts, plan
guards, the radio test's refusals and restore, the JSON contract, stopping)
and the panel suite (keyboard map, words and commands, JSON parsing against
fixtures captured from the real bridge, the child-process runner with a fake
bridge, and WCAG contrast for every text pairing in both themes).

It also drives the run flow through the simulator with replayed keys
(`app/tests/flows.sh`): a plan for a question already left is not shown, a Y
that lands before the plan could be read does nothing, a reviewed plan runs,
and a stopped run ends as stopped.

```bash
tools/sudo-e2e.sh
```

That one needs Docker or Colima. In a throwaway Debian trixie container (the
release the device runs: sudo 1.9.16 with `use_pty` on, and no terminal, as
under the launcher), it starts real runs the way the panel does and checks that a wrong
password is refused in words the panel recognises and changes nothing, that a
cached sudo ticket does not skip the password, that a run whose plan is not
the reviewed one is refused, that stopping ends the run in either kind of step
and leaves no process behind, that `sudo dpkg --configure -a` recovers a
stopped install, and that the run then completes. It cannot say anything about
a Wi-Fi adapter: a container has none.

`tools/capture.sh` screenshots every screen in both themes.

## What it cannot know

- Whether the board's sockets can power a given adapter. It warns for
  adapters known to draw a lot; it has not measured them.
- Whether injection works before the radio test has run, and the injection
  test needs an access point within range to answer.
- Whether an out-of-tree build will fit in memory before it starts. It shows
  the memory and swap it has and stops a step after four hours.

## On-device checklist

Before calling 0.1.0 working on a Cardputer Zero. Seen on the device on
2026-12-12: 1; 5 (a plugged adapter appeared in the list; the delay was not
timed); in 6, the right password ran an install to its result from the
launcher (a wrong password was not tried, and no adapter reached Working);
and for 11, one adapter: an MT7921AU that the in-kernel mt7921u cannot start
on either socket (probe error -110, while the battery was charging; not yet
tried through a powered hub). Everything else is open.

1. Install the .deb; the launcher shows AirDriver with its icon within a few seconds.
2. Shift and symbols type correctly in Lookup (`0bda:8812` needs Shift for `:`).
3. F, X, Z, C move in lists but type as letters in Lookup and the password field.
4. With nothing plugged in and USB-SW on HUB: "Looking for a Wi-Fi adapter", and `wlan0`
   is absent. With USB-SW on USB: the page asks for the slider instead.
5. Plug an adapter: the list updates within about two seconds.
6. Install on an in-kernel adapter (rtw88, mt76, ath9k_htc): wrong password says
   so and changes nothing; right password loads the driver; verdict becomes Working.
   (The sudo half of this is covered by `tools/sudo-e2e.sh`; the driver half is not.)
7. The run log shows no stray characters. (Under the launcher sudo has no terminal
   and, in the container test, writes plain line endings; the panel strips CR either way.)
8. Radio test on an adapter with an interface: monitor proven; adapter back in
   NetworkManager afterwards; `wlan0` still connected throughout.
9. Esc during a long step stops it and the result says so. (Covered by
   `tools/sudo-e2e.sh` for apt steps; a driver compile has not been stopped for real.)
10. Device page: real MemTotal and swap; the build warning matches them.
11. High-draw adapter (RTL8812AU, RTL8814AU) on either socket: note whether it browns out.
12. Monitor mode with rtw88: record which chips pass.
13. Hold X on the Device page: it keeps scrolling. Hold Y on a plan: it runs once.
14. After closing the app, its log line `lvgl pool: peak N KB of M KB` (journal)
    shows a peak far below the pool; the simulator peaks near 400 KB of the
    device's 8 MB.
15. After an install or a build: the Device page lists what was added; U removes it,
    `dpkg -l` shows no package that was not there before, and `/var/lib/airdriver-cz`
    is gone. (Covered for packages, files, settings and trees by `tools/sudo-e2e.sh`;
    a real driver build has not been undone on the device.)
16. Plug an adapter with the app open: it appears without a key, and its verdict
    settles by itself.
17. A Wi-Fi and Bluetooth adapter (MT7921AU): Bluetooth off from its page, restart,
    and it comes up as Working with `btusb` not loaded; pulling it and plugging it
    back in is still noticed; Undo on the Device page removes the rule.

## Licence

MIT. See [LICENSE](LICENSE). Fonts: Source Serif 4, Inter and JetBrains Mono,
SIL Open Font License 1.1.
