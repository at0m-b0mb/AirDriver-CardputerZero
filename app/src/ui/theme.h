// Geometry, fonts and colours for the 320x170 panel.
#pragma once

#include "lvgl.h"
#include "palette.h"

namespace app {
class AssetManager;
}

namespace view {

// desktop_simulator_frame.cpp reads these two names.
constexpr int kScreenWidth = 320;
constexpr int kScreenHeight = 170;

constexpr int kHeaderHeight = 22;
constexpr int kFooterHeight = 18;   // room for keys drawn as keycaps
constexpr int kContentTop = kHeaderHeight;
constexpr int kContentHeight = kScreenHeight - kHeaderHeight - kFooterHeight;   // 130
constexpr int kPad = 8;
constexpr int kRowHeight = 32;   // two lines with air between rows
constexpr int kRowsVisible = kContentHeight / kRowHeight;   // 4
static_assert(kRowsVisible == 4, "adapter list geometry changed");
// One or two adapters get taller rows that name the readiness chain; two of
// them and the line under the list fill the page.
constexpr int kRoomyRows = 2;
constexpr int kRoomyRowHeight = 56;
static_assert(kRoomyRows * kRoomyRowHeight + 15 <= kContentHeight, "roomy rows do not fit");

} // namespace view

namespace ui {

struct Fonts {
    const lv_font_t* body = LV_FONT_DEFAULT;      // Inter 12
    const lv_font_t* small = LV_FONT_DEFAULT;     // Inter 11
    const lv_font_t* tiny = LV_FONT_DEFAULT;      // Inter 10
    const lv_font_t* title = LV_FONT_DEFAULT;     // Inter SemiBold 13
    const lv_font_t* strong = LV_FONT_DEFAULT;    // Inter SemiBold 11
    const lv_font_t* mono = LV_FONT_DEFAULT;      // JetBrains Mono 10
    const lv_font_t* mono_md = LV_FONT_DEFAULT;   // JetBrains Mono 11
    const lv_font_t* mono_lg = LV_FONT_DEFAULT;   // JetBrains Mono 13
    const lv_font_t* serif = LV_FONT_DEFAULT;     // Source Serif 4 Semibold 15
    const lv_font_t* serif_lg = LV_FONT_DEFAULT;  // Source Serif 4 Semibold 20
};

struct Colors {
    lv_color_t body, card, bar, button, border;
    lv_color_t text, text2, text_off;
    lv_color_t brass, shine, good, warn, bad;
    lv_color_t tint_good, tint_brass, tint_warn, tint_bad, tint_plain;
};

Fonts load_fonts(app::AssetManager& assets);
Colors colors(bool dark);
void apply_lvgl_theme(lv_display_t* display, bool dark, const lv_font_t* font);

} // namespace ui
