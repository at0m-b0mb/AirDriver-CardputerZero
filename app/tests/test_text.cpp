// The words, numbers and commands the panel shows and runs.
#include "check.h"
#include "keys.h"
#include "text.h"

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
    return finish("text");
}
