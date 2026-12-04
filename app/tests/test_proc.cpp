// The child-process runner: lines, CRLF, the password on stdin, stopping.
#include "check.h"
#include "proc.h"

#include <chrono>
#include <thread>
#include <vector>

using namespace core;

static std::vector<std::string> run_to_end(Proc& p, int timeout_ms = 5000) {
    std::vector<std::string> lines;
    const auto end = std::chrono::steady_clock::now() + std::chrono::milliseconds(timeout_ms);
    while (p.poll([&](const std::string& l) { lines.push_back(l); })) {
        if (std::chrono::steady_clock::now() > end) {
            p.kill_hard();
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    return lines;
}

int main() {
    const std::string script = std::string(TESTS_DIR) + "/fake_bridge.sh";
    {
        Proc p;
        std::string err;
        std::string secret = "hunter2 with spaces";
        CHECK(p.start({script, "echo"}, &secret, err));
        CHECK(secret.empty());   // the caller's copy is wiped
        auto lines = run_to_end(p);
        CHECK_EQ(lines.size(), size_t(3));
        if (lines.size() == 3) {
            CHECK_EQ(lines[0], std::string("{\"t\":\"log\",\"s\":\"got 19 chars\"}"));   // no '\r'
            CHECK_EQ(lines[1], std::string("plain line"));
            CHECK_EQ(lines[2], std::string("no newline at end"));
        }
        CHECK_EQ(p.exit_code(), 3);
        CHECK(p.stderr_text().find("to stderr") != std::string::npos);
        CHECK(p.finished());
    }
    {
        // Stop: SIGTERM reaches the child, which reports and exits.
        Proc p;
        std::string err;
        CHECK(p.start({script, "hang"}, nullptr, err));
        std::vector<std::string> lines;
        const auto until = std::chrono::steady_clock::now() + std::chrono::milliseconds(400);
        while (std::chrono::steady_clock::now() < until) {
            p.poll([&](const std::string& l) { lines.push_back(l); });
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
        }
        p.terminate();
        auto rest = run_to_end(p);
        lines.insert(lines.end(), rest.begin(), rest.end());
        CHECK(!lines.empty() && lines.front() == "{\"t\":\"begin\"}");
        CHECK(!lines.empty() && lines.back() == "{\"t\":\"end\",\"code\":\"stopped\"}");
        CHECK_EQ(p.exit_code(), 130);
    }
    {
        Proc p;
        std::string err;
        CHECK(p.start({"/nonexistent/airdriver-bridge"}, nullptr, err));   // fork works; exec fails
        run_to_end(p);
        CHECK_EQ(p.exit_code(), 127);
    }
    {
        std::string s = "secret";
        wipe(s);
        CHECK(s.empty());
    }
    return finish("proc");
}
