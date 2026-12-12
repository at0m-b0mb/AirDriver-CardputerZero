// The whole panel: three pages, the adapter detail, and the run flow that goes
// plan -> review -> password -> running -> result.
//
// It draws by rebuilding the visible content from state whenever the state
// changes. At 320x170 that is a few dozen objects, cheaper than keeping every
// widget in step by hand, and it means a screen can never show a value the
// state no longer holds.
#pragma once

#include "lvgl.h"

#include "model.h"
#include "proc.h"
#include "theme.h"

#include <chrono>
#include <deque>
#include <memory>
#include <string>
#include <vector>

namespace app {
class AssetManager;
}

namespace ui {

struct Options {
    std::string python = "python3";
    std::string bridge;                // path to run.py
    bool dark = false;
    bool force_password = false;       // ask for the password even in demo (screenshots)
};

class Panel {
public:
    enum class Page { Adapters, Lookup, Device };
    enum class Flow { None, Detail, Loading, Review, Password, Running, StopAsk, Result };

    Panel(app::AssetManager& assets, Options opts);
    ~Panel();

    void build();
    void start();                                  // first snapshot
    // true when handled. `repeat` is a held key's autorepeat: it moves through
    // lists and long pages and erases text, and is ignored everywhere else, so
    // a held Y or Enter is still one decision.
    bool key(uint32_t key, bool long_pressed, bool repeat = false);
    void tick();                                   // every ~20 ms

    bool quit_requested() const { return quit_; }
    bool dark() const { return opts_.dark; }
    void set_dark(bool dark);
    lv_subject_t* dark_subject() { return &dark_subject_; }

    // For the screenshot/replay tooling: true while the panel waits on a
    // question to the bridge (a run in progress does not count).
    bool busy() const;
    bool loaded() const { return snapshot_loaded_; }
    // Where the panel is, in one line, for the flow tests (tests/flows.sh):
    // which screen, which plan is held, how the last run ended.
    std::string state_line() const;
    bool run_unproven() const;

    void open_page(Page p);
    void open_detail();   // the selected adapter

private:
    struct Job;
    enum class RunKind { Install, Build, Radio, Tools, Rebuild, Restore, BtOff, Restart };
    bool from_device() const;

    // bridge
    std::vector<std::string> args_for(RunKind kind) const;
    std::vector<std::string> run_args() const;
    void query(const std::string& tag, std::vector<std::string> args);
    void poll_jobs();
    void on_query_done(Job& job);
    void on_run_line(const std::string& line);
    void on_run_done();
    void request_snapshot(bool with_internet);
    void watch_hotplug();

    // flow
    void begin_plan(RunKind kind, bool for_adapter = false);
    bool tools_missing() const;
    void confirm_run();
    void start_run(std::string* password);
    bool passwordless_sudo();
    void finish_result();
    void toast(const std::string& text, int ms = 2400);

    // drawing
    void mark_dirty() { dirty_ = true; }
    void rebuild();
    void draw_header();
    void draw_footer();
    void draw_adapters(lv_obj_t* area);
    void draw_detail(lv_obj_t* col);
    void draw_lookup(lv_obj_t* area);
    void draw_device(lv_obj_t* col);
    void draw_loading(lv_obj_t* area);
    void draw_review(lv_obj_t* col);
    void draw_password(lv_obj_t* area);
    void draw_running(lv_obj_t* area);
    void draw_stop_ask(lv_obj_t* area);
    void draw_result(lv_obj_t* col);
    lv_obj_t* scroll_column(lv_obj_t* parent, int y, int h);
    void draw_scroll_hint();
    bool scrolls() const;
    void draw_chain(lv_obj_t* col, const core::Assessment& as);
    const char* detail_primary() const;
    bool bt_off_first(const core::Adapter& a) const;
    bool restart_first(const core::Adapter& a) const;
    bool restart_due() const;
    void scroll(int dy);
    const core::Adapter* selected() const;

    app::AssetManager& assets_;
    Options opts_;
    Fonts fonts_;
    Colors c_;
    lv_subject_t dark_subject_{};

    lv_obj_t* root_ = nullptr;
    lv_obj_t* header_ = nullptr;
    lv_obj_t* content_ = nullptr;
    lv_obj_t* footer_ = nullptr;
    lv_obj_t* scroller_ = nullptr;   // the scrollable column of the current view, if any
    lv_obj_t* scroll_track_ = nullptr;
    std::string view_key_;
    std::chrono::steady_clock::time_point view_since_{};   // when this view was first drawn
    int32_t scroll_y_ = 0;
    bool dirty_ = true;
    std::chrono::steady_clock::time_point last_draw_{};

    Page page_ = Page::Adapters;
    Flow flow_ = Flow::None;
    bool quit_ = false;
    bool esc_armed_ = false;

    // data
    core::Snapshot snap_;
    bool snapshot_loaded_ = false;
    std::optional<bool> last_internet_;
    core::Drivers drivers_;
    bool drivers_loaded_ = false;
    int cursor_ = 0;
    std::string selected_id_;

    std::string lookup_text_;
    core::Lookup lookup_;
    bool lookup_done_ = false;

    // run flow
    RunKind run_kind_ = RunKind::Install;
    // A tools install or a restart that was started from an adapter's pages,
    // not from the Device page: it goes back to that adapter afterwards.
    bool from_adapter_ = false;
    std::string run_target_;
    core::Plan plan_;
    std::vector<std::string> plan_args_;   // the plan question whose answer is wanted
    std::string loading_text_;
    std::string password_;
    std::string disclosure_;
    struct RunState {
        bool started = false;
        bool got_end = false;
        int step = 0;
        int steps = 0;
        std::string title;
        std::vector<std::string> log;      // last few lines
        std::string pre_json;              // text before the first JSON event (sudo's words)
        core::RunEvent end;
        std::chrono::steady_clock::time_point began{};
        std::string failure;               // set when the run ended without an end event
        bool stopped_by_user = false;
    } run_;

    std::unique_ptr<Job> query_;
    std::deque<std::unique_ptr<Job>> queue_;   // questions waiting their turn, one per kind
    std::unique_ptr<core::Proc> run_proc_;

    // hotplug
    std::string usb_signature_;
    std::chrono::steady_clock::time_point next_hotplug_{};
    std::chrono::steady_clock::time_point next_recheck_{};
    std::chrono::steady_clock::time_point last_snapshot_{};
    int rechecks_left_ = 0;
    bool want_snapshot_ = false;
    bool want_internet_ = false;

    std::string toast_;
    std::chrono::steady_clock::time_point toast_until_{};
};

} // namespace ui
