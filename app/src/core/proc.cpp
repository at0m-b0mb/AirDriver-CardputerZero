#include "proc.h"

#include <cerrno>
#include <csignal>
#include <cstring>
#include <fcntl.h>
#include <sys/wait.h>
#include <unistd.h>

namespace core {
namespace {

constexpr size_t kMaxCaptured = 256 * 1024;   // a long apt log must not eat the board's RAM

bool set_nonblock(int fd) {
    const int flags = fcntl(fd, F_GETFL, 0);
    return flags >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0;
}

void close_fd(int& fd) {
    if (fd >= 0) {
        ::close(fd);
        fd = -1;
    }
}

} // namespace

void wipe(std::string& s) {
    volatile char* p = s.empty() ? nullptr : &s[0];
    for (size_t i = 0; p && i < s.size(); ++i) {
        p[i] = '\0';
    }
    s.clear();
    s.shrink_to_fit();
}

Proc::~Proc() {
    if (pid_ > 0) {
        // Ask it to stop and wait a moment for it to go. A child left behind
        // un-reaped is handed to the launcher when the panel exits, and the
        // launcher never collects it: it stays in the process table as a dead
        // entry until the next boot. No SIGKILL here: under sudo that would
        // cut the bridge off from the signal it stops its own children on.
        terminate();
        for (int i = 0; i < 100 && pid_ > 0; ++i) {
            reap(false);
            if (pid_ > 0) {
                usleep(5000);
            }
        }
    }
    close_fd(out_);
    close_fd(err_fd_);
}

bool Proc::start(const std::vector<std::string>& argv, std::string* secret, std::string& error) {
    if (argv.empty() || pid_ > 0) {
        error = "nothing to start";
        return false;
    }
    // Writing the password to a child that has already gone (sudo missing, an
    // exec that failed) raises SIGPIPE, whose default is to kill this process:
    // the panel would vanish instead of saying the run could not start. It is
    // ignored here, once, and the write below reports EPIPE instead. The child
    // gets the default back before exec, since an ignored signal is inherited
    // and apt, make and shell pipelines all rely on SIGPIPE ending a writer.
    static const bool sigpipe_ignored = std::signal(SIGPIPE, SIG_IGN) != SIG_ERR;
    (void)sigpipe_ignored;
    int in_pipe[2], out_pipe[2], err_pipe[2];
    if (pipe(in_pipe) != 0) {
        error = std::strerror(errno);
        return false;
    }
    if (pipe(out_pipe) != 0) {
        error = std::strerror(errno);
        ::close(in_pipe[0]);
        ::close(in_pipe[1]);
        return false;
    }
    if (pipe(err_pipe) != 0) {
        error = std::strerror(errno);
        for (int fd : {in_pipe[0], in_pipe[1], out_pipe[0], out_pipe[1]}) ::close(fd);
        return false;
    }

    std::vector<char*> args;
    args.reserve(argv.size() + 1);
    for (const auto& a : argv) {
        args.push_back(const_cast<char*>(a.c_str()));
    }
    args.push_back(nullptr);

    const pid_t pid = fork();
    if (pid < 0) {
        error = std::strerror(errno);
        for (int fd : {in_pipe[0], in_pipe[1], out_pipe[0], out_pipe[1], err_pipe[0], err_pipe[1]}) ::close(fd);
        return false;
    }
    if (pid == 0) {
        // Its own process group, so a stop reaches the whole tree it starts.
        setpgid(0, 0);
        std::signal(SIGPIPE, SIG_DFL);
        dup2(in_pipe[0], STDIN_FILENO);
        dup2(out_pipe[1], STDOUT_FILENO);
        dup2(err_pipe[1], STDERR_FILENO);
        for (int fd : {in_pipe[0], in_pipe[1], out_pipe[0], out_pipe[1], err_pipe[0], err_pipe[1]}) ::close(fd);
        execvp(args[0], args.data());
        const char msg[] = "could not start the bridge\n";
        (void)!::write(STDERR_FILENO, msg, sizeof(msg) - 1);
        _exit(127);
    }

    ::close(in_pipe[0]);
    ::close(out_pipe[1]);
    ::close(err_pipe[1]);
    pid_ = pid;
    out_ = out_pipe[0];
    err_fd_ = err_pipe[0];
    set_nonblock(out_);
    set_nonblock(err_fd_);

    if (secret) {
        // A password is a few dozen bytes; a pipe holds 64 KB, so this cannot block.
        std::string line = *secret + "\n";
        const char* p = line.data();
        size_t left = line.size();
        while (left > 0) {
            const ssize_t n = ::write(in_pipe[1], p, left);
            if (n <= 0) {
                break;
            }
            p += n;
            left -= static_cast<size_t>(n);
        }
        wipe(line);
        wipe(*secret);
    }
    ::close(in_pipe[1]);
    return true;
}

void Proc::drain(int& fd, std::string& buf, bool is_stdout,
                 const std::function<void(const std::string&)>& on_line) {
    if (fd < 0) {
        return;
    }
    char chunk[4096];
    for (;;) {
        const ssize_t n = ::read(fd, chunk, sizeof(chunk));
        if (n > 0) {
            buf.append(chunk, static_cast<size_t>(n));
            if (is_stdout && all_out_.size() < kMaxCaptured) {
                all_out_.append(chunk, static_cast<size_t>(n));
            }
            continue;
        }
        if (n == 0) {
            close_fd(fd);
        } else if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
            close_fd(fd);
        }
        break;
    }
    if (!is_stdout) {
        if (buf.size() > 16 * 1024) {
            buf.erase(0, buf.size() - 16 * 1024);
        }
        return;
    }
    size_t start = 0;
    for (;;) {
        const size_t nl = buf.find('\n', start);
        if (nl == std::string::npos) {
            break;
        }
        std::string line = buf.substr(start, nl - start);
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        on_line(line);
        start = nl + 1;
    }
    buf.erase(0, start);
    if (fd < 0 && !buf.empty()) {
        on_line(buf);   // a last line without a newline
        buf.clear();
    }
}

void Proc::reap(bool block) {
    if (pid_ <= 0) {
        return;
    }
    int status = 0;
    const pid_t r = waitpid(pid_, &status, block ? 0 : WNOHANG);
    if (r == pid_) {
        exit_code_ = WIFEXITED(status) ? WEXITSTATUS(status)
                                       : (WIFSIGNALED(status) ? 128 + WTERMSIG(status) : -1);
        pid_ = -1;
    }
}

bool Proc::poll(const std::function<void(const std::string&)>& on_line) {
    if (finished_) {
        return false;
    }
    drain(out_, out_buf_, true, on_line);
    drain(err_fd_, err_, false, on_line);
    reap(false);
    if (pid_ <= 0 && out_ < 0 && err_fd_ < 0) {
        finished_ = true;
        return false;
    }
    if (pid_ <= 0) {
        // Exited, pipes still open: a grandchild may hold them. Read what is
        // there and stop waiting rather than hang on someone else's process.
        drain(out_, out_buf_, true, on_line);
        drain(err_fd_, err_, false, on_line);
        close_fd(out_);
        close_fd(err_fd_);
        finished_ = true;
        return false;
    }
    return true;
}

void Proc::terminate() {
    if (pid_ > 0) {
        // The child leads its own group (setpgid above). The group signal
        // skips members running as root; sudo itself, whose real uid is ours,
        // accepts it and relays SIGTERM to the bridge, which stops its own
        // children. Checked under Debian trixie's sudo 1.9.16 (use_pty on, no
        // terminal, as under the launcher) by tools/sudo-e2e.sh.
        ::kill(-pid_, SIGTERM);
        ::kill(pid_, SIGTERM);
    }
}

void Proc::kill_hard() {
    if (pid_ > 0) {
        ::kill(-pid_, SIGKILL);
        ::kill(pid_, SIGKILL);
    }
}

} // namespace core
