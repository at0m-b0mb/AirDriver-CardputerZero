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

> **Status: 0.1.0, not yet run on a Cardputer Zero.** Everything here was
> built and tested in the macOS simulator and in an arm64 Debian trixie
> container. The checklist at the end lists what only the device can confirm.

## What it shows

**Adapters.** Every USB Wi-Fi adapter plugged in, best supported first, with a
verdict and a six-mark readiness chain:

| Stage | Proven means | Claimed means |
|---|---|---|
| Seen | the adapter is on the USB bus | — |
| Known | AirDriver's database has this vid:pid | — |
| Driver | a driver is bound to it right now | a driver exists for it here |
| Interface | it has a network interface (`wlan1`) | — |
| Monitor | the radio test switched it to monitor mode | the database says it can |
| Injection | the radio test's injection test passed | the database says it can |

Filled marks are proven on this board, hollow marks are claims, faint marks
are not yet known. The verdicts:

| Verdict | Meaning |
|---|---|
| Working | a driver is bound and the interface is up |
| Load | this kernel ships a driver; install loads it, no build |
| Firmware | the driver is here but its firmware file is missing; install fetches it |
| Build | only an out-of-tree driver supports it |
| Check | the vid:pid is shared by several chipsets; the detail says which way to bet |
| No driver | neither this kernel nor the database has one |

**Detail.** The kernel module that would claim it (read from this kernel's
own `modules.alias`, the way `modprobe` matches), the chipset's claimed
capabilities, missing firmware, and cautions: high-draw adapters on an
unmeasured USB-A port, an injection record that belongs to the out-of-tree
driver rather than the in-kernel one, and so on.

**Lookup.** Type any vid:pid or name to see what AirDriver and this kernel
know about an adapter before you buy or plug it.

**Device.** Kernel, headers, build tools, DKMS, iw, aircrack-ng, memory,
swap, disk and internet; the DKMS drivers installed and whether each is built
for the running kernel; the colophon.

## What it does

| Key | Where | Does |
|---|---|---|
| I | detail | install: load the in-kernel driver (plus firmware if missing) |
| B | detail | build the out-of-tree driver instead, even if the kernel has one |
| T | detail | radio test: prove monitor mode and injection |
| T | device | install iw and aircrack-ng |
| R | device | rebuild DKMS drivers for the running kernel |
| R | adapters | read the adapters again (it also updates on hotplug) |
| D | device | light / dark |
| Tab | anywhere | next page |
| F X / Z C | lists | up, down / back, open (as on the other Cardputer apps) |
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
- **Claims are not proofs.** The database's "supports monitor mode" is drawn
  hollow until the radio test proves it on this board with this driver. A
  proof made with one driver does not carry over to another.
- **The radio test always gives the adapter back**, to managed mode and to
  NetworkManager, even when it fails or is stopped.
- **Stopping is honest.** Esc during a run stops the step in progress; if that
  was a package install, the result says to run `sudo dpkg --configure -a`.

### How it gets root

Apps launched from the Cardputer Zero's launcher run as the user. Reading
anything needs no privilege; changing drivers does. After you confirm a plan,
the panel shows the exact command it will run:

```
sudo -S -k -p "" -- /usr/bin/python3 -I /usr/lib/airdriver-cz/run.py run install 0bda:8812
```

and asks for your password on the keyboard. The password goes to sudo on its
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

`tools/capture.sh` screenshots every screen in both themes.

## What it cannot know

- Whether the USB-A port can power a given adapter. It warns for adapters
  known to draw a lot; it has not measured the port.
- Whether injection works before the radio test has run, and the injection
  test needs an access point within range to answer.
- Whether an out-of-tree build will fit in memory before it starts. It shows
  the memory and swap it has and stops a step after four hours.

## On-device checklist

Before calling 0.1.0 working on a Cardputer Zero:

1. Install the .deb; the launcher shows AirDriver with its icon within a few seconds.
2. Shift and symbols type correctly in Lookup (`0bda:8812` needs Shift for `:`).
3. F, X, Z, C move in lists but type as letters in Lookup and the password field.
4. With nothing plugged in: "No adapter plugged in", and `wlan0` is absent.
5. Plug an adapter: the list updates within about two seconds.
6. Install on an in-kernel adapter (rtw88, mt76, ath9k_htc): wrong password says
   so and changes nothing; right password loads the driver; verdict becomes Working.
7. sudo's output arrives with CRLF line endings under `use_pty`; the log shows no stray characters.
8. Radio test on an adapter with an interface: monitor proven; adapter back in
   NetworkManager afterwards; `wlan0` still connected throughout.
9. Esc during a long step stops it and the result says so.
10. Device page: real MemTotal and swap; the build warning matches them.
11. High-draw adapter (RTL8812AU, RTL8814AU) on the USB-A port: note whether it browns out.
12. Monitor mode with rtw88: record which chips pass.

## Licence

MIT. See [LICENSE](LICENSE). Fonts: Inter and JetBrains Mono, SIL Open Font
License 1.1.
