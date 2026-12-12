// Words and numbers as the panel shows them. Header-only and LVGL-free, so the
// host tests check the exact strings the screen will carry.
#pragma once

#include <cstdio>
#include <optional>
#include <string>
#include <vector>

namespace core::text {

enum class Tone { Neutral, Good, Caution, Bad, Accent };

// Verdicts come from the bridge's assess.py. The word is what the list row
// shows in its right-hand column, so it has to fit in about eight characters.
inline const char* verdict_word(const std::string& v) {
    if (v == "working") return "Working";
    if (v == "starting") return "Starting";
    if (v == "failing") return "Won't start";
    if (v == "stuck") return "USB stuck";
    if (v == "load") return "Load";
    if (v == "firmware") return "Firmware";
    if (v == "build") return "Build";
    if (v == "contested") return "Check";
    if (v == "unsupported") return "No driver";
    return "Unknown";
}

inline Tone verdict_tone(const std::string& v) {
    if (v == "working") return Tone::Good;
    if (v == "load" || v == "firmware" || v == "starting") return Tone::Accent;
    if (v == "failing" || v == "stuck") return Tone::Bad;
    if (v == "build" || v == "contested") return Tone::Caution;
    if (v == "unsupported") return Tone::Bad;
    return Tone::Neutral;
}

// "384 MB", "9.6 GB", or a dash when the bridge could not measure it. A dash
// is honest; a zero would claim the board has no memory.
inline std::string megabytes(const std::optional<int>& mb) {
    if (!mb) {
        return "-";
    }
    char buf[32];
    if (*mb >= 1024) {
        std::snprintf(buf, sizeof(buf), "%.1f GB", *mb / 1024.0);
    } else {
        std::snprintf(buf, sizeof(buf), "%d MB", *mb);
    }
    return buf;
}

inline std::string yes_no(bool v) {
    return v ? "yes" : "no";
}

inline std::string tri(const std::optional<bool>& v) {
    if (!v) {
        return "not checked";
    }
    return *v ? "yes" : "no";
}

// "12:05" for a run's elapsed time; hours appear only when a build needs them.
inline std::string elapsed(long seconds) {
    if (seconds < 0) {
        seconds = 0;
    }
    char buf[32];
    if (seconds >= 3600) {
        std::snprintf(buf, sizeof(buf), "%ld:%02ld:%02ld", seconds / 3600, (seconds / 60) % 60,
                      seconds % 60);
    } else {
        std::snprintf(buf, sizeof(buf), "%ld:%02ld", seconds / 60, seconds % 60);
    }
    return buf;
}

// Stage glyphs for the readiness chain, in the order the chain is drawn.
// proven: filled; claimed: hollow; pending: a dot; no: a cross; unknown: '?'.
inline const char* stage_mark(const std::string& state) {
    if (state == "proven") return "proven";
    if (state == "claimed") return "claimed";
    if (state == "pending") return "pending";
    if (state == "no") return "no";
    return "unknown";
}

// The command a privileged run executes, shown to the user before they type
// a password and then executed exactly as shown.
//   sudo -S -k -p "" -- /usr/bin/python3 -I <bridge> run install 0bda:8812
// -S reads the password from stdin, -k ignores any cached ticket so the
// prompt and the run are one decision, -p "" keeps sudo's prompt out of the
// event stream. When `passwordless` is set (sudo -n -k true succeeded, which
// only a NOPASSWD rule allows, never a cached ticket) the password step is
// skipped and -n makes sudo fail rather than wait.
inline std::vector<std::string> sudo_argv(const std::string& python, const std::string& bridge,
                                          const std::vector<std::string>& args, bool passwordless) {
    std::vector<std::string> argv{"sudo"};
    if (passwordless) {
        argv.insert(argv.end(), {"-n", "-k"});
    } else {
        argv.insert(argv.end(), {"-S", "-k", "-p", ""});
    }
    argv.push_back("--");
    argv.push_back(python);
    argv.push_back("-I");
    argv.push_back(bridge);
    argv.insert(argv.end(), args.begin(), args.end());
    return argv;
}

// The probe for passwordless sudo. -k makes a cached ticket irrelevant, so
// this succeeds only where a NOPASSWD rule covers the user.
inline std::vector<std::string> sudo_probe_argv() {
    return {"sudo", "-n", "-k", "true"};
}

inline std::vector<std::string> user_argv(const std::string& python, const std::string& bridge,
                                          const std::vector<std::string>& args) {
    std::vector<std::string> argv{python, "-I", bridge};
    argv.insert(argv.end(), args.begin(), args.end());
    return argv;
}

// argv as one line for the disclosure. Empty arguments show as "" so the
// line reads as what runs.
inline std::string shell_line(const std::vector<std::string>& argv) {
    std::string out;
    for (const auto& a : argv) {
        if (!out.empty()) {
            out += ' ';
        }
        out += a.empty() ? "\"\"" : a;
    }
    return out;
}

// sudo's own words when it refused. Matched case-insensitively on the text
// the run produced before any JSON event arrived.
inline bool sudo_refused(const std::string& output) {
    std::string low;
    low.reserve(output.size());
    for (char c : output) {
        low += static_cast<char>((c >= 'A' && c <= 'Z') ? c - 'A' + 'a' : c);
    }
    static const char* const kSigns[] = {
        "incorrect password", "sorry, try again", "a password is required",
        "is not in the sudoers", "not allowed to execute", "no password was provided",
        "authentication failure",
    };
    for (const char* s : kSigns) {
        if (low.find(s) != std::string::npos) {
            return true;
        }
    }
    return false;
}

// Long text trimmed to `max` characters with an ellipsis, for single-line
// labels where LVGL's own clipping would cut mid-glyph.
inline std::string clip(const std::string& s, size_t max) {
    if (s.size() <= max || max < 2) {
        return s;
    }
    return s.substr(0, max - 1) + "\xE2\x80\xA6";
}

} // namespace core::text
