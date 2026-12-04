#include "panel.h"

#include "keys.h"
#include "logger.h"
#include "text.h"

#include <algorithm>
#include <dirent.h>
#include <thread>

#ifndef AIRDRIVER_CZ_VERSION
#define AIRDRIVER_CZ_VERSION "0.0.0"
#endif

namespace ui {

using core::text::Tone;
using Clock = std::chrono::steady_clock;

struct Panel::Job {
    std::string tag;
    std::vector<std::string> args;
    core::Proc proc;
    std::string out;
};

namespace {

constexpr size_t kLogLines = 5;
constexpr size_t kPasswordMax = 128;
constexpr int kDrawIntervalMs = 100;

lv_obj_t* bare(lv_obj_t* parent) {
    lv_obj_t* o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    return o;
}

lv_obj_t* rect(lv_obj_t* parent, int x, int y, int w, int h, lv_color_t bg) {
    lv_obj_t* o = bare(parent);
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, h);
    lv_obj_set_style_bg_color(o, bg, 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    return o;
}

lv_obj_t* text(lv_obj_t* parent, const std::string& s, const lv_font_t* font, lv_color_t color) {
    lv_obj_t* l = lv_label_create(parent);
    lv_label_set_text(l, s.c_str());
    lv_obj_set_style_text_font(l, font, 0);
    lv_obj_set_style_text_color(l, color, 0);
    return l;
}

// A label that wraps to the column's width (flex children).
lv_obj_t* para(lv_obj_t* col, const std::string& s, const lv_font_t* font, lv_color_t color) {
    lv_obj_t* l = text(col, s, font, color);
    lv_obj_set_width(l, lv_pct(100));
    lv_label_set_long_mode(l, LV_LABEL_LONG_MODE_WRAP);
    return l;
}

// A single line clipped with an ellipsis at a fixed width.
lv_obj_t* line(lv_obj_t* parent, const std::string& s, const lv_font_t* font, lv_color_t color,
               int x, int y, int w) {
    lv_obj_t* l = text(parent, s, font, color);
    lv_obj_set_pos(l, x, y);
    lv_obj_set_width(l, w);
    lv_label_set_long_mode(l, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_height(l, lv_font_get_line_height(font));
    return l;
}

lv_color_t tone_color(const Colors& c, Tone t) {
    switch (t) {
        case Tone::Good: return c.good;
        case Tone::Caution: return c.warn;
        case Tone::Bad: return c.bad;
        case Tone::Accent: return c.brass;
        default: return c.text2;
    }
}

// One stage of the readiness chain as a mark. Filled for proven, hollow for
// claimed, faint for pending, a filled error mark for no, dashed-looking
// (border colour) for unknown. Size is the square's side.
void stage_mark(lv_obj_t* parent, const Colors& c, const std::string& state, int x, int y, int size,
                bool round) {
    lv_obj_t* m = bare(parent);
    lv_obj_set_pos(m, x, y);
    lv_obj_set_size(m, size, size);
    lv_obj_set_style_radius(m, round ? LV_RADIUS_CIRCLE : 1, 0);
    const int bw = size >= 9 ? 2 : 1;
    if (state == "proven") {
        lv_obj_set_style_bg_color(m, c.shine, 0);
        lv_obj_set_style_bg_opa(m, LV_OPA_COVER, 0);
        lv_obj_set_style_border_color(m, c.brass, 0);
        lv_obj_set_style_border_width(m, 1, 0);
    } else if (state == "claimed") {
        lv_obj_set_style_border_color(m, c.brass, 0);
        lv_obj_set_style_border_width(m, bw, 0);
    } else if (state == "no") {
        lv_obj_set_style_bg_color(m, c.bad, 0);
        lv_obj_set_style_bg_opa(m, LV_OPA_COVER, 0);
    } else if (state == "pending") {
        lv_obj_set_style_border_color(m, c.text2, 0);
        lv_obj_set_style_border_width(m, 1, 0);
    } else {
        lv_obj_set_style_border_color(m, c.text_off, 0);
        lv_obj_set_style_border_width(m, 1, 0);
        lv_obj_set_style_border_opa(m, LV_OPA_70, 0);
    }
}

const char* state_word(const std::string& s) {
    if (s == "proven") return "proven";
    if (s == "claimed") return "claimed";
    if (s == "pending") return "not yet";
    if (s == "no") return "no";
    return "unknown";
}

std::string run_title(int kind) {
    switch (kind) {
        case 0: return "Install plan";
        case 1: return "Build plan";
        case 2: return "Radio test";
        case 3: return "Install tools";
        default: return "Rebuild drivers";
    }
}

std::string usb_signature() {
    DIR* d = opendir("/sys/bus/usb/devices");
    if (!d) {
        return "";
    }
    std::vector<std::string> names;
    while (dirent* e = readdir(d)) {
        if (e->d_name[0] != '.') {
            names.emplace_back(e->d_name);
        }
    }
    closedir(d);
    std::sort(names.begin(), names.end());
    std::string sig;
    for (const auto& n : names) {
        sig += n;
        sig += ',';
    }
    return sig;
}

} // namespace

// --------------------------------------------------------------------------
// lifecycle

Panel::Panel(app::AssetManager& assets, Options opts) : assets_(assets), opts_(std::move(opts)) {
    lv_subject_init_int(&dark_subject_, opts_.dark ? 1 : 0);
}

Panel::~Panel() {
    core::wipe(password_);
    if (run_proc_ && run_proc_->running()) {
        run_proc_->terminate();
    }
    // dark_subject_ is not deinitialised here: the simulator frame holds an
    // observer on it and removes that observer itself when it goes, after the
    // panel. Deinitialising it here freed that observer twice.
}

void Panel::build() {
    fonts_ = load_fonts(assets_);
    c_ = colors(opts_.dark);
    root_ = lv_screen_active();
    lv_obj_remove_flag(root_, LV_OBJ_FLAG_SCROLLABLE);
    rebuild();
}

void Panel::start() {
    request_snapshot(true);
}

void Panel::set_dark(bool dark) {
    if (dark == opts_.dark) {
        return;
    }
    opts_.dark = dark;
    c_ = colors(dark);
    apply_lvgl_theme(lv_display_get_default(), dark, fonts_.body);
    lv_subject_set_int(&dark_subject_, dark ? 1 : 0);
    mark_dirty();
    rebuild();
}

bool Panel::busy() const {
    return query_ != nullptr || pending_ != nullptr || want_snapshot_;
}

void Panel::open_page(Page p) {
    page_ = p;
    flow_ = Flow::None;
    if (p == Page::Device && !drivers_loaded_) {
        query("drivers", {"drivers"});
    }
    mark_dirty();
}

void Panel::open_detail() {
    if (selected()) {
        page_ = Page::Adapters;
        flow_ = Flow::Detail;
        mark_dirty();
    }
}

const core::Adapter* Panel::selected() const {
    if (cursor_ < 0 || cursor_ >= static_cast<int>(snap_.adapters.size())) {
        return nullptr;
    }
    return &snap_.adapters[static_cast<size_t>(cursor_)];
}

void Panel::toast(const std::string& t, int ms) {
    toast_ = t;
    toast_until_ = Clock::now() + std::chrono::milliseconds(ms);
    mark_dirty();
}

// --------------------------------------------------------------------------
// bridge

void Panel::query(const std::string& tag, std::vector<std::string> args) {
    auto job = std::make_unique<Job>();
    job->tag = tag;
    job->args = std::move(args);
    if (query_) {
        pending_ = std::move(job);   // the latest question wins
        return;
    }
    std::string err;
    if (!job->proc.start(core::text::user_argv(opts_.python, opts_.bridge, job->args), nullptr, err)) {
        job->out.clear();
        on_query_done(*job);
        return;
    }
    query_ = std::move(job);
}

void Panel::request_snapshot(bool with_internet) {
    want_internet_ = want_internet_ || with_internet;
    if (query_ && query_->tag == "snapshot") {
        want_snapshot_ = true;   // run again once this one is back
        return;
    }
    want_snapshot_ = false;
    std::vector<std::string> args{"snapshot"};
    if (!want_internet_) {
        args.push_back("--no-internet");
    }
    want_internet_ = false;
    query("snapshot", args);
}

void Panel::poll_jobs() {
    if (query_) {
        Job& j = *query_;
        const bool more = j.proc.poll([&](const std::string& l) {
            j.out += l;
            j.out += '\n';
        });
        if (!more) {
            std::unique_ptr<Job> done = std::move(query_);
            on_query_done(*done);
            if (pending_) {
                std::unique_ptr<Job> next = std::move(pending_);
                query(next->tag, next->args);
            } else if (want_snapshot_) {
                request_snapshot(false);
            }
        }
    }
    if (run_proc_) {
        const bool more = run_proc_->poll([this](const std::string& l) { on_run_line(l); });
        if (!more) {
            on_run_done();
        }
    }
}

void Panel::on_query_done(Job& job) {
    std::string body = job.out;
    while (!body.empty() && (body.back() == '\n' || body.back() == '\r')) {
        body.pop_back();
    }
    // A document is one line; take the last non-empty one in case anything
    // above it slipped onto stdout.
    const size_t nl = body.rfind('\n');
    if (nl != std::string::npos) {
        body = body.substr(nl + 1);
    }
    if (body.empty() && !job.proc.stderr_text().empty()) {
        LOG_WARN("bridge {} stderr: {}", job.tag, job.proc.stderr_text());
    }

    if (job.tag == "snapshot") {
        core::Snapshot s = core::parse_snapshot(body);
        if (s.ok) {
            if (s.device.internet) {
                last_internet_ = s.device.internet;
            } else {
                s.device.internet = last_internet_;
            }
            const size_t before = snap_.adapters.size();
            snap_ = std::move(s);
            // Keep the cursor on the same adapter across a refresh.
            int found = -1;
            for (size_t i = 0; i < snap_.adapters.size(); ++i) {
                if (snap_.adapters[i].usb_id == selected_id_) {
                    found = static_cast<int>(i);
                }
            }
            if (found >= 0) {
                cursor_ = found;
            } else {
                if (flow_ == Flow::Detail && !selected_id_.empty()) {
                    flow_ = Flow::None;
                    toast("The adapter was unplugged.");
                }
                cursor_ = std::clamp(cursor_, 0, std::max(0, static_cast<int>(snap_.adapters.size()) - 1));
            }
            if (const auto* a = selected()) {
                selected_id_ = a->usb_id;
            }
            if (snapshot_loaded_ && snap_.adapters.size() > before) {
                toast("Adapter plugged in.");
            }
        } else {
            snap_.ok = false;
            snap_.error = s.error.empty() ? "The bridge did not answer." : s.error;
        }
        snapshot_loaded_ = true;
    } else if (job.tag == "drivers") {
        drivers_ = core::parse_drivers(body);
        drivers_loaded_ = true;
    } else if (job.tag == "lookup") {
        lookup_ = core::parse_lookup(body);
        lookup_done_ = true;
        scroll_y_ = 0;
    } else if (job.tag == "plan") {
        plan_ = core::parse_plan(body);
        if (flow_ == Flow::Loading) {
            flow_ = Flow::Review;
            scroll_y_ = 0;
        }
    }
    mark_dirty();
}

void Panel::watch_hotplug() {
    const auto now = Clock::now();
    if (now < next_hotplug_) {
        return;
    }
    next_hotplug_ = now + std::chrono::seconds(1);
    const std::string sig = usb_signature();
    if (sig.empty()) {
        return;   // no sysfs: the simulator
    }
    if (usb_signature_.empty()) {
        usb_signature_ = sig;
        return;
    }
    if (sig != usb_signature_) {
        usb_signature_ = sig;
        // A driver install rebinds the device and changes this too; the run's
        // own end event carries the fresh verdict, so wait for it.
        if (flow_ != Flow::Running && flow_ != Flow::StopAsk) {
            request_snapshot(false);
        }
    }
}

void Panel::tick() {
    poll_jobs();
    watch_hotplug();
    if (!toast_.empty() && Clock::now() > toast_until_) {
        toast_.clear();
        esc_armed_ = false;
        mark_dirty();
    }
    if (flow_ == Flow::Running || flow_ == Flow::StopAsk) {
        // The elapsed clock moves even when the log is quiet.
        static Clock::time_point last_second{};
        if (Clock::now() - last_second > std::chrono::seconds(1)) {
            last_second = Clock::now();
            mark_dirty();
        }
    }
    if (dirty_ && Clock::now() - last_draw_ >= std::chrono::milliseconds(kDrawIntervalMs)) {
        rebuild();
    }
}

// --------------------------------------------------------------------------
// the run flow

std::vector<std::string> Panel::args_for(RunKind kind) const {
    switch (kind) {
        case RunKind::Install: return {"install", run_target_};
        case RunKind::Build: return {"install", run_target_, "--build"};
        case RunKind::Radio: return {run_target_};
        case RunKind::Tools: return {"tools"};
        case RunKind::Rebuild: return {"rebuild"};
    }
    return {};
}

void Panel::begin_plan(RunKind kind) {
    run_kind_ = kind;
    plan_ = core::Plan{};
    scroll_y_ = 0;
    if (kind == RunKind::Install || kind == RunKind::Build || kind == RunKind::Radio) {
        const auto* a = selected();
        if (!a) {
            return;
        }
        run_target_ = a->usb_id;
    }
    if (kind == RunKind::Radio) {
        // The radio test has no plan command: what it does is fixed, so the
        // review is written here and says exactly that.
        const auto* a = selected();
        plan_.ok = true;
        plan_.summary = "Test " + a->iface_name + " (" + a->iface_driver + ") for monitor mode and injection.";
        plan_.runnable = true;
        plan_.steps = {
            {"Take " + a->iface_name + " from NetworkManager", "radio", "nmcli device set " + a->iface_name + " managed no", true, false},
            {"Switch it to monitor mode and read the mode back", "radio", "iw dev " + a->iface_name + " set type monitor", true, false},
            {"Run an injection test (needs an access point nearby)", "radio", "aireplay-ng --test " + a->iface_name, true, true},
            {"Put it back in managed mode and hand it back", "radio", "nmcli device set " + a->iface_name + " managed yes", true, false},
        };
        if (!snap_.device.iw) {
            plan_.runnable = false;
            plan_.refusals.push_back("iw is not installed. Install the tools from the Device page first.");
        }
        if (!snap_.device.aircrack) {
            plan_.warnings.push_back("aircrack-ng is not installed, so injection will not be tested.");
        }
        plan_.warnings.push_back("The onboard " +
                                 (snap_.device.onboard.empty() ? std::string("Wi-Fi") : snap_.device.onboard[0].name) +
                                 " is never touched. A proof is kept per driver.");
        flow_ = Flow::Review;
        mark_dirty();
        return;
    }
    std::vector<std::string> args{"plan"};
    for (auto& s : args_for(kind)) {
        args.push_back(s);
    }
    loading_text_ = "Working out the plan...";
    flow_ = Flow::Loading;
    query("plan", args);
    mark_dirty();
}

bool Panel::passwordless_sudo() {
    core::Proc p;
    std::string err;
    if (!p.start(core::text::sudo_probe_argv(), nullptr, err)) {
        return false;
    }
    const auto deadline = Clock::now() + std::chrono::seconds(3);
    while (p.poll([](const std::string&) {})) {
        if (Clock::now() > deadline) {
            p.kill_hard();
            return false;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    return p.exit_code() == 0;
}

void Panel::confirm_run() {
    if (!plan_.runnable) {
        return;
    }
    std::vector<std::string> args{run_kind_ == RunKind::Radio ? "radio" : "run"};
    for (auto& s : args_for(run_kind_)) {
        args.push_back(s);
    }
    if (snap_.demo && !opts_.force_password) {
        // The simulator's bridge executes nothing, so it needs no root.
        disclosure_ = core::text::shell_line(core::text::user_argv(opts_.python, opts_.bridge, args));
        start_run(nullptr);
        return;
    }
    if (!snap_.demo && passwordless_sudo()) {
        disclosure_ = core::text::shell_line(core::text::sudo_argv(opts_.python, opts_.bridge, args, true));
        start_run(nullptr);
        return;
    }
    if (snap_.demo) {
        // Simulator with the password step forced: show what the device would
        // run. Nothing here runs as root, and the panel says so.
        disclosure_ = core::text::shell_line(
            core::text::sudo_argv("/usr/bin/python3", "/usr/lib/airdriver-cz/run.py", args, false));
    } else {
        disclosure_ = core::text::shell_line(core::text::sudo_argv(opts_.python, opts_.bridge, args, false));
    }
    core::wipe(password_);
    flow_ = Flow::Password;
    mark_dirty();
}

void Panel::start_run(std::string* password) {
    std::vector<std::string> args{run_kind_ == RunKind::Radio ? "radio" : "run"};
    for (auto& s : args_for(run_kind_)) {
        args.push_back(s);
    }
    std::vector<std::string> argv;
    if (snap_.demo) {
        argv = core::text::user_argv(opts_.python, opts_.bridge, args);
        if (password) {
            core::wipe(*password);   // never used in the simulator
        }
        password = nullptr;
    } else {
        argv = core::text::sudo_argv(opts_.python, opts_.bridge, args, password == nullptr);
    }
    run_ = RunState{};
    run_.began = Clock::now();
    run_.steps = static_cast<int>(plan_.steps.size());
    run_proc_ = std::make_unique<core::Proc>();
    std::string err;
    if (!run_proc_->start(argv, password, err)) {
        run_.failure = "Could not start the bridge: " + err;
        run_proc_.reset();
        flow_ = Flow::Result;
    } else {
        run_.started = true;
        flow_ = Flow::Running;
    }
    if (password) {
        core::wipe(*password);
    }
    mark_dirty();
}

void Panel::on_run_line(const std::string& l) {
    const core::RunEvent e = core::parse_event(l);
    const bool is_json = !l.empty() && l.front() == '{';
    if (!is_json && run_.step == 0 && !run_.got_end) {
        run_.pre_json += l + "\n";
    }
    switch (e.type) {
        case core::RunEvent::Type::Begin:
            if (e.steps > 0) {
                run_.steps = e.steps;
            }
            run_.title = e.text;
            break;
        case core::RunEvent::Type::Step:
            run_.step = e.step;
            if (e.steps > 0) {
                run_.steps = e.steps;
            }
            run_.title = e.text;
            break;
        case core::RunEvent::Type::Log:
            if (!e.text.empty()) {
                run_.log.push_back(e.text);
                if (run_.log.size() > kLogLines) {
                    run_.log.erase(run_.log.begin());
                }
            }
            break;
        case core::RunEvent::Type::End:
            run_.got_end = true;
            run_.end = e;
            break;
        default:
            break;
    }
    mark_dirty();
}

void Panel::on_run_done() {
    const int code = run_proc_ ? run_proc_->exit_code() : -1;
    const std::string err = run_proc_ ? run_proc_->stderr_text() : "";
    run_proc_.reset();
    if (!run_.got_end) {
        const std::string said = run_.pre_json + err;
        if (core::text::sudo_refused(said)) {
            run_.failure = "sudo did not accept the password, or this user may not use sudo.";
        } else if (code == 127) {
            run_.failure = "Could not start sudo or python3.";
        } else if (run_.stopped_by_user) {
            run_.failure = "Stopped before the bridge could report.";
        } else {
            run_.failure = "The bridge ended without a result (exit " + std::to_string(code) + ").";
            const size_t nl = err.find_last_not_of("\n");
            if (nl != std::string::npos) {
                const size_t start = err.rfind('\n', nl);
                run_.failure += " " + err.substr(start == std::string::npos ? 0 : start + 1,
                                                 nl - (start == std::string::npos ? 0 : start + 1) + 1);
            }
        }
    }
    flow_ = Flow::Result;
    scroll_y_ = 0;
    mark_dirty();
}

void Panel::finish_result() {
    const bool from_device = run_kind_ == RunKind::Tools || run_kind_ == RunKind::Rebuild;
    flow_ = from_device ? Flow::None : (selected() ? Flow::Detail : Flow::None);
    page_ = from_device ? Page::Device : Page::Adapters;
    drivers_loaded_ = false;
    request_snapshot(false);
    if (page_ == Page::Device) {
        query("drivers", {"drivers"});
    }
    mark_dirty();
}

// --------------------------------------------------------------------------
// keys

// dy > 0 moves further down the content. LVGL's scroll_by moves the content
// itself, so the sign flips.
void Panel::scroll(int dy) {
    if (!scroller_) {
        return;
    }
    lv_obj_scroll_by_bounded(scroller_, 0, -dy, LV_ANIM_OFF);
    scroll_y_ = lv_obj_get_scroll_y(scroller_);
    draw_scroll_hint();
}

bool Panel::key(uint32_t raw, bool long_pressed) {
    using namespace core::keys;
    const bool text_context = flow_ == Flow::Password || (flow_ == Flow::None && page_ == Page::Lookup);
    const uint32_t k = nav(raw, text_context ? Context::Text : Context::Navigate);
    const char letter = core::keys::letter(k);

    if (long_pressed) {
        if (k == kEsc && esc_armed_ && flow_ == Flow::None) {
            quit_ = true;
            return true;
        }
        return false;
    }

    switch (flow_) {
        case Flow::Password:
            if (k == kEsc) {
                core::wipe(password_);
                flow_ = Flow::Review;
            } else if (k == kEnter) {
                if (!password_.empty()) {
                    start_run(&password_);
                }
            } else if (k == kBackspace || k == kDel) {
                if (!password_.empty()) {
                    password_.back() = '\0';
                    password_.pop_back();
                }
            } else if (printable(k) && password_.size() < kPasswordMax) {
                password_.push_back(static_cast<char>(k));
            } else {
                return true;
            }
            mark_dirty();
            return true;

        case Flow::Running:
            if (k == kEsc) {
                flow_ = Flow::StopAsk;
                mark_dirty();
            }
            return true;

        case Flow::StopAsk:
            if (letter == 'y') {
                run_.stopped_by_user = true;
                if (run_proc_) {
                    run_proc_->terminate();
                }
                flow_ = Flow::Running;
                run_.log.push_back("Stopping...");
            } else if (letter == 'n' || k == kEsc) {
                flow_ = Flow::Running;
            }
            mark_dirty();
            return true;

        case Flow::Result:
            if (k == kEnter || k == kEsc) {
                finish_result();
            } else if (k == kUp || k == kDown) {
                scroll(k == kDown ? 24 : -24);
            }
            return true;

        case Flow::Review:
            if (letter == 'y' && plan_.runnable) {
                confirm_run();
            } else if (letter == 'n' || k == kEsc) {
                const bool from_device = run_kind_ == RunKind::Tools || run_kind_ == RunKind::Rebuild;
                flow_ = from_device ? Flow::None : Flow::Detail;
                mark_dirty();
            } else if (k == kUp || k == kDown) {
                scroll(k == kDown ? 24 : -24);
            }
            return true;

        case Flow::Loading:
            if (k == kEsc) {
                flow_ = run_kind_ == RunKind::Tools || run_kind_ == RunKind::Rebuild ? Flow::None : Flow::Detail;
                mark_dirty();
            }
            return true;

        case Flow::Detail: {
            const auto* a = selected();
            if (k == kEsc || k == kLeft) {
                flow_ = Flow::None;
            } else if (k == kUp || k == kDown) {
                scroll(k == kDown ? 24 : -24);
                return true;
            } else if (k == kTab) {
                open_page(Page::Lookup);
            } else if (letter == 'i' && a && a->assessment.can_install) {
                begin_plan(RunKind::Install);
            } else if (letter == 'b' && a && a->assessment.can_build) {
                begin_plan(RunKind::Build);
            } else if (letter == 't' && a && !a->iface_name.empty()) {
                begin_plan(RunKind::Radio);
            } else {
                return true;
            }
            mark_dirty();
            return true;
        }

        case Flow::None:
            break;
    }

    // Top-level pages.
    if (k == kTab) {
        open_page(page_ == Page::Adapters ? Page::Lookup : page_ == Page::Lookup ? Page::Device : Page::Adapters);
        return true;
    }
    if (k == kEsc) {
        if (page_ == Page::Lookup && !lookup_text_.empty()) {
            lookup_text_.clear();
            lookup_done_ = false;
            mark_dirty();
            return true;
        }
        esc_armed_ = true;
        toast("Hold Esc to exit", 1800);
        return true;
    }

    if (page_ == Page::Adapters) {
        const int n = static_cast<int>(snap_.adapters.size());
        if ((k == kUp || k == kDown) && n > 0) {
            cursor_ = (cursor_ + (k == kUp ? n - 1 : 1)) % n;
            selected_id_ = snap_.adapters[static_cast<size_t>(cursor_)].usb_id;
            mark_dirty();
        } else if ((k == kEnter || k == kRight) && n > 0) {
            open_detail();
        } else if (letter == 'r') {
            request_snapshot(true);
            toast("Reading again...", 1200);
        }
        return true;
    }

    if (page_ == Page::Lookup) {
        if (k == kEnter) {
            if (lookup_text_.size() >= 2) {
                lookup_done_ = false;
                query("lookup", {"lookup", lookup_text_});
                mark_dirty();
            }
        } else if (k == kBackspace || k == kDel) {
            if (!lookup_text_.empty()) {
                lookup_text_.pop_back();
                mark_dirty();
            }
        } else if (k == kUp || k == kDown) {
            scroll(k == kDown ? 24 : -24);
        } else if (printable(k) && lookup_text_.size() < 40) {
            lookup_text_.push_back(static_cast<char>(k));
            mark_dirty();
        }
        return true;
    }

    if (page_ == Page::Device) {
        if (k == kUp || k == kDown) {
            scroll(k == kDown ? 24 : -24);
        } else if (letter == 't') {
            begin_plan(RunKind::Tools);
        } else if (letter == 'r') {
            begin_plan(RunKind::Rebuild);
        } else if (letter == 'd') {
            set_dark(!opts_.dark);
        }
        return true;
    }
    return false;
}

// --------------------------------------------------------------------------
// drawing

lv_obj_t* Panel::scroll_column(lv_obj_t* parent, int y, int h) {
    lv_obj_t* col = bare(parent);
    lv_obj_set_pos(col, 0, y);
    lv_obj_set_size(col, view::kScreenWidth, h);
    lv_obj_add_flag(col, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_scrollbar_mode(col, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_flex_flow(col, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_left(col, view::kPad, 0);
    lv_obj_set_style_pad_right(col, view::kPad + 4, 0);
    lv_obj_set_style_pad_top(col, 4, 0);
    lv_obj_set_style_pad_bottom(col, 6, 0);
    lv_obj_set_style_pad_row(col, 3, 0);
    scroller_ = col;
    return col;
}

void Panel::draw_scroll_hint() {
    if (!scroller_) {
        return;
    }
    if (scroll_track_) {
        lv_obj_delete(scroll_track_);
        scroll_track_ = nullptr;
    }
    const int32_t top = lv_obj_get_scroll_top(scroller_);
    const int32_t bottom = lv_obj_get_scroll_bottom(scroller_);
    const int32_t h = lv_obj_get_height(scroller_);
    const int32_t total = top + h + bottom;
    if (total <= h + 2) {
        return;
    }
    const int32_t y0 = lv_obj_get_y(scroller_);
    scroll_track_ = rect(content_, view::kScreenWidth - 4, y0 + 2, 2, h - 4, c_.border);
    const int32_t th = std::max<int32_t>(10, (h - 4) * h / total);
    const int32_t ty = (h - 4 - th) * top / std::max<int32_t>(1, top + bottom);
    rect(scroll_track_, 0, ty, 2, th, c_.brass);
}

void Panel::rebuild() {
    dirty_ = false;
    last_draw_ = Clock::now();

    // Same view: keep the reader's place. A different view starts at the top.
    std::string key = std::to_string(static_cast<int>(page_)) + ":" + std::to_string(static_cast<int>(flow_));
    if (scroller_ && lv_obj_is_valid(scroller_) && key == view_key_) {
        scroll_y_ = lv_obj_get_scroll_y(scroller_);
    } else if (key != view_key_) {
        scroll_y_ = 0;
    }
    view_key_ = key;
    scroller_ = nullptr;
    scroll_track_ = nullptr;   // deleted with everything else below

    lv_obj_clean(root_);
    lv_obj_set_style_bg_color(root_, c_.body, 0);
    lv_obj_set_style_bg_opa(root_, LV_OPA_COVER, 0);

    header_ = rect(root_, 0, 0, view::kScreenWidth, view::kHeaderHeight, c_.bar);
    content_ = bare(root_);
    lv_obj_set_pos(content_, 0, view::kContentTop);
    lv_obj_set_size(content_, view::kScreenWidth, view::kContentHeight);
    footer_ = rect(root_, 0, view::kScreenHeight - view::kFooterHeight, view::kScreenWidth,
                   view::kFooterHeight, c_.bar);

    draw_header();
    switch (flow_) {
        case Flow::Detail: draw_detail(scroll_column(content_, 0, view::kContentHeight)); break;
        case Flow::Loading: draw_loading(content_); break;
        case Flow::Review: draw_review(scroll_column(content_, 0, view::kContentHeight)); break;
        case Flow::Password: draw_password(content_); break;
        case Flow::Running: draw_running(content_); break;
        case Flow::StopAsk: draw_stop_ask(content_); break;
        case Flow::Result: draw_result(scroll_column(content_, 0, view::kContentHeight)); break;
        case Flow::None:
            if (page_ == Page::Adapters) {
                draw_adapters(content_);
            } else if (page_ == Page::Lookup) {
                draw_lookup(content_);
            } else {
                draw_device(scroll_column(content_, 0, view::kContentHeight));
            }
            break;
    }
    draw_footer();

    if (scroller_) {
        lv_obj_update_layout(scroller_);
        if (scroll_y_ > 0) {
            lv_obj_scroll_to_y(scroller_, scroll_y_, LV_ANIM_OFF);
        }
        draw_scroll_hint();
    }
}

void Panel::draw_header() {
    rect(header_, 0, view::kHeaderHeight - 1, view::kScreenWidth, 1, c_.border);
    lv_obj_t* word = text(header_, "AirDriver", fonts_.title, c_.text);
    lv_obj_set_pos(word, view::kPad, 3);

    const char* names[] = {"Adapters", "Lookup", "Device"};
    int x = 92;
    for (int i = 0; i < 3; ++i) {
        const bool on = static_cast<int>(page_) == i;
        lv_obj_t* t = text(header_, names[i], on ? fonts_.strong : fonts_.small, on ? c_.text : c_.text2);
        lv_obj_set_pos(t, x, 5);
        lv_obj_update_layout(t);
        const int w = lv_obj_get_width(t);
        if (on) {
            rect(header_, x, view::kHeaderHeight - 3, w, 2, c_.shine);
        }
        x += w + 12;
    }

    if (snap_.demo) {
        lv_obj_t* badge = bare(header_);
        lv_obj_set_style_border_color(badge, c_.brass, 0);
        lv_obj_set_style_border_width(badge, 1, 0);
        lv_obj_set_style_radius(badge, 2, 0);
        lv_obj_set_style_pad_hor(badge, 4, 0);
        lv_obj_set_style_pad_ver(badge, 0, 0);
        lv_obj_set_size(badge, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
        lv_obj_t* t = text(badge, "DEMO", fonts_.mono, c_.brass);
        (void)t;
        lv_obj_align(badge, LV_ALIGN_RIGHT_MID, -view::kPad, -1);
    } else if (busy()) {
        lv_obj_t* t = text(header_, "reading", fonts_.mono, c_.text2);
        lv_obj_align(t, LV_ALIGN_RIGHT_MID, -view::kPad, -1);
    }
}

void Panel::draw_footer() {
    rect(footer_, 0, 0, view::kScreenWidth, 1, c_.border);
    lv_obj_t* row = bare(footer_);
    lv_obj_set_pos(row, view::kPad, 2);
    lv_obj_set_size(row, view::kScreenWidth - 2 * view::kPad, view::kFooterHeight - 2);
    lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(row, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(row, 3, 0);

    if (!toast_.empty()) {
        text(row, toast_, fonts_.tiny, c_.text);
        return;
    }

    std::vector<std::pair<std::string, std::string>> hints;
    const auto* a = selected();
    switch (flow_) {
        case Flow::Detail:
            if (a && a->assessment.can_install) hints.push_back({"I", "install"});
            if (a && a->assessment.can_build) hints.push_back({"B", "build"});
            if (a && !a->iface_name.empty()) hints.push_back({"T", "radio test"});
            hints.push_back({"\xE2\x86\x91\xE2\x86\x93", "scroll"});
            hints.push_back({"Esc", "back"});
            break;
        case Flow::Loading: hints = {{"Esc", "cancel"}}; break;
        case Flow::Review:
            if (plan_.runnable) hints = {{"Y", "run"}, {"N", "cancel"}};
            else hints = {{"Esc", "back"}};
            hints.push_back({"\xE2\x86\x91\xE2\x86\x93", "scroll"});
            break;
        case Flow::Password: hints = {{"Enter", "run"}, {"Esc", "cancel"}}; break;
        case Flow::Running: hints = {{"Esc", "stop"}}; break;
        case Flow::StopAsk: hints = {{"Y", "stop"}, {"N", "keep going"}}; break;
        case Flow::Result: hints = {{"Enter", "done"}}; break;
        case Flow::None:
            if (page_ == Page::Adapters) {
                if (!snap_.adapters.empty()) {
                    hints = {{"\xE2\x86\x91\xE2\x86\x93", "select"}, {"Enter", "open"}};
                }
                hints.push_back({"R", "refresh"});
                hints.push_back({"Tab", "page"});
            } else if (page_ == Page::Lookup) {
                hints = {{"Enter", "look up"}, {"\xE2\x86\x91\xE2\x86\x93", "scroll"}, {"Tab", "page"}};
            } else {
                hints = {{"T", "tools"}, {"R", "rebuild"}, {"D", opts_.dark ? "light" : "dark"},
                         {"Tab", "page"}};
            }
            break;
    }
    for (size_t i = 0; i < hints.size(); ++i) {
        text(row, hints[i].first, fonts_.mono, c_.brass);
        lv_obj_t* l = text(row, hints[i].second, fonts_.tiny, c_.text2);
        if (i + 1 < hints.size()) {
            lv_obj_set_style_margin_right(l, 7, 0);
        }
    }
}

void Panel::draw_loading(lv_obj_t* area) {
    lv_obj_t* t = text(area, loading_text_.empty() ? "Reading..." : loading_text_, fonts_.body, c_.text2);
    lv_obj_center(t);
}

void Panel::draw_adapters(lv_obj_t* area) {
    if (!snapshot_loaded_) {
        lv_obj_t* t = text(area, "Reading the adapters...", fonts_.body, c_.text2);
        lv_obj_center(t);
        return;
    }
    if (!snap_.ok) {
        lv_obj_t* col = scroll_column(area, 0, view::kContentHeight);
        para(col, "The bridge did not answer", fonts_.title, c_.bad);
        para(col, snap_.error, fonts_.small, c_.text2);
        para(col, "Press R to try again. The bridge lives in /usr/lib/airdriver-cz.", fonts_.small, c_.text2);
        return;
    }
    if (snap_.adapters.empty()) {
        lv_obj_t* col = scroll_column(area, 0, view::kContentHeight);
        lv_obj_set_style_pad_top(col, 10, 0);
        para(col, "No adapter plugged in", fonts_.title, c_.text);
        para(col, "Plug a Wi-Fi adapter into the USB-A port. This list updates by itself.",
             fonts_.small, c_.text2);
        if (!snap_.device.onboard.empty()) {
            const auto& o = snap_.device.onboard[0];
            para(col, "The board's own " + o.name + " (" + o.driver + ") is not listed and is never touched.",
                 fonts_.small, c_.text2);
        }
        return;
    }

    const int n = static_cast<int>(snap_.adapters.size());
    int first = 0;
    if (n > view::kRowsVisible) {
        first = std::clamp(cursor_ - view::kRowsVisible / 2, 0, n - view::kRowsVisible);
    }
    for (int r = 0; r < view::kRowsVisible && first + r < n; ++r) {
        const int i = first + r;
        const auto& a = snap_.adapters[static_cast<size_t>(i)];
        const int y = r * view::kRowHeight;
        const bool on = i == cursor_;
        lv_obj_t* row = bare(area);
        lv_obj_set_pos(row, 0, y);
        lv_obj_set_size(row, view::kScreenWidth, view::kRowHeight);
        if (on) {
            lv_obj_set_style_bg_color(row, c_.card, 0);
            lv_obj_set_style_bg_opa(row, LV_OPA_COVER, 0);
            rect(row, 0, 0, 3, view::kRowHeight, c_.shine);
        }
        if (!on && r + 1 < view::kRowsVisible && i + 1 < n && i + 1 != cursor_) {
            rect(row, view::kPad, view::kRowHeight - 1, view::kScreenWidth - 2 * view::kPad, 1, c_.border);
        }
        const auto& as = a.assessment;
        line(row, a.title, on ? fonts_.strong : fonts_.body, c_.text, 10, 1, 222);
        lv_obj_t* v = text(row, core::text::verdict_word(as.verdict), fonts_.strong,
                           tone_color(c_, core::text::verdict_tone(as.verdict)));
        lv_obj_align(v, LV_ALIGN_TOP_RIGHT, -view::kPad, 1);

        std::string meta = a.usb_id;
        const std::string drv = !a.iface_driver.empty() ? a.iface_driver : as.driver;
        if (!drv.empty()) meta += "  " + drv;
        if (!a.iface_name.empty()) meta += "  " + a.iface_name;
        line(row, meta, fonts_.mono, c_.text2, 10, 14, 230);

        const int mark = 6, gap = 3;
        const int chain_w = 6 * mark + 5 * gap;
        int x = view::kScreenWidth - view::kPad - chain_w;
        for (size_t s = 0; s < 6; ++s) {
            const std::string st = s < as.stages.size() ? as.stages[s].state : "unknown";
            stage_mark(row, c_, st, x, 16, mark, false);
            x += mark + gap;
        }
    }
    if (n > view::kRowsVisible) {
        // Where the visible rows sit in the list.
        const int h = view::kContentHeight - 4;
        const int th = std::max(10, h * view::kRowsVisible / n);
        const int ty = (h - th) * first / std::max(1, n - view::kRowsVisible);
        lv_obj_t* track = rect(area, view::kScreenWidth - 3, 2, 2, h, c_.border);
        rect(track, 0, ty, 2, th, c_.brass);
    }
}

void Panel::draw_detail(lv_obj_t* col) {
    const auto* a = selected();
    if (!a) {
        para(col, "No adapter selected.", fonts_.body, c_.text2);
        return;
    }
    const auto& as = a->assessment;
    para(col, a->title, fonts_.title, c_.text);
    std::string meta = a->usb_id + "  " + (a->transport.empty() ? "usb" : a->transport);
    if (a->chip) meta += "  " + a->chip->id;
    para(col, meta, fonts_.mono, c_.text2);

    // The readiness chain: six stages, each proven, claimed, or not yet.
    lv_obj_t* chain = bare(col);
    lv_obj_set_size(chain, lv_pct(100), 30);
    const int w = view::kScreenWidth - 2 * view::kPad - 4;
    const int step = w / 6;
    for (size_t s = 0; s < 6; ++s) {
        const std::string st = s < as.stages.size() ? as.stages[s].state : "unknown";
        const std::string lbl = s < as.stages.size() ? as.stages[s].label : "";
        const int cx = static_cast<int>(s) * step + step / 2;
        if (s > 0) {
            const std::string prev = as.stages[s - 1].state;
            const bool both = prev == "proven" && st == "proven";
            rect(chain, cx - step + 7, 7, step - 14, both ? 2 : 1, both ? c_.brass : c_.border);
        }
        stage_mark(chain, c_, st, cx - 6, 1, 12, true);
        lv_obj_t* l = text(chain, lbl, fonts_.tiny, st == "proven" || st == "claimed" ? c_.text : c_.text2);
        lv_obj_update_layout(l);
        lv_obj_set_pos(l, cx - lv_obj_get_width(l) / 2, 16);
    }

    lv_obj_t* verdict = para(col, std::string(core::text::verdict_word(as.verdict)), fonts_.strong,
                             tone_color(c_, core::text::verdict_tone(as.verdict)));
    lv_obj_set_style_margin_top(verdict, 2, 0);
    para(col, as.headline, fonts_.body, c_.text);
    if (!as.detail.empty()) {
        para(col, as.detail, fonts_.small, c_.text2);
    }
    for (const auto& caution : as.cautions) {
        para(col, caution, fonts_.small, c_.warn);
    }

    lv_obj_t* h = para(col, "Stages", fonts_.strong, c_.text);
    lv_obj_set_style_margin_top(h, 4, 0);
    for (const auto& s : as.stages) {
        para(col, s.label + " - " + state_word(s.state) + (s.detail.empty() ? "" : ": " + s.detail),
             fonts_.tiny, c_.text2);
    }

    if (a->chip) {
        const auto& c = *a->chip;
        lv_obj_t* hc = para(col, "Chipset", fonts_.strong, c_.text);
        lv_obj_set_style_margin_top(hc, 4, 0);
        para(col, c.name.rfind(c.vendor, 0) == 0 ? c.name : c.vendor + " " + c.name, fonts_.small, c_.text);
        std::string bits = c.wifi;
        if (!c.band.empty()) bits += (bits.empty() ? "" : ", ") + c.band;
        if (!bits.empty()) para(col, bits, fonts_.small, c_.text2);
        std::string caps = std::string("Monitor mode: ") + (c.monitor_mode ? "claimed" : "no") +
                           ". Injection: " +
                           (c.injection ? (*c.injection ? "claimed" : "no") : "unknown");
        if (!c.injection_quality.empty()) caps += " (" + c.injection_quality + ")";
        para(col, caps + ".", fonts_.small, c_.text2);
    } else if (!a->contested_note.empty()) {
        para(col, a->contested_note, fonts_.small, c_.warn);
    }

    if (!a->kernel_claims.empty()) {
        std::string k;
        for (const auto& kc : a->kernel_claims) {
            if (!k.empty()) k += ", ";
            k += kc.module + (kc.exact ? "" : " (by class)");
        }
        lv_obj_t* hk = para(col, "In-kernel drivers that claim it", fonts_.strong, c_.text);
        lv_obj_set_style_margin_top(hk, 4, 0);
        para(col, k, fonts_.mono, c_.text);
        para(col, snap_.kernel_source == "modules.alias"
                      ? "From this kernel's modules.alias."
                      : "From the reference table for " + snap_.kernel_table + ".",
             fonts_.tiny, c_.text2);
    }
    if (a->firmware_state == "missing" || a->firmware_state == "partial") {
        std::string m;
        for (const auto& f : a->firmware_missing) {
            if (!m.empty()) m += ", ";
            m += f;
        }
        para(col, "Missing firmware: " + m, fonts_.mono, c_.warn);
    }
}

void Panel::draw_review(lv_obj_t* col) {
    para(col, run_title(static_cast<int>(run_kind_)), fonts_.title, c_.text);
    if (!plan_.ok) {
        para(col, plan_.error.empty() ? "No plan came back." : plan_.error, fonts_.body, c_.bad);
        return;
    }
    if (!plan_.summary.empty()) {
        para(col, plan_.summary, fonts_.body, c_.text);
    }
    if (!plan_.method.empty()) {
        para(col, "Method: " + plan_.method, fonts_.mono, c_.text2);
    }
    for (const auto& r : plan_.refusals) {
        para(col, "Refused: " + r, fonts_.small, c_.bad);
    }
    int i = 1;
    for (const auto& s : plan_.steps) {
        lv_obj_t* row = bare(col);
        lv_obj_set_size(row, lv_pct(100), LV_SIZE_CONTENT);
        lv_obj_t* n = text(row, std::to_string(i++), fonts_.mono, c_.brass);
        lv_obj_set_pos(n, 0, 1);
        lv_obj_t* t = text(row, s.title + (s.optional ? " (optional)" : ""), fonts_.small, c_.text);
        lv_obj_set_pos(t, 14, 0);
        lv_obj_set_width(t, view::kScreenWidth - 2 * view::kPad - 4 - 14 - 28);
        lv_label_set_long_mode(t, LV_LABEL_LONG_MODE_WRAP);
        if (s.privileged) {
            lv_obj_t* root = text(row, "root", fonts_.mono, c_.text2);
            lv_obj_align(root, LV_ALIGN_TOP_RIGHT, 0, 1);
        }
    }
    for (const auto& r : plan_.risks) {
        para(col, r, fonts_.small, c_.warn);
    }
    for (const auto& w : plan_.warnings) {
        para(col, w, fonts_.small, c_.text2);
    }
    if (plan_.step_timeout_min > 0 && run_kind_ == RunKind::Build) {
        para(col, "A step may take up to " + std::to_string(plan_.step_timeout_min) +
                      " minutes on this board before it is stopped.",
             fonts_.small, c_.text2);
    }
    if (plan_.needs_reboot) {
        para(col, "A reboot is needed afterwards.", fonts_.small, c_.warn);
    }
}

void Panel::draw_password(lv_obj_t* area) {
    lv_obj_t* col = scroll_column(area, 0, view::kContentHeight);
    para(col, "Password for sudo", fonts_.title, c_.text);
    para(col, "This runs as root, exactly as shown:", fonts_.small, c_.text2);
    para(col, disclosure_, fonts_.mono, c_.text);

    lv_obj_t* field = bare(col);
    lv_obj_set_size(field, lv_pct(100), 22);
    lv_obj_set_style_bg_color(field, c_.card, 0);
    lv_obj_set_style_bg_opa(field, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(field, c_.brass, 0);
    lv_obj_set_style_border_width(field, 1, 0);
    lv_obj_set_style_radius(field, 2, 0);
    lv_obj_set_style_margin_top(field, 2, 0);
    std::string dots;
    for (size_t i = 0; i < std::min<size_t>(password_.size(), 28); ++i) {
        dots += "\xE2\x97\x8F";   // filled circle, in the mono face
    }
    lv_obj_t* d = text(field, dots, fonts_.mono_md, c_.text);
    lv_obj_align(d, LV_ALIGN_LEFT_MID, 6, 0);
    lv_obj_update_layout(d);
    rect(field, 6 + lv_obj_get_width(d) + 1, 5, 1, 12, c_.brass);   // caret

    para(col, "It goes to sudo on standard input and is wiped from memory straight after.",
         fonts_.tiny, c_.text2);
    if (snap_.demo) {
        para(col, "Simulator: this is the device's command. Nothing runs as root here.", fonts_.tiny,
             c_.brass);
    }
}

void Panel::draw_running(lv_obj_t* area) {
    const long secs = std::chrono::duration_cast<std::chrono::seconds>(Clock::now() - run_.began).count();
    std::string head = run_.steps > 0 && run_.step > 0
                           ? "Step " + std::to_string(run_.step) + " of " + std::to_string(run_.steps)
                           : "Starting";
    lv_obj_t* h = text(area, head, fonts_.mono, c_.text2);
    lv_obj_set_pos(h, view::kPad, 4);
    lv_obj_t* e = text(area, core::text::elapsed(secs), fonts_.mono, c_.text2);
    lv_obj_align(e, LV_ALIGN_TOP_RIGHT, -view::kPad, 4);
    line(area, run_.title.empty() ? run_title(static_cast<int>(run_kind_)) : run_.title, fonts_.title,
         c_.text, view::kPad, 17, view::kScreenWidth - 2 * view::kPad);

    const int bw = view::kScreenWidth - 2 * view::kPad;
    lv_obj_t* track = rect(area, view::kPad, 37, bw, 4, c_.button);
    lv_obj_set_style_radius(track, 2, 0);
    if (run_.steps > 0) {
        const int done = std::max(0, run_.step - 1);
        const int fw = bw * done / run_.steps + (run_.step > 0 ? bw / (run_.steps * 3) : 0);
        lv_obj_t* fill = rect(track, 0, 0, std::min(bw, std::max(2, fw)), 4, c_.shine);
        lv_obj_set_style_radius(fill, 2, 0);
    }

    lv_obj_t* logbox = rect(area, view::kPad, 47, bw, view::kContentHeight - 51, c_.card);
    lv_obj_set_style_radius(logbox, 2, 0);
    const int lh = lv_font_get_line_height(fonts_.mono) + 1;
    int y = 3;
    for (const auto& l : run_.log) {
        line(logbox, l, fonts_.mono, c_.text2, 5, y, bw - 10);
        y += lh;
    }
    if (run_.log.empty()) {
        line(logbox, "Waiting for output...", fonts_.mono, c_.text2, 5, y, bw - 10);
    }
}

void Panel::draw_stop_ask(lv_obj_t* area) {
    lv_obj_t* col = scroll_column(area, 0, view::kContentHeight);
    lv_obj_set_style_pad_top(col, 10, 0);
    para(col, "Stop this run?", fonts_.title, c_.text);
    para(col, "The bridge stops the current step and reports back.", fonts_.small, c_.text2);
    para(col, "If it was installing a package, run 'sudo dpkg --configure -a' before the next install.",
         fonts_.small, c_.warn);
    para(col, "The run keeps going while this question is up.", fonts_.tiny, c_.text2);
}

void Panel::draw_result(lv_obj_t* col) {
    const auto& e = run_.end;
    const bool ok = run_.failure.empty() && e.ok;
    const bool stopped = e.code == "stopped" || run_.stopped_by_user;
    std::string head = ok ? "Done" : stopped ? "Stopped" : e.refused ? "Refused" : "Did not finish";
    para(col, head, fonts_.title, ok ? c_.good : stopped ? c_.warn : c_.bad);

    if (!run_.failure.empty()) {
        para(col, run_.failure, fonts_.body, c_.text);
        if (run_.failure.find("sudo") != std::string::npos) {
            para(col, "Nothing was changed.", fonts_.small, c_.text2);
        }
        return;
    }
    if (e.code == "needs_root") {
        para(col, "The bridge did not run as root, so it changed nothing.", fonts_.body, c_.text);
    } else if (!e.text.empty()) {
        para(col, e.text, fonts_.body, c_.text);
    }

    if (run_kind_ == RunKind::Radio && e.code.empty()) {
        para(col, std::string("Monitor mode: ") + (e.monitor ? "proven" : "not working"), fonts_.body,
             e.monitor ? c_.good : c_.bad);
        std::string inj = e.injection == "working" ? "proven" :
                          e.injection == "no_ap" ? "not tested (no access point answered)" :
                          e.injection == "failed" ? "failed" : "not tested";
        para(col, "Injection: " + inj, fonts_.body, e.injection == "working" ? c_.good : c_.text);
    }
    if (!e.verdict.empty()) {
        std::string v = e.verdict == "gone" ? "The adapter is gone" :
                        std::string("Verdict now: ") + core::text::verdict_word(e.verdict);
        para(col, v, fonts_.strong, tone_color(c_, core::text::verdict_tone(e.verdict)));
    }
    if (!e.headline.empty()) {
        para(col, e.headline, fonts_.small, c_.text);
    }
    if (e.needs_reboot) {
        para(col, "Reboot to finish.", fonts_.small, c_.warn);
    }
    for (const auto& n : e.notes) {
        para(col, n, fonts_.small, c_.text2);
    }
    if (ok && e.text.empty() && e.verdict.empty() && run_kind_ != RunKind::Radio) {
        const std::string what = !plan_.summary.empty() ? plan_.summary : run_title(static_cast<int>(run_kind_));
        para(col, what, fonts_.body, c_.text);
        if (run_.steps > 0) {
            para(col, "All " + std::to_string(run_.steps) + " steps finished.", fonts_.small, c_.text2);
        }
    }
    if (!run_.log.empty()) {
        lv_obj_t* h = para(col, ok ? "Output" : "Last output", fonts_.strong, c_.text);
        lv_obj_set_style_margin_top(h, 4, 0);
        for (const auto& l : run_.log) {
            para(col, l, fonts_.mono, c_.text2);
        }
    }
}

void Panel::draw_lookup(lv_obj_t* area) {
    lv_obj_t* field = bare(area);
    lv_obj_set_pos(field, view::kPad, 5);
    lv_obj_set_size(field, view::kScreenWidth - 2 * view::kPad, 22);
    lv_obj_set_style_bg_color(field, c_.card, 0);
    lv_obj_set_style_bg_opa(field, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(field, c_.brass, 0);
    lv_obj_set_style_border_width(field, 1, 0);
    lv_obj_set_style_radius(field, 2, 0);
    if (lookup_text_.empty()) {
        lv_obj_t* ph = text(field, "vid:pid or a name, like 0bda:8812", fonts_.small, c_.text2);
        lv_obj_align(ph, LV_ALIGN_LEFT_MID, 8, 0);
        rect(field, 6, 5, 1, 12, c_.brass);
    } else {
        lv_obj_t* t = text(field, lookup_text_, fonts_.mono_md, c_.text);
        lv_obj_align(t, LV_ALIGN_LEFT_MID, 6, 0);
        lv_obj_update_layout(t);
        rect(field, 6 + lv_obj_get_width(t) + 1, 5, 1, 12, c_.brass);
    }

    lv_obj_t* col = scroll_column(area, 30, view::kContentHeight - 30);
    if (query_ && query_->tag == "lookup") {
        para(col, "Looking...", fonts_.small, c_.text2);
        return;
    }
    if (!lookup_done_) {
        para(col, "Type a USB id from the adapter's label or lsusb, or part of a chipset or "
                  "product name. Enter looks it up in AirDriver's database and in this kernel.",
             fonts_.small, c_.text2);
        return;
    }
    if (!lookup_.ok) {
        para(col, lookup_.error, fonts_.small, c_.bad);
        return;
    }
    if (lookup_.matches.empty()) {
        para(col, "Not in AirDriver's database.", fonts_.body, c_.text);
        if (!lookup_.kernel_claims.empty()) {
            std::string k;
            for (const auto& kc : lookup_.kernel_claims) {
                if (!k.empty()) k += ", ";
                k += kc.module;
            }
            para(col, "This kernel still claims it: " + k, fonts_.small, c_.good);
        } else if (lookup_.by_id) {
            para(col, "No in-kernel driver claims it either.", fonts_.small, c_.text2);
        }
        if (!lookup_.contested_note.empty()) {
            para(col, lookup_.contested_note, fonts_.small, c_.warn);
        }
        return;
    }
    for (const auto& m : lookup_.matches) {
        const bool named = m.name.rfind(m.vendor, 0) == 0;
        lv_obj_t* name = para(col, named ? m.name : m.vendor + " " + m.name, fonts_.strong, c_.text);
        lv_obj_set_style_margin_top(name, 3, 0);
        std::string bits = m.id;
        if (!m.wifi.empty()) bits += "  " + m.wifi;
        if (!m.band.empty()) bits += "  " + m.band;
        para(col, bits, fonts_.mono, c_.text2);
        if (!m.kernel_here.empty()) {
            para(col, "This kernel: " + m.kernel_here, fonts_.small, c_.good);
        } else {
            para(col, "This kernel: no driver; needs an out-of-tree build", fonts_.small, c_.warn);
        }
        std::string caps = std::string("Monitor ") + (m.monitor_mode ? "claimed" : "no") + ", injection " +
                           (m.injection ? (*m.injection ? "claimed" : "no") : "unknown");
        if (!m.injection_quality.empty()) caps += " (" + m.injection_quality + ")";
        para(col, caps, fonts_.small, c_.text2);
        if (!m.examples.empty()) {
            std::string ex;
            for (const auto& x : m.examples) {
                if (!ex.empty()) ex += ", ";
                ex += x;
            }
            para(col, ex, fonts_.tiny, c_.text2);
        }
    }
    para(col, lookup_.kernel_source == "modules.alias" ? "Kernel answers come from this kernel."
                                                         : "Kernel answers come from the reference table for " +
                                                               lookup_.kernel_table + ".",
         fonts_.tiny, c_.text2);
}

void Panel::draw_device(lv_obj_t* col) {
    const auto& d = snap_.device;
    auto row = [&](const std::string& k, const std::string& v, bool mono, lv_color_t color) {
        lv_obj_t* r = bare(col);
        lv_obj_set_size(r, lv_pct(100), LV_SIZE_CONTENT);
        lv_obj_t* kl = text(r, k, fonts_.small, c_.text2);
        lv_obj_set_pos(kl, 0, 0);
        lv_obj_t* vl = text(r, v, mono ? fonts_.mono : fonts_.small, color);
        lv_obj_set_pos(vl, 84, mono ? 1 : 0);
        lv_obj_set_width(vl, view::kScreenWidth - 2 * view::kPad - 4 - 84);
        lv_label_set_long_mode(vl, LV_LABEL_LONG_MODE_WRAP);
    };
    auto have = [&](bool v) { return v ? c_.text : c_.warn; };

    if (!snapshot_loaded_) {
        para(col, "Reading the device...", fonts_.body, c_.text2);
        return;
    }
    row("Board", d.model.empty() ? "unknown" : d.model, false, c_.text);
    row("Kernel", d.kernel, true, c_.text);
    row("System", d.distro, false, c_.text);
    std::string mem = core::text::megabytes(d.mem_total_mb);
    mem += d.swap_total_mb && *d.swap_total_mb > 0 ? ", swap " + core::text::megabytes(d.swap_total_mb) : ", no swap";
    row("Memory", mem, true, c_.text);
    row("Disk free", core::text::megabytes(d.disk_free_mb), true, c_.text);
    row("Headers", core::text::yes_no(d.headers), false, have(d.headers));
    row("Build tools", core::text::yes_no(d.build_tools), false, have(d.build_tools));
    row("DKMS", d.dkms ? "yes" : "no (installed with a build)", false, c_.text);
    row("iw", core::text::yes_no(d.iw), false, have(d.iw));
    row("aircrack-ng", core::text::yes_no(d.aircrack), false, have(d.aircrack));
    row("Internet", core::text::tri(d.internet), false, d.internet.value_or(true) ? c_.text : c_.warn);
    for (const auto& o : d.onboard) {
        row("Onboard", o.name + " " + o.driver + " (" + o.bus + "), protected", true, c_.text);
    }
    row("Kernel table", snap_.kernel_source == "modules.alias" ? "this kernel's modules.alias"
                                                               : "reference, " + snap_.kernel_table,
        false, c_.text);
    row("Database", std::to_string(snap_.db_families) + " chipsets, " + std::to_string(snap_.db_ids) + " USB ids",
        false, c_.text);

    if (!d.build_risks.empty()) {
        lv_obj_t* h = para(col, "Before building a driver", fonts_.strong, c_.text);
        lv_obj_set_style_margin_top(h, 4, 0);
        for (const auto& r : d.build_risks) {
            para(col, r, fonts_.small, c_.warn);
        }
    }

    lv_obj_t* h = para(col, "DKMS drivers", fonts_.strong, c_.text);
    lv_obj_set_style_margin_top(h, 4, 0);
    if (!drivers_loaded_) {
        para(col, "Reading...", fonts_.small, c_.text2);
    } else if (!drivers_.ok) {
        para(col, drivers_.error, fonts_.small, c_.bad);
    } else if (drivers_.drivers.empty()) {
        para(col, drivers_.messages.empty() ? "None installed." : drivers_.messages[0], fonts_.small, c_.text2);
    } else {
        for (const auto& dv : drivers_.drivers) {
            para(col, dv.name + " " + dv.version + (dv.loaded ? ", loaded" : "") +
                          (dv.built_for_running_kernel ? "" : ", not built for this kernel"),
                 fonts_.mono, dv.built_for_running_kernel ? c_.text : c_.warn);
        }
        for (const auto& m : drivers_.messages) {
            para(col, m, fonts_.small, c_.text2);
        }
    }

    lv_obj_t* colophon = para(col,
                              std::string("AirDriver for Cardputer Zero ") + AIRDRIVER_CZ_VERSION +
                                  ", engine " + snap_.engine_version + ", bridge " + snap_.bridge_version +
                                  ". Set in Inter and JetBrains Mono, both under the SIL Open Font License.",
                              fonts_.tiny, c_.text2);
    lv_obj_set_style_margin_top(colophon, 6, 0);
}

} // namespace ui
