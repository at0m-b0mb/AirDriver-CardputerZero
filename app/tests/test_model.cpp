// Parsing against what the real bridge printed (tests/fixtures, captured from
// bridge/run.py in demo mode), plus the malformed cases a panel must survive.
#include "check.h"
#include "model.h"

#include <fstream>
#include <sstream>

using namespace core;

static std::string slurp(const char* name) {
    std::ifstream in(std::string(FIXTURES_DIR) + "/" + name);
    std::stringstream ss;
    ss << in.rdbuf();
    std::string s = ss.str();
    while (!s.empty() && (s.back() == '\n' || s.back() == '\r')) s.pop_back();
    return s;
}

int main() {
    Snapshot s = parse_snapshot(slurp("snapshot.json"));
    CHECK(s.ok);
    CHECK(s.demo);
    CHECK_EQ(s.kernel_table, std::string("6.18.39+rpt-rpi-v8"));
    CHECK_EQ(s.kernel_source, std::string("reference"));
    CHECK(s.db_families > 0 && s.db_ids > 0);
    CHECK_EQ(s.device.kernel, std::string("6.18.39+rpt-rpi-v8"));
    CHECK(s.device.mem_total_mb && *s.device.mem_total_mb == 384);
    CHECK_EQ(s.device.onboard.size(), size_t(1));
    CHECK_EQ(s.device.onboard[0].driver, std::string("brcmfmac"));
    CHECK(!s.device.build_risks.empty());
    CHECK(s.device.usb_a_on.has_value() && *s.device.usb_a_on);
    CHECK_EQ(s.adapters.size(), size_t(3));
    const Adapter& ar = s.adapters[0];
    CHECK_EQ(ar.usb_id, std::string("0cf3:9271"));
    CHECK(ar.chip.has_value());
    CHECK_EQ(ar.assessment.verdict, std::string("load"));
    CHECK_EQ(ar.assessment.stages.size(), size_t(6));
    CHECK(ar.assessment.can_install);
    CHECK(!ar.kernel_claims.empty() && ar.kernel_claims[0].module == "ath9k_htc");
    const Adapter& rtl = s.adapters[1];
    CHECK(rtl.assessment.can_build);
    CHECK(!rtl.assessment.cautions.empty());
    const Adapter& unk = s.adapters[2];
    CHECK(!unk.chip.has_value());
    CHECK_EQ(unk.assessment.verdict, std::string("unsupported"));

    Plan p = parse_plan(slurp("plan_build.json"));
    CHECK(p.ok && p.runnable);
    CHECK_EQ(p.method, std::string("apt"));
    CHECK_EQ(p.step_timeout_min, 240);
    CHECK_EQ(p.digest.size(), size_t(16));   // handed back to `run --expect`
    CHECK(p.needs_reboot);
    CHECK_EQ(p.risks.size(), size_t(2));
    CHECK(p.steps.size() >= 2 && p.steps[0].optional && p.steps[1].privileged);

    Plan bad = parse_plan(slurp("plan_error.json"));
    CHECK(!bad.ok);
    CHECK_EQ(bad.error, std::string("install needs a vid:pid, such as 0bda:8812"));

    // Run stream: begin, steps, logs, end.
    std::ifstream run(std::string(FIXTURES_DIR) + "/run_demo.jsonl");
    std::string line;
    int begins = 0, steps = 0, logs = 0, ends = 0, last_step = 0;
    RunEvent end;
    while (std::getline(run, line)) {
        RunEvent e = parse_event(line);
        switch (e.type) {
            case RunEvent::Type::Begin: ++begins; CHECK_EQ(e.steps, 6); break;
            case RunEvent::Type::Step: ++steps; last_step = e.step; break;
            case RunEvent::Type::Log: ++logs; break;
            case RunEvent::Type::End: ++ends; end = e; break;
            default: break;
        }
    }
    CHECK_EQ(begins, 1);
    CHECK_EQ(steps, 6);
    CHECK_EQ(last_step, 6);
    CHECK(logs >= 6);
    CHECK_EQ(ends, 1);
    CHECK(end.ok);

    // sudo's own words are not JSON and arrive as log text, never a crash.
    RunEvent plain = parse_event("Sorry, try again.");
    CHECK(plain.type == RunEvent::Type::Log);
    CHECK_EQ(plain.text, std::string("Sorry, try again."));
    RunEvent stopped = parse_event(R"({"t":"end","ok":false,"code":"stopped","message":"Stopped."})");
    CHECK(stopped.type == RunEvent::Type::End && !stopped.ok && stopped.code == "stopped");
    RunEvent radio = parse_event(R"({"t":"end","ok":true,"kind":"radio","monitor":true,"injection":"no_ap","notes":["n"]})");
    CHECK(radio.monitor && radio.injection == "no_ap" && radio.notes.size() == 1);

    Lookup l = parse_lookup(slurp("lookup_id.json"));
    CHECK(l.ok && l.by_id);
    CHECK_EQ(l.matches.size(), size_t(1));
    CHECK_EQ(l.matches[0].kernel_here, std::string("rtw88_8812au"));
    CHECK_EQ(l.kernel_claims[0].module, std::string("rtw88_8812au"));

    Drivers d = parse_drivers(slurp("drivers.json"));
    CHECK(d.ok && d.demo && d.drivers.empty() && d.healthy);

    // Garbage, empty, wrong types: an error string, never an exception.
    CHECK(!parse_snapshot("").ok);
    CHECK(!parse_snapshot("not json").ok);
    CHECK(!parse_snapshot("[1,2]").ok);
    Snapshot weird = parse_snapshot(R"({"t":"snapshot","adapters":[{"usb_id":5,"assessment":null},7],"device":{"mem_total_mb":"lots"}})");
    CHECK(weird.ok);
    CHECK_EQ(weird.adapters.size(), size_t(1));
    CHECK_EQ(weird.adapters[0].usb_id, std::string(""));
    CHECK(!weird.device.mem_total_mb.has_value());
    // The switch page shows only on a plain false: absent or a wrong type is
    // "not known", and the ordinary empty page is the safe thing to show.
    CHECK(!weird.device.usb_a_on.has_value());
    // What AirDriver added: absent means nothing, and odd values never go negative.
    CHECK(!s.added.any());
    Snapshot some = parse_snapshot(R"({"t":"snapshot","adapters":[],"device":{},"added":{"packages":5,"drivers":1,"files":2,"config":0,"modules":1,"lasting":true,"interrupted":true}})");
    CHECK(some.ok && some.added.any() && some.added.lasting && some.added.interrupted);
    CHECK_EQ(some.added.packages, 5);
    CHECK_EQ(some.added.files, 2);
    Snapshot loaded_only = parse_snapshot(R"({"t":"snapshot","adapters":[],"device":{},"added":{"modules":2,"lasting":false}})");
    CHECK(loaded_only.added.any() && !loaded_only.added.lasting);
    Snapshot odd = parse_snapshot(R"({"t":"snapshot","adapters":[],"device":{},"added":{"packages":-3,"lasting":"yes"}})");
    CHECK(odd.ok && !odd.added.any());
    CHECK_EQ(odd.added.packages, 0);
    // The stuck USB port: a count from the bridge, and an offer on the adapter.
    CHECK_EQ(s.device.usb_fault, 0);
    CHECK(!ar.assessment.can_bt_off);
    Snapshot stuck = parse_snapshot(R"({"t":"snapshot","device":{"usb_fault":6},"adapters":[
        {"usb_id":"0e8d:7961","title":"MediaTek MT7921AU","transport":"usb",
         "assessment":{"verdict":"stuck","headline":"The USB port needs a restart","can_bt_off":true}}]})");
    CHECK(stuck.ok);
    CHECK_EQ(stuck.device.usb_fault, 6);
    CHECK_EQ(stuck.adapters.size(), size_t(1));
    CHECK_EQ(stuck.adapters[0].assessment.verdict, std::string("stuck"));
    CHECK(stuck.adapters[0].assessment.can_bt_off);
    CHECK(!stuck.adapters[0].assessment.can_install);
    CHECK_EQ(parse_snapshot(R"({"t":"snapshot","adapters":[],"device":{"usb_fault":-3}})").device.usb_fault, 0);
    CHECK_EQ(parse_snapshot(R"({"t":"snapshot","adapters":[],"device":{"usb_fault":"many"}})").device.usb_fault, 0);
    CHECK(!parse_snapshot(R"({"t":"snapshot","adapters":[{"usb_id":"1:2","assessment":{"can_bt_off":"yes"}}]})")
               .adapters[0].assessment.can_bt_off);

    Snapshot off = parse_snapshot(R"({"t":"snapshot","adapters":[],"device":{"usb_a_on":false}})");
    CHECK(off.ok && off.device.usb_a_on.has_value() && !*off.device.usb_a_on);
    CHECK(!parse_snapshot(R"({"t":"snapshot","adapters":[],"device":{"usb_a_on":"no"}})").device.usb_a_on.has_value());
    CHECK(!parse_snapshot(R"({"t":"snapshot","adapters":[],"device":{"usb_a_on":null}})").device.usb_a_on.has_value());
    return finish("model");
}
