#pragma once

#include <cstdint>

// The Cardputer Zero keyboard -> panel key translation, kept free of LVGL and
// <linux/input.h> so the host test suite can check it on any machine.
//
// This app has text entry (the sudo password, and an id or name to look up),
// so unlike a command-key panel it must deliver every printable key as the
// character it is, with Shift applied. It does NOT turn F/Z/X/C into arrows
// here: the TCA8418 driver already sends KEY_UP/LEFT/DOWN/RIGHT for them when
// Fn is held, and outside a text field the app itself reads the bare letters
// as arrows (see core/keys.h). Doing that in the driver layer would make the
// letters f, z, x and c impossible to type into a password.
namespace platform::keymap {

// LVGL's key codes, mirrored so this header needs no LVGL. linux_input.cpp
// static_asserts each against the real LV_KEY_* value.
constexpr uint32_t kUp = 17;
constexpr uint32_t kDown = 18;
constexpr uint32_t kRight = 19;
constexpr uint32_t kLeft = 20;
constexpr uint32_t kEsc = 27;
constexpr uint32_t kDel = 127;
constexpr uint32_t kBackspace = 8;
constexpr uint32_t kEnter = 10;
constexpr uint32_t kTab = '\t';

constexpr uint32_t kSpecialKeyBase = 0x200000U;
constexpr uint32_t kPrintScreen = kSpecialKeyBase | 18U;
constexpr uint32_t kHelp = kSpecialKeyBase | 19U;

// Linux evdev codes (linux/input-event-codes.h).
namespace ev {
constexpr uint16_t kEsc = 1, k1 = 2, k0 = 11, kMinus = 12, kEqual = 13, kBackspace = 14;
constexpr uint16_t kTab = 15, kQ = 16, kP = 25, kLeftBrace = 26, kRightBrace = 27;
constexpr uint16_t kEnter = 28, kA = 30, kL = 38, kSemicolon = 39, kApostrophe = 40;
constexpr uint16_t kGrave = 41, kLeftShift = 42, kBackslash = 43, kZ = 44, kM = 50;
constexpr uint16_t kComma = 51, kDot = 52, kSlash = 53, kRightShift = 54, kSpace = 57;
constexpr uint16_t kKpEnter = 96, kSysrq = 99, kUp = 103, kLeft = 105, kRight = 106;
constexpr uint16_t kDown = 108, kDelete = 111, kHelp = 138;
} // namespace ev

constexpr bool is_shift(uint16_t code) {
    return code == ev::kLeftShift || code == ev::kRightShift;
}

namespace detail {
constexpr char kTopRow[] = "qwertyuiop";
constexpr char kMidRow[] = "asdfghjkl";
constexpr char kLowRow[] = "zxcvbnm";
constexpr char kDigits[] = "1234567890";
constexpr char kShiftDigits[] = "!@#$%^&*()";
} // namespace detail

// 0 means "the panel ignores this key" (modifiers included).
constexpr uint32_t translate(uint16_t code, bool shift = false) {
    using namespace detail;
    if (code >= ev::kQ && code <= ev::kP) {
        const char c = kTopRow[code - ev::kQ];
        return static_cast<uint32_t>(shift ? c - 32 : c);
    }
    if (code >= ev::kA && code <= ev::kL) {
        const char c = kMidRow[code - ev::kA];
        return static_cast<uint32_t>(shift ? c - 32 : c);
    }
    if (code >= ev::kZ && code <= ev::kM) {
        const char c = kLowRow[code - ev::kZ];
        return static_cast<uint32_t>(shift ? c - 32 : c);
    }
    if (code >= ev::k1 && code <= ev::k0) {
        return static_cast<uint32_t>(shift ? kShiftDigits[code - ev::k1] : kDigits[code - ev::k1]);
    }
    switch (code) {
        case ev::kMinus: return shift ? '_' : '-';
        case ev::kEqual: return shift ? '+' : '=';
        case ev::kLeftBrace: return shift ? '{' : '[';
        case ev::kRightBrace: return shift ? '}' : ']';
        case ev::kSemicolon: return shift ? ':' : ';';
        case ev::kApostrophe: return shift ? '"' : '\'';
        case ev::kGrave: return shift ? '~' : '`';
        case ev::kBackslash: return shift ? '|' : '\\';
        case ev::kComma: return shift ? '<' : ',';
        case ev::kDot: return shift ? '>' : '.';
        case ev::kSlash: return shift ? '?' : '/';
        case ev::kSpace: return ' ';
        case ev::kEsc: return kEsc;
        case ev::kUp: return kUp;
        case ev::kDown: return kDown;
        case ev::kLeft: return kLeft;
        case ev::kRight: return kRight;
        case ev::kEnter: case ev::kKpEnter: return kEnter;
        case ev::kTab: return kTab;
        case ev::kBackspace: return kBackspace;
        case ev::kDelete: return kDel;
        case ev::kSysrq: return kPrintScreen;
        case ev::kHelp: return kHelp;
        default: return 0;
    }
}

} // namespace platform::keymap
