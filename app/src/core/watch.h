#pragma once

// What the panel watches to find adapters by itself.
//
// The signature is a short string that changes whenever something about the
// USB bus or the network interfaces changes: a device arriving or leaving, a
// driver binding to it or letting go, an interface appearing. The panel reads
// it once a second and asks the bridge again when it differs, so an adapter
// shows up, and its verdict moves from "Starting" to "Working" or "Won't
// start", without a key being pressed.
//
// Names alone are not enough: a driver taking thirty seconds to give up on an
// adapter changes no name on the bus, only the driver link of its interface.

#include <algorithm>
#include <dirent.h>
#include <string>
#include <unistd.h>
#include <vector>

namespace core {

inline std::vector<std::string> list_dir(const std::string& path) {
    std::vector<std::string> names;
    DIR* d = opendir(path.c_str());
    if (!d) {
        return names;
    }
    while (dirent* e = readdir(d)) {
        if (e->d_name[0] != '.') {
            names.emplace_back(e->d_name);
        }
    }
    closedir(d);
    std::sort(names.begin(), names.end());
    return names;
}

// The driver bound to a device or interface: the last part of its `driver` link.
inline std::string bound_driver(const std::string& device_path) {
    char buf[256];
    const ssize_t n = readlink((device_path + "/driver").c_str(), buf, sizeof(buf) - 1);
    if (n <= 0) {
        return "";
    }
    std::string target(buf, static_cast<size_t>(n));
    const size_t slash = target.rfind('/');
    return slash == std::string::npos ? target : target.substr(slash + 1);
}

// Empty when there is no USB bus to read (the simulator).
inline std::string bus_signature(const std::string& sysfs = "/sys") {
    const std::string usb = sysfs + "/bus/usb/devices";
    const std::vector<std::string> devices = list_dir(usb);
    if (devices.empty()) {
        return "";
    }
    std::string sig;
    for (const auto& name : devices) {
        sig += name;
        const std::string drv = bound_driver(usb + "/" + name);
        if (!drv.empty()) {
            sig += '=';
            sig += drv;
        }
        sig += ',';
    }
    sig += "|net:";
    for (const auto& name : list_dir(sysfs + "/class/net")) {
        sig += name;
        sig += ',';
    }
    return sig;
}

} // namespace core
