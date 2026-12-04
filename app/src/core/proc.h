// A child process the UI loop can poll without ever blocking on it.
//
// The bridge is a Python program that may run for hours (a driver build), so it
// cannot be waited on from the LVGL thread. Proc starts it with non-blocking
// pipes, hands back whole lines as they arrive, and can stop it.
#pragma once

#include <functional>
#include <string>
#include <sys/types.h>
#include <vector>

namespace core {

class Proc {
public:
    Proc() = default;
    ~Proc();
    Proc(const Proc&) = delete;
    Proc& operator=(const Proc&) = delete;

    // Start argv[0] (looked up on PATH). If `secret` is non-null it is written
    // to the child's stdin followed by a newline, stdin is then closed, and the
    // caller's buffer is wiped. With no secret, stdin is closed immediately.
    bool start(const std::vector<std::string>& argv, std::string* secret, std::string& error);

    // Read whatever is available. Calls on_line once per complete stdout line
    // ('\r' stripped: sudo may run the command on a pty). Returns false once
    // the child has exited and every line has been delivered.
    bool poll(const std::function<void(const std::string&)>& on_line);

    bool running() const { return pid_ > 0; }
    bool finished() const { return finished_; }
    int exit_code() const { return exit_code_; }
    const std::string& stderr_text() const { return err_; }
    const std::string& stdout_text() const { return all_out_; }

    // SIGTERM first; the bridge stops its own children. kill_hard() is SIGKILL.
    void terminate();
    void kill_hard();

private:
    void drain(int& fd, std::string& buf, bool is_stdout,
               const std::function<void(const std::string&)>& on_line);
    void reap(bool block);

    pid_t pid_ = -1;
    int out_ = -1;
    int err_fd_ = -1;
    std::string out_buf_;
    std::string all_out_;
    std::string err_;
    bool finished_ = false;
    int exit_code_ = -1;
};

// Overwrite a string's bytes before releasing it; the compiler may not drop it.
void wipe(std::string& s);

} // namespace core
