// The child-process runner: lines, CRLF, the password on stdin, stopping.
#include "check.h"
#include "proc.h"

#include <cerrno>
#include <chrono>
#include <csignal>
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
        // A password written to a child that has already gone must not take
        // the panel with it: SIGPIPE is ignored here once a Proc has started.
        struct sigaction sa {};
        CHECK(sigaction(SIGPIPE, nullptr, &sa) == 0);
        CHECK(sa.sa_handler == SIG_IGN);
        Proc p;
        std::string err;
        std::string secret = "to a child that never reads it";
        CHECK(p.start({"/nonexistent/airdriver-bridge"}, &secret, err));
        CHECK(secret.empty());
        run_to_end(p);
        CHECK_EQ(p.exit_code(), 127);
    }
    {
        // ...but the child gets the default back. An ignored SIGPIPE is
        // inherited across exec, and then 'yes | head' does not end quietly:
        // yes is told EPIPE and complains. apt and make pipelines rely on it.
        Proc p;
        std::string err;
        CHECK(p.start({"/bin/sh", "-c", "yes | head -n 1"}, nullptr, err));
        auto lines = run_to_end(p);
        CHECK_EQ(lines.size(), size_t(1));
        CHECK(p.stderr_text().empty());
        CHECK_EQ(p.exit_code(), 0);
    }
    {
        // Dropping a runner takes its child with it and collects it: nothing
        // is left behind, not even a dead entry (kill(pid, 0) still finds
        // those).
        pid_t child = 0;
        {
            Proc p;
            std::string err;
            CHECK(p.start({"/bin/sh", "-c", "echo $$; exec sleep 30"}, nullptr, err));
            const auto end = std::chrono::steady_clock::now() + std::chrono::seconds(5);
            while (child == 0 && std::chrono::steady_clock::now() < end) {
                p.poll([&](const std::string& l) { child = static_cast<pid_t>(std::stol(l)); });
                std::this_thread::sleep_for(std::chrono::milliseconds(5));
            }
            CHECK(child > 0);
            CHECK(p.running());
        }
        CHECK(child > 0 && ::kill(child, 0) == -1);
        CHECK_EQ(errno, ESRCH);
    }
    {
        std::string s = "secret";
        wipe(s);
        CHECK(s.empty());
    }
    return finish("proc");
}
