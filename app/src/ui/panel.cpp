#include "panel.h"

#include "keys.h"
#include "logger.h"
#include "text.h"
#include "usbsw_frames.h"
#include "watch.h"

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
    Clock::time_point started{};
    bool timed_out = false;
};

namespace {

constexpr size_t kLogLines = 5;
constexpr size_t kPasswordMax = 128;
constexpr int kDrawIntervalMs = 100;
// A plan has to have been on screen this long before Y runs it. A key aimed
// at the screen before must not approve a plan nobody has read.
constexpr int kReviewSettleMs = 350;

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

lv_color_t tone_tint(const Colors& c, Tone t) {
    switch (t) {
        case Tone::Good: return c.tint_good;
        case Tone::Caution: return c.tint_warn;
        case Tone::Bad: return c.tint_bad;
        case Tone::Accent: return c.tint_brass;
        default: return c.tint_plain;
    }
}

// A quiet rounded surface that stacks its children, full width of a column.
lv_obj_t* card(lv_obj_t* col, lv_color_t bg, int pad = 7) {
    lv_obj_t* o = bare(col);
    lv_obj_set_size(o, lv_pct(100), LV_SIZE_CONTENT);
    lv_obj_set_style_bg_color(o, bg, 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(o, 6, 0);
    lv_obj_set_style_pad_all(o, pad, 0);
    lv_obj_set_style_pad_row(o, 2, 0);
    lv_obj_set_flex_flow(o, LV_FLEX_FLOW_COLUMN);
    return o;
}

// A section starts with a small spaced capital label in brass: the only
// structure a long page needs. No boxes around sections.
lv_obj_t* section(lv_obj_t* col, const std::string& title, const Fonts& f, const Colors& c) {
    std::string up;
    for (char ch : title) {
        up.push_back(ch >= 'a' && ch <= 'z' ? static_cast<char>(ch - 32) : ch);
    }
    lv_obj_t* l = para(col, up, f.tiny, c.brass);
    lv_obj_set_style_text_letter_space(l, 1, 0);
    lv_obj_set_style_margin_top(l, 7, 0);
    return l;
}

// A state word on its own tint: the verdict in the list, a root step.
lv_obj_t* chip(lv_obj_t* parent, const std::string& word, const lv_font_t* font, lv_color_t fg, lv_color_t bg) {
    lv_obj_t* o = bare(parent);
    lv_obj_set_size(o, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_set_style_bg_color(o, bg, 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(o, 3, 0);
    lv_obj_set_style_pad_hor(o, 5, 0);
    lv_obj_set_style_pad_ver(o, 0, 0);
    text(o, word, font, fg);
    return o;
}

// A key drawn as the key: a face with a hairline edge sitting on a darker
// base one pixel taller, so it reads as a cap seen from the front, like the
// Cardputer's own keyboard.
lv_obj_t* keycap(lv_obj_t* parent, const std::string& k, const lv_font_t* font, const Colors& c) {
    lv_obj_t* base = bare(parent);
    lv_obj_set_size(base, LV_SIZE_CONTENT, 14);
    lv_obj_set_style_bg_color(base, c.border, 0);
    lv_obj_set_style_bg_opa(base, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(base, 3, 0);
    lv_obj_t* face = bare(base);
    lv_obj_set_size(face, LV_SIZE_CONTENT, 13);
    lv_obj_set_style_bg_color(face, c.button, 0);
    lv_obj_set_style_bg_opa(face, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(face, c.border, 0);
    lv_obj_set_style_border_width(face, 1, 0);
    lv_obj_set_style_radius(face, 3, 0);
    lv_obj_set_style_pad_hor(face, 4, 0);
    lv_obj_t* t = text(face, k, font, c.text);
    lv_obj_align(t, LV_ALIGN_LEFT_MID, 0, 0);
    return base;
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
        case 4: return "Rebuild drivers";
        case 6: return "Turn Bluetooth off";
        case 7: return "Restart";
        default: return "Undo what was added";
    }
}

// The USB-SW slider, moving: the device's real side edge (frames built from
// photos of it, usbsw_frames.c) with the white slider going from USB to HUB
// and the green light coming on when it gets there. The same picture the
// P4wnP1 panel's welcome tour uses, run the other way, because an adapter
// needs the opposite position.
//
// One animation drives it: a value 0..kSwitchLoop ms, repeating, mapped to
// hold-left / slide / hold-right, and the image's source set to the frame for
// that moment (only when it changes). The image is the animation's object, so
// deleting the page deletes the animation with it.
constexpr int32_t kSwitchLoop = 3400;   // one full loop, ms
constexpr int32_t kSwitchHold = 1000;   // red only: still on USB
constexpr int32_t kSwitchSlide = 420;   // the slider moving right
// A question to the bridge is answered in seconds. One that is still open
// after this long is stuck on something outside the app (a kernel lock, a
// dead disk), and a panel that waits for it shows a stale page for ever.
constexpr int kQueryLimitSeconds = 30;
constexpr int kSettlePollSeconds = 5;   // how often to look again while a driver is starting an adapter

// The empty list is not idle: the port is being watched. A ring that swells
// and fades round the drawn socket says so without a word.
void pulse_cb(void* var, int32_t t) {
    auto* ring = static_cast<lv_obj_t*>(var);
    const int32_t grow = (t * 10) / 1000;                 // 0..10 px each side
    lv_obj_set_size(ring, 34 + 2 * grow, 14 + 2 * grow);
    lv_obj_align(ring, LV_ALIGN_CENTER, 0, 0);
    lv_obj_set_style_border_opa(ring, static_cast<lv_opa_t>(200 - (t * 200) / 1000), 0);
}

void switch_anim_cb(void* var, int32_t t) {
    auto* img = static_cast<lv_obj_t*>(var);
    int frame = USBSW_FRAME_COUNT - 1;   // arrived: green lit
    if (t < kSwitchHold) {
        frame = 0;
    } else if (t < kSwitchHold + kSwitchSlide) {
        frame = 1 + ((t - kSwitchHold) * (USBSW_SLIDE_FRAMES - 1)) / kSwitchSlide;
        frame = std::min(frame, USBSW_SLIDE_FRAMES - 1);
    }
    const void* src = &usbsw_frames[frame];
    if (lv_image_get_src(img) != src) {
        lv_image_set_src(img, src);
    }
}

lv_obj_t* usb_switch(lv_obj_t* parent) {
    // The frames carry their own alpha (the device is cut out of the photo),
    // so the page's colour shows around it in light and dark mode alike.
    lv_obj_t* img = lv_image_create(parent);
    lv_image_set_src(img, &usbsw_frames[0]);
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, img);
    lv_anim_set_exec_cb(&a, switch_anim_cb);
    lv_anim_set_values(&a, 0, kSwitchLoop);
    lv_anim_set_duration(&a, kSwitchLoop);
    lv_anim_set_path_cb(&a, lv_anim_path_linear);
    lv_anim_set_repeat_count(&a, LV_ANIM_REPEAT_INFINITE);
    lv_anim_start(&a);
    return img;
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
    return query_ != nullptr || !queue_.empty() || want_snapshot_;
}

// Every step ran, and the adapter the run was for is still not working.
bool Panel::run_unproven() const {
    const bool installs = run_kind_ == RunKind::Install || run_kind_ == RunKind::Build;
    return run_.failure.empty() && run_.end.ok && installs && !run_.end.verdict.empty() &&
           run_.end.verdict != "working";
}

std::string Panel::state_line() const {
    static const char* const pages[] = {"adapters", "lookup", "device"};
    static const char* const flows[] = {"none", "detail", "loading", "review", "password",
                                        "running", "stop-ask", "result"};
    static const char* const kinds[] = {"install", "build", "radio", "tools", "rebuild", "restore", "btoff", "restart"};
    std::string s = std::string("page=") + pages[static_cast<int>(page_)] +
                    " flow=" + flows[static_cast<int>(flow_)] +
                    " run=" + kinds[static_cast<int>(run_kind_)] +
                    " plan=" + (plan_.ok ? plan_.method : "-") +
                    " digest=" + (plan_.digest.empty() ? "-" : plan_.digest) +
                    " stopping=" + (run_.stopped_by_user ? "1" : "0") +
                    " adapters=" + std::to_string(snap_.adapters.size()) +
                    " port=" + (!snap_.device.usb_a_on ? "-" : *snap_.device.usb_a_on ? "on" : "off") +
                    " fault=" + std::to_string(snap_.device.usb_fault) +
                    " theme=" + (opts_.dark ? "dark" : "light");
    if (flow_ == Flow::Result) {
        s += std::string(" end=") + (!run_.failure.empty() ? "failure" : run_unproven() ? "unproven"
                                     : run_.end.ok ? "ok"
                                     : run_.end.code.empty() ? "not-ok" : run_.end.code);
    }
    return s;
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
        // One bridge at a time (each is a Python start on one small core), in
        // the order asked. A newer question of the same kind replaces the
        // older one still waiting; a question of another kind never does, so
        // a hotplug re-read cannot throw away the plan someone is waiting for.
        queue_.erase(std::remove_if(queue_.begin(), queue_.end(),
                                    [&](const std::unique_ptr<Job>& q) { return q->tag == tag; }),
                     queue_.end());
        queue_.push_back(std::move(job));
        return;
    }
    std::string err;
    if (!job->proc.start(core::text::user_argv(opts_.python, opts_.bridge, job->args), nullptr, err)) {
        job->out.clear();
        on_query_done(*job);
        return;
    }
    job->started = Clock::now();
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
        bool more = j.proc.poll([&](const std::string& l) {
            j.out += l;
            j.out += '\n';
        });
        const auto waited = Clock::now() - j.started;
        if (more && !j.timed_out && waited > std::chrono::seconds(kQueryLimitSeconds)) {
            LOG_WARN("bridge {} did not answer in {} s: stopped", j.tag, kQueryLimitSeconds);
            j.timed_out = true;
            j.out.clear();
            j.proc.kill_hard();
        } else if (more && j.timed_out && waited > std::chrono::seconds(kQueryLimitSeconds + 3)) {
            more = false;   // it will not even die: go on without it
        }
        if (!more) {
            std::unique_ptr<Job> done = std::move(query_);
            on_query_done(*done);
            if (want_snapshot_) {
                request_snapshot(false);
            }
            if (!query_ && !queue_.empty()) {
                std::unique_ptr<Job> next = std::move(queue_.front());
                queue_.pop_front();
                query(next->tag, std::move(next->args));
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
            std::vector<std::pair<std::string, std::string>> before;   // id, verdict
            for (const auto& a : snap_.adapters) {
                before.emplace_back(a.usb_id, a.assessment.verdict);
            }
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
            // Say what the watch found: an adapter arriving, leaving, or
            // settling into working or not, without a key having been pressed.
            if (snapshot_loaded_) {
                auto was = [&](const std::string& id) -> const std::string* {
                    for (const auto& b : before) {
                        if (b.first == id) return &b.second;
                    }
                    return nullptr;
                };
                std::string news;
                for (const auto& a : snap_.adapters) {
                    const std::string* v = was(a.usb_id);
                    if (!v) {
                        news = "Found " + a.title;
                    } else if (*v != a.assessment.verdict && a.assessment.verdict == "working") {
                        news = a.title + " is working";
                    } else if (*v != a.assessment.verdict && a.assessment.verdict == "stuck") {
                        news = "USB port is stuck: restart needed";
                    } else if (*v == "starting" && a.assessment.verdict == "failing") {
                        news = a.title + " did not start";
                    }
                }
                if (news.empty() && snap_.adapters.size() < before.size() && flow_ == Flow::None) {
                    news = "Adapter unplugged";
                }
                if (!news.empty()) {
                    toast(news);
                }
            }
        } else {
            snap_.ok = false;
            snap_.error = job.timed_out ? "Reading the adapters took too long and was stopped."
                          : s.error.empty() ? "The bridge did not answer." : s.error;
        }
        snapshot_loaded_ = true;
        last_snapshot_ = Clock::now();
    } else if (job.tag == "drivers") {
        drivers_ = core::parse_drivers(body);
        drivers_loaded_ = true;
    } else if (job.tag == "lookup") {
        lookup_ = core::parse_lookup(body);
        lookup_done_ = true;
        scroll_y_ = 0;
    } else if (job.tag == "plan") {
        // Only the answer to the question on screen counts. Install, Esc,
        // Build in quick succession leaves the install plan's answer arriving
        // under the Build title; shown, Y would have run a build nobody saw.
        if (flow_ == Flow::Loading && job.args == plan_args_) {
            plan_ = core::parse_plan(body);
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
    const std::string sig = core::bus_signature();
    if (sig.empty()) {
        return;   // no sysfs: the simulator
    }
    if (usb_signature_.empty()) {
        usb_signature_ = sig;
        return;
    }
    // A driver install rebinds the device and changes the bus too; the run's
    // own end event carries the fresh verdict, so wait for it.
    const bool busy = flow_ == Flow::Running || flow_ == Flow::StopAsk;
    if (sig != usb_signature_) {
        usb_signature_ = sig;
        // The bus changed: a device came or went, a driver bound or let go,
        // an interface appeared. Read again now, and twice more shortly: the
        // kernel names a new device before it has finished describing it.
        rechecks_left_ = 2;
        next_recheck_ = now + std::chrono::seconds(3);
        if (!busy) {
            request_snapshot(false);
        }
        return;
    }
    if (busy) {
        return;
    }
    if (rechecks_left_ > 0 && now >= next_recheck_) {
        --rechecks_left_;
        next_recheck_ = now + std::chrono::seconds(5);
        request_snapshot(false);
        return;
    }
    // An adapter whose driver is still starting it settles without anything
    // on the bus changing name. While one is on the list, keep looking.
    const bool watching = flow_ == Flow::None || flow_ == Flow::Detail;
    if (watching && now - last_snapshot_ >= std::chrono::seconds(kSettlePollSeconds)) {
        for (const auto& a : snap_.adapters) {
            if (a.assessment.verdict == "starting") {
                request_snapshot(false);
                break;
            }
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
        case RunKind::Restore: return {"restore"};
        case RunKind::BtOff: return {"btoff", run_target_};
        case RunKind::Restart: return {"restart"};
    }
    return {};
}

// What a run executes: the bridge's `run` (or `radio`) with the same target as
// the plan, and the digest of the plan that was on screen, so the bridge
// refuses if what it would do now is not what was approved.
std::vector<std::string> Panel::run_args() const {
    std::vector<std::string> args{run_kind_ == RunKind::Radio ? "radio" : "run"};
    for (auto& s : args_for(run_kind_)) {
        args.push_back(s);
    }
    if (run_kind_ != RunKind::Radio && !plan_.digest.empty()) {
        args.push_back("--expect");
        args.push_back(plan_.digest);
    }
    return args;
}

// What the radio test wants and this board does not have: iw to run at all,
// aircrack-ng for the injection half.
bool Panel::tools_missing() const {
    return !snap_.device.iw || !snap_.device.aircrack;
}

void Panel::begin_plan(RunKind kind, bool for_adapter) {
    run_kind_ = kind;
    from_adapter_ = (kind == RunKind::Tools || kind == RunKind::Restart) && for_adapter;
    plan_ = core::Plan{};
    plan_args_.clear();
    scroll_y_ = 0;
    if (kind == RunKind::Install || kind == RunKind::Build || kind == RunKind::Radio ||
        kind == RunKind::BtOff) {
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
            plan_.refusals.push_back("iw is not installed, and the test cannot run without it. Press I to install it.");
        }
        if (!snap_.device.aircrack) {
            plan_.warnings.push_back(snap_.device.iw
                                         ? "aircrack-ng is not installed, so injection will not be tested. Press I to install it first."
                                         : "aircrack-ng is not installed either: I installs both.");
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
    plan_args_ = args;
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
    const std::vector<std::string> args = run_args();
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
    const std::vector<std::string> args = run_args();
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

// Runs started from the Device page go back to it.
bool Panel::from_device() const {
    return ((run_kind_ == RunKind::Tools || run_kind_ == RunKind::Restart) && !from_adapter_) ||
           run_kind_ == RunKind::Rebuild ||
           run_kind_ == RunKind::Restore;
}

void Panel::finish_result() {
    const bool from_device = this->from_device();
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

bool Panel::key(uint32_t raw, bool long_pressed, bool repeat) {
    using namespace core::keys;
    const bool text_context = flow_ == Flow::Password || (flow_ == Flow::None && page_ == Page::Lookup);
    const uint32_t k = nav(raw, text_context ? Context::Text : Context::Navigate);
    const char letter = core::keys::letter(k);

    if (repeat) {
        // A held key repeats only where repeating is plainly what the hand
        // wants: moving through a list or a long page, and erasing. Every
        // command and every answer is one press, one decision.
        const bool moves = !text_context && (k == kUp || k == kDown);
        const bool erases = text_context && (k == kBackspace || k == kDel);
        if (long_pressed || (!moves && !erases)) {
            return true;
        }
    }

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
            } else if (k == kUp || k == kDown) {
                scroll(k == kDown ? 24 : -24);   // the Fn arrows; F and X are letters here
                return true;
            } else {
                return true;
            }
            mark_dirty();
            return true;

        case Flow::Running:
            if (k == kEsc && !run_.stopped_by_user) {   // already stopping: nothing left to ask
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
                if (run_.log.size() > kLogLines) {
                    run_.log.erase(run_.log.begin());
                }
            } else if (letter == 'n' || k == kEsc) {
                flow_ = Flow::Running;
            }
            mark_dirty();
            return true;

        case Flow::Result:
            if (k == kEnter || k == kEsc) {
                finish_result();
            } else if (letter == 'i' && run_kind_ == RunKind::Radio && tools_missing() && selected()) {
                // The test ran short of a tool: install it from here.
                begin_plan(RunKind::Tools, true);
            } else if (letter == 'r' && restart_due()) {
                // The run asked for a restart: offer it, reviewed like any plan.
                begin_plan(RunKind::Restart, !from_device());
            } else if (k == kUp || k == kDown) {
                scroll(k == kDown ? 24 : -24);
            }
            return true;

        case Flow::Review:
            if (letter == 'y' && plan_.runnable) {
                // The plan must be what is on screen, and have been there long
                // enough to be the thing this Y answers.
                const bool shown = view_key_ == std::to_string(static_cast<int>(page_)) + ":" +
                                                    std::to_string(static_cast<int>(flow_)) &&
                                   Clock::now() - view_since_ >= std::chrono::milliseconds(kReviewSettleMs);
                if (shown) {
                    confirm_run();
                }
            } else if (letter == 'i' && run_kind_ == RunKind::Radio && tools_missing()) {
                begin_plan(RunKind::Tools, true);
            } else if (letter == 'n' || k == kEsc) {
                flow_ = from_device() ? Flow::None : Flow::Detail;
                mark_dirty();
            } else if (k == kUp || k == kDown) {
                scroll(k == kDown ? 24 : -24);
            }
            return true;

        case Flow::Loading:
            if (k == kEsc) {
                flow_ = from_device() ? Flow::None : Flow::Detail;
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
            } else if (k == kEnter && a && a->assessment.can_install) {
                begin_plan(RunKind::Install);
            } else if (k == kEnter && a && bt_off_first(*a)) {
                begin_plan(RunKind::BtOff);
            } else if (k == kEnter && a && restart_first(*a)) {
                begin_plan(RunKind::Restart, true);
            } else if (k == kEnter && a && !a->iface_name.empty()) {
                begin_plan(RunKind::Radio);
            } else if (letter == 'k' && a && a->assessment.can_bt_off) {
                begin_plan(RunKind::BtOff);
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
            if (repeat && cursor_ == (k == kUp ? 0 : n - 1)) {
                return true;   // a held key stops at the end; a fresh press wraps
            }
            cursor_ = (cursor_ + (k == kUp ? n - 1 : 1)) % n;
            selected_id_ = snap_.adapters[static_cast<size_t>(cursor_)].usb_id;
            mark_dirty();
        } else if ((k == kEnter || k == kRight) && n > 0) {
            open_detail();
        } else if (letter == 'r') {
            request_snapshot(true);
            toast("Reading again...", 1200);
        } else if (letter == 'd') {
            // Light or dark from the first page too, not only from Device.
            set_dark(!opts_.dark);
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
        } else if (letter == 'u') {
            begin_plan(RunKind::Restore);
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
    lv_obj_set_style_pad_top(col, 6, 0);
    lv_obj_set_style_pad_bottom(col, 8, 0);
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
    scroll_track_ = rect(content_, view::kScreenWidth - 4, y0 + 3, 2, h - 6, c_.border);
    lv_obj_set_style_radius(scroll_track_, 1, 0);
    const int32_t th = std::max<int32_t>(12, (h - 6) * h / total);
    const int32_t ty = (h - 6 - th) * top / std::max<int32_t>(1, top + bottom);
    lv_obj_t* thumb = rect(scroll_track_, 0, ty, 2, th, c_.brass);
    lv_obj_set_style_radius(thumb, 1, 0);
}

bool Panel::scrolls() const {
    if (!scroller_) {
        return false;
    }
    return lv_obj_get_scroll_top(scroller_) > 0 || lv_obj_get_scroll_bottom(scroller_) > 0;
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
    if (key != view_key_) {
        view_since_ = last_draw_;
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

    if (scroller_) {
        lv_obj_update_layout(scroller_);
        if (scroll_y_ > 0) {
            lv_obj_scroll_to_y(scroller_, scroll_y_, LV_ANIM_OFF);
        }
        draw_scroll_hint();
    }
    draw_footer();
}

void Panel::draw_header() {
    rect(header_, 0, view::kHeaderHeight - 1, view::kScreenWidth, 1, c_.border);
    lv_obj_t* word = text(header_, "AirDriver", fonts_.serif, c_.text);
    lv_obj_set_pos(word, view::kPad, 1);

    const char* names[] = {"Adapters", "Lookup", "Device"};
    int x = 94;
    for (int i = 0; i < 3; ++i) {
        const bool on = static_cast<int>(page_) == i;
        lv_obj_t* t = text(header_, names[i], on ? fonts_.strong : fonts_.small, on ? c_.text : c_.text2);
        lv_obj_set_pos(t, x, 4);
        lv_obj_update_layout(t);
        const int w = lv_obj_get_width(t);
        if (on) {
            lv_obj_t* u = rect(header_, x, view::kHeaderHeight - 3, w, 2, c_.shine);
            lv_obj_set_style_radius(u, 1, 0);
        }
        x += w + 12;
    }

    if (snap_.demo) {
        lv_obj_t* badge = chip(header_, "DEMO", fonts_.mono, c_.brass, c_.tint_brass);
        lv_obj_align(badge, LV_ALIGN_RIGHT_MID, -view::kPad, -1);
    } else if (busy()) {
        lv_obj_t* t = text(header_, "reading", fonts_.mono, c_.text2);
        lv_obj_align(t, LV_ALIGN_RIGHT_MID, -view::kPad, -1);
    }
}

void Panel::draw_footer() {
    rect(footer_, 0, 0, view::kScreenWidth, 1, c_.border);
    lv_obj_t* row = bare(footer_);
    lv_obj_set_pos(row, view::kPad, 1);
    lv_obj_set_size(row, view::kScreenWidth - 2 * view::kPad, view::kFooterHeight - 1);
    lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(row, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(row, 4, 0);

    if (!toast_.empty()) {
        lv_obj_t* dot = bare(row);
        lv_obj_set_size(dot, 5, 5);
        lv_obj_set_style_radius(dot, LV_RADIUS_CIRCLE, 0);
        lv_obj_set_style_bg_color(dot, c_.shine, 0);
        lv_obj_set_style_bg_opa(dot, LV_OPA_COVER, 0);
        text(row, toast_, fonts_.small, c_.text);
        return;
    }

    const char* arrows = "\xE2\x86\x91\xE2\x86\x93";
    std::vector<std::pair<std::string, std::string>> hints;
    const auto* a = selected();
    switch (flow_) {
        case Flow::Detail: {
            const char* primary = detail_primary();
            if (primary) hints.push_back({"Enter", primary});
            if (a && a->assessment.can_build) hints.push_back({"B", "build"});
            if (a && !a->iface_name.empty() && std::string(primary ? primary : "") != "test radio")
                hints.push_back({"T", "test radio"});
            if (a && a->assessment.can_bt_off && !bt_off_first(*a)) hints.push_back({"K", "Bluetooth off"});
            if (scrolls() && hints.size() < 3) hints.push_back({arrows, "read"});
            hints.push_back({"Esc", "back"});
            break;
        }
        case Flow::Loading: hints = {{"Esc", "cancel"}}; break;
        case Flow::Review:
            if (plan_.runnable) hints = {{"Y", "run it"}, {"N", "cancel"}};
            else hints = {{"Esc", "back"}};
            if (run_kind_ == RunKind::Radio && tools_missing()) {
                hints.insert(hints.begin() + (plan_.runnable ? 1 : 0), {"I", "install tools"});
            }
            if (scrolls()) hints.push_back({arrows, "read"});
            break;
        case Flow::Password:
            hints = {{"Enter", "run"}, {"Esc", "cancel"}};
            if (scrolls()) hints.push_back({arrows, "read"});
            break;
        case Flow::Running:
            if (run_.stopped_by_user) {
                // No key does anything now, so none is drawn.
                text(row, "Stopping: waiting for the step to end", fonts_.tiny, c_.text2);
                return;
            }
            hints = {{"Esc", "stop"}};
            break;
        case Flow::StopAsk: hints = {{"Y", "stop"}, {"N", "keep going"}}; break;
        case Flow::Result:
            hints = {{"Enter", "done"}};
            if (run_kind_ == RunKind::Radio && tools_missing() && a) hints.push_back({"I", "install tools"});
            if (restart_due()) hints.push_back({"R", "restart"});
            if (scrolls()) hints.push_back({arrows, "read"});
            break;
        case Flow::None:
            if (page_ == Page::Adapters) {
                if (!snap_.adapters.empty()) {
                    if (snap_.adapters.size() > 1) hints.push_back({arrows, "choose"});
                    hints.push_back({"Enter", "open"});
                }
                // Five keys do not fit beside "choose". R still reads again;
                // the line above the foot already says the list keeps itself
                // up to date, so it is the one that gives way.
                if (snap_.adapters.size() <= 1) hints.push_back({"R", "refresh"});
                hints.push_back({"D", opts_.dark ? "light" : "dark"});
                hints.push_back({"Tab", "next"});
            } else if (page_ == Page::Lookup) {
                hints = {{"Enter", "look up"}};
                if (!lookup_text_.empty()) hints.push_back({"Esc", "clear"});
                if (scrolls()) hints.push_back({arrows, "read"});
                hints.push_back({"Tab", "next page"});
            } else {
                // Only the keys that would do something now. Every key still
                // works; one with nothing to do opens a plan that says so.
                const auto& d = snap_.device;
                if (snapshot_loaded_ && !(d.iw && d.aircrack)) hints.push_back({"T", "tools"});
                if (drivers_loaded_ && !drivers_.drivers.empty()) hints.push_back({"R", "rebuild"});
                if (snap_.added.any()) hints.push_back({"U", "undo"});
                const bool reads = scrolls();
                if (hints.size() + (reads ? 1 : 0) < 4) {
                    hints.push_back({"D", opts_.dark ? "light" : "dark"});
                }
                if (reads) hints.push_back({arrows, "read"});
                hints.push_back({"Tab", "next"});
            }
            break;
    }
    for (size_t i = 0; i < hints.size(); ++i) {
        keycap(row, hints[i].first, fonts_.mono, c_);
        lv_obj_t* l = text(row, hints[i].second, fonts_.tiny, c_.text2);
        if (i + 1 < hints.size()) {
            lv_obj_set_style_margin_right(l, 6, 0);
        }
    }
}

// The adapter is not starting and its Bluetooth half is the known reason on
// this board: turning that off is the next step, ahead of anything else.
bool Panel::bt_off_first(const core::Adapter& a) const {
    return a.assessment.can_bt_off &&
           (a.assessment.verdict == "stuck" || a.assessment.verdict == "failing");
}

// The USB port is stuck and there is nothing left to turn off: only a restart
// helps, so that is the next step.
bool Panel::restart_first(const core::Adapter& a) const {
    return a.assessment.verdict == "stuck" && !a.assessment.can_bt_off;
}

// The run on screen finished and said a restart is needed to complete it.
bool Panel::restart_due() const {
    return flow_ == Flow::Result && run_.failure.empty() && run_.end.ok && run_.end.needs_reboot &&
           run_kind_ != RunKind::Restart;
}

// What Enter does on an adapter's page: the one obvious next step, never a
// build (that stays an explicit B, after its risks are shown).
const char* Panel::detail_primary() const {
    const auto* a = selected();
    if (!a) {
        return nullptr;
    }
    if (a->assessment.can_install) {
        return "install";
    }
    if (bt_off_first(*a)) {
        return "Bluetooth off";
    }
    if (restart_first(*a)) {
        return "restart";
    }
    if (!a->iface_name.empty()) {
        return "test radio";
    }
    return nullptr;
}

void Panel::draw_loading(lv_obj_t* area) {
    lv_obj_t* col = bare(area);
    lv_obj_set_size(col, lv_pct(100), lv_pct(100));
    lv_obj_set_flex_flow(col, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_flex_align(col, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_row(col, 8, 0);
    text(col, loading_text_.empty() ? "Reading" : loading_text_, fonts_.serif, c_.text);
    // Three beads; the lit one steps every third of a second.
    lv_obj_t* beads = bare(col);
    lv_obj_set_size(beads, 3 * 6 + 2 * 5, 6);
    const int lit = static_cast<int>(
        (std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now().time_since_epoch()).count() / 330) % 3);
    for (int i = 0; i < 3; ++i) {
        lv_obj_t* b = rect(beads, i * 11, 0, 6, 6, i == lit ? c_.shine : c_.border);
        lv_obj_set_style_radius(b, LV_RADIUS_CIRCLE, 0);
    }
}

void Panel::draw_adapters(lv_obj_t* area) {
    if (!snapshot_loaded_) {
        loading_text_ = "Reading the adapters";
        draw_loading(area);
        loading_text_.clear();
        return;
    }
    if (!snap_.ok) {
        lv_obj_t* col = scroll_column(area, 0, view::kContentHeight);
        lv_obj_t* k = card(col, c_.tint_bad, 8);
        para(k, "The bridge did not answer", fonts_.serif, c_.bad);
        para(k, snap_.error, fonts_.small, c_.text);
        para(col, "Press R to try again. The bridge lives in /usr/lib/airdriver-cz.", fonts_.small, c_.text2);
        return;
    }
    if (snap_.adapters.empty() && snap_.device.usb_a_on.has_value() && !*snap_.device.usb_a_on) {
        // The USB-A port is not connected to anything: the USB-SW slider on
        // the side is on USB, so an adapter can be plugged in all day and
        // never appear. Say so before "plug in an adapter", which would be
        // advice that cannot work. The instruction is the title, the picture
        // shows it, and one line under it says how to tell it worked. The
        // hotplug watch re-reads when the hub appears, so the page changes
        // by itself the moment the slider arrives.
        lv_obj_t* col = bare(area);
        lv_obj_set_size(col, lv_pct(100), lv_pct(100));
        lv_obj_set_flex_flow(col, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_flex_align(col, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
        lv_obj_set_style_pad_row(col, 2, 0);
        text(col, "USB ports are off: slide USB-SW to HUB", fonts_.serif, c_.text);
        usb_switch(col);
        // The lights, drawn as lights: the two that are lit when it worked.
        lv_obj_t* line = bare(col);
        lv_obj_set_size(line, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
        lv_obj_set_flex_flow(line, LV_FLEX_FLOW_ROW);
        lv_obj_set_flex_align(line, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
        lv_obj_set_style_pad_column(line, 3, 0);
        for (uint32_t led : {0x2FB55Au, 0xE0352Bu}) {
            lv_obj_t* dot = bare(line);
            lv_obj_set_size(dot, 7, 7);
            lv_obj_set_style_radius(dot, LV_RADIUS_CIRCLE, 0);
            lv_obj_set_style_bg_opa(dot, LV_OPA_COVER, 0);
            lv_obj_set_style_bg_color(dot, lv_color_hex(led), 0);
        }
        lv_obj_t* cap = text(line, "Green and red lit: plugged-in adapters show here.", fonts_.small, c_.text2);
        lv_obj_set_style_margin_left(cap, 3, 0);
        return;
    }
    if (snap_.adapters.empty()) {
        lv_obj_t* col = bare(area);
        lv_obj_set_size(col, lv_pct(100), lv_pct(100));
        lv_obj_set_flex_flow(col, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_flex_align(col, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
        lv_obj_set_style_pad_row(col, 4, 0);
        lv_obj_set_style_pad_hor(col, 24, 0);
        // A USB-A socket, drawn: the shell and its tongue, with a ring that
        // pulses round it while the port is watched.
        lv_obj_t* stage = bare(col);
        lv_obj_set_size(stage, 60, 38);
        lv_obj_t* ring = bare(stage);
        lv_obj_set_style_border_color(ring, c_.shine, 0);
        lv_obj_set_style_border_width(ring, 1, 0);
        lv_obj_set_style_radius(ring, 6, 0);
        lv_anim_t pulse;
        lv_anim_init(&pulse);
        lv_anim_set_var(&pulse, ring);
        lv_anim_set_exec_cb(&pulse, pulse_cb);
        lv_anim_set_values(&pulse, 0, 1000);
        lv_anim_set_duration(&pulse, 1600);
        lv_anim_set_repeat_delay(&pulse, 500);
        lv_anim_set_path_cb(&pulse, lv_anim_path_ease_out);
        lv_anim_set_repeat_count(&pulse, LV_ANIM_REPEAT_INFINITE);
        lv_anim_start(&pulse);
        lv_obj_t* port = bare(stage);
        lv_obj_set_size(port, 34, 14);
        lv_obj_align(port, LV_ALIGN_CENTER, 0, 0);
        lv_obj_set_style_border_color(port, c_.brass, 0);
        lv_obj_set_style_border_width(port, 2, 0);
        lv_obj_set_style_radius(port, 2, 0);
        rect(port, 4, 3, 22, 4, c_.shine);
        lv_obj_t* t = text(col, "Looking for a Wi-Fi adapter", fonts_.serif, c_.text);
        (void)t;
        std::string sub = "Plug one into USB-A or the left USB-C: it shows up here.";
        lv_obj_t* s = text(col, sub, fonts_.small, c_.text2);
        lv_obj_set_style_text_align(s, LV_TEXT_ALIGN_CENTER, 0);
        if (snap_.device.usb_fault > 0) {
            // "It shows up here" may not hold: the controller logged a fault,
            // and after one it can stop noticing plug-ins until a restart.
            lv_obj_t* f = text(col, "The USB controller logged a fault. If a plugged-in\nadapter does not show up, restart the Cardputer.",
                               fonts_.small, c_.warn);
            lv_obj_set_style_text_align(f, LV_TEXT_ALIGN_CENTER, 0);
            return;
        }
        if (!snap_.device.onboard.empty()) {
            const auto& o = snap_.device.onboard[0];
            lv_obj_t* n = text(col, "The board's own " + o.driver + " Wi-Fi is never touched.", fonts_.tiny,
                               c_.text2);
            lv_obj_set_style_text_align(n, LV_TEXT_ALIGN_CENTER, 0);
        }
        return;
    }

    const int n = static_cast<int>(snap_.adapters.size());
    int first = 0;
    if (n > view::kRowsVisible) {
        first = std::clamp(cursor_ - view::kRowsVisible / 2, 0, n - view::kRowsVisible);
    }
    // One or two adapters is the usual case, and two thin rows over an empty
    // page waste it. They get the room: the name set as an identity, and the
    // readiness chain with its six stations named, so the list itself says
    // how far each adapter has got.
    const bool roomy = n <= view::kRoomyRows;
    for (int i = 0; roomy && i < n; ++i) {
        const auto& a = snap_.adapters[static_cast<size_t>(i)];
        const auto& as = a.assessment;
        const bool on = i == cursor_;
        const int y = i * view::kRoomyRowHeight;
        const int row_w = view::kScreenWidth - 10;
        const int row_h = view::kRoomyRowHeight - 5;
        lv_obj_t* row = bare(area);
        lv_obj_set_pos(row, 4, y + 3);
        lv_obj_set_size(row, row_w, row_h);
        if (on) {
            lv_obj_set_style_bg_color(row, c_.card, 0);
            lv_obj_set_style_bg_opa(row, LV_OPA_COVER, 0);
            lv_obj_set_style_radius(row, 6, 0);
            lv_obj_set_style_border_color(row, c_.border, 0);
            lv_obj_set_style_border_width(row, opts_.dark ? 1 : 0, 0);
            lv_obj_t* bar = rect(row, 0, 8, 3, row_h - 16, c_.shine);
            lv_obj_set_style_radius(bar, 1, 0);
        } else if (i + 1 < n && i + 1 != cursor_) {
            rect(area, 13, y + view::kRoomyRowHeight, view::kScreenWidth - 26, 1, c_.border);
        }
        const Tone tone = core::text::verdict_tone(as.verdict);
        lv_obj_t* v = chip(row, core::text::verdict_word(as.verdict), fonts_.strong, tone_color(c_, tone),
                           tone_tint(c_, tone));
        lv_obj_align(v, LV_ALIGN_TOP_RIGHT, -7, 5);
        lv_obj_update_layout(v);
        line(row, a.title, fonts_.serif, c_.text, 11, 2, row_w - 11 - lv_obj_get_width(v) - 16);

        std::string meta = a.usb_id;
        const std::string drv = !a.iface_driver.empty() ? a.iface_driver : as.driver;
        if (!drv.empty()) meta += "  " + drv;
        if (!a.iface_name.empty()) meta += "  " + a.iface_name;
        line(row, meta, fonts_.mono, c_.text2, 11, 21, row_w - 22);

        // The chain, named: mark and word for each station, spread across
        // the row. A proven station reads in ink, a failed one in red, the
        // rest stand back.
        const int mark = 7;
        std::vector<lv_obj_t*> words;
        int total = 0;
        for (size_t s = 0; s < 6 && s < as.stages.size(); ++s) {
            const std::string& st = as.stages[s].state;
            lv_obj_t* w = text(row, as.stages[s].label, fonts_.tiny,
                               st == "proven" ? c_.text : st == "no" ? c_.bad : c_.text2);
            lv_obj_update_layout(w);
            total += mark + 3 + lv_obj_get_width(w);
            words.push_back(w);
        }
        const int room = row_w - 11 - 8;
        const int gaps = std::max<int>(1, static_cast<int>(words.size()) - 1);
        const int gap = std::clamp((room - total) / gaps, 2, 12);
        int x = 11;
        for (size_t s = 0; s < words.size(); ++s) {
            stage_mark(row, c_, as.stages[s].state, x, 38, mark, true);
            lv_obj_set_pos(words[s], x + mark + 3, 35);
            x += mark + 3 + lv_obj_get_width(words[s]) + gap;
        }
    }
    for (int r = 0; !roomy && r < view::kRowsVisible && first + r < n; ++r) {
        const int i = first + r;
        const auto& a = snap_.adapters[static_cast<size_t>(i)];
        const int y = r * view::kRowHeight;
        const bool on = i == cursor_;
        lv_obj_t* row = bare(area);
        lv_obj_set_pos(row, 4, y + 2);
        lv_obj_set_size(row, view::kScreenWidth - 10, view::kRowHeight - 4);
        if (on) {
            lv_obj_set_style_bg_color(row, c_.card, 0);
            lv_obj_set_style_bg_opa(row, LV_OPA_COVER, 0);
            lv_obj_set_style_radius(row, 5, 0);
            lv_obj_set_style_border_color(row, c_.border, 0);
            lv_obj_set_style_border_width(row, opts_.dark ? 1 : 0, 0);
            lv_obj_t* bar = rect(row, 0, 7, 3, view::kRowHeight - 18, c_.shine);
            lv_obj_set_style_radius(bar, 1, 0);
        } else if (r + 1 < view::kRowsVisible && i + 1 < n && i + 1 != cursor_) {
            rect(area, 13, y + view::kRowHeight - 1, view::kScreenWidth - 26, 1, c_.border);
        }
        const auto& as = a.assessment;
        const Tone tone = core::text::verdict_tone(as.verdict);
        lv_obj_t* v = chip(row, core::text::verdict_word(as.verdict), fonts_.strong, tone_color(c_, tone),
                           tone_tint(c_, tone));
        lv_obj_align(v, LV_ALIGN_TOP_RIGHT, -6, 3);
        lv_obj_update_layout(v);
        const int chip_w = lv_obj_get_width(v);

        const int name_w = view::kScreenWidth - 10 - 9 - chip_w - 12;
        line(row, a.title, on ? fonts_.strong : fonts_.body, c_.text, 10, 3, name_w);

        std::string meta = a.usb_id;
        const std::string drv = !a.iface_driver.empty() ? a.iface_driver : as.driver;
        if (!drv.empty()) meta += "  " + drv;
        if (!a.iface_name.empty()) meta += "  " + a.iface_name;
        const int chain_w = 6 * 6 + 5 * 3;
        line(row, meta, fonts_.mono, c_.text2, 10, 16, view::kScreenWidth - 10 - 10 - chain_w - 16);

        // The readiness chain in small: six marks, left to right, the same
        // marks the icon and the detail page carry. Solid when proven, a ring
        // when only claimed, a faint dot when not yet known, red when it
        // failed here.
        int x = view::kScreenWidth - 10 - 6 - chain_w;
        for (size_t s = 0; s < 6; ++s) {
            const std::string st = s < as.stages.size() ? as.stages[s].state : "unknown";
            lv_obj_t* mark = bare(row);
            lv_obj_set_style_radius(mark, LV_RADIUS_CIRCLE, 0);
            if (st == "proven" || st == "no") {
                lv_obj_set_pos(mark, x, 19);
                lv_obj_set_size(mark, 6, 6);
                lv_obj_set_style_bg_color(mark, st == "proven" ? c_.shine : c_.bad, 0);
                lv_obj_set_style_bg_opa(mark, LV_OPA_COVER, 0);
            } else if (st == "claimed") {
                lv_obj_set_pos(mark, x, 19);
                lv_obj_set_size(mark, 6, 6);
                lv_obj_set_style_border_color(mark, c_.brass, 0);
                lv_obj_set_style_border_width(mark, 1, 0);
            } else {
                lv_obj_set_pos(mark, x + 2, 21);
                lv_obj_set_size(mark, 2, 2);
                lv_obj_set_style_bg_color(mark, c_.border, 0);
                lv_obj_set_style_bg_opa(mark, LV_OPA_COVER, 0);
            }
            x += 9;
        }
    }
    if (n < view::kRowsVisible) {
        // Room under the last row: say that the list keeps itself up to date.
        // The dot breathes while the port is watched.
        const int y = view::kContentHeight - 15;
        if (snap_.device.usb_fault > 0) {
            // The controller has logged a fault: the watch may be blind, so
            // do not promise that adapters appear by themselves.
            lv_obj_t* still = rect(area, 12, y + 4, 5, 5, c_.warn);
            lv_obj_set_style_radius(still, LV_RADIUS_CIRCLE, 0);
            lv_obj_t* w = text(area, "USB fault logged: restart if a plug-in is not seen", fonts_.tiny, c_.warn);
            lv_obj_set_pos(w, 22, y);
            return;
        }
        lv_obj_t* dot = rect(area, 12, y + 4, 5, 5, c_.shine);
        lv_obj_set_style_radius(dot, LV_RADIUS_CIRCLE, 0);
        lv_anim_t breathe;
        lv_anim_init(&breathe);
        lv_anim_set_var(&breathe, dot);
        lv_anim_set_exec_cb(&breathe, [](void* var, int32_t v) {
            lv_obj_set_style_bg_opa(static_cast<lv_obj_t*>(var), static_cast<lv_opa_t>(v), 0);
        });
        lv_anim_set_values(&breathe, 255, 70);
        lv_anim_set_duration(&breathe, 900);
        lv_anim_set_playback_duration(&breathe, 900);
        lv_anim_set_repeat_count(&breathe, LV_ANIM_REPEAT_INFINITE);
        lv_anim_start(&breathe);
        lv_obj_t* w = text(area, "Watching both USB sockets: adapters appear by themselves", fonts_.tiny, c_.text2);
        lv_obj_set_pos(w, 22, y);
    }
    if (n > view::kRowsVisible) {
        const int h = view::kContentHeight - 6;
        const int th = std::max(12, h * view::kRowsVisible / n);
        const int ty = (h - th) * first / std::max(1, n - view::kRowsVisible);
        lv_obj_t* track = rect(area, view::kScreenWidth - 3, 3, 2, h, c_.border);
        rect(track, 0, ty, 2, th, c_.brass);
    }
}

// The six stages on a line, each a station: filled when proven, a ring when
// only claimed, faint when not yet. The line between two proven stations is
// drawn solid; everything else is a hairline.
void Panel::draw_chain(lv_obj_t* col, const core::Assessment& as) {
    lv_obj_t* chain = bare(col);
    lv_obj_set_size(chain, lv_pct(100), 30);
    const int w = view::kScreenWidth - 2 * view::kPad - 4;
    const int step = w / 6;
    for (size_t s = 0; s < 6; ++s) {
        const std::string st = s < as.stages.size() ? as.stages[s].state : "unknown";
        const std::string lbl = s < as.stages.size() ? as.stages[s].label : "";
        const int cx = static_cast<int>(s) * step + step / 2;
        if (s > 0) {
            const std::string prev = s - 1 < as.stages.size() ? as.stages[s - 1].state : "unknown";
            const bool both = prev == "proven" && st == "proven";
            rect(chain, cx - step + 7, both ? 6 : 7, step - 14, both ? 2 : 1, both ? c_.brass : c_.border);
        }
        stage_mark(chain, c_, st, cx - 6, 1, 12, true);
        lv_obj_t* l = text(chain, lbl, fonts_.tiny, st == "proven" || st == "claimed" ? c_.text : c_.text2);
        lv_obj_update_layout(l);
        lv_obj_set_pos(l, cx - lv_obj_get_width(l) / 2, 16);
    }
}

void Panel::draw_detail(lv_obj_t* col) {
    const auto* a = selected();
    if (!a) {
        para(col, "No adapter selected.", fonts_.body, c_.text2);
        return;
    }
    const auto& as = a->assessment;
    para(col, a->title, fonts_.serif, c_.text);
    std::string meta = a->usb_id + "  " + (a->transport.empty() ? "usb" : a->transport);
    if (a->chip) meta += "  " + a->chip->id;
    if (!a->iface_name.empty()) meta += "  " + a->iface_name;
    para(col, meta, fonts_.mono, c_.text2);

    // The answer, first and alone: the verdict, one sentence, the next key.
    const Tone tone = core::text::verdict_tone(as.verdict);
    lv_obj_t* k = card(col, tone_tint(c_, tone), 7);
    lv_obj_set_style_margin_top(k, 3, 0);
    lv_obj_t* top = bare(k);
    lv_obj_set_size(top, lv_pct(100), LV_SIZE_CONTENT);
    lv_obj_t* vw = text(top, core::text::verdict_word(as.verdict), fonts_.serif_lg, tone_color(c_, tone));
    lv_obj_set_pos(vw, 0, 0);
    if (const char* primary = detail_primary()) {
        lv_obj_t* hint = bare(top);
        lv_obj_set_size(hint, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
        lv_obj_set_flex_flow(hint, LV_FLEX_FLOW_ROW);
        lv_obj_set_flex_align(hint, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
        lv_obj_set_style_pad_column(hint, 4, 0);
        keycap(hint, "Enter", fonts_.mono, c_);
        text(hint, primary, fonts_.small, c_.text);
        lv_obj_align(hint, LV_ALIGN_RIGHT_MID, 0, 0);
    }
    para(k, as.headline, fonts_.body, c_.text);
    if (!as.detail.empty()) {
        para(k, as.detail, fonts_.small, c_.text2);
    }
    // Cautions: each its own note, marked at the left edge, so two of them
    // do not read as one paragraph.
    for (const auto& caution : as.cautions) {
        lv_obj_t* note = bare(col);
        lv_obj_set_size(note, lv_pct(100), LV_SIZE_CONTENT);
        lv_obj_set_style_border_side(note, LV_BORDER_SIDE_LEFT, 0);
        lv_obj_set_style_border_width(note, 2, 0);
        lv_obj_set_style_border_color(note, c_.warn, 0);
        lv_obj_set_style_pad_left(note, 7, 0);
        lv_obj_set_style_margin_top(note, 2, 0);
        para(note, caution, fonts_.small, c_.text);
    }
    if (a->firmware_state == "missing" || a->firmware_state == "partial") {
        std::string m;
        for (const auto& f : a->firmware_missing) {
            if (!m.empty()) m += ", ";
            m += f;
        }
        section(col, "Missing firmware", fonts_, c_);
        para(col, m, fonts_.mono, c_.warn);
    }

    section(col, "Readiness", fonts_, c_);
    draw_chain(col, as);
    for (const auto& s : as.stages) {
        lv_obj_t* r = bare(col);
        lv_obj_set_size(r, lv_pct(100), LV_SIZE_CONTENT);
        lv_obj_t* kl = text(r, s.label, fonts_.small, c_.text);
        lv_obj_set_pos(kl, 0, 0);
        const lv_color_t sc = s.state == "proven" ? c_.good : s.state == "no" ? c_.bad
                              : s.state == "claimed" ? c_.brass : c_.text2;
        lv_obj_t* sl = text(r, state_word(s.state), fonts_.small, sc);
        lv_obj_set_pos(sl, 66, 0);
        if (!s.detail.empty()) {
            lv_obj_t* dl = text(r, s.detail, fonts_.tiny, c_.text2);
            lv_obj_set_pos(dl, 120, 1);
            lv_obj_set_width(dl, view::kScreenWidth - 2 * view::kPad - 4 - 120);
            lv_label_set_long_mode(dl, LV_LABEL_LONG_MODE_WRAP);
        }
    }

    if (a->chip) {
        const auto& c = *a->chip;
        section(col, "Chipset", fonts_, c_);
        para(col, c.name.rfind(c.vendor, 0) == 0 ? c.name : c.vendor + " " + c.name, fonts_.body, c_.text);
        std::string bits = c.wifi;
        if (!c.band.empty()) bits += (bits.empty() ? "" : ", ") + c.band;
        if (!bits.empty()) para(col, bits, fonts_.small, c_.text2);
        std::string caps = std::string("Monitor mode ") + (c.monitor_mode ? "claimed" : "no") +
                           ", injection " + (c.injection ? (*c.injection ? "claimed" : "no") : "unknown");
        if (!c.injection_quality.empty()) caps += " (" + c.injection_quality + ")";
        para(col, caps + ". Claimed means AirDriver's database says so; a radio test proves it.", fonts_.small,
             c_.text2);
    } else if (!a->contested_note.empty()) {
        section(col, "Chipset", fonts_, c_);
        para(col, a->contested_note, fonts_.small, c_.warn);
    }

    if (!a->kernel_claims.empty()) {
        std::string kc_list;
        for (const auto& kc : a->kernel_claims) {
            if (!kc_list.empty()) kc_list += ", ";
            kc_list += kc.module + (kc.exact ? "" : " (by class)");
        }
        section(col, "Drivers in this kernel", fonts_, c_);
        para(col, kc_list, fonts_.mono, c_.text);
        para(col, snap_.kernel_source == "modules.alias"
                      ? "From this kernel's modules.alias."
                      : "From the reference table for " + snap_.kernel_table + ".",
             fonts_.tiny, c_.text2);
    }
}

void Panel::draw_review(lv_obj_t* col) {
    para(col, run_title(static_cast<int>(run_kind_)), fonts_.serif, c_.text);
    if (!plan_.ok) {
        lv_obj_t* k = card(col, c_.tint_bad);
        para(k, plan_.error.empty() ? "No plan came back." : plan_.error, fonts_.body, c_.bad);
        return;
    }
    if (!plan_.summary.empty()) {
        para(col, plan_.summary, fonts_.body, c_.text);
    }
    if (!plan_.refusals.empty()) {
        lv_obj_t* k = card(col, c_.tint_bad);
        para(k, "This will not run", fonts_.strong, c_.bad);
        for (const auto& r : plan_.refusals) {
            para(k, r, fonts_.small, c_.text);
        }
    }

    section(col, plan_.steps.size() == 1 ? "One step" : std::to_string(plan_.steps.size()) + " steps", fonts_, c_);
    int i = 1;
    for (const auto& s : plan_.steps) {
        lv_obj_t* row = bare(col);
        lv_obj_set_size(row, lv_pct(100), LV_SIZE_CONTENT);
        lv_obj_t* dot = bare(row);
        lv_obj_set_size(dot, 15, 15);
        lv_obj_set_style_radius(dot, LV_RADIUS_CIRCLE, 0);
        lv_obj_set_style_border_color(dot, c_.brass, 0);
        lv_obj_set_style_border_width(dot, 1, 0);
        lv_obj_t* num = text(dot, std::to_string(i++), fonts_.mono, c_.brass);
        lv_obj_center(num);
        const int right = s.privileged ? 36 : 0;
        lv_obj_t* t = text(row, s.title, fonts_.small, c_.text);
        lv_obj_set_pos(t, 21, 1);
        lv_obj_set_width(t, view::kScreenWidth - 2 * view::kPad - 4 - 21 - right);
        lv_label_set_long_mode(t, LV_LABEL_LONG_MODE_WRAP);
        if (s.privileged) {
            lv_obj_t* root = chip(row, "root", fonts_.mono, c_.text2, c_.tint_plain);
            lv_obj_align(root, LV_ALIGN_TOP_RIGHT, 0, 1);
        }
    }
    if (!plan_.risks.empty() || plan_.needs_reboot) {
        lv_obj_t* k = card(col, c_.tint_warn);
        lv_obj_set_style_margin_top(k, 4, 0);
        para(k, "Before you run it", fonts_.strong, c_.warn);
        for (const auto& r : plan_.risks) {
            para(k, r, fonts_.small, c_.text);
        }
        if (plan_.needs_reboot) {
            para(k, "A restart is needed afterwards; the result offers one.", fonts_.small, c_.text);
        }
    }
    for (const auto& w : plan_.warnings) {
        para(col, w, fonts_.small, c_.text2);
    }
    if (plan_.step_timeout_min > 0 && run_kind_ == RunKind::Build) {
        para(col, "A step may take up to " + std::to_string(plan_.step_timeout_min) +
                      " minutes on this board before it is stopped.",
             fonts_.small, c_.text2);
    }
}

void Panel::draw_password(lv_obj_t* area) {
    lv_obj_t* col = scroll_column(area, 0, view::kContentHeight);
    lv_obj_set_style_pad_top(col, 5, 0);
    lv_obj_set_style_pad_bottom(col, 2, 0);
    // The command, the field and the sentence about the password have to fit
    // without scrolling: on this screen the letters F and X are text, so only
    // the Fn arrows can move it, and nobody should need them to see the field.
    para(col, "Password for sudo", fonts_.serif, c_.text);
    lv_obj_t* k = card(col, c_.tint_plain, 5);
    para(k, disclosure_, fonts_.mono, c_.text);

    lv_obj_t* field = bare(col);
    lv_obj_set_size(field, lv_pct(100), 24);
    lv_obj_set_style_bg_color(field, c_.card, 0);
    lv_obj_set_style_bg_opa(field, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(field, c_.brass, 0);
    lv_obj_set_style_border_width(field, 1, 0);
    lv_obj_set_style_radius(field, 5, 0);
    lv_obj_set_style_margin_top(field, 2, 0);
    std::string dots;
    for (size_t i = 0; i < std::min<size_t>(password_.size(), 28); ++i) {
        dots += "\xE2\x97\x8F";   // filled circle, in the mono face
    }
    lv_obj_t* d = text(field, dots, fonts_.mono_md, c_.text);
    lv_obj_align(d, LV_ALIGN_LEFT_MID, 7, 0);
    lv_obj_update_layout(d);
    rect(field, 7 + (password_.empty() ? 0 : lv_obj_get_width(d) + 1), 6, 1, 12, c_.brass);   // caret

    if (snap_.demo) {
        para(col, "Simulator: the device's command. Nothing runs as root.", fonts_.tiny, c_.brass);
    } else {
        para(col, "Runs as root, exactly as shown. The password is not kept.", fonts_.tiny, c_.text2);
    }
}

void Panel::draw_running(lv_obj_t* area) {
    const long secs = std::chrono::duration_cast<std::chrono::seconds>(Clock::now() - run_.began).count();
    std::string head = run_.stopped_by_user ? "STOPPING"
                       : run_.steps > 0 && run_.step > 0
                           ? "STEP " + std::to_string(run_.step) + " OF " + std::to_string(run_.steps)
                           : "STARTING";
    lv_obj_t* h = text(area, head, fonts_.tiny, run_.stopped_by_user ? c_.warn : c_.brass);
    lv_obj_set_style_text_letter_space(h, 1, 0);
    lv_obj_set_pos(h, view::kPad, 5);
    lv_obj_t* e = text(area, core::text::elapsed(secs), fonts_.mono, c_.text2);
    lv_obj_align(e, LV_ALIGN_TOP_RIGHT, -view::kPad, 4);
    line(area, run_.title.empty() ? run_title(static_cast<int>(run_kind_)) : run_.title, fonts_.title,
         c_.text, view::kPad, 19, view::kScreenWidth - 2 * view::kPad);

    // One segment per step: done in brass, the current one in shine.
    const int bw = view::kScreenWidth - 2 * view::kPad;
    const int n = std::max(1, run_.steps);
    const int gap = n > 12 ? 1 : 3;
    const int seg = std::max(2, (bw - gap * (n - 1)) / n);
    for (int i = 0; i < n; ++i) {
        const int step_no = i + 1;
        lv_color_t col = run_.steps == 0 ? c_.button
                         : step_no < run_.step ? c_.brass
                         : step_no == run_.step ? c_.shine : c_.button;
        lv_obj_t* s = rect(area, view::kPad + i * (seg + gap), 39, i == n - 1 ? bw - i * (seg + gap) : seg, 4, col);
        lv_obj_set_style_radius(s, 2, 0);
    }

    lv_obj_t* logbox = rect(area, view::kPad, 50, bw, view::kContentHeight - 55, c_.card);
    lv_obj_set_style_radius(logbox, 5, 0);
    lv_obj_set_style_border_color(logbox, c_.border, 0);
    lv_obj_set_style_border_width(logbox, 1, 0);
    const int lh = lv_font_get_line_height(fonts_.mono) + 1;
    int y = 4;
    for (const auto& l : run_.log) {
        line(logbox, l, fonts_.mono, c_.text2, 6, y, bw - 12);
        y += lh;
    }
    if (run_.log.empty()) {
        line(logbox, "Waiting for output...", fonts_.mono, c_.text2, 6, y, bw - 12);
    }
}

void Panel::draw_stop_ask(lv_obj_t* area) {
    lv_obj_t* col = scroll_column(area, 0, view::kContentHeight);
    lv_obj_t* k = card(col, c_.tint_warn, 8);
    para(k, "Stop this run?", fonts_.serif, c_.text);
    para(k, "The bridge stops the current step and reports back.", fonts_.small, c_.text);
    para(k, "If it was installing a package, run 'sudo dpkg --configure -a' before the next install.",
         fonts_.small, c_.warn);
    para(col, "The run keeps going while this question is up.", fonts_.tiny, c_.text2);
}

void Panel::draw_result(lv_obj_t* col) {
    const auto& e = run_.end;
    const bool ok = run_.failure.empty() && e.ok;
    const bool stopped = e.code == "stopped" || run_.stopped_by_user;
    // The steps finishing is not the adapter working. After an install or a
    // build the bridge looks at the adapter again, and that verdict is the
    // authority: "Done" in green over an adapter with no interface is a lie.
    const bool unproven = run_unproven();
    std::string head = unproven ? "Not working yet" : ok ? "Done" : stopped ? "Stopped"
                       : e.refused ? "Refused" : "Did not finish";
    const Tone tone = unproven ? Tone::Caution : ok ? Tone::Good : stopped ? Tone::Caution : Tone::Bad;

    lv_obj_t* k = card(col, tone_tint(c_, tone), 8);
    para(k, head, fonts_.serif_lg, tone_color(c_, tone));

    if (!run_.failure.empty()) {
        para(k, run_.failure, fonts_.body, c_.text);
        if (run_.failure.find("sudo") != std::string::npos) {
            para(k, "Nothing was changed.", fonts_.small, c_.text2);
        }
        return;
    }
    if (unproven) {
        para(k, e.verdict == "gone" ? "Every step ran, but the adapter is no longer on the USB port."
                                    : "Every step ran, but the adapter still has no interface.",
             fonts_.body, c_.text);
        para(k, "To take back what was added: Device page, U.", fonts_.small, c_.text2);
    } else if (e.code == "needs_root") {
        para(k, "The bridge did not run as root, so it changed nothing.", fonts_.body, c_.text);
    } else if (!e.text.empty()) {
        para(k, e.text, fonts_.body, c_.text);
    } else if (ok && e.verdict.empty() && run_kind_ != RunKind::Radio) {
        para(k, !plan_.summary.empty() ? plan_.summary : run_title(static_cast<int>(run_kind_)), fonts_.body,
             c_.text);
        if (run_.steps > 0) {
            para(k, "All " + std::to_string(run_.steps) + " steps finished.", fonts_.small, c_.text2);
        }
    }

    auto row = [&](const std::string& key, const std::string& val, lv_color_t vc) {
        lv_obj_t* r = bare(col);
        lv_obj_set_size(r, lv_pct(100), LV_SIZE_CONTENT);
        text(r, key, fonts_.small, c_.text2);
        lv_obj_t* vl = text(r, val, fonts_.small, vc);
        lv_obj_set_pos(vl, 84, 0);
        lv_obj_set_width(vl, view::kScreenWidth - 2 * view::kPad - 4 - 84);
        lv_label_set_long_mode(vl, LV_LABEL_LONG_MODE_WRAP);
    };
    if (run_kind_ == RunKind::Radio && e.code.empty()) {
        section(col, "What the radio did", fonts_, c_);
        row("Monitor mode", e.monitor ? "proven" : "not working", e.monitor ? c_.good : c_.bad);
        std::string inj = e.injection == "working" ? "proven" :
                          e.injection == "no_ap" ? "not tested: no access point answered" :
                          e.injection == "failed" ? "failed" :
                          !snap_.device.aircrack ? "not tested: aircrack-ng is not installed" : "not tested";
        row("Injection", inj, e.injection == "working" ? c_.good : e.injection == "failed" ? c_.bad : c_.text);
    }
    if (!e.verdict.empty()) {
        section(col, "The adapter now", fonts_, c_);
        if (e.verdict == "gone") {
            para(col, "The adapter is gone.", fonts_.body, c_.warn);
        } else {
            const Tone vt = core::text::verdict_tone(e.verdict);
            lv_obj_t* r = bare(col);
            lv_obj_set_size(r, lv_pct(100), LV_SIZE_CONTENT);
            lv_obj_set_flex_flow(r, LV_FLEX_FLOW_ROW);
            lv_obj_set_flex_align(r, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
            lv_obj_set_style_pad_column(r, 6, 0);
            chip(r, core::text::verdict_word(e.verdict), fonts_.strong, tone_color(c_, vt), tone_tint(c_, vt));
            if (!e.headline.empty()) {
                lv_obj_t* hl = text(r, e.headline, fonts_.small, c_.text);
                lv_obj_set_flex_grow(hl, 1);
                lv_label_set_long_mode(hl, LV_LABEL_LONG_MODE_WRAP);
            }
        }
    } else if (!e.headline.empty()) {
        para(col, e.headline, fonts_.small, c_.text);
    }
    if (e.needs_reboot) {
        para(col, restart_due() ? "Restart to finish: press R." : "A restart is needed to finish.", fonts_.strong,
             c_.warn);
    }
    for (const auto& n : e.notes) {
        para(col, n, fonts_.small, c_.text2);
    }
    if (!run_.log.empty()) {
        section(col, ok ? "Output" : "Last output", fonts_, c_);
        lv_obj_t* lk = card(col, c_.card, 5);
        lv_obj_set_style_border_color(lk, c_.border, 0);
        lv_obj_set_style_border_width(lk, 1, 0);
        for (const auto& l : run_.log) {
            para(lk, l, fonts_.mono, c_.text2);
        }
    }
}

void Panel::draw_lookup(lv_obj_t* area) {
    lv_obj_t* field = bare(area);
    lv_obj_set_pos(field, view::kPad, 6);
    lv_obj_set_size(field, view::kScreenWidth - 2 * view::kPad, 24);
    lv_obj_set_style_bg_color(field, c_.card, 0);
    lv_obj_set_style_bg_opa(field, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(field, c_.brass, 0);
    lv_obj_set_style_border_width(field, 1, 0);
    lv_obj_set_style_radius(field, 5, 0);
    if (lookup_text_.empty()) {
        lv_obj_t* ph = text(field, "A USB id or a name, like 0bda:8812", fonts_.small, c_.text2);
        lv_obj_align(ph, LV_ALIGN_LEFT_MID, 10, 0);
        rect(field, 7, 6, 1, 12, c_.brass);
    } else {
        lv_obj_t* t = text(field, lookup_text_, fonts_.mono_md, c_.text);
        lv_obj_align(t, LV_ALIGN_LEFT_MID, 7, 0);
        lv_obj_update_layout(t);
        rect(field, 7 + lv_obj_get_width(t) + 1, 6, 1, 12, c_.brass);
    }

    lv_obj_t* col = scroll_column(area, 32, view::kContentHeight - 32);
    lv_obj_set_style_pad_top(col, 4, 0);
    if (query_ && query_->tag == "lookup") {
        para(col, "Looking it up...", fonts_.small, c_.text2);
        return;
    }
    if (!lookup_done_) {
        para(col, "Type the id from the adapter's label or from lsusb, or part of a chipset or product name.",
             fonts_.small, c_.text2);
        para(col, "Enter checks AirDriver's database and this kernel's own drivers.", fonts_.small, c_.text2);
        return;
    }
    if (!lookup_.ok) {
        para(col, lookup_.error, fonts_.small, c_.bad);
        return;
    }
    if (lookup_.matches.empty()) {
        para(col, "Not in AirDriver's database", fonts_.serif, c_.text);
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
    bool first = true;
    for (const auto& m : lookup_.matches) {
        if (!first) {
            lv_obj_t* rule = bare(col);
            lv_obj_set_size(rule, lv_pct(100), 1);
            lv_obj_set_style_bg_color(rule, c_.border, 0);
            lv_obj_set_style_bg_opa(rule, LV_OPA_COVER, 0);
            lv_obj_set_style_margin_ver(rule, 3, 0);
        }
        first = false;
        const bool named = m.name.rfind(m.vendor, 0) == 0;
        lv_obj_t* r = bare(col);
        lv_obj_set_size(r, lv_pct(100), LV_SIZE_CONTENT);
        const bool here = !m.kernel_here.empty();
        lv_obj_t* ch = chip(r, here ? "In kernel" : "Build", fonts_.strong, here ? c_.good : c_.warn,
                            here ? c_.tint_good : c_.tint_warn);
        lv_obj_align(ch, LV_ALIGN_TOP_RIGHT, 0, 0);
        lv_obj_update_layout(ch);
        lv_obj_t* nl = text(r, named ? m.name : m.vendor + " " + m.name, fonts_.strong, c_.text);
        lv_obj_set_width(nl, view::kScreenWidth - 2 * view::kPad - 4 - lv_obj_get_width(ch) - 6);
        lv_label_set_long_mode(nl, LV_LABEL_LONG_MODE_WRAP);
        std::string bits = m.id;
        if (!m.wifi.empty()) bits += "  " + m.wifi;
        if (!m.band.empty()) bits += "  " + m.band;
        para(col, bits, fonts_.mono, c_.text2);
        para(col, here ? "This kernel: " + m.kernel_here : "This kernel has no driver; it needs an out-of-tree build.",
             fonts_.small, here ? c_.text : c_.warn);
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
    lv_obj_t* src = para(col, lookup_.kernel_source == "modules.alias"
                                  ? "Kernel answers come from this kernel."
                                  : "Kernel answers come from the reference table for " + lookup_.kernel_table + ".",
                         fonts_.tiny, c_.text2);
    lv_obj_set_style_margin_top(src, 4, 0);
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
    auto have = [&](const std::string& k, bool v) {
        row(k, v ? "installed" : "missing", false, v ? c_.text : c_.warn);
    };

    if (!snapshot_loaded_) {
        para(col, "Reading the device...", fonts_.body, c_.text2);
        return;
    }

    // The one answer this page owes: can this board take a driver right now?
    const bool can_build = d.headers && d.build_tools;
    const bool can_test = d.iw;
    const Tone tone = can_build && can_test ? Tone::Good : Tone::Caution;
    lv_obj_t* k = card(col, tone_tint(c_, tone), 7);
    para(k, can_build && can_test ? "Ready for drivers" : "Ready to load drivers", fonts_.serif,
         tone_color(c_, tone));
    std::string need;
    if (!can_build) need += "Building one needs kernel headers and build tools; a build installs them. ";
    if (!can_test) need += "Radio tests need iw: press T to install the tools.";
    para(k, need.empty() ? "In-kernel drivers load, out-of-tree builds have what they need, and radio tests can run."
                         : need,
         fonts_.small, c_.text);

    // What an undo would take away. The ledger behind it lists exactly what
    // each run added, so this is a count of real things, not a guess.
    section(col, "Added by AirDriver", fonts_, c_);
    {
        const auto& ad = snap_.added;
        auto counted = [](int n, const char* one, const char* many) {
            return std::to_string(n) + " " + (n == 1 ? one : many);
        };
        std::string what;
        auto add = [&](int n, const char* one, const char* many) {
            if (n <= 0) return;
            if (!what.empty()) what += ", ";
            what += counted(n, one, many);
        };
        add(ad.packages, "package", "packages");
        add(ad.drivers, "built driver", "built drivers");
        add(ad.files, "file", "files");
        add(ad.config, "changed setting", "changed settings");
        add(ad.modules, "loaded module", "loaded modules");
        if (what.empty()) {
            para(col, "Nothing. This system is as it was before AirDriver.", fonts_.small, c_.text2);
        } else {
            para(col, what + ".", fonts_.small, c_.text);
            para(col, ad.lasting ? "Press U to remove all of it and put changed settings back."
                                 : "A restart clears this; U does it now.",
                 fonts_.small, c_.text2);
            if (ad.interrupted) {
                para(col, "One run was cut off, so changes made after it are counted too. U shows the list first.",
                     fonts_.small, c_.warn);
            }
        }
    }

    section(col, "The board", fonts_, c_);
    row("Board", d.model.empty() ? "unknown" : d.model, false, c_.text);
    row("Kernel", d.kernel, true, c_.text);
    row("System", d.distro, false, c_.text);
    std::string mem = core::text::megabytes(d.mem_total_mb);
    mem += d.swap_total_mb && *d.swap_total_mb > 0 ? ", swap " + core::text::megabytes(d.swap_total_mb) : ", no swap";
    row("Memory", mem, true, c_.text);
    row("Disk free", core::text::megabytes(d.disk_free_mb), true, c_.text);
    row("Internet", core::text::tri(d.internet), false, d.internet.value_or(true) ? c_.text : c_.warn);
    for (const auto& o : d.onboard) {
        row("Own Wi-Fi", o.name + " " + o.driver + " (" + o.bus + "), never touched", false, c_.text);
    }

    section(col, "For building", fonts_, c_);
    have("Headers", d.headers);
    have("Build tools", d.build_tools);
    row("DKMS", d.dkms ? "installed" : "comes with the first build", false, c_.text);

    section(col, "For radio tests", fonts_, c_);
    have("iw", d.iw);
    have("aircrack-ng", d.aircrack);

    if (!d.build_risks.empty()) {
        section(col, "Before building a driver", fonts_, c_);
        for (const auto& r : d.build_risks) {
            para(col, r, fonts_.small, c_.warn);
        }
    }

    section(col, "DKMS drivers", fonts_, c_);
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

    section(col, "Where answers come from", fonts_, c_);
    row("Kernel table", snap_.kernel_source == "modules.alias" ? "this kernel's modules.alias"
                                                               : "reference, " + snap_.kernel_table,
        false, c_.text);
    row("Database", std::to_string(snap_.db_families) + " chipsets, " + std::to_string(snap_.db_ids) + " USB ids",
        false, c_.text);

    section(col, "About", fonts_, c_);
    para(col,
         std::string("AirDriver for Cardputer Zero ") + AIRDRIVER_CZ_VERSION + ", engine " + snap_.engine_version +
             ", bridge " + snap_.bridge_version + ".",
         fonts_.small, c_.text2);
    para(col,
         "Set in Source Serif 4 for the answers, Inter for reading and JetBrains Mono for anything measured or "
         "typed, all under the SIL Open Font License. Light is warm paper with brass; dark is true black.",
         fonts_.tiny, c_.text2);
}

} // namespace ui
