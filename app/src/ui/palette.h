// The palette, as light/dark pairs declared together so a dark value cannot be
// forgotten. LVGL-free: tests/test_contrast.cpp checks every text pairing.
//
// Light is warm paper with brass; dark is true black. One accent, in two jobs:
// brass is legible as small text, shine is a mark only and never sits behind
// words.
#pragma once

#include <cstdint>

namespace ui::color {

struct Tone {
    uint32_t light;
    uint32_t dark;
};

constexpr uint32_t pick(const Tone& t, bool dark) {
    return dark ? t.dark : t.light;
}

// ground
constexpr Tone kBody   {0xF3F1EC, 0x000000};
constexpr Tone kCard   {0xFFFFFF, 0x0E0E0E};
constexpr Tone kBar    {0xEDEAE3, 0x121212};
constexpr Tone kButton {0xE8E4DB, 0x1A1A1A};
constexpr Tone kBorder {0xD9D3C7, 0x2A2A2A};

// text
constexpr Tone kTextPrimary   {0x1A1713, 0xEDE8E0};
constexpr Tone kTextSecondary {0x5C564B, 0xC2BBB1};
constexpr Tone kTextDisabled  {0x8C8578, 0x6E6A64};   // never carries content

// accent
constexpr Tone kBrass {0x80631D, 0xD7B45A};
constexpr Tone kShine {0x9D7E1E, 0xF0CE6A};

// state
constexpr Tone kSuccess {0x2E6F4E, 0x6FBF8F};
constexpr Tone kWarning {0x8C5D16, 0xE0B457};
constexpr Tone kError   {0x9B2C2C, 0xE08585};

// Quiet grounds behind a status: the verdict card, the result banner, the
// chips. Each one carries its own state colour as text, so each is checked.
constexpr Tone kTintGood  {0xE3EDE5, 0x0D1D15};
constexpr Tone kTintBrass {0xF2EAD6, 0x1C1608};
constexpr Tone kTintWarn  {0xF4E6CF, 0x221A08};
constexpr Tone kTintBad   {0xF5E2DE, 0x260E0C};
constexpr Tone kTintPlain {0xECE8E0, 0x161616};

} // namespace ui::color
