// The words, numbers and commands the panel shows and runs.
#include "check.h"
#include "keys.h"
#include "text.h"
#include "watch.h"

#include <cstdlib>
#include <string>
#include <sys/stat.h>
#include <unistd.h>

using namespace core;

int main() {
    // Navigation aliases apply only outside text fields.
    CHECK_EQ(keys::nav('f', keys::Context::Navigate), keys::kUp);
    CHECK_EQ(keys::nav('X', keys::Context::Navigate), keys::kDown);
    CHECK_EQ(keys::nav('z', keys::Context::Navigate), keys::kLeft);
    CHECK_EQ(keys::nav('c', keys::Context::Navigate), keys::kRight);
    CHECK_EQ(keys::nav('f', keys::Context::Text), uint32_t('f'));
    CHECK_EQ(keys::nav('c', keys::Context::Text), uint32_t('c'));
    CHECK_EQ(keys::nav('i', keys::Context::Navigate), uint32_t('i'));
    CHECK_EQ(keys::letter('I'), 'i');
    CHECK_EQ(keys::letter('7'), '\0');
    CHECK(keys::printable(':') && keys::printable(' ') && !keys::printable(keys::kEnter));
    CHECK(!keys::printable(keys::kDel));

    CHECK_EQ(std::string(text::verdict_word("load")), std::string("Load"));
    CHECK_EQ(std::string(text::verdict_word("unsupported")), std::string("No driver"));
    CHECK_EQ(std::string(text::verdict_word("failing")), std::string("Won't start"));
    CHECK_EQ(std::string(text::verdict_word("starting")), std::string("Starting"));
    CHECK(text::verdict_tone("failing") == text::Tone::Bad);
    CHECK_EQ(std::string(text::verdict_word("stuck")), std::string("USB stuck"));
    CHECK(text::verdict_tone("stuck") == text::Tone::Bad);
    CHECK(text::verdict_tone("starting") == text::Tone::Accent);
    CHECK_EQ(std::string(text::verdict_word("???")), std::string("Unknown"));
    CHECK(text::verdict_tone("working") == text::Tone::Good);
    CHECK(text::verdict_tone("unsupported") == text::Tone::Bad);

    CHECK_EQ(text::megabytes(384), std::string("384 MB"));
    CHECK_EQ(text::megabytes(9800), std::string("9.6 GB"));
    CHECK_EQ(text::megabytes(std::nullopt), std::string("-"));
    CHECK_EQ(text::tri(std::nullopt), std::string("not checked"));
    CHECK_EQ(text::elapsed(65), std::string("1:05"));
    CHECK_EQ(text::elapsed(3 * 3600 + 7 * 60 + 9), std::string("3:07:09"));
    CHECK_EQ(text::elapsed(-4), std::string("0:00"));

    // The privileged command: password on stdin, no cached ticket, no prompt.
    auto argv = text::sudo_argv("/usr/bin/python3", "/usr/lib/airdriver-cz/run.py",
                                {"run", "install", "0bda:8812"}, false);
    CHECK_EQ(text::shell_line(argv),
             std::string("sudo -S -k -p \"\" -- /usr/bin/python3 -I /usr/lib/airdriver-cz/run.py run install 0bda:8812"));
    CHECK_EQ(argv[4], std::string(""));   // -p takes an empty prompt, as its own argument
    auto nopw = text::sudo_argv("python3", "run.py", {"radio", "0bda:8812"}, true);
    CHECK_EQ(text::shell_line(nopw), std::string("sudo -n -k -- python3 -I run.py radio 0bda:8812"));
    // A cached ticket must not count as passwordless: the probe ignores it.
    CHECK_EQ(text::shell_line(text::sudo_probe_argv()), std::string("sudo -n -k true"));
    CHECK_EQ(text::shell_line(text::user_argv("python3", "run.py", {"snapshot"})),
             std::string("python3 -I run.py snapshot"));

    CHECK(text::sudo_refused("Sorry, try again.\nsudo: 3 incorrect password attempts\n"));
    CHECK(text::sudo_refused("sudo: a password is required\n"));
    CHECK(text::sudo_refused("pi is not in the sudoers file."));
    CHECK(!text::sudo_refused("{\"t\": \"begin\"}"));
    CHECK(!text::sudo_refused(""));

    CHECK_EQ(text::clip("abcdef", 10), std::string("abcdef"));
    CHECK_EQ(text::clip("abcdef", 4), std::string("abc\xE2\x80\xA6"));
    // The bus watch: the signature must change for everything that changes
    // what the list should show, not only for a device arriving.
    {
        char tmpl[] = "/tmp/airdriver-watch-XXXXXX";
        const char* made = mkdtemp(tmpl);
        CHECK(made != nullptr);
        const std::string root = made ? made : "";
        auto dir = [&](const std::string& rel) { mkdir((root + rel).c_str(), 0755); };
        CHECK_EQ(bus_signature(root), std::string(""));          // no bus: the simulator
        dir("/bus"); dir("/bus/usb"); dir("/bus/usb/devices"); dir("/class"); dir("/class/net");
        dir("/bus/usb/devices/usb1"); dir("/class/net/wlan0");
        const std::string only_hub = bus_signature(root);
        CHECK(!only_hub.empty());
        dir("/bus/usb/devices/1-1.2"); dir("/bus/usb/devices/1-1.2:1.3");
        const std::string plugged = bus_signature(root);
        CHECK(plugged != only_hub);                              // a device arrived
        const std::string link = root + "/bus/usb/devices/1-1.2:1.3/driver";
        CHECK(symlink("../../../drivers/mt7921u", link.c_str()) == 0);
        const std::string bound = bus_signature(root);
        CHECK(bound != plugged);                                 // its driver bound
        CHECK(bound.find("1-1.2:1.3=mt7921u") != std::string::npos);
        dir("/class/net/wlan1");
        const std::string up = bus_signature(root);
        CHECK(up != bound);                                      // its interface appeared
        CHECK(unlink(link.c_str()) == 0);
        CHECK(bus_signature(root) != up);                        // the driver gave up
        CHECK_EQ(bus_signature(root), bus_signature(root));      // and it is stable in between
        for (const char* rel : {"/class/net/wlan1", "/class/net/wlan0", "/class/net", "/class",
                                "/bus/usb/devices/1-1.2:1.3", "/bus/usb/devices/1-1.2",
                                "/bus/usb/devices/usb1", "/bus/usb/devices", "/bus/usb", "/bus", ""}) {
            rmdir((root + rel).c_str());
        }
    }
    return finish("text");
}
