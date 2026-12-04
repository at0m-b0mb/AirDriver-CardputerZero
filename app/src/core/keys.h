// What a key means to the panel, decided in one place the host tests can reach.
//
// The Cardputer Zero has no dedicated arrow keys outside the Fn layer. The
// stock apps read the bare letters F, Z, X and C as up, left, down and right,
// and so does this one -- but only when no text field has focus. In a text
// field (the password, the lookup box) every letter is a letter: a password
// containing 'f' has to be typeable.
#pragma once

#include <cstdint>

namespace core::keys {

// Mirrors LVGL's codes (checked against lvgl.h in the panel build).
constexpr uint32_t kUp = 17;
constexpr uint32_t kDown = 18;
constexpr uint32_t kRight = 19;
constexpr uint32_t kLeft = 20;
constexpr uint32_t kEsc = 27;
constexpr uint32_t kDel = 127;
constexpr uint32_t kBackspace = 8;
constexpr uint32_t kEnter = 10;
constexpr uint32_t kTab = 9;      // LV_KEY_NEXT: the simulator's Tab and the device's Tab
constexpr uint32_t kPrev = 11;    // LV_KEY_PREV

enum class Context { Navigate, Text };

// Navigation meaning of a key. Returns the key unchanged when it has no
// navigation alias, or in a text context.
constexpr uint32_t nav(uint32_t key, Context ctx) {
    if (ctx == Context::Text) {
        return key;
    }
    switch (key) {
        case 'f': case 'F': return kUp;
        case 'x': case 'X': return kDown;
        case 'z': case 'Z': return kLeft;
        case 'c': case 'C': return kRight;
        default: return key;
    }
}

// A letter command ('i' for install) regardless of case; 0 when not a letter.
constexpr char letter(uint32_t key) {
    if (key >= 'A' && key <= 'Z') {
        return static_cast<char>(key - 'A' + 'a');
    }
    if (key >= 'a' && key <= 'z') {
        return static_cast<char>(key);
    }
    return 0;
}

// Printable ASCII a text field accepts. The panel's fields hold ids, names and
// passwords; anything outside 0x20..0x7E is a control key, not text.
constexpr bool printable(uint32_t key) {
    return key >= 0x20 && key <= 0x7E;
}

} // namespace core::keys
