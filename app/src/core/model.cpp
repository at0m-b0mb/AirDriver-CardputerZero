#include "model.h"

#include <algorithm>

#include <nlohmann/json.hpp>

namespace core {
namespace {

using json = nlohmann::json;

// Every accessor tolerates a missing or wrongly typed field: the bridge is ours,
// but a panel that aborts on an unexpected null is a panel that shows nothing.
std::string str(const json& j, const char* key, const std::string& dflt = "") {
    auto it = j.find(key);
    if (it == j.end() || !it->is_string()) {
        return dflt;
    }
    return it->get<std::string>();
}

bool flag(const json& j, const char* key, bool dflt = false) {
    auto it = j.find(key);
    return (it != j.end() && it->is_boolean()) ? it->get<bool>() : dflt;
}

int num(const json& j, const char* key, int dflt = 0) {
    auto it = j.find(key);
    return (it != j.end() && it->is_number_integer()) ? it->get<int>() : dflt;
}

std::optional<int> opt_num(const json& j, const char* key) {
    auto it = j.find(key);
    if (it != j.end() && it->is_number_integer()) {
        return it->get<int>();
    }
    return std::nullopt;
}

std::optional<bool> opt_flag(const json& j, const char* key) {
    auto it = j.find(key);
    if (it != j.end() && it->is_boolean()) {
        return it->get<bool>();
    }
    return std::nullopt;
}

std::vector<std::string> strs(const json& j, const char* key) {
    std::vector<std::string> out;
    auto it = j.find(key);
    if (it == j.end() || !it->is_array()) {
        return out;
    }
    for (const auto& v : *it) {
        if (v.is_string()) {
            out.push_back(v.get<std::string>());
        }
    }
    return out;
}

const json& obj(const json& j, const char* key) {
    static const json empty = json::object();
    auto it = j.find(key);
    return (it != j.end() && it->is_object()) ? *it : empty;
}

const json& arr(const json& j, const char* key) {
    static const json empty = json::array();
    auto it = j.find(key);
    return (it != j.end() && it->is_array()) ? *it : empty;
}

Chip chip_from(const json& c) {
    Chip chip;
    chip.id = str(c, "id");
    chip.name = str(c, "name");
    chip.vendor = str(c, "vendor");
    chip.wifi = str(c, "wifi");
    chip.band = str(c, "band");
    chip.monitor_mode = flag(c, "monitor_mode");
    chip.injection = opt_flag(c, "injection");
    chip.injection_quality = str(c, "injection_quality");
    chip.prefer_out_of_tree = flag(c, "prefer_out_of_tree");
    chip.examples = strs(c, "examples");
    chip.kernel_native = str(c, "kernel_native");
    chip.kernel_here = str(c, "kernel_here");
    return chip;
}

std::vector<KernelClaim> claims_from(const json& j, const char* key) {
    std::vector<KernelClaim> out;
    for (const auto& c : arr(j, key)) {
        if (c.is_object()) {
            out.push_back({str(c, "module"), flag(c, "exact"), flag(c, "wireless")});
        }
    }
    return out;
}

std::string contested_note(const json& j) {
    const auto& c = obj(j, "contested");
    if (c.empty()) {
        return "";
    }
    return str(c, "note");
}

Assessment assessment_from(const json& a) {
    Assessment out;
    out.verdict = str(a, "verdict", "unknown");
    out.headline = str(a, "headline");
    out.detail = str(a, "detail");
    out.driver = str(a, "driver");
    out.driver_source = str(a, "driver_source");
    out.can_install = flag(a, "can_install");
    out.can_build = flag(a, "can_build");
    out.can_bt_off = flag(a, "can_bt_off");
    out.cautions = strs(a, "cautions");
    for (const auto& s : arr(a, "stages")) {
        if (s.is_object()) {
            out.stages.push_back({str(s, "key"), str(s, "label"), str(s, "state"), str(s, "detail")});
        }
    }
    return out;
}

bool parse_into(const std::string& text, json& out, std::string& error) {
    out = json::parse(text, nullptr, false);
    if (out.is_discarded() || !out.is_object()) {
        error = text.empty() ? "The bridge printed nothing." : "The bridge's answer was not readable.";
        return false;
    }
    if (str(out, "t") == "error") {
        error = str(out, "message", "The bridge reported an error.");
        return false;
    }
    return true;
}

} // namespace

Snapshot parse_snapshot(const std::string& text) {
    Snapshot s;
    json j;
    if (!parse_into(text, j, s.error)) {
        return s;
    }
    s.ok = str(j, "t") == "snapshot";
    if (!s.ok) {
        s.error = "Unexpected answer from the bridge.";
        return s;
    }
    s.demo = flag(j, "demo");
    s.bridge_version = str(j, "bridge");
    s.engine_version = str(j, "engine");
    s.kernel_table = str(obj(j, "kernel_table"), "kernel");
    s.kernel_source = str(obj(j, "kernel_table"), "source");
    s.db_families = num(obj(j, "db"), "families");
    s.db_ids = num(obj(j, "db"), "ids");

    const auto& d = obj(j, "device");
    s.device.model = str(d, "model");
    s.device.is_cardputer_zero = flag(d, "is_cardputer_zero");
    s.device.kernel = str(d, "kernel");
    s.device.distro = str(d, "distro");
    s.device.headers = flag(d, "headers");
    s.device.build_tools = flag(d, "build_tools");
    s.device.dkms = flag(d, "dkms");
    s.device.git = flag(d, "git");
    s.device.iw = flag(d, "iw");
    s.device.aircrack = flag(d, "aircrack");
    s.device.internet = opt_flag(d, "internet");
    s.device.mem_total_mb = opt_num(d, "mem_total_mb");
    s.device.swap_total_mb = opt_num(d, "swap_total_mb");
    s.device.disk_free_mb = opt_num(d, "disk_free_mb");
    s.device.usb_a_on = opt_flag(d, "usb_a_on");
    s.device.usb_fault = std::max(0, num(d, "usb_fault"));
    const auto& ad = obj(j, "added");
    s.added.packages = std::max(0, num(ad, "packages"));
    s.added.drivers = std::max(0, num(ad, "drivers"));
    s.added.files = std::max(0, num(ad, "files"));
    s.added.config = std::max(0, num(ad, "config"));
    s.added.modules = std::max(0, num(ad, "modules"));
    s.added.lasting = flag(ad, "lasting");
    s.added.interrupted = flag(ad, "interrupted");
    s.device.build_risks = strs(d, "build_risks");
    for (const auto& o : arr(d, "onboard")) {
        if (o.is_object()) {
            s.device.onboard.push_back({str(o, "name"), str(o, "driver"), str(o, "bus")});
        }
    }

    for (const auto& a : arr(j, "adapters")) {
        if (!a.is_object()) {
            continue;
        }
        Adapter ad;
        ad.usb_id = str(a, "usb_id");
        ad.title = str(a, "title");
        ad.description = str(a, "description");
        ad.transport = str(a, "transport", "usb");
        const auto& c = obj(a, "chipset");
        if (!c.empty()) {
            ad.chip = chip_from(c);
        }
        ad.contested_note = contested_note(a);
        const auto& iface = obj(a, "iface");
        ad.iface_name = str(iface, "name");
        ad.iface_driver = str(iface, "driver");
        ad.kernel_claims = claims_from(a, "kernel_claims");
        const auto& fw = obj(a, "firmware");
        ad.firmware_state = str(fw, "state");
        ad.firmware_missing = strs(fw, "missing");
        ad.assessment = assessment_from(obj(a, "assessment"));
        s.adapters.push_back(std::move(ad));
    }
    return s;
}

Plan parse_plan(const std::string& text) {
    Plan p;
    json j;
    if (!parse_into(text, j, p.error)) {
        return p;
    }
    p.ok = str(j, "t") == "plan";
    if (!p.ok) {
        p.error = "Unexpected answer from the bridge.";
        return p;
    }
    p.method = str(j, "method");
    p.summary = str(j, "summary");
    p.needs_reboot = flag(j, "needs_reboot");
    p.runnable = flag(j, "runnable");
    p.step_timeout_min = num(j, "step_timeout_min");
    p.digest = str(j, "digest");
    p.warnings = strs(j, "warnings");
    p.refusals = strs(j, "refusals");
    p.risks = strs(j, "risks");
    for (const auto& s : arr(j, "steps")) {
        if (s.is_object()) {
            p.steps.push_back({str(s, "title"), str(s, "kind"), str(s, "cmd"),
                               flag(s, "privileged"), flag(s, "optional")});
        }
    }
    return p;
}

RunEvent parse_event(const std::string& line) {
    RunEvent e;
    const json j = json::parse(line, nullptr, false);
    if (j.is_discarded() || !j.is_object()) {
        // sudo, or a crashed interpreter, writing plain text: show it as log.
        e.type = RunEvent::Type::Log;
        e.text = line;
        return e;
    }
    const std::string t = str(j, "t");
    if (t == "begin") {
        e.type = RunEvent::Type::Begin;
        e.steps = num(j, "steps");
        e.text = str(j, "summary");
    } else if (t == "step") {
        e.type = RunEvent::Type::Step;
        e.step = num(j, "i");
        e.steps = num(j, "n");
        e.text = str(j, "title");
    } else if (t == "log") {
        e.type = RunEvent::Type::Log;
        e.text = str(j, "s");
    } else if (t == "end" || t == "error") {
        e.type = RunEvent::Type::End;
        e.ok = flag(j, "ok");
        e.refused = flag(j, "refused");
        e.code = str(j, "code");
        e.text = str(j, "message");
        e.verdict = str(j, "verdict");
        e.needs_reboot = flag(j, "needs_reboot");
        e.monitor = flag(j, "monitor");
        e.injection = str(j, "injection");
        e.headline = str(obj(j, "assessment"), "headline");
        e.notes = strs(j, "notes");
        for (const auto& m : strs(obj(j, "health"), "messages")) {
            e.notes.push_back(m);
        }
    }
    return e;
}

Lookup parse_lookup(const std::string& text) {
    Lookup l;
    json j;
    if (!parse_into(text, j, l.error)) {
        return l;
    }
    l.ok = str(j, "t") == "lookup";
    l.query = str(j, "query");
    l.kernel_table = str(obj(j, "kernel_table"), "kernel");
    l.kernel_source = str(obj(j, "kernel_table"), "source");
    for (const auto& m : arr(j, "matches")) {
        if (m.is_object()) {
            l.matches.push_back(chip_from(m));
        }
    }
    l.kernel_claims = claims_from(j, "kernel_claims");
    l.contested_note = contested_note(j);
    l.by_id = flag(j, "by_id");
    return l;
}

Drivers parse_drivers(const std::string& text) {
    Drivers d;
    json j;
    if (!parse_into(text, j, d.error)) {
        return d;
    }
    d.ok = str(j, "t") == "drivers";
    d.demo = flag(j, "demo");
    d.healthy = flag(j, "healthy", true);
    d.messages = strs(j, "messages");
    for (const auto& x : arr(j, "drivers")) {
        if (x.is_object()) {
            d.drivers.push_back({str(x, "name"), str(x, "version"), flag(x, "loaded"),
                                 flag(x, "built_for_running_kernel")});
        }
    }
    return d;
}

} // namespace core
