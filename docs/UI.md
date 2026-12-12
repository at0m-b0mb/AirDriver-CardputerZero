# AirDriver CZ UI notes

How the panel looks and why. Read this before changing a screen. The code is
`app/src/ui/palette.h` (colours), `app/src/ui/theme.*` (fonts) and
`app/src/ui/panel.cpp` (screens, and the helpers `card`, `section`, `chip`,
`keycap` at the top of it).

## The bar

Clean and easy, the way a good phone app is: one answer per screen, read in a
second, with every key shown where the hand expects it. It must look made by a
person with taste, in the same family as Quish and the P4wnP1 panel.

- **The answer first, alone.** An adapter's page opens with its verdict in a
  tinted card: the word, one sentence, the key for the next step. The review
  opens with what the plan does; the result with Done, Stopped or Did not
  finish. Everything else sits below, a scroll away.
- **Enter does the obvious thing.** On an adapter's page it installs, or runs
  the radio test when there is nothing to install. A build is never on Enter:
  it stays B, after its risks are shown. When the adapter is not starting and
  it has a Bluetooth half, Enter is "Bluetooth off", the known fix on this
  board; on an adapter that works the same step is K.
- **A restart is offered, never taken.** Where a run needs one, its result
  shows R; it opens a one-step plan that is read and answered with Y like any
  other. The restart's own result offers no second one.
- **A missing tool is installed where it is missed.** The radio test's review
  and its result offer I, install tools, whenever iw or aircrack-ng is not
  there; that install ends back on the adapter, where Enter is the test.
- **Only live keys.** The foot shows the keys that do something on that
  screen, drawn as keycaps, at most five. "Read" with the arrows appears only
  when the page actually scrolls, and on every page that does. While a run is
  stopping no key does anything, so the foot says "Stopping" and draws none.
- **A consent screen is read before it is answered.** Y on a plan is ignored
  until the plan has been drawn for 350 ms, and a plan is only shown if it
  answers the question on screen. Held keys repeat for moving and erasing
  only; an answer is always one press.
- **The password page never scrolls.** F and X are letters there, so the
  command, the field and one line about the password have to fit. Check it
  with the longest command (a build) after changing anything on it.
- **Text breaks at spaces.** `LV_TXT_BREAK_CHARS` drops LVGL's breaks after
  `. : - _`, which split ids, commands and module names.
- **Structure by type, not boxes.** Long pages are split by small spaced
  capitals in brass ("READINESS", "FOR BUILDING"). The only boxes are the
  answer card, warnings, and the run log.
- **Rhythm.** 8 px outer margin, 4 px steps inside, 6 px card radius, the same
  header and foot on every screen.

- **The list is alive, and says so.** Under a short list one tiny line says the
  port is watched, with a dot that breathes; the empty page's socket has a ring
  that pulses. When the watch finds something a toast names it ("Found
  MediaTek MT7921AU", "... is working", "... did not start"). Nothing asks for
  a key to refresh.
- **Device page keys are only the ones with work to do**: T when a tool is
  missing, R when there is a built driver, U when AirDriver has added
  something. The page's second block says what is added, or that the system is
  as it was.
- **Plans speak plainly.** The engine's step names are reworded in
  `bridge/airdriver_cz/plans.py` (`plain_words`) before they reach the screen.
- **Cautions are notes.** Each has a mark at its left edge and body-colour
  text; amber is for the mark, not for three lines of text.

Not allowed: emoji or icons in place of words, a grid of identical cards, a
hint under every line, generic page names, framework blue, gradients, shadows.

## The signature: the readiness chain

Six stages, Seen, Known, Driver, Interface, Monitor, Injection, each proven,
claimed or not yet. It is real data only AirDriver has, and it is the one
ornament. On the detail page it is a line of stations (filled when proven, a
ring when claimed, faint when not yet, the line drawn solid only between two
proven stations); in the list it is the same six marks in small beside the verdict (solid, ring, faint dot), and the icon carries them too.
Proven is the bright gold, claimed the deep brass, "no" the error red.

## Type

| Role | Face | Where |
|---|---|---|
| Answers | Source Serif 4 Semibold 15 / 20 | the wordmark, an adapter's name, the verdict, plan and result titles |
| Reading | Inter Regular / SemiBold 10-13 | sentences, labels, keys' words, step titles while running |
| Measured or typed | JetBrains Mono 10-13 | USB ids, modules, kernels, commands, the password and lookup fields, keycaps |

## Colour

Light is warm paper (`#F3F1EC`) with brass; dark is true black with neutral
greys and nothing that reads as blue. Two golds: **brass** is legible as small
text (section labels, numbers), **shine** is for marks only (the selection
bar, the active tab, proven stages, the current run step).

Each state has a quiet tint for its card or chip: good, brass, warn, bad and a
plain one. Load and Firmware are brass (a step is needed, nothing is wrong),
Build and Check are warn, No driver is bad, Working is good. Every text and
tint pairing is in `app/tests/test_contrast.cpp` against WCAG AA in both
themes; a new pairing is added there before it is drawn.

## Checks before a UI change is done

1. `./run-tests.sh` passes, contrast suite and flow tests included.
2. `tools/capture.sh` and look at every screen in both themes.
3. On the device: text layout with the real fonts, keys on the real keyboard.
