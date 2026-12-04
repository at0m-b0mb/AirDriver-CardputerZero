// Display, input, the theme setting, and the loop. Everything the panel shows
// lives in ui/panel.cpp.
//
// Environment, for the screenshot tooling and for testing on the device:
//   AIRDRIVER_CZ_THEME   light | dark (overrides the saved setting)
//   AIRDRIVER_CZ_PAGE    adapters | lookup | device | detail
//   AIRDRIVER_CZ_KEYS    comma-separated keys to replay once loaded
//                        (up, down, left, right, enter, esc, tab, bs, wait, or one character;
//                        wait pauses a second, e.g. to let a demo run finish)
//   AIRDRIVER_CZ_SHOT    capture the screen after this many ms, then exit
//   AIRDRIVER_CZ_SHOT_PATH  where the capture goes
//   AIRDRIVER_CZ_BRIDGE  path to the bridge's run.py
//   AIRDRIVER_CZ_ASK_PASSWORD=1  show the password step even in the simulator
#include "app.h"

#include "asset_manager.h"
#include "linux_input.h"
#include "logger.h"
#include "panel.h"
#include "screenshot_service.h"
#include "theme.h"

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>
#include <unistd.h>
#include <vector>

#if USE_DESKTOP
#include "desktop_simulator_frame.h"
#else
#include "src/drivers/display/fb/lv_linux_fbdev.h"
#endif

#ifndef APP_FRAMEBUFFER_DEVICE
#define APP_FRAMEBUFFER_DEVICE "/dev/fb0"
#endif
#ifndef APP_BRIDGE_PATH
#define APP_BRIDGE_PATH "/usr/lib/airdriver-cz/run.py"
#endif

namespace app {
namespace {

constexpr const char* kInstalledBridge = "/usr/lib/airdriver-cz/run.py";
constexpr uint32_t kWaitKey = 0xFFFFFFFFu;

std::filesystem::path config_path() {
    const char* xdg = std::getenv("XDG_CONFIG_HOME");
    std::filesystem::path root;
    if (xdg && xdg[0] == '/') {
        root = xdg;
    } else if (const char* home = std::getenv("HOME"); home && home[0] == '/') {
        root = std::filesystem::path(home) / ".config";
    } else {
        return {};
    }
    return root / "airdriver-cz" / "settings";
}

// One setting: theme=light|dark. Light is the default.
bool load_dark() {
    const auto p = config_path();
    if (p.empty()) {
        return false;
    }
    std::ifstream in(p);
    std::string line;
    while (std::getline(in, line)) {
        if (line == "theme=dark") {
            return true;
        }
    }
    return false;
}

void save_dark(bool dark) {
    const auto p = config_path();
    if (p.empty()) {
        return;
    }
    std::error_code ec;
    std::filesystem::create_directories(p.parent_path(), ec);
    std::ofstream out(p, std::ios::trunc);
    out << "theme=" << (dark ? "dark" : "light") << "\n";
}

std::string pick_bridge() {
    if (const char* env = std::getenv("AIRDRIVER_CZ_BRIDGE"); env && env[0]) {
        return env;
    }
    if (access(kInstalledBridge, R_OK) == 0) {
        return kInstalledBridge;
    }
    return APP_BRIDGE_PATH;
}

std::string pick_python() {
    return access("/usr/bin/python3", X_OK) == 0 ? "/usr/bin/python3" : "python3";
}

std::vector<uint32_t> parse_keys(const char* spec) {
    std::vector<uint32_t> keys;
    if (!spec) {
        return keys;
    }
    std::string s(spec);
    size_t at = 0;
    while (at <= s.size()) {
        size_t comma = s.find(',', at);
        if (comma == std::string::npos) {
            comma = s.size();
        }
        std::string name = s.substr(at, comma - at);
        uint32_t code = 0;
        if (name == "up") code = LV_KEY_UP;
        else if (name == "down") code = LV_KEY_DOWN;
        else if (name == "left") code = LV_KEY_LEFT;
        else if (name == "right") code = LV_KEY_RIGHT;
        else if (name == "enter") code = LV_KEY_ENTER;
        else if (name == "esc") code = LV_KEY_ESC;
        else if (name == "tab") code = LV_KEY_NEXT;
        else if (name == "bs") code = LV_KEY_BACKSPACE;
        else if (name == "comma") code = ',';
        else if (name == "space") code = ' ';
        else if (name == "wait") code = kWaitKey;
        else if (name.size() == 1) code = static_cast<uint8_t>(name[0]);
        if (code) {
            keys.push_back(code);
        } else if (!name.empty()) {
            LOG_WARN("AIRDRIVER_CZ_KEYS: ignoring '{}'", name);
        }
        if (comma == s.size()) {
            break;
        }
        at = comma + 1;
    }
    return keys;
}

class Keys {
public:
    explicit Keys(ui::Panel& panel) : panel_(panel) {
        platform::set_global_key_listener(on_key, this);
    }
    ~Keys() { platform::clear_global_key_listener(on_key, this); }

private:
    static bool on_key(uint32_t key, const char*, bool long_pressed, void* user) {
        auto* self = static_cast<Keys*>(user);
        if (key == platform::kKeyPrintScreen) {
            if (!long_pressed) {
                const auto r = platform::screenshot::capture_active_screen();
                if (r.success) {
                    LOG_INFO("screenshot saved: {}", r.path);
                } else {
                    LOG_WARN("screenshot failed: {}", r.error);
                }
            }
            return true;
        }
        return self->panel_.key(key, long_pressed);
    }
    ui::Panel& panel_;
};

void dark_observer(lv_observer_t* observer, lv_subject_t* subject) {
    auto* last = static_cast<int*>(lv_observer_get_user_data(observer));
    const int now = lv_subject_get_int(subject);
    if (last && *last != now) {
        *last = now;
        save_dark(now != 0);
    }
}

#if !USE_DESKTOP
lv_display_t* init_device_display() {
    auto* display = lv_linux_fbdev_create();
    if (!display) {
        return nullptr;
    }
    if (lv_linux_fbdev_set_file(display, APP_FRAMEBUFFER_DEVICE) != LV_RESULT_OK) {
        lv_display_delete(display);
        return nullptr;
    }
    platform::init_key_input(display);
    return display;
}
#endif

} // namespace

int Application::run() {
    logger::Logger::init();
    logger::Logger::set_tag("airdriver-cz");
    lv_init();

    AssetManager assets;

    ui::Options opts;
    opts.python = pick_python();
    opts.bridge = pick_bridge();
    opts.dark = load_dark();
    if (const char* t = std::getenv("AIRDRIVER_CZ_THEME")) {
        opts.dark = std::string(t) == "dark";
    }
    if (const char* f = std::getenv("AIRDRIVER_CZ_ASK_PASSWORD")) {
        opts.force_password = std::string(f) == "1";
    }
    LOG_INFO("bridge: {} {}", opts.python, opts.bridge);

#if USE_DESKTOP
    DesktopSimulatorFrame frame(assets);
    lv_display_t* display = frame.display();
#else
    lv_display_t* display = init_device_display();
#endif
    if (!display) {
        LOG_ERROR("failed to initialise the display");
        return 1;
    }

    ui::apply_lvgl_theme(display, opts.dark, LV_FONT_DEFAULT);
    ui::Panel panel(assets, opts);
    panel.build();
    panel.start();
#if USE_DESKTOP
    frame.bind_dark_mode(panel.dark_subject());
#endif
    int last_dark = opts.dark ? 1 : 0;
    lv_observer_t* observer = lv_subject_add_observer(panel.dark_subject(), dark_observer, &last_dark);

    Keys keys(panel);

    const char* page = std::getenv("AIRDRIVER_CZ_PAGE");
    bool page_opened = page == nullptr;
    std::vector<uint32_t> replay = parse_keys(std::getenv("AIRDRIVER_CZ_KEYS"));
    size_t replayed = 0;
    int next_key_ms = 0;
    int shot_ms = 0;
    if (const char* s = std::getenv("AIRDRIVER_CZ_SHOT")) {
        shot_ms = std::max(1, std::atoi(s));
    }

    int elapsed = 0;
    int since_tick = 0;
    while (!panel.quit_requested()
#if USE_DESKTOP
           && frame.process_events()
#endif
    ) {
        lv_timer_handler();
        lv_delay_ms(5);
        elapsed += 5;
        since_tick += 5;
        if (since_tick >= 20) {
            since_tick = 0;
            panel.tick();
        }

        if (!page_opened && panel.loaded() && !panel.busy()) {
            page_opened = true;
            const std::string p(page);
            if (p == "lookup") panel.open_page(ui::Panel::Page::Lookup);
            else if (p == "device") panel.open_page(ui::Panel::Page::Device);
            else if (p == "detail") panel.open_detail();
            next_key_ms = elapsed + 250;
        }
        if (page_opened && panel.loaded() && replayed < replay.size() && !panel.busy() &&
            elapsed >= next_key_ms) {
            const uint32_t k = replay[replayed++];
            if (k == kWaitKey) {
                next_key_ms = elapsed + 1000;
            } else {
                panel.key(k, false);
                panel.tick();
                next_key_ms = elapsed + 200;
            }
        }
        if (shot_ms > 0 && elapsed >= shot_ms && page_opened && panel.loaded() && !panel.busy() &&
            replayed >= replay.size() && elapsed >= next_key_ms) {
            panel.tick();
            lv_timer_handler();
            lv_refr_now(nullptr);
            const auto r = platform::screenshot::capture_active_screen();
            if (r.success) {
                LOG_INFO("screenshot saved: {}", r.path);
            } else {
                LOG_WARN("screenshot failed: {}", r.error);
            }
            break;
        }
    }

    if (observer) {
        lv_observer_remove(observer);
    }
    return 0;
}

} // namespace app
