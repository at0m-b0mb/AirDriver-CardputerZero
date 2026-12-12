#include "theme.h"

#include "asset_manager.h"

namespace ui {

Fonts load_fonts(app::AssetManager& assets) {
    Fonts f;
    auto load = [&](const char* file, uint32_t size, const lv_font_t* fallback) -> const lv_font_t* {
        const lv_font_t* font = assets.load_font(file, size);
        return font ? font : fallback;
    };
    f.body = load("Inter-Regular.ttf", 12, &lv_font_montserrat_12);
    f.small = load("Inter-Regular.ttf", 11, &lv_font_montserrat_12);
    f.tiny = load("Inter-Regular.ttf", 10, &lv_font_montserrat_10);
    f.title = load("Inter-SemiBold.ttf", 13, &lv_font_montserrat_14);
    f.strong = load("Inter-SemiBold.ttf", 11, &lv_font_montserrat_12);
    f.mono = load("JetBrainsMono-Regular.ttf", 10, &lv_font_montserrat_10);
    f.mono_md = load("JetBrainsMono-Regular.ttf", 11, &lv_font_montserrat_12);
    f.mono_lg = load("JetBrainsMono-Regular.ttf", 13, &lv_font_montserrat_14);
    f.serif = load("SourceSerif4-Semibold.ttf", 15, f.title);
    f.serif_lg = load("SourceSerif4-Semibold.ttf", 20, f.serif);
    return f;
}

Colors colors(bool dark) {
    using namespace color;
    auto c = [dark](const Tone& t) { return lv_color_hex(pick(t, dark)); };
    return Colors{c(kBody),          c(kCard),          c(kBar),  c(kButton),  c(kBorder),
                  c(kTextPrimary),   c(kTextSecondary), c(kTextDisabled),
                  c(kBrass),         c(kShine),         c(kSuccess), c(kWarning), c(kError),
                  c(kTintGood),      c(kTintBrass),     c(kTintWarn), c(kTintBad),  c(kTintPlain)};
}

void apply_lvgl_theme(lv_display_t* display, bool dark, const lv_font_t* font) {
    if (!display) {
        return;
    }
    const auto c = colors(dark);
    lv_theme_t* theme = lv_theme_default_init(display, c.brass, c.brass, dark, font);
    lv_display_set_theme(display, theme);
}

} // namespace ui
