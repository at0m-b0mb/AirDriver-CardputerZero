# Fonts

| File | Family | Licence |
|---|---|---|
| `Inter-Regular.ttf`, `Inter-SemiBold.ttf` | Inter 4.001 | SIL OFL 1.1, `Inter-OFL.txt` |
| `JetBrainsMono-Regular.ttf` | JetBrains Mono 2.305 | SIL OFL 1.1, `JetBrainsMono-OFL.txt` |
| `SourceSerif4-Semibold.ttf` | Source Serif 4 4.005 | SIL OFL 1.1, `SourceSerif4-OFL.txt` |

These are modified versions as the OFL allows: Inter's variable font was
instanced at weights 400 and 600, and all four were subset to Latin plus the
handful of symbols the panel draws, which takes them from megabytes to about
45-85 KB each. Neither family declares a Reserved Font Name.

Inter carries the text a person reads; JetBrains Mono carries values that are
measured or typed (USB ids, module names, kernel versions, the password field),
where a 0 must never be read as an O.

Source Serif 4 carries the few words that are the answer: the wordmark, an
adapter's name, the verdict and the result of a run. It was subset from the
static Semibold cut to Latin-1 and common punctuation (about 40 KB).
