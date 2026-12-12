// What the bridge says, as plain structs. Parsing lives here and nowhere else,
// so a change in the bridge's JSON breaks one tested file, not five screens.
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

namespace core {

struct Stage {
    std::string key;
    std::string label;
    std::string state;   // proven | claimed | pending | no | unknown
    std::string detail;
};

struct Assessment {
    std::string verdict;   // working | starting | failing | stuck | load | firmware | build | contested | unsupported
    std::string headline;
    std::string detail;
    std::string driver;
    std::string driver_source;
    bool can_install = false;
    bool can_build = false;
    bool can_bt_off = false;   // turning the adapter's Bluetooth half off is offered
    std::vector<Stage> stages;
    std::vector<std::string> cautions;
};

struct Chip {
    std::string id;
    std::string name;
    std::string vendor;
    std::string wifi;
    std::string band;
    bool monitor_mode = false;
    std::optional<bool> injection;
    std::string injection_quality;
    bool prefer_out_of_tree = false;
    std::vector<std::string> examples;
    std::string kernel_native;
    std::string kernel_here;   // lookup only: the module this kernel would use
};

struct KernelClaim {
    std::string module;
    bool exact = false;
    bool wireless = false;
};

struct Adapter {
    std::string usb_id;
    std::string title;
    std::string description;
    std::string transport;
    std::optional<Chip> chip;
    std::string contested_note;
    std::string iface_name;
    std::string iface_driver;
    std::vector<KernelClaim> kernel_claims;
    std::string firmware_state;   // "" when not read
    std::vector<std::string> firmware_missing;
    Assessment assessment;
};

struct Onboard {
    std::string name;
    std::string driver;
    std::string bus;
};

struct Device {
    std::string model;
    bool is_cardputer_zero = false;
    std::string kernel;
    std::string distro;
    bool headers = false;
    bool build_tools = false;
    bool dkms = false;
    bool git = false;
    bool iw = false;
    bool aircrack = false;
    std::optional<bool> internet;
    std::optional<int> mem_total_mb;
    std::optional<int> swap_total_mb;
    std::optional<int> disk_free_mb;
    std::vector<Onboard> onboard;
    // Is the USB-A port connected to the CM0? Unset: not a Cardputer Zero or
    // not readable. False: the USB-SW slider is on USB, adapters cannot be seen.
    std::optional<bool> usb_a_on;
    // Faults the USB host controller has logged since boot. Above zero it may
    // no longer notice an adapter being plugged in or pulled out.
    int usb_fault = 0;
    std::vector<std::string> build_risks;
};

// What AirDriver has added to this system and is still there (the bridge's
// ledger). `lasting` is false when a restart alone would clear it.
struct Added {
    int packages = 0;
    int drivers = 0;
    int files = 0;
    int config = 0;
    int modules = 0;
    bool lasting = false;
    bool interrupted = false;
    bool any() const { return lasting || modules > 0; }
};

struct Snapshot {
    bool ok = false;
    std::string error;
    bool demo = false;
    std::string bridge_version;
    std::string engine_version;
    std::string kernel_table;
    std::string kernel_source;   // modules.alias | reference
    int db_families = 0;
    int db_ids = 0;
    Device device;
    std::vector<Adapter> adapters;
    Added added;
};

struct PlanStep {
    std::string title;
    std::string kind;
    std::string cmd;
    bool privileged = false;
    bool optional = false;
};

struct Plan {
    bool ok = false;
    std::string error;
    std::string method;
    std::string summary;
    bool needs_reboot = false;
    bool runnable = false;
    int step_timeout_min = 0;
    std::string digest;          // names what would run; handed back to `run --expect`
    std::vector<std::string> warnings;
    std::vector<std::string> refusals;
    std::vector<std::string> risks;
    std::vector<PlanStep> steps;
};

struct RunEvent {
    enum class Type { Begin, Step, Log, End, Unknown };
    Type type = Type::Unknown;
    int step = 0;
    int steps = 0;
    std::string text;            // step title, log line, or end message
    bool ok = false;
    bool refused = false;
    std::string code;            // e.g. needs_root
    std::string verdict;         // end of an install: the new verdict
    std::string headline;
    bool needs_reboot = false;
    bool monitor = false;        // end of a radio test
    std::string injection;
    std::vector<std::string> notes;   // health messages / radio notes
};

struct Lookup {
    bool ok = false;
    std::string error;
    std::string query;
    std::string kernel_table;
    std::string kernel_source;
    std::vector<Chip> matches;
    std::vector<KernelClaim> kernel_claims;
    std::string contested_note;
    bool by_id = false;
};

struct DkmsDriver {
    std::string name;
    std::string version;
    bool loaded = false;
    bool built_for_running_kernel = false;
};

struct Drivers {
    bool ok = false;
    std::string error;
    bool demo = false;
    bool healthy = true;
    std::vector<DkmsDriver> drivers;
    std::vector<std::string> messages;
};

Snapshot parse_snapshot(const std::string& text);
Plan parse_plan(const std::string& text);
RunEvent parse_event(const std::string& line);
Lookup parse_lookup(const std::string& text);
Drivers parse_drivers(const std::string& text);

} // namespace core
