// WCAG contrast for every pairing the panel actually draws, in both themes.
// Checked rather than eyeballed: the eye is worst at small text on a ground it
// has been staring at, which is most of this screen.
#include "check.h"
#include "palette.h"

#include <cmath>
#include <cstdio>
#include <vector>

using namespace ui::color;

static double channel(double v) {
    const double c = v / 255.0;
    return c <= 0.04045 ? c / 12.92 : std::pow((c + 0.055) / 1.055, 2.4);
}
static double lum(uint32_t rgb) {
    return 0.2126 * channel((rgb >> 16) & 0xFF) + 0.7152 * channel((rgb >> 8) & 0xFF) +
           0.0722 * channel(rgb & 0xFF);
}
static double ratio(uint32_t a, uint32_t b) {
    const double x = lum(a), y = lum(b);
    return ((x > y ? x : y) + 0.05) / ((x > y ? y : x) + 0.05);
}

struct Pair {
    const char* what;
    Tone fg, bg;
    double floor;   // 4.5 text, 3.0 marks and UI edges
};

int main() {
    const std::vector<Pair> pairs = {
        // Text the panel sets, on every ground it sets it on.
        {"primary on body", kTextPrimary, kBody, 4.5},
        {"primary on card (selected row, log, fields)", kTextPrimary, kCard, 4.5},
        {"primary on bar (header)", kTextPrimary, kBar, 4.5},
        {"secondary on body", kTextSecondary, kBody, 4.5},
        {"secondary on card", kTextSecondary, kCard, 4.5},
        {"secondary on bar (footer labels)", kTextSecondary, kBar, 4.5},
        {"brass on bar (footer keys, DEMO)", kBrass, kBar, 4.5},
        {"brass on body (verdict Load)", kBrass, kBody, 4.5},
        {"brass on card (selected verdict)", kBrass, kCard, 4.5},
        {"success on body", kSuccess, kBody, 4.5},
        {"success on card", kSuccess, kCard, 4.5},
        {"warning on body", kWarning, kBody, 4.5},
        {"warning on card", kWarning, kCard, 4.5},
        {"error on body", kError, kBody, 4.5},
        {"error on card", kError, kCard, 4.5},
        // A state word on its own tint: chips, the verdict card, the result banner.
        {"success on its tint", kSuccess, kTintGood, 4.5},
        {"brass on its tint", kBrass, kTintBrass, 4.5},
        {"warning on its tint", kWarning, kTintWarn, 4.5},
        {"error on its tint", kError, kTintBad, 4.5},
        {"secondary on plain tint", kTextSecondary, kTintPlain, 4.5},
        {"primary on every tint (the sentence under a verdict)", kTextPrimary, kTintWarn, 4.5},
        {"primary on good tint", kTextPrimary, kTintGood, 4.5},
        {"primary on bad tint", kTextPrimary, kTintBad, 4.5},
        {"primary on brass tint", kTextPrimary, kTintBrass, 4.5},
        {"secondary on brass tint", kTextSecondary, kTintBrass, 4.5},
        {"secondary on warn tint", kTextSecondary, kTintWarn, 4.5},
        {"secondary on bad tint", kTextSecondary, kTintBad, 4.5},
        {"secondary on good tint", kTextSecondary, kTintGood, 4.5},
        {"primary on button (keycap letters)", kTextPrimary, kButton, 4.5},
        // Marks: the chain, the selection bar, the progress fill, the caret.
        {"shine mark on body", kShine, kBody, 3.0},
        {"shine mark on card", kShine, kCard, 3.0},
        {"shine fill on button track", kShine, kButton, 3.0},
        {"brass ring on body (claimed)", kBrass, kBody, 3.0},
        {"brass ring on card (claimed)", kBrass, kCard, 3.0},
        {"error mark on body (no)", kError, kBody, 3.0},
        {"secondary ring on body (pending)", kTextSecondary, kBody, 3.0},
    };
    for (int dark = 0; dark < 2; ++dark) {
        std::printf("  %s\n", dark ? "DARK (true black)" : "LIGHT (warm paper)");
        for (const auto& p : pairs) {
            const double r = ratio(pick(p.fg, dark), pick(p.bg, dark));
            const bool ok = r >= p.floor;
            std::printf("    %-46s %5.2f:1 (>= %.1f) %s\n", p.what, r, p.floor, ok ? "pass" : "FAIL");
            CHECK(ok);
        }
    }
    // True black, and nothing in the dark greys leans blue.
    CHECK_EQ(kBody.dark, 0x000000u);
    for (const Tone& t : {kCard, kBar, kButton, kBorder}) {
        const uint32_t v = t.dark;
        CHECK(((v >> 16) & 0xFF) == ((v >> 8) & 0xFF) && ((v >> 8) & 0xFF) == (v & 0xFF));
    }
    return finish("contrast");
}
